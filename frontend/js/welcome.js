/* OncoCircle AI Welcome Page — Solvane Curtain Reveal, Theme Toggle & Feature Sheet */
(function () {
  const { api } = window.LanApp;
  const root = document.documentElement;
  const loader = document.getElementById("welcome-loader");

  // Single bright White theme across the whole application
  api.applyTheme("light");

  // If user already has an active session, update primary CTA to go straight to dashboard
  if (api.hasValidToken && api.hasValidToken()) {
    api
      .get("/api/auth/me", { skipAuthRedirect: true })
      .then(() => {
        const cta = document.getElementById("welcome-primary-cta");
        const label = document.getElementById("welcome-cta-label");
        const signin = document.getElementById("welcome-signin-link");
        if (cta) cta.href = "/";
        if (label) label.textContent = "Open Care Circle";
        if (signin) {
          signin.href = "/";
          signin.textContent = "Dashboard";
        }
      })
      .catch(() => {
        api.setToken(null);
      });
  }

  // Frosted Glass + Curtain Reveal Footer scroll reaction
  const footerEl = document.getElementById("welcome-footer");
  if (footerEl && typeof IntersectionObserver !== "undefined") {
    const footerObs = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          document.body.classList.toggle("footer-in-view", entry.isIntersecting);
        });
      },
      { threshold: 0.08 }
    );
    footerObs.observe(footerEl);
  }
  const syncFooterScrollClass = () => {
    const doc = document.documentElement;
    const scrolledDown = window.scrollY > 40 && window.scrollY + window.innerHeight >= doc.scrollHeight - (footerEl?.offsetHeight || 360) - 24;
    if (scrolledDown) document.body.classList.add("footer-in-view");
    else if (window.scrollY <= 12) document.body.classList.remove("footer-in-view");
  };
  window.addEventListener("scroll", syncFooterScrollClass, { passive: true });
  document.querySelector(".w-scroll-cue")?.addEventListener("click", (e) => {
    e.preventDefault();
    window.scrollTo({ top: document.documentElement.scrollHeight, behavior: "smooth" });
  });
  // Rewrite portal links inside footer to match current hostname dynamically
  document.querySelectorAll("[data-portal-port]").forEach((a) => {
    const p = a.getAttribute("data-portal-port");
    if (p) {
      a.href = `${window.location.protocol}//${window.location.hostname}:${p}/login`;
    }
  });

  // Layered Right-Side Drawer
  const drawer = document.getElementById("welcome-drawer");
  const menuBtn = document.getElementById("welcome-menu-btn");
  const closeBtn = document.getElementById("w-drawer-close");
  const topicLinks = document.querySelectorAll("[data-drawer]");
  let drawerCloseTimer = null;

  function openDrawer(topic) {
    if (!drawer) return;
    if (drawerCloseTimer) {
      clearTimeout(drawerCloseTimer);
      drawerCloseTimer = null;
    }
    drawer.classList.remove("hidden");
    requestAnimationFrame(() => drawer.classList.add("is-open"));
    if (menuBtn) menuBtn.setAttribute("aria-expanded", "true");
    drawer.querySelectorAll("[data-topic]").forEach((el) => {
      el.classList.toggle("active", Boolean(topic && el.dataset.topic === topic));
    });
  }

  function closeDrawer() {
    if (!drawer) return;
    drawer.classList.remove("is-open");
    if (menuBtn) menuBtn.setAttribute("aria-expanded", "false");
    drawerCloseTimer = setTimeout(() => {
      if (!drawer.classList.contains("is-open")) drawer.classList.add("hidden");
    }, 340);
  }

  topicLinks.forEach((btn) => {
    btn.addEventListener("click", () => openDrawer(btn.dataset.drawer));
  });
  if (menuBtn) menuBtn.addEventListener("click", () => openDrawer("triage"));
  if (closeBtn) closeBtn.addEventListener("click", closeDrawer);
  if (drawer) {
    drawer.addEventListener("click", (e) => {
      if (e.target === drawer || e.target.classList.contains("w-drawer-stage")) closeDrawer();
    });
  }
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") closeDrawer();
  });

  // Fast Doherty-threshold reveal (< 320ms): avoid blocking first paint with a full-screen curtain
  if (loader) loader.remove();
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  // Interactive Headline + Blinds Transition + Inline Card Sync
  const HERO_SCENES = {
    organs: {
      pill: "Advancing · 3D & 2D Organ Tumor Atlas (-33% Tracking)",
      cardHtml: "3D/2D Organ Atlas<br />&amp; Shrinkage",
      thumbSvg: `<svg viewBox="0 0 108 76" fill="none">
        <circle cx="54" cy="38" r="24" stroke="currentColor" stroke-opacity="0.22" stroke-width="1.4" />
        <path d="M51 20h6v14l9 8-4 4-8-7-8 7-4-4 9-8z" fill="currentColor" fill-opacity="0.2" />
        <path d="M46 28c-9 0-16 9-17 18-1 8 5 14 14 13 3 0 5-8 4-17z" fill="rgba(225,29,72,0.18)" stroke="#e11d48" stroke-width="1.6" />
        <path d="M62 28c9 0 16 9 17 18 1 8-5 14-14 13-3 0-5-8-4-17z" fill="rgba(13,148,136,0.18)" stroke="var(--apricot)" stroke-width="1.6" />
      </svg>`,
      svg: `<svg viewBox="0 0 320 260" fill="none" class="w-scene-svg">
        <circle cx="160" cy="130" r="108" stroke="currentColor" stroke-opacity="0.16" stroke-width="1.5" stroke-dasharray="5 5" />
        <path d="M150 48 L170 48 L170 104 L196 126 L186 136 L160 116 L134 136 L124 126 L150 104 Z" fill="rgba(13,148,136,0.16)" stroke="currentColor" stroke-width="1.8" />
        <path d="M136 68 C108 68 82 96 76 134 C72 164 96 190 128 186 C138 184 142 152 138 118 Z" fill="rgba(225,29,72,0.16)" stroke="#e11d48" stroke-width="1.8" />
        <path d="M184 68 C212 68 238 96 244 134 C248 164 224 190 192 186 C182 184 178 152 182 118 Z" fill="rgba(13,148,136,0.14)" stroke="currentColor" stroke-width="1.6" />
        <circle cx="110" cy="108" r="16" stroke="#059669" stroke-width="1.6" stroke-dasharray="4 3" />
        <circle cx="110" cy="108" r="7" fill="#e11d48" />
      </svg>`,
    },
    triage: {
      pill: "Care · 1-Min Fever & CTCAE Pre-Chemo Clearance Engine",
      cardHtml: "1-Min Triage<br />&amp; Safety Engine",
      thumbSvg: `<svg viewBox="0 0 108 76" fill="none">
        <circle cx="54" cy="38" r="28" stroke="currentColor" stroke-opacity="0.28" stroke-width="1.4" />
        <path d="M16 38h20l7-15 11 30 9-20 6 5h23" stroke="var(--apricot)" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" />
      </svg>`,
      svg: `<svg viewBox="0 0 320 260" fill="none" class="w-scene-svg">
        <circle cx="160" cy="130" r="102" stroke="#d97706" stroke-opacity="0.22" stroke-width="1.5" />
        <path d="M44 132 H102 L122 86 L148 176 L172 110 L190 146 H276" stroke="#0d9488" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round" />
        <rect x="86" y="186" width="148" height="32" rx="10" fill="rgba(220,38,38,0.12)" stroke="#dc2626" stroke-width="1.4" />
        <text x="160" y="206" text-anchor="middle" font-size="11.5" font-weight="700" fill="#991b1b">Fever >= 38.0C Auto-Alert</text>
      </svg>`,
    },
    circles: {
      pill: "Circles · 5 Dedicated Portals (Patient, Caregiver, Family, MD, Admin)",
      cardHtml: "5 Role Portals<br />&amp; Privacy Locks",
      thumbSvg: `<svg viewBox="0 0 108 76" fill="none">
        <circle cx="54" cy="24" r="7" fill="var(--apricot)" />
        <circle cx="38" cy="50" r="6" fill="currentColor" fill-opacity="0.7" />
        <circle cx="70" cy="50" r="6" fill="currentColor" fill-opacity="0.7" />
        <path d="M54 31L42 45M54 31L66 45M44 50h20" stroke="currentColor" stroke-width="1.6" />
      </svg>`,
      svg: `<svg viewBox="0 0 320 260" fill="none" class="w-scene-svg">
        <circle cx="160" cy="130" r="74" stroke="currentColor" stroke-opacity="0.3" stroke-width="1.8" stroke-dasharray="6 4" />
        <circle cx="160" cy="130" r="22" fill="#0d9488" fill-opacity="0.2" stroke="#0d9488" stroke-width="2" />
        <circle cx="160" cy="56" r="14" fill="#0d9488" />
        <circle cx="230" cy="108" r="13" fill="#0f766e" />
        <circle cx="204" cy="190" r="13" fill="#243b42" />
        <circle cx="116" cy="190" r="13" fill="#3d5e68" />
        <circle cx="90" cy="108" r="13" fill="#628c99" />
      </svg>`,
    },
    protect: {
      pill: "Protect · AES-256 Vault & 24h Redis Visiting-Doctor QR",
      cardHtml: "AES-256 Vault<br />&amp; 24h Redis QR",
      thumbSvg: `<svg viewBox="0 0 108 76" fill="none">
        <path d="M54 14l24 10v16c0 14-10 22-24 26-14-4-24-12-24-26V24l24-10z" fill="rgba(13,148,136,0.14)" stroke="var(--apricot)" stroke-width="1.8" />
        <rect x="45" y="30" width="18" height="18" rx="3" stroke="#0f172a" stroke-width="1.5" />
      </svg>`,
      svg: `<svg viewBox="0 0 320 260" fill="none" class="w-scene-svg">
        <path d="M160 44 L228 74 V134 C228 180 194 210 160 224 C126 210 92 180 92 134 V74 Z" fill="rgba(13,148,136,0.1)" stroke="#0d9488" stroke-width="2.2" />
        <rect x="132" y="106" width="56" height="56" rx="10" fill="#ffffff" stroke="#0f172a" stroke-width="1.6" />
        <path d="M142 116 h12 v12 h-12 z M166 116 h12 v12 h-12 z M142 140 h12 v12 h-12 z M164 138 h14 v14" fill="#0f172a" />
      </svg>`,
    },
  };

  const sceneStage = document.getElementById("w-scene-stage");
  const sceneVisual = document.getElementById("w-scene-visual");
  const scenePill = document.getElementById("w-scene-pill");
  const inlineCardText = document.getElementById("w-inline-card-text");
  const inlineCardThumb = document.getElementById("w-inline-card-thumb");
  let activeScene = "organs";

  function setHeroScene(key) {
    const sc = HERO_SCENES[key];
    if (!sc || key === activeScene || !sceneStage) return;
    activeScene = key;
    document.querySelectorAll(".w-word.w-trigger, .ms-float-chip[data-scene]").forEach((el) => {
      el.classList.toggle("is-scene-active", el.dataset.scene === key);
    });
    if (!reduce) {
      sceneStage.classList.remove("is-transitioning");
      void sceneStage.offsetWidth;
      sceneStage.classList.add("is-transitioning");
      setTimeout(() => sceneStage.classList.remove("is-transitioning"), 460);
    }
    sceneStage.dataset.scene = key;
    if (sceneVisual && !sceneVisual.querySelector("img")) sceneVisual.innerHTML = sc.svg;
    if (scenePill) scenePill.textContent = sc.pill;
    if (inlineCardText) inlineCardText.innerHTML = sc.cardHtml;
    if (inlineCardThumb && sc.thumbSvg) inlineCardThumb.innerHTML = sc.thumbSvg;
  }

  document.querySelectorAll(".w-word.w-trigger, .ms-float-chip[data-scene]").forEach((el) => {
    const key = el.dataset.scene;
    el.addEventListener("mouseenter", () => setHeroScene(key));
    el.addEventListener("focus", () => setHeroScene(key));
    el.addEventListener("click", () => setHeroScene(key));
  });

  // Safety FAQ Zero-Jump Grid Accordion
  document.querySelectorAll(".ms-faq-trigger").forEach((btn) => {
    btn.addEventListener("click", () => {
      const item = btn.closest(".ms-faq-item");
      if (!item) return;
      const wasOpen = item.getAttribute("data-open") === "true";
      item.setAttribute("data-open", wasOpen ? "false" : "true");
      btn.setAttribute("aria-expanded", wasOpen ? "false" : "true");
      const plus = btn.querySelector(".ms-faq-plus");
      if (plus) plus.textContent = wasOpen ? "+" : "−";
    });
  });

  // Ambient Cursor Light + Subtle Dynamic Shadow Offset (skipped under reduced-motion)
  const heroEl = document.getElementById("welcome-hero");
  if (!reduce && heroEl) {
    let rafId = null;
    let lastX = 0.72;
    let lastY = 0.38;
    heroEl.addEventListener("pointermove", (e) => {
      if (e.pointerType === "touch") return;
      const rect = heroEl.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      lastX = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
      lastY = Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height));
      if (rafId) return;
      rafId = requestAnimationFrame(() => {
        rafId = null;
        heroEl.style.setProperty("--mx", `${(lastX * 100).toFixed(1)}%`);
        heroEl.style.setProperty("--my", `${(lastY * 100).toFixed(1)}%`);
        heroEl.style.setProperty("--dx", (lastX - 0.5).toFixed(3));
        heroEl.style.setProperty("--dy", (lastY - 0.5).toFixed(3));
      });
    });
  }

  if (reduce) return;

  document.querySelectorAll(".w-head .w-word > span").forEach((span, idx) => {
    span.animate?.(
      [{ opacity: 0.65, transform: "translateY(14px)" }, { opacity: 1, transform: "translateY(0)" }],
      { duration: 240, delay: idx * 24, easing: "cubic-bezier(0.16, 1, 0.3, 1)", fill: "backwards" }
    );
  });

  [".w-inline-card", ".w-duo-card", ".w-stat.s1", ".w-stat.s2", ".w-copy", ".w-cta"].forEach((sel, idx) => {
    const el = document.querySelector(sel);
    el?.animate?.(
      [{ opacity: 0.72, transform: "translateY(8px)" }, { opacity: 1, transform: "translateY(0)" }],
      { duration: 240, delay: 40 + idx * 28, easing: "cubic-bezier(0.16, 1, 0.3, 1)", fill: "backwards" }
    );
  });
})();
