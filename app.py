import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import socket
import time
from datetime import datetime
import requests
import streamlit as st
import streamlit.components.v1 as components

try:
    from google import genai
except ImportError:
    genai = None

LOGO_PATH = "logo.png" if os.path.exists("logo.png") else None

st.set_page_config(
    page_title="JIYA & KILL AI — Pro",
    page_icon=LOGO_PATH if LOGO_PATH else "💗",
    layout="wide",
    initial_sidebar_state="collapsed",
)

USERS_FILE = "jiya_users_db.json"
CUSTOM_AVATAR_DIR = "custom_avatars"
os.makedirs(CUSTOM_AVATAR_DIR, exist_ok=True)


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


def hash_pin(pin_str, salt=None):
    if salt is None:
        salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", str(pin_str).strip().encode("utf-8"), salt.encode("utf-8"), 120000)
    return f"{salt}${dk.hex()}"


def verify_pin(pin_str, stored_hash):
    if not stored_hash:
        return False
    if "$" in stored_hash:
        salt, digest = stored_hash.split("$", 1)
        check = hash_pin(pin_str, salt).split("$", 1)[1]
        return hmac.compare_digest(check, digest)
    legacy = hashlib.sha256(str(pin_str).strip().encode("utf-8")).hexdigest()
    return hmac.compare_digest(legacy, stored_hash)


def load_users_db():
    owner_user = get_secret("ADMIN_USER", "Ashish")
    owner_pin = get_secret("ADMIN_PIN", "1234")
    db = {}
    if os.path.exists(USERS_FILE):
        try:
            with open(USERS_FILE, "r", encoding="utf-8") as f:
                db = json.load(f)
        except Exception:
            db = {}

    owner_key = owner_user.strip().lower()
    if owner_key not in db:
        db[owner_key] = {
            "display_name": owner_user.strip(),
            "pin_hash": hash_pin(owner_pin),
            "role": "owner",
            "permissions": {"pc_control": True, "file_ops": True, "boss_mode": True},
            "prefs": {
                "character": "JIYA",
                "language_mode": "Hinglish",
                "tts_lang": "hi-IN",
                "voice_speed": 1.0,
                "voice_volume": 1.0,
                "speaker_on": True,
                "custom_jiya_avatar": "",
                "custom_kill_avatar": "",
            },
            "chats": {"JIYA": [], "KILL": []},
        }
    else:
        db[owner_key]["role"] = "owner"
        db[owner_key].setdefault("permissions", {"pc_control": True, "file_ops": True, "boss_mode": True})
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


def normalize_hindi_for_tts(text):
    # Prevent letter-by-letter spelling of Hindi words, abbreviations & mixed Hinglish
    t = re.sub(r"[*#`_~>|•]", " ", text)
    t = re.sub(r"http\S+", " link ", t)

    # Expand common English abbreviations so Hindi TTS reads them smoothly instead of spelling letters
    abbr_map = {
        r"\bAI\b": "ए आई",
        r"\bPC\b": "पी सी",
        r"\bCPU\b": "सी पी यू",
        r"\bRAM\b": "रैम",
        r"\bAPI\b": "ए पी आई",
        r"\bURL\b": "यू आर एल",
        r"\bPIN\b": "पिन",
        r"\bCDS\b": "सी डी एस",
        r"\bUPSC\b": "यू पी एस सी",
        r"\bPDF\b": "पी डी एफ",
        r"\bWi-?Fi\b": "वाई फाई",
        r"\bOK\b": "ओके",
        r"\bDr\.": "डॉक्टर",
        r"\bMr\.": "मिस्टर",
        r"\bMs\.": "मिस",
    }
    for pat, rep in abbr_map.items():
        t = re.sub(pat, rep, t)

    # Remove emojis and symbols that make TTS spell characters
    t = re.sub(r"[^\w\s.,?!।\-:;()'\"/]", " ", t, flags=re.UNICODE)
    # Normalize Devanagari danda and punctuation for natural breath pauses
    t = t.replace("।", ". ")
    t = re.sub(r"\s+", " ", t).strip()
    return t


def parse_pc_voice_command(text):
    low = text.strip().lower()
    # Hindi & Hinglish voice/text commands for PC Agent
    if any(k in low for k in ["open notepad", "notepad kholo", "नोटपैड खोलो", "notepad open"]):
        return {"action": "open_app", "target": "notepad", "label": "Open Notepad"}
    if any(k in low for k in ["open calculator", "calc kholo", "calculator kholo", "कैलकुलेटर खोलो"]):
        return {"action": "open_app", "target": "calc", "label": "Open Calculator"}
    if any(k in low for k in ["open chrome", "chrome kholo", "क्रोम खोलो", "browser kholo"]):
        return {"action": "open_app", "target": "chrome", "label": "Open Chrome"}
    if any(k in low for k in ["open explorer", "file explorer kholo", "my computer kholo", "फाइल एक्सप्लोरर खोलो"]):
        return {"action": "open_app", "target": "explorer", "label": "Open File Explorer"}
    if any(k in low for k in ["take screenshot", "screen dekho", "screenshot lo", "स्क्रीनशॉट लो", "refresh screen"]):
        return {"action": "screenshot", "label": "Capture Live Screen"}
    if any(k in low for k in ["minimize all", "desktop dikhao", "sab minimize karo", "डेस्कटॉप दिखाओ"]):
        return {"action": "hotkey", "keys": ["win", "d"], "label": "Show Desktop (Win+D)"}
    if any(k in low for k in ["scroll down", "neeche scroll karo", "नीचे स्क्रॉल करो"]):
        return {"action": "scroll", "amount": -500, "label": "Scroll Down"}
    if any(k in low for k in ["scroll up", "upar scroll karo", "ऊपर स्क्रॉल करो"]):
        return {"action": "scroll", "amount": 500, "label": "Scroll Up"}
    if any(k in low for k in ["volume up", "awaz badhao", "आवाज़ बढ़ाओ"]):
        return {"action": "press_key", "key": "volumeup", "label": "Volume Up"}
    if any(k in low for k in ["volume down", "awaz kam karo", "आवाज़ कम करो"]):
        return {"action": "press_key", "key": "volumedown", "label": "Volume Down"}
    if any(k in low for k in ["mute pc", "awaz band karo", "म्यूट करो"]):
        return {"action": "press_key", "key": "volumemute", "label": "Mute Audio"}

    m_type = re.match(r"^(?:type|likho|लिखो)\s+(.+)$", text.strip(), flags=re.IGNORECASE)
    if m_type:
        return {"action": "type_text", "text": m_type.group(1), "label": f"Type: {m_type.group(1)[:30]}"}
    return None


def call_pc_agent(agent_url, agent_token, endpoint, payload=None):
    url = f"{agent_url.rstrip('/')}/{endpoint.lstrip('/')}"
    headers = {"X-Agent-Token": agent_token, "Content-Type": "application/json"}
    r = requests.post(url, headers=headers, json=payload or {}, timeout=12)
    r.raise_for_status()
    return r.json()


logo_uri = img_to_data_uri(LOGO_PATH)
if logo_uri:
    st.markdown(
        f"""
        <link rel="icon" type="image/png" href="{logo_uri}">
        <link rel="apple-touch-icon" href="{logo_uri}">
        <meta name="apple-mobile-web-app-title" content="JIYA & KILL AI">
        """,
        unsafe_allow_html=True,
    )

defaults = {
    "users_db": load_users_db(),
    "current_user": None,
    "session_token": "",
    "boss_mode_active": False,
    "last_msg_hash": "",
    "last_msg_time": 0.0,
    "draft_input": "",
    "speak_text": "",
    "speak_nonce": 0,
    "agent_connected": False,
    "agent_url": "http://127.0.0.1:8765",
    "agent_token": "",
    "agent_info": {},
    "latest_screen_b64": "",
    "pending_confirm_cmd": None,
}
for k, v in defaults.items():
    if k not in st.session_state:
        st.session_state[k] = v


# ---------------- AUTHENTICATION GATE ----------------
if not st.session_state.current_user:
    st.markdown(
        """
        <style>
        .stApp {
            background: radial-gradient(circle at top left, #2c0824 0%, #0a1126 55%, #050811 100%);
            color: #ffffff;
        }
        .auth-card {
            max-width: 470px;
            margin: 1.5rem auto 1rem auto;
            padding: 1.7rem;
            border-radius: 24px;
            background: rgba(255, 255, 255, 0.06);
            border: 1px solid rgba(255, 255, 255, 0.16);
            box-shadow: 0 20px 45px rgba(0, 0, 0, 0.45);
            text-align: center;
        }
        div[data-testid="stTextInput"] input {
            background-color: #101833 !important;
            color: #ffffff !important;
            border: 1px solid #ec4899 !important;
            border-radius: 12px !important;
        }
        div[data-testid="stTextInput"] label { color: #f1f5f9 !important; font-weight: 600 !important; }
        </style>
        """,
        unsafe_allow_html=True,
    )
    logo_html = (
        f'<img src="{logo_uri}" width="76" style="border-radius:18px;box-shadow:0 6px 20px rgba(0,0,0,0.4);">'
        if logo_uri
        else '<div style="font-size:48px;">💗⚡</div>'
    )
    st.markdown(
        f"""
        <div class="auth-card">
            {logo_html}
            <h1 style="margin:0.4rem 0 0.2rem 0;font-size:1.85rem;color:#fff;">JIYA & KILL AI</h1>
            <p style="color:#cbd5e1;margin:0;font-size:0.92rem;">Authenticated Personal AI & Secure Windows Control</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    _, mid, _ = st.columns([1, 1.3, 1])
    with mid:
        t_in, t_reg = st.tabs(["🔐 Secure Login", "✨ Create User Account"])
        with t_in:
            uid = st.text_input("User ID", placeholder="e.g. Ashish")
            upin = st.text_input("Security PIN", type="password", placeholder="Enter PIN")
            if st.button("🚀 Login", use_container_width=True, type="primary"):
                key = uid.strip().lower()
                db = st.session_state.users_db
                if not key or not upin.strip():
                    st.error("User ID aur PIN dono zaroori hain.")
                elif key not in db:
                    st.error("User ID nahi mili. Pehle account banayein.")
                elif not verify_pin(upin, db[key]["pin_hash"]):
                    st.error("Galat PIN! Dobara koshish karein.")
                else:
                    st.session_state.current_user = key
                    st.session_state.session_token = secrets.token_hex(24)
                    st.session_state.boss_mode_active = False
                    st.rerun()

        with t_reg:
            n_uid = st.text_input("New User ID", placeholder="Choose a unique name")
            n_pin = st.text_input("Set PIN (min 4 digits)", type="password", max_chars=12)
            if st.button("✅ Register Account", use_container_width=True):
                key = n_uid.strip().lower()
                db = st.session_state.users_db
                if len(key) < 2 or len(n_pin.strip()) < 4:
                    st.error("User ID kam se kam 2 letters aur PIN 4+ digits ka rakhein.")
                elif key in db:
                    st.warning("Yeh User ID pehle se maujood hai.")
                else:
                    db[key] = {
                        "display_name": n_uid.strip(),
                        "pin_hash": hash_pin(n_pin),
                        "role": "member",
                        "permissions": {"pc_control": False, "file_ops": False, "boss_mode": False},
                        "prefs": {
                            "character": "JIYA",
                            "language_mode": "Hinglish",
                            "tts_lang": "hi-IN",
                            "voice_speed": 1.0,
                            "voice_volume": 1.0,
                            "speaker_on": True,
                            "custom_jiya_avatar": "",
                            "custom_kill_avatar": "",
                        },
                        "chats": {"JIYA": [], "KILL": []},
                    }
                    save_users_db(db)
                    st.session_state.current_user = key
                    st.session_state.session_token = secrets.token_hex(24)
                    st.rerun()
    st.stop()


# ---------------- AUTHENTICATED SESSION ----------------
user_key = st.session_state.current_user
db = st.session_state.users_db
user_rec = db[user_key]
display_name = user_rec["display_name"]
is_owner = user_rec.get("role") == "owner"
perms = user_rec.get("permissions", {"pc_control": False, "file_ops": False, "boss_mode": False})
prefs = user_rec["prefs"]

if not is_owner:
    st.session_state.boss_mode_active = False

char_mode = prefs.get("character", "JIYA")
if char_mode not in ("JIYA", "KILL"):
    char_mode = "JIYA"

boss_tag = " [BOSS MODE VERIFIED]" if (is_owner and st.session_state.boss_mode_active) else ""

CHAR_PROFILES = {
    "JIYA": {
        "title": "JIYA AI",
        "subtitle": "Warm, Caring & Intelligent Female Assistant",
        "default_avatar": "jiya.png",
        "custom_key": "custom_jiya_avatar",
        "emoji": "💗",
        "accent": "#ec4899",
        "bg": "linear-gradient(135deg, #250618 0%, #3f0d2b 52%, #180714 100%)",
        "card_bg": "rgba(48, 12, 34, 0.88)",
        "hero_bg": "linear-gradient(120deg, #9d174d, #db2777, #f472b6)",
        "border": "rgba(244, 114, 182, 0.38)",
        "welcome": f"Namaste {display_name}! Main JIYA hoon. Bol kar ya likh kar bataiye, aaj kya madad karun?",
        "prompt": (
            f"You are JIYA, a caring, polite, intelligent Indian female personal AI assistant speaking with {display_name}{boss_tag}. "
            f"Preferred reply language: {prefs.get('language_mode', 'Hinglish')}. "
            "Use natural, clear Hindi/Hinglish sentences with proper punctuation so text-to-speech reads every word smoothly."
        ),
    },
    "KILL": {
        "title": "KILL AI",
        "subtitle": "Confident, Sharp & Tactical Male Assistant",
        "default_avatar": "kill.png",
        "custom_key": "custom_kill_avatar",
        "emoji": "⚡",
        "accent": "#0ea5e9",
        "bg": "linear-gradient(135deg, #040d1f 0%, #0a1e44 55%, #051026 100%)",
        "card_bg": "rgba(10, 27, 60, 0.88)",
        "hero_bg": "linear-gradient(120deg, #0f172a, #1d4ed8, #0284c7)",
        "border": "rgba(56, 189, 248, 0.40)",
        "welcome": f"Hello {display_name}! Main KILL hoon, system ready hai. Batao kya kaam karna hai?",
        "prompt": (
            f"You are KILL, a confident, sharp, helpful Indian male personal AI assistant speaking with {display_name}{boss_tag}. "
            f"Preferred reply language: {prefs.get('language_mode', 'Hinglish')}. "
            "Use natural, clear Hindi/Hinglish sentences with proper punctuation so text-to-speech reads every word smoothly."
        ),
    },
}

cfg = CHAR_PROFILES[char_mode]
accent = cfg["accent"]

if "chats" not in user_rec:
    user_rec["chats"] = {"JIYA": [], "KILL": []}
if not user_rec["chats"].get(char_mode):
    user_rec["chats"][char_mode] = [
        {"role": "assistant", "content": cfg["welcome"], "time": datetime.now().strftime("%I:%M %p"), "engine": "Ready"}
    ]

# ---------------- STYLING ----------------
st.markdown(
    f"""
    <style>
    .stApp {{ background: {cfg["bg"]}; color: #f8fafc; }}
    .block-container {{ max-width: 1380px; padding-top: 1rem; padding-bottom: 2rem; }}
    label, p, span, div, h1, h2, h3, h4 {{ color: #f8fafc; }}
    div[data-testid="stTextInput"] input,
    div[data-testid="stTextArea"] textarea,
    div[data-testid="stSelectbox"] div[data-baseweb="select"] > div {{
        background-color: #0f172a !important;
        color: #ffffff !important;
        caret-color: #ffffff !important;
        border: 1px solid {cfg["border"]} !important;
        border-radius: 12px !important;
    }}
    .hero-box {{
        display: flex; align-items: center; gap: 1.1rem;
        padding: 1.1rem 1.4rem; border-radius: 22px;
        background: {cfg["hero_bg"]};
        border: 1px solid rgba(255,255,255,0.25);
        box-shadow: 0 12px 32px rgba(0,0,0,0.35);
        margin-bottom: 0.9rem;
    }}
    .avatar-pic {{
        width: 80px; height: 80px; border-radius: 50%;
        object-fit: cover; border: 3px solid #fff; flex-shrink: 0;
    }}
    .panel-card {{
        background: {cfg["card_bg"]};
        border: 1px solid {cfg["border"]};
        border-radius: 18px;
        padding: 1rem;
        margin-bottom: 0.85rem;
    }}
    [data-testid="stChatMessage"] {{
        background: {cfg["card_bg"]} !important;
        border: 1px solid {cfg["border"]} !important;
        border-radius: 16px !important;
    }}
    div.stButton > button {{
        background-color: rgba(15, 23, 42, 0.9) !important;
        color: #ffffff !important;
        border: 1px solid {accent} !important;
        border-radius: 12px !important;
        font-weight: 600 !important;
    }}
    div.stButton > button:hover {{
        background-color: {accent} !important;
        color: #ffffff !important;
    }}
    </style>
    """,
    unsafe_allow_html=True,
)

# ---------------- AI BACKEND ----------------
GROQ_API_KEY = get_secret("GROQ_API_KEY", "")
GEMINI_API_KEY = get_secret("GEMINI_API_KEY", "")
GROQ_MODEL = "openai/gpt-oss-120b"
GEMINI_MODEL = "gemini-3.5-flash-lite"
OLLAMA_URL = "http://localhost:11434"
LOCAL_MODEL = "llama3.2:3b"


def ask_groq(text, history):
    if not GROQ_API_KEY:
        raise RuntimeError("GROQ_API_KEY missing")
    msgs = [{"role": "system", "content": cfg["prompt"]}]
    for m in history[-8:]:
        msgs.append({"role": "user" if m["role"] == "user" else "assistant", "content": m["content"]})
    msgs.append({"role": "user", "content": text})
    r = requests.post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={"Authorization": f"Bearer {GROQ_API_KEY}", "Content-Type": "application/json"},
        json={"model": GROQ_MODEL, "messages": msgs, "temperature": 0.65, "max_tokens": 900},
        timeout=30,
    )
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"]


def ask_gemini(text, history):
    if genai is None or not GEMINI_API_KEY:
        raise RuntimeError("GEMINI_API_KEY missing")
    client = genai.Client(api_key=GEMINI_API_KEY)
    prior = "\n".join(
        (f"{display_name}: " if m["role"] == "user" else f"{char_mode}: ") + m["content"]
        for m in history[-6:]
    )
    prompt_full = f"{cfg['prompt']}\n\n" + (f"History:\n{prior}\n\n" if prior else "") + f"{display_name}: {text}"
    res = client.models.generate_content(model=GEMINI_MODEL, contents=prompt_full)
    return res.text or "Kripya apna prashn dobara likhein."


def ask_ollama(text, history):
    ctx = [{"role": "system", "content": cfg["prompt"]}]
    for m in history[-8:]:
        ctx.append({"role": "user" if m["role"] == "user" else "assistant", "content": m["content"]})
    ctx.append({"role": "user", "content": text})
    r = requests.post(
        f"{OLLAMA_URL.rstrip('/')}/api/chat",
        json={"model": LOCAL_MODEL, "messages": ctx, "stream": False},
        timeout=45,
    )
    r.raise_for_status()
    return r.json()["message"]["content"]


def get_ai_response(user_text, history):
    errors = []
    for name, fn in [("Groq", ask_groq), ("Gemini", ask_gemini), ("Ollama Local", ask_ollama)]:
        try:
            return fn(user_text, history), f"{char_mode} · {name}"
        except Exception as e:
            errors.append(f"{name}: {str(e)[:60]}")
    return (
        "Abhi koi AI provider connect nahi ho paaya. Kripya apna internet ya API Secrets check karein.\n\n"
        f"**Details:** `{' | '.join(errors)}`",
        "Offline / Error",
    )


def process_user_submission(raw_text):
    clean_text = raw_text.strip()
    if not clean_text:
        return

    # Prevent duplicate message submission within 3 seconds
    msg_hash = hashlib.md5(f"{user_key}:{char_mode}:{clean_text}".encode("utf-8")).hexdigest()
    now_ts = time.time()
    if msg_hash == st.session_state.last_msg_hash and (now_ts - st.session_state.last_msg_time) < 3.0:
        return
    st.session_state.last_msg_hash = msg_hash
    st.session_state.last_msg_time = now_ts

    chat_list = user_rec["chats"][char_mode]
    chat_list.append({"role": "user", "content": clean_text, "time": datetime.now().strftime("%I:%M %p")})

    # Check if this is a PC Control voice/text command
    pc_cmd = parse_pc_voice_command(clean_text)
    if pc_cmd:
        if not (is_owner and perms.get("pc_control", False)):
            ans = "🔒 PC Control sirf authenticated Owner ke liye allowed hai. Pehle Boss Mode / Owner ID se login karein."
            eng = "Security Guard"
        elif not st.session_state.agent_connected:
            ans = (
                f"🖥️ Command samajh aa gayi (**{pc_cmd['label']}**), lekin Windows PC Agent abhi connected nahi hai. "
                "Neeche **🖥️ PC Control** tab mein jaakar PC Agent connect karein."
            )
            eng = "PC Agent Offline"
        else:
            try:
                res = call_pc_agent(st.session_state.agent_url, st.session_state.agent_token, "/execute", pc_cmd)
                if res.get("image_b64"):
                    st.session_state.latest_screen_b64 = res["image_b64"]
                ans = f"✅ PC Command Executed: **{pc_cmd['label']}** — {res.get('message', 'Done')}"
                eng = "PC Agent · Verified"
            except Exception as e:
                ans = f"❌ PC Agent command fail hui: `{e}`"
                eng = "PC Agent Error"
    else:
        with st.spinner(f"{char_mode} jawab taiyar kar raha hai..."):
            ans, eng = get_ai_response(clean_text, chat_list[:-1])

    chat_list.append({"role": "assistant", "content": ans, "time": datetime.now().strftime("%I:%M %p"), "engine": eng})
    st.session_state.speak_text = ans
    st.session_state.speak_nonce += 1
    st.session_state.draft_input = ""
    save_users_db(db)


# ---------------- SIDEBAR ----------------
with st.sidebar:
    st.markdown(f"### 💗⚡ JIYA & KILL AI\n**User:** `{display_name}` ({'Owner' if is_owner else 'Member'})")
    if is_owner:
        if st.session_state.boss_mode_active:
            st.success("👑 BOSS MODE: ACTIVE")
            if st.button("Deactivate Boss Mode", use_container_width=True):
                st.session_state.boss_mode_active = False
                st.rerun()
        else:
            boss_pin_check = st.text_input("Verify Owner PIN for Boss Mode", type="password", key="boss_pin_box")
            if st.button("👑 Unlock Boss Mode", use_container_width=True):
                if verify_pin(boss_pin_check, user_rec["pin_hash"]):
                    st.session_state.boss_mode_active = True
                    st.rerun()
                else:
                    st.error("Invalid Owner PIN!")

    st.divider()
    if st.button("🚪 Logout", use_container_width=True):
        st.session_state.current_user = None
        st.session_state.boss_mode_active = False
        st.rerun()

    if st.button(f"🧹 Clear {char_mode} Chat", use_container_width=True):
        user_rec["chats"][char_mode] = [
            {"role": "assistant", "content": cfg["welcome"], "time": datetime.now().strftime("%I:%M %p"), "engine": "Fresh Chat"}
        ]
        st.session_state.speak_text = ""
        save_users_db(db)
        st.rerun()


# ---------------- HEADER BANNER ----------------
avatar_file = prefs.get(cfg["custom_key"]) or cfg["default_avatar"]
avatar_uri = img_to_data_uri(avatar_file)
avatar_tag = (
    f'<img src="{avatar_uri}" class="avatar-pic">'
    if avatar_uri
    else f'<div style="width:80px;height:80px;border-radius:50%;background:rgba(255,255,255,0.2);display:flex;align-items:center;justify-content:center;font-size:36px;border:2px solid #fff;">{cfg["emoji"]}</div>'
)
boss_badge = " · 👑 BOSS MODE" if st.session_state.boss_mode_active else ""
agent_badge = " · 🟢 PC Connected" if st.session_state.agent_connected else " · ⚪ PC Offline"

st.markdown(
    f"""
    <div class="hero-box">
        {avatar_tag}
        <div>
            <h2 style="margin:0;font-size:1.7rem;">{cfg["title"]}</h2>
            <p style="margin:0.2rem 0 0.4rem 0;opacity:0.95;">{cfg["subtitle"]}</p>
            <span style="background:rgba(0,0,0,0.3);padding:3px 10px;border-radius:999px;font-size:0.78rem;">
                👤 {display_name}{boss_badge}{agent_badge}
            </span>
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

# ---------------- MAIN NAVIGATION TABS ----------------
tab_chat, tab_pc, tab_settings = st.tabs(
    ["💬 AI Chat & Voice-to-Text", "🖥️ AnyDesk-Like PC Control", "⚙️ Settings & Permissions"]
)

# ==============================================================================
# TAB 1: CHAT + EDITABLE VOICE-TO-TEXT + HINDI TTS
# ==============================================================================
with tab_chat:
    left_chat, right_voice = st.columns([2.25, 1.15], gap="large")

    with right_voice:
        st.markdown('<div class="panel-card">', unsafe_allow_html=True)
        st.markdown("### 🎭 Switch AI Character")
        c_j, c_k = st.columns(2)
        with c_j:
            if st.button("💗 JIYA (Girl)", use_container_width=True, type="primary" if char_mode == "JIYA" else "secondary"):
                if char_mode != "JIYA":
                    prefs["character"] = "JIYA"
                    user_rec["chats"]["JIYA"] = [
                        {"role": "assistant", "content": CHAR_PROFILES["JIYA"]["welcome"], "time": datetime.now().strftime("%I:%M %p"), "engine": "Fresh Chat"}
                    ]
                    st.session_state.speak_text = CHAR_PROFILES["JIYA"]["welcome"]
                    st.session_state.speak_nonce += 1
                    save_users_db(db)
                    st.rerun()
        with c_k:
            if st.button("⚡ KILL (Boy)", use_container_width=True, type="primary" if char_mode == "KILL" else "secondary"):
                if char_mode != "KILL":
                    prefs["character"] = "KILL"
                    user_rec["chats"]["KILL"] = [
                        {"role": "assistant", "content": CHAR_PROFILES["KILL"]["welcome"], "time": datetime.now().strftime("%I:%M %p"), "engine": "Fresh Chat"}
                    ]
                    st.session_state.speak_text = CHAR_PROFILES["KILL"]["welcome"]
                    st.session_state.speak_nonce += 1
                    save_users_db(db)
                    st.rerun()

        st.divider()
        st.markdown("### 🔊 AI Voice Output (TTS)")
        spk_btn = "🔊 Speaker: ON" if prefs.get("speaker_on", True) else "🔇 Speaker: OFF"
        if st.button(spk_btn, use_container_width=True):
            prefs["speaker_on"] = not prefs.get("speaker_on", True)
            save_users_db(db)
            st.rerun()

        prefs["tts_lang"] = st.selectbox(
            "Speech Recognition & TTS Language",
            ["hi-IN", "en-IN", "en-US"],
            index=["hi-IN", "en-IN", "en-US"].index(prefs.get("tts_lang", "hi-IN")),
        )
        prefs["voice_speed"] = st.slider("Voice Speed", 0.75, 1.35, float(prefs.get("voice_speed", 1.0)), 0.05)
        prefs["voice_volume"] = st.slider("Volume", 0.2, 1.0, float(prefs.get("voice_volume", 1.0)), 0.1)

        tts_text = normalize_hindi_for_tts(st.session_state.speak_text) if prefs.get("speaker_on", True) else ""
        sample_tts = normalize_hindi_for_tts(
            "नमस्ते! मैं जिया हूँ। मेरी आवाज़ अब हर शब्द को बिल्कुल साफ और सही उच्चारण के साथ पढ़ेगी।"
            if char_mode == "JIYA"
            else "नमस्ते! मैं किल हूँ। सिस्टम तैयार है, बताइए क्या काम करना है?"
        )

        tts_widget = f"""
        <div style="font-family:sans-serif;background:#0f172a;border:1px solid {accent};border-radius:12px;padding:9px;color:#fff;">
          <select id="vSel" style="width:100%;padding:5px;border-radius:8px;background:#1e293b;color:#fff;border:1px solid #475569;margin-bottom:7px;"></select>
          <div style="display:flex;gap:6px;">
            <button id="bPlay" style="flex:1;padding:6px;border:none;border-radius:8px;background:{accent};color:#fff;font-weight:600;cursor:pointer;">▶ Test Voice</button>
            <button id="bStop" style="padding:6px 10px;border:1px solid #64748b;border-radius:8px;background:transparent;color:#fff;cursor:pointer;">⏹ Stop</button>
          </div>
          <div id="vMsg" style="font-size:11px;color:#cbd5e1;margin-top:5px;"></div>
        </div>
        <script>
          const synth = window.speechSynthesis;
          const vSel = document.getElementById('vSel');
          const vMsg = document.getElementById('vMsg');
          const mode = {json.dumps(char_mode)};
          const langPref = {json.dumps(prefs.get('tts_lang', 'hi-IN'))};
          const rate = {float(prefs.get('voice_speed', 1.0))};
          const vol = {float(prefs.get('voice_volume', 1.0))};
          const textToSpeak = {json.dumps(tts_text)};
          const nonce = {st.session_state.speak_nonce};
          let pitchTune = mode === 'KILL' ? 0.85 : 1.06;

          function initVoices() {{
            const voices = synth.getVoices();
            vSel.innerHTML = '';
            if (!voices.length) return;
            let best = 0, bestScore = -999;
            voices.forEach((v, i) => {{
              const opt = document.createElement('option');
              opt.value = i;
              opt.textContent = v.name + ' (' + v.lang + ')';
              vSel.appendChild(opt);
              const n = (v.name + ' ' + v.lang).toLowerCase();
              let s = 0;
              if (n.includes('hi-in') || n.includes('hindi') || n.includes('हिन्दी')) s += 60;
              else if (n.includes('en-in') || n.includes('india')) s += 35;
              if (n.includes('natural') || n.includes('online') || n.includes('google')) s += 25;
              if (mode === 'JIYA') {{
                if (n.includes('swara') || n.includes('neerja') || n.includes('heera') || n.includes('zira') || n.includes('female')) s += 40;
              }} else {{
                if (n.includes('madhur') || n.includes('prabhat') || n.includes('hemant') || n.includes('ravi') || n.includes('david') || n.includes('male')) s += 45;
              }}
              if (s > bestScore) {{ bestScore = s; best = i; }}
            }});
            vSel.selectedIndex = best;
            const chosen = voices[best] ? voices[best].name.toLowerCase() : '';
            if (mode === 'KILL' && !(chosen.includes('madhur') || chosen.includes('prabhat') || chosen.includes('ravi') || chosen.includes('david') || chosen.includes('male'))) {{
              pitchTune = 0.75;
            }}
            vMsg.textContent = 'Voice: ' + (voices[best] ? voices[best].name : 'System');
          }}

          function speakChunks(fullText) {{
            if (!fullText || !synth) return;
            synth.cancel();
            const chunks = fullText.match(/[^.?!]+[.?!]*/g) || [fullText];
            const voices = synth.getVoices();
            chunks.forEach((chunk) => {{
              const clean = chunk.trim();
              if (!clean) return;
              const u = new SpeechSynthesisUtterance(clean);
              if (voices[vSel.value]) {{
                u.voice = voices[vSel.value];
                u.lang = voices[vSel.value].lang || langPref;
              }} else {{
                u.lang = langPref;
              }}
              u.rate = rate;
              u.volume = vol;
              u.pitch = pitchTune;
              synth.speak(u);
            }});
          }}

          initVoices();
          if (speechSynthesis.onvoiceschanged !== undefined) speechSynthesis.onvoiceschanged = initVoices;
          document.getElementById('bPlay').onclick = () => speakChunks({json.dumps(sample_tts)});
          document.getElementById('bStop').onclick = () => synth.cancel();

          if (textToSpeak && window.lastNonce !== nonce) {{
            window.lastNonce = nonce;
            setTimeout(() => speakChunks(textToSpeak), 250);
          }}
        </script>
        """
        components.html(tts_widget, height=130)
        st.markdown("</div>", unsafe_allow_html=True)

    with left_chat:
        for msg in user_rec["chats"][char_mode]:
            av = cfg["emoji"] if msg["role"] == "assistant" else "👤"
            with st.chat_message(msg["role"], avatar=av):
                st.markdown(msg["content"])
                meta = " · ".join(filter(None, [msg.get("time", ""), msg.get("engine", "")]))
                if meta:
                    st.caption(meta)

        st.markdown('<div class="panel-card">', unsafe_allow_html=True)
        st.markdown("#### 🎙️ Voice-to-Text (Bol Kar Likhein — Editable Before Sending)")

        # Browser Web Speech Recognition -> Injects directly into Streamlit Text Area!
        stt_lang = prefs.get("tts_lang", "hi-IN")
        stt_html = f"""
        <div style="font-family:sans-serif;display:flex;flex-wrap:wrap;align-items:center;gap:8px;background:#0f172a;padding:10px;border-radius:12px;border:1px solid {accent};color:#fff;">
          <button id="btnStart" style="padding:7px 14px;border:none;border-radius:9px;background:#16a34a;color:#fff;font-weight:600;cursor:pointer;">🎙️ Start Recording</button>
          <button id="btnStopRec" style="padding:7px 14px;border:none;border-radius:9px;background:#dc2626;color:#fff;font-weight:600;cursor:pointer;" disabled>⏹ Stop</button>
          <button id="btnCancel" style="padding:7px 14px;border:1px solid #64748b;border-radius:9px;background:transparent;color:#fff;cursor:pointer;">✖ Cancel</button>
          <span id="recStatus" style="font-size:12px;color:#cbd5e1;margin-left:4px;">Ready (Hindi / English / Hinglish)</span>
        </div>
        <script>
          const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
          const btnStart = document.getElementById('btnStart');
          const btnStop = document.getElementById('btnStopRec');
          const btnCancel = document.getElementById('btnCancel');
          const status = document.getElementById('recStatus');
          let rec = null;
          let finalTranscript = '';
          let cancelled = false;

          function pushToStreamlitBox(textVal) {{
            const areas = window.parent.document.querySelectorAll('textarea');
            for (const ta of areas) {{
              if (ta.placeholder && ta.placeholder.includes('Yahan bol kar ya type karke')) {{
                const nativeSetter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value').set;
                nativeSetter.call(ta, textVal);
                ta.dispatchEvent(new Event('input', {{ bubbles: true }}));
                ta.focus();
                break;
              }}
            }}
          }}

          if (!SpeechRec) {{
            status.textContent = '⚠️ Speech Recognition is browser mein supported nahi hai (Chrome/Edge use karein).';
            btnStart.disabled = true;
          }} else {{
            rec = new SpeechRec();
            rec.lang = {json.dumps(stt_lang)};
            rec.continuous = true;
            rec.interimResults = true;

            rec.onstart = () => {{
              cancelled = false;
              btnStart.disabled = true;
              btnStop.disabled = false;
              status.textContent = '🔴 Listening... Hindi ya English mein bolein';
              status.style.color = '#f87171';
            }};

            rec.onresult = (event) => {{
              if (cancelled) return;
              let interim = '';
              for (let i = event.resultIndex; i < event.results.length; ++i) {{
                if (event.results[i].isFinal) {{
                  finalTranscript += event.results[i][0].transcript + ' ';
                }} else {{
                  interim += event.results[i][0].transcript;
                }}
              }}
              pushToStreamlitBox((finalTranscript + interim).trim());
            }};

            rec.onerror = (e) => {{
              status.textContent = '⚠️ Mic Error: ' + e.error + ' (Mic permission allow karein)';
              status.style.color = '#fbbf24';
              btnStart.disabled = false;
              btnStop.disabled = true;
            }};

            rec.onend = () => {{
              btnStart.disabled = false;
              btnStop.disabled = true;
              if (!cancelled) {{
                status.textContent = '✅ Text box mein likh diya gaya hai! Edit karke Send dabayein.';
                status.style.color = '#4ade80';
              }}
            }};

            btnStart.onclick = () => {{
              finalTranscript = '';
              try {{ rec.start(); }} catch(e) {{}}
            }};
            btnStop.onclick = () => {{
              try {{ rec.stop(); }} catch(e) {{}}
            }};
            btnCancel.onclick = () => {{
              cancelled = true;
              finalTranscript = '';
              try {{ rec.stop(); }} catch(e) {{}}
              pushToStreamlitBox('');
              status.textContent = '✖ Recording cancelled.';
              status.style.color = '#94a3b8';
            }};
          }}
        </script>
        """
        components.html(stt_html, height=62)

        with st.form("editable_chat_form", clear_on_submit=True):
            user_msg_box = st.text_area(
                "Message Box (Edit text before sending)",
                value=st.session_state.draft_input,
                height=78,
                placeholder="Yahan bol kar ya type karke apna message likhein (Hindi / Hinglish / English)...",
                label_visibility="collapsed",
            )
            b_send, b_clear = st.columns([3, 1])
            with b_send:
                submitted = st.form_submit_button("📤 Send Message", use_container_width=True, type="primary")
            with b_clear:
                cleared = st.form_submit_button("Clear Box", use_container_width=True)

            if cleared:
                st.session_state.draft_input = ""
                st.rerun()
            if submitted and user_msg_box.strip():
                process_user_submission(user_msg_box)
                st.rerun()

        st.markdown("</div>", unsafe_allow_html=True)


# ==============================================================================
# TAB 2: ANYDESK-LIKE AUTHENTICATED WINDOWS PC CONTROL
# ==============================================================================
with tab_pc:
    st.markdown('<div class="panel-card">', unsafe_allow_html=True)
    st.markdown("### 🖥️ Authenticated Windows PC Agent (AnyDesk-Style Remote Control)")

    if not (is_owner and perms.get("pc_control", False)):
        st.error("🔒 Access Denied: PC Control sirf verified Owner account ke liye enabled hai.")
    else:
        st.info(
            "Security Policy: PC Agent tabhi kaam karega jab aap apne Windows PC par `pc_agent.py` chala kar "
            "Owner Consent enable karenge aur neeche Token daal kar connect karenge."
        )

        col_a, col_b, col_c = st.columns([1.6, 1.6, 1])
        with col_a:
            st.session_state.agent_url = st.text_input(
                "PC Agent URL", value=st.session_state.agent_url, placeholder="http://127.0.0.1:8765"
            )
        with col_b:
            st.session_state.agent_token = st.text_input(
                "Agent Security Token", value=st.session_state.agent_token, type="password"
            )
        with col_c:
            st.write("")
            st.write("")
            if not st.session_state.agent_connected:
                if st.button("🔌 Connect Agent", use_container_width=True, type="primary"):
                    try:
                        info = call_pc_agent(st.session_state.agent_url, st.session_state.agent_token, "/status")
                        st.session_state.agent_connected = True
                        st.session_state.agent_info = info
                        st.success("PC Agent Connected!")
                        st.rerun()
                    except Exception as e:
                        st.error(f"Connection Failed: {e}")
            else:
                if st.button("🔌 Disconnect", use_container_width=True):
                    st.session_state.agent_connected = False
                    st.rerun()

        if st.session_state.agent_connected:
            info = st.session_state.agent_info
            st.success(
                f"🟢 Connected Device: **{info.get('hostname', 'Windows-PC')}** | "
                f"OS: **{info.get('os', 'Windows 10')}** | Screen: **{info.get('screen_size', 'Unknown')}**"
            )

            # Emergency Stop Control Button
            if st.button("🛑 EMERGENCY STOP CONTROL (Lock Agent Immediately)", use_container_width=True):
                try:
                    call_pc_agent(st.session_state.agent_url, st.session_state.agent_token, "/emergency_stop")
                except Exception:
                    pass
                st.session_state.agent_connected = False
                st.warning("🛑 Emergency Stop triggered! PC Agent locked.")
                st.rerun()

            scr_col, ctrl_col = st.columns([1.65, 1.15], gap="large")
            with scr_col:
                st.markdown("#### 📺 Live Screen View")
                if st.button("🔄 Refresh Screen", use_container_width=True):
                    try:
                        res = call_pc_agent(
                            st.session_state.agent_url, st.session_state.agent_token, "/execute", {"action": "screenshot"}
                        )
                        st.session_state.latest_screen_b64 = res.get("image_b64", "")
                    except Exception as e:
                        st.error(f"Screen error: {e}")

                if st.session_state.latest_screen_b64:
                    st.image(
                        base64.b64decode(st.session_state.latest_screen_b64),
                        caption="Live Windows Desktop Snapshot",
                        use_container_width=True,
                    )
                else:
                    st.caption("Click 'Refresh Screen' to view your desktop.")

            with ctrl_col:
                st.markdown("#### 🖱️ Mouse, Keyboard & App Actions")
                q_app1, q_app2 = st.columns(2)
                with q_app1:
                    if st.button("📝 Open Notepad", use_container_width=True):
                        call_pc_agent(st.session_state.agent_url, st.session_state.agent_token, "/execute", {"action": "open_app", "target": "notepad"})
                    if st.button("🌐 Open Chrome", use_container_width=True):
                        call_pc_agent(st.session_state.agent_url, st.session_state.agent_token, "/execute", {"action": "open_app", "target": "chrome"})
                with q_app2:
                    if st.button("🧮 Calculator", use_container_width=True):
                        call_pc_agent(st.session_state.agent_url, st.session_state.agent_token, "/execute", {"action": "open_app", "target": "calc"})
                    if st.button("🖥️ Show Desktop", use_container_width=True):
                        call_pc_agent(st.session_state.agent_url, st.session_state.agent_token, "/execute", {"action": "hotkey", "keys": ["win", "d"]})

                st.markdown("**Mouse Click (X, Y Coordinates)**")
                mx, my = st.columns(2)
                with mx:
                    click_x = st.number_input("X", min_value=0, max_value=3840, value=500, step=20)
                with my:
                    click_y = st.number_input("Y", min_value=0, max_value=2160, value=500, step=20)
                if st.button("🖱️ Move & Left Click", use_container_width=True):
                    call_pc_agent(
                        st.session_state.agent_url, st.session_state.agent_token, "/execute", {"action": "click", "x": int(click_x), "y": int(click_y)}
                    )
                    st.success(f"Clicked at ({click_x}, {click_y})")

                st.markdown("**Remote Keyboard Typing**")
                remote_txt = st.text_input("Text to type on PC", key="remote_type_box")
                if st.button("⌨️ Type on PC", use_container_width=True) and remote_txt:
                    call_pc_agent(
                        st.session_state.agent_url, st.session_state.agent_token, "/execute", {"action": "type_text", "text": remote_txt}
                    )
                    st.success("Typed on PC!")

                st.markdown("**Sensitive Action (Requires Confirmation)**")
                del_path = st.text_input("File path to delete (Authorized folder only)", placeholder="C:\\Users\\hp\\Desktop\\test.txt")
                if st.button("🗑️ Request File Delete", use_container_width=True) and del_path.strip():
                    st.session_state.pending_confirm_cmd = {"action": "delete_file", "path": del_path.strip()}

                if st.session_state.pending_confirm_cmd:
                    st.warning(f"⚠️ Confirm permanent delete: `{st.session_state.pending_confirm_cmd['path']}`?")
                    cy, cn = st.columns(2)
                    with cy:
                        if st.button("✅ Yes, Confirm Delete", use_container_width=True):
                            try:
                                r = call_pc_agent(
                                    st.session_state.agent_url, st.session_state.agent_token, "/execute", st.session_state.pending_confirm_cmd
                                )
                                st.success(r.get("message", "Deleted"))
                            except Exception as e:
                                st.error(f"Failed: {e}")
                            st.session_state.pending_confirm_cmd = None
                            st.rerun()
                    with cn:
                        if st.button("❌ Cancel", use_container_width=True):
                            st.session_state.pending_confirm_cmd = None
                            st.rerun()

    st.markdown("</div>", unsafe_allow_html=True)


# ==============================================================================
# TAB 3: SETTINGS, AVATAR UPLOAD & USER PERMISSIONS
# ==============================================================================
with tab_settings:
    st.markdown('<div class="panel-card">', unsafe_allow_html=True)
    st.markdown("### ⚙️ Profile, Avatar & Security Settings")

    prefs["language_mode"] = st.selectbox(
        "AI Response Language Style",
        ["Hinglish", "Hindi", "English"],
        index=["Hinglish", "Hindi", "English"].index(prefs.get("language_mode", "Hinglish")),
    )

    if is_owner:
        st.markdown("#### 🖼️ Change AI Host Avatars (Owner Only)")
        up_j, up_k = st.columns(2)
        with up_j:
            f_jiya = st.file_uploader("Upload JIYA Avatar (PNG/JPG)", type=["png", "jpg", "jpeg"], key="up_jiya_file")
            if f_jiya:
                p = os.path.join(CUSTOM_AVATAR_DIR, "jiya_custom.png")
                with open(p, "wb") as out:
                    out.write(f_jiya.getvalue())
                prefs["custom_jiya_avatar"] = p
                save_users_db(db)
                st.success("JIYA avatar updated!")
        with up_k:
            f_kill = st.file_uploader("Upload KILL Avatar (PNG/JPG)", type=["png", "jpg", "jpeg"], key="up_kill_file")
            if f_kill:
                p = os.path.join(CUSTOM_AVATAR_DIR, "kill_custom.png")
                with open(p, "wb") as out:
                    out.write(f_kill.getvalue())
                prefs["custom_kill_avatar"] = p
                save_users_db(db)
                st.success("KILL avatar updated!")

        st.divider()
        st.markdown("#### 👥 Manage Authorized Users & Permissions")
        for u_k, u_obj in db.items():
            if u_obj.get("role") == "owner":
                continue
            c_u1, c_u2 = st.columns([2, 1])
            with c_u1:
                st.write(f"User: **{u_obj['display_name']}** (`{u_k}`)")
            with c_u2:
                allow_pc = st.checkbox(
                    "Allow PC Control",
                    value=bool(u_obj.get("permissions", {}).get("pc_control", False)),
                    key=f"perm_{u_k}",
                )
                u_obj.setdefault("permissions", {})["pc_control"] = allow_pc

    if st.button("💾 Save All Settings", use_container_width=True, type="primary"):
        save_users_db(db)
        st.success("Settings saved securely!")

    st.markdown("</div>", unsafe_allow_html=True)

