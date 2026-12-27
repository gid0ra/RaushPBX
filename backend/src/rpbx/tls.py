"""The panel's certificate for HTTPS on the LAN (RPBX_PANEL_HTTPS=on).

Made on the device: a small certificate authority (CA) and with it the panel's certificate. Name
constraints limit the CA to the device's own name and addresses, so its key is worth nothing for
any other site.

    <tls_dir>/ca/ca.pem, ca.key     only for rpbx_api
    <tls_dir>/server/panel.pem      key and certificates, read by rpbx_web

rpbx_web notices a new panel.pem by itself.
"""

import asyncio
import datetime as dt
import ipaddress
import logging
import os
import re
import socket
import tempfile
from dataclasses import dataclass
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from rpbx import networks, phone_config
from rpbx.config import Settings

log = logging.getLogger(__name__)

CA_DAYS = 3650
PANEL_DAYS = 397  # browsers accept no more from most authorities
RENEW_DAYS = 30
FALLBACK_NAME = "raushpbx"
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
    found = [phone_config.lan_address([n]) for n in lists]
    unique = dict.fromkeys(ipaddress.IPv4Address(a) for a in found if a)
    return Identity(device_name(socket.gethostname()), tuple(unique))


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


def _still_good(path: Path, ca: x509.Certificate, now: dt.datetime) -> bool:
    try:
        cert = x509.load_pem_x509_certificates(path.read_bytes())[0]
        cert.verify_directly_issued_by(ca)
    except Exception:  # missing, damaged or from another CA: make a new one
        return False
    return cert.not_valid_after_utc - now > dt.timedelta(days=RENEW_DAYS)


def ensure(folder: Path, who: Identity, now: dt.datetime | None = None) -> bool:
    """Make what is missing or about to expire; True when the panel's certificate is new."""
    now = now or dt.datetime.now(dt.UTC)
    pair = _load_ca(folder)
    if pair is None or pair[0].not_valid_after_utc - now < dt.timedelta(days=RENEW_DAYS):
        pair = make_ca(who, now)
        pem = pair[0].public_bytes(serialization.Encoding.PEM)
        _write(folder / "ca" / "ca.key", _key_pem(pair[1]), 0o600)
        _write(folder / "ca" / "ca.pem", pem, 0o640)
        log.info("panel certificate: new authority for %s", who)
    panel = folder / "server" / "panel.pem"
    if _still_good(panel, pair[0], now):
        return False
    _write(panel, make_panel_pem(who, *pair, now), 0o640)
    log.info("panel certificate: made for %s", who)
    return True


async def certificate_loop(
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    retry: float = 10.0,
    interval: float = 3600.0,
) -> None:
    """Make the certificate at start-up and renew it in time (runs in the API)."""
    while True:
        wait = interval
        try:
            async with sessionmaker() as db:
                who = await identity(db, settings)
            await asyncio.to_thread(ensure, Path(settings.tls_dir), who)
        except (SQLAlchemyError, OSError, ValueError) as exc:
            log.error("panel certificate: %s (run deploy/prepare-host.sh once?)", exc)
            wait = retry
        await asyncio.sleep(wait)
