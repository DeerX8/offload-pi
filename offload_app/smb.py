\
from __future__ import annotations

import os
import pathlib
import shutil
import subprocess
from typing import List, Optional, Tuple

from .config import Config
from .utils import is_port_open


CREDENTIALS_FILE_DEFAULT = "/etc/offload/smb.credentials"


def _is_mounted(mount_point: str) -> bool:
    try:
        return os.path.ismount(mount_point)
    except Exception:
        return False


def _write_credentials_file(cfg: Config, cred_path: str = CREDENTIALS_FILE_DEFAULT) -> None:
    smb = cfg.storage.smb
    lines = []
    if smb.username:
        lines.append(f"username={smb.username}")
    if smb.password:
        lines.append(f"password={smb.password}")
    if smb.domain:
        lines.append(f"domain={smb.domain}")
    content = "\n".join(lines) + "\n"

    p = pathlib.Path(cred_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(content, encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, p)


def choose_host(cfg: Config) -> str:
    smb = cfg.storage.smb
    if smb.host_mode == "lan":
        return smb.lan_host.strip()
    if smb.host_mode == "tailscale":
        return smb.tailscale_host.strip()
    # auto:
    ts = smb.tailscale_host.strip()
    lan = smb.lan_host.strip()
    if ts and is_port_open(ts, 445, timeout=1.0):
        return ts
    if lan:
        return lan
    return ts or ""


def smb_unc(cfg: Config, host: Optional[str] = None) -> str:
    smb = cfg.storage.smb
    host = host or choose_host(cfg)
    return f"//{host}/{smb.share}"


def unmount(mount_point: str) -> Tuple[bool, str]:
    if not shutil.which("umount"):
        return False, "umount not found"
    if not _is_mounted(mount_point):
        return True, "not mounted"
    try:
        p = subprocess.run(["umount", mount_point], capture_output=True, text=True, timeout=10)
        if p.returncode == 0:
            return True, "unmounted"
        return False, (p.stderr.strip() or p.stdout.strip() or "umount failed")
    except Exception as e:
        return False, str(e)


def ensure_mounted(cfg: Config, *, force_remount: bool = False) -> Tuple[bool, str, str]:
    """
    Returns (ok, mount_point, message)
    """
    smb = cfg.storage.smb
    mount_point = smb.mount_point

    if force_remount:
        unmount(mount_point)

    if _is_mounted(mount_point):
        return True, mount_point, "already mounted"

    host = choose_host(cfg)
    if not host:
        return False, mount_point, "SMB host nincs beállítva (LAN/Tailscale IP)."
    if not smb.share:
        return False, mount_point, "SMB share nincs beállítva."
    if not smb.username:
        return False, mount_point, "SMB username nincs beállítva."
    if smb.password == "":
        return False, mount_point, "SMB password nincs beállítva."

    os.makedirs(mount_point, exist_ok=True)
    _write_credentials_file(cfg)

    if not shutil.which("mount"):
        return False, mount_point, "mount parancs nem található"
    if not shutil.which("mount.cifs"):
        # some systems use /sbin/mount.cifs; mount should still find helper, but warn
        pass

    # CIFS mount options
    opts = [
        f"credentials={CREDENTIALS_FILE_DEFAULT}",
        "iocharset=utf8",
        f"vers={smb.smb_version or '3.0'}",
        "rw",
        "noserverino",
        "soft",
        "timeo=50",
        "actimeo=1",
    ]
    unc = smb_unc(cfg, host=host)

    try:
        p = subprocess.run(
            ["mount", "-t", "cifs", unc, mount_point, "-o", ",".join(opts)],
            capture_output=True,
            text=True,
            timeout=20,
        )
        if p.returncode == 0:
            return True, mount_point, f"mounted {unc}"
        msg = (p.stderr.strip() or p.stdout.strip() or "mount failed")
        return False, mount_point, msg
    except Exception as e:
        return False, mount_point, str(e)


def list_subdirs(cfg: Config, subdir: str = "") -> List[str]:
    ok, mp, _ = ensure_mounted(cfg)
    if not ok:
        return []
    base = pathlib.Path(mp) / subdir
    try:
        dirs = []
        for p in base.iterdir():
            if p.is_dir():
                dirs.append(p.name)
        dirs.sort()
        return dirs
    except Exception:
        return []
