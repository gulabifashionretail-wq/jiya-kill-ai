import base64
import hashlib
import hmac
import secrets
import json
import os
import re
import socket
from datetime import datetime
import requests
import streamlit as st
import streamlit.components.v1 as components

try:
    from google import genai
    from google.genai import types
except ImportError:
    genai = None
    types = None

APP_NAME = "JIYA & KILL AI"
# Resolve assets relative to this Python file, not the terminal working directory.
APP_DIR = os.path.dirname(os.path.abspath(__file__))
_logo_candidate = os.path.join(APP_DIR, "logo.png")
LOGO_PATH = _logo_candidate if os.path.isfile(_logo_candidate) else None

st.set_page_config(
    page_title=APP_NAME,
    page_icon=LOGO_PATH if LOGO_PATH else "💗",
    layout="wide",
    initial_sidebar_state="collapsed",
)

_app_users_file = os.path.join(APP_DIR, "jiya_users_db.json")
_legacy_users_file = os.path.abspath("jiya_users_db.json")
# Preserve an existing database from the previous working-directory-based setup.
USERS_FILE = _app_users_file if os.path.exists(_app_users_file) else _legacy_users_file
LIVE_URL = "https://jiya-kill-ai-hkrxsa5umbqt6s8fnxlbv6.streamlit.app/"
OWNER_NAME = "ASHISH SINGH RATHORE"


def get_secret(key_name, default=""):
    val = os.getenv(key_name, "")
    if val:
        return str(val).strip()
    try:
        if key_name in st.secrets:
            return str(st.secrets[key_name]).strip()
    except Exception:
        pass
    return default


def img_to_data_uri(path):
    if not path or not os.path.exists(path):
        return ""
    try:
        ext = os.path.splitext(path)[1].lower().lstrip(".") or "png"
        if ext == "jpg":
            ext = "jpeg"
        with open(path, "rb") as f:
            b64 = base64.b64encode(f.read()).decode("utf-8")
        return f"data:image/{ext};base64,{b64}"
    except Exception:
        return ""


def hash_pin(pin_str):
    """New PIN hashes use PBKDF2; legacy SHA-256 hashes are upgraded on login."""
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", str(pin_str).strip().encode("utf-8"), salt, 240_000)
    return "pbkdf2$" + salt.hex() + "$" + digest.hex()


def verify_pin(pin_str, stored_hash):
    stored_hash = str(stored_hash or "")
    if stored_hash.startswith("pbkdf2$"):
        try:
            _, salt_hex, digest_hex = stored_hash.split("$", 2)
            actual = hashlib.pbkdf2_hmac("sha256", str(pin_str).strip().encode("utf-8"), bytes.fromhex(salt_hex), 240_000).hex()
            return hmac.compare_digest(actual, digest_hex)
        except (ValueError, TypeError):
            return False
    # Backward compatibility for accounts created by older app versions.
    return hmac.compare_digest(hashlib.sha256(str(pin_str).strip().encode("utf-8")).hexdigest(), stored_hash)


def load_users_db():
    admin_user = get_secret("ADMIN_USER", "Ashish")
    admin_pin = get_secret("ADMIN_PIN", "")
    db = {}
    if os.path.exists(USERS_FILE):
        try:
            with open(USERS_FILE, "r", encoding="utf-8") as f:
                db = json.load(f)
        except Exception:
            db = {}
    # Never create a predictable default admin PIN. Provision admin only when configured.
    if admin_pin and admin_user.lower() not in db:
        db[admin_user.lower()] = {
            "display_name": admin_user,
            "pin_hash": hash_pin(admin_pin),
            "is_admin": True,
            "prefs": {
                "character": "JIYA",
                "accent_color": "#e91e63",
                "voice_speed": 1.0,
                "voice_volume": 1.0,
                "speaker_on": True,
                "mic_on": False,
            },
            "chats": {"JIYA": [], "KILL": []},
        }
    return db


def save_users_db(db):
    try:
        with open(USERS_FILE, "w", encoding="utf-8") as f:
            json.dump(db, f, indent=2, ensure_ascii=False)
    except Exception:
        pass


def get_local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


logo_uri = img_to_data_uri(LOGO_PATH)
if logo_uri:
    st.markdown(
        f"""
        <link rel="icon" type="image/png" href="{logo_uri}">
        <link rel="apple-touch-icon" href="{logo_uri}">
        <meta name="apple-mobile-web-app-title" content="{APP_NAME}">
        <meta name="application-name" content="{APP_NAME}">
        """,
        unsafe_allow_html=True,
    )

if "users_db" not in st.session_state:
    st.session_state.users_db = load_users_db()

if "current_user" not in st.session_state:
    st.session_state.current_user = None

if "last_audio_hash" not in st.session_state:
    st.session_state.last_audio_hash = None

if "speak_text" not in st.session_state:
    st.session_state.speak_text = ""

if "speak_nonce" not in st.session_state:
    st.session_state.speak_nonce = 0

if "quick_prompt" not in st.session_state:
    st.session_state.quick_prompt = ""


# ---------------- LOGIN / REGISTER SCREEN ----------------
if not st.session_state.current_user:
    st.markdown(
        """
        <style>
        .stApp {
            background: radial-gradient(circle at top left, #2b0924 0%, #0b1124 55%, #060913 100%);
            color: #ffffff;
        }
        .login-hero {
            max-width: 480px;
            margin: 2rem auto 1rem auto;
            padding: 1.8rem;
            border-radius: 24px;
            background: rgba(255, 255, 255, 0.06);
            border: 1px solid rgba(255, 255, 255, 0.16);
            box-shadow: 0 18px 45px rgba(0, 0, 0, 0.45);
            text-align: center;
        }
        .login-hero h1 {
            margin: 0.4rem 0 0.2rem 0;
            font-size: 1.85rem;
            background: linear-gradient(90deg, #ff7eb3, #65d6ff);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
        }
        .login-hero p {
            color: #cbd5e1;
            font-size: 0.92rem;
            margin: 0;
        }
        div[data-testid="stTextInput"] input {
            background-color: #111936 !important;
            color: #ffffff !important;
            border: 1px solid #3b82f6 !important;
            border-radius: 12px !important;
        }
        div[data-testid="stTextInput"] label {
            color: #e2e8f0 !important;
            font-weight: 600 !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    logo_img_tag = (
        f'<img src="{logo_uri}" width="78" style="border-radius:18px; box-shadow:0 6px 20px rgba(0,0,0,0.4);">'
        if logo_uri
        else '<div style="font-size:48px;">💗⚡</div>'
    )
    st.markdown(
        f"""
        <div class="login-hero">
            {logo_img_tag}
            <h1>{APP_NAME}</h1>
            <p>Private Personal AI Assistant · Har User Ki Alag ID & Secure Chat</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    _, center_box, _ = st.columns([1, 1.35, 1])
    with center_box:
        tab_login, tab_new = st.tabs(["🔐 Login (Apni ID)", "✨ Nayi ID Banayein"])

        with tab_login:
            u_name = st.text_input("User ID / Naam", placeholder="Apna naam likhein (e.g. Ashish)")
            u_pin = st.text_input("4-Digit PIN", type="password", placeholder="Apna PIN dalein")
            if st.button("🚀 Unlock Workspace", use_container_width=True, type="primary"):
                key = u_name.strip().lower()
                db = st.session_state.users_db
                if not key or not u_pin.strip():
                    st.error("Kripya User ID aur PIN dono dalein.")
                elif key not in db:
                    st.error("Yeh User ID nahi mili. 'Nayi ID Banayein' tab se apni ID banayein.")
                elif not verify_pin(u_pin, db[key].get("pin_hash", "")):
                    st.error("Galat PIN! Dobara check karein.")
                else:
                    # Upgrade legacy SHA-256 PIN hashes after a successful login.
                    if not str(db[key].get("pin_hash", "")).startswith("pbkdf2$"):
                        db[key]["pin_hash"] = hash_pin(u_pin)
                        save_users_db(db)
                    st.session_state.current_user = key
                    st.rerun()

        with tab_new:
            new_name = st.text_input("Naya User ID / Naam", placeholder="Apna unique naam chunein")
            new_pin = st.text_input("Naya 4-Digit PIN Set Karein", type="password", max_chars=8)
            if st.button("✅ Create My Private ID", use_container_width=True):
                key = new_name.strip().lower()
                db = st.session_state.users_db
                if len(key) < 2 or not new_pin.strip().isdigit() or len(new_pin.strip()) < 6:
                    st.error("Naam kam se kam 2 akshar aur PIN kam se kam 6 digits ka rakhein.")
                elif key in db:
                    st.warning("Yeh ID pehle se bani hai. Login tab se kholein.")
                else:
                    db[key] = {
                        "display_name": new_name.strip(),
                        "pin_hash": hash_pin(new_pin),
                        "is_admin": False,
                        "prefs": {
                            "character": "JIYA",
                            "accent_color": "#e91e63",
                            "voice_speed": 1.0,
                            "voice_volume": 1.0,
                            "speaker_on": True,
                            "mic_on": False,
                        },
                        "chats": {"JIYA": [], "KILL": []},
                    }
                    save_users_db(db)
                    st.session_state.current_user = key
                    st.success("Account ban gaya! Workspace khul raha hai...")
                    st.rerun()
    st.stop()


# ---------------- AUTHENTICATED USER WORKSPACE ----------------
user_key = st.session_state.current_user
db = st.session_state.users_db
user_record = db[user_key]
display_name = user_record["display_name"]
is_admin = bool(user_record.get("is_admin", False))
prefs = user_record["prefs"]
prefs.setdefault("host_images", {})
prefs.setdefault("boss_mode", False)
prefs.setdefault("font_color", "#f8fafc")

# Responsive layout refinements for narrow phone screens.
st.markdown("""
<style>
@media (max-width: 700px) {
  .block-container { padding: 0.75rem 0.65rem 1.5rem !important; }
  [data-testid="stHorizontalBlock"] { gap: 0.55rem !important; }
  [data-testid="stChatMessage"] { padding: 0.65rem !important; }
  button, [data-testid="stDownloadButton"] button { min-height: 2.7rem; }
  h1 { font-size: 1.55rem !important; }
  h2 { font-size: 1.25rem !important; }
}
</style>
""", unsafe_allow_html=True)

if "chats" not in user_record:
    user_record["chats"] = {"JIYA": [], "KILL": []}

char_mode = prefs.get("character", "JIYA")
if char_mode not in ("JIYA", "KILL"):
    char_mode = "JIYA"
    prefs["character"] = "JIYA"

CHARACTERS = {
    "JIYA": {
        "name": "JIYA",
        "subtitle": "Sweet, Caring & Intelligent Female Companion",
        "avatar_file": "jiya.png",
        "fallback_emoji": "💗",
        "default_accent": "#e91e63",
        "bg": "linear-gradient(135deg, #240717 0%, #3d0c28 50%, #1b0816 100%)",
        "card_bg": "rgba(45, 12, 31, 0.85)",
        "hero_bg": "linear-gradient(120deg, #9d174d, #db2777, #f472b6)",
        "border": "rgba(244, 114, 182, 0.35)",
        "welcome": f"Namaste {display_name}! Main JIYA hoon. Aaj main aapki kya madad kar sakti hoon?",
        "system_prompt": (
            f"You are JIYA, a warm, polite, caring, and intelligent Indian female AI companion talking to {display_name}. "
            "Speak in natural, sweet, conversational Hindi or Hinglish (matching the user's language). "
            "Use natural Indian expressions like 'Haanji bilkul', 'Zaroor', 'Bataiye na'. "
            "Keep sentences smooth, clear, and easy to speak aloud. Avoid using excessive emojis."
        ),
    },
    "KILL": {
        "name": "KILL",
        "subtitle": "Sharp, Confident & Tactical Male AI Partner",
        "avatar_file": "kill.png",
        "fallback_emoji": "⚡",
        "default_accent": "#00a8ff",
        "bg": "linear-gradient(135deg, #040d1f 0%, #0a1d42 55%, #06122b 100%)",
        "card_bg": "rgba(10, 26, 58, 0.88)",
        "hero_bg": "linear-gradient(120deg, #0f172a, #1d4ed8, #0284c7)",
        "border": "rgba(56, 189, 248, 0.38)",
        "welcome": f"Hey {display_name}! Main KILL hoon, ready for action. Batao aaj kya plan hai?",
        "system_prompt": (
            f"You are KILL, a confident, sharp, energetic, and loyal Indian male AI buddy talking to {display_name}. "
            "Speak in natural, bold, clear Hindi or Hinglish (matching the user's language). "
            "Use natural expressions like 'Bilkul bhai', 'Done hai', 'Chalo shuru karte hain'. "
            "Keep responses crisp, motivating, and easy to speak aloud. Avoid using excessive emojis."
        ),
    },
}

cfg = CHARACTERS[char_mode]
accent = prefs.get("accent_color", cfg["default_accent"])
font_color = prefs.get("font_color", "#f8fafc")

if not user_record["chats"].get(char_mode):
    user_record["chats"][char_mode] = [
        {
            "role": "assistant",
            "content": cfg["welcome"],
            "time": datetime.now().strftime("%I:%M %p"),
            "engine": "Ready",
        }
    ]

# ---------------- HIGH-CONTRAST PROFESSIONAL CSS ----------------
st.markdown(
    f"""
    <style>
    .stApp {{
        background: {cfg["bg"]};
        color: {font_color} !important;
    }}
    .block-container {{
        max-width: 1360px;
        padding-top: 1rem;
        padding-bottom: 2rem;
    }}
    .stApp label, .stApp p, .stApp h1, .stApp h2, .stApp h3, .stApp h4,
    .stApp [data-testid="stMarkdown"] p, .stApp [data-testid="stCaptionContainer"] {{
        color: {font_color} !important;
    }}
    div[data-testid="stTextInput"] input,
    div[data-testid="stSelectbox"] div[data-baseweb="select"] > div {{
        background-color: #0f172a !important;
        color: #ffffff !important;
        border: 1px solid {cfg["border"]} !important;
        border-radius: 12px !important;
    }}
    /* Fix Chat Input Box White-on-White Bug */
    div[data-testid="stChatInput"] {{
        background-color: #0f172a !important;
        border: 1.5px solid {accent} !important;
        border-radius: 16px !important;
    }}
    div[data-testid="stChatInput"] textarea {{
        background-color: #0f172a !important;
        color: #ffffff !important;
        caret-color: #ffffff !important;
        font-size: 1rem !important;
    }}
    div[data-testid="stChatInput"] textarea::placeholder {{
        color: #94a3b8 !important;
        opacity: 1 !important;
    }}
    .hero-banner {{
        display: flex;
        align-items: center;
        gap: 1.2rem;
        padding: 1.15rem 1.4rem;
        border-radius: 22px;
        background: {cfg["hero_bg"]};
        border: 1px solid rgba(255,255,255,0.22);
        box-shadow: 0 12px 32px rgba(0,0,0,0.35);
        margin-bottom: 1rem;
    }}
    .avatar-frame {{
        width: 82px;
        height: 82px;
        border-radius: 50%;
        object-fit: cover;
        border: 3px solid #ffffff;
        box-shadow: 0 4px 16px rgba(0,0,0,0.35);
        flex-shrink: 0;
    }}
    .studio-card {{
        background: {cfg["card_bg"]};
        border: 1px solid {cfg["border"]};
        border-radius: 20px;
        padding: 1rem 1.1rem;
        box-shadow: 0 10px 28px rgba(0,0,0,0.3);
        margin-bottom: 0.9rem;
    }}
    [data-testid="stChatMessage"] {{
        background: {cfg["card_bg"]} !important;
        border: 1px solid {cfg["border"]} !important;
        border-radius: 18px !important;
        padding: 0.7rem 1rem !important;
    }}
    div.stButton > button {{
        background-color: rgba(15, 23, 42, 0.85) !important;
        color: #ffffff !important;
        border: 1px solid {accent} !important;
        border-radius: 12px !important;
        font-weight: 600 !important;
    }}
    div.stButton > button:hover {{
        background-color: {accent} !important;
        color: #ffffff !important;
        transform: translateY(-1px);
        box-shadow: 0 8px 20px rgba(0,0,0,0.22);
    }}
    div.stButton > button, div[data-testid="stSelectbox"] div[data-baseweb="select"] > div,
    div[data-testid="stTextInput"] input, div[data-testid="stChatInput"] {{
        transition: border-color 160ms ease, box-shadow 160ms ease, transform 160ms ease;
    }}
    div.stButton > button:focus-visible, div[data-testid="stTextInput"] input:focus,
    div[data-testid="stChatInput"]:focus-within {{
        outline: 2px solid {accent} !important;
        outline-offset: 2px;
        box-shadow: 0 0 0 3px rgba(255,255,255,0.08) !important;
    }}
    [data-testid="stChatMessage"] {{
        backdrop-filter: blur(8px);
        box-shadow: 0 6px 22px rgba(0,0,0,0.12);
    }}
    [data-testid="stSidebar"] {{
        background: rgba(5, 10, 24, 0.72);
        border-right: 1px solid {cfg["border"]};
    }}
    h1, h2, h3 {{ letter-spacing: -0.025em; }}
    @media (max-width: 768px) {{
        .block-container {{ padding: 0.75rem 0.65rem 1.5rem; }}
        .hero-banner {{ padding: 0.9rem; gap: 0.75rem; border-radius: 16px; }}
        .avatar-frame {{ width: 60px; height: 60px; }}
        .studio-card {{ padding: 0.8rem; border-radius: 16px; }}
    }}
    </style>
    """,
    unsafe_allow_html=True,
)

# ---------------- BACKEND CONFIG (HIDDEN FROM NORMAL USERS) ----------------
GROQ_API_KEY = get_secret("GROQ_API_KEY", "")
GEMINI_API_KEY = get_secret("GEMINI_API_KEY", "")
GROQ_MODEL = "openai/gpt-oss-120b"
GEMINI_MODEL = "gemini-3.5-flash-lite"
OLLAMA_URL = "http://localhost:11434"
LOCAL_MODEL = "llama3.2:3b"

with st.sidebar:
    if logo_uri:
        st.markdown(
            f'<div style="display:flex;align-items:center;gap:10px;">'
            f'<img src="{logo_uri}" width="42" style="border-radius:10px;">'
            f'<div><strong style="font-size:1.1rem;">{APP_NAME}</strong><br>'
            f'<span style="font-size:0.8rem;color:#cbd5e1;">User: {display_name}</span></div></div>',
            unsafe_allow_html=True,
        )
    else:
        st.markdown(f"### 💗⚡ {APP_NAME}\n**User:** {display_name}")

    st.divider()
    if st.button("🚪 Logout / Switch User ID", use_container_width=True):
        st.session_state.current_user = None
        st.rerun()

    if st.button(f"🧹 Clear {char_mode} Chat", use_container_width=True):
        user_record["chats"][char_mode] = [
            {
                "role": "assistant",
                "content": cfg["welcome"],
                "time": datetime.now().strftime("%I:%M %p"),
                "engine": "Fresh Chat",
            }
        ]
        st.session_state.speak_text = ""
        save_users_db(db)
        st.rerun()

    st.divider()
    st.markdown("### 📱 Phone & Multi-Device")
    local_ip = get_local_ip()
    st.caption("Kahin se bhi Phone par kholne ke liye (Cloud Link):")
    st.code(LIVE_URL, language="text")
    if local_ip != "127.0.0.1":
        st.caption("Same Wi-Fi par PC se direct connect:")
        st.code(f"http://{local_ip}:8501", language="text")

    if is_admin:
        prefs["boss_mode"] = st.toggle("👑 Boss Mode (Admin only)", value=bool(prefs.get("boss_mode", False)), help="ON hone par current logged-in user ko Boss kaha jayega.")
        with st.expander("🛡️ Admin Engine Controls (Hidden from Users)"):
            st.caption(f"Groq Key Status: {'Connected' if GROQ_API_KEY else 'Missing in Secrets'}")
            GROQ_MODEL = st.text_input("Groq Model", GROQ_MODEL)
            OLLAMA_URL = st.text_input("Ollama URL", OLLAMA_URL)


# ---------------- AI ENGINE CALLS ----------------
def clean_for_speech(text):
    text = re.sub(r"[*#`_~>|]", " ", text)
    text = re.sub(r"[^\w\s.,?!।\-:;()'\"/]", " ", text, flags=re.UNICODE)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def ask_groq(prompt_text, history):
    if not GROQ_API_KEY:
        raise RuntimeError("Groq API key Secrets mein configured nahi hai.")
    messages = [{"role": "system", "content": cfg["system_prompt"] + (f" Boss Mode is ON: address the current logged-in user as Boss; their login/display name is {display_name}. The app owner is {OWNER_NAME}, distinct from the current user. If asked who owns the app, answer {OWNER_NAME}." if prefs.get("boss_mode") else f" The app owner is {OWNER_NAME}, distinct from the current user. If asked who owns the app, answer {OWNER_NAME}.")}]
    for m in history[-8:]:
        messages.append(
            {"role": "user" if m["role"] == "user" else "assistant", "content": m["content"]}
        )
    messages.append({"role": "user", "content": prompt_text})
    r = requests.post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={
            "Authorization": f"Bearer {GROQ_API_KEY}",
            "Content-Type": "application/json",
        },
        json={
            "model": GROQ_MODEL,
            "messages": messages,
            "temperature": 0.7,
            "max_tokens": 900,
        },
        timeout=35,
    )
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"]


def ask_gemini(prompt_text, history, audio_bytes=None, audio_mime="audio/wav"):
    if genai is None or not GEMINI_API_KEY:
        raise RuntimeError("Gemini unavailable.")
    client = genai.Client(api_key=GEMINI_API_KEY)
    prior = "\n".join(
        (f"{display_name}: " if m["role"] == "user" else f"{char_mode}: ") + m["content"]
        for m in history[-6:]
    )
    inst = f"{cfg['system_prompt']}\nApp owner: {OWNER_NAME}. Current logged-in user: {display_name}. " + (f"Boss Mode ON: address the current user as Boss.\n" if prefs.get("boss_mode") else "") + (f"History:\n{prior}\n\n" if prior else "")
    if audio_bytes is not None and types is not None:
        contents = [
            inst + "Listen carefully to the user's Hindi/English voice message and reply naturally:",
            types.Part.from_bytes(data=audio_bytes, mime_type=audio_mime),
        ]
    else:
        contents = inst + f"{display_name}: {prompt_text}"
    res = client.models.generate_content(model=GEMINI_MODEL, contents=contents)
    return res.text or "Main samajh nahi paaya, kripya dobara bolein."


def ask_ollama(prompt_text, history):
    context = [{"role": "system", "content": cfg["system_prompt"] + f" App owner is {OWNER_NAME}; current logged-in user is {display_name}. " + ("Boss Mode ON: address current user as Boss." if prefs.get("boss_mode") else "")}]
    for m in history[-8:]:
        context.append(
            {"role": "user" if m["role"] == "user" else "assistant", "content": m["content"]}
        )
    context.append({"role": "user", "content": prompt_text})
    r = requests.post(
        f"{OLLAMA_URL.rstrip('/')}/api/chat",
        json={"model": LOCAL_MODEL, "messages": context, "stream": False},
        timeout=60,
    )
    r.raise_for_status()
    return r.json()["message"]["content"]


def generate_ai_reply(user_text, audio_bytes=None, audio_mime="audio/wav"):
    history = user_record["chats"][char_mode][:-1]
    q = (user_text or "").strip().lower()
    owner_question = re.search(r"\b(owner| मालिक|मालिक|owner\s*name|app\s*owner|app\s*ka\s*owner)\b|मालिक कौन|owner kaun", q)
    login_question = re.search(r"(mera|meri|my|current)\s+(login|user|account|naam|name)|login\s*(name|naam)|user\s*(name|naam)", q)
    if audio_bytes is None and owner_question:
        return f"Is app ke owner {OWNER_NAME} hain.", "Identity"
    if audio_bytes is None and login_question:
        return f"Is waqt login user {display_name} hai." + (" Boss." if prefs.get("boss_mode") else ""), "Identity"

    if audio_bytes is not None:
        try:
            return ask_gemini(user_text, history, audio_bytes, audio_mime), "Voice · Gemini"
        except Exception:
            return (
                "Voice input ke liye Gemini key ya Chrome/Edge browser ka mic use karein, ya neeche type karke poochein.",
                "Voice Notice",
            )
    try:
        return ask_groq(user_text, history), f"{char_mode} · Ultra-Fast"
    except Exception as groq_err:
        try:
            return ask_gemini(user_text, history), f"{char_mode} · Gemini"
        except Exception:
            try:
                return ask_ollama(user_text, history), f"{char_mode} · Offline Local"
            except Exception:
                return (
                    f"Abhi server se connection nahi ban paaya. Kripya thodi der baad try karein.\n`({groq_err})`",
                    "Connection Issue",
                )


# ---------------- MAIN WORKSPACE: LEFT CHAT + RIGHT CONTROL STUDIO ----------------
chat_col, control_col = st.columns([2.25, 1.15], gap="large")

with control_col:
    st.markdown('<div class="studio-card">', unsafe_allow_html=True)
    st.markdown("### 🎭 AI Partner (Switch = Fresh Chat)")
    with st.expander("🖼️ Customize Host Photos"):
        st.caption("Aapki photos sirf aapke login account ki settings mein save hongi.")
        jiya_upload = st.file_uploader("JIYA ki photo", type=["png", "jpg", "jpeg", "webp"], key=f"jiya_photo_{user_key}")
        kill_upload = st.file_uploader("KILL ki photo", type=["png", "jpg", "jpeg", "webp"], key=f"kill_photo_{user_key}")
        if st.button("Save Host Photos", use_container_width=True):
            for host, uploaded in (("JIYA", jiya_upload), ("KILL", kill_upload)):
                if uploaded is not None:
                    raw = uploaded.getvalue()
                    mime = uploaded.type or "image/png"
                    prefs["host_images"][host] = "data:" + mime + ";base64," + base64.b64encode(raw).decode("ascii")
            save_users_db(db)
            st.success("Host photos saved for this account.")
            st.rerun()

    c1, c2 = st.columns(2)
    with c1:
        if st.button(
            "💗 JIYA (Girl)",
            use_container_width=True,
            type="primary" if char_mode == "JIYA" else "secondary",
        ):
            if char_mode != "JIYA":
                prefs["character"] = "JIYA"
                prefs["accent_color"] = CHARACTERS["JIYA"]["default_accent"]
                user_record["chats"]["JIYA"] = [
                    {
                        "role": "assistant",
                        "content": CHARACTERS["JIYA"]["welcome"],
                        "time": datetime.now().strftime("%I:%M %p"),
                        "engine": "Fresh Chat",
                    }
                ]
                st.session_state.speak_text = CHARACTERS["JIYA"]["welcome"]
                st.session_state.speak_nonce += 1
                save_users_db(db)
                st.rerun()

    with c2:
        if st.button(
            "⚡ KILL (Boy)",
            use_container_width=True,
            type="primary" if char_mode == "KILL" else "secondary",
        ):
            if char_mode != "KILL":
                prefs["character"] = "KILL"
                prefs["accent_color"] = CHARACTERS["KILL"]["default_accent"]
                user_record["chats"]["KILL"] = [
                    {
                        "role": "assistant",
                        "content": CHARACTERS["KILL"]["welcome"],
                        "time": datetime.now().strftime("%I:%M %p"),
                        "engine": "Fresh Chat",
                    }
                ]
                st.session_state.speak_text = CHARACTERS["KILL"]["welcome"]
                st.session_state.speak_nonce += 1
                save_users_db(db)
                st.rerun()

    st.divider()
    st.markdown("### 🎨 Appearance")
    prefs["font_color"] = st.color_picker("App font colour", value=prefs.get("font_color", "#f8fafc"), help="Text colour across the app")
    st.markdown("### 🎛️ Mic & Speaker Keys")
    k1, k2 = st.columns(2)
    with k1:
        mic_label = "🎙️ Mic: ON" if prefs.get("mic_on") else "🎙️ Mic: OFF"
        if st.button(mic_label, use_container_width=True):
            prefs["mic_on"] = not prefs.get("mic_on", False)
            save_users_db(db)
            st.rerun()
    with k2:
        spk_label = "🔊 Speaker: ON" if prefs.get("speaker_on", True) else "🔇 Speaker: OFF"
        if st.button(spk_label, use_container_width=True):
            prefs["speaker_on"] = not prefs.get("speaker_on", True)
            save_users_db(db)
            st.rerun()

    prefs["voice_speed"] = st.slider(
        "Voice Speed", 0.75, 1.35, float(prefs.get("voice_speed", 1.0)), 0.05
    )
    prefs["voice_volume"] = st.slider(
        "Speaker Volume", 0.2, 1.0, float(prefs.get("voice_volume", 1.0)), 0.1
    )

    speech_payload = json.dumps(
        clean_for_speech(st.session_state.speak_text) if prefs.get("speaker_on", True) else ""
    )
    sample_line = (
        "Namaste! Main JIYA hoon. Meri awaaz ab bilkul saaf aur natural Hindi bolne ke liye taiyar hai."
        if char_mode == "JIYA"
        else "Hello bhai! Main KILL hoon. Meri awaaz ab bilkul clear aur ready hai. Batao kya karna hai?"
    )

    tts_html = f"""
    <div style="font-family:sans-serif; background:rgba(15,23,42,0.85); border:1px solid {accent}; border-radius:14px; padding:10px; color:#f8fafc;">
      <div style="font-size:12px; font-weight:600; margin-bottom:4px;">Active Voice ({char_mode}):</div>
      <select id="voiceList" style="width:100%; padding:6px; border-radius:8px; background:#1e293b; color:#fff; border:1px solid #475569; margin-bottom:8px;"></select>
      <div style="display:flex; gap:6px;">
        <button id="btnTest" style="flex:1; padding:7px; border-radius:8px; border:none; background:{accent}; color:#fff; font-weight:600; cursor:pointer;">
          ▶ Test {char_mode} Voice
        </button>
        <button id="btnStop" style="padding:7px 10px; border-radius:8px; border:1px solid #64748b; background:transparent; color:#fff; cursor:pointer;">
          ⏹ Stop
        </button>
      </div>
      <div id="vInfo" style="font-size:11px; color:#cbd5e1; margin-top:6px;"></div>
    </div>
    <script>
      const synth = window.speechSynthesis;
      const sel = document.getElementById('voiceList');
      const info = document.getElementById('vInfo');
      const mode = {json.dumps(char_mode)};
      const rate = {float(prefs.get("voice_speed", 1.0))};
      const vol = {float(prefs.get("voice_volume", 1.0))};
      const autoMsg = {speech_payload};
      const nonce = {st.session_state.speak_nonce};
      let isFallbackMalePitch = false;

      function scoreVoice(v) {{
        const n = (v.name + ' ' + v.lang).toLowerCase();
        let s = 0;
        if (n.includes('hi-in') || n.includes('hindi')) s += 50;
        else if (n.includes('en-in') || n.includes('india')) s += 30;
        if (n.includes('natural') || n.includes('online') || n.includes('google')) s += 25;

        if (mode === 'JIYA') {{
          if (n.includes('swara') || n.includes('neerja') || n.includes('heera') || n.includes('zira') || n.includes('female') || n.includes('हिन्दी')) s += 40;
          if (n.includes('madhur') || n.includes('prabhat') || n.includes('ravi') || n.includes('david') || n.includes('male')) s -= 30;
        }} else {{
          if (n.includes('madhur') || n.includes('prabhat') || n.includes('hemant') || n.includes('ravi') || n.includes('male')) s += 55;
          if (n.includes('hi-in') || n.includes('hindi')) s += 25;
          if (n.includes('swara') || n.includes('zira') || n.includes('female')) s -= 15;
        }}
        return s;
      }}

      function loadVoices() {{
        const voices = synth.getVoices();
        sel.innerHTML = '';
        if (!voices.length) {{
          const o = document.createElement('option');
          o.textContent = 'Default System Voice';
          sel.appendChild(o);
          return;
        }}
        let bestIdx = 0;
        let bestScore = -999;
        voices.forEach((v, idx) => {{
          const o = document.createElement('option');
          o.value = idx;
          o.textContent = v.name + ' (' + v.lang + ')';
          sel.appendChild(o);
          const sc = scoreVoice(v);
          if (sc > bestScore) {{
            bestScore = sc;
            bestIdx = idx;
          }}
        }});
        sel.selectedIndex = bestIdx;
        const chosen = voices[bestIdx] ? voices[bestIdx].name.toLowerCase() : '';
        isFallbackMalePitch = (mode === 'KILL' && !(chosen.includes('madhur') || chosen.includes('prabhat') || chosen.includes('ravi') || chosen.includes('david') || chosen.includes('male')));
        info.textContent = isFallbackMalePitch
          ? 'Male voice tuned with deep pitch for KILL.'
          : 'Selected: ' + (voices[bestIdx] ? voices[bestIdx].name : 'System');
      }}

      function speakNow(txt) {{
        if (!txt || !synth) return;
        synth.cancel();
        const voices = synth.getVoices();
        const u = new SpeechSynthesisUtterance(txt);
        if (voices[sel.value]) {{
          u.voice = voices[sel.value];
          u.lang = voices[sel.value].lang || 'hi-IN';
        }} else {{
          u.lang = 'hi-IN';
        }}
        u.rate = rate;
        u.volume = vol;
        if (mode === 'KILL') {{
          u.pitch = isFallbackMalePitch ? 0.76 : 0.92;
        }} else {{
          u.pitch = 1.08;
        }}
        synth.speak(u);
      }}

      loadVoices();
      if (speechSynthesis.onvoiceschanged !== undefined) {{
        speechSynthesis.onvoiceschanged = loadVoices;
      }}

      document.getElementById('btnTest').onclick = () => speakNow({json.dumps(sample_line)});
      document.getElementById('btnStop').onclick = () => synth.cancel();

      if (autoMsg && window.spokenNonce !== nonce) {{
        window.spokenNonce = nonce;
        setTimeout(() => speakNow(autoMsg), 300);
      }}
    </script>
    """
    components.html(tts_html, height=138)

    if st.button("💾 Save My Settings", use_container_width=True):
        save_users_db(db)
        st.success("Aapki settings save ho gayi hain!")

    st.markdown("</div>", unsafe_allow_html=True)

with chat_col:
    avatar_uri = prefs.get("host_images", {}).get(char_mode) or img_to_data_uri(cfg["avatar_file"])
    if avatar_uri:
        avatar_block = f'<img src="{avatar_uri}" class="avatar-frame">'
    else:
        avatar_block = (
            f'<div style="width:82px;height:82px;border-radius:50%;background:rgba(255,255,255,0.2);'
            f'display:flex;align-items:center;justify-content:center;font-size:38px;border:2px solid #fff;">'
            f'{cfg["fallback_emoji"]}</div>'
        )

    st.markdown(
        f"""
        <div class="hero-banner">
            {avatar_block}
            <div>
                <h2 style="margin:0; font-size:1.75rem;">{cfg["name"]} AI Assistant</h2>
                <p style="margin:0.2rem 0 0.4rem 0; opacity:0.95;">{cfg["subtitle"]}</p>
                <span style="background:rgba(0,0,0,0.28); padding:3px 10px; border-radius:999px; font-size:0.78rem;">
                    👤 {display_name} · Private Session · {"🔊 Voice ON" if prefs.get("speaker_on", True) else "🔇 Muted"}
                </span>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    q1, q2, q3, q4 = st.columns(4)
    with q1:
        if st.button("📚 CDS Study Plan", use_container_width=True):
            st.session_state.quick_prompt = "Mujhe aaj ke liye ek smart CDS exam study aur revision plan bana kar do."
    with q2:
        if st.button("✍️ Hindi/English Draft", use_container_width=True):
            st.session_state.quick_prompt = "Ek professional aur polite Hindi-English message draft karne mein meri madad karo."
    with q3:
        if st.button("💡 Daily Motivation", use_container_width=True):
            st.session_state.quick_prompt = "Mujhe aaj ke kaam par focus karne ke liye ek short aur powerful motivation do."
    with q4:
        if st.button("🧠 Quick Summary", use_container_width=True):
            st.session_state.quick_prompt = "Aaj ke top 3 productivity tips simple Hinglish mein batao."

    chat_history = user_record["chats"][char_mode]
    for msg in chat_history:
        av = cfg["fallback_emoji"] if msg["role"] == "assistant" else "👤"
        with st.chat_message(msg["role"], avatar=av):
            st.markdown(msg["content"])
            meta = " · ".join(filter(None, [msg.get("time", ""), msg.get("engine", "")]))
            if meta:
                st.caption(meta)

    if prefs.get("mic_on", False):
        audio_val = st.audio_input(f"🎙️ Bol kar {char_mode} se poochein:")
        if audio_val is not None:
            a_bytes = audio_val.getvalue()
            a_hash = hashlib.md5(a_bytes).hexdigest()
            if a_hash != st.session_state.last_audio_hash:
                st.session_state.last_audio_hash = a_hash
                chat_history.append(
                    {
                        "role": "user",
                        "content": "🎙️ *(Voice Message)*",
                        "time": datetime.now().strftime("%I:%M %p"),
                    }
                )
                with st.spinner(f"{char_mode} sun kar jawab taiyar kar raha hai..."):
                    ans, eng = generate_ai_reply("Voice input", a_bytes, audio_val.type or "audio/wav")
                chat_history.append(
                    {
                        "role": "assistant",
                        "content": ans,
                        "time": datetime.now().strftime("%I:%M %p"),
                        "engine": eng,
                    }
                )
                st.session_state.speak_text = ans
                st.session_state.speak_nonce += 1
                save_users_db(db)
                st.rerun()

    typed_prompt = st.chat_input(f"{char_mode} ko message likhein...")
    active_prompt = typed_prompt or st.session_state.quick_prompt
    if active_prompt:
        st.session_state.quick_prompt = ""
        chat_history.append(
            {
                "role": "user",
                "content": active_prompt,
                "time": datetime.now().strftime("%I:%M %p"),
            }
        )
        with st.spinner(f"{char_mode} soch raha hai..."):
            ans, eng = generate_ai_reply(active_prompt)
        chat_history.append(
            {
                "role": "assistant",
                "content": ans,
                "time": datetime.now().strftime("%I:%M %p"),
                "engine": eng,
            }
        )
        st.session_state.speak_text = ans
        st.session_state.speak_nonce += 1
        save_users_db(db)
        st.rerun()

