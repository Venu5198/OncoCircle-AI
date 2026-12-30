/* Application bootstrap, modals (new chat, profile/sessions), and global DOM listeners */
(function () {
  const { api, chat, ws, attachments, voice, notify, actions } = window.LanApp;

  api.applyTheme(api.getTheme());

  async function openNewChatModal() {
    const backdrop = document.getElementById("modal-backdrop");
    const card = document.getElementById("modal-card");
    let users = [];
    try {
      users = await api.get("/api/users");
      chat.setUsers(users);
    } catch (err) {
      notify.toast(err.message, "error");
      return;
    }

    card.innerHTML = `
      <div class="modal-header">
        <h3>New Conversation</h3>
        <button type="button" class="icon-btn" id="new-chat-close">✕</button>
      </div>
      <div class="auth-tabs" style="margin-bottom:14px;">
        <button type="button" class="auth-tab active" data-mode="private">Private Chat</button>
        <button type="button" class="auth-tab" data-mode="group">Group Chat</button>
      </div>
      <div id="group-name-wrap" class="form-group hidden">
        <label for="new-group-name">Group Name</label>
        <input id="new-group-name" class="input" maxlength="100" placeholder="e.g. Home Team" />
      </div>
      <div class="form-group">
        <label for="user-search-input">Select User(s)</label>
        <input id="user-search-input" class="input" type="search" placeholder="Search registered users..." />
      </div>
      <div id="new-chat-users" class="list-scroll"></div>
      <div id="group-create-footer" class="hidden" style="margin-top:14px;display:flex;justify-content:flex-end;">
        <button type="button" id="create-group-btn" class="btn btn-primary">Create Group</button>
      </div>
    `;

    let mode = "private";
    const selectedIds = new Set();

    function renderUsersList() {
      const q = document.getElementById("user-search-input").value.trim().toLowerCase();
      const container = document.getElementById("new-chat-users");
      const filtered = users.filter(
        (u) => u.display_name.toLowerCase().includes(q) || u.username.toLowerCase().includes(q)
      );
      if (filtered.length === 0) {
        container.innerHTML = `<div class="muted-state">No other registered users found. Open the app on another device and register a second account!</div>`;
        return;
      }
      container.innerHTML = "";
      filtered.forEach((u) => {
        const row = document.createElement("button");
        row.type = "button";
        row.className = "list-row";
        const checked = selectedIds.has(u.id);
        row.innerHTML = `
          <div style="text-align:left;">
            <div style="font-weight:600;">${api.escapeHtml(u.display_name)}</div>
            <div style="font-size:0.78rem;color:var(--text-muted);">@${api.escapeHtml(u.username)} · ${u.is_online ? "Online" : "Offline"}</div>
          </div>
          ${mode === "group" ? `<span class="badge-pill">${checked ? "Selected ✓" : "Select"}</span>` : `<span class="badge-pill">Chat</span>`}
        `;
        row.addEventListener("click", async () => {
          if (mode === "private") {
            try {
              const conv = await api.post("/api/conversations", { type: "private", member_ids: [u.id] });
              chat.upsertConversation(conv);
              actions.closeModal();
              await chat.selectConversation(conv.id);
            } catch (err) {
              notify.toast(err.message, "error");
            }
          } else {
            if (selectedIds.has(u.id)) selectedIds.delete(u.id);
            else selectedIds.add(u.id);
            renderUsersList();
          }
        });
        container.appendChild(row);
      });
    }

    const modeTrack = card.querySelector(".auth-tabs");
    card.querySelectorAll(".auth-tab").forEach((tab) => {
      tab.addEventListener("click", () => {
        mode = tab.dataset.mode;
        card.querySelectorAll(".auth-tab").forEach((t) => t.classList.toggle("active", t === tab));
        window.LanApp?.craft?.animateSegPill?.(modeTrack, tab, "new-chat-mode");
        document.getElementById("group-name-wrap").classList.toggle("hidden", mode !== "group");
        document.getElementById("group-create-footer").classList.toggle("hidden", mode !== "group");
        renderUsersList();
      });
    });
    const initActiveModeTab = card.querySelector(".auth-tab.active");
    if (modeTrack && initActiveModeTab) {
      requestAnimationFrame(() => window.LanApp?.craft?.animateSegPill?.(modeTrack, initActiveModeTab, "new-chat-mode"));
    }

    document.getElementById("user-search-input").addEventListener("input", renderUsersList);
    document.getElementById("new-chat-close").addEventListener("click", actions.closeModal);
    document.getElementById("create-group-btn").addEventListener("click", async () => {
      const name = document.getElementById("new-group-name").value.trim();
      if (!name) {
        notify.toast("Enter a group name", "error");
        return;
      }
      if (selectedIds.size === 0) {
        notify.toast("Select at least one member", "error");
        return;
      }
      try {
        const conv = await api.post("/api/conversations", {
          type: "group",
          name,
          member_ids: Array.from(selectedIds),
        });
        chat.upsertConversation(conv);
        actions.closeModal();
        await chat.selectConversation(conv.id);
      } catch (err) {
        notify.toast(err.message, "error");
      }
    });

    renderUsersList();
    backdrop.classList.remove("hidden");
  }

  async function openProfileModal() {
    const me = chat.getCurrentUser();
    if (!me) return;
    const backdrop = document.getElementById("modal-backdrop");
    const card = document.getElementById("modal-card");
    card.innerHTML = `<div class="muted-state">Loading profile...</div>`;
    backdrop.classList.remove("hidden");

    let sessions = [];
    try {
      sessions = await api.get("/api/auth/sessions");
    } catch (_) {}

    card.innerHTML = `
      <div class="modal-header">
        <h3>Profile, Appearance &amp; Sessions</h3>
        <button type="button" class="icon-btn" id="prof-close">✕</button>
      </div>
      <div style="display:flex;align-items:center;gap:12px;margin-bottom:14px;">
        <div id="prof-avatar-preview" class="avatar" style="width:56px;height:56px;font-size:1.15rem;"></div>
        <div>
          <input id="prof-avatar-input" type="file" accept="image/jpeg,image/png,image/webp,image/gif" class="hidden" />
          <button type="button" id="prof-avatar-btn" class="btn btn-secondary" style="min-height:34px;padding:6px 12px;">Upload Photo</button>
          <div style="font-size:0.74rem;color:var(--text-muted);margin-top:4px;">Max 5 MB (JPG, PNG, WEBP, GIF)</div>
        </div>
      </div>
      <form id="profile-form">
        <div class="form-group">
          <label>Username &amp; Role</label>
          <input class="input" value="@${api.escapeHtml(me.username)} · ${api.escapeHtml((me.role || "patient").toUpperCase())}${me.specialty ? ` (${api.escapeHtml(me.specialty)})` : ""}" disabled />
        </div>
        <div class="form-group">
          <label for="prof-display-name">Display Name</label>
          <input id="prof-display-name" class="input" value="${api.escapeHtml(me.display_name)}" required maxlength="64" />
        </div>
        <div class="form-group ${(me.role === "hospital_admin" || me.role === "clinician") ? "hidden" : ""}">
          <label for="prof-bio">Care Status Note <span class="ux-opt-tag">Optional</span></label>
          <input id="prof-bio" class="input" value="${api.escapeHtml(me.bio || "")}" maxlength="200" placeholder="e.g. Resting mornings, texts welcome" />
        </div>
        <div class="form-group ${(me.role === "hospital_admin" || me.role === "clinician") ? "hidden" : ""}">
          <label for="prof-wallpaper">Room Background</label>
          <select id="prof-wallpaper" class="input">
            <option value="default">Default Clean</option>
            <option value="aurora">Soft Indigo</option>
            <option value="mint">Calm Mint</option>
          </select>
        </div>
        <button type="submit" class="btn btn-primary">Save Profile</button>
      </form>

      <div style="border-top:1px solid var(--border);margin-top:14px;padding-top:10px;">
        <label class="toggle-row"><span>Sound Chime on New Messages</span><input id="pref-sound" type="checkbox" ${notify.isSoundEnabled() ? "checked" : ""} /></label>
        <label class="toggle-row"><span>Desktop / Browser Notifications</span><input id="pref-desktop-notify" type="checkbox" ${notify.isDesktopNotifyEnabled() ? "checked" : ""} /></label>
      </div>

      <h4 style="margin:14px 0 8px;font-size:0.9rem;">Active Sessions (${sessions.length})</h4>
      <div id="sessions-list" class="list-scroll" style="max-height:160px;margin-bottom:14px;"></div>

      <button type="button" id="logout-btn" class="btn btn-danger btn-full">Sign Out</button>
    `;

    api.renderAvatar(document.getElementById("prof-avatar-preview"), me.display_name, me.avatar);
    document.getElementById("prof-wallpaper").value = me.chat_wallpaper || "default";
    document.getElementById("prof-wallpaper").addEventListener("change", (e) => api.applyWallpaper(e.target.value));
    document.getElementById("prof-avatar-btn").addEventListener("click", () => document.getElementById("prof-avatar-input").click());
    document.getElementById("prof-avatar-input").addEventListener("change", async (e) => {
      const file = e.target.files && e.target.files[0];
      if (!file) return;
      const fd = new FormData();
      fd.append("file", file);
      try {
        const updated = await api.post("/api/users/me/avatar", fd);
        chat.setCurrentUser(updated);
        api.renderAvatar(document.getElementById("my-avatar"), updated.display_name, updated.avatar);
        api.renderAvatar(document.getElementById("prof-avatar-preview"), updated.display_name, updated.avatar);
        notify.toast("Profile photo updated", "success");
      } catch (err) {
        notify.toast(err.message, "error");
      }
    });
    document.getElementById("pref-sound").addEventListener("change", (e) => {
      notify.setSoundEnabled(e.target.checked);
      if (e.target.checked) notify.playChime();
    });
    document.getElementById("pref-desktop-notify").addEventListener("change", async (e) => {
      await notify.setDesktopNotifyEnabled(e.target.checked);
    });

    const sList = document.getElementById("sessions-list");
    sessions.forEach((s) => {
      const row = document.createElement("div");
      row.className = "list-row";
      row.innerHTML = `
        <div style="min-width:0;">
          <div style="font-size:0.82rem;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">
            ${api.escapeHtml(s.device_info || "Browser Session")} ${s.is_current ? '<span class="badge-pill">Current</span>' : ""}
          </div>
          <div style="font-size:0.74rem;color:var(--text-muted);">Started: ${api.escapeHtml(api.formatDateTime(s.created_at))}</div>
        </div>
        ${!s.is_current ? `<button type="button" class="btn btn-secondary revoke-btn" style="min-height:30px;padding:4px 8px;">Revoke</button>` : ""}
      `;
      const revBtn = row.querySelector(".revoke-btn");
      if (revBtn) {
        revBtn.addEventListener("click", async () => {
          try {
            await api.del(`/api/auth/sessions/${s.id}`);
            openProfileModal();
          } catch (err) {
            notify.toast(err.message || "Failed to revoke session", "error");
          }
        });
      }
      sList.appendChild(row);
    });

    document.getElementById("prof-close").addEventListener("click", actions.closeModal);
    document.getElementById("profile-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const updated = await api.patch("/api/users/me", {
          display_name: document.getElementById("prof-display-name").value,
          bio: document.getElementById("prof-bio").value,
          chat_wallpaper: document.getElementById("prof-wallpaper").value,
        });
        chat.setCurrentUser(updated);
        api.applyWallpaper(updated.chat_wallpaper);
        document.getElementById("my-display-name").textContent = updated.display_name;
        api.renderAvatar(document.getElementById("my-avatar"), updated.display_name, updated.avatar);
        notify.toast("Profile updated", "success");
      } catch (err) {
        notify.toast(err.message, "error");
      }
    });

    document.getElementById("logout-btn").addEventListener("click", async () => {
      try {
        await api.post("/api/auth/logout", {});
      } catch (_) {}
      ws.disconnect();
      api.setToken(null);
      window.location.href = "/login";
    });
  }

  async function init() {
    const portalInfo = await api.getPortalInfo().catch(() => null);

    try {
      const me = await api.get("/api/auth/me", { skipAuthRedirect: true });
      if (portalInfo?.is_locked && portalInfo.portal_role && me.role !== portalInfo.portal_role) {
        api.setToken(null);
        window.location.replace("/login");
        return;
      }
      chat.setCurrentUser(me);
    } catch (err) {
      if (!err || err.status === 401 || err.status === 403 || !api.getToken()) {
        api.setToken(null);
        window.location.replace(portalInfo?.is_locked ? "/login" : "/welcome");
        return;
      }
      notify.toast(err.message, "error");
      return;
    }

    try {
      const me = chat.getCurrentUser();
      if (typeof me.easy_read_mode === "boolean") {
        document.body.classList.toggle("easy-read-mode", me.easy_read_mode);
        localStorage.setItem("oncocircle_easy_read", me.easy_read_mode ? "true" : "false");
        document.getElementById("easy-read-toggle-btn")?.classList.toggle("btn-primary", me.easy_read_mode);
      }
      if (typeof me.neuropathy_mode === "boolean") {
        document.body.classList.toggle("neuropathy-mode", me.neuropathy_mode);
        localStorage.setItem("oncocircle_neuropathy", me.neuropathy_mode ? "true" : "false");
        document.getElementById("neuropathy-toggle-btn")?.classList.toggle("btn-primary", me.neuropathy_mode);
      }
      api.applyWallpaper(me.chat_wallpaper);
      document.getElementById("my-display-name").textContent = me.display_name;
      const roleTag = document.getElementById("my-role-tag");
      const roleHuman = (me.role || "patient").replace("_", " ");
      if (roleTag) {
        roleTag.textContent =
          portalInfo?.is_locked && portalInfo.portal_port
            ? `${roleHuman} · Port ${portalInfo.portal_port} ·`
            : `${roleHuman} ·`;
      }
      if (portalInfo?.is_locked && portalInfo.portal_label) {
        document.title = `${portalInfo.portal_label} — OncoCircle AI`;
      }
      const isAdmin = me.role === "hospital_admin";
      const isClinician = me.role === "clinician";
      const isFamily = me.role === "family";
      document.body.dataset.userRole = me.role || "patient";
      document.body.classList.toggle("patient-surface", !isAdmin && !isClinician);
      const peerBtn = document.getElementById("peer-buddy-btn");
      if (peerBtn) peerBtn.classList.toggle("hidden", me.role !== "patient");
      const adminBtn = document.getElementById("mode-admin-btn");
      if (adminBtn) adminBtn.classList.toggle("hidden", !isAdmin);
      const clinBtn = document.getElementById("mode-clinician-btn");
      if (clinBtn) clinBtn.classList.toggle("hidden", !isClinician);

      if (isAdmin) {
        ["mode-hud-btn", "mode-chat-btn", "mode-vault-btn", "agent-btn", "sos-trigger-btn", "neuropathy-toggle-btn", "easy-read-toggle-btn", "global-search-btn"].forEach((id) => {
          document.getElementById(id)?.classList.add("hidden");
        });
      } else if (isClinician) {
        ["mode-hud-btn", "sos-trigger-btn", "neuropathy-toggle-btn", "easy-read-toggle-btn", "chat-quick-bar", "chat-status-edit-btn"].forEach((id) => {
          document.getElementById(id)?.classList.add("hidden");
        });
      } else if (isFamily) {
        ["mode-vault-btn", "agent-btn", "sos-trigger-btn", "neuropathy-toggle-btn", "chat-quick-bar", "chat-copy-ai-btn", "chat-status-edit-btn", "chat-help-btn", "empty-ai-btn"].forEach((id) => {
          document.getElementById(id)?.classList.add("hidden");
        });
      }
      if (window.LanApp.i18n) {
        if (me.preferred_language) {
          await window.LanApp.i18n.setLang(me.preferred_language, false, false);
        } else {
          window.LanApp.i18n.applyStaticTranslations(me);
        }
        const langSel = document.getElementById("lang-select");
        if (langSel) {
          langSel.value = window.LanApp.i18n.getLang();
          langSel.addEventListener("change", (e) => window.LanApp.i18n.setLang(e.target.value, true, true));
        }
      }
      api.renderAvatar(document.getElementById("my-avatar"), me.display_name, me.avatar);

      const [users, convs] = await Promise.all([api.get("/api/users"), api.get("/api/conversations")]);
      chat.setUsers(users);
      chat.setConversations(convs);

      chat.bindWebSocketEvents();
      if (window.LanApp.webrtc) window.LanApp.webrtc.bindEvents();
      if (window.LanApp.medical) window.LanApp.medical.bindWebSocketEvents();
      ws.connect();
      if (window.LanApp.medical) {
        window.LanApp.medical.bindStaticControls();
        if (isAdmin) {
          window.LanApp.medical.setMode("admin");
        } else if (me.role === "clinician") {
          window.LanApp.medical.setMode("clinician");
        } else {
          await window.LanApp.medical.refreshHud();
        }
      }
    } catch (err) {
      notify.toast(err.message, "error");
    }

    // Bind static UI controls (optional chaining preserves role-pruned views cleanly)
    document.getElementById("profile-btn")?.addEventListener("click", openProfileModal);
    document.getElementById("agent-btn")?.addEventListener("click", () => window.LanApp.agent.openPanel());
    document.getElementById("chat-ai-assist-btn")?.addEventListener("click", () => {
      const c = chat.getActiveConversation();
      window.LanApp.agent.openPanel(c ? c.id : null);
    });
    document.getElementById("new-chat-btn")?.addEventListener("click", openNewChatModal);
    document.getElementById("empty-new-chat-btn")?.addEventListener("click", openNewChatModal);
    const emptyAiBtn = document.getElementById("empty-ai-btn");
    if (emptyAiBtn) emptyAiBtn.addEventListener("click", () => window.LanApp.agent.openPanel());
    document.getElementById("starred-btn")?.addEventListener("click", () => chat.openStarredPanel());
    document.getElementById("global-search-btn")?.addEventListener("click", () => chat.openSearchPanel(null));
    const sidebarFilterEl = document.getElementById("sidebar-filter");
    if (sidebarFilterEl) {
      const filterRooms = () => chat.setConversations(chat.getConversations());
      sidebarFilterEl.addEventListener("input", window.LanApp?.craft?.debounce ? window.LanApp.craft.debounce(filterRooms, 160) : filterRooms);
    }

    document.getElementById("mobile-back-btn")?.addEventListener("click", () => chat.closeMobileChat());
    document.getElementById("load-older-btn")?.addEventListener("click", () => chat.loadOlderMessages());
    document.getElementById("chat-search-btn")?.addEventListener("click", () => {
      const c = chat.getActiveConversation();
      if (c) chat.openSearchPanel(c.id);
    });
    document.getElementById("chat-pinned-btn")?.addEventListener("click", () => chat.openPinnedPanel());
    document.getElementById("pinned-bar-open")?.addEventListener("click", () => chat.openPinnedPanel());
    document.getElementById("chat-info-btn")?.addEventListener("click", () => chat.openConversationInfoPanel());
    document.getElementById("chat-header-info")?.addEventListener("click", () => chat.openConversationInfoPanel());
    document.getElementById("chat-unread-btn")?.addEventListener("click", async () => {
      const c = chat.getActiveConversation();
      if (!c) return;
      try {
        const updated = await api.post(`/api/conversations/${c.id}/unread`, {});
        chat.upsertConversation(updated);
        chat.closeMobileChat();
        document.getElementById("chat-active").classList.add("hidden");
        document.getElementById("empty-chat").classList.remove("hidden");
        notify.toast("Marked as unread", "success");
      } catch (err) {
        notify.toast(err.message, "error");
      }
    });

    document.getElementById("side-panel-close").addEventListener("click", () => chat.closeSidePanel());
    document.getElementById("cancel-reply-btn").addEventListener("click", () => {
      const wasEditing = document.getElementById("reply-banner-title")?.textContent === "Editing message";
      chat.setReplyTarget(null);
      chat.setEditTarget(null);
      if (wasEditing) {
        document.getElementById("message-input").value = "";
      }
    });

    document.getElementById("send-btn").addEventListener("click", () => chat.sendCurrentMessage());
    const msgInput = document.getElementById("message-input");
    const msgFeedback = document.getElementById("msg-live-feedback");
    msgInput.addEventListener("input", () => {
      msgInput.style.height = "auto";
      msgInput.style.height = `${Math.min(msgInput.scrollHeight, 120)}px`;
      chat.handleTypingInput();
      if (msgFeedback) {
        const val = msgInput.value || "";
        const urgentRe = /\b(fever|chills|100\.[4-9]|10[1-9]|38\.\d|39\.\d|chest pain|shortness of breath|trouble breathing|heavy bleeding)\b/i;
        if (urgentRe.test(val)) {
          msgFeedback.textContent = "Urgent symptom phrase detected — automated Care Team safety alert checks on send";
          msgFeedback.classList.remove("hidden");
        } else {
          msgFeedback.classList.add("hidden");
          msgFeedback.textContent = "";
        }
      }
    });
    msgInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        chat.sendCurrentMessage();
      }
    });

    const fileInput = document.getElementById("file-input");
    document.getElementById("attach-btn").addEventListener("click", () => fileInput.click());
    fileInput.addEventListener("change", async () => {
      const c = chat.getActiveConversation();
      if (c && fileInput.files && fileInput.files.length > 0) {
        await attachments.handleFileSelection(Array.from(fileInput.files), c.id);
      }
      fileInput.value = "";
    });

    // Support clipboard paste (files + screenshot items) & drag-and-drop uploads inside active chat
    msgInput.addEventListener("paste", async (e) => {
      const c = chat.getActiveConversation();
      if (!c || !e.clipboardData) return;
      const directFiles = e.clipboardData.files ? Array.from(e.clipboardData.files) : [];
      const itemFiles = !directFiles.length && e.clipboardData.items
        ? Array.from(e.clipboardData.items)
            .filter((item) => item.kind === "file")
            .map((item) => item.getAsFile())
            .filter(Boolean)
        : [];
      const files = directFiles.length ? directFiles : itemFiles;
      if (!files.length) return;
      e.preventDefault();
      await attachments.handleFileSelection(files, c.id);
    });

    const chatDropStage = document.getElementById("chat-messages") || document.querySelector(".chat-pane");
    if (chatDropStage) {
      let dragDepth = 0;
      const hasDraggedFiles = (e) => {
        const dt = e.dataTransfer;
        if (!dt) return false;
        if (dt.types && Array.from(dt.types).includes("Files")) return true;
        return Boolean(dt.files && dt.files.length > 0);
      };
      chatDropStage.addEventListener("dragenter", (e) => {
        if (!chat.getActiveConversation() || !hasDraggedFiles(e)) return;
        e.preventDefault();
        dragDepth += 1;
        chatDropStage.classList.add("is-drag-drop");
      });
      chatDropStage.addEventListener("dragover", (e) => {
        if (!chat.getActiveConversation() || !hasDraggedFiles(e)) return;
        e.preventDefault();
        if (e.dataTransfer) e.dataTransfer.dropEffect = "copy";
        chatDropStage.classList.add("is-drag-drop");
      });
      chatDropStage.addEventListener("dragleave", () => {
        dragDepth = Math.max(0, dragDepth - 1);
        if (dragDepth === 0) chatDropStage.classList.remove("is-drag-drop");
      });
      chatDropStage.addEventListener("drop", async (e) => {
        dragDepth = 0;
        chatDropStage.classList.remove("is-drag-drop");
        const c = chat.getActiveConversation();
        if (!c || !e.dataTransfer || !e.dataTransfer.files || e.dataTransfer.files.length === 0) return;
        e.preventDefault();
        await attachments.handleFileSelection(Array.from(e.dataTransfer.files), c.id);
      });
    }

    voice.bindControls();

    const emojiBtn = document.getElementById("emoji-btn");
    if (emojiBtn && window.LanApp.emojiPicker) {
      emojiBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        window.LanApp.emojiPicker.toggle();
      });
    }

    const moreMenu = document.getElementById("composer-more-menu");
    const moreBtn = document.getElementById("more-actions-btn");
    if (moreBtn && moreMenu) {
      moreBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        const willOpen = moreMenu.classList.contains("hidden");
        if (willOpen) {
          const rect = moreBtn.getBoundingClientRect();
          moreMenu.style.left = `${Math.max(8, Math.min(rect.left, window.innerWidth - 220))}px`;
          moreMenu.style.top = `${Math.max(8, rect.top - 104)}px`;
          moreMenu.classList.remove("hidden");
          moreBtn.setAttribute("aria-expanded", "true");
          window.LanApp?.craft?.applyOriginPop?.(moreMenu, moreBtn);
        } else {
          moreMenu.classList.add("hidden");
          moreBtn.setAttribute("aria-expanded", "false");
        }
      });
      document.addEventListener("click", (e) => {
        if (!moreMenu.classList.contains("hidden") && !moreMenu.contains(e.target) && e.target !== moreBtn) {
          moreMenu.classList.add("hidden");
          moreBtn.setAttribute("aria-expanded", "false");
        }
      });
    }

    document.getElementById("open-poll-btn")?.addEventListener("click", () => {
      moreMenu?.classList.add("hidden");
      moreBtn?.setAttribute("aria-expanded", "false");
      openCreatePollModal();
    });
    const handleScheduleOpen = () => {
      moreMenu?.classList.add("hidden");
      moreBtn?.setAttribute("aria-expanded", "false");
      openScheduleModal();
    };
    document.getElementById("schedule-msg-btn")?.addEventListener("click", handleScheduleOpen);
    document.getElementById("open-schedule-btn")?.addEventListener("click", handleScheduleOpen);

    // Clinician 1-tap verified protocol quick-replies bar
    const clinProtoBar = document.getElementById("clin-protocols-bar");
    const clinProtoToggle = document.getElementById("clin-proto-toggle");
    if (clinProtoBar && clinProtoToggle) {
      clinProtoToggle.addEventListener("click", () => {
        const collapsed = clinProtoBar.classList.toggle("is-collapsed");
        clinProtoToggle.setAttribute("aria-expanded", collapsed ? "false" : "true");
      });
      clinProtoBar.addEventListener("click", (e) => {
        const chip = e.target.closest(".clin-proto-chip");
        if (!chip) return;
        const tpl = (chip.dataset.proto || chip.dataset.template || chip.dataset.text || chip.textContent || "").trim();
        if (!tpl) return;
        msgInput.value = tpl;
        msgInput.style.height = "auto";
        msgInput.style.height = `${Math.min(msgInput.scrollHeight, 128)}px`;
        msgInput.dispatchEvent(new Event("input", { bubbles: true }));
        msgInput.focus();
      });
    }

    document.getElementById("call-audio-btn")?.addEventListener("click", () => {
      const c = chat.getActiveConversation();
      if (c && window.LanApp.webrtc) window.LanApp.webrtc.startCall(c.id, chat.getConversationTitle(c), "audio");
    });
    document.getElementById("call-video-btn")?.addEventListener("click", () => {
      const c = chat.getActiveConversation();
      if (c && window.LanApp.webrtc) window.LanApp.webrtc.startCall(c.id, chat.getConversationTitle(c), "video");
    });

    document.getElementById("modal-backdrop").addEventListener("click", (e) => {
      if (e.target.id === "modal-backdrop") actions.closeModal();
    });
  }

  function openCreatePollModal() {
    const conv = chat.getActiveConversation();
    if (!conv) return;
    const backdrop = document.getElementById("modal-backdrop");
    const card = document.getElementById("modal-card");
    card.innerHTML = `
      <div class="modal-header">
        <h3>Create Poll</h3>
        <button type="button" class="icon-btn" id="poll-close">✕</button>
      </div>
      <form id="poll-form">
        <div class="form-group">
          <label for="poll-q">Question</label>
          <input id="poll-q" class="input" required maxlength="240" placeholder="e.g. What time works for demo?" />
        </div>
        <div class="form-group">
          <label>Options (2 to 5)</label>
          <input class="input poll-opt-in" required maxlength="120" placeholder="Option 1" style="margin-bottom:6px;" />
          <input class="input poll-opt-in" required maxlength="120" placeholder="Option 2" style="margin-bottom:6px;" />
          <input class="input poll-opt-in" maxlength="120" placeholder="Option 3 (optional)" style="margin-bottom:6px;" />
          <input class="input poll-opt-in" maxlength="120" placeholder="Option 4 (optional)" />
        </div>
        <label class="toggle-row" style="margin-bottom:12px;">
          <span>Allow multiple choices</span>
          <input id="poll-multi" type="checkbox" />
        </label>
        <button type="submit" class="btn btn-primary btn-full">Send Poll</button>
      </form>
    `;
    backdrop.classList.remove("hidden");
    document.getElementById("poll-close").onclick = actions.closeModal;
    document.getElementById("poll-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const question = document.getElementById("poll-q").value.trim();
      const options = Array.from(card.querySelectorAll(".poll-opt-in"))
        .map((el) => el.value.trim())
        .filter(Boolean);
      const allowMultiple = document.getElementById("poll-multi").checked;
      try {
        await api.post(`/api/conversations/${conv.id}/polls`, {
          question,
          options,
          allow_multiple: allowMultiple,
        });
        actions.closeModal();
      } catch (err) {
        notify.toast(err.message, "error");
      }
    });
  }

  function openScheduleModal() {
    const conv = chat.getActiveConversation();
    if (!conv) return;
    const msgInput = document.getElementById("message-input");
    const prefill = msgInput ? msgInput.value.trim() : "";
    const backdrop = document.getElementById("modal-backdrop");
    const card = document.getElementById("modal-card");
    const defaultDt = new Date(Date.now() + 10 * 60000);
    const localIso = new Date(defaultDt.getTime() - defaultDt.getTimezoneOffset() * 60000).toISOString().slice(0, 16);

    card.innerHTML = `
      <div class="modal-header">
        <h3>Schedule Message</h3>
        <button type="button" class="icon-btn" id="sched-close">✕</button>
      </div>
      <form id="sched-form">
        <div class="form-group">
          <label for="sched-text">Message</label>
          <textarea id="sched-text" class="input" rows="3" required maxlength="10000" placeholder="Message to send later...">${api.escapeHtml(prefill)}</textarea>
        </div>
        <div class="form-group">
          <label for="sched-when">Send At</label>
          <input id="sched-when" class="input" type="datetime-local" value="${localIso}" required />
        </div>
        <button type="submit" class="btn btn-primary btn-full">Schedule</button>
      </form>
    `;
    backdrop.classList.remove("hidden");
    document.getElementById("sched-close").onclick = actions.closeModal;
    document.getElementById("sched-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const content = document.getElementById("sched-text").value.trim();
      const whenRaw = document.getElementById("sched-when").value;
      try {
        await api.post(`/api/conversations/${conv.id}/schedule`, {
          content,
          scheduled_for: new Date(whenRaw).toISOString(),
        });
        if (msgInput && msgInput.value.trim() === content) msgInput.value = "";
        actions.closeModal();
        notify.toast("Message scheduled", "success");
      } catch (err) {
        notify.toast(err.message, "error");
      }
    });
  }

  document.addEventListener("DOMContentLoaded", init);
})();
