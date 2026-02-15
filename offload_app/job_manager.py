\
from __future__ import annotations

import os
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .config import Config, load_config
from .db import Database
from .discord import send_discord
from .smb import choose_host, ensure_mounted
from .speedtest_runner import run_speedtest
from .utils import classify_file, format_bytes, format_duration, format_speed


class CancelledError(Exception):
    pass


@dataclass
class JobControl:
    cancel_event: threading.Event
    thread: threading.Thread


def json_dumps(obj: Any) -> str:
    import json
    return json.dumps(obj, ensure_ascii=False)


def sanitize_rel_path(p: str) -> str:
    """
    Normalize a user-provided relative path and reject traversal.

    - removes leading slashes
    - converts backslashes to slashes
    - rejects '..' segments
    """
    p = (p or "").replace("\\", "/").lstrip("/")
    parts = [x for x in p.split("/") if x not in ("", ".")]
    if any(x == ".." for x in parts):
        raise ValueError("invalid relative path")
    return "/".join(parts)


def safe_join(base: Path, rel: str) -> Path:
    rel = sanitize_rel_path(rel)
    out = (base / rel)
    # Ensure it stays under base
    try:
        base_res = base.resolve()
        out_res = out.resolve()
        if not str(out_res).startswith(str(base_res)):
            raise ValueError("path escape")
    except FileNotFoundError:
        # resolve may fail if path doesn't exist yet; do a weaker check
        if ".." in rel.split("/"):
            raise ValueError("path escape")
    return out


class JobManager:
    def __init__(self, db: Database, config_path: str):
        self.db = db
        self.config_path = config_path
        self._lock = threading.Lock()
        self._running: Dict[str, JobControl] = {}

    def _cfg(self) -> Config:
        return load_config(self.config_path)

    def is_job_running(self, job_id: str) -> bool:
        with self._lock:
            return job_id in self._running

    def cancel(self, job_id: str) -> bool:
        with self._lock:
            jc = self._running.get(job_id)
        if not jc:
            return False
        jc.cancel_event.set()
        return True

    def _register(self, job_id: str, jc: JobControl) -> None:
        with self._lock:
            self._running[job_id] = jc

    def _unregister(self, job_id: str) -> None:
        with self._lock:
            self._running.pop(job_id, None)

    # -------------------- SCAN (index) --------------------
    def start_scan(self, root: str) -> str:
        job_id = str(uuid.uuid4())
        self.db.create_job(job_id=job_id, job_type="scan", status="queued", src_root=root, message="Indexelés sorban…")
        cancel = threading.Event()
        t = threading.Thread(target=self._run_scan, args=(job_id, root, cancel), daemon=True)
        self._register(job_id, JobControl(cancel_event=cancel, thread=t))
        t.start()
        return job_id

    def _run_scan(self, job_id: str, root: str, cancel: threading.Event) -> None:
        try:
            self.db.update_job(job_id, status="running", started_at=time.time(), message="Indexelés folyamatban…")
            # Clear existing index for this root
            self.db.clear_file_index(root)

            files_count = 0
            bytes_sum = 0
            batch: List[Tuple[str, str, int, float, str]] = []
            last_db = time.time()

            root_path = Path(root)
            if not root_path.exists():
                self.db.update_job(job_id, status="failed", finished_at=time.time(), message=f"Forrás nem létezik: {root}")
                return

            # Iterative scandir-based traversal
            stack = [root_path]
            while stack:
                if cancel.is_set():
                    self.db.update_job(job_id, status="cancelled", finished_at=time.time(), message="Indexelés megszakítva.")
                    return
                cur = stack.pop()
                try:
                    with os.scandir(cur) as it:
                        for entry in it:
                            if cancel.is_set():
                                self.db.update_job(job_id, status="cancelled", finished_at=time.time(), message="Indexelés megszakítva.")
                                return
                            try:
                                if entry.is_dir(follow_symlinks=False):
                                    stack.append(Path(entry.path))
                                elif entry.is_file(follow_symlinks=False):
                                    st = entry.stat(follow_symlinks=False)
                                    rel = os.path.relpath(entry.path, root)
                                    ftype = classify_file(rel)
                                    batch.append((root, rel, int(st.st_size), float(st.st_mtime), ftype))
                                    files_count += 1
                                    bytes_sum += int(st.st_size)
                                    if len(batch) >= 1500:
                                        self.db.add_file_index_batch(batch)
                                        batch.clear()
                            except PermissionError:
                                continue
                            except FileNotFoundError:
                                continue
                except PermissionError:
                    continue
                except FileNotFoundError:
                    continue

                now = time.time()
                if now - last_db >= 1.0:
                    self.db.update_job(job_id, files_done=files_count, bytes_done=bytes_sum, message=f"Indexelés… {files_count} fájl")
                    last_db = now

            if batch:
                self.db.add_file_index_batch(batch)

            msg = f"Kész. {files_count} fájl indexelve, összméret: {format_bytes(bytes_sum)}"
            self.db.update_job(job_id, status="finished", finished_at=time.time(), files_done=files_count, bytes_done=bytes_sum, message=msg)
            self.db.set_state(f"scan:{root}", {"finished_at": time.time(), "files": files_count, "bytes": bytes_sum})
        except Exception as e:
            self.db.update_job(job_id, status="failed", finished_at=time.time(), message=f"Indexelés hiba: {e}")
        finally:
            self._unregister(job_id)

    # -------------------- SPEEDTEST --------------------
    def start_speedtest(self) -> str:
        job_id = str(uuid.uuid4())
        self.db.create_job(job_id=job_id, job_type="speedtest", status="queued", message="Speedtest sorban…")
        cancel = threading.Event()
        t = threading.Thread(target=self._run_speedtest, args=(job_id, cancel), daemon=True)
        self._register(job_id, JobControl(cancel_event=cancel, thread=t))
        t.start()
        return job_id

    def _run_speedtest(self, job_id: str, cancel: threading.Event) -> None:
        try:
            self.db.update_job(job_id, status="running", started_at=time.time(), message="Speedtest fut…")
            res = run_speedtest()
            self.db.set_state("last_speedtest", res)
            self.db.update_job(job_id, status="finished", finished_at=time.time(), result_json=json_dumps(res), message="Speedtest kész.")
        except Exception as e:
            self.db.update_job(job_id, status="failed", finished_at=time.time(), message=f"Speedtest hiba: {e}")
        finally:
            self._unregister(job_id)

    # -------------------- COPY --------------------
    def start_copy(
        self,
        *,
        src_root: str,
        dest_subdir: str,
        selection_mode: str,
        paths: Optional[List[Dict[str, Any]]] = None,
        selection_filter: str = "all",
        selection_query: str = "",
    ) -> str:
        job_id = str(uuid.uuid4())
        cfg = self._cfg()
        host = choose_host(cfg)
        share = cfg.storage.smb.share
        self.db.create_job(
            job_id=job_id,
            job_type="copy",
            status="queued",
            src_root=src_root,
            dest_subdir=dest_subdir,
            dest_host=host,
            dest_share=share,
            selection_mode=selection_mode,
            selection_filter=selection_filter,
            selection_query=selection_query,
            message="Másolás sorban…",
        )

        cancel = threading.Event()
        t = threading.Thread(
            target=self._run_copy,
            args=(job_id, cfg, src_root, dest_subdir, selection_mode, paths, selection_filter, selection_query, cancel),
            daemon=True,
        )
        self._register(job_id, JobControl(cancel_event=cancel, thread=t))
        t.start()
        return job_id

    def _discord_enabled(self, cfg: Config) -> bool:
        return bool(cfg.notifications.discord.enabled and cfg.notifications.discord.webhook_url)

    def _discord(self, cfg: Config, text: str) -> None:
        if self._discord_enabled(cfg):
            send_discord(cfg.notifications.discord.webhook_url, text)

    def _run_copy(
        self,
        job_id: str,
        cfg: Config,
        src_root: str,
        dest_subdir: str,
        selection_mode: str,
        paths: Optional[List[Dict[str, Any]]],
        selection_filter: str,
        selection_query: str,
        cancel: threading.Event,
    ) -> None:
        start_ts = time.time()
        try:
            self.db.update_job(job_id, status="running", started_at=start_ts, message="Előkészítés…")

            # Normalize dest subdir
            dest_subdir_norm = sanitize_rel_path(dest_subdir) if dest_subdir else ""

            # Ensure SMB mounted
            ok, mp, mmsg = ensure_mounted(cfg)
            if not ok:
                self.db.update_job(job_id, status="failed", finished_at=time.time(), message=f"SMB mount hiba: {mmsg}")
                self._discord(cfg, f"❌ Másolás sikertelen (SMB mount): {mmsg}")
                return

            dest_base = Path(mp) / dest_subdir_norm
            dest_base.mkdir(parents=True, exist_ok=True)

            src_base = Path(src_root)

            # Build iterable of files to copy
            if selection_mode == "paths":
                file_items: List[Tuple[str, int]] = []
                for item in (paths or []):
                    rel = sanitize_rel_path(str(item.get("rel_path", "")))
                    size = int(item.get("size", 0) or 0)
                    if rel:
                        file_items.append((rel, size))
                self.db.add_job_files(job_id, file_items)
                total_bytes = sum(s for _, s in file_items)
                total_files = len(file_items)

                def iter_items():
                    for rel, size in file_items:
                        yield rel, size

                iterator = iter_items()
            else:
                _, total_files, total_bytes = self.db.query_files(root=src_root, file_type=selection_filter, search=selection_query, limit=1, offset=0)
                iterator = self.db.iter_files_for_copy(root=src_root, file_type=selection_filter, search=selection_query)

            if total_files == 0:
                self.db.update_job(job_id, status="finished", finished_at=time.time(), bytes_total=0, bytes_done=0, files_total=0, files_done=0, message="Nincs másolható fájl.")
                self._discord(cfg, "ℹ️ Másolás: nincs kijelölt fájl.")
                return

            self.db.update_job(job_id, bytes_total=total_bytes, files_total=total_files, dest_subdir=dest_subdir_norm, message="Másolás indul…")

            self._discord(
                cfg,
                f"🚀 Másolás elindult.\nFájlok: **{total_files}**\nMéret: **{format_bytes(total_bytes)}**\nCél: **{cfg.storage.smb.share}/{dest_subdir_norm}**\nJob: `{job_id}`",
            )

            thresholds = sorted(set(int(x) for x in cfg.notifications.discord.notify_thresholds))
            notified = set()

            bytes_done = 0
            files_done = 0
            errors = 0

            for rel_path, size in iterator:
                if cancel.is_set():
                    raise CancelledError()

                # Make sure paths cannot escape
                src_path = safe_join(src_base, rel_path)
                dest_path = safe_join(dest_base, rel_path)

                self.db.update_job(job_id, message=f"Másolás: {rel_path}")

                try:
                    dest_path.parent.mkdir(parents=True, exist_ok=True)

                    # Skip if exists with same size
                    if dest_path.exists():
                        try:
                            if dest_path.is_file() and dest_path.stat().st_size == size:
                                files_done += 1
                                bytes_done += size
                                if selection_mode == "paths":
                                    self.db.update_job_file(job_id, rel_path, status="skipped")
                                self._write_progress(job_id, start_ts, bytes_done, total_bytes, files_done, total_files, force=True)
                                self._maybe_notify(cfg, job_id, bytes_done, total_bytes, thresholds, notified, start_ts)
                                continue
                        except Exception:
                            pass

                    tmp_path = dest_path.with_suffix(dest_path.suffix + ".partial")
                    if tmp_path.exists():
                        try:
                            tmp_path.unlink()
                        except Exception:
                            pass

                    copied = self._copy_file_with_progress(
                        cfg=cfg,
                        job_id=job_id,
                        src=src_path,
                        tmp_dst=tmp_path,
                        cancel=cancel,
                        start_ts=start_ts,
                        bytes_done_base=bytes_done,
                        bytes_total=total_bytes,
                        files_done=files_done,
                        files_total=total_files,
                        thresholds=thresholds,
                        notified=notified,
                    )

                    os.replace(tmp_path, dest_path)

                    # Preserve mtime
                    try:
                        st = src_path.stat()
                        os.utime(dest_path, (st.st_atime, st.st_mtime))
                    except Exception:
                        pass

                    files_done += 1
                    bytes_done += size if size else copied

                    if selection_mode == "paths":
                        self.db.update_job_file(job_id, rel_path, status="done")

                except CancelledError:
                    raise
                except Exception as e:
                    errors += 1
                    if selection_mode == "paths":
                        self.db.update_job_file(job_id, rel_path, status="failed", error=str(e))
                    self.db.update_job(job_id, message=f"Hiba: {rel_path} ({e})")

                self._write_progress(job_id, start_ts, bytes_done, total_bytes, files_done, total_files)
                self._maybe_notify(cfg, job_id, bytes_done, total_bytes, thresholds, notified, start_ts)

            elapsed = time.time() - start_ts
            avg_speed = (bytes_done / elapsed) if elapsed > 0 else 0.0
            msg = f"Kész. {files_done}/{total_files} fájl, {format_bytes(bytes_done)}. Átlag: {format_speed(avg_speed)}"
            if errors:
                msg += f" (Hibák: {errors})"
            self.db.update_job(
                job_id,
                status="finished",
                finished_at=time.time(),
                bytes_done=bytes_done,
                files_done=files_done,
                avg_speed_bps=avg_speed,
                message=msg,
            )
            self._discord(cfg, f"✅ Másolás kész.\nFájlok: **{files_done}/{total_files}**\nÁtlag: **{format_speed(avg_speed)}**\nIdő: **{format_duration(elapsed)}**\nHibák: **{errors}**\nJob: `{job_id}`")

        except CancelledError:
            self.db.update_job(job_id, status="cancelled", finished_at=time.time(), message="Másolás megszakítva.")
            self._discord(cfg, f"⚠️ Másolás megszakítva.\nJob: `{job_id}`")
        except Exception as e:
            self.db.update_job(job_id, status="failed", finished_at=time.time(), message=f"Másolás hiba: {e}")
            self._discord(cfg, f"❌ Másolás hiba: {e}\nJob: `{job_id}`")
        finally:
            self._unregister(job_id)

    def _write_progress(
        self,
        job_id: str,
        start_ts: float,
        bytes_done: int,
        bytes_total: int,
        files_done: int,
        files_total: int,
        *,
        force: bool = False,
    ) -> None:
        now = time.time()
        job = self.db.get_job(job_id)
        if not force and job and job.last_update and (now - job.last_update) < 0.8:
            return
        elapsed = max(0.001, now - start_ts)
        avg_speed = bytes_done / elapsed
        self.db.update_job(job_id, bytes_done=bytes_done, files_done=files_done, avg_speed_bps=avg_speed)

    def _maybe_notify(self, cfg: Config, job_id: str, bytes_done: int, bytes_total: int, thresholds: List[int], notified: set, start_ts: float) -> None:
        if not self._discord_enabled(cfg):
            return
        if bytes_total <= 0:
            return
        pct = int((bytes_done / bytes_total) * 100)
        elapsed = max(0.001, time.time() - start_ts)
        avg_speed = bytes_done / elapsed
        remaining = max(0, bytes_total - bytes_done)
        eta = (remaining / avg_speed) if avg_speed > 0 else float("inf")

        for th in thresholds:
            if pct >= th and th not in notified:
                notified.add(th)
                self._discord(
                    cfg,
                    f"📦 Másolás állapot: **{pct}%**\nÁtlag: **{format_speed(avg_speed)}**\nHátralévő: **{format_bytes(remaining)}**\nETA: **{format_duration(eta)}**\nJob: `{job_id}`",
                )

    def _copy_file_with_progress(
        self,
        *,
        cfg: Config,
        job_id: str,
        src: Path,
        tmp_dst: Path,
        cancel: threading.Event,
        start_ts: float,
        bytes_done_base: int,
        bytes_total: int,
        files_done: int,
        files_total: int,
        thresholds: List[int],
        notified: set,
        bufsize: int = 8 * 1024 * 1024,
    ) -> int:
        copied = 0
        last_tick = time.time()

        with src.open("rb") as fsrc, tmp_dst.open("wb") as fdst:
            while True:
                if cancel.is_set():
                    raise CancelledError()
                chunk = fsrc.read(bufsize)
                if not chunk:
                    break
                fdst.write(chunk)
                copied += len(chunk)

                now = time.time()
                if now - last_tick >= 0.8:
                    self._write_progress(job_id, start_ts, bytes_done_base + copied, bytes_total, files_done, files_total, force=True)
                    self._maybe_notify(cfg, job_id, bytes_done_base + copied, bytes_total, thresholds, notified, start_ts)
                    last_tick = now

        return copied
