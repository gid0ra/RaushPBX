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
