"""Rendering of phone settings files (no database)."""

import ipaddress
import xml.etree.ElementTree as ET  # our own output, not untrusted input
from pathlib import Path

import pytest

from rpbx import phone_config
from rpbx.errors import AppError

TEHRAN = phone_config.phone_timezone("Asia/Tehran", 2026)


def _settings(**kw):
    first = {
        "position": 1,
        "number": "1001",
        "display_name": "Reception & <Sales>",
        "password": "s3cret&Pass",
        "voicemail": True,
    }
    first.update({k: kw.pop(k) for k in list(kw) if k in first})
    values = {
        "mac": "001565abcdef",
        "accounts": (phone_config.Account(**first),),
        "server": "192.0.2.10",
        "timezone": TEHRAN,
    }
    values.update(kw)
    return phone_config.PhoneSettings(**values)


def test_timezones():
    assert TEHRAN.yealink_offset == "+3:30"
    assert TEHRAN.yealink_name == "Iran(Teheran)"
    assert TEHRAN.cisco == "GMT+03:30"
    assert TEHRAN.posix == "<+0330>-3:30"
    assert TEHRAN.posix_alpha == "STD-3:30"
    assert not TEHRAN.dst
    berlin = phone_config.phone_timezone("Europe/Berlin", 2026)
    assert (berlin.yealink_offset, berlin.cisco, berlin.dst) == ("+1", "GMT+01:00", True)
    assert berlin.posix.startswith("CET-1CEST")
    ny = phone_config.phone_timezone("America/New_York", 2026)
    assert (ny.yealink_offset, ny.cisco) == ("-5", "GMT-05:00")


def test_file_names():
    assert phone_config.file_name("yealink", "001565abcdef") == "001565abcdef.cfg"
    assert phone_config.file_name("grandstream", "000b82123456") == "cfg000b82123456.xml"
    assert phone_config.file_name("cisco-mpp", "f4cfe2000001") == "f4cfe2000001.xml"


def test_yealink():
    text = phone_config.render("yealink", _settings())
    lines = text.splitlines()
    assert lines[0] == "#!version:1.0.0.1"
    for line in (
        "account.1.user_name = 1001",
        "account.1.password = s3cret&Pass",
        "account.1.display_name = Reception & <Sales>",
        "account.1.sip_server.1.address = 192.0.2.10",
        "account.1.sip_server.1.port = 5060",
        "voice_mail.number.1 = *97",
        "account.1.subscribe_mwi = 1",
        "local_time.time_zone = +3:30",
        "local_time.time_zone_name = Iran(Teheran)",
        "local_time.summer_time = 0",
    ):
        assert line in lines, line
    assert not any(line.startswith("static.auto_provision") for line in lines)
    linked = phone_config.render("yealink", _settings(provision_url="http://192.0.2.10:8485/p/x/"))
    assert "static.auto_provision.server.url = http://192.0.2.10:8485/p/x/" in linked.splitlines()
    no_vm = phone_config.render("yealink", _settings(voicemail=False)).splitlines()
    assert "voice_mail.number.1 =" in no_vm and "account.1.subscribe_mwi = 0" in no_vm


def test_xml_vendors_escape_values():
    gs = ET.fromstring(  # noqa: S314
        phone_config.render("grandstream", _settings()).encode()
    )
    cfg = gs.find("config")
    assert gs.findtext("mac") == "001565abcdef"
    assert cfg.findtext("P47") == "192.0.2.10:5060"
    assert cfg.findtext("P34") == "s3cret&Pass"
    assert cfg.findtext("P3") == "Reception & <Sales>"
    assert cfg.findtext("P33") == "*97"
    assert cfg.findtext("P246") == "STD-3:30"
    assert cfg.find("P237") is None
    linked = ET.fromstring(  # noqa: S314
        phone_config.render("grandstream", _settings(provision_url="http://192.0.2.10:8485/p/x"))
    )
    assert linked.find("config").findtext("P237") == "192.0.2.10:8485/p/x"
    # Checks at every start, and looks for firmware on the PBX only.
    values = {name: linked.find("config").findtext(name) for name in ("P238", "P6767", "P192")}
    assert values == {"P238": "0", "P6767": "1", "P192": "192.0.2.10:8485/fw"}
    assert linked.find("config").findtext("P8375") == "1"
    assert linked.find("config").findtext("P212") == "1"

    cisco = ET.fromstring(  # noqa: S314
        phone_config.render(
            "cisco-mpp",
            _settings(voicemail=False, provision_url="http://192.0.2.10:8485/p/x/"),
        ).encode()
    )
    assert cisco.tag == "flat-profile"
    assert cisco.findtext("User_ID_1_") == "1001"
    assert cisco.findtext("Password_1_") == "s3cret&Pass"
    assert cisco.findtext("Display_Name_1_") == "Reception & <Sales>"
    assert cisco.findtext("Proxy_1_") == "192.0.2.10:5060"
    assert cisco.findtext("Voice_Mail_Number") == ""
    assert cisco.findtext("Time_Zone") == "GMT+03:30"
    assert cisco.findtext("Profile_Rule") == "http://192.0.2.10:8485/p/x/$MA.xml"
    no_rule = ET.fromstring(  # noqa: S314
        phone_config.render("cisco-mpp", _settings()).encode()
    )
    assert no_rule.find("Profile_Rule") is None


def test_generic_lists_settings():
    text = phone_config.render("generic", _settings())
    assert "SIP server (registrar / proxy): 192.0.2.10" in text
    assert "Password: s3cret&Pass" in text
    assert "Voicemail number: *97" in text


def test_values_never_span_lines():
    with pytest.raises(AppError):
        phone_config.render("yealink", _settings(display_name="a\nconfig.evil = 1"))


SECOND = phone_config.Account(2, "1002", "Second", "s3cond&Pass", False)


@pytest.mark.parametrize(
    "vendor, model, mail",
    [
        ("grandstream", "GXP1625", True),
        ("cisco-79xx", "7940", True),
        ("cisco-79xx", "7940", False),
        ("cisco-79xx", "7960", True),
    ],
)
def test_one_account_writes_the_same_file_as_before(vendor, model, mail):
    """phone_files/ was written by the version that knew only one account."""
    name = f"{vendor}-{model}-{'mail' if mail else 'nomail'}.txt"
    before = (Path(__file__).parent / "phone_files" / name).read_text(encoding="utf-8")
    now = _settings(
        model=model,
        voicemail=mail,
        display_name='Reception & <Sales> "1"',
        provision_url="http://192.0.2.10:8485/p/x",
        web_password="web&Pass1" if vendor == "grandstream" else None,
    )
    assert phone_config.render(vendor, now) == before


def _p_values(**kw):
    text = phone_config.render("grandstream", _settings(model="GXP1625", **kw))
    return {e.tag: e.text or "" for e in ET.fromstring(text.encode()).find("config")}  # noqa: S314


def test_gxp1625_accounts():
    codes = ("P401", "P417", "P402", "P404", "P405", "P406", "P407", "P426", "P415")
    first = _settings().accounts[0]
    two = _p_values(accounts=(first, SECOND))
    assert two["P271"] == "1" and two["P34"] == "s3cret&Pass" and two["P99"] == "1"
    assert [two[c] for c in codes] == [
        *("1", "1002", "192.0.2.10:5060", "1002", "1002", "s3cond&Pass", "Second", "", "0")
    ]
    # Once given and not in use any more: off and empty. Never given: not mentioned at all, it may
    # have been entered on the phone by hand.
    assert [_p_values(off=(2,))[c] for c in codes] == ["0", *[""] * 7, "0"]
    assert not set(codes) & set(_p_values())
    only_second = _p_values(accounts=(SECOND,), off=(1,))
    assert only_second["P271"] == "0" and only_second["P34"] == "" and only_second["P401"] == "1"


def test_cisco_7940_accounts():
    def lines(**kw):
        text = phone_config.render("cisco-79xx", _settings(model="7940", **kw))
        return dict(line.split(": ", 1) for line in text.splitlines() if not line.startswith("#"))

    first = _settings().accounts[0]
    two = lines(accounts=(first, SECOND))
    assert two["line1_name"] == '"1001"' and two["line1_password"] == '"s3cret&Pass"'
    assert two["line2_name"] == '"1002"' and two["line2_password"] == '"s3cond&Pass"'
    assert two["messages_uri"] == '"*97"'  # one of the two has voicemail
    only_second = lines(accounts=(SECOND,))
    assert only_second["line1_name"] == '"UNPROVISIONED"' and only_second["line2_name"] == '"1002"'
    assert only_second["messages_uri"] == '""'


def test_lan_address():
    net = ipaddress.IPv4Network
    assert phone_config.lan_address([net("192.0.2.0/24")], "192.0.2.7") == "192.0.2.7"
    assert phone_config.lan_address([]) is None
    assert phone_config.lan_address([net("192.0.2.0/31")]) is None
    # The first network the PBX is itself in counts, not simply the first one.
    assert phone_config.lan_address([net("192.0.2.0/31"), net("127.0.0.0/8")]) == "127.0.0.1"
    # On a test machine the route to a documentation network is not on that network.
    assert phone_config.lan_address([net("198.51.100.0/24")]) in (None, "198.51.100.1")


def test_cisco_79xx_files():
    assert phone_config.file_name("cisco-79xx", "001ebe123456", "CP-7962G") == (
        "SEP001EBE123456.cnf.xml"
    )
    assert phone_config.file_name("cisco-79xx", "001ebe123456", "7960G") == "SIP001EBE123456.cnf"
    assert phone_config.file_name("cisco-79xx", "001ebe123456", "7940") == "SIP001EBE123456.cnf"
    assert phone_config.is_cisco_7940("CP-7940G") and not phone_config.is_cisco_7940("79401")
    assert (TEHRAN.cisco_name, TEHRAN.cisco_code) == ("Iran Standard/Daylight Time", "IT")

    s = _settings(model="7962", firmware="SIP42.9-4-2SR3-1S")
    root = ET.fromstring(phone_config.render("cisco-79xx", s))  # noqa: S314
    line = root.find("sipProfile/sipLines/line")
    assert line.findtext("authPassword") == "s3cret&Pass"
    assert line.findtext("displayName") == "Reception & <Sales>"
    assert line.findtext("messagesNumber") == "*97"
    assert root.findtext("loadInformation") == "SIP42.9-4-2SR3-1S"
    assert root.findtext(".//processNodeName") == "192.0.2.10"
    assert root.findtext(".//timeZone") == "Iran Standard/Daylight Time"

    old = phone_config.render("cisco-79xx", _settings(model="7960", firmware="", voicemail=False))
    assert 'line1_password: "s3cret&Pass"' in old
    assert 'line1_displayname: "Reception & <Sales>"' in old
    assert 'messages_uri: ""' in old and "image_version" not in old
    # What another PBX left in the phone's memory is cleared: its proxy and the other lines.
    assert 'outbound_proxy: ""' in old
    assert 'line6_name: "UNPROVISIONED"' in old and "line7_" not in old
    desk = phone_config.render("cisco-79xx", _settings(model="7940", firmware="", voicemail=False))
    for field in ("name", "authname", "password"):
        assert f'line2_{field}: "UNPROVISIONED"' in desk
    assert "line3_" not in desk and desk.count("line1_name") == 1


def test_cisco_common_files_have_no_secrets():
    assert phone_config.cisco_common_file("xmldefault.CNF.xml") == "XMLDefault.cnf.xml"
    assert phone_config.cisco_common_file("SEP001EBE123456.cnf.xml") is None
    xml = phone_config.render_cisco_common("XMLDefault.cnf.xml", "192.0.2.10", TEHRAN)
    assert ET.fromstring(xml).findtext(".//processNodeName") == "192.0.2.10"  # noqa: S314
    sip = phone_config.render_cisco_common("SIPDefault.cnf", "192.0.2.10", TEHRAN)
    assert 'proxy1_address: "192.0.2.10"' in sip and "time_zone: IT" in sip
    assert "password" not in sip.lower()
    dialplan = phone_config.render_cisco_common("dialplan.xml", "192.0.2.10", TEHRAN)
    assert ET.fromstring(dialplan).find("TEMPLATE").get("MATCH") == "*"  # noqa: S314


def test_web_password():
    secret = "a<b&C-1x"
    grandstream = ET.fromstring(  # noqa: S314 - our own output
        phone_config.render("grandstream", _settings(web_password=secret))
    )
    assert grandstream.find("config").findtext("P2") == secret
    cisco = ET.fromstring(  # noqa: S314 - our own output
        phone_config.render("cisco-mpp", _settings(web_password=secret))
    )
    assert cisco.findtext("Admin_Password") == secret
    yealink = phone_config.render("yealink", _settings(web_password=secret))
    assert f"static.security.user_password = admin:{secret}" in yealink.splitlines()
    # Without one the file does not mention it: an empty value could clear the phone's password.
    for vendor, name in (
        ("grandstream", "<P2>"),
        ("cisco-mpp", "Admin_Password"),
        ("yealink", "user_password"),
    ):
        assert name not in phone_config.render(vendor, _settings())
