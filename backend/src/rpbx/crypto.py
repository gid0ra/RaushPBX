"""Symmetric encryption for secrets that must be recoverable (SIP passwords).

Fernet (AES-128-CBC + HMAC-SHA256) with a key derived from ``RPBX_SECRET_KEY``.
"""

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken


class SecretBox:
    def __init__(self, secret_key: str) -> None:
        if len(secret_key) < 32:
            raise ValueError("RPBX_SECRET_KEY must be at least 32 characters")
        digest = hashlib.sha256(b"rpbx-secretbox-v1:" + secret_key.encode()).digest()
        self._fernet = Fernet(base64.urlsafe_b64encode(digest))

    def encrypt(self, plaintext: str) -> str:
        return self._fernet.encrypt(plaintext.encode()).decode()

    def decrypt(self, token: str) -> str:
        try:
            return self._fernet.decrypt(token.encode()).decode()
        except InvalidToken as exc:
            raise ValueError("cannot decrypt secret (wrong RPBX_SECRET_KEY?)") from exc
