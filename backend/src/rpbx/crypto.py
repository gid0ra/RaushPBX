"""Symmetric encryption for secrets that must be recoverable (SIP passwords), and keyed
fingerprints that show a change without keeping what changed.

Fernet (AES-128-CBC + HMAC-SHA256) with a key derived from ``RPBX_SECRET_KEY``.
"""

import base64
import hashlib
import hmac

from cryptography.fernet import Fernet, InvalidToken


class SecretBox:
    def __init__(self, secret_key: str) -> None:
        if len(secret_key) < 32:
            raise ValueError("RPBX_SECRET_KEY must be at least 32 characters")
        digest = hashlib.sha256(b"rpbx-secretbox-v1:" + secret_key.encode()).digest()
        self._fernet = Fernet(base64.urlsafe_b64encode(digest))
        self._mark_key = hashlib.sha256(b"rpbx-fingerprint-v1:" + secret_key.encode()).digest()
        self._mark_id = self._hmac("key")[:8]

    def _hmac(self, text: str) -> str:
        return hmac.new(self._mark_key, text.encode(), hashlib.sha256).hexdigest()

    def fingerprint(self, text: str) -> str:
        """Equal texts give equal fingerprints; nothing of the text can be read from one. It begins
        with an id of the key, so one made with another RPBX_SECRET_KEY can be told apart."""
        return f"{self._mark_id}:{self._hmac('text:' + text)}"

    def own_fingerprint(self, fingerprint: str | None) -> bool:
        return fingerprint is not None and fingerprint.startswith(self._mark_id + ":")

    def encrypt(self, plaintext: str) -> str:
        return self._fernet.encrypt(plaintext.encode()).decode()

    def decrypt(self, token: str) -> str:
        try:
            return self._fernet.decrypt(token.encode()).decode()
        except InvalidToken as exc:
            raise ValueError("cannot decrypt secret (wrong RPBX_SECRET_KEY?)") from exc
