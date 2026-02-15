\
from __future__ import annotations

import hashlib
import hmac
import os
from typing import Optional, Tuple


def hash_password(password: str, salt_hex: Optional[str] = None, iterations: int = 200_000) -> Tuple[str, str]:
    """
    Returns (hash_hex, salt_hex) using PBKDF2-HMAC-SHA256.
    """
    if salt_hex:
        salt = bytes.fromhex(salt_hex)
    else:
        salt = os.urandom(16)
        salt_hex = salt.hex()

    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return dk.hex(), salt_hex


def verify_password(password: str, expected_hash_hex: str, salt_hex: str, iterations: int = 200_000) -> bool:
    if not expected_hash_hex or not salt_hex:
        return False
    salt = bytes.fromhex(salt_hex)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(dk.hex(), expected_hash_hex)
