"""Provisioning server helpers (no database)."""

from rpbx import provisioning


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
