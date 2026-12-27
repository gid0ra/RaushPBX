"""The panel's certificate: checked with OpenSSL the way a browser would."""

import contextlib
import datetime as dt
import ipaddress
import ssl
import stat
import sys

import pytest
from cryptography import x509

from rpbx import tls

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
    assert tls.ensure(tmp_path, WHO) is True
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
    tls.ensure(tmp_path, who)
    ca = tls._load_ca(tmp_path)
    panel = tmp_path / "forged.pem"
    panel.write_bytes(tls.make_panel_pem(forged, *ca, NOW))
    host = forged.addresses[0] if forged.name == who.name else forged.name
    with pytest.raises(ssl.SSLCertVerificationError, match=r"permitted|excluded"):
        handshake(tmp_path, host, panel)


def test_nothing_changes_until_it_is_time(tmp_path):
    tls.ensure(tmp_path, WHO)
    ca, panel = tmp_path / "ca" / "ca.pem", tmp_path / "server" / "panel.pem"
    first = (ca.read_bytes(), panel.read_bytes())
    assert tls.ensure(tmp_path, WHO) is False
    assert (ca.read_bytes(), panel.read_bytes()) == first
    # Shortly before the end: a new certificate from the same CA.
    later = NOW + dt.timedelta(days=tls.PANEL_DAYS - tls.RENEW_DAYS + 1)
    assert tls.ensure(tmp_path, WHO, later) is True
    assert ca.read_bytes() == first[0] and panel.read_bytes() != first[1]
    cert = x509.load_pem_x509_certificates(panel.read_bytes())[0]
    assert cert.not_valid_after_utc > later + dt.timedelta(days=300)


def test_a_damaged_certificate_is_made_again(tmp_path):
    tls.ensure(tmp_path, WHO)
    (tmp_path / "server" / "panel.pem").write_text("damaged")
    assert tls.ensure(tmp_path, WHO) is True
    handshake(tmp_path, WHO.name)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX modes")
def test_keys_are_not_readable_by_others(tmp_path):
    tls.ensure(tmp_path, WHO)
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
