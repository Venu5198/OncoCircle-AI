/* Personal AI Assistant panel: chat, memories, tasks/reminders, approvals, and permissions */
window.LanApp = window.LanApp || {};

(function (ns) {
  let activeTab = "chat";
  let activeSessionId = null;
  let contextConvId = null;
  let currentTurns = [];
  let pendingApprovals = [];
  let latestDraft = null;

  function formatInlineMarkdown(escapedLine) {
    return escapedLine
      .replace(/&lt;br\s*\/?&gt;/gi, "<br>")
      .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
      .replace(/(^|[^a-zA-Z0-9])_([^_]+?)_([^a-zA-Z0-9]|$)/g, "$1<em>$2</em>$3")
      .replace(/`([^`]+?)`/g, '<code style="background:var(--bg-quote);padding:1px 4px;border-radius:4px;">$1</code>');
  }

  function formatAgentText(rawText) {
    const escaped = ns.api.escapeHtml(rawText || "");
    const lines = escaped.split(/\r?\n/);
    const out = [];
    let i = 0;

    while (i < lines.length) {
      const line = lines[i];
      if (
        line.trim().startsWith("|") &&
        i + 1 < lines.length &&
        /^\s*\|[\s:\-\|]+\|\s*$/.test(lines[i + 1])
      ) {
        const parseCells = (row) =>
          row
            .trim()
            .replace(/^\|/, "")
            .replace(/\|$/, "")
            .split("|")
            .map((c) => formatInlineMarkdown(c.trim()));
        const headers = parseCells(line);
        i += 2;
        const bodyRows = [];
        while (i < lines.length && lines[i].trim().startsWith("|")) {
          bodyRows.push(parseCells(lines[i]));
          i += 1;
        }
        const thead = `<thead><tr>${headers.map((h) => `<th>${h}</th>`).join("")}</tr></thead>`;
        const tbody = `<tbody>${bodyRows.map((r) => `<tr>${r.map((c) => `<td>${c}</td>`).join("")}</tr>`).join("")}</tbody>`;
        out.push(`<table class="agent-table">${thead}${tbody}</table>`);
        continue;
      }

      if (/^#{1,3}\s+/.test(line)) {
        const text = formatInlineMarkdown(line.replace(/^#{1,3}\s+/, ""));
        out.push(`<div style="font-weight:700;margin:6px 0 2px;">${text}</div>`);
      } else if (/^&gt;\s?/.test(line)) {
        const text = formatInlineMarkdown(line.replace(/^&gt;\s?/, ""));
        out.push(`<span style="display:block;border-left:3px solid var(--accent);padding-left:8px;color:var(--text-secondary);">${text}</span>`);
      } else {
        out.push(formatInlineMarkdown(line));
      }
      i += 1;
    }

    return out.join("\n").replace(/(<\/table>)\n/g, "$1").replace(/(<\/div>)\n/g, "$1");
  }

  function openPanel(convId = null, initialPrompt = null, autoSend = false) {
    const activeConv = ns.chat.getActiveConversation();
    contextConvId = convId || (activeConv ? activeConv.id : null);

    const panel = document.getElementById("side-panel");
    document.getElementById("side-panel-title").textContent = "OncoGuide AI Assistant";
    const expandBtn = document.getElementById("side-panel-expand");
    if (expandBtn) {
      expandBtn.classList.remove("hidden");
      if (!expandBtn.dataset.bound) {
        expandBtn.dataset.bound = "1";
        expandBtn.addEventListener("click", () => {
          const wide = panel.classList.toggle("expanded");
          expandBtn.textContent = wide ? "⤡" : "⤢";
        });
      }
    }
    panel.classList.remove("hidden");
    document.getElementById("agent-btn")?.classList.add("ai-open");
    renderPanel(initialPrompt, autoSend);
  }

  function openWithPrompt(promptText, convId = null, autoSend = true) {
    activeTab = "chat";
    openPanel(convId, promptText, autoSend);
  }

  async function renderPanel(initialPrompt = null, autoSend = false) {
    const body = document.getElementById("side-panel-body");
    body.classList.toggle("agent-chat-active", activeTab === "chat");
    body.innerHTML = `
      <div class="agent-tabs" role="tablist">
        <button type="button" class="agent-tab ${activeTab === "chat" ? "active" : ""}" data-atab="chat">Chat</button>
        <button type="button" class="agent-tab ${activeTab === "memories" ? "active" : ""}" data-atab="memories">Memory</button>
        <button type="button" class="agent-tab ${activeTab === "tasks" ? "active" : ""}" data-atab="tasks">Tasks</button>
        <button type="button" class="agent-tab ${activeTab === "settings" ? "active" : ""}" data-atab="settings">Settings</button>
      </div>
      <div id="agent-tab-body" style="display:flex;flex-direction:column;gap:8px;flex:1;min-height:0;"></div>
    `;

    body.querySelectorAll(".agent-tab").forEach((btn) => {
      btn.addEventListener("click", () => {
        activeTab = btn.dataset.atab;
        renderPanel();
      });
    });

    const tabBody = document.getElementById("agent-tab-body");
    if (activeTab === "chat") await renderChatTab(tabBody, initialPrompt, autoSend);
    else if (activeTab === "memories") await renderMemoriesTab(tabBody);
    else if (activeTab === "tasks") await renderTasksTab(tabBody);
    else if (activeTab === "settings") await renderSettingsTab(tabBody);
  }

  async function renderChatTab(container, initialPrompt, autoSend = false) {
    let sessions = [];
    let profile = null;
    let execs = [];
    try {
      [profile, sessions, execs] = await Promise.all([
        ns.api.get("/api/agent/profile"),
        ns.api.get("/api/agent/sessions"),
        ns.api.get("/api/agent/executions"),
      ]);
    } catch (err) {
      container.innerHTML = `<div class="error-banner">${ns.api.escapeHtml(err.message)}</div>`;
      return;
    }

    pendingApprovals = (execs || []).filter((ex) => ex.status === "pending_approval");
    if (activeSessionId) {
      const match = sessions.find((s) => s.id === activeSessionId);
      if (match) currentTurns = match.turns || [];
    }

    const meRole = ns.chat?.getCurrentUser?.()?.role || "patient";
    const isClinician = meRole === "clinician";
    const chipHtml = isClinician
      ? `
        <button type="button" class="agent-chip" data-prompt="Summarize my assigned patient's active triage alerts, CTCAE toxicity grades, and 3D pain pins">Triage &amp; 3D Pins</button>
        <button type="button" class="agent-chip" data-prompt="Review lab biomarker trends and recent imaging report findings for this patient">Labs &amp; Imaging</button>
        <button type="button" class="agent-chip" data-prompt="Summarize unread updates in Clinical Room and suggest next clinical action">Clinical Unread</button>
        ${contextConvId ? `<button type="button" class="agent-chip" data-prompt="Summarize this clinical room conversation concisely">Summarize Room</button>` : ""}
      `
      : `
        <button type="button" class="agent-chip" data-prompt="I missed taking my medicine dose — what should I watch out for?">Missed Med?</button>
        <button type="button" class="agent-chip" data-prompt="Check my recent symptoms and care progress today like a doctor">Health Check</button>
        <button type="button" class="agent-chip" data-prompt="Review my medications, active chemo cycle, and hydration today">Meds &amp; Cycle</button>
        <button type="button" class="agent-chip" data-prompt="Prepare my oncology doctor visit brief">Visit Brief</button>
        <button type="button" class="agent-chip" data-prompt="Remind me daily at 8 PM to log my evening medications">Set Reminder</button>
        ${contextConvId ? `<button type="button" class="agent-chip" data-prompt="Summarize this conversation">Summarize chat</button>` : ""}
      `;

    container.innerHTML = `
      <div class="editorial-portal-banner editorial-portal-banner-ai">
        <img src="/static/images/ui/oncoguide_ai_header.webp" alt="OncoGuide AI calm clinical intelligence motif" width="640" height="320" loading="lazy" decoding="async" onerror="this.parentElement.style.display='none'" />
      </div>
      <div style="display:flex;gap:6px;align-items:center;flex-shrink:0;">
        <select id="agent-session-select" class="input" style="padding:6px 8px;font-size:0.8rem;">
          <option value="">+ New Care Conversation</option>
        </select>
        <span class="badge-pill" style="white-space:nowrap;">${isClinician ? "Clinical AI" : "OncoGuide"}</span>
      </div>
      <div class="agent-chips">
        ${chipHtml}
      </div>
      <div id="agent-turns" style="flex:1 1 auto;overflow-y:auto;display:flex;flex-direction:column;gap:10px;min-height:220px;padding:4px 2px;"></div>
      <div id="agent-extra" style="flex-shrink:0;"></div>
      <div id="agent-ghost-bar" class="ghost-hint-bar" style="padding:4px 0;border-top:none;background:transparent;flex-shrink:0;">
        <span class="ghost-hint-kicker">Quick ask:</span>
        <button type="button" id="agent-ghost-fill" class="ghost-hint-pill">
          <span id="agent-ghost-text">I missed taking my morning medicine — what should I do?</span>
          <span class="ghost-tab-tag">Tap to fill</span>
        </button>
      </div>
      <form id="agent-chat-form" style="display:flex;gap:6px;flex-shrink:0;">
        <input id="agent-input" class="input" placeholder="Ask OncoGuide AI..." required />
        <button type="submit" id="agent-send-btn" class="btn btn-primary">Ask</button>
      </form>
    `;

    const turnsBindEl = document.getElementById("agent-turns");
    if (turnsBindEl) ns.craft?.bindElasticScroll?.(turnsBindEl);
    const sel = document.getElementById("agent-session-select");
    sessions.forEach((s) => {
      const opt = document.createElement("option");
      opt.value = s.id;
      opt.textContent = s.title;
      if (s.id === activeSessionId) opt.selected = true;
      sel.appendChild(opt);
    });
    sel.addEventListener("change", async () => {
      activeSessionId = sel.value || null;
      pendingApprovals = [];
      latestDraft = null;
      if (activeSessionId) {
        const s = await ns.api.get(`/api/agent/sessions/${activeSessionId}`);
        currentTurns = s.turns || [];
      } else {
        currentTurns = [];
      }
      renderTurns();
    });

    function renderTurns() {
      const turnsEl = document.getElementById("agent-turns");
      const extraEl = document.getElementById("agent-extra");
      const ghostBar = document.getElementById("agent-ghost-bar");
      if (!turnsEl) return;
      if (ghostBar) ghostBar.classList.toggle("hidden", currentTurns.length > 0);

      if (currentTurns.length === 0) {
        turnsEl.innerHTML = `
          <div class="ux-empty-teach" style="margin:auto 0;">
            <strong>${isClinician ? "Clinical AI Ready" : "OncoGuide AI Ready"}</strong>
            <span>${
              isClinician
                ? "Summarize patient triage alerts, CTCAE toxicity grades, 3D pins, or recent imaging findings with one tap above."
                : "Ask anything about your medicines, side effects, lab numbers, or daily care — or tap a quick topic above."
            }</span>
          </div>`;
      } else {
        turnsEl.innerHTML = "";
        let lastAssistantEl = null;
        currentTurns.forEach((t, idx) => {
          const div = document.createElement("div");
          div.className = `agent-turn ${t.role}`;
          if (t.role === "assistant") {
            const contentDiv = document.createElement("div");
            contentDiv.innerHTML = formatAgentText(t.content);
            const actionsRow = document.createElement("div");
            actionsRow.style.cssText = "display:flex;gap:6px;margin-top:10px;flex-wrap:wrap;";
            const listenBtn = document.createElement("button");
            listenBtn.type = "button";
            listenBtn.className = "listen-btn";
            listenBtn.textContent = "🔊 Listen";
            listenBtn.addEventListener("click", () => ns.notify.speakText(t.content, listenBtn));

            const copyAiBtn = document.createElement("button");
            copyAiBtn.type = "button";
            copyAiBtn.id = `agent-copy-ai-${idx}`;
            copyAiBtn.className = "copy-ai-btn";
            copyAiBtn.textContent = "✨ Ask AI ▾";
            copyAiBtn.addEventListener("click", () =>
              ns.notify.openCopyForAiMenu(copyAiBtn, {
                markdown: t.content,
                prompt: `Explain this guidance even more simply and give me calm step-by-step actions I can take today:\n\n${t.content}`,
                convId: contextConvId,
              })
            );
            actionsRow.append(listenBtn, copyAiBtn);
            div.append(contentDiv, actionsRow);
            lastAssistantEl = div;
          } else {
            div.textContent = t.content;
          }
          turnsEl.appendChild(div);
        });
        if (lastAssistantEl) {
          const needTopAlign = lastAssistantEl.offsetHeight > Math.max(120, turnsEl.clientHeight - 24);
          turnsEl.scrollTop = needTopAlign ? Math.max(0, lastAssistantEl.offsetTop - 8) : turnsEl.scrollHeight;
        } else {
          turnsEl.scrollTop = turnsEl.scrollHeight;
        }
      }

      extraEl.innerHTML = "";
      pendingApprovals.forEach((ex) => {
        const card = document.createElement("div");
        card.className = "agent-approval-card";
        const args = ex.tool_args || {};
        let previewText = "";
        let actionLabel = "Approve & Execute";
        if (ex.tool_name === "log_hydration") {
          previewText = `💧 Log +${args.water_ml || 250} ml hydration to Today & Activity`;
          actionLabel = "Approve Hydration";
        } else if (ex.tool_name === "update_status") {
          previewText = `📌 Pin Status Banner: "${args.status_broadcast || ""}"`;
          actionLabel = "Approve Status";
        } else {
          previewText = `✉️ Message: "${args.content || ""}"`;
          actionLabel = "Approve & Send";
        }
        card.innerHTML = `
          <div><strong>Approval required:</strong> ${ns.api.escapeHtml(ex.tool_name)}</div>
          <div style="margin:4px 0;color:var(--text-secondary);">${ns.api.escapeHtml(previewText)}</div>
          <div style="display:flex;gap:6px;margin-top:6px;">
            <button type="button" class="btn btn-primary approve-btn" style="min-height:30px;padding:4px 10px;">${actionLabel}</button>
            <button type="button" class="btn btn-secondary reject-btn" style="min-height:30px;padding:4px 10px;">Reject</button>
          </div>
        `;
        card.querySelector(".approve-btn").addEventListener("click", async () => {
          try {
            await ns.api.post(`/api/agent/executions/${ex.id}/approve`, {});
            pendingApprovals = pendingApprovals.filter((p) => p.id !== ex.id);
            const confirmMsg = `Approved and completed: ${previewText}`;
            if (activeSession && Array.isArray(activeSession.turns)) {
              activeSession.turns.push({ role: "assistant", content: confirmMsg });
            }
            ns.notify.toast("Action approved and executed", "success");
            if (ns.medical?.refreshHud) ns.medical.refreshHud();
            renderTurns();
          } catch (err) {
            ns.notify.toast(err.message, "error");
          }
        });
        card.querySelector(".reject-btn").addEventListener("click", async () => {
          await ns.api.post(`/api/agent/executions/${ex.id}/reject`, {});
          pendingApprovals = pendingApprovals.filter((p) => p.id !== ex.id);
          ns.notify.toast("Action rejected", "info");
          renderTurns();
        });
        extraEl.appendChild(card);
      });

      if (latestDraft) {
        const dCard = document.createElement("div");
        dCard.className = "agent-approval-card";
        dCard.style.borderColor = "var(--accent)";
        dCard.innerHTML = `
          <div><strong>Draft Ready</strong></div>
          <div style="margin:4px 0;">${ns.api.escapeHtml(latestDraft.draft_text)}</div>
          <button type="button" class="btn btn-primary insert-draft-btn" style="min-height:30px;padding:4px 10px;">Insert into Composer</button>
        `;
        dCard.querySelector(".insert-draft-btn").addEventListener("click", async () => {
          if (latestDraft.conversation_id) {
            const active = ns.chat.getActiveConversation();
            if (!active || active.id !== latestDraft.conversation_id) {
              await ns.chat.selectConversation(latestDraft.conversation_id);
            }
          }
          const msgInput = document.getElementById("message-input");
          if (msgInput) {
            msgInput.value = latestDraft.draft_text;
            msgInput.focus();
          }
          ns.notify.toast("Draft inserted into composer", "success");
        });
        extraEl.appendChild(dCard);
      }
    }

    async function streamAgentReply(text, onDelta) {
      const token = ns.api.getToken();
      const res = await fetch("/api/agent/chat/stream", {
        method: "POST",
        headers: Object.assign(
          { "Content-Type": "application/json" },
          token ? { Authorization: `Bearer ${token}` } : {}
        ),
        credentials: "same-origin",
        body: JSON.stringify({
          message: text,
          session_id: activeSessionId,
          conversation_id: contextConvId,
        }),
      });
      if (!res.ok) {
        let msg = `Request failed (${res.status})`;
        try {
          const j = await res.json();
          if (j?.detail) msg = j.detail;
        } catch (_) {}
        throw new Error(msg);
      }
      if (!res.body || typeof res.body.getReader !== "function") {
        return ns.api.post("/api/agent/chat", {
          message: text,
          session_id: activeSessionId,
          conversation_id: contextConvId,
        });
      }

      const reader = res.body.getReader();
      const decoder = new TextDecoder("utf-8");
      let buffer = "";
      let finalRes = null;
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        let sepIdx;
        while ((sepIdx = buffer.indexOf("\n\n")) !== -1) {
          const frame = buffer.slice(0, sepIdx);
          buffer = buffer.slice(sepIdx + 2);
          let evName = "message";
          let dataLine = "";
          frame.split("\n").forEach((ln) => {
            if (ln.startsWith("event:")) evName = ln.slice(6).trim();
            else if (ln.startsWith("data:")) dataLine += ln.slice(5).trim();
          });
          if (!dataLine) continue;
          try {
            const parsed = JSON.parse(dataLine);
            if (evName === "delta" && parsed.delta) {
              onDelta(parsed.delta);
            } else if (evName === "done") {
              finalRes = parsed;
            }
          } catch (_) {}
        }
      }
      if (finalRes) return finalRes;
      return ns.api.post("/api/agent/chat", {
        message: text,
        session_id: activeSessionId,
        conversation_id: contextConvId,
      });
    }

    async function sendPrompt(text) {
      const input = document.getElementById("agent-input");
      const btn = document.getElementById("agent-send-btn");
      const turnsEl = document.getElementById("agent-turns");
      let tempUserTurn = null;
      let thinkingTurn = null;
      let streamBubble = null;
      let streamedText = "";
      if (turnsEl) {
        if (turnsEl.querySelector(".muted-state")) turnsEl.innerHTML = "";
        tempUserTurn = document.createElement("div");
        tempUserTurn.className = "agent-turn user";
        tempUserTurn.textContent = text;
        thinkingTurn = document.createElement("div");
        thinkingTurn.className = "med-ai-thinking";
        thinkingTurn.setAttribute("role", "status");
        thinkingTurn.innerHTML = `<span class="med-pulse-orb" aria-hidden="true"></span><span class="med-ai-wave" aria-hidden="true"><i></i><i></i><i></i><i></i></span><span>Reviewing your care circle…</span>`;
        turnsEl.append(tempUserTurn, thinkingTurn);
        turnsEl.scrollTop = turnsEl.scrollHeight;
      }
      const execAsk = async () => {
        const res = await streamAgentReply(text, (delta) => {
          streamedText += delta;
          if (!streamBubble && turnsEl) {
            if (thinkingTurn) {
              thinkingTurn.remove();
              thinkingTurn = null;
            }
            streamBubble = document.createElement("div");
            streamBubble.className = "agent-turn assistant";
            turnsEl.appendChild(streamBubble);
          }
          if (streamBubble) {
            streamBubble.textContent = streamedText;
            turnsEl.scrollTop = turnsEl.scrollHeight;
          }
        });
        activeSessionId = res.session_id;
        currentTurns.push({ role: "user", content: text });
        currentTurns.push({ role: "assistant", content: res.reply });
        pendingApprovals = res.pending_approvals || [];
        latestDraft = res.suggested_draft || null;
        if (input) input.value = "";
        renderTurns();
      };
      try {
        if (ns.craft?.withButtonProgress && btn) {
          await ns.craft.withButtonProgress(btn, execAsk, {
            loadingLabel: "Streaming…",
            doneLabel: "Ready",
          });
        } else {
          if (btn) {
            btn.disabled = true;
            btn.textContent = "Streaming...";
          }
          await execAsk();
        }
      } catch (err) {
        if (thinkingTurn) thinkingTurn.remove();
        if (streamBubble) streamBubble.remove();
        if (tempUserTurn) tempUserTurn.remove();
        ns.notify.toast(err.message, "error");
      } finally {
        if (!ns.craft?.withButtonProgress && btn) {
          btn.disabled = false;
          btn.textContent = "Ask";
        }
      }
    }

    container.querySelectorAll(".agent-chip").forEach((chip) => {
      chip.addEventListener("click", () => sendPrompt(chip.dataset.prompt));
    });

    document.getElementById("agent-chat-form").addEventListener("submit", (e) => {
      e.preventDefault();
      const val = document.getElementById("agent-input").value.trim();
      if (val) sendPrompt(val);
    });

    const agentHints = [
      "I missed taking my morning medicine — what should I do?",
      "Check my hydration, cycle day, and recent check-ins today",
      "Set a daily reminder at 8 PM so I don't miss my pills",
      "Why is my white blood cell count important during chemo?",
    ];
    let agentHintIdx = 0;
    const ghostFillBtn = document.getElementById("agent-ghost-fill");
    const ghostTextEl = document.getElementById("agent-ghost-text");
    if (ghostFillBtn && ghostTextEl) {
      let paused = false;
      ghostFillBtn.addEventListener("mouseenter", () => (paused = true));
      ghostFillBtn.addEventListener("mouseleave", () => (paused = false));
      ghostFillBtn.addEventListener("click", () => {
        const inp = document.getElementById("agent-input");
        if (inp) {
          inp.value = ghostTextEl.textContent || "";
          inp.focus();
        }
      });
      const timer = setInterval(() => {
        if (!document.body.contains(ghostTextEl)) {
          clearInterval(timer);
          return;
        }
        if (paused || document.activeElement?.id === "agent-input") return;
        agentHintIdx = (agentHintIdx + 1) % agentHints.length;
        ghostTextEl.textContent = agentHints[agentHintIdx];
      }, 4800);
    }

    renderTurns();
    if (initialPrompt) {
      if (autoSend) {
        sendPrompt(initialPrompt);
      } else {
        document.getElementById("agent-input").value = initialPrompt;
        document.getElementById("agent-input").focus();
      }
    }
  }

  async function renderMemoriesTab(container) {
    container.innerHTML = `<div class="muted-state">Loading memories...</div>`;
    try {
      const memories = await ns.api.get("/api/agent/memories");
      container.innerHTML = `
        <form id="add-memory-form" style="display:flex;flex-direction:column;gap:6px;">
          <select id="mem-type" class="input">
            <option value="preference">Preference</option>
            <option value="fact">Personal Fact</option>
            <option value="note">Note</option>
            <option value="contact">Contact Note</option>
          </select>
          <input id="mem-content" class="input" required placeholder="e.g. I prefer concise bullet-point replies" />
          <button type="submit" class="btn btn-primary">Save Memory</button>
        </form>
        <div id="mem-list" class="list-scroll" style="max-height:none;"></div>
      `;

      const list = document.getElementById("mem-list");
      if (memories.length === 0) {
        list.innerHTML = `<div class="muted-state">No long-term memories saved yet.</div>`;
      } else {
        memories.forEach((m) => {
          const row = document.createElement("div");
          row.className = "list-row";
          row.innerHTML = `
            <div style="min-width:0;">
              <span class="badge-pill">${ns.api.escapeHtml(m.memory_type)}</span>
              <div style="font-size:0.84rem;margin-top:4px;">${ns.api.escapeHtml(m.content)}</div>
            </div>
            <button type="button" class="icon-btn del-mem" title="Delete memory">🗑</button>
          `;
          row.querySelector(".del-mem").addEventListener("click", async () => {
            try {
              await ns.api.del(`/api/agent/memories/${m.id}`);
              renderMemoriesTab(container);
            } catch (err) {
              ns.notify.toast(err.message || "Failed to delete memory", "error");
            }
          });
          list.appendChild(row);
        });
      }

      document.getElementById("add-memory-form").addEventListener("submit", async (e) => {
        e.preventDefault();
        try {
          await ns.api.post("/api/agent/memories", {
            memory_type: document.getElementById("mem-type").value,
            content: document.getElementById("mem-content").value,
          });
          renderMemoriesTab(container);
        } catch (err) {
          ns.notify.toast(err.message || "Failed to save memory", "error");
        }
      });
    } catch (err) {
      container.innerHTML = `<div class="error-banner">${ns.api.escapeHtml(err.message)}</div>`;
    }
  }

  async function renderTasksTab(container) {
    container.innerHTML = `<div class="muted-state">Loading tasks...</div>`;
    try {
      const tasks = await ns.api.get("/api/agent/tasks");
      container.innerHTML = `
        <form id="add-task-form" style="display:flex;flex-direction:column;gap:6px;">
          <input id="task-desc" class="input" required placeholder="e.g. Pick up Ondansetron refill or check WBC results" />
          <input id="task-when" class="input" type="datetime-local" />
          <button type="submit" class="btn btn-primary">Add Reminder / Task</button>
        </form>
        <div id="tasks-list" class="list-scroll" style="max-height:none;"></div>
      `;
      const list = document.getElementById("tasks-list");
      if (tasks.length === 0) {
        list.innerHTML = `<div class="muted-state">No tasks or reminders yet.</div>`;
      } else {
        tasks.forEach((t) => {
          const row = document.createElement("div");
          row.className = "list-row";
          row.innerHTML = `
            <div style="min-width:0;">
              <div style="font-size:0.85rem;font-weight:600;${t.status === "completed" ? "text-decoration:line-through;opacity:0.6;" : ""}">
                ${ns.api.escapeHtml(t.description)}
              </div>
              <div style="font-size:0.74rem;color:var(--text-muted);">
                ${ns.api.escapeHtml(t.status)}${t.scheduled_at ? ` · ${ns.api.escapeHtml(ns.api.formatDateTime(t.scheduled_at))}` : ""}
              </div>
            </div>
            ${t.status !== "completed" ? `<button type="button" class="btn btn-secondary done-task" style="min-height:28px;padding:3px 8px;">Done</button>` : ""}
          `;
          const doneBtn = row.querySelector(".done-task");
          if (doneBtn) {
            doneBtn.addEventListener("click", async () => {
              try {
                await ns.api.patch(`/api/agent/tasks/${t.id}`, { status: "completed" });
                renderTasksTab(container);
              } catch (err) {
                ns.notify.toast(err.message || "Failed to complete task", "error");
              }
            });
          }
          list.appendChild(row);
        });
      }

      document.getElementById("add-task-form").addEventListener("submit", async (e) => {
        e.preventDefault();
        const rawWhen = document.getElementById("task-when").value;
        const parsedWhen = rawWhen ? new Date(rawWhen) : null;
        if (parsedWhen && Number.isNaN(parsedWhen.getTime())) {
          ns.notify.toast("Invalid reminder date/time", "error");
          return;
        }
        try {
          await ns.api.post("/api/agent/tasks", {
            task_type: "reminder",
            description: document.getElementById("task-desc").value,
            scheduled_at: parsedWhen ? parsedWhen.toISOString() : null,
          });
          renderTasksTab(container);
        } catch (err) {
          ns.notify.toast(err.message || "Failed to create task", "error");
        }
      });
    } catch (err) {
      container.innerHTML = `<div class="error-banner">${ns.api.escapeHtml(err.message)}</div>`;
    }
  }

  async function renderSettingsTab(container) {
    container.innerHTML = `<div class="muted-state">Loading settings...</div>`;
    try {
      const [profile, perms, execs] = await Promise.all([
        ns.api.get("/api/agent/profile"),
        ns.api.get("/api/agent/permissions"),
        ns.api.get("/api/agent/executions"),
      ]);
      container.innerHTML = `
        <form id="agent-settings-form" style="display:flex;flex-direction:column;gap:8px;">
          <label style="font-size:0.8rem;font-weight:600;">Assistant Name</label>
          <input id="ag-name" class="input" value="${ns.api.escapeHtml(profile.name)}" required />
          <label style="font-size:0.8rem;font-weight:600;">Model</label>
          <input id="ag-model" class="input" value="${ns.api.escapeHtml(profile.settings.model)}" required />
          <label style="font-size:0.8rem;font-weight:600;">Personality</label>
          <input id="ag-personality" class="input" value="${ns.api.escapeHtml(profile.settings.personality)}" required />
          <label style="font-size:0.8rem;font-weight:600;">Timezone</label>
          <input id="ag-tz" class="input" value="${ns.api.escapeHtml(profile.settings.timezone)}" required />
          <div class="toggle-row"><span>Memory enabled</span><input id="ag-mem-enabled" class="craft-switch" type="checkbox" ${profile.settings.memory_enabled ? "checked" : ""} /></div>
          <button type="submit" class="btn btn-primary">Save Settings</button>
        </form>
        <div style="border-top:1px solid var(--border);padding-top:10px;">
          <strong style="font-size:0.86rem;">Permissions</strong>
          <div id="perm-toggles"></div>
        </div>
        <div style="border-top:1px solid var(--border);padding-top:10px;">
          <strong style="font-size:0.86rem;">Recent Tool Executions (${execs.length})</strong>
          <div class="list-scroll" style="max-height:150px;margin-top:6px;">
            ${execs.slice(0, 10).map((ex) => `<div class="list-row" style="font-size:0.78rem;"><span>${ns.api.escapeHtml(ex.tool_name)}</span><span class="badge-pill">${ns.api.escapeHtml(ex.status)}</span></div>`).join("") || `<div class="muted-state">No executions yet.</div>`}
          </div>
        </div>
      `;

      document.getElementById("agent-settings-form").addEventListener("submit", async (e) => {
        e.preventDefault();
        try {
          await ns.api.patch("/api/agent/settings", {
            name: document.getElementById("ag-name").value,
            model: document.getElementById("ag-model").value,
            personality: document.getElementById("ag-personality").value,
            timezone: document.getElementById("ag-tz").value,
            memory_enabled: document.getElementById("ag-mem-enabled").checked,
          });
          ns.notify.toast("Assistant settings saved", "success");
        } catch (err) {
          ns.notify.toast(err.message || "Failed to save settings", "error");
        }
      });

      const permLabels = {
        read_messages: "Read authorized messages",
        search_messages: "Search messages",
        draft_messages: "Draft replies",
        send_messages: "Send without manual approval",
        manage_reminders: "Manage reminders & tasks",
        access_attachments: "Read shared attachments",
        save_memories: "Auto-save memories",
      };
      const permBox = document.getElementById("perm-toggles");
      Object.entries(permLabels).forEach(([key, label]) => {
        const row = document.createElement("label");
        row.className = "toggle-row";
        row.innerHTML = `<span>${ns.api.escapeHtml(label)}</span><input type="checkbox" class="craft-switch" ${perms[key] ? "checked" : ""} />`;
        row.querySelector("input").addEventListener("change", async (e) => {
          try {
            await ns.api.patch("/api/agent/permissions", { [key]: e.target.checked });
            ns.notify.toast("Permission updated", "success");
          } catch (err) {
            e.target.checked = !e.target.checked;
            ns.craft?.bindToggleStates?.(permBox);
            ns.notify.toast(err.message || "Failed to update permission", "error");
          }
        });
        permBox.appendChild(row);
      });
      ns.craft?.bindToggleStates?.(permBox);
    } catch (err) {
      container.innerHTML = `<div class="error-banner">${ns.api.escapeHtml(err.message)}</div>`;
    }
  }

  // Real-time due reminder alert over WebSocket
  ns.ws.on("agent.reminder_due", (task) => {
    ns.notify.toast(`Reminder due: ${task.description}`, "info", 6000);
  });

  ns.agent = {
    openPanel,
    openWithPrompt,
  };
})(window.LanApp);
