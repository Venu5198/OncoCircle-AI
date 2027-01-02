/* Cycle-Aware Oncology Care Calendar, Month/Week View, Family Support Redaction & ICS Sync */
window.LanApp = window.LanApp || {};

(function (ns) {
  const TYPE_META = {
    chemo_infusion: { label: "Chemo", color: "#0d9488", bg: "rgba(13,148,136,0.14)" },
    oncologist_visit: { label: "Doctor", color: "#0f766e", bg: "rgba(13,148,136,0.11)" },
    lab_draw: { label: "Lab / CBC", color: "#243b42", bg: "rgba(36,59,66,0.11)" },
    lab_order: { label: "Lab Order", color: "#243b42", bg: "rgba(36,59,66,0.10)" },
    pre_chemo_lab_48h: { label: "48h Lab Due", color: "#0f766e", bg: "rgba(13,148,136,0.14)" },
    imaging_scan: { label: "Scan", color: "#243b42", bg: "rgba(36,59,66,0.10)" },
    radiation: { label: "Radiation", color: "#243b42", bg: "rgba(36,59,66,0.11)" },
    tumor_board: { label: "Tumor Board", color: "#243b42", bg: "rgba(36,59,66,0.12)" },
    surveillance: { label: "Follow-Up", color: "#243b42", bg: "rgba(36,59,66,0.10)" },
    help_request: { label: "Support", color: "#0f766e", bg: "rgba(13,148,136,0.12)" },
    other: { label: "Visit", color: "#475569", bg: "rgba(71,85,105,0.12)" },
  };

  const WEEKDAYS_MON = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
  const viewStateByCircle = new Map();

  function esc(val) {
    return ns.api.escapeHtml(val ?? "");
  }

  function t(key) {
    return ns.i18n && typeof ns.i18n.t === "function" ? ns.i18n.t(key) : key;
  }

  function toMonthKey(dateObj) {
    return `${dateObj.getFullYear()}-${String(dateObj.getMonth() + 1).padStart(2, "0")}`;
  }

  function toDateKey(dateObj) {
    return `${dateObj.getFullYear()}-${String(dateObj.getMonth() + 1).padStart(2, "0")}-${String(dateObj.getDate()).padStart(2, "0")}`;
  }

  function shiftMonth(monthKey, delta) {
    const [y, m] = monthKey.split("-").map((x) => parseInt(x, 10));
    const dt = new Date(Date.UTC(y, m - 1 + delta, 1));
    return `${dt.getUTCFullYear()}-${String(dt.getUTCMonth() + 1).padStart(2, "0")}`;
  }

  function shiftDateKey(dKey, deltaDays) {
    const dt = new Date(`${dKey}T12:00:00`);
    dt.setDate(dt.getDate() + deltaDays);
    return toDateKey(dt);
  }

  function isoDateOf(dtInput) {
    if (!dtInput) return "";
    const d = new Date(dtInput);
    if (Number.isNaN(d.getTime())) return String(dtInput).slice(0, 10);
    return toDateKey(d);
  }

  async function downloadIcsUrl(url, filename) {
    try {
      const token = ns.api.getToken();
      const res = await fetch(url, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
        credentials: "same-origin",
      });
      if (!res.ok) throw new Error("Failed to export calendar invite");
      const blob = await res.blob();
      const objUrl = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = objUrl;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(objUrl), 1000);
      ns.notify.toast("Phone calendar (.ics) downloaded", "success");
    } catch (err) {
      ns.notify.toast(err.message || "Calendar export failed", "error");
    }
  }

  function downloadIcs(appointmentId) {
    return downloadIcsUrl(`/api/appointments/${appointmentId}/ics`, `oncocircle-visit-${appointmentId}.ics`);
  }

  function downloadCircleIcs(circleId) {
    return downloadIcsUrl(`/api/care-circles/${circleId}/calendar.ics`, `oncocircle-calendar-${circleId}.ics`);
  }

  async function openAvailabilityModal(onSaved) {
    const backdrop = document.getElementById("modal-backdrop");
    const card = document.getElementById("modal-card");
    if (!backdrop || !card) return;
    let cur = null;
    try {
      cur = await ns.api.get("/api/clinician/availability");
    } catch (err) {
      ns.notify.toast(err.message || "Could not load clinic hours", "error");
      return;
    }

    const wd = new Set(cur.weekdays || [0, 1, 2, 3, 4]);
    const modes = new Set(cur.consultation_modes || ["in_person", "telehealth"]);
    const dayLabels = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

    card.innerHTML = `
      <div class="modal-header">
        <div>
          <h3 style="margin:0;">Doctor Clinic Hours &amp; Slot Template</h3>
          <div style="font-size:0.76rem;color:var(--text-muted);">${esc(cur.clinician_name)} · Open slots sync live across portals</div>
        </div>
        <button type="button" class="icon-btn" id="cal-av-close">✕</button>
      </div>
      <form id="cal-av-form" style="display:flex;flex-direction:column;gap:12px;">
        <div>
          <span style="display:block;font-size:0.78rem;font-weight:700;color:var(--text-secondary);margin-bottom:6px;">Clinic Days</span>
          <div class="flag-chips" id="cal-av-days">
            ${dayLabels.map((lbl, idx) => `<button type="button" class="flag-chip ${wd.has(idx) ? "selected" : ""}" data-wd="${idx}">${lbl}</button>`).join("")}
          </div>
        </div>
        <div style="display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;">
          <label class="ux-field"><span class="ux-field-label">Start Hour (24h)</span><input id="cal-av-start" class="input" type="number" min="6" max="20" value="${cur.start_hour}" required /></label>
          <label class="ux-field"><span class="ux-field-label">End Hour (24h)</span><input id="cal-av-end" class="input" type="number" min="7" max="22" value="${cur.end_hour}" required /></label>
          <label class="ux-field"><span class="ux-field-label">Slot Length</span>
            <select id="cal-av-dur" class="input">
              ${[15, 20, 30, 45, 60].map((m) => `<option value="${m}" ${Number(cur.slot_minutes) === m ? "selected" : ""}>${m} min</option>`).join("")}
            </select>
          </label>
        </div>
        <label class="ux-field"><span class="ux-field-label">Clinic Room / Location</span><input id="cal-av-loc" class="input" required maxlength="140" value="${esc(cur.location)}" /></label>
        <div>
          <span style="display:block;font-size:0.78rem;font-weight:700;color:var(--text-secondary);margin-bottom:6px;">Consultation Modes</span>
          <div class="flag-chips" id="cal-av-modes">
            <button type="button" class="flag-chip ${modes.has("in_person") ? "selected" : ""}" data-cm="in_person">In-Person OPD</button>
            <button type="button" class="flag-chip ${modes.has("telehealth") ? "selected" : ""}" data-cm="telehealth">Video Telehealth</button>
          </div>
        </div>
        <label class="ux-field"><span class="ux-field-label">Blocked Dates (comma-separated YYYY-MM-DD, optional)</span><input id="cal-av-blocked" class="input" value="${esc((cur.blocked_dates || []).join(", "))}" placeholder="e.g. 2026-12-25, 2026-12-28" /></label>
        <button type="submit" class="btn btn-primary btn-full">Save Clinic Slot Template</button>
      </form>
    `;
    backdrop.classList.remove("hidden");
    document.getElementById("cal-av-close").onclick = () => backdrop.classList.add("hidden");
    card.querySelectorAll("#cal-av-days .flag-chip, #cal-av-modes .flag-chip").forEach((b) => {
      b.onclick = () => b.classList.toggle("selected");
    });
    document.getElementById("cal-av-form").onsubmit = async (e) => {
      e.preventDefault();
      const weekdays = Array.from(card.querySelectorAll("#cal-av-days .flag-chip.selected")).map((b) => parseInt(b.dataset.wd, 10));
      const consultation_modes = Array.from(card.querySelectorAll("#cal-av-modes .flag-chip.selected")).map((b) => b.dataset.cm);
      if (!weekdays.length) {
        ns.notify.toast("Select at least one clinic day", "error");
        return;
      }
      if (!consultation_modes.length) {
        ns.notify.toast("Select In-Person or Telehealth", "error");
        return;
      }
      const blocked = (document.getElementById("cal-av-blocked").value || "")
        .split(",")
        .map((x) => x.trim())
        .filter((x) => /^\d{4}-\d{2}-\d{2}$/.test(x));
      try {
        await ns.api.put("/api/clinician/availability", {
          weekdays,
          start_hour: parseInt(document.getElementById("cal-av-start").value, 10),
          end_hour: parseInt(document.getElementById("cal-av-end").value, 10),
          slot_minutes: parseInt(document.getElementById("cal-av-dur").value, 10),
          location: document.getElementById("cal-av-loc").value.trim(),
          consultation_modes,
          blocked_dates: blocked,
        });
        backdrop.classList.add("hidden");
        ns.notify.toast("Clinic schedule updated", "success");
        onSaved?.();
      } catch (err) {
        ns.notify.toast(err.message || "Could not update schedule", "error");
      }
    };
  }

  async function openSlotBookingModal({ circleId, dateStr, clinicians = [], defaultType = "oncologist_visit", onBooked }) {
    const backdrop = document.getElementById("modal-backdrop");
    const card = document.getElementById("modal-card");
    if (!backdrop || !card || !circleId) return;

    const initialDate = dateStr || toDateKey(new Date(Date.now() + 86400000));
    const docOpts = clinicians.length
      ? clinicians.map((c) => `<option value="${esc(c.id)}">${esc(c.display_name)}${c.specialty ? ` (${esc(c.specialty)})` : ""}</option>`).join("")
      : `<option value="">Assigned Care Team Oncologist</option>`;

    card.innerHTML = `
      <div class="modal-header">
        <div>
          <h3 style="margin:0;">Book Doctor Slot &amp; Care Visit</h3>
          <div style="font-size:0.76rem;color:var(--text-muted);">Live open doctor slots with Nadir Days 7–14 safety check</div>
        </div>
        <button type="button" class="icon-btn" id="cal-bk-close">✕</button>
      </div>
      <form id="cal-bk-form" style="display:flex;flex-direction:column;gap:10px;">
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
          <label class="ux-field"><span class="ux-field-label">Oncologist / Clinician</span>
            <select id="cal-bk-doc" class="input">${docOpts}</select>
          </label>
          <label class="ux-field"><span class="ux-field-label">Preferred Date</span>
            <input id="cal-bk-date" class="input" type="date" required value="${esc(ns._calBookDraft?.date || initialDate)}" />
          </label>
          <label class="ux-field"><span class="ux-field-label">Visit Type</span>
            <select id="cal-bk-type" class="input">
              <option value="oncologist_visit" ${(ns._calBookDraft?.type || defaultType) === "oncologist_visit" ? "selected" : ""}>Oncologist Consultation</option>
              <option value="chemo_infusion" ${(ns._calBookDraft?.type || defaultType) === "chemo_infusion" ? "selected" : ""}>Chemotherapy Infusion</option>
              <option value="lab_draw" ${(ns._calBookDraft?.type || defaultType) === "lab_draw" ? "selected" : ""}>Lab Draw (CBC / Renal)</option>
              <option value="imaging_scan" ${(ns._calBookDraft?.type || defaultType) === "imaging_scan" ? "selected" : ""}>Imaging Scan (CT / PET)</option>
              <option value="radiation" ${(ns._calBookDraft?.type || defaultType) === "radiation" ? "selected" : ""}>Radiation Fraction</option>
            </select>
          </label>
          <label class="ux-field"><span class="ux-field-label">Visit Mode</span>
            <select id="cal-bk-mode" class="input">
              <option value="in_person" ${(ns._calBookDraft?.mode || "in_person") === "in_person" ? "selected" : ""}>In-Person Clinic</option>
              <option value="telehealth" ${ns._calBookDraft?.mode === "telehealth" ? "selected" : ""}>Video Telehealth</option>
            </select>
          </label>
        </div>
        <div id="cal-bk-nadir-warn" class="nadir-banner hidden" style="margin:0;"></div>
        <div>
          <span style="display:block;font-size:0.78rem;font-weight:700;color:var(--text-secondary);margin-bottom:5px;">Open Slots (click to pick)</span>
          <div id="cal-bk-slots" class="cal-slot-grid"><div class="muted-state" style="padding:8px;">Loading open slots…</div></div>
          <div id="cal-bk-next-open-host" style="margin-top:6px;"></div>
          <input type="hidden" id="cal-bk-chosen" />
        </div>
        <label id="cal-bk-lab-pair-row" class="toggle-row hidden" style="padding:6px 10px;border-radius:10px;border:1px solid var(--border);background:var(--bg-chat);">
          <span>Auto-schedule <strong>48h Pre-Chemo CBC Lab</strong> (08:30 AM)</span>
          <input id="cal-bk-pair-lab" type="checkbox" checked />
        </label>
        <label class="ux-field"><span class="ux-field-label">Title (optional)</span><input id="cal-bk-title" class="input" maxlength="140" value="${esc(ns._calBookDraft?.title || "")}" placeholder="Auto-filled from visit type if blank" /></label>
        <label class="ux-field"><span class="ux-field-label">Prep Notes (optional)</span><input id="cal-bk-prep" class="input" maxlength="500" value="${esc(ns._calBookDraft?.prep || "")}" placeholder="e.g. Bring Cycle 3 labs / mild fatigue questions" /></label>
        <div id="cal-bk-err" class="ux-inline-err hidden"></div>
        <div id="cal-bk-disabled-hint" class="ux-disabled-hint hidden">Button locked: pick an available time slot above (or jump to the next open day) to enable booking.</div>
        <button type="submit" id="cal-bk-submit" class="btn btn-primary btn-full">Confirm Slot Booking</button>
      </form>
    `;
    backdrop.classList.remove("hidden");
    document.getElementById("cal-bk-close").onclick = () => backdrop.classList.add("hidden");

    const saveCalDraft = () => {
      ns._calBookDraft = {
        date: document.getElementById("cal-bk-date")?.value || "",
        type: document.getElementById("cal-bk-type")?.value || "",
        mode: document.getElementById("cal-bk-mode")?.value || "",
        title: document.getElementById("cal-bk-title")?.value || "",
        prep: document.getElementById("cal-bk-prep")?.value || "",
      };
    };
    ["cal-bk-date", "cal-bk-type", "cal-bk-mode", "cal-bk-title", "cal-bk-prep"].forEach((id) => {
      document.getElementById(id)?.addEventListener("input", saveCalDraft);
      document.getElementById(id)?.addEventListener("change", saveCalDraft);
    });

    const typeSel = document.getElementById("cal-bk-type");
    const pairRow = document.getElementById("cal-bk-lab-pair-row");
    const syncLabToggle = () => pairRow.classList.toggle("hidden", typeSel.value !== "chemo_infusion");
    typeSel.addEventListener("change", syncLabToggle);
    syncLabToggle();

    const syncSubmitLock = () => {
      const hasSlot = Boolean(document.getElementById("cal-bk-chosen")?.value);
      const subBtn = document.getElementById("cal-bk-submit");
      const lockHint = document.getElementById("cal-bk-disabled-hint");
      if (subBtn) subBtn.disabled = !hasSlot;
      if (lockHint) lockHint.classList.toggle("hidden", hasSlot);
    };

    async function findNextOpenDay(fromDateStr, docId) {
      const base = new Date(`${fromDateStr}T00:00:00Z`);
      if (Number.isNaN(base.getTime())) return null;
      const probes = [];
      for (let i = 1; i <= 14; i++) {
        const dt = new Date(base.getTime() + i * 86400000);
        const ymd = dt.toISOString().slice(0, 10);
        const q = new URLSearchParams({ date: ymd });
        if (docId) q.set("clinician_id", docId);
        probes.push(
          ns.api
            .get(`/api/care-circles/${circleId}/calendar/slots?${q.toString()}`)
            .then((arr) => ({ ymd, openCount: (arr || []).filter((s) => s.available).length }))
            .catch(() => ({ ymd, openCount: 0 }))
        );
      }
      const results = await Promise.all(probes);
      return results.find((r) => r.openCount > 0) || null;
    }

    async function loadSlots() {
      const slotsEl = document.getElementById("cal-bk-slots");
      const nextHost = document.getElementById("cal-bk-next-open-host");
      const warnEl = document.getElementById("cal-bk-nadir-warn");
      const chosenEl = document.getElementById("cal-bk-chosen");
      if (!slotsEl) return;
      chosenEl.value = "";
      if (nextHost) nextHost.innerHTML = "";
      syncSubmitLock();
      slotsEl.innerHTML = `<div class="muted-state" style="padding:8px;">Checking doctor slots…</div>`;
      const dStr = document.getElementById("cal-bk-date").value;
      const docId = document.getElementById("cal-bk-doc").value;
      const qs = new URLSearchParams({ date: dStr });
      if (docId) qs.set("clinician_id", docId);
      try {
        const list = await ns.api.get(`/api/care-circles/${circleId}/calendar/slots?${qs.toString()}`);
        const inNadir = list.some((s) => s.in_nadir_warning);
        if (inNadir) {
          warnEl.classList.remove("hidden");
          warnEl.innerHTML = `<strong>Nadir Watch (Days 7–14):</strong> Low-immunity window falls on this date — consider <strong>Video Telehealth</strong> or an early quiet morning slot.`;
        } else {
          warnEl.classList.add("hidden");
        }
        if (!list.length) {
          slotsEl.innerHTML = `<div class="muted-state" style="padding:8px;">No clinic hours configured on this date.</div>`;
        } else {
          slotsEl.innerHTML = list
            .map(
              (s) => `
            <button type="button" class="cal-slot-btn ${s.available ? "" : "is-taken"}" data-iso="${esc(s.start_at)}" ${s.available ? "" : `disabled title="Already booked — pick another green slot"`}>
              <strong>${esc(s.label)} UTC</strong>
              <span>${s.available ? esc(s.clinician_name.split(" ")[0]) : "Booked"}</span>
            </button>`
            )
            .join("");
        }
        const firstOpen = slotsEl.querySelector(".cal-slot-btn:not(:disabled)");
        if (firstOpen) {
          firstOpen.classList.add("selected");
          chosenEl.value = firstOpen.dataset.iso;
          syncSubmitLock();
        } else if (nextHost) {
          syncSubmitLock();
          nextHost.innerHTML = `<div class="muted-state" style="padding:6px 8px;font-size:0.75rem;">Searching next open clinic day…</div>`;
          const nxt = await findNextOpenDay(dStr, docId);
          if (nxt && document.getElementById("cal-bk-next-open-host")) {
            const label = new Date(`${nxt.ymd}T00:00:00Z`).toLocaleDateString([], { weekday: "short", month: "short", day: "numeric", timeZone: "UTC" });
            document.getElementById("cal-bk-next-open-host").innerHTML = `
              <div class="cal-next-open-banner">
                <span>No open slots on ${esc(dStr)}. Next open day: <strong>${esc(label)}</strong> (${nxt.openCount} slot${nxt.openCount > 1 ? "s" : ""})</span>
                <button type="button" id="cal-next-open-btn" class="btn btn-primary" data-date="${esc(nxt.ymd)}" style="min-height:32px;padding:4px 12px;font-size:0.78rem;">Jump to ${esc(label)} &rarr;</button>
              </div>`;
            document.getElementById("cal-next-open-btn")?.addEventListener("click", (ev) => {
              const targetDate = ev.currentTarget.dataset.date;
              const dateInp = document.getElementById("cal-bk-date");
              if (dateInp && targetDate) {
                dateInp.value = targetDate;
                saveCalDraft();
                loadSlots();
              }
            });
          } else if (document.getElementById("cal-bk-next-open-host")) {
            document.getElementById("cal-bk-next-open-host").innerHTML = `<div class="ux-disabled-hint">No open slots in the next 14 days — pick another doctor or custom date.</div>`;
          }
        }
        slotsEl.querySelectorAll(".cal-slot-btn:not(:disabled)").forEach((b) => {
          b.onclick = () => {
            slotsEl.querySelectorAll(".cal-slot-btn").forEach((x) => x.classList.remove("selected"));
            b.classList.add("selected");
            chosenEl.value = b.dataset.iso;
            document.getElementById("cal-bk-err")?.classList.add("hidden");
            syncSubmitLock();
          };
        });
      } catch (err) {
        slotsEl.innerHTML = `<div class="error-banner">${esc(err.message)}</div>`;
      }
    }

    document.getElementById("cal-bk-date").addEventListener("change", loadSlots);
    document.getElementById("cal-bk-doc").addEventListener("change", loadSlots);
    loadSlots();

    document.getElementById("cal-bk-form").onsubmit = async (e) => {
      e.preventDefault();
      const errEl = document.getElementById("cal-bk-err");
      const slotIso = document.getElementById("cal-bk-chosen").value;
      if (!slotIso) {
        if (errEl) {
          errEl.textContent = "Select one green open time slot above (or click Jump to Next Open Day) before confirming.";
          errEl.classList.remove("hidden");
        }
        return;
      }
      errEl?.classList.add("hidden");
      const btn = document.getElementById("cal-bk-submit");
      const runBook = async () => {
        const res = await ns.api.post(`/api/care-circles/${circleId}/calendar/book`, {
          title: document.getElementById("cal-bk-title").value.trim() || null,
          appointment_type: document.getElementById("cal-bk-type").value,
          slot_start_at: slotIso,
          clinician_id: document.getElementById("cal-bk-doc").value || null,
          consultation_mode: document.getElementById("cal-bk-mode").value,
          auto_book_pre_chemo_lab:
            document.getElementById("cal-bk-type").value === "chemo_infusion" &&
            Boolean(document.getElementById("cal-bk-pair-lab")?.checked),
          prep_notes: document.getElementById("cal-bk-prep").value.trim() || null,
        });
        ns._calBookDraft = null;
        backdrop.classList.add("hidden");
        ns.notify.toast(
          res.paired_lab_appointment
            ? "Chemo slot + 48h Pre-Chemo Lab added to calendar"
            : "Calendar slot booked",
          "success"
        );
        onBooked?.(res);
      };
      try {
        if (ns.craft?.withButtonProgress) {
          await ns.craft.withButtonProgress(btn, runBook, { loadingLabel: "Booking…", doneLabel: "Booked" });
        } else {
          await runBook();
        }
      } catch (err) {
        if (errEl) {
          errEl.textContent = err.message || "Could not book slot — try another time.";
          errEl.classList.remove("hidden");
        } else {
          ns.notify.toast(err.message || "Could not book slot", "error");
        }
      }
    };
  }

  async function requestFamilyRide(circleId, appt, onDone) {
    const dayStr = new Date(appt.scheduled_at).toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" });
    const timeStr = new Date(appt.scheduled_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    try {
      await ns.api.post(`/api/care-circles/${circleId}/help-requests`, {
        category: "ride",
        title: `Clinic transport needed · ${dayStr} (${timeStr})`,
        needed_at: appt.scheduled_at,
        notes: `Pickup/Drop at ${appt.location || "Oncology Center"} (requested from Care Calendar).`,
      });
      ns.notify.toast("Ride request posted cleanly to Family Support Calendar", "success");
      onDone?.();
    } catch (err) {
      ns.notify.toast(err.message || "Failed to post ride request", "error");
    }
  }

  async function mount(container, { circleId, mode = "patient", onChanged = null } = {}) {
    if (!container || !circleId) return;
    let st = viewStateByCircle.get(circleId);
    if (!st) {
      const now = new Date();
      st = { monthKey: toMonthKey(now), selectedDate: toDateKey(now), viewType: "month", data: null };
      viewStateByCircle.set(circleId, st);
    }

    container.innerHTML = `<div class="muted-state" style="padding:14px;">Loading Care Calendar…</div>`;

    async function loadAndDraw() {
      try {
        st.data = await ns.api.get(`/api/care-circles/${circleId}/calendar?month=${encodeURIComponent(st.monthKey)}`);
      } catch (err) {
        container.innerHTML = `<div class="error-banner">${esc(err.message)}</div>`;
        return;
      }
      render();
    }

    function render() {
      const cal = st.data;
      if (!cal) return;
      const isFamily = mode === "family" || cal.viewer_role === "family";
      const [y, m] = st.monthKey.split("-").map((x) => parseInt(x, 10));
      const firstOfMonth = new Date(y, m - 1, 1);
      const monthLabel = firstOfMonth.toLocaleDateString([], { month: "long", year: "numeric" });
      const offsetMon = (firstOfMonth.getDay() + 6) % 7;
      const startGrid = new Date(y, m - 1, 1 - offsetMon);
      const todayKey = toDateKey(new Date());

      const eventsByDate = new Map();
      const pushDayItem = (dKey, item) => {
        if (!dKey) return;
        if (!eventsByDate.has(dKey)) eventsByDate.set(dKey, []);
        eventsByDate.get(dKey).push(item);
      };

      if (!isFamily) {
        (cal.events || []).forEach((ev) => {
          if (ev.status === "cancelled") return;
          const dKey = isoDateOf(ev.scheduled_at);
          pushDayItem(dKey, { kind: "appt", ...ev });
          if (ev.appointment_type === "chemo_infusion") {
            const lab48Key = shiftDateKey(dKey, -2);
            pushDayItem(lab48Key, {
              kind: "pre_chemo_lab_48h",
              id: `lab48-${ev.id}`,
              title: `48h Pre-Chemo CBC/RFT Due (before ${ev.title})`,
              appointment_type: "pre_chemo_lab_48h",
              status: "due",
            });
          }
        });
        (cal.lab_deadlines || []).forEach((lo) => {
          pushDayItem(lo.due_date, {
            kind: "lab_order",
            id: lo.id,
            title: lo.title,
            appointment_type: "lab_order",
            status: lo.tracking_stage,
            sample_mode: lo.sample_mode,
          });
        });
        (cal.tumor_boards || []).forEach((tb) => {
          pushDayItem(tb.meeting_date, {
            kind: "tumor_board",
            id: tb.id,
            title: `Tumor Board: ${tb.board_title}`,
            appointment_type: "tumor_board",
            consensus_plan: tb.consensus_plan,
            status: "scheduled",
          });
        });
        (cal.surveillance_items || []).forEach((sv) => {
          pushDayItem(sv.due_date, {
            kind: "surveillance",
            id: sv.id,
            title: `Surveillance: ${sv.title}`,
            appointment_type: "surveillance",
            status: sv.status,
            modality: sv.modality,
          });
        });
      }
      (cal.help_requests || []).forEach((hr) => {
        pushDayItem(hr.date_key, {
          kind: "help_request",
          id: hr.id,
          title: hr.title,
          category: hr.category,
          status: hr.status,
          claimed_by_name: hr.claimed_by_name,
          notes: hr.notes,
          appointment_type: "help_request",
        });
      });

      const cycleWins = isFamily ? [] : cal.cycle_windows || [];
      const dayIndMap = new Map((isFamily ? [] : cal.day_indicators || []).map((d) => [d.date_key, d]));

      const dayMeta = (dKey) => {
        if (isFamily) return { activeNadir: null, anyInf: null, recLab: null, ind: null };
        const activeNadir = cycleWins.find((w) => w.status === "active" && dKey >= w.nadir_start_date && dKey <= w.nadir_end_date);
        const anyInf = cycleWins.find((w) => w.cycle_start_date === dKey || w.next_infusion_date === dKey);
        const recLab = cycleWins.find((w) => w.status === "active" && w.recommended_lab_date === dKey);
        const ind = dayIndMap.get(dKey) || null;
        return { activeNadir, anyInf, recLab, ind };
      };

      let gridDates = [];
      if (st.viewType === "week") {
        const selDt = new Date(`${st.selectedDate}T12:00:00`);
        const wkOff = (selDt.getDay() + 6) % 7;
        const wkStart = new Date(selDt.getFullYear(), selDt.getMonth(), selDt.getDate() - wkOff);
        for (let i = 0; i < 7; i++) {
          gridDates.push(new Date(wkStart.getFullYear(), wkStart.getMonth(), wkStart.getDate() + i));
        }
      } else {
        for (let i = 0; i < 42; i++) {
          gridDates.push(new Date(startGrid.getFullYear(), startGrid.getMonth(), startGrid.getDate() + i));
        }
      }

      const cellsHtml = gridDates.map((cellDate) => {
        const dKey = toDateKey(cellDate);
        const inMonth = cellDate.getMonth() === m - 1;
        const isToday = dKey === todayKey;
        const isSel = dKey === st.selectedDate;
        const { activeNadir, anyInf, recLab, ind } = dayMeta(dKey);
        const dayItems = eventsByDate.get(dKey) || [];
        const maxPills = st.viewType === "week" ? 4 : 2;
        const pills = dayItems
          .slice(0, maxPills)
          .map((it) => {
            const meta = TYPE_META[it.appointment_type] || TYPE_META.other;
            return `<span class="cal-day-pill" style="background:${meta.bg};color:${meta.color};">${esc(it.title)}</span>`;
          })
          .join("");
        const extraTag = dayItems.length > maxPills ? `<span class="cal-more-tag">+${dayItems.length - maxPills} more</span>` : "";
        const indDot =
          ind && (ind.checkin_count || ind.pain_pin_count)
            ? `<span class="cal-ind-dot ${esc(ind.max_triage || "green")}" title="${ind.checkin_count} check-in · ${ind.pain_pin_count} 3D pin(s)"></span>`
            : "";

        return `
          <button type="button" class="cal-cell ${st.viewType === "week" ? "is-week" : ""} ${inMonth || st.viewType === "week" ? "" : "is-outside"} ${isToday ? "is-today" : ""} ${isSel ? "is-selected" : ""} ${activeNadir ? "is-nadir" : ""}" data-date="${dKey}">
            <span class="cal-cell-top">
              <span class="cal-cell-num">${cellDate.getDate()}</span>
              <span style="display:inline-flex;gap:3px;align-items:center;">
                ${indDot}
                ${anyInf ? `<span class="cal-badge-dot chemo" title="Cycle Day 1 / Infusion">C${anyInf.cycle_number}</span>` : ""}
                ${recLab ? `<span class="cal-badge-dot lab" title="48h Pre-Chemo CBC Due">48h</span>` : ""}
              </span>
            </span>
            <div class="cal-cell-pills">${pills}${extraTag}</div>
          </button>
        `;
      });

      const selItems = eventsByDate.get(st.selectedDate) || [];
      const selMeta = dayMeta(st.selectedDate);
      const selPretty = new Date(`${st.selectedDate}T12:00:00`).toLocaleDateString([], {
        weekday: "short",
        month: "short",
        day: "numeric",
      });

      const upcomingFallback = (() => {
        if (selItems.length) return "";
        const upcoming = [];
        for (const [dKey, evs] of Array.from(eventsByDate.entries()).sort((a, b) => a[0].localeCompare(b[0]))) {
          if (dKey === st.selectedDate || !evs.length) continue;
          for (const ev of evs) {
            upcoming.push({ dKey, ev });
            if (upcoming.length >= 4) break;
          }
          if (upcoming.length >= 4) break;
        }
        const emptyHead = `<div class="ux-empty-teach"><strong>${isFamily ? "No support tasks on this date" : `Open day · ${esc(selPretty)}`}</strong><span>${isFamily ? "Pick an upcoming task below or click + Offer Support." : `Click <strong>+ Slot on Day</strong> above to check doctor slots on ${esc(selPretty)}.`}</span></div>`;
        if (!upcoming.length) return emptyHead;
        return `${emptyHead}
          <div style="font-size:0.72rem;font-weight:700;text-transform:uppercase;letter-spacing:0.05em;color:var(--text-muted);margin-top:4px;">Upcoming on Calendar</div>
          ${upcoming
            .map(
              ({ dKey, ev }) => `
            <button type="button" class="med-row cal-jump-day" data-jump-date="${esc(dKey)}" style="text-align:left;cursor:pointer;width:100%;">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
                <strong style="font-size:0.8rem;">${esc(ev.title)}</strong>
                <span class="role-pill" style="flex-shrink:0;">${esc(dKey)}</span>
              </div>
              <span style="font-size:0.73rem;color:var(--text-muted);">${esc((ev.kind || "event").replace(/_/g, " "))} · Click date to view</span>
            </button>`
            )
            .join("")}`;
      })();

      const agendaHtml = selItems.length
        ? selItems
            .map((it) => {
              if (it.kind === "help_request") {
                return `
                  <div class="med-row">
                    <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;">
                      <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                        <span class="role-pill" style="background:rgba(20,184,166,0.16);color:#0f766e;">${esc((it.category || "help").toUpperCase())}</span>
                        <strong>${esc(it.title)}</strong>
                      </div>
                      <span class="triage-badge ${it.status === "completed" ? "green" : it.status === "claimed" ? "green" : "amber"}">${esc(it.status)}</span>
                    </div>
                    ${it.claimed_by_name ? `<div style="font-size:0.75rem;color:var(--text-secondary);">Claimed by <strong>${esc(it.claimed_by_name)}</strong></div>` : ""}
                    <div style="display:flex;gap:5px;flex-wrap:wrap;">
                      ${it.status === "open" ? `<button type="button" class="btn btn-primary cal-help-claim" data-id="${esc(it.id)}" style="min-height:28px;padding:3px 10px;font-size:0.73rem;">Claim Support Slot</button>` : ""}
                      ${it.status === "claimed" ? `<button type="button" class="btn btn-secondary cal-help-done" data-id="${esc(it.id)}" style="min-height:28px;padding:3px 10px;font-size:0.73rem;">Mark Completed</button>` : ""}
                    </div>
                  </div>
                `;
              }
              if (it.kind === "pre_chemo_lab_48h") {
                return `
                  <div class="med-row" style="border-color:rgba(13,148,136,0.32);">
                    <div style="display:flex;justify-content:space-between;gap:6px;align-items:center;">
                      <strong style="color:#0f766e;">${esc(it.title)}</strong>
                      <span class="role-pill" style="background:rgba(13,148,136,0.12);color:#0f766e;">48h Lab Check</span>
                    </div>
                    <div style="font-size:0.75rem;color:var(--text-secondary);">Complete CBC + Creatinine/LFT 48 hours before infusion${ns.medical?.isDemoMode?.() ? "." : " for smooth Pre-Chemo Clearance."}</div>
                  </div>
                `;
              }
              if (it.kind === "lab_order") {
                return `
                  <div class="med-row">
                    <div style="display:flex;justify-content:space-between;gap:6px;align-items:center;flex-wrap:wrap;">
                      <strong>${esc(it.title)}</strong>
                      <span class="triage-badge ${it.status === "report_ready" ? "green" : "amber"}">${esc(String(it.status || "ordered").replace(/_/g, " "))}</span>
                    </div>
                    <div style="font-size:0.74rem;color:var(--text-muted);">Collection: ${esc(String(it.sample_mode || "hospital_lab").replace(/_/g, " "))}</div>
                  </div>
                `;
              }
              if (it.kind === "tumor_board") {
                return `
                  <div class="med-row" style="border-color:rgba(36,59,66,0.28);">
                    <div style="display:flex;justify-content:space-between;gap:6px;align-items:center;">
                      <strong style="color:#243b42;">${esc(it.title)}</strong>
                      <span class="role-pill" style="background:#eaf4f7;color:#243b42;">Tumor Board</span>
                    </div>
                    <div style="font-size:0.76rem;color:var(--text-secondary);">${esc(it.consensus_plan || "")}</div>
                  </div>
                `;
              }
              if (it.kind === "surveillance") {
                return `
                  <div class="med-row">
                    <div style="display:flex;justify-content:space-between;gap:6px;align-items:center;">
                      <strong>${esc(it.title)}</strong>
                      <span class="role-pill">${esc(it.modality)}</span>
                    </div>
                  </div>
                `;
              }
              const meta = TYPE_META[it.appointment_type] || TYPE_META.other;
              const timeStr = new Date(it.scheduled_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
              return `
                <div class="med-row">
                  <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;">
                    <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                      <span class="role-pill" style="background:${meta.bg};color:${meta.color};font-weight:700;">${esc(meta.label)}</span>
                      <strong>${esc(it.title)}</strong>
                      ${it.queue_token ? `<span class="ops-token-badge sm">#${esc(it.queue_token)}</span>` : ""}
                    </div>
                    ${it.status === "completed" ? `<span class="triage-badge green">${esc(it.status)}</span>` : it.status === "requested" || it.status === "rescheduled" ? `<span class="triage-badge amber">${esc(it.status)}</span>` : `<span class="badge-pill">${esc(it.status)}</span>`}
                  </div>
                  <div style="font-size:0.77rem;color:var(--text-secondary);">
                    <strong>${esc(timeStr)}</strong>${it.consultation_mode === "telehealth" ? " · Video Telehealth" : ""}${it.location ? ` · ${esc(it.location)}` : ""}${it.doctor_name ? ` · ${esc(it.doctor_name)}` : ""}
                  </div>
                  ${it.prep_notes ? `<div style="font-size:0.74rem;color:var(--text-muted);">${esc(it.prep_notes)}</div>` : ""}
                  <div style="display:flex;gap:5px;flex-wrap:wrap;margin-top:2px;">
                    <button type="button" class="btn btn-secondary cal-ics-btn" data-id="${esc(it.id)}" style="min-height:28px;padding:3px 9px;font-size:0.73rem;">📅 .ics Invite</button>
                    ${
                      mode === "patient" && it.consultation_mode !== "telehealth" && it.status !== "completed"
                        ? `<button type="button" class="btn btn-secondary cal-ride-btn" data-id="${esc(it.id)}" style="min-height:28px;padding:3px 9px;font-size:0.73rem;">🚗 Ask Family Ride</button>`
                        : ""
                    }
                    ${
                      mode === "admin" && !it.queue_token && it.status !== "completed"
                        ? `<button type="button" class="btn btn-primary cal-admin-token-btn" data-id="${esc(it.id)}" style="min-height:28px;padding:3px 9px;font-size:0.73rem;">Confirm &amp; Issue Token</button>`
                        : ""
                    }
                    ${
                      mode !== "family" && it.status !== "completed"
                        ? `<button type="button" class="btn btn-secondary cal-resched-btn" data-id="${esc(it.id)}" style="min-height:28px;padding:3px 9px;font-size:0.73rem;">Reschedule</button>`
                        : ""
                    }
                  </div>
                </div>
              `;
            })
            .join("")
        : upcomingFallback;

      container.innerHTML = `
        <div class="cal-toolbar">
          <div class="cal-month-nav">
            <button type="button" class="btn btn-secondary cal-prev-month" style="min-height:32px;padding:4px 10px;" aria-label="Previous">${st.viewType === "week" ? "‹ Wk" : "‹"}</button>
            <strong class="cal-month-title">${esc(monthLabel)}</strong>
            <button type="button" class="btn btn-secondary cal-next-month" style="min-height:32px;padding:4px 10px;" aria-label="Next">${st.viewType === "week" ? "Wk ›" : "›"}</button>
            <button type="button" class="btn btn-secondary cal-today-btn" style="min-height:32px;padding:4px 10px;font-size:0.76rem;">${esc(t("cal_today"))}</button>
            <div class="checkin-mode-tabs" role="tablist" aria-label="Calendar grid mode">
              <button type="button" class="checkin-mode-tab cal-grid-mode ${st.viewType === "month" ? "active" : ""}" data-gv="month">${esc(t("cal_month"))}</button>
              <button type="button" class="checkin-mode-tab cal-grid-mode ${st.viewType === "week" ? "active" : ""}" data-gv="week">${esc(t("cal_week"))}</button>
            </div>
          </div>
          <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
            ${!isFamily ? `<button type="button" class="btn btn-secondary cal-sync-ics-btn" style="min-height:32px;padding:4px 10px;font-size:0.76rem;">${esc(t("cal_sync_ics"))}</button>` : ""}
            ${mode === "clinician" ? `<button type="button" class="btn btn-secondary cal-set-hours-btn" style="min-height:32px;padding:4px 10px;font-size:0.76rem;">⚙ Clinic Hours</button>` : ""}
            ${!isFamily ? `<button type="button" class="btn btn-primary cal-book-slot-btn craft-magnetic" style="min-height:32px;padding:4px 12px;font-size:0.76rem;">${esc(t("cal_book_slot"))}</button>` : ""}
          </div>
        </div>
        ${
          isFamily
            ? `<div class="cal-legend"><span><i style="background:#0f766e;"></i>Family Rides, Meals &amp; Errands (Clinical Records Strictly Hidden)</span></div>`
            : `<div class="cal-legend">
                <span><i style="background:#0d9488;"></i>Chemo / Doctor</span>
                <span><i style="background:#d97706;"></i>Nadir Days 7–14</span>
                <span><i style="background:#0f766e;"></i>48h Pre-Chemo Lab</span>
                <span><i style="background:#243b42;"></i>Tumor Board / Scan</span>
              </div>`
        }
        <div class="cal-shell">
          <div class="cal-month-wrap">
            <div class="cal-weekdays">${WEEKDAYS_MON.map((w) => `<span>${w}</span>`).join("")}</div>
            <div class="cal-grid">${cellsHtml.join("")}</div>
          </div>
          <div class="cal-agenda-pane">
            <div class="cal-agenda-head">
              <strong>${isFamily ? "Support Tasks" : "Agenda"} · ${esc(selPretty)}</strong>
              ${
                !isFamily
                  ? `<button type="button" class="btn btn-secondary cal-book-day-btn" style="min-height:28px;padding:3px 9px;font-size:0.73rem;">${esc(t("cal_slot_day"))}</button>`
                  : `<button type="button" class="btn btn-secondary cal-fam-offer-btn" style="min-height:28px;padding:3px 9px;font-size:0.73rem;">${esc(t("cal_offer_support"))}</button>`
              }
            </div>
            ${
              selMeta.activeNadir
                ? `<div class="nadir-banner" style="margin:0;"><strong>Nadir Low-Immunity Window (Days 7–14 · ${esc(selMeta.activeNadir.regimen_name)}):</strong> Prefer quiet morning hours or Telehealth; call clinic if temp &ge; 38.0°C.</div>`
                : ""
            }
            ${
              selMeta.recLab
                ? `<div class="nadir-banner" style="margin:0;background:rgba(13,148,136,0.08);border-color:rgba(13,148,136,0.3);color:#0f766e;"><strong>48h Pre-Chemo CBC/RFT Window:</strong> Complete bloodwork before ${esc(selMeta.recLab.regimen_name)}.</div>`
                : ""
            }
            ${
              selMeta.ind && (selMeta.ind.checkin_count || selMeta.ind.pain_pin_count)
                ? `<div style="font-size:0.75rem;padding:6px 9px;border-radius:9px;background:var(--bg-chat);border:1px solid var(--border);color:var(--text-secondary);"><strong>Daily Log Activity:</strong> ${selMeta.ind.checkin_count} symptom check-in(s) · ${selMeta.ind.pain_pin_count} 3D Body Map pin(s)${selMeta.ind.max_triage ? ` · Max triage: <strong>${esc(selMeta.ind.max_triage.toUpperCase())}</strong>` : ""}</div>`
                : ""
            }
            <div class="cal-agenda-list">${agendaHtml}</div>
          </div>
        </div>
      `;

      container.querySelector(".cal-prev-month")?.addEventListener("click", () => {
        if (st.viewType === "week") {
          st.selectedDate = shiftDateKey(st.selectedDate, -7);
          st.monthKey = st.selectedDate.slice(0, 7);
        } else {
          st.monthKey = shiftMonth(st.monthKey, -1);
          st.selectedDate = `${st.monthKey}-01`;
        }
        loadAndDraw();
      });
      container.querySelector(".cal-next-month")?.addEventListener("click", () => {
        if (st.viewType === "week") {
          st.selectedDate = shiftDateKey(st.selectedDate, 7);
          st.monthKey = st.selectedDate.slice(0, 7);
        } else {
          st.monthKey = shiftMonth(st.monthKey, 1);
          st.selectedDate = `${st.monthKey}-01`;
        }
        loadAndDraw();
      });
      container.querySelector(".cal-today-btn")?.addEventListener("click", () => {
        const now = new Date();
        st.monthKey = toMonthKey(now);
        st.selectedDate = toDateKey(now);
        loadAndDraw();
      });
      const calModeBar = container.querySelector(".cal-month-nav .checkin-mode-tabs");
      const calModeAct = calModeBar?.querySelector(".cal-grid-mode.active");
      if (calModeBar && calModeAct && ns.craft?.animateSegPill) {
        requestAnimationFrame(() => ns.craft.animateSegPill(calModeBar, calModeAct, `cal-grid-${circleId}`));
      }
      container.querySelectorAll(".cal-grid-mode").forEach((b) => {
        b.addEventListener("click", () => {
          st.viewType = b.dataset.gv;
          render();
        });
      });
      container.querySelectorAll(".cal-cell").forEach((c) => {
        c.addEventListener("click", () => {
          st.selectedDate = c.dataset.date;
          render();
          const ag = container.querySelector(".cal-agenda-list");
          if (ag) ns.craft?.flashChange?.(ag);
        });
      });
      container.querySelector(".cal-sync-ics-btn")?.addEventListener("click", () => downloadCircleIcs(circleId));
      container.querySelector(".cal-set-hours-btn")?.addEventListener("click", () => {
        openAvailabilityModal(() => {
          loadAndDraw();
          onChanged?.();
        });
      });
      const triggerBook = () => {
        openSlotBookingModal({
          circleId,
          dateStr: st.selectedDate,
          clinicians: cal.clinicians || [],
          onBooked: () => {
            loadAndDraw();
            onChanged?.();
          },
        });
      };
      container.querySelector(".cal-book-slot-btn")?.addEventListener("click", triggerBook);
      container.querySelector(".cal-book-day-btn")?.addEventListener("click", triggerBook);
      container.querySelectorAll(".cal-ics-btn").forEach((b) => {
        b.addEventListener("click", () => downloadIcs(b.dataset.id));
      });
      container.querySelectorAll(".cal-ride-btn").forEach((b) => {
        b.addEventListener("click", () => {
          const item = (cal.events || []).find((x) => x.id === b.dataset.id);
          if (item) requestFamilyRide(circleId, item, () => loadAndDraw());
        });
      });
      container.querySelectorAll(".cal-jump-day").forEach((b) => {
        b.addEventListener("click", () => {
          if (b.dataset.jumpDate) {
            st.selectedDate = b.dataset.jumpDate;
            render();
          }
        });
      });

      container.querySelectorAll(".cal-resched-btn").forEach((b) => {
        b.addEventListener("click", () => {
          if (ns.ops?.openRescheduleModal) {
            ns.ops.openRescheduleModal(b.dataset.id, () => {
              loadAndDraw();
              onChanged?.();
            });
          }
        });
      });
      container.querySelectorAll(".cal-admin-token-btn").forEach((b) => {
        b.addEventListener("click", async () => {
          try {
            await ns.api.patch(`/api/appointments/${b.dataset.id}/queue`, { queue_stage: "checked_in" });
            ns.notify.toast("Confirmed & OPD/Chair Token issued", "success");
            loadAndDraw();
            onChanged?.();
          } catch (err) {
            ns.notify.toast(err.message || "Failed to issue token", "error");
          }
        });
      });
      container.querySelectorAll(".cal-help-claim").forEach((b) => {
        b.addEventListener("click", async () => {
          try {
            await ns.api.post(`/api/help-requests/${b.dataset.id}/claim`, {});
            ns.notify.toast("Support slot claimed — thank you!", "success");
            loadAndDraw();
            onChanged?.();
          } catch (err) {
            ns.notify.toast(err.message || "Could not claim task", "error");
          }
        });
      });
      container.querySelectorAll(".cal-help-done").forEach((b) => {
        b.addEventListener("click", async () => {
          try {
            await ns.api.post(`/api/help-requests/${b.dataset.id}/complete`, {});
            ns.notify.toast("Support slot marked completed", "success");
            loadAndDraw();
            onChanged?.();
          } catch (err) {
            ns.notify.toast(err.message || "Could not complete task", "error");
          }
        });
      });
      container.querySelector(".cal-fam-offer-btn")?.addEventListener("click", async () => {
        const titleEl = document.getElementById("fam-help-title");
        if (titleEl) {
          titleEl.value = `Support available on ${st.selectedDate}`;
          titleEl.focus();
          return;
        }
        try {
          await ns.api.post(`/api/care-circles/${circleId}/help-requests`, {
            category: "errand",
            title: `Help offer for ${selPretty}`,
            needed_at: new Date(`${st.selectedDate}T10:00:00`).toISOString(),
          });
          ns.notify.toast("Support slot added", "success");
          loadAndDraw();
          onChanged?.();
        } catch (err) {
          ns.notify.toast(err.message, "error");
        }
      });
      ns.craft?.bindMagneticButtons?.(container);
    }

    await loadAndDraw();
  }

  async function renderClinicianScheduleBanner(container, { onSelectCircle } = {}) {
    if (!container) return;
    const todayIso = toDateKey(new Date());
    let rows = [];
    try {
      rows = await ns.api.get(`/api/clinician/calendar?date=${encodeURIComponent(todayIso)}`);
    } catch (_) {
      return;
    }
    const isDemo = Boolean(ns.medical?.isDemoMode?.());
    const clrBadge = (st) => {
      if (isDemo || !st) return "";
      if (st === "cleared") return `<span class="triage-badge green">Cleared</span>`;
      if (st === "deferred") return `<span class="triage-badge red">Hold</span>`;
      return `<span class="triage-badge amber">Pending Labs</span>`;
    };
    container.innerHTML = `
      <div class="hud-card" style="padding:12px 16px;">
        <div class="hud-card-header" style="margin-bottom:6px;flex-wrap:wrap;">
          <div>
            <h3 class="hud-card-title">Upcoming Oncology Schedule${isDemo ? "" : " &amp; Clearance"} (${esc(todayIso)} + 30d)</h3>
            <div style="font-size:0.74rem;color:var(--text-muted);">${rows.length} visit(s) &amp; Tumor Board date(s) across your patients</div>
          </div>
          <div style="display:flex;gap:6px;flex-wrap:wrap;">
            <button type="button" id="clin-sched-hours-btn" class="btn btn-secondary" style="min-height:30px;padding:4px 10px;font-size:0.76rem;">⚙ Set Clinic Hours</button>
          </div>
        </div>
        ${
          rows.length
            ? `<div class="cal-sched-grid">
                ${rows
                  .map((r) => {
                    const dt = new Date(r.scheduled_at);
                    const dStr = dt.toLocaleDateString([], { month: "short", day: "numeric" });
                    const t = dt.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
                    return `
                      <button type="button" class="cal-sched-pill clin-sched-pick" data-cid="${esc(r.care_circle_id)}">
                        <div style="display:flex;align-items:center;gap:5px;flex-wrap:wrap;">
                          <strong>${esc(dStr)} · ${esc(t)}</strong>
                          <span>${esc(r.patient_name)}</span>
                          ${r.kind === "tumor_board" ? `<span class="badge-pill" style="background:#eaf4f7;color:#243b42;">Board</span>` : clrBadge(r.clearance_status)}
                          ${r.in_nadir_window ? `<span class="badge-pill" style="background:#fef3c7;color:#92400e;">Nadir</span>` : ""}
                        </div>
                        <span style="font-size:0.72rem;color:var(--text-muted);">${esc(r.title)}${r.queue_token ? ` · #${esc(r.queue_token)}` : ""}</span>
                      </button>
                    `;
                  })
                  .join("")}
              </div>`
            : `<div style="font-size:0.78rem;color:var(--text-muted);">No upcoming clinic/chemo slots booked yet. Configure your clinic hours or book slots inside any patient chart below.</div>`
        }
      </div>
    `;
    document.getElementById("clin-sched-hours-btn")?.addEventListener("click", () => {
      openAvailabilityModal(() => renderClinicianScheduleBanner(container, { onSelectCircle }));
    });
    container.querySelectorAll(".clin-sched-pick").forEach((b) => {
      b.addEventListener("click", () => onSelectCircle?.(b.dataset.cid));
    });
  }

  ns.calendar = {
    mount,
    openSlotBookingModal,
    openAvailabilityModal,
    renderClinicianScheduleBanner,
    downloadIcs,
    downloadCircleIcs,
  };
})(window.LanApp);
