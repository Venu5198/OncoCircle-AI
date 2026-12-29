/* OncoCircle AI — High-craft accessible UI micro-interactions
 * Accessibility guardrail: every non-essential motion flattens cleanly under
 * `prefers-reduced-motion: reduce` and `body.neuropathy-mode` (Big Tap).
 */
(function (ns) {
  "use strict";

  function isReducedMotion() {
    if (typeof document !== "undefined" && document.body?.classList?.contains("neuropathy-mode")) {
      return true;
    }
    return Boolean(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  }

  // 01. Animated Mode / Reading-Density Switch (View Transition API + smooth token morph fallback)
  function animateModeSwitch(mutatorFn) {
    if (typeof mutatorFn !== "function") return;
    if (isReducedMotion()) {
      mutatorFn();
      return;
    }
    if (typeof document.startViewTransition === "function") {
      try {
        document.startViewTransition(() => mutatorFn());
        return;
      } catch (_) {}
    }
    document.body.classList.add("craft-mode-morph");
    mutatorFn();
    setTimeout(() => document.body.classList.remove("craft-mode-morph"), 300);
  }

  // 1. Tab Pill Glide: leading edge stretches first, trailing edge catches up
  function animateTabGlider(navEl, gliderEl, activeBtn) {
    if (!navEl || !gliderEl || !activeBtn || !activeBtn.offsetWidth) return;
    const targetLeft = activeBtn.offsetLeft;
    const targetWidth = activeBtn.offsetWidth;
    const prev = navEl._craftPrevGlider;

    navEl.classList.add("has-glider");
    if (navEl._craftGliderTimer) {
      clearTimeout(navEl._craftGliderTimer);
      navEl._craftGliderTimer = null;
    }

    if (!prev || isReducedMotion() || (prev.left === targetLeft && prev.width === targetWidth)) {
      gliderEl.classList.remove("is-gliding-lead");
      gliderEl.style.width = `${targetWidth}px`;
      gliderEl.style.transform = `translate3d(${targetLeft}px, 0, 0)`;
      navEl._craftPrevGlider = { left: targetLeft, width: targetWidth };
      return;
    }

    const stretchLeft = Math.min(prev.left, targetLeft);
    const stretchRight = Math.max(prev.left + prev.width, targetLeft + targetWidth);
    const stretchWidth = Math.max(targetWidth, stretchRight - stretchLeft);

    gliderEl.classList.add("is-gliding-lead");
    gliderEl.style.width = `${stretchWidth}px`;
    gliderEl.style.transform = `translate3d(${stretchLeft}px, 0, 0)`;

    navEl._craftGliderTimer = setTimeout(() => {
      gliderEl.classList.remove("is-gliding-lead");
      gliderEl.style.width = `${targetWidth}px`;
      gliderEl.style.transform = `translate3d(${targetLeft}px, 0, 0)`;
      navEl._craftGliderTimer = null;
    }, 95);

    navEl._craftPrevGlider = { left: targetLeft, width: targetWidth };
  }

  // 2. Hold-to-Confirm: fills smoothly while held, drains back on early release
  let lastHoldHintAt = 0;
  function bindHoldConfirm(el, options = {}) {
    if (!el || el.dataset.craftHoldBound === "1") return;
    el.dataset.craftHoldBound = "1";
    const durationMs = Number(options.durationMs || 850);
    const hintText = options.hintText || "Hold briefly to confirm delete";
    const onConfirm = options.onConfirm;
    if (typeof onConfirm !== "function") return;

    el.classList.add("craft-hold-btn");
    if (!el.getAttribute("title")) {
      el.setAttribute("title", `${hintText} (Hold)`);
    }

    let rafId = null;
    let startAt = 0;
    let holding = false;
    let busy = false;
    let pointerInside = false;

    const resetBar = () => {
      holding = false;
      el.classList.remove("is-holding");
      el.classList.add("is-draining");
      el.style.setProperty("--craft-hold-pct", "0%");
      setTimeout(() => el.classList.remove("is-draining"), 260);
    };

    const runConfirm = async () => {
      if (busy) return;
      busy = true;
      el.classList.remove("is-holding", "is-draining");
      el.classList.add("is-confirmed");
      el.style.setProperty("--craft-hold-pct", "100%");
      try {
        await onConfirm(el);
      } finally {
        busy = false;
        if (document.body.contains(el)) {
          el.classList.remove("is-confirmed");
          el.style.setProperty("--craft-hold-pct", "0%");
        }
      }
    };

    const tick = (now) => {
      if (!holding) return;
      const pct = Math.min(1, (now - startAt) / durationMs);
      el.style.setProperty("--craft-hold-pct", `${(pct * 100).toFixed(1)}%`);
      if (pct >= 1) {
        holding = false;
        rafId = null;
        runConfirm();
        return;
      }
      rafId = requestAnimationFrame(tick);
    };

    el.addEventListener("pointerdown", (ev) => {
      if (busy || (ev.button !== undefined && ev.button !== 0)) return;
      ev.preventDefault();
      if (isReducedMotion() && options.instantInAccessibleMode) {
        runConfirm();
        return;
      }
      holding = true;
      pointerInside = true;
      startAt = performance.now();
      el.classList.remove("is-draining", "is-confirmed");
      el.classList.add("is-holding");
      el.style.setProperty("--craft-hold-pct", "4%");
      try {
        el.setPointerCapture?.(ev.pointerId);
      } catch (_) {}
      if (rafId) cancelAnimationFrame(rafId);
      rafId = requestAnimationFrame(tick);
    });

    const cancelHold = (wasRelease) => {
      if (!holding) return;
      const heldMs = performance.now() - startAt;
      if (rafId) {
        cancelAnimationFrame(rafId);
        rafId = null;
      }
      resetBar();
      if (wasRelease && heldMs < durationMs && heldMs > 20 && pointerInside) {
        const now = Date.now();
        if (now - lastHoldHintAt > 1800) {
          lastHoldHintAt = now;
          ns.notify?.toast?.(hintText, "info", 1900);
        }
      }
    };

    el.addEventListener("pointerup", (ev) => {
      try {
        el.releasePointerCapture?.(ev.pointerId);
      } catch (_) {}
      cancelHold(true);
    });
    el.addEventListener("pointercancel", () => cancelHold(false));
    el.addEventListener("pointerleave", () => {
      pointerInside = false;
      cancelHold(false);
    });

    // Keyboard accessibility: Enter or Space remains immediate & barrier-free
    el.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" || ev.key === " ") {
        ev.preventDefault();
        runConfirm();
      }
    });
  }

  // 3. Button-to-Progress Morph: button -> inline progress pill -> spring checkmark -> restore
  async function withButtonProgress(btn, asyncFn, options = {}) {
    if (!btn) return asyncFn();
    if (btn.dataset.craftBusy === "1") return undefined;

    const loadingLabel = options.loadingLabel || "Saving…";
    const doneLabel = options.doneLabel || "Saved";
    const originalHtml = btn.innerHTML;
    const originalMinW = btn.style.minWidth || "";
    const lockedWidth = Math.max(btn.offsetWidth || 0, 96);

    btn.dataset.craftBusy = "1";
    btn.disabled = true;
    btn.style.minWidth = `${lockedWidth}px`;
    btn.classList.add("craft-progress-btn", "is-progress");
    btn.classList.remove("is-done");
    btn.innerHTML = `<span class="craft-prog-track"><span class="craft-prog-bar"></span></span><span class="craft-prog-label">${ns.api?.escapeHtml ? ns.api.escapeHtml(loadingLabel) : loadingLabel}</span>`;

    try {
      const result = await asyncFn();
      if (document.body.contains(btn)) {
        btn.classList.remove("is-progress");
        btn.classList.add("is-done");
        btn.innerHTML = `<span class="craft-prog-check" aria-hidden="true">✓</span><span class="craft-prog-label">${ns.api?.escapeHtml ? ns.api.escapeHtml(doneLabel) : doneLabel}</span>`;
        const settleMs = isReducedMotion() ? 280 : 820;
        setTimeout(() => {
          if (!document.body.contains(btn)) return;
          btn.classList.remove("is-done");
          btn.innerHTML = originalHtml;
          btn.style.minWidth = originalMinW;
          btn.disabled = false;
          delete btn.dataset.craftBusy;
        }, settleMs);
      } else {
        delete btn.dataset.craftBusy;
      }
      return result;
    } catch (err) {
      if (document.body.contains(btn)) {
        btn.classList.remove("is-progress", "is-done");
        btn.innerHTML = originalHtml;
        btn.style.minWidth = originalMinW;
        btn.disabled = false;
      }
      delete btn.dataset.craftBusy;
      throw err;
    }
  }

  // 4. Origin-Aware Menu / Popover / Modal: grows from the exact trigger clicked
  function applyOriginPop(menuEl, anchorElOrXY) {
    if (!menuEl) return;
    let ax = null;
    let ay = null;
    if (anchorElOrXY && typeof anchorElOrXY.getBoundingClientRect === "function") {
      const r = anchorElOrXY.getBoundingClientRect();
      if (r.width || r.height) {
        ax = r.left + r.width / 2;
        ay = r.top + r.height / 2;
      }
    } else if (anchorElOrXY && typeof anchorElOrXY.x === "number" && typeof anchorElOrXY.y === "number") {
      ax = anchorElOrXY.x;
      ay = anchorElOrXY.y;
    }

    if (ax !== null && ay !== null) {
      const mr = menuEl.getBoundingClientRect();
      const ox = Math.max(0, Math.min(mr.width || 220, ax - mr.left));
      const oy = Math.max(0, Math.min(mr.height || 180, ay - mr.top));
      menuEl.style.transformOrigin = `${ox.toFixed(0)}px ${oy.toFixed(0)}px`;
    } else {
      menuEl.style.transformOrigin = "top right";
    }

    menuEl.classList.remove("craft-origin-pop");
    void menuEl.offsetWidth;
    menuEl.classList.add("craft-origin-pop");
  }

  // 5. Search Expand: pill unrolls smoothly into full field when tapped or focused
  function initExpandSearch(wrapEl, inputEl, triggerBtn) {
    if (!wrapEl || !inputEl) return;
    const syncState = () => {
      const active = document.activeElement === inputEl || (inputEl.value || "").trim().length > 0;
      wrapEl.classList.toggle("is-expanded", active);
    };
    triggerBtn?.addEventListener("click", () => {
      wrapEl.classList.add("is-expanded");
      setTimeout(() => inputEl.focus(), 40);
    });
    inputEl.addEventListener("focus", syncState);
    inputEl.addEventListener("blur", () => {
      setTimeout(syncState, 90);
    });
    inputEl.addEventListener("input", syncState);
    syncState();
  }

  // 6. Skeleton Handoff: blurred-shimmer reveal replacing empty load flash
  function renderSkeletonHud(container, variant = "patient") {
    if (!container) return;
    if (variant === "admin") {
      container.innerHTML = `
        <div class="hud-container craft-skeleton-shell" aria-busy="true" aria-label="Loading hospital intake desk">
          <div class="admin-kpi-grid">
            <div class="hud-card admin-kpi-card craft-sk-block"><div class="craft-sk-line w60"></div><div class="craft-sk-line w40"></div></div>
            <div class="hud-card admin-kpi-card craft-sk-block"><div class="craft-sk-line w60"></div><div class="craft-sk-line w40"></div></div>
            <div class="hud-card admin-kpi-card craft-sk-block"><div class="craft-sk-line w60"></div><div class="craft-sk-line w40"></div></div>
            <div class="hud-card admin-kpi-card craft-sk-block"><div class="craft-sk-line w60"></div><div class="craft-sk-line w40"></div></div>
          </div>
          <div class="admin-desk">
            <aside class="clin-roster craft-sk-block"><div class="craft-sk-line w60"></div><div class="craft-sk-pill"></div><div class="craft-sk-pill"></div><div class="craft-sk-pill"></div></aside>
            <main class="clin-main"><div class="hud-card craft-sk-block" style="min-height:240px;"><div class="craft-sk-line w50"></div><div class="craft-sk-box"></div></div></main>
          </div>
        </div>
      `;
      return;
    }
    if (variant === "clinician") {
      container.innerHTML = `
        <div class="clin-shell craft-skeleton-shell" aria-busy="true" aria-label="Loading clinician desk">
          <aside class="clin-col clin-roster-col">
            <div class="hud-card craft-sk-block">
              <div class="craft-sk-line w60"></div>
              <div class="craft-sk-pill"></div>
              <div class="craft-sk-pill"></div>
              <div class="craft-sk-pill"></div>
            </div>
          </aside>
          <section class="clin-main-grid">
            <div class="hud-card clin-span-12 craft-sk-block"><div class="craft-sk-line w50"></div><div class="craft-sk-line w90"></div></div>
            <div class="hud-card clin-span-7 craft-sk-block" style="min-height:300px;"><div class="craft-sk-line w40"></div><div class="craft-sk-box"></div></div>
            <div class="hud-card clin-span-5 craft-sk-block" style="min-height:300px;"><div class="craft-sk-line w60"></div><div class="craft-sk-box"></div></div>
          </section>
        </div>
      `;
      return;
    }
    if (variant === "family") {
      container.innerHTML = `
        <div class="hud-container craft-skeleton-shell" aria-busy="true" aria-label="Loading family support">
          <div class="hud-card craft-sk-block"><div class="craft-sk-line w50"></div><div class="craft-sk-line w80"></div></div>
          <div class="hud-bento-grid">
            <div class="hud-card bento-span-7 craft-sk-block"><div class="craft-sk-line w60"></div><div class="craft-sk-box"></div></div>
            <div class="hud-card bento-span-5 craft-sk-block"><div class="craft-sk-line w50"></div><div class="craft-sk-box"></div></div>
          </div>
        </div>
      `;
      return;
    }
    container.innerHTML = `
      <div class="hud-container craft-skeleton-shell" aria-busy="true" aria-label="Loading oncology care overview">
        <div class="hud-card craft-sk-block"><div class="craft-sk-line w40"></div><div class="craft-sk-line w80"></div></div>
        <div class="hud-bento-grid">
          <div class="hud-card bento-span-4 craft-sk-block"><div class="craft-sk-line w60"></div><div class="craft-sk-box"></div></div>
          <div class="hud-card bento-span-4 craft-sk-block"><div class="craft-sk-line w50"></div><div class="craft-sk-box"></div></div>
          <div class="hud-card bento-span-4 craft-sk-block"><div class="craft-sk-line w60"></div><div class="craft-sk-box"></div></div>
        </div>
      </div>
    `;
  }

  function markSkeletonHandoff(targetEl) {
    if (!targetEl || isReducedMotion()) return;
    targetEl.classList.remove("craft-handoff-reveal");
    void targetEl.offsetWidth;
    targetEl.classList.add("craft-handoff-reveal");
    setTimeout(() => {
      targetEl.classList.remove("craft-handoff-reveal");
    }, 340);
  }

  // 7. Liquid Heart: fills up like a glass with a sloshing wave crest then settles cleanly
  function spawnCalmHeart(anchorEl) {
    if (!anchorEl || isReducedMotion()) return;
    requestAnimationFrame(() => {
      const rect = anchorEl.getBoundingClientRect();
      if (!rect.width) return;
      const uid = `ch-${Date.now()}-${Math.floor(Math.random() * 999)}`;
      const heart = document.createElement("span");
      heart.className = "craft-care-heart";
      heart.setAttribute("aria-hidden", "true");
      heart.innerHTML = `
        <svg viewBox="0 0 24 24" width="28" height="28" aria-hidden="true">
          <defs>
            <linearGradient id="${uid}-grad" x1="0" y1="1" x2="0" y2="0">
              <stop offset="0%" stop-color="#be123c"/>
              <stop offset="65%" stop-color="#e11d48"/>
              <stop offset="100%" stop-color="#fb7185"/>
            </linearGradient>
            <clipPath id="${uid}-clip">
              <path d="M12 21.35l-1.45-1.32C5.4 15.36 2 12.28 2 8.5 2 5.42 4.42 3 7.5 3c1.74 0 3.41.81 4.5 2.09C13.09 3.81 14.76 3 16.5 3 19.58 3 22 5.42 22 8.5c0 3.78-3.4 6.86-8.55 11.54L12 21.35z"/>
            </clipPath>
          </defs>
          <path class="craft-heart-outline" d="M12 21.35l-1.45-1.32C5.4 15.36 2 12.28 2 8.5 2 5.42 4.42 3 7.5 3c1.74 0 3.41.81 4.5 2.09C13.09 3.81 14.76 3 16.5 3 19.58 3 22 5.42 22 8.5c0 3.78-3.4 6.86-8.55 11.54L12 21.35z"/>
          <g clip-path="url(#${uid}-clip)">
            <g class="craft-heart-wave-group">
              <path fill="url(#${uid}-grad)" d="M-12 24 L-12 3 Q-6 0 0 3 T12 3 T24 3 T36 3 L36 26 Z"/>
            </g>
          </g>
        </svg>
      `;
      heart.style.left = `${rect.left + rect.width / 2 - 14}px`;
      heart.style.top = `${rect.top - 10}px`;
      document.body.appendChild(heart);
      setTimeout(() => heart.remove(), 920);
    });
  }

  // 05. Elastic Overscroll (GPU rubber-band at scroll boundaries, zero layout shift)
  function bindElasticScroll(el) {
    if (!el || el.dataset.craftElastic === "1") return;
    el.dataset.craftElastic = "1";
    el.classList.add("craft-elastic-target");
    let snapTimer = null;
    let currentOffset = 0;

    const bounceBack = () => {
      if (snapTimer) clearTimeout(snapTimer);
      snapTimer = setTimeout(() => {
        currentOffset = 0;
        el.style.transform = "";
      }, 95);
    };

    el.addEventListener(
      "wheel",
      (ev) => {
        if (isReducedMotion() || Math.abs(ev.deltaY) < 4) return;
        const atTop = el.scrollTop <= 1 && ev.deltaY < 0;
        const atBottom = el.scrollTop + el.clientHeight >= el.scrollHeight - 2 && ev.deltaY > 0;
        if (!atTop && !atBottom) return;
        const impulse = atTop ? Math.min(12, Math.abs(ev.deltaY) * 0.14) : -Math.min(12, Math.abs(ev.deltaY) * 0.14);
        currentOffset = Math.max(-12, Math.min(12, impulse));
        el.style.transform = `translate3d(0, ${currentOffset.toFixed(1)}px, 0)`;
        bounceBack();
      },
      { passive: true }
    );
  }

  // 06. Swipe-to-Action (Horizontal swipe gesture on Care Room messages -> Reply)
  function bindSwipeToAction(rowEl, options = {}) {
    if (!rowEl || rowEl.dataset.craftSwipeBound === "1") return;
    rowEl.dataset.craftSwipeBound = "1";
    const onTrigger = options.onTrigger;
    if (typeof onTrigger !== "function") return;

    const bubble = rowEl.querySelector(".message-bubble");
    if (!bubble) return;
    const hint = document.createElement("span");
    hint.className = "craft-swipe-hint";
    hint.textContent = options.label || "↩ Reply";
    rowEl.appendChild(hint);

    let startX = 0;
    let startY = 0;
    let lastX = 0;
    let lastT = 0;
    let tiltDeg = 0;
    let dragging = false;
    let dx = 0;

    rowEl.addEventListener("pointerdown", (ev) => {
      if (isReducedMotion() || (ev.button !== undefined && ev.button !== 0)) return;
      if (ev.target && ev.target.closest && ev.target.closest("button, a, input, textarea, select")) return;
      startX = ev.clientX;
      startY = ev.clientY;
      lastX = ev.clientX;
      lastT = performance.now();
      tiltDeg = 0;
      dx = 0;
      dragging = true;
    });

    rowEl.addEventListener("pointermove", (ev) => {
      if (!dragging) return;
      const moveX = ev.clientX - startX;
      const moveY = ev.clientY - startY;
      if (Math.abs(moveY) > Math.abs(moveX) && Math.abs(moveX) < 14) {
        dragging = false;
        return;
      }
      const now = performance.now();
      const dt = Math.max(8, now - lastT);
      const vx = (ev.clientX - lastX) / dt;
      lastX = ev.clientX;
      lastT = now;
      // 09. Velocity Tilt: bubble swings slightly with drag velocity, settling back on release
      tiltDeg = Math.max(-4.5, Math.min(4.5, tiltDeg * 0.45 + vx * 2.8));

      if (moveX <= 6) {
        dx = 0;
        bubble.style.transform = Math.abs(tiltDeg) > 0.25 ? `rotate(${tiltDeg.toFixed(2)}deg)` : "";
        hint.style.opacity = "0";
        rowEl.classList.remove("is-swiping", "swipe-armed");
        return;
      }
      dx = Math.min(72, moveX * 0.65);
      rowEl.classList.add("is-swiping");
      rowEl.classList.toggle("swipe-armed", dx >= 48);
      bubble.style.transform = `translate3d(${dx.toFixed(1)}px, 0, 0) rotate(${tiltDeg.toFixed(2)}deg)`;
      hint.style.opacity = Math.min(1, dx / 44).toFixed(2);
      hint.style.transform = `translateY(-50%) scale(${(0.78 + Math.min(0.28, dx / 180)).toFixed(2)})`;
    });

    const endSwipe = () => {
      if (!dragging) return;
      dragging = false;
      const armed = dx >= 48;
      rowEl.classList.remove("is-swiping", "swipe-armed");
      bubble.style.transition = "transform 280ms cubic-bezier(0.22, 1, 0.36, 1)";
      bubble.style.transform = "";
      hint.style.opacity = "0";
      setTimeout(() => {
        bubble.style.transition = "";
      }, 290);
      if (armed) onTrigger();
      dx = 0;
      tiltDeg = 0;
    };

    rowEl.addEventListener("pointerup", endSwipe);
    rowEl.addEventListener("pointercancel", endSwipe);
  }

  // 08. Selection-Aware Floating Toolbar (Copy | Ask OncoGuide AI | Listen)
  let selectionBarEl = null;
  function initSelectionToolbar() {
    if (typeof document === "undefined" || document.body?.dataset?.craftSelInit === "1") return;
    if (document.body) document.body.dataset.craftSelInit = "1";

    const hideBar = () => {
      if (selectionBarEl) selectionBarEl.classList.add("hidden");
    };

    const ensureBar = () => {
      if (selectionBarEl) return selectionBarEl;
      selectionBarEl = document.createElement("div");
      selectionBarEl.id = "craft-selection-toolbar";
      selectionBarEl.className = "craft-selection-bar hidden";
      selectionBarEl.setAttribute("role", "toolbar");
      selectionBarEl.setAttribute("aria-label", "Selected text actions");
      selectionBarEl.innerHTML = `
        <button type="button" class="craft-sel-btn" data-act="copy">📋 Copy</button>
        <button type="button" class="craft-sel-btn" data-act="ai">✨ Ask OncoGuide AI</button>
        <button type="button" class="craft-sel-btn" data-act="speak">🔊 Listen</button>
      `;
      selectionBarEl.addEventListener("mousedown", (e) => e.preventDefault());
      selectionBarEl.addEventListener("click", (e) => {
        const btn = e.target.closest(".craft-sel-btn");
        if (!btn) return;
        const text = selectionBarEl.dataset.selectedText || "";
        const act = btn.dataset.act;
        if (!text) return;
        if (act === "copy") {
          ns.notify?.copyText?.(text);
          hideBar();
          window.getSelection?.()?.removeAllRanges?.();
        } else if (act === "ai") {
          hideBar();
          window.getSelection?.()?.removeAllRanges?.();
          if (ns.agent?.openWithPrompt) {
            const conv = ns.chat?.getActiveConversation?.();
            ns.agent.openWithPrompt(`Please explain this clinical phrase in plain, calm language: "${text.slice(0, 420)}"`, conv?.id || null);
          } else {
            ns.notify?.toast?.("OncoGuide AI is available on patient/clinician views", "info");
          }
        } else if (act === "speak") {
          ns.notify?.speakText?.(text, btn);
        }
      });
      document.body.appendChild(selectionBarEl);
      return selectionBarEl;
    };

    const updateFromSelection = () => {
      const sel = window.getSelection?.();
      if (!sel || sel.isCollapsed || !sel.rangeCount) {
        hideBar();
        return;
      }
      const text = sel.toString().trim();
      if (text.length < 6) {
        hideBar();
        return;
      }
      const anchorNode = sel.anchorNode?.nodeType === 3 ? sel.anchorNode.parentElement : sel.anchorNode;
      const inClinicalSurface = anchorNode && anchorNode.closest && anchorNode.closest(".message-text, .report-card, .agent-turn, .clin-soap-card, .bm3d-focus-card");
      if (!inClinicalSurface) {
        hideBar();
        return;
      }
      const rect = sel.getRangeAt(0).getBoundingClientRect();
      if (!rect || (!rect.width && !rect.height)) {
        hideBar();
        return;
      }
      const bar = ensureBar();
      bar.dataset.selectedText = text;
      bar.classList.remove("hidden");
      const barW = bar.offsetWidth || 250;
      const left = Math.max(10, Math.min(window.innerWidth - barW - 10, rect.left + rect.width / 2 - barW / 2));
      const top = Math.max(10, rect.top - 42);
      bar.style.left = `${left.toFixed(0)}px`;
      bar.style.top = `${top.toFixed(0)}px`;
    };

    document.addEventListener("mouseup", () => setTimeout(updateFromSelection, 20));
    document.addEventListener("keyup", () => setTimeout(updateFromSelection, 30));
    document.addEventListener("selectionchange", () => {
      const sel = window.getSelection?.();
      if (!sel || sel.isCollapsed) hideBar();
    });
  }

  // 09. Particle Burst Feedback (Positive clinical milestones)
  function spawnParticleBurst(anchorEl) {
    if (!anchorEl || isReducedMotion()) return;
    requestAnimationFrame(() => {
      const rect = anchorEl.getBoundingClientRect();
      if (!rect.width && !rect.height) return;
      const cx = rect.left + rect.width / 2;
      const cy = rect.top + rect.height / 2;
      const colors = ["#0d9488", "#10b981", "#38bdf8", "#f59e0b", "#14b8a6"];
      const count = 8;
      for (let i = 0; i < count; i++) {
        const dot = document.createElement("span");
        dot.className = "craft-burst-dot";
        dot.setAttribute("aria-hidden", "true");
        const angle = (Math.PI * 2 * i) / count + (i % 2 ? 0.18 : -0.14);
        const dist = 22 + (i % 3) * 8;
        dot.style.left = `${cx - 3}px`;
        dot.style.top = `${cy - 3}px`;
        dot.style.background = colors[i % colors.length];
        dot.style.setProperty("--tx", `${(Math.cos(angle) * dist).toFixed(1)}px`);
        dot.style.setProperty("--ty", `${(Math.sin(angle) * dist - 6).toFixed(1)}px`);
        document.body.appendChild(dot);
        setTimeout(() => dot.remove(), 560);
      }
    });
  }

  // 03. Number Counter: smooth ease-out count-up for clinical KPIs & rings (interruptible)
  const counterVals = new WeakMap();
  const counterRafs = new WeakMap();
  function animateCounters(rootEl) {
    if (!rootEl) return;
    const targets = rootEl.querySelectorAll("[data-count-to]");
    targets.forEach((el) => {
      const target = Number(el.dataset.countTo);
      if (!Number.isFinite(target)) return;
      const suffix = el.dataset.countSuffix || "";
      const prefix = el.dataset.countPrefix || "";
      const prevRaf = counterRafs.get(el);
      if (prevRaf) cancelAnimationFrame(prevRaf);

      if (isReducedMotion()) {
        el.textContent = `${prefix}${Math.round(target)}${suffix}`;
        counterVals.set(el, target);
        return;
      }

      const key = el.dataset.countKey || "";
      const lastStored = key && animateCounters._cache ? animateCounters._cache[key] : counterVals.get(el);
      const from = Number.isFinite(lastStored) ? lastStored : 0;
      if (from === target) {
        el.textContent = `${prefix}${Math.round(target)}${suffix}`;
        return;
      }

      const startAt = performance.now();
      const duration = 350;
      const step = (now) => {
        const t = Math.min(1, (now - startAt) / duration);
        const eased = 1 - Math.pow(1 - t, 3);
        const val = from + (target - from) * eased;
        el.textContent = `${prefix}${Math.round(val)}${suffix}`;
        if (key) {
          animateCounters._cache = animateCounters._cache || {};
          animateCounters._cache[key] = val;
        }
        counterVals.set(el, val);
        if (t < 1 && document.body.contains(el)) {
          counterRafs.set(el, requestAnimationFrame(step));
        } else {
          el.textContent = `${prefix}${Math.round(target)}${suffix}`;
          counterVals.set(el, target);
          if (key && animateCounters._cache) animateCounters._cache[key] = target;
          counterRafs.delete(el);
        }
      };
      counterRafs.set(el, requestAnimationFrame(step));
    });
  }

  // 03. Magnetic Buttons (Button leans toward cursor; inner label leans further — gated to fine pointer)
  function isFinePointer() {
    return Boolean(window.matchMedia && window.matchMedia("(hover: hover) and (pointer: fine)").matches);
  }

  function bindMagneticButtons(rootEl) {
    if (!rootEl || !isFinePointer() || isReducedMotion()) return;
    rootEl.querySelectorAll(".craft-magnetic").forEach((btn) => {
      if (btn.dataset.craftMagBound === "1") return;
      btn.dataset.craftMagBound = "1";
      if (!btn.querySelector(".craft-mag-label") && !btn.querySelector("input, select")) {
        const span = document.createElement("span");
        span.className = "craft-mag-label";
        while (btn.firstChild) span.appendChild(btn.firstChild);
        btn.appendChild(span);
      }
      const labelEl = btn.querySelector(".craft-mag-label");
      btn.addEventListener("pointermove", (e) => {
        if (isReducedMotion()) {
          btn.style.transform = "";
          if (labelEl) labelEl.style.transform = "";
          return;
        }
        const r = btn.getBoundingClientRect();
        if (!r.width || !r.height) return;
        const nx = (e.clientX - (r.left + r.width / 2)) / (r.width / 2);
        const ny = (e.clientY - (r.top + r.height / 2)) / (r.height / 2);
        const dx = nx * 2.8;
        const dy = ny * 2.2;
        btn.style.transform = `translate3d(${dx.toFixed(1)}px, ${dy.toFixed(1)}px, 0)`;
        if (labelEl) {
          labelEl.style.transform = `translate3d(${(nx * 2.2).toFixed(1)}px, ${(ny * 1.6).toFixed(1)}px, 0)`;
        }
      });
      btn.addEventListener("pointerleave", () => {
        btn.style.transform = "";
        if (labelEl) labelEl.style.transform = "";
      });
    });
  }

  // 09b. Velocity Tilt helper for horizontal swipe/drag cards
  function bindVelocityTilt(el, maxDeg = 4.2) {
    if (!el || el.dataset.craftVelTilt === "1") return;
    el.dataset.craftVelTilt = "1";
    let dragging = false;
    let lastX = 0;
    let lastT = 0;
    let angle = 0;
    el.addEventListener("pointerdown", (ev) => {
      if (isReducedMotion() || (ev.button !== undefined && ev.button !== 0)) return;
      if (ev.target?.closest?.("button, a, input, textarea, select")) return;
      dragging = true;
      lastX = ev.clientX;
      lastT = performance.now();
      angle = 0;
      el.style.transition = "none";
    });
    el.addEventListener("pointermove", (ev) => {
      if (!dragging) return;
      const now = performance.now();
      const dt = Math.max(8, now - lastT);
      const vx = (ev.clientX - lastX) / dt;
      lastX = ev.clientX;
      lastT = now;
      angle = Math.max(-maxDeg, Math.min(maxDeg, angle * 0.5 + vx * 2.4));
      el.style.transform = `rotate(${angle.toFixed(2)}deg)`;
    });
    const resetTilt = () => {
      if (!dragging) return;
      dragging = false;
      el.style.transition = "transform 280ms cubic-bezier(0.215, 0.61, 0.355, 1)";
      el.style.transform = "";
    };
    el.addEventListener("pointerup", resetTilt);
    el.addEventListener("pointercancel", resetTilt);
  }

  // Clinical Rating Meanings: give every numeric slider score an immediate localized anchor
  function formatRatingMeaning(kind, rawValue) {
    const val = Number(rawValue);
    if (!Number.isFinite(val)) return String(rawValue);
    const tr = (k, fb) => (ns.i18n && typeof ns.i18n.t === "function" ? ns.i18n.t(k) : fb) || fb;
    if (kind === "energy") {
      if (val <= 3) return `${val} · ${tr("rating_low", "Low")}`;
      if (val <= 6) return `${val} · ${tr("rating_steady", "Steady")}`;
      return `${val} · ${tr("rating_good", "Good")}`;
    }
    if (kind === "distress") {
      if (val === 0) return `0 · ${tr("rating_calm", "Calm")}`;
      if (val <= 3) return `${val} · ${tr("rating_mild", "Mild")}`;
      if (val <= 6) return `${val} · ${tr("rating_moderate", "Moderate")}`;
      return `${val} · ${tr("rating_high_alert", "High · Alert")}`;
    }
    if (kind === "neuro") {
      if (val === 0) return `0 · ${tr("rating_none", "None")}`;
      if (val <= 3) return `${val} · ${tr("rating_mild_tingling", "Mild tingling")}`;
      if (val <= 6) return `${val} · ${tr("rating_moderate", "Moderate")}`;
      return `${val} · ${tr("rating_severe", "Severe")}`;
    }
    // pain, nausea, severity (0-10 or 1-10)
    if (val === 0) return `0 · ${tr("rating_none", "None")}`;
    if (val <= 3) return `${val} · ${tr("rating_mild", "Mild")}`;
    if (val <= 6) return `${val} · ${tr("rating_moderate", "Moderate")}`;
    return `${val} · ${tr("rating_severe", "Severe")}`;
  }

  // Show character limits BEFORE users start typing on clinical & patient fields
  function initCharLimits(rootEl = document) {
    if (!rootEl || !rootEl.querySelectorAll) return;
    rootEl.querySelectorAll("input[maxlength], textarea[maxlength]").forEach((el) => {
      const maxLen = parseInt(el.getAttribute("maxlength") || "0", 10);
      if (!maxLen || (maxLen < 120 && el.dataset.charLimit !== "1")) return;
      if (el.dataset.craftLimitBound === "1") return;
      el.dataset.craftLimitBound = "1";
      const counter = document.createElement("div");
      counter.className = "ux-char-limit";
      counter.setAttribute("aria-live", "polite");
      const update = () => {
        const len = (el.value || "").length;
        counter.textContent = `${len} / ${maxLen} characters max`;
        counter.classList.toggle("is-warn", len >= maxLen * 0.85 && len < maxLen);
        counter.classList.toggle("is-full", len >= maxLen);
      };
      el.addEventListener("input", update);
      update();
      el.insertAdjacentElement("afterend", counter);
    });
  }

  // Clear ON/OFF state badges next to every squash toggle switch
  function bindToggleStates(rootEl = document) {
    if (!rootEl || !rootEl.querySelectorAll) return;
    rootEl.querySelectorAll('input[type="checkbox"].craft-switch, .toggle-row input[type="checkbox"]').forEach((chk) => {
      if (chk.dataset.craftToggleStateBound === "1") {
        const existing = chk.previousElementSibling;
        if (existing?.classList?.contains("craft-toggle-badge")) {
          existing.textContent = chk.checked ? "ON" : "OFF";
          existing.classList.toggle("is-on", chk.checked);
        }
        return;
      }
      chk.dataset.craftToggleStateBound = "1";
      const badge = document.createElement("span");
      badge.className = `craft-toggle-badge${chk.checked ? " is-on" : ""}`;
      badge.textContent = chk.checked ? "ON" : "OFF";
      chk.parentNode?.insertBefore(badge, chk);
      chk.addEventListener("change", () => {
        badge.textContent = chk.checked ? "ON" : "OFF";
        badge.classList.toggle("is-on", chk.checked);
      });
    });
  }

  // 06. Universal Fine-Pointer Spotlight Tracking on Bento cards (fill + border edge)
  function initGlobalSpotlight() {
    if (typeof document === "undefined" || document.body?.dataset?.craftSpotInit === "1") return;
    document.body.dataset.craftSpotInit = "1";
    document.addEventListener(
      "pointermove",
      (e) => {
        if (!isFinePointer() || isReducedMotion()) return;
        const card = e.target?.closest?.(".hud-card, .twin-card");
        if (!card) return;
        const rect = card.getBoundingClientRect();
        card.style.setProperty("--spot-x", `${(e.clientX - rect.left).toFixed(1)}px`);
        card.style.setProperty("--spot-y", `${(e.clientY - rect.top).toFixed(1)}px`);
      },
      { passive: true }
    );
  }

  // 10b. Sticky Header Shrink on Scroll (compact pill bar with hysteresis to prevent jitter)
  function initStickyHeaderShrink() {
    if (typeof document === "undefined" || document.body?.dataset?.craftHeaderScrollInit === "1") return;
    document.body.dataset.craftHeaderScrollInit = "1";
    let isCompact = false;
    const syncCompact = (scrollTop) => {
      const wrap = document.querySelector(".top-nav-wrap");
      const nav = document.querySelector(".top-floating-nav");
      if (!wrap || !nav) return;
      const nextCompact = isCompact ? scrollTop > 10 : scrollTop > 28;
      if (nextCompact === isCompact) return;
      isCompact = nextCompact;
      wrap.classList.toggle("is-scrolled", isCompact);
      nav.classList.toggle("is-scrolled", isCompact);
      const activeBtn = document.querySelector("#nav-segmented .mode-btn.active");
      const gliderEl = document.getElementById("nav-pill-glider");
      const seg = document.getElementById("nav-segmented");
      if (seg && gliderEl && activeBtn) {
        setTimeout(() => animateTabGlider(seg, gliderEl, activeBtn), 190);
      }
    };
    document.addEventListener(
      "scroll",
      (ev) => {
        const t = ev.target;
        const top = t === document || t === window
          ? window.scrollY || document.documentElement.scrollTop || 0
          : typeof t?.scrollTop === "number"
            ? t.scrollTop
            : 0;
        syncCompact(top);
      },
      { passive: true, capture: true }
    );
  }

  // 10c. Accordion Glide (smooth WAAPI height expand/collapse so siblings below slide cleanly)
  function bindAccordionGlide(rootEl) {
    if (!rootEl) return;
    rootEl.querySelectorAll("details.clin-accordion").forEach((det) => {
      if (det.dataset.craftAccBound === "1") return;
      det.dataset.craftAccBound = "1";
      const summary = det.querySelector(":scope > summary.clin-acc-summary");
      const body = det.querySelector(":scope > .clin-acc-body");
      if (!summary || !body) return;

      summary.addEventListener("click", (ev) => {
        if (isReducedMotion() || typeof det.animate !== "function") return;
        ev.preventDefault();
        if (det._craftAccAnim) {
          det._craftAccAnim.cancel();
          det._craftAccAnim = null;
        }
        const isClosing = det.open;
        const startH = det.offsetHeight;
        det.style.overflow = "hidden";

        if (isClosing) {
          const endH = summary.offsetHeight + 2;
          const anim = det.animate(
            [{ height: `${startH}px` }, { height: `${endH}px` }],
            { duration: 240, easing: "cubic-bezier(0.23, 1, 0.32, 1)" }
          );
          det._craftAccAnim = anim;
          anim.onfinish = () => {
            det.open = false;
            det.style.height = "";
            det.style.overflow = "";
            det._craftAccAnim = null;
          };
          anim.oncancel = () => {
            det.style.height = "";
            det.style.overflow = "";
          };
        } else {
          det.style.height = `${startH}px`;
          det.open = true;
          requestAnimationFrame(() => {
            const endH = summary.offsetHeight + body.offsetHeight + 22;
            const anim = det.animate(
              [{ height: `${startH}px` }, { height: `${endH}px` }],
              { duration: 270, easing: "cubic-bezier(0.23, 1, 0.32, 1)" }
            );
            det._craftAccAnim = anim;
            anim.onfinish = () => {
              det.style.height = "";
              det.style.overflow = "";
              det._craftAccAnim = null;
            };
            anim.oncancel = () => {
              det.style.height = "";
              det.style.overflow = "";
            };
          });
        }
      });
    });
  }

  // 10d. Badge Pop (spring overshoot bounce on count update)
  function popBadge(el) {
    if (!el || isReducedMotion()) return;
    el.classList.remove("craft-badge-pop");
    void el.offsetWidth;
    el.classList.add("craft-badge-pop");
  }

  // 10e-2. Calibrated Tab/Portal Stagger Choreography (35ms step, capped at 240ms, zero WS flicker)
  const pendingStaggerKeys = new Set();

  function requestStagger(key = "hud") {
    pendingStaggerKeys.add(String(key));
  }

  function consumeStagger(key = "hud") {
    const k = String(key);
    if (!pendingStaggerKeys.has(k)) return false;
    pendingStaggerKeys.delete(k);
    return true;
  }

  function clearStagger(key = "hud") {
    pendingStaggerKeys.delete(String(key));
  }

  function staggerEntrance(rootEl, options = {}) {
    if (!rootEl) return 0;
    const key = options.key || null;
    if (key && !options.force && !consumeStagger(key)) {
      return 0;
    }
    if (isReducedMotion()) {
      rootEl.querySelectorAll(".craft-stagger-in").forEach((el) => {
        el.classList.remove("craft-stagger-in");
        el.style.removeProperty("--stagger-i");
      });
      return 0;
    }
    const selector =
      options.selector ||
      ".hud-bento-grid > .hud-card, .clin-roster-list > .clin-roster-item, .clin-center-grid > .hud-card, .clin-rail-col > .hud-card, .ops-tl-list > .ops-tl-item";
    const maxItems = Number(options.maxItems || 12);
    const seen = new Set();
    const nodes = [];
    rootEl.querySelectorAll(selector).forEach((el) => {
      if (seen.has(el)) return;
      seen.add(el);
      nodes.push(el);
    });
    nodes.forEach((el, idx) => {
      const cappedIdx = Math.min(idx, maxItems);
      el.style.setProperty("--stagger-i", String(cappedIdx));
      el.classList.remove("craft-stagger-in");
      void el.offsetWidth;
      el.classList.add("craft-stagger-in");
      if (el._craftStaggerTimer) clearTimeout(el._craftStaggerTimer);
      el._craftStaggerTimer = setTimeout(() => {
        el.classList.remove("craft-stagger-in");
        el.style.removeProperty("--stagger-i");
        el._craftStaggerTimer = null;
      }, 540);
    });
    return nodes.length;
  }

  // 10e. Scroll Reveal Stagger (IntersectionObserver reveals cards below fold in clean cadence)
  let revealObserver = null;
  function observeScrollReveal(rootEl, selector = ".hud-card, .report-card, .photo-tile") {
    if (!rootEl || isReducedMotion() || typeof IntersectionObserver === "undefined") return;
    const vh = window.innerHeight || 900;
    const candidates = [];
    rootEl.querySelectorAll(selector).forEach((el) => {
      if (el.dataset.craftRevealDone === "1") return;
      const rect = el.getBoundingClientRect();
      // Only stagger items entering from below the fold so visible top cards never flicker
      if (rect.top > vh * 0.92) {
        el.classList.add("craft-reveal-pending");
        candidates.push(el);
      } else {
        el.dataset.craftRevealDone = "1";
      }
    });
    if (!candidates.length) return;
    if (!revealObserver) {
      revealObserver = new IntersectionObserver(
        (entries) => {
          let batchIdx = 0;
          entries.forEach((entry) => {
            if (!entry.isIntersecting && entry.boundingClientRect.top > (window.innerHeight || 900)) return;
            const target = entry.target;
            revealObserver.unobserve(target);
            target.dataset.craftRevealDone = "1";
            const delayMs = Math.min(batchIdx, 6) * 45;
            batchIdx += 1;
            target.style.transitionDelay = `${delayMs}ms`;
            target.classList.remove("craft-reveal-pending");
            target.classList.add("craft-reveal-in");
            setTimeout(() => {
              target.classList.remove("craft-reveal-in");
              target.style.transitionDelay = "";
            }, 380 + delayMs);
          });
        },
        { threshold: 0.05, rootMargin: "0px 0px -12px 0px" }
      );
    }
    candidates.forEach((c) => revealObserver.observe(c));
    // Safety fallback so cards in scrolled sub-views never remain stuck hidden
    setTimeout(() => {
      candidates.forEach((c) => {
        if (c.classList.contains("craft-reveal-pending")) {
          if (revealObserver) revealObserver.unobserve(c);
          c.dataset.craftRevealDone = "1";
          c.classList.remove("craft-reveal-pending");
          c.classList.add("craft-reveal-in");
          setTimeout(() => c.classList.remove("craft-reveal-in"), 360);
        }
      });
    }, 600);
  }

  function debounce(fn, delayMs = 170) {
    let timer = null;
    const wrapped = function (...args) {
      if (timer) clearTimeout(timer);
      timer = setTimeout(() => {
        timer = null;
        fn.apply(this, args);
      }, delayMs);
    };
    wrapped.cancel = () => {
      if (timer) {
        clearTimeout(timer);
        timer = null;
      }
    };
    return wrapped;
  }

  // 10f-2. Sliding Segmented Pill Indicator (transform: translateX(...) across toggles)
  const segPillPosCache = new Map();
  function animateSegPill(trackEl, activeBtn, cacheKey = null) {
    if (!trackEl || !activeBtn || !activeBtn.offsetWidth) return;
    trackEl.classList.add("has-seg-pill");
    let pill = trackEl.querySelector(":scope > .craft-seg-pill");
    if (!pill) {
      pill = document.createElement("span");
      pill.className = "craft-seg-pill";
      pill.setAttribute("aria-hidden", "true");
      trackEl.insertBefore(pill, trackEl.firstChild);
    }
    const targetLeft = activeBtn.offsetLeft;
    const targetWidth = activeBtn.offsetWidth;
    const prev = (cacheKey && segPillPosCache.get(cacheKey)) || trackEl._craftSegPrev;

    if (!prev || isReducedMotion()) {
      const prevTrans = pill.style.transition;
      pill.style.transition = "none";
      pill.style.width = `${targetWidth}px`;
      pill.style.transform = `translate3d(${targetLeft}px, 0, 0)`;
      void pill.offsetWidth;
      pill.style.transition = prevTrans;
    } else if (prev.left !== targetLeft || prev.width !== targetWidth) {
      const prevTrans = pill.style.transition;
      pill.style.transition = "none";
      pill.style.width = `${prev.width}px`;
      pill.style.transform = `translate3d(${prev.left}px, 0, 0)`;
      void pill.offsetWidth;
      pill.style.transition = prevTrans;
      requestAnimationFrame(() => {
        pill.style.width = `${targetWidth}px`;
        pill.style.transform = `translate3d(${targetLeft}px, 0, 0)`;
      });
    } else {
      pill.style.width = `${targetWidth}px`;
      pill.style.transform = `translate3d(${targetLeft}px, 0, 0)`;
    }

    const nextPos = { left: targetLeft, width: targetWidth };
    trackEl._craftSegPrev = nextPos;
    if (cacheKey) segPillPosCache.set(cacheKey, nextPos);
  }

  // 10f. Underline Sweep (gliding tab underline instead of blinking swap)
  const underlinePosCache = new Map();
  function animateUnderlineSweep(barEl, activeBtn, cacheKey = null) {
    if (!barEl || !activeBtn || !activeBtn.offsetWidth) return;
    barEl.classList.add("craft-underline-bar");
    let line = barEl.querySelector(":scope > .craft-tab-underline");
    if (!line) {
      line = document.createElement("span");
      line.className = "craft-tab-underline";
      line.setAttribute("aria-hidden", "true");
      barEl.appendChild(line);
    }
    const targetLeft = activeBtn.offsetLeft;
    const targetWidth = activeBtn.offsetWidth;
    const prev = (cacheKey && underlinePosCache.get(cacheKey)) || barEl._craftUnderlinePrev;

    if (line._craftUnderlineAnim) {
      try { line._craftUnderlineAnim.cancel(); } catch (_) {}
      line._craftUnderlineAnim = null;
    }

    // Commit final underline geometry synchronously so rapid switches never lag behind the clicked tab
    line.style.transition = "none";
    line.style.width = `${targetWidth}px`;
    line.style.transform = `translate3d(${targetLeft}px, 0, 0)`;

    if (prev && !isReducedMotion() && (prev.left !== targetLeft || prev.width !== targetWidth) && typeof line.animate === "function") {
      line._craftUnderlineAnim = line.animate(
        [
          { width: `${prev.width}px`, transform: `translate3d(${prev.left}px, 0, 0)` },
          { width: `${targetWidth}px`, transform: `translate3d(${targetLeft}px, 0, 0)` },
        ],
        { duration: 240, easing: "cubic-bezier(0.22, 1.15, 0.36, 1)", fill: "none" }
      );
    }

    const nextPos = { left: targetLeft, width: targetWidth };
    barEl._craftUnderlinePrev = nextPos;
    if (cacheKey) underlinePosCache.set(cacheKey, nextPos);
  }

  // 07. Icon Morphing (swap icon/label cleanly on state toggle)
  function morphIcon(el, nextHtml) {
    if (!el) return;
    if (isReducedMotion()) {
      el.innerHTML = nextHtml;
      return;
    }
    el.classList.remove("craft-icon-morph");
    void el.offsetWidth;
    el.innerHTML = nextHtml;
    el.classList.add("craft-icon-morph");
  }

  // 09. Slide Direction (interruptible WAAPI directional enter on workspace switches)
  function animateSlideDirection(el, dir = 1) {
    if (!el || isReducedMotion() || !dir || typeof el.animate !== "function") return;
    try {
      if (el._craftSlideAnim) el._craftSlideAnim.cancel();
      const offset = dir > 0 ? 16 : -16;
      el._craftSlideAnim = el.animate(
        [
          { opacity: 0.72, transform: `translate3d(${offset}px, 0, 0)` },
          { opacity: 1, transform: "translate3d(0, 0, 0)" },
        ],
        { duration: 220, easing: "cubic-bezier(0.23, 1, 0.32, 1)", fill: "none" }
      );
    } catch (_) {}
  }

  // 10. Animated Filter Reflow & Sorting (2D FLIP glide across grid/list filters)
  const flipSnapshots = new Map();
  function captureFlip(namespace, listEl, selector = "[data-flip-id]") {
    if (!listEl || isReducedMotion()) return;
    const map = {};
    listEl.querySelectorAll(selector).forEach((item) => {
      const id = item.dataset.flipId;
      if (id) {
        const r = item.getBoundingClientRect();
        map[id] = { left: r.left, top: r.top };
      }
    });
    flipSnapshots.set(namespace, map);
  }

  function playFlip(namespace, listEl, selector = "[data-flip-id]") {
    const prev = flipSnapshots.get(namespace);
    if (!prev || !listEl || isReducedMotion() || typeof Element.prototype.animate !== "function") return;
    flipSnapshots.delete(namespace);
    requestAnimationFrame(() => {
      listEl.querySelectorAll(selector).forEach((item) => {
        const id = item.dataset.flipId;
        if (!id) return;
        const oldPos = prev[id];
        if (!oldPos) {
          try {
            item.animate(
              [
                { opacity: 0, transform: "translate3d(0, 10px, 0) scale(0.985)" },
                { opacity: 1, transform: "translate3d(0, 0, 0) scale(1)" },
              ],
              { duration: 240, easing: "cubic-bezier(0.22, 1, 0.36, 1)" }
            );
          } catch (_) {}
          return;
        }
        const cur = item.getBoundingClientRect();
        const dx = oldPos.left - cur.left;
        const dy = oldPos.top - cur.top;
        if (Math.abs(dx) < 2 && Math.abs(dy) < 2) return;
        try {
          item.animate(
            [
              { transform: `translate3d(${dx.toFixed(1)}px, ${dy.toFixed(1)}px, 0)` },
              { transform: "translate3d(0, 0, 0)" },
            ],
            { duration: 280, easing: "cubic-bezier(0.22, 1, 0.36, 1)" }
          );
        } catch (_) {}
      });
    });
  }

  // 11. Accessible File Drag-and-Drop Zone (supports single or multi-file; native click picker always works)
  function bindFileDropzone(zoneEl, inputEl, nameEl, opts = {}) {
    if (!zoneEl || !inputEl || zoneEl.dataset.craftDropBound === "1") return;
    zoneEl.dataset.craftDropBound = "1";
    const defaultLabel = nameEl?.textContent || "Drop PDF, TXT, or lab image here — or click to browse";
    const syncLabel = (notify = false) => {
      const files = Array.from(inputEl.files || []);
      zoneEl.classList.toggle("has-file", files.length > 0);
      if (nameEl) {
        if (files.length > 1) {
          const totalKb = Math.max(1, Math.round(files.reduce((acc, item) => acc + (item.size || 0), 0) / 1024));
          nameEl.textContent = `Selected ${files.length} files (${totalKb} KB total)`;
        } else if (files.length === 1) {
          const f = files[0];
          nameEl.textContent = `Selected: ${f.name} (${Math.max(1, Math.round(f.size / 1024))} KB)`;
        } else {
          nameEl.textContent = defaultLabel;
        }
      }
      if (notify && typeof opts.onFilesSelected === "function") {
        opts.onFilesSelected(files);
      }
    };
    inputEl.addEventListener("change", () => syncLabel(true));
    zoneEl.addEventListener("dragenter", (e) => {
      e.preventDefault();
      zoneEl.classList.add("is-dragover");
    });
    zoneEl.addEventListener("dragover", (e) => {
      e.preventDefault();
      zoneEl.classList.add("is-dragover");
    });
    zoneEl.addEventListener("dragleave", (e) => {
      if (!zoneEl.contains(e.relatedTarget)) zoneEl.classList.remove("is-dragover");
    });
    zoneEl.addEventListener("drop", (e) => {
      e.preventDefault();
      zoneEl.classList.remove("is-dragover");
      const files = e.dataTransfer?.files;
      if (files && files.length) {
        try {
          const dt = new DataTransfer();
          const maxFiles = inputEl.multiple ? Math.min(files.length, 8) : 1;
          for (let i = 0; i < maxFiles; i++) {
            dt.items.add(files[i]);
          }
          inputEl.files = dt.files;
        } catch (_) {}
        syncLabel(true);
      }
    });
    syncLabel(false);
  }

  // 2. Wipe it in: directional clip-path reveal
  function wipeIn(el, axis = "y") {
    if (!el || isReducedMotion()) return;
    const cls = axis === "x" ? "craft-wipe-x" : "craft-wipe-in";
    el.classList.remove("craft-wipe-in", "craft-wipe-x");
    void el.offsetWidth;
    el.classList.add(cls);
  }

  // 5. Keep the width: lock button min-width while swapping label/async work
  async function keepWidth(btn, asyncFn, busyLabel, doneLabel) {
    if (!btn) return typeof asyncFn === "function" ? asyncFn() : undefined;
    const origHtml = btn.innerHTML;
    const origMinW = btn.style.minWidth || "";
    const w = Math.ceil(btn.getBoundingClientRect().width || btn.offsetWidth || 0);
    if (w > 0) btn.style.minWidth = `${w}px`;
    btn.classList.add("craft-keep-width");
    btn.disabled = true;
    if (busyLabel) btn.textContent = busyLabel;
    try {
      const res = await asyncFn();
      if (document.body.contains(btn) && doneLabel) {
        btn.textContent = doneLabel;
        setTimeout(() => {
          if (!document.body.contains(btn)) return;
          btn.innerHTML = origHtml;
          btn.style.minWidth = origMinW;
          btn.disabled = false;
        }, isReducedMotion() ? 220 : 700);
      } else if (document.body.contains(btn)) {
        btn.innerHTML = origHtml;
        btn.style.minWidth = origMinW;
        btn.disabled = false;
      }
      return res;
    } catch (err) {
      if (document.body.contains(btn)) {
        btn.innerHTML = origHtml;
        btn.style.minWidth = origMinW;
        btn.disabled = false;
      }
      throw err;
    }
  }

  // 6. Blur-up progressive image reveal
  function bindBlurUpImage(img) {
    if (!img) return;
    if (isReducedMotion()) {
      img.classList.remove("craft-blur-up");
      img.classList.add("is-loaded");
      return;
    }
    img.classList.remove("is-loaded");
    img.classList.add("craft-blur-up");
    const markLoaded = () => {
      requestAnimationFrame(() => img.classList.add("is-loaded"));
    };
    if (img.complete && img.naturalWidth > 0 && img.src) {
      markLoaded();
    } else {
      img.addEventListener("load", markLoaded, { once: true });
    }
  }

  // 7. Flash changes: subtle pulse on updated values/cards
  function flashChange(el) {
    if (!el || isReducedMotion()) return;
    el.classList.remove("craft-flash-change");
    void el.offsetWidth;
    el.classList.add("craft-flash-change");
    setTimeout(() => el.classList.remove("craft-flash-change"), 740);
  }

  // 9. Tooltip delay warm-group handoff: wait 420ms initially, 0ms when gliding across toolbar icons
  function initTooltipDelayGroups() {
    if (typeof document === "undefined" || document.body?.dataset?.craftTipDelayInit === "1") return;
    if (document.body) document.body.dataset.craftTipDelayInit = "1";
    let warmTimer = null;
    document.addEventListener(
      "pointerenter",
      (ev) => {
        const tipEl = ev.target && ev.target.closest ? ev.target.closest("[data-warm-tip]") : null;
        if (!tipEl) return;
        const group = tipEl.closest(".hud-nav-tabs, .bm3d-toolbar, .clin-actions, .craft-tooltip-group") || tipEl.parentElement;
        if (!group) return;
        clearTimeout(warmTimer);
        warmTimer = setTimeout(() => group.classList.add("is-tip-warm"), 420);
        const onGroupLeave = () => {
          clearTimeout(warmTimer);
          setTimeout(() => {
            if (!group.matches(":hover")) group.classList.remove("is-tip-warm");
          }, 260);
        };
        if (group.dataset.craftTipGroupBound !== "1") {
          group.dataset.craftTipGroupBound = "1";
          group.addEventListener("pointerleave", onGroupLeave, { passive: true });
        }
      },
      true
    );
  }

  // 10. Spring-back pull gesture on vertical sheets / cards
  function bindSpringBackSheet(el) {
    if (!el || el.dataset.craftSpringBound === "1") return;
    el.dataset.craftSpringBound = "1";
    let startY = 0;
    let dragging = false;
    let dy = 0;
    el.addEventListener("pointerdown", (ev) => {
      if (isReducedMotion() || (ev.button !== undefined && ev.button !== 0)) return;
      if (ev.target && ev.target.closest && ev.target.closest("input, textarea, select, button, canvas")) return;
      startY = ev.clientY;
      dy = 0;
      dragging = true;
      el.classList.remove("craft-spring-snap");
    });
    el.addEventListener("pointermove", (ev) => {
      if (!dragging) return;
      const delta = ev.clientY - startY;
      if (Math.abs(delta) < 4) return;
      // Rubber-band resistance past pull point
      dy = Math.max(-24, Math.min(28, delta * 0.28));
      el.style.transform = `translate3d(0, ${dy.toFixed(1)}px, 0)`;
    });
    const snap = () => {
      if (!dragging) return;
      dragging = false;
      el.classList.add("craft-spring-snap");
      el.style.transform = "";
      dy = 0;
    };
    el.addEventListener("pointerup", snap);
    el.addEventListener("pointercancel", snap);
  }

  // Auto-attach Origin-Aware bloom onto #modal-card when #modal-backdrop opens + selection toolbar
  function initModalOriginObserver() {
    initSelectionToolbar();
    initGlobalSpotlight();
    initStickyHeaderShrink();
    initTooltipDelayGroups();
    let lastAnchor = null;
    document.addEventListener(
      "pointerdown",
      (ev) => {
        const target = ev.target && ev.target.closest ? ev.target.closest("button, a, .quick-pill, .flag-chip") : null;
        if (target) {
          lastAnchor = target;
        } else if (typeof ev.clientX === "number") {
          lastAnchor = { x: ev.clientX, y: ev.clientY };
        }
      },
      true
    );

    const observeBackdrop = () => {
      const backdrop = document.getElementById("modal-backdrop");
      const card = document.getElementById("modal-card");
      if (!backdrop || !card || backdrop.dataset.craftObserved === "1") return;
      backdrop.dataset.craftObserved = "1";
      let wasHidden = backdrop.classList.contains("hidden");
      const mo = new MutationObserver(() => {
        const isHidden = backdrop.classList.contains("hidden");
        if (wasHidden && !isHidden) {
          applyOriginPop(card, lastAnchor);
          setTimeout(() => {
            initCharLimits(card);
            bindToggleStates(card);
          }, 0);
        }
        wasHidden = isHidden;
      });
      mo.observe(backdrop, { attributes: true, attributeFilter: ["class"] });
    };

    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", observeBackdrop);
    } else {
      observeBackdrop();
    }
  }
  initModalOriginObserver();

  ns.craft = {
    isReducedMotion,
    animateModeSwitch,
    animateTabGlider,
    bindHoldConfirm,
    withButtonProgress,
    applyOriginPop,
    initExpandSearch,
    renderSkeletonHud,
    markSkeletonHandoff,
    spawnCalmHeart,
    bindElasticScroll,
    bindSwipeToAction,
    initSelectionToolbar,
    spawnParticleBurst,
    animateCounters,
    bindMagneticButtons,
    initGlobalSpotlight,
    initStickyHeaderShrink,
    bindAccordionGlide,
    popBadge,
    observeScrollReveal,
    requestStagger,
    consumeStagger,
    clearStagger,
    staggerEntrance,
    animateSegPill,
    animateUnderlineSweep,
    debounce,
    morphIcon,
    animateSlideDirection,
    captureFlip,
    playFlip,
    bindFileDropzone,
    wipeIn,
    keepWidth,
    bindBlurUpImage,
    flashChange,
    initTooltipDelayGroups,
    bindSpringBackSheet,
    bindVelocityTilt,
    formatRatingMeaning,
    initCharLimits,
    bindToggleStates,
  };
})(window.LanApp = window.LanApp || {});
