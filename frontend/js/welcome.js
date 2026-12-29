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
  const studioFocusLbl = document.getElementById("w-studio-focus-lbl");
  const inlineCardText = document.getElementById("w-inline-card-text");
  const inlineCardThumb = document.getElementById("w-inline-card-thumb");
  let activeScene = "organs";
  let thoracicStudio = null;

  const SCENE_STUDIO_LABELS = {
    organs: "Right Upper Lobe · Care Focus",
    triage: "Live SpO2 & Fever Guard · Active",
    protect: "AES-256 Pleural Privacy Shield",
  };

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
    if (studioFocusLbl && SCENE_STUDIO_LABELS[key]) studioFocusLbl.textContent = SCENE_STUDIO_LABELS[key];
    if (thoracicStudio) thoracicStudio.setScene(key);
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

  // Lightweight Interactive Three.js Thoracic Studio (reusing local three-bundle.min.js)
  function hasWebGLSupport() {
    try {
      const c = document.createElement("canvas");
      return Boolean(window.WebGLRenderingContext && (c.getContext("webgl2") || c.getContext("webgl") || c.getContext("experimental-webgl")));
    } catch {
      return false;
    }
  }

  function loadThreeEngine() {
    if (window.OncoThree && window.OncoThree.WebGLRenderer) return Promise.resolve(window.OncoThree);
    if (window._welcomeThreePromise) return window._welcomeThreePromise;
    window._welcomeThreePromise = new Promise((resolve, reject) => {
      const s = document.createElement("script");
      s.src = "/js/vendor/three-bundle.min.js?v=20261229_102";
      s.async = true;
      s.onload = () => (window.OncoThree && window.OncoThree.WebGLRenderer ? resolve(window.OncoThree) : reject(new Error("Three.js unavailable")));
      s.onerror = () => reject(new Error("Failed to load Three.js"));
      document.head.appendChild(s);
    }).catch((err) => {
      window._welcomeThreePromise = null;
      throw err;
    });
    return window._welcomeThreePromise;
  }

  function buildSculptedLungGeometry(T, isLeftLung) {
    const geom = new T.SphereGeometry(1, 36, 26);
    const pos = geom.attributes.position;
    for (let i = 0; i < pos.count; i += 1) {
      let x = pos.getX(i);
      let y = pos.getY(i);
      let z = pos.getZ(i);
      // Taper upper apex narrower, broaden lower costal base
      const apexTaper = y > 0 ? 1 - y * 0.48 : 1 + Math.abs(y) * 0.14;
      x *= (isLeftLung ? 0.34 : 0.38) * apexTaper;
      z *= 0.44 * (y > 0 ? 1 - y * 0.34 : 1 + Math.abs(y) * 0.1);
      y *= 0.64;
      // Flatten medial mediastinal wall cleanly toward midline
      const inwardSign = isLeftLung ? -1 : 1;
      if (x * inwardSign > 0.05) {
        x *= 0.42;
      }
      // Concave diaphragmatic dome at bottom base
      if (y < -0.35) {
        const dome = Math.max(0, 1 - (x * x * 4 + z * z * 2.5));
        y += dome * 0.16;
      }
      // Anatomical cardiac notch on left lung lower-medial border
      if (isLeftLung && y < 0.08 && y > -0.5 && x < -0.02 && z > -0.05) {
        const notch = Math.exp(-((y + 0.18) * (y + 0.18) * 14));
        x -= notch * 0.075;
      }
      // Gentle natural posterior curvature
      z -= y * y * 0.06;
      pos.setXYZ(i, x, y, z);
    }
    geom.computeVertexNormals();
    return geom;
  }

  function initWelcomeThoracicStudio() {
    const webglHost = document.getElementById("w-hero-webgl-host");
    const resetBtn = document.getElementById("w-studio-reset-btn");
    if (!sceneStage || !webglHost) return;
    if (reduce || !hasWebGLSupport()) {
      sceneStage.dataset.fallback = "static";
      return;
    }

    loadThreeEngine()
      .then((T) => {
        if (!webglHost.isConnected) return;
        const w = Math.max(260, webglHost.clientWidth || 440);
        const h = Math.max(240, webglHost.clientHeight || 320);
        const renderer = new T.WebGLRenderer({ antialias: true, alpha: true, powerPreference: "high-performance" });
        renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
        renderer.setSize(w, h);
        renderer.setClearColor?.(0x000000, 0);
        if (T.SRGBColorSpace) renderer.outputColorSpace = T.SRGBColorSpace;
        if (T.ACESFilmicToneMapping) {
          renderer.toneMapping = T.ACESFilmicToneMapping;
          renderer.toneMappingExposure = 1.04;
        }
        renderer.domElement.style.display = "block";
        renderer.domElement.style.width = "100%";
        renderer.domElement.style.height = "100%";
        webglHost.appendChild(renderer.domElement);

        const scene = new T.Scene();
        scene.background = null;

        const DEFAULT_CAM_POS = [0, 0.12, 2.85];
        const DEFAULT_TARGET = [0, 0.02, 0];
        const camera = new T.PerspectiveCamera(36, w / h, 0.1, 20);
        camera.position.set(...DEFAULT_CAM_POS);

        const controls = new T.OrbitControls(camera, renderer.domElement);
        controls.target.set(...DEFAULT_TARGET);
        controls.enableDamping = true;
        controls.dampingFactor = 0.075;
        controls.enableZoom = false;
        controls.enablePan = false;
        controls.autoRotate = true;
        controls.autoRotateSpeed = 0.55;
        controls.minPolarAngle = Math.PI * 0.28;
        controls.maxPolarAngle = Math.PI * 0.68;
        controls.update();

        // Studio daylight 3-point lighting matching bodymap3d.js
        scene.add(new T.AmbientLight(0xffffff, 0.52));
        scene.add(new T.HemisphereLight(0xfdf8f5, 0x64748b, 0.82));
        const keyLight = new T.DirectionalLight(0xfffaf6, 1.24);
        keyLight.position.set(2.4, 3.2, 3.0);
        scene.add(keyLight);
        const rimLight = new T.DirectionalLight(0xcbf3ef, 0.88);
        rimLight.position.set(-2.5, 2.0, -2.5);
        scene.add(rimLight);
        const fillLight = new T.DirectionalLight(0xeaf4f7, 0.48);
        fillLight.position.set(-1.8, -0.6, 2.2);
        scene.add(fillLight);

        // Ground shadow disc
        if (T.CircleGeometry) {
          const shadowGeo = new T.CircleGeometry(0.68, 48);
          shadowGeo.rotateX(-Math.PI / 2);
          const shadowDisc = new T.Mesh(
            shadowGeo,
            new T.MeshBasicMaterial({ color: 0x94a3b8, transparent: true, opacity: 0.16, depthWrite: false })
          );
          shadowDisc.position.set(0, -0.82, 0);
          scene.add(shadowDisc);
        }

        const thoraxPivot = new T.Group();
        scene.add(thoraxPivot);

        // 1. Translucent Lungs (outer pleural layer + inner parenchymal core)
        const lungMat = T.MeshPhysicalMaterial
          ? new T.MeshPhysicalMaterial({
              color: 0x9bd3ce,
              emissive: 0x0f766e,
              emissiveIntensity: 0.08,
              roughness: 0.28,
              metalness: 0.03,
              clearcoat: 0.36,
              clearcoatRoughness: 0.22,
              transparent: true,
              opacity: 0.58,
              depthWrite: false,
            })
          : new T.MeshStandardMaterial({
              color: 0x9bd3ce,
              roughness: 0.32,
              transparent: true,
              opacity: 0.58,
              depthWrite: false,
            });
        const coreLungMat = new T.MeshStandardMaterial({
          color: 0x243b42,
          roughness: 0.45,
          transparent: true,
          opacity: 0.24,
          depthWrite: false,
        });

        const rightLungGeom = buildSculptedLungGeometry(T, false);
        const leftLungGeom = buildSculptedLungGeometry(T, true);

        const rightLung = new T.Mesh(rightLungGeom, lungMat);
        rightLung.position.set(-0.34, -0.02, 0);
        rightLung.rotation.z = -0.07;
        thoraxPivot.add(rightLung);

        const rightCore = new T.Mesh(rightLungGeom, coreLungMat);
        rightCore.scale.set(0.8, 0.84, 0.8);
        rightCore.position.copy(rightLung.position);
        rightCore.rotation.copy(rightLung.rotation);
        thoraxPivot.add(rightCore);

        const leftLung = new T.Mesh(leftLungGeom, lungMat);
        leftLung.position.set(0.35, -0.02, 0);
        leftLung.rotation.z = 0.07;
        thoraxPivot.add(leftLung);

        const leftCore = new T.Mesh(leftLungGeom, coreLungMat);
        leftCore.scale.set(0.8, 0.84, 0.8);
        leftCore.position.copy(leftLung.position);
        leftCore.rotation.copy(leftLung.rotation);
        thoraxPivot.add(leftCore);

        // 2. Trachea & Bifurcating Bronchial Airways
        const airwayMat = new T.MeshStandardMaterial({
          color: 0x243b42,
          roughness: 0.38,
          metalness: 0.06,
          transparent: true,
          opacity: 0.62,
        });
        const airwayPaths = [
          { r: 0.044, pts: [[0, 0.72, 0.01], [0, 0.48, 0.01], [0, 0.24, 0.0]] },
          { r: 0.032, pts: [[0, 0.25, 0.0], [-0.14, 0.14, 0.01], [-0.31, 0.08, 0.02]] },
          { r: 0.02, pts: [[-0.24, 0.11, 0.01], [-0.33, 0.25, 0.06], [-0.37, 0.34, 0.08]] },
          { r: 0.019, pts: [[-0.28, 0.09, 0.01], [-0.36, -0.14, 0.02], [-0.41, -0.32, 0.0]] },
          { r: 0.031, pts: [[0, 0.25, 0.0], [0.15, 0.14, 0.01], [0.32, 0.08, 0.02]] },
          { r: 0.02, pts: [[0.24, 0.11, 0.01], [0.34, 0.25, 0.05], [0.37, 0.33, 0.07]] },
          { r: 0.019, pts: [[0.29, 0.09, 0.01], [0.38, -0.14, 0.01], [0.42, -0.31, 0.0]] },
        ];
        airwayPaths.forEach((seg) => {
          const curve = new T.CatmullRomCurve3(seg.pts.map((p) => new T.Vector3(p[0], p[1], p[2])));
          thoraxPivot.add(new T.Mesh(new T.TubeGeometry(curve, 18, seg.r, 10, false), airwayMat));
        });
        if (T.TorusGeometry) {
          for (let k = 0; k < 5; k += 1) {
            const ring = new T.Mesh(new T.TorusGeometry(0.05, 0.007, 8, 20), airwayMat);
            ring.rotation.x = Math.PI / 2;
            ring.position.set(0, 0.34 + k * 0.08, 0.01);
            thoraxPivot.add(ring);
          }
        }

        // 3. Translucent Thoracic Pleural Ribcage Silhouette
        const ribMat = new T.MeshPhysicalMaterial
          ? new T.MeshPhysicalMaterial({
              color: 0xc5dee6,
              roughness: 0.3,
              metalness: 0.05,
              transparent: true,
              opacity: 0.26,
              depthWrite: false,
            })
          : new T.MeshStandardMaterial({ color: 0xc5dee6, transparent: true, opacity: 0.26, depthWrite: false });
        const ribLevels = [
          { y: 0.42, rx: 0.56, rz: 0.4 },
          { y: 0.22, rx: 0.69, rz: 0.47 },
          { y: 0.01, rx: 0.76, rz: 0.5 },
          { y: -0.2, rx: 0.77, rz: 0.49 },
          { y: -0.41, rx: 0.72, rz: 0.45 },
        ];
        ribLevels.forEach((lv) => {
          [-1, 1].forEach((side) => {
            const pts = [
              new T.Vector3(side * 0.07, lv.y + 0.03, lv.rz * 0.86),
              new T.Vector3(side * lv.rx * 0.76, lv.y + 0.01, lv.rz * 0.65),
              new T.Vector3(side * lv.rx, lv.y - 0.02, 0),
              new T.Vector3(side * lv.rx * 0.72, lv.y + 0.02, -lv.rz * 0.68),
              new T.Vector3(side * 0.08, lv.y + 0.06, -lv.rz * 0.86),
            ];
            thoraxPivot.add(new T.Mesh(new T.TubeGeometry(new T.CatmullRomCurve3(pts), 24, 0.014, 8, false), ribMat));
          });
        });
        const sternumCurve = new T.CatmullRomCurve3([
          new T.Vector3(0, 0.52, 0.34),
          new T.Vector3(0, 0.22, 0.43),
          new T.Vector3(0, -0.18, 0.45),
        ]);
        thoraxPivot.add(new T.Mesh(new T.TubeGeometry(sternumCurve, 16, 0.022, 10, false), ribMat));

        // 4. Right Upper Lobe Pulsing Teal Care-Focus Beacon
        const beaconGroup = new T.Group();
        beaconGroup.position.set(-0.34, 0.24, 0.14);
        thoraxPivot.add(beaconGroup);

        const beaconCoreMat = new T.MeshStandardMaterial({
          color: 0x0d9488,
          emissive: 0x0d9488,
          emissiveIntensity: 0.95,
          roughness: 0.2,
        });
        const beaconCore = new T.Mesh(new T.SphereGeometry(0.056, 24, 24), beaconCoreMat);
        beaconGroup.add(beaconCore);

        const beaconAuraMat = new T.MeshBasicMaterial({
          color: 0x14b8a6,
          transparent: true,
          opacity: 0.3,
          depthWrite: false,
        });
        const beaconAura = new T.Mesh(new T.SphereGeometry(0.115, 24, 24), beaconAuraMat);
        beaconGroup.add(beaconAura);

        let beaconRing = null;
        let beaconRingMat = null;
        if (T.RingGeometry) {
          beaconRingMat = new T.MeshBasicMaterial({
            color: 0x0d9488,
            transparent: true,
            opacity: 0.72,
            side: T.DoubleSide || 2,
            depthWrite: false,
          });
          beaconRing = new T.Mesh(new T.RingGeometry(0.095, 0.115, 36), beaconRingMat);
          beaconGroup.add(beaconRing);
        }

        // State, Pointer Parallax, Camera Reset & Off-Screen Power Management
        let camResetGoal = null;
        let isDragging = false;
        let isInView = true;
        let animId = null;
        let targetParallaxX = 0;
        let targetParallaxY = 0;
        let curParallaxX = 0;
        let curParallaxY = 0;

        controls.addEventListener("start", () => {
          isDragging = true;
          camResetGoal = null;
        });
        controls.addEventListener("end", () => {
          isDragging = false;
        });

        sceneStage.addEventListener("pointermove", (e) => {
          if (e.pointerType === "touch" || isDragging) return;
          const rect = sceneStage.getBoundingClientRect();
          if (!rect.width || !rect.height) return;
          const nx = (e.clientX - rect.left) / rect.width - 0.5;
          const ny = (e.clientY - rect.top) / rect.height - 0.5;
          targetParallaxY = nx * 0.24;
          targetParallaxX = ny * 0.12;
        });
        sceneStage.addEventListener("pointerleave", () => {
          targetParallaxX = 0;
          targetParallaxY = 0;
        });

        resetBtn?.addEventListener("click", () => {
          camResetGoal = {
            pos: new T.Vector3(...DEFAULT_CAM_POS),
            target: new T.Vector3(...DEFAULT_TARGET),
          };
          targetParallaxX = 0;
          targetParallaxY = 0;
        });

        thoracicStudio = {
          setScene(key) {
            if (key === "protect") {
              ribMat.opacity = 0.44;
              lungMat.opacity = 0.46;
              beaconCoreMat.color.setHex(0x0f766e);
              beaconCoreMat.emissive.setHex(0x0f766e);
            } else if (key === "triage") {
              ribMat.opacity = 0.24;
              lungMat.opacity = 0.56;
              beaconCoreMat.color.setHex(0x0d9488);
              beaconCoreMat.emissive.setHex(0x14b8a6);
            } else {
              ribMat.opacity = 0.26;
              lungMat.opacity = 0.58;
              beaconCoreMat.color.setHex(0x0d9488);
              beaconCoreMat.emissive.setHex(0x0d9488);
            }
          },
        };

        const ro = typeof ResizeObserver === "function"
          ? new ResizeObserver(() => {
              const nw = Math.max(240, webglHost.clientWidth || 320);
              const nh = Math.max(220, webglHost.clientHeight || 280);
              camera.aspect = nw / nh;
              camera.updateProjectionMatrix();
              renderer.setSize(nw, nh);
            })
          : null;
        if (ro) ro.observe(webglHost);

        function tick(now) {
          animId = null;
          if (!isInView || document.hidden || !webglHost.isConnected) return;
          const t = (now || performance.now()) * 0.001;

          // Gentle respiratory lift + damped pointer parallax
          curParallaxX += (targetParallaxX - curParallaxX) * 0.08;
          curParallaxY += (targetParallaxY - curParallaxY) * 0.08;
          thoraxPivot.rotation.x = curParallaxX;
          thoraxPivot.rotation.y = curParallaxY;
          thoraxPivot.position.y = Math.sin(t * 1.45) * 0.015;

          // Care-focus teal beacon pulse
          const pulse = 0.5 + 0.5 * Math.sin(t * 2.8);
          beaconCoreMat.emissiveIntensity = Number((0.72 + 0.58 * pulse).toFixed(3));
          const auraScale = 0.94 + 0.24 * pulse;
          beaconAura.scale.set(auraScale, auraScale, auraScale);
          beaconAuraMat.opacity = Number((0.18 + 0.2 * (1 - pulse)).toFixed(3));
          if (beaconRing && beaconRingMat) {
            const ringPhase = (t * 0.55) % 1;
            const rs = 0.9 + ringPhase * 1.45;
            beaconRing.scale.set(rs, rs, rs);
            beaconRing.lookAt(camera.position);
            beaconRingMat.opacity = Number(((1 - ringPhase) * 0.62).toFixed(3));
          }

          if (camResetGoal) {
            camera.position.lerp(camResetGoal.pos, 0.14);
            controls.target.lerp(camResetGoal.target, 0.14);
            if (camera.position.distanceTo(camResetGoal.pos) < 0.01) {
              camera.position.copy(camResetGoal.pos);
              controls.target.copy(camResetGoal.target);
              camResetGoal = null;
            }
          }

          controls.update();
          renderer.render(scene, camera);
          animId = requestAnimationFrame(tick);
        }

        function startLoop() {
          if (animId || !isInView || document.hidden) return;
          animId = requestAnimationFrame(tick);
        }

        function stopLoop() {
          if (animId) {
            cancelAnimationFrame(animId);
            animId = null;
          }
        }

        if (typeof IntersectionObserver === "function") {
          const io = new IntersectionObserver(
            (entries) => {
              const entry = entries[0];
              isInView = Boolean(entry && entry.isIntersecting);
              if (isInView && !document.hidden) startLoop();
              else stopLoop();
            },
            { threshold: 0.05 }
          );
          io.observe(sceneStage);
        }

        document.addEventListener("visibilitychange", () => {
          if (document.hidden) stopLoop();
          else if (isInView) startLoop();
        });

        // Initial frame render + smooth reveal over poster
        renderer.render(scene, camera);
        sceneStage.classList.add("is-webgl-ready");
        startLoop();
      })
      .catch(() => {
        sceneStage.dataset.fallback = "static";
      });
  }

  initWelcomeThoracicStudio();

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
