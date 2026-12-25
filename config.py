"""Minimal config loader for the Discord sharing demo.

Loads .env and exposes only the settings the Discord bridge needs.
This is a trimmed copy of the full project's config.py — enough to run
input/discord_bot.py standalone, nothing more.
"""
import os

_HERE = os.path.dirname(os.path.abspath(__file__))
_ENV_FILE = os.path.join(_HERE, ".env")

try:
    from dotenv import load_dotenv
    # This folder's .env (interpolate=False: values are read literally;
    # python-dotenv would otherwise replace "${...}" inside a value).
    load_dotenv(dotenv_path=_ENV_FILE, interpolate=False)
except ImportError:
    # .env is optional (settings can come from the OS environment), but if
    # there IS one, say it's being ignored instead of running without a token.
    if os.path.exists(_ENV_FILE):
        print("[Discord kit] python-dotenv isn't installed, so the settings in .env are "
              "being IGNORED. Fix: python -m pip install -r requirements.txt")


def _num(name, default, kind=int):
    """A number setting from .env. A typo (or a blank value) is reported and
    the default used, instead of a crash before anything starts."""
    raw = os.getenv(name, "").strip()
    if not raw:
        return kind(default)
    try:
        return kind(raw)
    except ValueError:
        print(f"Warning: {name}={raw!r} in .env isn't a valid number; using {default}.")
        return kind(default)


# --- Discord ---
DISCORD_BOT_TOKEN = os.getenv("DISCORD_BOT_TOKEN", "").strip()
DISCORD_TEXT_CHANNEL_IDS = [
    int(x) for x in os.getenv("DISCORD_TEXT_CHANNEL_IDS", "").replace(" ", "").split(",")
    if x.strip().lstrip("-").isdigit()
]
# Voice channel the demo joins at start (digits; blank/0 = only with !join).
_vc_id = os.getenv("DISCORD_VOICE_CHANNEL_ID", "").strip()
DISCORD_VOICE_CHANNEL_ID = int(_vc_id) if _vc_id.isdigit() else 0
DISCORD_OWNER_NAME = os.getenv("DISCORD_OWNER_NAME", "").strip()
# Your own Discord user ID (Developer Mode on, right-click yourself > Copy User
# ID). Identifies you for owner-only things such as the demo's !join/!leave.
# A display name can't: anyone can change theirs to match yours.
DISCORD_OWNER_ID = os.getenv("DISCORD_OWNER_ID", "").strip()
# (DISCORD_BATCH_SIZE / DISCORD_FLUSH_SECONDS were removed: nothing used them -
# every gated message goes straight to on_text. Batch in your own bot if needed.)
DISCORD_VC_LISTEN = os.getenv("DISCORD_VC_LISTEN", "0") == "1"

# --- Wake words / voice ---
WAKE_WORDS = [w.strip().lower() for w in os.getenv("WAKE_WORDS", "bot name,bot").split(",") if w.strip()]
WAKE_ACTIVE_WINDOW = _num("WAKE_ACTIVE_WINDOW", "8")
WAKE_PARTIAL_ARM = os.getenv("WAKE_PARTIAL_ARM", "0") == "1"

# --- Vosk ---
# Blank = models/vosk-model-small-en-us in this folder. A relative path is
# taken from this folder too (it used to depend on where you started it from).
VOSK_MODEL_PATH = (os.getenv("VOSK_MODEL_PATH", "").strip()
                   or os.path.join("models", "vosk-model-small-en-us"))
if not os.path.isabs(VOSK_MODEL_PATH):
    VOSK_MODEL_PATH = os.path.join(_HERE, VOSK_MODEL_PATH)

# --- Other ---
IGNORED_USERS = [u.strip().lower() for u in os.getenv("IGNORED_USERS", "").split(",") if u.strip()]
