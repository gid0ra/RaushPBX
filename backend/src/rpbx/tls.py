"""The panel's certificate for HTTPS on the LAN (RPBX_PANEL_HTTPS=on).

Made on the device: a small certificate authority (CA) and with it the panel's certificate. Name
constraints limit the CA to the device's own name and addresses, so its key is worth nothing for
any other site.

    <tls_dir>/ca/ca.pem, ca.key     only for rpbx_api
    <tls_dir>/own.pem               the admin's own certificate, when there is one
    <tls_dir>/server/panel.pem      key and certificates in use, read by rpbx_web

rpbx_web notices a new panel.pem by itself.

When the device's address or name changes, the constraints no longer fit. While the device is
being set up (no admin yet) a new CA is made at once. Later that would break the trust that people
have already given to the CA, so the CA stays: the certificate keeps the CA's name and those of the
device's addresses that the CA allows, and the panel offers the admin a new CA.
An own certificate is never replaced, only warned about.
"""

import asyncio
import datetime as dt
import ipaddress
import logging
import os
import re
import socket
import ssl
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from rpbx import networks, phone_config
from rpbx.config import Settings
from rpbx.errors import AppError
from rpbx.models import Role, User

log = logging.getLogger(__name__)

CA_DAYS = 3650
PANEL_DAYS = 397  # browsers accept no more from most authorities
RENEW_DAYS = 30
FALLBACK_NAME = "raushpbx"
MAX_PEM = 64 * 1024
_LABEL = r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?"
_NAME = re.compile(rf"{_LABEL}(\.{_LABEL})*")


@dataclass(frozen=True)
class Identity:
    """What the certificate is for."""

    name: str
    addresses: tuple[ipaddress.IPv4Address, ...]


def device_name(hostname: str) -> str:
    name = hostname.strip().lower().rstrip(".")
    return name if len(name) <= 64 and _NAME.fullmatch(name) else FALLBACK_NAME


async def identity(db: AsyncSession, settings: Settings) -> Identity:
    """The device's name and its own addresses in the management and phone networks."""
    lists = [
        *await networks.confirmed_management_networks(db, settings),
        *await networks.phone_networks(db, settings),
    ]
    found = [settings.pbx_address, *(phone_config.lan_address([n]) for n in lists)]
    unique = dict.fromkeys(ipaddress.IPv4Address(a) for a in found if a)
    return Identity(device_name(socket.gethostname()), tuple(unique))


async def set_up(db: AsyncSession) -> bool:
    """Whether the device is in use: an admin exists."""
    return await db.scalar(select(User.id).where(User.role == Role.admin).limit(1)) is not None


# ---------------------------------------------------------------------- certificates
def _key_pem(key: ec.EllipticCurvePrivateKey) -> bytes:
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )


def _builder(subject: x509.Name, issuer: x509.Name, public_key, days: int, now: dt.datetime):
    return (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(public_key)
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(hours=1))  # clocks differ a little
        .not_valid_after(now + dt.timedelta(days=days))
    )


def _constraints(who: Identity) -> x509.NameConstraints:
    permitted: list[x509.GeneralName] = [x509.DNSName(who.name)]
    permitted += [x509.IPAddress(ipaddress.IPv4Network(a)) for a in who.addresses]
    if who.addresses:
        return x509.NameConstraints(permitted, None)
    # A kind of name that is not mentioned would be free: without addresses, exclude them all.
    every = [x509.IPAddress(ipaddress.ip_network(n)) for n in ("0.0.0.0/0", "::/0")]
    return x509.NameConstraints(permitted, every)


def make_ca(who: Identity, now: dt.datetime) -> tuple[x509.Certificate, ec.EllipticCurvePrivateKey]:
    key = ec.generate_private_key(ec.SECP256R1())
    # The number tells apart the authorities of two devices (or of one device over time).
    title = f"RaushPBX {who.name} {os.urandom(4).hex()}"
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, title[:64])])
    ski = x509.SubjectKeyIdentifier.from_public_key(key.public_key())
    cert = (
        _builder(name, name, key.public_key(), CA_DAYS, now)
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(_constraints(who), critical=True)
        .add_extension(_usage(cert_sign=True), critical=True)
        .add_extension(ski, critical=False)
        .sign(key, hashes.SHA256())
    )
    return cert, key


def _usage(*, cert_sign: bool) -> x509.KeyUsage:
    return x509.KeyUsage(
        digital_signature=not cert_sign,
        key_cert_sign=cert_sign,
        crl_sign=cert_sign,
        content_commitment=False,
        key_encipherment=False,
        data_encipherment=False,
        key_agreement=False,
        encipher_only=False,
        decipher_only=False,
    )


def make_panel_pem(
    who: Identity, ca: x509.Certificate, ca_key: ec.EllipticCurvePrivateKey, now: dt.datetime
) -> bytes:
    """Key, certificate and CA certificate in one file, so that nginx never sees a mixed pair."""
    key = ec.generate_private_key(ec.SECP256R1())
    names: list[x509.GeneralName] = [x509.DNSName(who.name)]
    names += [x509.IPAddress(a) for a in who.addresses]
    days = min(PANEL_DAYS, (ca.not_valid_after_utc - now).days)
    cert = (
        _builder(
            x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, who.name)]),
            ca.subject,
            key.public_key(),
            days,
            now,
        )
        .add_extension(x509.SubjectAlternativeName(names), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(_usage(cert_sign=False), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False
        )
        .sign(ca_key, hashes.SHA256())
    )
    pem = serialization.Encoding.PEM
    return _key_pem(key) + cert.public_bytes(pem) + ca.public_bytes(pem)


# ---------------------------------------------------------------------- files
def _write(path: Path, data: bytes, mode: int) -> None:
    """All or nothing, and never readable by others, not even for a moment."""
    path.parent.mkdir(mode=0o750, exist_ok=True)
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=".new-")
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        os.chmod(name, mode)
        os.replace(name, path)
    except BaseException:
        os.unlink(name)
        raise


def _load_ca(folder: Path) -> tuple[x509.Certificate, ec.EllipticCurvePrivateKey] | None:
    try:
        data = (folder / "ca" / "ca.pem").read_bytes()
        key_data = (folder / "ca" / "ca.key").read_bytes()
    except FileNotFoundError:
        return None
    cert = x509.load_pem_x509_certificate(data)
    key = serialization.load_pem_private_key(key_data, password=None)
    if not isinstance(key, ec.EllipticCurvePrivateKey) or key.public_key() != cert.public_key():
        raise ValueError("the CA certificate and its key do not belong together")
    return cert, key


def _scope(ca: x509.Certificate) -> Identity:
    """The name and addresses the CA may sign for."""
    names = ca.extensions.get_extension_for_class(x509.NameConstraints).value.permitted_subtrees
    dns = [n.value for n in names or [] if isinstance(n, x509.DNSName)]
    ips = [n.value.network_address for n in names or [] if isinstance(n, x509.IPAddress)]
    return Identity(dns[0], tuple(ips))


def _names(cert: x509.Certificate) -> tuple[list[str], list[ipaddress.IPv4Address]]:
    try:
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except x509.ExtensionNotFound:
        return [], []
    return san.get_values_for_type(x509.DNSName), san.get_values_for_type(x509.IPAddress)


def _panel_certificate(folder: Path) -> x509.Certificate | None:
    try:
        return x509.load_pem_x509_certificates((folder / "server" / "panel.pem").read_bytes())[0]
    except (OSError, ValueError):  # missing or damaged
        return None


def _covers(scope: Identity, who: Identity) -> bool:
    return who.name == scope.name and set(who.addresses) <= set(scope.addresses)


def _issued_by(cert: x509.Certificate, ca: x509.Certificate) -> bool:
    try:
        cert.verify_directly_issued_by(ca)
    except Exception:  # another issuer, or a signature that does not fit
        return False
    return True


def _expires_soon(cert: x509.Certificate, now: dt.datetime) -> bool:
    return cert.not_valid_after_utc - now < dt.timedelta(days=RENEW_DAYS)


_lock = threading.Lock()  # the loop and the panel's requests change the files one at a time


def refresh(
    folder: Path,
    who: Identity,
    *,
    keep_ca: bool = True,
    new_ca: bool = False,
    now: dt.datetime | None = None,
) -> bool:
    """Bring the files in line with the device; True when the certificate in use is new.

    ``keep_ca``: the device is in use, so its CA stays when the address or name changes.
    ``new_ca``: the admin asked for a new one. The old key is overwritten."""
    with _lock:
        return _refresh(folder, who, keep_ca, new_ca, now or dt.datetime.now(dt.UTC))


def _refresh(folder: Path, who: Identity, keep_ca: bool, new_ca: bool, now: dt.datetime) -> bool:
    pair = _load_ca(folder)
    # Without any address the network is only not up yet: nothing to conclude from that.
    moved = pair is not None and bool(who.addresses) and not _covers(_scope(pair[0]), who)
    if pair is None or new_ca or _expires_soon(pair[0], now) or (moved and not keep_ca):
        pair = make_ca(who, now)
        # The key first: a certificate without its key would be worse than the other way round.
        _write(folder / "ca" / "ca.key", _key_pem(pair[1]), 0o600)
        _write(folder / "ca" / "ca.pem", pair[0].public_bytes(serialization.Encoding.PEM), 0o640)
        log.info("panel certificate: new authority for %s", who)
    ca, ca_key = pair

    panel = folder / "server" / "panel.pem"
    own = folder / "own.pem"
    if own.exists():
        data = own.read_bytes()
        if panel.exists() and panel.read_bytes() == data:
            return False
        _write(panel, data, 0o640)
        return True

    scope = _scope(ca)
    wanted = Identity(scope.name, tuple(a for a in who.addresses if a in scope.addresses))
    current = _panel_certificate(folder)
    if current is not None and _issued_by(current, ca) and not _expires_soon(current, now):
        names, addresses = _names(current)
        if not who.addresses or (names, set(addresses)) == ([wanted.name], set(wanted.addresses)):
            return False
    _write(panel, make_panel_pem(wanted, ca, ca_key, now), 0o640)
    log.info("panel certificate: made for %s", wanted)
    return True


# ---------------------------------------------------------------------- own certificate
def _invalid(code: str, message: str) -> AppError:
    return AppError(422, f"certificate.{code}", message)


def check_own(certificate: str, key: str, folder: Path, now: dt.datetime | None = None) -> bytes:
    """Check an uploaded certificate and key; returns them as one file, the certificate first in
    its chain."""
    now = now or dt.datetime.now(dt.UTC)
    try:
        chain = x509.load_pem_x509_certificates(certificate.encode())
    except ValueError:
        raise _invalid("invalid", "Not a certificate in PEM format") from None
    try:
        private = serialization.load_pem_private_key(key.encode(), password=None)
    except TypeError:
        raise _invalid("key_encrypted", "The key is protected with a pass phrase") from None
    except Exception:  # never repeat anything of the key
        raise _invalid("invalid_key", "Not a private key in PEM format") from None
    strong = isinstance(private, ec.EllipticCurvePrivateKey) or (
        isinstance(private, rsa.RSAPrivateKey) and private.key_size >= 2048
    )
    if not strong:
        raise _invalid("invalid_key", "An EC key or an RSA key of 2048 bits or more is needed")
    mine = [c for c in chain if c.public_key() == private.public_key()]
    if not mine:
        raise _invalid("key_mismatch", "The key does not belong to the certificate")
    cert = mine[0]
    if not cert.not_valid_before_utc <= now < cert.not_valid_after_utc:
        raise _invalid("not_valid_now", "The certificate is expired or not valid yet")
    if not any(_names(cert)):
        raise _invalid("no_names", "The certificate has no name or address (SAN)")
    pem = serialization.Encoding.PEM
    data = _key_pem(private) + b"".join(
        c.public_bytes(pem) for c in [cert, *(c for c in chain if c != cert)]
    )
    # The last word has OpenSSL, as in the web server.
    with tempfile.TemporaryDirectory(dir=folder, prefix=".check-") as private_folder:
        file = Path(private_folder, "own.pem")
        file.write_bytes(data)
        try:
            ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(file)
        except (ssl.SSLError, OSError):
            raise _invalid("invalid", "OpenSSL does not accept the certificate") from None
    return data


def store_own(folder: Path, data: bytes | None) -> None:
    """Keep an own certificate, or with None forget it; ``refresh`` puts it in use."""
    with _lock:
        if data is None:
            (folder / "own.pem").unlink(missing_ok=True)
        else:
            _write(folder / "own.pem", data, 0o600)


# ---------------------------------------------------------------------- status
@dataclass(frozen=True)
class Status:
    own: bool
    names: list[str]
    addresses: list[str]
    not_after: dt.datetime
    fingerprint: str
    ca_fingerprint: str | None
    problems: list[str]


def _fingerprint(cert: x509.Certificate) -> str:
    return cert.fingerprint(hashes.SHA256()).hex(":").upper()


def status(folder: Path, who: Identity, now: dt.datetime | None = None) -> Status | None:
    """What is in use and what the admin should know; None while there is no certificate."""
    now = now or dt.datetime.now(dt.UTC)
    cert, pair = _panel_certificate(folder), _load_ca(folder)
    if cert is None or pair is None:
        return None
    own = (folder / "own.pem").exists()
    names, addresses = _names(cert)
    problems = []
    if own:
        if cert.not_valid_after_utc <= now:
            problems.append("own_expired")
        elif _expires_soon(cert, now):
            problems.append("own_expires")
        # A certificate by name only says nothing about addresses.
        if addresses and not set(who.addresses) <= set(addresses):
            problems.append("own_address")
    else:
        scope = _scope(pair[0])
        if not set(who.addresses) <= set(scope.addresses):
            problems.append("address_changed")
        if who.name != scope.name:
            problems.append("name_changed")
    return Status(
        own=own,
        names=names,
        addresses=[str(a) for a in addresses],
        not_after=cert.not_valid_after_utc,
        fingerprint=_fingerprint(cert),
        ca_fingerprint=None if own else _fingerprint(pair[0]),
        problems=problems,
    )


async def certificate_loop(
    sessionmaker: async_sessionmaker[AsyncSession], settings: Settings, interval: float = 10.0
) -> None:
    """Keep the certificate in line with the device (runs in the API)."""
    folder, last = Path(settings.tls_dir), ""
    while True:
        try:
            async with sessionmaker() as db:
                who, keep = await identity(db, settings), await set_up(db)
            await asyncio.to_thread(refresh, folder, who, keep_ca=keep)
            last = ""
        except (SQLAlchemyError, OSError, ValueError) as exc:
            if str(exc) != last:  # once, not every few seconds
                last = str(exc)
                log.error("panel certificate: %s (run deploy/prepare-host.sh once?)", exc)
        await asyncio.sleep(interval)
