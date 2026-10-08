// Browser side of the tutor: microphone and speaker over WebRTC, live captions,
// and relaying finished turns to the local server's lesson tracker.
const $ = (id) => document.getElementById(id);
let pc = null, dc = null, mic = null, sessionId = null, pendingNotes = [], chapters = [];
const bubbles = new Map();

function setStatus(text, kind = "") {
  $("status").textContent = text;
  $("status").className = `status ${kind}`;
}

function renderPath(ledger) {
  const skipped = new Set(ledger.skipped);
  $("path").replaceChildren(...ledger.steps.map((step, i) => {
    const li = document.createElement("li");
    li.textContent = step.title;
    const kind = skipped.has(i) ? "skipped" : step.status;
    if (kind !== "todo") {
      const chip = document.createElement("span");
      chip.className = `chip ${kind}`;
      chip.textContent = { current: "now", done: "done", early: "answered early", skipped: "skipped" }[kind];
      li.append(chip);
    }
    return li;
  }));
}

function showChapterPath() {
  const c = chapters.find((x) => x.id === $("chapter").value);
  renderPath({ steps: c.steps.map((title, i) => ({ title, status: i === 0 ? "current" : "todo" })), skipped: [] });
}

function bubble(id, role) {
  let el = bubbles.get(id);
  if (!el) {
    el = document.createElement("div");
    el.className = `bubble ${role} live`;
    el.innerHTML = `<span class="who">${role === "user" ? "You" : "Tara"}</span><span class="text"></span>`;
    $("talk").append(el);
    bubbles.set(id, el);
  }
  return el;
}

function scrollTalk() { $("talk").scrollTop = $("talk").scrollHeight; }

function sendNotes(notes) {
  for (const n of notes) {
    dc.send(JSON.stringify({ type: "session.context.append", channel: n.channel, content: [{ type: "input_text", text: n.text }] }));
    const li = document.createElement("li");
    li.textContent = `[${n.channel}] ${n.text}`;
    $("notes").append(li);
  }
}

async function track(role, text) {
  if (!sessionId || !text) return;
  const r = await fetch("/api/turn", {
    method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify({ session_id: sessionId, role, text }),
  });
  if (!r.ok) return;
  const data = await r.json();
  renderPath(data.ledger);
  if (data.notes.length && dc?.readyState === "open") sendNotes(data.notes);
}

function onEvent(e) {
  switch (e.type) {
    case "session.started":
      setStatus("Connected. Tara is starting the lesson… you can talk any time.", "live");
      sendNotes(pendingNotes);
      break;
    case "turn.created": {
      const el = bubble(e.turn.id, e.turn.role);
      el.querySelector(".text").textContent = (e.turn.transcript || "").trimStart();
      scrollTalk();
      break;
    }
    case "turn.delta": {
      const el = bubbles.get(e.turn_id);
      if (el) { el.querySelector(".text").textContent += e.delta; scrollTalk(); }
      break;
    }
    case "turn.done": {
      const text = (e.turn.transcript || "").trim();
      const el = bubble(e.turn.id, e.turn.role);
      el.querySelector(".text").textContent = text;
      el.classList.remove("live");
      scrollTalk();
      track(e.turn.role, text);
      break;
    }
    case "error":
      setStatus(`Voice error: ${e.error?.message || JSON.stringify(e.error)}`, "error");
      break;
  }
}

async function start() {
  $("start").disabled = true;
  $("talk").replaceChildren();
  $("notes").replaceChildren();
  bubbles.clear();
  setStatus("Starting… allow the microphone when the browser asks.");
  try {
    mic = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
    pc = new RTCPeerConnection();
    mic.getTracks().forEach((t) => pc.addTrack(t, mic));
    pc.ontrack = (e) => { $("tutor-audio").srcObject = e.streams[0] || new MediaStream([e.track]); };
    pc.onconnectionstatechange = () => {
      if (pc && ["failed", "disconnected"].includes(pc.connectionState)) { setStatus("The connection dropped. Press Start to begin again.", "error"); stop(); }
    };
    dc = pc.createDataChannel("oai-events");
    dc.onmessage = (m) => { try { onEvent(JSON.parse(m.data)); } catch (err) { console.error(err); } };
    const offer = await pc.createOffer();
    await pc.setLocalDescription(offer);
    const r = await fetch("/api/session", {
      method: "POST", headers: { "content-type": "application/json" },
      body: JSON.stringify({ chapter_id: $("chapter").value, student_name: $("name").value, voice: $("voice").value, sdp: offer.sdp }),
    });
    const data = await r.json();
    if (!r.ok) throw new Error(data.detail || `Server error ${r.status}`);
    sessionId = data.session_id;
    pendingNotes = data.notes;
    renderPath(data.ledger);
    await pc.setRemoteDescription({ type: "answer", sdp: data.sdp });
    setStatus("Connecting…");
    $("stop").hidden = false;
    for (const id of ["chapter", "name", "voice"]) $(id).disabled = true;
  } catch (err) {
    setStatus(err.message, "error");
    stop(false);
  }
}

function stop(resetStatus = true) {
  dc?.close(); pc?.close(); mic?.getTracks().forEach((t) => t.stop());
  dc = pc = mic = null; sessionId = null;
  $("tutor-audio").srcObject = null;
  $("start").disabled = false;
  $("stop").hidden = true;
  for (const id of ["chapter", "name", "voice"]) $(id).disabled = false;
  if (resetStatus) setStatus("Lesson ended. Press Start to begin again.");
}

async function init() {
  const data = await (await fetch("/api/chapters")).json();
  chapters = data.chapters;
  for (const c of chapters) $("chapter").add(new Option(`${c.subject}: ${c.title}`, c.id));
  for (const v of data.voices) $("voice").add(new Option(v[0].toUpperCase() + v.slice(1), v));
  $("chapter").onchange = showChapterPath;
  showChapterPath();
  $("start").onclick = start;
  $("stop").onclick = () => stop();
}

init();
