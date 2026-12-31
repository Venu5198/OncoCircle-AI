/* Login & registration page logic */
(function () {
  const { api } = window.LanApp;
  api.applyTheme("light");

  let portalInfo = null;
  const portalPromise = api
    .getPortalInfo()
    .then((info) => {
      portalInfo = info;
      return info;
    })
    .catch(() => null);

  // Redirect if already signed in (and matches this portal's role when locked)
  if (api.hasValidToken ? api.hasValidToken() : api.getToken()) {
    Promise.all([
      portalPromise,
      api.get("/api/auth/me", { skipAuthRedirect: true }).catch(() => null),
    ]).then(([portal, me]) => {
      if (!me) {
        api.setToken(null);
        return;
      }
      if (portal?.is_locked && portal.portal_role && me.role !== portal.portal_role) {
        api.setToken(null);
        return;
      }
      window.location.href = "/";
    });
  }

  const tabs = document.querySelectorAll(".auth-tab");
  const loginForm = document.getElementById("login-form");
  const registerForm = document.getElementById("register-form");
  const claimForm = document.getElementById("claim-form");
  const errorBanner = document.getElementById("auth-error");

  function setActiveTab(target) {
    let activeBtn = null;
    tabs.forEach((t) => {
      const active = t.dataset.tab === target;
      t.classList.toggle("active", active);
      t.setAttribute("aria-selected", active ? "true" : "false");
      if (active) activeBtn = t;
    });
    loginForm.classList.toggle("hidden", target !== "login");
    registerForm.classList.toggle("hidden", target !== "register");
    if (claimForm) claimForm.classList.toggle("hidden", target !== "claim");
    const tabBar = document.querySelector(".auth-tabs");
    if (tabBar && activeBtn && window.LanApp?.craft?.animateSegPill) {
      requestAnimationFrame(() => window.LanApp.craft.animateSegPill(tabBar, activeBtn, "auth-tabs"));
    } else if (tabBar && activeBtn && window.LanApp?.craft?.animateUnderlineSweep) {
      requestAnimationFrame(() => window.LanApp.craft.animateUnderlineSweep(tabBar, activeBtn, "auth-tabs"));
    }
  }

  function initClaimOtpBoxes() {
    const grid = document.getElementById("claim-otp-grid");
    const hiddenCode = document.getElementById("claim-code");
    if (!grid || !hiddenCode) return;
    const cells = Array.from(grid.querySelectorAll(".craft-otp-cell"));
    const syncHidden = () => {
      const joined = cells.map((c) => c.value.trim().toUpperCase()).join("");
      hiddenCode.value = joined;
      cells.forEach((c) => c.classList.toggle("has-val", Boolean(c.value)));
    };
    const fillFrom = (startIdx, rawStr) => {
      const clean = String(rawStr || "").toUpperCase().replace(/[^A-Z0-9]/g, "");
      if (!clean) return;
      let cursor = startIdx;
      for (let k = 0; k < clean.length && cursor < cells.length; k += 1) {
        cells[cursor].value = clean[k];
        cursor += 1;
      }
      syncHidden();
      const focusIdx = Math.min(cursor, cells.length - 1);
      cells[focusIdx].focus();
    };
    cells.forEach((cell, idx) => {
      cell.addEventListener("input", () => {
        const clean = cell.value.toUpperCase().replace(/[^A-Z0-9]/g, "");
        if (clean.length > 1) {
          fillFrom(idx, clean);
          return;
        }
        cell.value = clean;
        syncHidden();
        if (clean && idx < cells.length - 1) {
          cells[idx + 1].focus();
        }
      });
      cell.addEventListener("keydown", (e) => {
        if (e.key === "Backspace" && !cell.value && idx > 0) {
          e.preventDefault();
          cells[idx - 1].value = "";
          syncHidden();
          cells[idx - 1].focus();
        } else if (e.key === "ArrowLeft" && idx > 0) {
          e.preventDefault();
          cells[idx - 1].focus();
        } else if (e.key === "ArrowRight" && idx < cells.length - 1) {
          e.preventDefault();
          cells[idx + 1].focus();
        }
      });
      cell.addEventListener("paste", (e) => {
        const txt = (e.clipboardData || window.clipboardData)?.getData("text");
        if (!txt) return;
        e.preventDefault();
        fillFrom(idx, txt);
      });
    });
  }
  initClaimOtpBoxes();

  function setBtnLabel(btn, text) {
    const labelSpan = btn ? btn.querySelector("span:not(.aurai-cta-arrow)") : null;
    if (labelSpan) {
      labelSpan.textContent = text;
    } else if (btn) {
      btn.textContent = text;
    }
  }

  function formatAuthError(msg) {
    const raw = String(msg || "Sign in failed");
    const low = raw.toLowerCase();
    if (low.includes("invalid username") || low.includes("incorrect") || low.includes("credentials")) {
      return "Incorrect username or password — check Caps Lock, or switch to the Hospital Claim tab if onboarding with a Claim PIN.";
    }
    if (low.includes("already activated") || low.includes("use normal sign in")) {
      return raw;
    }
    if (low.includes("claim")) {
      return "Check your username & 8-character Claim Code (no spaces), or ask Hospital Intake for a new Claim PIN.";
    }
    if (low.includes("already")) {
      return "That username is already taken — try adding numbers or initials (e.g. maya_lin2).";
    }
    return raw;
  }

  function showError(msg, requiredPort = null) {
    if (!msg) {
      errorBanner.classList.add("hidden");
      errorBanner.textContent = "";
      return;
    }
    errorBanner.textContent = formatAuthError(msg);
    if (requiredPort) {
      const jumpBtn = document.createElement("button");
      jumpBtn.type = "button";
      jumpBtn.textContent = `Open Port ${requiredPort} →`;
      jumpBtn.style.cssText =
        "margin-left:8px;padding:3px 9px;border-radius:999px;border:1px solid currentColor;background:transparent;color:inherit;font-size:0.76rem;font-weight:700;cursor:pointer;vertical-align:middle;";
      jumpBtn.addEventListener("click", () => {
        const u = new URL(window.location.href);
        u.port = String(requiredPort);
        u.pathname = "/login";
        window.location.href = u.toString();
      });
      errorBanner.appendChild(jumpBtn);
    }
    errorBanner.classList.remove("hidden");
  }

  function bindPasswordRules(inputId, boxId) {
    const inp = document.getElementById(inputId);
    const box = document.getElementById(boxId);
    if (!inp || !box) return;
    const update = () => {
      const val = inp.value || "";
      const lenOk = val.length >= 6;
      const trimOk = val.length > 0 && val.trim() === val;
      const lenEl = box.querySelector('[data-rule="len"]');
      const spEl = box.querySelector('[data-rule="nospace"]');
      if (lenEl) {
        lenEl.classList.toggle("pass", lenOk);
        lenEl.textContent = `${lenOk ? "✓" : "○"} At least 6 characters`;
      }
      if (spEl) {
        spEl.classList.toggle("pass", trimOk);
        spEl.textContent = `${trimOk ? "✓" : "○"} No leading/trailing spaces`;
      }
    };
    inp.addEventListener("input", update);
  }
  bindPasswordRules("reg-password", "reg-pw-rules");
  bindPasswordRules("claim-password", "claim-pw-rules");

  const initialTab = new URLSearchParams(window.location.search).get("tab");
  if (initialTab === "register" || initialTab === "login" || initialTab === "claim") {
    setActiveTab(initialTab);
  } else {
    const activeInitial = document.querySelector(".auth-tabs .auth-tab.active");
    const tabBar = document.querySelector(".auth-tabs");
    if (tabBar && activeInitial && window.LanApp?.craft?.animateSegPill) {
      requestAnimationFrame(() => window.LanApp.craft.animateSegPill(tabBar, activeInitial, "auth-tabs"));
    } else if (tabBar && activeInitial && window.LanApp?.craft?.animateUnderlineSweep) {
      requestAnimationFrame(() => window.LanApp.craft.animateUnderlineSweep(tabBar, activeInitial, "auth-tabs"));
    }
  }

  tabs.forEach((tab) => {
    tab.addEventListener("click", () => {
      showError("");
      setActiveTab(tab.dataset.tab);
    });
  });

  loginForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    showError("");
    const btn = document.getElementById("login-submit");
    btn.disabled = true;
    setBtnLabel(btn, "Signing in...");
    try {
      const res = await api.post(
        "/api/auth/login",
        {
          username: document.getElementById("login-username").value,
          password: document.getElementById("login-password").value,
        },
        { skipAuthRedirect: true }
      );
      api.setToken(res.access_token);
      window.location.href = "/";
    } catch (err) {
      showError(err.message, err.requiredPort);
    } finally {
      btn.disabled = false;
      setBtnLabel(btn, "Sign In");
    }
  });

  const roleBtns = document.querySelectorAll("#reg-role-selector .role-opt, #reg-staff-role-selector .role-opt");
  const staffWrap = document.getElementById("reg-staff-wrap");
  const staffToggle = document.getElementById("reg-staff-toggle");
  const inviteInput = document.getElementById("reg-invite-code");
  const roleInput = document.getElementById("reg-role");
  const specWrap = document.getElementById("reg-specialty-wrap");
  const patientWrap = document.getElementById("reg-patient-wrap");
  function selectRegistrationRole(role) {
    const isStaff = role === "clinician" || role === "hospital_admin";
    roleBtns.forEach((x) => x.classList.toggle("active", x.dataset.role === role));
    if (roleInput) roleInput.value = role;
    if (staffWrap) staffWrap.classList.toggle("hidden", !isStaff);
    if (specWrap) specWrap.classList.toggle("hidden", role === "patient");
    if (patientWrap) patientWrap.classList.toggle("hidden", role !== "patient");
    if (inviteInput && !isStaff) inviteInput.value = "";
  }
  if (staffToggle && staffWrap) {
    staffToggle.addEventListener("click", () => {
      const opening = staffWrap.classList.contains("hidden");
      if (opening) {
        selectRegistrationRole("clinician");
      } else {
        selectRegistrationRole("patient");
      }
    });
  }
  roleBtns.forEach((b) => {
    b.addEventListener("click", () => {
      if (b.disabled) return;
      selectRegistrationRole(b.dataset.role);
    });
  });

  function renderPortalUI(portal) {
    if (!portal) return;
    const strip = document.getElementById("portal-switch-strip");
    if (strip && portal.role_ports) {
      const shortNames = {
        patient: "Patient",
        caregiver: "Caregiver",
        family: "Family",
        clinician: "Clinician",
        hospital_admin: "Admin",
      };
      const labelEl = document.createElement("span");
      labelEl.textContent = "Role Portals:";
      labelEl.style.fontWeight = "600";
      strip.replaceChildren(labelEl);
      const entries = [
        ...Object.entries(portal.role_ports).map(([r, p]) => [shortNames[r] || r, p, portal.portal_role === r]),
      ];
      entries.forEach(([label, port, isCurrent]) => {
        const a = document.createElement("a");
        const u = new URL(window.location.href);
        u.port = String(port);
        u.pathname = "/login";
        a.href = u.toString();
        a.textContent = `${port} ${label}`;
        a.style.cssText = isCurrent
          ? "padding:2px 7px;border-radius:999px;background:rgba(13,148,136,0.14);color:#0f766e;font-weight:700;text-decoration:none;border:1px solid rgba(13,148,136,0.35);"
          : "padding:2px 7px;border-radius:999px;background:var(--bg-surface);color:var(--text-muted);text-decoration:none;border:1px solid var(--border);";
        strip.appendChild(a);
      });
    }

    if (portal.is_locked && portal.portal_role) {
      const banner = document.getElementById("portal-banner");
      if (banner) {
        banner.innerHTML = "";
        const left = document.createElement("span");
        left.textContent = `${portal.portal_label} · Port ${portal.portal_port}`;
        const right = document.createElement("span");
        right.textContent = "Role-locked";
        right.style.cssText = "font-size:0.72rem;opacity:0.8;font-weight:500;";
        banner.append(left, right);
        banner.classList.remove("hidden");
        banner.style.display = "flex";
      }
      document.title = `${portal.portal_label} — OncoCircle AI`;
      const subtitle = document.querySelector(".auth-subtitle");
      if (subtitle) {
        subtitle.textContent = `Sign in or create a ${portal.portal_label} account on Port ${portal.portal_port}`;
      }
      selectRegistrationRole(portal.portal_role);
      roleBtns.forEach((b) => {
        const match = b.dataset.role === portal.portal_role;
        b.disabled = !match;
        b.style.opacity = match ? "1" : "0.4";
        b.style.cursor = match ? "pointer" : "not-allowed";
      });
      const claimTab = document.querySelector('.auth-tab[data-tab="claim"]');
      if (claimTab && portal.portal_role !== "patient") {
        claimTab.classList.add("hidden");
        if (claimTab.classList.contains("active")) {
          setActiveTab("login");
        }
      }
    }
  }
  portalPromise.then(renderPortalUI);

  registerForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    showError("");
    const btn = document.getElementById("register-submit");
    btn.disabled = true;
    setBtnLabel(btn, "Creating account...");
    const selectedRole = roleInput ? roleInput.value : "patient";
    const specEl = document.getElementById("reg-specialty");
    const bioSexEl = document.getElementById("reg-biological-sex");
    const biologicalSex = selectedRole === "patient" && bioSexEl ? bioSexEl.value : null;
    try {
      const res = await api.post(
        "/api/auth/register",
        {
          username: document.getElementById("reg-username").value,
          display_name: document.getElementById("reg-display-name").value,
          password: document.getElementById("reg-password").value,
          role: selectedRole,
          invite_code:
            (selectedRole === "clinician" || selectedRole === "hospital_admin") && inviteInput && inviteInput.value.trim()
              ? inviteInput.value.trim()
              : null,
          specialty: specEl && specEl.value.trim() ? specEl.value.trim() : null,
          biological_sex: biologicalSex,
        },
        { skipAuthRedirect: true }
      );
      api.setToken(res.access_token);
      if (selectedRole === "patient") {
        const cancerType = document.getElementById("reg-cancer-type")?.value.trim() || null;
        const stage = document.getElementById("reg-stage")?.value.trim() || null;
        const rawAllergies = document.getElementById("reg-allergies")?.value || "";
        const allergies = rawAllergies.split(",").map((s) => s.trim()).filter(Boolean);
        const ecName = document.getElementById("reg-ec-name")?.value.trim() || null;
        const ecPhone = document.getElementById("reg-ec-phone")?.value.trim() || null;
        await api
          .post(
            "/api/care-circles",
            {
              cancer_type: cancerType,
              stage,
              biological_sex: biologicalSex,
              allergies,
              emergency_contact_name: ecName,
              emergency_contact_phone: ecPhone,
            },
            { skipAuthRedirect: true }
          )
          .catch(() => {});
      }
      window.location.href = "/";
    } catch (err) {
      showError(err.message, err.requiredPort);
    } finally {
      btn.disabled = false;
      setBtnLabel(btn, "Create Account");
    }
  });

  claimForm?.addEventListener("submit", async (e) => {
    e.preventDefault();
    showError("");
    const otpCells = Array.from(document.querySelectorAll("#claim-otp-grid .craft-otp-cell"));
    const codeInput = document.getElementById("claim-code");
    const otpVal = otpCells.map((c) => c.value.trim().toUpperCase()).join("");
    if (otpVal.length >= 4 && codeInput) {
      codeInput.value = otpVal;
    }
    const finalCode = (codeInput?.value || "").trim().toUpperCase();
    if (finalCode.length < 4) {
      showError("Please enter your Hospital Claim Code");
      otpCells[0]?.focus();
      return;
    }
    const btn = document.getElementById("claim-submit");
    btn.disabled = true;
    setBtnLabel(btn, "Activating...");
    try {
      const res = await api.post(
        "/api/auth/claim",
        {
          username: document.getElementById("claim-username").value,
          claim_code: finalCode,
          new_password: document.getElementById("claim-password").value,
        },
        { skipAuthRedirect: true }
      );
      api.setToken(res.access_token);
      window.location.href = "/";
    } catch (err) {
      showError(err.message, err.requiredPort);
    } finally {
      btn.disabled = false;
      setBtnLabel(btn, "Activate Care Circle");
    }
  });
})();
