"""Render a desk phone's settings from the vendor templates in rpbx/phone_templates/."""

import ipaddress
import re
import socket
from dataclasses import dataclass
from datetime import datetime
from importlib import resources
from zoneinfo import ZoneInfo

from jinja2 import Environment, PackageLoader, StrictUndefined

from rpbx.errors import AppError

SIP_PORT = 5060
VOICEMAIL_NUMBER = "*97"
DEFAULT_NTP_SERVER = "pool.ntp.org"

# vendor -> (template, file name the phone asks for; {mac} = 12 lowercase hex digits)
FILES = {
    "yealink": ("yealink.cfg.j2", "{mac}.cfg"),
    "grandstream": ("grandstream.xml.j2", "cfg{mac}.xml"),
    "cisco-mpp": ("cisco-mpp.xml.j2", "{mac}.xml"),
    "generic": ("generic.txt.j2", "{mac}.txt"),
}

# Yealink selects summer-time rules by a name of its own; only zones listed here get one.
_YEALINK_ZONE_NAMES = {
    "Asia/Tehran": "Iran(Teheran)",
}


def _single_line(value: object) -> str:
    text = str(value)
    if "\r" in text or "\n" in text:
        raise AppError(500, "phone.invalid_value", "A phone setting may not span lines")
    return text


def _environment(autoescape: bool) -> Environment:
    env = Environment(
        loader=PackageLoader("rpbx", "phone_templates"),
        autoescape=autoescape,  # noqa: S701 - off only for key = value files, not HTML
        undefined=StrictUndefined,
        keep_trailing_newline=True,
        trim_blocks=True,
        lstrip_blocks=True,
        finalize=_single_line,
    )
    return env


_xml = _environment(autoescape=True)
_text = _environment(autoescape=False)


@dataclass(frozen=True)
class PhoneTimezone:
    name: str
    yealink_offset: str  # +3:30, -5, +0
    yealink_name: str | None
    cisco: str  # GMT+03:30
    posix: str  # <+0330>-3:30, CET-1CEST,M3.5.0,M10.5.0/3
    dst: bool

    @property
    def posix_alpha(self) -> str:
        """The POSIX rule with alphabetic zone names (some phones do not accept <+0330>)."""
        names = iter(("STD", "DST"))
        return re.sub(r"<[^>]*>", lambda _m: next(names, "DST"), self.posix)


def _posix_rule(name: str) -> str | None:
    """The POSIX TZ string at the end of the zone's TZif file (version 2 and later)."""
    try:
        data = resources.files("tzdata.zoneinfo").joinpath(*name.split("/")).read_bytes()
    except (ModuleNotFoundError, FileNotFoundError, OSError, ValueError):
        return None
    lines = data.rstrip(b"\n").rsplit(b"\n", 1)
    if len(lines) != 2 or not data.startswith(b"TZif"):
        return None
    try:
        return lines[1].decode("ascii") or None
    except UnicodeDecodeError:
        return None


def phone_timezone(name: str, year: int | None = None) -> PhoneTimezone:
    zone = ZoneInfo(name)
    year = year or datetime.now().year
    offsets = [datetime(year, month, 15, 12, tzinfo=zone).utcoffset() for month in (1, 7)]
    standard = int(min(o.total_seconds() for o in offsets if o is not None)) // 60
    dst = len(set(offsets)) > 1
    sign = "-" if standard < 0 else "+"
    hours, minutes = divmod(abs(standard), 60)
    yealink = f"{sign}{hours}:{minutes:02d}" if minutes else f"{sign}{hours}"
    posix = _posix_rule(name)
    if posix is None:
        # Fixed offset; POSIX counts the other way round (east of Greenwich is negative).
        posix_sign = "+" if standard < 0 else "-"
        clock = f"{hours}:{minutes:02d}" if minutes else f"{hours}"
        posix = f"<{sign}{hours:02d}{minutes:02d}>{posix_sign}{clock}"
    return PhoneTimezone(
        name=name,
        yealink_offset=yealink,
        yealink_name=_YEALINK_ZONE_NAMES.get(name),
        cisco=f"GMT{sign}{hours:02d}:{minutes:02d}",
        posix=posix,
        dst=dst,
    )


@dataclass(frozen=True)
class PhoneSettings:
    mac: str
    number: str
    display_name: str
    password: str
    voicemail: bool
    server: str
    timezone: PhoneTimezone
    ntp_server: str = DEFAULT_NTP_SERVER
    # The phone's provisioning link http://<pbx>:8485/p/<token>/ (rpbx.provisioning): written
    # into the settings so the phone keeps fetching them from there.
    provision_url: str | None = None


def file_name(vendor: str, mac: str) -> str:
    return FILES[vendor][1].format(mac=mac)


def render(vendor: str, s: PhoneSettings) -> str:
    template, _ = FILES[vendor]
    env = _xml if template.endswith(".xml.j2") else _text
    return env.get_template(template).render(
        mac=s.mac,
        number=s.number,
        display_name=s.display_name,
        password=s.password,
        voicemail=s.voicemail,
        voicemail_number=VOICEMAIL_NUMBER,
        server=s.server,
        sip_port=SIP_PORT,
        ntp_server=s.ntp_server,
        tz=s.timezone,
        provision_url=s.provision_url,
        provision_path=s.provision_url.split("://", 1)[1] if s.provision_url else None,
    )


def lan_address(lan_cidr: str, configured: str = "") -> str | None:
    """The PBX's own address on the phone LAN: ``configured`` when set, otherwise the
    local address the host uses to reach that network (no packet is sent)."""
    if configured:
        return configured
    try:
        network = ipaddress.ip_network(lan_cidr, strict=False)
    except ValueError:
        return None
    if network.num_addresses < 4:
        return None
    probe = str(network.network_address + 1)
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect((probe, 9))
            address = sock.getsockname()[0]
    except OSError:
        return None
    return address if ipaddress.ip_address(address) in network else None
