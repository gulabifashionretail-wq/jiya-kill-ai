import os
import uuid
import random
from datetime import datetime
from sqlalchemy import create_engine, Column, Integer, String, Boolean, DateTime, ForeignKey, Text
from sqlalchemy.orm import declarative_base, sessionmaker, relationship
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./jiya_platform.db")
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False} if "sqlite" in DATABASE_URL else {})
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

def generate_9_digit_id() -> str:
    return f"{random.randint(100, 999)}-{random.randint(100, 999)}-{random.randint(100, 999)}"

class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, index=True)
    personal_id = Column(String(15), unique=True, index=True, default=generate_9_digit_id)
    email = Column(String(255), unique=True, index=True, nullable=False)
    full_name = Column(String(100), nullable=False)
    hashed_password = Column(String(255), nullable=False)
    role = Column(String(20), default="user")  # 'user' or 'admin' - BOTH have full remote control
    theme_json = Column(Text, default="{}")
    token_version = Column(Integer, default=1)  # Increment to invalidate all old sessions
    failed_login_attempts = Column(Integer, default=0)
    locked_until = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    devices = relationship("Device", back_populates="owner")

class Device(Base):
    __tablename__ = "devices"
    id = Column(Integer, primary_key=True, index=True)
    device_id = Column(String(15), unique=True, index=True, default=generate_9_digit_id)
    device_name = Column(String(100), nullable=False)
    owner_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    agent_secret_hash = Column(String(255), nullable=False)
    unattended_enabled = Column(Boolean, default=False)
    unattended_password_hash = Column(String(255), nullable=True)
    permissions_json = Column(Text, default='{"view":true,"control":true,"clipboard":true,"file_transfer":true}')
    is_online = Column(Boolean, default=False)
    last_seen = Column(DateTime, default=datetime.utcnow)

    owner = relationship("User", back_populates="devices")

class PasswordResetToken(Base):
    __tablename__ = "password_reset_tokens"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    token_hash = Column(String(255), unique=True, index=True, nullable=False)
    expires_at = Column(DateTime, nullable=False)
    used = Column(Boolean, default=False)

class SessionAuditLog(Base):
    __tablename__ = "session_logs"
    id = Column(Integer, primary_key=True, index=True)
    session_uuid = Column(String(64), unique=True, default=lambda: str(uuid.uuid4()))
    initiator_user_id = Column(Integer, ForeignKey("users.id"))
    target_device_id = Column(String(15))
    access_type = Column(String(20))  # 'attended' or 'unattended'
    status = Column(String(20))       # 'pending', 'active', 'rejected', 'ended'
    started_at = Column(DateTime, default=datetime.utcnow)
    ended_at = Column(DateTime, nullable=True)

def init_db():
    Base.metadata.create_all(bind=engine)

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
