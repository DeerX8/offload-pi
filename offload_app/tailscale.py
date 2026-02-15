\
from __future__ import annotations

import json
import shutil
import subprocess
from typing import Any, Dict, Optional

from .utils import run_cmd


def tailscale_available() -> bool:
    return shutil.which("tailscale") is not None


def get_tailscale_ip() -> Optional[str]:
    if not tailscale_available():
        return None
    code, out, _ = run_cmd(["tailscale", "ip", "-4"], timeout=3)
    if code != 0:
        return None
    lines = [l.strip() for l in out.splitlines() if l.strip()]
    return lines[0] if lines else None


def get_tailscale_status_json() -> Optional[Dict[str, Any]]:
    if not tailscale_available():
        return None
    # tailscale status --json can be slow; give more timeout
    try:
        p = subprocess.run(["tailscale", "status", "--json"], capture_output=True, text=True, timeout=6)
        if p.returncode != 0:
            return None
        return json.loads(p.stdout)
    except Exception:
        return None
