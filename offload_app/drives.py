\
from __future__ import annotations

import json
import os
import shutil
import subprocess
from typing import Any, Dict, List, Optional


def _lsblk_json() -> Optional[Dict[str, Any]]:
    if not shutil.which("lsblk"):
        return None
    try:
        p = subprocess.run(
            ["lsblk", "-J", "-o", "NAME,MOUNTPOINT,RM,TRAN,SIZE,LABEL,UUID,FSTYPE"],
            capture_output=True,
            text=True,
            timeout=3,
        )
        if p.returncode != 0:
            return None
        return json.loads(p.stdout)
    except Exception:
        return None


def list_drives() -> List[Dict[str, Any]]:
    """
    Returns a list of mounted removable/USB drives/partitions.
    """
    data = _lsblk_json()
    results: List[Dict[str, Any]] = []
    if not data or "blockdevices" not in data:
        return results

    def walk(dev: Dict[str, Any]):
        mp = dev.get("mountpoint")
        rm = dev.get("rm")
        tran = dev.get("tran")
        fstype = dev.get("fstype")
        uuid = dev.get("uuid")
        label = dev.get("label")
        size = dev.get("size")
        name = dev.get("name")

        if mp:
            # Consider it if it's mounted and likely external/usb/removable
            if tran == "usb" or rm == 1 or (mp and mp.startswith("/media")):
                results.append(
                    {
                        "name": name,
                        "mountpoint": mp,
                        "size": size,
                        "label": label or "",
                        "uuid": uuid or "",
                        "fstype": fstype or "",
                        "tran": tran or "",
                        "rm": rm,
                    }
                )

        for ch in dev.get("children") or []:
            walk(ch)

    for d in data["blockdevices"]:
        walk(d)

    # de-duplicate by mountpoint
    uniq = {}
    for r in results:
        uniq[r["mountpoint"]] = r
    return list(uniq.values())
