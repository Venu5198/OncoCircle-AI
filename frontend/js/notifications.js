/* Toast notifications, Web Audio chime, Desktop notifications, and clipboard helpers */
window.LanApp = window.LanApp || {};

(function (ns) {
  const SOUND_KEY = "lan_messenger_sound";
  const DESKTOP_NOTIFY_KEY = "lan_messenger_desktop_notify";
  let audioCtx = null;

  function isSoundEnabled() {
    return localStorage.getItem(SOUND_KEY) !== "false";
  }

  function setSoundEnabled(val) {
    localStorage.setItem(SOUND_KEY, val ? "true" : "false");
  }

  function isDesktopNotifyEnabled() {
    return localStorage.getItem(DESKTOP_NOTIFY_KEY) === "true";
  }

  async function setDesktopNotifyEnabled(val) {
    if (val && typeof Notification !== "undefined" && Notification.permission === "default") {
      try {
        await Notification.requestPermission();
      } catch (_) {}
    }
    localStorage.setItem(DESKTOP_NOTIFY_KEY, val ? "true" : "false");
  }

  function playChime() {
    if (!isSoundEnabled()) return;
    try {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      if (!Ctx) return;
      if (!audioCtx) audioCtx = new Ctx();
      if (audioCtx.state === "suspended") audioCtx.resume().catch(() => {});

      const now = audioCtx.currentTime;
      const notes = [659.25, 880]; // soft E5 -> A5 chime
      notes.forEach((freq, idx) => {
        const osc = audioCtx.createOscillator();
        const gain = audioCtx.createGain();
        osc.type = "sine";
        osc.frequency.setValueAtTime(freq, now + idx * 0.08);
        gain.gain.setValueAtTime(0.001, now + idx * 0.08);
        gain.gain.exponentialRampToValueAtTime(0.08, now + idx * 0.08 + 0.02);
        gain.gain.exponentialRampToValueAtTime(0.001, now + idx * 0.08 + 0.18);
        osc.connect(gain);
        gain.connect(audioCtx.destination);
        osc.start(now + idx * 0.08);
        osc.stop(now + idx * 0.08 + 0.2);
      });
    } catch (_) {}
  }

  function notifyIncomingMessage(title, body, onClick) {
    playChime();
    if (!isDesktopNotifyEnabled() || typeof Notification === "undefined") return;
    if (Notification.permission !== "granted") return;
    try {
      const n = new Notification(title, { body: body.slice(0, 120), icon: "/assets/logo.svg" });
      n.onclick = () => {
        window.focus();
        if (onClick) onClick();
        n.close();
      };
    } catch (_) {}
  }

  const pendingUndos = new Set();

  function removeToastGracefully(el) {
    if (!el || el.dataset.toastClosing === "1") return;
    el.dataset.toastClosing = "1";
    const reduced = ns.craft?.isReducedMotion?.();
    if (reduced) {
      el.remove();
      return;
    }
    el.classList.add("is-leaving");
    setTimeout(() => el.remove(), 220);
  }

  function bindToastSwipeSpring(el, onDismiss) {
    if (!el || el.dataset.toastSwipeBound === "1") return;
    el.dataset.toastSwipeBound = "1";
    let startX = 0;
    let dx = 0;
    let dragging = false;

    el.addEventListener("pointerdown", (ev) => {
      if ((ev.button !== undefined && ev.button !== 0) || ev.target.closest("button")) return;
      startX = ev.clientX;
      dx = 0;
      dragging = true;
      el.classList.add("is-dragging");
    });

    el.addEventListener("pointermove", (ev) => {
      if (!dragging) return;
      const moveX = ev.clientX - startX;
      dx = moveX >= 0 ? moveX : moveX * 0.25; // rubber-band left, smooth slide right
      el.style.transform = `translate3d(${dx.toFixed(1)}px, 0, 0)`;
      if (dx > 0) el.style.opacity = String(Math.max(0.35, 1 - dx / 180));
    });

    const endDrag = () => {
      if (!dragging) return;
      dragging = false;
      el.classList.remove("is-dragging");
      if (dx >= 68) {
        if (typeof onDismiss === "function") onDismiss();
        else removeToastGracefully(el);
      } else {
        // Spring back smoothly when released before dismiss threshold
        el.style.transform = "";
        el.style.opacity = "";
      }
      dx = 0;
    };

    el.addEventListener("pointerup", endDrag);
    el.addEventListener("pointercancel", endDrag);
  }

  function showToast(message, type = "info", durationMs = 3000) {
    const container = document.getElementById("toast-container");
    if (!container) return;
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.textContent = message;
    container.appendChild(el);
    const t = setTimeout(() => removeToastGracefully(el), durationMs);
    bindToastSwipeSpring(el, () => {
      clearTimeout(t);
      removeToastGracefully(el);
    });
  }

  function toastWithUndo(message, onCommit, options = {}) {
    const container = document.getElementById("toast-container");
    if (!container || typeof onCommit !== "function") {
      if (typeof onCommit === "function") onCommit();
      return;
    }
    const delayMs = Number(options.delayMs || 5000);
    const el = document.createElement("div");
    el.className = "toast success toast-has-undo";
    const span = document.createElement("span");
    span.textContent = message;
    const undoBtn = document.createElement("button");
    undoBtn.type = "button";
    undoBtn.className = "toast-undo-btn";
    undoBtn.textContent = "Undo";
    const track = document.createElement("span");
    track.className = "toast-undo-track";
    track.setAttribute("aria-hidden", "true");
    const bar = document.createElement("span");
    bar.className = "toast-undo-bar";
    bar.style.animationDuration = `${delayMs}ms`;
    track.appendChild(bar);
    el.appendChild(span);
    el.appendChild(undoBtn);
    el.appendChild(track);
    container.appendChild(el);

    let settled = false;
    const entry = {
      flush: () => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        pendingUndos.delete(entry);
        removeToastGracefully(el);
        Promise.resolve(onCommit()).catch((err) => showToast(err?.message || "Action failed", "error"));
      },
    };
    const timer = setTimeout(entry.flush, delayMs);
    pendingUndos.add(entry);
    bindToastSwipeSpring(el, () => entry.flush());

    undoBtn.addEventListener("click", () => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      pendingUndos.delete(entry);
      removeToastGracefully(el);
      if (typeof options.onUndo === "function") options.onUndo();
      showToast("Cancelled — no changes saved", "info", 2400);
    });
  }

  if (typeof window !== "undefined") {
    window.addEventListener("pagehide", () => {
      Array.from(pendingUndos).forEach((e) => e.flush());
    });
  }

  function _editDistLe1(a, b) {
    if (a === b) return true;
    const la = a.length;
    const lb = b.length;
    if (Math.abs(la - lb) > 1) return false;
    if (la === lb) {
      let diff = 0;
      for (let i = 0; i < la; i++) {
        if (a[i] !== b[i]) {
          // Single adjacent transposition (e.g. "paitent" -> "patient")
          if (diff === 0 && i + 1 < la && a[i] === b[i + 1] && a[i + 1] === b[i]) {
            i++;
            diff++;
          } else {
            diff++;
          }
          if (diff > 1) return false;
        }
      }
      return diff <= 1;
    }
    const [shortStr, longStr] = la < lb ? [a, b] : [b, a];
    let i = 0;
    let j = 0;
    let skipped = false;
    while (i < shortStr.length && j < longStr.length) {
      if (shortStr[i] === longStr[j]) {
        i++;
        j++;
      } else if (skipped) {
        return false;
      } else {
        skipped = true;
        j++;
      }
    }
    return true;
  }

  function fuzzyMatch(haystack, query) {
    const q = String(query || "").trim().toLowerCase();
    if (!q) return true;
    const rawHay = String(haystack || "").toLowerCase();
    const normHay = rawHay.replace(/[\s\-_\/\.]+/g, "");
    const hayWords = rawHay.split(/[^a-z0-9]+/).filter((w) => w.length >= 4);
    const tokens = q.split(/\s+/).filter(Boolean);
    return tokens.every((tok) => {
      const nt = tok.replace(/[\s\-_\/\.]+/g, "");
      if (rawHay.includes(tok) || (nt && normHay.includes(nt))) return true;
      if (nt.length >= 4) {
        return hayWords.some((w) => _editDistLe1(nt, w) || (w.length > nt.length && _editDistLe1(nt, w.slice(0, nt.length + 1))));
      }
      return false;
    });
  }

  function formatFixableError(errOrMsg, context = "") {
    const raw = typeof errOrMsg === "string" ? errOrMsg : errOrMsg?.message || "Something went wrong";
    const low = raw.toLowerCase();
    if (low.includes("invalid username") || low.includes("incorrect") || low.includes("401")) {
      return "Incorrect username or password — check spelling & Caps Lock, or use the Hospital Claim tab if you have a Claim PIN.";
    }
    if (low.includes("claim code") || low.includes("not activated")) {
      return "Check your 8-character Claim Code on the Hospital Intake tab, or ask Hospital Intake to generate a new PIN.";
    }
    if (low.includes("already exists") || low.includes("taken")) {
      return "That username is already registered — try adding initials or numbers (e.g. anita_04).";
    }
    if (low.includes("network") || low.includes("failed to fetch")) {
      return `Connection paused${context ? ` while ${context}` : ""} — check Wi-Fi or local server and retry.`;
    }
    return raw;
  }

  async function copyText(text) {
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
        showToast("Copied to clipboard", "success");
        return true;
      }
    } catch (_) {
      // Fall through to textarea fallback for HTTP LAN origins
    }

    const ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    try {
      document.execCommand("copy");
      showToast("Copied to clipboard", "success");
      return true;
    } catch (_) {
      showToast("Could not copy automatically", "error");
      return false;
    } finally {
      ta.remove();
    }
  }

  let activeSpeakBtn = null;

  function stopSpeaking() {
    if (typeof window.speechSynthesis !== "undefined") {
      window.speechSynthesis.cancel();
    }
    if (activeSpeakBtn) {
      const label = activeSpeakBtn.dataset.origLabel || "🔊 Listen";
      if (ns.craft?.morphIcon) ns.craft.morphIcon(activeSpeakBtn, ns.api?.escapeHtml ? ns.api.escapeHtml(label) : label);
      else activeSpeakBtn.textContent = label;
      activeSpeakBtn.classList.remove("speaking");
      activeSpeakBtn = null;
    }
  }

  function speakText(text, btnEl = null) {
    if (typeof window.speechSynthesis === "undefined" || typeof SpeechSynthesisUtterance === "undefined") {
      showToast("Read aloud is unavailable in this browser", "info");
      return;
    }
    const clean = String(text || "").replace(/\*\*|__|`/g, "").replace(/\s+/g, " ").trim();
    if (!clean) return;
    if (btnEl && activeSpeakBtn === btnEl) {
      stopSpeaking();
      return;
    }
    stopSpeaking();
    const utt = new SpeechSynthesisUtterance(clean.slice(0, 2400));
    const langCode = ns.i18n?.getLang?.() || "en";
    const ttsLocaleMap = { hi: "hi-IN", te: "te-IN", ta: "ta-IN", en: "en-IN" };
    utt.lang = ttsLocaleMap[langCode] || "en-IN";
    utt.rate = 0.95;
    if (btnEl) {
      if (!btnEl.dataset.origLabel) btnEl.dataset.origLabel = btnEl.textContent.trim();
      if (ns.craft?.morphIcon) ns.craft.morphIcon(btnEl, "⏹ Stop");
      else btnEl.textContent = "⏹ Stop";
      btnEl.classList.add("speaking");
      activeSpeakBtn = btnEl;
    }
    utt.onend = stopSpeaking;
    utt.onerror = stopSpeaking;
    window.speechSynthesis.speak(utt);
  }

  let copyPopoverEl = null;

  function closeCopyForAiMenu() {
    if (copyPopoverEl) {
      copyPopoverEl.remove();
      copyPopoverEl = null;
    }
  }

  function openCopyForAiMenu(anchorBtn, payload) {
    if (!anchorBtn || !payload) return;
    if (copyPopoverEl && copyPopoverEl.dataset.owner === anchorBtn.id) {
      closeCopyForAiMenu();
      return;
    }
    closeCopyForAiMenu();
    const pop = document.createElement("div");
    pop.className = "copy-ai-popover";
    pop.setAttribute("role", "menu");
    pop.dataset.owner = anchorBtn.id || "btn";
    pop.innerHTML = `
      <button type="button" class="copy-ai-opt" data-act="ask">✨ Ask OncoGuide AI</button>
      <button type="button" class="copy-ai-opt" data-act="md">📋 Copy Summary</button>
      <button type="button" class="copy-ai-opt" data-act="prompt">💬 Copy Question</button>
    `;
    document.body.appendChild(pop);
    const rect = anchorBtn.getBoundingClientRect();
    const popW = Math.min(220, window.innerWidth - 20);
    const left = Math.max(10, Math.min(window.innerWidth - popW - 10, rect.right - popW));
    const top = Math.min(window.innerHeight - 140, rect.bottom + 6);
    pop.style.left = `${left}px`;
    pop.style.top = `${top}px`;
    ns.craft?.applyOriginPop(pop, anchorBtn);
    copyPopoverEl = pop;

    pop.querySelector('[data-act="ask"]').addEventListener("click", () => {
      closeCopyForAiMenu();
      if (ns.agent && typeof ns.agent.openWithPrompt === "function") {
        ns.agent.openWithPrompt(payload.prompt || payload.markdown || "", payload.convId || null, true);
      }
    });
    pop.querySelector('[data-act="md"]').addEventListener("click", () => {
      closeCopyForAiMenu();
      copyText(payload.markdown || payload.prompt || "");
    });
    pop.querySelector('[data-act="prompt"]').addEventListener("click", () => {
      closeCopyForAiMenu();
      copyText(payload.prompt || payload.markdown || "");
    });

    setTimeout(() => {
      const onDocClick = (ev) => {
        if (!pop.contains(ev.target) && ev.target !== anchorBtn) {
          closeCopyForAiMenu();
          document.removeEventListener("click", onDocClick);
        }
      };
      document.addEventListener("click", onDocClick);
    }, 0);
  }

  ns.notify = {
    toast: showToast,
    toastWithUndo,
    fuzzyMatch,
    formatFixableError,
    copyText,
    speakText,
    stopSpeaking,
    openCopyForAiMenu,
    closeCopyForAiMenu,
    playChime,
    notifyIncomingMessage,
    isSoundEnabled,
    setSoundEnabled,
    isDesktopNotifyEnabled,
    setDesktopNotifyEnabled,
  };

  // Global async error & offline/online network safety net
  let lastGlobalErrAt = 0;
  function notifyGlobalErrorOnce(msg) {
    const now = Date.now();
    if (now - lastGlobalErrAt < 4000) return;
    lastGlobalErrAt = now;
    showToast(msg, "error");
  }

  window.addEventListener("unhandledrejection", (event) => {
    const reason = event?.reason;
    const msg = reason && reason.message ? String(reason.message) : String(reason || "");
    if (!msg || reason?.name === "AbortError" || /ResizeObserver|play\(\) request was interrupted/i.test(msg)) return;
    notifyGlobalErrorOnce(msg.length <= 160 ? msg : "Something went wrong — please retry.");
  });

  window.addEventListener("error", (event) => {
    const msg = String(event?.message || "");
    if (!msg || /ResizeObserver loop|Script error\.?$/i.test(msg)) return;
    notifyGlobalErrorOnce(msg.length <= 160 ? msg : "Unexpected interface error — refresh if needed.");
  });

  window.addEventListener("offline", () => {
    showToast("You are offline — changes will retry once reconnected.", "error");
  });
  window.addEventListener("online", () => {
    showToast("Connection restored", "success");
  });
})(window.LanApp);
