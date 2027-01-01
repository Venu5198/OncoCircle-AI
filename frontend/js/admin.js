/* Hospital Management (hospital_admin) Intake, Claim PIN & Document Sync Desk */
window.LanApp = window.LanApp || {};

(function (ns) {
  let overview = null;
  let selectedCircleId = null;
  let registryQuery = "";
  let registryFilter = "all"; // "all" | "pending" | "claimed"
  let adminSubTab = "intake"; // "intake" | "queue" | "billing" | "discharge"
  let lastClaimInfo = null;
  let intakeDraft = {};
  const ADM_RECENT_KEY = "oncocircle_recent_admin";

  function pushRecentAdmin(circleId) {
    if (!circleId) return;
    try {
      const prev = JSON.parse(localStorage.getItem(ADM_RECENT_KEY) || "[]").filter((x) => x !== circleId);
      prev.unshift(circleId);
      localStorage.setItem(ADM_RECENT_KEY, JSON.stringify(prev.slice(0, 4)));
    } catch (_) {}
  }

  function getRecentAdminIds() {
    try {
      return JSON.parse(localStorage.getItem(ADM_RECENT_KEY) || "[]");
    } catch (_) {
      return [];
    }
  }

  const esc = (s) => (ns.api && ns.api.escapeHtml ? ns.api.escapeHtml(s == null ? "" : String(s)) : String(s ?? ""));

  async function loadWorkspace(preferredCircleId = null, opts = {}) {
    const hudEl = document.getElementById("medical-hud-view");
    if (!hudEl) return;
    const isBgRefresh = Boolean(opts && opts.background);
    const me = ns.chat.getCurrentUser();
    if (!me || me.role !== "hospital_admin") {
      hudEl.innerHTML = `<div class="hud-container"><div class="error-banner">Hospital Management role required to access Intake Desk.</div></div>`;
      return;
    }

    try {
      overview = await ns.api.get("/api/admin/overview");
    } catch (err) {
      hudEl.innerHTML = `<div class="hud-container"><div class="error-banner">${esc(err.message)}</div></div>`;
      return;
    }

    const patients = overview.patients || [];
    if (preferredCircleId && patients.some((p) => p.care_circle_id === preferredCircleId)) {
      selectedCircleId = preferredCircleId;
    } else if (!selectedCircleId || !patients.some((p) => p.care_circle_id === selectedCircleId)) {
      selectedCircleId = patients[0]?.care_circle_id || null;
    }
    pushRecentAdmin(selectedCircleId);

    let reports = [];
    let reportsRestricted = false;
    let auditLogs = [];
    let adminQueue = [];
    let liveQueueBoard = null;
    let pendingRefills = [];
    let billingOverview = null;
    let discharges = [];
    let labOrders = [];
    const [qRes, refRes, liveQRes] = await Promise.allSettled([
      ns.api.get("/api/admin/queue"),
      ns.api.get("/api/prescriptions/refills/pending"),
      ns.api.get("/api/queue/live"),
    ]);
    if (qRes.status === "fulfilled") adminQueue = qRes.value || [];
    if (refRes.status === "fulfilled") pendingRefills = refRes.value || [];
    if (liveQRes.status === "fulfilled") liveQueueBoard = liveQRes.value || null;

    if (selectedCircleId) {
      const [repRes, audRes, billRes, dsRes, labRes] = await Promise.allSettled([
        ns.api.get(`/api/admin/patients/${selectedCircleId}/reports`),
        ns.api.get(`/api/admin/patients/${selectedCircleId}/audit-logs`),
        ns.api.get(`/api/care-circles/${selectedCircleId}/billing`),
        ns.api.get(`/api/care-circles/${selectedCircleId}/discharge-summaries`),
        ns.api.get(`/api/care-circles/${selectedCircleId}/lab-bookings`),
      ]);
      if (repRes.status === "fulfilled") {
        reports = repRes.value || [];
      } else if (repRes.reason && repRes.reason.status === 403) {
        reportsRestricted = true;
      }
      if (audRes.status === "fulfilled") {
        auditLogs = audRes.value || [];
      }
      if (billRes.status === "fulfilled") billingOverview = billRes.value;
      if (dsRes.status === "fulfilled") discharges = dsRes.value || [];
      if (labRes.status === "fulfilled") labOrders = labRes.value || [];
    }

    renderAdminDesk(hudEl, { reports, reportsRestricted, auditLogs, adminQueue, liveQueueBoard, pendingRefills, billingOverview, discharges, labOrders }, opts);
    if (!hudEl.dataset.calWsBound && ns.ws?.on) {
      hudEl.dataset.calWsBound = "1";
      ns.ws.on("calendar.updated", () => {
        if (!hudEl.classList.contains("hidden")) loadWorkspace(selectedCircleId, { background: true });
      });
      ns.ws.on("queue.updated", () => {
        if (!hudEl.classList.contains("hidden")) loadWorkspace(selectedCircleId, { background: true });
      });
    }
  }

  function filteredPatients() {
    const rows = overview?.patients || [];
    return rows.filter((p) => {
      if (registryFilter === "pending" && p.is_claimed) return false;
      if (registryFilter === "claimed" && !p.is_claimed) return false;
      if (!registryQuery.trim()) return true;
      const hay = `${p.display_name} ${p.username} ${p.cancer_type || ""} ${p.stage || ""} ${p.active_regimen || ""}`;
      return ns.notify?.fuzzyMatch ? ns.notify.fuzzyMatch(hay, registryQuery) : hay.toLowerCase().includes(registryQuery.trim().toLowerCase());
    });
  }

  function renderAdminDesk(hudEl, extra, opts = {}) {
    const prevList = hudEl?.querySelector?.(".clin-roster-list");
    if (prevList) ns.craft?.captureFlip?.("adm-roster", prevList);
    const prevScroll = hudEl ? hudEl.scrollTop : 0;
    const ov = overview;
    const rows = filteredPatients();
    const recentAdm = getRecentAdminIds()
      .map((cid) => (ov.patients || []).find((p) => p.care_circle_id === cid))
      .filter((p) => p && p.care_circle_id !== selectedCircleId);
    const sel = (ov.patients || []).find((p) => p.care_circle_id === selectedCircleId) || null;
    const dir = ov.directory || { clinicians: [], caregivers: [], family_members: [] };

    const kpiHtml = `
      <div class="admin-kpi-grid">
        <div class="hud-card admin-kpi-card"><span class="admin-kpi-label">Onboarded Patients</span><strong class="admin-kpi-val" data-count-to="${ov.total_patients}" data-count-key="adm-tot">${ov.total_patients}</strong></div>
        <div class="hud-card admin-kpi-card"><span class="admin-kpi-label">Pending Patient Claim</span><strong class="admin-kpi-val" style="color:var(--triage-amber);" data-count-to="${ov.pending_claim_patients}" data-count-key="adm-pend">${ov.pending_claim_patients}</strong></div>
        <div class="hud-card admin-kpi-card"><span class="admin-kpi-label">Active Claimed Charts</span><strong class="admin-kpi-val" style="color:var(--accent);" data-count-to="${ov.claimed_patients}" data-count-key="adm-claim">${ov.claimed_patients}</strong></div>
        <div class="hud-card admin-kpi-card"><span class="admin-kpi-label">Hospital Reports Synced</span><strong class="admin-kpi-val">${ov.total_reports} (${ov.unreviewed_reports} pending MD)</strong></div>
      </div>
    `;

    const rosterHtml = `
      <aside class="clin-roster">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
          <div>
            <h3 class="hud-card-title" style="margin:0;">Patient Intake Registry</h3>
            <div style="font-size:0.74rem;color:var(--text-muted);">${ov.total_patients} patient chart(s)</div>
          </div>
          <button type="button" id="adm-new-patient-btn" class="btn btn-primary craft-magnetic" style="min-height:32px;padding:4px 10px;font-size:0.77rem;">+ New Patient</button>
        </div>
        <input id="adm-roster-search" class="input" type="search" value="${esc(registryQuery)}" placeholder="Search patient, username, dx..." style="min-height:34px;font-size:0.8rem;" />
        <div class="clin-filter-pills">
          ${[
            ["all", `All (${(ov.patients || []).length})`],
            ["pending", `Pending (${ov.pending_claim_patients})`],
            ["claimed", `Claimed (${ov.claimed_patients})`],
          ]
            .map(([k, lbl]) => `<button type="button" class="vault-filter-pill adm-filter-btn ${registryFilter === k ? "active" : ""}" data-af="${k}">${esc(lbl)}</button>`)
            .join("")}
        </div>
        ${
          recentAdm.length
            ? `<div class="recent-chips-row"><span style="font-size:0.69rem;color:var(--text-muted);font-weight:700;">Recent:</span>${recentAdm
                .map((rp) => `<button type="button" class="recent-chip adm-recent-pick" data-cid="${esc(rp.care_circle_id)}">${esc(rp.display_name)}</button>`)
                .join("")}</div>`
            : ""
        }
        <div class="clin-roster-list">
          ${
            rows.length
              ? rows
                  .map(
                    (p) => `
                  <button type="button" class="clin-roster-item ${p.care_circle_id === selectedCircleId ? "active" : ""}" data-cid="${p.care_circle_id}" data-flip-id="${p.care_circle_id}">
                    <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;width:100%;">
                      <span style="display:inline-flex;align-items:center;gap:8px;min-width:0;">
                        ${ns.api.avatarHtml(p.display_name, p.avatar, "xs")}
                        <strong style="font-size:0.86rem;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(p.display_name)}</strong>
                      </span>
                      <span class="triage-badge ${p.is_claimed ? "green" : "amber"}">${p.is_claimed ? "CLAIMED" : "PENDING PIN"}</span>
                    </div>
                    <div style="font-size:0.74rem;color:var(--text-muted);">@${esc(p.username)} · ${esc(p.cancer_type || "Diagnosis pending")}</div>
                    <div style="display:flex;gap:5px;flex-wrap:wrap;margin-top:4px;">
                      <span class="clin-mini-chip">${p.report_count} doc(s)</span>
                      <span class="clin-mini-chip">${p.clinicians.length} MD · ${p.caregivers.length} CG · ${p.family_members.length} Fam</span>
                    </div>
                  </button>`
                  )
                  .join("")
              : `<div class="muted-state" style="padding:16px 8px;">No patients match filter. Click + New Patient to onboard one.</div>`
          }
        </div>
      </aside>
    `;

    const claimBanner =
      lastClaimInfo && sel && lastClaimInfo.care_circle_id === sel.care_circle_id
        ? `
        <div class="admin-claim-box" role="status">
          <div>
            <strong>1-Time Patient Activation Code Ready</strong>
            <div style="font-size:0.78rem;color:var(--text-secondary);">Share with <strong>${esc(lastClaimInfo.display_name)}</strong> (@${esc(lastClaimInfo.username)}) to activate on <code>/login</code> → <strong>Hospital Claim</strong>:</div>
          </div>
          <div style="display:flex;align-items:center;gap:8px;">
            <code class="admin-claim-code">${esc(lastClaimInfo.claim_code)}</code>
            <button type="button" id="adm-copy-claim-btn" class="btn btn-primary" style="min-height:32px;padding:4px 10px;font-size:0.78rem;">Copy Code</button>
          </div>
        </div>`
        : "";

    const staffOptions = [
      ...dir.clinicians.map((u) => `<option value="${u.id}" data-role="clinician">Oncologist: ${esc(u.display_name)}${u.specialty ? ` (${esc(u.specialty)})` : ""}</option>`),
      ...dir.caregivers.map((u) => `<option value="${u.id}" data-role="caregiver">Caregiver: ${esc(u.display_name)}</option>`),
      ...dir.family_members.map((u) => `<option value="${u.id}" data-role="family">Family/Friend: ${esc(u.display_name)}</option>`),
    ].join("");

    const subTabsHtml = `
      <div class="ops-subtab-bar" role="tablist" aria-label="Hospital Desk Views">
        ${[
          ["intake", "Intake & Documents"],
          ["queue", `OPD Queue & Labs (${(extra.adminQueue || []).length})`],
          ["billing", "Billing & Cashless Pre-Auth"],
          ["discharge", `Refills & Discharge (${(extra.pendingRefills || []).length})`],
        ]
          .map(
            ([k, lbl]) =>
              `<button type="button" class="vault-filter-pill adm-subtab-btn ${adminSubTab === k ? "active" : ""}" data-atab="${k}">${esc(lbl)}</button>`
          )
          .join("")}
      </div>
    `;

    let opsPaneHtml = "";
    if (adminSubTab === "queue") {
      const qRows = extra.adminQueue || [];
      const labRows = extra.labOrders || [];
      const lb = extra.liveQueueBoard || null;
      opsPaneHtml = `
        <article class="hud-card">
          <div class="hud-card-header" style="flex-wrap:wrap;">
            <h3 class="hud-card-title">Live Hospital OPD, Chemo Chair &amp; Reschedule Queue</h3>
            <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
              <span class="badge-pill">${qRows.length} Active Visit(s)</span>
              <button type="button" id="adm-call-next-btn" class="btn btn-primary" style="min-height:32px;padding:4px 12px;font-size:0.78rem;">📣 Call Next Token</button>
            </div>
          </div>
          <div class="adm-queue-board-bar">
            <span><strong>Currently Serving:</strong> ${lb?.currently_serving_token ? `<span class="ops-token-badge sm">#${esc(lb.currently_serving_token)}</span> ${esc(lb.currently_serving_room || "")}` : "No token called yet"}</span>
            <span><strong>Waiting Queue:</strong> ${lb?.waiting_tokens?.length ? lb.waiting_tokens.map((tk) => `#${esc(tk)}`).join(", ") : `${lb?.active_waiting_count || 0} checked-in`}</span>
          </div>
          ${
            qRows.length
              ? qRows
                  .map(
                    (q) => `
                  <div class="med-row">
                    <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;width:100%;flex-wrap:wrap;">
                      <div>
                        <strong>${esc(q.patient_name)}</strong> · ${esc(q.title)}
                        ${q.queue_token ? `<span class="ops-token-badge sm">#${esc(q.queue_token)}</span>` : ""}
                      </div>
                      <span class="triage-badge ${q.status === "completed" ? "green" : "amber"}">${esc(q.status.replace(/_/g, " "))}${q.queue_stage && q.queue_stage !== "none" ? ` · ${esc(q.queue_stage.replace(/_/g, " "))}` : ""}</span>
                    </div>
                    <div style="font-size:0.76rem;color:var(--text-secondary);">Slot: ${esc(ns.api.formatDateTime(q.scheduled_at))}${q.requested_slot_at ? ` · <strong>Requested: ${esc(ns.api.formatDateTime(q.requested_slot_at))}</strong>` : ""}${q.chair_or_room ? ` · ${esc(q.chair_or_room)}` : ""}</div>
                    <div style="display:flex;gap:5px;flex-wrap:wrap;">
                      <button type="button" class="btn btn-primary adm-q-btn" data-id="${esc(q.appointment_id)}" data-stage="checked_in" data-req="${esc(q.requested_slot_at || "")}" style="min-height:28px;padding:3px 9px;font-size:0.73rem;">Confirm &amp; Issue Token</button>
                      <button type="button" class="btn btn-secondary adm-q-btn" data-id="${esc(q.appointment_id)}" data-stage="vitals_done" style="min-height:28px;padding:3px 9px;font-size:0.73rem;">Vitals Done</button>
                      <button type="button" class="btn btn-secondary adm-q-btn" data-id="${esc(q.appointment_id)}" data-stage="in_chair" style="min-height:28px;padding:3px 9px;font-size:0.73rem;">In Chair / MD</button>
                      <button type="button" class="btn btn-secondary adm-q-btn" data-id="${esc(q.appointment_id)}" data-stage="completed" style="min-height:28px;padding:3px 9px;font-size:0.73rem;">Complete</button>
                    </div>
                  </div>`
                  )
                  .join("")
              : `<div class="muted-state">No appointments or queue entries across patients yet.</div>`
          }
        </article>
        ${
          sel
            ? `<article class="hud-card" style="margin-top:12px;">
                 <div class="hud-card-header">
                   <h3 class="hud-card-title">Lab Sample Collection Pipeline · ${esc(sel.display_name)}</h3>
                   <button type="button" id="adm-book-lab-btn" class="btn btn-secondary" style="min-height:30px;padding:4px 10px;font-size:0.76rem;">+ Book Lab Draw</button>
                 </div>
                 ${
                   labRows.length
                     ? labRows
                         .map(
                           (lo) => `
                         <div class="med-row">
                           <div style="display:flex;justify-content:space-between;gap:8px;width:100%;flex-wrap:wrap;">
                             <strong>${esc(lo.title)} <span class="role-pill">${esc(lo.sample_mode.replace(/_/g, " "))}</span></strong>
                             <span class="triage-badge ${lo.tracking_stage === "report_ready" ? "green" : "amber"}">${esc(lo.tracking_stage.replace(/_/g, " "))}</span>
                           </div>
                           <div style="display:flex;gap:5px;flex-wrap:wrap;">
                             <button type="button" class="btn btn-secondary adm-lab-stage-btn" data-id="${esc(lo.id)}" data-st="sample_collected" style="min-height:26px;padding:2px 8px;font-size:0.72rem;">Sample Collected</button>
                             <button type="button" class="btn btn-secondary adm-lab-stage-btn" data-id="${esc(lo.id)}" data-st="processing" style="min-height:26px;padding:2px 8px;font-size:0.72rem;">Processing</button>
                             <button type="button" class="btn btn-primary adm-lab-stage-btn" data-id="${esc(lo.id)}" data-st="report_ready" style="min-height:26px;padding:2px 8px;font-size:0.72rem;">Report Ready</button>
                           </div>
                         </div>`
                         )
                         .join("")
                     : `<div class="ux-empty-teach"><strong>No lab bookings queued</strong><span>Click <strong>+ Book Lab Draw</strong> above to schedule a pre-chemo CBC, RFT, or home collection for ${esc(sel.display_name)}.</span></div>`
                 }
               </article>
               <article class="hud-card" style="margin-top:12px;">
                 <div class="hud-card-header"><h3 class="hud-card-title">Patient Care Calendar &amp; Open Slot Booking · ${esc(sel.display_name)}</h3></div>
                 <div id="adm-patient-cal-host"></div>
               </article>`
            : ""
        }
      `;
    } else if (adminSubTab === "billing" && sel) {
      opsPaneHtml = ns.ops?.renderBillingAndPreAuthHtml ? ns.ops.renderBillingAndPreAuthHtml(extra.billingOverview, sel.care_circle_id, "hospital_admin") : "";
    } else if (adminSubTab === "discharge" && sel) {
      opsPaneHtml = `
        <article class="hud-card" style="margin-bottom:12px;">
          <div class="hud-card-header"><h3 class="hud-card-title">Pending Pharmacy Refill Requests (${(extra.pendingRefills || []).length})</h3></div>
          <div style="display:flex;flex-direction:column;gap:8px;">
            ${ns.ops?.renderRxListHtml ? ns.ops.renderRxListHtml(extra.pendingRefills || [], "hospital_admin") : ""}
          </div>
        </article>
        ${ns.ops?.renderTimelineAndDischargeHtml ? ns.ops.renderTimelineAndDischargeHtml([], extra.discharges || [], sel.care_circle_id, "hospital_admin") : ""}
      `;
    }

    const detailHtml =
      adminSubTab === "queue"
        ? `<div style="display:flex;flex-direction:column;gap:14px;min-width:0;">${subTabsHtml}${opsPaneHtml}</div>`
        : sel
        ? adminSubTab !== "intake"
        ? `<div style="display:flex;flex-direction:column;gap:14px;min-width:0;">${subTabsHtml}${opsPaneHtml}</div>`
        : `
      <div style="display:flex;flex-direction:column;gap:14px;min-width:0;">
        ${subTabsHtml}
        ${claimBanner}

        <article class="hud-card">
          <div class="hud-card-header">
            <div style="display:flex;align-items:center;gap:12px;">
              ${ns.api.avatarHtml(sel.display_name, sel.avatar, "md")}
              <div>
                <h3 class="hud-card-title">${esc(sel.display_name)} <span style="font-weight:500;color:var(--text-muted);">(@${esc(sel.username)})</span></h3>
                <div style="font-size:0.78rem;color:var(--text-muted);margin-top:2px;">
                  ${esc(sel.cancer_type || "Diagnosis not set")}${sel.stage ? ` · ${esc(sel.stage)}` : ""}
                  ${sel.active_regimen ? ` · Regimen: ${esc(sel.active_regimen)} (Day ${sel.cycle_day || 1})` : ""}
                </div>
              </div>
            </div>
            <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
              <span class="triage-badge ${sel.is_claimed ? "green" : "amber"}">${sel.is_claimed ? "Patient Activated" : "⏳ Awaiting Patient Claim"}</span>
              ${sel.dropbox_only ? `<span class="role-pill">🔒 Drop-Box Mode (Upload Only)</span>` : ""}
              <button type="button" id="adm-reissue-claim-btn" class="btn btn-secondary" style="min-height:32px;padding:4px 10px;font-size:0.78rem;">Generate New Claim Code</button>
            </div>
          </div>

          <form id="adm-patch-form" class="admin-patch-grid">
            <label class="ux-field"><span class="ux-field-label">Cancer Diagnosis <span class="ux-opt-tag">Optional</span></span><input id="adm-dx" class="input" placeholder="e.g. Stage IIIA NSCLC" value="${esc(sel.cancer_type || "")}" /></label>
            <label class="ux-field"><span class="ux-field-label">Biological Sex <span class="ux-opt-tag">3D Body</span></span>
              <select id="adm-sex" class="input">
                <option value="" ${!sel.biological_sex ? "selected" : ""}>Auto / Unset</option>
                <option value="female" ${sel.biological_sex === "female" ? "selected" : ""}>Female</option>
                <option value="male" ${sel.biological_sex === "male" ? "selected" : ""}>Male</option>
              </select>
            </label>
            <label class="ux-field"><span class="ux-field-label">Stage <span class="ux-opt-tag">Optional</span></span><input id="adm-stage" class="input" placeholder="e.g. Stage IIIA" value="${esc(sel.stage || "")}" /></label>
            <label class="ux-field"><span class="ux-field-label">Chemo / Therapy Regimen <span class="ux-opt-tag">Optional</span></span><input id="adm-regimen" class="input" placeholder="e.g. Paclitaxel + Carboplatin" /></label>
            <label class="ux-field"><span class="ux-field-label">Starter Medication <span class="ux-opt-tag">Optional</span></span><input id="adm-med-name" class="input" placeholder="e.g. Ondansetron" /></label>
            <label class="ux-field"><span class="ux-field-label">Dose / Schedule <span class="ux-opt-tag">Optional · HH:MM</span></span><input id="adm-med-dose" class="input" placeholder="e.g. 8 mg" /></label>
            <div style="display:flex;align-items:flex-end;"><button type="submit" class="btn btn-primary" style="min-height:36px;width:100%;">Save &amp; Sync Chart</button></div>
          </form>
        </article>

        <div class="admin-two-col">
          <article class="hud-card">
            <div class="hud-card-header" style="flex-wrap:wrap;gap:6px;">
              <h3 class="hud-card-title">Assign Care Team &amp; Family</h3>
              <span class="role-pill">Clinical vs Family Isolated</span>
            </div>
            <div style="display:flex;flex-wrap:wrap;gap:6px;">
              ${sel.clinicians.map((u) => `<span class="role-pill">MD: ${esc(u.display_name)} <button type="button" class="adm-unlink-btn" data-uid="${u.id}" title="Remove">×</button></span>`).join("")}
              ${sel.caregivers.map((u) => `<span class="role-pill">Caregiver: ${esc(u.display_name)} <button type="button" class="adm-unlink-btn" data-uid="${u.id}" title="Remove">×</button></span>`).join("")}
              ${sel.family_members.map((u) => `<span class="role-pill">Family: ${esc(u.display_name)} <button type="button" class="adm-unlink-btn" data-uid="${u.id}" title="Remove">×</button></span>`).join("")}
              ${!sel.clinicians.length && !sel.caregivers.length && !sel.family_members.length ? `<span style="font-size:0.78rem;color:var(--text-muted);">No doctors, caregivers, or family linked yet.</span>` : ""}
            </div>
            <div class="ux-empty-teach" style="font-size:0.75rem;">
              <strong>Automatic Role Room Separation</strong>
              <span>Linked Oncologists &amp; Caregivers join the private <strong>Clinical Room</strong> + receive triage alerts. Family/Friends stay scoped to the non-medical <strong>Family Support Room</strong>.</span>
            </div>
            ${
              staffOptions
                ? `<form id="adm-link-form" style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;">
                     <select id="adm-link-user" class="input" style="flex:1 1 100%;min-width:0;">${staffOptions}</select>
                     <select id="adm-link-role" class="input" style="flex:1 1 140px;">
                       <option value="clinician">Oncologist</option>
                       <option value="caregiver">Caregiver</option>
                       <option value="family">Family</option>
                     </select>
                     <button type="submit" class="btn btn-primary" style="min-height:36px;">Link Member</button>
                   </form>`
                : `<div style="font-size:0.78rem;color:var(--text-muted);">Register Clinician, Caregiver, or Family accounts to assign them here.</div>`
            }
          </article>

          <article class="hud-card">
            <div class="hud-card-header">
              <h3 class="hud-card-title">Batch Upload Hospital Documents → AI Sync</h3>
            </div>
            <form id="adm-upload-form" style="display:flex;flex-direction:column;gap:8px;">
              <div style="display:flex;gap:6px;flex-wrap:wrap;">
                <label class="ux-field" style="flex:1;min-width:160px;">
                  <span class="ux-field-label">Document Title</span>
                  <input id="adm-rep-title" class="input" required placeholder="e.g. Thoracic CT Scan" />
                </label>
                <label class="ux-field" style="min-width:155px;">
                  <span class="ux-field-label">Category</span>
                  <select id="adm-rep-cat" class="input">
                    <option value="imaging">Imaging (CT/PET/MRI)</option>
                    <option value="pathology">Pathology / Biopsy</option>
                    <option value="cbc">CBC Blood Panel</option>
                    <option value="cmp">CMP Organ Panel</option>
                    <option value="discharge">Discharge Summary</option>
                    <option value="prescription">Prescription / Order</option>
                  </select>
                </label>
              </div>
              <label class="ux-field">
                <span class="ux-field-label">Report File(s) <span class="ux-opt-tag">Batch up to 5 PDFs, TXT, CSV, Image</span></span>
                <div id="adm-dropzone" class="craft-dropzone">
                  <input id="adm-rep-file" class="craft-dropzone-input" type="file" multiple accept=".pdf,.txt,.csv,.md,image/*" required />
                  <span id="adm-drop-label" class="craft-dropzone-label">Drop up to 5 PDFs, TXT, or lab images — or click to browse</span>
                </div>
              </label>
              <div id="adm-upload-preview" style="display:flex;flex-direction:column;gap:6px;"></div>
              <label class="ux-field">
                <span class="ux-field-label">Clinical Summary Notes <span class="ux-opt-tag">Optional</span></span>
                <textarea id="adm-rep-notes" class="input" rows="2" placeholder="Paste key impression or biomarker lines for instant AI extraction..."></textarea>
              </label>
              <label class="toggle-row" style="justify-content:flex-start;gap:10px;font-size:0.77rem;color:var(--text-secondary);cursor:pointer;">
                <input id="adm-rep-hold" class="craft-switch" type="checkbox" />
                <span>Hold sensitive Pathology/Scan until Oncologist walkthrough (UK NHS Rule)</span>
              </label>
              <button type="submit" id="adm-upload-btn" class="btn btn-primary">Upload &amp; Sync AI Localization</button>
            </form>
          </article>
        </div>

        <article class="hud-card">
          <div class="hud-card-header">
            <h3 class="hud-card-title">Synced Hospital Documents (${extra.reports.length})</h3>
            <span style="font-size:0.76rem;color:var(--text-muted);">AI plain-English summaries sync live to Patient Vault &amp; Doctor Clearance</span>
          </div>
          ${
            extra.reportsRestricted
              ? `<div style="font-size:0.83rem;color:var(--text-secondary);padding:8px 0;">🔒 Patient enabled <strong>Hospital Upload-Only Drop-Box Mode</strong>. You can upload new reports above, while reading existing translations stays private to the Patient &amp; Oncologist.</div>`
              : extra.reports.length
                ? `<div style="display:flex;flex-direction:column;gap:8px;">
                    ${extra.reports
                      .map((r) => {
                        const recStatus = r.record_status || "active";
                        const isActiveRep = recStatus === "active";
                        return `
                      <div class="med-row" style="flex-direction:column;align-items:flex-start;gap:4px;${!isActiveRep ? "opacity:0.84;background:#f8fafc;" : ""}">
                        <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;width:100%;flex-wrap:wrap;">
                          <strong>${esc(r.title)} <span class="role-pill">${esc(r.category.toUpperCase())}</span> ${
                            isActiveRep && r.cancer_localization && r.cancer_localization.target_organ
                              ? `<span class="adm-loc-pill">3D Target: ${esc((ns.bodymap3d?.SUBSITE_LABELS?.[r.cancer_localization.cancer_subsite] || r.cancer_localization.cancer_subsite || r.cancer_localization.target_organ))}</span>`
                              : ""
                          }</strong>
                          <div style="display:flex;gap:5px;flex-wrap:wrap;align-items:center;">
                            ${
                              recStatus === "dismissed"
                                ? `<span class="triage-badge" style="background:#f1f5f9;color:#475569;">DISMISSED (Original Kept)</span>`
                                : recStatus === "superseded"
                                ? `<span class="triage-badge" style="background:#f1f5f9;color:#475569;">SUPERSEDED (Original Kept)</span>`
                                : `${r.hold_for_clinician_review ? `<span class="triage-badge red">🔒 Held for MD Walkthrough</span>` : ""}
                            <span class="triage-badge ${r.reviewed_at ? "green" : "amber"}">${r.reviewed_at ? `Reviewed by ${esc(r.reviewed_by_name || "MD")}` : "Pending Doctor Review"}</span>`
                            }
                          </div>
                        </div>
                        ${r.needs_parsing_review ? `<div class="nadir-banner" style="background:#fffbeb;border-color:#fde68a;color:#92400e;"><strong>Needs human review:</strong> ${esc(r.parsing_review_note || "Verify original report units.")}</div>` : ""}
                        ${r.biomarkers?.length ? `<div style="display:flex;gap:5px;flex-wrap:wrap;">${r.biomarkers.map((b) => {
                          const needsRev = b.needs_review || b.flag === "needs_review";
                          const orig = b.raw_text && (needsRev || b.converted_from_unit) ? ` (orig: ${esc(b.raw_text)})` : "";
                          return `<span class="biomarker-pill ${needsRev ? "needs_review" : esc(b.flag)}">${esc(b.name)}: ${b.value} ${esc(b.unit)}${orig}${needsRev ? " · Needs human review" : ""}</span>`;
                        }).join("")}</div>` : ""}
                        ${
                          isActiveRep && ((r.auto_actions && r.auto_actions.length) || (r.suggested_medications && r.suggested_medications.length))
                            ? `<div style="display:flex;gap:5px;flex-wrap:wrap;align-items:center;">
                                 ${(r.auto_actions || []).map((act) => {
                                   const s = String(act || "");
                                   const isCrit = /critical|anc 0\.|pneumonitis|hold|neutropen|urgent/i.test(s);
                                   const isWarn = /flag|low |high |elevated|alert|check|review/i.test(s);
                                   const st = isCrit
                                     ? "background:#fef2f2;color:#b91c1c;border-color:#fecaca;"
                                     : isWarn
                                       ? "background:#fffbeb;color:#b45309;border-color:#fde68a;"
                                       : "background:#f0fdfa;color:#0f766e;border-color:#99f6e4;";
                                   return `<span class="role-pill" style="${st}">${isCrit || isWarn ? "⚠️" : "⚡"} ${esc(act)}</span>`;
                                 }).join("")}
                                 ${
                                   r.suggested_medications && r.suggested_medications.length
                                     ? `<button type="button" class="btn btn-secondary adm-sync-meds-btn" data-id="${r.id}" style="min-height:28px;padding:2px 9px;font-size:0.75rem;">💊 Sync ${r.suggested_medications.length} Med(s)</button>`
                                     : ""
                                 }
                               </div>`
                            : ""
                        }
                        ${r.ai_plain_summary ? `<div style="font-size:0.78rem;color:var(--text-secondary);">${esc(r.ai_plain_summary)}</div>` : ""}
                      </div>`;
                      })
                      .join("")}
                   </div>`
                : `<div class="ux-empty-teach"><strong>No hospital documents synced yet</strong><span>Upload a CT, MRI, Pathology, or CBC file above to extract biomarkers, generate a calm patient translation, and highlight the target 3D organ automatically.</span></div>`
          }
        </article>

        <article class="hud-card">
          <div class="hud-card-header"><h3 class="hud-card-title">Hospital PHI Intake &amp; Upload Audit Trail</h3></div>
          <div class="list-scroll" style="max-height:150px;">
            ${
              extra.auditLogs.length
                ? extra.auditLogs
                    .map(
                      (a) =>
                        `<div style="font-size:0.76rem;padding:4px 0;border-bottom:1px solid var(--border);">${esc(a.actor_name)} (<strong>${esc(a.actor_role)}</strong>) · ${esc(a.action)} · <span style="color:var(--text-muted);">${esc(ns.api.formatDateTime(a.created_at))}</span></div>`
                    )
                    .join("")
                : `<div class="muted-state">No audit records yet.</div>`
            }
          </div>
        </article>
      </div>`
      : `<div style="display:flex;flex-direction:column;gap:14px;min-width:0;">${subTabsHtml}<div class="hud-card"><div class="muted-state">Select a patient from the intake registry or click <strong>+ New Patient</strong> to onboard a new chart.</div></div></div>`;

    hudEl.innerHTML = `<div class="hud-container">${kpiHtml}<div class="admin-desk">${rosterHtml}<main class="clin-main">${detailHtml}</main></div></div>`;
    bindAdminListeners(hudEl, sel, extra, opts);
    ns.craft?.bindElasticScroll?.(hudEl.querySelector(".clin-roster-list"));
    requestAnimationFrame(() => {
      if (hudEl && prevScroll) hudEl.scrollTop = prevScroll;
    });
  }

  function bindAdminListeners(hudEl, sel, extra, opts = {}) {
    const debouncedRosterSearch = (ns.craft?.debounce || ((fn) => fn))((val) => {
      registryQuery = val;
      renderAdminDesk(hudEl, extra);
      const ref = document.getElementById("adm-roster-search");
      if (ref) {
        ref.focus();
        ref.setSelectionRange(ref.value.length, ref.value.length);
      }
    }, 180);
    document.getElementById("adm-roster-search")?.addEventListener("input", (e) => {
      debouncedRosterSearch(e.target.value);
    });
    hudEl.querySelectorAll(".adm-filter-btn").forEach((b) => {
      b.addEventListener("click", () => {
        registryFilter = b.dataset.af || "all";
        renderAdminDesk(hudEl, extra);
      });
    });
    hudEl.querySelectorAll(".adm-subtab-btn").forEach((b) => {
      b.addEventListener("click", () => {
        adminSubTab = b.dataset.atab || "intake";
        renderAdminDesk(hudEl, extra);
      });
    });
    document.getElementById("adm-call-next-btn")?.addEventListener("click", async () => {
      try {
        const res = await ns.api.post("/api/admin/queue/call-next", {});
        const lbl = res?.currently_serving_token ? `Now Serving #${res.currently_serving_token} (${res.currently_serving_room || "OPD"})` : "Queue advanced";
        ns.notify.toast(lbl, "success");
        loadWorkspace(sel?.care_circle_id);
      } catch (err) {
        ns.notify.toast(err.message || "Could not advance queue", "error");
      }
    });
    hudEl.querySelectorAll(".adm-q-btn").forEach((b) => {
      b.addEventListener("click", async () => {
        try {
          const reqSlot = b.dataset.req;
          await ns.api.patch(`/api/appointments/${b.dataset.id}/queue`, {
            queue_stage: b.dataset.stage,
            scheduled_at: reqSlot ? reqSlot : undefined,
            estimated_wait_min: b.dataset.stage === "completed" ? 0 : 15,
            chair_or_room: b.dataset.stage === "in_chair" ? "Suite / Bay 2" : "OPD Wing A",
          });
          ns.notify.toast(`Queue updated (${b.dataset.stage})`, "success");
          loadWorkspace(sel?.care_circle_id);
        } catch (err) {
          ns.notify.toast(err.message, "error");
        }
      });
    });
    hudEl.querySelectorAll(".adm-lab-stage-btn").forEach((b) => {
      b.addEventListener("click", async () => {
        try {
          await ns.api.patch(`/api/clinician/orders/${b.dataset.id}`, { tracking_stage: b.dataset.st });
          ns.notify.toast(`Lab stage -> ${b.dataset.st}`, "success");
          loadWorkspace(sel?.care_circle_id);
        } catch (err) {
          ns.notify.toast(err.message, "error");
        }
      });
    });
    document.getElementById("adm-book-lab-btn")?.addEventListener("click", () => {
      if (sel && ns.ops?.openLabBookingModal) ns.ops.openLabBookingModal(sel.care_circle_id, () => loadWorkspace(sel.care_circle_id));
    });
    if (sel && ns.ops?.bindOpsActions) {
      ns.ops.bindOpsActions(hudEl, sel.care_circle_id, () => loadWorkspace(sel.care_circle_id));
    }
    const admCalHost = document.getElementById("adm-patient-cal-host");
    if (sel && admCalHost && ns.calendar) {
      ns.calendar.mount(admCalHost, {
        circleId: sel.care_circle_id,
        mode: "admin",
        onChanged: () => loadWorkspace(sel.care_circle_id),
      });
    }
    hudEl.querySelectorAll(".clin-roster-item, .adm-recent-pick").forEach((btn) => {
      btn.addEventListener("click", () => loadWorkspace(btn.dataset.cid));
    });
    document.getElementById("adm-new-patient-btn")?.addEventListener("click", openCreatePatientModal);
    document.getElementById("adm-copy-claim-btn")?.addEventListener("click", () => {
      if (lastClaimInfo?.claim_code) ns.notify.copyText(lastClaimInfo.claim_code);
    });

    if (!sel) return;

    document.getElementById("adm-reissue-claim-btn")?.addEventListener("click", async () => {
      try {
        lastClaimInfo = await ns.api.post(`/api/admin/patients/${sel.care_circle_id}/reissue-claim`, {});
        ns.notify.toast("Generated fresh 1-time patient claim code", "success");
        loadWorkspace(sel.care_circle_id);
      } catch (err) {
        ns.notify.toast(err.message, "error");
      }
    });

    document.getElementById("adm-patch-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const reg = document.getElementById("adm-regimen").value.trim();
        const med = document.getElementById("adm-med-name").value.trim();
        await ns.api.patch(`/api/admin/patients/${sel.care_circle_id}`, {
          cancer_type: document.getElementById("adm-dx").value.trim() || null,
          biological_sex: document.getElementById("adm-sex")?.value || null,
          stage: document.getElementById("adm-stage").value.trim() || null,
          regimen_name: reg || null,
          starter_medication_name: med || null,
          starter_medication_dosage: document.getElementById("adm-med-dose").value.trim() || null,
        });
        ns.notify.toast("Patient intake chart updated & synced", "success");
        loadWorkspace(sel.care_circle_id);
      } catch (err) {
        ns.notify.toast(err.message, "error");
      }
    });

    const userSel = document.getElementById("adm-link-user");
    const roleSel = document.getElementById("adm-link-role");
    if (userSel && roleSel) {
      const syncRole = () => {
        const dr = userSel.options[userSel.selectedIndex]?.dataset.role;
        if (dr) roleSel.value = dr;
      };
      syncRole();
      userSel.addEventListener("change", syncRole);
    }

    document.getElementById("adm-link-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        await ns.api.post(`/api/admin/patients/${sel.care_circle_id}/members`, {
          user_id: userSel.value,
          circle_role: roleSel.value,
        });
        ns.notify.toast("Care member linked & rooms synced", "success");
        loadWorkspace(sel.care_circle_id);
      } catch (err) {
        ns.notify.toast(err.message, "error");
      }
    });

    hudEl.querySelectorAll(".adm-unlink-btn").forEach((b) => {
      b.addEventListener("click", async () => {
        try {
          await ns.api.del(`/api/admin/patients/${sel.care_circle_id}/members/${b.dataset.uid}`);
          ns.notify.toast("Member removed from circle", "info");
          loadWorkspace(sel.care_circle_id);
        } catch (err) {
          ns.notify.toast(err.message, "error");
        }
      });
    });

    const deriveTitleAndCat = (fileName) => {
      const clean = String(fileName || "Clinical Report")
        .replace(/\.[^.]+$/, "")
        .replace(/[_\s]+/g, " ")
        .trim()
        .slice(0, 160);
      const low = clean.toLowerCase();
      let cat = "other";
      if (/path|biops|histo|luad|ebus|cytol/.test(low)) cat = "pathology";
      else if (/ct|mri|pet|xray|x-ray|scan|ultrasound|usg|imaging|hrct/.test(low)) cat = "imaging";
      else if (/cmp|lft|rft|renal|liver|metabolic|biochem/.test(low)) cat = "cmp";
      else if (/disch|summary|daycare/.test(low)) cat = "discharge";
      else if (/rx|presc|medic/.test(low)) cat = "prescription";
      else if (/cbc|hemat|blood|anc|wbc/.test(low)) cat = "cbc";
      return { title: clean || "Clinical Report", category: cat };
    };

    const titleInput = document.getElementById("adm-rep-title");
    const catSelect = document.getElementById("adm-rep-cat");
    const previewBox = document.getElementById("adm-upload-preview");
    titleInput?.addEventListener("input", () => {
      if (titleInput.value.trim()) titleInput.dataset.userEdited = "1";
      else delete titleInput.dataset.userEdited;
    });

    const handleFilesSelected = async (files) => {
      const list = Array.from(files || []).slice(0, 8);
      if (!list.length) {
        if (previewBox) previewBox.innerHTML = "";
        return;
      }
      const firstInfo = deriveTitleAndCat(list[0].name);
      if (titleInput && (!titleInput.value.trim() || titleInput.dataset.autoFilled === "1" || titleInput.dataset.userEdited !== "1")) {
        titleInput.value = firstInfo.title;
        titleInput.dataset.autoFilled = "1";
      }
      if (catSelect && firstInfo.category && firstInfo.category !== "other") {
        catSelect.value = firstInfo.category;
      }
      if (previewBox) {
        previewBox.innerHTML = `
          <div style="border:1px solid var(--border);border-radius:10px;padding:8px 10px;background:#f8fafc;display:flex;flex-direction:column;gap:6px;">
            <div style="display:flex;justify-content:space-between;align-items:center;font-size:0.76rem;font-weight:700;color:var(--text-secondary);">
              <span>${list.length > 1 ? `Batch Queue (${list.length} files)` : "Instant Document Pre-Check"}</span>
              <span id="adm-prev-status" style="color:var(--text-muted);font-weight:500;">Scanning file…</span>
            </div>
            <div id="adm-prev-pills" style="display:flex;flex-wrap:wrap;gap:5px;"></div>
            ${
              list.length > 1
                ? `<div style="display:flex;flex-direction:column;gap:4px;">${list
                    .map((f, idx) => {
                      const info = deriveTitleAndCat(f.name);
                      return `<div id="adm-q-row-${idx}" style="display:flex;justify-content:space-between;gap:8px;font-size:0.74rem;padding:3px 6px;background:#fff;border-radius:6px;border:1px solid var(--border);"><span>${esc(info.title)} <span class="role-pill">${esc(info.category.toUpperCase())}</span></span><span id="adm-q-state-${idx}" style="color:var(--text-muted);">Queued</span></div>`;
                    })
                    .join("")}</div>`
                : ""
            }
          </div>`;
      }
      try {
        const pfd = new FormData();
        pfd.append("file", list[0]);
        const notesVal = document.getElementById("adm-rep-notes")?.value.trim();
        if (notesVal) pfd.append("notes", notesVal);
        const prev = await ns.api.upload("/api/admin/reports/preview-extract", pfd);
        const stEl = document.getElementById("adm-prev-status");
        const pillsEl = document.getElementById("adm-prev-pills");
        if (stEl) stEl.textContent = prev.extracted_chars ? `${prev.extracted_chars} chars extracted` : "Ready to upload";
        if (pillsEl) {
          const pills = [];
          if (prev.cancer_type) pills.push(`<span class="triage-badge green">Dx: ${esc(prev.cancer_type)}</span>`);
          if (prev.stage) pills.push(`<span class="triage-badge green">Stage: ${esc(prev.stage)}</span>`);
          if (prev.regimen_name) pills.push(`<span class="role-pill">Regimen: ${esc(prev.regimen_name)}</span>`);
          if (prev.cancer_localization?.cancer_subsite || prev.cancer_localization?.target_organ) {
            const lbl = ns.bodymap3d?.SUBSITE_LABELS?.[prev.cancer_localization.cancer_subsite] || prev.cancer_localization.cancer_subsite || prev.cancer_localization.target_organ;
            pills.push(`<span class="adm-loc-pill">3D Target: ${esc(lbl)}</span>`);
          }
          if (prev.biomarkers?.length) pills.push(`<span class="role-pill">${prev.biomarkers.length} Lab Marker(s)</span>`);
          if (prev.suggested_medications?.length) pills.push(`<span class="role-pill">${prev.suggested_medications.length} Med Schedule(s)</span>`);
          const missingChart = [!sel.cancer_type && prev.cancer_type, !sel.stage && prev.stage].filter(Boolean);
          if (missingChart.length) {
            pills.push(`<span class="triage-badge amber">Will Auto-Fill Blank Chart</span>`);
          }
          pillsEl.innerHTML = pills.join("") || `<span style="font-size:0.74rem;color:var(--text-muted);">File ready — upload to extract AI summary.</span>`;
        }
      } catch (_) {
        const stEl = document.getElementById("adm-prev-status");
        if (stEl) stEl.textContent = "Ready to upload";
      }
    };

    ns.craft?.bindFileDropzone?.(
      document.getElementById("adm-dropzone"),
      document.getElementById("adm-rep-file"),
      document.getElementById("adm-drop-label"),
      { onFilesSelected: handleFilesSelected }
    );
    ns.craft?.playFlip?.("adm-roster", hudEl.querySelector(".clin-roster-list"));
    const isBg = Boolean(opts && opts.background);
    if (!isBg && (ns.craft?.consumeStagger?.("hud") || hudEl.dataset.admStaggerInit !== "1")) {
      hudEl.dataset.admStaggerInit = "1";
      ns.craft?.staggerEntrance?.(hudEl, {
        force: true,
        selector: ".admin-kpi-grid > .hud-card, .clin-roster-list > .clin-roster-item, .admin-two-col > .hud-card, .hud-bento-grid > .hud-card, .ops-tl-list > .ops-tl-item",
      });
    }
    ns.craft?.animateCounters?.(hudEl);
    ns.craft?.bindMagneticButtons?.(hudEl);
    ns.craft?.initCharLimits?.(hudEl);

    hudEl.querySelectorAll(".adm-sync-meds-btn").forEach((b) => {
      b.addEventListener("click", async () => {
        try {
          const res = await ns.api.post(`/api/reports/${b.dataset.id}/sync-medications`, {});
          ns.notify.toast(
            res.created_count
              ? `Synced ${res.created_count} medication schedule(s): ${(res.created_names || []).join(", ")}`
              : "All extracted medications already active on patient schedule",
            "success"
          );
          loadWorkspace(sel.care_circle_id);
        } catch (err) {
          ns.notify.toast(err.message, "error");
        }
      });
    });

    const uploadForm = document.getElementById("adm-upload-form");
    uploadForm?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const fileInput = document.getElementById("adm-rep-file");
      const files = Array.from(fileInput?.files || []).slice(0, 8);
      if (!files.length) {
        ns.notify.toast("Select 1 or more PDF, text, or scan image files", "info");
        return;
      }
      const btn = document.getElementById("adm-upload-btn");
      const runUpload = async () => {
        const notesVal = document.getElementById("adm-rep-notes").value.trim();
        const holdChecked = Boolean(document.getElementById("adm-rep-hold")?.checked);
        const manualTitle = document.getElementById("adm-rep-title").value.trim();
        const manualCat = document.getElementById("adm-rep-cat").value;
        let lastRes = null;
        for (let i = 0; i < files.length; i += 1) {
          const file = files[i];
          const stateEl = document.getElementById(`adm-q-state-${i}`);
          if (stateEl) stateEl.textContent = "Syncing…";
          const derived = deriveTitleAndCat(file.name);
          const fd = new FormData();
          fd.append("file", file);
          fd.append("title", files.length === 1 ? manualTitle || derived.title : derived.title);
          fd.append("category", files.length === 1 ? manualCat : (derived.category !== "other" ? derived.category : manualCat));
          if (notesVal) fd.append("notes", notesVal);
          if (holdChecked) fd.append("hold_for_clinician_review", "true");
          lastRes = await ns.api.upload(`/api/admin/patients/${sel.care_circle_id}/reports`, fd);
          if (stateEl) stateEl.textContent = "✓ Synced";
        }
        const actionsNote = (lastRes?.auto_actions || []).slice(0, 2).join(" · ");
        ns.notify.toast(
          `${files.length} document(s) synced${actionsNote ? ` — ${actionsNote}` : " — Patient + Oncologist updated"}`,
          "success",
          5000
        );
        loadWorkspace(sel.care_circle_id);
      };
      try {
        if (ns.craft?.withButtonProgress && btn) {
          await ns.craft.withButtonProgress(btn, runUpload, { loadingLabel: files.length > 1 ? `Syncing ${files.length}…` : "Syncing AI…", doneLabel: "Synced" });
        } else {
          await runUpload();
        }
      } catch (err) {
        ns.notify.toast(err.message, "error");
      }
    });
  }

  function openCreatePatientModal() {
    const backdrop = document.getElementById("modal-backdrop");
    const card = document.getElementById("modal-card");
    const dir = overview?.directory || { clinicians: [], caregivers: [], family_members: [] };
    let step = 1;
    const d = intakeDraft;
    card.innerHTML = `
      <div class="modal-header"><h3>New Hospital Patient Intake</h3><button type="button" class="icon-btn" id="adm-c-close">✕</button></div>
      <div class="ux-wizard-steps" aria-live="polite">
        <span id="adm-c-step-lbl">Step 1 of 3 · Identity &amp; Sex</span>
        <div class="ux-wizard-bars" aria-hidden="true">
          <span class="ux-wizard-bar active" data-wbar="1"></span>
          <span class="ux-wizard-bar" data-wbar="2"></span>
          <span class="ux-wizard-bar" data-wbar="3"></span>
        </div>
      </div>
      <form id="adm-create-form" style="display:flex;flex-direction:column;gap:8px;margin-top:8px;" novalidate>
        <div class="adm-step-panel" data-step="1">
          <div class="reg-grid-2">
            <label class="ux-field">
              <span class="ux-field-label">Patient Username</span>
              <input id="adm-c-user" class="input" required minlength="3" maxlength="32" pattern="[A-Za-z0-9._\\-]+" value="${esc(d.username || "")}" placeholder="e.g. anita_p" />
              <span class="ux-format-hint">3–32 chars: letters, numbers, ., _, -</span>
            </label>
            <label class="ux-field">
              <span class="ux-field-label">Full Name</span>
              <input id="adm-c-name" class="input" required maxlength="64" value="${esc(d.display_name || "")}" placeholder="e.g. Anita Rao" />
            </label>
          </div>
          <label class="ux-field" style="margin-top:6px;"><span class="ux-field-label">Biological Sex <span class="ux-opt-tag">Sets 3D Body</span></span>
            <select id="adm-c-sex" class="input">
              <option value="female" ${d.biological_sex === "female" ? "selected" : ""}>Female</option>
              <option value="male" ${d.biological_sex === "male" ? "selected" : ""}>Male</option>
            </select>
          </label>
        </div>

        <div class="adm-step-panel hidden" data-step="2">
          <div class="reg-grid-2">
            <label class="ux-field"><span class="ux-field-label">Diagnosis <span class="ux-opt-tag">Optional</span></span><input id="adm-c-dx" class="input" value="${esc(d.cancer_type || "")}" placeholder="e.g. Breast Cancer" /></label>
            <label class="ux-field"><span class="ux-field-label">Stage <span class="ux-opt-tag">Optional</span></span><input id="adm-c-stage" class="input" value="${esc(d.stage || "")}" placeholder="e.g. Stage II" /></label>
          </div>
          <div class="reg-grid-2" style="margin-top:6px;">
            <label class="ux-field"><span class="ux-field-label">Chemo Regimen <span class="ux-opt-tag">Optional</span></span><input id="adm-c-reg" class="input" value="${esc(d.regimen_name || "")}" placeholder="e.g. AC-T" /></label>
            <label class="ux-field"><span class="ux-field-label">Allergies <span class="ux-opt-tag">Comma-separated</span></span><input id="adm-c-allergies" class="input" value="${esc(d.allergies || "")}" placeholder="e.g. Penicillin, Sulfa" /></label>
          </div>
        </div>

        <div class="adm-step-panel hidden" data-step="3">
          <div class="reg-grid-2">
            <label class="ux-field"><span class="ux-field-label">Emergency Contact <span class="ux-opt-tag">Optional</span></span><input id="adm-c-ec-name" class="input" value="${esc(d.ec_name || "")}" placeholder="e.g. Mark (Spouse)" /></label>
            <label class="ux-field"><span class="ux-field-label">Emergency Phone <span class="ux-opt-tag">Optional</span></span><input id="adm-c-ec-phone" class="input" type="tel" inputmode="tel" autocomplete="tel" value="${esc(d.ec_phone || "")}" placeholder="e.g. +91-98450-12345" /></label>
          </div>
          <div class="reg-grid-2" style="margin-top:6px;">
            <label class="ux-field"><span class="ux-field-label">Assign Oncologist <span class="ux-opt-tag">Optional</span></span>
              <select id="adm-c-doc" class="input">
                <option value="">Select Oncologist...</option>
                ${dir.clinicians.map((u) => `<option value="${u.id}" ${d.doc === u.id ? "selected" : ""}>${esc(u.display_name)}</option>`).join("")}
              </select>
            </label>
            <label class="ux-field"><span class="ux-field-label">Assign Caregiver <span class="ux-opt-tag">Optional</span></span>
              <select id="adm-c-cg" class="input">
                <option value="">Select Caregiver...</option>
                ${dir.caregivers.map((u) => `<option value="${u.id}" ${d.cg === u.id ? "selected" : ""}>${esc(u.display_name)}</option>`).join("")}
              </select>
            </label>
          </div>
        </div>

        <div id="adm-c-err" class="ux-inline-err hidden"></div>
        <div class="sticky-action-bar fixed-footer">
          <div style="display:flex;gap:6px;">
            <button type="button" class="btn btn-secondary" id="adm-c-cancel">Cancel</button>
            <button type="button" class="btn btn-secondary hidden" id="adm-c-back">&larr; Back</button>
          </div>
          <div style="display:flex;gap:6px;">
            <button type="button" class="btn btn-primary" id="adm-c-next">Next &rarr;</button>
            <button type="submit" class="btn btn-primary hidden" id="adm-c-submit">Create Profile &amp; Claim PIN</button>
          </div>
        </div>
      </form>
    `;
    backdrop.classList.remove("hidden");

    const stepTitles = {
      1: "Step 1 of 3 · Identity & Sex",
      2: "Step 2 of 3 · Diagnosis & Safety",
      3: "Step 3 of 3 · Care Team & Claim PIN",
    };
    const saveDraft = () => {
      intakeDraft = {
        username: document.getElementById("adm-c-user")?.value || "",
        display_name: document.getElementById("adm-c-name")?.value || "",
        biological_sex: document.getElementById("adm-c-sex")?.value || "female",
        cancer_type: document.getElementById("adm-c-dx")?.value || "",
        stage: document.getElementById("adm-c-stage")?.value || "",
        regimen_name: document.getElementById("adm-c-reg")?.value || "",
        allergies: document.getElementById("adm-c-allergies")?.value || "",
        ec_name: document.getElementById("adm-c-ec-name")?.value || "",
        ec_phone: document.getElementById("adm-c-ec-phone")?.value || "",
        doc: document.getElementById("adm-c-doc")?.value || "",
        cg: document.getElementById("adm-c-cg")?.value || "",
      };
    };
    card.querySelectorAll("input, select").forEach((el) => {
      el.addEventListener("input", saveDraft);
      el.addEventListener("change", saveDraft);
    });

    const errBox = document.getElementById("adm-c-err");
    const syncStep = () => {
      document.getElementById("adm-c-step-lbl").textContent = stepTitles[step];
      card.querySelectorAll("[data-wbar]").forEach((b) => b.classList.toggle("active", Number(b.dataset.wbar) <= step));
      card.querySelectorAll(".adm-step-panel").forEach((p) => p.classList.toggle("hidden", Number(p.dataset.step) !== step));
      document.getElementById("adm-c-back").classList.toggle("hidden", step === 1);
      document.getElementById("adm-c-next").classList.toggle("hidden", step === 3);
      document.getElementById("adm-c-submit").classList.toggle("hidden", step !== 3);
      errBox.classList.add("hidden");
    };
    syncStep();

    document.getElementById("adm-c-close").onclick = () => { saveDraft(); backdrop.classList.add("hidden"); };
    document.getElementById("adm-c-cancel").onclick = () => { saveDraft(); backdrop.classList.add("hidden"); };
    document.getElementById("adm-c-back").onclick = () => {
      saveDraft();
      step = Math.max(1, step - 1);
      syncStep();
    };
    document.getElementById("adm-c-next").onclick = () => {
      saveDraft();
      if (step === 1) {
        const rawUser = (document.getElementById("adm-c-user").value || "").trim();
        const fullName = (document.getElementById("adm-c-name").value || "").trim();
        if (!/^[A-Za-z0-9._-]{3,32}$/.test(rawUser)) {
          errBox.textContent = "Username needs 3–32 characters using only letters, numbers, dots (.), underscores (_), or hyphens (-).";
          errBox.classList.remove("hidden");
          document.getElementById("adm-c-user").focus();
          return;
        }
        if (!fullName) {
          errBox.textContent = "Enter the patient's Full Name before moving to Step 2.";
          errBox.classList.remove("hidden");
          document.getElementById("adm-c-name").focus();
          return;
        }
      }
      step = Math.min(3, step + 1);
      syncStep();
    };

    document.getElementById("adm-create-form").onsubmit = async (e) => {
      e.preventDefault();
      const rawUser = document.getElementById("adm-c-user").value.trim();
      const fullName = document.getElementById("adm-c-name").value.trim();
      const ecPhone = document.getElementById("adm-c-ec-phone").value.trim();
      if (!/^[A-Za-z0-9._-]{3,32}$/.test(rawUser)) {
        step = 1;
        syncStep();
        errBox.textContent = "Username needs 3–32 characters using only letters, numbers, dots (.), underscores (_), or hyphens (-).";
        errBox.classList.remove("hidden");
        return;
      }
      if (!fullName) {
        step = 1;
        syncStep();
        errBox.textContent = "Patient Full Name cannot be empty.";
        errBox.classList.remove("hidden");
        return;
      }
      if (ecPhone && ecPhone.replace(/\D/g, "").length < 7) {
        errBox.textContent = "Emergency Phone needs at least 7 digits (for example: +91-98450-12345).";
        errBox.classList.remove("hidden");
        document.getElementById("adm-c-ec-phone").focus();
        return;
      }
      errBox.classList.add("hidden");
      try {
        const allergies = (document.getElementById("adm-c-allergies").value || "").split(",").map((s) => s.trim()).filter(Boolean);
        lastClaimInfo = await ns.api.post("/api/admin/patients", {
          username: rawUser,
          display_name: fullName,
          biological_sex: document.getElementById("adm-c-sex")?.value || null,
          cancer_type: document.getElementById("adm-c-dx").value.trim() || null,
          stage: document.getElementById("adm-c-stage").value.trim() || null,
          regimen_name: document.getElementById("adm-c-reg").value.trim() || null,
          allergies,
          emergency_contact_name: document.getElementById("adm-c-ec-name").value.trim() || null,
          emergency_contact_phone: ecPhone || null,
          clinician_id: document.getElementById("adm-c-doc").value || null,
          caregiver_id: document.getElementById("adm-c-cg").value || null,
        });
        intakeDraft = {};
        backdrop.classList.add("hidden");
        ns.notify.toast(`Created chart for ${lastClaimInfo.display_name} (Claim PIN: ${lastClaimInfo.claim_code})`, "success", 5000);
        loadWorkspace(lastClaimInfo.care_circle_id);
      } catch (err) {
        errBox.textContent = ns.notify?.formatFixableError ? ns.notify.formatFixableError(err) : err.message;
        errBox.classList.remove("hidden");
      }
    };
  }

  ns.admin = {
    loadWorkspace,
  };
})(window.LanApp);
