"""Provisioning server helpers (no database)."""

import re
from pathlib import Path

from rpbx import phones, provisioning, refusals, tftp


def test_token():
    token = provisioning.new_token()
    assert provisioning.TOKEN_RE.match(token)
    assert provisioning.new_token() != token
    assert len(provisioning.token_hash(token)) == 64


def test_accepted_files():
    assert provisioning.accepted_files("yealink", "001565abcdef") >= {
        "001565abcdef.cfg",
        "001565ABCDEF.cfg",
    }
    assert "cfgc074ad000001" in provisioning.accepted_files("grandstream", "c074ad000001")
    assert provisioning.accepted_files("cisco-mpp", "f4cfe2000001") >= {"f4cfe2000001.xml"}


def test_user_agent_macs():
    assert provisioning.user_agent_macs("Yealink SIP-T54W 96.86.0.100 00:15:65:ab:cd:ef") == {
        "001565abcdef"
    }
    assert provisioning.user_agent_macs(
        "Grandstream Model HW GRP2614 SW 1.0 DevId c074ad000001"
    ) == {"c074ad000001"}
    assert provisioning.user_agent_macs("Cisco-CP-8841-3PCC/12.0.1 (f4cfe2000001)") == {
        "f4cfe2000001"
    }
    assert provisioning.user_agent_macs("curl/8.0") == set()
    # Longer hex runs (serial numbers, hashes) are not MAC addresses.
    assert provisioning.user_agent_macs("build 0123456789abcdef") == set()


def test_linphone_xml_escapes_values():
    import xml.etree.ElementTree as ET  # our own output

    from rpbx import softphone

    text = softphone.linphone_xml("192.0.2.10", "1001", "Desk & <1>", "p&ss<")
    root = ET.fromstring(text)  # noqa: S314
    ns = "{http://www.linphone.org/xsds/lpconfig.xsd}"
    entries = {e.get("name"): e.text for e in root.iter(f"{ns}entry")}
    assert entries["passwd"] == "p&ss<"
    assert entries["username"] == "1001"
    assert entries["reg_proxy"] == "<sip:192.0.2.10:5060;transport=udp>"
    assert entries["reg_identity"] == '"Desk & <1>" <sip:1001@192.0.2.10:5060>'
    assert softphone.qr_data_uri("http://192.0.2.10:8485/s/x/linphone.xml").startswith(
        "data:image/svg+xml"
    )


def test_link_ends_as_each_phone_needs_it():
    token = "A" * 32
    link = f"http://192.0.2.10:8485/p/{token}"
    assert phones.provision_link("192.0.2.10", 8485, token, "grandstream") == link
    for vendor in ("yealink", "cisco-mpp", "generic"):
        assert phones.provision_link("192.0.2.10", 8485, token, vendor) == link + "/"


def test_refused_paths_hide_the_token():
    token = provisioning.new_token()
    for path in (
        f"/p/{token}/001565abcdef.cfg",
        f"/p/{token}//a/b",
        f"//p//{token}/x",
        f"/s/{token}/linphone.xml",
        f"/{token}",
        f"/x/{token}.cfg",
        f"/p/{token[:12]}/x",
        f"/p/{token}extra",
    ):
        hidden = refusals.hidden_path(path)
        assert token[:12] not in hidden and "<token>" in hidden, path
    assert refusals.hidden_path("/p/abc/001565abcdef.cfg") == "/p/<token>/001565abcdef.cfg"
    assert refusals.hidden_path("/y000000000000.cfg") == "/y000000000000.cfg"
    assert len(refusals.hidden_path("/a." * 500)) == refusals.MAX_PATH


def test_refusals_are_reported_with_a_limit():
    limit = refusals.RefusalLimit("test")
    assert limit.allows("a", "192.0.2.1", "closed", 0)
    assert not limit.allows("a", "192.0.2.1", "closed", 59)
    assert limit.allows("a", "192.0.2.1", "not_found", 59)  # another reason
    assert limit.allows("a", "192.0.2.1", "closed", 61)
    # Ever new names or addresses do not fill the log either.
    limit = refusals.RefusalLimit("test")
    allowed = sum(limit.allows(f"f{i}", f"192.0.2.{i % 250}", "path", 1) for i in range(5000))
    assert allowed == refusals.PER_MINUTE == len(limit._seen)
    assert limit.allows("later", "192.0.2.1", "path", 62)


def test_every_reason_is_sorted():
    """A new reason to refuse a phone must be put into TELLING, or into the noise here."""
    noise = {"outside_networks", "too_many_requests", "other_path", "malformed", "no_firmware"}
    noise |= {"read_only", "octet_only", "not_found"}
    used = set()
    for module in (provisioning, tftp):
        source = Path(module.__file__).read_text(encoding="utf-8")
        used |= set(
            re.findall(
                r'(?:Refused\(|refuse\(request, [^"]*?|_refused\([^()]*?, )"([a-z_]+)"', source
            )
        )
    assert len(used) > 15 and used <= refusals.TELLING | noise, used - refusals.TELLING - noise
    # The settings of a phone (AppError of rpbx.phones) are refused after the link was right.
    assert {"phone.no_extension", "phone.no_server_address"} <= refusals.TELLING


def test_noise_does_not_hide_other_refusals(caplog):
    limit = refusals.RefusalLimit("test")
    many = [limit.allows(f"f{i}", "192.0.2.1", "unknown_link", 1) for i in range(100)]
    assert sum(many) == refusals.PER_ADDRESS
    assert limit.allows("f", "192.0.2.2", "unknown_link", 2)  # another address
    # Refused addresses are counted on their own.
    for i in range(1000):
        limit.allows(f"f{i}", f"198.51.100.{i % 250}", "outside_networks", 3)
    # Nor do writes over TFTP with ever new file names: one report for each address.
    assert sum(limit.allows(f"w{i}", "192.0.2.9", "read_only", 65) for i in range(50)) == 1
    assert limit.allows("f", "192.0.2.3", "other_mac", 65)
    limit.allows("f", "192.0.2.3", "other_mac", 70)
    left_out = [r.args[1] for r in caplog.records if "not logged" in r.message]
    assert len(left_out) == 2 and left_out[0] == 1 and sum(left_out) > 100
