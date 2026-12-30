/* File attachment upload, preview rendering, and authorized download */
window.LanApp = window.LanApp || {};

(function (ns) {
  const MAX_CLIENT_BYTES = 100 * 1024 * 1024;
  const pendingAttachments = [];
  const blobUrlCache = new Map();

  function getPending() {
    return pendingAttachments;
  }

  function clearPending() {
    pendingAttachments.length = 0;
    renderPending();
  }

  function renderPending() {
    const container = document.getElementById("pending-attachments");
    if (!container) return;
    if (pendingAttachments.length === 0) {
      container.classList.add("hidden");
      container.innerHTML = "";
      return;
    }
    container.classList.remove("hidden");
    container.innerHTML = "";
    pendingAttachments.forEach((att) => {
      const chip = document.createElement("span");
      chip.className = "pending-chip";
      chip.innerHTML = `<span>${ns.api.escapeHtml(att.original_filename)} (${ns.api.formatBytes(att.size)})</span>`;
      const rm = document.createElement("button");
      rm.type = "button";
      rm.textContent = "✕";
      rm.setAttribute("aria-label", "Remove attachment");
      rm.addEventListener("click", async () => {
        rm.disabled = true;
        try {
          await ns.api.del(`/api/attachments/${att.id}`);
        } catch (_) {}
        const idx = pendingAttachments.findIndex((a) => a.id === att.id);
        if (idx >= 0) pendingAttachments.splice(idx, 1);
        renderPending();
      });
      chip.appendChild(rm);
      container.appendChild(chip);
    });
  }

  async function uploadFile(file, conversationId, kind = "attachment", durationSeconds = null) {
    if (file.size > MAX_CLIENT_BYTES) {
      throw new Error(`"${file.name}" exceeds the 100 MB limit.`);
    }
    const form = new FormData();
    form.append("file", file);
    if (conversationId) form.append("conversation_id", conversationId);
    form.append("kind", kind);
    if (durationSeconds !== null) form.append("duration_seconds", String(durationSeconds));
    return await ns.api.post("/api/attachments", form);
  }

  async function handleFileSelection(files, conversationId) {
    for (const file of files) {
      try {
        ns.notify.toast(`Uploading ${file.name}...`, "info", 1800);
        const uploaded = await uploadFile(file, conversationId, "attachment");
        if (ns.chat?.getActiveConversation()?.id !== conversationId) {
          ns.api.del(`/api/attachments/${uploaded.id}`).catch(() => {});
          continue;
        }
        pendingAttachments.push(uploaded);
        renderPending();
      } catch (err) {
        ns.notify.toast(err.message, "error");
      }
    }
  }

  async function fetchAuthorizedBlobUrl(url) {
    if (blobUrlCache.has(url)) return blobUrlCache.get(url);
    const token = ns.api.getToken();
    const res = await fetch(url, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
      credentials: "same-origin",
    });
    if (!res.ok) throw new Error("Failed to load attachment");
    const blob = await res.blob();
    const objUrl = URL.createObjectURL(blob);
    blobUrlCache.set(url, objUrl);
    return objUrl;
  }

  async function downloadAttachment(att) {
    try {
      const objUrl = await fetchAuthorizedBlobUrl(`${att.download_url}?download=1`);
      const a = document.createElement("a");
      a.href = objUrl;
      a.download = att.original_filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
    } catch (err) {
      ns.notify.toast(err.message, "error");
    }
  }

  const activeWaveAudio = new Set();

  function formatDuration(sec) {
    if (!Number.isFinite(sec) || sec < 0) return "0:00";
    const m = Math.floor(sec / 60);
    const s = Math.floor(sec % 60);
    return `${m}:${String(s).padStart(2, "0")}`;
  }

  function seededPeaks(seedStr, count = 28) {
    let h = 2166136261;
    for (let i = 0; i < (seedStr || "").length; i++) {
      h ^= seedStr.charCodeAt(i);
      h = Math.imul(h, 16777619);
    }
    const bars = [];
    for (let i = 0; i < count; i++) {
      h ^= h << 13;
      h ^= h >>> 17;
      h ^= h << 5;
      const v = 0.25 + ((h >>> 0) % 75) / 100;
      bars.push(Number(v.toFixed(2)));
    }
    return bars;
  }

  async function extractPeaksFromBlobUrl(blobUrl, count = 28) {
    let ctx = null;
    try {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      if (!Ctx) return null;
      const res = await fetch(blobUrl);
      const buf = await res.arrayBuffer();
      ctx = new Ctx();
      const decoded = await ctx.decodeAudioData(buf);
      const ch = decoded.getChannelData(0);
      const step = Math.max(1, Math.floor(ch.length / count));
      const raw = [];
      let maxVal = 0.01;
      for (let i = 0; i < count; i++) {
        let sum = 0;
        const start = i * step;
        for (let j = 0; j < step && start + j < ch.length; j++) {
          sum += Math.abs(ch[start + j]);
        }
        const avg = sum / step;
        if (avg > maxVal) maxVal = avg;
        raw.push(avg);
      }
      return raw.map((v) => Math.max(0.18, Math.min(1, v / maxVal)));
    } catch (_) {
      return null;
    } finally {
      if (ctx) ctx.close().catch(() => {});
    }
  }

  function renderWaveformPlayer(wrap, att) {
    wrap.className = "att-voice";
    const player = document.createElement("div");
    player.className = "wf-player";

    const PLAY_SVG = `<svg class="wf-play-svg" width="12" height="12" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><polygon points="3.5,1.5 14.5,8 3.5,14.5"/></svg>`;
    const PAUSE_SVG = `<svg class="wf-pause-svg" width="12" height="12" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><rect x="3" y="2" width="3.5" height="12" rx="1"/><rect x="9.5" y="2" width="3.5" height="12" rx="1"/></svg>`;
    const playBtn = document.createElement("button");
    playBtn.type = "button";
    playBtn.className = "wf-play-btn";
    playBtn.setAttribute("aria-label", "Play voice message");
    playBtn.innerHTML = PLAY_SVG;

    const barsWrap = document.createElement("div");
    barsWrap.className = "wf-bars";
    barsWrap.setAttribute("role", "slider");
    barsWrap.setAttribute("aria-label", "Voice playback position");

    const meta = document.createElement("div");
    meta.className = "wf-meta";
    const timeEl = document.createElement("span");
    timeEl.textContent = formatDuration(att.duration_seconds || 0);
    const rates = [1, 1.25, 1.5];
    let rateIdx = 0;
    const speedBtn = document.createElement("button");
    speedBtn.type = "button";
    speedBtn.className = "wf-speed-btn";
    speedBtn.textContent = "1x";
    speedBtn.title = "Playback speed";
    meta.append(timeEl, speedBtn);

    const hasServerPeaks = Array.isArray(att.waveform_peaks) && att.waveform_peaks.length > 0;
    const peaks = hasServerPeaks ? att.waveform_peaks : seededPeaks(att.id || att.original_filename || "voice", 28);
    const barEls = peaks.map((lvl) => {
      const b = document.createElement("span");
      b.className = "wf-bar";
      b.style.height = `${Math.round(lvl * 28)}px`;
      barsWrap.appendChild(b);
      return b;
    });

    const audio = document.createElement("audio");
    audio.preload = "metadata";
    activeWaveAudio.add(audio);

    function syncProgress() {
      const dur = Number.isFinite(audio.duration) && audio.duration > 0 ? audio.duration : att.duration_seconds || 0;
      const pct = dur > 0 ? Math.min(1, audio.currentTime / dur) : 0;
      const litCount = Math.round(pct * barEls.length);
      barEls.forEach((b, idx) => b.classList.toggle("played", idx < litCount));
      timeEl.textContent = audio.paused && audio.currentTime === 0 ? formatDuration(dur) : formatDuration(audio.currentTime);
    }

    audio.addEventListener("loadedmetadata", syncProgress);
    audio.addEventListener("timeupdate", syncProgress);
    audio.addEventListener("play", () => {
      playBtn.innerHTML = PAUSE_SVG;
      playBtn.setAttribute("aria-label", "Pause voice message");
      activeWaveAudio.forEach((other) => {
        if (other !== audio && !other.paused) other.pause();
      });
    });
    audio.addEventListener("pause", () => {
      playBtn.innerHTML = PLAY_SVG;
      playBtn.setAttribute("aria-label", "Play voice message");
    });
    audio.addEventListener("ended", () => {
      audio.currentTime = 0;
      syncProgress();
    });

    playBtn.addEventListener("click", () => {
      if (!audio.src) return;
      if (audio.paused) audio.play().catch(() => {});
      else audio.pause();
    });

    speedBtn.addEventListener("click", () => {
      rateIdx = (rateIdx + 1) % rates.length;
      audio.playbackRate = rates[rateIdx];
      speedBtn.textContent = `${rates[rateIdx]}x`;
    });

    barsWrap.addEventListener("click", (e) => {
      const dur = Number.isFinite(audio.duration) && audio.duration > 0 ? audio.duration : 0;
      if (!dur) return;
      const rect = barsWrap.getBoundingClientRect();
      const ratio = Math.max(0, Math.min(1, (e.clientX - rect.left) / Math.max(1, rect.width)));
      audio.currentTime = ratio * dur;
      syncProgress();
    });

    fetchAuthorizedBlobUrl(att.download_url)
      .then((u) => {
        audio.src = u;
        if (!hasServerPeaks) {
          extractPeaksFromBlobUrl(u, barEls.length).then((realPeaks) => {
            if (!realPeaks) return;
            realPeaks.forEach((lvl, idx) => {
              if (barEls[idx]) barEls[idx].style.height = `${Math.round(lvl * 28)}px`;
            });
          });
        }
      })
      .catch(() => {});

    player.append(playBtn, barsWrap, meta);
    wrap.append(player, audio);
    return wrap;
  }

  function renderAttachmentElement(att) {
    const wrap = document.createElement("div");

    if (att.kind === "voice" || (att.mime_type && att.mime_type.startsWith("audio/"))) {
      return renderWaveformPlayer(wrap, att);
    }

    if (att.mime_type && att.mime_type.startsWith("image/")) {
      const img = document.createElement("img");
      img.className = "att-image";
      img.alt = att.original_filename;
      img.loading = "lazy";
      img.decoding = "async";
      ns.craft?.bindBlurUpImage?.(img);
      const loadAttImg = () => {
        fetchAuthorizedBlobUrl(att.download_url)
          .then((u) => {
            img.src = u;
          })
          .catch(() => {
            img.alt = "Image unavailable";
          });
      };
      if (blobUrlCache.has(att.download_url)) {
        img.src = blobUrlCache.get(att.download_url);
      } else if (ns.api?.observeLazyImage) {
        ns.api.observeLazyImage(img, loadAttImg);
      } else {
        loadAttImg();
      }
      img.addEventListener("click", () => {
        openImagePreview(att);
      });
      wrap.appendChild(img);
      return wrap;
    }

    if (att.mime_type && att.mime_type.startsWith("video/")) {
      const video = document.createElement("video");
      video.controls = true;
      video.preload = "metadata";
      video.style.maxWidth = "280px";
      video.style.maxHeight = "240px";
      video.style.borderRadius = "10px";
      fetchAuthorizedBlobUrl(att.download_url)
        .then((u) => {
          video.src = u;
        })
        .catch(() => {});
      wrap.appendChild(video);
      return wrap;
    }

    const fileBtn = document.createElement("button");
    fileBtn.type = "button";
    fileBtn.className = "att-file";
    fileBtn.innerHTML = `
      <span style="font-size:1.3rem;">📄</span>
      <span class="att-file-meta">
        <div class="att-file-name">${ns.api.escapeHtml(att.original_filename)}</div>
        <div class="att-file-size">${ns.api.formatBytes(att.size)}</div>
      </span>
      <span style="font-weight:700;">⬇</span>
    `;
    fileBtn.addEventListener("click", () => downloadAttachment(att));
    wrap.appendChild(fileBtn);
    return wrap;
  }

  function openImagePreview(att) {
    const backdrop = document.getElementById("modal-backdrop");
    const card = document.getElementById("modal-card");
    card.innerHTML = `
      <div class="modal-header">
        <h3>${ns.api.escapeHtml(att.original_filename)}</h3>
        <button type="button" class="icon-btn" id="modal-close-img">✕</button>
      </div>
      <div style="text-align:center;">
        <img id="preview-full-img" loading="lazy" decoding="async" style="max-width:100%;max-height:65dvh;border-radius:10px;" alt="${ns.api.escapeHtml(att.original_filename)}" />
      </div>
      <div style="margin-top:12px;display:flex;justify-content:flex-end;">
        <button type="button" class="btn btn-primary" id="preview-dl-btn">Download</button>
      </div>
    `;
    backdrop.classList.remove("hidden");
    const fullImgEl = document.getElementById("preview-full-img");
    ns.craft?.bindBlurUpImage?.(fullImgEl);
    fetchAuthorizedBlobUrl(att.download_url)
      .then((u) => {
        const img = document.getElementById("preview-full-img");
        if (img) img.src = u;
      })
      .catch((err) => {
        ns.notify.toast(err.message || "Failed to load attachment preview", "error");
      });
    document.getElementById("modal-close-img").addEventListener("click", () => backdrop.classList.add("hidden"));
    document.getElementById("preview-dl-btn").addEventListener("click", () => downloadAttachment(att));
  }

  ns.attachments = {
    getPending,
    clearPending,
    uploadFile,
    handleFileSelection,
    renderAttachmentElement,
    downloadAttachment,
    openImagePreview,
    fetchAuthorizedBlobUrl,
  };
})(window.LanApp);
