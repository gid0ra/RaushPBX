"""Desk phones: MAC addresses, vendors and models, checks shared by the API and CSV import."""

import re
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rpbx import call_settings, networks, phone_config, web_password
from rpbx.config import Settings
from rpbx.crypto import SecretBox
from rpbx.errors import AppError
from rpbx.models import Extension, Phone, PhoneAccount

# Vendors with a config template (rpbx/phone_templates/). "generic" has no automatic
# provisioning file of a phone's own: it shows the settings to enter by hand. "cisco-79xx" =
# older Cisco enterprise phones with SIP firmware, provisioned over TFTP (rpbx.tftp).
VENDORS = ("yealink", "grandstream", "cisco-mpp", "cisco-79xx", "generic")

# How many accounts (extensions) a phone can have, by brand and model. A model is added only with a
# source; every other one gets one account. Its template must write further accounts.
ACCOUNTS = (
    # Maker's "GXP16xx configuration template" 1.0.7.86: accounts 1 and 2 (P271..., P401...).
    ("grandstream", re.compile(r"gxp[ -]?1625(?![0-9])", re.I), 2),
    # Cisco SIP IP Administrator Guide 7.5: line1 and line2 of a 7940.
    ("cisco-79xx", re.compile(r"(?<![0-9])7940(?![0-9])"), 2),
)

_MAC_SEPARATORS = re.compile(r"[\s:.\-]")
_MAC = re.compile(r"^[0-9a-f]{12}$")
_MODEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._+\-]{0,31}$")
_FORBIDDEN_LABEL_CHARS = set('"<>;\\')
# A Cisco firmware load name such as SIP41.9-4-2SR3-1S or P0S3-8-12-00 (no file extension).
_FIRMWARE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def normalize_mac(mac: str) -> str:
    """12 lowercase hex digits; accepts 00:15:65:AB:CD:EF, 00-15-65-ab-cd-ef, 0015.65ab.cdef."""
    value = _MAC_SEPARATORS.sub("", mac or "").lower()
    if not _MAC.match(value) or value in ("000000000000", "ffffffffffff"):
        raise AppError(
            422, "phone.invalid_mac", "MAC address: 12 hex digits, e.g. 00:15:65:AB:CD:EF"
        )
    if int(value[1], 16) & 1:
        # The group bit of the first octet: a multicast address never belongs to a phone.
        raise AppError(422, "phone.invalid_mac", "This is a multicast address, not a phone's MAC")
    return value


def format_mac(mac: str) -> str:
    return ":".join(mac[i : i + 2] for i in range(0, 12, 2)).upper()


def validate_vendor(vendor: str) -> str:
    vendor = (vendor or "").strip().lower()
    if vendor not in VENDORS:
        raise AppError(422, "phone.invalid_vendor", f"Vendor: one of {', '.join(VENDORS)}")
    return vendor


def validate_model(model: str) -> str:
    model = " ".join((model or "").split())
    if model and not _MODEL.match(model):
        raise AppError(
            422, "phone.invalid_model", "Model: up to 32 letters, digits, spaces and . _ + -"
        )
    return model


def validate_label(label: str) -> str:
    label = " ".join((label or "").split())
    if len(label) > 64 or any(c in _FORBIDDEN_LABEL_CHARS for c in label):
        raise AppError(422, "phone.invalid_label", 'Label: up to 64 characters, without " < > ; \\')
    return label


def validate_firmware(firmware: str) -> str:
    firmware = (firmware or "").strip()
    if firmware and not _FIRMWARE.match(firmware):
        raise AppError(
            422,
            "phone.invalid_firmware",
            "Firmware: the load name without extension, e.g. SIP41.9-4-2SR3-1S",
        )
    return firmware


def max_accounts(vendor: str, model: str) -> int:
    return next((n for v, m, n in ACCOUNTS if v == vendor and m.search(model or "")), 1)


def check_accounts(vendor: str, model: str, numbers: Sequence[str | None]) -> None:
    """Accounts by position: no extension twice, and no more than the model has."""
    used = [n for n in numbers if n]
    if len(set(used)) != len(used):
        raise AppError(422, "phone.extension_twice", "An extension can be on a phone only once")
    most = max_accounts(vendor, model)
    if any(numbers[most:]):
        raise AppError(
            422,
            "phone.too_many_accounts",
            f"This model can have {most} extension(s). Remove the others first",
        )


def more_extensions(numbers: Sequence[str | None]) -> str:
    """Accounts from the second on, for the CSV file: "1002 1003"; "-" = not in use."""
    return " ".join(n or "-" for n in numbers[1:])


def split_more(text: str) -> list[str | None]:
    return [None if n == "-" else n for n in re.split(r"[\s;]+", text.strip()) if n]


async def check_extension(
    db: AsyncSession, number: str | None, *, mac: str | None = None
) -> str | None:
    """The extension must exist and have no other phone. ``mac`` = the phone being saved."""
    number = (number or "").strip() or None
    if number is None:
        return None
    if await db.scalar(select(Extension.id).where(Extension.number == number)) is None:
        raise AppError(422, "phone.unknown_extension", f"Extension {number} does not exist")
    other = await phone_of_extension(db, number)
    if other is not None and other != mac:
        raise AppError(
            409,
            "phone.extension_taken",
            f"Extension {number} already has phone {format_mac(other)}",
        )
    return number


async def phone_of_extension(db: AsyncSession, number: str) -> str | None:
    """The MAC of the phone assigned to an extension, if any."""
    return await db.scalar(
        select(Phone.mac).join(Phone.accounts).where(PhoneAccount.extension == number)
    )


def provision_link(server: str, port: int, token: str, vendor: str) -> str:
    """The base link to enter on the phone; its settings file repeats it. Grandstream phones put
    a "/" between the link and the file name themselves, the others need it in the link."""
    return f"http://{server}:{port}/p/{token}" + ("" if vendor == "grandstream" else "/")


async def provision_base_url(
    db: AsyncSession, settings: Settings, token: str, vendor: str
) -> str | None:
    server = await networks.pbx_address(db, settings)
    return provision_link(server, settings.prov_port, token, vendor) if server else None


def off_accounts(phone: Phone) -> tuple[int, ...]:
    """Positions RaushPBX once gave the phone and that are not in use any more."""
    used = {a.position for a in phone.accounts}
    return tuple(sorted(set(phone.prov_given_accounts or []) - used))


async def phone_settings(
    db: AsyncSession, settings: Settings, box: SecretBox, phone: Phone
) -> phone_config.PhoneSettings:
    """Everything a phone's settings file needs. Raises AppError when it cannot be made."""
    rows = await db.scalars(select(Extension).where(Extension.number.in_(phone.numbers)))
    found = {e.number: e for e in rows}
    accounts = [
        phone_config.Account(
            position=position,
            number=ext.number,
            display_name=ext.display_name,
            password=box.decrypt(ext.secret_enc),
            voicemail=ext.voicemail,
        )
        for position, number in enumerate(phone.by_position, start=1)
        if number and (ext := found.get(number)) is not None
    ]
    if not accounts:
        raise AppError(409, "phone.no_extension", "This phone has no extension")
    server = await networks.pbx_address(db, settings)
    if server is None:
        raise AppError(
            503, "phone.no_server_address", "The PBX address on the phone LAN is not known"
        )
    token = box.decrypt(phone.prov_token_enc) if phone.prov_token_enc else None
    web = web_password.current(phone, await web_password.default(db))
    return phone_config.PhoneSettings(
        mac=phone.mac,
        model=phone.model,
        firmware=phone.firmware,
        accounts=tuple(accounts),
        off=off_accounts(phone),
        server=server,
        timezone=phone_config.phone_timezone(await call_settings.pbx_timezone(db)),
        web_password=box.decrypt(web.password_enc) if web else None,
        web_password_set_at=web.set_at if web else None,
        provision_url=(
            provision_link(server, settings.prov_port, token, phone.vendor) if token else None
        ),
    )
