/* REST API client, token management, and shared formatting helpers */
window.LanApp = window.LanApp || {};

(function (ns) {
  const TOKEN_KEY = "lan_messenger_token";
  const THEME_KEY = "lan_messenger_theme";

  function getToken() {
    return localStorage.getItem(TOKEN_KEY);
  }

  function hasValidToken() {
    const token = getToken();
    if (!token) return false;
    const parts = token.split(".");
    if (parts.length !== 3) {
      setToken(null);
      return false;
    }
    try {
      const b64 = parts[1].replace(/-/g, "+").replace(/_/g, "/");
      const json = decodeURIComponent(
        atob(b64)
          .split("")
          .map((c) => `%${("00" + c.charCodeAt(0).toString(16)).slice(-2)}`)
          .join("")
      );
      const payload = JSON.parse(json);
      if (typeof payload.exp === "number" && payload.exp * 1000 <= Date.now() + 5000) {
        setToken(null);
        return false;
      }
      return true;
    } catch (_) {
      return true;
    }
  }

  function setToken(token) {
    if (token) {
      localStorage.setItem(TOKEN_KEY, token);
    } else {
      localStorage.removeItem(TOKEN_KEY);
    }
  }

  function getTheme() {
    return "light";
  }

  function applyTheme(_theme) {
    document.documentElement.setAttribute("data-theme", "light");
    try {
      localStorage.setItem(THEME_KEY, "light");
      localStorage.removeItem("lan_theme");
    } catch (_) {}
  }

  function toggleTheme() {
    applyTheme("light");
  }

  function escapeHtml(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function initials(name) {
    const cleaned = String(name || "?")
      .replace(/\b(dr|mr|mrs|ms|prof)\.?\s+/gi, " ")
      .replace(/,\s*(md|ms|phd|mbbs|rn|np|do)\b/gi, " ")
      .trim();
    const parts = (cleaned || String(name || "?").trim()).split(/\s+/);
    if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
    return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
  }

  const AVATAR_GRADIENTS = [
    "linear-gradient(135deg, #0d9488 0%, #243b42 100%)",
    "linear-gradient(135deg, #0f766e 0%, #1b2f35 100%)",
    "linear-gradient(135deg, #243b42 0%, #3d5e68 100%)",
    "linear-gradient(135deg, #0f766e 0%, #0d9488 100%)",
    "linear-gradient(135deg, #2d4c55 0%, #0f766e 100%)",
    "linear-gradient(135deg, #1b2f35 0%, #0d9488 100%)",
  ];

  function avatarColor(name) {
    const str = String(name || "?");
    let hash = 0;
    for (let i = 0; i < str.length; i += 1) {
      hash = (hash * 31 + str.charCodeAt(i)) >>> 0;
    }
    return AVATAR_GRADIENTS[hash % AVATAR_GRADIENTS.length];
  }

  const avatarBlobCache = new Map();
  const authImageBlobCache = new Map();
  const lazyImgCallbacks = new WeakMap();
  let lazyImgObserver = null;

  function getLazyImgObserver() {
    if (lazyImgObserver || typeof IntersectionObserver === "undefined") return lazyImgObserver;
    lazyImgObserver = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (!entry.isIntersecting) return;
          const target = entry.target;
          const cb = lazyImgCallbacks.get(target);
          lazyImgObserver.unobserve(target);
          lazyImgCallbacks.delete(target);
          if (typeof cb === "function") cb();
        });
      },
      { rootMargin: "160px 0px", threshold: 0.01 }
    );
    return lazyImgObserver;
  }

  function observeLazyImage(el, loadFn) {
    if (!el || typeof loadFn !== "function") return;
    const obs = getLazyImgObserver();
    if (!obs) {
      loadFn();
      return;
    }
    lazyImgCallbacks.set(el, loadFn);
    obs.observe(el);
  }

  async function fetchAuthorizedImageBlobUrl(url) {
    if (!url) return null;
    if (authImageBlobCache.has(url)) return authImageBlobCache.get(url);
    const token = getToken();
    const res = await fetch(url, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
      credentials: "same-origin",
    });
    if (!res.ok) return null;
    const objUrl = URL.createObjectURL(await res.blob());
    if (authImageBlobCache.size > 200) {
      const oldestKey = authImageBlobCache.keys().next().value;
      authImageBlobCache.delete(oldestKey);
    }
    authImageBlobCache.set(url, objUrl);
    return objUrl;
  }

  function hydrateLazyPhotoImg(img, url) {
    if (!img || !url) return;
    img.loading = "lazy";
    img.decoding = "async";
    ns.craft?.bindBlurUpImage?.(img);
    if (authImageBlobCache.has(url)) {
      img.src = authImageBlobCache.get(url);
      return;
    }
    observeLazyImage(img, () => {
      fetchAuthorizedImageBlobUrl(url)
        .then((objUrl) => {
          if (objUrl) img.src = objUrl;
        })
        .catch(() => {});
    });
  }

  function renderAvatar(el, displayName, avatarUrl, extraHtml = "") {
    if (!el) return;
    el.style.background = avatarColor(displayName);
    const fallbackHtml = `<span class="avatar-initials">${escapeHtml(initials(displayName))}</span>${extraHtml}`;
    if (!avatarUrl) {
      el.innerHTML = fallbackHtml;
      return;
    }
    el.innerHTML = fallbackHtml;
    const applyImg = (srcUrl) => {
      el.innerHTML = `${fallbackHtml}<img class="avatar-img" loading="lazy" decoding="async" src="${srcUrl}" alt="${escapeHtml(displayName)}" onerror="this.remove()" />`;
    };
    if (avatarUrl.startsWith("/static/") || avatarUrl.startsWith("/assets/")) {
      applyImg(escapeHtml(avatarUrl));
      return;
    }
    if (avatarBlobCache.has(avatarUrl)) {
      applyImg(avatarBlobCache.get(avatarUrl));
      return;
    }
    observeLazyImage(el, () => {
      const token = getToken();
      fetch(avatarUrl, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
        credentials: "same-origin",
      })
        .then((res) => (res.ok ? res.blob() : null))
        .then((blob) => {
          if (!blob) return;
          const objUrl = URL.createObjectURL(blob);
          avatarBlobCache.set(avatarUrl, objUrl);
          applyImg(objUrl);
        })
        .catch(() => {});
    });
  }

  function avatarHtml(displayName, avatarUrl, sizeClass = "xs", extraHtml = "") {
    const label = escapeHtml(displayName || "User");
    const init = escapeHtml(initials(displayName || "U"));
    const bg = avatarColor(displayName || "User");
    const cls = sizeClass ? `avatar ${escapeHtml(sizeClass)}` : "avatar";
    const imgTag = avatarUrl
      ? `<img class="avatar-img" loading="lazy" decoding="async" src="${escapeHtml(avatarUrl)}" alt="${label}" onerror="this.remove()" />`
      : "";
    return `<span class="${cls}" style="background:${bg};"><span class="avatar-initials">${init}</span>${imgTag}${extraHtml}</span>`;
  }

  function applyWallpaper(preset) {
    const pane = document.querySelector(".chat-pane");
    if (!pane) return;
    const valid = ["default", "aurora", "sunset", "mint", "midnight"];
    pane.setAttribute("data-wallpaper", valid.includes(preset) ? preset : "default");
  }

  function formatTime(isoString) {
    if (!isoString) return "";
    const d = new Date(isoString);
    if (Number.isNaN(d.getTime())) return "";
    return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }

  function formatDateTime(isoString) {
    if (!isoString) return "—";
    const d = new Date(isoString);
    if (Number.isNaN(d.getTime())) return "—";
    return d.toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
  }

  function formatBytes(bytes) {
    if (!Number.isFinite(bytes)) return "0 B";
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  }

  const inFlightGets = new Map();

  async function request(path, options = {}) {
    const method = (options.method || "GET").toUpperCase();
    const token = getToken();
    const canDedupe = method === "GET" && !options.noDedupe && !options.signal;
    const dedupeKey = canDedupe ? `${token ? "auth" : "anon"}:${path}` : null;
    if (dedupeKey && inFlightGets.has(dedupeKey)) {
      return inFlightGets.get(dedupeKey);
    }

    const execFetch = async () => {
      const headers = Object.assign({}, options.headers || {});
      if (token) {
        headers["Authorization"] = `Bearer ${token}`;
      }
      if (method === "POST" && options.idempotencyKey && !headers["Idempotency-Key"]) {
        headers["Idempotency-Key"] =
          typeof options.idempotencyKey === "string"
            ? options.idempotencyKey
            : (crypto?.randomUUID ? crypto.randomUUID() : `idem_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`);
      }
      if (options.body && !(options.body instanceof FormData) && !headers["Content-Type"]) {
        headers["Content-Type"] = "application/json";
      }

      const timeoutMs =
        typeof options.timeoutMs === "number"
          ? options.timeoutMs
          : options.body instanceof FormData || String(path).startsWith("/api/agent")
            ? 90000
            : 25000;
      const controller = new AbortController();
      let didTimeout = false;
      const onCallerAbort = () => controller.abort();
      if (options.signal) {
        if (options.signal.aborted) controller.abort();
        else options.signal.addEventListener("abort", onCallerAbort, { once: true });
      }
      const timerId =
        timeoutMs > 0
          ? setTimeout(() => {
              didTimeout = true;
              controller.abort();
            }, timeoutMs)
          : null;

      let res;
      try {
        res = await fetch(path, {
          method,
          headers,
          body:
            options.body && !(options.body instanceof FormData) && typeof options.body !== "string"
              ? JSON.stringify(options.body)
              : options.body,
          credentials: "same-origin",
          signal: controller.signal,
        });
      } catch (fetchErr) {
        if (didTimeout) {
          const timeoutErr = new Error("Request timed out — please check your connection and try again.");
          timeoutErr.status = 408;
          timeoutErr.isTimeout = true;
          throw timeoutErr;
        }
        if (fetchErr && fetchErr.name === "AbortError") {
          throw fetchErr;
        }
        const netErr = new Error(
          typeof navigator !== "undefined" && navigator.onLine === false
            ? "You appear to be offline — check your connection and retry."
            : "Unable to reach OncoCircle server — please retry in a moment."
        );
        netErr.status = 0;
        netErr.isNetworkError = true;
        throw netErr;
      } finally {
        if (timerId) clearTimeout(timerId);
        if (options.signal) options.signal.removeEventListener("abort", onCallerAbort);
      }

      if (res.status === 401 && !options.skipAuthRedirect) {
        setToken(null);
        if (!window.location.pathname.startsWith("/login") && !window.location.pathname.startsWith("/welcome")) {
          window.location.href = "/login";
        }
      }

      const contentType = res.headers.get("content-type") || "";
      let data;
      try {
        data = contentType.includes("application/json") ? await res.json() : await res.text();
      } catch (_) {
        data = `Unexpected server response (${res.status})`;
      }
      if (!res.ok) {
        const detail =
          (data && typeof data === "object" && (data.detail || data.message)) ||
          (typeof data === "string" && data.trim() && !data.trim().startsWith("<") && data.slice(0, 220)) ||
          `Request failed (${res.status})`;
        const err = new Error(
          Array.isArray(detail) ? detail.map((d) => d.msg || (typeof d === "string" ? d : JSON.stringify(d))).join(", ") : String(detail)
        );
        err.status = res.status;
        err.requestId = res.headers.get("X-Request-ID") || (data && typeof data === "object" ? data.request_id : null);
        err.requiredPort = res.headers.get("X-Required-Port");
        throw err;
      }
      return data;
    };

    const reqPromise = execFetch();
    if (dedupeKey) {
      inFlightGets.set(dedupeKey, reqPromise);
      reqPromise
        .finally(() => {
          if (inFlightGets.get(dedupeKey) === reqPromise) {
            inFlightGets.delete(dedupeKey);
          }
        })
        .catch(() => {});
    }
    return reqPromise;
  }

  const PORTAL_CACHE_KEY = `oncocircle_portal_info_v1_${window.location.origin}`;
  let portalInfoMem = null;
  let portalInfoPromise = null;

  async function getPortalInfo(force = false) {
    if (!force && portalInfoMem) return portalInfoMem;
    if (!force) {
      try {
        const raw = sessionStorage.getItem(PORTAL_CACHE_KEY);
        if (raw) {
          const parsed = JSON.parse(raw);
          if (parsed && parsed.ts && Date.now() - parsed.ts < 300000 && parsed.data) {
            portalInfoMem = parsed.data;
            return portalInfoMem;
          }
        }
      } catch (_) {}
    }
    if (portalInfoPromise && !force) return portalInfoPromise;
    portalInfoPromise = request("/api/auth/portal-info", { skipAuthRedirect: true })
      .then((info) => {
        portalInfoMem = info;
        try {
          sessionStorage.setItem(PORTAL_CACHE_KEY, JSON.stringify({ ts: Date.now(), data: info }));
        } catch (_) {}
        return info;
      })
      .finally(() => {
        portalInfoPromise = null;
      });
    return portalInfoPromise;
  }

  ns.api = {
    getToken,
    hasValidToken,
    setToken,
    getTheme,
    applyTheme,
    toggleTheme,
    escapeHtml,
    initials,
    avatarColor,
    renderAvatar,
    avatarHtml,
    observeLazyImage,
    hydrateLazyPhotoImg,
    getPortalInfo,
    applyWallpaper,
    formatTime,
    formatDateTime,
    formatBytes,
    request,
    get: (path, opts) => request(path, Object.assign({ method: "GET" }, opts)),
    post: (path, body, opts) => request(path, Object.assign({ method: "POST", body }, opts)),
    put: (path, body, opts) => request(path, Object.assign({ method: "PUT", body }, opts)),
    upload: (path, formData, opts) => request(path, Object.assign({ method: "POST", body: formData }, opts)),
    patch: (path, body, opts) => request(path, Object.assign({ method: "PATCH", body }, opts)),
    del: (path, opts) => request(path, Object.assign({ method: "DELETE" }, opts)),
  };
})(window.LanApp);
