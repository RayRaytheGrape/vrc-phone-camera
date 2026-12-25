"use strict";
// The phone app for browsers. The PC app (helper.py) moves VRChat's camera. This page
// shows the video, turns touches into messages for the PC, and shows what it answers.
// The Android app shows this same page, but follows the phone's real movement itself.

const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
const sleep = (ms) => new Promise((done) => setTimeout(done, ms));
const random = () => Math.random().toString(36).slice(2, 10);
const isApple = /iPhone|iPad/.test(navigator.userAgent), isAndroid = /Android/.test(navigator.userAgent);
const RELEASES = "https://github.com/RayRaytheGrape/vrc-phone-camera/releases/latest/download/";

// A private tab may refuse to store things. Then we just don't remember them.
function keep(box, key, v) { try { window[box][key] = JSON.stringify(v); } catch { /* fine */ } return v; }
function kept(box, key, other) { try { return JSON.parse(window[box][key]); } catch { return other; } }
const my = kept("localStorage", "vrcam", {});   // this device's own choices
function setMy(key, v) { my[key] = v; keep("localStorage", "vrcam", my); }

const app = window.VRCNative;                    // only there inside the Android app
let phoneMoves = false;                          // the Android app is sending the phone's movement
const id = kept("sessionStorage", "id") || keep("sessionStorage", "id", random());
const name = app ? "Android app" : isApple ? "iPhone browser" : isAndroid ? "Android browser" : "PC browser";

let st = {};                                     // newest status from the PC
const cam = {};                                  // VRChat's camera settings, as the PC reads them

// ---------- the link to the PC ----------
let link, commands, moves, heard = -1e9, tried = -1e9, quiet = -1e9;
const linked = () => performance.now() - heard < 6000;

// These only count from the device that moves the camera (CONTROLLER_ONLY in helper.py).
const NEEDS_CONTROL = new Set(["pose", "stick", "turn", "tracking", "scale", "smooth", "height", "selfie", "level",
  "height_lock", "frame_me", "chatbox_status", "auto_setup", "orientation", "video_quality"]);
// These make us that device, starting from how we're held right now.
const TAKES_CONTROL = new Set(["take", "calibrate", "recall", "zero_height", "orbit"]);

/** Send our WebRTC offer to the PC and take its answer. */
async function negotiate(pc, url) {
  await pc.setLocalDescription(await pc.createOffer());
  if (pc.iceGatheringState !== "complete") {
    await new Promise((done) => {
      pc.addEventListener("icegatheringstatechange", () => pc.iceGatheringState === "complete" && done());
      setTimeout(done, 1000);
    });
  }
  const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/sdp" },
    body: pc.localDescription.sdp, signal: AbortSignal.timeout?.(5000) });
  if (!r.ok) throw new Error("HTTP " + r.status);
  await pc.setRemoteDescription({ type: "answer", sdp: await r.text() });
}

async function connect() {
  tried = performance.now();
  link?.close();
  const pc = link = new RTCPeerConnection();
  commands = pc.createDataChannel("commands");
  moves = pc.createDataChannel("moves", { ordered: false, maxRetransmits: 0 });  // late movement is useless
  commands.onopen = () => send({ t: "hello" });
  commands.onmessage = (e) => receive(JSON.parse(e.data));
  try { await negotiate(pc, "/control"); } catch { /* the PC app isn't running. Tried again below. */ }
}

function send(msg, channel = commands) {
  if (channel?.readyState !== "open" || (NEEDS_CONTROL.has(msg.t) && !mine())) return;
  if (TAKES_CONTROL.has(msg.t)) {
    watching = false;
    if (!phoneMoves) Object.assign(msg, { p: [0, 0, 0], q: rotation() });
  }
  channel.send(JSON.stringify({ id, name, ...msg }));
}

/** One device at a time moves the camera. True if that's us, or nobody. */
function mine() {
  if (st.driving || !st.driver) return true;
  watching = false;  // offer to take over
  render();
  return false;
}

function receive(msg) {
  heard = performance.now();
  if (msg.t === "status") {
    const news = msg.driving && !(st.driving && st.session === msg.session);
    st = msg;
    if (msg.note && msg.note !== "connected" && heard > quiet) say(msg.note);
    if (news) {  // another device had its own settings, and the PC app starts with none: use ours
      quiet = heard + 1000;
      for (const [k, v] of Object.entries({ scale: 0, ...my.settings })) if (st[k] !== v) setting(k, v);
    }
  } else if (msg.t === "cam") {
    Object.assign(cam, msg.state);
  } else if (msg.t === "photo") {
    newPhoto("/photos" + msg.path);
  } else if (msg.t === "placed") {
    navigator.vibrate?.(msg.ok ? 40 : [60, 80, 60]);
  }
  render();
}

setInterval(() => {
  send({ t: "ping" });
  if (!linked() && performance.now() - tried > 5000) connect();
  render();
}, 2000);

// ---------- aiming ----------
// Rotations are [x, y, z, w] with Y up and the camera looking along -Z, like ARKit's.
// Angles are in degrees: yaw + is left, pitch + is up.
const RAD = Math.PI / 180;
const aim = { yaw: 0, pitch: 0 };
let tilt = null;                                 // how the phone is held, while "Aim by tilting" is on

function about(axis, deg) {
  const q = [0, 0, 0, Math.cos(deg * RAD / 2)];
  q[axis] = Math.sin(deg * RAD / 2);
  return q;
}
function times([a, b, c, d], [e, f, g, h]) {
  return [d * e + a * h + b * g - c * f, d * f - a * g + b * h + c * e, d * g + a * f - b * e + c * h, d * h - a * e - b * f - c * g];
}
const yawOf = ([x, y, z, w]) => Math.atan2(2 * (x * z + w * y), 1 - 2 * (x * x + y * y)) / RAD;
const pitchOf = ([x, y, z, w]) => Math.asin(clamp(2 * (w * x - y * z), -1, 1)) / RAD;
const rotation = () => times(about(1, aim.yaw), tilt || about(0, aim.pitch));

/** Turn the picture. `left` and `up` are as seen on the screen. */
function look(left, up) {
  if (phoneMoves || !mine()) return;
  if (st.selfie) { left = -left; up = -up; }     // mirrored, and the camera points backwards
  aim.yaw = (aim.yaw + left) % 360;
  if (!tilt) aim.pitch = clamp(aim.pitch + up, -89, 89);
  aimed = true;
}

function onTilt(e) {
  if (e.alpha === null) return;
  const turned = screen.orientation?.angle ?? window.orientation ?? 0;
  const q = times(times(about(1, e.alpha), about(0, e.beta)),
    times(times(about(2, -e.gamma), about(0, -90)), about(2, -turned)));
  if (!tilt) { aim.yaw -= yawOf(q); tilt = q; render(); }  // go on looking the same way
  tilt = q;
  aimed = true;
}

async function toggleTilt() {
  if (app) return app.follow(!phoneMoves);
  if (tilt) {
    const q = rotation();
    removeEventListener("deviceorientation", onTilt);
    [aim.yaw, aim.pitch, tilt] = [yawOf(q), pitchOf(q), null];
    return render();
  }
  if (!window.isSecureContext) {                 // browsers hide the phone's sensors from http pages
    const pc = await fetch("/api/state").then((r) => r.json()).catch(() => ({}));
    if (!pc.secure_port) return say("The PC app couldn't start its secure page, so tilting won't work here");
    $("#secure").href = `https://${location.hostname}:${pc.secure_port}/`;
    return $("#tilt-help").showModal();
  }
  try {
    const ask = window.DeviceOrientationEvent?.requestPermission;
    if (ask && (await ask.call(DeviceOrientationEvent)) !== "granted") throw 0;
  } catch { return say("Allow motion access to aim by tilting"); }
  addEventListener("deviceorientation", onTilt);
  await sleep(1000);
  if (!tilt) { removeEventListener("deviceorientation", onTilt); say("This device can't feel how it's held"); }
}

// ---------- moving ----------
const push = { right: 0, up: 0, forward: 0 };    // the on-screen stick and arrows, -1 to 1
const keys = new Set();
let count = 0, aimed = false, flying = false, lastMove = 0, lastAim = 0, before = 0;

function sendAim(now) {
  aimed = false;
  lastAim = now;
  if (!phoneMoves) send({ t: "pose", n: ++count, p: [0, 0, 0], q: rotation() }, moves);
}

function frame(now) {
  requestAnimationFrame(frame);
  const dt = Math.min(0.1, (now - before) / 1000);
  before = now;
  const key = (plus, minus) => keys.has(plus) - keys.has(minus);
  const [turn, nod] = [key("ArrowLeft", "ArrowRight"), key("ArrowUp", "ArrowDown")];
  if (turn || nod) look(turn * 60 * dt, nod * 45 * dt);
  const v = [push.right + key("KeyD", "KeyA"), push.up + key("KeyE", "KeyQ"), push.forward + key("KeyW", "KeyS")]
    .map((x) => clamp(x, -1, 1) * (my.speed || 1.8));
  if (st.selfie) v[0] = -v[0];
  const fly = v.some(Boolean);
  if ((fly || flying) && now - lastMove > 45) {  // the PC keeps flying for 0.4 s after the last one
    lastMove = now;
    send({ t: "stick", n: ++count, v }, fly ? moves : commands);  // stopping must not get lost
    aimed = true;
    flying = fly;
  }
  if (aimed && now - lastAim > 15) sendAim(now);
}
requestAnimationFrame(frame);
// The PC takes silence for a phone that's gone, so keep telling it we're here.
setInterval(() => { if (st.driving && performance.now() - lastAim > 200) sendAim(performance.now()); }, 250);

const zoomRange = [20, 150];
let zoomed = { to: 45, at: -1e9 };
const zoom = () => (performance.now() - zoomed.at < 1500 ? zoomed.to : cam.Zoom || 45);
function zoomTo(v) {
  zoomed = { to: clamp(v, ...zoomRange), at: performance.now() };
  send({ t: "zoom", v: zoomed.to });
  render();
}

// Drag to look around, pinch or scroll to zoom.
const touch = $("#touch"), fingers = new Map();
const spread = () => { const [a, b] = [...fingers.values()]; return Math.hypot(a[0] - b[0], a[1] - b[1]) || 1; };
touch.onpointerdown = (e) => {
  touch.setPointerCapture(e.pointerId);
  fingers.set(e.pointerId, [e.clientX, e.clientY]);
  if (fingers.size === 1 && phoneMoves) say("The camera follows your phone. Move it, or use the stick");
  else if (fingers.size === 1 && st.frame_me) say("VRChat aims the camera at you. Use the stick to move it");
};
touch.onpointermove = (e) => {
  const last = fingers.get(e.pointerId);
  if (!last) return;
  const gap = fingers.size === 2 && spread();
  fingers.set(e.pointerId, [e.clientX, e.clientY]);
  if (gap) return zoomTo(zoom() * spread() / gap);
  const deg = 40 * 45 / zoom() / touch.clientHeight;  // the picture stays under your finger, roughly
  if (fingers.size === 1) look((e.clientX - last[0]) * deg, (e.clientY - last[1]) * deg);
};
touch.onpointerup = touch.onpointercancel = (e) => fingers.delete(e.pointerId);
touch.addEventListener("wheel", (e) => { e.preventDefault(); zoomTo(zoom() * 1.0012 ** -e.deltaY); }, { passive: false });

const stick = $("#stick"), knob = $("#stick b");
function onStick(e) {
  if (!stick.classList.contains("on")) return;
  const r = stick.getBoundingClientRect(), half = r.width / 2;
  let x = (e.clientX - r.left - half) / (half * 0.7), y = (e.clientY - r.top - half) / (half * 0.7);
  const far = Math.max(1, Math.hypot(x, y));
  [x, y] = [x / far, y / far];
  const gentle = Math.hypot(x, y);               // slow near the middle
  [push.right, push.forward] = [x * gentle, -y * gentle];
  knob.style.transform = `translate(${x * half * 0.6}px, ${y * half * 0.6}px)`;
}
stick.onpointerdown = (e) => { stick.setPointerCapture(e.pointerId); stick.classList.add("on"); onStick(e); };
stick.onpointermove = onStick;
stick.onpointerup = stick.onpointercancel = () => {
  stick.classList.remove("on");
  push.right = push.forward = 0;
  knob.style.transform = "";
};
for (const b of $$("[data-rise]")) {
  b.onpointerdown = (e) => { b.setPointerCapture(e.pointerId); b.classList.add("on"); push.up = 0.5 * b.dataset.rise; };
  b.onpointerup = b.onpointercancel = () => { b.classList.remove("on"); push.up = 0; };
}

addEventListener("keydown", (e) => {
  if (e.ctrlKey || e.metaKey || e.altKey || document.querySelector("dialog[open]") || e.target.matches("input")) return;
  if (/^(Key[WASDQE]|Arrow)/.test(e.code)) { keys.add(e.code); e.preventDefault(); }
  else if (e.code === "Space") { e.preventDefault(); if (!e.repeat) act.shoot(); }
  else if (e.key === "+" || e.key === "=") zoomTo(zoom() * 1.06);
  else if (e.key === "-") zoomTo(zoom() / 1.06);
  else if (e.repeat) return;
  else if (e.code === "KeyB") act.bring();
  else if (e.code === "KeyF") act.frame();
  else if (e.code === "Escape") $("#panel").hidden = true;
});
addEventListener("keyup", (e) => keys.delete(e.code));
addEventListener("blur", () => keys.clear());

// ---------- buttons ----------
const REMEMBERED = ["scale", "smooth", "level", "video_quality", "chatbox_status", "auto_setup"];
/** Settings live in the PC app. Change one there, and show it here right away. */
function setting(key, v) {
  if (!mine()) return;
  st[key] = v;
  send(key === "landscape" ? { t: "orientation", landscape: v } : { t: key, v });
  if (REMEMBERED.includes(key)) setMy("settings", { ...my.settings, [key]: v });
  render();
}
const next = (list, v) => list[(list.indexOf(v) + 1) % list.length];

let counting = false;
const act = {
  bring: () => send({ t: "recall" }),
  zero: () => send({ t: "zero_height" }),
  calibrate: () => send({ t: "calibrate" }),
  pause: () => setting("tracking", !st.tracking),
  frame: () => setting("frame_me", !st.frame_me),
  orbit: () => send(st.playing ? { t: "rec", v: "stop_play" } : { t: "orbit" }),
  record: () => send({ t: "rec", v: st.recording ? "stop" : "start" }),
  replay: () => st.playing || st.clip ? send({ t: "rec", v: st.playing ? "stop_play" : "play" }) : say("Record a move first"),
  selfie: () => setting("selfie", !st.selfie),
  portrait: () => setting("landscape", isPortrait()),
  timer: () => { setMy("timer", next([0, 3, 5, 10], my.timer || 0)); render(); },
  burst: () => { setMy("burst", next([1, 3, 5], my.burst || 1)); render(); },
  level: () => setting("level", !st.level),
  lock: () => setting("height_lock", !st.height_lock),
  grid: () => { setMy("grid", !my.grid); render(); },
  tilt: toggleTilt,
  async shoot() {
    if (counting) return;
    if (!linked()) return say("Not connected to the PC");
    counting = true;
    const delay = my.timer || 0, burst = my.burst || 1;
    send({ t: "capture", delay, burst, chatbox: !!my.chatbox });
    for (let n = delay; n > 0; n--) {
      $("#count").textContent = n;
      $("#count").hidden = false;
      await sleep(1000);
    }
    $("#count").hidden = true;
    for (let n = 0; n < burst; n++) {            // helper.py takes one every 0.6 s
      if (n) await sleep(600);
      $("#flash").classList.add("on");
      navigator.vibrate?.(30);
      await sleep(60);
      $("#flash").classList.remove("on");
    }
    counting = false;
  },
};
for (const b of $$("[data-act]")) b.onclick = () => act[b.dataset.act]();
for (const b of $$("[data-turn]")) b.onclick = () => send({ t: "turn", v: +b.dataset.turn });
for (const b of $$("[data-show]")) b.onclick = () => {
  const key = b.dataset.show, on = !shown(key);
  cam[key] = on;
  send({ t: "show", key, v: on });
  render();
};
for (const b of $$("[data-seg] button")) b.onclick = () => {
  const key = b.parentNode.dataset.seg, v = isNaN(b.dataset.v) ? b.dataset.v : +b.dataset.v;
  if (key === "speed") { setMy(key, v); render(); } else setting(key, v);
};
for (const c of $$("[data-check]")) c.onchange = () =>
  c.dataset.check === "chatbox" ? setMy("chatbox", c.checked) : setting(c.dataset.check, c.checked);

const touched = {};                              // sliders being moved don't jump to the PC's value
for (const s of $$("input[type=range]")) s.oninput = () => {
  const v = +s.value, key = s.dataset.cam || s.dataset.set;
  touched[key] = performance.now();
  if (key === "Zoom") return zoomTo(v);
  if (s.dataset.set) return setting(key, v);
  cam[key] = v;
  send({ t: "set", key, v });
  render();
};

$("#more").onclick = () => { $("#panel").hidden = !$("#panel").hidden; };
$("#close").onclick = () => { $("#panel").hidden = true; };
for (const b of $$("[data-close]")) b.onclick = () => b.closest("dialog").close();
for (const d of $$("dialog")) d.onclick = (e) => e.target === d && d.close();

const full = $("#full");
full.hidden = !!app || !document.fullscreenEnabled;
full.onclick = () => document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen();

// ---------- photos ----------
let photo = "", loadPhoto;
function newPhoto(url) {
  photo = url;
  if (app) app.save(location.origin + url);
  say(app ? "Photo saved on your phone and PC" : "Photo saved on your PC");
  clearTimeout(loadPhoto);                       // of a burst, only fetch the last one
  loadPhoto = setTimeout(() => {
    $("#last").style.backgroundImage = `url("${url}")`;
    $("#last").classList.add("has");
  }, 1000);
}
$("#last").onclick = () => {
  if (!photo) return say("Your photos show up here");
  $("#viewer img").src = $("#viewer a").href = photo;
  $("#viewer a").download = decodeURIComponent(photo.split("/").pop());
  $("#viewer").showModal();
};
if (app) $("#viewer a").onclick = (e) => { e.preventDefault(); app.save($("#viewer a").href); };
$("#save-tip").hidden = !isApple;

// ---------- what's on the screen ----------
let watching = false, skipped = false, noteTimer;
const since = performance.now();
const isPortrait = () => (st.landscape ?? cam.OrientationIsLandscape) === false;
// Until VRChat has said, assume how its camera starts: everyone and everything visible.
const shown = (key) => cam[key] ?? !["ShowUIInCamera", "GreenScreen"].includes(key);

function say(text) {
  $("#note").textContent = text;
  $("#note").classList.add("on");
  clearTimeout(noteTimer);
  noteTimer = setTimeout(() => $("#note").classList.remove("on"), 4000);
}

/** What the user has to do before the camera works: [title, text, button, action, other button, action]. */
function nextStep() {
  const skip = ["", null, "Skip this", () => { skipped = true; render(); }];
  if (!linked()) {
    return performance.now() - Math.max(since, heard) < 5000 ? null : ["Can't reach your PC",
      "Is VRC Phone Camera still running there, and is this device on the same Wi-Fi?\nThis page connects again by itself."];
  }
  if (st.driver && !st.driving) {
    return watching ? null : [`${st.driver} is moving the camera`, "One device at a time can do that. Photos and zoom work from here too.",
      "Move it from here", () => send({ t: "take" }), "Just watch", () => { watching = true; render(); }];
  }
  if (!st.osc && !skipped) {
    return ["Start VRChat", "Then turn on OSC: open the Action Menu (the round menu), then Options, OSC, Enabled.\nAlready on? Open VRChat's camera.", ...skip];
  }
  if (!st.vrchat && !skipped) {
    return ["Open VRChat's camera", "In VRChat, open your menu and choose Camera. Keep the camera's menu open while you film.", ...skip];
  }
  if (!st.calibrated) {
    return ["Ready", phoneMoves ? "Hold your phone like a camera, then start." : "Drag the picture to look around, and move with the stick.",
      "Start", act.calibrate, "Bring the camera to me first", act.bring];
  }
  return null;
}

function set(selector, on, text) {
  for (const el of $$(selector)) {
    el.classList.toggle("on", !!on);
    el.setAttribute("aria-pressed", !!on);
    if (text) el.querySelector("span").textContent = text;
  }
}

function render() {
  const step = nextStep(), card = $("#card"), live = linked() && !step;
  card.hidden = !step;
  if (step) {
    card.children[0].textContent = step[0];
    card.children[1].textContent = step[1];
    [$("#card-main"), $("#card-other")].forEach((b, i) => { b.textContent = step[2 + 2 * i] || ""; b.onclick = step[3 + 2 * i]; });
  }
  $("#pill").className = !linked() ? "" : live && st.tracking && (st.driving || !st.driver) ? "live" : "wait";
  $("#pill span").textContent = !linked() ? "Connecting…" : step ? step[0] : st.driver && !st.driving ? `${st.driver} moves it` :
    st.recording ? "Recording move" : st.playing ? "Playing move" : !st.tracking ? "Paused" : "Live";
  $("#nopic").hidden = !!step || !linked() || picture.live;

  document.body.classList.toggle("mirror", !!st.selfie);
  document.body.classList.toggle("recording", !!st.recording);
  $("#grid").hidden = !my.grid;
  set("[data-act=grid]", my.grid);
  set("[data-act=pause]", st.tracking === false, st.tracking === false ? "Resume" : "Pause");
  set("[data-act=frame]", st.frame_me);
  set("[data-act=orbit]", st.playing, st.playing ? "Stop" : "Fly around me");
  set("[data-act=record]", st.recording, st.recording ? "Stop" : "Record move");
  set("[data-act=replay]", st.playing, st.playing ? "Stop" : st.clip ? `Replay ${Math.round(st.clip)} s` : "Replay");
  set("[data-act=selfie]", st.selfie);
  set("[data-act=portrait]", isPortrait());
  set("[data-act=timer]", my.timer, my.timer ? `Timer ${my.timer} s` : "Timer off");
  set("[data-act=burst]", my.burst > 1, my.burst > 1 ? `${my.burst} photos` : "Single");
  set("[data-act=level]", st.level);
  set("[data-act=lock]", st.height_lock);
  set("[data-act=tilt]", app ? phoneMoves : tilt, app ? "Follow my phone" : "Aim by tilting");
  for (const b of $$("[data-show]")) {
    const on = shown(b.dataset.show);
    b.classList.toggle("on", on);
    b.classList.toggle("off", !on);
    b.setAttribute("aria-pressed", on);
  }
  for (const b of $$("[data-seg] button")) {
    const key = b.parentNode.dataset.seg;
    const on = String(key === "speed" ? my.speed || 1.8 : st[key]) === b.dataset.v;
    b.classList.toggle("on", on);
    b.setAttribute("aria-pressed", on);
  }
  for (const c of $$("[data-check]")) c.checked = !!(c.dataset.check === "chatbox" ? my.chatbox : st[c.dataset.check]);
  const unit = { height: (v) => `${v > 0 ? "+" : ""}${v.toFixed(2)} m`, smooth: (v) => `${Math.round(v * 100)}%`,
    Exposure: (v) => `${v > 0 ? "+" : ""}${v.toFixed(1)}`, Aperture: (v) => `f/${v.toFixed(1)}`, FocalDistance: (v) => `${v.toFixed(1)} m` };
  for (const s of $$("input[type=range]")) {
    const key = s.dataset.cam || s.dataset.set, v = key === "Zoom" ? zoom() : s.dataset.cam ? cam[key] : st[key];
    if (typeof v !== "number") continue;
    if (!(performance.now() - touched[key] < 1500)) s.value = v;
    s.previousElementSibling.textContent = (unit[key] || Math.round)(v);
  }
  $("#about").textContent = `VRC Phone Camera ${st.version || ""}`;
}

// ---------- the picture ----------
const video = $("#video"), viewer = random();
const picture = { pc: null, live: false, stats: null, buffer: 0, clean: 0, stuck: 0, patience: 4 };

function setBuffer(ms) {
  picture.buffer = ms;
  for (const r of picture.pc?.getReceivers() || []) {
    try { r.jitterBufferTarget = ms; } catch { /* older browser */ }
    try { r.playoutDelayHint = ms / 1000; } catch { /* newer browser */ }
  }
}

async function watch() {
  picture.pc?.close();
  picture.stuck = 0;
  picture.stats = null;
  const pc = picture.pc = new RTCPeerConnection();
  pc.addTransceiver("video", { direction: "recvonly" });
  pc.ontrack = (e) => {
    setBuffer(0);
    video.srcObject = e.streams[0] || new MediaStream([e.track]);
    video.play().catch(() => {});
  };
  try { await negotiate(pc, "/vrc/whep?viewer=" + viewer); setBuffer(0); } catch { /* tried again below */ }
}

// Once a second. Lost packets or stalls: let the phone hold back up to 80 ms of video, so it
// plays smoothly instead of freezing. No new pictures at all: connect again, but not
// constantly, because VRChat's camera may simply be closed.
setInterval(async () => {
  if (document.hidden) return;
  let now = null;
  if (picture.pc?.connectionState === "connected") {
    for (const r of (await picture.pc.getStats()).values()) if (r.type === "inbound-rtp" && r.kind === "video") now = r;
  }
  const old = picture.stats;
  picture.stats = now;
  picture.live = !!(now && old && now.framesDecoded > old.framesDecoded);
  if (picture.live) {
    [picture.stuck, picture.patience] = [0, 4];
    const lost = Math.max(0, now.packetsLost - old.packetsLost), got = now.packetsReceived - old.packetsReceived;
    if (lost / (lost + got || 1) > 0.03 || now.freezeCount > old.freezeCount) {
      picture.clean = 0;
      setBuffer(Math.min(80, picture.buffer + 40));
    } else if (++picture.clean >= 4) {
      picture.clean = 0;
      if (picture.buffer) setBuffer(picture.buffer - 40);
    }
  } else if (++picture.stuck >= picture.patience) {
    [picture.stuck, picture.patience] = [0, Math.min(30, picture.patience * 2)];
    watch();
  }
  $("#nopic").hidden = picture.live || !!nextStep() || !linked();
}, 1000);

// ---------- the Android app ----------
/** Called by the Android app. tracking: "ar" follows all movement, "tilt" only turning, "" is off. */
window.fromApp = (msg) => {
  if ("tracking" in msg && phoneMoves !== !!msg.tracking) {
    phoneMoves = !!msg.tracking;
    send({ t: "hello" });                        // go on from where the camera is
  }
  if (msg.note) say(msg.note);
  if (msg.shutter) act.shoot();
  render();
};

// ---------- start ----------
const awake = () => navigator.wakeLock?.request("screen").catch(() => {});
document.addEventListener("visibilitychange", () => {
  if (document.hidden) return keys.clear();
  awake();
  if (!linked()) connect();
  if (!picture.live && picture.pc?.connectionState !== "new") watch();
});
addEventListener("pagehide", () => { link?.close(); picture.pc?.close(); });
addEventListener("contextmenu", (e) => { if (!e.target.closest("dialog")) e.preventDefault(); });

const tip = $("#tip");
if (!app && isAndroid) tip.innerHTML = `<a href="${RELEASES}VRCPhoneCamera.apk">Get the Android app</a>, and the camera follows your phone as you walk around.`;
else if (isApple && !navigator.standalone) tip.textContent = "Tip: Share, then Add to Home Screen, opens this without the address bar.";
if (app) app.page(id);
awake();
connect();
watch();
render();
