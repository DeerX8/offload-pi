\
from __future__ import annotations

import time
from typing import Optional

import requests


def send_discord(webhook_url: str, content: str, *, username: str = "Offload Pi") -> bool:
    if not webhook_url:
        return False
    payload = {
        "content": content,
        "username": username,
    }
    try:
        r = requests.post(webhook_url, json=payload, timeout=8)
        return 200 <= r.status_code < 300
    except Exception:
        return False
