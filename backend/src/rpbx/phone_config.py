"""Render a desk phone's settings from the vendor templates in rpbx/phone_templates/."""

import ipaddress
import re
import socket
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from importlib import resources
from zoneinfo import ZoneInfo

from jinja2 import Environment, PackageLoader, StrictUndefined

from rpbx.errors import AppError

SIP_PORT = 5060
# 7940 and 7960 use the older SIP<MAC>.cnf format; the other 79xx models SEP<MAC>.cnf.xml.
_CISCO_7940_MODEL = re.compile(r"(?<![0-9])79[46]0(?![0-9])")
VOICEMAIL_NUMBER = "*97"
DEFAULT_NTP_SERVER = "pool.ntp.org"

# vendor -> (template, file name the phone asks for; {mac} = 12 lowercase hex digits,
# {MAC} = the same in capitals)
FILES = {
    "yealink": ("yealink.cfg.j2", "{mac}.cfg"),
    "grandstream": ("grandstream.xml.j2", "cfg{mac}.xml"),
    "cisco-mpp": ("cisco-mpp.xml.j2", "{mac}.xml"),
    "cisco-79xx": ("cisco-79xx.xml.j2", "SEP{MAC}.cnf.xml"),
    # Cisco 7940/7960: chosen by the phone's model (rpbx.phones.is_cisco_7940).
    "cisco-7940": ("cisco-7940.cnf.j2", "SIP{MAC}.cnf"),
    "generic": ("generic.txt.j2", "{mac}.txt"),
}

# Files without secrets that every Cisco 79xx phone may fetch over TFTP: name -> template.
CISCO_COMMON_FILES = {
    "XMLDefault.cnf.xml": "cisco-xmldefault.xml.j2",
    "SIPDefault.cnf": "cisco-sipdefault.cnf.j2",
    "dialplan.xml": "cisco-dialplan.xml.j2",
}

# Cisco enterprise phones name their time zones (the CUCM list); only zones listed here get
# theirs, others fall back to Greenwich. (name on 7941 and newer, code on 7940/7960)
_CISCO_ZONE_NAMES = {
    "Asia/Tehran": ("Iran Standard/Daylight Time", "IT"),
    "UTC": ("Greenwich Standard/Daylight Time", "GMT"),
    "Etc/UTC": ("Greenwich Standard/Daylight Time", "GMT"),
    "Europe/London": ("GMT Standard/Daylight Time", "GMT"),
    "Europe/Berlin": ("W. Europe Standard/Daylight Time", "CET"),
}
_CISCO_ZONE_DEFAULT = ("Greenwich Standard/Daylight Time", "GMT")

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
    cisco_name: str  # Iran Standard/Daylight Time (Cisco 7941 and newer enterprise phones)
    cisco_code: str  # IT (Cisco 7940/7960)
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
        cisco_name=_CISCO_ZONE_NAMES.get(name, _CISCO_ZONE_DEFAULT)[0],
        cisco_code=_CISCO_ZONE_NAMES.get(name, _CISCO_ZONE_DEFAULT)[1],
        posix=posix,
        dst=dst,
    )


@dataclass(frozen=True)
class Account:
    position: int  # the phone's account or line, from 1
    number: str
    display_name: str
    password: str
    voicemail: bool


@dataclass(frozen=True)
class PhoneSettings:
    mac: str
    accounts: tuple[Account, ...]  # by position, at least one
    server: str
    timezone: PhoneTimezone
    ntp_server: str = DEFAULT_NTP_SERVER
    # The phone's provisioning link http://<pbx>:8485/p/<token>/ (phones.provision_link): written
    # into the settings so the phone keeps fetching them from there.
    provision_url: str | None = None
    # Accounts to write as switched off and empty (phones.off_accounts).
    off: tuple[int, ...] = ()
    model: str = ""
    # Cisco 79xx: firmware load name the phone should run; empty = keep its own.
    firmware: str = ""
    # Password of the phone's web page; None = not in the file, the phone keeps its own.
    web_password: str | None = None
    web_password_set_at: datetime | None = None


def is_cisco_7940(model: str) -> bool:
    """A Cisco 7940 or 7960 (older SIP<MAC>.cnf settings format)."""
    return bool(_CISCO_7940_MODEL.search(model or ""))


def _files_key(vendor: str, model: str) -> str:
    if vendor == "cisco-79xx" and is_cisco_7940(model):
        return "cisco-7940"
    return vendor


def file_name(vendor: str, mac: str, model: str = "") -> str:
    return FILES[_files_key(vendor, model)][1].format(mac=mac, MAC=mac.upper())


def _env(template: str) -> Environment:
    return _xml if template.endswith(".xml.j2") else _text


def render(vendor: str, s: PhoneSettings) -> str:
    template, _ = FILES[_files_key(vendor, s.model)]
    first = s.accounts[0]
    return (
        _env(template)
        .get_template(template)
        .render(
            mac=s.mac,
            MAC=s.mac.upper(),
            firmware=s.firmware,
            lines=6 if "796" in s.model else 2,  # line keys of a 7960 and a 7940
            # Templates of brands with one account use these.
            number=first.number,
            display_name=first.display_name,
            password=first.password,
            voicemail=first.voicemail,
            # Templates of phones with several accounts (rpbx.phones.ACCOUNTS).
            accounts={a.position: a for a in s.accounts},
            off=s.off,
            numbers=", ".join(a.number for a in s.accounts),
            voicemail_number=VOICEMAIL_NUMBER,
            server=s.server,
            sip_port=SIP_PORT,
            ntp_server=s.ntp_server,
            tz=s.timezone,
            web_password=s.web_password,
            provision_url=s.provision_url,
            provision_path=s.provision_url.split("://", 1)[1] if s.provision_url else None,
        )
    )


def cisco_common_file(name: str) -> str | None:
    """The real name of a common Cisco file (phones ask in varying case), or None."""
    lowered = name.lower()
    return next((n for n in CISCO_COMMON_FILES if n.lower() == lowered), None)


def render_cisco_common(name: str, server: str, timezone: PhoneTimezone) -> str:
    """A Cisco file without secrets (CISCO_COMMON_FILES): the same for every phone."""
    template = CISCO_COMMON_FILES[name]
    return (
        _env(template)
        .get_template(template)
        .render(
            server=server,
            sip_port=SIP_PORT,
            ntp_server=DEFAULT_NTP_SERVER,
            tz=timezone,
            voicemail_number=VOICEMAIL_NUMBER,
        )
    )


def lan_address(networks: Iterable[ipaddress.IPv4Network], configured: str = "") -> str | None:
    """The PBX's own address for phones: ``configured`` when set, otherwise its address in the
    first phone network it is itself in."""
    if configured:
        return configured
    return next((a for a in map(_address_in, networks) if a), None)


def _address_in(network: ipaddress.IPv4Network) -> str | None:
    """The local address the host uses to reach that network (no packet is sent)."""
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
