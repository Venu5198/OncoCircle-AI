/* Peer-to-peer LAN WebRTC 1:1 audio/video calling over existing WebSocket signaling */
window.LanApp = window.LanApp || {};

(function (ns) {
  let pc = null;
  let localStream = null;
  let remoteStream = null;
  let activeCall = null; // { conversationId, mediaType, peerName, isIncoming, offer }
  let pendingCandidates = [];
  let micMuted = false;
  let camOff = false;
  let callConnectedAt = null;
  let callTimerId = null;

  function formatCallTimer(ms) {
    const sec = Math.max(0, Math.floor(ms / 1000));
    const m = String(Math.floor(sec / 60)).padStart(2, "0");
    const s = String(sec % 60).padStart(2, "0");
    return `${m}:${s}`;
  }

  function startCallTimer() {
    if (callTimerId) return;
    callConnectedAt = Date.now();
    const syncText = () => {
      const statusEl = document.getElementById("call-status-text");
      if (statusEl && callConnectedAt) {
        statusEl.textContent = `Connected (LAN P2P) · ${formatCallTimer(Date.now() - callConnectedAt)}`;
      }
    };
    syncText();
    callTimerId = setInterval(syncText, 1000);
  }

  function stopCallTimer() {
    if (callTimerId) {
      clearInterval(callTimerId);
      callTimerId = null;
    }
    callConnectedAt = null;
  }

  function getOverlay() {
    return document.getElementById("call-overlay");
  }

  function showOverlay(title, statusText, mode) {
    const ov = getOverlay();
    if (!ov) return;
    document.getElementById("call-peer-name").textContent = title;
    document.getElementById("call-status-text").textContent = statusText;
    const incomingBtns = document.getElementById("call-incoming-actions");
    const activeBtns = document.getElementById("call-active-actions");
    const camBtn = document.getElementById("call-cam-btn");

    incomingBtns.classList.toggle("hidden", mode !== "incoming");
    activeBtns.classList.toggle("hidden", mode === "incoming");
    if (camBtn) camBtn.classList.toggle("hidden", !activeCall || activeCall.mediaType !== "video");
    ov.classList.remove("hidden");
  }

  function hideOverlay() {
    const ov = getOverlay();
    if (ov) ov.classList.add("hidden");
    const lv = document.getElementById("call-local-video");
    const rv = document.getElementById("call-remote-video");
    if (lv) lv.srcObject = null;
    if (rv) rv.srcObject = null;
  }

  function cleanup() {
    stopCallTimer();
    if (pc) {
      pc.onicecandidate = null;
      pc.ontrack = null;
      pc.onconnectionstatechange = null;
      pc.close();
      pc = null;
    }
    if (localStream) {
      localStream.getTracks().forEach((t) => t.stop());
      localStream = null;
    }
    remoteStream = null;
    activeCall = null;
    pendingCandidates = [];
    micMuted = false;
    camOff = false;
    const muteBtn = document.getElementById("call-mute-btn");
    const camBtn = document.getElementById("call-cam-btn");
    if (muteBtn) muteBtn.textContent = "Mute";
    if (camBtn) camBtn.textContent = "Cam Off";
    hideOverlay();
  }

  async function acquireMedia(mediaType) {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      throw new Error("Camera/Microphone access requires HTTPS or localhost in this browser.");
    }
    return await navigator.mediaDevices.getUserMedia({
      audio: true,
      video: mediaType === "video",
    });
  }

  async function fetchIceServers() {
    try {
      const cfg = await ns.api.get("/api/rtc-config");
      if (cfg && Array.isArray(cfg.iceServers)) return cfg.iceServers;
    } catch (_) {}
    return [];
  }

  function createPeerConnection(conversationId, iceServers = []) {
    // Local LAN P2P by default; optional self-hosted STUN/TURN from /api/rtc-config
    const peer = new RTCPeerConnection({ iceServers });
    remoteStream = new MediaStream();
    const rv = document.getElementById("call-remote-video");
    if (rv) rv.srcObject = remoteStream;

    peer.ontrack = (evt) => {
      const tracks = evt.streams && evt.streams[0] ? evt.streams[0].getTracks() : [evt.track];
      tracks.forEach((t) => {
        if (t && !remoteStream.getTracks().some((ex) => ex.id === t.id)) {
          remoteStream.addTrack(t);
        }
      });
      if (rv) rv.play().catch(() => {});
    };

    peer.onicecandidate = (evt) => {
      if (evt.candidate) {
        ns.ws.send("call.ice", {
          conversation_id: conversationId,
          candidate: evt.candidate.toJSON(),
        });
      }
    };

    peer.onconnectionstatechange = () => {
      const state = peer.connectionState;
      const statusEl = document.getElementById("call-status-text");
      if (state === "connected") {
        startCallTimer();
      } else if (state === "connecting" || state === "disconnected") {
        if (statusEl) {
          statusEl.textContent =
            state === "disconnected"
              ? "Reconnecting encrypted P2P audio/video..."
              : "Connecting P2P media...";
        }
      } else if (state === "failed" || state === "closed") {
        cleanup();
      }
    };

    return peer;
  }

  async function startCall(conversationId, peerName, mediaType) {
    if (activeCall) {
      ns.notify.toast("A call is already active", "error");
      return;
    }
    try {
      localStream = await acquireMedia(mediaType);
    } catch (err) {
      ns.notify.toast(err.message, "error", 4500);
      return;
    }

    activeCall = { conversationId, peerName, mediaType, isIncoming: false };
    const lv = document.getElementById("call-local-video");
    if (lv) lv.srcObject = localStream;
    showOverlay(peerName, mediaType === "video" ? "Calling (Video)..." : "Calling (Audio)...", "outgoing");

    const iceServers = await fetchIceServers();
    pc = createPeerConnection(conversationId, iceServers);
    localStream.getTracks().forEach((t) => pc.addTrack(t, localStream));

    const offer = await pc.createOffer();
    await pc.setLocalDescription(offer);
    const sent = ns.ws.send("call.offer", {
      conversation_id: conversationId,
      media_type: mediaType,
      sdp: offer,
    });
    if (!sent) {
      ns.notify.toast("Not connected to server — check WebSocket status", "error", 4500);
      cleanup();
    }
  }

  async function acceptIncomingCall() {
    if (!activeCall || !activeCall.offer) return;
    try {
      localStream = await acquireMedia(activeCall.mediaType);
    } catch (err) {
      ns.notify.toast(err.message, "error", 4500);
      rejectIncomingCall();
      return;
    }

    const lv = document.getElementById("call-local-video");
    if (lv) lv.srcObject = localStream;
    showOverlay(activeCall.peerName, "Connecting...", "active");

    const iceServers = await fetchIceServers();
    pc = createPeerConnection(activeCall.conversationId, iceServers);
    localStream.getTracks().forEach((t) => pc.addTrack(t, localStream));

    await pc.setRemoteDescription(new RTCSessionDescription(activeCall.offer));
    for (const c of pendingCandidates) {
      await pc.addIceCandidate(new RTCIceCandidate(c)).catch(() => {});
    }
    pendingCandidates = [];

    const answer = await pc.createAnswer();
    await pc.setLocalDescription(answer);
    ns.ws.send("call.answer", {
      conversation_id: activeCall.conversationId,
      sdp: answer,
    });
  }

  function rejectIncomingCall() {
    if (activeCall) {
      ns.ws.send("call.reject", { conversation_id: activeCall.conversationId });
    }
    cleanup();
  }

  function hangup() {
    if (activeCall) {
      ns.ws.send("call.hangup", { conversation_id: activeCall.conversationId });
    }
    cleanup();
  }

  function toggleMute() {
    if (!localStream) return;
    micMuted = !micMuted;
    localStream.getAudioTracks().forEach((t) => (t.enabled = !micMuted));
    const btn = document.getElementById("call-mute-btn");
    if (btn) btn.textContent = micMuted ? "Unmute" : "Mute";
  }

  function toggleCamera() {
    if (!localStream) return;
    camOff = !camOff;
    localStream.getVideoTracks().forEach((t) => (t.enabled = !camOff));
    const btn = document.getElementById("call-cam-btn");
    if (btn) btn.textContent = camOff ? "Cam On" : "Cam Off";
  }

  function bindEvents() {
    ns.ws.on("call.offer", (data) => {
      if (activeCall) {
        ns.ws.send("call.reject", { conversation_id: data.conversation_id, reason: "busy" });
        return;
      }
      activeCall = {
        conversationId: data.conversation_id,
        peerName: data.from_display_name || "Incoming Call",
        mediaType: data.media_type === "video" ? "video" : "audio",
        isIncoming: true,
        offer: data.sdp,
      };
      ns.notify.playChime();
      showOverlay(
        activeCall.peerName,
        activeCall.mediaType === "video" ? "Incoming Video Call" : "Incoming Audio Call",
        "incoming"
      );
    });

    ns.ws.on("call.answer", async (data) => {
      if (!pc || !activeCall || activeCall.conversationId !== data.conversation_id) return;
      try {
        await pc.setRemoteDescription(new RTCSessionDescription(data.sdp));
        if (!pc || !activeCall || activeCall.conversationId !== data.conversation_id) return;
        for (const c of pendingCandidates) {
          await pc.addIceCandidate(new RTCIceCandidate(c)).catch(() => {});
        }
        pendingCandidates = [];
        startCallTimer();
        showOverlay(activeCall.peerName, "Connected (LAN P2P) · 00:00", "active");
      } catch (err) {
        ns.notify.toast(err?.message || "Failed to connect call", "error");
        cleanup();
      }
    });

    ns.ws.on("call.ice", async (data) => {
      if (!data.candidate || !activeCall || activeCall.conversationId !== data.conversation_id) return;
      if (pc && pc.remoteDescription) {
        try {
          await pc.addIceCandidate(new RTCIceCandidate(data.candidate));
        } catch (_) {}
      } else {
        pendingCandidates.push(data.candidate);
      }
    });

    ns.ws.on("call.reject", (data) => {
      if (!activeCall || (data?.conversation_id && activeCall.conversationId !== data.conversation_id)) return;
      const reason = data?.reason;
      const msg =
        reason === "offline"
          ? "Recipient is offline or disconnected"
          : reason === "busy"
            ? "Recipient is on another call"
            : "Call declined";
      ns.notify.toast(msg, reason === "offline" ? "error" : "info", 4000);
      cleanup();
    });

    ns.ws.on("call.hangup", (data) => {
      if (!activeCall || (data?.conversation_id && activeCall.conversationId !== data.conversation_id)) return;
      ns.notify.toast("Call ended", "info");
      cleanup();
    });

    const acc = document.getElementById("call-accept-btn");
    const rej = document.getElementById("call-reject-btn");
    const end = document.getElementById("call-hangup-btn");
    const mute = document.getElementById("call-mute-btn");
    const cam = document.getElementById("call-cam-btn");
    if (acc) acc.addEventListener("click", acceptIncomingCall);
    if (rej) rej.addEventListener("click", rejectIncomingCall);
    if (end) end.addEventListener("click", hangup);
    if (mute) mute.addEventListener("click", toggleMute);
    if (cam) cam.addEventListener("click", toggleCamera);
  }

  ns.webrtc = {
    startCall,
    hangup,
    bindEvents,
  };
})(window.LanApp);
