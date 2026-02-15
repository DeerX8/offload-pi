\
from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import __version__
from .auth import hash_password, verify_password
from .config import Config, load_config, save_config
from .db import Database
from .drives import list_drives
from .job_manager import JobManager
from .smb import ensure_mounted, list_subdirs
from .tailscale import get_tailscale_ip
from .utils import format_bytes, format_duration, format_speed, get_hostname, get_local_ips


CONFIG_PATH = os.environ.get("OFFLOAD_CONFIG", "/etc/offload/config.yaml")
DB_PATH = os.environ.get("OFFLOAD_DB", "/var/lib/offload/offload.db")

db = Database(DB_PATH)
jobs = JobManager(db, CONFIG_PATH)

app = FastAPI(title="Offload Pi", version=__version__)

templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
app.mount("/static", StaticFiles(directory=str(Path(__file__).parent / "static")), name="static")

# Jinja filters
templates.env.filters["bytes"] = lambda n: format_bytes(int(n or 0))
templates.env.filters["speed"] = lambda bps: format_speed(float(bps or 0))
templates.env.filters["duration"] = lambda s: format_duration(float(s or 0))
templates.env.filters["dt"] = lambda ts: time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(float(ts))) if ts else "—"

security = HTTPBasic(auto_error=False)


def get_cfg() -> Config:
    return load_config(CONFIG_PATH)


def require_auth(credentials: Optional[HTTPBasicCredentials] = Depends(security)) -> bool:
    cfg = get_cfg()
    if not cfg.app.auth.enabled:
        return True

    if credentials is None:
        raise HTTPException(status_code=401, detail="Auth required", headers={"WWW-Authenticate": "Basic"})

    ok_user = credentials.username == (cfg.app.auth.username or "admin")
    ok_pass = verify_password(credentials.password or "", cfg.app.auth.password_hash, cfg.app.auth.salt)
    if not (ok_user and ok_pass):
        raise HTTPException(status_code=401, detail="Invalid credentials", headers={"WWW-Authenticate": "Basic"})
    return True


def flash_from_query(request: Request) -> Optional[Dict[str, str]]:
    params = dict(request.query_params)
    if "saved" in params:
        return {"kind": "success", "text": "Beállítások elmentve."}
    if "error" in params:
        return {"kind": "danger", "text": params.get("error", "Hiba.")}
    if "info" in params:
        return {"kind": "info", "text": params.get("info", "")}
    return None


@app.get("/", response_class=HTMLResponse, dependencies=[Depends(require_auth)])
def home(request: Request):
    cfg = get_cfg()
    drives = list_drives()

    selected_root = cfg.source.preferred_root.strip()
    if not selected_root or not any(d["mountpoint"] == selected_root for d in drives):
        selected_root = drives[0]["mountpoint"] if drives else ""

    index_count = db.count_file_index(selected_root) if selected_root else 0

    # Auto-scan: ha még nincs index, indítunk egy indexelést (egyszer).
    scan_job_id = ""
    scan_state = db.get_state(f"scan:{selected_root}") if selected_root else None

    if selected_root and index_count == 0:
        # Ha korábban már lefutott és tényleg üres volt a meghajtó, ne indítsuk újra állandóan.
        if isinstance(scan_state, dict) and int(scan_state.get("files", -1)) == 0:
            scan_hint = "Index kész (0 fájl)."
        else:
            running_scan = None
            for j in db.list_running_jobs():
                if j.job_type == "scan" and (j.src_root or "") == selected_root:
                    running_scan = j
                    break
            if running_scan:
                scan_job_id = running_scan.id
                scan_hint = "Indexelés folyamatban…"
            else:
                scan_job_id = jobs.start_scan(selected_root)
                scan_hint = "Auto indexelés indul…"
    else:
        scan_hint = "Index kész."

    ts_ip = get_tailscale_ip()
    hostname = get_hostname()
    local_ips = get_local_ips()

    smb = cfg.storage.smb
    smb_summary = f"{smb.host_mode} → {smb.share or '(share?)'} @ (LAN:{smb.lan_host or '—'} / TS:{smb.tailscale_host or '—'})"

    last_speedtest = db.get_state("last_speedtest") or {}
    last_upload_mbps = ""
    try:
        last_upload_mbps = str(round(float(last_speedtest.get("upload_mbps") or 0), 2)) if last_speedtest else ""
    except Exception:
        last_upload_mbps = ""

    # active copy job
    active_copy_job = None
    for j in db.list_running_jobs():
        if j.job_type == "copy":
            active_copy_job = j
            break

    return templates.TemplateResponse(
        "index.html",
        {
            "request": request,
            "title": cfg.app.title,
            "version": __version__,
            "active": "home",
            "flash": flash_from_query(request),

            "cfg": cfg,
            "drives": drives,
            "selected_root": selected_root,
            "index_count": index_count,
            "scan_hint": scan_hint,
            "scan_job_id": scan_job_id,
            "total_hint": "",

            "smb_summary": smb_summary,
            "dest_default": cfg.storage.destination_default_subdir,
            "last_upload_mbps": last_upload_mbps,
            "active_copy_job": active_copy_job,

            "local_ips": local_ips,
            "tailscale_ip": ts_ip,
            "hostname": hostname,
        },
    )


@app.get("/settings", response_class=HTMLResponse, dependencies=[Depends(require_auth)])
def settings(request: Request):
    cfg = get_cfg()
    return templates.TemplateResponse(
        "settings.html",
        {
            "request": request,
            "title": cfg.app.title,
            "version": __version__,
            "active": "settings",
            "flash": flash_from_query(request),

            "cfg": cfg,
            "tailscale_ip": get_tailscale_ip(),
            "hostname": get_hostname(),
        },
    )


@app.post("/settings", dependencies=[Depends(require_auth)])
async def settings_save(request: Request):
    cfg = get_cfg()
    form = await request.form()

    smb = cfg.storage.smb
    smb.lan_host = str(form.get("lan_host", smb.lan_host) or "").strip()
    smb.tailscale_host = str(form.get("tailscale_host", smb.tailscale_host) or "").strip()
    smb.host_mode = str(form.get("host_mode", smb.host_mode) or smb.host_mode)
    smb.share = str(form.get("share", smb.share) or "").strip()
    smb.username = str(form.get("username", smb.username) or "").strip()
    smb.domain = str(form.get("domain", smb.domain) or "").strip()
    smb.smb_version = str(form.get("smb_version", smb.smb_version) or smb.smb_version).strip()

    pw = str(form.get("password", "") or "")
    if pw:
        smb.password = pw  # keep old if blank

    cfg.storage.destination_default_subdir = str(form.get("destination_default_subdir", cfg.storage.destination_default_subdir) or "").strip()

    # Discord
    cfg.notifications.discord.enabled = bool(form.get("discord_enabled"))
    cfg.notifications.discord.webhook_url = str(form.get("discord_webhook_url", cfg.notifications.discord.webhook_url) or "").strip()

    # Auth
    cfg.app.auth.enabled = bool(form.get("auth_enabled"))
    cfg.app.auth.username = str(form.get("auth_username", cfg.app.auth.username) or "admin").strip() or "admin"
    new_pass = str(form.get("auth_password", "") or "")
    if new_pass:
        h, s = hash_password(new_pass)
        cfg.app.auth.password_hash = h
        cfg.app.auth.salt = s

    save_config(CONFIG_PATH, cfg)
    return RedirectResponse(url="/settings?saved=1", status_code=303)


@app.get("/history", response_class=HTMLResponse, dependencies=[Depends(require_auth)])
def history(request: Request):
    cfg = get_cfg()
    jobs_list = db.list_jobs(limit=100, offset=0)
    return templates.TemplateResponse(
        "history.html",
        {
            "request": request,
            "title": cfg.app.title,
            "version": __version__,
            "active": "history",
            "flash": flash_from_query(request),

            "cfg": cfg,
            "jobs": jobs_list,
            "tailscale_ip": get_tailscale_ip(),
            "hostname": get_hostname(),
        },
    )


@app.get("/job/{job_id}", response_class=HTMLResponse, dependencies=[Depends(require_auth)])
def job_detail(request: Request, job_id: str):
    cfg = get_cfg()
    job = db.get_job(job_id)
    if not job:
        raise HTTPException(404, "Job not found")

    files = []
    if job.job_type == "copy" and job.selection_mode == "paths":
        files = db.list_job_files(job_id, limit=2000, offset=0)

    speedtest_res = None
    if job.job_type == "speedtest" and job.result_json:
        import json
        try:
            speedtest_res = json.loads(job.result_json)
        except Exception:
            speedtest_res = {"raw": job.result_json}

    return templates.TemplateResponse(
        "job.html",
        {
            "request": request,
            "title": cfg.app.title,
            "version": __version__,
            "active": "",
            "flash": flash_from_query(request),

            "cfg": cfg,
            "job": job,
            "files": files,
            "speedtest": speedtest_res,
            "tailscale_ip": get_tailscale_ip(),
            "hostname": get_hostname(),
        },
    )


@app.post("/job/{job_id}/cancel", dependencies=[Depends(require_auth)])
def job_cancel(job_id: str):
    ok = jobs.cancel(job_id)
    if not ok:
        return RedirectResponse(url=f"/job/{job_id}?error=Nem fut a job vagy már befejeződött.", status_code=303)
    return RedirectResponse(url=f"/job/{job_id}?info=Megszakítás kérve.", status_code=303)


@app.get("/speedtest", response_class=HTMLResponse, dependencies=[Depends(require_auth)])
def speedtest_page(request: Request):
    cfg = get_cfg()
    last = db.get_state("last_speedtest")
    return templates.TemplateResponse(
        "speedtest.html",
        {
            "request": request,
            "title": cfg.app.title,
            "version": __version__,
            "active": "speedtest",
            "flash": flash_from_query(request),

            "cfg": cfg,
            "last_speedtest": last,
            "tailscale_ip": get_tailscale_ip(),
            "hostname": get_hostname(),
        },
    )


# ---------------- API ----------------

@app.get("/api/drives", dependencies=[Depends(require_auth)])
def api_drives():
    return {"drives": list_drives()}


@app.post("/api/scan/start", dependencies=[Depends(require_auth)])
async def api_scan_start(request: Request):
    data = await request.json()
    root = str(data.get("root", "")).strip()
    if not root:
        raise HTTPException(400, "root required")
    job_id = jobs.start_scan(root)
    return {"job_id": job_id}


@app.get("/api/files", dependencies=[Depends(require_auth)])
def api_files(root: str, type: str = "all", search: str = "", page: int = 1, page_size: int = 200):
    root = root.strip()
    if not root:
        return {"rows": [], "total_count": 0, "total_size": 0, "page": page, "page_size": page_size}
    page = max(1, int(page))
    page_size = max(50, min(1000, int(page_size)))
    offset = (page - 1) * page_size
    rows, total_count, total_size = db.query_files(root=root, file_type=type, search=search, limit=page_size, offset=offset)
    return {
        "rows": rows,
        "total_count": total_count,
        "total_size": total_size,
        "page": page,
        "page_size": page_size,
    }


@app.post("/api/copy/start", dependencies=[Depends(require_auth)])
async def api_copy_start(request: Request):
    cfg = get_cfg()
    data = await request.json()

    src_root = str(data.get("src_root", "")).strip()
    if not src_root:
        raise HTTPException(400, "src_root required")

    dest_subdir = str(data.get("dest_subdir", "")).strip()
    if not dest_subdir:
        dest_subdir = cfg.storage.destination_default_subdir

    selection_mode = str(data.get("selection_mode", "")).strip()
    if selection_mode not in ("paths", "filter"):
        raise HTTPException(400, "selection_mode must be 'paths' or 'filter'")

    selection_filter = str(data.get("selection_filter", "all")).strip() or "all"
    selection_query = str(data.get("selection_query", "")).strip()

    paths = data.get("paths")
    if selection_mode == "paths":
        if not isinstance(paths, list) or len(paths) == 0:
            raise HTTPException(400, "paths required for selection_mode=paths")

    job_id = jobs.start_copy(
        src_root=src_root,
        dest_subdir=dest_subdir,
        selection_mode=selection_mode,
        paths=paths,
        selection_filter=selection_filter,
        selection_query=selection_query,
    )
    return {"job_id": job_id}


@app.get("/api/jobs/{job_id}", dependencies=[Depends(require_auth)])
def api_job(job_id: str):
    j = db.get_job(job_id)
    if not j:
        raise HTTPException(404, "not found")
    d = j.__dict__.copy()
    # provide computed percent and eta
    total = d.get("bytes_total") or 0
    done = d.get("bytes_done") or 0
    pct = int((done / total) * 100) if total else 0
    d["percent"] = pct
    avg = float(d.get("avg_speed_bps") or 0)
    rem = max(0, int(total) - int(done))
    d["eta_seconds"] = (rem / avg) if avg > 0 else None
    return d


@app.post("/api/jobs/{job_id}/cancel", dependencies=[Depends(require_auth)])
def api_job_cancel(job_id: str):
    ok = jobs.cancel(job_id)
    return {"ok": ok}



@app.get("/api/smb/subdirs", dependencies=[Depends(require_auth)])
def api_smb_subdirs(subdir: str = ""):
    cfg = get_cfg()
    dirs = list_subdirs(cfg, subdir=subdir.strip("/"))
    return {"dirs": dirs}


@app.post("/api/smb/test", dependencies=[Depends(require_auth)])
async def api_smb_test(request: Request):
    data = await request.json()
    force = bool(data.get("force_remount", False))
    cfg = get_cfg()
    ok, mp, msg = ensure_mounted(cfg, force_remount=force)
    return {"ok": ok, "mount_point": mp, "message": msg}


@app.post("/api/speedtest/start", dependencies=[Depends(require_auth)])
async def api_speedtest_start(request: Request):
    job_id = jobs.start_speedtest()
    return {"job_id": job_id}
