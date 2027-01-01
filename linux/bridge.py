"""Linux bridge to a user's Tern window via the `tern` CLI (no model calls of its own).

Connection selection (evaluated per call):
- CARLY_PET_CONTROL: a control endpoint (`--control EP`) of an isolated `tern serve`
  or a window started with `--control` (Unix socket path or 127.0.0.1 TCP port).
- Otherwise: this user's session daemon socket (`$TERN_DAEMON_SOCKET` when set,
  else the standard Linux daemon socket path). Let Tern route to its desktop
  window, without inheriting a shell's `TERN_PANE` / `TERN_WINDOW_SOCKET`.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile

WATCH_AUTHORS = frozenset(("carly", "plugin:carly-pet"))
WATCH_TITLE = "Carly Pet · Agent #{}"
VOICE_MIC_SELECTOR = "#carly:not(.live) .cy-mic"
VOICE_STOP_SELECTOR = "#carly.live .cy-sphere"
COMMAND_TIMEOUT = 5.0
SCRIPT_TIMEOUT = 12.0
MAX_IMAGES = 4
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_PASSTHROUGH_ENV = (
    "HOME",
    "XDG_RUNTIME_DIR",
    "XDG_CONFIG_HOME",
    "XDG_DATA_HOME",
    "XDG_STATE_HOME",
    "XDG_CACHE_HOME",
    "TERN_CONFIG_DIR",
)


def _clean_env(extra: dict[str, str]) -> dict[str, str]:
    """Minimal child environment with inherited pane routing deliberately absent."""
    env = {k: os.environ[k] for k in _PASSTHROUGH_ENV if os.environ.get(k)}
    env["PATH"] = os.environ.get("PATH") or os.defpath
    env["LANG"] = "C.UTF-8"
    env.update(extra)
    return env


def _daemon_socket_path() -> str:
    explicit = os.environ.get("TERN_DAEMON_SOCKET")
    if explicit:
        return explicit
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime:
        return os.path.join(runtime, "tern", "daemon.sock")
    config = os.environ.get("TERN_CONFIG_DIR")
    if not config:
        xdg_config = os.environ.get("XDG_CONFIG_HOME")
        config = os.path.join(xdg_config, "tern") if xdg_config else os.path.join(
            os.environ.get("HOME") or os.path.expanduser("~"), ".config", "tern"
        )
    return os.path.join(config, "daemon.sock")


def _quote(value: str) -> str:
    # One single-line JSON string: valid scenario quoting, newlines stay escapes.
    return json.dumps(value, ensure_ascii=False)


def _has_draft(carly: dict) -> bool:
    field = carly.get("field")
    attachments = carly.get("attachments")
    return (isinstance(field, str) and bool(field)) or (
        isinstance(attachments, list) and bool(attachments)
    )


def voice_phase(carly: dict) -> str | None:
    voice = carly.get("voice")
    # Tern emits null when off; a live session may not have a phase yet.
    if not isinstance(voice, dict):
        return None
    phase = voice.get("phase")
    return phase if isinstance(phase, str) and phase else "connecting"


def last_turn(carly: dict) -> dict | None:
    turns = carly.get("turns")
    if isinstance(turns, list) and turns and isinstance(turns[-1], dict):
        return turns[-1]
    return None


def _is_working(carly: dict) -> bool:
    turn = last_turn(carly)
    done = turn is not None and turn.get("done") is True
    started = turn is not None and turn.get("started") is True
    return not done and (carly.get("phase") == "thinking" or started)


def watch_panes(carly: dict) -> list[int]:
    tasks = carly.get("tasks")
    if not isinstance(tasks, list):
        return []
    panes: list[int] = []
    for task in tasks:
        if not isinstance(task, dict):
            continue
        on = task.get("on")
        if on != "agent_finished" and not (on is None and task.get("when") == "agent_finished"):
            continue
        if task.get("paused"):
            continue
        pane = task.get("pane")
        if not isinstance(pane, int) or isinstance(pane, bool) or pane < 1:
            continue
        if task.get("title") != WATCH_TITLE.format(pane):
            continue
        author = task.get("by")
        if isinstance(author, str) and author in WATCH_AUTHORS and pane not in panes:
            panes.append(pane)
    return panes


def status(carly: dict | None) -> str:
    """Short UI token: voice, working, draft, watch, ended, idle (offline if not a dict)."""
    if not isinstance(carly, dict):
        return "offline"
    if voice_phase(carly) is not None:
        return "voice"
    if _is_working(carly):
        return "working"
    if _has_draft(carly):
        return "draft"
    if watch_panes(carly):
        return "watch"
    turn = last_turn(carly)
    if turn is not None and turn.get("done") is True and turn.get("past") is not True:
        return "ended"
    return "idle"


def _run_process(
    argv: list[str], env: dict[str, str], input_data: bytes | None = None, timeout: float = COMMAND_TIMEOUT
) -> tuple[int, bytes]:
    home = env.get("HOME")
    cwd = home if home and os.path.isdir(home) else tempfile.gettempdir()
    try:
        proc = subprocess.Popen(
            argv,
            stdin=subprocess.PIPE if input_data is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=env,
            cwd=cwd,
        )
    except (OSError, subprocess.SubprocessError):
        return -1, b""
    try:
        out, _ = proc.communicate(input=input_data, timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        try:
            proc.communicate(timeout=2)
        except subprocess.SubprocessError:
            pass
        return -1, b""
    return proc.returncode, out or b""


def _json_reply(data: bytes) -> dict | None:
    text = data.decode("utf-8", errors="replace").strip()
    if not text:
        return None
    try:
        obj = json.loads(text)
    except ValueError:
        lines = [line for line in text.splitlines() if line.strip()]
        try:
            obj = json.loads(lines[-1]) if lines else None
        except ValueError:
            return None
    return obj if isinstance(obj, dict) else None


def _control_episode_present(ep: str) -> bool:
    if ep.isdigit() or ep.startswith("@") or ep.startswith("\0"):
        return True
    if "/" in ep or ep.endswith(".sock"):
        return os.path.exists(ep)
    return True


class Tern:
    def __init__(self) -> None:
        self._started_voice = False

    def _ctl(self, args: list[str], input_data: bytes | None = None, timeout: float = COMMAND_TIMEOUT) -> tuple[int, bytes]:
        exe = shutil.which("tern", path=os.environ.get("PATH") or os.defpath)
        if not exe:
            return -1, b""
        control_ep = os.environ.get("CARLY_PET_CONTROL")
        if control_ep:
            if not _control_episode_present(control_ep):
                return -1, b""
            env = _clean_env({"TERN_PANE_SOCKET": "", "TERN_WINDOW_SOCKET": ""})
            return _run_process([exe, "ctl", "--control", control_ep, *args], env, input_data, timeout)

        daemon_sock = _daemon_socket_path()
        # The first session can be empty even while a desktop window is live.
        if not os.path.exists(daemon_sock):
            return -1, b""
        env = _clean_env({
            "TERN_DAEMON_SOCKET": daemon_sock,
            "TERN_PANE_SOCKET": daemon_sock,
            "TERN_WINDOW_SOCKET": "",
        })
        return _run_process([exe, "ctl", *args], env, input_data, timeout)

    def observe(self) -> dict | None:
        rc, out = self._ctl(["state"])
        if rc != 0:
            return None
        root = _json_reply(out)
        if not root or root.get("ok") is not True:
            return None
        carly = root.get("carly")
        if not isinstance(carly, dict):
            return None
        if voice_phase(carly) is None:
            self._started_voice = False
        return carly

    def _accepted(self, rc: int, out: bytes) -> bool:
        if rc != 0:
            return False
        reply = _json_reply(out)
        return bool(reply and reply.get("ok") is True)

    def _submit_script(self, script: str) -> bool:
        rc, out = self._ctl(["--file", "/dev/stdin"], script.encode("utf-8"), timeout=SCRIPT_TIMEOUT)
        if rc != 0 or not out:
            return False
        replies = []
        for line in out.decode("utf-8", errors="replace").split("\n"):
            stripped = line.strip()
            if stripped.startswith("< "):
                reply = _json_reply(stripped[2:].encode("utf-8"))
                if reply is None:
                    return False
                replies.append(reply)
        return bool(replies) and all(r.get("ok") is True for r in replies)

    def open(self) -> str:
        if self._accepted(*self._ctl(["carly", "open"])):
            return "sent"
        return "Could not open Carly in Tern. Make sure a desktop Tern window is running."

    def open_conversation(self) -> str:
        # Reuse a block on this tab. Creating a block is not starting a new conversation.
        def focused_pane() -> int | None:
            rc, out = self._ctl(["state"])
            state = _json_reply(out)
            pane = state.get("focused") if not rc and state and state.get("ok") is True else None
            return pane.get("id") if isinstance(pane, dict) else None

        pane = focused_pane()
        rc, out = self._ctl(["tree", ".tn-cy-block .cb-editor"])
        result = _json_reply(out)
        error = "Could not open the Carly block. Check that Tern is running."
        if (rc or not result or result.get("ok") is not True or not isinstance(result.get("count"), int)
                or pane is None or focused_pane() != pane):
            return error
        if not result["count"] and not self._accepted(*self._ctl(["plugins", "run", "new_carly_block"])):
            return error
        if not self._accepted(*self._ctl(["click", '".tn-cy-block .cb-input"'])):
            return error
        return "sent"

    def end_pet_voice(self) -> str:
        # Runs on the same worker as Start, including when chat closes mid-start.
        return self.voice(False) if self._started_voice else "sent"

    def voice(self, active: bool) -> str:
        state = self.observe()
        if state is None:
            return "Tern is not reachable, so the microphone could not be changed."
        if (voice_phase(state) is not None) == active:
            return "sent"
        if not active:
            # Tern 1.0.7's scenario "voice off" only resets the view. Click the
            # live-only stop button so a stale Stop cannot start the microphone.
            stopped = self._accepted(*self._ctl(["click", f'"{VOICE_STOP_SELECTOR}"']))
            after = self.observe() if stopped else None
            if after is not None and voice_phase(after) is None:
                return "sent"
            return "Tern did not confirm that voice stopped; turn it off inside Tern."
        if _has_draft(state):
            return "Carly has a draft or attachments in Tern; clear them before starting voice."
        if _is_working(state):
            return "Carly is working on a turn; wait for it to finish before starting voice."
        if state.get("open") is not True:
            opened = self.open()
            if opened != "sent":
                return opened
        if not self._accepted(*self._ctl(["click", f'"{VOICE_MIC_SELECTOR}"'])):
            return "Tern could not press Carly's microphone button; check that Carly is open in Tern."
        self._started_voice = True
        after = self.observe()
        if after is not None and voice_phase(after) is not None:
            return "sent"
        return "Tern did not start voice. Check microphone permission and voice setup in Tern."

    def send(self, text: str, images: list[bytes]) -> str:
        if not isinstance(text, str):
            return "Message must be text."
        try:
            shots = list(images or [])
        except TypeError:
            return "Invalid screenshot list."
        if len(shots) > MAX_IMAGES:
            return f"At most {MAX_IMAGES} screenshots can be sent in one message."
        if any(not isinstance(p, (bytes, bytearray)) or not bytes(p).startswith(PNG_MAGIC) for p in shots):
            return "Screenshots must be PNG image bytes; nothing was sent."
        body = text.replace("\r\n", "\n").replace("\r", "\n")
        if not body.strip() and not shots:
            return "Type a message or attach a screenshot first."

        state = self.observe()
        if state is None:
            return "Tern is not reachable. Open a desktop Tern window with Carly first."
        if _has_draft(state):
            return "Carly's composer in Tern has a draft or attachments. Clear or send it there first; nothing was sent."
        if voice_phase(state) is not None:
            return "Voice is active in Tern; turn it off before sending a chat message."
        if _is_working(state):
            return "Carly is still working on the current turn; try again when she finishes."

        if not shots:
            script = "carly queue " + _quote(body) + "\n"
            if self._submit_script(script):
                return "sent"
            return "Tern did not confirm the message. Check Carly in Tern before retrying."

        folder = None
        try:
            folder = tempfile.mkdtemp(prefix="carly-pet-shots-")
            lines: list[str] = []
            if body:
                lines.append("carly paste text " + _quote(body))
            for index, png in enumerate(shots, start=1):
                path = os.path.join(folder, f"Screenshot-{index}.png")
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "wb") as handle:
                    handle.write(bytes(png))
                lines.append("carly paste file " + _quote(path))
            lines.append('expect-node ".cy-input:focus"')
            lines.append("key Enter")
            if state.get("open") is not True:
                lines.append("carly close")
            script = "\n".join(lines) + "\n"
            if not self._submit_script(script):
                return "Tern did not accept the screenshot message. Check Carly's composer in Tern before retrying."
            after = self.observe()
            last = last_turn(after) if after is not None else None
            question = last.get("asked") if isinstance(last, dict) else None
            if (
                after is not None
                and not _has_draft(after)
                and isinstance(question, str)
                and question.endswith(f"#{len(shots)}")
            ):
                return "sent"
            return "Tern did not confirm sending the screenshots. Check Carly's composer in Tern before retrying."
        except OSError:
            return "Could not stage temporary screenshot files for Tern; nothing was sent."
        finally:
            if folder is not None:
                shutil.rmtree(folder, ignore_errors=True)
