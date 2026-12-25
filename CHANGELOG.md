# Changelog — sharing\Discord (MIT)

Canonical working copy at `C:\XXXXX\AI Projects\Project AI Logan\sharing\Discord`.

Framework-agnostic Discord text + voice bridge. Transport-only: ships no brain,
persona, TTS, or voice. Calls your `on_text(display, formatted, channel_id)`
callback for every gated message; optionally posts replies back to Discord.

This is not a git repository, so versions are tracked here by date instead of commit hash.

## 2026-10-28 — Initial release

- `discord_gui.py` — tkinter setup GUI (stdlib only, no extra pip install) that writes `DISCORD_BOT_TOKEN`, `DISCORD_TEXT_CHANNEL_IDS`, `DISCORD_VOICE_CHANNEL_ID`, `DISCORD_OWNER_NAME`, `DISCORD_BATCH_SIZE`, `DISCORD_FLUSH_SECONDS`, `DISCORD_VC_LISTEN`, `VOSK_MODEL_PATH`, `WAKE_WORDS`, `WAKE_ACTIVE_WINDOW`, `WAKE_PARTIAL_ARM`, `IGNORED_USERS` to `.env`; launches `demo_main.py` as a subprocess and streams its log.
- `setup_discord_gui.bat` / `start_discord_gui.bat` — interactive setup and launcher.
- `demo_main.py` — Discord gateway bridge template. Owns its own `discord.Client` connection; reads gated messages and calls `on_text()`.
- `config.example.json` — example configuration.
- `LICENSE` — MIT (copyright-notice retention guarantees attribution downstream).
- `README.md` — setup sequence, `on_text()` callback contract, Radeon AI Co-Host vs custom-framework plug-in instructions.
- `config.py` / `config.example.json` — companion config helpers.

## 2026-11-27 — Discord fixes 07, 17, 18, 19, 20, 28, 36 (based on direct feedback)

- Fixed Discord "simple" mode security (Fix 01, already applied earlier): every POST now requires a valid Kick RSA signature (same check as production listener in `input/kick_webhook.py`). Server binds to `127.0.0.1` by default instead of `0.0.0.0`. Rejects bodies over 64 KB (413) and requests without `Content-Length` (411). Only `chat.message.sent` events are handled; other events return 200 "ignored". Message dedupe by `Kick-Event-Message-Id` prevents replay. Public key cached for 1 hour, kept on refresh failure. Message ID comes from signed header (not `data["id"]`). Rejected requests logged sparingly. `kick_bridge.py` now needs `aiohttp` and `rich` (already in `requirements.txt`).
- Fixed Discord bot pinging everyone (Fix 07): every message the bot sends now tells Discord "ping nobody" via `allowed_mentions=none()`. The text is not changed - `@everyone` still shows - but it doesn't notify anyone. `kick_bridge.py` was updated for this fix's kick-side changes; this fixes the Discord side.
- Fixed Discord reply stall (Fix 17): `on_text`/`on_ambient` now run on their own callback thread, one message at a time and in order, so replying from inside `on_text` with `send_text()`, `join_voice()` or `leave_voice()` simply works and a slow AI call doesn't freeze Discord. If a reply helper is called on Discord's own thread, it no longer waits on itself.
- Fixed Discord voice listener inside another bot (Fix 18): the listener is loaded straight from its file next to `discord_bot.py` instead of via `input.discord_voice_listener`, so it works inside the Co-Host (or any bot with its own `input` folder). If listening can't start, the bot still joins the voice channel.
- Fixed Discord identity (Fix 19): each author is now identified by their permanent user ID and unique username (via `DiscordName`), not just their changeable display name. New `DISCORD_OWNER_ID` setting: your own Discord user ID counts as the streamer. The Co-Host knows others as `discord:<unique username>`. `IGNORED_USERS` accepts Discord usernames and IDs. Discord memories are filed under the unique username.
- Fixed Discord prefix/formatting (Fix 20): `!help`, `!join general` etc. now work with the `!` prefix (a word prefix needs a space after it, but a symbol-only prefix like `!` lets everything through). Chat text, names and AI replies are shown exactly as typed in the console; `[/b]` and similar can no longer crash the console or drop messages.
- Fixed Discord small issues (Fix 28): voice WAV files pile-up fixed; the Co-Host's Discord status light now shows real state; `DISCORD_BATCH_SIZE`/`DISCORD_FLUSH_SECONDS` removed (did nothing); voice channel ID is actually joined by the demo at start; demo shows colours properly; `README.txt` names the venv `.venv`.
- Fixed Discord voice (Fix 36): `!discord join [channel]` / `!discord leave` / `!discord status` (streamer only) lets the bot join a Discord voice channel and play everything it says there too. `DISCORD_VOICE_CHANNEL_ID` now auto-joins at start. New `DISCORD_VC_SPEAK=0` keeps the bot quiet in the voice channel (listening only).
- Co-Host: `main.py` now routes Discord messages via `_discord_user()` (unique username / user ID, not just display name) and dispatches `!discord` commands (streamer only).
- Housekeeping (Fix 30): `.env.example` and `.gitignore` added; `.env` values with `#` or quotes are saved correctly; `.env` is read from this folder and a missing python-dotenv is reported; dependency versions limited to tested versions; `install.bat` sets up the Python environment.

## Planned

- (none yet — log changes here as they land)

- (none yet — log changes here as they land)
