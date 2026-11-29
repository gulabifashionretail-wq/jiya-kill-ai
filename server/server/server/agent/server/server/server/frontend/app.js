let token = localStorage.getItem("jiya_token") || "";
let personalId = localStorage.getItem("jiya_personal_id") || "";
let ws = null;
let peerConnection = null;
let dataChannel = null;
let currentTargetDevice = null;
let themePresets = {};
let activeTheme = {};

// --- 1. Authentication ---
async function api(path, method = "GET", body = null) {
  const headers = { "Content-Type": "application/json" };
  if (token) headers["Authorization"] = `Bearer ${token}`;
  const res = await fetch(path, { method, headers, body: body ? JSON.stringify(body) : null });
  const data = await res.json();
  if (!res.ok) throw new Error(data.detail || "Request failed");
  return data;
}

async function login() {
  try {
    const data = await api("/api/auth/login", "POST", {
      email: document.getElementById("auth-email").value,
      password: document.getElementById("auth-pass").value
    });
    token = data.access_token;
    personalId = data.personal_id;
    localStorage.setItem("jiya_token", token);
    localStorage.setItem("jiya_personal_id", personalId);
    if (data.theme && Object.keys(data.theme).length) applyThemeVars(data.theme);
    bootApp();
  } catch (e) {
    document.getElementById("auth-msg").innerText = e.message;
  }
}

async function register() {
  try {
    const data = await api("/api/auth/register", "POST", {
      full_name: document.getElementById("auth-name").value,
      email: document.getElementById("auth-email").value,
      password: document.getElementById("auth-pass").value
    });
    token = data.access_token;
    personalId = data.personal_id;
    localStorage.setItem("jiya_token", token);
    localStorage.setItem("jiya_personal_id", personalId);
    bootApp();
  } catch (e) {
    document.getElementById("auth-msg").innerText = e.message;
  }
}

async function forgotPassword() {
  try {
    const res = await api("/api/auth/forgot-password", "POST", {
      email: document.getElementById("auth-email").value
    });
    document.getElementById("auth-msg").innerText = res.message;
    document.getElementById("reset-box").style.display = "block";
  } catch (e) {
    document.getElementById("auth-msg").innerText = e.message;
  }
}

async function submitPasswordReset() {
  try {
    const res = await api("/api/auth/reset-password", "POST", {
      token: document.getElementById("reset-token").value,
      new_password: document.getElementById("reset-new-pass").value
    });
    document.getElementById("auth-msg").innerText = res.message;
    document.getElementById("reset-box").style.display = "none";
  } catch (e) {
    document.getElementById("auth-msg").innerText = e.message;
  }
}

function logout() {
  localStorage.clear();
  location.reload();
}

async function bootApp() {
  document.getElementById("auth-screen").style.display = "none";
  document.getElementById("app-shell").style.display = "flex";
  document.getElementById("my-personal-id").innerText = personalId;
  connectSignaling();
  loadDevices();
  initThemes();
}

// --- 2. Signaling & WebRTC Remote Desktop (PC-to-PC & Android-to-PC) ---
function connectSignaling() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  ws = new WebSocket(`${proto}://${location.host}/ws/client/${personalId}`);
  ws.onopen = () => document.getElementById("conn-status").innerText = "Signaling: Online";
  ws.onclose = () => {
    document.getElementById("conn-status").innerText = "Signaling: Reconnecting...";
    setTimeout(connectSignaling, 3000);
  };
  ws.onmessage = async (event) => {
    const msg = JSON.parse(event.data);
    if (msg.type === "error") alert(msg.message);
    if (msg.type === "connect_rejected") alert("Target PC rejected your connection request.");
    if (msg.type === "connect_accepted") await startWebRTCOffer();
    if (msg.type === "webrtc_answer" && peerConnection) {
      await peerConnection.setRemoteDescription(new RTCSessionDescription({ type: "answer", sdp: msg.sdp }));
    }
  };
}

function connectRemote() {
  currentTargetDevice = document.getElementById("target-device-id").value.trim();
  const unattendedPw = document.getElementById("target-unattended-pw").value;
  if (!currentTargetDevice) return alert("Enter a Target Device ID");
  ws.send(JSON.stringify({
    type: "connect_request",
    target_device_id: currentTargetDevice,
    unattended_password: unattendedPw || null
  }));
}

async function startWebRTCOffer() {
  const iceData = await api("/api/webrtc/ice-servers");
  peerConnection = new RTCPeerConnection(iceData);

  peerConnection.ontrack = (event) => {
    document.getElementById("remote-screen").srcObject = event.streams[0];
  };

  dataChannel = peerConnection.createDataChannel("control");
  dataChannel.onmessage = (e) => {
    const data = JSON.parse(e.data);
    if (data.type === "clipboard_sync") {
      navigator.clipboard.writeText(data.text);
      alert("Remote clipboard copied!");
    } else if (data.type === "command_result") {
      appendChat("ai", `[Remote Action]: ${data.message}`);
    }
  };

  const offer = await peerConnection.createOffer({ offerToReceiveVideo: true });
  await peerConnection.setLocalDescription(offer);

  ws.send(JSON.stringify({
    type: "webrtc_offer",
    target_device_id: currentTargetDevice,
    sdp: peerConnection.localDescription.sdp
  }));
}

function disconnectRemote() {
  if (peerConnection) peerConnection.close();
  peerConnection = null;
  document.getElementById("remote-screen").srcObject = null;
  if (currentTargetDevice && ws) {
    ws.send(JSON.stringify({ type: "disconnect", target_device_id: currentTargetDevice }));
  }
}

// Mouse & Touch Mapping on Remote Video
const videoEl = document.getElementById("remote-screen");
function getNormalizedCoords(clientX, clientY) {
  const rect = videoEl.getBoundingClientRect();
  return {
    x: Math.max(0, Math.min(1, (clientX - rect.left) / rect.width)),
    y: Math.max(0, Math.min(1, (clientY - rect.top) / rect.height))
  };
}

videoEl.addEventListener("mousemove", (e) => {
  if (dataChannel && dataChannel.readyState === "open") {
    const coords = getNormalizedCoords(e.clientX, e.clientY);
    dataChannel.send(JSON.stringify({ action: "mousemove", ...coords }));
  }
});
videoEl.addEventListener("mousedown", (e) => {
  if (dataChannel && dataChannel.readyState === "open") {
    dataChannel.send(JSON.stringify({ action: "mousedown", button: e.button }));
  }
});
videoEl.addEventListener("mouseup", (e) => {
  if (dataChannel && dataChannel.readyState === "open") {
    dataChannel.send(JSON.stringify({ action: "mouseup", button: e.button }));
  }
});
videoEl.addEventListener("wheel", (e) => {
  if (dataChannel && dataChannel.readyState === "open") {
    dataChannel.send(JSON.stringify({ action: "scroll", deltaY: e.deltaY }));
  }
});

// Android Mobile Touch Gestures -> Mouse Click & Move
videoEl.addEventListener("touchstart", (e) => {
  if (!dataChannel || dataChannel.readyState !== "open") return;
  const touch = e.touches[0];
  const coords = getNormalizedCoords(touch.clientX, touch.clientY);
  dataChannel.send(JSON.stringify({ action: "mousemove", ...coords }));
  dataChannel.send(JSON.stringify({ action: "mousedown", button: 0 }));
});
videoEl.addEventListener("touchend", () => {
  if (dataChannel && dataChannel.readyState === "open") {
    dataChannel.send(JSON.stringify({ action: "mouseup", button: 0 }));
  }
});

window.addEventListener("keydown", (e) => {
  if (document.getElementById("remote-panel").classList.contains("active") && dataChannel && dataChannel.readyState === "open") {
    if (document.activeElement.tagName !== "INPUT") {
      e.preventDefault();
      dataChannel.send(JSON.stringify({ action: "keydown", key: e.key }));
    }
  }
});

function sendMobileText() {
  const txt = document.getElementById("mobile-type-box").value;
  if (dataChannel && dataChannel.readyState === "open") {
    dataChannel.send(JSON.stringify({ action: "voice_command", command: `type ${txt}` }));
    document.getElementById("mobile-type-box").value = "";
  }
}
function sendSpecialKey(key) {
  if (dataChannel && dataChannel.readyState === "open") {
    dataChannel.send(JSON.stringify({ action: "keydown", key }));
  }
}
function switchMonitor(idx) {
  if (dataChannel && dataChannel.readyState === "open") {
    dataChannel.send(JSON.stringify({ action: "switch_monitor", index: parseInt(idx) }));
  }
}
function syncClipboardFromRemote() {
  if (dataChannel && dataChannel.readyState === "open") {
    dataChannel.send(JSON.stringify({ action: "clipboard_get" }));
  }
}
function toggleFullscreen() {
  document.getElementById("remote-video-container").requestFullscreen();
}

// --- 3. Hands-Free Speech-to-Text (Hindi / English / Hinglish -> Editable Input) ---
let recognition = null;
let isListening = false;
let silenceTimer = null;

function initSpeechRecognition() {
  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SpeechRecognition) {
    document.getElementById("voice-status").innerText = "Speech API unsupported in this browser.";
    return;
  }
  recognition = new SpeechRecognition();
  recognition.continuous = true;
  recognition.interimResults = true;

  recognition.onstart = () => {
    isListening = true;
    document.getElementById("mic-btn").classList.add("mic-pulse");
    document.getElementById("mic-btn").innerText = "Stop Listening";
    document.getElementById("voice-status").innerText = "Listening...";
  };

  recognition.onresult = (event) => {
    clearTimeout(silenceTimer);
    let transcript = "";
    for (let i = event.resultIndex; i < event.results.length; i++) {
      transcript += event.results[i][0].transcript;
    }
    const inputBox = document.getElementById("chat-input");
    inputBox.value = transcript; // Direct editable text, NOT raw audio to Gemini

    if (document.getElementById("hands-free-toggle").checked) {
      silenceTimer = setTimeout(() => {
if (inputBox.value.trim()) sendChatMessage();
}, 1800); // Auto-submit after 1.8s silence in hands-free mode
}
};
recognition.onend = () => {
isListening = false;
document.getElementById("mic-btn").classList.remove("mic-pulse");
document.getElementById("mic-btn").innerText = "Start Voice Input";
document.getElementById("voice-status").innerText = "Mic idle";
};
}
function toggleMic() {
if (!recognition) initSpeechRecognition();
if (!recognition) return;
if (isListening) {
recognition.stop();
} else {
recognition.lang = document.getElementById("voice-lang").value;
recognition.start();
}
}
function sendChatMessage() {
const inputBox = document.getElementById("chat-input");
const text = inputBox.value.trim();
if (!text) return;
appendChat("user", text);
inputBox.value = "";
// Route remote commands if connected, otherwise send text to JIYA AI
if (dataChannel && dataChannel.readyState === "open" && /^(open|type|switch window|scroll)/i.test(text)) {
dataChannel.send(JSON.stringify({ action: "voice_command", command: text }));
} else {
// Wire your existing JIYA & KILL AI text endpoint here
appendChat("ai", JIYA received text: "${text}" (Ready to connect to your Gemini text handler));
}
}
function appendChat(sender, text) {
const box = document.getElementById("chat-box");
const div = document.createElement("div");
div.className = msg ${sender};
div.innerText = text;
box.appendChild(div);
box.scrollTop = box.scrollHeight;
}
// --- 4. Device & Theme Management ---
async function registerNewDevice() {
const name = document.getElementById("new-device-name").value || "Windows PC";
const res = await api("/api/devices/register", "POST", { device_name: name });
document.getElementById("new-device-creds").innerText =
Save these in your Windows Agent:\nAGENT_DEVICE_ID=${res.device_id}\nAGENT_SECRET=${res.agent_secret};
loadDevices();
}
async function loadDevices() {
const list = await api("/api/devices/my");
const container = document.getElementById("device-list");
container.innerHTML = "Your Registered Devices" + list.map(d => <div style="border-top:1px solid var(--border_color); padding:10px 0; display:flex; justify-content:space-between; align-items:center;"> <div> <strong>${d.device_name}</strong> (${d.device_id}) — <span style="color:${d.is_online ? '#4ade80' : '#f87171'}">${d.is_online ? 'Online' : 'Offline'}</span> </div> <div> <button class="primary" onclick="enableUnattended('${d.device_id}')">Set Unattended Password</button> </div> </div>).join("");
}
async function enableUnattended(deviceId) {
const pw = prompt("Set a dedicated Unattended Access Password (min 6 chars):");
if (!pw) return;
await api("/api/devices/unattended", "POST", { device_id: deviceId, enabled: true, unattended_password: pw });
alert("Unattended access enabled for " + deviceId);
}
async function initThemes() {
themePresets = await api("/api/themes/presets");
const select = document.getElementById("theme-preset-select");
select.innerHTML = Object.keys(themePresets).map(name => <option value="${name}">${name}</option>).join("");
const controls = document.getElementById("theme-controls");
const colorKeys = ["bg_main", "bg_chat", "bg_sidebar", "bg_header", "bg_input", "msg_user", "msg_ai", "btn_bg", "accent", "text_main"];
controls.innerHTML = colorKeys.map(k => `
${k}
`).join("");
}
function applyPreset(name) {
if (themePresets[name]) applyThemeVars(themePresets[name]);
}
function applyThemeVars(themeObj) {
activeTheme = { ...themeObj };
for (const [k, v] of Object.entries(themeObj)) {
document.documentElement.style.setProperty(--${k}, v);
const picker = document.getElementById(theme-${k});
if (picker && v.startsWith("#")) picker.value = v;
}
}
function updateSingleVar(k, v) {
activeTheme[k] = v;
document.documentElement.style.setProperty(--${k}, v);
}
async function saveTheme() {
await api("/api/themes/save", "POST", { theme: activeTheme });
alert("Theme saved to your profile!");
}
