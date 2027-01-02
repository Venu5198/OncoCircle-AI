/* Clinician Workspace (Waves 1-3): Roster, Clearance, CTCAE, Calculators, AI SOAP, Cumulative Dose, Photos, Survivorship */
window.LanApp = window.LanApp || {};

(function (ns) {
  let roster = [];
  let pendingHeldReports = [];
  let selectedCircleId = null;
  let detail = null;
  let clinOps = { prescriptions: [], discharges: [], timeline: [], tumorBoards: [], digitalTwin: null };
  let rosterFilter = "all"; // "all" | "red" | "amber" | "pending"
  let rosterQuery = "";
  let drawerOpen = false;
  let drawerTab = "soap"; // "soap" | "rx" | "orders"
  const RECENT_KEY = "oncocircle_recent_clinician";

  function pushRecentCircle(circleId) {
    if (!circleId) return;
    try {
      const prev = JSON.parse(localStorage.getItem(RECENT_KEY) || "[]").filter((x) => x !== circleId);
      prev.unshift(circleId);
      localStorage.setItem(RECENT_KEY, JSON.stringify(prev.slice(0, 4)));
    } catch (_) {}
  }

  function getRecentIds() {
    try {
      return JSON.parse(localStorage.getItem(RECENT_KEY) || "[]");
    } catch (_) {
      return [];
    }
  }

  function esc(val) {
    return ns.api.escapeHtml(val ?? "");
  }

  function buildSparklineSvg(values, color, { minVal, maxVal, threshold = null, unit = "" }) {
    const clean = values.map((v, i) => ({ v, i })).filter((p) => typeof p.v === "number" && !Number.isNaN(p.v));
    if (clean.length === 0) {
      return `<div class="muted-state" style="padding:10px 4px;font-size:0.75rem;">No readings yet</div>`;
    }
    const vals = clean.map((p) => p.v);
    const lo = Math.min(minVal, ...vals);
    const hi = Math.max(maxVal, ...vals);
    const span = Math.max(0.5, hi - lo);
    const W = 200;
    const H = 56;
    const padY = 6;
    const mapY = (val) => H - padY - ((val - lo) / span) * (H - padY * 2);

    let thresholdLine = "";
    if (threshold !== null && threshold >= lo && threshold <= hi) {
      const ty = mapY(threshold).toFixed(1);
      thresholdLine = `<line x1="0" y1="${ty}" x2="${W}" y2="${ty}" stroke="#dc2626" stroke-width="1" stroke-dasharray="3 3" opacity="0.55" />`;
    }

    if (clean.length === 1) {
      const cy = mapY(clean[0].v).toFixed(1);
      return `
        <svg class="clin-spark-svg" viewBox="0 0 ${W} ${H}" aria-hidden="true">
          ${thresholdLine}
          <circle cx="${W / 2}" cy="${cy}" r="4.5" fill="${color}" />
        </svg>
        <div style="font-size:0.72rem;color:var(--text-muted);">Latest: <strong>${clean[0].v}${esc(unit)}</strong> (1 point)</div>
      `;
    }

    const pts = clean.map((p, idx) => {
      const x = ((idx / (clean.length - 1)) * (W - 12) + 6).toFixed(1);
      const y = mapY(p.v).toFixed(1);
      return [x, y, p.v];
    });
    const poly = pts.map(([x, y]) => `${x},${y}`).join(" ");
    const latest = pts[pts.length - 1];
    return `
      <svg class="clin-spark-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="Vitals trend sparkline">
        ${thresholdLine}
        <polyline fill="none" stroke="${color}" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" points="${poly}" />
        ${pts.map(([x, y]) => `<circle cx="${x}" cy="${y}" r="2.6" fill="${color}" opacity="0.7" />`).join("")}
        <circle cx="${latest[0]}" cy="${latest[1]}" r="4.2" fill="${color}" stroke="#ffffff" stroke-width="1.5" />
      </svg>
      <div style="font-size:0.72rem;color:var(--text-muted);display:flex;justify-content:space-between;">
        <span>${clean.length} check-ins</span>
        <span>Latest: <strong style="color:var(--text-primary);">${latest[2]}${esc(unit)}</strong></span>
      </div>
    `;
  }

  function hydrateAuthorizedPhotos(container) {
    const imgs = container.querySelectorAll("img[data-photo-url]");
    if (!ns.api?.hydrateLazyPhotoImg) return;
    imgs.forEach((img) => ns.api.hydrateLazyPhotoImg(img, img.dataset.photoUrl));
  }

  async function loadWorkspace(preferredCircleId = null, opts = {}) {
    const hudEl = document.getElementById("medical-hud-view");
    if (!hudEl) return;
    const isBgRefresh = Boolean(opts && opts.background);

    const me = ns.chat.getCurrentUser();
    if (!me || me.role !== "clinician") {
      hudEl.innerHTML = `<div class="hud-container"><div class="error-banner">Clinician role required to access the Clinician Desk.</div></div>`;
      return;
    }

    try {
      const [rRes, pRes] = await Promise.allSettled([
        ns.api.get("/api/clinician/roster"),
        ns.api.get("/api/clinician/pending-reports"),
      ]);
      if (rRes.status !== "fulfilled") throw rRes.reason;
      roster = rRes.value || [];
      pendingHeldReports = pRes.status === "fulfilled" ? pRes.value || [] : [];
    } catch (err) {
      hudEl.innerHTML = `<div class="hud-container"><div class="error-banner">${esc(err.message)}</div></div>`;
      return;
    }

    if (!roster.length) {
      hudEl.innerHTML = `
        <div class="hud-container">
          <div class="hud-card" style="max-width:600px;margin:16px auto;">
            <div class="hud-card-header">
              <h3 class="hud-card-title">Clinician Desk · No Assigned Patients Yet</h3>
            </div>
            <p style="margin:0;color:var(--text-secondary);">Ask a patient to invite your account via <strong>Team &amp; Consent</strong>, or assign a patient Care Circle to appear in your live urgency roster.</p>
          </div>
        </div>
      `;
      return;
    }

    if (preferredCircleId && roster.some((r) => r.care_circle_id === preferredCircleId)) {
      selectedCircleId = preferredCircleId;
    } else if (!selectedCircleId || !roster.some((r) => r.care_circle_id === selectedCircleId)) {
      selectedCircleId = roster[0].care_circle_id;
    }

    if (ns.medical?.setActiveCircleId) ns.medical.setActiveCircleId(selectedCircleId);
    pushRecentCircle(selectedCircleId);

    try {
      const [detRes, rxRes, dsRes, tlRes, tbRes, twinRes] = await Promise.allSettled([
        ns.api.get(`/api/clinician/patients/${selectedCircleId}/workspace`),
        ns.api.get(`/api/care-circles/${selectedCircleId}/prescriptions`),
        ns.api.get(`/api/care-circles/${selectedCircleId}/discharge-summaries`),
        ns.api.get(`/api/care-circles/${selectedCircleId}/timeline`),
        ns.api.get(`/api/care-circles/${selectedCircleId}/tumor-board`),
        ns.api.get(`/api/care-circles/${selectedCircleId}/digital-twin`),
      ]);
      if (detRes.status !== "fulfilled") throw detRes.reason;
      detail = detRes.value;
      clinOps = {
        prescriptions: rxRes.status === "fulfilled" ? rxRes.value || [] : [],
        discharges: dsRes.status === "fulfilled" ? dsRes.value || [] : [],
        timeline: tlRes.status === "fulfilled" ? tlRes.value || [] : [],
        tumorBoards: tbRes.status === "fulfilled" ? tbRes.value || [] : [],
        digitalTwin: twinRes.status === "fulfilled" ? twinRes.value || null : null,
      };
    } catch (err) {
      hudEl.innerHTML = `<div class="hud-container"><div class="error-banner">${esc(err.message)}</div></div>`;
      return;
    }

    renderDesk(hudEl, opts);
    if (!hudEl.dataset.calWsBound && ns.ws?.on) {
      hudEl.dataset.calWsBound = "1";
      ns.ws.on("calendar.updated", () => {
        if (!hudEl.classList.contains("hidden")) loadWorkspace(selectedCircleId, { background: true });
      });
      ns.ws.on("queue.updated", () => {
        if (!hudEl.classList.contains("hidden")) loadWorkspace(selectedCircleId, { background: true });
      });
      ns.ws.on("sos.resolved", (data) => {
        ns.medical?.clearResolvedAlert?.(data?.id);
        if (!hudEl.classList.contains("hidden")) loadWorkspace(selectedCircleId, { background: true });
      });
    }
  }

  function filteredRoster() {
    return roster.filter((r) => {
      if (rosterFilter === "red" && r.urgency_tier !== "red") return false;
      if (rosterFilter === "amber" && r.urgency_tier !== "amber") return false;
      if (rosterFilter === "pending" && r.pending_reports_count === 0 && r.open_orders_count === 0) return false;
      if (!rosterQuery.trim()) return true;
      const hay = `${r.patient_name} ${r.cancer_type || ""} ${r.stage || ""} ${r.active_regimen || ""}`;
      return ns.notify?.fuzzyMatch ? ns.notify.fuzzyMatch(hay, rosterQuery) : hay.toLowerCase().includes(rosterQuery.trim().toLowerCase());
    });
  }

  function renderDesk(hudEl, opts = {}) {
    const prevList = hudEl?.querySelector?.(".clin-roster-list");
    if (prevList) ns.craft?.captureFlip?.("clin-roster", prevList);
    const prevScroll = hudEl ? hudEl.scrollTop : 0;
    const recentItems = getRecentIds()
      .map((cid) => roster.find((r) => r.care_circle_id === cid))
      .filter((r) => r && r.care_circle_id !== selectedCircleId);
    const d = detail;
    const p = d.roster_item;
    const redTotal = roster.filter((r) => r.urgency_tier === "red").length;
    const amberTotal = roster.filter((r) => r.urgency_tier === "amber").length;
    const pendingTotal = roster.reduce((acc, r) => acc + r.pending_reports_count, 0);
    const items = filteredRoster();
    const me = ns.chat.getCurrentUser();

    const temps = d.vitals_series.map((v) => v.temperature_c);
    const pains = d.vitals_series.map((v) => v.pain_score);
    const spo2s = d.vitals_series.map((v) => v.spo2);

    const clr = d.clearance;
    const clrClass = clr
      ? clr.advisory_status === "Hold Recommended"
        ? "hold"
        : clr.advisory_status === "Review Needed"
          ? "review"
          : "ready"
      : "";

    const ctcaeEntries = Object.entries(d.ctcae_summary || {});
    const bio = d.biometrics || {};
    document.documentElement.setAttribute("data-theme", "light");
    try { localStorage.removeItem("oncocircle_clin_theme"); } catch (_) {}

    hudEl.innerHTML = `
      <div id="clin-roster-backdrop" class="clin-roster-backdrop"></div>
      <div id="clin-drawer-backdrop" class="clinical-drawer-backdrop ${drawerOpen ? "is-open" : ""}"></div>
      <aside id="clin-slide-drawer" class="clinical-drawer ${drawerOpen ? "is-open" : ""}" role="dialog" aria-modal="true" aria-label="Clinical Action Drawer">
        <div class="clinical-drawer-header">
          <div>
            <strong style="font-size:0.96rem;">Clinical Action Drawer</strong>
            <div style="font-size:0.74rem;color:var(--text-muted);">${esc(p.patient_name)} · ${esc(p.active_regimen || p.cancer_type || "Oncology Care")}</div>
          </div>
          <button type="button" id="clin-drawer-close" class="icon-btn" aria-label="Close clinical drawer (Esc)" style="width:32px;height:32px;">✕</button>
        </div>
        <div class="clinical-drawer-tabs" role="tablist">
          <button type="button" class="clinical-drawer-tab ${drawerTab === "soap" ? "active" : ""}" data-dtab="soap">SOAP Note</button>
          <button type="button" class="clinical-drawer-tab ${drawerTab === "rx" ? "active" : ""}" data-dtab="rx">Quick e-Rx</button>
          <button type="button" class="clinical-drawer-tab ${drawerTab === "orders" ? "active" : ""}" data-dtab="orders">Orders</button>
        </div>
        <div class="clinical-drawer-body">
          <div class="${drawerTab === "soap" ? "" : "hidden"}" data-dpanel="soap">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
              <span class="clin-lock-badge">Clinician-Only · Private Note</span>
              <button type="button" id="clin-drw-soap-fill" class="btn btn-secondary" style="min-height:28px;padding:3px 9px;font-size:0.72rem;">Fill Vitals</button>
            </div>
            <form id="clin-drw-soap-form" style="display:flex;flex-direction:column;gap:8px;">
              <label style="font-size:0.74rem;font-weight:700;">S · Subjective <textarea id="drw-soap-s" class="input" rows="2" maxlength="4000" placeholder="Patient-reported symptoms..."></textarea></label>
              <label style="font-size:0.74rem;font-weight:700;">O · Objective <textarea id="drw-soap-o" class="input" rows="2" maxlength="4000" placeholder="Vitals, ANC/CBC, cycle day..."></textarea></label>
              <label style="font-size:0.74rem;font-weight:700;">A · Assessment <textarea id="drw-soap-a" class="input" rows="2" maxlength="4000" placeholder="CTCAE grade & clinical impression..."></textarea></label>
              <label style="font-size:0.74rem;font-weight:700;">P · Plan <textarea id="drw-soap-p" class="input" rows="2" maxlength="4000" placeholder="Next steps, dose hold or follow-up..."></textarea></label>
              <button type="submit" class="btn btn-primary" style="min-height:38px;">Save Private SOAP Note</button>
            </form>
          </div>
          <div class="${drawerTab === "rx" ? "" : "hidden"}" data-dpanel="rx">
            ${d.er_allergies?.length ? `<div class="nadir-banner" style="background:#fef2f2;border-color:#fca5a5;color:#991b1b;margin-bottom:8px;"><strong>Allergies:</strong> ${esc(d.er_allergies.join(", "))}</div>` : ""}
            <form id="clin-drw-rx-form" style="display:flex;flex-direction:column;gap:8px;">
              <label style="font-size:0.74rem;font-weight:700;">Medication Name <input id="drw-rx-drug" class="input" required placeholder="e.g. Ondansetron" /></label>
              <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
                <label style="font-size:0.74rem;font-weight:700;">Strength <input id="drw-rx-str" class="input" value="8 mg" placeholder="8 mg" /></label>
                <label style="font-size:0.74rem;font-weight:700;">Frequency
                  <select id="drw-rx-freq" class="input">
                    <option value="1-0-1">1-0-1 (Morning &amp; Night)</option>
                    <option value="1-0-0">1-0-0 (Morning)</option>
                    <option value="0-0-1">0-0-1 (Night / Bedtime)</option>
                    <option value="1-1-1">1-1-1 (Thrice Daily)</option>
                  </select>
                </label>
              </div>
              <div style="display:grid;grid-template-columns:1fr 90px;gap:8px;">
                <label style="font-size:0.74rem;font-weight:700;">Timing
                  <select id="drw-rx-timing" class="input">
                    <option value="After Food">After Food</option>
                    <option value="Before Meals">Before Meals</option>
                    <option value="Bedtime">Bedtime</option>
                  </select>
                </label>
                <label style="font-size:0.74rem;font-weight:700;">Days <input id="drw-rx-days" class="input" type="number" min="1" max="180" value="7" /></label>
              </div>
              <label style="font-size:0.74rem;font-weight:700;">Clinical Instructions <input id="drw-rx-notes" class="input" placeholder="Optional pharmacy notes..." /></label>
              <button type="submit" class="btn btn-primary" style="min-height:38px;">Issue Signed e-Rx</button>
            </form>
          </div>
          <div class="${drawerTab === "orders" ? "" : "hidden"}" data-dpanel="orders">
            <form id="clin-drw-order-form" style="display:flex;flex-direction:column;gap:8px;">
              <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
                <label style="font-size:0.74rem;font-weight:700;">Order Type
                  <select id="drw-co-type" class="input">
                    <option value="lab">Lab Draw (CBC/CMP)</option>
                    <option value="imaging">Imaging / Scan</option>
                    <option value="medication">Medication Order</option>
                    <option value="hold_instruction">Hold / Defer Chemo</option>
                    <option value="consult">Oncology Consult</option>
                  </select>
                </label>
                <label style="font-size:0.74rem;font-weight:700;">Priority
                  <select id="drw-co-prio" class="input">
                    <option value="routine">Routine</option>
                    <option value="urgent">Urgent</option>
                    <option value="stat">STAT</option>
                  </select>
                </label>
              </div>
              <label style="font-size:0.74rem;font-weight:700;">Order Title <input id="drw-co-title" class="input" required placeholder="e.g. STAT CBC w/ Diff + Blood Culture" /></label>
              <label style="font-size:0.74rem;font-weight:700;">Instructions <textarea id="drw-co-inst" class="input" rows="2" placeholder="Clinical instructions..."></textarea></label>
              <button type="submit" class="btn btn-primary" style="min-height:38px;">Issue Clinical Order</button>
            </form>
          </div>
        </div>
      </aside>
      <div class="clin-shell">
        <!-- Column 1 (3 cols): Sticky Urgency Patient Roster (Slide-Over Drawer on 768-1199px Tablet/Mobile) -->
        <aside id="clin-roster-col" class="clin-col clin-roster-col clin-span-3" aria-label="Patient urgency roster">
          <div class="hud-card clin-roster-card" style="padding:12px 13px;">
            <div class="hud-card-header" style="margin-bottom:4px;flex-wrap:nowrap;">
              <div style="min-width:0;">
                <h3 class="hud-card-title">Urgency Roster</h3>
                <div style="font-size:0.72rem;color:var(--text-muted);margin-top:2px;">
                  ${redTotal} RED · ${amberTotal} AMBER · ${pendingTotal} labs
                </div>
              </div>
              <div style="display:flex;gap:4px;align-items:center;flex-shrink:0;">
                <button type="button" id="clin-refresh-btn" class="btn btn-secondary" style="min-height:26px;padding:2px 9px;font-size:0.72rem;">Refresh</button>
                <button type="button" id="clin-roster-close" class="icon-btn clin-drawer-only" aria-label="Close roster drawer" style="width:30px;height:30px;">✕</button>
              </div>
            </div>
            <input id="clin-roster-search" class="input" type="search" value="${esc(rosterQuery)}" placeholder="Search patient / regimen..." style="margin-bottom:4px;" />
            <div style="display:flex;gap:4px;flex-wrap:wrap;margin-bottom:4px;">
              ${[
                ["all", `All (${roster.length})`],
                ["red", `RED (${redTotal})`],
                ["amber", `AMBER (${amberTotal})`],
                ["pending", "Labs"],
              ]
                .map(
                  ([key, lbl]) =>
                    `<button type="button" class="quick-pill clin-rf ${rosterFilter === key ? "active" : ""}" style="font-size:0.71rem;padding:3px 8px;" data-rf="${key}">${lbl}</button>`
                )
                .join("")}
            </div>
            ${
              recentItems.length
                ? `<div class="recent-chips-row"><span style="font-size:0.69rem;color:var(--text-muted);font-weight:700;">Recent:</span>${recentItems
                    .map((rc) => `<button type="button" class="recent-chip clin-recent-pick" data-cid="${esc(rc.care_circle_id)}">${esc(rc.patient_name)}</button>`)
                    .join("")}</div>`
                : ""
            }
            <div class="clin-roster-list" style="display:flex;flex-direction:column;gap:7px;overflow-y:auto;">
              ${
                items
                  .map(
                    (r) => `
                  <button type="button" class="clin-roster-item ${r.care_circle_id === selectedCircleId ? "active" : ""}" data-tier="${esc(r.urgency_tier)}" data-cid="${esc(r.care_circle_id)}" data-flip-id="${esc(r.care_circle_id)}">
                    <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;width:100%;">
                      <span style="display:inline-flex;align-items:center;gap:8px;min-width:0;">
                        ${ns.api.avatarHtml(r.patient_name, r.patient_avatar, "xs")}
                        <span style="display:inline-flex;align-items:center;gap:6px;font-weight:700;font-size:0.86rem;min-width:0;">
                          <span class="clin-tier-dot ${esc(r.urgency_tier)}"></span>
                          <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(r.patient_name)}</span>
                        </span>
                      </span>
                      <span class="triage-pill ${esc(r.urgency_tier)}">${r.urgency_tier.toUpperCase()}</span>
                    </div>
                    <div style="font-size:0.75rem;color:var(--text-secondary);">
                      ${esc(r.cancer_type || "Oncology Care")}${r.stage ? ` · ${esc(r.stage)}` : ""}
                    </div>
                    <div style="display:flex;gap:5px;flex-wrap:wrap;">
                      ${r.active_regimen ? `<span class="badge-pill">${esc(r.active_regimen)}${r.cycle_day ? ` · D${r.cycle_day}/${r.cycle_length_days || 21}` : ""}</span>` : ""}
                      ${r.in_nadir_window ? `<span class="badge-pill" style="background:#fef3c7;color:#92400e;">Nadir Watch</span>` : ""}
                      ${r.handoff_alerts_count ? `<span class="badge-pill" style="background:#eaf4f7;color:#243b42;border:1px solid #c5dee6;">${r.handoff_alerts_count} Nurse Handoff</span>` : ""}
                      ${r.max_ctcae_grade >= 2 ? `<span class="badge-pill" style="background:#fee2e2;color:#b91c1c;">CTCAE G${r.max_ctcae_grade}</span>` : ""}
                      ${r.open_red_alerts ? `<span class="badge-pill" style="background:#fee2e2;color:#b91c1c;">${r.open_red_alerts} RED</span>` : ""}
                      ${r.pending_reports_count ? `<span class="badge-pill">${r.pending_reports_count} Pending Lab</span>` : ""}
                    </div>
                  </button>`
                  )
                  .join("") || `<div class="muted-state">No matching patients.</div>`
              }
            </div>
          </div>
          <div class="hud-card clin-pending-held-card" aria-label="Pending held reports list">
            <div class="hud-card-header clin-pend-hdr" style="margin-bottom:4px;flex-shrink:0;flex-wrap:nowrap;gap:6px;">
              <h3 class="hud-card-title" style="font-size:0.84rem;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;" title="Awaiting 4-field clinician release">Pending Held Reports</h3>
              <span class="badge-pill" style="flex-shrink:0;padding:2px 7px;font-size:0.68rem;${pendingHeldReports.length ? "background:#fef3c7;color:#92400e;border:1px solid #fde68a;" : ""}">${pendingHeldReports.length} held</span>
            </div>
            <div id="clin-pending-held-list" style="display:flex;flex-direction:column;gap:5px;">
              ${
                pendingHeldReports.length
                  ? pendingHeldReports
                      .map(
                        (pr) => `
                      <div class="clin-order-card" style="padding:6px 8px;line-height:1.25;">
                        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
                          <div style="min-width:0;flex:1 1 auto;">
                            <div style="font-size:0.76rem;font-weight:700;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(pr.patient_name)}</div>
                            <div style="font-size:0.72rem;color:var(--text-secondary);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(pr.title)}</div>
                            <div style="font-size:0.68rem;color:var(--text-muted);margin-top:1px;">
                              ${esc(String(pr.category || "").toUpperCase())} · ${Number(pr.hours_waiting || 0).toFixed(1)}h waiting
                              ${pr.has_urgent_alert ? ` · <strong style="color:#b91c1c;">URGENT</strong>` : ""}
                            </div>
                          </div>
                          <button type="button" class="btn btn-primary clin-pend-release-btn" data-id="${esc(pr.id)}" data-title="${esc(pr.title)}" data-cid="${esc(pr.care_circle_id)}" style="font-size:0.73rem;flex-shrink:0;white-space:nowrap;">Release</button>
                        </div>
                      </div>`
                      )
                      .join("")
                  : `<div style="font-size:0.74rem;color:var(--text-muted);">No held reports waiting for release.</div>`
              }
            </div>
          </div>
        </aside>

        <!-- Column 2 (6 cols): Center Clinical Desk (Sticky Vitals Bar, 3D Anatomy, Sparklines & Labs) -->
        <section class="clin-center-col clin-span-6" aria-label="Selected patient 3D anatomy and labs">
          <div class="clin-center-grid">
          <!-- Weight 1 Primary Focus: Sticky Active Patient Vitals & Allergy Header -->
          <article class="hud-card clin-span-12 clin-patient-sticky tier-${esc(p.urgency_tier)}" style="padding:12px 16px;" aria-label="Active patient sticky vitals and allergy bar">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">
              <div style="display:flex;align-items:center;gap:12px;min-width:0;">
                ${ns.api.avatarHtml(p.patient_name, p.patient_avatar, "md")}
                <div style="display:flex;flex-direction:column;gap:4px;min-width:0;">
                  <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
                    <h2 style="margin:0;font-size:1.18rem;color:#0f172a;">${esc(p.patient_name)}</h2>
                    <span class="triage-pill ${esc(p.urgency_tier)}">${p.urgency_tier.toUpperCase()}</span>
                    ${p.in_nadir_window ? `<span class="badge-pill" style="background:#fef3c7;color:#92400e;">Nadir Days 7–14</span>` : ""}
                    <span style="font-size:0.84rem;color:var(--text-secondary);font-variant-numeric:tabular-nums;">
                      ${esc(p.cancer_type || "Diagnosis unset")}${p.stage ? ` · ${esc(p.stage)}` : ""}${p.active_regimen ? ` · Regimen: <strong>${esc(p.active_regimen)}</strong> (Day ${p.cycle_day || 1})` : ""}
                    </span>
                  </div>
                  <div class="clin-vitals-bar">
                    <span class="clin-vital-chip">Temp: ${temps.length && temps[temps.length - 1] != null ? `${temps[temps.length - 1]}°C` : "—"}</span>
                    <span class="clin-vital-chip">SpO2: ${spo2s.length && spo2s[spo2s.length - 1] != null ? `${spo2s[spo2s.length - 1]}%` : "—"}</span>
                    <span class="clin-vital-chip">Pain: ${pains.length && pains[pains.length - 1] != null ? `${pains[pains.length - 1]}/10` : "—"}</span>
                    <span class="clin-allergy-chip ${d.er_allergies.length ? "" : "safe"}">
                      Allergies: ${d.er_allergies.length ? esc(d.er_allergies.join(", ")) : "None recorded"}
                    </span>
                  </div>
                </div>
              </div>
              <div style="display:flex;gap:7px;flex-wrap:wrap;">
                <button type="button" id="clin-roster-toggle" class="btn btn-secondary clin-drawer-only" style="min-height:36px;padding:4px 10px;font-size:0.78rem;">Patients (${roster.length})</button>
                <button type="button" id="clin-open-drawer-btn" class="btn btn-primary craft-magnetic" style="min-height:38px;padding:6px 14px;font-size:0.82rem;font-weight:700;">📋 Chart Drawer</button>
                <button type="button" id="clin-write-rx-btn" class="btn btn-secondary" style="min-height:36px;padding:4px 10px;font-size:0.78rem;">+ Write e-Rx</button>
                <button type="button" id="clin-write-ds-btn" class="btn btn-secondary" style="min-height:36px;padding:4px 10px;font-size:0.78rem;">+ Discharge</button>
                <button type="button" id="clin-write-tb-btn" class="btn btn-secondary" style="min-height:36px;padding:4px 10px;font-size:0.78rem;">+ Tumor Board</button>
                <button type="button" id="clin-open-chat-btn" class="btn btn-secondary" style="min-height:36px;padding:4px 12px;font-size:0.78rem;">Open Clinical Room</button>
                <button type="button" id="clin-open-vault-btn" class="btn btn-secondary" style="min-height:36px;padding:4px 12px;font-size:0.78rem;">Vault &amp; ER</button>
              </div>
            </div>
          </article>
          <div id="clin-today-sched-host" class="clin-span-12"></div>
          ${ns.ops?.renderDigitalTwinCardHtml && clinOps.digitalTwin ? `<div class="clin-span-12">${ns.ops.renderDigitalTwinCardHtml(clinOps.digitalTwin, p.care_circle_id, "clinician")}</div>` : ""}

          <!-- Center Main: 3D Dual-Explanation Body Map (Doctor Clinical View + Cycle Scrubbing) -->
          <article class="hud-card clin-span-12">
            <div class="hud-card-header">
              <div>
                <h3 class="hud-card-title">3D Pain &amp; Symptom Body Map (Doctor View)</h3>
                <div style="font-size:0.72rem;color:var(--text-muted);">Localization, X-Ray anatomy, CTCAE correlation &amp; chemo cycle scrubbing</div>
              </div>
              <span class="badge-pill">${(d.pain_pins || []).length} Pin(s)</span>
            </div>
            <div id="clin-bm3d-host"></div>
          </article>

          <!-- Center Vitals Sparklines + Feature 2 CTCAE -->
          <article class="hud-card clin-span-12">
            <div class="hud-card-header" style="flex-wrap:wrap;">
              <h3 class="hud-card-title">Vitals Sparklines &amp; CTCAE v5 Toxicity</h3>
              <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
                ${bio.weight_kg != null ? `<span class="badge-pill">Wt: ${esc(bio.weight_kg)} kg</span>` : ""}
                ${bio.systolic_bp != null ? `<span class="badge-pill">BP: ${esc(bio.systolic_bp)}/${esc(bio.diastolic_bp || "-")}</span>` : ""}
                ${bio.heart_rate != null ? `<span class="badge-pill">HR: ${esc(bio.heart_rate)} bpm</span>` : ""}
                ${bio.urine_output_ml != null ? `<span class="badge-pill">Urine: ${esc(bio.urine_output_ml)} ml</span>` : ""}
                ${clinOps.digitalTwin?.latest_distress_score != null ? `<span class="badge-pill" style="${clinOps.digitalTwin.latest_distress_score >= 7 ? "background:#fef3c7;color:#b45309;font-weight:700;" : ""}">Distress: ${esc(clinOps.digitalTwin.latest_distress_score)}/10</span>` : ""}
                <span style="font-size:0.74rem;color:var(--text-muted);">Last ${d.vitals_series.length} check-ins</span>
              </div>
            </div>
            <div class="clin-spark-grid">
              <div class="clin-spark-box">
                <div style="font-size:0.76rem;font-weight:700;">Temp (°C) · 38.0° limit</div>
                ${buildSparklineSvg(temps, "#ef4444", { minVal: 36.2, maxVal: 39.2, threshold: 38.0, unit: "°C" })}
              </div>
              <div class="clin-spark-box">
                <div style="font-size:0.76rem;font-weight:700;">Pain Score (0–10)</div>
                ${buildSparklineSvg(pains, "#f59e0b", { minVal: 0, maxVal: 10, threshold: 7, unit: "/10" })}
              </div>
              <div class="clin-spark-box">
                <div style="font-size:0.76rem;font-weight:700;">SpO2 (%) · 92% floor</div>
                ${buildSparklineSvg(spo2s, "#0d9488", { minVal: 88, maxVal: 100, threshold: 92, unit: "%" })}
              </div>
            </div>
            ${
              ctcaeEntries.length
                ? `<div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:2px;">
                    ${ctcaeEntries
                      .map(
                        ([dom, g]) =>
                          `<span class="badge-pill" style="${g >= 3 ? "background:#fee2e2;color:#b91c1c;font-weight:700;" : g === 2 ? "background:#fef3c7;color:#92400e;" : ""}">CTCAE ${esc(dom.replace(/_/g, " "))}: G${g}${g >= 3 ? " (HOLD EVAL)" : ""}</span>`
                      )
                      .join("")}
                  </div>`
                : ""
            }
          </article>

          <!-- Center Labs, Organ Deltas & Cumulative Toxicity Ceilings -->
          <article class="hud-card clin-span-12">
            <div class="hud-card-header">
              <h3 class="hud-card-title">Labs, Organ Deltas &amp; Cumulative Dose Ceilings</h3>
              <span class="badge-pill">${d.recent_reports.filter((r) => (r.record_status || "active") === "active" && !r.reviewed_at).length} unreviewed</span>
            </div>
            ${
              d.lab_deltas.length
                ? `<div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:8px;">
                    ${d.lab_deltas.map((w) => `<span class="clin-delta-pill">⚠ Trend: ${esc(w.message)}</span>`).join("")}
                  </div>`
                : ""
            }
            ${
              d.recent_reports.slice(0, 6).length
                ? `<div style="display:flex;flex-direction:column;gap:8px;">
                    ${d.recent_reports
                      .slice(0, 6)
                      .map((r) => {
                        const recStatus = r.record_status || "active";
                        const isActiveRep = recStatus === "active";
                        const bioStr = (r.biomarkers || [])
                          .slice(0, 5)
                          .map((b) => {
                            const needsRev = b.needs_review || b.flag === "needs_review";
                            const orig = b.raw_text && (needsRev || b.converted_from_unit) ? ` [orig: ${b.raw_text}]` : "";
                            const valDisp = b.unit === "unreadable" ? "—" : b.value;
                            return needsRev
                              ? `${b.name}: ${valDisp} ${b.unit}${orig} (Needs human review)`
                              : `${b.name}: ${b.value} ${b.unit}${orig}${b.ctcae_grade ? ` (G${b.ctcae_grade})` : ""}`;
                          })
                          .join(" · ");
                        return `
                        <div class="clin-order-card" style="${!isActiveRep ? "opacity:0.82;background:#f8fafc;" : ""}">
                          <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;">
                            <div>
                              <strong style="font-size:0.84rem;">${esc(r.title)}</strong>
                              <span style="font-size:0.72rem;color:var(--text-muted);margin-left:6px;">${esc(ns.api.formatDateTime(r.report_date))}</span>
                            </div>
                            <div style="display:flex;gap:5px;align-items:center;flex-wrap:wrap;">
                              ${
                                recStatus === "dismissed"
                                  ? `<span class="badge-pill" style="background:#f1f5f9;color:#475569;border:1px solid #cbd5e1;">DISMISSED (Original Kept)</span>`
                                  : recStatus === "superseded"
                                  ? `<span class="badge-pill" style="background:#f1f5f9;color:#475569;border:1px solid #cbd5e1;">SUPERSEDED (Original Kept)</span>`
                                  : r.supersedes_report_id
                                  ? `<span class="badge-pill" style="background:#e0f2fe;color:#0369a1;border:1px solid #bae6fd;">Corrected Version</span>`
                                  : ""
                              }
                              ${
                                isActiveRep && r.cancer_localization && r.cancer_localization.target_organ
                                  ? `<button type="button" class="btn btn-secondary clin-rep-3d-btn" data-id="${esc(r.id)}" style="min-height:26px;padding:2px 8px;font-size:0.72rem;border-color:rgba(13,148,136,0.35);color:#0f766e;background:rgba(13,148,136,0.08);">🔬 View Highlighted Organ in 3D</button>`
                                  : ""
                              }
                              ${
                                isActiveRep && r.hold_for_clinician_review
                                  ? `<span class="badge-pill" style="background:#fee2e2;color:#b91c1c;">🔒 Held from Patient</span>
                                     <button type="button" class="btn btn-primary clin-release-rep" data-id="${esc(r.id)}" data-title="${esc(r.title)}" style="min-height:26px;padding:2px 9px;font-size:0.73rem;">Release to Patient</button>`
                                  : isActiveRep && r.released_to_patient_at
                                  ? `<span class="badge-pill" style="background:#eaf4f7;color:#243b42;">🔓 Released</span>`
                                  : ""
                              }
                              ${
                                isActiveRep
                                  ? `${
                                      r.is_verified_for_clearance && !ns.medical?.isDemoMode?.()
                                        ? `<span class="badge-pill" style="background:#dcfce7;color:#166534;">✓ Verified for Clearance (${esc(r.verified_by_name || "Clinician")})</span>`
                                        : ""
                                    }${
                                      r.reviewed_at
                                        ? `<span class="badge-pill" style="background:#e0f2fe;color:#075985;">Reviewed by ${esc(r.reviewed_by_name || "Clinician")} (Not Verified)</span>`
                                        : `<button type="button" class="btn btn-secondary clin-review-rep" data-id="${esc(r.id)}" data-title="${esc(r.title)}" style="min-height:26px;padding:2px 9px;font-size:0.73rem;">Mark Reviewed</button>`
                                    }${
                                      !ns.medical?.isDemoMode?.() && !r.is_verified_for_clearance && !r.needs_parsing_review
                                        ? `<button type="button" class="btn btn-primary clin-verify-rep" data-id="${esc(r.id)}" data-title="${esc(r.title)}" style="min-height:26px;padding:2px 9px;font-size:0.73rem;">Verify for Clearance</button>`
                                        : ""
                                    }`
                                  : ""
                              }
                              ${
                                isActiveRep
                                  ? `<button type="button" class="btn btn-secondary clin-correct-rep" data-id="${esc(r.id)}" style="min-height:26px;padding:2px 9px;font-size:0.72rem;">Correct</button>
                                     <button type="button" class="btn btn-secondary clin-dismiss-rep" data-id="${esc(r.id)}" style="min-height:26px;padding:2px 9px;font-size:0.72rem;color:#b91c1c;">Dismiss</button>`
                                  : ""
                              }
                            </div>
                          </div>
                          ${recStatus === "dismissed" && r.dismiss_reason ? `<div style="font-size:0.73rem;color:#475569;margin-top:3px;"><strong>Dismissed by ${esc(r.dismissed_by_name || "Clinician")}:</strong> ${esc(r.dismiss_reason)}</div>` : ""}
                          ${recStatus === "superseded" && r.correction_reason ? `<div style="font-size:0.73rem;color:#475569;margin-top:3px;"><strong>Superseded by corrected report (${esc(r.corrected_by_name || "Clinician")}):</strong> ${esc(r.correction_reason)}</div>` : ""}
                          ${isActiveRep && r.supersedes_report_id && r.correction_reason ? `<div style="font-size:0.73rem;color:#0369a1;margin-top:3px;"><strong>Correction (${esc(r.corrected_by_name || "Clinician")}):</strong> ${esc(r.correction_reason)}</div>` : ""}
                          ${r.needs_parsing_review ? `<div class="nadir-banner" style="background:#fffbeb;border-color:#fde68a;color:#92400e;margin-top:4px;"><strong>Needs human review:</strong> ${esc(r.parsing_review_note || "Parsing/unit review required — values excluded from clearance and trends.")}</div>` : ""}
                          ${!r.needs_parsing_review && bioStr ? `<div style="font-size:0.75rem;color:var(--text-secondary);">${esc(bioStr)}</div>` : ""}
                        </div>`;
                      })
                      .join("")}
                  </div>`
                : `<div class="muted-state">No lab reports uploaded yet.</div>`
            }
            <div style="border-top:1px solid var(--border);margin-top:10px;padding-top:10px;">
              <div style="font-size:0.8rem;font-weight:700;margin-bottom:6px;">Cumulative Chemo Organ Safety Ceilings (Clinician-Logged Actual mg/m²)</div>
              ${
                d.cumulative_doses.length
                  ? d.cumulative_doses
                      .map(
                        (cd) => {
                        const isUnk = cd.status === "unknown_drug";
                        const aliasNote = cd.matched_aliases && cd.matched_aliases.length > 1
                          ? `<div style="font-size:0.68rem;color:var(--text-muted);">Matched: ${esc(cd.matched_aliases.join(", "))}</div>`
                          : "";
                        return `
                      <div style="margin-bottom:7px;">
                        <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;font-size:0.76rem;">
                          <strong>${esc(cd.drug_name)}${isUnk ? ` <span class="badge-pill" style="background:#fef3c7;color:#92400e;border:1px solid #fde68a;">UNRECOGNIZED / VERIFY</span>` : ""}</strong>
                          <span class="num-col">${Number(cd.total_administered).toFixed(1)} ${esc(cd.unit)}${cd.max_ceiling ? ` / ${Number(cd.max_ceiling).toFixed(1)} ${esc(cd.unit)} (${Number(cd.pct_of_max).toFixed(1)}%)` : ""}</span>
                        </div>
                        ${aliasNote}
                        ${cd.warning ? `<div style="font-size:0.7rem;color:#92400e;margin-top:2px;">${esc(cd.warning)}</div>` : ""}
                        ${
                          cd.pct_of_max !== null && !isUnk
                            ? `<div class="clin-cum-track"><div class="clin-cum-fill ${esc(cd.status)}" style="width:${Math.min(100, cd.pct_of_max)}%;"></div></div>`
                            : ""
                        }
                      </div>`;
                      }
                      )
                      .join("")
                  : `<div style="font-size:0.76rem;color:var(--text-muted);margin-bottom:6px;">No cumulative administered doses logged yet (never estimated from cycle count).</div>`
              }
              <form id="clin-dose-form" class="clin-dose-grid">
                <label class="ux-field"><span class="ux-field-label">Drug Name</span><input id="cd-drug" class="input" required placeholder="e.g. Doxorubicin" /></label>
                <label class="ux-field"><span class="ux-field-label">Dose (mg/m²)</span><input id="cd-amt" class="input" type="number" step="0.1" min="0.1" required placeholder="e.g. 60" /></label>
                <label class="ux-field"><span class="ux-field-label">Cycle #</span><input id="cd-cyc" class="input" type="number" min="1" placeholder="e.g. 3" /></label>
                <button type="submit" class="btn btn-secondary" style="min-height:36px;padding:4px 10px;font-size:0.76rem;align-self:end;">+ Log Dose</button>
              </form>
            </div>
          </article>

          <!-- Center Longitudinal Photos + Survivorship Surveillance -->
          <article class="hud-card clin-span-12">
            <details class="clin-accordion" open>
              <summary class="hud-card-header clin-acc-summary">
                <h3 class="hud-card-title">Wound/Skin Photos &amp; Survivorship Surveillance</h3>
                <span class="badge-pill">${d.photos.length} photos · ${d.surveillance.length} milestones</span>
              </summary>
              <div class="clin-acc-body">
                <div class="clin-photo-surv-split">
                  <div>
                    <div style="font-size:0.78rem;font-weight:700;margin-bottom:5px;">Longitudinal Skin &amp; Wound Photos</div>
                    ${
                      d.photos.length
                        ? `<div class="photo-timeline-grid">
                            ${d.photos
                              .slice(0, 4)
                              .map(
                                (ph) => `
                              <div class="photo-tile">
                                <img loading="lazy" decoding="async" data-photo-url="${esc(ph.download_url)}" alt="${esc(ph.body_site)}" />
                                <strong style="font-size:0.76rem;">${esc(ph.body_site)}</strong>
                                <span class="badge-pill">${esc(ph.lesion_category.replace(/_/g, " "))}</span>
                                <span style="font-size:0.69rem;color:var(--text-muted);">${esc(ns.api.formatDateTime(ph.captured_at))}</span>
                              </div>`
                              )
                              .join("")}
                          </div>`
                        : `<div style="font-size:0.75rem;color:var(--text-muted);">No body-site comparison photos uploaded yet.</div>`
                    }
                  </div>
                  <div>
                    <div style="font-size:0.78rem;font-weight:700;margin-bottom:5px;">Survivorship Surveillance Tracker</div>
                    ${
                      d.surveillance.length
                        ? d.surveillance
                            .map(
                              (sv) => `
                            <div class="clin-order-card" style="margin-bottom:5px;">
                              <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;">
                                <span style="font-size:0.8rem;font-weight:600;">${esc(sv.title)}</span>
                                <div style="display:flex;gap:5px;align-items:center;">
                                  <span class="triage-badge ${sv.status === "overdue" ? "red" : sv.status === "completed" ? "green" : "amber"}">${esc(sv.status)}</span>
                                  ${sv.status !== "completed" ? `<button type="button" class="btn btn-secondary clin-surv-done" data-id="${esc(sv.id)}" style="min-height:24px;padding:2px 7px;font-size:0.7rem;">Done</button>` : ""}
                                </div>
                              </div>
                              <div style="font-size:0.72rem;color:var(--text-muted);">Due: ${esc(ns.api.formatDateTime(sv.due_at))}${sv.marker_name ? ` · Marker: ${esc(sv.marker_name)}` : ""}</div>
                            </div>`
                            )
                            .join("")
                        : `<div style="font-size:0.75rem;color:var(--text-muted);">No surveillance milestones yet (auto-seeded on cycle completion or added in Vault).</div>`
                    }
                  </div>
                </div>
              </div>
            </details>
          </article>

          <!-- Center Cycle-Aware Care Calendar & Doctor Slot Scheduler -->
          <article class="hud-card clin-span-12">
            <details class="clin-accordion" open>
              <summary class="hud-card-header clin-acc-summary">
                <h3 class="hud-card-title">Cycle-Aware Care Calendar &amp; Doctor Slot Scheduler</h3>
                <span class="badge-pill">Nadir Overlay + .ics</span>
              </summary>
              <div class="clin-acc-body">
                <div id="clin-patient-cal-host"></div>
              </div>
            </details>
          </article>

          <!-- Center Hospital e-Prescriptions, Tumor Board & Discharge Continuity -->
          <article class="hud-card clin-span-12">
            <details class="clin-accordion" open>
              <summary class="hud-card-header clin-acc-summary">
                <h3 class="hud-card-title">Hospital e-Prescriptions, Tumor Board &amp; Discharge Continuity</h3>
                <span class="badge-pill">${clinOps.prescriptions.length} e-Rx · ${clinOps.tumorBoards?.length || 0} Board · ${clinOps.discharges.length} Discharge</span>
              </summary>
              <div class="clin-acc-body" style="display:flex;flex-direction:column;gap:12px;">
                ${ns.ops?.renderRxListHtml ? ns.ops.renderRxListHtml(clinOps.prescriptions, "clinician") : ""}
                ${ns.ops?.renderTimelineAndDischargeHtml ? ns.ops.renderTimelineAndDischargeHtml(clinOps.timeline, clinOps.discharges, p.care_circle_id, "clinician", undefined, clinOps.tumorBoards || []) : ""}
              </div>
            </details>
          </article>
          </div>
        </section>

        <!-- Column 3 (3 cols): Right Action Rail (Pre-Chemo Clearance, Alerts, Quick Orders, SOAP & Calculators) -->
        <aside class="clin-rail-col clin-span-3" aria-label="Pre-chemo clearance and quick clinical orders">
          <!-- Pre-Chemo Fit-for-Treatment Clearance Board -->
          ${
            ns.medical?.isDemoMode?.()
              ? `<article class="hud-card" id="clin-demo-clearance-hidden">
                  <div class="hud-card-header">
                    <div>
                      <h3 class="hud-card-title">Demo mode active</h3>
                      <div style="font-size:0.75rem;color:var(--text-muted);">Pre-chemo clearance controls and sign-off gates are hidden in demo mode.</div>
                    </div>
                  </div>
                </article>`
              : `<article class="hud-card">
            <div class="hud-card-header">
              <div>
                <h3 class="hud-card-title">Pre-Chemo Clearance Board</h3>
                <div style="font-size:0.73rem;color:var(--text-muted);">Advisory gate — never auto-clears without explicit doctor sign-off</div>
              </div>
              ${clr ? `<span class="badge-pill">${esc(clr.clearance_status.toUpperCase())}</span>` : ""}
            </div>
            ${
              clr
                ? (() => {
                    const holdBlocked = clr.advisory_status === "Hold Recommended";
                    return `
              <div class="clin-clear-box ${clrClass}">
                <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
                  <strong>${esc(clr.regimen_name)} · Cycle ${clr.cycle_number} (${esc(clr.status)})</strong>
                  <span class="triage-badge ${clrClass === "hold" ? "red" : clrClass === "review" ? "amber" : "green"}">${esc(clr.advisory_status)}</span>
                </div>
                <div style="display:flex;gap:8px;flex-wrap:wrap;font-size:0.76rem;">
                  <span class="badge-pill">ANC: ${clr.anc_value ?? "Missing"}${clr.lab_dates?.ANC ? ` · ${esc(new Date(clr.lab_dates.ANC).toLocaleDateString())}` : ""}</span>
                  <span class="badge-pill">Platelets: ${clr.platelets_value ?? "Missing"}${clr.lab_dates?.Platelets ? ` · ${esc(new Date(clr.lab_dates.Platelets).toLocaleDateString())}` : ""}</span>
                  <span class="badge-pill">48h Fever: ${clr.recent_fever_48h ? "YES" : "No"}</span>
                </div>
                ${
                  clr.fallback_warnings && clr.fallback_warnings.length
                    ? `<div class="clin-fallback-warn" style="background:#fffbeb;border:1px solid #f59e0b;border-left:4px solid #d97706;border-radius:8px;padding:7px 10px;font-size:0.75rem;color:#92400e;margin-top:4px;">
                        <strong>Older Lab Now Current — Verify Before Sign-Off:</strong>
                        <ul style="margin:3px 0 0;padding-left:16px;">
                          ${clr.fallback_warnings.map((fw) => `<li>${esc(fw.message)}</li>`).join("")}
                        </ul>
                      </div>`
                    : ""
                }
                ${holdBlocked ? `<div style="font-size:0.76rem;color:#b91c1c;font-weight:700;margin-top:2px;">Sign-off blocked — resolve all hold reasons below first:</div>` : ""}
                <ul style="margin:2px 0;padding-left:18px;font-size:0.76rem;color:${holdBlocked ? "#991b1b" : "var(--text-secondary)"};">
                  ${clr.advisory_reasons.map((r) => `<li>${esc(r)}</li>`).join("")}
                </ul>
                ${clr.clearance_status === "cleared" && clr.cleared_by_name ? `<div style="font-size:0.75rem;color:#166534;font-weight:600;">Signed off by ${esc(clr.cleared_by_name)} (${esc(ns.api.formatDateTime(clr.cleared_at))})</div>` : ""}
                ${clr.defer_reason ? `<div style="font-size:0.75rem;color:#b91c1c;font-weight:600;">Deferred: ${esc(clr.defer_reason)}</div>` : ""}
                <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:4px;">
                  <button type="button" id="clin-clear-cycle-btn" class="btn btn-primary" data-cid="${esc(clr.cycle_id)}" ${holdBlocked ? 'disabled aria-disabled="true" title="Sign-off blocked while hold reasons remain"' : ""} style="min-height:30px;padding:4px 10px;font-size:0.77rem;">${holdBlocked ? "Sign Off Blocked" : "Sign Off Clearance"}</button>
                  <button type="button" id="clin-defer-cycle-btn" class="btn btn-secondary" data-cid="${esc(clr.cycle_id)}" style="min-height:30px;padding:4px 10px;font-size:0.77rem;color:#b91c1c;">Defer / Hold Cycle</button>
                </div>
              </div>`;
                  })()
                : `<div class="muted-state">No active or paused treatment cycle scheduled.</div>`
            }
          </article>`
          }

          <!-- Quick Clinical Orders -->
          <article class="hud-card">
            <details class="clin-accordion" open>
              <summary class="hud-card-header clin-acc-summary">
                <h3 class="hud-card-title">Quick Clinical Orders</h3>
                <span class="badge-pill">${d.orders.filter((o) => o.status === "ordered" || o.status === "in_progress").length} active</span>
              </summary>
              <div class="clin-acc-body">
              <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:8px;">
                <button type="button" id="clin-quick-reduce-btn" class="flag-chip" title="Fill -20% chemotherapy dose reduction + renal/imaging checks">⚡ -20% Dose Reduction + Renal/CXR</button>
                <button type="button" id="clin-quick-protocol-btn" class="flag-chip" title="Send One-Tap Clinical Protocol guidance to Clinical Room">🩺 Protocol: Cough &amp; Port Check</button>
              </div>
            <form id="clin-order-form" style="display:flex;flex-direction:column;gap:6px;">
              <div class="clin-order-top-grid">
                <select id="co-type" class="input" aria-label="Order type">
                  <option value="lab">Lab Draw (CBC/CMP)</option>
                  <option value="imaging">Imaging / Scan</option>
                  <option value="medication">Medication Order</option>
                  <option value="hold_instruction">Hold / Defer Chemo</option>
                  <option value="consult">Oncology Consult</option>
                </select>
                <select id="co-priority" class="input" aria-label="Order priority">
                  <option value="routine">Routine</option>
                  <option value="urgent">Urgent</option>
                  <option value="stat">STAT</option>
                </select>
              </div>
              <label class="ux-field"><span class="ux-field-label">Order Title</span><input id="co-title" class="input" required maxlength="180" placeholder="e.g. STAT CBC w/ Diff" /></label>
              <label class="ux-field"><span class="ux-field-label">Clinical Instructions <span class="ux-opt-tag">Optional</span></span><input id="co-inst" class="input" maxlength="1500" placeholder="Fasting / pre-chemo timing instructions" /></label>
              <label style="display:flex;align-items:center;gap:6px;font-size:0.75rem;color:var(--text-secondary);">
                <input id="co-notify" type="checkbox" checked /> Post order summary to Clinical Room
              </label>
              <button type="submit" class="btn btn-primary" style="min-height:34px;">Issue Order</button>
            </form>
            <div style="display:flex;flex-direction:column;gap:6px;max-height:175px;overflow-y:auto;">
              ${
                d.orders
                  .map(
                    (o) => `
                  <div class="clin-order-card">
                    <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;">
                      <strong style="font-size:0.81rem;">${esc(o.title)}</strong>
                      <span class="badge-pill clin-priority-${esc(o.priority)}">${o.priority.toUpperCase()} · ${esc(o.status)}</span>
                    </div>
                    ${o.instructions ? `<div style="font-size:0.74rem;color:var(--text-secondary);">${esc(o.instructions)}</div>` : ""}
                    <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;">
                      <span style="font-size:0.7rem;color:var(--text-muted);">${esc(o.ordered_by_name)} · ${esc(ns.api.formatDateTime(o.created_at))}</span>
                      ${
                        o.status === "ordered" || o.status === "in_progress"
                          ? `<div style="display:flex;gap:4px;">
                              ${o.status === "ordered" ? `<button type="button" class="btn btn-secondary clin-ord-status" data-id="${esc(o.id)}" data-st="in_progress" style="min-height:24px;padding:2px 7px;font-size:0.7rem;">Start</button>` : ""}
                              <button type="button" class="btn btn-primary clin-ord-status" data-id="${esc(o.id)}" data-st="completed" style="min-height:24px;padding:2px 7px;font-size:0.7rem;">Complete</button>
                              <button type="button" class="btn btn-secondary clin-ord-status" data-id="${esc(o.id)}" data-st="cancelled" style="min-height:24px;padding:2px 7px;font-size:0.7rem;">Cancel</button>
                            </div>`
                          : ""
                      }
                    </div>
                  </div>`
                  )
                  .join("") || `<div class="muted-state" style="padding:10px;font-size:0.76rem;">No clinical orders yet.</div>`
              }
            </div>
              </div>
            </details>
          </article>

          <!-- Open Triage Alerts + Nurse-to-Doctor Handoff -->
          <article class="hud-card">
            <div class="hud-card-header">
              <h3 class="hud-card-title">Active Alerts &amp; Nurse-to-Doctor Handoff</h3>
              <span class="badge-pill">${d.open_alerts.length} open</span>
            </div>
            ${
              d.open_alerts.length
                ? `<div class="alerts-list">
                    ${d.open_alerts
                      .map(
                        (a) => `
                      <div class="alert-row ${esc(a.severity)}">
                        <div>
                          <div style="font-size:0.82rem;font-weight:700;">
                            ${a.pinned_for_oncologist ? `<span class="badge-pill" style="background:#eaf4f7;color:#243b42;border:1px solid #c5dee6;">PINNED HANDOFF</span> ` : ""}
                            ${esc(a.title)} <span class="badge-pill">${esc(a.status)}</span>
                          </div>
                          <div style="font-size:0.76rem;color:var(--text-secondary);margin-top:2px;">${esc(a.details || "")}</div>
                          ${a.handoff_note ? `<div style="font-size:0.74rem;color:#243b42;margin-top:2px;font-weight:600;">Handoff (${esc(a.handoff_by_name || "Clinician")}): ${esc(a.handoff_note)}</div>` : ""}
                        </div>
                        <div style="display:flex;gap:5px;flex-wrap:wrap;">
                          ${a.status === "open" ? `<button type="button" class="btn btn-secondary clin-ack-alert" data-id="${esc(a.id)}" style="min-height:26px;padding:2px 8px;font-size:0.72rem;">Acknowledge</button>` : ""}
                          <button type="button" class="btn btn-secondary clin-handoff-alert" data-id="${esc(a.id)}" data-title="${esc(a.title)}" style="min-height:26px;padding:2px 8px;font-size:0.72rem;">Pin Handoff</button>
                          <button type="button" class="btn btn-primary clin-res-alert" data-id="${esc(a.id)}" data-title="${esc(a.title)}" style="min-height:26px;padding:2px 8px;font-size:0.72rem;">Resolve</button>
                        </div>
                      </div>`
                      )
                      .join("")}
                  </div>`
                : `<div class="muted-state">No open RED or AMBER alerts for ${esc(p.patient_name)}.</div>`
            }
          </article>

          <!-- Private Clinician SOAP Notes -->
          <article class="hud-card">
            <div class="hud-card-header">
              <div>
                <h3 class="hud-card-title">Private SOAP Notes</h3>
                <span class="clin-lock-badge">Clinician-Only · Hidden from Patient</span>
              </div>
              <div style="display:flex;gap:4px;">
                <button type="button" id="clin-soap-autofill" class="btn btn-secondary" style="min-height:26px;padding:2px 8px;font-size:0.72rem;">Fill Vitals</button>
                <button type="button" id="clin-soap-ai-draft" class="btn btn-secondary" style="min-height:26px;padding:2px 8px;font-size:0.72rem;">✨ AI Draft</button>
              </div>
            </div>
            <div id="clin-soap-verify-banner" class="hidden" style="font-size:0.73rem;padding:5px 8px;border-radius:8px;background:#fef3c7;color:#92400e;font-weight:600;"></div>
            <form id="clin-soap-form" style="display:flex;flex-direction:column;gap:7px;">
              <div class="clin-soap-grid">
                <label>S · Subjective <textarea id="soap-s" class="input craft-focus-limit" maxlength="4000" placeholder="Patient-reported symptoms..."></textarea></label>
                <label>O · Objective <textarea id="soap-o" class="input craft-focus-limit" maxlength="4000" placeholder="Vitals, labs, cycle day..."></textarea></label>
                <label>A · Assessment <textarea id="soap-a" class="input craft-focus-limit" maxlength="4000" placeholder="Clinical impression / toxicity..."></textarea></label>
                <label>P · Plan <textarea id="soap-p" class="input craft-focus-limit" maxlength="4000" placeholder="Next steps & monitoring..."></textarea></label>
              </div>
              <button type="submit" class="btn btn-primary" style="min-height:34px;">Save Private SOAP Note</button>
            </form>
            <div style="display:flex;flex-direction:column;gap:7px;max-height:175px;overflow-y:auto;">
              ${
                d.notes
                  .map(
                    (n) => `
                  <div class="clin-soap-card">
                    <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
                      <strong style="font-size:0.78rem;">${esc(n.author_name)} · ${esc(ns.api.formatDateTime(n.created_at))}</strong>
                      ${
                        me && n.author_id === me.id
                          ? `<button type="button" class="icon-btn clin-del-note" data-id="${esc(n.id)}" title="Delete SOAP note" style="width:26px;height:26px;font-size:0.8rem;">🗑</button>`
                          : ""
                      }
                    </div>
                    ${n.subjective ? `<div style="font-size:0.75rem;"><strong>S:</strong> ${esc(n.subjective)}</div>` : ""}
                    ${n.objective ? `<div style="font-size:0.75rem;"><strong>O:</strong> ${esc(n.objective)}</div>` : ""}
                    ${n.assessment ? `<div style="font-size:0.75rem;"><strong>A:</strong> ${esc(n.assessment)}</div>` : ""}
                    ${n.plan ? `<div style="font-size:0.75rem;"><strong>P:</strong> ${esc(n.plan)}</div>` : ""}
                  </div>`
                  )
                  .join("") || `<div class="ux-empty-teach"><strong>No private SOAP notes yet</strong><span>Click <strong>Fill Vitals</strong> or <strong>✨ AI Draft</strong> above to generate a draft from labs, vitals, and 3D pain pins.</span></div>`
              }
            </div>
          </article>

          <!-- Deterministic BSA & CrCl Calculators -->
          <article class="hud-card">
            <details class="clin-accordion" open>
              <summary class="hud-card-header clin-acc-summary">
                <div>
                  <h3 class="hud-card-title">BSA &amp; CrCl Calculators</h3>
                  <div style="font-size:0.71rem;color:var(--text-muted);">Deterministic math only (locked kg/cm/mg·dL)</div>
                </div>
                <span class="badge-pill">Non-LLM</span>
              </summary>
              <div class="clin-acc-body">
                <form id="clin-calc-form" style="display:flex;flex-direction:column;gap:6px;">
                  <div class="clin-calc-fields">
                    <label>Weight (kg)<input id="cc-wt" class="input" type="number" step="0.1" min="15" max="350" required value="${esc(bio.weight_kg || "")}" placeholder="kg" /></label>
                    <label>Height (cm)<input id="cc-ht" class="input" type="number" step="0.1" min="50" max="260" required value="${esc(bio.height_cm || "")}" placeholder="cm" /></label>
                    <label>Age (yrs)<input id="cc-age" class="input" type="number" min="1" max="125" required value="${esc(bio.age_years || "")}" placeholder="yrs" /></label>
                    <label>SCr (mg/dL)<input id="cc-scr" class="input" type="number" step="0.01" min="0.1" max="25" required value="${esc(bio.creatinine_mg_dl != null ? Number(bio.creatinine_mg_dl).toFixed(2) : "")}" placeholder="Enter SCr (mg/dL)" /></label>
                  </div>
                  <div style="font-size:0.7rem;color:${bio.creatinine_is_stale ? "#b45309" : "var(--text-muted)"};font-weight:${bio.creatinine_is_stale ? "700" : "400"};">
                    ${
                      bio.creatinine_report_date
                        ? `SCr lab date: ${esc(ns.api.formatDateTime(bio.creatinine_report_date))}${bio.creatinine_is_stale ? " · STALE — verify before dosing" : ""}`
                        : "No recent Creatinine lab — enter manually before computing."
                    }
                  </div>
                  <div style="display:grid;grid-template-columns:1fr auto;gap:6px;align-items:end;">
                    <label style="display:flex;flex-direction:column;gap:3px;font-size:0.71rem;font-weight:700;color:var(--text-muted);">
                      Biological Sex
                      <select id="cc-sex" class="input" aria-label="Biological sex">
                        <option value="female" ${bio.biological_sex === "female" ? "selected" : ""}>Female</option>
                        <option value="male" ${bio.biological_sex === "male" ? "selected" : ""}>Male</option>
                      </select>
                    </label>
                    <button type="submit" class="btn btn-primary" style="min-height:36px;padding:4px 14px;">Compute</button>
                  </div>
                </form>
                <div id="clin-calc-result" style="font-size:0.8rem;color:var(--text-secondary);"></div>
              </div>
            </details>
          </article>
        </aside>
      </div>
    `;

    hydrateAuthorizedPhotos(hudEl);
    const clinBmHost = document.getElementById("clin-bm3d-host");
    if (clinBmHost && ns.bodymap3d) {
      ns.bodymap3d.mount(clinBmHost, {
        circleId: p.care_circle_id,
        mode: "clinician",
        cancerType: p.cancer_type || null,
        cancerLocalization: p.cancer_localization || null,
        biologicalSex: d.biometrics?.biological_sex || p.biological_sex || null,
        pins: d.pain_pins || [],
      });
    }
    const schedHost = document.getElementById("clin-today-sched-host");
    if (schedHost && ns.calendar) {
      ns.calendar.renderClinicianScheduleBanner(schedHost, {
        onSelectCircle: (cid) => loadWorkspace(cid),
      });
    }
    const clinCalHost = document.getElementById("clin-patient-cal-host");
    if (clinCalHost && ns.calendar) {
      ns.calendar.mount(clinCalHost, {
        circleId: p.care_circle_id,
        mode: "clinician",
        onChanged: () => loadWorkspace(selectedCircleId),
      });
    }
    bindDeskListeners(hudEl, d);
    ns.craft?.bindAccordionGlide?.(hudEl);
    ns.craft?.observeScrollReveal?.(hudEl, ".hud-card, .photo-tile");
    ns.craft?.playFlip?.("clin-roster", hudEl.querySelector(".clin-roster-list"));
    const isBg = Boolean(opts && opts.background);
    const shouldFullStagger = !isBg && (Boolean(ns.craft?.consumeStagger?.("hud")) || hudEl.dataset.clinStaggerInit !== "1");
    hudEl.dataset.clinStaggerInit = "1";
    if (!isBg && shouldFullStagger) {
      ns.craft?.staggerEntrance?.(hudEl, {
        force: true,
        selector: ".clin-roster-list > .clin-roster-item, .clin-center-grid > .hud-card, .clin-rail-col > .hud-card, .ops-tl-list > .ops-tl-item",
      });
    } else if (!isBg && opts?.patientSwitch) {
      ns.craft?.staggerEntrance?.(hudEl, {
        force: true,
        selector: ".clin-center-grid > .hud-card, .clin-rail-col > .hud-card, .ops-tl-list > .ops-tl-item",
      });
    }
    ns.craft?.bindElasticScroll?.(hudEl.querySelector(".clin-roster-list"));
    ns.craft?.animateCounters?.(hudEl);
    ns.craft?.bindMagneticButtons?.(hudEl);
    ns.craft?.initCharLimits?.(hudEl);
    requestAnimationFrame(() => {
      if (hudEl && prevScroll) hudEl.scrollTop = prevScroll;
    });
  }

  function bindDeskListeners(hudEl, d) {
    const p = d.roster_item;

    // Tablet/Mobile slide-over roster drawer + mobile accordion auto-collapse
    // Remove any stale portaled roster drawer left from prior render
    document.querySelectorAll("body > #clin-roster-backdrop, body > #clin-roster-col").forEach((el) => el.remove());
    const rosterCol = document.getElementById("clin-roster-col");
    const rosterBackdrop = document.getElementById("clin-roster-backdrop");
    const clinShell = rosterCol?.closest(".clin-shell") || null;
    const mountRosterOnBody = () => {
      if (window.innerWidth <= 1199) {
        if (rosterBackdrop && rosterBackdrop.parentNode !== document.body) document.body.appendChild(rosterBackdrop);
        if (rosterCol && rosterCol.parentNode !== document.body) {
          document.body.appendChild(rosterCol);
          void rosterCol.offsetWidth;
        }
      } else if (clinShell && rosterCol && rosterCol.parentNode !== clinShell) {
        clinShell.insertBefore(rosterCol, clinShell.firstChild);
        rosterCol.classList.remove("drawer-open");
        rosterBackdrop?.classList.remove("open");
      }
    };
    const toggleDrawer = (show) => {
      if (show) mountRosterOnBody();
      if (rosterCol) rosterCol.classList.toggle("drawer-open", show);
      if (rosterBackdrop) rosterBackdrop.classList.toggle("open", show);
      if (!show && window.innerWidth <= 1199 && clinShell && rosterCol) {
        setTimeout(() => {
          if (!rosterCol.classList.contains("drawer-open") && clinShell.isConnected && rosterCol.parentNode === document.body) {
            clinShell.insertBefore(rosterCol, clinShell.firstChild);
          }
        }, 280);
      }
    };
    document.getElementById("clin-roster-toggle")?.addEventListener("click", () => toggleDrawer(true));
    document.getElementById("clin-roster-close")?.addEventListener("click", () => toggleDrawer(false));
    rosterBackdrop?.addEventListener("click", () => toggleDrawer(false));

    // Phase 1: Mount Right 440px Clinical Action Drawer directly on body so fixed height covers full viewport on mobile too
    document.querySelectorAll("body > #clin-drawer-backdrop, body > #clin-slide-drawer").forEach((el) => el.remove());
    const slideDrawer = document.getElementById("clin-slide-drawer");
    const slideBackdrop = document.getElementById("clin-drawer-backdrop");
    if (slideBackdrop && slideBackdrop.parentNode !== document.body) document.body.appendChild(slideBackdrop);
    if (slideDrawer && slideDrawer.parentNode !== document.body) document.body.appendChild(slideDrawer);
    const setSlideDrawer = (show, tabName = null) => {
      drawerOpen = !!show;
      if (tabName) drawerTab = tabName;
      slideDrawer?.classList.toggle("is-open", drawerOpen);
      slideBackdrop?.classList.toggle("is-open", drawerOpen);
      if (tabName) {
        slideDrawer?.querySelectorAll(".clinical-drawer-tab").forEach((tb) => tb.classList.toggle("active", tb.dataset.dtab === drawerTab));
        slideDrawer?.querySelectorAll("[data-dpanel]").forEach((pn) => pn.classList.toggle("hidden", pn.dataset.dpanel !== drawerTab));
      }
    };
    document.getElementById("clin-open-drawer-btn")?.addEventListener("click", () => setSlideDrawer(true));
    document.getElementById("clin-drawer-close")?.addEventListener("click", () => setSlideDrawer(false));
    slideBackdrop?.addEventListener("click", () => setSlideDrawer(false));
    slideDrawer?.querySelectorAll(".clinical-drawer-tab").forEach((tb) => {
      tb.addEventListener("click", () => setSlideDrawer(true, tb.dataset.dtab));
    });
    if (ns._clinDrawerEscHandler) {
      document.removeEventListener("keydown", ns._clinDrawerEscHandler);
    }
    ns._clinDrawerEscHandler = (ev) => {
      if (ev.key === "Escape" && drawerOpen) {
        setSlideDrawer(false);
      }
    };
    document.addEventListener("keydown", ns._clinDrawerEscHandler);

    document.getElementById("clin-drw-soap-fill")?.addEventListener("click", () => {
      const latest = d.vitals_series?.[0];
      const oEl = document.getElementById("drw-soap-o");
      const aEl = document.getElementById("drw-soap-a");
      if (oEl) {
        oEl.value = `Cycle Day ${p.cycle_day || 1} (${p.active_regimen || "Oncology"}). Temp ${latest?.temperature_c ?? "—"}°C, SpO2 ${latest?.spo2 ?? "—"}%, Pain ${latest?.pain_score ?? "—"}/10.`;
      }
      if (aEl) {
        aEl.value = `${p.cancer_type || "Oncology Care"}${p.stage ? ` (${p.stage})` : ""} · Triage ${p.urgency_tier.toUpperCase()}.`;
      }
    });

    document.getElementById("clin-drw-soap-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        await ns.api.post(`/api/clinician/patients/${p.care_circle_id}/notes`, {
          subjective: document.getElementById("drw-soap-s").value.trim(),
          objective: document.getElementById("drw-soap-o").value.trim(),
          assessment: document.getElementById("drw-soap-a").value.trim(),
          plan: document.getElementById("drw-soap-p").value.trim(),
        });
        ns.notify.toast("Private SOAP note saved", "success");
        setSlideDrawer(false);
        loadWorkspace(selectedCircleId);
      } catch (err) {
        ns.notify.toast(err.message, "error");
      }
    });

    document.getElementById("clin-drw-rx-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        await ns.api.post(`/api/care-circles/${p.care_circle_id}/prescriptions`, {
          sync_to_meds: true,
          notes: document.getElementById("drw-rx-notes").value.trim() || null,
          items: [
            {
              drug_name: document.getElementById("drw-rx-drug").value.trim(),
              strength: document.getElementById("drw-rx-str").value.trim(),
              frequency_code: document.getElementById("drw-rx-freq").value,
              timing: document.getElementById("drw-rx-timing").value,
              duration_days: parseInt(document.getElementById("drw-rx-days").value || "7", 10),
            },
          ],
        });
        ns.notify.toast("Signed e-Rx issued & synced", "success");
        setSlideDrawer(false);
        loadWorkspace(selectedCircleId);
      } catch (err) {
        ns.notify.toast(err.message, "error");
      }
    });

    document.getElementById("clin-drw-order-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        await ns.api.post(`/api/clinician/patients/${p.care_circle_id}/orders`, {
          order_type: document.getElementById("drw-co-type").value,
          priority: document.getElementById("drw-co-prio").value,
          title: document.getElementById("drw-co-title").value.trim(),
          instructions: document.getElementById("drw-co-inst").value.trim() || null,
          notify_clinical_room: true,
        });
        ns.notify.toast("Clinical order issued", "success");
        setSlideDrawer(false);
        loadWorkspace(selectedCircleId);
      } catch (err) {
        ns.notify.toast(err.message, "error");
      }
    });

    if (window.innerWidth < 768) {
      hudEl.querySelectorAll("details.clin-accordion").forEach((det) => {
        det.open = false;
      });
    }

    document.getElementById("clin-refresh-btn")?.addEventListener("click", () => loadWorkspace(selectedCircleId));
    const searchInp = document.getElementById("clin-roster-search");
    if (searchInp) {
      const debouncedRosterFilter = (ns.craft?.debounce || ((fn) => fn))((val) => {
        rosterQuery = val;
        renderDesk(hudEl);
        const ref = document.getElementById("clin-roster-search");
        if (ref) {
          ref.focus();
          ref.setSelectionRange(ref.value.length, ref.value.length);
        }
      }, 180);
      searchInp.addEventListener("input", () => {
        debouncedRosterFilter(searchInp.value);
      });
    }

    hudEl.querySelectorAll(".clin-rf").forEach((btn) => {
      btn.addEventListener("click", () => {
        rosterFilter = btn.dataset.rf || "all";
        renderDesk(hudEl);
      });
    });

    hudEl.querySelectorAll(".clin-roster-item, .clin-recent-pick").forEach((btn) => {
      btn.addEventListener("click", () => loadWorkspace(btn.dataset.cid, { patientSwitch: true }));
    });

    document.getElementById("clin-open-chat-btn")?.addEventListener("click", async () => {
      if (p.clinical_conversation_id) {
        ns.medical.setMode("chat");
        await ns.chat.selectConversation(p.clinical_conversation_id);
      } else {
        ns.notify.toast("No Clinical Room linked yet", "info");
      }
    });

    document.getElementById("clin-open-vault-btn")?.addEventListener("click", () => {
      if (ns.medical?.setActiveCircleId) ns.medical.setActiveCircleId(p.care_circle_id);
      ns.medical.setMode("vault");
    });

    const clearCycleBtn = document.getElementById("clin-clear-cycle-btn");
    clearCycleBtn?.addEventListener("click", async () => {
      if (clearCycleBtn.disabled) return;
      const execClear = async () => {
        await ns.api.post(`/api/clinician/cycles/${clearCycleBtn.dataset.cid}/clear`, { note: "Cleared on Clinician Desk" });
        ns.notify.toast("Cycle signed off as Fit-for-Treatment", "success");
        loadWorkspace(selectedCircleId);
      };
      try {
        if (ns.craft?.withButtonProgress) {
          await ns.craft.withButtonProgress(clearCycleBtn, execClear, { loadingLabel: "Clearing…", doneLabel: "Cleared" });
        } else {
          await execClear();
        }
      } catch (err) {
        ns.notify.toast(err.message, "error");
      }
    });

    const deferCycleBtn = document.getElementById("clin-defer-cycle-btn");
    const openDeferModal = () => {
      const cycleId = deferCycleBtn.dataset.cid;
      const backdrop = document.getElementById("modal-backdrop");
      const card = document.getElementById("modal-card");
      card.innerHTML = `
        <div class="modal-header"><h3>Defer / Hold Treatment Cycle</h3><button type="button" class="icon-btn" id="df-close">✕</button></div>
        <form id="df-form" style="display:flex;flex-direction:column;gap:10px;">
          <input id="df-reason" class="input" required minlength="3" maxlength="400" placeholder="Reason (e.g. Low ANC 0.9 / febrile recovery)" />
          <div>
            <span style="display:block;font-size:0.78rem;font-weight:700;color:var(--text-secondary);margin-bottom:5px;">Auto-Shift Upcoming Chemo &amp; Lab Calendar Dates</span>
            <div class="flag-chips" id="df-shift-chips">
              <button type="button" class="flag-chip selected" data-days="7">+7 Days (Recommended)</button>
              <button type="button" class="flag-chip" data-days="14">+14 Days</button>
              <button type="button" class="flag-chip" data-days="0">Do Not Shift Dates</button>
            </div>
            <input type="hidden" id="df-shift-days" value="7" />
          </div>
          <button type="submit" class="btn btn-danger">Confirm Deferral &amp; Notify Care Room</button>
        </form>
      `;
      backdrop.classList.remove("hidden");
      document.getElementById("df-close").onclick = () => backdrop.classList.add("hidden");
      card.querySelectorAll("#df-shift-chips .flag-chip").forEach((b) => {
        b.onclick = () => {
          card.querySelectorAll("#df-shift-chips .flag-chip").forEach((x) => x.classList.remove("selected"));
          b.classList.add("selected");
          document.getElementById("df-shift-days").value = b.dataset.days;
        };
      });
      document.getElementById("df-form").onsubmit = async (ev) => {
        ev.preventDefault();
        try {
          await ns.api.post(`/api/clinician/cycles/${cycleId}/defer`, {
            reason: document.getElementById("df-reason").value.trim(),
            shift_days: parseInt(document.getElementById("df-shift-days")?.value || "0", 10) || 0,
          });
          backdrop.classList.add("hidden");
          ns.notify.toast("Treatment cycle deferred & calendar synced", "info");
          loadWorkspace(selectedCircleId);
        } catch (err) {
          ns.notify.toast(err.message, "error");
        }
      };
    };
    if (deferCycleBtn) {
      if (ns.craft?.bindHoldConfirm) {
        ns.craft.bindHoldConfirm(deferCycleBtn, {
          durationMs: 650,
          hintText: "Hold briefly to defer treatment cycle",
          onConfirm: openDeferModal,
        });
      } else {
        deferCycleBtn.addEventListener("click", openDeferModal);
      }
    }

    hudEl.querySelectorAll(".clin-rep-3d-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const rep = (d.recent_reports || []).find((x) => x.id === btn.dataset.id);
        const host = document.getElementById("clin-bm3d-host");
        if (!rep || !rep.cancer_localization || !host || !ns.bodymap3d) return;
        ns.bodymap3d.requestOrganFocus(p.care_circle_id, rep.cancer_localization);
        ns.bodymap3d.mount(host, {
          circleId: p.care_circle_id,
          mode: "clinician",
          cancerType: p.cancer_type || null,
          cancerLocalization: rep.cancer_localization,
          biologicalSex: d.biometrics?.biological_sex || p.biological_sex || null,
          pins: d.pain_pins || [],
        });
        host.scrollIntoView({ behavior: "smooth", block: "center" });
      });
    });

    hudEl.querySelectorAll(".clin-ack-alert").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          await ns.api.post(`/api/alerts/${btn.dataset.id}/acknowledge`, {});
          ns.notify.toast("Alert acknowledged", "success");
          loadWorkspace(selectedCircleId);
        } catch (err) {
          ns.notify.toast(err.message, "error");
        }
      });
    });

    hudEl.querySelectorAll(".clin-res-alert").forEach((btn) => {
      btn.addEventListener("click", () => {
        openResolveAlertModal(btn.dataset.id, btn.dataset.title || "Triage Alert", () => loadWorkspace(selectedCircleId));
      });
    });

    hudEl.querySelectorAll(".clin-correct-rep").forEach((btn) => {
      btn.addEventListener("click", () => {
        const rep = (d.recent_reports || []).find((x) => x.id === btn.dataset.id);
        if (rep) openCorrectReportModal(rep, () => loadWorkspace(selectedCircleId));
      });
    });

    hudEl.querySelectorAll(".clin-dismiss-rep").forEach((btn) => {
      btn.addEventListener("click", () => {
        const rep = (d.recent_reports || []).find((x) => x.id === btn.dataset.id);
        if (rep) openDismissReportModal(rep, () => loadWorkspace(selectedCircleId));
      });
    });

    hudEl.querySelectorAll(".clin-handoff-alert").forEach((btn) => {
      btn.addEventListener("click", () => {
        const alertId = btn.dataset.id;
        const backdrop = document.getElementById("modal-backdrop");
        const card = document.getElementById("modal-card");
        card.innerHTML = `
          <div class="modal-header"><h3>Pin Nurse-to-Doctor Handoff</h3><button type="button" class="icon-btn" id="ho-close">✕</button></div>
          <div style="font-size:0.82rem;color:var(--text-secondary);margin-bottom:8px;">${esc(btn.dataset.title)}</div>
          <form id="ho-form" style="display:flex;flex-direction:column;gap:10px;">
            <textarea id="ho-note" class="input" rows="3" required minlength="2" maxlength="600" placeholder="Escalation note for attending oncologist..."></textarea>
            <button type="submit" class="btn btn-primary">Pin Handoff for Oncologist</button>
          </form>
        `;
        backdrop.classList.remove("hidden");
        document.getElementById("ho-close").onclick = () => backdrop.classList.add("hidden");
        document.getElementById("ho-form").onsubmit = async (ev) => {
          ev.preventDefault();
          try {
            await ns.api.post(`/api/clinician/alerts/${alertId}/handoff`, {
              handoff_note: document.getElementById("ho-note").value.trim(),
              pinned_for_oncologist: true,
            });
            backdrop.classList.add("hidden");
            ns.notify.toast("Pinned for attending oncologist", "success");
            loadWorkspace(selectedCircleId);
          } catch (err) {
            ns.notify.toast(err.message, "error");
          }
        };
      });
    });

    hudEl.querySelectorAll(".clin-review-rep").forEach((btn) => {
      btn.addEventListener("click", () => openQuickReviewModal(btn.dataset.id, btn.dataset.title));
    });

    hudEl.querySelectorAll(".clin-verify-rep").forEach((btn) => {
      btn.addEventListener("click", () =>
        openVerifyClearanceModal({ id: btn.dataset.id, title: btn.dataset.title || "Report" }, () => loadWorkspace(selectedCircleId))
      );
    });

    hudEl.querySelectorAll(".clin-release-rep, .clin-pend-release-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (window.innerWidth <= 1199) toggleDrawer(false);
        openReleaseReportModal(btn.dataset.id, btn.dataset.title || "Report", () => loadWorkspace(btn.dataset.cid || selectedCircleId));
      });
    });

    document.getElementById("clin-dose-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const drug = document.getElementById("cd-drug").value.trim();
      const dLow = drug.toLowerCase();
      const unit = (dLow.includes("bleomycin") || dLow.includes("blenoxane")) ? "U" : "mg/m2";
      try {
        await ns.api.post(`/api/clinician/patients/${p.care_circle_id}/cumulative-doses`, {
          drug_name: drug,
          actual_dose_mg_m2: parseFloat(document.getElementById("cd-amt").value),
          unit,
          cycle_number: parseInt(document.getElementById("cd-cyc").value || "1", 10),
        });
        ns.notify.toast("Cumulative dose logged", "success");
        loadWorkspace(selectedCircleId);
      } catch (err) {
        ns.notify.toast(err.message, "error");
      }
    });

    hudEl.querySelectorAll(".clin-surv-done").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          await ns.api.patch(`/api/surveillance/${btn.dataset.id}`, { status: "completed" });
          ns.notify.toast("Surveillance milestone completed", "success");
          loadWorkspace(selectedCircleId);
        } catch (err) {
          ns.notify.toast(err.message, "error");
        }
      });
    });

    document.getElementById("cc-sex")?.addEventListener("change", (e) => {
      const clinBmHost = document.getElementById("clin-bm3d-host");
      if (clinBmHost) ns.bodymap3d?.setBiologicalSex?.(clinBmHost, e.target.value);
    });

    document.getElementById("clin-calc-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const nextSex = document.getElementById("cc-sex").value;
        const out = await ns.api.post(`/api/clinician/patients/${p.care_circle_id}/calculators`, {
          weight_kg: parseFloat(document.getElementById("cc-wt").value),
          height_cm: parseFloat(document.getElementById("cc-ht").value),
          age_years: parseInt(document.getElementById("cc-age").value, 10),
          biological_sex: nextSex,
          serum_creatinine_mg_dl: parseFloat(document.getElementById("cc-scr").value),
          save_biometrics: true,
        });
        const clinBmHost = document.getElementById("clin-bm3d-host");
        if (clinBmHost) ns.bodymap3d?.setBiologicalSex?.(clinBmHost, nextSex);
        const box = document.getElementById("clin-calc-result");
        if (box) {
          const crclHtml = out.crcl_ml_min != null
            ? `<strong>CrCl:</strong> ${out.crcl_ml_min} mL/min`
            : `<strong>CrCl:</strong> <span style="color:#92400e;">Not calculated (adult 18+ formula only)</span>`;
          const warnHtml = out.crcl_warning
            ? `<div style="font-size:0.71rem;color:#92400e;margin-top:3px;font-weight:600;">${esc(out.crcl_warning)}</div>`
            : "";
          box.innerHTML = `<div style="margin-top:6px;padding:7px 9px;border-radius:9px;background:#f0fdfa;border:1px solid #99f6e4;color:#0f766e;"><strong>BSA:</strong> ${out.bsa_m2} m² · ${crclHtml}${warnHtml}<div style="font-size:0.69rem;color:var(--text-muted);">${esc(out.units_locked)}</div></div>`;
        }
      } catch (err) {
        ns.notify.toast(err.message, "error");
      }
    });

    document.getElementById("clin-quick-reduce-btn")?.addEventListener("click", () => {
      document.getElementById("co-type").value = "medication";
      document.getElementById("co-priority").value = "urgent";
      document.getElementById("co-title").value = "Reduce Paclitaxel Dose 20% + Renal Panel & Chest X-Ray";
      document.getElementById("co-inst").value = "Reduce Paclitaxel by 20% for CTCAE G2 peripheral sensory neuropathy; obtain pre-infusion Renal Panel (Creatinine check) and repeat Chest X-Ray.";
      document.getElementById("co-notify").checked = true;
      document.getElementById("co-title").focus();
    });

    document.getElementById("clin-quick-protocol-btn")?.addEventListener("click", async () => {
      const btn = document.getElementById("clin-quick-protocol-btn");
      const convId = p.clinical_conversation_id;
      const runProtocol = async () => {
        if (!convId) {
          throw new Error("Clinical Room conversation not linked yet");
        }
        await ns.api.post(`/api/conversations/${convId}/messages`, {
          content: "Start prescribed cough suppressant & soothing throat rinse; clinic nurse will check your port site tomorrow at 10 AM.",
          message_type: "text",
        });
        ns.notify.toast("Clinical protocol sent to Clinical Room", "success");
      };
      try {
        if (ns.craft?.withButtonProgress && btn) {
          await ns.craft.withButtonProgress(btn, runProtocol, { loadingLabel: "Sending…", doneLabel: "Sent" });
        } else {
          await runProtocol();
        }
      } catch (err) {
        ns.notify.toast(err.message, "error");
      }
    });

    const orderForm = document.getElementById("clin-order-form");
    orderForm?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const submitBtn = orderForm.querySelector('button[type="submit"]');
      const runOrder = async () => {
        await ns.api.post(`/api/clinician/patients/${p.care_circle_id}/orders`, {
          order_type: document.getElementById("co-type").value,
          priority: document.getElementById("co-priority").value,
          title: document.getElementById("co-title").value.trim(),
          instructions: document.getElementById("co-inst").value.trim() || null,
          notify_clinical_room: document.getElementById("co-notify").checked,
        });
        ns.notify.toast("Clinical order issued", "success");
        loadWorkspace(selectedCircleId);
      };
      try {
        if (ns.craft?.withButtonProgress && submitBtn) {
          await ns.craft.withButtonProgress(submitBtn, runOrder, { loadingLabel: "Issuing…", doneLabel: "Issued" });
        } else {
          await runOrder();
        }
      } catch (err) {
        ns.notify.toast(err.message, "error");
      }
    });

    hudEl.querySelectorAll(".clin-ord-status").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          await ns.api.patch(`/api/clinician/orders/${btn.dataset.id}`, { status: btn.dataset.st });
          ns.notify.toast(`Order marked ${btn.dataset.st}`, "success");
          loadWorkspace(selectedCircleId);
        } catch (err) {
          ns.notify.toast(err.message, "error");
        }
      });
    });

    document.getElementById("clin-soap-autofill")?.addEventListener("click", () => {
      const latest = d.vitals_series[d.vitals_series.length - 1];
      const oEl = document.getElementById("soap-o");
      const sEl = document.getElementById("soap-s");
      if (latest && oEl) {
        oEl.value = `Temp ${latest.temperature_c ?? "--"}°C, Pain ${latest.pain_score}/10, Nausea ${latest.nausea_score}/10, SpO2 ${latest.spo2 ?? "--"}%, Triage: ${latest.triage_level.toUpperCase()}${p.active_regimen ? `, ${p.active_regimen} Day ${p.cycle_day || 1}` : ""}`;
      } else if (oEl) {
        oEl.value = `${p.cancer_type || "Oncology"} ${p.stage || ""} — awaiting latest home vitals.`;
      }
      if (sEl && !sEl.value) {
        sEl.value = d.open_alerts.length
          ? `Patient flagged ${d.open_alerts.length} open triage alert(s): ${d.open_alerts[0].title}`
          : "Routine follow-up review via OncoCircle.";
      }
    });

    const aiDraftBtn = document.getElementById("clin-soap-ai-draft");
    aiDraftBtn?.addEventListener("click", async () => {
      const runDraft = async () => {
        const draft = await ns.api.post(`/api/clinician/patients/${p.care_circle_id}/soap-draft`, {});
        document.getElementById("soap-s").value = draft.subjective;
        document.getElementById("soap-o").value = draft.objective;
        document.getElementById("soap-a").value = draft.assessment;
        document.getElementById("soap-p").value = draft.plan;
        const b = document.getElementById("clin-soap-verify-banner");
        if (b) {
          b.textContent = draft.verification_banner;
          b.classList.remove("hidden");
        }
      };
      try {
        if (ns.craft?.withButtonProgress) {
          await ns.craft.withButtonProgress(aiDraftBtn, runDraft, { loadingLabel: "Drafting…", doneLabel: "Drafted" });
        } else {
          await runDraft();
        }
      } catch (err) {
        ns.notify.toast(err.message, "error");
      }
    });

    const soapForm = document.getElementById("clin-soap-form");
    soapForm?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const saveSoapBtn = soapForm.querySelector('button[type="submit"]');
      const runSoap = async () => {
        await ns.api.post(`/api/clinician/patients/${p.care_circle_id}/notes`, {
          subjective: document.getElementById("soap-s").value.trim(),
          objective: document.getElementById("soap-o").value.trim(),
          assessment: document.getElementById("soap-a").value.trim(),
          plan: document.getElementById("soap-p").value.trim(),
        });
        ns.notify.toast("Private SOAP note saved", "success");
        loadWorkspace(selectedCircleId);
      };
      try {
        if (ns.craft?.withButtonProgress && saveSoapBtn) {
          await ns.craft.withButtonProgress(saveSoapBtn, runSoap, { loadingLabel: "Saving…", doneLabel: "Saved" });
        } else {
          await runSoap();
        }
      } catch (err) {
        ns.notify.toast(err.message, "error");
      }
    });

    document.getElementById("clin-write-rx-btn")?.addEventListener("click", () => {
      if (ns.ops?.openWriteRxModal) ns.ops.openWriteRxModal(p.care_circle_id, d.er_allergies || [], () => loadWorkspace(selectedCircleId));
    });
    document.getElementById("clin-write-ds-btn")?.addEventListener("click", () => {
      const dx = `${p.cancer_type || "Oncology Care"}${p.stage ? ` (${p.stage})` : ""}`;
      if (ns.ops?.openWriteDischargeModal) ns.ops.openWriteDischargeModal(p.care_circle_id, dx, () => loadWorkspace(selectedCircleId));
    });
    document.getElementById("clin-write-tb-btn")?.addEventListener("click", () => {
      if (ns.ops?.openTumorBoardModal) ns.ops.openTumorBoardModal(p.care_circle_id, () => loadWorkspace(selectedCircleId));
    });
    if (ns.ops?.bindOpsActions) {
      ns.ops.bindOpsActions(hudEl, p.care_circle_id, () => loadWorkspace(selectedCircleId));
    }

    hudEl.querySelectorAll(".clin-del-note").forEach((btn) => {
      const doDeleteNote = async () => {
        try {
          await ns.api.del(`/api/clinician/notes/${btn.dataset.id}`);
          ns.notify.toast("SOAP note deleted", "info");
          loadWorkspace(selectedCircleId);
        } catch (err) {
          ns.notify.toast(err.message, "error");
        }
      };
      if (ns.craft?.bindHoldConfirm) {
        ns.craft.bindHoldConfirm(btn, {
          durationMs: 750,
          hintText: "Hold briefly to delete SOAP note",
          onConfirm: doDeleteNote,
        });
      } else {
        btn.addEventListener("click", doDeleteNote);
      }
    });
  }

  function openQuickReviewModal(reportId, title) {
    const backdrop = document.getElementById("modal-backdrop");
    const card = document.getElementById("modal-card");
    card.innerHTML = `
      <div class="modal-header"><h3>Clinical Report Review</h3><button type="button" class="icon-btn" id="cr-close">✕</button></div>
      <div style="font-size:0.84rem;color:var(--text-secondary);margin-bottom:10px;"><strong>${esc(title)}</strong></div>
      <form id="cr-form" style="display:flex;flex-direction:column;gap:10px;">
        <textarea id="cr-note" class="input" rows="3" maxlength="1000" placeholder="Clinical guidance for patient (optional)"></textarea>
        <button type="submit" class="btn btn-primary">Confirm Clinical Review</button>
      </form>
    `;
    backdrop.classList.remove("hidden");
    document.getElementById("cr-close").onclick = () => backdrop.classList.add("hidden");
    document.getElementById("cr-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        await ns.api.post(`/api/reports/${reportId}/review`, {
          clinician_note: document.getElementById("cr-note").value.trim() || null,
        });
        backdrop.classList.add("hidden");
        ns.notify.toast("Report marked clinically reviewed", "success");
        loadWorkspace(selectedCircleId);
      } catch (err) {
        ns.notify.toast(err.message, "error");
      }
    };
  }

  const CANONICAL_LAB_MARKERS = [
    "WBC", "ANC", "Hemoglobin", "Platelets", "Creatinine", "AST", "ALT", "SpO2", "Bilirubin", "CEA", "CA-125", "PSA",
  ];

  function openResolveAlertModal(alertId, title, onDone) {
    const backdrop = document.getElementById("modal-backdrop");
    const card = document.getElementById("modal-card");
    if (!backdrop || !card) return;
    card.innerHTML = `
      <div class="modal-header"><h3>Resolve Clinical Alert</h3><button type="button" class="icon-btn" id="ra-close">✕</button></div>
      <div style="font-size:0.84rem;color:var(--text-secondary);margin-bottom:8px;"><strong>${esc(title)}</strong></div>
      <div style="font-size:0.76rem;color:#92400e;background:#fffbeb;border:1px solid #fde68a;border-radius:8px;padding:6px 9px;margin-bottom:10px;">
        Resolving this alert does <strong>not</strong> remove separate holds from fever, CTCAE Grade 3+ symptoms, or abnormal/stale/unreadable labs.
      </div>
      <form id="ra-form" style="display:flex;flex-direction:column;gap:10px;">
        <label style="font-size:0.78rem;font-weight:700;">Resolution Note (required, min 3 chars)</label>
        <textarea id="ra-note" class="input" rows="3" required minlength="3" maxlength="500" placeholder="Document bedside assessment, action taken, and follow-up plan..."></textarea>
        <button type="submit" id="ra-submit" class="btn btn-primary">Confirm Resolution</button>
      </form>
    `;
    backdrop.classList.remove("hidden");
    document.getElementById("ra-close").onclick = () => backdrop.classList.add("hidden");
    document.getElementById("ra-form").onsubmit = async (e) => {
      e.preventDefault();
      const note = document.getElementById("ra-note").value.trim();
      if (note.length < 3) {
        ns.notify.toast("Enter at least 3 characters describing how the alert was resolved.", "error");
        return;
      }
      const subBtn = document.getElementById("ra-submit");
      subBtn.disabled = true;
      try {
        await ns.api.post(`/api/alerts/${alertId}/resolve`, { note });
        backdrop.classList.add("hidden");
        ns.medical?.clearResolvedAlert?.(alertId);
        ns.notify.toast("Alert resolved with audit note", "success");
        if (typeof onDone === "function") onDone();
      } catch (err) {
        ns.notify.toast(err.message, "error");
        subBtn.disabled = false;
      }
    };
  }

  function openDismissReportModal(rep, onDone) {
    const backdrop = document.getElementById("modal-backdrop");
    const card = document.getElementById("modal-card");
    if (!backdrop || !card || !rep) return;
    card.innerHTML = `
      <div class="modal-header"><h3>Dismiss Bad Report</h3><button type="button" class="icon-btn" id="dis-close">✕</button></div>
      <div style="font-size:0.84rem;margin-bottom:6px;"><strong>${esc(rep.title)}</strong></div>
      <div style="font-size:0.76rem;color:#475569;background:#f8fafc;border:1px solid var(--border);border-radius:8px;padding:7px 9px;margin-bottom:10px;">
        Original report and encrypted file are <strong>kept permanently</strong> as <strong>DISMISSED</strong> for clinical audit.
        Dismissing a report does <strong>not</strong> clear the patient automatically — reassess clearance manually afterward.
      </div>
      <form id="dis-form" style="display:flex;flex-direction:column;gap:10px;">
        <label style="font-size:0.78rem;font-weight:700;">Reason for Dismissal (required, min 3 chars)</label>
        <textarea id="dis-reason" class="input" rows="3" required minlength="3" maxlength="1000" placeholder="e.g. Specimen clotted — repeat draw ordered; wrong patient PDF uploaded"></textarea>
        <button type="submit" id="dis-submit" class="btn btn-danger">Confirm Dismiss (Keep Original)</button>
      </form>
    `;
    backdrop.classList.remove("hidden");
    document.getElementById("dis-close").onclick = () => backdrop.classList.add("hidden");
    document.getElementById("dis-form").onsubmit = async (e) => {
      e.preventDefault();
      const reason = document.getElementById("dis-reason").value.trim();
      if (reason.length < 3) {
        ns.notify.toast("Enter at least 3 characters explaining why this report is dismissed.", "error");
        return;
      }
      const subBtn = document.getElementById("dis-submit");
      subBtn.disabled = true;
      try {
        await ns.api.post(`/api/reports/${rep.id}/dismiss`, { reason });
        backdrop.classList.add("hidden");
        ns.notify.toast("Report dismissed — original kept for audit. Reassess clearance manually.", "info");
        if (typeof onDone === "function") onDone();
      } catch (err) {
        ns.notify.toast(err.message, "error");
        subBtn.disabled = false;
      }
    };
  }

  function _markerRowHtml(b = {}) {
    const isUnreadable = b.unit === "unreadable";
    const isMissingUnit = !b.unit || isUnreadable || b.unit === "unit missing";
    const valStr = isUnreadable || b.value == null ? "" : String(b.value);
    const unitStr = isMissingUnit ? "" : String(b.unit);
    const opts = CANONICAL_LAB_MARKERS.map(
      (nm) => `<option value="${nm}" ${b.name === nm ? "selected" : ""}>${nm}</option>`
    ).join("");
    return `
      <div class="cor-bm-row" style="display:grid;grid-template-columns:1.2fr 0.9fr 1.1fr auto;gap:6px;align-items:center;">
        <select class="input cor-bm-name" aria-label="Biomarker name">${opts}</select>
        <input class="input cor-bm-val" type="number" step="any" min="0" required value="${esc(valStr)}" placeholder="Value" aria-label="Biomarker value" />
        <input class="input cor-bm-unit" type="text" required value="${esc(unitStr)}" placeholder="e.g. x10^9/L, /cumm" aria-label="Biomarker unit" />
        <button type="button" class="icon-btn cor-bm-rem" title="Remove row" style="width:28px;height:28px;">✕</button>
      </div>`;
  }

  function openCorrectReportModal(rep, onDone) {
    const backdrop = document.getElementById("modal-backdrop");
    const card = document.getElementById("modal-card");
    if (!backdrop || !card || !rep) return;
    const initRows = (rep.biomarkers && rep.biomarkers.length ? rep.biomarkers : [{ name: "Platelets", value: "", unit: "" }])
      .map((b) => _markerRowHtml(b))
      .join("");
    card.innerHTML = `
      <div class="modal-header"><h3>Correct Lab Report (Keep Original)</h3><button type="button" class="icon-btn" id="cor-close">✕</button></div>
      <div style="font-size:0.84rem;margin-bottom:6px;"><strong>${esc(rep.title)}</strong> <span style="font-size:0.74rem;color:var(--text-muted);">(${esc(ns.api.formatDateTime(rep.report_date))})</span></div>
      <div style="font-size:0.75rem;color:#475569;background:#f8fafc;border:1px solid var(--border);border-radius:8px;padding:7px 9px;margin-bottom:10px;">
        Original report stays unchanged as <strong>SUPERSEDED</strong>. Original lab date is preserved so stale labs remain flagged.
        Correcting a report does <strong>not</strong> clear the patient automatically — verify and sign off clearance manually.
      </div>
      <form id="cor-form" style="display:flex;flex-direction:column;gap:10px;">
        <div style="display:flex;justify-content:space-between;align-items:center;">
          <span style="font-size:0.78rem;font-weight:700;">Verified Biomarker Values &amp; Units</span>
          <button type="button" id="cor-add-row" class="btn btn-secondary" style="min-height:26px;padding:2px 8px;font-size:0.72rem;">+ Add Marker</button>
        </div>
        <div id="cor-rows-host" style="display:flex;flex-direction:column;gap:6px;">${initRows}</div>
        <label style="font-size:0.78rem;font-weight:700;">Reason for Correction (required, min 3 chars)</label>
        <textarea id="cor-reason" class="input" rows="2" required minlength="3" maxlength="1000" placeholder="e.g. Verified value and unit against original lab PDF"></textarea>
        <button type="submit" id="cor-submit" class="btn btn-primary">Save Corrected Version (Keep Original)</button>
      </form>
    `;
    backdrop.classList.remove("hidden");
    const host = document.getElementById("cor-rows-host");
    const bindRemove = () => {
      host.querySelectorAll(".cor-bm-rem").forEach((b) => {
        b.onclick = () => {
          if (host.querySelectorAll(".cor-bm-row").length > 1) b.closest(".cor-bm-row")?.remove();
        };
      });
    };
    bindRemove();
    document.getElementById("cor-add-row").onclick = () => {
      host.insertAdjacentHTML("beforeend", _markerRowHtml({ name: "ANC", value: "", unit: "" }));
      bindRemove();
    };
    document.getElementById("cor-close").onclick = () => backdrop.classList.add("hidden");
    document.getElementById("cor-form").onsubmit = async (e) => {
      e.preventDefault();
      const reason = document.getElementById("cor-reason").value.trim();
      if (reason.length < 3) {
        ns.notify.toast("Enter at least 3 characters explaining this correction.", "error");
        return;
      }
      const biomarkers = [];
      for (const row of host.querySelectorAll(".cor-bm-row")) {
        const name = row.querySelector(".cor-bm-name").value;
        const valRaw = row.querySelector(".cor-bm-val").value.trim();
        const unit = row.querySelector(".cor-bm-unit").value.trim();
        const val = parseFloat(valRaw);
        if (!valRaw || !Number.isFinite(val) || val < 0 || !unit) {
          ns.notify.toast(`Provide a valid numeric value and explicit unit for ${name}.`, "error");
          return;
        }
        biomarkers.push({ name, value: val, unit });
      }
      const subBtn = document.getElementById("cor-submit");
      subBtn.disabled = true;
      try {
        await ns.api.post(`/api/reports/${rep.id}/correct`, { reason, biomarkers });
        backdrop.classList.add("hidden");
        ns.notify.toast("Corrected version saved — original kept. Reassess clearance manually.", "success");
        if (typeof onDone === "function") onDone();
      } catch (err) {
        ns.notify.toast(err.message, "error");
        subBtn.disabled = false;
      }
    };
  }

  function openReleaseReportModal(repId, repTitle, onDone) {
    const backdrop = document.getElementById("modal-backdrop");
    const card = document.getElementById("modal-card");
    if (!backdrop || !card || !repId) return;
    card.innerHTML = `
      <div class="modal-header"><h3>Release Report to Patient</h3><button type="button" class="icon-btn" id="rel-close" aria-label="Close release dialog">✕</button></div>
      <form id="rel-form" class="rel-form">
        <div class="rel-form-body">
          <div style="font-size:0.82rem;color:var(--text-secondary);">
            Write all four plain-language sections for <strong>${esc(repTitle || "this report")}</strong> before releasing it. Blank or space-only entries are rejected.
          </div>
          <label class="ux-field" style="gap:3px;">
            <span class="ux-field-label" style="font-size:0.78rem;font-weight:700;">1. What did we find? <span style="color:#b91c1c;">*</span></span>
            <textarea id="rel-found" class="input" rows="2" required maxlength="1500" placeholder="Write the finding in plain words..."></textarea>
          </label>
          <label class="ux-field" style="gap:3px;">
            <span class="ux-field-label" style="font-size:0.78rem;font-weight:700;">2. What does it mean for me? <span style="color:#b91c1c;">*</span></span>
            <textarea id="rel-means" class="input" rows="2" required maxlength="1500" placeholder="Explain what this means for the patient..."></textarea>
          </label>
          <label class="ux-field" style="gap:3px;">
            <span class="ux-field-label" style="font-size:0.78rem;font-weight:700;">3. What happens next? <span style="color:#b91c1c;">*</span></span>
            <textarea id="rel-next" class="input" rows="2" required maxlength="1500" placeholder="Next visit, treatment step, or repeat test..."></textarea>
          </label>
          <label class="ux-field" style="gap:3px;">
            <span class="ux-field-label" style="font-size:0.78rem;font-weight:700;">4. When should I call? <span style="color:#b91c1c;">*</span></span>
            <textarea id="rel-call" class="input" rows="2" required maxlength="1500" placeholder="Specific symptoms and clinic phone/hours..."></textarea>
          </label>
        </div>
        <div class="rel-form-footer">
          <div id="rel-err" class="ux-inline-err hidden" role="alert" aria-live="assertive" style="padding:7px 10px;border-radius:8px;background:#fef2f2;border:1px solid #fecaca;color:#b91c1c;font-size:0.8rem;font-weight:600;"></div>
          <button type="submit" id="rel-submit" class="btn btn-primary" style="width:100%;">Confirm &amp; Release to Patient</button>
        </div>
      </form>
    `;
    backdrop.classList.remove("hidden");
    const errBox = document.getElementById("rel-err");
    const showRelErr = (msg) => {
      if (errBox) {
        errBox.textContent = msg;
        errBox.classList.remove("hidden");
      }
      ns.notify.toast(msg, "error");
    };
    document.getElementById("rel-close").onclick = () => backdrop.classList.add("hidden");
    document.getElementById("rel-form").onsubmit = async (ev) => {
      ev.preventDefault();
      if (errBox) {
        errBox.textContent = "";
        errBox.classList.add("hidden");
      }
      const fields = [
        ["rel-found", "What did we find?"],
        ["rel-means", "What does it mean for me?"],
        ["rel-next", "What happens next?"],
        ["rel-call", "When should I call?"],
      ];
      const payload = {};
      const keyMap = {
        "rel-found": "what_we_found",
        "rel-means": "what_it_means",
        "rel-next": "what_happens_next",
        "rel-call": "when_to_call",
      };
      for (const [id, lbl] of fields) {
        const el = document.getElementById(id);
        const val = (el?.value || "").trim();
        if (!val) {
          showRelErr(`Please fill in: ${lbl}`);
          el?.focus();
          return;
        }
        payload[keyMap[id]] = val;
      }
      const subBtn = document.getElementById("rel-submit");
      subBtn.disabled = true;
      try {
        await ns.api.post(`/api/reports/${repId}/release`, payload);
        backdrop.classList.add("hidden");
        ns.notify.toast("Report released with plain-language explanation", "success");
        if (typeof onDone === "function") onDone();
      } catch (err) {
        showRelErr(err.message || "Could not release report.");
        subBtn.disabled = false;
      }
    };
  }

  async function openVerifyClearanceModal(rep, onDone) {
    const repId = rep?.id;
    if (!repId) return;
    if (ns.medical?.isDemoMode?.()) {
      ns.notify.toast("Pre-chemo clearance verification is disabled in demo mode.", "warning");
      return;
    }
    const backdrop = document.getElementById("modal-backdrop");
    const card = document.getElementById("modal-card");
    if (!backdrop || !card) return;
    card.innerHTML = `
      <div class="modal-header">
        <h3 style="margin:0;">Verify Report for Clearance</h3>
        <button type="button" id="ver-close" class="icon-btn" aria-label="Close">✕</button>
      </div>
      <div style="font-size:0.84rem;color:var(--text-secondary);padding:12px 0;">Loading extracted values and conflict checks...</div>
    `;
    backdrop.classList.remove("hidden");
    const close = () => backdrop.classList.add("hidden");
    document.getElementById("ver-close").onclick = close;

    let preview;
    try {
      preview = await ns.api.get(`/api/reports/${repId}/verification-preview`);
    } catch (err) {
      card.innerHTML = `
        <div class="modal-header">
          <h3 style="margin:0;">Verify Report for Clearance</h3>
          <button type="button" id="ver-close" class="icon-btn" aria-label="Close">✕</button>
        </div>
        <div role="alert" style="margin-top:8px;padding:10px 12px;border-radius:10px;background:#fef2f2;border:1px solid #fecaca;color:#991b1b;font-size:0.84rem;">
          ${esc(err.message || "Could not load verification preview.")}
        </div>
        <div style="display:flex;justify-content:flex-end;margin-top:12px;">
          <button type="button" id="ver-cancel" class="btn btn-secondary">Close</button>
        </div>
      `;
      document.getElementById("ver-close").onclick = close;
      document.getElementById("ver-cancel").onclick = close;
      return;
    }

    const bios = preview.biomarkers || [];
    const conflicts = preview.conflicts || [];
    const hasConflicts = conflicts.length > 0;
    const bioRows = bios.length
      ? bios
          .map((b) => {
            const flag = b.flag || (b.needs_review ? "needs_review" : "");
            const valText = b.unit === "unreadable" ? "Unreadable" : `${b.value} ${b.unit || ""}`.trim();
            return `<tr>
              <td style="padding:6px 8px;border-bottom:1px solid var(--border);font-weight:600;">${esc(b.name)}</td>
              <td style="padding:6px 8px;border-bottom:1px solid var(--border);font-variant-numeric:tabular-nums;">${esc(valText)}${b.raw_text ? ` <span style="color:var(--text-muted);font-size:0.74rem;">[${esc(b.raw_text)}]</span>` : ""}</td>
              <td style="padding:6px 8px;border-bottom:1px solid var(--border);font-size:0.75rem;">${esc(flag || "—")}${b.ctcae_grade ? ` (G${esc(b.ctcae_grade)})` : ""}</td>
            </tr>`;
          })
          .join("")
      : `<tr><td colspan="3" style="padding:8px;color:var(--text-muted);font-size:0.8rem;">No numeric biomarkers extracted from this report.</td></tr>`;

    const conflictHtml = hasConflicts
      ? `<div role="alert" style="background:#fffbeb;border:1.5px solid #f59e0b;border-left:4px solid #b45309;border-radius:10px;padding:10px 12px;margin-top:10px;">
          <div style="font-weight:700;color:#92400e;font-size:0.84rem;margin-bottom:6px;">
            Conflicting Results Detected (${conflicts.length}) — Review Before Confirming
          </div>
          <ul style="margin:0;padding-left:18px;font-size:0.79rem;color:#78350f;display:flex;flex-direction:column;gap:4px;">
            ${conflicts
              .map(
                (c) =>
                  `<li><strong>${esc(c.biomarker)}:</strong> this report shows <strong>${esc(c.new_value ?? "—")} ${esc(c.unit || "")}</strong> vs <strong>${esc(c.other_value ?? "—")} ${esc(c.unit || "")}</strong> in "${esc(c.other_report_title || "Report")}" (${esc(c.other_report_date ? ns.api.formatDateTime(c.other_report_date) : "undated")}${c.other_is_verified ? ", verified" : ", unverified"}${c.other_source_role ? `, ${esc(c.other_source_role)}` : ""})</li>`
              )
              .join("")}
          </ul>
        </div>`
      : `<div style="background:#f0fdf4;border:1px solid #bbf7d0;border-radius:10px;padding:8px 12px;margin-top:10px;font-size:0.79rem;color:#166534;">
          No conflicting biomarker values detected against recent active reports.
        </div>`;

    card.innerHTML = `
      <div class="modal-header">
        <div>
          <h3 style="margin:0;">Verify Report for Clearance</h3>
          <div style="font-size:0.76rem;color:var(--text-muted);margin-top:2px;">
            ${esc(preview.title || rep.title || "Report")} · ${esc(preview.report_date ? ns.api.formatDateTime(preview.report_date) : "Date not set")}${preview.uploaded_by_name ? ` · Uploaded by ${esc(preview.uploaded_by_name)}` : ""}
          </div>
        </div>
        <button type="button" id="ver-close" class="icon-btn" aria-label="Close">✕</button>
      </div>
      <form id="ver-form" style="display:flex;flex-direction:column;gap:10px;margin-top:8px;">
        <div style="font-size:0.79rem;color:var(--text-secondary);">
          "Reviewed" only marks that you looked at the file. Verifying makes these values eligible for pre-chemo clearance checks.
        </div>
        <div style="max-height:200px;overflow:auto;border:1px solid var(--border);border-radius:10px;">
          <table style="width:100%;border-collapse:collapse;font-size:0.8rem;">
            <thead>
              <tr style="background:var(--surface-subtle, #f8fafc);text-align:left;">
                <th style="padding:6px 8px;border-bottom:1px solid var(--border);">Biomarker</th>
                <th style="padding:6px 8px;border-bottom:1px solid var(--border);">Value</th>
                <th style="padding:6px 8px;border-bottom:1px solid var(--border);">Flag</th>
              </tr>
            </thead>
            <tbody>${bioRows}</tbody>
          </table>
        </div>
        ${conflictHtml}
        <label style="display:flex;align-items:flex-start;gap:8px;font-size:0.82rem;cursor:pointer;">
          <input type="checkbox" id="ver-confirm" style="margin-top:3px;min-width:16px;min-height:16px;" />
          <span>I checked the original lab report and confirm these values are accurate for pre-chemo clearance.</span>
        </label>
        ${
          hasConflicts
            ? `<label style="display:flex;align-items:flex-start;gap:8px;font-size:0.82rem;color:#92400e;font-weight:600;cursor:pointer;">
                <input type="checkbox" id="ver-ack-conflicts" style="margin-top:3px;min-width:16px;min-height:16px;" />
                <span>I acknowledge the conflicting result(s) above and explained why this report should be trusted.</span>
              </label>`
            : ""
        }
        <div>
          <label for="ver-note" style="display:block;font-size:0.78rem;font-weight:600;margin-bottom:4px;">
            Verification Note ${hasConflicts ? "(required because conflicts exist)" : "(optional)"}
          </label>
          <textarea id="ver-note" class="input" rows="2" maxlength="1000" placeholder="${hasConflicts ? "e.g., Confirmed signed repeat hospital CBC PDF matches these values" : "Optional verification note"}"></textarea>
        </div>
        <div id="ver-err" role="alert" class="hidden" style="padding:8px 10px;border-radius:8px;background:#fef2f2;border:1px solid #fecaca;color:#991b1b;font-size:0.8rem;"></div>
        <div style="display:flex;justify-content:flex-end;gap:8px;flex-wrap:wrap;margin-top:4px;">
          <button type="button" id="ver-cancel" class="btn btn-secondary">Cancel</button>
          <button type="submit" id="ver-submit" class="btn btn-primary">Confirm Verification</button>
        </div>
      </form>
    `;
    const errBox = document.getElementById("ver-err");
    const showVerErr = (msg) => {
      if (errBox) {
        errBox.textContent = msg;
        errBox.classList.remove("hidden");
      }
      ns.notify.toast(msg, "error");
    };
    document.getElementById("ver-close").onclick = close;
    document.getElementById("ver-cancel").onclick = close;
    document.getElementById("ver-form").onsubmit = async (ev) => {
      ev.preventDefault();
      if (errBox) {
        errBox.textContent = "";
        errBox.classList.add("hidden");
      }
      const confirmed = Boolean(document.getElementById("ver-confirm")?.checked);
      if (!confirmed) {
        showVerErr("Tick the confirmation box after checking the original report.");
        document.getElementById("ver-confirm")?.focus();
        return;
      }
      const ackConflicts = hasConflicts ? Boolean(document.getElementById("ver-ack-conflicts")?.checked) : false;
      const note = (document.getElementById("ver-note")?.value || "").trim();
      if (hasConflicts && !ackConflicts) {
        showVerErr("Tick the conflict acknowledgement box before confirming.");
        document.getElementById("ver-ack-conflicts")?.focus();
        return;
      }
      if (hasConflicts && note.length < 3) {
        showVerErr("Enter a verification note (at least 3 characters) explaining why this report supersedes the conflict.");
        document.getElementById("ver-note")?.focus();
        return;
      }
      const subBtn = document.getElementById("ver-submit");
      subBtn.disabled = true;
      try {
        await ns.api.post(`/api/reports/${repId}/verify-for-clearance`, {
          confirm: true,
          acknowledge_conflicts: ackConflicts,
          note: note || null,
        });
        close();
        ns.notify.toast("Report verified for clearance", "success");
        if (typeof onDone === "function") onDone();
      } catch (err) {
        showVerErr(err.message || "Could not verify report.");
        subBtn.disabled = false;
      }
    };
  }

  ns.clinician = {
    loadWorkspace,
    getSelectedCircleId: () => selectedCircleId,
    openResolveAlertModal,
    openReleaseReportModal,
    openCorrectReportModal,
    openDismissReportModal,
    openVerifyClearanceModal,
  };
})(window.LanApp);
