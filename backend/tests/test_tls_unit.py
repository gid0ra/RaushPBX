"""The panel's certificate: checked with OpenSSL the way a browser would."""

import contextlib
import datetime as dt
import ipaddress
import ssl
import stat
import sys

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from rpbx import tls
from rpbx.errors import AppError

ADDRESS = ipaddress.IPv4Address("192.0.2.10")
OTHER = ipaddress.IPv4Address("192.0.2.99")
WHO = tls.Identity("pbx.example.test", (ADDRESS,))
NOW = dt.datetime.now(dt.UTC)


def handshake(folder, host, panel=None):
    """Connect to ``host`` trusting only the CA in ``folder``; raises when it is refused."""
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(panel or folder / "server" / "panel.pem")
    client = ssl.create_default_context(cafile=str(folder / "ca" / "ca.pem"))
    a, b = ssl.MemoryBIO(), ssl.MemoryBIO()
    ends = [
        client.wrap_bio(a, b, server_hostname=str(host)),
        server.wrap_bio(b, a, server_side=True),
    ]
    for _ in range(5):
        for end in ends:
            with contextlib.suppress(ssl.SSLWantReadError):
                end.do_handshake()


def test_name_and_address_are_accepted(tmp_path):
    assert tls.refresh(tmp_path, WHO) is True
    handshake(tmp_path, WHO.name)
    handshake(tmp_path, ADDRESS)
    for other in (OTHER, "example.test", "bank.example"):
        with pytest.raises(ssl.SSLCertVerificationError):
            handshake(tmp_path, other)


@pytest.mark.parametrize(
    ("who", "forged"),
    [
        (WHO, tls.Identity("bank.example", (ADDRESS,))),
        (WHO, tls.Identity(WHO.name, (OTHER,))),
        (tls.Identity(WHO.name, ()), tls.Identity(WHO.name, (ADDRESS,))),
    ],
)
def test_the_ca_is_worth_nothing_for_other_names(tmp_path, who, forged):
    tls.refresh(tmp_path, who)
    ca = tls._load_ca(tmp_path)
    panel = tmp_path / "forged.pem"
    panel.write_bytes(tls.make_panel_pem(forged, *ca, NOW))
    host = forged.addresses[0] if forged.name == who.name else forged.name
    with pytest.raises(ssl.SSLCertVerificationError, match=r"permitted|excluded"):
        handshake(tmp_path, host, panel)


def test_nothing_changes_until_it_is_time(tmp_path):
    tls.refresh(tmp_path, WHO)
    ca, panel = tmp_path / "ca" / "ca.pem", tmp_path / "server" / "panel.pem"
    first = (ca.read_bytes(), panel.read_bytes())
    assert tls.refresh(tmp_path, WHO) is False
    assert (ca.read_bytes(), panel.read_bytes()) == first
    # Shortly before the end: a new certificate from the same CA.
    later = NOW + dt.timedelta(days=tls.PANEL_DAYS - tls.RENEW_DAYS + 1)
    assert tls.refresh(tmp_path, WHO, now=later) is True
    assert ca.read_bytes() == first[0] and panel.read_bytes() != first[1]
    cert = x509.load_pem_x509_certificates(panel.read_bytes())[0]
    assert cert.not_valid_after_utc > later + dt.timedelta(days=300)


def test_a_damaged_certificate_is_made_again(tmp_path):
    tls.refresh(tmp_path, WHO)
    (tmp_path / "server" / "panel.pem").write_text("damaged")
    assert tls.refresh(tmp_path, WHO) is True
    handshake(tmp_path, WHO.name)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX modes")
def test_keys_are_not_readable_by_others(tmp_path):
    tls.refresh(tmp_path, WHO)
    mode = lambda p: stat.S_IMODE((tmp_path / p).stat().st_mode)  # noqa: E731
    assert mode("ca/ca.key") == 0o600
    assert mode("server/panel.pem") == 0o640


@pytest.mark.parametrize(
    ("hostname", "name"),
    [
        ("PBX-1", "pbx-1"),
        ("pbx.example.test.", "pbx.example.test"),
        ("bad_name", "raushpbx"),
        ("", "raushpbx"),
        ("-x", "raushpbx"),
        ("a" * 70, "raushpbx"),
    ],
)
def test_device_name(hostname, name):
    assert tls.device_name(hostname) == name


# ---------------------------------------------------------------------- changes of the device
MOVED = tls.Identity(WHO.name, (OTHER,))


def files(folder):
    return (folder / "ca" / "ca.pem").read_bytes(), (folder / "server" / "panel.pem").read_bytes()


def test_address_change_during_setup_makes_a_new_ca(tmp_path):
    tls.refresh(tmp_path, WHO, keep_ca=False)
    old_ca, _ = files(tmp_path)
    assert tls.refresh(tmp_path, MOVED, keep_ca=False) is True
    assert files(tmp_path)[0] != old_ca
    handshake(tmp_path, OTHER)
    assert tls.status(tmp_path, MOVED).problems == []


def test_address_change_later_keeps_the_ca(tmp_path):
    both = tls.Identity(WHO.name, (ADDRESS, ipaddress.IPv4Address("198.51.100.10")))
    tls.refresh(tmp_path, both)
    ca, _ = files(tmp_path)
    now = tls.Identity(WHO.name, (OTHER, both.addresses[1]))
    assert tls.refresh(tmp_path, now) is True
    assert files(tmp_path)[0] == ca
    handshake(tmp_path, WHO.name)  # no warning by name
    handshake(tmp_path, both.addresses[1])  # nor by the address that stayed
    for gone in (ADDRESS, OTHER):
        with pytest.raises(ssl.SSLCertVerificationError):
            handshake(tmp_path, gone)
    assert tls.status(tmp_path, now).problems == ["address_changed"]
    assert tls.refresh(tmp_path, now) is False
    # The admin accepts the new CA: the old key is gone.
    key = (tmp_path / "ca" / "ca.key").read_bytes()
    assert tls.refresh(tmp_path, now, new_ca=True) is True
    assert files(tmp_path)[0] != ca and (tmp_path / "ca" / "ca.key").read_bytes() != key
    handshake(tmp_path, OTHER)
    assert tls.status(tmp_path, now).problems == []


def test_name_change(tmp_path):
    tls.refresh(tmp_path, WHO)
    renamed = tls.Identity("new-name", WHO.addresses)
    tls.refresh(tmp_path, renamed)
    handshake(tmp_path, ADDRESS)
    assert tls.status(tmp_path, renamed).problems == ["name_changed"]
    tls.refresh(tmp_path, renamed, new_ca=True)
    handshake(tmp_path, "new-name")


@pytest.mark.parametrize("keep_ca", [True, False])
def test_network_not_up_yet_changes_nothing(tmp_path, keep_ca):
    tls.refresh(tmp_path, WHO)
    before = files(tmp_path)
    assert tls.refresh(tmp_path, tls.Identity(WHO.name, ()), keep_ca=keep_ca) is False
    assert files(tmp_path) == before


# ---------------------------------------------------------------------- own certificate
def own_pair(folder, who=WHO, now=NOW):
    """A certificate from somebody else's CA: (certificate chain, key)."""
    ca, ca_key = tls.make_ca(who, now)
    pem = tls.make_panel_pem(who, ca, ca_key, now).decode()
    end = "-----END PRIVATE KEY-----\n"
    key, chain = pem.split(end)
    return chain, key + end


def test_own_certificate_is_never_replaced(tmp_path):
    tls.refresh(tmp_path, WHO)
    chain, key = own_pair(tmp_path)
    tls.store_own(tmp_path, tls.check_own(chain, key, tmp_path))
    assert tls.refresh(tmp_path, WHO) is True
    used = files(tmp_path)[1]
    status = tls.status(tmp_path, WHO)
    assert status.own and status.problems == [] and status.ca_fingerprint is None
    for keep in (True, False):
        assert tls.refresh(tmp_path, MOVED, keep_ca=keep) is False
    assert files(tmp_path)[1] == used
    assert tls.status(tmp_path, MOVED).problems == ["own_address"]
    soon = NOW + dt.timedelta(days=tls.PANEL_DAYS - 5)
    assert tls.refresh(tmp_path, WHO, now=soon) is False
    assert tls.status(tmp_path, WHO, soon).problems == ["own_expires"]
    late = NOW + dt.timedelta(days=tls.PANEL_DAYS + 5)
    assert tls.status(tmp_path, WHO, late).problems == ["own_expired"]
    tls.store_own(tmp_path, None)
    assert tls.refresh(tmp_path, WHO) is True
    handshake(tmp_path, WHO.name)


def _pem(key, encryption=None):
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        encryption or serialization.NoEncryption(),
    ).decode()


def test_bad_own_certificates(tmp_path):
    chain, key = own_pair(tmp_path)
    _, other_key = own_pair(tmp_path)
    old_chain, old_key = own_pair(tmp_path, now=NOW - dt.timedelta(days=900))
    private = serialization.load_pem_private_key(key.encode(), None)
    locked = _pem(private, serialization.BestAvailableEncryption(b"secret"))
    weak = _pem(rsa.generate_private_key(65537, 1024))  # noqa: S505
    for certificate, private_key, code in [
        ("nonsense", key, "invalid"),
        (chain, "nonsense", "invalid_key"),
        (chain, weak, "invalid_key"),
        (chain, locked, "key_encrypted"),
        (chain, other_key, "key_mismatch"),
        (old_chain, old_key, "not_valid_now"),
    ]:
        with pytest.raises(AppError) as error:
            tls.check_own(certificate, private_key, tmp_path)
        assert error.value.code == f"certificate.{code}"
    assert not list(tmp_path.iterdir())
