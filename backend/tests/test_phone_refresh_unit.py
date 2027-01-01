"""Whose registration is it, what a NOTIFY may go to, and fingerprints of phone settings."""

import asyncio
from dataclasses import replace

import pytest

from rpbx import phone_refresh as pr
from rpbx.asterisk.ami import AmiClient
from rpbx.crypto import SecretBox
from rpbx.phone_config import Account

MAC = "001ebe123456"
BOX = SecretBox("k" * 40)


def contact(aor, ip, agent="", **more):
    return {
        "ObjectName": f"{aor};@{ip}",
        "Aor": "",
        "Uri": f"sip:{aor}@{ip}:5060",
        "UserAgent": agent,
        **more,
    }


@pytest.mark.parametrize(
    ("agent", "ip", "expected"),
    [
        ("Cisco-CP7940G/8.0", "192.0.2.50", True),
        ("CSCO/7", "192.0.2.50", True),
        ("Cisco-CP7940G/8.0", "192.0.2.51", False),  # the same model on another address
        ("Linphone/5.2", "192.0.2.50", False),  # the address now belongs to something else
        ("", "192.0.2.50", False),
        ("Cisco 00:1E:BE:12:34:56", "192.0.2.99", True),  # names its MAC: wherever it is
        ("Cisco 00:1E:BE:00:00:01", "192.0.2.50", False),
    ],
)
def test_only_this_phone(agent, ip, expected):
    event = contact("1001", ip, agent)
    assert pr.is_phone(event, MAC, "cisco-79xx", ["192.0.2.50"]) is expected
    found = pr.phone_contacts([event], ["1001"], MAC, "cisco-79xx", ["192.0.2.50"])
    assert found == ([event] if expected else [])
    assert pr.phone_contacts([event], ["1002"], MAC, "cisco-79xx", ["192.0.2.50"]) == []


def test_unknown_address_matches_nothing():
    event = {"ObjectName": "1001;@x", "Uri": "", "UserAgent": "Cisco-CP7940G/8.0"}
    assert not pr.is_phone(event, MAC, "cisco-79xx", [None])


@pytest.mark.parametrize(
    ("vendor", "model", "expected"),
    [
        ("cisco-79xx", "7940", True),
        ("cisco-79xx", "CP-7960G", True),
        ("cisco-79xx", "7962", False),
        ("cisco-79xx", "", False),
        ("grandstream", "GXP1625", False),
        ("yealink", "T54W", False),
        ("generic", "7940", False),
    ],
)
def test_button_only_where_the_maker_describes_it(vendor, model, expected):
    assert pr.can_notify(vendor, model) is expected


def test_fingerprint_shows_a_change_and_hides_the_password():
    account = Account(1, "1001", "Desk", "geheim-password", False)
    first = pr.mark(BOX, "192.0.2.10", [account], ())
    assert first == pr.mark(BOX, "192.0.2.10", [account], ()) and BOX.own_fingerprint(first)
    assert len(first) <= 80 and "geheim" not in first
    changed = [
        pr.mark(BOX, "192.0.2.11", [account], ()),
        pr.mark(BOX, "192.0.2.10", [replace(account, number="1002")], ()),
        pr.mark(BOX, "192.0.2.10", [replace(account, display_name="Desk 2")], ()),
        pr.mark(BOX, "192.0.2.10", [replace(account, password="other")], ()),
        pr.mark(BOX, "192.0.2.10", [replace(account, voicemail=True)], ()),
        pr.mark(BOX, "192.0.2.10", [replace(account, position=2)], ()),
        pr.mark(BOX, "192.0.2.10", [account, replace(account, position=2, number="1002")], ()),
        pr.mark(BOX, "192.0.2.10", [account], (2,)),
    ]
    assert len({first, *changed}) == 9
    other = SecretBox("x" * 40)
    assert pr.mark(other, "192.0.2.10", [account], ()) != first
    assert not other.own_fingerprint(first) and not other.own_fingerprint(None)


def test_busy_counts_only_the_phones_extensions():
    channels = [{"Channel": "PJSIP/1001-00000001"}, {"Channel": "PJSIP/trunk-a-00000002"}]
    assert pr._busy(channels, ["1001"])
    assert not pr._busy(channels, ["100", "1002"])


def test_expire_changes_only_the_time(monkeypatch):
    stored = '{"uri":"sip:1001@192.0.2.50:5060","expiration_time":"1798814150","endpoint":"1001"}'
    seen = []

    async def action(self, action):
        seen.append(action)
        if action["Action"] == "DBGet":
            return [{"Response": "Success"}, {"Event": "DBGetResponse", "Val": stored}]
        return [{"Response": "Success"}]

    monkeypatch.setattr(AmiClient, "action", action)
    ami = AmiClient("127.0.0.1", 1, "u", "p")
    assert asyncio.run(ami.expire_contact("1001;@abc", "1001"))
    assert [a["Action"] for a in seen] == ["DBGet", "DBPut", "Getvar"]
    assert seen[1]["Key"] == "contact/1001;@abc"
    assert seen[1]["Val"] == stored.replace("1798814150", "1")

    async def gone(self, action):
        return [{"Response": "Error", "Message": "Database entry not found"}]

    monkeypatch.setattr(AmiClient, "action", gone)
    assert not asyncio.run(ami.expire_contact("1001;@abc", "1001"))
