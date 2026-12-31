/* Shared Hospital Operations UI Module (e-Rx, OPD Queue Tokens, Lab Sample Tracking, Billing/Pre-Auth, Discharge, Timeline) */
window.LanApp = window.LanApp || {};

(function (ns) {
  const esc = (s) => (ns.api && ns.api.escapeHtml ? ns.api.escapeHtml(s == null ? "" : String(s)) : String(s ?? ""));
  const t = (k) => (ns.i18n ? ns.i18n.t(k) : k);

  async function openAuthenticatedHtmlPrint(url, titleFallback) {
    try {
      const token = ns.api.getToken();
      const res = await fetch(url, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
        credentials: "same-origin",
      });
      if (!res.ok) throw new Error(`Failed (${res.status})`);
      const htmlStr = await res.text();
      const blob = new Blob([htmlStr], { type: "text/html" });
      const blobUrl = URL.createObjectURL(blob);
      const win = window.open(blobUrl, "_blank");
      if (!win) {
        const a = document.createElement("a");
        a.href = blobUrl;
        a.download = `${titleFallback || "document"}.html`;
        a.click();
      }
      setTimeout(() => URL.revokeObjectURL(blobUrl), 60000);
    } catch (err) {
      ns.notify?.toast?.(err.message || "Could not open printable view", "error");
    }
  }

  const QUEUE_STAGE_LABELS = {
    none: "Scheduled",
    checked_in: "Checked In",
    vitals_done: "Vitals Done",
    with_doctor: "With Oncologist",
    in_chair: "In Infusion Chair",
    completed: "Completed",
  };

  const LAB_STAGE_STEPS = [
    ["ordered", "Ordered"],
    ["scheduled", "Booked"],
    ["sample_collected", "Sample Collected"],
    ["processing", "Processing"],
    ["report_ready", "Report Ready"],
  ];

  function renderPatientQueueAndApptsHtml(appointments, labOrders, liveBoard = null) {
    const activeTokenAppt = (appointments || []).find(
      (a) => a.queue_token && a.queue_stage && a.queue_stage !== "none" && a.queue_stage !== "completed"
    );
    const servingToken = liveBoard?.currently_serving_token || null;
    const waitingTokens = liveBoard?.waiting_tokens || [];
    const myIdx = activeTokenAppt && waitingTokens.length ? waitingTokens.indexOf(activeTokenAppt.queue_token) : -1;
    const aheadCount = myIdx >= 0 ? myIdx : null;
    const liveQueueBanner = activeTokenAppt || servingToken
      ? `
      <div class="ops-queue-live-banner">
        <div>
          <div style="font-size:0.72rem;font-weight:700;text-transform:uppercase;letter-spacing:0.04em;color:#0f766e;">${esc(t("live_queue"))}</div>
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-top:3px;">
            ${
              activeTokenAppt
                ? `<span class="ops-token-badge">Your Token #${esc(activeTokenAppt.queue_token)}</span>
                   <strong>${esc(QUEUE_STAGE_LABELS[activeTokenAppt.queue_stage] || activeTokenAppt.queue_stage)}</strong>
                   ${activeTokenAppt.chair_or_room ? `<span class="role-pill">${esc(activeTokenAppt.chair_or_room)}</span>` : ""}
                   ${aheadCount !== null ? `<span class="role-pill">${aheadCount === 0 ? "Next up!" : `${aheadCount} ahead`}</span>` : ""}
                   ${activeTokenAppt.estimated_wait_min != null ? `<span class="triage-badge ${activeTokenAppt.estimated_wait_min === 0 ? "green" : "amber"}">${activeTokenAppt.estimated_wait_min === 0 ? "Proceed Now" : `~${activeTokenAppt.estimated_wait_min} mins wait`}</span>` : ""}`
                : `<span class="role-pill">Wait safely outside until called</span>`
            }
            ${
              servingToken
                ? `<span class="role-pill" style="background:#0f766e;color:#ffffff;border-color:#0f766e;">Currently Serving #${esc(servingToken)}${liveBoard?.currently_serving_room ? ` (${esc(liveBoard.currently_serving_room)})` : ""}</span>`
                : ""
            }
          </div>
        </div>
      </div>`
      : "";

    const apptsHtml = (appointments || []).length
      ? appointments
          .map((a) => {
            const whenStr = new Date(a.scheduled_at).toLocaleString([], {
              month: "short",
              day: "numeric",
              hour: "2-digit",
              minute: "2-digit",
            });
            const typeLabel = (a.appointment_type || "oncologist_visit").replace(/_/g, " ");
            return `
          <div class="med-row">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
              <div>
                <strong>${esc(a.title)}</strong>
                <span class="role-pill" style="margin-left:6px;text-transform:capitalize;">${esc(typeLabel)}</span>
                ${a.queue_token ? `<span class="ops-token-badge sm">#${esc(a.queue_token)}</span>` : ""}
              </div>
              <span class="triage-badge ${a.status === "completed" ? "green" : a.status === "cancelled" ? "red" : "amber"}">${esc(a.status)}</span>
            </div>
            <div style="font-size:0.78rem;color:var(--text-secondary);">
              ${esc(whenStr)}${a.location ? ` · ${esc(a.location)}` : ""}${a.doctor_name ? ` · ${esc(a.doctor_name)}` : ""}
            </div>
            ${a.requested_slot_at ? `<div style="font-size:0.74rem;color:#b45309;">Requested reschedule: ${esc(ns.api.formatDateTime(a.requested_slot_at))}${a.reschedule_reason ? ` (${esc(a.reschedule_reason)})` : ""}</div>` : ""}
            <div style="display:flex;gap:6px;margin-top:2px;flex-wrap:wrap;">
              ${a.status === "scheduled" ? `<button type="button" class="btn btn-primary appt-done-btn" data-id="${esc(a.id)}" style="min-height:28px;padding:3px 9px;font-size:0.74rem;">Mark Done</button>` : ""}
              ${a.status !== "completed" && a.status !== "cancelled" ? `<button type="button" class="btn btn-secondary appt-resched-btn" data-id="${esc(a.id)}" style="min-height:28px;padding:3px 9px;font-size:0.74rem;">${esc(t("req_reschedule"))}</button>` : ""}
              <button type="button" class="btn btn-secondary appt-del-btn" data-id="${esc(a.id)}" style="min-height:28px;padding:3px 9px;font-size:0.74rem;color:var(--danger);">Cancel Visit</button>
            </div>
          </div>`;
          })
          .join("")
      : `<div class="ux-empty-teach"><strong>No upcoming appointments</strong><span>Request a clinic slot or infusion date to track live OPD/Chair Queue tokens.</span></div>`;

    const labHtml = (labOrders || []).length
      ? `
      <div style="display:flex;flex-direction:column;gap:6px;">
        <div style="font-size:0.78rem;font-weight:700;color:var(--text-secondary);">Lab Sample Collection Pipeline</div>
        ${labOrders
          .slice(0, 4)
          .map((lo) => {
            const curIdx = LAB_STAGE_STEPS.findIndex(([k]) => k === (lo.tracking_stage || "ordered"));
            return `
          <div class="med-row">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;">
              <strong style="font-size:0.82rem;">${esc(lo.title)}</strong>
              <span class="role-pill">${lo.sample_mode === "home_collection" ? "Home Phlebotomy" : "Hospital Lab"}</span>
            </div>
            <div class="lab-stage-track">
              ${LAB_STAGE_STEPS.map(
                ([, label], i) => `<span class="lab-stage-pill ${i < curIdx ? "done" : i === curIdx ? "current" : ""}">${esc(label)}</span>`
              ).join("")}
            </div>
          </div>`;
          })
          .join("")}
      </div>`
      : `<div style="display:flex;flex-direction:column;gap:6px;"><div style="font-size:0.78rem;font-weight:700;color:var(--text-secondary);">Lab Sample Collection Pipeline</div><div class="ux-empty-teach"><strong>No active home/lab bookings</strong><span>Use <strong>+ Book Home/Lab Test</strong> to track collection &rarr; processing &rarr; ready stages.</span></div></div>`;

    return `${liveQueueBanner}<div class="clin-photo-surv-split"><div style="display:flex;flex-direction:column;gap:7px;">${apptsHtml}</div>${labHtml}</div>`;
  }

  function renderRxListHtml(prescriptions, role, tFn = t) {
    if (!(prescriptions || []).length) {
      return `<div class="ux-empty-teach"><strong>No Hospital e-Prescriptions issued yet</strong><span>When your oncologist writes a structured e-Rx, you can download/print it and request pharmacy refills here.</span></div>`;
    }
    return prescriptions
      .map((rx) => {
        const refillBadge =
          rx.refill_status && rx.refill_status !== "none"
            ? `<span class="triage-badge ${rx.refill_status === "dispensed" || rx.refill_status === "approved" ? "green" : rx.refill_status === "declined" ? "red" : "amber"}">Refill: ${esc(rx.refill_status)}</span>`
            : "";
        return `
        <div class="med-row" style="gap:8px;">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;width:100%;flex-wrap:wrap;">
            <div>
              <strong>${esc(rx.rx_number)}</strong> · ${esc(/^dr\.?\s/i.test(rx.doctor_name || "") ? rx.doctor_name : `Dr. ${rx.doctor_name || "Oncologist"}`)}
              ${rx.doctor_reg_no ? `<span class="role-pill">${esc(rx.doctor_reg_no)}</span>` : ""}
            </div>
            <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
              ${refillBadge}
              <span style="font-size:0.74rem;color:var(--text-muted);">${esc(ns.api.formatDateTime(rx.issued_at))}</span>
            </div>
          </div>
          ${rx.allergy_warnings?.length ? `<div class="nadir-banner" style="background:#fef2f2;border-color:#fca5a5;color:#991b1b;"><strong>Allergy Warning:</strong> ${rx.allergy_warnings.map((w) => esc(w)).join("; ")}</div>` : ""}
          <div class="ops-table-wrap">
            <table class="agent-table" style="display:table;width:100%;margin:0;">
              <thead><tr><th>Drug</th><th class="num-col">Strength</th><th>Freq</th><th>Timing</th><th class="num-col">Days</th></tr></thead>
              <tbody>
                ${(rx.items || [])
                  .map(
                    (it) => `<tr><td><strong>${esc(it.drug_name)}</strong></td><td class="num-col">${esc(it.strength || "-")}</td><td><code>${esc(it.frequency_code)}</code></td><td>${esc(it.timing)}</td><td class="num-col">${it.duration_days}d</td></tr>`
                  )
                  .join("")}
              </tbody>
            </table>
          </div>
          ${rx.notes ? `<div style="font-size:0.76rem;color:var(--text-secondary);"><strong>Notes:</strong> ${esc(rx.notes)}</div>` : ""}
          <div style="display:flex;gap:6px;flex-wrap:wrap;">
            <button type="button" class="btn btn-secondary ops-print-rx-btn" data-id="${esc(rx.id)}" data-num="${esc(rx.rx_number)}" style="min-height:30px;padding:4px 10px;font-size:0.76rem;">${esc(tFn("download_rx"))}</button>
            ${(role === "patient" || role === "caregiver") && rx.refill_status !== "requested" ? `<button type="button" class="btn btn-primary ops-req-refill-btn" data-id="${esc(rx.id)}" style="min-height:30px;padding:4px 10px;font-size:0.76rem;">${esc(tFn("req_refill"))}</button>` : ""}
            ${(role === "clinician" || role === "hospital_admin") && rx.refill_status === "requested" ? `
              <button type="button" class="btn btn-primary ops-decide-refill-btn" data-id="${esc(rx.id)}" data-st="approved" style="min-height:30px;padding:4px 10px;font-size:0.76rem;">Approve Refill</button>
              <button type="button" class="btn btn-secondary ops-decide-refill-btn" data-id="${esc(rx.id)}" data-st="dispensed" style="min-height:30px;padding:4px 10px;font-size:0.76rem;">Mark Dispensed</button>
            ` : ""}
          </div>
        </div>`;
      })
      .join("");
  }

  function renderDigitalTwinCardHtml(twin, circleId, role) {
    if (!twin) return "";
    const score = Number(twin.chemo_readiness_score ?? 100);
    const bandColor = twin.readiness_band === "hold_review" ? "#dc2626" : twin.readiness_band === "caution" ? "#d97706" : "#059669";
    const bandLabel =
      twin.readiness_band === "hold_review"
        ? t("readiness_hold")
        : twin.readiness_band === "caution"
          ? t("readiness_caution")
          : t("readiness_optimal");
    const r = 24;
    const c = 2 * Math.PI * r;
    const dash = Math.max(0, c - (score / 100) * c);
    const speakTxt = `Care readiness score ${score} out of 100. ${twin.summary_banner}. Hydration ${twin.hydration_pct} percent. Medication adherence ${twin.adherence_pct} percent.`;
    return `
      <div class="twin-card">
        <div class="twin-main-row">
          <div style="display:flex;align-items:center;gap:12px;">
            <svg width="62" height="62" viewBox="0 0 60 60" class="twin-ring" aria-label="Care readiness ${score} out of 100">
              <circle cx="30" cy="30" r="${r}" fill="none" stroke="rgba(15,23,42,0.08)" stroke-width="6" />
              <circle cx="30" cy="30" r="${r}" fill="none" stroke="${bandColor}" stroke-width="6" stroke-linecap="round"
                stroke-dasharray="${c.toFixed(1)}" stroke-dashoffset="${dash.toFixed(1)}" transform="rotate(-90 30 30)" />
              <text x="30" y="34" text-anchor="middle" font-size="14" font-weight="800" fill="${bandColor}" data-count-to="${score}" data-count-key="twin-${esc(circleId)}">${score}</text>
            </svg>
            <div>
              <div style="display:flex;align-items:center;gap:7px;flex-wrap:wrap;">
                <strong style="font-size:0.95rem;">${esc(t("twin_title"))}</strong>
                <span class="triage-badge ${twin.readiness_band === "hold_review" ? "red" : twin.readiness_band === "caution" ? "amber" : "green"}">${esc(bandLabel)}</span>
              </div>
              <div style="font-size:0.79rem;color:var(--text-secondary);margin-top:2px;">${esc(twin.summary_banner)}</div>
              <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:5px;">
                <span class="role-pill">Hydration: ${twin.hydration_pct}%</span>
                <span class="role-pill">Meds: ${twin.adherence_pct}%</span>
                ${twin.latest_anc != null ? `<span class="role-pill">ANC: ${esc(twin.latest_anc)}</span>` : ""}
                <span class="role-pill">Pain: ${esc(twin.pain_trend)}</span>
                ${twin.latest_distress_score != null ? `<span class="role-pill">Distress: ${esc(twin.latest_distress_score)}/10</span>` : ""}
                ${twin.next_milestone ? `<span class="role-pill">Next: ${esc(twin.next_milestone)}</span>` : ""}
              </div>
            </div>
          </div>
          <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
            <button type="button" class="btn btn-secondary ops-twin-speak-btn" data-speak="${esc(speakTxt)}" style="min-height:32px;padding:4px 10px;font-size:0.76rem;">${esc(t("read_brief"))}</button>
            <button type="button" class="btn btn-primary ops-fhir-export-btn craft-magnetic" data-cid="${esc(circleId)}" style="min-height:32px;padding:4px 12px;font-size:0.76rem;">HL7 FHIR mCODE</button>
          </div>
        </div>
      </div>
    `;
  }

  function renderTimelineAndDischargeHtml(timeline, discharges, circleId, role, tFn = t, tumorBoards = []) {
    const dsHtml = (discharges || []).length
      ? discharges
          .map(
            (ds) => `
          <div class="med-row">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;width:100%;flex-wrap:wrap;">
              <strong>${esc(ds.admission_type.replace(/_/g, " ").toUpperCase())} · ${esc(ds.final_diagnosis)}</strong>
              <span style="font-size:0.74rem;color:var(--text-muted);">${esc(new Date(ds.discharged_at).toLocaleDateString())} · ${esc(ds.attending_doctor)}</span>
            </div>
            <div style="font-size:0.78rem;color:var(--text-secondary);">${esc(ds.hospital_course)}</div>
            <div style="font-size:0.76rem;color:var(--teal-700);"><strong>Home Care:</strong> ${esc(ds.home_care_instructions)}</div>
            <button type="button" class="btn btn-secondary ops-print-ds-btn" data-id="${esc(ds.id)}" style="min-height:28px;padding:3px 10px;font-size:0.75rem;align-self:flex-start;">${esc(tFn("download_discharge"))}</button>
          </div>`
          )
          .join("")
      : `<div class="ux-empty-teach"><strong>No hospital discharge summaries yet</strong><span>Daycare chemo, surgery, or inpatient discharge records published by your care team appear here.</span></div>`;

    const tlHtml = (timeline || []).length
      ? `<div class="ops-timeline-list">${timeline
          .map(
            (ev) => {
              const isPending = ev.status === "pending" || ev.status === "scheduled" || ev.status === "upcoming";
              return `
          <div class="ops-tl-item">
            <span class="ops-tl-dot ops-tl-${esc(ev.event_type)} ${isPending ? "pending" : "done"}"></span>
            <div style="min-width:0;flex:1;">
              <div style="display:flex;justify-content:space-between;gap:6px;flex-wrap:wrap;align-items:baseline;">
                <strong style="font-size:0.82rem;">${esc(ev.title)}</strong>
                <span class="ops-tl-time">${esc(new Date(ev.occurred_at).toLocaleDateString())}</span>
              </div>
              ${ev.subtitle ? `<div style="font-size:0.75rem;color:var(--text-secondary);">${esc(ev.subtitle)}</div>` : ""}
            </div>
          </div>`;
            }
          )
          .join("")}</div>`
      : `<div class="muted-state">Timeline builds automatically as cycles, reports, and orders accumulate.</div>`;

    const tbHtml = (tumorBoards || []).length
      ? tumorBoards
          .map(
            (tb) => `
          <div class="med-row" style="border-color:rgba(13,148,136,0.35);">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;width:100%;flex-wrap:wrap;">
              <strong>${esc(tb.board_title)}</strong>
              <span class="role-pill">Tumor Board · ${esc(new Date(tb.created_at).toLocaleDateString())}</span>
            </div>
            <div style="font-size:0.8rem;color:var(--text-primary);"><strong>Consensus Plan:</strong> ${esc(tb.consensus_plan)}</div>
            ${tb.medical_oncology_view || tb.surgical_oncology_view || tb.radiation_oncology_view ? `<div style="font-size:0.74rem;color:var(--text-secondary);">${[tb.medical_oncology_view ? `MedOnc: ${tb.medical_oncology_view}` : "", tb.surgical_oncology_view ? `SurgOnc: ${tb.surgical_oncology_view}` : "", tb.radiation_oncology_view ? `RadOnc: ${tb.radiation_oncology_view}` : ""].filter(Boolean).map(esc).join(" · ")}</div>` : ""}
            ${tb.patient_constraints ? `<div style="font-size:0.74rem;color:#0f766e;"><strong>Patient Preferences Respected:</strong> ${esc(tb.patient_constraints)}</div>` : ""}
          </div>`
          )
          .join("")
      : `<div class="muted-state">No multidisciplinary Tumor Board consensus recorded yet.</div>`;

    return `
      <div class="hud-bento-grid">
        <article class="hud-card bento-span-12">
          <div class="hud-card-header">
            <h3 class="hud-card-title">Multidisciplinary Virtual Tumor Board Consensus</h3>
            ${role === "clinician" ? `<button type="button" class="btn btn-primary ops-new-tb-btn" data-cid="${esc(circleId)}" style="min-height:30px;padding:4px 10px;font-size:0.76rem;">+ Tumor Board Plan</button>` : ""}
          </div>
          <div style="display:flex;flex-direction:column;gap:8px;">${tbHtml}</div>
        </article>
        <article class="hud-card bento-span-6">
          <div class="hud-card-header">
            <h3 class="hud-card-title">Admission &amp; Discharge Summaries</h3>
            ${role === "clinician" || role === "hospital_admin" ? `<button type="button" class="btn btn-primary ops-new-ds-btn" data-cid="${esc(circleId)}" style="min-height:30px;padding:4px 10px;font-size:0.76rem;">+ Discharge Summary</button>` : ""}
          </div>
          <div style="display:flex;flex-direction:column;gap:8px;">${dsHtml}</div>
        </article>
        <article class="hud-card bento-span-6">
          <div class="hud-card-header"><h3 class="hud-card-title">Chronological Cancer Care Timeline</h3></div>
          ${tlHtml}
        </article>
      </div>
    `;
  }

  function renderBillingAndPreAuthHtml(billingOverview, circleId, role) {
    const ov = billingOverview || { summary: {}, items: [], preauths: [] };
    const s = ov.summary || {};
    const cur = s.currency || "INR";
    const fmt = (v) => `${cur} ${Number(v || 0).toLocaleString()}`;
    return `
      <div class="hud-bento-grid">
        <article class="hud-card bento-span-12">
          <div class="hud-card-header">
            <h3 class="hud-card-title">Financial Summary, Smart Card &amp; Cashless Pre-Auth</h3>
            <div style="display:flex;gap:6px;flex-wrap:wrap;">
              ${role === "hospital_admin" ? `<button type="button" class="btn btn-primary ops-add-bill-btn" data-cid="${esc(circleId)}" style="min-height:30px;padding:4px 10px;font-size:0.76rem;">+ Add Estimate / Deposit / Bill</button>` : ""}
              <button type="button" class="btn btn-secondary ops-add-preauth-btn" data-cid="${esc(circleId)}" style="min-height:30px;padding:4px 10px;font-size:0.76rem;">+ Insurance Pre-Auth</button>
            </div>
          </div>
          <div class="ops-billing-kpi-grid" style="margin-bottom:10px;">
            <div class="metric-chip"><span class="metric-chip-label">Treatment Estimate</span><span class="metric-chip-val">${esc(fmt(s.total_estimated))}</span></div>
            <div class="metric-chip"><span class="metric-chip-label">Total Billed</span><span class="metric-chip-val">${esc(fmt(s.total_billed))}</span></div>
            <div class="metric-chip"><span class="metric-chip-label">Smart Card / Paid</span><span class="metric-chip-val" style="color:var(--accent);">${esc(fmt(s.total_paid))}</span></div>
            <div class="metric-chip"><span class="metric-chip-label">Insurance Approved</span><span class="metric-chip-val" style="color:var(--accent);">${esc(fmt(s.insurance_approved))}</span></div>
            <div class="metric-chip"><span class="metric-chip-label">Outstanding Due</span><span class="metric-chip-val" style="color:${Number(s.outstanding_due || 0) > 0 ? "#b91c1c" : "var(--accent)"};">${esc(fmt(s.outstanding_due))}</span></div>
          </div>
        </article>

        <article class="hud-card bento-span-6">
          <div class="hud-card-header"><h3 class="hud-card-title">Cashless TPA &amp; Scheme Pre-Authorization</h3></div>
          ${
            (ov.preauths || []).length
              ? ov.preauths
                  .map(
                    (pa) => `
                  <div class="med-row">
                    <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;">
                      <strong>${esc(pa.insurer_name)} (${esc(pa.scheme_name || "TPA")})</strong>
                      <span class="triage-badge ${pa.status === "approved" || pa.status === "disbursed" ? "green" : pa.status === "rejected" ? "red" : "amber"}">${esc(pa.status.replace(/_/g, " "))}</span>
                    </div>
                    <div style="font-size:0.77rem;color:var(--text-secondary);">Policy: ${esc(pa.policy_number)}${pa.tpa_name ? ` · TPA: ${esc(pa.tpa_name)}` : ""}${pa.reference_no ? ` · Ref: ${esc(pa.reference_no)}` : ""}</div>
                    <div style="font-size:0.78rem;">Requested: <strong>${esc(fmt(pa.requested_amount))}</strong> · Approved: <strong>${esc(fmt(pa.approved_amount))}</strong></div>
                    ${pa.remarks ? `<div style="font-size:0.74rem;color:var(--text-muted);">${esc(pa.remarks)}</div>` : ""}
                    ${
                      role === "hospital_admin" && pa.status !== "approved" && pa.status !== "disbursed"
                        ? `<div style="display:flex;gap:5px;flex-wrap:wrap;">
                             <button type="button" class="btn btn-primary ops-pa-status-btn" data-id="${esc(pa.id)}" data-req="${pa.requested_amount}" data-st="approved" style="min-height:26px;padding:2px 8px;font-size:0.72rem;">Approve Cashless</button>
                             ${pa.status !== "query_raised" ? `<button type="button" class="btn btn-secondary ops-pa-status-btn" data-id="${esc(pa.id)}" data-req="${pa.requested_amount}" data-st="query_raised" style="min-height:26px;padding:2px 8px;font-size:0.72rem;">Query</button>` : ""}
                           </div>`
                        : ""
                    }
                  </div>`
                  )
                  .join("")
              : `<div class="muted-state">No insurance pre-authorization filed yet. Click <strong>+ Insurance Pre-Auth</strong> to link policy or govt scheme.</div>`
          }
        </article>

        <article class="hud-card bento-span-6">
          <div class="hud-card-header"><h3 class="hud-card-title">Billing Ledger &amp; Receipts</h3></div>
          ${
            (ov.items || []).length
              ? ov.items
                  .map(
                    (it) => `
                  <div class="med-row">
                    <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;">
                      <strong>${esc(it.title)} <span class="role-pill">${esc(it.item_type.toUpperCase())}</span></strong>
                      <span class="triage-badge ${it.payment_status === "paid" || it.payment_status === "covered_by_insurance" ? "green" : "amber"}">${esc(it.payment_status.replace(/_/g, " "))}</span>
                    </div>
                    <div style="font-size:0.78rem;color:var(--text-secondary);">Amount: <strong>${esc(fmt(it.amount))}</strong> · Paid: ${esc(fmt(it.paid_amount))}${it.receipt_number ? ` · Receipt: <code>${esc(it.receipt_number)}</code>` : ""}</div>
                    ${role === "hospital_admin" && it.item_type === "invoice" && it.payment_status !== "paid" ? `<button type="button" class="btn btn-primary ops-mark-paid-btn" data-id="${esc(it.id)}" data-amt="${it.amount}" style="min-height:26px;padding:2px 8px;font-size:0.72rem;align-self:flex-start;">Mark Paid</button>` : ""}
                  </div>`
                  )
                  .join("")
              : `<div class="muted-state">No billing estimates, smart-card deposits, or invoices posted yet.</div>`
          }
        </article>
      </div>
    `;
  }

  function openRescheduleModal(apptId, onDone) {
    const backdrop = document.getElementById("modal-backdrop");
    const card = document.getElementById("modal-card");
    const nextSlot = new Date(Date.now() + 48 * 3600 * 1000).toISOString().slice(0, 16);
    card.innerHTML = `
      <div class="modal-header"><h3>Request Slot Reschedule</h3><button type="button" class="icon-btn" id="ops-rs-close">✕</button></div>
      <form id="ops-rs-form" style="display:flex;flex-direction:column;gap:10px;">
        <label class="ux-field"><span class="ux-field-label">Preferred Date &amp; Time</span><input id="ops-rs-dt" class="input" type="datetime-local" required value="${nextSlot}" /></label>
        <label class="ux-field"><span class="ux-field-label">Reason</span><input id="ops-rs-reason" class="input" maxlength="300" placeholder="e.g. Waiting for morning CBC result" /></label>
        <button type="submit" class="btn btn-primary btn-full">Submit Reschedule Request</button>
      </form>
    `;
    backdrop.classList.remove("hidden");
    document.getElementById("ops-rs-close").onclick = () => backdrop.classList.add("hidden");
    document.getElementById("ops-rs-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        await ns.api.post(`/api/appointments/${apptId}/reschedule`, {
          requested_slot_at: new Date(document.getElementById("ops-rs-dt").value).toISOString(),
          reason: document.getElementById("ops-rs-reason").value.trim() || null,
        });
        backdrop.classList.add("hidden");
        ns.notify.toast("Reschedule request sent to hospital desk", "success");
        onDone?.();
      } catch (err) {
        ns.notify.toast(err.message, "error");
      }
    };
  }

  function openLabBookingModal(circleId, onDone) {
    const backdrop = document.getElementById("modal-backdrop");
    const card = document.getElementById("modal-card");
    const tomorrow = new Date(Date.now() + 24 * 3600 * 1000).toISOString().slice(0, 16);
    card.innerHTML = `
      <div class="modal-header"><h3>Book Pre-Chemo Lab / Home Phlebotomy</h3><button type="button" class="icon-btn" id="ops-lb-close">✕</button></div>
      <form id="ops-lb-form" style="display:flex;flex-direction:column;gap:10px;">
        <label class="ux-field"><span class="ux-field-label">Lab Panel</span><input id="ops-lb-title" class="input" required value="Pre-Chemo CBC + LFT + Creatinine" /></label>
        <label class="ux-field"><span class="ux-field-label">Collection Mode</span>
          <select id="ops-lb-mode" class="input">
            <option value="home_collection">Home Phlebotomy Collection</option>
            <option value="hospital_lab">Hospital Diagnostics Counter</option>
          </select>
        </label>
        <label class="ux-field"><span class="ux-field-label">Preferred Slot</span><input id="ops-lb-dt" class="input" type="datetime-local" value="${tomorrow}" /></label>
        <label class="ux-field"><span class="ux-field-label">Home Address (if Home Collection)</span><input id="ops-lb-addr" class="input" maxlength="240" placeholder="Apartment / Street / Landmark" /></label>
        <button type="submit" class="btn btn-primary btn-full">Book Lab Test</button>
      </form>
    `;
    backdrop.classList.remove("hidden");
    document.getElementById("ops-lb-close").onclick = () => backdrop.classList.add("hidden");
    document.getElementById("ops-lb-form").onsubmit = async (e) => {
      e.preventDefault();
      const dt = document.getElementById("ops-lb-dt").value;
      try {
        await ns.api.post(`/api/care-circles/${circleId}/lab-bookings`, {
          title: document.getElementById("ops-lb-title").value.trim(),
          sample_mode: document.getElementById("ops-lb-mode").value,
          collection_slot_at: dt ? new Date(dt).toISOString() : null,
          collection_address: document.getElementById("ops-lb-addr").value.trim() || null,
        });
        backdrop.classList.add("hidden");
        ns.notify.toast("Lab sample collection booked", "success");
        onDone?.();
      } catch (err) {
        ns.notify.toast(err.message, "error");
      }
    };
  }

  function openWriteRxModal(circleId, allergies, onDone) {
    const backdrop = document.getElementById("modal-backdrop");
    const card = document.getElementById("modal-card");
    card.innerHTML = `
      <div class="modal-header"><h3>Issue Digital e-Prescription (e-Rx)</h3><button type="button" class="icon-btn" id="ops-rx-close">✕</button></div>
      <div style="font-size:0.78rem;color:${allergies?.length ? "#b91c1c" : "var(--text-muted)"};margin-bottom:8px;font-weight:600;">
        Documented Allergies: ${allergies?.length ? esc(allergies.join(", ")) : "None"} (auto-checked on issue)
      </div>
      <form id="ops-rx-form" style="display:flex;flex-direction:column;gap:9px;">
        <div id="ops-rx-rows" style="display:flex;flex-direction:column;gap:8px;">
          <div class="ops-rx-row" style="display:grid;grid-template-columns:1.5fr 0.75fr 0.7fr 0.95fr 0.55fr;gap:6px;">
            <input class="input rx-drug" required placeholder="Drug name" title="e.g. Ondansetron" />
            <input class="input rx-str" placeholder="8 mg" title="Strength" />
            <input class="input rx-freq" value="1-0-1" placeholder="1-0-1" title="Frequency" />
            <input class="input rx-time" value="After Food" placeholder="Timing" title="Timing" />
            <input class="input rx-days" type="number" min="1" max="365" value="5" title="Days" />
          </div>
        </div>
        <button type="button" id="ops-rx-add-row" class="btn btn-secondary" style="min-height:30px;align-self:flex-start;font-size:0.76rem;">+ Add Another Drug</button>
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
          <input id="ops-rx-reg" class="input" placeholder="Verified Reg No (admin-verified required)" title="Must match your hospital-admin-verified medical registration number" />
          <label class="toggle-row" style="justify-content:flex-start;gap:8px;font-size:0.78rem;cursor:pointer;"><input id="ops-rx-sync" class="craft-switch" type="checkbox" checked /> Sync to Patient Daily Meds</label>
        </div>
        <textarea id="ops-rx-notes" class="input" rows="2" placeholder="Pharmacy / dietary instructions..."></textarea>
        <button type="submit" class="btn btn-primary btn-full">Sign &amp; Issue e-Prescription</button>
      </form>
    `;
    backdrop.classList.remove("hidden");
    document.getElementById("ops-rx-close").onclick = () => backdrop.classList.add("hidden");
    document.getElementById("ops-rx-add-row").onclick = () => {
      const wrap = document.getElementById("ops-rx-rows");
      const row = document.createElement("div");
      row.className = "ops-rx-row";
      row.style.cssText = "display:grid;grid-template-columns:1.4fr 0.8fr 0.7fr 1fr 0.6fr;gap:6px;";
      row.innerHTML = `<input class="input rx-drug" required placeholder="Drug name" /><input class="input rx-str" placeholder="Strength" /><input class="input rx-freq" value="1-0-1" /><input class="input rx-time" value="After Food" /><input class="input rx-days" type="number" min="1" max="365" value="7" />`;
      wrap.appendChild(row);
    };
    document.getElementById("ops-rx-form").onsubmit = async (e) => {
      e.preventDefault();
      const items = Array.from(document.querySelectorAll("#ops-rx-rows .ops-rx-row"))
        .map((r) => ({
          drug_name: r.querySelector(".rx-drug").value.trim(),
          strength: r.querySelector(".rx-str").value.trim(),
          frequency_code: r.querySelector(".rx-freq").value.trim() || "1-0-1",
          timing: r.querySelector(".rx-time").value.trim() || "After Food",
          duration_days: parseInt(r.querySelector(".rx-days").value || "7", 10),
        }))
        .filter((x) => x.drug_name);
      try {
        const res = await ns.api.post(`/api/care-circles/${circleId}/prescriptions`, {
          items,
          doctor_reg_no: document.getElementById("ops-rx-reg").value.trim() || null,
          notes: document.getElementById("ops-rx-notes").value.trim() || null,
          sync_to_meds: document.getElementById("ops-rx-sync").checked,
          notify_clinical_room: true,
        });
        backdrop.classList.add("hidden");
        if (res.allergy_warnings?.length) {
          ns.notify.toast(`Issued ${res.rx_number} WITH ALLERGY ALERT: ${res.allergy_warnings[0]}`, "error", 7000);
        } else {
          ns.notify.toast(`e-Prescription ${res.rx_number} issued`, "success");
        }
        onDone?.();
      } catch (err) {
        ns.notify.toast(err.message, "error");
      }
    };
  }

  function openWriteDischargeModal(circleId, defaultDx, onDone) {
    const backdrop = document.getElementById("modal-backdrop");
    const card = document.getElementById("modal-card");
    const nowStr = new Date().toISOString().slice(0, 16);
    card.innerHTML = `
      <div class="modal-header"><h3>Publish Hospital Discharge Summary</h3><button type="button" class="icon-btn" id="ops-ds-close">✕</button></div>
      <form id="ops-ds-form" style="display:flex;flex-direction:column;gap:8px;">
        <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:6px;">
          <select id="ops-ds-type" class="input"><option value="daycare_chemo">Daycare Chemo</option><option value="inpatient">Inpatient Admission</option><option value="surgery">Surgical Oncology</option><option value="emergency">Emergency Observation</option></select>
          <input id="ops-ds-adm" class="input" type="datetime-local" value="${nowStr}" required />
          <input id="ops-ds-dis" class="input" type="datetime-local" value="${nowStr}" required />
        </div>
        <input id="ops-ds-dx" class="input" required value="${esc(defaultDx || "")}" placeholder="Final diagnosis" />
        <input id="ops-ds-proc" class="input" placeholder="Procedures / Infusion administered" />
        <textarea id="ops-ds-course" class="input" rows="2" required placeholder="Hospital course & tolerance..."></textarea>
        <input id="ops-ds-vitals" class="input" placeholder="Vitals at discharge (e.g. BP 118/74, HR 78, SpO2 98%, Temp 36.7C)" />
        <textarea id="ops-ds-home" class="input" rows="2" required placeholder="Home care & port hygiene instructions..."></textarea>
        <input id="ops-ds-warn" class="input" value="Return to Oncology ER for Fever >= 38.0°C, BP < 90 systolic, or severe bleeding." />
        <button type="submit" class="btn btn-primary btn-full">Publish Discharge Summary</button>
      </form>
    `;
    backdrop.classList.remove("hidden");
    document.getElementById("ops-ds-close").onclick = () => backdrop.classList.add("hidden");
    document.getElementById("ops-ds-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        await ns.api.post(`/api/care-circles/${circleId}/discharge-summaries`, {
          admission_type: document.getElementById("ops-ds-type").value,
          admitted_at: new Date(document.getElementById("ops-ds-adm").value).toISOString(),
          discharged_at: new Date(document.getElementById("ops-ds-dis").value).toISOString(),
          final_diagnosis: document.getElementById("ops-ds-dx").value.trim(),
          procedures_done: document.getElementById("ops-ds-proc").value.trim() || null,
          hospital_course: document.getElementById("ops-ds-course").value.trim(),
          discharge_vitals: document.getElementById("ops-ds-vitals").value.trim() || null,
          home_care_instructions: document.getElementById("ops-ds-home").value.trim(),
          red_flag_warnings: document.getElementById("ops-ds-warn").value.trim() || null,
        });
        backdrop.classList.add("hidden");
        ns.notify.toast("Discharge summary published", "success");
        onDone?.();
      } catch (err) {
        ns.notify.toast(err.message, "error");
      }
    };
  }

  function openAddBillingModal(circleId, onDone) {
    const backdrop = document.getElementById("modal-backdrop");
    const card = document.getElementById("modal-card");
    card.innerHTML = `
      <div class="modal-header"><h3>Add Estimate / Deposit / Invoice</h3><button type="button" class="icon-btn" id="ops-bl-close">✕</button></div>
      <form id="ops-bl-form" style="display:flex;flex-direction:column;gap:9px;">
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
          <select id="ops-bl-type" class="input"><option value="invoice">Invoice / Bill</option><option value="deposit">Smart Card Deposit (UPI)</option><option value="estimate">Cycle Cost Estimate</option><option value="receipt">Paid Receipt</option></select>
          <select id="ops-bl-cat" class="input"><option value="chemo">Chemotherapy / Infusion</option><option value="lab">Lab Panel</option><option value="imaging">Imaging Scan</option><option value="admission">Inpatient / Daycare</option><option value="pharmacy">Pharmacy</option><option value="consultation">Consultation</option></select>
        </div>
        <input id="ops-bl-title" class="input" required placeholder="e.g. Cycle 2 Infusion & Pre-Meds" />
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
          <input id="ops-bl-amt" class="input" type="number" min="0" step="1" required placeholder="Amount (INR)" />
          <input id="ops-bl-paid" class="input" type="number" min="0" step="1" value="0" placeholder="Paid Amount" />
        </div>
        <button type="submit" class="btn btn-primary btn-full">Save Billing Entry</button>
      </form>
    `;
    backdrop.classList.remove("hidden");
    document.getElementById("ops-bl-close").onclick = () => backdrop.classList.add("hidden");
    document.getElementById("ops-bl-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        await ns.api.post(`/api/care-circles/${circleId}/billing/items`, {
          item_type: document.getElementById("ops-bl-type").value,
          category: document.getElementById("ops-bl-cat").value,
          title: document.getElementById("ops-bl-title").value.trim(),
          amount: parseFloat(document.getElementById("ops-bl-amt").value || "0"),
          paid_amount: parseFloat(document.getElementById("ops-bl-paid").value || "0"),
        });
        backdrop.classList.add("hidden");
        ns.notify.toast("Billing ledger updated", "success");
        onDone?.();
      } catch (err) {
        ns.notify.toast(err.message, "error");
      }
    };
  }

  function openAddPreAuthModal(circleId, onDone) {
    const backdrop = document.getElementById("modal-backdrop");
    const card = document.getElementById("modal-card");
    card.innerHTML = `
      <div class="modal-header"><h3>Submit Cashless Insurance / TPA Pre-Auth</h3><button type="button" class="icon-btn" id="ops-pa-close">✕</button></div>
      <form id="ops-pa-form" style="display:flex;flex-direction:column;gap:9px;">
        <input id="ops-pa-ins" class="input" required placeholder="Insurer (e.g. Star Health / PM-JAY)" />
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
          <input id="ops-pa-pol" class="input" required placeholder="Policy / ABHA Number" />
          <input id="ops-pa-tpa" class="input" placeholder="TPA Name (e.g. MediAssist)" />
        </div>
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
          <input id="ops-pa-sch" class="input" value="Cashless TPA" placeholder="Scheme Name" />
          <input id="ops-pa-amt" class="input" type="number" min="0" required placeholder="Requested Amount (INR)" />
        </div>
        <button type="submit" class="btn btn-primary btn-full">Submit Pre-Authorization</button>
      </form>
    `;
    backdrop.classList.remove("hidden");
    document.getElementById("ops-pa-close").onclick = () => backdrop.classList.add("hidden");
    document.getElementById("ops-pa-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        await ns.api.post(`/api/care-circles/${circleId}/preauth`, {
          insurer_name: document.getElementById("ops-pa-ins").value.trim(),
          policy_number: document.getElementById("ops-pa-pol").value.trim(),
          tpa_name: document.getElementById("ops-pa-tpa").value.trim() || null,
          scheme_name: document.getElementById("ops-pa-sch").value.trim() || "Cashless TPA",
          requested_amount: parseFloat(document.getElementById("ops-pa-amt").value || "0"),
        });
        backdrop.classList.add("hidden");
        ns.notify.toast("Insurance Pre-Authorization submitted", "success");
        onDone?.();
      } catch (err) {
        ns.notify.toast(err.message, "error");
      }
    };
  }

  function bindOpsActions(container, circleId, onReload) {
    if (!container) return;
    container.querySelectorAll(".ops-print-rx-btn").forEach((b) => {
      b.onclick = () => openAuthenticatedHtmlPrint(`/api/prescriptions/${b.dataset.id}/printable`, b.dataset.num);
    });
    container.querySelectorAll(".ops-print-ds-btn").forEach((b) => {
      b.onclick = () => openAuthenticatedHtmlPrint(`/api/discharge-summaries/${b.dataset.id}/printable`, "discharge_summary");
    });
    container.querySelectorAll(".ops-req-refill-btn").forEach((b) => {
      b.onclick = async () => {
        try {
          await ns.api.post(`/api/prescriptions/${b.dataset.id}/refill`, { note: "Refill requested from portal" });
          ns.notify.toast("Pharmacy refill requested", "success");
          onReload?.();
        } catch (err) {
          ns.notify.toast(err.message, "error");
        }
      };
    });
    container.querySelectorAll(".ops-decide-refill-btn").forEach((b) => {
      b.onclick = async () => {
        try {
          await ns.api.patch(`/api/prescriptions/${b.dataset.id}/refill`, { refill_status: b.dataset.st });
          ns.notify.toast(`Refill marked ${b.dataset.st}`, "success");
          onReload?.();
        } catch (err) {
          ns.notify.toast(err.message, "error");
        }
      };
    });
    container.querySelectorAll(".ops-new-ds-btn").forEach((b) => {
      b.onclick = () => openWriteDischargeModal(b.dataset.cid || circleId, "", onReload);
    });
    container.querySelectorAll(".ops-new-tb-btn").forEach((b) => {
      b.onclick = () => openTumorBoardModal(b.dataset.cid || circleId, onReload);
    });
    container.querySelectorAll(".ops-fhir-export-btn").forEach((b) => {
      b.onclick = () => openFhirExportModal(b.dataset.cid || circleId);
    });
    container.querySelectorAll(".ops-twin-speak-btn").forEach((b) => {
      b.onclick = () => ns.notify?.speakText?.(b.dataset.speak, b);
    });
    container.querySelectorAll(".ops-add-bill-btn").forEach((b) => {
      b.onclick = () => openAddBillingModal(b.dataset.cid || circleId, onReload);
    });
    container.querySelectorAll(".ops-add-preauth-btn").forEach((b) => {
      b.onclick = () => openAddPreAuthModal(b.dataset.cid || circleId, onReload);
    });
    container.querySelectorAll(".ops-mark-paid-btn").forEach((b) => {
      b.onclick = async () => {
        try {
          await ns.api.patch(`/api/billing/items/${b.dataset.id}`, { paid_amount: parseFloat(b.dataset.amt || "0"), payment_status: "paid" });
          ns.notify.toast("Invoice marked paid", "success");
          onReload?.();
        } catch (err) {
          ns.notify.toast(err.message, "error");
        }
      };
    });
    container.querySelectorAll(".ops-pa-status-btn").forEach((b) => {
      b.onclick = async () => {
        try {
          const st = b.dataset.st;
          await ns.api.patch(`/api/preauth/${b.dataset.id}`, {
            status: st,
            approved_amount: st === "approved" ? parseFloat(b.dataset.req || "0") : undefined,
          });
          ns.notify.toast(`Pre-Auth updated to ${st}`, "success");
          onReload?.();
        } catch (err) {
          ns.notify.toast(err.message, "error");
        }
      };
    });
  }

  function openTumorBoardModal(circleId, onDone) {
    const backdrop = document.getElementById("modal-backdrop");
    const card = document.getElementById("modal-card");
    card.innerHTML = `
      <div class="modal-header"><h3>Multidisciplinary Virtual Tumor Board Consensus</h3><button type="button" class="icon-btn" id="ops-tb-close">✕</button></div>
      <form id="ops-tb-form" style="display:flex;flex-direction:column;gap:8px;">
        <input id="ops-tb-title" class="input" required placeholder="e.g. Thoracic Multidisciplinary Board #14" />
        <input id="ops-tb-med" class="input" placeholder="Medical Oncology view (e.g. Carboplatin + Paclitaxel)" />
        <input id="ops-tb-surg" class="input" placeholder="Surgical Oncology view (optional)" />
        <input id="ops-tb-rad" class="input" placeholder="Radiation Oncology view (optional)" />
        <textarea id="ops-tb-plan" class="input" rows="2" required placeholder="Unified Consensus Plan..."></textarea>
        <input id="ops-tb-pref" class="input" placeholder="Patient Preferences Respected (e.g. outpatient-only)" />
        <button type="submit" class="btn btn-primary btn-full">Publish Tumor Board Consensus</button>
      </form>
    `;
    backdrop.classList.remove("hidden");
    document.getElementById("ops-tb-close").onclick = () => backdrop.classList.add("hidden");
    document.getElementById("ops-tb-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        await ns.api.post(`/api/care-circles/${circleId}/tumor-board`, {
          board_title: document.getElementById("ops-tb-title").value.trim(),
          medical_oncology_view: document.getElementById("ops-tb-med").value.trim() || null,
          surgical_oncology_view: document.getElementById("ops-tb-surg").value.trim() || null,
          radiation_oncology_view: document.getElementById("ops-tb-rad").value.trim() || null,
          consensus_plan: document.getElementById("ops-tb-plan").value.trim(),
          patient_constraints: document.getElementById("ops-tb-pref").value.trim() || null,
        });
        backdrop.classList.add("hidden");
        ns.notify.toast("Tumor Board Consensus published to timeline", "success");
        onDone?.();
      } catch (err) {
        ns.notify.toast(err.message, "error");
      }
    };
  }

  async function openFhirExportModal(circleId) {
    try {
      const bundle = await ns.api.get(`/api/care-circles/${circleId}/fhir-export`);
      const jsonStr = JSON.stringify(bundle, null, 2);
      const backdrop = document.getElementById("modal-backdrop");
      const card = document.getElementById("modal-card");
      card.innerHTML = `
        <div class="modal-header">
          <div>
            <h3 style="margin:0;">HL7 FHIR R4 · mCODE Oncology Export</h3>
            <div style="font-size:0.75rem;color:var(--text-muted);">${(bundle.entry || []).length} standardized FHIR resources (Patient, Condition, PRO-CTCAE Observations, Meds)</div>
          </div>
          <button type="button" class="icon-btn" id="fhir-close">✕</button>
        </div>
        <pre class="report-preview-pre" style="max-height:300px;">${esc(jsonStr)}</pre>
        <div style="display:flex;gap:8px;margin-top:10px;">
          <button type="button" id="fhir-copy-btn" class="btn btn-secondary" style="flex:1;">Copy FHIR JSON</button>
          <button type="button" id="fhir-dl-btn" class="btn btn-primary" style="flex:1;">Download .json</button>
        </div>
      `;
      backdrop.classList.remove("hidden");
      document.getElementById("fhir-close").onclick = () => backdrop.classList.add("hidden");
      document.getElementById("fhir-copy-btn").onclick = () => ns.notify.copyText(jsonStr);
      document.getElementById("fhir-dl-btn").onclick = () => {
        const blob = new Blob([jsonStr], { type: "application/fhir+json" });
        const u = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = u;
        a.download = `oncocircle-mcode-fhir-${circleId}.json`;
        a.click();
        URL.revokeObjectURL(u);
      };
    } catch (err) {
      ns.notify.toast(err.message, "error");
    }
  }

  ns.ops = {
    QUEUE_STAGE_LABELS,
    LAB_STAGE_STEPS,
    renderDigitalTwinCardHtml,
    renderPatientQueueAndApptsHtml,
    renderRxListHtml,
    renderTimelineAndDischargeHtml,
    renderBillingAndPreAuthHtml,
    openRescheduleModal,
    openLabBookingModal,
    openWriteRxModal,
    openWriteDischargeModal,
    openTumorBoardModal,
    openFhirExportModal,
    openAddBillingModal,
    openAddPreAuthModal,
    bindOpsActions,
  };
})(window.LanApp);
