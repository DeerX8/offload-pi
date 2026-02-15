\
/* Offload Pi – frontend helper (vanilla JS) */

function $(id) { return document.getElementById(id); }

async function fetchJSON(url, opts={}) {
  const res = await fetch(url, opts);
  if (!res.ok) {
    const txt = await res.text();
    throw new Error(txt || `HTTP ${res.status}`);
  }
  return await res.json();
}

function formatBytes(num) {
  if (num === null || num === undefined) return "0 B";
  const units = ["B","KB","MB","GB","TB","PB"];
  let n = Number(num);
  let i = 0;
  while (n >= 1024 && i < units.length-1) { n /= 1024; i++; }
  if (i === 0) return `${Math.floor(n)} ${units[i]}`;
  return `${n.toFixed(2)} ${units[i]}`;
}

function formatDuration(seconds) {
  if (!isFinite(seconds) || seconds < 0) return "—";
  seconds = Math.floor(seconds);
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = seconds % 60;
  if (h > 0) return `${h}h ${String(m).padStart(2,'0')}m ${String(s).padStart(2,'0')}s`;
  if (m > 0) return `${m}m ${String(s).padStart(2,'0')}s`;
  return `${s}s`;
}

function msToLocal(ts) {
  if (!ts) return "—";
  const d = new Date(ts * 1000);
  return d.toLocaleString();
}

function clamp(n, a, b) { return Math.max(a, Math.min(b, n)); }

async function postJSON(url, data) {
  return await fetchJSON(url, {
    method: "POST",
    headers: {"Content-Type":"application/json"},
    body: JSON.stringify(data)
  });
}

/* ---------------- HOME ---------------- */

function initHome() {
  const rootSel = $("srcRoot");
  if (!rootSel) return;

  const scanBtn = $("scanBtn");
  const scanMsg = $("scanMsg");
  const scanJobIdEl = $("scanJobId");

  const filterSel = $("fileType");
  const searchInp = $("fileSearch");
  const pageSizeSel = $("pageSize");
  const prevBtn = $("prevPage");
  const nextBtn = $("nextPage");
  const pageInfo = $("pageInfo");

  const tbody = $("fileTbody");
  const totalInfo = $("totalInfo");
  const selectAllPage = $("selectAllPage");
  const copyAllToggle = $("copyAllToggle");

  const selectedCountEl = $("selectedCount");
  const selectedSizeEl = $("selectedSize");
  const clearSelBtn = $("clearSelection");

  const destSubdir = $("destSubdir");

  const browseDestBtn = $("browseDestBtn");
  const destList = $("destList");
  const destRefreshBtn = $("destRefreshBtn");

  const startCopyBtn = $("startCopyBtn");
  const confirmStartBtn = $("confirmStartBtn");

  const uploadMbpsInp = $("uploadMbps");
  const etaEl = $("etaText");

  const activeJobCard = $("activeJobCard");
  const activeJobIdEl = $("activeJobId");
  const cancelBtn = $("cancelBtn");
  const confirmCancelBtn = $("confirmCancelBtn");

  let selected = new Map(); // rel_path -> size
  let rowsCache = []; // current page rows
  let state = { page: 1, totalCount: 0, totalSize: 0 };

  function updateSelectedSummary() {
    let cnt = selected.size;
    let size = 0;
    for (const v of selected.values()) size += v;
    if (selectedCountEl) selectedCountEl.textContent = String(cnt);
    if (selectedSizeEl) selectedSizeEl.textContent = formatBytes(size);
    updateEta();
  }

  function getCurrentSelectionSize() {
    if (copyAllToggle && copyAllToggle.checked) {
      return state.totalSize || 0;
    }
    let size = 0;
    for (const v of selected.values()) size += v;
    return size;
  }

  function updateEta() {
    if (!uploadMbpsInp || !etaEl) return;
    const mbps = Number(uploadMbpsInp.value || 0);
    const sizeBytes = getCurrentSelectionSize();
    if (!mbps || mbps <= 0 || !sizeBytes) { etaEl.textContent = "—"; return; }
    const bps = (mbps * 1_000_000) / 8.0;
    // add overhead factor
    const effective = bps * 0.85;
    const sec = sizeBytes / effective;
    etaEl.textContent = formatDuration(sec);
  }

  async function loadFiles() {
    const root = rootSel.value;
    const ftype = filterSel ? filterSel.value : "all";
    const q = searchInp ? searchInp.value.trim() : "";
    const ps = pageSizeSel ? Number(pageSizeSel.value) : 200;
    const page = state.page;

    const url = `/api/files?root=${encodeURIComponent(root)}&type=${encodeURIComponent(ftype)}&search=${encodeURIComponent(q)}&page=${page}&page_size=${ps}`;
    const data = await fetchJSON(url);
    rowsCache = data.rows || [];
    state.totalCount = data.total_count || 0;
    state.totalSize = data.total_size || 0;

    if (tbody) {
      tbody.innerHTML = "";
      for (const row of rowsCache) {
        const rel = row.rel_path;
        const size = Number(row.size || 0);
        const ftype = row.file_type || "other";
        const checked = selected.has(rel);

        const tr = document.createElement("tr");
        tr.innerHTML = `
          <td style="width:40px;">
            <input class="form-check-input file-check" type="checkbox" data-rel="${encodeURIComponent(rel)}" ${checked ? "checked": ""} ${copyAllToggle && copyAllToggle.checked ? "disabled": ""}>
          </td>
          <td class="truncate" title="${escapeHtml(rel)}"><span class="mono">${escapeHtml(rel)}</span></td>
          <td class="text-end">${formatBytes(size)}</td>
          <td><span class="badge bg-secondary badge-type">${ftype}</span></td>
        `;
        tbody.appendChild(tr);
      }
    }

    if (totalInfo) {
      totalInfo.textContent = `${state.totalCount} fájl · ${formatBytes(state.totalSize)}`;
    }

    if (pageInfo) {
      const totalPages = Math.max(1, Math.ceil(state.totalCount / ps));
      pageInfo.textContent = `${state.page} / ${totalPages}`;
    }

    if (selectAllPage) {
      selectAllPage.checked = false;
      selectAllPage.disabled = copyAllToggle && copyAllToggle.checked;
    }

    updateSelectedSummary();
  }

  function escapeHtml(s) {
    return (s || "").replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;").replaceAll('"',"&quot;").replaceAll("'","&#039;");
  }

  function bindCheckboxHandlers() {
    if (!tbody) return;
    tbody.addEventListener("change", (e) => {
      const t = e.target;
      if (!t.classList.contains("file-check")) return;
      const rel = decodeURIComponent(t.dataset.rel);
      const row = rowsCache.find(r => r.rel_path === rel);
      const size = row ? Number(row.size || 0) : 0;
      if (t.checked) selected.set(rel, size);
      else selected.delete(rel);
      updateSelectedSummary();
    });
  }

  async function startScan() {
    const root = rootSel.value;
    scanMsg.textContent = "Indexelés indítása…";
    const res = await postJSON("/api/scan/start", {root});
    scanJobIdEl.value = res.job_id;
    pollScan();
  }

  async function pollScan() {
    const jobId = scanJobIdEl.value;
    if (!jobId) return;
    try {
      const j = await fetchJSON(`/api/jobs/${encodeURIComponent(jobId)}`);
      scanMsg.textContent = `${j.status}: ${j.message || ""}`;
      if (j.status === "running" || j.status === "queued") {
        setTimeout(pollScan, 1000);
      } else {
        // refresh file list
        await loadFiles();
      }
    } catch (e) {
      scanMsg.textContent = `Hiba: ${e.message}`;
    }
  }

  async function loadDestDirs() {
    if (!destList) return;
    destList.innerHTML = `<div class="text-secondary">Betöltés…</div>`;
    try {
      const res = await fetchJSON(`/api/smb/subdirs?subdir=`);
      const dirs = res.dirs || [];
      if (dirs.length === 0) {
        destList.innerHTML = `<div class="text-secondary">Nincs mappa (vagy nem sikerült mountolni az SMB-t).</div>`;
        return;
      }
      destList.innerHTML = "";
      for (const d of dirs) {
        const a = document.createElement("button");
        a.type = "button";
        a.className = "list-group-item list-group-item-action";
        a.textContent = d;
        a.addEventListener("click", () => {
          if (destSubdir) destSubdir.value = d;
          updateEta();
          const modalEl = document.getElementById("destModal");
          if (modalEl && window.bootstrap) {
            const m = window.bootstrap.Modal.getOrCreateInstance(modalEl);
            m.hide();
          }
        });
        destList.appendChild(a);
      }
    } catch (e) {
      destList.innerHTML = `<div class="text-danger">Hiba: ${escapeHtml(e.message)}</div>`;
    }
  }

  async function startCopy() {
 {
    const root = rootSel.value;
    const subdir = destSubdir.value.trim() || "";
    const ftype = filterSel ? filterSel.value : "all";
    const q = searchInp ? searchInp.value.trim() : "";

    const allMode = copyAllToggle && copyAllToggle.checked;
    let payload = { src_root: root, dest_subdir: subdir, selection_mode: allMode ? "filter" : "paths", selection_filter: ftype, selection_query: q };

    if (!allMode) {
      const paths = [];
      for (const [rel, size] of selected.entries()) {
        paths.push({rel_path: rel, size});
      }
      if (paths.length === 0) {
        alert("Nincs kijelölt fájl.");
        return;
      }
      payload.paths = paths;
    }

    const res = await postJSON("/api/copy/start", payload);
    // redirect to job page
    window.location.href = `/job/${encodeURIComponent(res.job_id)}`;
  }

  function attachEvents() {
    bindCheckboxHandlers();

    if (rootSel) rootSel.addEventListener("change", async () => {
      state.page = 1;
      selected.clear();
      await loadFiles();
    });

    if (filterSel) filterSel.addEventListener("change", async () => {
      state.page = 1;
      selected.clear();
      await loadFiles();
    });

    if (searchInp) {
      let timer = null;
      searchInp.addEventListener("input", () => {
        clearTimeout(timer);
        timer = setTimeout(async () => {
          state.page = 1;
          selected.clear();
          await loadFiles();
        }, 350);
      });
    }

    if (pageSizeSel) pageSizeSel.addEventListener("change", async () => {
      state.page = 1;
      await loadFiles();
    });

    if (prevBtn) prevBtn.addEventListener("click", async () => {
      state.page = Math.max(1, state.page - 1);
      await loadFiles();
    });

    if (nextBtn) nextBtn.addEventListener("click", async () => {
      const ps = pageSizeSel ? Number(pageSizeSel.value) : 200;
      const totalPages = Math.max(1, Math.ceil(state.totalCount / ps));
      state.page = clamp(state.page + 1, 1, totalPages);
      await loadFiles();
    });

    if (selectAllPage) selectAllPage.addEventListener("change", () => {
      if (selectAllPage.checked) {
        for (const row of rowsCache) selected.set(row.rel_path, Number(row.size || 0));
        // check all visible checkboxes
        tbody.querySelectorAll("input.file-check").forEach(cb => cb.checked = true);
      } else {
        for (const row of rowsCache) selected.delete(row.rel_path);
        tbody.querySelectorAll("input.file-check").forEach(cb => cb.checked = false);
      }
      updateSelectedSummary();
    });

    if (copyAllToggle) copyAllToggle.addEventListener("change", async () => {
      if (copyAllToggle.checked) {
        // disable selection
        selected.clear();
        updateSelectedSummary();
      }
      await loadFiles();
    });

    if (clearSelBtn) clearSelBtn.addEventListener("click", async () => {
      selected.clear();
      await loadFiles();
      updateSelectedSummary();
    });

    if (uploadMbpsInp) uploadMbpsInp.addEventListener("input", updateEta);

    if (scanBtn) scanBtn.addEventListener("click", startScan);

    if (browseDestBtn) browseDestBtn.addEventListener("click", loadDestDirs);
    if (destRefreshBtn) destRefreshBtn.addEventListener("click", loadDestDirs);

    if (confirmStartBtn) confirmStartBtn.addEventListener("click", startCopy);

    if (activeJobIdEl && activeJobIdEl.value) {
      pollActiveJob(activeJobIdEl.value);
    }

    if (confirmCancelBtn) confirmCancelBtn.addEventListener("click", async () => {
      const jobId = activeJobIdEl.value;
      if (!jobId) return;
      await postJSON(`/api/jobs/${encodeURIComponent(jobId)}/cancel`, {});
      // refresh
      setTimeout(() => window.location.reload(), 800);
    });
  }

  async function pollActiveJob(jobId) {
    if (!activeJobCard) return;
    try {
      const j = await fetchJSON(`/api/jobs/${encodeURIComponent(jobId)}`);
      renderJobProgress(j);
      if (j.status === "running" || j.status === "queued") {
        setTimeout(() => pollActiveJob(jobId), 1500);
      }
    } catch (e) {
      // ignore
    }
  }

  function renderJobProgress(j) {
    const pb = $("activeProgressBar");
    const pt = $("activeProgressText");
    const sp = $("activeSpeed");
    const eta = $("activeEta");
    const msg = $("activeMsg");

    const total = Number(j.bytes_total || 0);
    const done = Number(j.bytes_done || 0);
    const pct = total > 0 ? Math.floor((done / total) * 100) : 0;
    const speed = Number(j.avg_speed_bps || 0);
    const rem = Math.max(0, total - done);
    const etaSec = speed > 0 ? (rem / speed) : Infinity;

    if (pb) {
      pb.style.width = `${pct}%`;
      pb.setAttribute("aria-valuenow", String(pct));
      pb.textContent = `${pct}%`;
    }
    if (pt) pt.textContent = `${formatBytes(done)} / ${formatBytes(total)}`;
    if (sp) sp.textContent = speed > 0 ? `${formatBytes(speed)}/s` : "—";
    if (eta) eta.textContent = formatDuration(etaSec);
    if (msg) msg.textContent = j.message || "";
  }

  // initial
  attachEvents();
  if (scanJobIdEl && scanJobIdEl.value) {
    pollScan();
  }
  loadFiles().catch(err => {
    if (totalInfo) totalInfo.textContent = `Hiba a fájllista betöltésekor: ${err.message}`;
  });
  updateEta();
}

/* ---------------- SETTINGS ---------------- */

function initSettings() {
  const btn = $("testSmbBtn");
  if (!btn) return;
  const out = $("testSmbOut");
  btn.addEventListener("click", async () => {
    btn.disabled = true;
    out.textContent = "Teszt…";
    try {
      const res = await postJSON("/api/smb/test", {force_remount: true});
      out.textContent = res.ok ? `OK: ${res.message}` : `HIBA: ${res.message}`;
    } catch (e) {
      out.textContent = `HIBA: ${e.message}`;
    } finally {
      btn.disabled = false;
    }
  });
}

/* ---------------- SPEEDTEST ---------------- */

function initSpeedtest() {
  const runBtn = $("runSpeedtestBtn");
  if (!runBtn) return;
  const out = $("speedtestOut");
  const jobIdEl = $("speedtestJobId");

  async function poll(jobId) {
    const j = await fetchJSON(`/api/jobs/${encodeURIComponent(jobId)}`);
    out.textContent = `${j.status}: ${j.message || ""}`;
    if (j.status === "running" || j.status === "queued") {
      setTimeout(() => poll(jobId), 1200);
    } else {
      window.location.reload();
    }
  }

  runBtn.addEventListener("click", async () => {
    runBtn.disabled = true;
    out.textContent = "Indítás…";
    try {
      const res = await postJSON("/api/speedtest/start", {});
      jobIdEl.value = res.job_id;
      poll(res.job_id);
    } catch (e) {
      out.textContent = `HIBA: ${e.message}`;
    } finally {
      runBtn.disabled = false;
    }
  });
}

/* init */
document.addEventListener("DOMContentLoaded", () => {
  initHome();
  initSettings();
  initSpeedtest();
});
