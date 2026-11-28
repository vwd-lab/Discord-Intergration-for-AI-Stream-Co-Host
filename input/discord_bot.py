import asyncio
import collections
import importlib.util
import os
import queue
import re
import sys
import threading

import discord
from discord.ext import voice_recv
from rich import print

_LISTENER_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                              "discord_voice_listener.py")
_LISTENER_MODULE = "discord_kit_voice_listener"


def _load_voice_listener():
    """VoskVoiceSink from discord_voice_listener.py NEXT TO THIS FILE.

    Loaded by file path, not as "input.discord_voice_listener": inside a host
    bot that has its own "input" package (the Co-Host does), that name points
    at the host's folder, so the listener was never found and joining voice
    failed. Registered under its own name so it can't clash with anything."""
    module = sys.modules.get(_LISTENER_MODULE)
    if module is None:
        spec = importlib.util.spec_from_file_location(_LISTENER_MODULE, _LISTENER_FILE)
        if spec is None or spec.loader is None:
            raise ImportError(f"cannot load {_LISTENER_FILE}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[_LISTENER_MODULE] = module
        try:
            spec.loader.exec_module(module)
        except BaseException:
            del sys.modules[_LISTENER_MODULE]
            raise
    return module.VoskVoiceSink

# Messages the bot sends may never ping: no @everyone/@here, no roles, no users.
NO_PINGS = discord.AllowedMentions.none()


class DiscordName(str):
    """Who sent a message: reads as the display name (a str, so existing
    on_text(display, ...) callbacks keep working), plus who it really is.

    A display name can be changed to anything at any time, so it says nothing
    about who someone is. For identity use:
      .user_id   the permanent Discord user ID (int)
      .username  the unique Discord username (lowercase); two accounts can
                 never share one at the same time
      .is_owner  True when user_id matches the owner_id given to the bridge
    """
    __slots__ = ("user_id", "username", "is_owner")

    def __new__(cls, display, user_id=None, username=None, is_owner=False):
        obj = super().__new__(cls, display)
        obj.user_id = user_id
        obj.username = (username or "").lower() or None
        obj.is_owner = bool(is_owner)
        return obj


def _plain(text):
    """Text from Discord (names, messages, errors) made safe to put in a
    coloured console line. The console reads [red], [/b] and so on as colour
    codes, so a chat message containing "[/b]" crashed the print and the
    message was dropped, and "[red]..." could recolour or hide text. Each "["
    is escaped so it shows as typed."""
    return re.sub(r"(\\*)\[", lambda m: m.group(1) * 2 + "\\[", str(text))


# The versions voice listening was written and checked against (see
# requirements.txt). _DaveDecryptPatch below reaches into the inner workings
# of discord-ext-voice-recv, which can change between its test releases.
VOICE_RECV_CHECKED = "0.5.2a179"


def voice_support_problems():
    """(problems, notes) for voice-channel listening, as plain sentences.

    problems: things that stop listening from working at all.
    notes:    things that might (an untested library version).
    Checked up front so a missing piece is reported, instead of the listener
    silently hearing nothing."""
    problems, notes = [], []
    if tuple(discord.version_info[:2]) < (2, 7):
        problems.append(f"discord.py {discord.__version__} is too old - voice listening needs "
                        "2.7 or newer (it added Discord's DAVE voice encryption)")
    try:
        from davey import MediaType
        MediaType.audio
    except Exception:
        problems.append("the 'davey' package (DAVE voice encryption) is missing or too old")
    try:
        from discord.ext.voice_recv import opus as _vr_opus, reader as _vr_reader, rtp as _vr_rtp
        needed = [(_vr_rtp, n) for n in ("is_rtcp", "decode_rtp", "decode_rtcp")]
        needed += [(_vr_opus.PacketDecoder, "_decode_packet"),
                   (_vr_reader.AudioReader, "_is_ip_discovery_packet"),
                   (_vr_reader.AudioReader, "callback")]
        missing = [n for owner, n in needed if not hasattr(owner, n)]
        if missing:
            problems.append("this discord-ext-voice-recv doesn't have what the listener uses "
                            f"({', '.join(missing)})")
    except Exception as e:
        problems.append(f"discord-ext-voice-recv can't be loaded ({type(e).__name__}: {e})")
    try:
        import importlib.metadata
        have = importlib.metadata.version("discord-ext-voice-recv")
        if have != VOICE_RECV_CHECKED:
            notes.append(f"discord-ext-voice-recv {have} hasn't been checked with this bridge "
                         f"({VOICE_RECV_CHECKED} has). If voice listening stays silent, "
                         f"install {VOICE_RECV_CHECKED}.")
    except Exception:
        pass
    return problems, notes


_VOICE_ERRORS_SHOWN = 5


def _report_voice_error(what, count, error):
    """Show the first few voice errors of each kind, then say they're being
    counted quietly - enough to spot a broken setup without flooding."""
    if count <= _VOICE_ERRORS_SHOWN:
        print(f"[red]Discord {what} error: {type(error).__name__}: {_plain(error)}")
        if count == _VOICE_ERRORS_SHOWN:
            print(f"[yellow]  (more {what} errors are not shown; if voice listening "
                  "hears nothing, check the versions in requirements.txt)")


def _parse_id(value):
    text = str(value or "").strip()
    return int(text) if text.isdigit() else None


class _DaveDecryptPatch:
    def __init__(self, vc):
        self._vc = vc
        self._conn = vc._connection
        self._err_count = 0
        self._packet_errors = 0
        self._MediaType = None
        try:
            from davey import MediaType as _MT
            self._MediaType = _MT
        except Exception:
            pass

    def patch(self):
        if self._MediaType is None:
            print("[yellow]Discord voice listening: the 'davey' package is missing, so "
                  "encrypted (DAVE) voice can't be decoded and the listener may hear "
                  "nothing. Fix: pip install -r requirements.txt")
            return
        self._safe_decode_patch()
        for reader in self._iter_readers():
            if reader.active and not hasattr(reader, '_dave_patched'):
                self._patch_reader(reader)

    def _safe_decode_patch(self):
        from discord.ext.voice_recv import opus as _vo
        if not hasattr(_vo.PacketDecoder, '_dave_safe_patched'):
            _orig = _vo.PacketDecoder._decode_packet
            def _safe(self_pd, packet):
                try:
                    return _orig(self_pd, packet)
                except Exception as e:
                    counter = getattr(_vo.PacketDecoder, '_dave_decode_err', 0)
                    _vo.PacketDecoder._dave_decode_err = counter + 1
                    _report_voice_error("audio decode", counter + 1, e)
                    pcm = b"\x00\x00" * 960 * 2
                    return packet, pcm
            _vo.PacketDecoder._decode_packet = _safe
            _vo.PacketDecoder._dave_safe_patched = True

    def _iter_readers(self):
        reader = self._vc._reader
        if reader:
            yield reader

    def _patch_reader(self, reader):
        reader._dave_patched = True
        orig = reader.callback
        conn = self._vc._connection

        def _dave_callback(packet_data: bytes):
            try:
                if not voice_recv.rtp.is_rtcp(packet_data):
                    rtp_packet = voice_recv.rtp.decode_rtp(packet_data)
                    rtp_packet.decrypted_data = reader.decryptor.decrypt_rtp(rtp_packet)
                    self._dave_unwrap(reader, rtp_packet)
                else:
                    rtcp_packet = voice_recv.rtp.decode_rtcp(reader.decryptor.decrypt_rtcp(packet_data))
                    reader.packet_router.feed_rtcp(rtcp_packet)
                    return
            except Exception as e:
                try:
                    if reader._is_ip_discovery_packet(packet_data):
                        return      # expected while connecting; not an error
                except Exception:
                    pass
                # Used to be dropped silently, so a library mismatch looked
                # like "nobody is talking". Now the first few are shown.
                self._packet_errors += 1
                _report_voice_error("voice packet", self._packet_errors, e)
                return

            ssrc = rtp_packet.ssrc
            if ssrc not in self._vc._ssrc_to_id:
                if rtp_packet.is_silence():
                    return
                else:
                    reader.speaking_timer.notify(ssrc)
                    return

            reader.speaking_timer.notify(ssrc)
            try:
                reader.packet_router.feed_rtp(rtp_packet)
            except Exception as e:
                reader.error = e
                reader.stop()

        reader.callback = _dave_callback
        try:
            conn.remove_socket_listener(orig)
            conn.add_socket_listener(_dave_callback)
        except Exception as e:
            print(f"  [red]callback rebind error: {_plain(e)}")

    def _dave_unwrap(self, reader, rtp_packet):
        session = self._conn.dave_session
        ssrc = rtp_packet.ssrc
        user_id = self._vc._ssrc_to_id.get(ssrc)

        if not (session and session.ready and user_id):
            return

        try:
            if session.can_passthrough(int(user_id)):
                return
        except Exception:
            pass

        try:
            rtp_packet.decrypted_data = session.decrypt(
                int(user_id), self._MediaType.audio, rtp_packet.decrypted_data
            )
        except Exception as e:
            msg = str(e)
            if "Unencrypted" in msg or "Passthrough" in msg:
                return
            self._err_count += 1
            if self._err_count <= 10:
                print(f"  [red]DAVE decrypt error: {_plain(e)}")


class DiscordBridge:
    """Runs a discord.py client in a daemon thread. Gated text events are
    pushed to on_text(display_name, formatted_text, channel_id); voice
    join/leave and VC playback are scheduled onto the client's event loop
    from other threads."""

    def __init__(self, token, allowed_channel_ids, mention_name="Bot Name",
                 command_prefix="!ask", owner_name=None, ignored_users=(), on_text=None,
                 on_ambient=None, voice_model=None, vc_listen=False,
                 vc_wake_words=(), vc_active_window=8, vc_busy_fn=None,
                 vc_wake_arm=False, owner_id=None):
        self.token = token
        self.allowed_channel_ids = set(allowed_channel_ids)
        self.mention_name = (mention_name or "Bot Name").lower()
        self.command_prefix = command_prefix.lower()
        # owner_name is kept for compatibility only; a display name can't
        # identify anyone. owner_id (your Discord user ID) does.
        self.owner_name = (owner_name or "").lower()
        self.owner_id = _parse_id(owner_id)
        # Each entry may be a display name, a Discord username or a user ID.
        self.ignored_users = {str(u).strip().lower() for u in ignored_users if str(u).strip()}
        self.on_text = on_text
        self.on_ambient = on_ambient
        self._loop = None
        self._ready = threading.Event()
        # Text callbacks (on_text / on_ambient) run here, one at a time and in
        # order - never on Discord's own event loop. So a callback can reply
        # with send_text(), join_voice(), or even wait on a slow AI, without
        # freezing the connection or deadlocking (see _schedule).
        self._callbacks = queue.Queue()
        threading.Thread(target=self._callback_worker, daemon=True,
                         name="discord-callbacks").start()

        self._voice_model = voice_model
        self._vc_listen = vc_listen
        self._vc_wake_words = list(vc_wake_words or [])
        self._vc_active_window = vc_active_window
        self._vc_busy_fn = vc_busy_fn
        self._vc_wake_arm = vc_wake_arm
        self._voice_sink = None
        self._vc_queue = collections.deque()
        self._vc_current = None
        self._vc_listen_paused = False

        intents = discord.Intents.default()
        intents.message_content = True
        # Never ping anyone from bot output. Replies are written by an AI from
        # viewer messages, so "repeat after me: @everyone" would otherwise ping
        # the whole server (and any role or user mentioned). The text still
        # shows "@everyone"; it just doesn't notify anybody.
        self.client = discord.Client(intents=intents, allowed_mentions=NO_PINGS)
        self.client.event(self.on_ready)
        self.client.event(self.on_message)

    @staticmethod
    def _strip_mentions(content):
        return re.sub(r"<@!?\d+>", "", content).strip()

    def name_for(self, user):
        """DiscordName for a discord.py user/member: display name plus the
        permanent ID and unique username."""
        user_id = getattr(user, "id", None)
        return DiscordName(str(getattr(user, "display_name", "") or getattr(user, "name", "")),
                           user_id=user_id, username=getattr(user, "name", None),
                           is_owner=self.owner_id is not None and user_id == self.owner_id)

    def _after_prefix(self, text):
        """The message text if it starts with command_prefix, else None.

        - A word prefix such as "!ask" needs a space after it ("!ask hi",
          not "!asking"), and is removed: "!ask hi" -> "hi".
        - A symbol-only prefix such as "!" lets every "!command" through,
          prefix included, so "!help" -> "!help" and "!join general" ->
          "!join general" (that's what the demo's commands look for).
          "! hi" still gives "hi".
        Before, every prefix needed a space after it, so with "!" the demo's
        !help, !join and !leave never reached on_text."""
        prefix = self.command_prefix
        if not prefix or not text.lower().startswith(prefix):
            return None
        rest = text[len(prefix):]
        if rest[:1].isspace():
            return rest.strip() or None
        if rest and not prefix[-1].isalnum():
            return text.strip()
        return None

    def _is_ignored(self, user):
        names = {str(getattr(user, "display_name", "") or "").lower(),
                 str(getattr(user, "name", "") or "").lower(),
                 str(getattr(user, "id", "") or "")}
        return bool(names & self.ignored_users)

    def _is_gated(self, message):
        """Returns cleaned text when the message targets the bot, else None."""
        if getattr(message, "guild", None) is None:
            return None
        if message.channel.id not in self.allowed_channel_ids:
            return None
        if getattr(message.author, "bot", False):
            return None
        if self._is_ignored(message.author):
            return None
        cleaned = self._strip_mentions(message.content)
        mentioned = bool(self.client.user and self.client.user in message.mentions)
        keyword_re = re.compile(rf"\b{re.escape(self.mention_name)}\b", re.IGNORECASE)
        has_keyword = bool(keyword_re.search(cleaned))
        if not mentioned and not has_keyword:
            cleaned = self._after_prefix(cleaned)
            if cleaned is None:
                return None
        if has_keyword:
            cleaned = keyword_re.sub("", cleaned).strip()
        return cleaned or None

    async def on_ready(self):
        self._loop = asyncio.get_running_loop()
        user = self.client.user
        print(f"[green]Discord connected as {user} (id {user.id})")
        print(f"[green]Listening in channel(s): {sorted(self.allowed_channel_ids)}")
        self._ready.set()

    async def on_message(self, message):
        try:
            if self.on_ambient and getattr(message, "guild", None) is not None \
                    and message.channel.id in self.allowed_channel_ids \
                    and not getattr(message.author, "bot", False) \
                    and not self._is_ignored(message.author):
                self._callbacks.put(("Ambient hook", self.on_ambient,
                                     (self.name_for(message.author), message.content or "")))

            cleaned = self._is_gated(message)
            if not cleaned:
                return
            display = self.name_for(message.author)
            formatted = f"[Discord viewer '{display}' says]: {cleaned}"
            print(f"[magenta][Discord] {_plain(display)}: {_plain(cleaned)}")
            if self.on_text:
                self._callbacks.put(("on_text", self.on_text,
                                     (display, formatted, message.channel.id)))
        except Exception as e:
            print(f"[red]Discord message error: {_plain(e)}")

    def _callback_worker(self):
        while True:
            label, fn, args = self._callbacks.get()
            try:
                fn(*args)
            except Exception as e:
                print(f"[red]Discord {label} error: {type(e).__name__}: {_plain(e)}")

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
        print("[green]Discord bridge thread started.")

    def _run(self):
        try:
            asyncio.run(self._async_main())
        except Exception as e:
            print(f"[red]Discord connection error: {_plain(e)}")
            print("[yellow]Check DISCORD_BOT_TOKEN / intents in the developer portal.")

    async def _async_main(self):
        async with self.client:
            await self.client.start(self.token)

    # ---- cross-thread helpers ----

    def wait_ready(self, timeout=15):
        return self._ready.wait(timeout)

    def is_connected(self):
        """True only while actually logged in to Discord - False before the
        login, after a failed login (wrong token) and while reconnecting.
        For a host's status display."""
        try:
            return bool(self._ready.is_set() and self.client.is_ready()
                        and not self.client.is_closed())
        except Exception:
            return False

    def _on_loop_thread(self):
        try:
            return asyncio.get_running_loop() is self._loop
        except RuntimeError:
            return False

    def _schedule(self, coro_factory, timeout=20):
        if self._loop is not None and self._on_loop_thread():
            # Called from Discord's own event loop (e.g. inside on_ready or a
            # discord.py event you added). Waiting here would block the very
            # loop that has to do the work: a 20 s freeze, then "operation
            # failed". Start it instead and don't wait; errors still show.
            task = self._loop.create_task(coro_factory())
            task.add_done_callback(self._report_task_error)
            return None
        if not self.wait_ready():
            print("[yellow]Discord bridge not ready yet.")
            return None
        future = asyncio.run_coroutine_threadsafe(coro_factory(), self._loop)
        try:
            return future.result(timeout=timeout)
        except Exception as e:
            print(f"[red]Discord operation failed: {_plain(e)}")
            return None

    @staticmethod
    def _report_task_error(task):
        if not task.cancelled() and task.exception() is not None:
            print(f"[red]Discord operation failed: {_plain(task.exception())}")

    def _first_guild(self):
        return next(iter(self.client.guilds), None)

    # ---- text output ----

    def send_text(self, text, channel_id=None):
        ids = [channel_id] if channel_id else sorted(self.allowed_channel_ids)
        for cid in ids:
            self._schedule(lambda cid=cid: self._send_text_impl(int(cid), text))

    async def _send_text_impl(self, channel_id, text):
        channel = self.client.get_channel(channel_id)
        if channel:
            for chunk_start in range(0, len(text), 1900):
                # Also passed here, so it holds even if the client is created
                # some other way later.
                await channel.send(text[chunk_start:chunk_start + 1900],
                                   allowed_mentions=NO_PINGS)

    # ---- VC listening ----

    def _start_vc_listener(self, vc):
        problems, notes = voice_support_problems()
        for note in notes:
            print(f"[yellow]Discord voice listening: {_plain(note)}")
        if problems:
            # join_voice reports this and stays in the channel without listening
            raise RuntimeError("; ".join(problems) +
                               ". Fix: pip install -r requirements.txt in the Discord kit folder")
        VoskVoiceSink = _load_voice_listener()
        self._stop_vc_listener(vc)

        self._voice_sink = VoskVoiceSink(
            model=self._voice_model,
            wake_words=self._vc_wake_words,
            active_window=self._vc_active_window,
            on_text=self.on_text,
            busy_fn=self._vc_busy_fn,
            wake_partial_arm=self._vc_wake_arm,
            name_for=self.name_for,
        )
        vc.listen(self._voice_sink)

        try:
            self._dave_patch = _DaveDecryptPatch(vc)
            self._dave_patch.patch()
        except Exception as e:
            print(f"[red]DAVE patch error: {_plain(e)}")

        print("[green]Discord: VC voice listener started.")

    def _stop_vc_listener(self, vc):
        if self._voice_sink:
            try:
                vc.stop_listening()
            except Exception:
                pass
            self._voice_sink.cleanup()
        self._voice_sink = None
        # Clips still waiting (and the one playing) are cleaned up, not just
        # forgotten - forgetting them left their WAV files on disk.
        leftovers = list(self._vc_queue)
        if self._vc_current:
            leftovers.append(self._vc_current)
        for wav_path, delete_when_done in leftovers:
            self._vc_cleanup(wav_path, delete_when_done)
        self._vc_queue = collections.deque()
        self._vc_current = None
        self._vc_listen_paused = False

    def _vc_pause_listening(self, paused):
        """Suspend the Vosk sink while the bot's TTS plays into the VC.

        The sink only receives other users (bot audio is skipped), so this is
        not the bot hearing itself: it stops the bot's voice coming back through
        a participant's open mic. resume() also drops half-heard audio.
        """
        if paused == self._vc_listen_paused:
            return
        self._vc_listen_paused = paused
        sink = self._voice_sink
        if not sink:
            return
        try:
            if paused:
                sink.pause()
            else:
                sink.resume()
        except Exception as e:
            print(f"[yellow]Discord VC listener "
                  f"{'pause' if paused else 'resume'} failed: {e}")

    # ---- voice ----

    def join_voice(self, target=""):
        result = self._schedule(lambda: self._join_voice_impl(str(target)))
        return bool(result)

    async def _join_voice_impl(self, target):
        guild = self._first_guild()
        if guild is None:
            print("[red]Discord: no server available to join voice in.")
            return False
        channel = None
        if target.isdigit():
            channel = discord.utils.get(guild.voice_channels, id=int(target))
        if channel is None and target:
            needle = target.lower().lstrip("#")
            channel = next((c for c in guild.voice_channels if c.name.lower() == needle), None)
        if channel is None and not target:
            channel = guild.voice_channels[0] if guild.voice_channels else None
        if channel is None:
            print(f"[red]Discord: voice channel '{_plain(target)}' not found.")
            return False
        vc = guild.voice_client
        if vc and vc.is_connected():
            await vc.move_to(channel)
        else:
            vc = await channel.connect(cls=voice_recv.VoiceRecvClient)
        if self._vc_listen and self._voice_model and vc and vc.is_connected():
            try:
                self._start_vc_listener(vc)
            except Exception as e:
                # Still in the voice channel and replies still play there;
                # only listening is off. Before, this error made the whole
                # join report as failed.
                print(f"[yellow]Discord: joined voice, but voice listening couldn't "
                      f"start ({type(e).__name__}: {_plain(e)}).")
        print(f"[green]Discord: joined voice channel '{_plain(channel.name)}'. Replies now route there.")
        return True

    def leave_voice(self):
        result = self._schedule(lambda: self._leave_voice_impl())
        return bool(result)

    async def _leave_voice_impl(self):
        guild = self._first_guild()
        vc = guild.voice_client if guild else None
        if vc and vc.is_connected():
            self._stop_vc_listener(vc)
            await vc.disconnect()
            print("[green]Discord: left voice channel. Replies go back to text channels.")
            return True
        return False

    def in_voice(self):
        try:
            guild = self._first_guild()
            vc = guild.voice_client if guild else None
            return bool(vc and vc.is_connected())
        except Exception:
            return False

    def play_in_vc(self, wav_path, delete_when_done=True):
        """Queue a clip for playback. Clips are played one at a time in order —
        calling this repeatedly while audio is playing no longer makes clips
        clobber or overlap each other."""
        if not self.in_voice():
            return False
        if not self.wait_ready():
            return False
        self._vc_queue.append((wav_path, delete_when_done))
        try:
            self._loop.call_soon_threadsafe(self._vc_play_next)
        except Exception as e:
            print(f"[red]Discord VC schedule failed: {_plain(e)}")
            self._vc_queue.pop()
            return False
        return True

    def _vc_finished(self):
        """A clip finished playing (voice client's `after` callback): clean it
        up, then play the next one."""
        if self._vc_current:
            wav_path, delete_when_done = self._vc_current
            self._vc_current = None
            self._vc_cleanup(wav_path, delete_when_done)
        self._vc_play_next()

    def _vc_play_next(self):
        # Never touches the clip that's playing: this also runs whenever a new
        # clip is queued. It used to delete the current clip here - while it
        # was still playing - which fails on Windows (the file is open), and
        # the file was then never deleted: one leaked WAV per overlap.
        guild = self._first_guild()
        vc = guild.voice_client if guild else None
        if not vc or not vc.is_connected():
            while self._vc_queue:
                wav_path, delete_when_done = self._vc_queue.popleft()
                self._vc_cleanup(wav_path, delete_when_done)
            self._vc_pause_listening(False)
            return
        if vc.is_playing():
            return
        if not self._vc_queue:
            self._vc_pause_listening(False)
            return
        wav_path, delete_when_done = self._vc_queue.popleft()
        try:
            source = discord.FFmpegOpusAudio(wav_path)
        except Exception as e:
            print(f"[red]Discord VC source failed: {_plain(e)}")
            self._vc_cleanup(wav_path, delete_when_done)
            self._loop.call_soon_threadsafe(self._vc_play_next)
            return
        self._vc_current = (wav_path, delete_when_done)
        self._vc_pause_listening(True)
        try:
            vc.play(source, after=lambda _err: self._loop.call_soon_threadsafe(self._vc_finished))
        except Exception as e:
            print(f"[red]Discord VC play failed: {_plain(e)}")
            self._vc_cleanup(wav_path, delete_when_done)
            self._vc_current = None
            self._loop.call_soon_threadsafe(self._vc_play_next)

    def _vc_cleanup(self, wav_path, delete_when_done, tries_left=5):
        """Delete a finished clip. On Windows FFmpeg may still have the file
        open for a moment after playback ends, so a failed delete is retried
        a few times a second apart instead of leaving the file behind."""
        if not (delete_when_done and os.path.exists(wav_path)):
            return
        try:
            os.remove(wav_path)
        except OSError:
            if tries_left > 0 and self._loop is not None:
                try:
                    self._loop.call_later(1.0, self._vc_cleanup, wav_path,
                                          delete_when_done, tries_left - 1)
                except RuntimeError:
                    pass        # loop closed: nothing more we can do
