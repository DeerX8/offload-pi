\
from __future__ import annotations

import math
import os
import socket
import subprocess
from typing import Dict, List, Optional, Tuple


VIDEO_EXT = {".mp4", ".mkv", ".avi", ".mov", ".wmv", ".m4v", ".webm", ".mts", ".m2ts", ".3gp", ".flv", ".mpg", ".mpeg"}
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".tiff", ".tif", ".heic", ".webp", ".dng", ".raw", ".nef", ".cr2", ".arw"}
AUDIO_EXT = {".mp3", ".wav", ".flac", ".aac", ".m4a", ".ogg", ".opus", ".wma"}


def classify_file(rel_path: str) -> str:
    _, ext = os.path.splitext(rel_path.lower())
    if ext in VIDEO_EXT:
        return "video"
    if ext in IMAGE_EXT:
        return "image"
    if ext in AUDIO_EXT:
        return "audio"
    return "other"


def format_bytes(num: int) -> str:
    if num is None:
        return "0 B"
    n = float(num)
    units = ["B", "KB", "MB", "GB", "TB", "PB"]
    i = 0
    while n >= 1024 and i < len(units) - 1:
        n /= 1024
        i += 1
    if i == 0:
        return f"{int(n)} {units[i]}"
    return f"{n:.2f} {units[i]}"


def format_speed(bytes_per_sec: float) -> str:
    if not bytes_per_sec or bytes_per_sec <= 0:
        return "—"
    return f"{format_bytes(int(bytes_per_sec))}/s"


def format_duration(seconds: float) -> str:
    if seconds is None or seconds < 0 or math.isinf(seconds):
        return "—"
    seconds = int(seconds)
    h = seconds // 3600
    m = (seconds % 3600) // 60
    s = seconds % 60
    if h > 0:
        return f"{h}h {m:02d}m {s:02d}s"
    if m > 0:
        return f"{m}m {s:02d}s"
    return f"{s}s"


def is_port_open(host: str, port: int = 445, timeout: float = 1.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except Exception:
        return False


def run_cmd(cmd: List[str], timeout: int = 10) -> Tuple[int, str, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired:
        return 124, "", "timeout"
    except Exception as e:
        return 1, "", str(e)


def get_local_ips() -> List[str]:
    code, out, _ = run_cmd(["hostname", "-I"], timeout=2)
    if code != 0:
        return []
    ips = [x.strip() for x in out.split() if x.strip()]
    # remove IPv6 for brevity
    return [ip for ip in ips if ":" not in ip]


def get_hostname() -> str:
    code, out, _ = run_cmd(["hostname"], timeout=2)
    if code != 0:
        return "offload"
    return out.strip() or "offload"
