"""Interactive setup for the Discord kit: asks a few questions, writes .env.

Run by setup_discord_gui.bat, or directly:  python setup_wizard.py
- Other lines already in .env (your own settings, comments) are kept.
- Uses only the Python standard library, so it works before `pip install`.
- Press Enter to keep the value shown in [brackets]. Type - to clear a value.
- Secrets (passwords, tokens) are not shown while you type them.
- Exits with code 1 and writes nothing if setup is cancelled or fails, so the
  .bat file knows not to launch the GUI.

Replaces the multi-line `python -c "..."` the .bat used before: cmd.exe can't
pass a multi-line string, so the settings were never actually written.
"""
import getpass
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ENV_PATH = os.path.join(HERE, ".env")
HEADER = ["# Discord bridge configuration - written by setup_discord_gui.bat / discord_gui.py",
          "# Edit by hand or re-run setup_discord_gui.bat to change values.",
          ""]

# (key, question, default, kind[, options])
QUESTIONS = [
    ("DISCORD_BOT_TOKEN", "Discord bot token (Developer Portal > Bot > Token)", "", "secret"),
    ("DISCORD_TEXT_CHANNEL_IDS", "Allowed text channel IDs (comma-separated)", "", "idlist"),
    ("DISCORD_OWNER_NAME", "Owner display name (optional)", "", "text"),
    ("DISCORD_VOICE_CHANNEL_ID", "Voice channel ID to join at start (optional)", "", "id"),
    ("DISCORD_VC_LISTEN", "Enable voice-channel listening?", "0", "yesno"),
    ("VOSK_MODEL_PATH", "Vosk model path", "models/vosk-model-small-en-us", "text"),
    ("WAKE_WORDS", "Wake words (comma-separated)", "bot name,bot", "text"),
    ("WAKE_ACTIVE_WINDOW", "Active window seconds", "8", "count"),
    ("WAKE_PARTIAL_ARM", "Partial arm?", "0", "yesno"),
    ("IGNORED_USERS", "Ignored users (comma-separated, optional)", "", "text"),
    # Asked last so the earlier questions keep their order.
    ("DISCORD_OWNER_ID", "Your Discord user ID (optional; right-click yourself > Copy User ID)", "", "id"),
]

# ---------------------------------------------------------------- shared helpers
# (The same helper code is used in the OBS, Discord and Kick kits.)
class Cancelled(Exception):
    pass


def read_line(prompt, secret=False):
    try:
        if secret and sys.stdin.isatty():
            return getpass.getpass(prompt)
        return input(prompt)
    except (EOFError, KeyboardInterrupt):
        raise Cancelled()


def ask(question, current, kind, options=None):
    """Ask until the answer is valid. Returns the value as a string.

    kind: text | secret | yesno | port | count | seconds | id | idlist | choice
    """
    while True:
        if kind == "yesno":
            shown = "yes" if current == "1" else "no"
            raw = read_line(f"{question} [yes/no] [{shown}]: ").strip().lower()
            if not raw:
                return current
            if raw in ("y", "yes", "1", "true", "on"):
                return "1"
            if raw in ("n", "no", "0", "false", "off"):
                return "0"
            print("  Please answer yes or no.")
            continue
        if kind == "secret":
            shown = "keep current" if current else "none"
            raw = read_line(f"{question} [{shown}]: ", secret=True).strip()
        elif kind == "choice":
            raw = read_line(f"{question} [{'/'.join(options)}] [{current}]: ").strip().lower()
        else:
            raw = read_line(f"{question} [{current}]: ").strip()
        if not raw:
            return current
        if raw == "-" and kind not in ("port", "count", "seconds", "choice"):
            return ""
        if "\n" in raw or "\r" in raw:
            print("  That can't contain a line break.")
            continue
        if kind == "port":
            if raw.isdigit() and 0 < int(raw) < 65536:
                return raw
            print("  Please enter a port number between 1 and 65535.")
        elif kind == "count":
            if raw.isdigit() and int(raw) > 0:
                return raw
            print("  Please enter a whole number of 1 or more.")
        elif kind == "seconds":
            try:
                if float(raw) > 0:
                    return raw
            except ValueError:
                pass
            print("  Please enter a number of seconds, e.g. 3.0.")
        elif kind == "id":
            if raw.isdigit():
                return raw
            print("  Please enter the ID as digits only (right-click > Copy ID in Discord).")
        elif kind == "idlist":
            ids = [p.strip() for p in raw.split(",") if p.strip()]
            if ids and all(p.isdigit() for p in ids):
                return ",".join(ids)
            print("  Please enter digits only, separated by commas, e.g. 123456789012345678.")
        elif kind == "choice":
            if raw in options:
                return raw
            print(f"  Please choose one of: {', '.join(options)}.")
        else:
            return raw


def ask_all(questions, current):
    answers = {}
    for key, question, default, kind, *rest in questions:
        options = rest[0] if rest else None
        answers[key] = ask(question, current.get(key, default), kind, options)
    return answers


def save_atomically(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def read_env(path):
    """Return (lines, values) from an existing .env, or ([], {})."""
    if not os.path.exists(path):
        return [], {}
    with open(path, encoding="utf-8-sig") as f:
        lines = f.read().splitlines()
    values = {}
    for line in lines:
        s = line.strip()
        if s and not s.startswith("#") and "=" in s:
            k, v = s.split("=", 1)
            values[k.strip()] = v.strip()
    return lines, values


def write_env(path, lines, answers, header):
    """Update answered keys in place, append new ones, keep everything else.

    Values are written unquoted (KEY=value), the same format the kit's GUI
    reads and writes.
    """
    out, done = [], set()
    for line in lines:
        s = line.strip()
        if s and not s.startswith("#") and "=" in s:
            k = s.split("=", 1)[0].strip()
            if k in answers:
                if k not in done:
                    out.append(f"{k}={answers[k]}")
                    done.add(k)
                continue
        out.append(line)
    if not lines:
        out = list(header)
    for k, v in answers.items():
        if k not in done:
            out.append(f"{k}={v}")
    save_atomically(path, "\n".join(out) + "\n")


def intro():
    print()
    print("Press Enter to keep the value in [brackets]. Type - to clear a value.")
    print()


# ---------------------------------------------------------------- main
def main():
    intro()
    lines, current = read_env(ENV_PATH)
    try:
        answers = ask_all(QUESTIONS, current)
    except Cancelled:
        print("\nSetup cancelled - nothing was written.")
        return 1
    try:
        write_env(ENV_PATH, lines, answers, HEADER)
    except OSError as e:
        print(f"\nCould not write {ENV_PATH}: {e}")
        return 1
    print(f"\nSaved {ENV_PATH}")
    missing = [k for k in ("DISCORD_BOT_TOKEN", "DISCORD_TEXT_CHANNEL_IDS") if not answers[k]]
    if missing:
        print(f"Note: {' and '.join(missing)} still empty - the bridge won't connect until set.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
