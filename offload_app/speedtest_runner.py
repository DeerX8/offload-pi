\
from __future__ import annotations

import json
import shutil
import subprocess
import time
from typing import Any, Dict, Optional


def _run_ookla_cli() -> Optional[Dict[str, Any]]:
    """
    Uses official Ookla Speedtest CLI if installed (binary: speedtest).
    """
    if not shutil.which("speedtest"):
        return None
    try:
        p = subprocess.run(
            ["speedtest", "--accept-license", "--accept-gdpr", "-f", "json"],
            capture_output=True,
            text=True,
            timeout=90,
        )
        if p.returncode != 0:
            return None
        data = json.loads(p.stdout)
        # Normalize
        out: Dict[str, Any] = {
            "tool": "ookla-cli",
            "timestamp": time.time(),
            "ping_ms": data.get("ping", {}).get("latency"),
            "download_mbps": (data.get("download", {}).get("bandwidth", 0) * 8) / 1_000_000,
            "upload_mbps": (data.get("upload", {}).get("bandwidth", 0) * 8) / 1_000_000,
            "isp": data.get("isp"),
            "server": (data.get("server", {}) or {}).get("name"),
            "server_location": (data.get("server", {}) or {}).get("location"),
        }
        return out
    except Exception:
        return None


def _run_speedtest_cli_py() -> Optional[Dict[str, Any]]:
    """
    Uses python speedtest-cli (pip: speedtest-cli, import: speedtest).
    """
    try:
        import speedtest  # type: ignore
    except Exception:
        return None

    try:
        st = speedtest.Speedtest()
        st.get_best_server()
        st.download()
        st.upload()
        res = st.results.dict()
        out: Dict[str, Any] = {
            "tool": "speedtest-cli",
            "timestamp": time.time(),
            "ping_ms": res.get("ping"),
            "download_mbps": res.get("download", 0) / 1_000_000,
            "upload_mbps": res.get("upload", 0) / 1_000_000,
            "isp": res.get("client", {}).get("isp"),
            "server": res.get("server", {}).get("name"),
            "server_location": res.get("server", {}).get("country"),
        }
        return out
    except Exception:
        return None


def run_speedtest() -> Dict[str, Any]:
    """
    Returns normalized dict.
    """
    res = _run_ookla_cli()
    if res:
        return res
    res = _run_speedtest_cli_py()
    if res:
        return res
    return {
        "tool": "none",
        "timestamp": time.time(),
        "error": "Speedtest nem futtatható (nincs telepítve a speedtest bináris és a speedtest-cli sem működik).",
    }
