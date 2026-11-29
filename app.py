import asyncio
import hashlib
import hmac
import json
import os
import random
import secrets
import smtplib
import time
from email.message import EmailMessage
from typing import Dict, Optional
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

load_dotenv()

app = FastAPI(title="JIYA & KILL AI — Signaling, Auth & Relay Server")
DB_PATH = os.path.join(os.path.dirname(__file__), "platform_db.json")

# In-memory active WebSocket registries & rate-limit trackers
AGENT_SOCKETS: Dict[str, WebSocket] = {}
CLIENT_SOCKETS: Dict[str, WebSocket] = {}
PENDING_CONSENT: Dict[str, asyncio.Future] = {}
ACTIVE_SESSIONS: Dict[str, dict] = {}
LOGIN_ATTEMPTS: Dict[str, list] = {}
RESET_CODES: Dict[str, dict] = {}


def load_db() -> dict:
    if os.path.exists(DB_PATH):
        try:
            with open(DB_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"users": {}, "devices": {}, "sessions_log": []}


def save_db(db: dict):
    with open(DB_PATH, "w", encoding="utf-8") as f:
        json.dump(db, f, indent=2, ensure_ascii=False)


def hash_secret(secret_val: str, salt: Optional[str] = None) -> str:
    salt = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", secret_val.strip().encode("utf-8"), salt.encode("utf-8"), 120000)
    return f"{salt}${dk.hex()}"


def verify_secret(secret_val: str, stored: str) -> bool:
    if not stored or "$" not in stored:
        return False
    salt, digest = stored.split("$", 1)
    check = hash_secret(secret_val, salt).split("$", 1)[1]
    return hmac.compare_digest(check, digest)


def generate_personal_id(db: dict) -> str:
    while True:
        pid = f"JK-{random.randint(100, 999)}-{random.randint(100, 999)}"
        if not any(u.get("personal_id") == pid for u in db["users"].values()):
            return pid


def generate_device_id(db: dict) -> str:
    while True:
        did = f"{random.randint(100, 999)} {random.randint(100, 999)} {random.randint(100, 999)}"
        if did not in db["devices"]:
            return did


def check_rate_limit(identifier: str, limit: int = 5, window_sec: int = 300):
    now = time.time()
    attempts = [t for t in LOGIN_ATTEMPTS.get(identifier, []) if now - t < window_sec]
    LOGIN_ATTEMPTS[identifier] = attempts
    if len(attempts) >= limit:
        raise HTTPException(status_code=429, detail="Bahut zyada failed attempts. 5 minute baad try karein.")


def record_failure(identifier: str):
    LOGIN_ATTEMPTS.setdefault(identifier, []).append(time.time())


def send_reset_email(to_email: str, code: str):
    host = os.getenv("SMTP_HOST", "")
    port = int(os.getenv("SMTP_PORT", "587"))
    user = os.getenv("SMTP_USER", "")
    pwd = os.getenv("SMTP_PASS", "")
    if not (host and user and pwd):
        print(f"[DEV MODE] Password Reset Code for {to_email}: {code}")
        return
    msg = EmailMessage()
    msg["Subject"] = "JIYA & KILL AI — Password Reset Verification Code"
    msg["From"] = user
    msg["To"] = to_email
    msg.set_content(
        f"Namaste,\n\nAapka JIYA & KILL AI password reset code hai: {code}\n"
        f"Yeh code 10 minute tak valid hai. Agar aapne request nahi ki, toh is email ko ignore karein."
    )
    with smtplib.SMTP(host, port, timeout=15) as server:
        server.starttls()
        server.login(user, pwd)
        server.send_message(msg)


# ---------------- PYDANTIC SCHEMAS ----------------
class RegisterReq(BaseModel):
    name: str
    email: str
    password: str


class LoginReq(BaseModel):
    email: str
    password: str


class ForgotReq(BaseModel):
    email: str


class ResetConfirmReq(BaseModel):
    email: str
    code: str
    new_password: str


class DeviceRegisterReq(BaseModel):
    owner_personal_id: str
    device_name: str
    os_info: str
    existing_device_id: Optional[str] = None


class UnattendedConfigReq(BaseModel):
    session_token: str
    device_id: str
    enabled: bool
    unattended_password: Optional[str] = None
    allow_file_transfer: bool = True
    allow_input: bool = True


class ConnectRequest(BaseModel):
    session_token: str
    target_device_id: str
    unattended_password: Optional[str] = None


def get_user_by_token(db: dict, token: str) -> tuple[str, dict]:
    for email, u in db["users"].items():
        if token and token in u.get("active_tokens", []):
            return email, u
    raise HTTPException(status_code=401, detail="Invalid ya expired session. Dobara login karein.")


# ---------------- AUTH ENDPOINTS ----------------
@app.post("/api/auth/register")
def register_user(req: RegisterReq):
    db = load_db()
    email = req.email.strip().lower()
    if len(req.password.strip()) < 6:
        raise HTTPException(status_code=400, detail="Password kam se kam 6 characters ka hona chahiye.")
    if email in db["users"]:
        raise HTTPException(status_code=400, detail="Yeh email pehle se registered hai.")

    pid = generate_personal_id(db)
    token = secrets.token_hex(24)
    db["users"][email] = {
        "name": req.name.strip(),
        "email": email,
        "personal_id": pid,
        "password_hash": hash_secret(req.password),
        "role": "customer",  # Every registered customer gets full Remote Desktop access
        "active_tokens": [token],
        "theme_prefs": {},
        "chats": {"JIYA": [], "KILL": []},
    }
    save_db(db)
    return {
        "session_token": token,
        "personal_id": pid,
        "name": req.name.strip(),
        "email": email,
        "role": "customer",
    }


@app.post("/api/auth/login")
def login_user(req: LoginReq):
    email = req.email.strip().lower()
    check_rate_limit(f"login:{email}")
    db = load_db()
    u = db["users"].get(email)
    if not u or not verify_secret(req.password, u.get("password_hash", "")):
        record_failure(f"login:{email}")
        raise HTTPException(status_code=401, detail="Galat email ya password.")

    token = secrets.token_hex(24)
    u.setdefault("active_tokens", []).append(token)
    u["active_tokens"] = u["active_tokens"][-5:]
    save_db(db)
    return {
        "session_token": token,
        "personal_id": u["personal_id"],
        "name": u["name"],
        "email": email,
        "role": u.get("role", "customer"),
    }


@app.post("/api/auth/logout")
def logout_user(payload: dict):
    db = load_db()
    token = payload.get("session_token", "")
    for u in db["users"].values():
        if token in u.get("active_tokens", []):
            u["active_tokens"].remove(token)
    save_db(db)
    return {"status": "logged_out"}


@app.post("/api/auth/forgot-password")
def forgot_password(req: ForgotReq):
    email = req.email.strip().lower()
    db = load_db()
    # Security: Do NOT reveal whether email exists
    if email in db["users"]:
        code = f"{random.randint(100000, 999999)}"
        RESET_CODES[email] = {"code_hash": hash_secret(code), "expires": time.time() + 600}
        try:
            send_reset_email(email, code)
        except Exception as e:
            print("SMTP error:", e)
    return {"message": "Agar yeh email registered hai, toh verification code bhej diya gaya hai."}


@app.post("/api/auth/reset-password")
def reset_password(req: ResetConfirmReq):
    email = req.email.strip().lower()
    check_rate_limit(f"reset:{email}")
    rec = RESET_CODES.get(email)
    if not rec or time.time() > rec["expires"] or not verify_secret(req.code, rec["code_hash"]):
        record_failure(f"reset:{email}")
        raise HTTPException(status_code=400, detail="Invalid ya expired verification code.")
    if len(req.new_password.strip()) < 6:
        raise HTTPException(status_code=400, detail="Naya password kam se kam 6 characters ka rakhein.")

    db = load_db()
    if email not in db["users"]:
        raise HTTPException(status_code=400, detail="Invalid request.")
    db["users"][email]["password_hash"] = hash_secret(req.new_password)
    db["users"][email]["active_tokens"] = []  # Invalidate all old sessions
    del RESET_CODES[email]
    save_db(db)
    return {"message": "Password safaltapoorvak badal diya gaya hai. Kripya naye password se login karein."}


# ---------------- DEVICE & REMOTE SESSION ENDPOINTS ----------------
@app.post("/api/devices/register")
def register_agent_device(req: DeviceRegisterReq):
    db = load_db()
    owner_exists = any(u.get("personal_id") == req.owner_personal_id.strip() for u in db["users"].values())
    if not owner_exists:
        raise HTTPException(status_code=404, detail="Personal ID nahi mili. Pehle JIYA & KILL AI web app par register karein.")

    clean_existing = " ".join(req.existing_device_id.split()) if req.existing_device_id else ""
    if clean_existing and clean_existing in db["devices"]:
        dev = db["devices"][clean_existing]
        dev["owner_personal_id"] = req.owner_personal_id.strip()
        dev["device_name"] = req.device_name
        dev["os_info"] = req.os_info
        save_db(db)
        return {"device_id": clean_existing, "agent_secret": dev["agent_secret"]}

    did = generate_device_id(db)
    agent_secret = secrets.token_hex(24)
    db["devices"][did] = {
        "device_id": did,
        "owner_personal_id": req.owner_personal_id.strip(),
        "device_name": req.device_name,
        "os_info": req.os_info,
        "agent_secret": agent_secret,
        "unattended_enabled": False,
        "unattended_hash": "",
        "permissions": {"allow_file_transfer": True, "allow_input": True},
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    save_db(db)
    return {"device_id": did, "agent_secret": agent_secret}


@app.get("/api/dashboard")
def get_dashboard(session_token: str):
    db = load_db()
    _, u = get_user_by_token(db, session_token)
    pid = u["personal_id"]
    my_devices = []
    for did, d in db["devices"].items():
        if d.get("owner_personal_id") == pid:
Use code with caution.
my_devices.append({
"device_id": did,
"device_name": d["device_name"],
"os_info": d["os_info"],
"online": did in AGENT_SOCKETS,
"unattended_enabled": d.get("unattended_enabled", False),
"permissions": d.get("permissions", {}),
})
my_logs = [
log for log in db.get("sessions_log", [])
if log.get("requester_pid") == pid or log.get("target_owner_pid") == pid
][-25:]
return {"user": {"name": u["name"], "personal_id": pid, "email": u["email"]}, "devices": my_devices, "history": my_logs}
@app.post("/api/devices/unattended")
def configure_unattended(req: UnattendedConfigReq):
db = load_db()
_, u = get_user_by_token(db, req.session_token)
did = " ".join(req.device_id.split())
dev = db["devices"].get(did)
if not dev or dev.get("owner_personal_id") != u["personal_id"]:
raise HTTPException(status_code=403, detail="Sirf device owner hi unattended settings badal sakta hai.")
dev["unattended_enabled"] = req.enabled
dev["permissions"] = {"allow_file_transfer": req.allow_file_transfer, "allow_input": req.allow_input}
if req.enabled and req.unattended_password:
if len(req.unattended_password.strip()) < 6:
raise HTTPException(status_code=400, detail="Unattended password kam se kam 6 characters ka rakhein.")
dev["unattended_hash"] = hash_secret(req.unattended_password)
elif not req.enabled:
dev["unattended_hash"] = ""
save_db(db)
return {"message": f"Device {did} unattended access {'enabled' if req.enabled else 'disabled'}."}
@app.post("/api/session/request")
async def request_remote_session(req: ConnectRequest):
db = load_db()
_, requester = get_user_by_token(db, req.session_token)
did = " ".join(req.target_device_id.split())
check_rate_limit(f"connect:{requester['personal_id']}:{did}", limit=8, window_sec=180)
dev = db["devices"].get(did)
if not dev:
raise HTTPException(status_code=404, detail="Target Device ID galat hai ya registered nahi hai.")
agent_ws = AGENT_SOCKETS.get(did)
if not agent_ws:
raise HTTPException(status_code=503, detail="Target PC Agent abhi offline hai.")
authorized = False
auth_mode = "attended_consent"
# Option A: Unattended password check
if req.unattended_password:
if dev.get("unattended_enabled") and verify_secret(req.unattended_password, dev.get("unattended_hash", "")):
authorized = True
auth_mode = "unattended"
else:
record_failure(f"connect:{requester['personal_id']}:{did}")
raise HTTPException(status_code=401, detail="Unattended access password galat hai ya disabled hai.")
# Option B: Interactive Target PC Approval Popup (AnyDesk style)
if not authorized:
req_id = secrets.token_hex(12)
loop = asyncio.get_running_loop()
fut = loop.create_future()
PENDING_CONSENT[req_id] = fut
await agent_ws.send_json({
"type": "connection_request",
"request_id": req_id,
"requester_name": requester["name"],
"requester_pid": requester["personal_id"],
})
try:
approved = await asyncio.wait_for(fut, timeout=35.0)
except asyncio.TimeoutError:
PENDING_CONSENT.pop(req_id, None)
raise HTTPException(status_code=408, detail="Target PC user ne request accept nahi ki (Timeout).")
if not approved:
raise HTTPException(status_code=403, detail="Target PC user ne connection request reject kar di.")
remote_session_id = secrets.token_hex(16)
ACTIVE_SESSIONS[remote_session_id] = {
"session_id": remote_session_id,
"device_id": did,
"requester_pid": requester["personal_id"],
"permissions": dev.get("permissions", {"allow_file_transfer": True, "allow_input": True}),
}
db.setdefault("sessions_log", []).append({
"session_id": remote_session_id,
"device_id": did,
"device_name": dev["device_name"],
"requester_name": requester["name"],
"requester_pid": requester["personal_id"],
"target_owner_pid": dev["owner_personal_id"],
"mode": auth_mode,
"started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
})
save_db(db)
return {
"remote_session_id": remote_session_id,
"device_id": did,
"device_name": dev["device_name"],
"os_info": dev["os_info"],
"permissions": dev.get("permissions", {}),
}
@app.post("/api/session/revoke")
async def revoke_session(payload: dict):
sid = payload.get("remote_session_id", "")
sess = ACTIVE_SESSIONS.pop(sid, None)
if sess:
ws_c = CLIENT_SOCKETS.pop(sid, None)
if ws_c:
await ws_c.close()
agent_ws = AGENT_SOCKETS.get(sess["device_id"])
if agent_ws:
await agent_ws.send_json({"type": "session_closed", "session_id": sid})
return {"status": "revoked"}

---------------- WEBSOCKET RELAY (PC <-> SERVER <-> CLIENT/MOBILE) ----------------

@app.websocket("/ws/agent/{device_id}/{agent_secret}")
async def agent_ws_endpoint(websocket: WebSocket, device_id: str, agent_secret: str):
did = " ".join(device_id.split())
db = load_db()
dev = db["devices"].get(did)
if not dev or not hmac.compare_digest(dev.get("agent_secret", ""), agent_secret):
await websocket.close(code=4003)
return
await websocket.accept()
AGENT_SOCKETS[did] = websocket
try:
while True:
raw = await websocket.receive_text()
msg = json.loads(raw)
mtype = msg.get("type")
if mtype == "consent_response":
fut = PENDING_CONSENT.pop(msg.get("request_id", ""), None)
if fut and not fut.done():
fut.set_result(bool(msg.get("accepted")))
elif mtype == "emergency_stop":
for sid, sdata in list(ACTIVE_SESSIONS.items()):
if sdata["device_id"] == did:
ACTIVE_SESSIONS.pop(sid, None)
cws = CLIENT_SOCKETS.pop(sid, None)
if cws:
await cws.send_json({"type": "emergency_stop"})
await cws.close()
else:
sid = msg.get("session_id")
cws = CLIENT_SOCKETS.get(sid)
if cws:
await cws.send_text(raw)
except WebSocketDisconnect:
pass
finally:
AGENT_SOCKETS.pop(did, None)
@app.websocket("/ws/client/{remote_session_id}")
async def client_ws_endpoint(websocket: WebSocket, remote_session_id: str):
sess = ACTIVE_SESSIONS.get(remote_session_id)
if not sess:
await websocket.close(code=4001)
return
agent_ws = AGENT_SOCKETS.get(sess["device_id"])
if not agent_ws:
await websocket.close(code=4004)
return
await websocket.accept()
CLIENT_SOCKETS[remote_session_id] = websocket
await agent_ws.send_json({
"type": "session_started",
"session_id": remote_session_id,
"permissions": sess["permissions"],
})
try:
while True:
raw = await websocket.receive_text()
msg = json.loads(raw)
msg["session_id"] = remote_session_id
# Enforce device permissions at relay layer
if msg.get("type") in ("mouse", "keyboard", "hotkey", "scroll", "clipboard_set", "open_app") and not sess["permissions"].get("allow_input", True):
continue
if msg.get("type") == "file_upload" and not sess["permissions"].get("allow_file_transfer", True):
continue
await agent_ws.send_text(json.dumps(msg))
except WebSocketDisconnect:
pass
finally:
CLIENT_SOCKETS.pop(remote_session_id, None)
ACTIVE_SESSIONS.pop(remote_session_id, None)
if sess["device_id"] in AGENT_SOCKETS:
await AGENT_SOCKETS[sess["device_id"]].send_json({"type": "session_closed", "session_id": remote_session_id})

---

### 4. Windows Remote Agent (`agent/pc_agent.py`)

Yeh file aapke Windows 10/11 PC par chalegi. Isme built-in Tkinter GUI hai jisse beginner bhi bina command-line confusion ke apna **Personal ID** daal kar **9-digit Device ID** generate kar sakta hai, incoming connection ko **Accept/Reject** kar sakta hai, aur **Emergency Stop** daba sakta hai.

```python
import asyncio
import base64
import io
import json
import os
import platform
import socket
import subprocess
import threading
import tkinter as tk
from tkinter import messagebox
import mss
import pyautogui
import pyperclip
import websockets
from dotenv import load_dotenv
from PIL import Image
import requests

load_dotenv()
pyautogui.FAILSAFE = True

CONFIG_FILE = os.path.join(os.path.dirname(__file__), "agent_identity.json")
TRANSFER_DIR = os.path.join(os.path.expanduser("~"), "Downloads", "JIYA_Remote_Files")
os.makedirs(TRANSFER_DIR, exist_ok=True)


def load_agent_config() -> dict:
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {
        "relay_http": os.getenv("RELAY_HTTP_URL", "http://127.0.0.1:8000"),
        "relay_ws": os.getenv("RELAY_WS_URL", "ws://127.0.0.1:8000"),
        "owner_personal_id": "",
        "device_id": "",
        "agent_secret": "",
    }


def save_agent_config(cfg: dict):
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)


class WindowsRemoteAgent:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("JIYA & KILL AI — Windows Remote Agent")
        self.root.geometry("460x390")
        self.root.configure(bg="#0f172a")

        self.cfg = load_agent_config()
        self.ws = None
        self.loop = None
        self.active_sessions = set()
        self.running = False
        self.monitor_index = 1
        self.quality = 55
        self.scale = 0.65

        self._build_ui()
        if self.cfg.get("device_id") and self.cfg.get("agent_secret"):
            self.start_background_worker()

    def _build_ui(self):
        tk.Label(self.root, text="🖥️ JIYA & KILL Windows Remote Agent", font=("Segoe UI", 14, "bold"), bg="#0f172a", fg="#f8fafc").pack(pady=(14, 4))
        self.lbl_status = tk.Label(self.root, text="⚪ Status: Disconnected", font=("Segoe UI", 10), bg="#0f172a", fg="#94a3b8")
        self.lbl_status.pack(pady=2)

        card = tk.Frame(self.root, bg="#1e293b", padx=16, pady=12)
        card.pack(fill="x", padx=20, pady=10)

        tk.Label(card, text="Your Device ID (Share with authorized users):", bg="#1e293b", fg="#cbd5e1", font=("Segoe UI", 9)).pack(anchor="w")
        self.var_did = tk.StringVar(value=self.cfg.get("device_id") or "Not Registered")
        tk.Entry(card, textvariable=self.var_did, font=("Consolas", 16, "bold"), fg="#38bdf8", bg="#0f172a", bd=0, state="readonly").pack(fill="x", pady=(2, 10))

        tk.Label(card, text="Owner Personal ID (from Web Dashboard):", bg="#1e293b", fg="#cbd5e1", font=("Segoe UI", 9)).pack(anchor="w")
        self.ent_pid = tk.Entry(card, font=("Segoe UI", 11), bg="#0f172a", fg="#ffffff", insertbackground="#ffffff")
        self.ent_pid.insert(0, self.cfg.get("owner_personal_id", ""))
        self.ent_pid.pack(fill="x", pady=(2, 8))

        tk.Label(card, text="Relay Server URL:", bg="#1e293b", fg="#cbd5e1", font=("Segoe UI", 9)).pack(anchor="w")
        self.ent_url = tk.Entry(card, font=("Segoe UI", 10), bg="#0f172a", fg="#ffffff", insertbackground="#ffffff")
        self.ent_url.insert(0, self.cfg.get("relay_http", "http://127.0.0.1:8000"))
        self.ent_url.pack(fill="x", pady=(2, 8))

        btn_frame = tk.Frame(self.root, bg="#0f172a")
        btn_frame.pack(fill="x", padx=20, pady=6)

        tk.Button(btn_frame, text="🔗 Register & Connect Agent", command=self.register_and_connect, bg="#ec4899", fg="white", font=("Segoe UI", 10, "bold"), relief="flat", padx=12, pady=7).pack(side="left", expand=True, fill="x", padx=(0, 5))
        tk.Button(btn_frame, text="🛑 EMERGENCY STOP", command=self.trigger_emergency_stop, bg="#dc2626", fg="white", font=("Segoe UI", 10, "bold"), relief="flat", padx=12, pady=7).pack(side="right", expand=True, fill="x", padx=(5, 0))

    def register_and_connect(self):
        pid = self.ent_pid.get().strip()
        http_url = self.ent_url.get().strip().rstrip("/")
        if not pid:
            messagebox.showerror("Missing Personal ID", "Apna Personal ID (e.g. JK-123-456) enter karein.")
            return
        ws_url = http_url.replace("https://", "wss://").replace("http://", "ws://")
        try:
            r = requests.post(
                f"{http_url}/api/devices/register",
                json={
                    "owner_personal_id": pid,
                    "device_name": socket.gethostname(),
                    "os_info": f"{platform.system()} {platform.release()}",
                    "existing_device_id": self.cfg.get("device_id", ""),
                },
                timeout=12,
            )
            r.raise_for_status()
            data = r.json()
            self.cfg.update({
                "relay_http": http_url,
                "relay_ws": ws_url,
                "owner_personal_id": pid,
                "device_id": data["device_id"],
                "agent_secret": data["agent_secret"],
            })
            save_agent_config(self.cfg)
            self.var_did.set(data["device_id"])
            if not self.running:
                self.start_background_worker()
            messagebox.showinfo("Registered", f"PC Registered!\nDevice ID: {data['device_id']}")
        except Exception as e:
            messagebox.showerror("Registration Failed", str(e))

    def trigger_emergency_stop(self):
        self.active_sessions.clear()
        if self.ws and self.loop:
            asyncio.run_coroutine_threadsafe(self.ws.send(json.dumps({"type": "emergency_stop"})), self.loop)
        self.lbl_status.config(text="🛑 EMERGENCY STOP: All sessions terminated!", fg="#f87171")

    def start_background_worker(self):
        self.running = True
        threading.Thread(target=self._run_async_loop, daemon=True).start()

    def _run_async_loop(self):
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        self.loop.run_until_complete(self._ws_lifecycle())

    async def _ws_lifecycle(self):
        while self.running:
            did = self.cfg.get("device_id", "")
            sec = self.cfg.get("agent_secret", "")
            ws_base = self.cfg.get("relay_ws", "ws://127.0.0.1:8000")
            uri = f"{ws_base}/ws/agent/{did.replace(' ', '%20')}/{sec}"
            try:
                async with websockets.connect(uri, max_size=15 * 1024 * 1024) as ws:
                    self.ws = ws
                    self.root.after(0, lambda: self.lbl_status.config(text="🟢 Online & Ready for Connections", fg="#4ade80"))
                    stream_task = asyncio.create_task(self._screen_streamer())
                    try:
                        async for raw in ws:
                            await self._handle_command(json.loads(raw))
                    finally:
                        stream_task.cancel()
            except Exception:
                self.ws = None
                self.active_sessions.clear()
                self.root.after(0, lambda: self.lbl_status.config(text="🟡 Reconnecting to Relay Server...", fg="#fbbf24"))
                await asyncio.sleep(3)

    async def _screen_streamer(self):
        with mss.mss() as sct:
            while True:
                if self.ws and self.active_sessions:
                    try:
                        mons = sct.monitors
                        idx = self.monitor_index if 1 <= self.monitor_index < len(mons) else 1
                        mon = mons[idx]
                        raw_img = sct.grab(mon)
                        img = Image.frombytes("RGB", raw_img.size, raw_img.bgra, "raw", "BGRX")
                        new_w = max(480, int(img.width * self.scale))
                        new_h = max(270, int(img.height * self.scale))
                        img = img.resize((new_w, new_h), Image.Resampling.BILINEAR)
                        buf = io.BytesIO()
                        img.save(buf, format="JPEG", quality=self.quality, optimize=True)
                        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
                        for sid in list(self.active_sessions):
                            await self.ws.send(json.dumps({
                                "type": "frame",
                                "session_id": sid,
                                "image_b64": b64,
                                "screen_w": mon["width"],
                                "screen_h": mon["height"],
                                "monitors": len(mons) - 1,
                                "ts": asyncio.get_event_loop().time(),
                            }))
                    except Exception:
                        pass
                await asyncio.sleep(0.14)  # ~7 FPS smooth relay stream

    async def _handle_command(self, msg: dict):
        mtype = msg.get("type")
        if mtype == "connection_request":
            req_id = msg["request_id"]
            rname = msg.get("requester_name", "User")
            rpid = msg.get("requester_pid", "Unknown")

            def ask_user():
                ans = messagebox.askyesno(
                    "Incoming Remote Connection",
                    f"{rname} ({rpid}) aapke PC se connect karna chahte hain.\n\nKya aap permission dete hain?",
                )
                if self.ws and self.loop:
                    asyncio.run_coroutine_threadsafe(
                        self.ws.send(json.dumps({"type": "consent_response", "request_id": req_id, "accepted": ans})),
                        self.loop,
                    )
self.root.after(0, ask_user)
elif mtype == "session_started":
sid = msg["session_id"]
self.active_sessions.add(sid)
self.root.after(0, lambda: self.lbl_status.config(text=f"🔵 Active Remote Session ({len(self.active_sessions)})", fg="#38bdf8"))
elif mtype == "session_closed":
self.active_sessions.discard(msg.get("session_id"))
if not self.active_sessions:
self.root.after(0, lambda: self.lbl_status.config(text="🟢 Online & Ready for Connections", fg="#4ade80"))
elif mtype == "ping":
if self.ws:
await self.ws.send(json.dumps({"type": "pong", "session_id": msg.get("session_id"), "t0": msg.get("t0")}))
elif mtype == "stream_settings":
self.monitor_index = int(msg.get("monitor", 1))
self.quality = max(25, min(90, int(msg.get("quality", 55))))
self.scale = max(0.35, min(1.0, float(msg.get("scale", 0.65))))
elif mtype == "mouse":
sw, sh = pyautogui.size()
x = int(float(msg["nx"]) * sw)
y = int(float(msg["ny"]) * sh)
action = msg.get("action", "click")
if action == "move":
pyautogui.moveTo(x, y)
elif action == "click":
pyautogui.click(x, y, button=msg.get("button", "left"))
elif action == "double_click":
pyautogui.doubleClick(x, y)
elif mtype == "scroll":
pyautogui.scroll(int(msg.get("amount", -400)))
elif mtype == "keyboard":
if msg.get("text"):
pyautogui.write(msg["text"], interval=0.015)
elif msg.get("key"):
pyautogui.press(msg["key"])
