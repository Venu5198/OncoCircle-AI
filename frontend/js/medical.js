/* OncoCircle AI 2.0 — 4-Space Medical Care Controller (Today & Activity, Care Rooms, Vault & ER, Neuropathy Dictation) */
window.LanApp = window.LanApp || {};

(function (ns) {
  let circles = [];
  let activeCircleId = null;
  let activeSpace = "today"; // "today" | "chat" | "vault"
  let hudState = {
    cycles: [],
    symptoms: [],
    meds: [],
    reports: [],
    alerts: [],
    activitySummary: null,
    questionPack: null,
    erCard: null,
    visitSummary: null,
    helpRequests: [],
    appointments: [],
    labOrders: [],
    prescriptions: [],
    discharges: [],
    timeline: [],
    tumorBoards: [],
    digitalTwin: null,
    billingOverview: null,
    photos: [],
    surveillance: [],
    painPins: [],
    restricted: { symptoms: false, meds: false, reports: false, visit: false },
  };
  let activeSosAlert = null;
  let hospitalEmergencyPhone = null;
  let demoMode = false;
  let portalInfoLoaded = false;

  async function ensureHospitalPhoneLoaded() {
    if (portalInfoLoaded) return hospitalEmergencyPhone;
    portalInfoLoaded = true;
    try {
      const info = await ns.api.get("/api/auth/portal-info");
      const raw = String(info?.hospital_emergency_phone || "").trim();
      hospitalEmergencyPhone = raw || null;
      demoMode = Boolean(info?.demo_mode);
    } catch (_) {
      hospitalEmergencyPhone = null;
    }
    return hospitalEmergencyPhone;
  }

  function isDemoMode() {
    return Boolean(demoMode);
  }

  function renderHospitalCallHtml(role) {
    const isStaff = role === "clinician" || role === "hospital_admin";
    if (hospitalEmergencyPhone) {
      const telHref = hospitalEmergencyPhone.replace(/[^+\d]/g, "");
      if (telHref) {
        return `<a href="tel:${ns.api.escapeHtml(telHref)}" class="btn btn-primary" style="min-height:32px;padding:4px 10px;text-decoration:none;background:#ffffff;color:#b91c1c;border:1px solid #fecaca;">📞 Call Clinic (${ns.api.escapeHtml(hospitalEmergencyPhone)})</a>`;
      }
    }
    return `<span style="font-size:0.75rem;font-weight:700;padding:4px 8px;border-radius:6px;background:rgba(255,255,255,0.18);color:#fff;">${
      isStaff
        ? "Emergency phone not configured (set HOSPITAL_EMERGENCY_PHONE)"
        : "Hospital emergency number not configured — contact your clinic directly"
    }</span>`;
  }
  let speechRec = null;
  let vaultFilter = "all";
  let vaultSubTab = "reports";
  let vaultQuery = "";
  let apptViewMode = "calendar"; // "calendar" | "list"
  let selectedReportIds = new Set();
  let pendingScrollTargetId = null;
  let todayAsyncMounts = [];
  const fullCheckinDrafts = {};
  const t = (k) => (ns.i18n ? ns.i18n.t(k) : k);

  function activeCircle() {
    return circles.find((c) => c.id === activeCircleId) || circles[0] || null;
  }

  function circlePerms(circle) {
    const me = ns.chat.getCurrentUser();
    const isPatient = Boolean(me && circle && me.id === circle.patient_id);
    const isClinician = Boolean(me && circle && (circle.clinicians || []).some((u) => u.id === me.id));
    const isCaregiver = Boolean(me && circle && (circle.caregivers || []).some((u) => u.id === me.id));
    return {
      me,
      isPatient,
      isClinician,
      isCaregiver,
      canEditMedicalMeta: isPatient || isClinician,
      canUpdateStatus: isPatient || isCaregiver,
      canManageTeam: isPatient || isClinician,
    };
  }

  const BIOMARKER_TIPS = {
    WBC: "White blood cells fight infection. Low WBC means extra caution around crowds & fevers.",
    ANC: "Neutrophils protect against bacterial infection. Below 1.5 requires close fever monitoring.",
    Hemoglobin: "Oxygen-carrying protein in red blood cells. Low levels can cause fatigue or shortness of breath.",
    Platelets: "Help blood clot. Low platelets mean watch for unusual bruising or bleeding.",
    Creatinine: "Kidney function marker monitored to keep infusion dosing safe.",
  };

  const SPRING_CHECK_SVG =
    '<svg class="spring-check-svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="M5 12.5l4.5 4.5L19 7"/></svg>';

  let checkinMode = "full"; // "full" | "guided"
  let guidedStep = 0;
  const guidedValues = {
    temp: "",
    sleep: "",
    water: "250",
    energy: "6",
    pain: "1",
    nausea: "0",
    neuro: "0",
    nutrition: "full_meal",
    flags: [],
    notes: "",
  };

  function highlightClinicalPhrases(rawText) {
    const escaped = ns.api.escapeHtml(rawText || "");
    return escaped.replace(
      /(\b\d+(?:\.\d+)?\s*(?:°C|°F|mg\/dL|g\/dL|U\/L|x10\^9\/L|×10\^9\/L|ml|mg|%)(?![A-Za-z\/])|\bDays?\s*\d+[–-]\d+\b|\bCall\s+(?:your\s+)?(?:oncology\s+)?(?:clinic|doctor|ER|emergency)\b|\bfever\b|\bNadir\b)/gi,
      '<span class="key-wash">$1</span>'
    );
  }

  function getOnboardState(circleOrId) {
    const id = typeof circleOrId === "string" ? circleOrId : circleOrId?.id;
    const c = typeof circleOrId === "object" && circleOrId ? circleOrId : circles.find((x) => x.id === id);
    if (c && (typeof c.onboarding_dismissed === "boolean" || Array.isArray(c.onboarding_completed_keys))) {
      const manual = {};
      (c.onboarding_completed_keys || []).forEach((k) => {
        manual[k] = true;
      });
      return { dismissed: Boolean(c.onboarding_dismissed), manual };
    }
    try {
      const raw = localStorage.getItem(`oncocircle_onboard_${id}`);
      return raw ? JSON.parse(raw) : { dismissed: false, manual: {} };
    } catch (_) {
      return { dismissed: false, manual: {} };
    }
  }

  function saveOnboardState(circleOrId, state) {
    const id = typeof circleOrId === "string" ? circleOrId : circleOrId?.id;
    const c = typeof circleOrId === "object" && circleOrId ? circleOrId : circles.find((x) => x.id === id);
    const completedKeys = Object.keys(state.manual || {}).filter((k) => state.manual[k]);
    if (c) {
      c.onboarding_dismissed = Boolean(state.dismissed);
      c.onboarding_completed_keys = completedKeys;
    }
    try {
      localStorage.setItem(`oncocircle_onboard_${id}`, JSON.stringify(state));
    } catch (_) {}
    if (id) {
      ns.api
        .patch(`/api/care-circles/${id}/onboarding`, {
          onboarding_dismissed: Boolean(state.dismissed),
          onboarding_completed_keys: completedKeys,
        })
        .catch(() => {});
    }
  }

  function buildOnboardSteps(circle) {
    const ob = getOnboardState(circle);
    return [
      {
        key: "profile",
        title: "Confirm Care & ER Profile",
        desc: "Set diagnosis & emergency contact for one-tap ER readiness.",
        actionLabel: "Edit ER Info ↗",
        done: Boolean(circle.cancer_type) || Boolean(ob.manual?.profile),
      },
      {
        key: "cycle",
        title: "Add Chemo / Treatment Cycle",
        desc: "Unlock Day 7–14 Nadir low-immunity watch & hydration goals.",
        actionLabel: "+ Cycle ↗",
        done: hudState.cycles.length > 0 || Boolean(ob.manual?.cycle),
      },
      {
        key: "team",
        title: "Invite Caregiver or Clinician",
        desc: "Share read consent & proxy posting with people you trust.",
        actionLabel: "Team & Consent ↗",
        done: circle.caregivers.length + circle.clinicians.length > 0 || Boolean(ob.manual?.team),
      },
      {
        key: "checkin",
        title: "Complete 1-Min Check-In",
        desc: "Log energy, pain & temperature for calm automated safety.",
        actionLabel: "Guided Check-In ↗",
        done: hudState.symptoms.length > 0 || Boolean(ob.manual?.checkin),
      },
    ];
  }

  function buildFeaturePayloads(circle) {
    const escName = circle.patient?.display_name || "Patient";
    const sum = hudState.activitySummary;
    const cyc = hudState.cycles.find((x) => x.status === "active") || hudState.cycles[0];
    const conv = ns.chat.getActiveConversation();
    const convId = conv ? conv.id : circle.clinical_conversation_id || circle.primary_conversation_id || null;

    const hasMissedMed = (hudState.alerts || []).some(
      (a) => a.source_type === "missed_med" || /missed/i.test(a.title || "")
    );
    const payloads = {
      onboarding: {
        convId,
        markdown: `OncoCircle Care Setup (${escName})\n- Cancer Type: ${circle.cancer_type || "Not set"}\n- Active Cycles: ${hudState.cycles.length}\n- Team Members: ${circle.caregivers.length} Caregiver(s), ${circle.clinicians.length} Clinician(s)\n- Check-Ins Logged: ${hudState.symptoms.length}`,
        prompt: `Review my Care Circle progress for ${escName} (${circle.cancer_type || "oncology care"}) — celebrate what's already set up, encourage me, and guide me calmly on the most helpful next step.`,
      },
      activity: {
        convId,
        markdown: `Daily Activity & Hydration (${escName})\n- Water Today: ${sum?.water_ml_today || 0} / ${sum?.water_goal_ml || 2000} ml (${sum?.water_pct || 0}%)\n- Movement: ${sum?.steps_today || 0} steps, ${sum?.movement_minutes_today || 0}m\n- Sleep: ${sum?.sleep_hours_latest ?? "—"} hrs · Energy: ${sum?.energy_score_latest ?? "—"}/10\n- Nutrition: ${(sum?.nutrition_latest || "Not logged").replace(/_/g, " ")}`,
        prompt: `Check my hydration (${sum?.water_ml_today || 0}/${sum?.water_goal_ml || 2000} ml), sleep (${sum?.sleep_hours_latest ?? "not logged"} hrs), and activity progress today — motivate me on what's going well and give calm doctor-style tips for the rest of today.`,
      },
      cycle: {
        convId,
        markdown: cyc
          ? `Treatment Cycle (${cyc.regimen_name})\n- Modality: ${cyc.modality}\n- Cycle ${cyc.cycle_number}/${cyc.total_cycles}, Day ${cyc.cycle_day} of ${cyc.cycle_length_days}\n- Phase: ${sum?.cycle_phase?.phase_label || "Active"}\n- Guidance: ${sum?.cycle_phase?.guidance || "Monitor temperature and hydration."}`
          : `Treatment Cycle\nNo active cycle configured yet.`,
        prompt: cyc
          ? `I'm on Cycle ${cyc.cycle_number} Day ${cyc.cycle_day} of ${cyc.regimen_name}. Encourage me on my progress so far, explain simply what my body is doing during this phase, and tell me the clear safety warning signs to watch for.`
          : `Explain how adding my chemo or radiation cycle in OncoCircle protects me during Days 7–14 low immunity, and help me get set up.`,
      },
      triage: {
        convId,
        markdown: hudState.alerts.length
          ? hudState.alerts.map((a) => `- [${a.severity.toUpperCase()}] ${a.title}: ${a.details || ""}`).join("\n")
          : "Triage & SOS Queue: No open red or amber alerts.",
        prompt: hudState.alerts.length
          ? hasMissedMed
            ? `I missed a scheduled dose (${hudState.alerts.map((a) => a.title).join("; ")}). Guide me like a caring oncology doctor: explain what warning signs to watch out for (and not to double up without checking), encourage me using my progress today, and offer to schedule a daily reminder so I don't miss it next time.`
            : `Look at my active alert (${hudState.alerts.map((a) => `${a.severity}: ${a.title}`).join("; ")}). Give me clear safety warnings on what to watch out for right now, acknowledge my progress today, and guide me step-by-step on what to do next.`
          : `All my monitored signs look calm right now — encourage me on my tracking progress and remind me briefly which warning signs need urgent attention.`,
      },
      checkin: {
        convId,
        markdown: `Latest Check-In (${PACK_LABELS[hudState.questionPack?.pack_key] || "General Care"})\n- Recent Check-Ins Logged: ${hudState.symptoms.length}`,
        prompt: `Look at my recent symptom check-ins and overall progress today like a caring doctor — reassure me, highlight any warning signs to watch for, and suggest calm comfort steps.`,
      },
      meds: {
        convId,
        markdown: `Today's Medications\n${hudState.meds.map((m) => `- ${m.name} (${m.dosage}) · ${m.taken_today ? "Taken" : "Pending"} · ${(m.schedule_times || []).join(", ")}`).join("\n") || "No medications configured yet."}`,
        prompt: `Check my medications and progress today — if any dose is missed or pending, give me clear safety warnings, celebrate what I've completed, and offer to schedule daily reminders so I stay on track.`,
      },
      er: {
        convId,
        markdown: hudState.erCard
          ? `ONCOLOGY ER CARD\n- Patient: ${hudState.erCard.patient_name}\n- Diagnosis: ${hudState.erCard.cancer_type || "Not set"} ${hudState.erCard.stage || ""}\n- Cycle: ${hudState.erCard.cycle_status}\n- Allergies: ${hudState.erCard.allergies.join(", ") || "None"}\n- Meds: ${hudState.erCard.active_medications.join("; ") || "None"}\n- ${hudState.erCard.precaution_note}`
          : `ONCOLOGY ER CARD (${escName})`,
        prompt: `Review my Oncology ER Card details like an ER doctor and tell me clearly if anything important is missing before an emergency visit.`,
      },
      visit: {
        convId,
        markdown: hudState.visitSummary?.printable_markdown || `28-Day Visit Summary\nNo visit data loaded yet.`,
        prompt: `Review my 28-day symptom, hydration, and medication progress — encourage me on my consistency and turn key trends into clear takeaways and 4 questions for my oncologist.`,
      },
      chat: {
        convId,
        markdown: conv ? `Care Room: ${ns.chat.getConversationTitle(conv)}\n- Type: ${conv.room_type || conv.type}\n- Status Banner: ${circle.status_broadcast || "None"}` : "Care Room",
        prompt: `Look over the recent updates in this Care Room, reassure me, and suggest a warm reply if needed.`,
      },
      appointments: {
        convId,
        markdown: hudState.appointments.length
          ? `Oncology Appointments\n${hudState.appointments.map((a) => `- [${a.status.toUpperCase()}] ${a.title} (${new Date(a.scheduled_at).toLocaleString()})${a.location ? ` · ${a.location}` : ""}${a.doctor_name ? ` · ${a.doctor_name}` : ""}`).join("\n")}`
          : "Oncology Appointments: None scheduled yet.",
        prompt: hudState.appointments.length
          ? `Look at my upcoming oncology appointments and tell me simply how to prepare comfortably — and offer to set a reminder beforehand.`
          : `Encourage me on keeping track of my care and suggest what to prepare before my next oncology visit.`,
      },
    };

    (hudState.reports || []).filter(isActiveReport).forEach((r) => {
      const bioLine = (r.biomarkers || []).map((b) => `${b.name}: ${b.value} ${b.unit} (${b.flag})`).join(", ");
      payloads[`report:${r.id}`] = {
        convId,
        markdown: `Lab Report: ${r.title}\n- Category: ${r.category}\n- Biomarkers: ${bioLine || "None extracted"}\n- Summary: ${r.ai_plain_summary || ""}\n- Note: ${r.disclaimer || ""}`,
        prompt: `Explain this lab report ("${r.title}") like a calm, caring oncology doctor — tell me what looks reassuring, what needs watching, and what signs to flag:\nBiomarkers: ${bioLine || "none"}\nSummary: ${r.ai_plain_summary || ""}`,
      };
    });

    return payloads;
  }

  function renderOnboardingCard(circle) {
    if (!circlePerms(circle).isPatient) return "";
    const ob = getOnboardState(circle);
    if (ob.dismissed) return "";
    const steps = buildOnboardSteps(circle);
    const doneCount = steps.filter((s) => s.done).length;
    const pct = Math.round((doneCount / steps.length) * 100);
    if (doneCount === steps.length && !ob.expandedDone) {
      return `
      <div class="hud-card onboard-done-bar" aria-label="Care Circle Setup Complete">
        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
          <span class="triage-badge green">Setup Complete · ${doneCount} of ${steps.length} done</span>
          <span style="font-size:0.78rem;color:var(--text-secondary);">Daily safety check-ins, meds, team &amp; vault ready.</span>
        </div>
        <div style="display:flex;gap:6px;align-items:center;">
          <button type="button" id="onboard-expand-btn" class="btn btn-secondary" style="min-height:28px;padding:3px 9px;font-size:0.74rem;">Review Steps</button>
          <button type="button" id="onboard-dismiss-btn" class="btn btn-secondary" style="min-height:28px;padding:3px 9px;font-size:0.74rem;">Dismiss</button>
        </div>
      </div>`;
    }
    return `
      <article class="hud-card onboard-card" aria-label="Care Circle Setup Checklist">
        <div class="hud-card-header">
          <div>
            <h3 class="hud-card-title">Get Set Up · Your Care Circle Checklist</h3>
            <div style="font-size:0.78rem;color:var(--text-muted);margin-top:2px;">Four calm steps that take under 5 minutes and make daily safety &amp; ER visits effortless.</div>
          </div>
          <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
            <button type="button" id="onboard-dismiss-btn" class="btn btn-secondary" style="min-height:28px;padding:3px 9px;font-size:0.74rem;">Hide</button>
          </div>
        </div>
        <div class="onboard-progress-row">
          <div class="craft-stepper" role="progressbar" aria-valuenow="${pct}" aria-valuemin="0" aria-valuemax="100" aria-label="Care Circle setup progress">
            ${steps
              .map((s, idx) => {
                const isCurr = !s.done && steps.slice(0, idx).every((x) => x.done);
                const node = `<span class="craft-step-node ${s.done ? "done" : isCurr ? "current" : ""}" title="${ns.api.escapeHtml(s.title)}">${s.done ? "✓" : idx + 1}</span>`;
                const line =
                  idx < steps.length - 1
                    ? `<span class="craft-step-line ${s.done ? "done" : ""}"><span class="craft-step-line-fill"></span></span>`
                    : "";
                return node + line;
              })
              .join("")}
          </div>
          <span style="font-size:0.76rem;font-weight:700;color:var(--text-secondary);white-space:nowrap;">${doneCount} of ${steps.length} done</span>
        </div>
        <div class="onboard-list">
          ${steps
            .map(
              (s) => `
            <div class="onboard-row ${s.done ? "done" : ""}">
              <div style="display:flex;align-items:flex-start;gap:9px;min-width:0;">
                <button type="button" class="onboard-check" data-ob-check="${s.key}" aria-label="Mark ${ns.api.escapeHtml(s.title)} complete">${s.done ? "✓" : ""}</button>
                <div style="min-width:0;">
                  <div style="font-size:0.84rem;font-weight:700;color:var(--text-primary);">${ns.api.escapeHtml(s.title)}</div>
                  <div style="font-size:0.74rem;color:var(--text-muted);">${ns.api.escapeHtml(s.desc)}</div>
                </div>
              </div>
              <button type="button" class="btn btn-secondary ob-action-btn" data-ob-action="${s.key}" style="min-height:28px;padding:3px 9px;font-size:0.73rem;white-space:nowrap;">${ns.api.escapeHtml(s.actionLabel)}</button>
            </div>`
            )
            .join("")}
        </div>
      </article>
    `;
  }

  function updatePillGlider() {
    const nav = document.getElementById("nav-segmented");
    const glider = document.getElementById("nav-pill-glider");
    const activeBtn = nav ? nav.querySelector(".mode-btn.active") : null;
    if (!nav || !glider || !activeBtn || !activeBtn.offsetWidth) return;
    if (ns.craft?.animateTabGlider) {
      ns.craft.animateTabGlider(nav, glider, activeBtn);
      return;
    }
    nav.classList.add("has-glider");
    glider.style.width = `${activeBtn.offsetWidth}px`;
    glider.style.transform = `translate3d(${activeBtn.offsetLeft}px, 0, 0)`;
  }

  const SPACE_ORDER = { admin: 0, clinician: 1, today: 2, chat: 3, vault: 4 };

  function setMode(mode) {
    const prevSpace = activeSpace;
    activeSpace =
      mode === "chat"
        ? "chat"
        : mode === "vault"
          ? "vault"
          : mode === "clinician"
            ? "clinician"
            : mode === "admin"
              ? "admin"
              : "today";
    const slideDir = (SPACE_ORDER[activeSpace] ?? 2) - (SPACE_ORDER[prevSpace] ?? 2);
    const hudEl = document.getElementById("medical-hud-view");
    const chatEl = document.getElementById("chat-active");
    const emptyEl = document.getElementById("empty-chat");
    const adminBtn = document.getElementById("mode-admin-btn");
    const clinBtn = document.getElementById("mode-clinician-btn");
    const hudBtn = document.getElementById("mode-hud-btn");
    const chatBtn = document.getElementById("mode-chat-btn");
    const vaultBtn = document.getElementById("mode-vault-btn");
    const shell = document.getElementById("app-shell");

    const isHud = activeSpace !== "chat";
    if (adminBtn) adminBtn.classList.toggle("active", activeSpace === "admin");
    if (clinBtn) clinBtn.classList.toggle("active", activeSpace === "clinician");
    if (hudBtn) hudBtn.classList.toggle("active", activeSpace === "today");
    if (chatBtn) chatBtn.classList.toggle("active", activeSpace === "chat");
    if (vaultBtn) vaultBtn.classList.toggle("active", activeSpace === "vault");
    if (shell) shell.classList.toggle("hud-mode", isHud);
    requestAnimationFrame(updatePillGlider);

    if (isHud) {
      if (hudEl) {
        hudEl.classList.remove("hidden");
        hudEl.scrollTop = 0;
        if (prevSpace !== activeSpace) {
          ns.craft?.requestStagger?.("hud");
        }
        if (slideDir !== 0 && ns.craft?.animateSlideDirection) {
          ns.craft.animateSlideDirection(hudEl, slideDir);
        }
      }
      if (chatEl) chatEl.classList.add("hidden");
      if (emptyEl) emptyEl.classList.add("hidden");
      if (shell) shell.classList.add("mobile-chat-open");
      refreshHud({ stagger: prevSpace !== activeSpace });
    } else {
      if (hudEl) hudEl.classList.add("hidden");
      let conv = ns.chat.getActiveConversation();
      if (!conv && ns.chat.getConversations) {
        const activeC = circles.find((c) => c.id === activeCircleId) || circles[0] || null;
        const prefId = activeC?.clinical_conversation_id || activeC?.primary_conversation_id;
        const list = ns.chat.getConversations() || [];
        const fallbackId = (prefId && list.some((c) => c.id === prefId) ? prefId : list[0]?.id) || null;
        if (fallbackId && ns.chat.selectConversation) {
          ns.chat.selectConversation(fallbackId);
          conv = list.find((c) => c.id === fallbackId) || null;
        }
      }
      if (conv && chatEl) {
        chatEl.classList.remove("hidden");
        if (slideDir !== 0 && ns.craft?.animateSlideDirection) {
          ns.craft.animateSlideDirection(chatEl, slideDir);
        }
        if (emptyEl) emptyEl.classList.add("hidden");
        syncChatRoomChrome(conv);
      } else {
        if (shell) shell.classList.remove("mobile-chat-open");
        if (emptyEl) emptyEl.classList.remove("hidden");
      }
      if (prevSpace !== activeSpace) {
        ns.craft?.staggerEntrance?.(document.getElementById("conversation-list"), {
          selector: ".conv-item",
          force: true,
        });
      }
    }
  }

  async function refreshHud(opts = {}) {
    const hudEl = document.getElementById("medical-hud-view");
    if (!hudEl) return;
    const isBgRefresh = Boolean(opts && opts.background);
    const isInitialLoad = !hudEl.querySelector(".hud-container, .clin-desk, .clin-shell, .admin-desk");
    if (isBgRefresh) {
      ns.craft?.clearStagger?.("hud");
    } else if (isInitialLoad || opts.stagger) {
      ns.craft?.requestStagger?.("hud");
    }
    const prevScrollTop = isInitialLoad ? 0 : hudEl.scrollTop;
    const prevWinY = isInitialLoad ? 0 : window.scrollY;
    const restoreScroll = () => {
      if (isInitialLoad) return;
      requestAnimationFrame(() => {
        if (hudEl) hudEl.scrollTop = prevScrollTop;
        if (prevWinY) window.scrollTo(0, prevWinY);
      });
    };
    const finishScroll = async () => {
      if (pendingScrollTargetId) {
        const targetId = pendingScrollTargetId;
        pendingScrollTargetId = null;
        if (todayAsyncMounts.length) {
          await Promise.allSettled(todayAsyncMounts);
        }
        requestAnimationFrame(() => {
          requestAnimationFrame(() => {
            const targetEl = document.getElementById(targetId);
            if (targetEl) targetEl.scrollIntoView({ behavior: "smooth", block: "center" });
          });
        });
        return;
      }
      restoreScroll();
    };
    if (isInitialLoad && ns.craft?.renderSkeletonHud) {
      const skVar = activeSpace === "admin" ? "admin" : activeSpace === "clinician" ? "clinician" : "patient";
      ns.craft.renderSkeletonHud(hudEl, skVar);
    }
    if (activeSpace === "admin" && ns.admin) {
      await ns.admin.loadWorkspace(activeCircleId, { background: isBgRefresh });
      if (isInitialLoad && ns.craft?.markSkeletonHandoff) {
        ns.craft.markSkeletonHandoff(hudEl.querySelector(".admin-desk"));
      }
      restoreScroll();
      return;
    }
    if (activeSpace === "clinician" && ns.clinician) {
      try {
        circles = await ns.api.get("/api/care-circles/me");
        hudState.alerts = await ns.api.get("/api/triage-alerts?only_open=true").catch(() => []);
        renderSosBanner();
      } catch (_) {}
      await ns.clinician.loadWorkspace(activeCircleId, { background: isBgRefresh });
      if (isInitialLoad && ns.craft?.markSkeletonHandoff) {
        ns.craft.markSkeletonHandoff(hudEl.querySelector(".clin-shell, .clin-desk"));
      }
      finishScroll();
      return;
    }
    try {
      circles = await ns.api.get("/api/care-circles/me");
    } catch (err) {
      hudEl.innerHTML = `<div class="error-banner">${ns.api.escapeHtml(err.message)}</div>`;
      return;
    }

    if (!circles.length) {
      const me = ns.chat.getCurrentUser();
      hudEl.innerHTML = `
        <div class="hud-container">
          <div class="hud-card" style="max-width:560px;margin:20px auto;">
            <div class="hud-card-header">
              <h3 class="hud-card-title">Welcome to OncoCircle AI (${ns.api.escapeHtml(me?.role || "member")})</h3>
            </div>
            <p style="margin:0;color:var(--text-secondary);">No patient Care Circle is linked yet. Initialize a Care Circle or ask a patient/clinician to link you.</p>
            <button type="button" id="create-first-circle-btn" class="btn btn-primary">Initialize Care Circle</button>
          </div>
        </div>
      `;
      document.getElementById("create-first-circle-btn")?.addEventListener("click", async () => {
        try {
          const c = await ns.api.post("/api/care-circles", {});
          circles = [c];
          activeCircleId = c.id;
          refreshHud();
        } catch (err) {
          ns.notify.toast(err.message, "error");
        }
      });
      return;
    }

    if (!activeCircleId || !circles.some((c) => c.id === activeCircleId)) {
      activeCircleId = circles[0].id;
    }
    const c = activeCircle();
    const me = ns.chat.getCurrentUser();
    const restricted = { symptoms: false, meds: false, reports: false, visit: false };
    if (me?.role === "family") {
      const helpRequests = await safeGet(`/api/care-circles/${c.id}/help-requests`, []);
      hudState = { ...hudState, helpRequests, alerts: [], restricted };
      syncChatRoomChrome(ns.chat.getActiveConversation());
      renderFamilyHud(c);
      if (!isBgRefresh) {
        ns.craft?.staggerEntrance?.(hudEl, { key: "hud", selector: ".hud-bento-grid > .hud-card, .hud-card" });
      }
      if (isInitialLoad && ns.craft?.markSkeletonHandoff) {
        ns.craft.markSkeletonHandoff(hudEl.querySelector(".hud-container"));
      }
      return;
    }
    async function safeGet(url, fallback, restrictKey = null) {
      try {
        return await ns.api.get(url);
      } catch (err) {
        if (restrictKey && err && err.status === 403) {
          restricted[restrictKey] = true;
        }
        return fallback;
      }
    }

    const [cycles, symptoms, meds, reports, alerts, activitySummary, questionPack, erCard, visitSummary, helpRequests, appointments, liveQueueBoard, labOrders, digitalTwin, prescriptions, discharges, timeline, tumorBoards, billingOverview, photos, surveillance, painPins] =
      await Promise.all([
        safeGet(`/api/care-circles/${c.id}/cycles`, []),
        safeGet(`/api/care-circles/${c.id}/symptoms?limit=14`, [], "symptoms"),
        safeGet(`/api/care-circles/${c.id}/medications`, [], "meds"),
        safeGet(`/api/care-circles/${c.id}/reports`, [], "reports"),
        safeGet("/api/triage-alerts?only_open=true", []),
        safeGet(`/api/care-circles/${c.id}/activities/summary`, null),
        safeGet(`/api/care-circles/${c.id}/question-pack`, null),
        activeSpace === "vault" ? safeGet(`/api/care-circles/${c.id}/er-card`, null) : Promise.resolve(null),
        activeSpace === "vault" ? safeGet(`/api/care-circles/${c.id}/visit-summary?days=28`, null, "visit") : Promise.resolve(null),
        safeGet(`/api/care-circles/${c.id}/help-requests`, []),
        safeGet(`/api/care-circles/${c.id}/appointments`, []),
        safeGet("/api/queue/live", null),
        safeGet(`/api/care-circles/${c.id}/lab-bookings`, []),
        safeGet(`/api/care-circles/${c.id}/digital-twin`, null),
        activeSpace === "vault" ? safeGet(`/api/care-circles/${c.id}/prescriptions`, [], "meds") : Promise.resolve([]),
        activeSpace === "vault" ? safeGet(`/api/care-circles/${c.id}/discharge-summaries`, [], "reports") : Promise.resolve([]),
        activeSpace === "vault" ? safeGet(`/api/care-circles/${c.id}/timeline`, [], "reports") : Promise.resolve([]),
        activeSpace === "vault" ? safeGet(`/api/care-circles/${c.id}/tumor-board`, [], "reports") : Promise.resolve([]),
        activeSpace === "vault" ? safeGet(`/api/care-circles/${c.id}/billing`, null) : Promise.resolve(null),
        activeSpace === "vault" ? safeGet(`/api/care-circles/${c.id}/photos`, []) : Promise.resolve([]),
        activeSpace === "vault" ? safeGet(`/api/care-circles/${c.id}/surveillance`, []) : Promise.resolve([]),
        safeGet(`/api/care-circles/${c.id}/pain-pins`, []),
      ]);

    hudState = { cycles, symptoms, meds, reports, alerts, activitySummary, questionPack, erCard, visitSummary, helpRequests, appointments, liveQueueBoard, labOrders, digitalTwin, prescriptions, discharges, timeline, tumorBoards, billingOverview, photos, surveillance, painPins, restricted };
    renderSosBanner();
    syncChatRoomChrome(ns.chat.getActiveConversation());
    if (activeSpace === "vault") renderVaultHud(c);
    else if (activeSpace === "today") renderTodayHud(c);
    if (!isBgRefresh) {
      ns.craft?.staggerEntrance?.(hudEl, {
        key: "hud",
        selector: ".hud-bento-grid > .hud-card, .ops-tl-list > .ops-tl-item",
      });
    }
    ns.craft?.animateCounters?.(hudEl);
    ns.craft?.bindMagneticButtons?.(hudEl);
    finishScroll();
    if (isInitialLoad && ns.craft?.markSkeletonHandoff) {
      ns.craft.markSkeletonHandoff(hudEl.querySelector(".hud-container"));
    }
  }

  function renderFamilyHud(circle) {
    const hudEl = document.getElementById("medical-hud-view");
    if (!hudEl) return;
    const esc = ns.api.escapeHtml;
    const patName = circle.patient?.display_name || "Patient";
    const items = hudState.helpRequests || [];
    hudEl.innerHTML = `
      <div class="hud-container">
        <section class="patient-context-bar" aria-label="Family support summary">
          <div>
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
              <span style="font-size:1.05rem;font-weight:800;">${esc(t("fam_supporting"))} ${esc(patName)}</span>
              <span class="role-pill">FAMILY &amp; FRIENDS SUPPORT</span>
            </div>
            <div style="font-size:0.82rem;color:var(--text-secondary);margin-top:4px;">
              <strong>${esc(t("fam_status_lbl"))}</strong> ${esc(circle.status_broadcast || "No pinned status update right now — send a warm note in Family Room.")}
            </div>
          </div>
          <div style="display:flex;gap:8px;flex-wrap:wrap;">
            <button type="button" id="fam-open-room-btn" class="btn btn-primary" style="min-height:36px;">${esc(t("fam_open_room"))}</button>
          </div>
        </section>

        <div class="hud-bento-grid">
          <article class="hud-card bento-span-12">
            <div class="hud-card-header" style="flex-wrap:wrap;">
              <div>
                <h3 class="hud-card-title">${esc(t("fam_cal_title"))}</h3>
                <div style="font-size:0.76rem;color:var(--text-muted);">${esc(t("fam_privacy_note"))}</div>
              </div>
              <span class="role-pill">${esc(t("fam_privacy_badge"))}</span>
            </div>
            <div id="fam-cal-host"></div>
          </article>

          <article class="hud-card bento-span-7">
            <div class="hud-card-header">
              <div>
                <h3 class="hud-card-title">${esc(t("fam_help_board"))}</h3>
                <div style="font-size:0.78rem;color:var(--text-muted);">Claim practical errands (rides, meals, groceries). Clinical chats and lab files stay strictly private to ${esc(patName)}'s medical team.</div>
              </div>
              <span class="role-pill">${items.filter((h) => h.status === "open").length} Open</span>
            </div>
            <div class="editorial-portal-banner editorial-portal-banner-wide">
              <img src="/static/images/ui/family_help_banner.webp" alt="Family care support tasks: rides, meals, and groceries" width="640" height="380" loading="lazy" decoding="async" onerror="this.parentElement.style.display='none'" />
            </div>
            <form id="fam-help-form" style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:4px;">
              <input id="fam-help-title" class="input" required placeholder="${esc(t("fam_offer_placeholder"))}" style="flex:1 1 200px;min-width:0;" />
              <select id="fam-help-cat" class="input" style="flex:0 0 auto;width:auto;min-width:110px;">
                <option value="ride">Ride</option>
                <option value="meal">Meal</option>
                <option value="groceries">Groceries</option>
                <option value="errand">Errand</option>
              </select>
              <button type="submit" class="btn btn-primary">${esc(t("fam_post_btn"))}</button>
            </form>
            <div style="display:flex;flex-direction:column;gap:8px;">
              ${
                items.length
                  ? items
                      .map(
                        (h) => `
                      <div class="med-row">
                        <div>
                          <strong>${esc(h.title)}</strong>
                          <div style="font-size:0.76rem;color:var(--text-muted);">${esc(h.category)} · Posted by ${esc(h.created_by_name)}${h.claimed_by_name ? ` · Claimed by ${esc(h.claimed_by_name)}` : ""}</div>
                        </div>
                        <div style="display:flex;gap:6px;align-items:center;">
                          <span class="role-pill">${esc(h.status)}</span>
                          ${h.status === "open" ? `<button type="button" class="btn btn-primary fam-claim-btn" data-id="${h.id}" style="min-height:30px;padding:4px 10px;font-size:0.76rem;">${esc(t("fam_claim_task"))}</button>` : ""}
                        </div>
                      </div>`
                      )
                      .join("")
                  : `<div class="ux-empty-teach"><strong>No help requests open right now</strong><span>Use the bar above to volunteer a meal drop-off, ride to treatment, or grocery run.</span></div>`
              }
            </div>
          </article>

          <article class="hud-card bento-span-5">
            <div class="hud-card-header">
              <h3 class="hud-card-title">${esc(t("fam_how_works"))}</h3>
              <span class="role-pill">${esc(t("fam_privacy_badge"))}</span>
            </div>
            <div class="med-row">
              <strong>${esc(t("fam_ways_title"))}</strong>
              <div style="font-size:0.8rem;color:var(--text-secondary);line-height:1.45;">
                ${esc(t("fam_ways_body"))}
              </div>
            </div>
            <div class="ux-empty-teach">
              <strong>${esc(t("fam_isolation_title"))}</strong>
              <span>${esc(t("fam_isolation_body"))}</span>
            </div>
          </article>
        </div>
      </div>
    `;

    document.getElementById("fam-open-room-btn")?.addEventListener("click", () => {
      setMode("chat");
      if (circle.family_conversation_id) {
        ns.chat.selectConversation(circle.family_conversation_id);
      }
    });
    document.getElementById("fam-help-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        await ns.api.post(`/api/care-circles/${circle.id}/help-requests`, {
          title: document.getElementById("fam-help-title").value.trim(),
          category: document.getElementById("fam-help-cat").value,
        });
        ns.notify.toast("Support item posted", "success");
        refreshHud();
      } catch (err) {
        ns.notify.toast(err.message, "error");
      }
    });
    hudEl.querySelectorAll(".fam-claim-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          ns.craft?.spawnParticleBurst?.(btn);
          await ns.api.post(`/api/help-requests/${btn.dataset.id}/claim`, {});
          ns.notify.toast("Task claimed — thank you!", "success");
          refreshHud();
        } catch (err) {
          ns.notify.toast(err.message, "error");
        }
      });
    });

    const famCalHost = document.getElementById("fam-cal-host");
    if (famCalHost && ns.calendar) {
      ns.calendar.mount(famCalHost, {
        circleId: circle.id,
        mode: "family",
        onChanged: () => refreshHud(),
      });
    }
  }

  const PACK_LABELS = {
    solid_tumor: "Solid Tumor",
    gi_oral: "GI & Oral",
    hematologic: "Blood / Hematologic",
    lung: "Lung Care",
    general: "General Care",
  };

  function clearResolvedAlert(alertId) {
    if (alertId) {
      hudState.alerts = (hudState.alerts || []).map((a) =>
        a.id === alertId ? { ...a, status: "resolved" } : a
      );
      if (activeSosAlert && activeSosAlert.id === alertId) {
        activeSosAlert = null;
      }
    } else {
      activeSosAlert = null;
    }
    renderSosBanner();
  }

  function renderSosBanner() {
    const banner = document.getElementById("sos-live-banner");
    const txt = document.getElementById("sos-banner-text");
    const ackBtn = document.getElementById("sos-banner-ack-btn");
    const resBtn = document.getElementById("sos-banner-resolve-btn");
    const phoneSlot = document.getElementById("sos-banner-phone-slot");
    if (!banner || !txt) return;
    const openUrgent =
      (hudState.alerts || []).find((a) => a.severity === "red" && a.status !== "resolved") ||
      (activeSosAlert && activeSosAlert.status !== "resolved" ? activeSosAlert : null);
    if (!openUrgent || openUrgent.status === "resolved") {
      activeSosAlert = null;
      banner.classList.add("hidden");
      return;
    }
    activeSosAlert = openUrgent;
    txt.innerHTML = `<strong>${ns.api.escapeHtml(openUrgent.title)}</strong> — ${ns.api.escapeHtml(openUrgent.details || "Immediate attention requested")} <em>(${ns.api.escapeHtml(openUrgent.status)})</em>`;
    if (ackBtn) ackBtn.classList.toggle("hidden", openUrgent.status !== "open");
    const meRole = ns.chat?.getCurrentUser?.()?.role || "patient";
    if (resBtn) resBtn.classList.toggle("hidden", openUrgent.severity === "red" && meRole !== "clinician");
    if (phoneSlot) phoneSlot.innerHTML = renderHospitalCallHtml(meRole);
    banner.classList.remove("hidden");
    if (!portalInfoLoaded) {
      ensureHospitalPhoneLoaded().then(() => {
        if (activeSosAlert && phoneSlot) phoneSlot.innerHTML = renderHospitalCallHtml(meRole);
      });
    }
  }

  function renderHydrationRing(summary) {
    const ml = summary?.water_ml_today || 0;
    const goal = summary?.water_goal_ml || 2000;
    const pct = summary?.water_pct || 0;
    const r = 34;
    const circ = 2 * Math.PI * r;
    const dash = ((100 - pct) / 100) * circ;
    return `
      <div class="cycle-ring-wrap">
        <svg width="84" height="84" viewBox="0 0 84 84" style="flex-shrink:0;">
          <circle cx="42" cy="42" r="${r}" fill="none" stroke="var(--border)" stroke-width="7"/>
          <circle class="craft-ring-arc" data-ring-circ="${circ.toFixed(1)}" cx="42" cy="42" r="${r}" fill="none" stroke="var(--accent)" stroke-width="7"
            stroke-linecap="round" stroke-dasharray="${circ.toFixed(1)}" stroke-dashoffset="${dash.toFixed(1)}"
            transform="rotate(-90 42 42)"/>
          <text class="hyd-pct-txt" x="42" y="39" text-anchor="middle" fill="var(--text-primary)" font-size="13" font-weight="700" data-count-to="${pct}" data-count-suffix="%" data-count-key="hyd-pct">${pct}%</text>
          <text class="hyd-ml-txt" x="42" y="53" text-anchor="middle" fill="var(--text-muted)" font-size="9" data-count-to="${ml}" data-count-suffix=" ml" data-count-key="hyd-ml">${ml} ml</text>
        </svg>
        <div style="display:flex;flex-direction:column;gap:6px;flex:1;">
          <div class="hyd-summary-line" style="font-size:0.84rem;font-weight:700;">${ml} / ${goal} ml Daily Water</div>
          <div style="display:flex;gap:6px;flex-wrap:wrap;">
            <button type="button" class="btn btn-primary btn-tactile quick-water-hud" data-ml="250">+250 ml</button>
            <button type="button" class="btn btn-secondary btn-tactile quick-water-hud" data-ml="500">+500 ml</button>
          </div>
        </div>
      </div>
    `;
  }

  function renderCycleRing(cycle, phase) {
    if (!cycle) {
      return `<div class="ux-empty-teach"><strong>No active treatment cycle yet</strong><span>Click <strong>+ Cycle</strong> above to track cycle days, daily hydration goals, and Days 7–14 Nadir low-immunity watch.</span></div>`;
    }
    const pct = Math.min(100, Math.round((cycle.cycle_day / Math.max(1, cycle.cycle_length_days)) * 100));
    const r = 34;
    const circ = 2 * Math.PI * r;
    const dash = ((100 - pct) / 100) * circ;
    return `
      <div class="cycle-ring-wrap">
        <svg width="84" height="84" viewBox="0 0 84 84" style="flex-shrink:0;">
          <circle cx="42" cy="42" r="${r}" fill="none" stroke="var(--border)" stroke-width="7"/>
          <circle class="craft-ring-arc" cx="42" cy="42" r="${r}" fill="none" stroke="var(--accent)" stroke-width="7"
            stroke-linecap="round" stroke-dasharray="${circ.toFixed(1)}" stroke-dashoffset="${dash.toFixed(1)}"
            transform="rotate(-90 42 42)"/>
          <text x="42" y="39" text-anchor="middle" fill="var(--text-primary)" font-size="13" font-weight="700" data-count-to="${cycle.cycle_day}" data-count-prefix="Day " data-count-key="cyc-day">Day ${cycle.cycle_day}</text>
          <text x="42" y="53" text-anchor="middle" fill="var(--text-muted)" font-size="10">of ${cycle.cycle_length_days}</text>
        </svg>
        <div style="display:flex;flex-direction:column;gap:4px;">
          <div style="font-weight:700;">${ns.api.escapeHtml(cycle.regimen_name)}</div>
          <div style="font-size:0.8rem;color:var(--text-secondary);">
            <span class="role-pill">${ns.api.escapeHtml(cycle.modality)}</span> Cycle ${cycle.cycle_number}/${cycle.total_cycles}
          </div>
          ${phase?.phase_label ? `<div style="font-size:0.77rem;color:var(--accent);font-weight:600;">${ns.api.escapeHtml(phase.phase_label)}</div>` : ""}
        </div>
      </div>
      ${phase?.is_nadir_window ? `<div class="nadir-banner"><strong>Low-Immunity Watch (Days 7–14):</strong> ${highlightClinicalPhrases(phase.guidance)}</div>` : phase?.guidance ? `<div style="font-size:0.78rem;color:var(--text-secondary);">${highlightClinicalPhrases(phase.guidance)}</div>` : ""}
    `;
  }

  function renderHudHeader(circle) {
    const p = circlePerms(circle);
    const me = p.me;
    const esc = ns.api.escapeHtml;
    const latestSym = hudState.symptoms[0] || null;
    const hasRedAlert = (hudState.alerts || []).some((a) => (a.severity || "").toLowerCase() === "red" && a.status !== "resolved");
    const hasAmberAlert = (hudState.alerts || []).some((a) => (a.severity || "").toLowerCase() === "amber" && a.status !== "resolved");
    const twinFlag = (hudState.digitalTwin?.clearance_flag || "").toLowerCase();
    const triageClass = hasRedAlert || latestSym?.triage_level === "red"
      ? "red"
      : hasAmberAlert || twinFlag === "hold" || twinFlag === "review" || latestSym?.triage_level === "amber"
        ? "amber"
        : "green";
    const patientName = circle.patient?.display_name || "Patient";
    const activeCycle = (hudState.cycles || []).find((x) => x.status === "active") || (hudState.cycles || [])[0] || null;
    const cycleBadgeHtml = activeCycle
      ? `<span class="badge-pill hud-ctx-cycle">Cycle ${activeCycle.cycle_number} · Day ${activeCycle.cycle_day}/${activeCycle.cycle_length_days}</span>`
      : `<span class="badge-pill hud-ctx-cycle">Active Care</span>`;
    const circleOptions = circles
      .map((c) => `<option value="${c.id}" ${c.id === circle.id ? "selected" : ""}>Patient: ${esc(c.patient?.display_name || "Patient")}${c.cancer_type ? ` — ${esc(c.cancer_type)}` : ""}</option>`)
      .join("");

    return `
      <div class="hud-topbar patient-context-bar">
        <div style="display:flex;align-items:center;gap:12px;">
          ${ns.api.avatarHtml(patientName, circle.patient?.avatar, "md")}
          <div>
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
              <strong style="font-size:1.12rem;letter-spacing:-0.02em;">${p.isPatient ? esc(patientName) : `Caring for: ${esc(patientName)}`}</strong>
              <span class="role-pill">Patient</span>
              ${cycleBadgeHtml}
              ${!p.isPatient ? `<span class="role-pill" style="background:var(--accent-soft);color:var(--accent);border-color:transparent;">Viewing as ${esc(me?.role || "member")}</span>` : ""}
              <span class="triage-badge ${triageClass}">Triage · ${esc(triageClass)}</span>
            </div>
            <div class="hud-ctx-sub" style="font-size:0.8rem;color:var(--text-muted);margin-top:3px;">
              ${circle.cancer_type
                ? `${esc(circle.cancer_type)}${circle.stage ? ` · ${esc(circle.stage)}` : ""}`
                : (!p.isPatient && !p.canEditMedicalMeta && !circle.consent_settings?.caregiver_diagnosis
                    ? "Diagnosis private (patient choice)"
                    : "Active Oncology Care Circle")}
              · ${circle.caregivers.length} Caregiver(s), ${circle.clinicians.length} Clinician(s)
              ${circle.status_broadcast ? ` · Status: <em>"${esc(circle.status_broadcast)}"</em>` : ""}
            </div>
          </div>
        </div>
        <div class="hud-ctx-actions" style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
          ${circles.length > 1 ? `<select id="hud-circle-select" class="input" style="width:auto;padding:6px 10px;font-size:0.82rem;">${circleOptions}</select>` : ""}
          ${p.isPatient && getOnboardState(circle).dismissed ? `<button type="button" id="onboard-restore-btn" class="btn btn-secondary hud-ctx-secondary hud-ctx-action-btn">Setup Guide</button>` : ""}
          ${p.canUpdateStatus ? `<button type="button" id="hud-status-btn" class="btn btn-secondary hud-ctx-secondary hud-ctx-action-btn">${esc(t("status_btn"))}</button>` : ""}
          <button type="button" id="hud-team-btn" class="btn btn-secondary hud-ctx-secondary hud-ctx-action-btn">${esc(t("team_btn"))}</button>
          <button type="button" id="hud-open-chat-btn" class="btn btn-primary hud-ctx-action-btn">${esc(t("open_chat_btn"))}</button>
          <button type="button" id="hud-ctx-sos-btn" class="sos-btn hud-ctx-sos" title="Emergency Oncology SOS">SOS</button>
        </div>
      </div>
    `;
  }

  function renderGuidedCheckin(cancerQuestions) {
    const esc = ns.api.escapeHtml;
    const g = guidedValues;
    const segs = [0, 1, 2, 3].map((i) => `<span class="story-seg ${i < guidedStep ? "done" : i === guidedStep ? "active" : ""}"></span>`).join("");
    let body = "";
    if (guidedStep === 0) {
      body = `
        <div style="font-weight:700;font-size:0.9rem;">Step 1 of 4 · Temperature, Sleep &amp; Fluids</div>
        <div style="font-size:0.78rem;color:var(--text-muted);">Any temperature at or above <span class="key-wash">38.0°C</span> triggers immediate care alerts.</div>
        <div class="vitals-grid">
          <div><label for="g-temp" style="font-size:0.74rem;color:var(--text-muted);">${esc(t("temp_lbl"))}</label><input id="g-temp" class="input" type="number" step="0.1" min="33" max="43" value="${esc(g.temp)}" placeholder="36.8" /></div>
          <div><label for="g-sleep" style="font-size:0.74rem;color:var(--text-muted);">${esc(t("sleep_lbl"))}</label><input id="g-sleep" class="input" type="number" step="0.5" min="0" max="24" value="${esc(g.sleep)}" placeholder="7.5" /></div>
          <div><label for="g-water" style="font-size:0.74rem;color:var(--text-muted);">${esc(t("fluids_lbl"))}</label><input id="g-water" class="input" type="number" min="0" max="3000" value="${esc(g.water)}" /></div>
        </div>
      `;
    } else if (guidedStep === 1) {
      body = `
        <div style="font-weight:700;font-size:0.9rem;">Step 2 of 4 · How Your Body Feels Today</div>
        <div style="font-size:0.78rem;color:var(--text-muted);">Slide calmly — there is no rush.</div>
        <label class="slider-row"><span>${esc(t("energy_lbl"))}</span><input id="g-energy" type="range" min="1" max="10" value="${esc(g.energy)}" /><strong id="g-energy-v">${esc(g.energy)}</strong></label>
        <label class="slider-row"><span>${esc(t("pain_lbl"))}</span><input id="g-pain" type="range" min="0" max="10" value="${esc(g.pain)}" /><strong id="g-pain-v">${esc(g.pain)}</strong></label>
        <label class="slider-row"><span>${esc(t("nausea_lbl"))}</span><input id="g-nausea" type="range" min="0" max="10" value="${esc(g.nausea)}" /><strong id="g-nausea-v">${esc(g.nausea)}</strong></label>
        <label class="slider-row"><span>${esc(t("neuropathy_lbl"))}</span><input id="g-neuro" type="range" min="0" max="10" value="${esc(g.neuro)}" /><strong id="g-neuro-v">${esc(g.neuro)}</strong></label>
      `;
    } else if (guidedStep === 2) {
      const opts = [
        ["full_meal", t("opt_full_meal")],
        ["small_snack", t("opt_small_snack")],
        ["fluids_only", t("opt_fluids_only")],
        ["unable_to_eat", t("opt_unable_eat")],
      ];
      body = `
        <div style="font-weight:700;font-size:0.9rem;">${esc(t("keeping_food_lbl"))}</div>
        <div class="flag-chips">
          ${opts.map(([val, lbl]) => `<button type="button" class="flag-chip g-nut-opt ${g.nutrition === val ? "selected" : ""}" data-nut="${val}">${esc(lbl)}</button>`).join("")}
        </div>
      `;
    } else {
      body = `
        <div style="font-weight:700;font-size:0.9rem;">Step 4 of 4 · Warning Signs &amp; Note</div>
        <div class="flag-chips" id="g-flags">
          <button type="button" class="flag-chip ${g.flags.includes("fever") ? "selected" : ""}" data-flag="fever">${esc(t("flag_fever"))}</button>
          <button type="button" class="flag-chip ${g.flags.includes("shortness_of_breath") ? "selected" : ""}" data-flag="shortness_of_breath">${esc(t("flag_sob"))}</button>
          <button type="button" class="flag-chip ${g.flags.includes("chest_pain") ? "selected" : ""}" data-flag="chest_pain">${esc(t("flag_chest_pain"))}</button>
          <button type="button" class="flag-chip ${g.flags.includes("bleeding") ? "selected" : ""}" data-flag="bleeding">${esc(t("flag_bleeding"))}</button>
          ${cancerQuestions.map((q) => `<button type="button" class="flag-chip ${g.flags.includes(q.flag) ? "selected" : ""}" data-flag="${esc(q.flag)}">${esc(q.prompt)}</button>`).join("")}
        </div>
        <input id="g-notes" class="input" maxlength="500" value="${esc(g.notes)}" placeholder="${esc(t("notes_placeholder"))}" />
      `;
    }
    return `
      <div class="guided-step-card">
        <div class="story-progress-bars" aria-label="Check-in step ${guidedStep + 1} of 4">${segs}</div>
        ${body}
        <div class="guided-nav-row">
          ${guidedStep > 0 ? `<button type="button" id="g-prev-btn" class="btn btn-secondary" style="min-height:36px;padding:6px 14px;">&larr; Back</button>` : `<span></span>`}
          ${
            guidedStep < 3
              ? `<button type="button" id="g-next-btn" class="btn btn-primary" style="min-height:36px;padding:6px 14px;">Next &rarr;</button>`
              : `<button type="button" id="g-submit-btn" class="btn btn-primary" style="min-height:36px;padding:6px 14px;">${esc(t("checkin_submit"))}</button>`
          }
        </div>
      </div>
    `;
  }

  function formatMedTimeBadges(m) {
    const times = Array.isArray(m.schedule_times) ? m.schedule_times : [];
    const txt = `${m.dosage || ""} ${m.instructions || ""}`.toLowerCase();
    const badges = [];
    const hasHourRange = (lo, hi) =>
      times.some((tm) => {
        const hr = parseInt(String(tm).split(":")[0], 10);
        return !Number.isNaN(hr) && hr >= lo && hr <= hi;
      });
    if (hasHourRange(4, 11) || /\bmorning\b|\bbreakfast\b|1-0-0|1-0-1|1-1-1/.test(txt)) {
      badges.push("☀️ Morning");
    }
    if (hasHourRange(12, 16) || /\bafternoon\b|\blunch\b|0-1-0|1-1-1/.test(txt)) {
      badges.push("🌤️ Afternoon");
    }
    if (hasHourRange(17, 23) || /\bnight\b|\bbedtime\b|\bevening\b|0-0-1|1-0-1|1-1-1/.test(txt)) {
      badges.push("🌙 Night");
    }
    if (/after food|after meal|after breakfast|with food/.test(txt)) {
      badges.push("🍽️ After Food");
    } else if (/before meal|empty stomach|30 mins before/.test(txt)) {
      badges.push("⏱️ Before Meals");
    }
    return badges;
  }

  function renderProactiveReminderBar(circle) {
    const esc = ns.api.escapeHtml;
    const now = Date.now();
    const appts = hudState.appointments || [];
    const labs = hudState.labOrders || [];
    const meds = hudState.meds || [];
    const cycles = hudState.cycles || [];
    const alerts = (hudState.alerts || []).filter((a) => a.status !== "resolved");
    const items = [];

    const urgentAlert = alerts.find((a) => (a.severity || "").toLowerCase() === "red") || alerts[0];
    if (urgentAlert) {
      items.push({
        id: "rem-urgent-triage",
        tone: (urgentAlert.severity || "").toLowerCase() === "red" ? "red" : "amber",
        kicker: (urgentAlert.severity || "").toLowerCase() === "red" ? "URGENT SAFETY PRIORITY" : "CARE TEAM WATCH",
        title: urgentAlert.title,
        subtitle: "Keep phone nearby or tap below to run a fresh vitals check-in with your team.",
        actionId: "rem-checkin-btn",
        actionLabel: "Update Check-In",
      });
    }

    const soonChemo = appts.find((a) => {
      if (a.status !== "scheduled" || a.appointment_type !== "chemo_infusion") return false;
      const diffHrs = (new Date(a.scheduled_at).getTime() - now) / 3600000;
      return diffHrs >= -4 && diffHrs <= 96;
    });
    const hasRecentLab = labs.some((l) => l.status === "report_ready" || l.status === "sample_collected");
    if (soonChemo && !hasRecentLab) {
      items.push({
        id: "rem-prechemo-lab",
        tone: "amber",
        kicker: "48H PRE-CHEMO CHECK",
        title: `Pre-Chemo CBC/RFT lab needed before ${soonChemo.title}`,
        subtitle: "Book a home phlebotomy draw or hospital counter slot so chemo isn't delayed.",
        actionId: "rem-book-lab-btn",
        actionLabel: "Book Lab Test",
      });
    }

    const pendingCritMed = meds.find((m) => m.is_critical && !m.taken_today) || meds.find((m) => !m.taken_today);
    if (pendingCritMed) {
      items.push({
        id: "rem-med-due",
        tone: pendingCritMed.is_critical ? "amber" : "teal",
        kicker: pendingCritMed.is_critical ? "CRITICAL MEDICATION DUE" : "TODAY'S NEXT ACTION",
        title: `${pendingCritMed.name} (${pendingCritMed.dosage})`,
        subtitle: `Scheduled: ${(pendingCritMed.schedule_times || []).join(", ") || "Today"}${pendingCritMed.instructions ? ` · ${pendingCritMed.instructions}` : ""}`,
        actionId: "rem-mark-med-btn",
        dataAttr: `data-med-id="${esc(pendingCritMed.id)}"`,
        actionLabel: `✓ ${t("mark_taken")}`,
      });
    }

    const pausedCycle = cycles.find((c) => c.status === "paused");
    if (pausedCycle) {
      items.push({
        id: "rem-cycle-hold",
        tone: "amber",
        kicker: "SCHEDULE UPDATE",
        title: `Cycle #${pausedCycle.cycle_number} currently held`,
        subtitle: pausedCycle.defer_reason || "Your oncology team shifted this cycle to protect recovery.",
        actionId: "rem-view-cal-btn",
        actionLabel: "View Calendar",
      });
    }

    const primary = items[0] || {
      id: "rem-daily-checkin",
      tone: "teal",
      kicker: "CARE FOCUS · TODAY",
      title: "1-Minute Daily Cancer Check-In",
      subtitle: "Log today's temperature, hydration, and symptoms so your Care Circle stays synced.",
      actionId: "rem-checkin-btn",
      actionLabel: "Start Check-In ↓",
    };

    return `
      <section class="care-focus-hero ${esc(primary.tone)}" role="region" aria-label="Next Best Action Care Focus">
        <div style="min-width:0;flex:1 1 280px;">
          <div class="care-focus-kicker">${esc(primary.kicker)}</div>
          <div class="care-focus-title">${esc(primary.title)}</div>
          <div class="care-focus-sub">${esc(primary.subtitle)}</div>
        </div>
        <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
          <button type="button" id="${esc(primary.actionId)}" ${primary.dataAttr || ""} class="btn btn-primary" style="min-height:48px;padding:10px 20px;font-size:0.9rem;font-weight:700;white-space:nowrap;">${esc(primary.actionLabel)}</button>
          ${
            items[1]
              ? `<button type="button" id="${esc(items[1].actionId)}" ${items[1].dataAttr || ""} class="btn btn-secondary" style="min-height:44px;padding:8px 14px;font-size:0.82rem;white-space:nowrap;">Next: ${esc(items[1].actionLabel)}</button>`
              : ""
          }
        </div>
      </section>
    `;
  }

  function renderTodayHud(circle) {
    todayAsyncMounts = [];
    const hudEl = document.getElementById("medical-hud-view");
    const esc = ns.api.escapeHtml;
    const sum = hudState.activitySummary;
    const activeCycle = hudState.cycles.find((cy) => cy.status === "active") || hudState.cycles[0] || null;
    const pack = hudState.questionPack;
    const cancerQuestions = (pack?.questions || []).filter((q) => q.flag && q.flag !== "fever");
    const tips = sum?.comfort_tips;

    const dedupAlerts = [];
    const alertSeen = new Map();
    (hudState.alerts || []).forEach((a) => {
      const k = `${(a.severity || "").toLowerCase()}::${(a.title || "").trim().toLowerCase()}`;
      if (alertSeen.has(k)) {
        alertSeen.get(k)._dupCount += 1;
      } else {
        const clone = { ...a, _dupCount: 1 };
        alertSeen.set(k, clone);
        dedupAlerts.push(clone);
      }
    });

    const alertsHtml = dedupAlerts.length
      ? dedupAlerts
          .map(
            (a) => `
          <div class="alert-row">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
              <span class="triage-badge ${a.severity}">${esc(a.severity)} · ${esc(a.source_type)}</span>
              <span style="font-size:0.75rem;color:var(--text-muted);">${a._dupCount > 1 ? `×${a._dupCount} · ` : ""}${esc(a.status)}</span>
            </div>
            <div style="font-weight:600;font-size:0.88rem;">${esc(a.title)}</div>
            <div style="font-size:0.8rem;color:var(--text-secondary);">${highlightClinicalPhrases(a.details || "")}</div>
            <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:4px;">
              ${a.status === "open" ? `<button type="button" class="btn btn-secondary alert-ack-btn" data-id="${a.id}" style="min-height:32px;padding:4px 10px;font-size:0.78rem;">${esc(t("ack_btn"))}</button>` : ""}
              ${(a.severity !== "red" || ns.chat?.getCurrentUser?.()?.role === "clinician") ? `<button type="button" class="btn btn-primary alert-resolve-btn" data-id="${a.id}" data-title="${esc(a.title)}" style="min-height:32px;padding:4px 10px;font-size:0.78rem;">${esc(t("res_btn"))}</button>` : ""}
            </div>
          </div>`
          )
          .join("")
      : `<div class="ux-empty-teach"><strong>All monitored signs stable</strong><span>No open red or amber triage alerts right now. High fevers (&gt;= 38.0°C) or chest symptoms automatically raise an immediate alert here.</span></div>`;

    const p = circlePerms(circle);
    const medsHtml = hudState.restricted?.meds
      ? `<div style="font-size:0.84rem;color:var(--text-muted);padding:6px 0;">🔒 Restricted by patient's privacy consent settings.</div>`
      : hudState.meds.length
      ? hudState.meds
          .map(
            (m) => {
              const badges = formatMedTimeBadges(m);
              return `
          <div class="med-row" data-med-id="${m.id}">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
              <div>
                <strong>${esc(m.name)}</strong> <span style="font-size:0.8rem;color:var(--text-secondary);">${highlightClinicalPhrases(m.dosage)}</span>
                ${m.is_critical ? `<span class="triage-badge amber" style="margin-left:4px;">Critical</span>` : ""}
              </div>
              <span class="triage-badge med-status-badge ${m.taken_today ? "green" : "amber"}">${m.taken_today ? `${SPRING_CHECK_SVG} Taken` : "Pending"}</span>
            </div>
                ${badges.length ? `<div class="med-time-badges">${badges.map((b) => `<span class="med-time-chip">${esc(b)}</span>`).join("")}</div>` : ""}
            <div class="tier3-meta">Times: ${esc((m.schedule_times || []).join(", "))}${m.instructions ? ` · ${highlightClinicalPhrases(m.instructions)}` : ""}</div>
            <div style="display:flex;gap:8px;margin-top:4px;flex-wrap:wrap;">
              <button type="button" class="btn btn-tactile ${m.taken_today ? "btn-secondary is-logged" : "btn-primary"} med-log-btn" data-id="${m.id}" data-status="taken">${m.taken_today ? "Logged ✓" : esc(t("mark_taken"))}</button>
              <button type="button" class="btn btn-tactile btn-secondary med-log-btn" data-id="${m.id}" data-status="skipped">${esc(t("skip_btn"))}</button>
            </div>
          </div>`;
            }
          )
          .join("")
      : `<div class="ux-empty-teach"><strong>No medications scheduled yet</strong><span>Add chemo anti-nausea pills or daily prescriptions via <strong>+ Medication</strong> so missed doses are flagged automatically.</span></div>`;

    const tipsListenText = tips ? `${tips.title || "Comfort tips"}. ${(tips.tips || []).join(". ")}. ${tips.warning || ""}` : "";
    const apptsHtml = (hudState.appointments || []).length
      ? hudState.appointments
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
              </div>
              <span class="triage-badge ${a.status === "completed" ? "green" : a.status === "cancelled" ? "red" : "amber"}">${esc(a.status)}</span>
            </div>
            <div style="font-size:0.78rem;color:var(--text-secondary);">
              ${esc(whenStr)}${a.location ? ` · ${esc(a.location)}` : ""}${a.doctor_name ? ` · ${esc(a.doctor_name)}` : ""}
            </div>
            ${a.prep_notes ? `<div style="font-size:0.76rem;color:var(--text-muted);">${highlightClinicalPhrases(a.prep_notes)}</div>` : ""}
            <div style="display:flex;gap:6px;margin-top:2px;flex-wrap:wrap;">
              ${a.status === "scheduled" ? `<button type="button" class="btn btn-primary appt-done-btn" data-id="${a.id}" style="min-height:30px;padding:4px 10px;font-size:0.76rem;">Mark Done</button>` : ""}
              <button type="button" class="btn btn-secondary appt-del-btn" data-id="${a.id}" style="min-height:30px;padding:4px 10px;font-size:0.76rem;color:var(--danger);">Cancel Visit</button>
            </div>
          </div>`;
          })
          .join("")
      : `<div class="ux-empty-teach"><strong>No upcoming appointments</strong><span>Add infusion days, blood draws, or oncology visits via <strong>+ Appointment</strong> to keep your Care Circle synced.</span></div>`;

    hudEl.innerHTML = `
      <div class="hud-container">
        ${renderHudHeader(circle)}
        ${renderProactiveReminderBar(circle)}
        ${renderOnboardingCard(circle)}
        ${ns.ops?.renderDigitalTwinCardHtml && hudState.digitalTwin ? `<div style="margin-bottom:14px;">${ns.ops.renderDigitalTwinCardHtml(hudState.digitalTwin, circle.id, circlePerms(circle).isClinician ? "clinician" : "patient")}</div>` : ""}

        <div class="hud-bento-grid">
          <article class="hud-card bento-span-4">
            <div class="hud-card-header">
              <h3 class="hud-card-title"><span class="hud-icon-badge"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 2.69l5.66 5.66a8 8 0 1 1-11.31 0z"/></svg></span>${esc(t("hydration_title"))}</h3>
              <button type="button" id="hud-log-act-btn" class="btn btn-secondary" style="min-height:30px;padding:4px 10px;font-size:0.78rem;">${esc(t("btn_activity"))}</button>
            </div>
            <div id="hud-hydration-ring-host">${renderHydrationRing(sum)}</div>
            <div class="activity-metrics-grid">
              <div class="metric-chip"><span class="metric-chip-label">Movement / Steps</span><span class="metric-chip-val">${sum?.steps_today || 0} steps · ${sum?.movement_minutes_today || 0}m</span></div>
              <div class="metric-chip"><span class="metric-chip-label">Sleep &amp; Energy</span><span class="metric-chip-val">${sum?.sleep_hours_latest ?? "—"}h · Energy ${sum?.energy_score_latest ?? "—"}/10</span></div>
              <div class="metric-chip"><span class="metric-chip-label">Meals Today</span><span class="metric-chip-val">${sum?.meals_logged_today || 0} logged</span></div>
              <div class="metric-chip"><span class="metric-chip-label">Nutrition</span><span class="metric-chip-val">${esc((sum?.nutrition_latest || "Not logged").replace(/_/g, " "))}</span></div>
            </div>
          </article>

          <article class="hud-card bento-span-4">
            <div class="hud-card-header">
              <h3 class="hud-card-title"><span class="hud-icon-badge"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg></span>${esc(t("cycle_title"))}</h3>
              <button type="button" id="hud-add-cycle-btn" class="btn btn-secondary" style="min-height:30px;padding:4px 10px;font-size:0.78rem;">${esc(t("btn_cycle"))}</button>
            </div>
            ${renderCycleRing(activeCycle, sum?.cycle_phase)}
          </article>

          <article class="hud-card bento-span-4">
            <div class="hud-card-header">
              <h3 class="hud-card-title"><span class="hud-icon-badge danger"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg></span>${esc(t("triage_title"))}</h3>
              <div style="display:flex;gap:4px;align-items:center;">
                <button type="button" class="copy-ai-btn" data-copy-ai="triage">✨ Ask AI ▾</button>
                <span class="role-pill">${hudState.alerts.length} Open</span>
              </div>
            </div>
            <div class="triage-alerts-scroll">${alertsHtml}</div>
          </article>

          <article class="hud-card bento-span-6" id="checkin-card">
            <div class="hud-card-header" style="flex-wrap:wrap;">
              <h3 class="hud-card-title"><span class="hud-icon-badge"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M22 12h-4l-3 9L9 3l-3 9H2"/></svg></span>${esc(t("checkin_title"))} (${esc(PACK_LABELS[pack?.pack_key] || "General Care")})</h3>
              <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
                <div class="checkin-mode-tabs" role="tablist" aria-label="Check-in mode">
                  <button type="button" id="dc-mode-full" class="checkin-mode-tab ${checkinMode === "full" ? "active" : ""}">${esc(t("full_form"))}</button>
                  <button type="button" id="dc-mode-guided" class="checkin-mode-tab ${checkinMode === "guided" ? "active" : ""}">${esc(t("guided_steps"))}</button>
                </div>
                <button type="button" class="copy-ai-btn" data-copy-ai="checkin">✨ Ask AI ▾</button>
              </div>
            </div>
            ${
              checkinMode === "guided"
                ? renderGuidedCheckin(cancerQuestions)
                : `
            <form id="daily-checkin-form" style="display:flex;flex-direction:column;gap:7px;">
              <div class="vitals-grid">
                <div>
                  <label for="dc-temp" class="tier3-meta">${esc(t("temp_lbl"))}</label>
                  <input id="dc-temp" class="input" type="number" step="0.1" min="33" max="43" placeholder="36.8" />
                  <div id="dc-temp-feedback" class="craft-input-feedback hidden"></div>
                </div>
                <div><label for="dc-sleep" class="tier3-meta">${esc(t("sleep_lbl"))}</label><input id="dc-sleep" class="input" type="number" step="0.5" min="0" max="24" placeholder="7.5" /></div>
                <div><label for="dc-water" class="tier3-meta">${esc(t("fluids_lbl"))}</label><input id="dc-water" class="input" type="number" min="0" max="3000" value="250" /></div>
              </div>
              <div class="vitals-subgrid">
                <div><label for="dc-weight" class="tier3-meta">${esc(t("weight_lbl"))}</label><input id="dc-weight" class="input" type="number" step="0.1" min="15" max="300" placeholder="62" /></div>
                <div><label for="dc-bp-sys" class="tier3-meta">${esc(t("bp_sys_lbl"))}</label><input id="dc-bp-sys" class="input" type="number" min="50" max="260" placeholder="118" /></div>
                <div><label for="dc-bp-dia" class="tier3-meta">${esc(t("bp_dia_lbl"))}</label><input id="dc-bp-dia" class="input" type="number" min="30" max="160" placeholder="76" /></div>
                <div><label for="dc-spo2" class="tier3-meta">${esc(t("spo2_lbl"))}</label><input id="dc-spo2" class="input" type="number" min="50" max="100" placeholder="98" /></div>
                <div><label for="dc-urine" class="tier3-meta">${esc(t("urine_lbl"))}</label><input id="dc-urine" class="input" type="number" min="0" max="10000" placeholder="1200" /></div>
              </div>
              <label class="slider-row"><span>${esc(t("energy_lbl"))}</span><input id="dc-energy" type="range" min="1" max="10" value="6" /><strong id="dc-energy-v">6</strong></label>
              <label class="slider-row"><span>${esc(t("pain_lbl"))}</span><input id="dc-pain" type="range" min="0" max="10" value="1" /><strong id="dc-pain-v">1</strong></label>
              <label class="slider-row"><span>${esc(t("nausea_lbl"))}</span><input id="dc-nausea" type="range" min="0" max="10" value="0" /><strong id="dc-nausea-v">0</strong></label>
              <label class="slider-row"><span>${esc(t("neuropathy_lbl"))}</span><input id="dc-neuro" type="range" min="0" max="10" value="0" /><strong id="dc-neuro-v">0</strong></label>
              <label class="slider-row"><span>${esc(t("distress_lbl"))}</span><input id="dc-distress" type="range" min="0" max="10" value="0" /><strong id="dc-distress-v">0</strong></label>
              <div class="flag-chips" id="dc-distress-factors">
                <button type="button" class="flag-chip distress-chip" data-df="worry">${esc(t("distress_worry"))}</button>
                <button type="button" class="flag-chip distress-chip" data-df="sleep">${esc(t("distress_sleep"))}</button>
                <button type="button" class="flag-chip distress-chip" data-df="finances">${esc(t("distress_finances"))}</button>
                <button type="button" class="flag-chip distress-chip" data-df="travel">${esc(t("distress_travel"))}</button>
              </div>
              <div class="form-group" style="margin:0;">
                <label for="dc-nutrition" class="tier3-meta">${esc(t("keeping_food_lbl"))}</label>
                <select id="dc-nutrition" class="input">
                  <option value="full_meal">${esc(t("opt_full_meal"))}</option>
                  <option value="small_snack">${esc(t("opt_small_snack"))}</option>
                  <option value="fluids_only">${esc(t("opt_fluids_only"))}</option>
                  <option value="unable_to_eat">${esc(t("opt_unable_eat"))}</option>
                </select>
              </div>
              <div class="vitals-grid">
                <div><label for="dc-stools" style="font-size:0.74rem;color:var(--text-muted);">${esc(t("stools_lbl"))}</label><input id="dc-stools" class="input" type="number" min="0" max="40" placeholder="0" /></div>
                <div>
                  <label for="dc-oral" style="font-size:0.74rem;color:var(--text-muted);">${esc(t("oral_intake_lbl"))}</label>
                  <select id="dc-oral" class="input">
                    <option value="normal">${esc(t("opt_oral_normal"))}</option>
                    <option value="reduced">${esc(t("opt_oral_reduced"))}</option>
                    <option value="liquids_only">${esc(t("opt_oral_liquids"))}</option>
                    <option value="unable">${esc(t("opt_oral_unable"))}</option>
                  </select>
                </div>
                <div>
                  <label for="dc-adl" style="font-size:0.74rem;color:var(--text-muted);">${esc(t("adl_lbl"))}</label>
                  <select id="dc-adl" class="input">
                    <option value="none">${esc(t("opt_adl_none"))}</option>
                    <option value="mild_iadl">${esc(t("opt_adl_mild"))}</option>
                    <option value="self_care_limited">${esc(t("opt_adl_limited"))}</option>
                    <option value="urgent">${esc(t("opt_adl_urgent"))}</option>
                  </select>
                </div>
              </div>
              <div class="flag-chips" id="dc-flags">
                <button type="button" class="flag-chip" data-flag="fever">${esc(t("flag_fever"))}</button>
                <button type="button" class="flag-chip" data-flag="shortness_of_breath">${esc(t("flag_sob"))}</button>
                <button type="button" class="flag-chip" data-flag="chest_pain">${esc(t("flag_chest_pain"))}</button>
                <button type="button" class="flag-chip" data-flag="bleeding">${esc(t("flag_bleeding"))}</button>
                ${cancerQuestions.map((q) => `<button type="button" class="flag-chip" data-flag="${esc(q.flag)}">${esc(q.prompt)}</button>`).join("")}
              </div>
              <input id="dc-notes" class="input craft-focus-limit" maxlength="500" placeholder="${esc(t("notes_placeholder"))}" />
              <button type="submit" class="btn btn-primary btn-full">${p.isPatient ? esc(t("checkin_submit")) : `Log Check-In for ${esc(circle.patient?.display_name || "Patient")}`}</button>
            </form>`
            }
          </article>

          <article class="hud-card bento-span-6">
            <div class="hud-card-header">
              <h3 class="hud-card-title"><span class="hud-icon-badge"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M10.5 20.5 19 12a4.95 4.95 0 1 0-7-7L3.5 13.5a4.95 4.95 0 1 0 7 7Z"/><line x1="8.5" y1="8.5" x2="15.5" y2="15.5"/></svg></span>${esc(t("meds_title"))}</h3>
              <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
                ${hudState.meds.length ? (() => {
                  const days = ["S", "M", "T", "W", "T", "F", "S"];
                  const todayIdx = new Date().getDay();
                  const takenCount = hudState.meds.filter((m) => m.taken_today).length;
                  const totalMeds = hudState.meds.length;
                  const allTaken = takenCount === totalMeds;
                  const anyTaken = takenCount > 0;
                  return `<span class="med-week-strip" title="7-day dose adherence"><span class="med-week-strip-dots" style="display:inline-flex;gap:5px;align-items:center;">${days.map((lbl, idx) => {
                    const cls = idx === todayIdx ? (allTaken ? "done today" : anyTaken ? "partial today" : "today") : idx < todayIdx ? "done" : "";
                    return `<span class="med-week-day"><span>${lbl}</span><span class="med-week-dot ${cls}" ${idx === todayIdx ? 'id="med-today-dot"' : ""}></span></span>`;
                  }).join("")}</span><strong class="med-adh-count" id="med-adh-count" data-count-to="${takenCount}" data-count-suffix="/${totalMeds}" data-count-key="med-adh">${takenCount}/${totalMeds}</strong></span>`;
                })() : ""}
                <button type="button" class="copy-ai-btn" data-copy-ai="meds">${esc(t("ask_ai_btn"))}</button>
                ${!hudState.restricted?.meds ? `<button type="button" id="hud-add-med-btn" class="btn btn-secondary" style="min-height:30px;padding:4px 10px;font-size:0.78rem;">${esc(t("btn_medication"))}</button>` : ""}
              </div>
            </div>
            ${medsHtml}
            ${tips ? `
            <div class="med-row ux-acc-box" data-open="false" style="border-color:var(--accent);">
              <button type="button" class="ux-acc-trigger" aria-expanded="false">
                <strong style="font-size:0.9rem;color:var(--accent);">${esc(t("comfort_tips_lbl"))} · ${esc(tips.title || "")}</strong>
                <span style="display:inline-flex;align-items:center;gap:8px;">
                  <span class="tier3-meta">Tap to expand</span>
                  <span class="ux-acc-chevron" aria-hidden="true">▾</span>
                </span>
              </button>
              <div class="ux-acc-panel">
                <div class="ux-acc-inner">
                  <div style="display:flex;justify-content:flex-end;">
                    <button type="button" class="listen-btn" data-speak="${esc(tipsListenText)}">${esc(t("listen_btn"))}</button>
                  </div>
                  <ul style="margin:2px 0;padding-left:18px;font-size:0.875rem;color:var(--text-secondary);">
                    ${(tips.tips || []).map((tp) => `<li>${highlightClinicalPhrases(tp)}</li>`).join("")}
                  </ul>
                  <div class="clinical-disclaimer">${esc(tips.warning || tips.source_note || "")}</div>
                </div>
              </div>
            </div>` : ""}
          </article>

          <article class="hud-card bento-span-12">
            <div class="hud-card-header" style="flex-wrap:wrap;">
              <h3 class="hud-card-title"><span class="hud-icon-badge"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="4" width="18" height="18" rx="2" ry="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/></svg></span>${esc(t("appts_title"))}</h3>
              <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
                <div class="checkin-mode-tabs" role="tablist" aria-label="Schedule view">
                  <button type="button" id="appt-view-cal" class="checkin-mode-tab ${apptViewMode === "calendar" ? "active" : ""}">Calendar</button>
                  <button type="button" id="appt-view-list" class="checkin-mode-tab ${apptViewMode === "list" ? "active" : ""}">Queue &amp; List</button>
                </div>
                <button type="button" id="hud-book-lab-btn" class="btn btn-secondary" style="min-height:30px;padding:4px 10px;font-size:0.75rem;">${esc(t("book_lab"))}</button>
                <button type="button" id="hud-add-appt-btn" class="btn btn-secondary" style="min-height:30px;padding:4px 10px;font-size:0.75rem;">${esc(t("req_appt"))}</button>
              </div>
            </div>
            <div id="hud-cal-host" class="${apptViewMode === "calendar" ? "" : "hidden"}" style="margin-bottom:10px;"></div>
            <div id="hud-appts-queue-wrap" class="${apptViewMode === "list" ? "" : "hidden"}">
              ${ns.ops?.renderPatientQueueAndApptsHtml ? ns.ops.renderPatientQueueAndApptsHtml(hudState.appointments, hudState.labOrders, hudState.liveQueueBoard) : apptsHtml}
            </div>
          </article>

          <article class="hud-card bento-span-12">
            <div class="hud-card-header">
              <div style="flex:1 1 auto;min-width:0;">
                <h3 class="hud-card-title" style="justify-content:space-between;flex-wrap:wrap;width:100%;">
                  <span>${esc(t("bodymap_title"))}</span>
                  <span class="badge-pill" id="patient-bm3d-count">${(hudState.painPins || []).length} Pin(s)</span>
                </h3>
                <div style="font-size:0.76rem;color:var(--text-muted);margin-top:3px;">Rotate, zoom, or tap Front / Back / Hands to place a pin — OncoCircle translates each pin into calm guidance for you and clinical localization notes for your oncologist.</div>
              </div>
            </div>
            <div id="patient-bm3d-host"></div>
          </article>
        </div>
      </div>
    `;
    bindTodayListeners(circle);
    ns.craft?.observeScrollReveal?.(hudEl, ".hud-card, .med-row");
    if ((hudState.alerts || []).length > 0) {
      ns.craft?.popBadge?.(hudEl.querySelector(".triage-badge"));
    }
  }

  function isActiveReport(r) {
    return (r?.record_status || "active") === "active";
  }

  function computeVaultTrends(reports) {
    const markerOrder = ["WBC", "ANC", "Hemoglobin", "Platelets", "Creatinine"];
    const series = {};
    markerOrder.forEach((m) => (series[m] = []));
    (reports || []).forEach((r) => {
      if (!isActiveReport(r) || r.needs_parsing_review) return;
      (r.biomarkers || []).forEach((b) => {
        if (b.needs_review || b.flag === "needs_review") return;
        if (!series[b.name]) series[b.name] = [];
        series[b.name].push({ ...b, reportTitle: r.title, reportDate: r.report_date });
      });
    });
    const out = [];
    Object.entries(series).forEach(([name, vals]) => {
      if (!vals.length) return;
      const latest = vals[0];
      const prev = vals[1] || null;
      let deltaStr = "";
      if (prev) {
        const diff = Number((latest.value - prev.value).toFixed(2));
        if (diff > 0) deltaStr = ` ↑ +${diff}`;
        else if (diff < 0) deltaStr = ` ↓ ${diff}`;
        else deltaStr = "";
      }
      out.push({ ...latest, deltaStr });
    });
    return out;
  }

  function filterVaultReports(reports) {
    const q = vaultQuery.trim().toLowerCase();
    return (reports || []).filter((r) => {
      const active = isActiveReport(r);
      const hasFlag = active && !r.needs_parsing_review && (r.biomarkers || []).some((b) => b.flag !== "normal" && b.flag !== "needs_review" && !b.needs_review);
      if (vaultFilter === "flagged" && !hasFlag) return false;
      else if (vaultFilter === "unreviewed" && (!active || r.reviewed_at)) return false;
      else if (vaultFilter !== "all" && vaultFilter !== "flagged" && vaultFilter !== "unreviewed" && r.category !== vaultFilter) return false;

      if (!q) return true;
      const bioText = (!active || r.needs_parsing_review) ? "" : (r.biomarkers || []).map((b) => `${b.name} ${b.value} ${b.flag}`).join(" ");
      const blob = `${r.title} ${r.category} ${r.ai_plain_summary || ""} ${r.extracted_text_preview || ""} ${r.clinician_note || ""} ${bioText}`;
      return ns.notify?.fuzzyMatch ? ns.notify.fuzzyMatch(blob, q) : blob.toLowerCase().includes(q);
    });
  }

  const VAULT_RECENT_KEY = "oncocircle_vault_recent_searches";
  function getVaultRecentSearches() {
    try {
      return JSON.parse(localStorage.getItem(VAULT_RECENT_KEY) || "[]").slice(0, 4);
    } catch (_) {
      return [];
    }
  }
  function pushVaultRecentSearch(term) {
    const clean = String(term || "").trim();
    if (clean.length < 2) return;
    try {
      const next = [clean, ...getVaultRecentSearches().filter((x) => x.toLowerCase() !== clean.toLowerCase())].slice(0, 4);
      localStorage.setItem(VAULT_RECENT_KEY, JSON.stringify(next));
    } catch (_) {}
  }

  function renderVaultSuggestionsHtml() {
    const recents = getVaultRecentSearches();
    const popular = ["ANC", "Creatinine", "Pathology", "Hemoglobin"];
    const merged = [...recents.map((t) => ({ term: t, recent: true })), ...popular.filter((p) => !recents.some((r) => r.toLowerCase() === p.toLowerCase())).map((t) => ({ term: t, recent: false }))].slice(0, 6);
    const esc = ns.api.escapeHtml;
    return `<div class="recent-chips-row ux-vault-suggestions" aria-label="Recent and popular vault searches">
      <span style="font-size:0.7rem;color:var(--text-muted);font-weight:700;">Suggestions:</span>
      ${merged.map((m) => `<button type="button" class="recent-chip vault-suggest-chip" data-q="${esc(m.term)}">${m.recent ? "↺ " : ""}${esc(m.term)}</button>`).join("")}
    </div>`;
  }

  function renderActiveVaultFilterChipsHtml() {
    const esc = ns.api.escapeHtml;
    const labels = {
      flagged: "Flagged",
      unreviewed: "Pending Review",
      cbc: "CBC",
      cmp: "CMP",
      pathology: "Pathology",
      imaging: "Imaging",
      discharge: "Discharge",
      prescription: "Rx",
    };
    const chips = [];
    if (vaultFilter !== "all") {
      chips.push(`<button type="button" class="ux-active-chip" data-clear="filter">Filter: ${esc(labels[vaultFilter] || vaultFilter)} <span aria-hidden="true">×</span></button>`);
    }
    if (vaultQuery.trim()) {
      chips.push(`<button type="button" class="ux-active-chip" data-clear="query">Search: “${esc(vaultQuery.trim())}” <span aria-hidden="true">×</span></button>`);
    }
    if (!chips.length) return "";
    return `<div class="ux-active-filters" aria-label="Active report filters">${chips.join("")}<button type="button" class="ux-active-clear-all" data-clear="all">Clear all</button></div>`;
  }

  function renderReportCardsHtml(reports, circle) {
    const esc = ns.api.escapeHtml;
    const p = circlePerms(circle);
    if (!reports.length) {
      return `
        <div class="vault-empty-wrap">
          <div class="vault-empty-banner">
            <img src="/static/images/ui/vault_empty_state.webp" alt="Organized health reports and encrypted digital ER vault" width="640" height="380" loading="lazy" decoding="async" onerror="this.parentElement.style.display='none'" />
          </div>
          <div style="font-size:0.84rem;color:var(--text-muted);text-align:center;max-width:440px;margin:0 auto;">${
            (hudState.reports || []).length
              ? "No reports match this filter or search."
              : "Upload CBC, CMP, pathology, or scan PDFs/photos to share structured biomarkers and clinical reviews with your oncology team."
          }</div>
        </div>`;
    }
    return reports
      .map((r) => {
        const recStatus = r.record_status || "active";
        const isActiveRep = recStatus === "active";
        const canWithdrawRep = isActiveRep && !r.patient_withdrawn_at && p.isPatient && p.me && r.uploaded_by_id === p.me.id;
        const dateStr = r.report_date ? new Date(r.report_date).toLocaleDateString([], { month: "short", day: "numeric", year: "numeric" }) : "";
        const isSel = selectedReportIds.has(r.id);
        const isHeldForPatient = Boolean(r.hold_for_clinician_review) && !p.isClinician;
        const isOwnHeldUpload = isHeldForPatient && Boolean(r.is_own_upload) && p.isPatient;
        const displayTitle = isHeldForPatient && !isOwnHeldUpload ? "Report pending doctor review" : r.title;
        return `
          <div class="report-card ${isSel ? "craft-multi-selected" : ""} ${isHeldForPatient ? "" : "clickable-card"}" data-report-id="${r.id}" data-flip-id="${r.id}" style="${!isActiveRep ? "opacity:0.84;background:#f8fafc;" : ""}">
            <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:10px;flex-wrap:wrap;">
              <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;flex:1 1 260px;min-width:0;">
                ${isHeldForPatient || !isActiveRep ? "" : `<input type="checkbox" class="report-select-chk" data-rep-id="${r.id}" ${isSel ? "checked" : ""} title="Select to compare reports with OncoGuide AI" aria-label="Select ${esc(displayTitle)} to compare" />`}
                <strong>${esc(displayTitle)}</strong>
                ${isHeldForPatient && !isOwnHeldUpload ? "" : `<span class="role-pill">${esc(r.category)}</span>`}
                ${dateStr ? `<span style="font-size:0.75rem;color:var(--text-muted);">${esc(dateStr)}</span>` : ""}
                ${
                  recStatus === "dismissed"
                    ? `<span class="triage-badge" style="background:#f1f5f9;color:#475569;">DISMISSED (Original Kept)</span>`
                    : recStatus === "superseded"
                    ? `<span class="triage-badge" style="background:#f1f5f9;color:#475569;">SUPERSEDED (Original Kept)</span>`
                    : isHeldForPatient
                    ? `<span class="triage-badge amber">🔒 Your doctor will explain this</span>`
                    : r.hold_for_clinician_review && p.isClinician
                    ? `<span class="triage-badge red">🔒 Held from Patient</span>`
                    : r.is_verified_for_clearance && !isDemoMode()
                    ? `<span class="triage-badge green">Verified for Clearance${r.verified_by_name ? ` (${esc(r.verified_by_name)})` : ""}</span>`
                    : r.reviewed_at
                    ? `<span class="triage-badge amber">Reviewed by ${esc(r.reviewed_by_name || "Doctor")} (Not Verified)</span>`
                    : `<span class="triage-badge amber">Pending Doctor Review</span>`
                }
                ${isActiveRep && r.patient_withdrawn_at ? `<span class="triage-badge amber">Withdrawal Requested — Pending Doctor Review</span>` : ""}
                ${isActiveRep && r.supersedes_report_id ? `<span class="role-pill" style="background:#e0f2fe;color:#0369a1;">Corrected Version</span>` : ""}
              </div>
              ${
                isHeldForPatient
                  ? (isOwnHeldUpload
                      ? `<div style="display:flex;gap:5px;align-items:center;"><button type="button" class="btn btn-secondary report-dl-btn" data-id="${r.id}" data-name="${esc(r.original_filename)}" style="min-height:30px;padding:3px 10px;font-size:0.76rem;">Download My File</button></div>`
                      : "")
                  : `<div style="display:flex;gap:5px;align-items:center;flex-wrap:wrap;justify-content:flex-end;">
                ${
                  isActiveRep && r.cancer_localization && r.cancer_localization.target_organ
                    ? `<button type="button" class="btn btn-secondary report-3d-organ-btn" data-id="${r.id}" style="min-height:30px;padding:3px 10px;font-size:0.76rem;border-color:rgba(13,148,136,0.35);color:#0f766e;background:rgba(13,148,136,0.08);">🔬 View Highlighted Organ in 3D</button>`
                    : ""
                }
                ${isActiveRep && p.isClinician && r.hold_for_clinician_review ? `<button type="button" class="btn btn-primary report-release-btn" data-id="${r.id}" data-title="${esc(r.title)}" style="min-height:30px;padding:3px 10px;font-size:0.76rem;">Release to Patient</button>` : ""}
                <button type="button" class="btn btn-secondary report-preview-btn" data-id="${r.id}" style="min-height:30px;padding:3px 10px;font-size:0.76rem;">👁 Preview</button>
                ${isActiveRep && p.isClinician && !isDemoMode() && !r.is_verified_for_clearance && !r.needs_parsing_review ? `<button type="button" class="btn btn-primary report-verify-btn" data-id="${r.id}" style="min-height:30px;padding:3px 10px;font-size:0.76rem;background:#0f766e;">Verify for Clearance</button>` : ""}
                ${isActiveRep && p.isClinician ? `<button type="button" class="btn btn-secondary report-review-btn" data-id="${r.id}" style="min-height:30px;padding:3px 10px;font-size:0.76rem;">${r.reviewed_at ? "Edit Note" : "✓ Mark Reviewed"}</button>` : ""}
                ${isActiveRep && p.isClinician ? `<button type="button" class="btn btn-secondary report-correct-btn" data-id="${r.id}" style="min-height:30px;padding:3px 10px;font-size:0.76rem;">Correct</button>` : ""}
                ${isActiveRep && p.isClinician ? `<button type="button" class="btn btn-secondary report-dismiss-btn" data-id="${r.id}" style="min-height:30px;padding:3px 10px;font-size:0.76rem;color:#b91c1c;">Dismiss</button>` : ""}
                ${r.ai_plain_summary ? `<button type="button" class="listen-btn" data-speak="${esc(r.ai_plain_summary)}">🔊 Listen</button>` : ""}
                ${isActiveRep ? `<button type="button" class="copy-ai-btn" data-copy-ai="report:${r.id}">✨ Ask AI ▾</button>` : ""}
                ${
                  isActiveRep && r.suggested_medications && r.suggested_medications.length && (p.isClinician || !p.isCaregiver)
                    ? `<button type="button" class="btn btn-secondary report-sync-meds-btn" data-id="${r.id}" style="min-height:30px;padding:3px 10px;font-size:0.76rem;">💊 Sync ${r.suggested_medications.length} Med(s)</button>`
                    : ""
                }
                <button type="button" class="btn btn-secondary report-dl-btn" data-id="${r.id}" data-name="${esc(r.original_filename)}" style="min-height:30px;padding:3px 10px;font-size:0.76rem;">Download</button>
                ${canWithdrawRep ? `<button type="button" class="btn btn-secondary report-del-btn" data-id="${r.id}" style="min-height:30px;padding:3px 10px;font-size:0.76rem;color:#b45309;">Withdraw</button>` : ""}
              </div>`
              }
            </div>
            ${recStatus === "dismissed" && r.dismiss_reason ? `<div style="font-size:0.78rem;color:#475569;margin-top:4px;"><strong>Dismissed by ${esc(r.dismissed_by_name || "Clinician")}:</strong> ${esc(r.dismiss_reason)}</div>` : ""}
            ${recStatus === "superseded" && r.correction_reason ? `<div style="font-size:0.78rem;color:#475569;margin-top:4px;"><strong>Superseded by corrected report (${esc(r.corrected_by_name || "Clinician")}):</strong> ${esc(r.correction_reason)}</div>` : ""}
            ${isActiveRep && r.supersedes_report_id && r.correction_reason ? `<div style="font-size:0.78rem;color:#0369a1;margin-top:4px;"><strong>Correction (${esc(r.corrected_by_name || "Clinician")}):</strong> ${esc(r.correction_reason)}</div>` : ""}
            ${r.needs_parsing_review ? `<div class="nadir-banner" style="background:#fffbeb;border-color:#fde68a;color:#92400e;"><strong>Needs human review:</strong> ${esc(r.parsing_review_note || "One or more lab values require unit verification against the original report.")}</div>` : ""}
            ${r.biomarkers && r.biomarkers.length ? `<div class="biomarker-grid">${r.biomarkers.map((b) => {
              const tip = BIOMARKER_TIPS[b.name] || "Lab marker extracted from report. Confirm ranges with your oncologist.";
              const needsRev = b.needs_review || b.flag === "needs_review";
              const rawBit = b.raw_text && (needsRev || b.converted_from_unit) ? ` · orig: ${esc(b.raw_text)}` : "";
              const valDisp = b.unit === "unreadable" ? "—" : b.value;
              const label = needsRev
                ? `${esc(b.name)}: ${valDisp} ${esc(b.unit)}${rawBit} (Needs human review)`
                : `${esc(b.name)}: ${b.value} ${esc(b.unit)}${rawBit}${b.ctcae_grade >= 2 ? ` · G${b.ctcae_grade}` : ""} (${esc(b.flag)})`;
              const cls = needsRev ? "needs_review" : esc(b.flag);
              return `<span class="biomarker-pill ${cls}" tabindex="0" data-warm-tip="${esc(tip)}">${label}</span>`;
            }).join("")}</div>` : ""}
            ${
              !isHeldForPatient && r.release_what_we_found
                ? `<div class="clinician-note-box" style="background:#f0fdfa;border-left:4px solid #0f766e;">
                    <div style="font-weight:700;margin-bottom:4px;">Doctor Explanation (${esc(r.released_by_name || r.reviewed_by_name || "Oncologist")})</div>
                    <div><strong>What did we find?</strong> ${esc(r.release_what_we_found)}</div>
                    <div><strong>What does it mean for me?</strong> ${esc(r.release_what_it_means || "")}</div>
                    <div><strong>What happens next?</strong> ${esc(r.release_what_happens_next || "")}</div>
                    <div><strong>When should I call?</strong> ${esc(r.release_when_to_call || "")}</div>
                  </div>`
                : r.clinician_note
                ? `<div class="clinician-note-box"><strong>Clinician Note (${esc(r.reviewed_by_name || "Oncologist")}):</strong> ${highlightClinicalPhrases(r.clinician_note)}</div>`
                : ""
            }
            ${isActiveRep && r.auto_actions && r.auto_actions.length ? `<div style="display:flex;flex-wrap:wrap;gap:5px;">${r.auto_actions.map((act) => {
              const s = String(act || "");
              const isCrit = /critical|anc 0\.|pneumonitis|hold|neutropen|urgent/i.test(s);
              const isWarn = /flag|low |high |elevated|alert|check|review/i.test(s);
              const st = isCrit
                ? "background:#fef2f2;color:#b91c1c;border-color:#fecaca;"
                : isWarn
                  ? "background:#fffbeb;color:#b45309;border-color:#fde68a;"
                  : "background:#f0fdfa;color:#0f766e;border-color:#99f6e4;";
              return `<span class="role-pill" style="${st}">${isCrit || isWarn ? "⚠️" : "⚡"} ${esc(act)}</span>`;
            }).join("")}</div>` : ""}
            ${r.ai_plain_summary ? `<div class="report-summary-prose" style="font-size:0.82rem;color:var(--text-secondary);line-height:1.52;">${highlightClinicalPhrases(r.ai_plain_summary).replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>").replace(/\n/g, "<br>")}</div>` : ""}
            ${r.doctor_questions && r.doctor_questions.length ? `<div class="ux-acc-box" data-open="false"><button type="button" class="ux-acc-trigger" aria-expanded="false" style="color:var(--accent);font-weight:700;font-size:0.88rem;"><span>Smart Oncologist Questions (${r.doctor_questions.length})</span><span class="ux-acc-chevron" aria-hidden="true">▾</span></button><div class="ux-acc-panel"><div class="ux-acc-inner"><ul style="margin:4px 0 0;padding-left:18px;font-size:0.875rem;color:var(--text-secondary);">${r.doctor_questions.map((q) => `<li>${esc(q)}</li>`).join("")}</ul></div></div></div>` : ""}
            <div class="clinical-disclaimer">${esc(r.disclaimer)}</div>
          </div>`;
      })
      .join("");
  }

  function bindReportCardActions(circle) {
    const listRoot = document.getElementById("vault-reports-list") || document.getElementById("medical-hud-view");
    if (!listRoot) return;
    const payloads = buildFeaturePayloads(circle);
    listRoot.querySelectorAll("[data-copy-ai]").forEach((btn, idx) => {
      if (!btn.id) btn.id = `copy-ai-rep-${idx}`;
      btn.addEventListener("click", () => {
        const key = btn.dataset.copyAi;
        if (payloads[key]) ns.notify.openCopyForAiMenu(btn, payloads[key]);
      });
    });
    listRoot.querySelectorAll(".listen-btn[data-speak]").forEach((btn) => {
      btn.addEventListener("click", () => ns.notify.speakText(btn.dataset.speak, btn));
    });
    listRoot.querySelectorAll(".report-3d-organ-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const rep = (hudState.reports || []).find((x) => x.id === btn.dataset.id);
        if (!rep || !rep.cancer_localization || !ns.bodymap3d) return;
        ns.bodymap3d.requestOrganFocus(circle.id, rep.cancer_localization);
        const me = ns.chat.getCurrentUser();
        if (me?.role === "clinician" && ns.clinician) {
          pendingScrollTargetId = "clin-bm3d-host";
          setMode("clinician");
        } else {
          pendingScrollTargetId = "patient-bm3d-host";
          setMode("today");
        }
      });
    });
    listRoot.querySelectorAll(".report-preview-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const rep = (hudState.reports || []).find((x) => x.id === btn.dataset.id);
        if (rep) openReportPreviewModal(circle, rep, false);
      });
    });
    listRoot.querySelectorAll(".report-card.clickable-card").forEach((cardEl) => {
      cardEl.addEventListener("click", (ev) => {
        if (ev.target.closest("button, input, a, label, .ux-acc-trigger, .biomarker-pill")) return;
        const rep = (hudState.reports || []).find((x) => x.id === cardEl.dataset.reportId);
        if (rep) openReportPreviewModal(circle, rep, false);
      });
    });
    listRoot.querySelectorAll(".report-verify-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const rep = (hudState.reports || []).find((x) => x.id === btn.dataset.id);
        if (rep && ns.clinician?.openVerifyClearanceModal) {
          ns.clinician.openVerifyClearanceModal(rep, () => loadMedicalHud({ silent: true }));
        }
      });
    });
    listRoot.querySelectorAll(".report-review-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const rep = (hudState.reports || []).find((x) => x.id === btn.dataset.id);
        if (rep) openReportPreviewModal(circle, rep, true);
      });
    });
    listRoot.querySelectorAll(".report-sync-meds-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          const res = await ns.api.post(`/api/reports/${btn.dataset.id}/sync-medications`, {});
          ns.notify.toast(
            res.created_count
              ? `Synced ${res.created_count} medication(s): ${(res.created_names || []).join(", ")}`
              : "Extracted medications are already on the active schedule",
            "success"
          );
          loadMedicalHud({ silent: true });
        } catch (err) {
          ns.notify.toast(err.message, "error");
        }
      });
    });
    listRoot.querySelectorAll(".report-release-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (ns.clinician?.openReleaseReportModal) {
          ns.clinician.openReleaseReportModal(btn.dataset.id, btn.dataset.title || "Report", () => loadMedicalHud({ silent: true }));
        }
      });
    });
    listRoot.querySelectorAll(".report-correct-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const rep = (hudState.reports || []).find((x) => x.id === btn.dataset.id);
        if (rep && ns.clinician?.openCorrectReportModal) {
          ns.clinician.openCorrectReportModal(rep, () => loadMedicalHud({ silent: true }));
        }
      });
    });
    listRoot.querySelectorAll(".report-dismiss-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const rep = (hudState.reports || []).find((x) => x.id === btn.dataset.id);
        if (rep && ns.clinician?.openDismissReportModal) {
          ns.clinician.openDismissReportModal(rep, () => loadMedicalHud({ silent: true }));
        }
      });
    });
    listRoot.querySelectorAll(".report-dl-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          const token = ns.api.getToken();
          const res = await fetch(`/api/reports/${btn.dataset.id}/download`, {
            headers: token ? { Authorization: `Bearer ${token}` } : {},
            credentials: "same-origin",
          });
          if (!res.ok) throw new Error("Download failed");
          const blob = await res.blob();
          const url = URL.createObjectURL(blob);
          const a = document.createElement("a");
          a.href = url;
          a.download = btn.dataset.name || "report";
          a.click();
          URL.revokeObjectURL(url);
        } catch (err) {
          ns.notify.toast(err.message, "error");
        }
      });
    });
    listRoot.querySelectorAll(".report-select-chk").forEach((chk) => {
      chk.addEventListener("change", () => {
        const rid = chk.dataset.repId;
        if (chk.checked) selectedReportIds.add(rid);
        else selectedReportIds.delete(rid);
        chk.closest(".report-card")?.classList.toggle("craft-multi-selected", chk.checked);
        syncVaultStackBar(circle);
      });
    });
    listRoot.querySelectorAll(".report-del-btn").forEach((btn) => {
      const doWithdraw = async () => {
        try {
          await ns.api.post(`/api/reports/${btn.dataset.id}/withdraw`, {});
          selectedReportIds.delete(btn.dataset.id);
          ns.notify.toast("Withdrawal requested — kept in safety checks until your doctor reviews it", "info");
          refreshHud();
        } catch (err) {
          ns.notify.toast(err.message, "error");
        }
      };
      if (ns.craft?.bindHoldConfirm) {
        ns.craft.bindHoldConfirm(btn, { durationMs: 750, hintText: "Hold briefly to request withdrawal", onConfirm: doWithdraw });
      } else {
        btn.addEventListener("click", doWithdraw);
      }
    });
  }

  function syncVaultStackBar(circle) {
    const bar = document.getElementById("vault-stack-bar");
    const cntEl = document.getElementById("vault-stack-count");
    if (!bar || !cntEl) return;
    const validIds = new Set((hudState.reports || []).filter(isActiveReport).map((r) => r.id));
    selectedReportIds.forEach((id) => {
      if (!validIds.has(id)) selectedReportIds.delete(id);
    });
    const n = selectedReportIds.size;
    cntEl.textContent = `${n} report${n === 1 ? "" : "s"} stacked`;
    bar.classList.toggle("hidden", n === 0);
  }

  function renderVaultHud(circle) {
    const hudEl = document.getElementById("medical-hud-view");
    const esc = ns.api.escapeHtml;
    const p = circlePerms(circle);
    const er = hudState.erCard;
    const vs = hudState.visitSummary;
    const allReps = hudState.reports || [];
    const activeReps = allReps.filter(isActiveReport);
    const archivedCount = allReps.length - activeReps.length;
    const filteredReps = filterVaultReports(allReps);
    const trends = computeVaultTrends(allReps);
    const unreviewedCount = activeReps.filter((r) => !r.reviewed_at).length;
    const flaggedCount = activeReps.filter((r) => !r.needs_parsing_review && (r.biomarkers || []).some((b) => b.flag !== "normal" && b.flag !== "needs_review" && !b.needs_review)).length;

    const snapshotHtml =
      !hudState.restricted?.reports && allReps.length
        ? `
      <div class="vault-snapshot-bar ux-acc-box" data-open="false">
        <button type="button" class="ux-acc-trigger vault-stats-row" aria-expanded="false">
          <div style="font-size:0.9rem;font-weight:700;font-variant-numeric:tabular-nums;">10-Second Clinical Snapshot · ${activeReps.length} Report(s)${archivedCount ? ` <span style="font-weight:500;color:var(--text-muted);font-size:0.78rem;">(${archivedCount} archived kept for audit)</span>` : ""}</div>
          <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;">
            <span class="triage-badge ${unreviewedCount ? "amber" : "green"}">${unreviewedCount ? `${unreviewedCount} Pending Doctor Review` : "All Reviewed"}</span>
            <span class="triage-badge ${flaggedCount ? "amber" : "green"}">${flaggedCount} With Flagged Markers</span>
            <span class="ux-acc-chevron" aria-hidden="true">▾</span>
          </div>
        </button>
        <div class="ux-acc-panel">
          <div class="ux-acc-inner">
        ${
          trends.length
            ? `<div class="biomarker-grid">${trends
                .map((b) => {
                  const tip = BIOMARKER_TIPS[b.name] || "Latest recorded value in vault.";
                  const needsRev = b.needs_review || b.flag === "needs_review";
                  const rawBit = b.raw_text && (needsRev || b.converted_from_unit) ? ` · orig: ${esc(b.raw_text)}` : "";
                  const valDisp = b.unit === "unreadable" ? "—" : b.value;
                  const lbl = needsRev
                    ? `${esc(b.name)}: ${valDisp} ${esc(b.unit)}${rawBit} (Needs human review)`
                    : `${esc(b.name)}: ${b.value} ${esc(b.unit)}${rawBit}${esc(b.deltaStr)} (${esc(b.flag)})`;
                  return `<span class="biomarker-pill ${needsRev ? "needs_review" : esc(b.flag)}" tabindex="0" data-warm-tip="${esc(tip)}">${lbl}</span>`;
                })
                .join("")}</div>`
            : ""
        }
          </div>
        </div>
        <div class="vault-toolbar">
          <div class="vault-filter-pills" role="tablist" aria-label="Filter health reports">
            ${[
              ["all", `All (${activeReps.length})`],
              ["flagged", `⚠️ Flagged (${flaggedCount})`],
              ["unreviewed", `⏳ Pending Review (${unreviewedCount})`],
              ["cbc", "CBC"],
              ["cmp", "CMP"],
              ["pathology", "Pathology"],
              ["imaging", "Imaging"],
              ["discharge", "Discharge"],
              ["prescription", "Rx"],
            ]
              .map(
                ([key, label]) =>
                  `<button type="button" class="vault-filter-pill ${vaultFilter === key ? "active" : ""}" data-vfilter="${key}">${esc(label)}</button>`
              )
              .join("")}
          </div>
          <div id="vault-search-wrap" class="craft-search-wrap" aria-label="Search health reports">
            <button type="button" id="vault-search-trigger" class="craft-search-trigger" title="Search reports" aria-label="Open report search">🔍</button>
            <input id="vault-search-input" class="input craft-search-input" type="search" value="${esc(vaultQuery)}" placeholder="Search title, marker..." aria-label="Search health reports" />
          </div>
        </div>
        <div id="vault-suggestions-host">${renderVaultSuggestionsHtml()}</div>
        <div id="vault-active-chips-host">${renderActiveVaultFilterChipsHtml()}</div>
      </div>`
        : "";

    const reportsHtml = hudState.restricted?.reports
      ? `<div style="font-size:0.84rem;color:var(--text-muted);padding:6px 0;">🔒 Restricted by patient's privacy consent settings.</div>`
      : renderReportCardsHtml(filteredReps, circle);

    const subtabBarHtml = `
      <div class="ops-subtab-bar" role="tablist" aria-label="Vault Sections">
        ${[
          ["reports", t("vault_reports_tab")],
          ["rx", `${t("vault_rx_tab")} (${(hudState.prescriptions || []).length})`],
          ["timeline", `${t("vault_timeline_tab")} (${(hudState.discharges || []).length})`],
          ["billing", t("vault_billing_tab")],
        ]
          .map(
            ([k, lbl]) =>
              `<button type="button" class="vault-filter-pill ops-subtab-btn ${vaultSubTab === k ? "active" : ""}" data-vtab="${k}">${esc(lbl)}</button>`
          )
          .join("")}
      </div>
    `;

    const meRole = ns.chat.getCurrentUser()?.role || "patient";
    let vaultBodyHtml = "";
    if (vaultSubTab === "rx") {
      vaultBodyHtml = `
        <div class="hud-bento-grid">
          <article class="hud-card bento-span-12">
            <div class="hud-card-header">
              <h3 class="hud-card-title">${esc(t("vault_rx_tab"))}</h3>
              <span class="role-pill">${(hudState.prescriptions || []).length} e-Rx</span>
            </div>
            <div style="display:flex;flex-direction:column;gap:10px;">
              ${ns.ops?.renderRxListHtml ? ns.ops.renderRxListHtml(hudState.prescriptions || [], meRole, t) : `<div class="muted-state">Loading e-Prescriptions...</div>`}
            </div>
          </article>
        </div>
      `;
    } else if (vaultSubTab === "timeline") {
      vaultBodyHtml = ns.ops?.renderTimelineAndDischargeHtml
        ? ns.ops.renderTimelineAndDischargeHtml(hudState.timeline || [], hudState.discharges || [], circle.id, meRole, t, hudState.tumorBoards || [])
        : "";
    } else if (vaultSubTab === "billing") {
      vaultBodyHtml = ns.ops?.renderBillingAndPreAuthHtml
        ? ns.ops.renderBillingAndPreAuthHtml(hudState.billingOverview, circle.id, meRole)
        : "";
    }

    hudEl.innerHTML = `
      <div class="hud-container">
        ${renderHudHeader(circle)}
        ${subtabBarHtml}
        ${vaultSubTab !== "reports" ? vaultBodyHtml : `
        <div class="hud-bento-grid">
          <article class="hud-card bento-span-6">
            <div class="hud-card-header">
              <h3 class="hud-card-title">${p.isPatient ? esc(t("er_card_title")) : `Patient ER Card · ${esc(circle.patient?.display_name || "Patient")}`}</h3>
              <div style="display:flex;gap:6px;flex-wrap:wrap;">
                <button type="button" class="copy-ai-btn" data-copy-ai="er">✨ Ask AI ▾</button>
                <button type="button" id="er-share-qr-btn" class="btn btn-primary" style="min-height:30px;padding:4px 10px;font-size:0.78rem;">QR Doctor Share</button>
                ${p.canEditMedicalMeta ? `<button type="button" id="er-edit-btn" class="btn btn-secondary" style="min-height:30px;padding:4px 10px;font-size:0.78rem;">Edit ER Info</button>` : ""}
                <button type="button" id="er-copy-btn" class="btn btn-secondary" style="min-height:30px;padding:4px 10px;font-size:0.78rem;">Copy ER Info</button>
              </div>
            </div>
            ${er ? `
            <div class="er-wallet-card">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
                <strong style="font-size:1rem;">${esc(er.patient_name)} <span class="role-pill" style="margin-left:4px;">Patient</span></strong>
                ${er.is_nadir_window ? `<span class="triage-badge red">NADIR LOW IMMUNITY WINDOW</span>` : ""}
              </div>
              <div style="font-size:0.83rem;"><strong>Diagnosis:</strong> ${esc(er.cancer_type || (!p.isPatient && !p.canEditMedicalMeta && !circle.consent_settings?.caregiver_diagnosis ? "Private (patient choice)" : "Not set"))}${er.stage ? ` (${esc(er.stage)})` : ""}</div>
              <div style="font-size:0.83rem;"><strong>Cycle:</strong> ${esc(er.cycle_status)}</div>
              <div style="font-size:0.83rem;"><strong>Allergies:</strong> ${er.allergies.length ? esc(er.allergies.join(", ")) : "None listed"}</div>
              <div style="font-size:0.83rem;"><strong>Meds:</strong> ${er.active_medications.length ? esc(er.active_medications.join("; ")) : "None logged"}</div>
              <div style="font-size:0.83rem;"><strong>Oncologist(s):</strong> ${er.oncologists.length ? esc(er.oncologists.join(", ")) : "Not linked"}</div>
              <div style="font-size:0.83rem;"><strong>Emergency Contact:</strong> ${esc([er.emergency_contact_name, er.emergency_contact_phone].filter(Boolean).join(" · ") || "Not set")}</div>
              <div class="clinical-disclaimer" style="border-color:var(--triage-red);">${esc(er.precaution_note)}</div>
            </div>` : `<div class="muted-state">Loading ER card...</div>`}
          </article>

          <article class="hud-card bento-span-6">
            <div class="hud-card-header">
              <h3 class="hud-card-title">28-Day Doctor Visit Summary</h3>
              <div style="display:flex;gap:6px;flex-wrap:wrap;">
                ${vs ? `<button type="button" class="listen-btn" data-speak="${esc((vs.suggested_questions || []).join(". "))}">🔊 Listen</button>` : ""}
                <button type="button" class="copy-ai-btn" data-copy-ai="visit">✨ Ask AI ▾</button>
                ${!hudState.restricted?.visit ? `<button type="button" id="visit-export-btn" class="btn btn-secondary" style="min-height:30px;padding:4px 10px;font-size:0.78rem;">Export .md</button><button type="button" id="visit-copy-btn" class="btn btn-primary" style="min-height:30px;padding:4px 10px;font-size:0.78rem;">Copy Visit Brief</button>` : ""}
              </div>
            </div>
            ${hudState.restricted?.visit ? `<div style="font-size:0.84rem;color:var(--text-muted);padding:6px 0;">🔒 Restricted by patient's privacy consent settings.</div>` : vs ? `
            <div class="activity-metrics-grid">
              <div class="metric-chip"><span class="metric-chip-label">Symptom Check-Ins</span><span class="metric-chip-val">${vs.symptom_checkins} · Red ${vs.red_alerts_count} / Amber ${vs.amber_alerts_count}</span></div>
              <div class="metric-chip"><span class="metric-chip-label">Averages (Pain / Fatigue)</span><span class="metric-chip-val">${vs.avg_pain}/10 · ${vs.avg_fatigue}/10</span></div>
              <div class="metric-chip"><span class="metric-chip-label">Med Adherence</span><span class="metric-chip-val">${vs.medication_adherence_pct}%</span></div>
              <div class="metric-chip"><span class="metric-chip-label">Avg Daily Fluids</span><span class="metric-chip-val">${vs.avg_daily_water_ml} ml · Peak ${vs.max_temp_c ? vs.max_temp_c + "°C" : "—"}</span></div>
            </div>
            ${(vs.flagged_biomarkers || []).length ? `<div style="font-size:0.78rem;color:var(--text-secondary);margin-top:6px;"><strong>Flagged Labs:</strong> ${vs.flagged_biomarkers.map((f) => esc(f)).join(" · ")}</div>` : ""}
            <details style="margin-top:6px;font-size:0.78rem;"><summary style="cursor:pointer;font-weight:700;color:var(--teal-700);">View Printable Visit Brief (Orders, 3D Pins &amp; Labs)</summary><pre style="white-space:pre-wrap;font-family:inherit;background:#f8fafc;border:1px solid var(--border);border-radius:10px;padding:10px;margin-top:6px;color:var(--text-primary);">${esc(vs.printable_markdown || "")}</pre></details>
            <div class="med-row ux-acc-box" data-open="false" style="margin-top:6px;">
              <button type="button" class="ux-acc-trigger" aria-expanded="false">
                <strong style="font-size:0.88rem;color:var(--accent);">Smart Oncologist Questions (${vs.suggested_questions.length})</strong>
                <span class="ux-acc-chevron" aria-hidden="true">▾</span>
              </button>
              <div class="ux-acc-panel">
                <div class="ux-acc-inner">
                  <ul style="margin:2px 0 0;padding-left:18px;font-size:0.875rem;color:var(--text-secondary);">
                    ${vs.suggested_questions.map((q) => `<li>${esc(q)}</li>`).join("")}
                  </ul>
                </div>
              </div>
            </div>
            <div class="clinical-disclaimer">${esc(vs.disclaimer)}</div>` : `<div class="muted-state">Loading 28-day visit brief...</div>`}
          </article>

          <article class="hud-card bento-span-12">
            <div class="hud-card-header">
              <h3 class="hud-card-title">Health Reports &amp; Lab Translator Vault</h3>
              ${!hudState.restricted?.reports ? `<button type="button" id="hud-upload-report-btn" class="btn btn-primary" style="min-height:34px;padding:5px 12px;font-size:0.8rem;">+ Upload Health Report</button>` : ""}
            </div>
            ${snapshotHtml}
            <div id="vault-reports-list" style="display:flex;flex-direction:column;gap:12px;">
              ${reportsHtml}
            </div>
            <div id="vault-stack-bar" class="craft-stack-bar hidden" role="region" aria-label="Selected reports comparison bar">
              <strong id="vault-stack-count" style="font-size:0.84rem;">0 reports stacked</strong>
              <div style="display:flex;gap:8px;flex-wrap:wrap;">
                <button type="button" id="vault-stack-ai-btn" class="btn btn-primary" style="min-height:32px;padding:4px 12px;font-size:0.78rem;">✨ Compare in OncoGuide AI</button>
                <button type="button" id="vault-stack-clear-btn" class="btn btn-secondary" style="min-height:32px;padding:4px 10px;font-size:0.78rem;">Clear</button>
              </div>
            </div>
          </article>

          <article class="hud-card bento-span-6">
            <div class="hud-card-header">
              <h3 class="hud-card-title">Longitudinal Skin &amp; Wound Photo Timeline</h3>
              <button type="button" id="vault-upload-photo-btn" class="btn btn-secondary" style="min-height:30px;padding:4px 10px;font-size:0.78rem;">+ Tag Photo</button>
            </div>
            ${
              (hudState.photos || []).length
                ? `<div class="photo-timeline-grid" id="vault-photo-grid">
                    ${hudState.photos
                      .map(
                        (ph) => `
                      <div class="photo-tile">
                        <img loading="lazy" decoding="async" data-photo-url="${esc(ph.download_url)}" alt="${esc(ph.body_site)}" />
                        <strong style="font-size:0.78rem;">${esc(ph.body_site)}</strong>
                        <span class="badge-pill">${esc(ph.lesion_category.replace(/_/g, " "))}</span>
                        <span style="font-size:0.7rem;color:var(--text-muted);">${esc(ns.api.formatDateTime(ph.captured_at))}</span>
                      </div>`
                      )
                      .join("")}
                  </div>`
                : `<div class="muted-state">Upload radiation-skin, port-site, or mucositis photos to compare Day 1 → Today safely.</div>`
            }
          </article>

          <article class="hud-card bento-span-6">
            <div class="hud-card-header">
              <h3 class="hud-card-title">Survivorship &amp; Post-Treatment Surveillance</h3>
              <button type="button" id="vault-add-surv-btn" class="btn btn-secondary" style="min-height:30px;padding:4px 10px;font-size:0.78rem;">+ Add Milestone</button>
            </div>
            ${
              (hudState.surveillance || []).length
                ? `<div style="display:flex;flex-direction:column;gap:8px;">
                    ${hudState.surveillance
                      .map(
                        (sv) => `
                      <div class="med-row">
                        <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;">
                          <strong>${esc(sv.title)}</strong>
                          <span class="triage-badge ${sv.status === "overdue" ? "red" : sv.status === "completed" ? "green" : "amber"}">${esc(sv.status)}</span>
                        </div>
                        <div style="font-size:0.76rem;color:var(--text-secondary);">Due: ${esc(ns.api.formatDateTime(sv.due_at))} · Every ${sv.interval_months}m${sv.marker_name ? ` · Marker: ${esc(sv.marker_name)}` : ""}</div>
                        ${sv.status !== "completed" ? `<button type="button" class="btn btn-primary vault-surv-done" data-id="${esc(sv.id)}" style="min-height:28px;padding:3px 10px;font-size:0.75rem;align-self:flex-start;">Mark Completed</button>` : ""}
                      </div>`
                      )
                      .join("")}
                  </div>`
                : `<div class="muted-state">Surveillance follow-up scans and tumor-marker blood draws auto-populate upon cycle completion or manual add.</div>`
            }
          </article>
        </div>`}
        <div class="clinical-disclaimer" style="margin-top:10px;">${esc(t("no_dx_note"))}</div>
      </div>
    `;
    bindVaultListeners(circle);
    ns.craft?.observeScrollReveal?.(hudEl, ".hud-card, .report-card, .photo-tile");
    const subtabBar = hudEl.querySelector(".ops-subtab-bar");
    const activeSubtab = subtabBar?.querySelector(".ops-subtab-btn.active");
    if (subtabBar && activeSubtab && ns.craft?.animateUnderlineSweep) {
      ns.craft.animateUnderlineSweep(subtabBar, activeSubtab, "vault-subtabs");
    }
  }

  function bindCommonHudListeners(circle) {
    const payloads = buildFeaturePayloads(circle);
    document.querySelectorAll("[data-copy-ai]").forEach((btn, idx) => {
      if (!btn.id) btn.id = `copy-ai-hud-${idx}`;
      btn.addEventListener("click", () => {
        const key = btn.dataset.copyAi;
        if (payloads[key]) ns.notify.openCopyForAiMenu(btn, payloads[key]);
      });
    });
    document.querySelectorAll(".listen-btn[data-speak]").forEach((btn) => {
      btn.addEventListener("click", () => ns.notify.speakText(btn.dataset.speak, btn));
    });
    document.querySelectorAll(".ux-acc-trigger").forEach((trg) => {
      if (trg.dataset.accBound) return;
      trg.dataset.accBound = "1";
      trg.addEventListener("click", () => {
        const box = trg.closest(".ux-acc-box");
        if (!box) return;
        const isOpen = box.getAttribute("data-open") === "true";
        box.setAttribute("data-open", isOpen ? "false" : "true");
        trg.setAttribute("aria-expanded", isOpen ? "false" : "true");
      });
    });
    document.getElementById("onboard-restore-btn")?.addEventListener("click", () => {
      const ob = getOnboardState(circle);
      ob.dismissed = false;
      saveOnboardState(circle, ob);
      renderTodayHud(circle);
    });
    document.getElementById("hud-circle-select")?.addEventListener("change", (e) => {
      activeCircleId = e.target.value;
      refreshHud();
    });
    document.getElementById("hud-open-chat-btn")?.addEventListener("click", async () => {
      const targetConv = circle.clinical_conversation_id || circle.primary_conversation_id;
      if (targetConv) {
        setMode("chat");
        await ns.chat.selectConversation(targetConv);
      } else {
        setMode("chat");
      }
    });
    document.getElementById("hud-team-btn")?.addEventListener("click", () => openTeamModal(circle));
    document.getElementById("hud-status-btn")?.addEventListener("click", () => openStatusModal(circle));
    document.getElementById("hud-ctx-sos-btn")?.addEventListener("click", () => {
      document.getElementById("sos-trigger-btn")?.click();
    });
  }

  function syncGuidedInputs() {
    const temp = document.getElementById("g-temp");
    const sleep = document.getElementById("g-sleep");
    const water = document.getElementById("g-water");
    const energy = document.getElementById("g-energy");
    const pain = document.getElementById("g-pain");
    const nausea = document.getElementById("g-nausea");
    const neuro = document.getElementById("g-neuro");
    const notes = document.getElementById("g-notes");
    if (temp) guidedValues.temp = temp.value;
    if (sleep) guidedValues.sleep = sleep.value;
    if (water) guidedValues.water = water.value;
    if (energy) guidedValues.energy = energy.value;
    if (pain) guidedValues.pain = pain.value;
    if (nausea) guidedValues.nausea = nausea.value;
    if (neuro) guidedValues.neuro = neuro.value;
    if (notes) guidedValues.notes = notes.value;
  }

  async function submitCheckinPayload(circle, body) {
    try {
      const res = await ns.api.post(`/api/care-circles/${circle.id}/daily-checkin`, body);
      guidedStep = 0;
      guidedValues.flags = [];
      guidedValues.notes = "";
      delete fullCheckinDrafts[circle.id];
      const sym = res.symptom;
      ns.notify.toast(
        sym.urgent_guidance || `Check-in complete (Triage: ${sym.triage_level.toUpperCase()})`,
        sym.triage_level === "red" ? "error" : "success",
        5500
      );
      refreshHud();
    } catch (err) {
      ns.notify.toast(err.message, "error");
    }
  }

  function bindTodayListeners(circle) {
    bindCommonHudListeners(circle);
    document.getElementById("rem-book-lab-btn")?.addEventListener("click", () => {
      if (ns.ops?.openBookLabModal) ns.ops.openBookLabModal(circle.id, refreshHud);
      else setMode("vault");
    });
    document.getElementById("rem-checkin-btn")?.addEventListener("click", () => {
      const form = document.getElementById("checkin-card") || document.getElementById("daily-checkin-form");
      if (form) form.scrollIntoView({ behavior: "smooth", block: "center" });
      document.getElementById("dc-energy")?.focus();
    });
    document.getElementById("rem-mark-med-btn")?.addEventListener("click", async (e) => {
      const medId = e.currentTarget.dataset.medId;
      if (!medId) return;
      await runInlineQuickLog("med_taken", { medication_id: medId });
      refreshHud();
    });
    document.getElementById("rem-view-cal-btn")?.addEventListener("click", () => {
      document.getElementById("hud-cal-host")?.scrollIntoView({ behavior: "smooth", block: "center" });
    });
    if (ns.ops?.bindOpsActions) {
      ns.ops.bindOpsActions(document.getElementById("medical-hud-view"), circle.id, refreshHud);
    }
    document.getElementById("onboard-expand-btn")?.addEventListener("click", () => {
      const ob = getOnboardState(circle);
      ob.expandedDone = true;
      saveOnboardState(circle, ob);
      renderTodayHud(circle);
    });
    document.getElementById("onboard-dismiss-btn")?.addEventListener("click", () => {
      const ob = getOnboardState(circle);
      ob.dismissed = true;
      saveOnboardState(circle, ob);
      renderTodayHud(circle);
    });
    document.querySelectorAll("[data-ob-check]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const ob = getOnboardState(circle);
        ob.manual = ob.manual || {};
        const nextVal = !ob.manual[btn.dataset.obCheck];
        ob.manual[btn.dataset.obCheck] = nextVal;
        if (nextVal) ns.craft?.spawnParticleBurst?.(btn);
        saveOnboardState(circle, ob);
        renderTodayHud(circle);
      });
    });
    document.querySelectorAll("[data-ob-action]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const k = btn.dataset.obAction;
        if (k === "profile") openErEditModal(circle);
        else if (k === "cycle") openAddCycleModal(circle);
        else if (k === "team") openTeamModal(circle);
        else if (k === "checkin") {
          checkinMode = "guided";
          guidedStep = 0;
          renderTodayHud(circle);
          document.getElementById("checkin-card")?.scrollIntoView({ behavior: "smooth", block: "center" });
        }
      });
    });

    document.getElementById("dc-mode-full")?.addEventListener("click", () => {
      checkinMode = "full";
      renderTodayHud(circle);
    });
    document.getElementById("dc-mode-guided")?.addEventListener("click", () => {
      checkinMode = "guided";
      guidedStep = 0;
      renderTodayHud(circle);
    });

    // Guided Step listeners with plain-English clinical rating meanings
    [
      ["g-energy", "g-energy-v", "energy"],
      ["g-pain", "g-pain-v", "pain"],
      ["g-nausea", "g-nausea-v", "nausea"],
      ["g-neuro", "g-neuro-v", "neuro"],
    ].forEach(([i, o, kind]) => {
      const inp = document.getElementById(i);
      const out = document.getElementById(o);
      if (inp && out) {
        const sync = () => {
          out.textContent = ns.craft?.formatRatingMeaning?.(kind, inp.value) || inp.value;
        };
        sync();
        inp.addEventListener("input", sync);
      }
    });
    document.querySelectorAll(".g-nut-opt").forEach((b) => {
      b.addEventListener("click", () => {
        guidedValues.nutrition = b.dataset.nut;
        document.querySelectorAll(".g-nut-opt").forEach((x) => x.classList.toggle("selected", x === b));
      });
    });
    document.querySelectorAll("#g-flags .flag-chip").forEach((b) => {
      b.addEventListener("click", () => {
        b.classList.toggle("selected");
        const f = b.dataset.flag;
        if (b.classList.contains("selected")) {
          if (!guidedValues.flags.includes(f)) guidedValues.flags.push(f);
        } else {
          guidedValues.flags = guidedValues.flags.filter((x) => x !== f);
        }
      });
    });
    document.getElementById("g-prev-btn")?.addEventListener("click", () => {
      syncGuidedInputs();
      guidedStep = Math.max(0, guidedStep - 1);
      renderTodayHud(circle);
      const gCard = document.querySelector(".guided-step-card");
      if (gCard) ns.craft?.animateSlideDirection?.(gCard, -1);
    });
    document.getElementById("g-next-btn")?.addEventListener("click", () => {
      syncGuidedInputs();
      guidedStep = Math.min(3, guidedStep + 1);
      renderTodayHud(circle);
      const gCard = document.querySelector(".guided-step-card");
      if (gCard) ns.craft?.animateSlideDirection?.(gCard, 1);
    });
    document.getElementById("g-submit-btn")?.addEventListener("click", async () => {
      syncGuidedInputs();
      await submitCheckinPayload(circle, {
        energy_score: parseInt(guidedValues.energy, 10),
        fever_or_chills: guidedValues.flags.includes("fever"),
        temperature_c: guidedValues.temp ? parseFloat(guidedValues.temp) : null,
        pain_score: parseInt(guidedValues.pain, 10),
        nausea_score: parseInt(guidedValues.nausea, 10),
        neuropathy_score: parseInt(guidedValues.neuro, 10),
        nutrition_status: guidedValues.nutrition,
        water_ml: parseInt(guidedValues.water || "0", 10),
        sleep_hours: guidedValues.sleep ? parseFloat(guidedValues.sleep) : null,
        red_flags: guidedValues.flags,
        notes: guidedValues.notes.trim() || null,
      });
    });

    document.getElementById("hud-add-cycle-btn")?.addEventListener("click", () => openAddCycleModal(circle));
    document.getElementById("hud-add-med-btn")?.addEventListener("click", () => openAddMedModal(circle));
    document.getElementById("hud-log-act-btn")?.addEventListener("click", () => openLogActivityModal(circle));
    document.getElementById("hud-add-appt-btn")?.addEventListener("click", () => openAddAppointmentModal(circle));

    const calHost = document.getElementById("hud-cal-host");
    const listWrap = document.getElementById("hud-appts-queue-wrap");
    const syncApptView = () => {
      const calTabBtn = document.getElementById("appt-view-cal");
      const listTabBtn = document.getElementById("appt-view-list");
      calTabBtn?.classList.toggle("active", apptViewMode === "calendar");
      listTabBtn?.classList.toggle("active", apptViewMode === "list");
      const activeApptBtn = apptViewMode === "calendar" ? calTabBtn : listTabBtn;
      const apptTabsBar = activeApptBtn?.closest(".checkin-mode-tabs");
      if (apptTabsBar && activeApptBtn && ns.craft?.animateSegPill) {
        requestAnimationFrame(() => ns.craft.animateSegPill(apptTabsBar, activeApptBtn, "appt-view-tabs"));
      }
      calHost?.classList.toggle("hidden", apptViewMode !== "calendar");
      listWrap?.classList.toggle("hidden", apptViewMode !== "list");
      if (apptViewMode === "calendar" && calHost && ns.calendar) {
        ns.calendar.mount(calHost, {
          circleId: circle.id,
          mode: circlePerms(circle).isClinician ? "clinician" : "patient",
          onChanged: () => refreshHud(),
        });
      }
    };
    const initApptBar = document.getElementById("appt-view-cal")?.closest(".checkin-mode-tabs");
    const initApptBtn = initApptBar?.querySelector(".checkin-mode-tab.active");
    if (initApptBar && initApptBtn && ns.craft?.animateSegPill) {
      requestAnimationFrame(() => ns.craft.animateSegPill(initApptBar, initApptBtn, "appt-view-tabs"));
    }
    const initDcBar = document.getElementById("dc-mode-full")?.closest(".checkin-mode-tabs");
    const initDcBtn = initDcBar?.querySelector(".checkin-mode-tab.active");
    if (initDcBar && initDcBtn && ns.craft?.animateSegPill) {
      requestAnimationFrame(() => ns.craft.animateSegPill(initDcBar, initDcBtn, "dc-mode-tabs"));
    }
    document.getElementById("appt-view-cal")?.addEventListener("click", () => {
      apptViewMode = "calendar";
      syncApptView();
    });
    document.getElementById("appt-view-list")?.addEventListener("click", () => {
      apptViewMode = "list";
      syncApptView();
    });
    if (apptViewMode === "calendar" && calHost && ns.calendar) {
      todayAsyncMounts.push(
        ns.calendar.mount(calHost, {
          circleId: circle.id,
          mode: circlePerms(circle).isClinician ? "clinician" : "patient",
          onChanged: () => refreshHud(),
        })
      );
    }

    document.querySelectorAll(".appt-done-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          await ns.api.patch(`/api/appointments/${btn.dataset.id}`, { status: "completed" });
          ns.notify.toast("Appointment marked completed", "success");
          refreshHud();
        } catch (err) {
          ns.notify.toast(err.message, "error");
        }
      });
    });

    document.querySelectorAll(".appt-del-btn").forEach((btn) => {
      const delAppt = async () => {
        try {
          await ns.api.del(`/api/appointments/${btn.dataset.id}`);
          ns.notify.toast("Appointment removed", "info");
          refreshHud();
        } catch (err) {
          ns.notify.toast(err.message, "error");
        }
      };
      if (ns.craft?.bindHoldConfirm) {
        ns.craft.bindHoldConfirm(btn, { durationMs: 750, hintText: "Hold briefly to delete appointment", onConfirm: delAppt });
      } else {
        btn.addEventListener("click", delAppt);
      }
    });

    document.getElementById("hud-book-lab-btn")?.addEventListener("click", () => {
      if (ns.ops?.openLabBookingModal) ns.ops.openLabBookingModal(circle.id, refreshHud);
    });
    document.querySelectorAll(".appt-resched-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (ns.ops?.openRescheduleModal) ns.ops.openRescheduleModal(btn.dataset.id, refreshHud);
      });
    });

    function bindQuickWaterButtons(scopeEl = document) {
      scopeEl.querySelectorAll(".quick-water-hud").forEach((btn) => {
        btn.addEventListener("click", () => {
          ns.craft?.spawnParticleBurst?.(btn);
          const ml = parseInt(btn.dataset.ml, 10) || 250;
          const prevSummary = hudState.activitySummary ? Object.assign({}, hudState.activitySummary) : null;
          const baseSummary = prevSummary || { water_ml_today: 0, water_goal_ml: 2000, water_pct: 0 };
          const goal = Math.max(1, Number(baseSummary.water_goal_ml || 2000));
          const nextMl = Number(baseSummary.water_ml_today || 0) + ml;
          const nextSummary = Object.assign({}, baseSummary, {
            water_ml_today: nextMl,
            water_pct: Math.min(100, Math.round((nextMl / goal) * 100)),
          });

          const renderOptimisticWater = (summaryVal) => {
            hudState.activitySummary = summaryVal;
            const host = document.getElementById("hud-hydration-ring-host");
            if (!host) return;
            const arc = host.querySelector(".craft-ring-arc");
            const pctEl = host.querySelector(".hyd-pct-txt");
            const mlEl = host.querySelector(".hyd-ml-txt");
            const lineEl = host.querySelector(".hyd-summary-line");
            if (arc && pctEl && mlEl && lineEl) {
              const mlVal = summaryVal?.water_ml_today || 0;
              const goalVal = summaryVal?.water_goal_ml || 2000;
              const pctVal = summaryVal?.water_pct || 0;
              const circ = Number(arc.dataset.ringCirc || 213.6);
              arc.setAttribute("stroke-dashoffset", (((100 - pctVal) / 100) * circ).toFixed(1));
              pctEl.dataset.countTo = String(pctVal);
              mlEl.dataset.countTo = String(mlVal);
              lineEl.textContent = `${mlVal} / ${goalVal} ml Daily Water`;
              if (ns.craft?.animateCounters) {
                ns.craft.animateCounters(host);
              } else {
                pctEl.textContent = `${pctVal}%`;
                mlEl.textContent = `${mlVal} ml`;
              }
              ns.craft?.flashChange?.(host);
            } else {
              host.innerHTML = renderHydrationRing(summaryVal);
              ns.craft?.flashChange?.(host);
              bindQuickWaterButtons(host);
            }
          };
          const rollbackWater = () => renderOptimisticWater(prevSummary);

          // Optimistic UI update immediately before server answers
          renderOptimisticWater(nextSummary);

          const commitWater = async () => {
            try {
              await ns.api.post(`/api/care-circles/${circle.id}/activities`, { water_ml: ml }, { idempotencyKey: true });
              refreshHud();
            } catch (err) {
              rollbackWater();
              throw err;
            }
          };

          if (ns.notify?.toastWithUndo) {
            ns.notify.toastWithUndo(`Added +${ml} ml hydration`, commitWater, { onUndo: rollbackWater });
          } else {
            commitWater().catch((err) => ns.notify.toast(err.message || "Failed to log hydration", "error"));
          }
        });
      });
    }
    bindQuickWaterButtons(document);

    const tempInputEl = document.getElementById("dc-temp");
    const tempFeedbackEl = document.getElementById("dc-temp-feedback");
    if (tempInputEl && tempFeedbackEl) {
      const updateTempFeedback = () => {
        const raw = parseFloat(tempInputEl.value);
        if (!tempInputEl.value || Number.isNaN(raw)) {
          tempFeedbackEl.classList.add("hidden");
          tempFeedbackEl.textContent = "";
          return;
        }
        tempFeedbackEl.classList.remove("hidden", "ok", "warn", "urgent");
        if (raw >= 38.0) {
          tempFeedbackEl.classList.add("urgent");
          tempFeedbackEl.textContent = "Fever alert threshold (>= 38.0°C) — clinic SOS ready";
        } else if (raw >= 37.5) {
          tempFeedbackEl.classList.add("warn");
          tempFeedbackEl.textContent = "Mild warmth — recheck in 1 hr";
        } else if (raw < 35.0) {
          tempFeedbackEl.classList.add("warn");
          tempFeedbackEl.textContent = "Low reading — recheck thermometer";
        } else {
          tempFeedbackEl.classList.add("ok");
          tempFeedbackEl.textContent = "Normal temperature range";
        }
      };
      tempInputEl.addEventListener("input", updateTempFeedback);
    }

    [
      ["dc-energy", "dc-energy-v", "energy"],
      ["dc-pain", "dc-pain-v", "pain"],
      ["dc-nausea", "dc-nausea-v", "nausea"],
      ["dc-neuro", "dc-neuro-v", "neuro"],
      ["dc-distress", "dc-distress-v", "distress"],
    ].forEach(([i, o, kind]) => {
      const inp = document.getElementById(i);
      const out = document.getElementById(o);
      if (inp && out) {
        const sync = () => {
          out.textContent = ns.craft?.formatRatingMeaning?.(kind, inp.value) || inp.value;
        };
        sync();
        inp.addEventListener("input", sync);
      }
    });
    const todayRootEl = document.getElementById("medical-hud-view") || document;
    ns.craft?.initCharLimits?.(todayRootEl);
    ns.craft?.bindMagneticButtons?.(todayRootEl);

    document.querySelectorAll("#dc-flags .flag-chip, #dc-distress-factors .distress-chip").forEach((b) => {
      b.addEventListener("click", () => b.classList.toggle("selected"));
    });

    const bmHost = document.getElementById("patient-bm3d-host");
    if (bmHost && ns.bodymap3d) {
      ns.bodymap3d.mount(bmHost, {
        circleId: circle.id,
        mode: "patient",
        cancerType: circle.cancer_type || null,
        cancerLocalization: circle.cancer_localization || null,
        biologicalSex: circle.biological_sex || circle.patient?.biological_sex || null,
        pins: hudState.painPins || [],
        onPinsChanged: (list, created) => {
          hudState.painPins = list;
          const cntEl = document.getElementById("patient-bm3d-count");
          if (cntEl) cntEl.textContent = `${list.length} Pin(s)`;
          if (created && created.triage_level !== "green") {
            setTimeout(() => refreshHud(), 250);
          }
        },
      });
    }

    const dcForm = document.getElementById("daily-checkin-form");
    if (dcForm) {
      const draft = fullCheckinDrafts[circle.id];
      if (draft) {
        ["dc-temp", "dc-sleep", "dc-water", "dc-weight", "dc-bp-sys", "dc-bp-dia", "dc-spo2", "dc-urine", "dc-stools", "dc-notes", "dc-nutrition", "dc-oral", "dc-adl"].forEach((id) => {
          const el = document.getElementById(id);
          if (el && draft[id] !== undefined) el.value = draft[id];
        });
        [
          ["dc-energy", "dc-energy-v", "energy"],
          ["dc-pain", "dc-pain-v", "pain"],
          ["dc-nausea", "dc-nausea-v", "nausea"],
          ["dc-neuro", "dc-neuro-v", "neuro"],
          ["dc-distress", "dc-distress-v", "distress"],
        ].forEach(([i, o, kind]) => {
          const el = document.getElementById(i);
          const out = document.getElementById(o);
          if (el && draft[i] !== undefined) {
            el.value = draft[i];
            if (out) out.textContent = ns.craft?.formatRatingMeaning?.(kind, el.value) || el.value;
          }
        });
        if (Array.isArray(draft.flags)) {
          document.querySelectorAll("#dc-flags .flag-chip").forEach((b) => b.classList.toggle("selected", draft.flags.includes(b.dataset.flag)));
        }
        if (Array.isArray(draft.df)) {
          document.querySelectorAll("#dc-distress-factors .distress-chip").forEach((b) => b.classList.toggle("selected", draft.df.includes(b.dataset.df)));
        }
      }
      const saveFullDraft = () => {
        const next = {
          flags: Array.from(document.querySelectorAll("#dc-flags .flag-chip.selected")).map((b) => b.dataset.flag),
          df: Array.from(document.querySelectorAll("#dc-distress-factors .distress-chip.selected")).map((b) => b.dataset.df),
        };
        ["dc-temp", "dc-sleep", "dc-water", "dc-weight", "dc-bp-sys", "dc-bp-dia", "dc-spo2", "dc-urine", "dc-stools", "dc-notes", "dc-nutrition", "dc-oral", "dc-adl", "dc-energy", "dc-pain", "dc-nausea", "dc-neuro", "dc-distress"].forEach((id) => {
          const el = document.getElementById(id);
          if (el) next[id] = el.value;
        });
        fullCheckinDrafts[circle.id] = next;
      };
      dcForm.addEventListener("input", saveFullDraft);
      dcForm.addEventListener("change", saveFullDraft);
      dcForm.querySelectorAll(".flag-chip, .distress-chip").forEach((ch) => ch.addEventListener("click", () => setTimeout(saveFullDraft, 0)));
    }

    document.getElementById("daily-checkin-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const flags = Array.from(document.querySelectorAll("#dc-flags .flag-chip.selected")).map((b) => b.dataset.flag);
      const temp = document.getElementById("dc-temp").value;
      const sleep = document.getElementById("dc-sleep").value;
      const stools = document.getElementById("dc-stools")?.value;
      const wt = document.getElementById("dc-weight")?.value;
      const bpSys = document.getElementById("dc-bp-sys")?.value;
      const bpDia = document.getElementById("dc-bp-dia")?.value;
      const spo2 = document.getElementById("dc-spo2")?.value;
      const urine = document.getElementById("dc-urine")?.value;
      await submitCheckinPayload(circle, {
        energy_score: parseInt(document.getElementById("dc-energy").value, 10),
        fever_or_chills: flags.includes("fever"),
        temperature_c: temp ? parseFloat(temp) : null,
        weight_kg: wt ? parseFloat(wt) : null,
        systolic_bp: bpSys ? parseInt(bpSys, 10) : null,
        diastolic_bp: bpDia ? parseInt(bpDia, 10) : null,
        spo2: spo2 ? parseInt(spo2, 10) : null,
        urine_output_ml: urine ? parseInt(urine, 10) : null,
        distress_score: document.getElementById("dc-distress") ? parseInt(document.getElementById("dc-distress").value, 10) : null,
        distress_factors: Array.from(document.querySelectorAll("#dc-distress-factors .distress-chip.selected")).map((b) => b.dataset.df),
        pain_score: parseInt(document.getElementById("dc-pain").value, 10),
        nausea_score: parseInt(document.getElementById("dc-nausea").value, 10),
        neuropathy_score: parseInt(document.getElementById("dc-neuro").value, 10),
        nutrition_status: document.getElementById("dc-nutrition").value,
        water_ml: parseInt(document.getElementById("dc-water").value || "0", 10),
        sleep_hours: sleep ? parseFloat(sleep) : null,
        stools_per_day: stools ? parseInt(stools, 10) : null,
        oral_intake: document.getElementById("dc-oral")?.value || "normal",
        adl_impact: document.getElementById("dc-adl")?.value || "none",
        body_map_entries: [],
        red_flags: flags,
        notes: document.getElementById("dc-notes").value.trim() || null,
      });
    });

    document.querySelectorAll(".med-log-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const medId = btn.dataset.id;
        const statusVal = btn.dataset.status;
        const medRow = btn.closest(".med-row");
        const badgeEl = medRow?.querySelector(".med-status-badge");
        const takenBtnEl = medRow?.querySelector('.med-log-btn[data-status="taken"]');
        const medObj = (hudState.meds || []).find((m) => m.id === medId);
        const prevTaken = medObj ? medObj.taken_today : null;
        const prevBadgeClass = badgeEl ? badgeEl.className : "";
        const prevBadgeHtml = badgeEl ? badgeEl.innerHTML : "";
        const prevTakenBtnClass = takenBtnEl ? takenBtnEl.className : "";
        const prevTakenBtnText = takenBtnEl ? takenBtnEl.textContent : "";

        const syncMedAdherenceOptimistic = () => {
          const allMeds = hudState.meds || [];
          const takenCount = allMeds.filter((m) => m.taken_today).length;
          const totalMeds = allMeds.length;
          const todayDot = document.getElementById("med-today-dot");
          if (todayDot) {
            todayDot.classList.remove("done", "partial");
            if (totalMeds > 0 && takenCount === totalMeds) todayDot.classList.add("done");
            else if (takenCount > 0) todayDot.classList.add("partial");
          }
          const adhCnt = document.getElementById("med-adh-count");
          if (adhCnt) {
            adhCnt.dataset.countTo = String(takenCount);
            adhCnt.dataset.countSuffix = `/${totalMeds}`;
            if (ns.craft?.animateCounters) {
              ns.craft.animateCounters(adhCnt.parentElement || document);
            } else {
              adhCnt.textContent = `${takenCount}/${totalMeds}`;
            }
          }
        };

        // Optimistic update immediately
        if (medObj) medObj.taken_today = statusVal === "taken";
        if (badgeEl) {
          badgeEl.className = `triage-badge med-status-badge ${statusVal === "taken" ? "green" : "amber"}`;
          badgeEl.innerHTML = statusVal === "taken" ? `${SPRING_CHECK_SVG} Taken` : "Skipped";
          ns.craft?.flashChange?.(medRow || badgeEl);
        }
        if (takenBtnEl) {
          if (statusVal === "taken") {
            takenBtnEl.className = "btn btn-tactile btn-secondary is-logged med-log-btn";
            takenBtnEl.textContent = "Logged ✓";
          } else {
            takenBtnEl.className = "btn btn-tactile btn-primary med-log-btn";
            takenBtnEl.textContent = t("mark_taken");
          }
        }
        syncMedAdherenceOptimistic();
        if (statusVal === "taken") ns.craft?.spawnParticleBurst?.(btn);

        const revertMed = () => {
          if (medObj && prevTaken !== null) medObj.taken_today = prevTaken;
          if (badgeEl) {
            badgeEl.className = prevBadgeClass;
            badgeEl.innerHTML = prevBadgeHtml;
          }
          if (takenBtnEl) {
            takenBtnEl.className = prevTakenBtnClass;
            takenBtnEl.textContent = prevTakenBtnText;
          }
          syncMedAdherenceOptimistic();
          ns.notify.toast("Medication log cancelled", "info");
        };

        const commitMed = async () => {
          try {
            await ns.api.post(`/api/medications/${medId}/log`, { status: statusVal }, { idempotencyKey: true });
            refreshHud();
          } catch (err) {
            revertMed();
            ns.notify.toast(err.message || "Failed to update medication", "error");
          }
        };

        if (ns.notify?.toastWithUndo) {
          ns.notify.toastWithUndo(`Medication marked ${statusVal}`, commitMed, { onUndo: revertMed });
        } else {
          await commitMed();
          ns.notify.toast(`Medication marked ${statusVal}`, "success");
        }
      });
    });

    document.querySelectorAll(".alert-ack-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          await ns.api.post(`/api/alerts/${btn.dataset.id}/acknowledge`, {});
          ns.notify.toast("Alert acknowledged", "success");
          refreshHud();
        } catch (err) {
          ns.notify.toast(err.message, "error");
        }
      });
    });

    document.querySelectorAll(".alert-resolve-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (ns.clinician?.openResolveAlertModal) {
          ns.clinician.openResolveAlertModal(btn.dataset.id, "Triage Alert", () => {
            clearResolvedAlert(btn.dataset.id);
            refreshHud();
          });
        }
      });
    });
  }

  const VAULT_TABS = ["reports", "rx", "timeline", "billing"];

  function bindVaultListeners(circle) {
    bindCommonHudListeners(circle);
    document.querySelectorAll(".ops-subtab-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const nextTab = btn.dataset.vtab || "reports";
        const dir = VAULT_TABS.indexOf(nextTab) - VAULT_TABS.indexOf(vaultSubTab);
        vaultSubTab = nextTab;
        renderVaultHud(circle);
        const hudContainer = document.getElementById("medical-hud-view");
        ns.craft?.staggerEntrance?.(hudContainer, {
          force: true,
          selector: ".hud-bento-grid > .hud-card, .ops-tl-list > .ops-tl-item",
        });
        const grid = document.querySelector("#medical-hud-view .hud-bento-grid");
        if (dir !== 0 && grid && ns.craft?.animateSlideDirection) {
          ns.craft.animateSlideDirection(grid, dir);
        }
        ns.craft?.animateCounters?.(hudContainer);
        ns.craft?.bindMagneticButtons?.(hudContainer);
      });
    });
    if (ns.ops?.bindOpsActions) {
      ns.ops.bindOpsActions(document.getElementById("medical-hud-view"), circle.id, refreshHud);
    }
    document.getElementById("hud-upload-report-btn")?.addEventListener("click", () => openUploadReportModal(circle));
    document.getElementById("er-share-qr-btn")?.addEventListener("click", () => openQrShareModal(circle));
    document.getElementById("er-edit-btn")?.addEventListener("click", () => openErEditModal(circle));
    document.getElementById("er-copy-btn")?.addEventListener("click", () => {
      const er = hudState.erCard;
      if (!er) return;
      const ecStr = [er.emergency_contact_name, er.emergency_contact_phone].filter(Boolean).join(" · ") || "Not set";
      const erDiagFallback = !p.isPatient && !p.canEditMedicalMeta && !circle.consent_settings?.caregiver_diagnosis ? "Private (patient choice)" : "N/A";
      const text = `ONCOLOGY ER CARD\nPatient: ${er.patient_name}\nDiagnosis: ${er.cancer_type || erDiagFallback} ${er.stage || ""}\nCycle: ${er.cycle_status}\nAllergies: ${er.allergies.join(", ") || "None"}\nMeds: ${er.active_medications.join(", ") || "None"}\nEmergency Contact: ${ecStr}\n${er.precaution_note}`;
      ns.notify.copyText(text);
    });
    document.getElementById("visit-copy-btn")?.addEventListener("click", () => {
      if (hudState.visitSummary?.printable_markdown) {
        ns.notify.copyText(hudState.visitSummary.printable_markdown);
      }
    });
    document.getElementById("visit-export-btn")?.addEventListener("click", async () => {
      try {
        const token = ns.api.getToken();
        const res = await fetch(`/api/care-circles/${circle.id}/visit-summary/export?days=28`, {
          headers: token ? { Authorization: `Bearer ${token}` } : {},
          credentials: "same-origin",
        });
        if (!res.ok) throw new Error("Export failed");
        const blob = await res.blob();
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = `oncocircle-visit-summary-28d.md`;
        a.click();
        URL.revokeObjectURL(url);
        ns.notify.toast("28-day visit brief downloaded (.md)", "success");
      } catch (err) {
        ns.notify.toast(err.message, "error");
      }
    });
    const applyVaultReportFilter = () => {
      const listEl = document.getElementById("vault-reports-list");
      if (!listEl) {
        renderVaultHud(circle);
        return;
      }
      ns.craft?.captureFlip?.("vault-reports", listEl);
      listEl.innerHTML = renderReportCardsHtml(filterVaultReports(hudState.reports || []), circle);
      const activeHost = document.getElementById("vault-active-chips-host");
      if (activeHost) {
        activeHost.innerHTML = renderActiveVaultFilterChipsHtml();
        bindActiveVaultChipListeners();
      }
      bindReportCardActions(circle);
      syncVaultStackBar(circle);
      ns.craft?.playFlip?.("vault-reports", listEl);
    };
    const syncVaultFilterPillUI = () => {
      document.querySelectorAll(".vault-filter-pill[data-vfilter]").forEach((p) => {
        p.classList.toggle("active", (p.dataset.vfilter || "all") === vaultFilter);
      });
    };
    function bindActiveVaultChipListeners() {
      document.querySelectorAll("#vault-active-chips-host [data-clear]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const kind = btn.dataset.clear;
          if (kind === "filter" || kind === "all") vaultFilter = "all";
          if (kind === "query" || kind === "all") {
            vaultQuery = "";
            const si = document.getElementById("vault-search-input");
            if (si) si.value = "";
          }
          syncVaultFilterPillUI();
          applyVaultReportFilter();
        });
      });
    }
    bindActiveVaultChipListeners();
    function bindVaultSuggestListeners() {
      document.querySelectorAll(".vault-suggest-chip").forEach((chip) => {
        chip.addEventListener("click", () => {
          const q = chip.dataset.q || "";
          vaultQuery = q;
          const si = document.getElementById("vault-search-input");
          if (si) {
            si.value = q;
            document.getElementById("vault-search-wrap")?.classList.add("is-expanded");
          }
          pushVaultRecentSearch(q);
          applyVaultReportFilter();
        });
      });
    }
    bindVaultSuggestListeners();
    document.querySelectorAll(".vault-filter-pill[data-vfilter]").forEach((pill) => {
      pill.addEventListener("click", () => {
        vaultFilter = pill.dataset.vfilter || "all";
        syncVaultFilterPillUI();
        applyVaultReportFilter();
      });
    });
    const searchEl = document.getElementById("vault-search-input");
    const searchWrap = document.getElementById("vault-search-wrap");
    const searchTrigger = document.getElementById("vault-search-trigger");
    if (searchEl) {
      ns.craft?.initExpandSearch?.(searchWrap, searchEl, searchTrigger);
      const runVaultSearch = () => {
        vaultQuery = searchEl.value;
        applyVaultReportFilter();
      };
      searchEl.addEventListener("input", ns.craft?.debounce ? ns.craft.debounce(runVaultSearch, 170) : runVaultSearch);
      searchEl.addEventListener("change", () => {
        if (searchEl.value.trim().length >= 2) {
          pushVaultRecentSearch(searchEl.value);
          const sh = document.getElementById("vault-suggestions-host");
          if (sh) {
            sh.innerHTML = renderVaultSuggestionsHtml();
            bindVaultSuggestListeners();
          }
        }
      });
    }
    document.getElementById("vault-stack-clear-btn")?.addEventListener("click", () => {
      selectedReportIds.clear();
      document.querySelectorAll(".report-select-chk").forEach((c) => {
        c.checked = false;
        c.closest(".report-card")?.classList.remove("craft-multi-selected");
      });
      syncVaultStackBar(circle);
    });
    document.getElementById("vault-stack-ai-btn")?.addEventListener("click", () => {
      const picked = (hudState.reports || []).filter((r) => isActiveReport(r) && selectedReportIds.has(r.id));
      if (!picked.length || !ns.agent?.openWithPrompt) return;
      const digest = picked
        .map((r) => `Report "${r.title}" (${r.category}): ${(r.biomarkers || []).map((b) => `${b.name} ${b.value} ${b.unit} [${b.flag}]`).join(", ") || r.ai_plain_summary || ""}`)
        .join("\n");
      ns.agent.openWithPrompt(`Compare and explain these ${picked.length} health reports together in clear, calm terms and list key questions for the oncologist:\n${digest}`);
    });
    bindReportCardActions(circle);
    syncVaultStackBar(circle);
    document.getElementById("vault-stack-clear-btn")?.addEventListener("click", () => {
      selectedReportIds.clear();
      document.querySelectorAll(".report-select-chk").forEach((c) => {
        c.checked = false;
        c.closest(".report-card")?.classList.remove("craft-multi-selected");
      });
      syncVaultStackBar(circle);
    });
    document.getElementById("vault-stack-ai-btn")?.addEventListener("click", () => {
      const picked = (hudState.reports || []).filter((r) => isActiveReport(r) && selectedReportIds.has(r.id));
      if (!picked.length || !ns.agent?.openWithPrompt) return;
      const digest = picked
        .map((r) => `Report "${r.title}" (${r.category}): ${(r.biomarkers || []).map((b) => `${b.name} ${b.value} ${b.unit} [${b.flag}]`).join(", ") || r.ai_plain_summary || ""}`)
        .join("\n");
      ns.agent.openWithPrompt(`Compare and explain these ${picked.length} health reports together in clear, calm terms and list key questions for the oncologist:\n${digest}`);
    });

    // Lazy-hydrate authorized photo thumbnails in Vault & ER only as they enter the viewport
    const photoImgs = document.querySelectorAll("#vault-photo-grid img[data-photo-url]");
    if (photoImgs.length && ns.api?.hydrateLazyPhotoImg) {
      photoImgs.forEach((img) => ns.api.hydrateLazyPhotoImg(img, img.dataset.photoUrl));
    }

    document.getElementById("vault-upload-photo-btn")?.addEventListener("click", () => {
      const backdrop = document.getElementById("modal-backdrop");
      const card = document.getElementById("modal-card");
      card.innerHTML = `
        <div class="modal-header"><h3>Tag Comparison Photo</h3><button type="button" class="icon-btn" id="vp-close">✕</button></div>
        <form id="vp-form" style="display:flex;flex-direction:column;gap:10px;">
          <input id="vp-file" class="input" type="file" accept="image/*" required />
          <input id="vp-site" class="input" required maxlength="80" placeholder="Body site (e.g. Right Chest Port, Left Forearm)" />
          <select id="vp-cat" class="input">
            <option value="radiation_skin">Radiation Skin Check</option>
            <option value="port_site">Chemo Port Site</option>
            <option value="oral_mucositis">Oral Mucositis</option>
            <option value="wound">Surgical Wound</option>
            <option value="other">Other</option>
          </select>
          <input id="vp-notes" class="input" maxlength="500" placeholder="Optional clinical observation" />
          <button type="submit" class="btn btn-primary">Upload &amp; Add to Timeline</button>
        </form>
      `;
      backdrop.classList.remove("hidden");
      document.getElementById("vp-close").onclick = () => backdrop.classList.add("hidden");
      document.getElementById("vp-form").onsubmit = async (e) => {
        e.preventDefault();
        const file = document.getElementById("vp-file").files?.[0];
        if (!file) return;
        try {
          const convId = circle.clinical_conversation_id || circle.primary_conversation_id;
          const att = await ns.attachments.uploadFile(file, convId, "attachment");
          await ns.api.post(`/api/care-circles/${circle.id}/photos`, {
            attachment_id: att.id,
            body_site: document.getElementById("vp-site").value.trim(),
            lesion_category: document.getElementById("vp-cat").value,
            notes: document.getElementById("vp-notes").value.trim() || null,
          });
          backdrop.classList.add("hidden");
          ns.notify.toast("Comparison photo added", "success");
          refreshHud();
        } catch (err) {
          ns.notify.toast(err.message, "error");
        }
      };
    });

    document.getElementById("vault-add-surv-btn")?.addEventListener("click", () => {
      const backdrop = document.getElementById("modal-backdrop");
      const card = document.getElementById("modal-card");
      const inThreeMonths = new Date(Date.now() + 90 * 86400 * 1000).toISOString().slice(0, 10);
      card.innerHTML = `
        <div class="modal-header"><h3>Add Surveillance Milestone</h3><button type="button" class="icon-btn" id="vs-close">✕</button></div>
        <form id="vs-form" style="display:flex;flex-direction:column;gap:10px;">
          <input id="vs-title" class="input" required maxlength="160" placeholder="e.g. 6-Month Restaging CT + CEA" />
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
            <select id="vs-mod" class="input">
              <option value="scan">Imaging Scan</option>
              <option value="blood_draw">Blood Draw / Marker</option>
              <option value="exam">Oncology Exam</option>
              <option value="mammogram">Mammogram</option>
              <option value="colonoscopy">Colonoscopy</option>
            </select>
            <input id="vs-int" class="input" type="number" min="1" max="60" value="6" placeholder="Interval (months)" />
          </div>
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
            <input id="vs-marker" class="input" maxlength="40" placeholder="Marker (CEA / CA-125 / PSA)" />
            <input id="vs-due" class="input" type="date" required value="${inThreeMonths}" />
          </div>
          <button type="submit" class="btn btn-primary">Schedule Surveillance</button>
        </form>
      `;
      backdrop.classList.remove("hidden");
      document.getElementById("vs-close").onclick = () => backdrop.classList.add("hidden");
      document.getElementById("vs-form").onsubmit = async (e) => {
        e.preventDefault();
        try {
          await ns.api.post(`/api/care-circles/${circle.id}/surveillance`, {
            title: document.getElementById("vs-title").value.trim(),
            modality: document.getElementById("vs-mod").value,
            interval_months: parseInt(document.getElementById("vs-int").value || "6", 10),
            marker_name: document.getElementById("vs-marker").value.trim() || null,
            due_at: new Date(`${document.getElementById("vs-due").value}T09:00:00Z`).toISOString(),
          });
          backdrop.classList.add("hidden");
          ns.notify.toast("Surveillance milestone scheduled", "success");
          refreshHud();
        } catch (err) {
          ns.notify.toast(err.message, "error");
        }
      };
    });

    document.querySelectorAll(".vault-surv-done").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          await ns.api.patch(`/api/surveillance/${btn.dataset.id}`, { status: "completed" });
          ns.notify.toast("Surveillance milestone completed", "success");
          refreshHud();
        } catch (err) {
          ns.notify.toast(err.message, "error");
        }
      });
    });
  }

  function openReportPreviewModal(circle, rep, focusReview = false) {
    const backdrop = document.getElementById("modal-backdrop");
    const card = document.getElementById("modal-card");
    const esc = ns.api.escapeHtml;
    const p = circlePerms(circle);
    const isImage = (rep.mime_type || "").startsWith("image/");
    const bioList = rep.biomarkers || [];
    const maxDec = bioList.reduce((acc, x) => {
      const parts = String(x.value ?? "").split(".");
      return Math.max(acc, parts[1] ? Math.min(2, parts[1].length) : 0);
    }, 1);
    const bioRows = bioList.length
      ? `<table class="agent-table" style="margin-bottom:10px;"><thead><tr><th>Marker</th><th class="num-col">Value</th><th>Unit</th><th>Ref Range</th><th>Original Text</th><th>Status</th></tr></thead><tbody>${bioList
          .map((b) => {
            const num = Number(b.value);
            const fmtVal = b.unit === "unreadable" ? "—" : (Number.isFinite(num) ? num.toFixed(maxDec) : esc(b.value));
            const needsRev = b.needs_review || b.flag === "needs_review";
            const statusHtml = needsRev
              ? `<span class="biomarker-pill needs_review">Needs human review</span>`
              : `<span class="biomarker-pill ${esc(b.flag)}">${esc(b.flag)}</span>`;
            return `<tr><td><strong>${esc(b.name)}</strong></td><td class="num-col"><strong>${fmtVal}</strong></td><td>${esc(b.unit || "—")}</td><td class="num-col">${esc(b.ref_range || "—")}</td><td><code>${esc(b.raw_text || "—")}</code></td><td>${statusHtml}</td></tr>`;
          })
          .join("")}</tbody></table>`
      : "";

    card.innerHTML = `
      <div class="modal-header">
        <div>
          <h3 style="margin:0;">${esc(rep.title)}</h3>
          <div style="font-size:0.78rem;color:var(--text-muted);margin-top:2px;">${esc(rep.category.toUpperCase())} · ${esc(rep.original_filename)}</div>
        </div>
        <button type="button" class="icon-btn" id="rprev-close">✕</button>
      </div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:10px;">
        ${
          rep.reviewed_at
            ? `<span class="triage-badge green">Reviewed by ${esc(rep.reviewed_by_name || "Doctor")}</span>`
            : `<span class="triage-badge amber">⏳ Pending Doctor Review</span>`
        }
      </div>
      ${bioRows}
      <div id="rprev-media-wrap" style="margin-bottom:10px;"></div>
      ${rep.extracted_text_preview ? `<div class="form-group"><label>Report Text / Notes</label><pre class="report-preview-pre">${esc(rep.extracted_text_preview)}</pre></div>` : ""}
      ${rep.ai_plain_summary ? `<div class="med-row" style="margin-bottom:10px;"><strong style="font-size:0.82rem;">Plain-English Summary</strong><div style="font-size:0.82rem;color:var(--text-secondary);">${highlightClinicalPhrases(rep.ai_plain_summary)}</div></div>` : ""}
      ${
        p.isClinician
          ? `<form id="rep-review-form" style="border-top:1px solid var(--border);padding-top:10px;margin-top:8px;">
               <div class="form-group"><label for="rep-review-note">Clinician Review Note (visible to Patient &amp; Team)</label><textarea id="rep-review-note" class="input" rows="2" maxlength="1000" placeholder="e.g. ANC 0.8 noted — maintain infection precautions, safe for supportive meds, recheck Dec 18.">${esc(rep.clinician_note || "")}</textarea></div>
               <button type="submit" id="rep-review-submit" class="btn btn-primary btn-full">✓ Mark Reviewed &amp; Save Note</button>
             </form>`
          : rep.clinician_note
          ? `<div class="clinician-note-box"><strong>Clinician Note (${esc(rep.reviewed_by_name || "Oncologist")}):</strong> ${highlightClinicalPhrases(rep.clinician_note)}</div>`
          : ""
      }
      <div class="clinical-disclaimer" style="margin-top:10px;">${esc(rep.disclaimer)}</div>
    `;
    backdrop.classList.remove("hidden");
    document.getElementById("rprev-close").onclick = () => backdrop.classList.add("hidden");

    if (isImage) {
      const mediaWrap = document.getElementById("rprev-media-wrap");
      const token = ns.api.getToken();
      fetch(`/api/reports/${rep.id}/download`, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
        credentials: "same-origin",
      })
        .then((res) => (res.ok ? res.blob() : null))
        .then((blob) => {
          if (!blob || !mediaWrap) return;
          const url = URL.createObjectURL(blob);
          const img = document.createElement("img");
          img.src = url;
          img.alt = rep.title;
          img.style.cssText = "max-width:100%;max-height:240px;border-radius:10px;border:1px solid var(--border);display:block;";
          mediaWrap.appendChild(img);
        })
        .catch(() => {});
    }

    const reviewForm = document.getElementById("rep-review-form");
    if (reviewForm) {
      if (focusReview) {
        setTimeout(() => document.getElementById("rep-review-note")?.focus(), 40);
      }
      reviewForm.onsubmit = async (e) => {
        e.preventDefault();
        const btn = document.getElementById("rep-review-submit");
        btn.disabled = true;
        try {
          await ns.api.post(`/api/reports/${rep.id}/review`, {
            clinician_note: document.getElementById("rep-review-note").value.trim() || null,
          });
          backdrop.classList.add("hidden");
          ns.notify.toast("Report marked reviewed & clinical note saved", "success");
          refreshHud();
        } catch (err) {
          ns.notify.toast(err.message, "error");
        } finally {
          btn.disabled = false;
        }
      };
    }
  }

  function syncChatRoomChrome(conv) {
    const c = activeCircle();
    const statusBanner = document.getElementById("chat-status-banner");
    const statusText = document.getElementById("chat-status-text");
    const proxyWrap = document.getElementById("ql-proxy-wrap");
    const me = ns.chat.getCurrentUser();

    if (statusBanner && statusText) {
      if (c && c.status_broadcast) {
        statusText.innerHTML = `<strong>Patient Status:</strong> ${ns.api.escapeHtml(c.status_broadcast)}`;
        statusBanner.classList.remove("hidden");
      } else if (conv && (conv.room_type === "clinical" || conv.room_type === "family")) {
        statusText.innerHTML = `<strong>Patient Status:</strong> Set a pinned update (e.g. resting after chemo)`;
        statusBanner.classList.remove("hidden");
      } else {
        statusBanner.classList.add("hidden");
      }
    }

    if (proxyWrap && me) {
      const isCg = c && (c.caregivers || []).some((g) => g.id === me.id);
      proxyWrap.classList.toggle("hidden", !isCg);
    }
    const role = me?.role || "patient";
    const quickBar = document.getElementById("chat-quick-bar");
    if (quickBar) quickBar.classList.toggle("hidden", role === "clinician" || role === "family" || role === "hospital_admin");
    const protoBar = document.getElementById("clin-protocols-bar");
    if (protoBar) protoBar.classList.toggle("hidden", role !== "clinician" || !conv);
    const statusEditBtn = document.getElementById("chat-status-edit-btn");
    if (statusEditBtn) statusEditBtn.classList.toggle("hidden", role !== "patient" && role !== "caregiver");
    const helpBtn = document.getElementById("chat-help-btn");
    if (helpBtn) helpBtn.classList.toggle("hidden", role === "clinician" || role === "hospital_admin" || role === "family");
  }

  function getProxyPatientId() {
    const chk = document.getElementById("ql-proxy-toggle");
    const c = activeCircle();
    if (chk && chk.checked && c) return c.patient_id;
    return null;
  }

  function openStatusModal(circle) {
    const backdrop = document.getElementById("modal-backdrop");
    const card = document.getElementById("modal-card");
    const esc = ns.api.escapeHtml;
    card.innerHTML = `
      <div class="modal-header"><h3>Update Patient Status Broadcast</h3><button type="button" class="icon-btn" id="st-close">✕</button></div>
      <div class="flag-chips" style="margin-bottom:10px;">
        <button type="button" class="flag-chip st-preset" data-val="Resting after chemo today — texts welcome, no calls please.">Resting after chemo</button>
        <button type="button" class="flag-chip st-preset" data-val="Feeling steady today — calls &amp; visits welcome.">Feeling steady today</button>
        <button type="button" class="flag-chip st-preset" data-val="At hospital infusion clinic — caregiver replying.">At clinic</button>
      </div>
      <input id="st-input" class="input" maxlength="240" value="${esc(circle.status_broadcast || "")}" placeholder="Enter pinned status message..." style="margin-bottom:12px;" />
      <div style="display:flex;gap:8px;">
        <button type="button" id="st-save" class="btn btn-primary" style="flex:1;">Save Broadcast</button>
        <button type="button" id="st-clear" class="btn btn-secondary">Clear</button>
      </div>
    `;
    backdrop.classList.remove("hidden");
    document.getElementById("st-close").onclick = () => backdrop.classList.add("hidden");
    card.querySelectorAll(".st-preset").forEach((b) => {
      b.onclick = () => (document.getElementById("st-input").value = b.dataset.val);
    });
    const saveStatus = async (val) => {
      try {
        const updated = await ns.api.patch(`/api/care-circles/${circle.id}/status`, { status_broadcast: val });
        const idx = circles.findIndex((x) => x.id === updated.id);
        if (idx >= 0) circles[idx] = updated;
        backdrop.classList.add("hidden");
        syncChatRoomChrome(ns.chat.getActiveConversation());
        if (activeSpace !== "chat") refreshHud();
        ns.notify.toast("Status broadcast updated", "success");
      } catch (err) {
        ns.notify.toast(err.message, "error");
      }
    };
    document.getElementById("st-save").onclick = () => saveStatus(document.getElementById("st-input").value.trim() || null);
    document.getElementById("st-clear").onclick = () => saveStatus(null);
  }

  async function openHelpBoardPanel() {
    const c = activeCircle();
    if (!c) return;
    ns.chat.openSidePanel("Help Request Board", async (body) => {
      let items = [];
      try {
        items = await ns.api.get(`/api/care-circles/${c.id}/help-requests`);
      } catch (err) {
        body.innerHTML = `<div class="error-banner">${ns.api.escapeHtml(err.message)}</div>`;
        return;
      }
      const esc = ns.api.escapeHtml;
      body.innerHTML = `
        <div class="editorial-portal-banner">
          <img src="/static/images/ui/family_help_banner.webp" alt="Family care tasks: calendar rides, warm meals, and groceries" width="640" height="380" loading="lazy" decoding="async" onerror="this.parentElement.style.display='none'" />
        </div>
        <form id="help-create-form" style="display:flex;flex-direction:column;gap:8px;">
          <input id="help-title" class="input" required placeholder="Need a ride, meal, or groceries..." />
          <div style="display:flex;gap:6px;">
            <select id="help-cat" class="input"><option value="ride">Ride</option><option value="meal">Meal</option><option value="groceries">Groceries</option><option value="errand">Errand</option></select>
            <button type="submit" class="btn btn-primary" style="white-space:nowrap;">Post Request</button>
          </div>
        </form>
        <div id="help-list" style="display:flex;flex-direction:column;gap:8px;">
          ${items.length ? items.map((h) => `
            <div class="med-row">
              <div style="display:flex;justify-content:space-between;align-items:center;">
                <strong>${esc(h.title)}</strong>
                <span class="role-pill">${esc(h.category)} · ${esc(h.status)}</span>
              </div>
              <div style="font-size:0.76rem;color:var(--text-muted);">Posted by ${esc(h.created_by_name)}${h.claimed_by_name ? ` · Claimed by ${esc(h.claimed_by_name)}` : ""}</div>
              <div style="display:flex;gap:6px;">
                ${h.status === "open" ? `<button type="button" class="btn btn-primary help-claim" data-id="${h.id}" style="min-height:30px;padding:3px 10px;font-size:0.76rem;">Claim Task</button>` : ""}
                ${h.status !== "completed" ? `<button type="button" class="btn btn-secondary help-done" data-id="${h.id}" style="min-height:30px;padding:3px 10px;font-size:0.76rem;">Mark Done</button>` : ""}
              </div>
            </div>
          `).join("") : `<div class="muted-state">No help requests yet.</div>`}
        </div>
      `;
      document.getElementById("help-create-form").onsubmit = async (e) => {
        e.preventDefault();
        try {
          await ns.api.post(`/api/care-circles/${c.id}/help-requests`, {
            title: document.getElementById("help-title").value.trim(),
            category: document.getElementById("help-cat").value,
          });
          openHelpBoardPanel();
        } catch (err) {
          ns.notify.toast(err.message, "error");
        }
      };
      body.querySelectorAll(".help-claim").forEach((b) => {
        b.onclick = () => {
          const rid = b.dataset.id;
          const cardEl = b.closest(".med-row");
          const prevCardHtml = cardEl ? cardEl.innerHTML : "";
          const meName = ns.chat?.getCurrentUser?.()?.display_name || "You";

          const applyOptimisticClaim = () => {
            if (!cardEl) return;
            const pill = cardEl.querySelector(".role-pill");
            if (pill) pill.textContent = pill.textContent.replace(/open$/i, "claimed");
            b.remove();
            const metaLine = cardEl.querySelector("div:nth-child(2)");
            if (metaLine && !metaLine.textContent.includes("Claimed by")) {
              metaLine.textContent = `${metaLine.textContent} · Claimed by ${meName}`;
            }
          };
          const restoreClaimCard = () => {
            if (!cardEl) return;
            cardEl.innerHTML = prevCardHtml;
            openHelpBoardPanel();
          };

          applyOptimisticClaim();
          const commitClaim = async () => {
            try {
              await ns.api.post(`/api/help-requests/${rid}/claim`, {});
              openHelpBoardPanel();
            } catch (err) {
              restoreClaimCard();
              throw err;
            }
          };
          if (ns.notify?.toastWithUndo) {
            ns.notify.toastWithUndo("Support task claimed", commitClaim, { onUndo: restoreClaimCard });
          } else {
            commitClaim().catch((err) => ns.notify.toast(err.message || "Failed to claim task", "error"));
          }
        };
      });
      body.querySelectorAll(".help-done").forEach((b) => {
        b.onclick = async () => {
          try {
            await ns.api.post(`/api/help-requests/${b.dataset.id}/complete`, {});
            openHelpBoardPanel();
          } catch (err) {
            ns.notify.toast(err.message || "Failed to complete help request", "error");
          }
        };
      });
    });
  }

  async function openPeerBuddyModal() {
    const backdrop = document.getElementById("modal-backdrop");
    const card = document.getElementById("modal-card");
    const esc = ns.api.escapeHtml;
    let buddies = [];
    try {
      buddies = await ns.api.get("/api/care-circles/peer-buddies");
    } catch (err) {
      ns.notify.toast(err.message, "error");
      return;
    }
    card.innerHTML = `
      <div class="modal-header"><h3>Peer Buddy Matching</h3><button type="button" class="icon-btn" id="pb-close">✕</button></div>
      <div class="editorial-portal-banner" style="margin-top:8px;">
        <img src="/static/images/ui/peer_buddy_banner.webp" alt="Connected survivor peer care circles" width="640" height="380" loading="lazy" decoding="async" onerror="this.parentElement.style.display='none'" />
      </div>
      <p style="font-size:0.84rem;color:var(--text-secondary);">Connect 1-on-1 with another patient navigating a similar diagnosis.</p>
      <div class="list-scroll">
        ${buddies.length ? buddies.map((b) => `
          <div class="list-row" style="justify-content:space-between;">
            <div style="text-align:left;">
              <strong>${esc(b.user.display_name)}</strong>
              <div style="font-size:0.78rem;color:var(--text-muted);">${esc(b.cancer_type || "Oncology peer")} ${b.same_cancer_match ? "· Same diagnosis match" : ""}</div>
            </div>
            <button type="button" class="btn btn-primary pb-connect" data-uid="${b.user.id}" style="min-height:32px;padding:4px 12px;font-size:0.78rem;">Connect</button>
          </div>
        `).join("") : `<div class="muted-state">No other patients opted in yet.</div>`}
      </div>
    `;
    backdrop.classList.remove("hidden");
    document.getElementById("pb-close").onclick = () => backdrop.classList.add("hidden");
    card.querySelectorAll(".pb-connect").forEach((btn) => {
      btn.onclick = async () => {
        try {
          const conv = await ns.api.post(`/api/care-circles/peer-buddy/${btn.dataset.uid}`, {});
          ns.chat.upsertConversation(conv);
          backdrop.classList.add("hidden");
          setMode("chat");
          await ns.chat.selectConversation(conv.id);
        } catch (err) {
          ns.notify.toast(err.message, "error");
        }
      };
    });
  }

  function openLogActivityModal(circle) {
    const backdrop = document.getElementById("modal-backdrop");
    const card = document.getElementById("modal-card");
    card.innerHTML = `
      <div class="modal-header"><h3>Log Daily Activity</h3><button type="button" class="icon-btn" id="act-close">✕</button></div>
      <form id="act-form">
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-bottom:10px;">
          <div><label>Water (ml)</label><input id="act-water" class="input" type="number" min="0" value="250" /></div>
          <div><label>Steps</label><input id="act-steps" class="input" type="number" min="0" value="500" /></div>
          <div><label>Walk / Stretch (min)</label><input id="act-move" class="input" type="number" min="0" value="10" /></div>
          <div><label>Sleep (hrs)</label><input id="act-sleep" class="input" type="number" step="0.5" min="0" max="24" placeholder="7.5" /></div>
        </div>
        <div class="form-group"><label>Meal / Nutrition</label><select id="act-nut" class="input"><option value="">No meal update</option><option value="full_meal">Full meal</option><option value="small_snack">Small snack</option><option value="fluids_only">Fluids only</option><option value="unable_to_eat">Unable to keep food down</option></select></div>
        <button type="submit" class="btn btn-primary btn-full">Save Activity</button>
      </form>
    `;
    backdrop.classList.remove("hidden");
    document.getElementById("act-close").onclick = () => backdrop.classList.add("hidden");
    document.getElementById("act-form").onsubmit = async (e) => {
      e.preventDefault();
      const s = document.getElementById("act-sleep").value;
      const nut = document.getElementById("act-nut").value;
      try {
        await ns.api.post(`/api/care-circles/${circle.id}/activities`, {
          water_ml: parseInt(document.getElementById("act-water").value || "0", 10),
          steps: parseInt(document.getElementById("act-steps").value || "0", 10),
          movement_minutes: parseInt(document.getElementById("act-move").value || "0", 10),
          sleep_hours: s ? parseFloat(s) : null,
          nutrition_status: nut || null,
        });
        backdrop.classList.add("hidden");
        ns.notify.toast("Activity saved", "success");
        refreshHud();
      } catch (err) {
        ns.notify.toast(err.message, "error");
      }
    };
  }

  function openSosModal() {
    const c = activeCircle();
    if (!c) {
      ns.notify.toast("Create or join a Care Circle first", "info");
      return;
    }
    const backdrop = document.getElementById("modal-backdrop");
    const card = document.getElementById("modal-card");
    card.innerHTML = `
      <div class="modal-header">
        <h3 style="color:var(--triage-red);margin:0;">Trigger Oncology Emergency SOS</h3>
        <button type="button" class="icon-btn" id="sos-close">✕</button>
      </div>
      <p style="font-size:0.86rem;color:var(--text-secondary);">Alerts linked Caregivers and Clinicians immediately with your latest vitals snapshot.</p>
      <div class="flag-chips" id="sos-tag-list" style="margin-bottom:10px;">
        <button type="button" class="flag-chip selected" data-tag="High Fever">High Fever</button>
        <button type="button" class="flag-chip" data-tag="Breathing Trouble">Breathing Trouble</button>
        <button type="button" class="flag-chip" data-tag="Severe Pain">Severe Pain</button>
        <button type="button" class="flag-chip" data-tag="Dizziness / Fall">Dizziness / Fall</button>
      </div>
      <input id="sos-reason" class="input" maxlength="280" value="Urgent help needed — please check in or start video consult." style="margin-bottom:12px;" />
      <button type="button" id="sos-confirm-btn" class="sos-btn" style="width:100%;min-height:46px;font-size:0.95rem;">SEND EMERGENCY SOS NOW</button>
    `;
    backdrop.classList.remove("hidden");
    document.getElementById("sos-close").onclick = () => backdrop.classList.add("hidden");
    card.querySelectorAll(".flag-chip").forEach((b) => b.addEventListener("click", () => b.classList.toggle("selected")));
    document.getElementById("sos-confirm-btn").onclick = async () => {
      const tags = Array.from(card.querySelectorAll(".flag-chip.selected")).map((b) => b.dataset.tag);
      const reason = document.getElementById("sos-reason").value.trim() || "Urgent SOS";
      try {
        await ns.api.post("/api/sos", { care_circle_id: c.id, reason, tags });
        backdrop.classList.add("hidden");
        ns.notify.toast("Emergency SOS sent to your Care Circle", "error", 5000);
        refreshHud();
      } catch (err) {
        ns.notify.toast(err.message, "error");
      }
    };
  }

  async function openQrShareModal(circle) {
    const backdrop = document.getElementById("modal-backdrop");
    const card = document.getElementById("modal-card");
    const esc = ns.api.escapeHtml;

    const renderState = (data) => {
      const active = Boolean(data && data.active && data.share_url);
      const fullUrl = active ? `${window.location.origin}${data.share_url}` : "";
      const qrSvg = active && ns.qrcode ? ns.qrcode.renderSvg(fullUrl, 196) : "";
      const hrs = active ? Math.max(1, Math.round((data.ttl_seconds || 0) / 3600)) : 0;
      card.innerHTML = `
        <div class="modal-header">
          <h3>Cross-State Visiting-Doctor QR Brief</h3>
          <button type="button" class="icon-btn" id="qr-share-close">✕</button>
        </div>
        <div class="qr-share-box">
          <div style="font-size:0.82rem;color:var(--text-secondary);">
            Generate a temporary Redis-expiring read-only link for an out-of-state ER or specialist. Includes EN/HI/TE/TA switcher, allergies, chemo regimen, tumor size trend &amp; active meds — no login needed.
          </div>
          ${
            active
              ? `<div style="display:flex;flex-direction:column;align-items:center;gap:8px;padding:12px;background:#f8fafc;border:1px solid var(--border);border-radius:14px;">
                  ${qrSvg}
                  <span class="triage-badge green">Active · Expires in ~${hrs}h</span>
                  <div style="display:flex;gap:6px;flex-wrap:wrap;justify-content:center;width:100%;">
                    <button type="button" id="qr-copy-url-btn" class="btn btn-secondary" style="min-height:32px;font-size:0.78rem;">Copy Link</button>
                    <a href="${esc(data.share_url)}" target="_blank" rel="noopener" class="btn btn-primary" style="min-height:32px;font-size:0.78rem;text-decoration:none;display:inline-flex;align-items:center;">Open Brief ↗</a>
                    <button type="button" id="qr-revoke-btn" class="btn btn-danger" style="min-height:32px;font-size:0.78rem;">Revoke Now</button>
                  </div>
                </div>`
              : `<div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
                  <label for="qr-ttl-sel" style="font-size:0.8rem;font-weight:700;">Auto-Expire After:</label>
                  <select id="qr-ttl-sel" class="input" style="max-width:150px;">
                    <option value="4">4 Hours</option>
                    <option value="24" selected>24 Hours</option>
                    <option value="72">3 Days</option>
                    <option value="168">7 Days</option>
                  </select>
                  <button type="button" id="qr-generate-btn" class="btn btn-primary" style="flex:1;">Generate Expiring QR Code</button>
                </div>`
          }
        </div>
      `;
      document.getElementById("qr-share-close").onclick = () => backdrop.classList.add("hidden");
      document.getElementById("qr-generate-btn")?.addEventListener("click", async () => {
        try {
          const ttlHours = parseInt(document.getElementById("qr-ttl-sel")?.value || "24", 10) || 24;
          const created = await ns.api.post(`/api/care-circles/${circle.id}/share-link`, { ttl_hours: ttlHours });
          ns.notify.toast("Expiring QR link generated", "success");
          renderState(created);
        } catch (err) {
          ns.notify.toast(err.message, "error");
        }
      });
      document.getElementById("qr-copy-url-btn")?.addEventListener("click", () => ns.notify.copyText(fullUrl));
      document.getElementById("qr-revoke-btn")?.addEventListener("click", async () => {
        try {
          const revoked = await ns.api.del(`/api/care-circles/${circle.id}/share-link`);
          ns.notify.toast("QR link revoked immediately", "info");
          renderState(revoked);
        } catch (err) {
          ns.notify.toast(err.message, "error");
        }
      });
    };

    card.innerHTML = `<div class="modal-header"><h3>Cross-State Visiting-Doctor QR Brief</h3><button type="button" class="icon-btn" id="qr-share-close">✕</button></div><div class="muted-state">Checking active Redis share token…</div>`;
    backdrop.classList.remove("hidden");
    document.getElementById("qr-share-close").onclick = () => backdrop.classList.add("hidden");
    try {
      const current = await ns.api.get(`/api/care-circles/${circle.id}/share-link`);
      renderState(current);
    } catch (err) {
      card.innerHTML = `<div class="modal-header"><h3>QR Share Error</h3><button type="button" class="icon-btn" id="qr-share-close">✕</button></div><div class="error-banner">${esc(err.message)}</div>`;
      document.getElementById("qr-share-close").onclick = () => backdrop.classList.add("hidden");
    }
  }

  function openErEditModal(circle) {
    const backdrop = document.getElementById("modal-backdrop");
    const card = document.getElementById("modal-card");
    const esc = ns.api.escapeHtml;
    card.innerHTML = `
      <div class="modal-header"><h3>Edit Medical &amp; ER Card Info</h3><button type="button" class="icon-btn" id="er-ed-close">✕</button></div>
      <form id="er-ed-form" style="display:flex;flex-direction:column;gap:10px;">
        <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:8px;">
          <div><label for="er-ed-cancer" style="font-size:0.78rem;">Cancer Type</label><input id="er-ed-cancer" class="input" maxlength="120" value="${esc(circle.cancer_type || "")}" placeholder="e.g. Breast Cancer" /></div>
          <div><label for="er-ed-stage" style="font-size:0.78rem;">Stage</label><input id="er-ed-stage" class="input" maxlength="60" value="${esc(circle.stage || "")}" placeholder="e.g. Stage II" /></div>
          <div>
            <label for="er-ed-sex" style="font-size:0.78rem;">Biological Sex</label>
            <select id="er-ed-sex" class="input">
              <option value="" ${!circle.biological_sex ? "selected" : ""}>Auto / Unset</option>
              <option value="female" ${circle.biological_sex === "female" ? "selected" : ""}>Female</option>
              <option value="male" ${circle.biological_sex === "male" ? "selected" : ""}>Male</option>
            </select>
          </div>
        </div>
        <div><label for="er-ed-allergies" style="font-size:0.78rem;">Drug Allergies (comma-separated)</label><input id="er-ed-allergies" class="input" value="${esc((circle.allergies || []).join(", "))}" placeholder="e.g. Penicillin, Sulfa" /></div>
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;">
          <div><label for="er-ed-ec-name" style="font-size:0.78rem;">Emergency Contact Name</label><input id="er-ed-ec-name" class="input" maxlength="80" value="${esc(circle.emergency_contact_name || "")}" placeholder="e.g. Mark (Spouse)" /></div>
          <div><label for="er-ed-ec-phone" style="font-size:0.78rem;">Emergency Contact Phone</label><input id="er-ed-ec-phone" class="input" type="tel" inputmode="tel" autocomplete="tel" maxlength="40" value="${esc(circle.emergency_contact_phone || "")}" placeholder="e.g. +91-98450-12345" /></div>
        </div>
        <div id="er-ed-err" class="ux-inline-err hidden"></div>
        <button type="submit" class="btn btn-primary btn-full">Save ER Card Info</button>
      </form>
    `;
    backdrop.classList.remove("hidden");
    document.getElementById("er-ed-close").onclick = () => backdrop.classList.add("hidden");
    document.getElementById("er-ed-form").onsubmit = async (e) => {
      e.preventDefault();
      const ecPhone = document.getElementById("er-ed-ec-phone").value.trim();
      const errBox = document.getElementById("er-ed-err");
      if (ecPhone && ecPhone.replace(/\D/g, "").length < 7) {
        if (errBox) {
          errBox.textContent = "Emergency Contact Phone needs at least 7 digits (for example: +91-98450-12345).";
          errBox.classList.remove("hidden");
        }
        document.getElementById("er-ed-ec-phone").focus();
        return;
      }
      errBox?.classList.add("hidden");
      const rawAllergies = document.getElementById("er-ed-allergies").value || "";
      const allergies = rawAllergies.split(",").map((s) => s.trim()).filter(Boolean);
      try {
        await ns.api.patch(`/api/care-circles/${circle.id}`, {
          cancer_type: document.getElementById("er-ed-cancer").value.trim() || null,
          stage: document.getElementById("er-ed-stage").value.trim() || null,
          biological_sex: document.getElementById("er-ed-sex")?.value || null,
          allergies,
          emergency_contact_name: document.getElementById("er-ed-ec-name").value.trim() || null,
          emergency_contact_phone: document.getElementById("er-ed-ec-phone").value.trim() || null,
        });
        backdrop.classList.add("hidden");
        ns.notify.toast("ER Emergency Card updated", "success");
        refreshHud();
      } catch (err) {
        ns.notify.toast(err.message, "error");
      }
    };
  }

  function openAddCycleModal(circle) {
    const backdrop = document.getElementById("modal-backdrop");
    const card = document.getElementById("modal-card");
    const todayIso = new Date().toISOString().slice(0, 10);
    card.innerHTML = `
      <div class="modal-header"><h3>Add Treatment Cycle</h3><button type="button" class="icon-btn" id="cy-close">✕</button></div>
      <form id="cy-form">
        <div class="form-group"><label for="cy-mod">Treatment Type</label><select id="cy-mod" class="input"><option value="chemotherapy">Chemotherapy</option><option value="radiation">Radiation</option><option value="immunotherapy">Immunotherapy</option><option value="targeted">Targeted Therapy</option><option value="followup">Follow-Up</option></select></div>
        <div class="form-group"><label for="cy-reg">Regimen Name</label><input id="cy-reg" class="input" required placeholder="e.g. FOLFOX, AC-T" /></div>
        <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:8px;margin-bottom:12px;">
          <div><label for="cy-num" style="font-size:0.78rem;">Cycle #</label><input id="cy-num" class="input" type="number" min="1" value="1" /></div>
          <div><label for="cy-tot" style="font-size:0.78rem;">Total Cycles</label><input id="cy-tot" class="input" type="number" min="1" value="6" /></div>
          <div><label for="cy-len" style="font-size:0.78rem;">Length (days)</label><input id="cy-len" class="input" type="number" min="1" value="21" /></div>
        </div>
        <div class="form-group"><label for="cy-start">Cycle Start Date (for accurate Cycle Day)</label><input id="cy-start" class="input" type="date" value="${todayIso}" /></div>
        <div class="form-group"><label for="cy-loc">Clinic / Location</label><input id="cy-loc" class="input" placeholder="e.g. Daycare Ward B" /></div>
        <button type="submit" class="btn btn-primary btn-full">Save Cycle</button>
      </form>
    `;
    backdrop.classList.remove("hidden");
    document.getElementById("cy-close").onclick = () => backdrop.classList.add("hidden");
    document.getElementById("cy-form").onsubmit = async (e) => {
      e.preventDefault();
      const startVal = document.getElementById("cy-start").value;
      try {
        await ns.api.post(`/api/care-circles/${circle.id}/cycles`, {
          modality: document.getElementById("cy-mod").value,
          regimen_name: document.getElementById("cy-reg").value.trim(),
          cycle_number: parseInt(document.getElementById("cy-num").value, 10),
          total_cycles: parseInt(document.getElementById("cy-tot").value, 10),
          cycle_length_days: parseInt(document.getElementById("cy-len").value, 10),
          start_date: startVal ? new Date(`${startVal}T08:00:00Z`).toISOString() : null,
          location: document.getElementById("cy-loc").value.trim() || null,
        });
        backdrop.classList.add("hidden");
        ns.notify.toast("Treatment cycle added", "success");
        refreshHud();
      } catch (err) {
        ns.notify.toast(err.message, "error");
      }
    };
  }

  function openAddMedModal(circle) {
    const backdrop = document.getElementById("modal-backdrop");
    const card = document.getElementById("modal-card");
    card.innerHTML = `
      <div class="modal-header"><h3>Add Medication</h3><button type="button" class="icon-btn" id="med-close">✕</button></div>
      <form id="med-form">
        <div class="form-group"><label for="med-name">Medication Name</label><input id="med-name" class="input" required placeholder="e.g. Ondansetron" /></div>
        <div class="form-group"><label for="med-dose">Dosage</label><input id="med-dose" class="input" required placeholder="e.g. 8 mg" /></div>
        <div class="form-group"><label for="med-times">Daily reminder times (local HH:MM)</label><input id="med-times" class="input" value="08:00, 20:00" /></div>
        <div class="form-group"><label for="med-inst">Instructions</label><input id="med-inst" class="input" placeholder="e.g. Take 30m after meal" /></div>
        <label for="med-crit" class="toggle-row" style="margin-bottom:12px;"><span>Critical med (alert caregiver if missed)</span><input id="med-crit" type="checkbox" /></label>
        <button type="submit" class="btn btn-primary btn-full">Save Medication</button>
      </form>
    `;
    backdrop.classList.remove("hidden");
    document.getElementById("med-close").onclick = () => backdrop.classList.add("hidden");
    document.getElementById("med-form").onsubmit = async (e) => {
      e.preventDefault();
      const times = document.getElementById("med-times").value.split(",").map((s) => s.trim()).filter(Boolean);
      try {
        await ns.api.post(`/api/care-circles/${circle.id}/medications`, {
          name: document.getElementById("med-name").value.trim(),
          dosage: document.getElementById("med-dose").value.trim(),
          schedule_times: times.length ? times : ["08:00"],
          instructions: document.getElementById("med-inst").value.trim() || null,
          is_critical: document.getElementById("med-crit").checked,
        });
        backdrop.classList.add("hidden");
        ns.notify.toast("Medication saved", "success");
        refreshHud();
      } catch (err) {
        ns.notify.toast(err.message, "error");
      }
    };
  }

  function openAddAppointmentModal(circle) {
    const backdrop = document.getElementById("modal-backdrop");
    const card = document.getElementById("modal-card");
    const tomorrow = new Date(Date.now() + 24 * 60 * 60 * 1000);
    const defaultLocal = new Date(tomorrow.getTime() - tomorrow.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
    card.innerHTML = `
      <div class="modal-header"><h3>Schedule Oncology Appointment</h3><button type="button" class="icon-btn" id="appt-close">✕</button></div>
      <form id="appt-form">
        <div class="form-group"><label>Title</label><input id="appt-title" class="input" required maxlength="140" placeholder="e.g. Cycle 3 Infusion or Lab Draw" /></div>
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-bottom:10px;">
          <div><label>Type</label><select id="appt-type" class="input"><option value="oncologist_visit">Oncologist Visit</option><option value="chemo_infusion">Chemo Infusion</option><option value="lab_draw">Lab Draw</option><option value="imaging_scan">Imaging Scan</option><option value="radiation">Radiation</option><option value="other">Other</option></select></div>
          <div><label>Date &amp; Time</label><input id="appt-when" class="input" type="datetime-local" required value="${defaultLocal}" /></div>
          <div><label>Clinic / Location</label><input id="appt-loc" class="input" maxlength="140" placeholder="e.g. Cancer Center Wing B" /></div>
          <div><label>Doctor / Nurse</label><input id="appt-doc" class="input" maxlength="100" placeholder="e.g. Dr. Mehta" /></div>
        </div>
        <div class="form-group"><label>Prep Notes</label><input id="appt-prep" class="input" maxlength="500" placeholder="e.g. Fasting lab draw, bring ER card" /></div>
        <button type="submit" class="btn btn-primary btn-full">Save Appointment</button>
      </form>
    `;
    backdrop.classList.remove("hidden");
    document.getElementById("appt-close").onclick = () => backdrop.classList.add("hidden");
    document.getElementById("appt-form").onsubmit = async (e) => {
      e.preventDefault();
      const dtVal = document.getElementById("appt-when").value;
      try {
        await ns.api.post(`/api/care-circles/${circle.id}/appointments`, {
          title: document.getElementById("appt-title").value.trim(),
          appointment_type: document.getElementById("appt-type").value,
          scheduled_at: new Date(dtVal).toISOString(),
          location: document.getElementById("appt-loc").value.trim() || null,
          doctor_name: document.getElementById("appt-doc").value.trim() || null,
          prep_notes: document.getElementById("appt-prep").value.trim() || null,
        });
        backdrop.classList.add("hidden");
        ns.notify.toast("Appointment scheduled", "success");
        refreshHud();
      } catch (err) {
        ns.notify.toast(err.message, "error");
      }
    };
  }

  function openUploadReportModal(circle) {
    const backdrop = document.getElementById("modal-backdrop");
    const card = document.getElementById("modal-card");
    card.innerHTML = `
      <div class="modal-header"><h3>Upload Medical Report</h3><button type="button" class="icon-btn" id="rep-close">✕</button></div>
      <form id="rep-form">
        <div class="form-group"><label>Report Title</label><input id="rep-title" class="input" required placeholder="e.g. Cycle 3 Pre-Chemo CBC" /></div>
        <div class="form-group"><label>Category</label><select id="rep-cat" class="input"><option value="cbc">CBC / Bloodwork</option><option value="cmp">CMP / Metabolic Panel</option><option value="pathology">Pathology</option><option value="imaging">CT / PET / MRI Imaging</option><option value="discharge">Discharge Summary</option><option value="prescription">Prescription</option></select></div>
        <div class="form-group">
          <label>PDF, Text, or Image File</label>
          <div id="rep-dropzone" class="craft-dropzone">
            <input id="rep-file" class="craft-dropzone-input" type="file" required accept=".pdf,.txt,.csv,.md,.png,.jpg,.jpeg,.webp" />
            <span id="rep-drop-label" class="craft-dropzone-label">Drop PDF, TXT, or lab image here — or click to browse</span>
          </div>
        </div>
        <div class="form-group"><label>Key Numbers / Photo Notes <span style="font-weight:400;color:var(--text-muted);">(optional — helpful for lab photos)</span></label><textarea id="rep-notes" class="input" rows="2" maxlength="10000" placeholder="e.g. WBC 1.9, ANC 0.8, Hemoglobin 10.4, Platelets 115"></textarea></div>
        <div style="font-size:0.76rem;color:#92400e;background:#fffbeb;border:1px solid #fde68a;border-radius:8px;padding:7px 9px;margin-bottom:10px;">
          <label style="display:flex;align-items:flex-start;gap:7px;cursor:${circlePerms(circle).isPatient ? "default" : "pointer"};margin:0;">
            <input id="rep-hold" type="checkbox" checked ${circlePerms(circle).isPatient ? "disabled" : ""} style="margin-top:2px;" />
            <span><strong>Held for doctor walkthrough (default):</strong> ${circlePerms(circle).isPatient ? "You can download your own file, while app interpretations stay hidden until your doctor explains it." : "Patient sees only <em>&ldquo;Your doctor will explain this&rdquo;</em> until an assigned clinician releases it with all 4 plain-language answers."}</span>
          </label>
        </div>
        <button type="submit" id="rep-submit" class="btn btn-primary btn-full craft-magnetic">Upload &amp; Analyze</button>
      </form>
    `;
    backdrop.classList.remove("hidden");
    ns.craft?.bindFileDropzone?.(document.getElementById("rep-dropzone"), document.getElementById("rep-file"), document.getElementById("rep-drop-label"));
    ns.craft?.bindMagneticButtons?.(card);
    document.getElementById("rep-close").onclick = () => backdrop.classList.add("hidden");
    document.getElementById("rep-form").onsubmit = async (e) => {
      e.preventDefault();
      const f = document.getElementById("rep-file").files?.[0];
      if (!f) return;
      const btn = document.getElementById("rep-submit");
      btn.disabled = true;
      btn.textContent = "Analyzing...";
      const fd = new FormData();
      fd.append("title", document.getElementById("rep-title").value.trim());
      fd.append("category", document.getElementById("rep-cat").value);
      fd.append("hold_for_clinician_review", document.getElementById("rep-hold")?.checked !== false ? "true" : "false");
      const notes = document.getElementById("rep-notes")?.value.trim();
      if (notes) fd.append("notes", notes);
      fd.append("file", f);
      try {
        await ns.api.upload(`/api/care-circles/${circle.id}/reports`, fd);
        backdrop.classList.add("hidden");
        ns.notify.toast("Report uploaded & biomarkers analyzed", "success");
        refreshHud();
      } catch (err) {
        ns.notify.toast(err.message, "error");
      } finally {
        btn.disabled = false;
        btn.textContent = "Upload & Analyze";
      }
    };
  }

  async function openTeamModal(circle) {
    const backdrop = document.getElementById("modal-backdrop");
    const card = document.getElementById("modal-card");
    const [users, audits] = await Promise.all([
      ns.api.get("/api/users").catch(() => []),
      ns.api.get(`/api/care-circles/${circle.id}/audit-logs?limit=15`).catch(() => []),
    ]);
    const esc = ns.api.escapeHtml;
    const p = circlePerms(circle);
    const me = p.me;
    const isPatient = p.isPatient;
    const existingIds = new Set([circle.patient_id, ...circle.caregivers.map((x) => x.id), ...(circle.family_members || []).map((x) => x.id), ...circle.clinicians.map((x) => x.id)]);
    const candidates = users.filter((u) => !existingIds.has(u.id) && (u.role === "caregiver" || u.role === "clinician" || u.role === "family"));
    const teamMembersHtml = `
      <div class="form-group">
        <label>Linked Care Circle Members</label>
        <div style="display:flex;flex-wrap:wrap;gap:6px;">
          <span class="role-pill">Patient: ${esc(circle.patient?.display_name || "Patient")}</span>
          ${circle.caregivers.map((g) => `<span class="role-pill">Caregiver: ${esc(g.display_name)}</span>`).join("")}
          ${(circle.family_members || []).map((f) => `<span class="role-pill">Family: ${esc(f.display_name)}</span>`).join("")}
          ${circle.clinicians.map((d) => `<span class="role-pill">Clinician: ${esc(d.display_name)}</span>`).join("")}
        </div>
      </div>
    `;

    card.innerHTML = `
      <div class="modal-header"><h3>Care Circle Team, Consent &amp; Audit</h3><button type="button" class="icon-btn" id="team-close">✕</button></div>
      ${teamMembersHtml}
      ${p.canEditMedicalMeta ? `
      <div class="form-group">
        <div style="font-size:0.84rem;font-weight:700;margin-bottom:6px;">Medical Profile &amp; ER Contacts</div>
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-bottom:8px;">
          <label class="ux-field"><span class="ux-field-label">Cancer Type</span><input id="cc-cancer-type" class="input" placeholder="e.g. Breast Cancer" value="${esc(circle.cancer_type || "")}" /></label>
          <label class="ux-field"><span class="ux-field-label">Allergies <span class="ux-opt-tag">Comma-separated</span></span><input id="cc-allergies" class="input" placeholder="e.g. Penicillin, Sulfa" value="${esc((circle.allergies || []).join(", "))}" /></label>
          <label class="ux-field"><span class="ux-field-label">Emergency Contact Name</span><input id="cc-ec-name" class="input" placeholder="e.g. Mark (Spouse)" value="${esc(circle.emergency_contact_name || "")}" /></label>
          <label class="ux-field"><span class="ux-field-label">Emergency Contact Phone</span><input id="cc-ec-phone" class="input" type="tel" inputmode="tel" autocomplete="tel" placeholder="e.g. +91-98450-12345" value="${esc(circle.emergency_contact_phone || "")}" /></label>
        </div>
        <div id="cc-meta-err" class="ux-inline-err hidden" style="margin-bottom:6px;"></div>
        <button type="button" id="cc-save-meta" class="btn btn-secondary btn-full">Save Medical Profile</button>
      </div>
      ${candidates.length ? `
      <div class="form-group">
        <label for="cc-add-user">Add Caregiver or Clinician</label>
        <div style="display:flex;gap:6px;">
          <select id="cc-add-user" class="input">${candidates.map((u) => `<option value="${u.id}" data-role="${esc(u.role)}">${esc(u.display_name)} (${esc(u.role)})</option>`).join("")}</select>
          <select id="cc-add-role" class="input" style="max-width:125px;"><option value="caregiver">Caregiver</option><option value="family">Family</option><option value="clinician">Clinician</option></select>
          <button type="button" id="cc-add-btn" class="btn btn-primary">Add Member</button>
        </div>
      </div>` : `<div style="font-size:0.78rem;color:var(--text-muted);margin-bottom:10px;">No unlinked caregiver or clinician accounts available yet.</div>`}` : `
      <div class="med-row" style="margin-bottom:10px;">
        <div style="font-size:0.82rem;"><strong>Patient:</strong> ${esc(circle.patient?.display_name || "Patient")} · <strong>Diagnosis:</strong> ${esc(circle.cancer_type || "Not set")}</div>
        <div style="font-size:0.78rem;color:var(--text-muted);">Medical metadata, team additions, and privacy consents are managed by the patient or assigned clinician.</div>
      </div>`}
      ${isPatient ? `
      <div class="ux-settings-group">
        <div class="ux-settings-group-hdr">
          <strong>Privacy &amp; Role Visibility</strong>
          <span>Saved automatically · logged to PHI audit</span>
        </div>
        <label class="toggle-row"><span>Caregivers can view diagnosis &amp; stage</span><input class="cc-consent craft-switch" data-key="caregiver_diagnosis" type="checkbox" ${circle.consent_settings.caregiver_diagnosis ? "checked" : ""} /></label>
        <label class="toggle-row"><span>Caregivers can view lab reports</span><input class="cc-consent craft-switch" data-key="caregiver_reports" type="checkbox" ${circle.consent_settings.caregiver_reports ? "checked" : ""} /></label>
        <label class="toggle-row"><span>Caregivers can view symptom logs</span><input class="cc-consent craft-switch" data-key="caregiver_symptoms" type="checkbox" ${circle.consent_settings.caregiver_symptoms ? "checked" : ""} /></label>
        <label class="toggle-row"><span>Caregivers receive medication alerts</span><input class="cc-consent craft-switch" data-key="caregiver_meds" type="checkbox" ${circle.consent_settings.caregiver_meds ? "checked" : ""} /></label>
        <label class="toggle-row"><span>Hospital Admin Upload-Only Drop-Box Mode (hide translated labs)</span><input class="cc-consent craft-switch" data-key="hospital_admin_dropbox_only" type="checkbox" ${circle.consent_settings.hospital_admin_dropbox_only ? "checked" : ""} /></label>
      </div>` : ""}
      <div style="font-size:0.8rem;font-weight:700;margin-top:8px;">Recent PHI Access Audit Trail</div>
      <div class="list-scroll" style="max-height:150px;">
        ${audits.length ? audits.map((a) => `<div style="font-size:0.75rem;padding:4px 0;border-bottom:1px solid var(--border);">${esc(a.actor_name)} (${esc(a.actor_role)}) · <strong>${esc(a.action)}</strong> · ${esc(a.resource_type)}</div>`).join("") : `<div style="font-size:0.76rem;color:var(--text-muted);">No audit entries yet.</div>`}
      </div>
    `;
    backdrop.classList.remove("hidden");
    ns.craft?.bindToggleStates?.(card);
    ns.craft?.initCharLimits?.(card);
    document.getElementById("team-close").onclick = () => backdrop.classList.add("hidden");
    const userSel = document.getElementById("cc-add-user");
    const roleSel = document.getElementById("cc-add-role");
    if (userSel && roleSel) {
      const syncRole = () => {
        const chosenRole = userSel.options[userSel.selectedIndex]?.dataset.role;
        if (chosenRole === "caregiver" || chosenRole === "clinician" || chosenRole === "family") roleSel.value = chosenRole;
      };
      syncRole();
      userSel.addEventListener("change", syncRole);
    }
    const saveMetaBtn = document.getElementById("cc-save-meta");
    saveMetaBtn?.addEventListener("click", async () => {
      const ecPhone = (document.getElementById("cc-ec-phone").value || "").trim();
      const metaErr = document.getElementById("cc-meta-err");
      if (ecPhone && ecPhone.replace(/\D/g, "").length < 7) {
        if (metaErr) {
          metaErr.textContent = "Emergency Contact Phone needs at least 7 digits (for example: +91-98450-12345).";
          metaErr.classList.remove("hidden");
        }
        document.getElementById("cc-ec-phone").focus();
        return;
      }
      metaErr?.classList.add("hidden");
      const allergies = (document.getElementById("cc-allergies").value || "").split(",").map((s) => s.trim()).filter(Boolean);
      const runSaveMeta = async () => {
        await ns.api.patch(`/api/care-circles/${circle.id}`, {
          cancer_type: document.getElementById("cc-cancer-type").value.trim() || null,
          allergies,
          emergency_contact_name: document.getElementById("cc-ec-name").value.trim() || null,
          emergency_contact_phone: ecPhone || null,
        });
        ns.notify.toast("Care Circle profile updated", "success");
        refreshHud();
      };
      try {
        if (ns.craft?.withButtonProgress) {
          await ns.craft.withButtonProgress(saveMetaBtn, runSaveMeta, { loadingLabel: "Saving…", doneLabel: "Saved" });
        } else {
          await runSaveMeta();
        }
      } catch (err) {
        ns.notify.toast(err.message, "error");
      }
    });
    document.getElementById("cc-add-btn")?.addEventListener("click", async () => {
      try {
        await ns.api.post(`/api/care-circles/${circle.id}/members`, {
          user_id: document.getElementById("cc-add-user").value,
          circle_role: document.getElementById("cc-add-role").value,
        });
        const convs = await ns.api.get("/api/conversations").catch(() => null);
        if (convs) ns.chat.setConversations(convs);
        backdrop.classList.add("hidden");
        ns.notify.toast("Member added to Care Rooms", "success");
        refreshHud();
      } catch (err) {
        ns.notify.toast(err.message, "error");
      }
    });
    card.querySelectorAll(".cc-consent").forEach((chk) => {
      chk.addEventListener("change", async () => {
        try {
          const updated = await ns.api.patch(`/api/care-circles/${circle.id}/consent`, { [chk.dataset.key]: chk.checked });
          if (updated?.consent_settings) circle.consent_settings = updated.consent_settings;
          ns.notify.toast("Consent choice recorded in audit log", "success");
        } catch (err) {
          chk.checked = !chk.checked;
          ns.notify.toast(err.message, "error");
        }
      });
    });
  }

  async function runInlineQuickLog(action, extra = {}) {
    const c = activeCircle();
    if (!c) {
      ns.notify.toast("Open a Care Circle first", "info");
      return;
    }
    const conv = ns.chat.getActiveConversation();
    try {
      const res = await ns.api.post(`/api/care-circles/${c.id}/quick-log`, {
        action,
        conversation_id: conv ? conv.id : null,
        ...extra,
      });
      if (res.message) ns.chat.upsertMessageLocally(res.message);
      ns.notify.toast(res.logged_text || "Logged", "success");
    } catch (err) {
      ns.notify.toast(err.message, "error");
    }
  }

  function toggleVoiceDictation() {
    const btn = document.getElementById("ql-dictate-btn");
    const labelEl = btn?.querySelector(".voice-pill-label") || btn;
    const input = document.getElementById("message-input");
    const Rec = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!Rec) {
      ns.notify.toast("Voice-to-Text requires Chrome or Edge browser", "info");
      return;
    }
    if (speechRec) {
      speechRec.stop();
      speechRec = null;
      btn?.classList.remove("recording");
      if (labelEl) labelEl.textContent = "Dictate";
      return;
    }
    speechRec = new Rec();
    speechRec.lang = "en-US";
    speechRec.interimResults = false;
    btn?.classList.add("recording");
    if (labelEl) labelEl.textContent = "Listening...";
    speechRec.onresult = (e) => {
      const transcript = e.results?.[0]?.[0]?.transcript || "";
      if (input && transcript) {
        input.value = (input.value ? input.value + " " : "") + transcript;
        input.focus();
      }
    };
    speechRec.onend = () => {
      speechRec = null;
      btn?.classList.remove("recording");
      if (labelEl) labelEl.textContent = "Dictate";
    };
    speechRec.onerror = () => {
      speechRec = null;
      btn?.classList.remove("recording");
      if (labelEl) labelEl.textContent = "Dictate";
    };
    speechRec.start();
  }

  function bindWebSocketEvents() {
    ns.ws.on("sos.triggered", (data) => {
      activeSosAlert = data;
      ns.notify.playChime();
      ns.notify.toast(`${data.title}: ${data.details || ""}`, "error", 8000);
      renderSosBanner();
      if (activeSpace !== "chat") refreshHud({ background: true });
    });
    ns.ws.on("sos.acknowledged", (data) => {
      activeSosAlert = data;
      ns.notify.toast(`${data.responder_name || "Care team"} acknowledged SOS`, "success", 5000);
      renderSosBanner();
      if (activeSpace !== "chat") refreshHud({ background: true });
    });
    ns.ws.on("sos.resolved", (data) => {
      clearResolvedAlert(data?.id);
      ns.notify.toast(`Alert resolved by ${data?.responder_name || "clinician"}`, "success", 4500);
      if (activeSpace !== "chat" && activeSpace !== "clinician") refreshHud({ background: true });
    });
    ns.ws.on("triage.alert", (data) => {
      ns.notify.playChime();
      ns.notify.toast(`${data.title}: ${data.details || ""}`, data.severity === "red" ? "error" : "info", 6500);
      renderSosBanner();
      if (activeSpace !== "chat") refreshHud({ background: true });
    });
    ns.ws.on("circle.status_updated", (data) => {
      const c = circles.find((x) => x.id === data.care_circle_id);
      if (c) c.status_broadcast = data.status_broadcast;
      syncChatRoomChrome(ns.chat.getActiveConversation());
      if (activeSpace !== "chat") refreshHud({ background: true });
    });
    ns.ws.on("activity.updated", () => {
      if (activeSpace === "today") refreshHud({ background: true });
    });
    ns.ws.on("med.reminder_due", (data) => {
      ns.notify.playChime();
      ns.notify.toast(`Medication due: ${data.name} (${data.dosage})`, "info", 6000);
    });
    ns.ws.on("med.missed_escalated", (data) => {
      ns.notify.playChime();
      ns.notify.toast(
        `Missed critical dose: ${data.name || "Medication"}${data.dosage ? ` (${data.dosage})` : ""}`,
        "error",
        7000
      );
      renderSosBanner();
      if (activeSpace !== "chat") refreshHud({ background: true });
    });
    ns.ws.on("help.updated", (data) => {
      const sidePanel = document.getElementById("side-panel");
      const sideTitle = document.getElementById("side-panel-title");
      if (
        sidePanel &&
        !sidePanel.classList.contains("hidden") &&
        sideTitle?.textContent === "Help Request Board"
      ) {
        openHelpBoardPanel();
      }
      if (activeSpace !== "chat") refreshHud({ background: true });
      if (data?.title && data?.status) {
        ns.notify.toast(`Help request "${data.title}" → ${data.status}`, "info", 3500);
      }
    });
    ns.ws.on("report.analyzed", () => {
      if (activeSpace !== "chat") refreshHud({ background: true });
    });
    ns.ws.on("report.reviewed", (rep) => {
      ns.notify.toast(`Report reviewed by ${rep.reviewed_by_name || "your clinician"}`, "success", 5000);
      if (activeSpace !== "chat") refreshHud({ background: true });
    });
    ns.ws.on("clinical.updated", () => {
      if (activeSpace !== "chat") refreshHud({ background: true });
    });
    ns.ws.on("rx.updated", () => {
      if (activeSpace !== "chat") refreshHud({ background: true });
    });
    ns.ws.on("queue.updated", () => {
      if (activeSpace !== "chat") refreshHud({ background: true });
    });
    ns.ws.on("billing.updated", () => {
      if (activeSpace !== "chat") refreshHud({ background: true });
    });
    ns.ws.on("calendar.updated", () => {
      if (activeSpace !== "chat") refreshHud({ background: true });
    });
  }

  function bindSpotlightCards() {
    const hudEl = document.getElementById("medical-hud-view");
    if (!hudEl || hudEl.dataset.spotlightBound) return;
    hudEl.dataset.spotlightBound = "1";
    hudEl.addEventListener("pointermove", (e) => {
      const card = e.target.closest(".hud-card");
      if (!card) return;
      const rect = card.getBoundingClientRect();
      card.style.setProperty("--spot-x", `${e.clientX - rect.left}px`);
      card.style.setProperty("--spot-y", `${e.clientY - rect.top}px`);
    });
  }

  function bindStaticControls() {
    bindSpotlightCards();
    ns.craft?.bindElasticScroll?.(document.getElementById("medical-hud-view"));
    requestAnimationFrame(updatePillGlider);
    setTimeout(updatePillGlider, 120);
    if (document.fonts && document.fonts.ready) {
      document.fonts.ready.then(() => requestAnimationFrame(updatePillGlider)).catch(() => {});
    }
    window.addEventListener("resize", () => requestAnimationFrame(updatePillGlider));
    document.getElementById("mode-admin-btn")?.addEventListener("click", () => setMode("admin"));
    document.getElementById("mode-clinician-btn")?.addEventListener("click", () => setMode("clinician"));
    document.getElementById("mode-hud-btn")?.addEventListener("click", () => setMode("today"));
    document.getElementById("mode-chat-btn")?.addEventListener("click", () => setMode("chat"));
    document.getElementById("mode-vault-btn")?.addEventListener("click", () => setMode("vault"));
    document.getElementById("sos-trigger-btn")?.addEventListener("click", openSosModal);
    document.getElementById("peer-buddy-btn")?.addEventListener("click", openPeerBuddyModal);
    document.getElementById("chat-help-btn")?.addEventListener("click", openHelpBoardPanel);
    document.getElementById("chat-status-edit-btn")?.addEventListener("click", () => {
      const c = activeCircle();
      if (c) openStatusModal(c);
    });

    const easyBtn = document.getElementById("easy-read-toggle-btn");
    if (localStorage.getItem("oncocircle_easy_read") === "true") {
      document.body.classList.add("easy-read-mode");
      if (easyBtn) easyBtn.classList.add("btn-primary");
    }
    easyBtn?.addEventListener("click", () => {
      const apply = () => {
        const on = document.body.classList.toggle("easy-read-mode");
        localStorage.setItem("oncocircle_easy_read", on ? "true" : "false");
        easyBtn.classList.toggle("btn-primary", on);
        requestAnimationFrame(updatePillGlider);
        ns.api.patch("/api/users/me", { easy_read_mode: on }).catch(() => {});
        ns.notify.toast(on ? "Easy-Read Comfort Text (A+) enabled" : "Default text size restored", "info");
      };
      if (ns.craft?.animateModeSwitch) ns.craft.animateModeSwitch(apply);
      else apply();
    });

    document.getElementById("chat-copy-ai-btn")?.addEventListener("click", () => {
      const btn = document.getElementById("chat-copy-ai-btn");
      const c = activeCircle();
      const conv = ns.chat.getActiveConversation();
      if (!conv) {
        ns.notify.toast("Open a Care Room first", "info");
        return;
      }
      if (c) {
        const payloads = buildFeaturePayloads(c);
        ns.notify.openCopyForAiMenu(btn, payloads.chat);
      } else {
        const title = ns.chat.getConversationTitle(conv);
        ns.notify.openCopyForAiMenu(btn, {
          convId: conv.id,
          markdown: `# Room: ${title}`,
          prompt: `Summarize recent messages in "${title}" and draft a supportive reply.`,
        });
      }
    });

    const chatHints = [
      "I took my morning meds and drank 500ml water.",
      "Feeling mild fatigue today — resting comfortably.",
      "Could someone help with a ride for my next appointment?",
      "Temperature is normal today and appetite is steady.",
    ];
    let chatHintIdx = 0;
    const chatGhostBtn = document.getElementById("chat-ghost-fill-btn");
    const chatGhostText = document.getElementById("chat-ghost-text");
    if (chatGhostBtn && chatGhostText) {
      let paused = false;
      chatGhostBtn.addEventListener("mouseenter", () => (paused = true));
      chatGhostBtn.addEventListener("mouseleave", () => (paused = false));
      chatGhostBtn.addEventListener("click", () => {
        const inp = document.getElementById("message-input");
        if (inp) {
          inp.value = chatGhostText.textContent || "";
          inp.focus();
          inp.dispatchEvent(new Event("input"));
        }
      });
      setInterval(() => {
        if (paused || document.activeElement?.id === "message-input") return;
        chatHintIdx = (chatHintIdx + 1) % chatHints.length;
        chatGhostText.textContent = chatHints[chatHintIdx];
      }, 5200);
    }

    const neuroBtn = document.getElementById("neuropathy-toggle-btn");
    if (localStorage.getItem("oncocircle_neuropathy") === "true") {
      document.body.classList.add("neuropathy-mode");
      if (neuroBtn) neuroBtn.classList.add("btn-primary");
    }
    neuroBtn?.addEventListener("click", () => {
      const apply = () => {
        const on = document.body.classList.toggle("neuropathy-mode");
        localStorage.setItem("oncocircle_neuropathy", on ? "true" : "false");
        neuroBtn.classList.toggle("btn-primary", on);
        requestAnimationFrame(updatePillGlider);
        ns.api.patch("/api/users/me", { neuropathy_mode: on }).catch(() => {});
        ns.notify.toast(on ? "Big-Tap Neuropathy Mode enabled" : "Standard sizing restored", "info");
      };
      if (ns.craft?.animateModeSwitch) ns.craft.animateModeSwitch(apply);
      else apply();
    });

    document.getElementById("ql-water-btn")?.addEventListener("click", () => {
      if (ns.notify?.toastWithUndo) {
        ns.notify.toastWithUndo("Logging +250 ml water to Care Room…", () => runInlineQuickLog("water", { water_ml: 250 }));
      } else {
        runInlineQuickLog("water", { water_ml: 250 });
      }
    });
    document.getElementById("ql-med-btn")?.addEventListener("click", async () => {
      const c = activeCircle();
      if (!c) {
        ns.notify.toast("Open a Care Circle first", "info");
        return;
      }
      const meds = hudState.meds && hudState.meds.length ? hudState.meds : await ns.api.get(`/api/care-circles/${c.id}/medications`).catch(() => []);
      const pending = meds.find((m) => !m.taken_today);
      if (!pending) {
        ns.notify.toast(meds.length ? "All of today's scheduled medications are already marked taken" : "No scheduled medications yet — add one under Today & Activity", "info");
        return;
      }
      await runInlineQuickLog("med_taken", { medication_id: pending.id });
    });
    document.getElementById("ql-dictate-btn")?.addEventListener("click", toggleVoiceDictation);
    document.getElementById("ql-pain-btn")?.addEventListener("click", () => {
      const backdrop = document.getElementById("modal-backdrop");
      const card = document.getElementById("modal-card");
      card.innerHTML = `
        <div class="modal-header"><h3>Log Pain Level (0–10)</h3><button type="button" class="icon-btn" id="qp-close">✕</button></div>
        <div class="flag-chips" style="margin-bottom:12px;">
          <button type="button" class="flag-chip qp-preset" data-val="1">1 · Mild</button>
          <button type="button" class="flag-chip qp-preset" data-val="4">4 · Moderate</button>
          <button type="button" class="flag-chip qp-preset" data-val="7">7 · Strong</button>
          <button type="button" class="flag-chip qp-preset" data-val="9">9 · Severe</button>
        </div>
        <label class="slider-row" style="margin-bottom:14px;"><span>Pain</span><input id="qp-slider" type="range" min="0" max="10" value="4" /><strong id="qp-val">4</strong></label>
        <button type="button" id="qp-save" class="btn btn-primary btn-full">Save Pain Log</button>
      `;
      backdrop.classList.remove("hidden");
      const slider = document.getElementById("qp-slider");
      const out = document.getElementById("qp-val");
      slider.oninput = () => (out.textContent = slider.value);
      card.querySelectorAll(".qp-preset").forEach((b) => {
        b.onclick = () => {
          slider.value = b.dataset.val;
          out.textContent = b.dataset.val;
        };
      });
      document.getElementById("qp-close").onclick = () => backdrop.classList.add("hidden");
      document.getElementById("qp-save").onclick = async () => {
        const val = parseInt(slider.value, 10) || 0;
        backdrop.classList.add("hidden");
        await runInlineQuickLog("pain", { pain_score: val });
      };
    });

    document.getElementById("sos-banner-ack-btn")?.addEventListener("click", async () => {
      if (!activeSosAlert) return;
      await ns.api.post(`/api/alerts/${activeSosAlert.id}/acknowledge`, {});
      activeSosAlert.status = "acknowledged";
      renderSosBanner();
      if (activeSpace !== "chat") refreshHud();
    });

    document.getElementById("sos-banner-resolve-btn")?.addEventListener("click", () => {
      if (!activeSosAlert) return;
      const targetId = activeSosAlert.id;
      if (ns.clinician?.openResolveAlertModal) {
        ns.clinician.openResolveAlertModal(targetId, activeSosAlert.title || "RED Alert", () => {
          clearResolvedAlert(targetId);
          if (activeSpace !== "chat") refreshHud();
        });
      }
    });

    document.getElementById("sos-banner-call-btn")?.addEventListener("click", async () => {
      const c = activeCircle();
      const convId = activeSosAlert?.snapshot?.conversation_id || c?.clinical_conversation_id || c?.primary_conversation_id;
      if (!convId) return;
      const conv = ns.chat.getConversations().find((x) => x.id === convId);
      const otherMember = conv?.members?.find((m) => m.user.id !== ns.chat.getCurrentUser()?.id)?.user;
      if (conv && conv.type === "private") {
        ns.webrtc.startCall(conv.id, ns.chat.getConversationTitle(conv), "video");
      } else if (otherMember) {
        const direct = await ns.api.post("/api/conversations", { type: "private", member_ids: [otherMember.id] });
        ns.chat.upsertConversation(direct);
        ns.webrtc.startCall(direct.id, otherMember.display_name, "video");
      } else {
        ns.notify.toast("Link a care member first to start a 1:1 video consult", "info");
      }
    });
  }

  ns.medical = {
    setMode,
    updatePillGlider,
    setActiveCircleId: (id) => {
      activeCircleId = id;
    },
    isDemoMode,
    refreshHud,
    syncChatRoomChrome,
    clearResolvedAlert,
    getProxyPatientId,
    bindWebSocketEvents,
    bindStaticControls,
  };
})(window.LanApp);
