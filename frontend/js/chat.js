/* Core chat state, rendering, search, pinned/starred panels, and real-time sync */
window.LanApp = window.LanApp || {};

(function (ns) {
  let currentUser = null;
  let allUsers = [];
  let conversations = [];
  let activeConversationId = null;
  const messagesByConv = new Map();
  const cursorByConv = new Map();
  const hasMoreByConv = new Map();
  const typingByConv = new Map(); // convId -> Set(userId)
  const animatedMessageIds = new Set();
  const reactionSnapshot = new Map(); // msgId -> Map(emoji -> count)
  let pendingReactionBurst = null;

  let replyTarget = null;
  let editTarget = null;
  let typingTimeout = null;
  let isTypingSent = false;
  let isNearBottom = true;
  let unreadWhileScrolledUp = 0;
  let scrollControlBound = false;

  function updateJumpBottomBtn() {
    const btn = document.getElementById("chat-jump-bottom-btn");
    if (!btn) return;
    if (!activeConversationId || isNearBottom) {
      btn.classList.add("hidden");
      return;
    }
    btn.classList.remove("hidden");
    btn.textContent =
      unreadWhileScrolledUp > 0
        ? `↓ ${unreadWhileScrolledUp} New Message${unreadWhileScrolledUp > 1 ? "s" : ""}`
        : "↓ Latest";
  }

  function bindScrollAndJumpControl() {
    if (scrollControlBound) return;
    const scrollEl = document.getElementById("messages-scroll");
    const jumpBtn = document.getElementById("chat-jump-bottom-btn");
    if (!scrollEl || !jumpBtn) return;
    scrollControlBound = true;
    scrollEl.addEventListener("scroll", () => {
      const distFromBottom = scrollEl.scrollHeight - scrollEl.scrollTop - scrollEl.clientHeight;
      isNearBottom = distFromBottom < 80;
      if (isNearBottom) unreadWhileScrolledUp = 0;
      updateJumpBottomBtn();
    });
    jumpBtn.addEventListener("click", () => {
      isNearBottom = true;
      unreadWhileScrolledUp = 0;
      scrollEl.scrollTo({ top: scrollEl.scrollHeight, behavior: "smooth" });
      updateJumpBottomBtn();
    });
  }

  function classifyClinicalCard(msg, conv) {
    if (!msg || msg.deleted_at || !msg.content) return null;
    const text = String(msg.content);
    const isClinicalConv = Boolean(
      conv && (conv.room_type === "clinical" || /clinical\s*room/i.test(conv.name || ""))
    );
    const hasMarker = /^\[(?:RED|AMBER|CHEMO|FIT-FOR|e-?PRESCRIPTION|3D|LAB|ORDER|CYCLE|SOS)/i.test(text);
    if (!isClinicalConv && !hasMarker) return null;

    if (/\[RED\s*TRIAGE|NEUTROPENIC|FEVER\s*[>≥]?\s*38|SPO2\s*[<≤]?\s*92|URGENT\s*CBC|EMERGENCY\s*SOS|\[SOS/i.test(text)) {
      return { tone: "red", icon: "🚨", badge: "Triage / Red Alert", ackable: true };
    }
    if (/3D\s*PAIN\s*PIN|\[3D|DEFERRED|HOLD|CTCAE|AMBER|TOXICITY|MISSED/i.test(text)) {
      const isPin = /3D|PAIN\s*PIN/i.test(text);
      return { tone: "amber", icon: isPin ? "📍" : "⚠️", badge: isPin ? "3D Symptom Pin" : "Cycle / Hold Notice", ackable: true };
    }
    if (/e-?PRESCRIPTION|FIT-FOR-TREATMENT|\[CHEMO|PHLEBOTOM|CBC\s*REPORT|CLEARANCE|ORDER|RX/i.test(text)) {
      const isRx = /e-?PRESCRIPTION|\bRX\b/i.test(text);
      return { tone: "teal", icon: isRx ? "💊" : "🩺", badge: isRx ? "Hospital e-Rx" : "Clinical Order", ackable: true };
    }
    return null;
  }

  async function acknowledgeClinicalMessage(msg, btnEl) {
    if (!msg || !currentUser || currentUser.role !== "clinician") return;
    if (btnEl) btnEl.disabled = true;
    try {
      const alreadyAcked = Boolean(
        msg.reactions && msg.reactions.some((r) => r.emoji === "👍" && r.reacted_by_me)
      );
      if (!alreadyAcked) {
        await toggleReactionOptimistic(msg.id, "👍");
      }
      // Best-effort sync with matching open TriageAlert if this message reflects a live alert
      try {
        const alerts = await ns.api.get("/api/triage-alerts?only_open=true");
        if (Array.isArray(alerts) && alerts.length > 0) {
          const lower = (msg.content || "").toLowerCase();
          const match = alerts.find(
            (a) =>
              (a.title && lower.includes(String(a.title).toLowerCase().slice(0, 16))) ||
              /red\s*triage|fever|spo2|sos/i.test(lower)
          );
          if (match) {
            await ns.api.post(`/api/alerts/${match.id}/acknowledge`, {});
          }
        }
      } catch (_) {}
      ns.notify.toast("Clinical alert acknowledged", "success");
    } catch (err) {
      ns.notify.toast(err.message || "Acknowledge failed", "error");
    } finally {
      if (btnEl) btnEl.disabled = false;
    }
  }

  function setCurrentUser(u) {
    currentUser = u;
  }

  function getCurrentUser() {
    return currentUser;
  }

  function setUsers(list) {
    allUsers = list;
  }

  function getUsers() {
    return allUsers;
  }

  function getConversations() {
    return conversations;
  }

  function getActiveConversation() {
    return conversations.find((c) => c.id === activeConversationId) || null;
  }

  function getConversationTitle(conv) {
    if (conv.type === "group") return conv.name || "Unnamed Group";
    const other = conv.members.find((m) => m.user.id !== currentUser.id);
    return other ? other.user.display_name : "Direct Chat";
  }

  function getOtherPrivateMember(conv) {
    if (conv.type !== "private") return null;
    const entry = conv.members.find((m) => m.user.id !== currentUser.id);
    return entry ? entry.user : null;
  }

  function setConversations(list) {
    conversations = list;
    renderConversationList();
    updateDocumentTitleUnread();
    if (activeConversationId) renderChatHeader();
  }

  function upsertConversation(conv) {
    const idx = conversations.findIndex((c) => c.id === conv.id);
    if (idx >= 0) {
      conversations[idx] = conv;
    } else {
      conversations.unshift(conv);
    }
    conversations.sort((a, b) => new Date(b.updated_at) - new Date(a.updated_at));
    renderConversationList();
    updateDocumentTitleUnread();
    if (conv.id === activeConversationId) renderChatHeader();
  }

  function removeConversation(convId) {
    const idx = conversations.findIndex((c) => c.id === convId);
    if (idx >= 0) conversations.splice(idx, 1);
    if (activeConversationId === convId) {
      activeConversationId = null;
      document.getElementById("chat-active")?.classList.add("hidden");
      document.getElementById("empty-chat")?.classList.remove("hidden");
      document.getElementById("app-shell")?.classList.remove("mobile-chat-open");
    }
    renderConversationList();
    updateDocumentTitleUnread();
  }

  function renderConversationList() {
    const listEl = document.getElementById("conversation-list");
    const filterText = (document.getElementById("sidebar-filter")?.value || "").trim().toLowerCase();
    const filtered = conversations.filter((c) => getConversationTitle(c).toLowerCase().includes(filterText));

    if (filtered.length === 0) {
      listEl.innerHTML = `<div class="muted-state">${
        conversations.length === 0 ? "No Care Rooms linked yet — invite your care team or match with a Peer Buddy." : "No matching Care Rooms."
      }</div>`;
      return;
    }

    listEl.innerHTML = "";
    const groupOrder = [
      { key: "clinical", label: "Clinical Room (Care Team)" },
      { key: "family", label: "Family & Friends Room" },
      { key: "peer_buddy", label: "Peer Buddy Support" },
      { key: "other", label: "Direct & Group Chats" },
    ];
    const buckets = { clinical: [], family: [], peer_buddy: [], other: [] };
    filtered.forEach((conv) => {
      const rt = conv.room_type || conv.type;
      if (rt === "clinical") buckets.clinical.push(conv);
      else if (rt === "family") buckets.family.push(conv);
      else if (rt === "peer_buddy") buckets.peer_buddy.push(conv);
      else buckets.other.push(conv);
    });

    groupOrder.forEach((grp) => {
      const items = buckets[grp.key];
      if (!items.length) return;
      const lbl = document.createElement("div");
      lbl.className = "room-section-label";
      lbl.textContent = grp.label;
      listEl.appendChild(lbl);

      items.forEach((conv) => {
        const title = getConversationTitle(conv);
        const other = getOtherPrivateMember(conv);
        const isOnline = other
          ? Boolean(other.is_online)
          : Boolean(currentUser && conv.members.some((m) => m.user.id !== currentUser.id && m.user.is_online));

        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "conv-item" + (conv.id === activeConversationId ? " active" : "");
        btn.innerHTML = `
          <span class="avatar"></span>
          <span class="conv-body">
            <span class="conv-top">
              <span class="conv-title">${ns.api.escapeHtml(title)}</span>
              <span class="conv-time">${ns.api.escapeHtml(ns.api.formatTime(conv.last_message_at || conv.updated_at))}</span>
            </span>
            <span class="conv-bottom">
              <span class="conv-preview">${ns.api.escapeHtml(conv.last_message_preview || (conv.type === "group" ? `${conv.members.length} members` : "Start a conversation"))}</span>
              ${conv.unread_count > 0 ? `<span class="unread-badge">${conv.unread_count}</span>` : ""}
            </span>
          </span>
        `;
        ns.api.renderAvatar(
          btn.querySelector(".avatar"),
          title,
          other ? other.avatar : conv.avatar,
          isOnline ? '<span class="avatar-online" title="Online"></span>' : ""
        );
        btn.addEventListener("click", () => selectConversation(conv.id));
        listEl.appendChild(btn);
      });
    });

    if (filtered.length <= 3 && currentUser?.role !== "hospital_admin") {
      const tip = document.createElement("div");
      tip.className = "ux-empty-teach";
      tip.style.cssText = "margin:10px 6px 6px;font-size:0.74rem;";
      tip.innerHTML = currentUser?.role === "family"
        ? "<strong>Family Room Privacy</strong><span>Messages here stay warm and practical for rides &amp; meals. Medical notes remain hidden.</span>"
        : "<strong>Separated Care Channels</strong><span>Clinical Room connects you with doctors &amp; caregivers; Family Room coordinates everyday help without cluttering medical threads.</span>";
      listEl.appendChild(tip);
    }
  }

  function renderChatHeader() {
    const conv = getActiveConversation();
    if (!conv) return;
    const title = getConversationTitle(conv);
    const other = getOtherPrivateMember(conv);
    const headerOnline = other
      ? Boolean(other.is_online)
      : Boolean(currentUser && conv.members.some((m) => m.user.id !== currentUser.id && m.user.is_online));
    document.getElementById("chat-title").textContent = title;
    ns.api.renderAvatar(
      document.getElementById("chat-avatar"),
      title,
      other ? other.avatar : conv.avatar,
      headerOnline ? '<span class="avatar-online" title="Online"></span>' : ""
    );
    const callAudioBtn = document.getElementById("call-audio-btn");
    const callVideoBtn = document.getElementById("call-video-btn");
    if (callAudioBtn) callAudioBtn.classList.toggle("hidden", conv.type !== "private");
    if (callVideoBtn) callVideoBtn.classList.toggle("hidden", conv.type !== "private");

    const typingSet = typingByConv.get(conv.id);
    if (typingSet && typingSet.size > 0) {
      const names = Array.from(typingSet)
        .map((uid) => {
          const m = conv.members.find((x) => x.user.id === uid);
          return m ? m.user.display_name : "Someone";
        })
        .join(", ");
      document.getElementById("chat-subtitle").textContent = `${names} typing...`;
      return;
    }

    if (conv.type === "private") {
      const other = getOtherPrivateMember(conv);
      if (other) {
        document.getElementById("chat-subtitle").textContent = other.is_online
          ? "Online"
          : `Last seen ${ns.api.formatDateTime(other.last_seen)}`;
      }
    } else {
      const onlineCount = conv.members.filter((m) => m.user.id !== currentUser.id && m.user.is_online).length;
      const dis = conv.disappearing_seconds ? ` · ⏱ ${conv.disappearing_seconds}s` : "";
      document.getElementById("chat-subtitle").textContent = `${conv.members.length} members (${onlineCount} online)${dis}`;
    }
  }

  async function refreshPinnedBar(convId) {
    const bar = document.getElementById("pinned-bar");
    const textEl = document.getElementById("pinned-bar-text");
    try {
      const pinned = await ns.api.get(`/api/conversations/${convId}/pinned`);
      if (convId !== activeConversationId) return;
      if (pinned.length === 0) {
        bar.classList.add("hidden");
        return;
      }
      bar.classList.remove("hidden");
      const top = pinned[0];
      textEl.textContent = `${top.sender_name}: ${top.content || `[${top.message_type}]`}`;
      document.getElementById("pinned-bar-content").onclick = () => scrollToMessage(top.id);
    } catch (_) {
      bar.classList.add("hidden");
    }
  }

  async function selectConversation(convId) {
    activeConversationId = convId;
    isNearBottom = true;
    unreadWhileScrolledUp = 0;
    bindScrollAndJumpControl();
    updateJumpBottomBtn();
    setReplyTarget(null);
    setEditTarget(null);
    ns.attachments.clearPending();
    ns.voice.reset();

    document.getElementById("app-shell")?.classList.remove("hud-mode");
    document.getElementById("medical-hud-view")?.classList.add("hidden");
    document.getElementById("empty-chat").classList.add("hidden");
    document.getElementById("chat-active").classList.remove("hidden");
    document.getElementById("app-shell").classList.add("mobile-chat-open");
    document.getElementById("mode-hud-btn")?.classList.remove("active");
    document.getElementById("mode-vault-btn")?.classList.remove("active");
    document.getElementById("mode-chat-btn")?.classList.add("active");

    renderConversationList();
    renderChatHeader();
    if (ns.medical?.syncChatRoomChrome) ns.medical.syncChatRoomChrome(getActiveConversation());
    ns.ws.send("conversation.active", { conversation_id: convId });

    await loadInitialMessages(convId);
    await refreshPinnedBar(convId);
    await acknowledgeVisibleRead(convId);
  }

  function closeMobileChat() {
    activeConversationId = null;
    document.getElementById("app-shell").classList.remove("mobile-chat-open");
    ns.ws.send("conversation.active", { conversation_id: null });
    renderConversationList();
  }

  async function loadInitialMessages(convId) {
    const listEl = document.getElementById("messages-list");
    listEl.innerHTML = `<div class="muted-state">Loading messages...</div>`;
    try {
      const page = await ns.api.get(`/api/conversations/${convId}/messages?limit=30`);
      page.items.forEach((m) => {
        animatedMessageIds.add(m.id);
        seedReactionSnapshot(m);
      });
      messagesByConv.set(convId, page.items);
      cursorByConv.set(convId, page.next_cursor);
      hasMoreByConv.set(convId, page.has_more);
      renderMessages(convId, true);
      // Acknowledge delivery for any loaded messages from others
      const incomingIds = page.items.filter((m) => m.sender_id !== currentUser.id).map((m) => m.id);
      if (incomingIds.length > 0) {
        ns.ws.send("message.delivered", { message_ids: incomingIds });
      }
    } catch (err) {
      listEl.innerHTML = `<div class="error-banner">${ns.api.escapeHtml(err.message)}</div>`;
    }
  }

  async function loadOlderMessages() {
    const convId = activeConversationId;
    const cursor = cursorByConv.get(convId);
    if (!convId || !cursor) return;
    const scrollEl = document.getElementById("messages-scroll");
    const prevHeight = scrollEl.scrollHeight;
    try {
      const page = await ns.api.get(`/api/conversations/${convId}/messages?before=${encodeURIComponent(cursor)}&limit=30`);
      const existing = messagesByConv.get(convId) || [];
      const seen = new Set(existing.map((m) => m.id));
      page.items.forEach((m) => {
        animatedMessageIds.add(m.id);
        seedReactionSnapshot(m);
      });
      const merged = [...page.items.filter((m) => !seen.has(m.id)), ...existing];
      messagesByConv.set(convId, merged);
      cursorByConv.set(convId, page.next_cursor);
      hasMoreByConv.set(convId, page.has_more);
      renderMessages(convId, false);
      scrollEl.scrollTop = scrollEl.scrollHeight - prevHeight;
    } catch (err) {
      ns.notify.toast(err.message, "error");
    }
  }

  async function acknowledgeVisibleRead(convId) {
    const msgs = messagesByConv.get(convId) || [];
    const lastId = msgs.length > 0 ? msgs[msgs.length - 1].id : null;
    try {
      const updated = await ns.api.post(`/api/conversations/${convId}/read`, {
        last_read_message_id: lastId,
      });
      upsertConversation(updated);
      ns.ws.send("message.read", { conversation_id: convId, last_read_message_id: lastId });
    } catch (_) {}
  }

  function isJumboEmoji(text) {
    const trimmed = String(text || "").trim();
    if (!trimmed || trimmed.length > 24) return false;
    // Match 1 to 3 emoji clusters with optional whitespace and zero non-emoji text
    try {
      const stripped = trimmed.replace(/[\p{Extended_Pictographic}\uFE0F\u200D\s]/gu, "");
      if (stripped.length > 0) return false;
      const matches = trimmed.match(/\p{Extended_Pictographic}/gu) || [];
      return matches.length >= 1 && matches.length <= 3;
    } catch (_) {
      return false;
    }
  }

  function renderTextWithLinks(container, text) {
    const urlRegex = /https?:\/\/[^\s<>"']+/gi;
    let lastIdx = 0;
    const foundUrls = [];
    let match;

    while ((match = urlRegex.exec(text)) !== null) {
      if (match.index > lastIdx) {
        container.appendChild(document.createTextNode(text.slice(lastIdx, match.index)));
      }
      // Strip trailing punctuation like .,!?) if not part of URL
      let rawUrl = match[0];
      let trailing = "";
      while (/[.,!?;:)]$/.test(rawUrl) && (rawUrl.match(/\(/g) || []).length <= (rawUrl.match(/\)/g) || []).length) {
        trailing = rawUrl.slice(-1) + trailing;
        rawUrl = rawUrl.slice(0, -1);
      }

      try {
        const parsed = new URL(rawUrl);
        if (parsed.protocol === "http:" || parsed.protocol === "https:") {
          const a = document.createElement("a");
          a.className = "message-link";
          a.href = parsed.href;
          a.target = "_blank";
          a.rel = "noopener noreferrer";
          a.textContent = rawUrl;
          container.appendChild(a);
          if (!foundUrls.some((u) => u.href === parsed.href)) {
            foundUrls.push(parsed);
          }
        } else {
          container.appendChild(document.createTextNode(rawUrl));
        }
      } catch (_) {
        container.appendChild(document.createTextNode(rawUrl));
      }

      if (trailing) {
        container.appendChild(document.createTextNode(trailing));
      }
      lastIdx = match.index + match[0].length;
    }

    if (lastIdx < text.length) {
      container.appendChild(document.createTextNode(text.slice(lastIdx)));
    }
    return foundUrls;
  }

  function formatDayLabel(isoString) {
    const d = new Date(isoString);
    if (Number.isNaN(d.getTime())) return "";
    const today = new Date();
    const yesterday = new Date();
    yesterday.setDate(today.getDate() - 1);
    if (d.toDateString() === today.toDateString()) return "Today";
    if (d.toDateString() === yesterday.toDateString()) return "Yesterday";
    return d.toLocaleDateString([], { dateStyle: "medium" });
  }

  function updateDocumentTitleUnread() {
    const totalUnread = conversations.reduce((sum, c) => sum + (c.unread_count || 0), 0);
    document.title = totalUnread > 0 ? `(${totalUnread}) OncoCircle AI` : "OncoCircle AI";
  }

  function seedReactionSnapshot(msg) {
    const map = new Map();
    (msg.reactions || []).forEach((r) => map.set(r.emoji, r.count));
    reactionSnapshot.set(msg.id, map);
  }

  function spawnReactionBurst(anchorEl, emoji) {
    if (ns.craft?.isReducedMotion?.() || (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches)) return;
    if (["❤️", "❤", "♥", "💖", "💗", "🩺"].includes(emoji) && ns.craft?.spawnCalmHeart) {
      ns.craft.spawnCalmHeart(anchorEl);
      return;
    }
    requestAnimationFrame(() => {
      const rect = anchorEl.getBoundingClientRect();
      if (!rect.width) return;
      const cx = rect.left + rect.width / 2;
      const cy = rect.top + rect.height / 2;
      const vectors = [
        { tx: -28, ty: -34, rot: -28, glyph: emoji },
        { tx: 0, ty: -42, rot: 12, glyph: "✨" },
        { tx: 28, ty: -34, rot: 26, glyph: emoji },
        { tx: -34, ty: -10, rot: -20, glyph: "✨" },
        { tx: 34, ty: -10, rot: 22, glyph: emoji },
        { tx: 16, ty: 24, rot: 18, glyph: "✨" },
      ];
      vectors.forEach((v) => {
        const p = document.createElement("span");
        p.className = "reaction-burst-particle";
        p.textContent = v.glyph;
        p.style.left = `${cx - 8}px`;
        p.style.top = `${cy - 8}px`;
        p.style.setProperty("--tx", `${v.tx}px`);
        p.style.setProperty("--ty", `${v.ty}px`);
        p.style.setProperty("--rot", `${v.rot}deg`);
        document.body.appendChild(p);
        setTimeout(() => p.remove(), 700);
      });
    });
  }

  function renderTick(status) {
    if (status === "sending") return `<span class="message-tick" title="Sending..." style="opacity:0.65;">⏳</span>`;
    if (status === "read") return `<span class="message-tick read" title="Read">✓✓</span>`;
    if (status === "delivered") return `<span class="message-tick" title="Delivered">✓✓</span>`;
    return `<span class="message-tick" title="Sent">✓</span>`;
  }

  function renderMessages(convId, scrollToBottom) {
    if (convId !== activeConversationId) return;
    const conv = getActiveConversation();
    const listEl = document.getElementById("messages-list");
    const olderWrap = document.getElementById("load-older-wrap");
    olderWrap.classList.toggle("hidden", !hasMoreByConv.get(convId));

    const msgs = messagesByConv.get(convId) || [];
    if (msgs.length === 0) {
      listEl.innerHTML = `<div class="muted-state">No messages yet. Say hello!</div>`;
      return;
    }

    listEl.innerHTML = "";
    let lastDay = "";
    msgs.forEach((msg) => {
      const dayLabel = formatDayLabel(msg.created_at);
      if (dayLabel && dayLabel !== lastDay) {
        lastDay = dayLabel;
        const divEl = document.createElement("div");
        divEl.className = "date-divider";
        divEl.textContent = dayLabel;
        listEl.appendChild(divEl);
      }

      const isMine = msg.sender_id === currentUser.id;
      const isFreshMessage = !animatedMessageIds.has(msg.id);
      if (isFreshMessage) animatedMessageIds.add(msg.id);
      const row = document.createElement("div");
      row.className = "message-row " + (isMine ? "outgoing" : "incoming") + (isFreshMessage ? " msg-enter" : "");
      row.dataset.messageId = msg.id;

      const bubble = document.createElement("div");
      bubble.className = "message-bubble";

      if (conv && conv.type === "group" && !isMine) {
        const senderEl = document.createElement("div");
        senderEl.className = "message-sender";
        senderEl.textContent = msg.sender_name;
        bubble.appendChild(senderEl);
      }

      if (msg.on_behalf_of_name && !msg.deleted_at) {
        const proxyEl = document.createElement("div");
        proxyEl.className = "proxy-tag";
        proxyEl.textContent = `Caregiver Proxy · On behalf of ${msg.on_behalf_of_name}`;
        bubble.appendChild(proxyEl);
      }

      if (msg.forwarded_from_id && !msg.deleted_at) {
        const fwd = document.createElement("div");
        fwd.className = "forwarded-tag";
        fwd.textContent = msg.forwarded_from_sender_name
          ? `Forwarded · Originally from ${msg.forwarded_from_sender_name}`
          : "Forwarded";
        bubble.appendChild(fwd);
      }

      if (msg.reply_preview && !msg.deleted_at) {
        const q = document.createElement("div");
        q.className = "reply-quote";
        q.innerHTML = `
          <div class="reply-quote-sender">${ns.api.escapeHtml(msg.reply_preview.sender_name)}</div>
          <div class="reply-quote-text">${ns.api.escapeHtml(msg.reply_preview.content)}</div>
        `;
        q.addEventListener("click", () => scrollToMessage(msg.reply_preview.id));
        bubble.appendChild(q);
      }

      if (msg.deleted_at) {
        const delEl = document.createElement("div");
        delEl.className = "message-text message-deleted";
        delEl.textContent = msg.content;
        bubble.appendChild(delEl);
      } else if (msg.message_type === "poll" && msg.poll) {
        const pollCard = document.createElement("div");
        pollCard.className = "poll-card";
        const total = msg.poll.total_votes || 0;
        pollCard.innerHTML = `
          <div class="poll-question">📊 ${ns.api.escapeHtml(msg.poll.question)}</div>
          <div class="poll-meta">${msg.poll.allow_multiple ? "Multiple choice" : "Single choice"} · ${total} vote(s)</div>
        `;
        msg.poll.options.forEach((opt, idx) => {
          const pct = total > 0 ? Math.round((opt.count / total) * 100) : 0;
          const optBtn = document.createElement("button");
          optBtn.type = "button";
          optBtn.className = "poll-option-btn" + (opt.voted_by_me ? " voted" : "");
          optBtn.innerHTML = `
            <span class="poll-bar-fill" style="width:${pct}%"></span>
            <span class="poll-opt-label">${opt.voted_by_me ? "✓ " : ""}${ns.api.escapeHtml(opt.text)}</span>
            <span class="poll-opt-pct">${opt.count} (${pct}%)</span>
          `;
          optBtn.addEventListener("click", async () => {
            try {
              const updated = await ns.api.post(`/api/messages/${msg.id}/vote`, { option_index: idx });
              upsertMessageLocally(updated);
            } catch (err) {
              ns.notify.toast(err.message, "error");
            }
          });
          pollCard.appendChild(optBtn);
        });
        bubble.appendChild(pollCard);
      } else {
        const isClinicalRoom = Boolean(
          conv && (conv.room_type === "clinical" || /clinical\s*room/i.test(conv.name || ""))
        );
        const clinCard = msg.content ? classifyClinicalCard(msg, conv) : null;
        if (msg.content && clinCard) {
          bubble.classList.add("has-clin-card");
          const cardEl = document.createElement("div");
          cardEl.className = `clin-room-card tone-${clinCard.tone}`;
          const headEl = document.createElement("div");
          headEl.className = "clin-room-card-head";
          headEl.innerHTML = `<span class="clin-room-badge">${clinCard.icon} ${ns.api.escapeHtml(clinCard.badge)}</span>`;
          cardEl.appendChild(headEl);

          const bodyEl = document.createElement("div");
          bodyEl.className = "message-text clin-room-card-body";
          renderTextWithLinks(bodyEl, msg.content);
          cardEl.appendChild(bodyEl);

          if (currentUser && currentUser.role === "clinician" && clinCard.ackable && !isMine) {
            const isAcked = Boolean(
              msg.reactions && msg.reactions.some((r) => r.emoji === "👍" && r.reacted_by_me)
            );
            const actWrap = document.createElement("div");
            actWrap.className = "clin-card-actions";
            const ackBtn = document.createElement("button");
            ackBtn.type = "button";
            ackBtn.className = "btn clin-msg-ack-btn" + (isAcked ? " is-acked" : "");
            ackBtn.textContent = isAcked ? "✓ Acknowledged" : "✓ Acknowledge";
            if (isAcked) ackBtn.disabled = true;
            ackBtn.addEventListener("click", (e) => {
              e.stopPropagation();
              acknowledgeClinicalMessage(msg, ackBtn);
            });
            actWrap.appendChild(ackBtn);
            cardEl.appendChild(actWrap);
          }
          bubble.appendChild(cardEl);
        } else if (msg.content) {
          const textEl = document.createElement("div");
          textEl.className = "message-text" + (isJumboEmoji(msg.content) ? " jumbo-emoji" : "");
          const links = renderTextWithLinks(textEl, msg.content);
          bubble.appendChild(textEl);

          if (links.length > 0) {
            const firstUrl = links[0];
            const card = document.createElement("a");
            card.className = "link-preview-card";
            card.href = firstUrl.href;
            card.target = "_blank";
            card.rel = "noopener noreferrer";
            card.innerHTML = `
              <span class="link-preview-ico">🔗</span>
              <span style="min-width:0;flex:1;">
                <div class="link-preview-host">${ns.api.escapeHtml(firstUrl.hostname)}</div>
                <div class="link-preview-url">${ns.api.escapeHtml(firstUrl.href)}</div>
              </span>
              <span class="link-preview-ext">↗</span>
            `;
            bubble.appendChild(card);
          }
        }
        if (msg.attachments && msg.attachments.length > 0) {
          const attWrap = document.createElement("div");
          attWrap.className = "message-attachments";
          msg.attachments.forEach((att) => attWrap.appendChild(ns.attachments.renderAttachmentElement(att)));
          bubble.appendChild(attWrap);
        }
      }

      const footer = document.createElement("div");
      footer.className = "message-footer";
      const badges = [];
      if (msg.is_pinned) badges.push("📌");
      if (msg.is_starred) badges.push("★");
      if (msg.expires_at) badges.push("⏱");
      if (msg.edited_at && !msg.deleted_at) badges.push("edited");

      const isClinicalMsg = Boolean(
        !msg.deleted_at &&
          msg.content &&
          ((conv && (conv.room_type === "clinical" || /clinical\s*room/i.test(conv.name || ""))) ||
            classifyClinicalCard(msg, conv))
      );
      footer.innerHTML = `
        <span>${badges.join(" ")}</span>
        <span>${ns.api.escapeHtml(ns.api.formatTime(msg.created_at))}</span>
        ${isMine ? renderTick(msg.status) : ""}
      `;
      if (isClinicalMsg) {
        const listenBtn = document.createElement("button");
        listenBtn.type = "button";
        listenBtn.className = "chat-listen-btn";
        listenBtn.textContent = "🔊 Listen";
        listenBtn.title = "Listen in selected language";
        listenBtn.addEventListener("click", (e) => {
          e.stopPropagation();
          ns.notify?.speakText?.(msg.content, listenBtn);
        });
        footer.prepend(listenBtn);
      }
      bubble.appendChild(footer);

      const trigger = document.createElement("button");
      trigger.type = "button";
      trigger.className = "message-actions-trigger";
      trigger.textContent = "▾";
      trigger.setAttribute("aria-label", "Message actions");
      trigger.addEventListener("click", (e) => {
        e.stopPropagation();
        const rect = trigger.getBoundingClientRect();
        ns.actions.openContextMenu(msg, conv, currentUser, rect.left, rect.bottom + 4);
      });
      bubble.appendChild(trigger);

      bubble.addEventListener("contextmenu", (e) => {
        e.preventDefault();
        ns.actions.openContextMenu(msg, conv, currentUser, e.clientX, e.clientY);
      });

      row.appendChild(bubble);

      if (msg.reactions && msg.reactions.length > 0 && !msg.deleted_at) {
        const prevMap = reactionSnapshot.get(msg.id) || new Map();
        const nextMap = new Map();
        const rBar = document.createElement("div");
        rBar.className = "reactions-bar";
        msg.reactions.forEach((r) => {
          nextMap.set(r.emoji, r.count);
          const prevCount = prevMap.get(r.emoji) || 0;
          const isTargetBurst =
            pendingReactionBurst &&
            pendingReactionBurst.messageId === msg.id &&
            pendingReactionBurst.emoji === r.emoji;
          const shouldPop = isTargetBurst || r.count > prevCount;

          const chip = document.createElement("button");
          chip.type = "button";
          chip.className = "reaction-chip" + (r.reacted_by_me ? " mine" : "") + (shouldPop ? " reaction-pop" : "");
          chip.innerHTML = `<span class="reaction-emoji">${ns.api.escapeHtml(r.emoji)}</span><span class="reaction-count">${r.count}</span>`;
          chip.addEventListener("click", () => {
            toggleReactionOptimistic(msg.id, r.emoji);
          });
          rBar.appendChild(chip);
          if (shouldPop) {
            spawnReactionBurst(chip, r.emoji);
          }
        });
        reactionSnapshot.set(msg.id, nextMap);
        row.appendChild(rBar);
      } else {
        reactionSnapshot.delete(msg.id);
      }

      if (!msg.deleted_at && ns.craft?.bindSwipeToAction) {
        ns.craft.bindSwipeToAction(row, {
          label: "↩ Reply",
          onTrigger: () => setReplyTarget(msg),
        });
      }

      listEl.appendChild(row);
    });
    pendingReactionBurst = null;

    if (scrollToBottom || isNearBottom) {
      const scrollEl = document.getElementById("messages-scroll");
      scrollEl.scrollTop = scrollEl.scrollHeight;
      isNearBottom = true;
      unreadWhileScrolledUp = 0;
      ns.craft?.bindElasticScroll?.(scrollEl);
    }
    updateJumpBottomBtn();
  }

  function scrollToMessage(messageId) {
    const row = document.querySelector(`.message-row[data-message-id="${messageId}"]`);
    if (!row) {
      ns.notify.toast("Original message is outside loaded history; load older messages to view it.", "info");
      return;
    }
    row.scrollIntoView({ behavior: "smooth", block: "center" });
    const bubble = row.querySelector(".message-bubble");
    if (bubble) {
      bubble.classList.add("highlight");
      setTimeout(() => bubble.classList.remove("highlight"), 1800);
    }
  }

  function upsertMessageLocally(msg) {
    const list = messagesByConv.get(msg.conversation_id) || [];
    const idx = list.findIndex((m) => m.id === msg.id);
    if (idx >= 0) {
      // Preserve local per-user star state on shared broadcast updates unless explicitly overridden
      const prevStar = list[idx].is_starred;
      list[idx] = Object.assign({}, msg, { is_starred: msg.is_starred || prevStar });
    } else {
      list.push(msg);
      list.sort((a, b) => new Date(a.created_at) - new Date(b.created_at));
    }

    // Keep reply-quote excerpts in sync when a parent message is edited or deleted
    list.forEach((m) => {
      if (m.reply_preview && m.reply_preview.id === msg.id) {
        m.reply_preview = Object.assign({}, m.reply_preview, {
          content: msg.deleted_at ? msg.content : msg.content || `[${msg.message_type}]`,
          deleted: Boolean(msg.deleted_at),
        });
      }
    });

    messagesByConv.set(msg.conversation_id, list);
    if (msg.conversation_id === activeConversationId) {
      const isOwn = currentUser && msg.sender_id === currentUser.id;
      const shouldScroll = idx < 0 && (isOwn || isNearBottom);
      if (idx < 0 && !isOwn && !isNearBottom) {
        unreadWhileScrolledUp += 1;
      }
      renderMessages(msg.conversation_id, shouldScroll);
      if (msg.is_pinned) {
        refreshPinnedBar(msg.conversation_id);
      }
    }
  }

  async function toggleReactionOptimistic(messageId, emoji) {
    let targetMsg = null;
    for (const list of messagesByConv.values()) {
      const found = list.find((m) => m.id === messageId);
      if (found) {
        targetMsg = found;
        break;
      }
    }
    if (!targetMsg) return;

    const prevReactions = (targetMsg.reactions || []).map((r) => Object.assign({}, r));
    const alreadyMineSame = prevReactions.some((r) => r.emoji === emoji && r.reacted_by_me);

    // Build next optimistic reactions array (user can have 1 active emoji reaction per message)
    const nextReactions = [];
    let addedTarget = false;
    prevReactions.forEach((r) => {
      if (r.reacted_by_me) {
        const nextCount = r.count - 1;
        if (nextCount > 0) {
          nextReactions.push({ emoji: r.emoji, count: nextCount, reacted_by_me: false });
        }
      } else if (r.emoji === emoji && !alreadyMineSame) {
        nextReactions.push({ emoji: r.emoji, count: r.count + 1, reacted_by_me: true });
        addedTarget = true;
      } else {
        nextReactions.push(Object.assign({}, r));
      }
    });
    if (!alreadyMineSame && !addedTarget) {
      nextReactions.push({ emoji, count: 1, reacted_by_me: true });
    }

    targetMsg.reactions = nextReactions;
    if (!alreadyMineSame) {
      pendingReactionBurst = { messageId, emoji };
    }
    if (targetMsg.conversation_id === activeConversationId) {
      renderMessages(targetMsg.conversation_id, false);
    }

    try {
      if (alreadyMineSame) {
        await ns.api.del(`/api/messages/${messageId}/reactions`);
      } else {
        await ns.api.post(`/api/messages/${messageId}/reactions`, { emoji });
      }
    } catch (err) {
      targetMsg.reactions = prevReactions;
      if (targetMsg.conversation_id === activeConversationId) {
        renderMessages(targetMsg.conversation_id, false);
      }
      ns.notify.toast(err.message || "Failed to update reaction", "error");
    }
  }

  function replaceOptimisticMessage(tempId, serverMsg) {
    const list = messagesByConv.get(serverMsg.conversation_id) || [];
    const cleaned = list.filter((m) => m.id !== tempId);
    messagesByConv.set(serverMsg.conversation_id, cleaned);
    upsertMessageLocally(serverMsg);
  }

  function removeMessageLocally(convId, messageId) {
    const list = messagesByConv.get(convId);
    if (!list) return;
    messagesByConv.set(
      convId,
      list.filter((m) => m.id !== messageId)
    );
    if (convId === activeConversationId) renderMessages(convId, false);
  }

  function updateLocalStar(messageId, isStarred) {
    messagesByConv.forEach((list, cid) => {
      const target = list.find((m) => m.id === messageId);
      if (target) {
        target.is_starred = isStarred;
        if (cid === activeConversationId) renderMessages(cid, false);
      }
    });
  }

  function setReplyTarget(msg) {
    editTarget = null;
    replyTarget = msg;
    const banner = document.getElementById("reply-banner");
    if (!msg) {
      banner.classList.add("hidden");
      return;
    }
    document.getElementById("reply-banner-title").textContent = `Replying to ${msg.sender_name}`;
    document.getElementById("reply-banner-text").textContent = msg.content || `[${msg.message_type}]`;
    banner.classList.remove("hidden");
    document.getElementById("message-input").focus();
  }

  function setEditTarget(msg) {
    replyTarget = null;
    editTarget = msg;
    const banner = document.getElementById("reply-banner");
    const input = document.getElementById("message-input");
    if (!msg) {
      banner.classList.add("hidden");
      return;
    }
    document.getElementById("reply-banner-title").textContent = "Editing message";
    document.getElementById("reply-banner-text").textContent = msg.content;
    banner.classList.remove("hidden");
    input.value = msg.content;
    input.focus();
  }

  async function sendCurrentMessage() {
    if (!activeConversationId) return;
    const input = document.getElementById("message-input");

    if (ns.voice.isRecording()) {
      ns.voice.stopRecording();
      return;
    }

    if (ns.voice.hasPendingVoice()) {
      try {
        const att = await ns.voice.uploadAndConsumeVoice(activeConversationId);
        if (att) {
          const msg = await ns.api.post(`/api/conversations/${activeConversationId}/messages`, {
            content: "",
            message_type: "voice",
            reply_to_id: replyTarget ? replyTarget.id : null,
            attachment_ids: [att.id],
          });
          setReplyTarget(null);
          upsertMessageLocally(msg);
        }
      } catch (err) {
        ns.notify.toast(err.message, "error");
      }
      return;
    }

    const content = input.value.trim();
    if (editTarget) {
      if (!content) {
        ns.notify.toast("Edited message cannot be empty", "error");
        return;
      }
      try {
        const updated = await ns.api.patch(`/api/messages/${editTarget.id}`, { content });
        upsertMessageLocally(updated);
        input.value = "";
        document.getElementById("msg-live-feedback")?.classList.add("hidden");
        setEditTarget(null);
      } catch (err) {
        ns.notify.toast(err.message, "error");
      }
      return;
    }

    const pending = ns.attachments.getPending();
    if (!content && pending.length === 0) return;

    const sendConvId = activeConversationId;
    const draftReply = replyTarget;
    const draftAttachments = pending.slice();
    const attachmentIds = draftAttachments.map((a) => a.id);
    const msgType = attachmentIds.length > 0 ? "media" : "text";
    const proxyPatientId = ns.medical?.getProxyPatientId ? ns.medical.getProxyPatientId() : null;
    const tempId = `opt_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`;

    // Optimistically clear input & render bubble immediately
    const optimisticMsg = {
      id: tempId,
      conversation_id: sendConvId,
      sender_id: currentUser.id,
      sender_name: currentUser.display_name || "You",
      on_behalf_of_id: proxyPatientId,
      on_behalf_of_name: null,
      content,
      message_type: msgType,
      reply_to_id: draftReply ? draftReply.id : null,
      reply_preview: draftReply
        ? {
            id: draftReply.id,
            sender_name: draftReply.sender_name,
            content: draftReply.content || `[${draftReply.message_type}]`,
          }
        : null,
      attachments: draftAttachments,
      reactions: [],
      status: "sending",
      created_at: new Date().toISOString(),
      is_pinned: false,
      is_starred: false,
      _optimistic: true,
    };

    input.value = "";
    input.style.height = "auto";
    document.getElementById("msg-live-feedback")?.classList.add("hidden");
    setReplyTarget(null);
    ns.attachments.clearPending();
    upsertMessageLocally(optimisticMsg);
    if (isTypingSent) {
      isTypingSent = false;
      ns.ws.send("typing.stopped", { conversation_id: sendConvId });
    }

    try {
      const msg = await ns.api.post(`/api/conversations/${sendConvId}/messages`, {
        content,
        message_type: msgType,
        reply_to_id: draftReply ? draftReply.id : null,
        attachment_ids: attachmentIds,
        on_behalf_of_id: proxyPatientId,
      });
      replaceOptimisticMessage(tempId, msg);
    } catch (err) {
      removeMessageLocally(sendConvId, tempId);
      if (activeConversationId === sendConvId && !input.value.trim()) {
        input.value = content;
        if (draftReply && !replyTarget) setReplyTarget(draftReply);
      }
      ns.notify.toast(err.message || "Failed to send message", "error");
    }
  }

  function handleTypingInput() {
    if (!activeConversationId) return;
    if (!isTypingSent) {
      isTypingSent = true;
      ns.ws.send("typing.started", { conversation_id: activeConversationId });
    }
    if (typingTimeout) clearTimeout(typingTimeout);
    typingTimeout = setTimeout(() => {
      if (isTypingSent && activeConversationId) {
        isTypingSent = false;
        ns.ws.send("typing.stopped", { conversation_id: activeConversationId });
      }
    }, 2200);
  }

  // Side Panels: Search, Pinned, Starred, Conversation Info
  function openSidePanel(title, renderFn) {
    const panel = document.getElementById("side-panel");
    document.getElementById("side-panel-title").textContent = title;
    const body = document.getElementById("side-panel-body");
    body.innerHTML = "";
    panel.classList.remove("hidden");
    renderFn(body);
  }

  function closeSidePanel() {
    document.getElementById("side-panel").classList.add("hidden");
    document.getElementById("agent-btn")?.classList.remove("ai-open");
  }

  function openSearchPanel(scopeConversationId = null) {
    openSidePanel(scopeConversationId ? "Search in Chat" : "Search Messages", (body) => {
      body.innerHTML = `
        <form id="search-form" style="display:flex;flex-direction:column;gap:8px;">
          <input id="search-q" class="input" type="search" required placeholder="Search message text..." />
          <select id="search-sender" class="input">
            <option value="">Any sender</option>
          </select>
          <button type="submit" class="btn btn-primary">Search</button>
        </form>
        <div id="search-results" class="list-scroll" style="max-height:none;"></div>
      `;
      const senderSelect = document.getElementById("search-sender");
      const participants = [currentUser, ...allUsers];
      participants.forEach((u) => {
        const opt = document.createElement("option");
        opt.value = u.id;
        opt.textContent = `${u.display_name} (@${u.username})`;
        senderSelect.appendChild(opt);
      });

      async function runSearch(page = 1) {
        const q = document.getElementById("search-q").value.trim();
        const senderId = senderSelect.value;
        if (!q) return;
        const resultsEl = document.getElementById("search-results");
        resultsEl.innerHTML = `<div class="muted-state">Searching...</div>`;
        const params = new URLSearchParams({ q, page: String(page), limit: "20" });
        if (scopeConversationId) params.set("conversation_id", scopeConversationId);
        if (senderId) params.set("sender_id", senderId);
        try {
          const data = await ns.api.get(`/api/messages/search?${params.toString()}`);
          if (data.items.length === 0) {
            resultsEl.innerHTML = `<div class="muted-state">No matching messages found.</div>`;
            return;
          }
          resultsEl.innerHTML = `<div style="font-size:0.8rem;color:var(--text-muted);">${data.total} result(s)</div>`;
          data.items.forEach((m) => {
            const card = document.createElement("button");
            card.type = "button";
            card.className = "list-row";
            card.style.flexDirection = "column";
            card.style.alignItems = "flex-start";
            card.innerHTML = `
              <div style="font-size:0.8rem;font-weight:700;color:var(--accent);">${ns.api.escapeHtml(m.sender_name)} · ${ns.api.escapeHtml(ns.api.formatDateTime(m.created_at))}</div>
              <div style="font-size:0.88rem;text-align:left;">${ns.api.escapeHtml(m.content)}</div>
            `;
            card.addEventListener("click", async () => {
              await selectConversation(m.conversation_id);
              scrollToMessage(m.id);
            });
            resultsEl.appendChild(card);
          });
        } catch (err) {
          resultsEl.innerHTML = `<div class="error-banner">${ns.api.escapeHtml(err.message)}</div>`;
        }
      }

      document.getElementById("search-form").addEventListener("submit", (e) => {
        e.preventDefault();
        runSearch(1);
      });
    });
  }

  async function openPinnedPanel() {
    if (!activeConversationId) return;
    openConversationInfoPanel("pinned");
  }

  async function openStarredPanel() {
    openSidePanel("Starred Messages", async (body) => {
      body.innerHTML = `<div class="muted-state">Loading starred messages...</div>`;
      try {
        const items = await ns.api.get("/api/messages/starred");
        if (items.length === 0) {
          body.innerHTML = `<div class="muted-state">No starred messages yet.</div>`;
          return;
        }
        body.innerHTML = "";
        items.forEach((m) => {
          const row = document.createElement("div");
          row.className = "list-row";
          row.style.flexDirection = "column";
          row.style.alignItems = "stretch";
          row.innerHTML = `
            <div style="font-size:0.8rem;font-weight:700;color:var(--accent);">${ns.api.escapeHtml(m.sender_name)} · ${ns.api.escapeHtml(ns.api.formatDateTime(m.created_at))}</div>
            <div style="font-size:0.88rem;margin:4px 0;">${ns.api.escapeHtml(m.content || `[${m.message_type}]`)}</div>
            <div style="display:flex;gap:8px;justify-content:flex-end;">
              <button type="button" class="btn btn-secondary jump-btn" style="min-height:30px;padding:4px 10px;">Open</button>
              <button type="button" class="btn btn-secondary unstar-btn" style="min-height:30px;padding:4px 10px;">Unstar</button>
            </div>
          `;
          row.querySelector(".jump-btn").addEventListener("click", async () => {
            await selectConversation(m.conversation_id);
            scrollToMessage(m.id);
          });
          row.querySelector(".unstar-btn").addEventListener("click", async () => {
            await ns.api.post(`/api/messages/${m.id}/star`, { starred: false });
            updateLocalStar(m.id, false);
            openStarredPanel();
          });
          body.appendChild(row);
        });
      } catch (err) {
        body.innerHTML = `<div class="error-banner">${ns.api.escapeHtml(err.message)}</div>`;
      }
    });
  }

  function openConversationInfoPanel(initialTab = "members") {
    const conv = getActiveConversation();
    if (!conv) return;
    const meMember = conv.members.find((m) => m.user.id === currentUser.id);
    const isAdmin = Boolean(meMember && meMember.is_admin);
    const canEditSettings = conv.type === "private" || isAdmin;
    const canPin = conv.type === "private" || isAdmin;
    let activeTab = ["members", "pinned", "labs", "media"].includes(initialTab) ? initialTab : "members";

    openSidePanel("Conversation Info", (body) => {
      const title = getConversationTitle(conv);
      body.innerHTML = `
        <div class="info-drawer-head">
          <div style="font-weight:700;font-size:1.05rem;">${ns.api.escapeHtml(title)}</div>
          <div style="font-size:0.82rem;color:var(--text-muted);">${conv.type === "group" ? "Group Care Room" : "Direct Message"}</div>
        </div>

        <div class="info-drawer-tabs" id="info-drawer-tabs" role="tablist">
          <button type="button" class="info-tab-btn${activeTab === "members" ? " active" : ""}" data-tab="members" role="tab">Members</button>
          <button type="button" class="info-tab-btn${activeTab === "pinned" ? " active" : ""}" data-tab="pinned" role="tab">Pinned</button>
          <button type="button" class="info-tab-btn${activeTab === "labs" ? " active" : ""}" data-tab="labs" role="tab">Shared Labs</button>
          <button type="button" class="info-tab-btn${activeTab === "media" ? " active" : ""}" data-tab="media" role="tab">Voice &amp; Media</button>
        </div>

        <div id="info-pane-members" class="info-tab-pane${activeTab === "members" ? "" : " hidden"}">
          ${
            conv.type === "group" && isAdmin
              ? `<form id="rename-group-form" class="form-group">
                  <label for="group-name-input">Group Name</label>
                  <div style="display:flex;gap:6px;">
                    <input id="group-name-input" class="input" value="${ns.api.escapeHtml(conv.name || "")}" required maxlength="100" />
                    <button type="submit" class="btn btn-primary">Save Name</button>
                  </div>
                </form>`
              : ""
          }

          <div class="form-group">
            <label for="disappearing-select">Disappearing Messages</label>
            <select id="disappearing-select" class="input" ${canEditSettings ? "" : "disabled"}>
              <option value="0">Off</option>
              <option value="30">30 seconds</option>
              <option value="300">5 minutes</option>
              <option value="3600">1 hour</option>
              <option value="86400">24 hours</option>
              <option value="604800">7 days</option>
            </select>
            <small style="color:var(--text-muted);font-size:0.78rem;">Applies to newly sent messages. Expired messages are purged automatically.</small>
          </div>

          <div class="info-section-block">
            <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:8px;">
              <h4 style="margin:0;font-size:0.9rem;">Scheduled Messages</h4>
              <span id="info-scheduled-badge" class="badge-pill">0</span>
            </div>
            <div id="info-scheduled-list" class="list-scroll" style="max-height:150px;"><div class="muted-state" style="padding:8px;">Loading...</div></div>
          </div>

          <div class="info-section-block">
            <h4 style="margin:0 0 8px;font-size:0.9rem;">Members (${conv.members.length})</h4>
            <div id="info-members-list" class="list-scroll"></div>
          </div>

          ${
            conv.type === "group" && isAdmin
              ? `<form id="add-member-form" style="display:flex;gap:6px;margin-top:8px;">
                  <select id="add-member-select" class="input"></select>
                  <button type="submit" class="btn btn-primary">Add Member</button>
                </form>`
              : ""
          }
        </div>

        <div id="info-pane-pinned" class="info-tab-pane${activeTab === "pinned" ? "" : " hidden"}">
          <div id="info-pinned-list" class="list-scroll"><div class="muted-state" style="padding:10px;">Loading pinned messages...</div></div>
        </div>

        <div id="info-pane-labs" class="info-tab-pane${activeTab === "labs" ? "" : " hidden"}">
          <div id="info-labs-list" class="list-scroll"><div class="muted-state" style="padding:10px;">Loading shared labs &amp; documents...</div></div>
        </div>

        <div id="info-pane-media" class="info-tab-pane${activeTab === "media" ? "" : " hidden"}">
          <div id="info-media-list" class="list-scroll"><div class="muted-state" style="padding:10px;">Loading voice notes &amp; media...</div></div>
        </div>
      `;

      const tabsEl = document.getElementById("info-drawer-tabs");
      let pinnedLoaded = false;
      let archivePromise = null;

      function loadArchiveOnce() {
        if (!archivePromise) {
          archivePromise = ns.api.get(`/api/conversations/${conv.id}/messages?limit=100`).catch(() => ({ items: [] }));
        }
        return archivePromise;
      }

      async function loadPinnedTab() {
        const box = document.getElementById("info-pinned-list");
        if (!box) return;
        try {
          const items = await ns.api.get(`/api/conversations/${conv.id}/pinned`);
          if (!items || items.length === 0) {
            box.innerHTML = `<div class="muted-state">No pinned messages in this conversation.</div>`;
            return;
          }
          box.innerHTML = "";
          items.forEach((m) => {
            const row = document.createElement("div");
            row.className = "list-row";
            row.style.flexDirection = "column";
            row.style.alignItems = "stretch";
            row.innerHTML = `
              <div style="font-size:0.82rem;font-weight:700;color:var(--accent);">${ns.api.escapeHtml(m.sender_name)}</div>
              <div style="font-size:0.88rem;margin:4px 0;">${ns.api.escapeHtml(m.content || `[${m.message_type}]`)}</div>
              <div style="display:flex;gap:8px;justify-content:flex-end;">
                <button type="button" class="btn btn-secondary jump-btn" style="min-height:36px;padding:4px 12px;">Jump</button>
                ${canPin ? `<button type="button" class="btn btn-secondary unpin-btn" style="min-height:36px;padding:4px 12px;">Unpin</button>` : ""}
              </div>
            `;
            row.querySelector(".jump-btn").addEventListener("click", () => scrollToMessage(m.id));
            const unpin = row.querySelector(".unpin-btn");
            if (unpin) {
              unpin.addEventListener("click", async () => {
                await ns.api.post(`/api/messages/${m.id}/pin`, { pinned: false });
                pinnedLoaded = false;
                loadPinnedTab();
                refreshPinnedBar(conv.id);
              });
            }
            box.appendChild(row);
          });
        } catch (err) {
          box.innerHTML = `<div class="error-banner">${ns.api.escapeHtml(err.message)}</div>`;
        }
      }

      async function loadLabsAndMediaTabs() {
        const labsBox = document.getElementById("info-labs-list");
        const mediaBox = document.getElementById("info-media-list");
        if (!labsBox || !mediaBox) return;
        const page = await loadArchiveOnce();
        const items = page?.items || [];
        const docAtts = [];
        const mediaAtts = [];
        const voiceAtts = [];

        items.forEach((m) => {
          (m.attachments || []).forEach((att) => {
            const ct = String(att.mime_type || att.content_type || "").toLowerCase();
            if (ct.startsWith("audio/")) {
              voiceAtts.push({ att, msg: m });
            } else if (ct.startsWith("image/") || ct.startsWith("video/")) {
              mediaAtts.push({ att, msg: m });
            } else {
              docAtts.push({ att, msg: m });
            }
          });
        });

        if (docAtts.length === 0) {
          labsBox.innerHTML = `<div class="muted-state">No shared lab PDFs or clinical documents yet.</div>`;
        } else {
          labsBox.innerHTML = "";
          docAtts.forEach(({ att, msg }) => {
            const row = document.createElement("div");
            row.className = "list-row";
            const fname = att.original_filename || att.filename || "Clinical Document";
            row.innerHTML = `
              <div style="min-width:0;flex:1;">
                <div style="font-size:0.86rem;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">📄 ${ns.api.escapeHtml(fname)}</div>
                <div style="font-size:0.76rem;color:var(--text-muted);">${ns.api.escapeHtml(msg.sender_name)} · ${ns.api.escapeHtml(ns.api.formatDateTime(msg.created_at))}</div>
              </div>
              <button type="button" class="btn btn-secondary dl-lab-btn" style="min-height:36px;padding:4px 10px;">Download</button>
            `;
            row.querySelector(".dl-lab-btn").addEventListener("click", () => ns.attachments.downloadAttachment(att));
            labsBox.appendChild(row);
          });
        }

        if (voiceAtts.length === 0 && mediaAtts.length === 0) {
          mediaBox.innerHTML = `<div class="muted-state">No voice notes or images shared yet.</div>`;
        } else {
          mediaBox.innerHTML = "";
          if (mediaAtts.length > 0) {
            const h = document.createElement("h4");
            h.style.cssText = "margin:0 0 8px;font-size:0.86rem;";
            h.textContent = `Images & Scans (${mediaAtts.length})`;
            mediaBox.appendChild(h);
            const grid = document.createElement("div");
            grid.className = "info-media-grid";
            mediaAtts.forEach(({ att }) => {
              const card = document.createElement("button");
              card.type = "button";
              card.className = "info-media-thumb";
              card.title = att.original_filename || "Image";
              const img = document.createElement("img");
              img.alt = att.original_filename || "Shared image";
              img.loading = "lazy";
              ns.attachments.fetchAuthorizedBlobUrl(att.download_url).then((u) => {
                img.src = u;
              }).catch(() => {});
              card.appendChild(img);
              card.addEventListener("click", () => ns.attachments.openImagePreview(att));
              grid.appendChild(card);
            });
            mediaBox.appendChild(grid);
          }
          if (voiceAtts.length > 0) {
            const h = document.createElement("h4");
            h.style.cssText = "margin:12px 0 8px;font-size:0.86rem;";
            h.textContent = `Voice Notes (${voiceAtts.length})`;
            mediaBox.appendChild(h);
            voiceAtts.forEach(({ att, msg }) => {
              const wrap = document.createElement("div");
              wrap.className = "list-row";
              wrap.style.flexDirection = "column";
              wrap.style.alignItems = "stretch";
              const meta = document.createElement("div");
              meta.style.cssText = "font-size:0.78rem;color:var(--text-muted);margin-bottom:4px;";
              meta.textContent = `${msg.sender_name} · ${ns.api.formatDateTime(msg.created_at)}`;
              wrap.appendChild(meta);
              wrap.appendChild(ns.attachments.renderAttachmentElement(att));
              mediaBox.appendChild(wrap);
            });
          }
        }
      }

      function switchTab(tabKey) {
        activeTab = tabKey;
        tabsEl.querySelectorAll(".info-tab-btn").forEach((b) => {
          b.classList.toggle("active", b.dataset.tab === tabKey);
        });
        ["members", "pinned", "labs", "media"].forEach((k) => {
          document.getElementById(`info-pane-${k}`)?.classList.toggle("hidden", k !== tabKey);
        });
        const btn = tabsEl.querySelector(`.info-tab-btn[data-tab="${tabKey}"]`);
        if (btn) ns.craft?.animateSegPill?.(tabsEl, btn, "info-drawer-tabs");
        if (tabKey === "pinned" && !pinnedLoaded) {
          pinnedLoaded = true;
          loadPinnedTab();
        } else if (tabKey === "labs" || tabKey === "media") {
          loadLabsAndMediaTabs();
        }
      }

      tabsEl.querySelectorAll(".info-tab-btn").forEach((b) => {
        b.addEventListener("click", () => switchTab(b.dataset.tab));
      });
      requestAnimationFrame(() => switchTab(activeTab));

      const disSelect = document.getElementById("disappearing-select");
      disSelect.value = String(conv.disappearing_seconds || 0);
      disSelect.addEventListener("change", async () => {
        try {
          const updated = await ns.api.patch(`/api/conversations/${conv.id}/settings`, {
            disappearing_seconds: Number(disSelect.value),
          });
          upsertConversation(updated);
          ns.notify.toast("Disappearing timer updated", "success");
        } catch (err) {
          ns.notify.toast(err.message, "error");
        }
      });

      const renameForm = document.getElementById("rename-group-form");
      if (renameForm) {
        renameForm.addEventListener("submit", async (e) => {
          e.preventDefault();
          try {
            const updated = await ns.api.patch(`/api/conversations/${conv.id}/settings`, {
              name: document.getElementById("group-name-input").value,
            });
            upsertConversation(updated);
            ns.notify.toast("Group renamed", "success");
          } catch (err) {
            ns.notify.toast(err.message, "error");
          }
        });
      }

      const membersList = document.getElementById("info-members-list");
      ns.api
        .get(`/api/conversations/${conv.id}/scheduled`)
        .then((schedItems) => {
          const badge = document.getElementById("info-scheduled-badge");
          if (badge) badge.textContent = String((schedItems || []).length);
          const sBox = document.getElementById("info-scheduled-list");
          if (!sBox) return;
          if (!schedItems || schedItems.length === 0) {
            sBox.innerHTML = `<div class="muted-state" style="padding:8px;">No scheduled messages pending.</div>`;
            return;
          }
          sBox.innerHTML = "";
          schedItems.forEach((item) => {
            const row = document.createElement("div");
            row.className = "list-row";
            row.innerHTML = `
              <div style="min-width:0;">
                <div style="font-size:0.84rem;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${ns.api.escapeHtml(item.content)}</div>
                <div style="font-size:0.74rem;color:var(--text-muted);">⏰ ${ns.api.escapeHtml(ns.api.formatDateTime(item.scheduled_for))}</div>
              </div>
              <button type="button" class="btn btn-secondary cancel-sched-btn" style="min-height:28px;padding:3px 8px;">Cancel</button>
            `;
            row.querySelector(".cancel-sched-btn").addEventListener("click", async () => {
              await ns.api.del(`/api/scheduled-messages/${item.id}`);
              openConversationInfoPanel("members");
            });
            sBox.appendChild(row);
          });
        })
        .catch(() => {});
      conv.members.forEach((m) => {
        const row = document.createElement("div");
        row.className = "list-row";
        row.dataset.memberId = m.user.id;
        row.innerHTML = `
          <div>
            <div style="font-weight:600;">${ns.api.escapeHtml(m.user.display_name)} ${m.is_admin && conv.type === "group" ? '<span class="badge-pill">Admin</span>' : ""}</div>
            <div class="member-presence-line" style="font-size:0.78rem;color:var(--text-muted);">@${ns.api.escapeHtml(m.user.username)} · ${m.user.is_online ? "Online" : "Offline"}</div>
          </div>
        `;
        if (conv.type === "group" && (isAdmin || m.user.id === currentUser.id)) {
          const rm = document.createElement("button");
          rm.type = "button";
          rm.className = "btn btn-secondary";
          rm.style.minHeight = "30px";
          rm.style.padding = "4px 8px";
          rm.textContent = m.user.id === currentUser.id ? "Leave" : "Remove";
          rm.addEventListener("click", async () => {
            try {
              await ns.api.del(`/api/conversations/${conv.id}/members/${m.user.id}`);
              if (m.user.id === currentUser.id) {
                conversations = conversations.filter((c) => c.id !== conv.id);
                closeSidePanel();
                closeMobileChat();
                document.getElementById("chat-active").classList.add("hidden");
                document.getElementById("empty-chat").classList.remove("hidden");
                renderConversationList();
              } else {
                const refreshed = await ns.api.get(`/api/conversations/${conv.id}`);
                upsertConversation(refreshed);
                openConversationInfoPanel();
              }
            } catch (err) {
              ns.notify.toast(err.message, "error");
            }
          });
          row.appendChild(rm);
        }
        membersList.appendChild(row);
      });

      const addForm = document.getElementById("add-member-form");
      if (addForm) {
        const memberIds = new Set(conv.members.map((m) => m.user.id));
        const available = allUsers.filter((u) => !memberIds.has(u.id));
        const select = document.getElementById("add-member-select");
        if (available.length === 0) {
          addForm.innerHTML = `<div class="muted-state" style="padding:6px;">All registered users are already in this group.</div>`;
        } else {
          available.forEach((u) => {
            const opt = document.createElement("option");
            opt.value = u.id;
            opt.textContent = `${u.display_name} (@${u.username})`;
            select.appendChild(opt);
          });
          addForm.addEventListener("submit", async (e) => {
            e.preventDefault();
            try {
              const updated = await ns.api.post(`/api/conversations/${conv.id}/members`, { user_id: select.value });
              upsertConversation(updated);
              openConversationInfoPanel();
              ns.notify.toast("Member added", "success");
            } catch (err) {
              ns.notify.toast(err.message, "error");
            }
          });
        }
      }
    });
  }

  function bindWebSocketEvents() {
    bindScrollAndJumpControl();
    ns.ws.on("ws.open", async () => {
      try {
        const [convs, freshUsers] = await Promise.all([
          ns.api.get("/api/conversations"),
          ns.api.get("/api/users").catch(() => null),
        ]);
        if (Array.isArray(freshUsers)) setUsers(freshUsers);
        setConversations(convs);
        if (activeConversationId) {
          ns.ws.send("conversation.active", { conversation_id: activeConversationId });
          await loadInitialMessages(activeConversationId);
        }
      } catch (_) {}
    });

    ns.ws.on("message.created", async (msg) => {
      upsertMessageLocally(msg);
      if (msg.sender_id !== currentUser.id) {
        ns.ws.send("message.delivered", { message_id: msg.id });
        if (msg.conversation_id === activeConversationId) {
          await acknowledgeVisibleRead(msg.conversation_id);
        }
        if (document.hidden || msg.conversation_id !== activeConversationId) {
          ns.notify.notifyIncomingMessage(
            msg.sender_name,
            msg.content || `[${msg.message_type}]`,
            () => selectConversation(msg.conversation_id)
          );
        }
      }
      const convs = await ns.api.get("/api/conversations");
      setConversations(convs);
    });

    ns.ws.on("message.updated", (msg) => {
      upsertMessageLocally(msg);
      const conv = conversations.find((c) => c.id === msg.conversation_id);
      if (conv && conv.last_message_id === msg.id) {
        conv.last_message_preview = msg.content;
        renderConversationList();
      }
    });

    ns.ws.on("message.deleted", (msg) => {
      upsertMessageLocally(msg);
      const conv = conversations.find((c) => c.id === msg.conversation_id);
      if (conv && conv.last_message_id === msg.id) {
        conv.last_message_preview = msg.content;
        renderConversationList();
      }
      if (msg.conversation_id === activeConversationId) refreshPinnedBar(msg.conversation_id);
    });

    ns.ws.on("message.hidden", (data) => {
      removeMessageLocally(data.conversation_id, data.message_id);
    });

    ns.ws.on("message.expired", (data) => {
      removeMessageLocally(data.conversation_id, data.message_id);
      if (data.conversation_id === activeConversationId) refreshPinnedBar(data.conversation_id);
    });

    ns.ws.on("message.reaction_added", (data) => {
      const list = messagesByConv.get(data.conversation_id) || [];
      const target = list.find((m) => m.id === data.message_id);
      if (target) {
        target.reactions = data.reactions.map((r) =>
          Object.assign({}, r, { reacted_by_me: r.user_ids.includes(currentUser.id) })
        );
        pendingReactionBurst = { messageId: data.message_id, emoji: data.emoji };
        if (data.conversation_id === activeConversationId) renderMessages(data.conversation_id, false);
      }
    });

    ns.ws.on("message.reaction_removed", (data) => {
      const list = messagesByConv.get(data.conversation_id) || [];
      const target = list.find((m) => m.id === data.message_id);
      if (target) {
        target.reactions = data.reactions.map((r) =>
          Object.assign({}, r, { reacted_by_me: r.user_ids.includes(currentUser.id) })
        );
        if (data.conversation_id === activeConversationId) renderMessages(data.conversation_id, false);
      }
    });

    ns.ws.on("message.pinned", (msg) => {
      upsertMessageLocally(msg);
      if (msg.conversation_id === activeConversationId) refreshPinnedBar(msg.conversation_id);
    });

    ns.ws.on("message.unpinned", (msg) => {
      upsertMessageLocally(msg);
      if (msg.conversation_id === activeConversationId) refreshPinnedBar(msg.conversation_id);
    });

    ns.ws.on("message.delivered", (data) => {
      const list = messagesByConv.get(data.conversation_id) || [];
      const target = list.find((m) => m.id === data.message_id);
      if (target && data.status) {
        target.status = data.status;
        if (data.conversation_id === activeConversationId) renderMessages(data.conversation_id, false);
      }
    });

    ns.ws.on("message.read", (data) => {
      const list = messagesByConv.get(data.conversation_id) || [];
      let changed = false;
      (data.message_ids || []).forEach((mid) => {
        const target = list.find((m) => m.id === mid);
        if (target && data.statuses && data.statuses[mid]) {
          target.status = data.statuses[mid];
          changed = true;
        }
      });
      if (changed && data.conversation_id === activeConversationId) {
        renderMessages(data.conversation_id, false);
      }
    });

    ns.ws.on("conversation.updated", (conv) => {
      if (currentUser && Array.isArray(conv.members) && !conv.members.some((m) => m.user.id === currentUser.id)) {
        removeConversation(conv.id);
        return;
      }
      upsertConversation(conv);
    });

    ns.ws.on("conversation.removed", (data) => {
      if (data?.conversation_id) removeConversation(data.conversation_id);
    });

    ns.ws.on("user.online", (data) => updatePresence(data.user_id, true, data.last_seen));
    ns.ws.on("user.offline", (data) => updatePresence(data.user_id, false, data.last_seen));

    ns.ws.on("typing.started", (data) => {
      let set = typingByConv.get(data.conversation_id);
      if (!set) {
        set = new Set();
        typingByConv.set(data.conversation_id, set);
      }
      set.add(data.user_id);
      if (data.conversation_id === activeConversationId) renderChatHeader();
    });

    ns.ws.on("typing.stopped", (data) => {
      const set = typingByConv.get(data.conversation_id);
      if (set) set.delete(data.user_id);
      if (data.conversation_id === activeConversationId) renderChatHeader();
    });
  }

  function updatePresence(userId, isOnline, lastSeen) {
    let usernameForUi = "";
    allUsers.forEach((u) => {
      if (u.id === userId) {
        u.is_online = isOnline;
        if (lastSeen) u.last_seen = lastSeen;
        usernameForUi = u.username || usernameForUi;
      }
    });
    conversations.forEach((c) => {
      c.members.forEach((m) => {
        if (m.user.id === userId) {
          m.user.is_online = isOnline;
          if (lastSeen) m.user.last_seen = lastSeen;
          usernameForUi = m.user.username || usernameForUi;
        }
      });
    });
    renderConversationList();
    if (activeConversationId) renderChatHeader();
    const openRow = document.querySelector(`#info-members-list .list-row[data-member-id="${CSS.escape(String(userId))}"] .member-presence-line`);
    if (openRow && usernameForUi) {
      openRow.textContent = `@${usernameForUi} · ${isOnline ? "Online" : "Offline"}`;
    }
  }

  ns.chat = {
    setCurrentUser,
    getCurrentUser,
    setUsers,
    getUsers,
    setConversations,
    getConversations,
    upsertConversation,
    getActiveConversation,
    getConversationTitle,
    selectConversation,
    closeMobileChat,
    loadOlderMessages,
    sendCurrentMessage,
    handleTypingInput,
    setReplyTarget,
    setEditTarget,
    updateLocalStar,
    toggleReactionOptimistic,
    upsertMessageLocally,
    removeMessageLocally,
    openSidePanel,
    openSearchPanel,
    openPinnedPanel,
    openStarredPanel,
    openConversationInfoPanel,
    closeSidePanel,
    bindWebSocketEvents,
  };
})(window.LanApp);
