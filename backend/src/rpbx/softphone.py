"""Softphone setup (Linphone and other apps that read a remote provisioning XML).

The panel makes a link to ``http://<pbx>:8485/s/<token>/linphone.xml`` and shows it as a QR
code. The link works once, for SOFTPHONE_LINK_SECONDS, and only on the phone LAN
(rpbx.provisioning); the password is never in the QR code itself.
"""

import hashlib
from xml.sax.saxutils import escape

import segno

from rpbx.phone_config import SIP_PORT

SOFTPHONE_LINK_SECONDS = 900
FILE_NAME = "linphone.xml"


def redis_key(token: str) -> str:
    return "rpbx:prov:soft:" + hashlib.sha256(token.encode()).hexdigest()


def extension_key(number: str) -> str:
    """The extension's live link (at most one: a new link ends the old one)."""
    return f"rpbx:prov:soft-ext:{number}"


def binding(ext_id: int, number: str, secret_enc: str) -> str:
    """What a link is for: the extension row and its current password. A new password,
    or a deleted and re-created extension, ends the link."""
    digest = hashlib.sha256(secret_enc.encode()).hexdigest()
    return f"{ext_id}:{number}:{digest}"


def qr_data_uri(url: str) -> str:
    return segno.make(url, error="m").svg_data_uri(scale=6, border=2)


def linphone_xml(server: str, number: str, display_name: str, password: str) -> str:
    def entry(name: str, value: str) -> str:
        return f'    <entry name="{name}" overwrite="true">{escape(value)}</entry>\n'

    identity = f'"{display_name.replace(chr(34), "")}" <sip:{number}@{server}:{SIP_PORT}>'
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<config xmlns="http://www.linphone.org/xsds/lpconfig.xsd">\n'
        '  <section name="sip">\n' + entry("default_proxy", "0") + "  </section>\n"
        '  <section name="proxy_0">\n'
        + entry("reg_proxy", f"<sip:{server}:{SIP_PORT};transport=udp>")
        + entry("reg_identity", identity)
        + entry("reg_expires", "3600")
        + entry("reg_sendregister", "1")
        + entry("dial_escape_plus", "0")
        + "  </section>\n"
        '  <section name="auth_info_0">\n'
        + entry("username", number)
        + entry("userid", number)
        + entry("passwd", password)
        + entry("domain", f"{server}:{SIP_PORT}")
        + "  </section>\n"
        "</config>\n"
    )
