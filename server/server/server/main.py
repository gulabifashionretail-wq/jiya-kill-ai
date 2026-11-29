import os
import json
import secrets
from datetime import datetime, timedelta
from typing import Dict
from fastapi import FastAPI, Depends, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel, EmailStr
from sqlalchemy.orm import Session

from .database import init_db, get_db, User, Device, PasswordResetToken, SessionAuditLog
from .auth import hash_password, verify_password, hash_token, create_access_token, get_current_user
from .email_service import send_password_reset_email
from .themes import THEME_PRESETS

app = FastAPI(title="JIYA & KILL AI Remote Platform")
init_db()

# Active WebSocket registries
connected_agents: Dict[str, WebSocket] = {}   # device_id -> WebSocket
connected_clients: Dict[str, WebSocket] = {}  # personal_id -> WebSocket

# --- Pydantic Schemas ---
class RegisterReq(BaseModel):
    email: EmailStr
    full_name: str
    password: str

class LoginReq(BaseModel):
    email: EmailStr
    password: str

class ForgotPassReq(BaseModel):
    email: EmailStr

class ResetPassReq(BaseModel):
    token: str
    new_password: str

class RegisterDeviceReq(BaseModel):
    device_name: str

class UnattendedConfigReq(BaseModel):
    device_id: str
    enabled: bool
    unattended_password: str | None = None

class ThemeSaveReq(BaseModel):
    theme: dict

# --- Auth Endpoints (Open to ALL users, zero Owner-only restrictions) ---
@app.post("/api/auth/register")
def register(req: RegisterReq, db: Session = Depends(get_db)):
    if db.query(User).filter(User.email == req.email).first():
        raise HTTPException(status_code=400, detail="Email already registered")
    user = User(
        email=req.email,
        full_name=req.full_name,
        hashed_password=hash_password(req.password),
        theme_json=json.dumps(THEME_PRESETS["Dark"])
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return {
        "access_token": create_access_token(user),
        "personal_id": user.personal_id,
        "full_name": user.full_name
    }

@app.post("/api/auth/login")
def login(req: LoginReq, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == req.email).first()
    if not user:
        raise HTTPException(status_code=401, detail="Invalid credentials")

    if user.locked_until and user.locked_until > datetime.utcnow():
        raise HTTPException(status_code=429, detail="Account temporarily locked due to failed attempts. Try again later.")

    if not verify_password(req.password, user.hashed_password):
        user.failed_login_attempts += 1
        if user.failed_login_attempts >= 5:
            user.locked_until = datetime.utcnow() + timedelta(minutes=15)
        db.commit()
        raise HTTPException(status_code=401, detail="Invalid credentials")

    user.failed_login_attempts = 0
    user.locked_until = None
    db.commit()

    return {
        "access_token": create_access_token(user),
        "personal_id": user.personal_id,
        "full_name": user.full_name,
        "theme": json.loads(user.theme_json or "{}")
    }

@app.post("/api/auth/logout-all")
def logout_all_sessions(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    current_user.token_version += 1
    db.commit()
    return {"status": "All active sessions revoked"}

@app.post("/api/auth/forgot-password")
def forgot_password(req: ForgotPassReq, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == req.email).first()
    if user:
        raw_code = secrets.token_urlsafe(24)
        reset_entry = PasswordResetToken(
            user_id=user.id,
            token_hash=hash_token(raw_code),
            expires_at=datetime.utcnow() + timedelta(minutes=15)
        )
        db.add(reset_entry)
        db.commit()
        send_password_reset_email(user.email, raw_code)
    # Generic message prevents email enumeration
    return {"message": "If that email is registered, a password reset code has been sent."}

@app.post("/api/auth/reset-password")
def reset_password(req: ResetPassReq, db: Session = Depends(get_db)):
    hashed = hash_token(req.token)
    entry = db.query(PasswordResetToken).filter(
        PasswordResetToken.token_hash == hashed,
        PasswordResetToken.used == False,
        PasswordResetToken.expires_at > datetime.utcnow()
    ).first()

    if not entry:
        raise HTTPException(status_code=400, detail="Invalid or expired reset code")

    user = db.query(User).filter(User.id == entry.user_id).first()
    user.hashed_password = hash_password(req.new_password)
    user.token_version += 1  # Invalidate all existing sessions immediately
    entry.used = True
    db.commit()
    return {"message": "Password updated successfully. Please log in again."}

# --- Device & Unattended Access Management (Available to Every Registered User) ---
@app.post("/api/devices/register")
def register_device(req: RegisterDeviceReq, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    raw_secret = secrets.token_urlsafe(32)
    device = Device(
        device_name=req.device_name,
        owner_id=current_user.id,
        agent_secret_hash=hash_password(raw_secret)
    )
    db.add(device)
    db.commit()
    db.refresh(device)
    return {
        "device_id": device.device_id,
        "agent_secret": raw_secret,  # Save this in the Windows Agent config once
        "device_name": device.device_name
    }

@app.get("/api/devices/my")
def list_my_devices(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    devices = db.query(Device).filter(Device.owner_id == current_user.id).all()
    return [
        {
            "device_id": d.device_id,
            "device_name": d.device_name,
            "is_online": d.device_id in connected_agents,
            "unattended_enabled": d.unattended_enabled,
            "last_seen": d.last_seen.isoformat()
        }
        for d in devices
    ]

@app.post("/api/devices/unattended")
def configure_unattended(req: UnattendedConfigReq, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    device = db.query(Device).filter(Device.device_id == req.device_id, Device.owner_id == current_user.id).first()
    if not device:
        raise HTTPException(status_code=404, detail="Device not found in your account")

    device.unattended_enabled = req.enabled
    if req.enabled:
        if not req.unattended_password or len(req.unattended_password) < 6:
            raise HTTPException(status_code=400, detail="Unattended password must be at least 6 characters")
        device.unattended_password_hash = hash_password(req.unattended_password)
    else:
        device.unattended_password_hash = None
    db.commit()
    return {"status": "Updated", "unattended_enabled": device.unattended_enabled}

@app.get("/api/sessions/history")
def session_history(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    logs = db.query(SessionAuditLog).filter(SessionAuditLog.initiator_user_id == current_user.id).order_by(SessionAuditLog.started_at.desc()).limit(25).all()
    return logs

# --- Theme Endpoints ---
@app.get("/api/themes/presets")
def get_theme_presets():
    return THEME_PRESETS

@app.post("/api/themes/save")
def save_user_theme(req: ThemeSaveReq, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    current_user.theme_json = json.dumps(req.theme)
    db.commit()
    return {"status": "Theme saved"}

@app.get("/api/webrtc/ice-servers")
def get_ice_servers(current_user: User = Depends(get_current_user)):
    servers = [{"urls": os.getenv("STUN_URL", "stun:://google.com")}]
    turn_url = os.getenv("TURN_URL")
    if turn_url and "your-turn-server" not in turn_url:
        servers.append({
            "urls": turn_url,
            "username": os.getenv("TURN_USERNAME", ""),
            "credential": os.getenv("TURN_CREDENTIAL", "")
        })
    return {"iceServers": servers}

# --- WebSocket Signaling for Windows Agents & Remote Clients ---
@app.websocket("/ws/agent/{device_id}")
async def agent_ws(websocket: WebSocket, device_id: str, secret: str, db: Session = Depends(get_db)):
    device = db.query(Device).filter(Device.device_id == device_id).first()
    if not device or not verify_password(secret, device.agent_secret_hash):
        await websocket.close(code=1008)
        return

    await websocket.accept()
    connected_agents[device_id] = websocket
    device.is_online = True
    device.last_seen = datetime.utcnow()
    db.commit()

    try:
        while True:
            raw = await websocket.receive_text()
            msg = json.loads(raw)
            target_client_id = msg.get("target_client_id")
            if target_client_id and target_client_id in connected_clients:
                await connected_clients[target_client_id].send_text(json.dumps(msg))
    except WebSocketDisconnect:
        connected_agents.pop(device_id, None)
        device.is_online = False
        device.last_seen = datetime.utcnow()
        db.commit()

@app.websocket("/ws/client/{personal_id}")
async def client_ws(websocket: WebSocket, personal_id: str, db: Session = Depends(get_db)):
    await websocket.accept()
    connected_clients[personal_id] = websocket
    try:
        while True:
            raw = await websocket.receive_text()
            msg = json.loads(raw)
            target_device_id = msg.get("target_device_id")

            if target_device_id not in connected_agents:
                await websocket.send_text(json.dumps({"type": "error", "message": "Target device is offline"}))
                continue

            # Check unattended credentials if connecting in unattended mode
            if msg.get("type") == "connect_request":
                device = db.query(Device).filter(Device.device_id == target_device_id).first()
