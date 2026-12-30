#!/usr/bin/env python3
"""Carly Pet for Linux — a floating Tern companion for GTK 3.

Talks to Tern through the sibling ``bridge`` module (``Tern``, ``status``, ``busy``).
All bridge calls run serially on one background worker thread and post UI updates
back to the GTK main loop with ``GLib.idle_add``.
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import io
import json
import math
import os
import queue
import random
import signal
import socket
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import cairo
import gi

if __name__ == "__main__":
    # Parse --x11/--backend before opening the first display.
    gi.disable_legacy_autoinit()

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")

try:  # Optional: native Wayland placement on compositors with wlr-layer-shell.
    gi.require_version("GtkLayerShell", "0.1")
    from gi.repository import GtkLayerShell
except (ValueError, ImportError):  # pragma: no cover - depends on host packages
    GtkLayerShell = None

from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk, Pango, PangoCairo  # noqa: E402
from PIL import Image, ImageOps  # noqa: E402

_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import bridge as _bridge  # noqa: E402  (provided alongside carly_pet.py)

APP_ID = "carly-pet"
APP_TITLE = "Carly Pet"
BUILTIN_NAMES = ("Pippin", "Luma", "Clover")
SIZES = (75, 100, 125, 150, 175, 200, 225, 250, 300)
MOVEMENT_MODES = (
    ("wander", "Wander & rest"),
    ("stay", "Stay put"),
    ("follow", "Follow cursor"),
)
MAX_ATTACHMENTS = 4
MAX_IMAGE_EDGE = 3072
SHADOW_PAD = 10

# Palette shared with the macOS edition (PetTheme).
SURFACE_RGB = (0.048, 0.046, 0.071)
PINK = (1.0, 0.36, 0.52)
INK_HEX = "#e8e8f0"
MUTED_HEX = "#a6a6b3"
WARNING_HEX = "#ff9f43"
PINK_HEX = "#ff5c85"
MINT_HEX = "#55e4be"

POSE_ORDER = ("idle", "right", "left", "celebrate", "error", "working")
CUSTOM_ROWS = (0, 1, 2, 4, 5, 7)
IDLE_DURATIONS = (0.64, 0.32, 0.38, 0.44, 0.56, 0.12, 0.35, 0.46)
SEATED_DURATIONS = (0.14, 2.2, 0.24, 0.38, 0.28, 1.8, 0.14, 1.5)

CUE_REST = "rest"
CUE_SIT = "sit"
CUE_WALK_LEFT = "walk_left"
CUE_WALK_RIGHT = "walk_right"
CUE_RUN_LEFT = "run_left"
CUE_RUN_RIGHT = "run_right"
CUE_LOOK_PREFIX = "look:"

CSS = """
window.carly-pet-window {
  background-color: rgba(0, 0, 0, 0);
  background-image: none;
  box-shadow: none;
}
.carly-pet-root, .carly-pet-root box, .carly-pet-root eventbox {
  background-color: transparent;
  background-image: none;
}
.carly-pet-root {
  color: #e8e8f0;
  font-family: Sans;
  font-size: 13px;
}
.carly-pet-root label { background-color: transparent; background-image: none; color: #e8e8f0; }
.carly-pet-root label.cp-muted { color: #a6a6b3; font-size: 11.5px; }
.carly-pet-root label.cp-warning { color: #ff9f43; font-size: 11.5px; }
.carly-pet-root label.cp-caption { color: #ff5c85; font-size: 10.5px; font-weight: bold; }
.carly-pet-root label.cp-caption-user { color: #a6a6b3; font-size: 10.5px; }
.carly-pet-root label.cp-error-text { color: #ffb36b; }
.carly-pet-root label.cp-dialog-title { font-size: 14px; font-weight: bold; color: #e8e8f0; }
.cp-card {
  background-color: rgba(255, 255, 255, 0.055);
  background-image: none;
  border: 1px solid rgba(255, 255, 255, 0.09);
  border-radius: 14px;
}
.cp-scroll, .cp-scroll > viewport { background-color: transparent; background-image: none; border: none; }
.carly-pet-root scrollbar { background-color: transparent; background-image: none; border: none; }
.carly-pet-root scrollbar slider {
  background-color: rgba(255, 255, 255, 0.18);
  border-radius: 4px;
  min-width: 6px;
}
.cp-name-btn {
  background-color: rgba(255, 255, 255, 0.10);
  background-image: none;
  border: 1px solid rgba(255, 255, 255, 0.14);
  border-radius: 11px;
  color: #ffffff;
  font-weight: bold;
  font-size: 13px;
  padding: 3px 12px;
  box-shadow: none;
}
.cp-name-btn:hover { background-color: rgba(255, 255, 255, 0.17); }
.cp-tool-btn {
  background-color: rgba(255, 255, 255, 0.07);
  background-image: none;
  border: 1px solid rgba(255, 255, 255, 0.12);
  border-radius: 10px;
  color: #e8e8f0;
  font-size: 12px;
  padding: 4px 10px;
  box-shadow: none;
}
.cp-tool-btn:hover { background-color: rgba(255, 255, 255, 0.14); }
.cp-tool-btn:active { background-color: rgba(255, 255, 255, 0.20); }
.cp-tool-btn:disabled {
  color: rgba(232, 232, 240, 0.36);
  background-color: rgba(255, 255, 255, 0.03);
  border-color: rgba(255, 255, 255, 0.06);
}
.cp-voice-on {
  background-color: rgba(255, 92, 133, 0.20);
  border-color: rgba(255, 92, 133, 0.65);
  color: #ff8aa5;
}
.cp-close-btn {
  background-color: transparent;
  background-image: none;
  border: none;
  color: #a6a6b3;
  font-size: 16px;
  padding: 0 8px;
  min-height: 24px;
  border-radius: 8px;
  box-shadow: none;
}
.cp-close-btn:hover { background-color: rgba(255, 255, 255, 0.12); color: #ffffff; }
.cp-chip-close {
  background-image: none;
  background-color: rgba(12, 11, 18, 0.88);
  border: 1px solid rgba(255, 255, 255, 0.20);
  border-radius: 9px;
  color: #ffffff;
  font-size: 11px;
  padding: 0 5px;
  min-height: 18px;
  min-width: 18px;
  box-shadow: none;
}
.cp-composer {
  background-color: rgba(255, 255, 255, 0.08);
  background-image: none;
  border: 1px solid rgba(255, 255, 255, 0.15);
  border-radius: 19px;
  margin: 0;
  padding: 0;
}
.carly-pet-root entry.cp-entry {
  background-color: transparent;
  background-image: none;
  border: none;
  box-shadow: none;
  outline: none;
  color: #ffffff;
  caret-color: #ff5c85;
  padding: 7px 12px;
  font-size: 13.5px;
}
.carly-pet-root entry.cp-entry:disabled { color: rgba(255, 255, 255, 0.5); }
.carly-pet-root entry.cp-entry selection { background-color: rgba(255, 92, 133, 0.38); color: #ffffff; }
.cp-send {
  background-color: #ff5c85;
  background-image: none;
  color: #1b1020;
  border: none;
  border-radius: 17px;
  padding: 5px 18px;
  font-weight: bold;
  font-size: 13px;
  box-shadow: none;
}
.cp-send:hover { background-color: #ff7697; }
.cp-send:active { background-color: #e84b74; }
.cp-send:disabled {
  background-color: rgba(255, 92, 133, 0.25);
  color: rgba(255, 255, 255, 0.50);
}
.cp-bubble-user {
  background-color: rgba(255, 92, 133, 0.17);
  background-image: none;
  border: 1px solid rgba(255, 92, 133, 0.30);
  border-radius: 13px;
}
.cp-bubble-ai {
  background-color: rgba(255, 255, 255, 0.065);
  background-image: none;
  border: 1px solid rgba(255, 255, 255, 0.10);
  border-radius: 13px;
}
.cp-bubble-err {
  background-color: rgba(255, 159, 67, 0.10);
  background-image: none;
  border: 1px solid rgba(255, 159, 67, 0.30);
  border-radius: 13px;
}
.cp-dot { border-radius: 5px; min-width: 8px; min-height: 8px; }
.cp-dot-idle { background-color: #55e4be; }
.cp-dot-work { background-color: #ff5c85; }
.cp-dot-warn { background-color: #ff9f43; }
.cp-dot-off { background-color: #62626e; }
menu.carly-pet-menu {
  background-color: #15131f;
  background-image: none;
  color: #e8e8f0;
  border: 1px solid rgba(255, 255, 255, 0.14);
  padding: 4px;
}
menu.carly-pet-menu menuitem {
  color: #e8e8f0;
  font-size: 13px;
  padding: 5px 14px;
  border-radius: 6px;
}
menu.carly-pet-menu menuitem:hover { background-color: rgba(255, 92, 133, 0.22); color: #ffffff; }
menu.carly-pet-menu menuitem:disabled { color: #7c7c88; }
menu.carly-pet-menu separator { background-color: rgba(255, 255, 255, 0.10); margin: 4px 6px; }
window.cp-dialog, dialog.cp-dialog, window.cp-dialog box, dialog.cp-dialog box {
  background-color: #15131f;
  background-image: none;
  color: #e8e8f0;
}
window.cp-dialog label, dialog.cp-dialog label { color: #e8e8f0; background-color: transparent; }
window.cp-dialog entry, dialog.cp-dialog entry {
  background-color: rgba(255, 255, 255, 0.08);
  color: #ffffff;
  border: 1px solid rgba(255, 255, 255, 0.2);
  border-radius: 8px;
  padding: 6px 10px;
}
"""


# ---------------------------------------------------------------------------
# Paths and settings
# ---------------------------------------------------------------------------

def xdg_config_home() -> Path:
    raw = os.environ.get("XDG_CONFIG_HOME")
    return Path(raw) if raw else Path.home() / ".config"


def xdg_data_home() -> Path:
    raw = os.environ.get("XDG_DATA_HOME")
    return Path(raw) if raw else Path.home() / ".local" / "share"


def project_root() -> Path:
    """Source tree (linux/..) or installed prefix (…/carly-pet/linux/..)."""
    return Path(__file__).resolve().parent.parent


DEFAULT_SETTINGS: dict[str, Any] = {
    "pet": "Pippin",
    "pet_name": "",
    "scale": 1.5,
    "movement": "wander",
    "chatter": True,
    "show_previews": False,  # Private reply previews are opt-in.
    "pet_x": None,
    "pet_y": None,
}


class Settings:
    def __init__(self, config_dir: Path | None = None) -> None:
        self.dir = config_dir if config_dir is not None else xdg_config_home() / APP_ID
        self.path = self.dir / "settings.json"
        self.values: dict[str, Any] = dict(DEFAULT_SETTINGS)
        self.load()

    def load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(raw, dict):
            return
        for key in DEFAULT_SETTINGS:
            if key in raw:
                self.values[key] = raw[key]
        scale = self.values.get("scale")
        if not isinstance(scale, (int, float)) or isinstance(scale, bool) or not (0.5 <= float(scale) <= 4.0):
            self.values["scale"] = DEFAULT_SETTINGS["scale"]
        else:
            self.values["scale"] = float(scale)
        if self.values.get("movement") not in {m[0] for m in MOVEMENT_MODES}:
            self.values["movement"] = "wander"
        for key in ("chatter", "show_previews"):
            self.values[key] = bool(self.values.get(key))
        if not isinstance(self.values.get("pet_name"), str):
            self.values["pet_name"] = ""
        if not isinstance(self.values.get("pet"), str):
            self.values["pet"] = "Pippin"
        for key in ("pet_x", "pet_y"):
            v = self.values.get(key)
            if v is not None and (not isinstance(v, (int, float)) or isinstance(v, bool)):
                self.values[key] = None

    def __getitem__(self, key: str) -> Any:
        return self.values[key]

    def __setitem__(self, key: str, value: Any) -> None:
        self.values[key] = value

    def save(self) -> None:
        try:
            self.dir.mkdir(parents=True, exist_ok=True, mode=0o700)
            tmp = self.path.with_name(f".settings.{os.getpid()}.tmp")
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(self.values, fh, indent=2, sort_keys=True)
                fh.write("\n")
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.path)
        except OSError as exc:
            print(f"{APP_ID}: could not save settings: {exc}", file=sys.stderr)


def user_pets_dir() -> Path:
    return xdg_data_home() / APP_ID / "pets"


# ---------------------------------------------------------------------------
# Sprites and pixel art helpers
# ---------------------------------------------------------------------------

def pil_to_surface(img: Image.Image) -> cairo.ImageSurface:
    img = img.convert("RGBA")
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, img.width, img.height)
    surf.get_data()[:] = img.tobytes("raw", "BGRa")  # Premultiplied little-endian BGRA == CAIRO_FORMAT_ARGB32.
    surf.mark_dirty()
    return surf


def surface_to_pixbuf(surf: cairo.ImageSurface) -> GdkPixbuf.Pixbuf:
    return Gdk.pixbuf_get_from_surface(surf, 0, 0, surf.get_width(), surf.get_height())


def fit_pixbuf(pixbuf: GdkPixbuf.Pixbuf, max_w: int, max_h: int) -> GdkPixbuf.Pixbuf:
    scale = min(max_w / pixbuf.get_width(), max_h / pixbuf.get_height(), 1.0)
    w = max(1, round(pixbuf.get_width() * scale))
    h = max(1, round(pixbuf.get_height() * scale))
    return pixbuf.scale_simple(w, h, GdkPixbuf.InterpType.BILINEAR)


def image_to_png_and_thumb(source: str | Path | Image.Image) -> tuple[bytes, GdkPixbuf.Pixbuf]:
    """Decode an image, apply EXIF orientation, strip metadata and emit clean PNG bytes."""
    img = Image.open(source) if isinstance(source, (str, Path)) else source
    try:
        img.seek(0)  # First frame of animated GIF/WebP.
    except EOFError:
        pass
    img = ImageOps.exif_transpose(img).convert("RGBA")
    if max(img.size) > MAX_IMAGE_EDGE:
        img.thumbnail((MAX_IMAGE_EDGE, MAX_IMAGE_EDGE), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    img.save(out, format="PNG")
    thumb = fit_pixbuf(surface_to_pixbuf(pil_to_surface(img)), 96, 60)
    return out.getvalue(), thumb


@dataclass(frozen=True)
class PetSpec:
    id: str
    name: str
    path: Path


def _safe_pet_file(folder: Path, declared: Any) -> Path | None:
    names = [declared, "spritesheet.png", "spritesheet.webp"]
    for name in names:
        if not isinstance(name, str) or not name or name != os.path.basename(name):
            continue
        candidate = folder / name
        if candidate.is_file() and os.access(candidate, os.R_OK):
            return candidate
    return None


def discover_pets(artwork_dir: Path | None = None, pets_dir: Path | None = None) -> list[PetSpec]:
    art = artwork_dir if artwork_dir is not None else project_root() / "Artwork"
    result: list[PetSpec] = []
    for name in BUILTIN_NAMES:
        path = art / f"{name}.png"
        if path.is_file():
            result.append(PetSpec(id=name, name=name, path=path))
    folder = pets_dir if pets_dir is not None else user_pets_dir()
    seen = {spec.path.resolve() for spec in result}
    try:
        entries = sorted(folder.iterdir(), key=lambda p: p.name.lower())
    except OSError:
        return result
    for entry in entries:
        if entry.name.startswith("."):
            continue
        label = entry.stem
        path: Path | None = None
        if entry.is_dir():
            info: dict[str, Any] = {}
            try:
                loaded = json.loads((entry / "pet.json").read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    info = loaded
            except (OSError, ValueError):
                pass
            declared_name = info.get("displayName")
            if isinstance(declared_name, str) and declared_name.strip():
                label = declared_name.strip()
            path = _safe_pet_file(entry, info.get("spritesheetPath"))
        elif entry.suffix.lower() in (".png", ".webp") and entry.is_file():
            path = entry
        if path is None:
            continue
        resolved = path.resolve()
        if resolved not in seen:
            seen.add(resolved)
            result.append(PetSpec(id=str(path), name=label, path=path))
    return result


def pose_duration(pose: str, frame: int) -> float:
    if pose == "idle":
        return IDLE_DURATIONS[frame % len(IDLE_DURATIONS)]
    if pose == "working":
        return 0.16
    if pose == "error":
        return 0.15
    return 0.105


class SpriteSheet:
    """Decodes an 8-column atlas with 96×104 (or 192×208) cells into Cairo surfaces."""

    def __init__(self, pet: PetSpec) -> None:
        self.pet = pet
        try:
            raw = Image.open(pet.path)
            raw.load()
            image = ImageOps.exif_transpose(raw).convert("RGBA")
        except (OSError, ValueError) as exc:
            raise ValueError(f"Could not read {pet.name}: {exc}") from exc
        w, h = image.size
        cw = w // 8 if w % 8 == 0 else 0
        ch = cw * 13 // 12 if cw else 0
        rows_count = h // ch if ch and h % ch == 0 else 0
        if w not in (768, 1536) and not (cw >= 48 and cw <= 256 and rows_count in (6, 9, 11, 17)):
            raise ValueError(f"{pet.name} must be an 8-column pet sheet (768×624 or 1536×1248).")
        if rows_count not in (6, 9, 11, 17):
            raise ValueError(f"{pet.name} has an unsupported row layout.")

        compact = rows_count == 6
        directional = rows_count == 11

        def cells(row: int, count: int = 8, strip: Image.Image | None = None) -> list[cairo.ImageSurface]:
            source = strip if strip is not None else image
            frames: list[cairo.ImageSurface] = []
            for col in range(count):
                cell = source.crop((col * cw, row * ch, (col + 1) * cw, (row + 1) * ch))
                # Transparent padding in a short animation is skipped, never compacted over time.
                if cell.getchannel("A").getextrema()[1] == 0:
                    continue
                cell_surf = pil_to_surface(cell)
                out = cairo.ImageSurface(cairo.FORMAT_ARGB32, 96, 104)
                ctx = cairo.Context(out)
                ctx.scale(96.0 / cw, 104.0 / ch)
                ctx.set_source_surface(cell_surf, 0, 0)
                ctx.get_source().set_filter(cairo.FILTER_NEAREST)
                ctx.paint()
                out.mark_dirty()
                frames.append(out)
            return frames

        self.rows: dict[str, list[cairo.ImageSurface]] = {}
        for index, pose in enumerate(POSE_ORDER):
            row = index if compact else CUSTOM_ROWS[index]
            frames = cells(row, 6 if (directional and pose == "idle") else 8)
            if not frames:
                raise ValueError(f"{pet.name} is missing its {pose} animation row.")
            self.rows[pose] = frames

        directions = cells(9) + cells(10) if directional else []
        self.looks: list[cairo.ImageSurface] = directions if len(directions) == 16 else []

        seat_path = pet.path.parent / ".seated" / pet.path.name
        self.seated: list[cairo.ImageSurface] = []
        if seat_path.is_file():
            try:
                strip = Image.open(seat_path).convert("RGBA")
                if strip.size == (w, ch):
                    frames = cells(0, strip=strip)
                    self.seated = frames if len(frames) == 8 else []
            except OSError:
                self.seated = []

        self.portrait_surface = self.rows["idle"][0]
        pix = surface_to_pixbuf(self.portrait_surface)
        self.portrait_pixbuf = pix.scale_simple(52, 56, GdkPixbuf.InterpType.NEAREST)


# ---------------------------------------------------------------------------
# Motion engine (top-left screen coordinates, y increases downward)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Rect:
    x: float
    y: float
    w: float
    h: float

    @property
    def right(self) -> float:
        return self.x + self.w

    @property
    def bottom(self) -> float:
        return self.y + self.h

    @property
    def mid_x(self) -> float:
        return self.x + self.w / 2

    @property
    def mid_y(self) -> float:
        return self.y + self.h / 2

    def contains(self, px: float, py: float) -> bool:
        return self.x <= px <= self.right and self.y <= py <= self.bottom

    def inset(self, dx: float, dy: float) -> "Rect":
        return Rect(self.x + dx, self.y + dy, max(0.0, self.w - 2 * dx), max(0.0, self.h - 2 * dy))


@dataclass
class MotionStep:
    cue: str = CUE_REST
    origin: tuple[float, float] | None = None
    delay: float | None = None
    arrived: bool = False


def cursor_direction(dx: float, dy_screen: float) -> int:
    """16 compass directions: 0 is up, increasing clockwise."""
    return (int(round(math.atan2(dx, -dy_screen) * 8 / math.pi)) + 16) % 16


class CursorFollower:
    def __init__(self) -> None:
        self.running = False
        self.right = True
        self.last_pointer: tuple[float, float] | None = None
        self.last_tick = 0.0
        self.look_until = 0.0

    def at_rest(self, pointer: tuple[float, float], now: float) -> bool:
        return not self.running and pointer == self.last_pointer and now >= self.look_until

    def step(self, pointer: tuple[float, float], frame: Rect, visible: Rect, now: float) -> tuple[tuple[float, float], str]:
        dt = min(1.0 / 24, max(0.0, now - self.last_tick)) if self.running else 1.0 / 60
        self.last_tick = now
        if self.last_pointer != pointer or self.running:
            self.look_until = now + 1.6
        self.last_pointer = pointer

        half_w, half_h = frame.w / 2, frame.h / 2
        gap = math.hypot(half_w, half_h) + 26
        limits = visible.inset(half_w, half_h)
        if limits.w <= 0 or limits.h <= 0:
            return (frame.x, frame.y), CUE_REST

        def clamp_point(px: float, py: float) -> tuple[float, float]:
            return (min(max(px, limits.x), limits.right), min(max(py, limits.y), limits.bottom))

        target = clamp_point(*pointer)
        center = clamp_point(frame.mid_x, frame.mid_y)
        if not visible.contains(frame.mid_x, frame.mid_y) and math.hypot(center[0] - target[0], center[1] - target[1]) < gap:
            cx = target[0] + gap if target[0] < limits.mid_x else target[0] - gap
            center = clamp_point(cx, center[1])

        dx = target[0] - center[0]
        dy = target[1] - center[1]
        distance = math.hypot(dx, dy)
        remaining = distance - gap
        self.running = remaining > (1 if self.running else 24)
        cue = CUE_REST
        if self.running and distance > 0:
            speed = min(1350.0, max(95.0, remaining * 7))
            fraction = min(remaining, speed * dt) / distance
            center = (center[0] + dx * fraction, center[1] + dy * fraction)
            if abs(dx) > 3:
                self.right = dx > 0
            cue = CUE_RUN_RIGHT if self.right else CUE_RUN_LEFT
        elif now < self.look_until and (abs(pointer[0] - center[0]) > 1 or abs(pointer[1] - center[1]) > 1):
            cue = f"{CUE_LOOK_PREFIX}{cursor_direction(pointer[0] - center[0], pointer[1] - center[1])}"
        return (center[0] - half_w, center[1] - half_h), cue


class PetMotion:
    """Wander/stay/follow state machine matching the desktop companion behavior."""

    def __init__(self) -> None:
        self.state = "stopped"  # stopped | walk | sit | rise | curiosity | follow | travel
        self.trip: dict[str, Any] | None = None
        self.next_curiosity: float | None = None
        self.follower = CursorFollower()

    def resume(
        self,
        mode: str,
        now: float,
        pos: tuple[float, float],
        size: tuple[float, float],
        home: tuple[float, float],
        screen: Rect,
        returning: bool,
    ) -> MotionStep:
        self.trip = None
        if mode == "stay":
            self.state = "stopped"
            return MotionStep(cue=CUE_REST)
        if mode == "follow":
            self.follower = CursorFollower()
            self.state = "follow"
            return MotionStep(cue=CUE_REST, delay=0.1)
        if self.next_curiosity is None:
            self.next_curiosity = now + random.uniform(12, 22)
        if returning:
            return self._travel("home", pos, home, size, screen, now)
        self.state = "walk"
        return MotionStep(cue=CUE_REST, delay=random.uniform(3, 6))

    def stop(self) -> MotionStep:
        self.state = "stopped"
        self.trip = None
        return MotionStep(cue=CUE_REST)

    def deliver(
        self,
        now: float,
        pos: tuple[float, float],
        size: tuple[float, float],
        pointer: tuple[float, float],
        screen: Rect,
    ) -> MotionStep:
        w, h = size
        gap = w / 2 + 52
        center = (pos[0] + w / 2, pos[1] + h / 2)
        if screen.contains(pos[0], pos[1]) and math.hypot(center[0] - pointer[0], center[1] - pointer[1]) <= gap + 10:
            self.state = "stopped"
            return MotionStep(arrived=True)
        can_left = pointer[0] - gap - w / 2 >= screen.x
        can_right = pointer[0] + gap + w / 2 <= screen.right
        go_left = can_left and (center[0] <= pointer[0] or not can_right)
        goal_x = pointer[0] + (-gap if go_left else gap) - w / 2
        goal_y = pointer[1] - h * 1.15  # Sit just above the pointer line, clear of it.
        return self._travel("reply", pos, (goal_x, goal_y), size, screen, now)

    def advance(
        self,
        now: float,
        pos: tuple[float, float],
        size: tuple[float, float],
        home: tuple[float, float],
        screen_fn: Callable[[], Rect],
        cursor_fn: Callable[[], tuple[tuple[float, float], Rect]],
    ) -> MotionStep:
        if self.state == "stopped":
            return MotionStep(delay=None)
        if self.state == "follow":
            (px, py), vis = cursor_fn()
            if self.follower.at_rest((px, py), now):
                return MotionStep(cue=CUE_REST, delay=0.1)
            frame = Rect(pos[0], pos[1], size[0], size[1])
            origin, cue = self.follower.step((px, py), frame, vis, now)
            return MotionStep(cue=cue, origin=origin, delay=1 / 60 if self.follower.running else 0.1)
        if self.state == "walk":
            screen = screen_fn()
            radius = min(480.0, screen.w * 0.36)
            left = max(screen.x, home[0] - radius)
            right = min(screen.right - size[0], home[0] + radius)
            go_left = pos[0] - left > 125 and (right - pos[0] < 125 or random.random() < 0.5)
            stride = random.uniform(140, 320)
            target_x = max(left, pos[0] - stride) if go_left else min(right, pos[0] + stride)
            return self._travel("stroll", pos, (target_x, home[1]), size, screen, now)
        if self.state == "sit":
            self.state = "rise"
            return MotionStep(cue=CUE_SIT, delay=random.uniform(17, 32))
        if self.state == "rise":
            self.state = "curiosity"
            return MotionStep(cue=CUE_REST, delay=0.65)
        if self.state == "curiosity":
            self.state = "walk"
            screen = screen_fn()
            if self.next_curiosity is not None and now >= self.next_curiosity:
                self.next_curiosity = now + random.uniform(55, 100)
                (px, py), _ = cursor_fn()
                dx, dy = px - (pos[0] + size[0] / 2), py - (pos[1] + size[1] / 2)
                if screen.contains(px, py) and math.hypot(dx, dy) > 40:
                    return MotionStep(cue=f"{CUE_LOOK_PREFIX}{cursor_direction(dx, dy)}", delay=0.75)
            return MotionStep(cue=CUE_REST, delay=random.uniform(1.5, 3))
        if self.state == "travel" and self.trip is not None:
            trip = self.trip
            elapsed = trip["elapsed"] + min(0.08, max(0.0, now - trip["last_tick"]))
            trip["elapsed"] = elapsed
            trip["last_tick"] = now
            if elapsed >= trip["duration"]:
                return self._finish(trip["purpose"], trip["to"])
            t = max(0.0, min(1.0, elapsed / trip["duration"]))
            progress = t * t * (3 - 2 * t)
            fx, fy = trip["from"]
            tx, ty = trip["to"]
            point = (fx + (tx - fx) * progress, fy + (ty - fy) * progress)
            cue = (CUE_WALK_LEFT if tx < fx else CUE_WALK_RIGHT) if trip["purpose"] == "stroll" else (CUE_RUN_LEFT if tx < fx else CUE_RUN_RIGHT)
            return MotionStep(cue=cue, origin=point, delay=1 / 30 if trip["purpose"] == "stroll" else 1 / 60)
        return MotionStep()

    def _travel(
        self,
        purpose: str,
        pos: tuple[float, float],
        goal: tuple[float, float],
        size: tuple[float, float],
        screen: Rect,
        now: float,
    ) -> MotionStep:
        def fit(p: tuple[float, float]) -> tuple[float, float]:
            return (min(max(p[0], screen.x), max(screen.x, screen.right - size[0])),
                    min(max(p[1], screen.y), max(screen.y, screen.bottom - size[1])))

        start = fit(pos)
        end = fit(goal)
        if not screen.contains(pos[0] + size[0] / 2, pos[1] + size[1] / 2):
            start = (screen.right - size[0] if end[0] < screen.mid_x else screen.x, end[1])
        distance = math.hypot(end[0] - start[0], end[1] - start[1])
        if distance < 8:
            return self._finish(purpose, end)
        if purpose == "reply":
            duration = min(1.65, max(0.42, distance / 940))
        elif purpose == "home":
            duration = min(3.0, max(0.6, distance / 510))
        else:
            duration = max(1.2, distance / 107)
        self.state = "travel"
        self.trip = {"from": start, "to": end, "purpose": purpose, "duration": duration, "last_tick": now, "elapsed": 0.0}
        cue = (CUE_WALK_LEFT if end[0] < start[0] else CUE_WALK_RIGHT) if purpose == "stroll" else (CUE_RUN_LEFT if end[0] < start[0] else CUE_RUN_RIGHT)
        return MotionStep(cue=cue, origin=start, delay=1 / 30 if purpose == "stroll" else 1 / 60)

    def _finish(self, purpose: str, origin: tuple[float, float]) -> MotionStep:
        self.trip = None
        if purpose == "reply":
            self.state = "stopped"
            return MotionStep(origin=origin, arrived=True)
        self.state = "sit"
        return MotionStep(cue=CUE_REST, origin=origin, delay=0.65)


# ---------------------------------------------------------------------------
# Cairo drawing helpers
# ---------------------------------------------------------------------------

def rounded_rect_path(cr: cairo.Context, x: float, y: float, w: float, h: float, r: float) -> None:
    r = min(r, w / 2, h / 2)
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


def draw_shadowed_card(cr: cairo.Context, rect: Rect, radius: float, fill_alpha: float = 0.97) -> None:
    # Layered soft shadow inside SHADOW_PAD margin (also visible in non-composited X servers).
    for i in range(5, 0, -1):
        spread = i * 1.6
        cr.set_source_rgba(0, 0, 0, 0.035)
        rounded_rect_path(cr, rect.x - spread * 0.5, rect.y - spread * 0.4 + 3 + i * 0.6,
                          rect.w + spread, rect.h + spread * 0.8, radius + spread * 0.5)
        cr.fill()
    rounded_rect_path(cr, rect.x, rect.y, rect.w, rect.h, radius)
    cr.set_source_rgba(SURFACE_RGB[0], SURFACE_RGB[1], SURFACE_RGB[2], fill_alpha)
    cr.fill_preserve()
    cr.set_source_rgba(1, 1, 1, 0.14)
    cr.set_line_width(1.0)
    cr.stroke()


def draw_badge(cr: cairo.Context, cx: float, cy: float, radius: float = 8.0) -> None:
    cr.set_source_rgba(PINK[0], PINK[1], PINK[2], 0.18)
    cr.arc(cx, cy, radius + 3, 0, 2 * math.pi)
    cr.fill()
    cr.set_source_rgba(PINK[0], PINK[1], PINK[2], 1.0)
    cr.arc(cx, cy, radius, 0, 2 * math.pi)
    cr.fill()
    layout = PangoCairo.create_layout(cr)
    fd = Pango.FontDescription.from_string("Sans Bold")
    fd.set_absolute_size(radius * 1.45 * Pango.SCALE)
    layout.set_font_description(fd)
    layout.set_text("π", -1)
    ink, _ = layout.get_extents()
    gx = (ink.width / Pango.SCALE) if ink.width else 8
    gh = (ink.height / Pango.SCALE) if ink.height else 10
    cr.set_source_rgb(0.09, 0.08, 0.13)
    cr.move_to(cx - gx / 2, cy - gh / 2 - 0.5)
    PangoCairo.show_layout(cr, layout)


# ---------------------------------------------------------------------------
# Speech / result bubble
# ---------------------------------------------------------------------------

class BubbleWindow(Gtk.Window):
    MAX_TEXT_W = 232

    def __init__(self) -> None:
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.set_decorated(False)
        self.set_app_paintable(True)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_keep_above(True)
        self.set_accept_focus(False)
        self.set_can_focus(False)
        self.set_type_hint(Gdk.WindowTypeHint.TOOLTIP)
        self.stick()
        self._apply_rgba_visual()
        self.layer_active = setup_layer_shell_for_window(self, keyboard=False, top_layer=False)
        self.connect("draw", self._on_draw)
        self._timer_id: int | None = None
        self._text = ""
        self._speaker = ""
        self._failed = False
        self._tail_down = True
        self._card_w = 160
        self._card_h = 90
        self._tip_x = 80.0
        self._last_anchor: tuple[Rect, Rect] | None = None
        self._pet_pos = (0.0, 0.0)
        self.on_dismiss: Callable[[], None] | None = None
        self.current_text: str | None = None  # Exposed for diagnostics/tests.

    def _apply_rgba_visual(self) -> None:
        screen = self.get_screen() or Gdk.Screen.get_default()
        if screen is not None:
            visual = screen.get_rgba_visual()
            if visual is not None:
                self.set_visual(visual)

    def _clear_input_shape(self) -> None:
        gdk_win = self.get_window()
        if gdk_win is not None:
            try:
                gdk_win.input_shape_combine_region(cairo.Region())
            except Exception:
                pass  # Input shape extension may be absent; bubble is non-activating anyway.

    def _move_xy(self, x: int, y: int) -> None:
        if self.layer_active and GtkLayerShell is not None:
            pet_x, pet_y = self._pet_pos
            display = Gdk.Display.get_default()
            mon = display.get_monitor_at_point(int(pet_x), int(pet_y)) if display is not None else None
            if mon is None:
                mon = display.get_primary_monitor() if display is not None else None
            if mon is not None:
                area = mon.get_workarea() or mon.get_geometry()
                GtkLayerShell.set_monitor(self, mon)
                GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.LEFT, True)
                GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.TOP, True)
                GtkLayerShell.set_margin(self, GtkLayerShell.Edge.LEFT, x - area.x)
                GtkLayerShell.set_margin(self, GtkLayerShell.Edge.TOP, y - area.y)
                return
        self.move(x, y)

    def _build_layouts(self, cr: cairo.Context) -> tuple[Any, Any]:
        s_layout = PangoCairo.create_layout(cr)
        s_fd = Pango.FontDescription.from_string("Sans Bold")
        s_fd.set_size(round(11.5 * Pango.SCALE))
        s_layout.set_font_description(s_fd)
        s_layout.set_ellipsize(Pango.EllipsizeMode.END)
        s_layout.set_width(self.MAX_TEXT_W * Pango.SCALE)
        s_layout.set_text(self._speaker, -1)

        b_layout = PangoCairo.create_layout(cr)
        b_fd = Pango.FontDescription.from_string("Sans")
        b_fd.set_size(round(12.5 * Pango.SCALE))
        b_layout.set_font_description(b_fd)
        b_layout.set_width(self.MAX_TEXT_W * Pango.SCALE)
        b_layout.set_wrap(Pango.WrapMode.WORD_CHAR)
        b_layout.set_ellipsize(Pango.EllipsizeMode.END)
        b_layout.set_spacing(int(2 * Pango.SCALE))
        b_layout.set_height(round(128 * Pango.SCALE))
        b_layout.set_text(self._text, -1)
        return s_layout, b_layout

    def show_text(self, text: str, speaker: str, failed: bool = False, seconds: float = 6.0,
                  on_dismiss: Callable[[], None] | None = None) -> None:
        self._cancel_timer()
        self._text = text
        self._speaker = speaker
        self._failed = failed
        self.on_dismiss = on_dismiss
        self.current_text = text
        cr = cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1))
        s_layout, b_layout = self._build_layouts(cr)
        _, s_log = s_layout.get_extents()
        _, b_log = b_layout.get_extents()
        text_w = max(min(self.MAX_TEXT_W, s_log.width) + 26, min(self.MAX_TEXT_W, max(b_log.width, 80)))
        self._card_w = int(min(self.MAX_TEXT_W + 28, max(112, text_w + 28)))
        self._card_h = int(min(180, max(68, b_log.height + 48)))
        win_w, win_h = self._card_w + 2 * SHADOW_PAD, self._card_h + 2 * SHADOW_PAD + 10
        self.set_default_size(win_w, win_h)
        self.resize(win_w, win_h)
        self.show_all()
        self._clear_input_shape()
        if self._last_anchor is not None:
            self.reposition(*self._last_anchor)
        self._timer_id = GLib.timeout_add(round(max(0.5, seconds) * 1000), self._on_expire)

    def _on_expire(self) -> bool:
        self._timer_id = None
        self.dismiss()
        return False

    def _cancel_timer(self) -> None:
        if self._timer_id is not None:
            GLib.source_remove(self._timer_id)
            self._timer_id = None

    def dismiss(self, notify: bool = False) -> None:
        had_content = self.current_text is not None
        self._cancel_timer()
        self.current_text = None
        self.hide()
        cb, self.on_dismiss = self.on_dismiss, None
        if notify and had_content and cb is not None:
            cb()

    def reposition(self, pet_rect: Rect, workarea: Rect) -> None:
        self._last_anchor = (pet_rect, workarea)
        if not self.get_visible():
            return
        self._pet_pos = (pet_rect.mid_x, pet_rect.mid_y)
        win_w = self._card_w + 2 * SHADOW_PAD
        win_h = self._card_h + 2 * SHADOW_PAD + 10
        above = pet_rect.y - (self._card_h + 34) >= workarea.y
        self._tail_down = above
        if above:
            wy = pet_rect.y - 6 - (SHADOW_PAD + self._card_h + 9)
        else:
            wy = pet_rect.bottom + 13 - SHADOW_PAD
        wy = min(max(wy, workarea.y + 4), max(workarea.y + 4, workarea.bottom - win_h - 4))
        wx = pet_rect.mid_x - win_w / 2
        wx = min(max(wx, workarea.x + 4), max(workarea.x + 4, workarea.right - win_w - 4))
        wx, wy = int(round(wx)), int(round(wy))
        self._tip_x = min(max(pet_rect.mid_x - wx - SHADOW_PAD, 24.0), self._card_w - 24.0)
        self._move_xy(wx, wy)
        self.queue_draw()

    def _on_draw(self, _widget: Gtk.Widget, cr: cairo.Context) -> bool:
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0, 0, 0, 0)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)
        w = self.get_allocated_width()
        h = self.get_allocated_height()
        x, y = SHADOW_PAD, SHADOW_PAD
        cw, ch = self._card_w, self._card_h
        r = 14.0
        tip = SHADOW_PAD + self._tip_x
        tx0, tx1 = tip - 8, tip + 8

        # Soft shadow under rounded card.
        for i in range(4, 0, -1):
            cr.set_source_rgba(0, 0, 0, 0.05)
            rounded_rect_path(cr, x - i * 0.8, y - i * 0.5 + 3, cw + i * 1.6, ch + i * 1.4, r + 2)
            cr.fill()

        cr.new_path()
        cr.move_to(x + r, y)
        if not self._tail_down:
            cr.line_to(max(x + r, tip - 8), y)
            cr.line_to(tip, y - 9)
            cr.line_to(min(x + cw - r, tip + 8), y)
        cr.line_to(x + cw - r, y)
        cr.arc(x + cw - r, y + r, r, -math.pi / 2, 0)
        cr.line_to(x + cw, y + ch - r)
        cr.arc(x + cw - r, y + ch - r, r, 0, math.pi / 2)
        if self._tail_down:
            cr.line_to(min(x + cw - r, tx1), y + ch)
            cr.line_to(tip, y + ch + 9)
            cr.line_to(max(x + r, tx0), y + ch)
        cr.line_to(x + r, y + ch)
        cr.arc(x + r, y + ch - r, r, math.pi / 2, math.pi)
        cr.line_to(x, y + r)
        cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
        cr.close_path()
        cr.set_source_rgba(SURFACE_RGB[0], SURFACE_RGB[1], SURFACE_RGB[2], 0.98)
        cr.fill_preserve()
        cr.set_source_rgba(1, 1, 1, 0.15)
        cr.set_line_width(1.0)
        cr.stroke()

        draw_badge(cr, x + 22, y + 21, 8)

        s_layout, b_layout = self._build_layouts(cr)
        cr.set_source_rgb(*(PINK if not self._failed else (1.0, 0.62, 0.26)))
        cr.move_to(x + 40, y + 12)
        PangoCairo.show_layout(cr, s_layout)

        cr.set_source_rgb(0.91, 0.91, 0.94)
        cr.save()
        cr.rectangle(x + 10, y + 32, cw - 20, ch - 40)
        cr.clip()
        cr.move_to(x + 14, y + 34)
        PangoCairo.show_layout(cr, b_layout)
        cr.restore()
        return True


# ---------------------------------------------------------------------------
# Dark chat panel
# ---------------------------------------------------------------------------

class ChatWindow(Gtk.Window):
    DEFAULT_W = 396
    DEFAULT_H = 548

    def __init__(self, app: "CarlyPetApp") -> None:
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.app = app
        self.set_title(APP_TITLE)
        self.set_decorated(False)
        self.set_app_paintable(True)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_keep_above(True)
        self.set_resizable(True)
        self.set_size_request(360, 430)
        self.set_default_size(self.DEFAULT_W + 2 * SHADOW_PAD, self.DEFAULT_H + 2 * SHADOW_PAD)
        self.stick()
        self.get_style_context().add_class("carly-pet-window")
        screen = self.get_screen() or Gdk.Screen.get_default()
        if screen is not None:
            visual = screen.get_rgba_visual()
            if visual is not None:
                self.set_visual(visual)

        self.attachments: list[dict[str, Any]] = []  # [{"png": bytes, "thumb": Pixbuf, "label": str}]
        self._rendered_signature: tuple | None = None
        self.send_pending = False
        self.voice_pending = False
        self.open_pending = False
        self._feedback: tuple[str, str] | None = None  # (kind, text) kind in info|warn
        self._feedback_timer: int | None = None
        self._history_sig: tuple | None = None
        self._user_dragging = False
        self._drag_start_root = (0.0, 0.0)
        self._drag_start_win = (0, 0)
        self.offset_from_pet: tuple[int, int] | None = None

        self._last_carly: dict | None = None
        self._last_token: str = "offline"
        self._last_busy: bool = True

        self.layer_active = setup_layer_shell_for_window(self, keyboard=True, top_layer=False)

        root = Gtk.EventBox()
        root.set_visible_window(False)
        root.set_above_child(False)
        root.get_style_context().add_class("carly-pet-root")
        root.connect("draw", self._on_root_draw)
        self.add(root)

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=9)
        m = SHADOW_PAD + 14
        outer.set_margin_start(m)
        outer.set_margin_end(m)
        outer.set_margin_top(m + 2)
        outer.set_margin_bottom(m)
        root.add(outer)

        # Header
        header_event = Gtk.EventBox()
        header_event.set_visible_window(False)
        header_event.connect("button-press-event", self._on_header_press)
        header_event.connect("motion-notify-event", self._on_header_motion)
        header_event.connect("button-release-event", self._on_header_release)
        outer.pack_start(header_event, False, False, 0)

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        header_event.add(header)

        self.avatar = Gtk.Image.new_from_pixbuf(app.sheet.portrait_pixbuf)
        self.avatar.set_valign(Gtk.Align.CENTER)
        header.pack_start(self.avatar, False, False, 0)

        title_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        title_col.set_valign(Gtk.Align.CENTER)
        title_col.set_hexpand(True)
        header.pack_start(title_col, True, True, 0)

        self.name_btn = Gtk.Button(label="Pet")
        self.name_btn.get_style_context().add_class("cp-name-btn")
        self.name_btn.set_halign(Gtk.Align.START)
        self.name_btn.set_tooltip_text("Rename pet…")
        self.name_btn.connect("clicked", lambda *_: self.app.prompt_rename())
        title_col.pack_start(self.name_btn, False, False, 0)

        status_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.status_dot = Gtk.Box()
        self.status_dot.get_style_context().add_class("cp-dot")
        self.status_dot.get_style_context().add_class("cp-dot-off")
        self.status_dot.set_size_request(8, 8)
        self.status_dot.set_valign(Gtk.Align.CENTER)
        status_row.pack_start(self.status_dot, False, False, 0)
        self.status_label = Gtk.Label(label="Open Tern to connect")
        self.status_label.set_xalign(0)
        self.status_label.set_ellipsize(Pango.EllipsizeMode.END)
        self.status_label.set_max_width_chars(28)
        self.status_label.get_style_context().add_class("cp-muted")
        status_row.pack_start(self.status_label, True, True, 0)
        title_col.pack_start(status_row, False, False, 0)

        tool_col = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        tool_col.set_valign(Gtk.Align.CENTER)
        self.tern_btn = Gtk.Button(label="Tern")
        self.tern_btn.get_style_context().add_class("cp-tool-btn")
        self.tern_btn.set_tooltip_text("Open this conversation in Tern")
        self.tern_btn.connect("clicked", self._on_open_tern_clicked)
        tool_col.pack_start(self.tern_btn, False, False, 0)
        close_btn = Gtk.Button(label="×")
        close_btn.get_style_context().add_class("cp-close-btn")
        close_btn.set_tooltip_text("Close chat (Esc)")
        close_btn.connect("clicked", lambda *_: self.hide_panel())
        tool_col.pack_start(close_btn, False, False, 0)
        header.pack_end(tool_col, False, False, 0)

        # History card
        history_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        history_card.get_style_context().add_class("cp-card")
        outer.pack_start(history_card, True, True, 0)

        self.scroller = Gtk.ScrolledWindow()
        self.scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.scroller.set_shadow_type(Gtk.ShadowType.NONE)
        self.scroller.get_style_context().add_class("cp-scroll")
        history_card.pack_start(self.scroller, True, True, 0)

        self.messages_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.messages_box.set_margin_start(10)
        self.messages_box.set_margin_end(12)
        self.messages_box.set_margin_top(12)
        self.messages_box.set_margin_bottom(12)
        self.scroller.add(self.messages_box)
        self._rebuild_history_if_needed(None)

        # Feedback line (errors from bridge, sending state, etc.)
        self.feedback_label = Gtk.Label(label="")
        self.feedback_label.set_xalign(0)
        self.feedback_label.set_line_wrap(True)
        self.feedback_label.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        self.feedback_label.set_max_width_chars(44)
        self.feedback_label.get_style_context().add_class("cp-muted")
        self.feedback_label.set_no_show_all(True)
        self.feedback_label.hide()
        outer.pack_start(self.feedback_label, False, False, 0)

        # Attachment strip
        self.strip_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.strip_box.set_no_show_all(True)
        self.strip_box.hide()
        outer.pack_start(self.strip_box, False, False, 0)

        # Composer
        composer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        composer.get_style_context().add_class("cp-composer")
        composer.set_margin_start(2)
        composer.set_margin_end(2)
        outer.pack_start(composer, False, False, 0)

        self.entry = Gtk.Entry()
        self.entry.set_placeholder_text("Ask…")
        self.entry.get_style_context().add_class("cp-entry")
        self.entry.set_hexpand(True)
        self.entry.set_valign(Gtk.Align.CENTER)
        self.entry.connect("activate", lambda *_: self._on_send_clicked())
        self.entry.connect("changed", lambda *_: self._update_controls())
        self.entry.connect("key-press-event", self._on_entry_key_press)
        composer.pack_start(self.entry, True, True, 0)

        self.attach_btn = Gtk.Button(label="Attach")
        self.attach_btn.get_style_context().add_class("cp-tool-btn")
        self.attach_btn.set_tooltip_text("Attach an image (Ctrl+V to paste an image; up to 4)")
        self.attach_btn.connect("clicked", self._on_attach_clicked)
        self.attach_btn.set_margin_top(4)
        self.attach_btn.set_margin_bottom(4)
        self.attach_btn.set_margin_end(4)
        composer.pack_end(self.attach_btn, False, False, 0)

        # Bottom action bar
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.voice_btn = Gtk.Button(label="Voice")
        self.voice_btn.get_style_context().add_class("cp-tool-btn")
        self.voice_btn.set_tooltip_text("Start or stop voice chat in Tern")
        self.voice_btn.connect("clicked", self._on_voice_clicked)
        actions.pack_start(self.voice_btn, False, False, 0)

        self.send_btn = Gtk.Button(label="Send")
        self.send_btn.get_style_context().add_class("cp-send")
        self.send_btn.set_tooltip_text("Send message to Carly (Enter)")
        self.send_btn.connect("clicked", self._on_send_clicked)
        actions.pack_end(self.send_btn, False, False, 0)
        outer.pack_start(actions, False, False, 0)

        self.connect("key-press-event", self._on_window_key_press)
        self.connect("delete-event", self._on_delete_event)
        self.connect("window-state-event", self._on_window_state)

    # -- helpers -----------------------------------------------------------

    def _on_root_draw(self, _widget: Gtk.Widget, cr: cairo.Context) -> bool:
        w = self.get_allocated_width()
        h = self.get_allocated_height()
        rect = Rect(SHADOW_PAD, SHADOW_PAD, w - 2 * SHADOW_PAD, h - 2 * SHADOW_PAD)
        draw_shadowed_card(cr, rect, radius=24, fill_alpha=0.98)
        return False  # Let children draw on top.

    def _on_window_state(self, _widget: Gtk.Widget, _event: Gdk.EventWindowState) -> bool:
        return False

    def _on_delete_event(self, *_args: Any) -> bool:
        self.hide_panel()
        return True

    def set_portrait(self, pixbuf: GdkPixbuf.Pixbuf) -> None:
        self.avatar.set_from_pixbuf(pixbuf)

    def set_identity(self, name: str) -> None:
        self.set_title(f"{name} · Carly Pet")
        self.name_btn.set_label(name)
        self.entry.set_placeholder_text(f"Ask {name}…")
        self.send_btn.set_tooltip_text(f"Send message to {name} (Enter)")

    def _on_header_press(self, _widget: Gtk.Widget, event: Gdk.EventButton) -> bool:
        if event.button != 1:
            return False
        # Buttons handle their own clicks.
        target = Gtk.get_event_widget(event)
        while target is not None and target is not self:
            if isinstance(target, Gtk.Button):
                return False
            target = target.get_parent()
        self._user_dragging = True
        self._drag_start_root = event.get_root_coords()
        self._drag_start_win = self.get_position()
        return True

    def _on_header_motion(self, _widget: Gtk.Widget, event: Gdk.EventMotion) -> bool:
        if not self._user_dragging or not (event.state & Gdk.ModifierType.BUTTON1_MASK):
            return False
        rx, ry = event.get_root_coords()
        nx = round(self._drag_start_win[0] + (rx - self._drag_start_root[0]))
        ny = round(self._drag_start_win[1] + (ry - self._drag_start_root[1]))
        self.move(nx, ny)
        self.offset_from_pet = (nx - self.app.pet_win.pos_x, ny - self.app.pet_win.pos_y)
        return True

    def _on_header_release(self, _widget: Gtk.Widget, event: Gdk.EventButton) -> bool:
        self._user_dragging = False
        return False

    def _on_window_key_press(self, _widget: Gtk.Widget, event: Gdk.EventKey) -> bool:
        key = Gdk.keyval_name(event.keyval) or ""
        state = event.state & Gdk.ModifierType.CONTROL_MASK
        if key in ("Escape",):
            self.hide_panel()
            return True
        if key.lower() == "v" and state:
            cb = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
            if cb.wait_is_image_available():
                pix = cb.wait_for_image()
                if pix is not None and self.add_pixbuf_attachment(pix):
                    return True
        return False

    def _on_entry_key_press(self, _widget: Gtk.Widget, event: Gdk.EventKey) -> bool:
        key = Gdk.keyval_name(event.keyval) or ""
        if key.lower() == "v" and (event.state & Gdk.ModifierType.CONTROL_MASK):
            cb = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
            if cb.wait_is_image_available():
                pix = cb.wait_for_image()
                if pix is not None and self.add_pixbuf_attachment(pix):
                    return True
        return False

    # -- visibility and placement ------------------------------------------

    def show_panel(self) -> None:
        self.offset_from_pet = None
        self.show_all()
        self._rebuild_strip()
        self._refresh_feedback_visibility()
        self.reposition_near_pet(reset_offset=True)
        self.present()
        GLib.idle_add(self._focus_entry)

    def _focus_entry(self) -> bool:
        if self.get_visible():
            self.entry.grab_focus()
        return False

    def hide_panel(self) -> None:
        if self.get_visible():
            self.hide()
            self.app.on_chat_hidden()

    def toggle_panel(self) -> None:
        if self.get_visible():
            self.hide_panel()
        else:
            self.app.open_chat()

    def reposition_near_pet(self, reset_offset: bool = False) -> None:
        pet = self.app.pet_win
        wa = self.app.workarea_for_point(pet.pos_x + pet.width / 2, pet.pos_y + pet.height / 2)
        cw = self.get_allocated_width() or (self.DEFAULT_W + 2 * SHADOW_PAD)
        ch = self.get_allocated_height() or (self.DEFAULT_H + 2 * SHADOW_PAD)
        if self.offset_from_pet is not None and not reset_offset:
            nx = pet.pos_x + self.offset_from_pet[0]
            ny = pet.pos_y + self.offset_from_pet[1]
        else:
            # Place chat beside the pet, aligned along the bottom so they read as one unit.
            pet_cx = pet.pos_x + pet.width / 2
            if pet_cx > wa.mid_x:
                nx = pet.pos_x - cw - 6
                if nx < wa.x:
                    nx = pet.pos_x + pet.width + 6
            else:
                nx = pet.pos_x + pet.width + 6
                if nx + cw > wa.right:
                    nx = pet.pos_x - cw - 6
            ny = pet.pos_y + pet.height - ch + 10
        nx = int(round(min(max(nx, wa.x + 4), max(wa.x + 4, wa.right - cw - 4))))
        ny = int(round(min(max(ny, wa.y + 4), max(wa.y + 4, wa.bottom - ch - 4))))
        self.move(nx, ny)
        if self.offset_from_pet is None:
            self.offset_from_pet = (nx - pet.pos_x, ny - pet.pos_y)

    def open_rename_dialog(self) -> None:
        self.app.prompt_rename()

    # -- attachments --------------------------------------------------------

    def add_pixbuf_attachment(self, pixbuf: GdkPixbuf.Pixbuf) -> bool:
        if pixbuf.get_width() < 1 or pixbuf.get_height() < 1:
            return False
        from PIL import Image as _Image
        data = pixbuf.get_pixels()
        n = pixbuf.get_n_channels()
        mode = "RGBA" if n == 4 else "RGB"
        img = _Image.frombytes(mode, (pixbuf.get_width(), pixbuf.get_height()), bytes(data), "raw",
                               mode, pixbuf.get_rowstride(), 1)
        return self.add_image_attachment(img, label="Clipboard image")

    def add_image_file(self, path: str | Path) -> bool:
        try:
            png_bytes, thumb = image_to_png_and_thumb(path)
        except Exception:
            self.set_feedback("warn", f"Could not read image: {Path(path).name}")
            return False
        return self._push_attachment(png_bytes, thumb, Path(path).name)

    def add_image_attachment(self, img: Image.Image, label: str = "image") -> bool:
        try:
            png_bytes, thumb = image_to_png_and_thumb(img)
        except Exception:
            self.set_feedback("warn", "Could not process that image.")
            return False
        return self._push_attachment(png_bytes, thumb, label)

    def _push_attachment(self, png_bytes: bytes, thumb: GdkPixbuf.Pixbuf, label: str) -> bool:
        if len(self.attachments) >= MAX_ATTACHMENTS:
            self.set_feedback("warn", f"Up to {MAX_ATTACHMENTS} images per message.")
            return False
        self.attachments.append({"png": png_bytes, "thumb": thumb, "label": label})
        self._rebuild_strip()
        self._update_controls()
        return True

    def clear_attachments(self) -> None:
        self.attachments.clear()
        self._rebuild_strip()

    def _rebuild_strip(self) -> None:
        for child in self.strip_box.get_children():
            self.strip_box.remove(child)
        for idx, item in enumerate(self.attachments):
            card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
            card.get_style_context().add_class("cp-card")
            card.set_margin_bottom(1)
            img = Gtk.Image.new_from_pixbuf(item["thumb"])
            img.set_size_request(72, 44)
            img.set_tooltip_text(item["label"])
            card.pack_start(img, False, False, 2)
            rm = Gtk.Button(label="×")
            rm.get_style_context().add_class("cp-chip-close")
            rm.set_valign(Gtk.Align.START)
            rm.set_tooltip_text("Remove attachment")
            rm.connect("clicked", self._remove_attachment_cb, idx)
            card.pack_end(rm, False, False, 2)
            self.strip_box.pack_start(card, False, False, 0)
        if self.attachments:
            for child in self.strip_box.get_children():
                child.show_all()
            self.strip_box.show()
        else:
            self.strip_box.hide()

    def _remove_attachment_cb(self, _btn: Gtk.Button, index: int) -> None:
        if 0 <= index < len(self.attachments):
            self.attachments.pop(index)
            self._rebuild_strip()
            self._update_controls()

    def _on_attach_clicked(self, *_args: Any) -> None:
        if len(self.attachments) >= MAX_ATTACHMENTS:
            self.set_feedback("warn", f"Up to {MAX_ATTACHMENTS} images per message.")
            return
        chooser = Gtk.FileChooserNative.new(
            "Attach image", self, Gtk.FileChooserAction.OPEN, "_Open", "_Cancel"
        )
        chooser.set_select_multiple(True)
        filt = Gtk.FileFilter()
        filt.set_name("Images")
        for mime in ("image/png", "image/jpeg", "image/webp", "image/gif", "image/bmp"):
            filt.add_mime_type(mime)
        chooser.add_filter(filt)
        response = chooser.run()
        files = chooser.get_files() if response == Gtk.ResponseType.ACCEPT else []
        chooser.destroy()
        added = 0
        for gfile in files:
            path = gfile.get_path()
            if path and self.add_image_file(path):
                added += 1
        if added and self.get_visible():
            self.set_feedback("info", f"Attached {added} image{'s' if added != 1 else ''}.", timeout_ms=3500)

    # -- status, history and bridge updates ---------------------------------

    def set_feedback(self, kind: str, text: str, timeout_ms: int = 0) -> None:
        if self._feedback_timer is not None:
            GLib.source_remove(self._feedback_timer)
            self._feedback_timer = None
        self._feedback = (kind, text) if text else None
        self._refresh_feedback_visibility()
        if text and timeout_ms > 0:
            self._feedback_timer = GLib.timeout_add(timeout_ms, self._clear_timed_feedback)

    def _clear_timed_feedback(self) -> bool:
        self._feedback_timer = None
        self._feedback = None
        self._refresh_feedback_visibility()
        return False

    def _refresh_feedback_visibility(self) -> None:
        if self._feedback is None or not self._feedback[1]:
            self.feedback_label.hide()
            return
        kind, text = self._feedback
        ctx = self.feedback_label.get_style_context()
        if kind == "warn":
            ctx.remove_class("cp-muted")
            ctx.add_class("cp-warning")
        else:
            ctx.remove_class("cp-warning")
            ctx.add_class("cp-muted")
        self.feedback_label.set_text(text)
        self.feedback_label.set_tooltip_text(text)
        self.feedback_label.show()

    def update_state(self, carly: dict | None, token: str, busy_flag: bool) -> None:
        self._last_carly = carly
        self._last_token = token
        self._last_busy = busy_flag
        label, style, dot_style = self._status_presentation(carly, token)
        self.status_label.set_text(label)
        self.status_label.set_tooltip_text(label)
        sctx = self.status_label.get_style_context()
        for cls in ("cp-muted", "cp-warning"):
            sctx.remove_class(cls)
        sctx.add_class("cp-warning" if style == "warn" else "cp-muted")
        dctx = self.status_dot.get_style_context()
        for cls in ("cp-dot-idle", "cp-dot-work", "cp-dot-warn", "cp-dot-off"):
            dctx.remove_class(cls)
        dctx.add_class(dot_style)

        self._sync_voice_controls(carly, token)
        self._rebuild_history_if_needed(carly)
        self._update_controls()

    def _status_presentation(self, carly: dict | None, token: str) -> tuple[str, str, str]:
        if carly is None or token == "offline":
            return ("Open Tern to connect", "warn", "cp-dot-off")
        if token == "voice":
            phase = ""
            v = carly.get("voice")
            if isinstance(v, dict) and isinstance(v.get("phase"), str):
                phase = v["phase"]
            if phase == "error":
                return ("Voice error · check Tern", "warn", "cp-dot-warn")
            return (f"Voice · {phase.capitalize()}" if phase else "Voice active", "info", "cp-dot-work")
        if token == "working":
            steps = _current_steps(carly)
            if steps:
                done_n = sum(1 for s in steps if isinstance(s, dict) and s.get("state") == "done")
                return (f"Working · {done_n} of {len(steps)} steps", "info", "cp-dot-work")
            return ("Thinking…", "info", "cp-dot-work")
        if token == "draft":
            return ("Finish your draft in Tern first", "warn", "cp-dot-warn")
        if token == "watch":
            panes = _watch_panes(carly)
            if len(panes) == 1:
                return (f"Watching agent #{panes[0]}", "info", "cp-dot-work")
            if panes:
                return (f"Watching {len(panes)} agents", "info", "cp-dot-work")
            return ("Watching agent", "info", "cp-dot-work")
        if token == "ended":
            last = _last_turn(carly)
            if last and str(last.get("error") or ""):
                return ("Turn ended with an error", "warn", "cp-dot-warn")
            return ("Reply ready", "info", "cp-dot-idle")
        if token == "busy":
            return ("Busy in Tern", "warn", "cp-dot-warn")
        return ("Connected to Tern", "info", "cp-dot-idle")

    def _voice_phase(self, carly: dict | None) -> str | None:
        if isinstance(carly, dict):
            v = carly.get("voice")
            if isinstance(v, dict) and isinstance(v.get("phase"), str) and v["phase"]:
                return v["phase"]
        return None

    def _sync_voice_controls(self, carly: dict | None, _token: str) -> None:
        phase = self._voice_phase(carly)
        active = phase is not None and phase not in ("off", "idle", "stopped")
        label = "Stop voice" if active else "Voice"
        self.voice_btn.set_label("Stopping…" if (self.voice_pending and not active)
                                 else "Starting…" if self.voice_pending else label)
        ctx = self.voice_btn.get_style_context()
        if active:
            ctx.add_class("cp-voice-on")
        else:
            ctx.remove_class("cp-voice-on")

    def _update_controls(self) -> None:
        carly = self._last_carly
        phase = self._voice_phase(carly)
        voice_on = phase is not None and phase not in ("off", "idle", "stopped")
        connected = carly is not None and self._last_token != "offline"
        can_compose = (connected and not self._last_busy and not self.send_pending
                       and not self.voice_pending and not voice_on)
        self.entry.set_sensitive(can_compose)
        self.attach_btn.set_sensitive(can_compose and len(self.attachments) < MAX_ATTACHMENTS)
        has_content = bool(self.entry.get_text().strip() or self.attachments)
        self.send_btn.set_sensitive(can_compose and has_content)
        can_toggle_voice = (connected and not self.voice_pending and not self.send_pending
                            and (voice_on or (self._last_token != "working" and not self.attachments)))
        self.voice_btn.set_sensitive(can_toggle_voice)
        self.tern_btn.set_sensitive(not self.open_pending)
        self.voice_btn.set_label("Working…" if self.voice_pending else ("Stop voice" if voice_on else "Voice"))

    def _rebuild_history_if_needed(self, carly: dict | None) -> None:
        turns = _conversation_turns(carly, limit=30) if carly is not None else []
        sig = tuple(
            (str(t.get("asked") or ""), str(t.get("answer") or ""), str(t.get("error") or ""),
             bool(t.get("done")), _steps_done_total(t))
            for t in turns
        ) + (self.app.pet_name, carly is None)
        if sig == self._history_sig:
            return
        previous_len = self._history_sig
        self._history_sig = sig

        adj = self.scroller.get_vadjustment()
        near_bottom = True
        if adj is not None:
            near_bottom = (adj.get_value() + adj.get_page_size()) >= (adj.get_upper() - 48)

        for child in self.messages_box.get_children():
            self.messages_box.remove(child)

        if not turns:
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            box.set_valign(Gtk.Align.CENTER)
            box.set_vexpand(True)
            label = Gtk.Label(label=(f"Open Tern to start chatting with {self.app.pet_name}."
                                     if carly is None else f"Say hello to {self.app.pet_name}!\nWhat would you like to work on?"))
            label.set_line_wrap(True)
            label.set_justify(Gtk.Justification.CENTER)
            label.set_halign(Gtk.Align.CENTER)
            label.get_style_context().add_class("cp-muted")
            box.pack_start(label, False, False, 0)
            self.messages_box.pack_start(box, True, True, 0)
        else:
            for turn in turns:
                self.messages_box.pack_start(self._build_exchange(turn), False, False, 0)
        self.messages_box.show_all()
        if near_bottom or previous_len is None:
            GLib.idle_add(self._scroll_to_bottom)

    def _scroll_to_bottom(self) -> bool:
        adj = self.scroller.get_vadjustment()
        if adj is not None:
            adj.set_value(max(0.0, adj.get_upper() - adj.get_page_size()))
        return False

    def _build_exchange(self, turn: dict) -> Gtk.Widget:
        row = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)

        asked = str(turn.get("asked") or "").strip()
        if asked:
            q_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            q_box.set_halign(Gtk.Align.END)
            cap = Gtk.Label(label="You")
            cap.get_style_context().add_class("cp-caption-user")
            cap.set_xalign(1.0)
            cap.set_halign(Gtk.Align.END)
            q_box.pack_start(cap, False, False, 0)
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            card.get_style_context().add_class("cp-bubble-user")
            lbl = self._bubble_label(asked)
            lbl.set_margin_start(10)
            lbl.set_margin_end(10)
            lbl.set_margin_top(7)
            lbl.set_margin_bottom(7)
            card.pack_start(lbl, False, False, 0)
            q_box.pack_start(card, False, False, 0)
            row.pack_start(q_box, False, False, 0)

        err = str(turn.get("error") or "").strip()
        ans = str(turn.get("answer") or "").strip()
        done = bool(turn.get("done"))

        a_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        a_box.set_halign(Gtk.Align.START)
        cap = Gtk.Label(label=self.app.pet_name)
        cap.get_style_context().add_class("cp-caption")
        cap.set_xalign(0.0)
        a_box.pack_start(cap, False, False, 0)

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        card.get_style_context().add_class("cp-bubble-err" if err else "cp-bubble-ai")
        if err:
            lbl = self._bubble_label(err)
            lbl.get_style_context().add_class("cp-error-text")
        elif ans:
            lbl = self._bubble_label(ans)
        elif not done:
            lbl = self._bubble_label(self._working_line(turn))
            lbl.get_style_context().add_class("cp-muted")
        else:
            lbl = self._bubble_label("(No text reply — check Tern)")
            lbl.get_style_context().add_class("cp-muted")
        lbl.set_margin_start(10)
        lbl.set_margin_end(10)
        lbl.set_margin_top(7)
        lbl.set_margin_bottom(7)
        card.pack_start(lbl, False, False, 0)
        a_box.pack_start(card, False, False, 0)
        row.pack_start(a_box, False, False, 0)
        return row

    def _working_line(self, turn: dict) -> str:
        steps = turn.get("steps")
        if isinstance(steps, list) and steps:
            done_n = sum(1 for s in steps if isinstance(s, dict) and s.get("state") == "done")
            return f"Working on it… ({done_n}/{len(steps)} steps done)"
        return "Thinking…"

    def _bubble_label(self, text: str) -> Gtk.Label:
        lbl = Gtk.Label(label=text)
        lbl.set_xalign(0.0)
        lbl.set_line_wrap(True)
        lbl.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        lbl.set_max_width_chars(38)
        lbl.set_selectable(True)
        return lbl

    # -- bridge actions ------------------------------------------------------

    def _on_send_clicked(self) -> None:
        if self.send_pending:
            return
        text = self.entry.get_text().strip()
        images = [item["png"] for item in self.attachments]
        if not text and not images:
            return
        # Respect current ready state even if clicked via keyboard before signal settled.
        if self._last_carly is None or self._last_busy:
            self.set_feedback("warn", self.status_label.get_text())
            return
        self.send_pending = True
        self._update_controls()
        self.set_feedback("info", f"Sending to {self.app.pet_name}…")
        self.app.worker.submit(
            lambda t: t.send(text, images),
            self._on_send_done,
        )

    def _on_send_done(self, ok: bool, payload: Any) -> None:
        self.send_pending = False
        self.entry.set_sensitive(True)
        if ok and payload == "sent":
            self.entry.set_text("")
            self.clear_attachments()
            self.set_feedback("info", "Message sent.", timeout_ms=2500)
        else:
            msg = payload if (ok and isinstance(payload, str) and payload.strip()) else (
                f"{payload}" if isinstance(payload, Exception) else "Could not send message. Check Tern and try again."
            )
            self.set_feedback("warn", msg)
        self._update_controls()
        if self.get_visible():
            self.entry.grab_focus()
        self.app.request_poll(delay_ms=60, force=True)

    def _on_voice_clicked(self, *_args: Any) -> None:
        if self.voice_pending:
            return
        phase = self._voice_phase(self._last_carly)
        active = phase is not None and phase not in ("off", "idle", "stopped")
        start = not active
        self.voice_pending = True
        self.voice_btn.set_sensitive(False)
        self.voice_btn.set_label("Working…")
        self.app.worker.submit(lambda t: t.voice(start), self._on_voice_done, start)

    def _on_voice_done(self, ok: bool, payload: Any, start: bool) -> None:
        self.voice_pending = False
        self._update_controls()
        if ok and payload == "sent":
            self.set_feedback("info", "Voice starting in Tern…" if start else "Voice stopped.", timeout_ms=2500)
        else:
            msg = payload if (ok and isinstance(payload, str) and payload.strip()) else (
                f"{payload}" if isinstance(payload, Exception) else "Voice control failed. Check Tern."
            )
            self.set_feedback("warn", msg)
        self.app.request_poll(delay_ms=60, force=True)

    def _on_open_tern_clicked(self, *_args: Any) -> None:
        self.app.open_tern()

    def show_action_result(self, ok: bool, payload: Any, action_name: str) -> None:
        if ok and payload == "sent":
            if action_name == "open":
                self.set_feedback("info", "Opened in Tern.", timeout_ms=3000)
        else:
            msg = payload if (ok and isinstance(payload, str) and payload.strip()) else (
                f"{payload}" if isinstance(payload, Exception) else f"Could not {action_name} Tern."
            )
            self.set_feedback("warn", msg)


# ---------------------------------------------------------------------------
# Floating pet window
# ---------------------------------------------------------------------------

def setup_layer_shell_for_window(win: Gtk.Window, keyboard: bool, top_layer: bool) -> bool:
    if GtkLayerShell is None:
        return False
    try:
        if not GtkLayerShell.is_supported():
            return False
        GtkLayerShell.init_for_window(win)
        layer = GtkLayerShell.Layer.TOP if top_layer else GtkLayerShell.Layer.OVERLAY
        GtkLayerShell.set_layer(win, layer)
        mode = GtkLayerShell.KeyboardMode.ON_DEMAND if keyboard else GtkLayerShell.KeyboardMode.NONE
        GtkLayerShell.set_keyboard_mode(win, mode)
        GtkLayerShell.set_exclusive_zone(win, 0)
        for edge in (GtkLayerShell.Edge.LEFT, GtkLayerShell.Edge.TOP, GtkLayerShell.Edge.RIGHT, GtkLayerShell.Edge.BOTTOM):
            GtkLayerShell.set_anchor(win, edge, False)
        return True
    except Exception as exc:
        print(f"{APP_ID}: layer-shell setup skipped: {exc}", file=sys.stderr)
        return False


class PetWindow(Gtk.Window):
    def __init__(self, app: "CarlyPetApp", sheet: SpriteSheet) -> None:
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.app = app
        self.sheet = sheet
        self.set_app_paintable(True)
        self.set_decorated(False)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_keep_above(True)
        self.set_accept_focus(False)
        self.set_can_focus(False)
        self.set_type_hint(Gdk.WindowTypeHint.UTILITY)
        self.set_has_tooltip(True)
        self.set_tooltip_text("Click to chat · Drag to move · Right-click for options")
        self.stick()
        self.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
            | Gdk.EventMask.BUTTON1_MOTION_MASK
            | Gdk.EventMask.ENTER_NOTIFY_MASK
        )
        screen = self.get_screen() or Gdk.Screen.get_default()
        if screen is not None:
            visual = screen.get_rgba_visual()
            if visual is not None:
                self.set_visual(visual)

        self.layer_active = setup_layer_shell_for_window(self, keyboard=False, top_layer=False)
        self.width = 144
        self.height = 156
        self.pos_x = 0
        self.pos_y = 0

        self.pose = "idle"
        self.motion_cue = CUE_REST
        self.direction: str | None = None  # Drag facing override ("left" | "right")
        self.frame_index = 0
        self._anim_id: int | None = None

        self._press_root = (0.0, 0.0)
        self._press_win = (0, 0)
        self._last_motion_x = 0.0
        self._dragging = False
        self._button_down = False
        self._cursor_name = ""

        self.connect("draw", self._on_draw)
        self.connect("button-press-event", self._on_button_press)
        self.connect("motion-notify-event", self._on_motion)
        self.connect("button-release-event", self._on_button_release)
        self.connect("enter-notify-event", self._on_enter)
        self.connect("leave-notify-event", self._on_leave)
        self.connect("configure-event", self._on_configure)

    # -- window geometry -----------------------------------------------------

    def apply_scale(self, scale: float) -> None:
        old_bottom = self.pos_y + self.height
        center_x = self.pos_x + self.width / 2
        self.width = max(24, round(96 * scale))
        self.height = max(26, round(104 * scale))
        self.set_size_request(self.width, self.height)
        self.resize(self.width, self.height)
        nx = round(center_x - self.width / 2)
        ny = round(old_bottom - self.height)
        self.set_position_xy(nx, ny)

    def set_position_xy(self, x: float, y: float) -> None:
        self.pos_x, self.pos_y = int(round(x)), int(round(y))
        if self.layer_active:
            self._layer_move(self.pos_x, self.pos_y)
        else:
            self.move(self.pos_x, self.pos_y)

    def _layer_move(self, x: int, y: int) -> None:
        display = Gdk.Display.get_default()
        mon = display.get_monitor_at_point(int(x + self.width / 2), int(y + self.height / 2))
        if mon is None:
            mon = display.get_primary_monitor() or display.get_monitor(0)
        if mon is None or GtkLayerShell is None:
            return
        area = mon.get_workarea() or mon.get_geometry()
        GtkLayerShell.set_monitor(self, mon)
        GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.LEFT, True)
        GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.TOP, True)
        GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.RIGHT, False)
        GtkLayerShell.set_anchor(self, GtkLayerShell.Edge.BOTTOM, False)
        GtkLayerShell.set_margin(self, GtkLayerShell.Edge.LEFT, x - area.x)
        GtkLayerShell.set_margin(self, GtkLayerShell.Edge.TOP, y - area.y)
        GtkLayerShell.set_margin(self, GtkLayerShell.Edge.RIGHT, 0)
        GtkLayerShell.set_margin(self, GtkLayerShell.Edge.BOTTOM, 0)

    def place_initial(self, x: float, y: float) -> None:
        self.width = max(24, round(96 * self.app.settings["scale"]))
        self.height = max(26, round(104 * self.app.settings["scale"]))
        self.set_size_request(self.width, self.height)
        self.set_default_size(self.width, self.height)
        self.resize(self.width, self.height)
        self.set_position_xy(x, y)

    def _on_configure(self, _widget: Gtk.Widget, event: Gdk.EventConfigure) -> bool:
        if not self._dragging and self.get_window() is not None:
            if self.app.is_x11:
                ox, oy = self.get_window().get_root_origin()
                self.pos_x, self.pos_y = ox, oy
        self.width = event.width
        self.height = event.height
        return False

    def rect(self) -> Rect:
        return Rect(self.pos_x, self.pos_y, self.width, self.height)

    # -- pose & frame animation ---------------------------------------------

    def set_sheet(self, sheet: SpriteSheet) -> None:
        self.sheet = sheet
        self.frame_index = 0
        self._restart_anim_timer()
        self.queue_draw()

    def set_pose(self, pose: str) -> None:
        if pose not in POSE_ORDER:
            pose = "idle"
        if self.pose != pose:
            self.pose = pose
            self.frame_index = 0
        self._restart_anim_timer()
        self.queue_draw()

    def move_cue(self, cue: str) -> None:
        prev_pose = self._effective_pose()
        self.motion_cue = cue
        if self._effective_pose() != prev_pose:
            self.frame_index = 0
        self._restart_anim_timer()
        self.queue_draw()

    def _effective_pose(self) -> str:
        if self.direction is not None:
            return self.direction
        if self.pose != "idle":
            return self.pose
        if self.motion_cue in (CUE_WALK_LEFT, CUE_RUN_LEFT):
            return "left"
        if self.motion_cue in (CUE_WALK_RIGHT, CUE_RUN_RIGHT):
            return "right"
        return "idle"

    def _is_sitting(self) -> bool:
        return (self._effective_pose() == "idle" and self.motion_cue == CUE_SIT and bool(self.sheet.seated))

    def _frames(self) -> list[cairo.ImageSurface]:
        if self._is_sitting():
            return self.sheet.seated
        return self.sheet.rows[self._effective_pose()]

    def _frame_interval_ms(self) -> int:
        sitting = self._is_sitting()
        cur = self._effective_pose()
        idx = self.frame_index
        if sitting:
            secs = SEATED_DURATIONS[idx % len(SEATED_DURATIONS)]
        elif self.pose == "idle" and self.direction is None and self.motion_cue in (CUE_WALK_LEFT, CUE_WALK_RIGHT):
            secs = 0.15
        else:
            secs = pose_duration(cur, idx)
        return max(16, round(secs * 1000))

    def _restart_anim_timer(self) -> None:
        if self._anim_id is not None:
            GLib.source_remove(self._anim_id)
            self._anim_id = None
        self._anim_id = GLib.timeout_add(self._frame_interval_ms(), self._advance_frame)

    def stop_animations(self) -> None:
        if self._anim_id is not None:
            GLib.source_remove(self._anim_id)
            self._anim_id = None

    def _advance_frame(self) -> bool:
        self._anim_id = None
        frames = self._frames()
        if not frames:
            return False
        nxt = (self.frame_index + 1) % len(frames)
        if self._is_sitting() and nxt == 0 and len(frames) > 1:
            nxt = 1  # Frame 0 is the sit-down transition, not part of the loop.
        self.frame_index = nxt
        if nxt == 0 and self.pose in ("celebrate", "error"):
            self.pose = "working" if self.app.current_working else "idle"
        self.queue_draw()
        self._anim_id = GLib.timeout_add(self._frame_interval_ms(), self._advance_frame)
        return False

    def _on_draw(self, _widget: Gtk.Widget, cr: cairo.Context) -> bool:
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0, 0, 0, 0)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)

        cur = self._effective_pose()
        surf: cairo.ImageSurface
        if cur == "idle" and self.motion_cue.startswith(CUE_LOOK_PREFIX) and self.sheet.looks:
            try:
                angle = int(self.motion_cue[len(CUE_LOOK_PREFIX):])
                surf = self.sheet.looks[angle % 16]
            except ValueError:
                surf = self._frames()[self.frame_index % len(self._frames())]
        else:
            frames = self._frames()
            surf = frames[self.frame_index % len(frames)]
        cr.save()
        cr.scale(self.width / 96.0, self.height / 104.0)
        cr.set_source_surface(surf, 0, 0)
        cr.get_source().set_filter(cairo.FILTER_NEAREST)
        cr.paint()
        cr.restore()
        return True

    # -- pointer interaction -------------------------------------------------

    def _set_cursor(self, name: str) -> None:
        if name == self._cursor_name:
            return
        self._cursor_name = name
        win = self.get_window()
        display = Gdk.Display.get_default()
        if win is not None and display is not None:
            win.set_cursor(Gdk.Cursor.new_from_name(display, name) if name else None)

    def _on_enter(self, _widget: Gtk.Widget, _event: Gdk.EventCrossing) -> bool:
        self._set_cursor("grabbing" if self._dragging else "pointer")
        return False

    def _on_leave(self, _widget: Gtk.Widget, _event: Gdk.EventCrossing) -> bool:
        if not self._dragging:
            self._set_cursor("")
        return False

    def _on_button_press(self, _widget: Gtk.Widget, event: Gdk.EventButton) -> bool:
        if event.button == 1:
            self._button_down = True
            self._dragging = False
            self._press_root = event.get_root_coords()
            self._press_win = (self.pos_x, self.pos_y)
            self._last_motion_x = self._press_root[0]
            return True
        if event.button == 3:
            self.app.show_pet_menu(event)
            return True
        return False

    def _on_motion(self, _widget: Gtk.Widget, event: Gdk.EventMotion) -> bool:
        if not self._button_down or not (event.state & Gdk.ModifierType.BUTTON1_MASK):
            self._set_cursor("pointer")
            return False
        rx, ry = event.get_root_coords()
        dx, dy = rx - self._press_root[0], ry - self._press_root[1]
        if not self._dragging and abs(dx) + abs(dy) >= 5:
            self._dragging = True
            self._set_cursor("grabbing")
            self.app.on_pet_drag_started()
        if self._dragging:
            nx = self._press_win[0] + dx
            ny = self._press_win[1] + dy
            mdx = rx - self._last_motion_x
            self._last_motion_x = rx
            if abs(mdx) >= 1:
                self.direction = "left" if mdx < 0 else "right"
            self.set_position_xy(nx, ny)
            self.app.on_pet_moved()
        return True

    def _on_button_release(self, _widget: Gtk.Widget, event: Gdk.EventButton) -> bool:
        if event.button != 1:
            return False
        was_drag = self._dragging
        self._button_down = False
        self._dragging = False
        self.direction = None
        self._set_cursor("pointer")
        self.queue_draw()
        if was_drag:
            self.app.on_pet_drag_finished((self.pos_x, self.pos_y))
        else:
            self.app.toggle_chat()
        return True


# ---------------------------------------------------------------------------
# Serial bridge worker thread
# ---------------------------------------------------------------------------

class BridgeWorker:
    """Single background thread that owns and calls bridge.Tern serially."""

    def __init__(self) -> None:
        self.jobs: queue.Queue = queue.Queue()
        self.thread = threading.Thread(target=self._run, name="carly-pet-bridge", daemon=True)
        self._stop = False
        self.thread.start()

    def submit(self, fn: Callable[[Any], Any], callback: Callable[..., Any], *extra: Any) -> None:
        self.jobs.put(("async", fn, callback, extra, None))

    def submit_sync(self, fn: Callable[[Any], Any], timeout: float) -> tuple[bool, Any]:
        q: queue.Queue = queue.Queue(maxsize=1)
        self.jobs.put(("sync", fn, None, (), q))
        try:
            return q.get(timeout=timeout)
        except queue.Empty:
            return (False, "Timed out waiting for Tern.")

    def _run(self) -> None:
        tern: Any = None
        while True:
            item = self.jobs.get()
            if item is None:
                return
            kind, fn, callback, extra, q = item
            try:
                if tern is None:
                    tern = _bridge.Tern()
                value = fn(tern)
                ok, payload = True, value
            except Exception as exc:  # Surface bridge errors in the UI instead of crashing the worker.
                ok, payload = False, exc
            if kind == "sync":
                if q is not None:
                    q.put((ok, payload))
            else:
                GLib.idle_add(_deliver_callback, callback, ok, payload, extra)

    def stop(self) -> None:
        self.jobs.put(None)


def _deliver_callback(callback: Callable[..., Any], ok: bool, payload: Any, extra: tuple) -> bool:
    callback(ok, payload, *extra)
    return False


# ---------------------------------------------------------------------------
# Single-instance lock + local control socket
# ---------------------------------------------------------------------------

class SingleInstance:
    def __init__(self, tag: str, enabled: bool = True) -> None:
        runtime = os.environ.get("XDG_RUNTIME_DIR")
        base = Path(runtime) if runtime and os.path.isdir(runtime) and os.access(runtime, os.W_OK) else Path(tempfile.gettempdir())
        uid = os.getuid() if hasattr(os, "getuid") else 0
        digest = hashlib.sha256(f"{uid}:{tag}".encode()).hexdigest()[:12]
        self.lock_path = base / f"carly-pet-{digest}.lock"
        self.sock_path = base / f"carly-pet-{digest}.sock"
        self.enabled = enabled
        self.lock_fd: int | None = None
        self.sock: socket.socket | None = None
        self.on_message: Callable[[str], None] | None = None

    def acquire_or_forward(self, forward_cmd: str) -> str:
        """Return 'primary' to run the app, 'forwarded' to exit 0, or 'error' to exit 1."""
        if not self.enabled:
            self._open_socket()
            return "primary"
        try:
            fd = os.open(str(self.lock_path), os.O_CREAT | os.O_RDWR, 0o600)
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            try:
                os.close(fd)
            except OSError:
                pass
            return "forwarded" if self._forward(forward_cmd) else "error"
        self.lock_fd = fd
        try:
            self.sock_path.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            pass
        self._open_socket()
        return "primary"

    def _open_socket(self) -> None:
        try:
            self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.sock.bind(str(self.sock_path))
            os.chmod(self.sock_path, 0o600)
            self.sock.listen(8)
            self.sock.setblocking(False)
            GLib.io_add_watch(self.sock, GLib.PRIORITY_DEFAULT, GLib.IO_IN | GLib.IO_HUP, self._on_io)
        except OSError as exc:
            print(f"{APP_ID}: control socket unavailable ({exc}); continuing with lock only.", file=sys.stderr)

    def _forward(self, cmd: str) -> bool:
        for attempt in range(2):
            try:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                    s.settimeout(1.5)
                    s.connect(str(self.sock_path))
                    s.sendall((cmd + "\n").encode("utf-8"))
                    s.recv(64)
                    return True
            except OSError:
                time.sleep(0.15)
        print("Carly Pet is already running (or starting up).", file=sys.stderr)
        return False

    def _on_io(self, _fd: Any, _cond: GLib.IOCondition) -> bool:
        if self.sock is None:
            return False
        try:
            conn, _ = self.sock.accept()
            conn.settimeout(1.0)
            data = conn.recv(128).decode("utf-8", "replace").strip()
            try:
                conn.sendall(b"ok\n")
            except OSError:
                pass
            conn.close()
            if data and self.on_message is not None:
                self.on_message(data)
        except OSError:
            pass
        return True

    def close(self) -> None:
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None
        if self.lock_fd is not None:
            try:
                self.sock_path.unlink()
            except OSError:
                pass
        if self.lock_fd is not None:
            try:
                fcntl.flock(self.lock_fd, fcntl.LOCK_UN)
                os.close(self.lock_fd)
            except OSError:
                pass
            self.lock_fd = None


# ---------------------------------------------------------------------------
# Helpers over state["carly"] dicts
# ---------------------------------------------------------------------------

def _last_turn(carly: dict) -> dict | None:
    turns = carly.get("turns")
    if isinstance(turns, list) and turns and isinstance(turns[-1], dict):
        return turns[-1]
    return None


def _current_steps(carly: dict) -> list:
    last = _last_turn(carly)
    if last and isinstance(last.get("steps"), list):
        return last["steps"]
    return []


def _steps_done_total(turn: dict) -> tuple[int, int]:
    steps = turn.get("steps")
    if not isinstance(steps, list):
        return (0, 0)
    done_n = sum(1 for s in steps if isinstance(s, dict) and s.get("state") == "done")
    return (done_n, len(steps))


def _conversation_turns(carly: dict, limit: int = 30) -> list[dict]:
    turns = carly.get("turns")
    if not isinstance(turns, list):
        return []
    active = [t for t in turns if isinstance(t, dict) and t.get("past") is not True]
    return active[-limit:]


def _watch_panes(carly: dict) -> list[int]:
    tasks = carly.get("tasks")
    if not isinstance(tasks, list):
        return []
    panes: list[int] = []
    for task in tasks:
        if not isinstance(task, dict):
            continue
        pane = task.get("pane")
        if (task.get("on") != "agent_finished" or task.get("paused")
                or not isinstance(pane, int) or isinstance(pane, bool)
                or task.get("title") != f"{APP_TITLE} · Agent #{pane}"
                or task.get("by") not in ("carly", "plugin:carly-pet")):
            continue
        if pane not in panes:
            panes.append(pane)
    return panes


class TurnMonitor:
    """Edge-triggered turn state monitor (first observation is only a baseline)."""

    def __init__(self) -> None:
        self.last_key: tuple | None = None

    def receive(self, carly: dict | None, token: str) -> tuple | None:
        if carly is None:
            key: tuple = ("offline",)
        elif token == "working":
            key = ("working",)
        else:
            last = _last_turn(carly)
            if last is not None and last.get("done") is True and last.get("past") is not True:
                question = str(last.get("asked") or "")
                error = str(last.get("error") or "")
                answer = str(last.get("answer") or "")
                digest = hashlib.sha256("\x00".join((str(len(carly.get("turns") or [])), question, error, answer)).encode()).hexdigest()[:20]
                key = ("completed", digest, bool(error), error if error else answer)
            else:
                key = ("idle",)
        prev = self.last_key
        self.last_key = key
        if prev is None or prev == key:
            return None
        if key[0] == "completed":
            raw = key[3]
            preview = " ".join(raw.split())[:240]
            return ("result", bool(key[2]), preview)
        if key[0] == "working":
            return ("working",)
        return ("idle",)


# ---------------------------------------------------------------------------
# Main application controller
# ---------------------------------------------------------------------------

class CarlyPetApp:
    def __init__(self, settings: Settings, artwork_dir: Path | None = None,
                 start_with_chat: bool = False) -> None:
        self.settings = settings
        self.artwork_dir = artwork_dir
        self.is_x11 = Gdk.Display.get_default().__class__.__name__.lower().find("x11") >= 0 or self._is_x11_display()
        self.shutting_down = False

        # GTK CSS scoped to Carly Pet windows and menus.
        css = Gtk.CssProvider()
        css.load_from_data(CSS.encode("utf-8"))
        screen = Gdk.Screen.get_default()
        if screen is not None:
            Gtk.StyleContext.add_provider_for_screen(screen, css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        self.pets = discover_pets(artwork_dir=artwork_dir)
        if not self.pets:
            raise RuntimeError("No readable pet artwork found. Reinstall Carly Pet to restore Artwork/.")
        self.sheet = self._load_selected_sheet()

        self.worker = BridgeWorker()
        self.monitor = TurnMonitor()
        self.motion = PetMotion()
        self.home = (0.0, 0.0)

        self.pet_win = PetWindow(self, self.sheet)
        self.pet_win.apply_scale(self.settings["scale"])
        self._place_initial_pet()

        self.bubble = BubbleWindow()
        self.chat = ChatWindow(self)
        self.chat.set_portrait(self.sheet.portrait_pixbuf)
        self.chat.set_identity(self.pet_name)

        self.menu: Gtk.Menu | None = None
        self.menu_open = False
        self.current_working = False
        self.last_carly: dict | None = None
        self.last_token = "offline"
        self.voice_phase: str | None = None

        self.pending_result: tuple[bool, str] | None = None
        self.notice_active = False

        self._poll_id: int | None = None
        self.poll_in_flight = False
        self._motion_id: int | None = None
        self._save_id: int | None = None

        self.pet_win.set_has_tooltip(False)
        self.bubble.connect("notify::visible", self._sync_pet_tooltip)
        self.chat.connect("notify::visible", self._sync_pet_tooltip)
        self.shortcut = None
        if self.is_x11 and not os.environ.get("WAYLAND_DISPLAY"):
            from shortcut import bind_visibility
            self.shortcut = bind_visibility(self.toggle_visibility)
        self.pet_win.show_all()
        self.pet_win.move_cue(CUE_REST)
        self.request_poll(delay_ms=30)
        if start_with_chat:
            GLib.idle_add(lambda: (self.open_chat(), False)[1])

        try:
            from gi.repository import GLibUnix
            add_sig = GLibUnix.signal_add
        except ImportError:
            add_sig = GLib.unix_signal_add
        add_sig(GLib.PRIORITY_DEFAULT, signal.SIGINT, self.quit)
        add_sig(GLib.PRIORITY_DEFAULT, signal.SIGTERM, self.quit)

    @staticmethod
    def _is_x11_display() -> bool:
        backend = os.environ.get("GDK_BACKEND", "")
        if "x11" in backend:
            return True
        name = type(Gdk.Display.get_default()).__name__.lower()
        return "x11" in name

    # -- pet identity and selection -----------------------------------------

    @property
    def pet_name(self) -> str:
        custom = (self.settings["pet_name"] or "").strip()
        return custom or self.sheet.pet.name

    def _load_selected_sheet(self) -> SpriteSheet:
        wanted = self.settings["pet"]
        for spec in self.pets:
            if spec.id == wanted or str(spec.path) == wanted:
                try:
                    return SpriteSheet(spec)
                except ValueError as exc:
                    print(f"{APP_ID}: {exc}", file=sys.stderr)
        for spec in self.pets:
            try:
                return SpriteSheet(spec)
            except ValueError:
                continue
        raise RuntimeError("None of the pet atlases could be loaded.")

    def select_pet(self, spec: PetSpec) -> None:
        try:
            sheet = SpriteSheet(spec)
        except ValueError as exc:
            self.show_dialog("Could not load pet", str(exc), parent=self.chat if self.chat.get_visible() else self.pet_win)
            return
        self.sheet = sheet
        self.settings["pet"] = spec.id
        self.pet_win.set_sheet(sheet)
        self.chat.set_portrait(sheet.portrait_pixbuf)
        self.chat.set_identity(self.pet_name)
        self._save_soon()

    def prompt_rename(self) -> None:
        parent = self.chat if self.chat.get_visible() else self.pet_win
        dlg = Gtk.Dialog(title=f"Rename {self.pet_name}", transient_for=parent, modal=True)
        dlg.get_style_context().add_class("cp-dialog")
        dlg.add_button("_Cancel", Gtk.ResponseType.CANCEL)
        ok_btn = dlg.add_button("_Save", Gtk.ResponseType.OK)
        ok_btn.get_style_context().add_class("cp-send")
        dlg.set_default_size(320, -1)
        dlg.set_resizable(False)
        content = dlg.get_content_area()
        content.set_spacing(10)
        content.set_margin_start(18)
        content.set_margin_end(18)
        content.set_margin_top(16)
        content.set_margin_bottom(14)
        title = Gtk.Label(label="What should your pet be called?")
        title.set_xalign(0)
        title.get_style_context().add_class("cp-dialog-title")
        content.pack_start(title, False, False, 0)
        entry = Gtk.Entry()
        entry.set_text(self.pet_name)
        entry.set_max_length(40)
        entry.set_activates_default(True)
        content.pack_start(entry, False, False, 0)
        entry.select_region(0, -1)
        dlg.show_all()
        resp = dlg.run()
        value = " ".join(entry.get_text().split())
        dlg.destroy()
        if resp == Gtk.ResponseType.OK and value:
            default_names = {p.name for p in self.pets}
            self.settings["pet_name"] = "" if value == self.sheet.pet.name and value in default_names else value
            self.chat.set_identity(self.pet_name)
            self.pet_win.set_tooltip_text(f"{self.pet_name} · Click to chat · Drag to move · Right-click for options")
            self._save_soon()

    # -- geometry helpers ----------------------------------------------------

    def workarea_for_point(self, x: float, y: float) -> Rect:
        display = Gdk.Display.get_default()
        mon = display.get_monitor_at_point(int(x), int(y))
        if mon is None:
            mon = display.get_primary_monitor() or (display.get_monitor(0) if display.get_n_monitors() > 0 else None)
        if mon is None:
            root = Gdk.Screen.get_default().get_root_window()
            rw, rh = root.get_width(), root.get_height()
            return Rect(0, 0, rw, rh)
        area = mon.get_workarea() or mon.get_geometry()
        return Rect(area.x, area.y, area.width, area.height)

    def screen_rects_union(self) -> Rect:
        display = Gdk.Display.get_default()
        n = max(1, display.get_n_monitors())
        rects = []
        for i in range(n):
            mon = display.get_monitor(i)
            if mon is None:
                continue
            a = mon.get_geometry()
            rects.append(Rect(a.x, a.y, a.width, a.height))
        if not rects:
            return Rect(0, 0, 1920, 1080)
        x0 = min(r.x for r in rects)
        y0 = min(r.y for r in rects)
        x1 = max(r.right for r in rects)
        y1 = max(r.bottom for r in rects)
        return Rect(x0, y0, x1 - x0, y1 - y0)

    def pointer_info(self) -> tuple[tuple[float, float], Rect]:
        display = Gdk.Display.get_default()
        seat = display.get_default_seat() if display is not None else None
        dev = seat.get_pointer() if seat is not None else None
        if dev is not None:
            _scr, px, py = dev.get_position()
        else:
            px, py = self.home[0], self.home[1]
        return (float(px), float(py)), self.workarea_for_point(px, py)

    def _place_initial_pet(self) -> None:
        wa = self.workarea_for_point(self.screen_rects_union().mid_x, self.screen_rects_union().mid_y)
        px = self.settings["pet_x"]
        py = self.settings["pet_y"]
        pw, ph = round(96 * self.settings["scale"]), round(104 * self.settings["scale"])
        if px is not None and py is not None:
            all_union = self.screen_rects_union()
            if all_union.contains(px + pw / 2, py + ph / 2):
                pos = (float(px), float(py))
            else:
                pos = (wa.right - pw - 36, wa.bottom - ph - 36)
        else:
            pos = (wa.right - pw - 36, wa.bottom - ph - 36)
        self.pet_win.place_initial(pos[0], pos[1])
        self.home = (float(self.pet_win.pos_x), float(self.pet_win.pos_y))

    # -- chat panel visibility ----------------------------------------------

    def toggle_chat(self) -> None:
        if self.chat.get_visible():
            self.chat.hide_panel()
        else:
            self.open_chat()

    def _sync_pet_tooltip(self, *_args: Any) -> None:
        show_tip = not self.chat.get_visible() and not self.bubble.get_visible()
        self.pet_win.set_has_tooltip(show_tip)

    def open_chat(self) -> None:
        if not self.pet_win.get_visible():
            self.show_pet_from_external()
        self._sync_pet_tooltip()
        self.stop_motion(dismiss=True)
        self.pending_result = None
        self.notice_active = False
        self.bubble.dismiss()
        if not self.current_working:
            self.pet_win.set_pose("idle")
        self.chat.show_panel()
        self.chat.update_state(self.last_carly, self.last_token, self._busy_now())

    def on_chat_hidden(self) -> None:
        if self.shutting_down:
            return
        self._save_soon()
        self.resume_motion(returning=False)

    def on_pet_moved(self) -> None:
        if self.chat.get_visible():
            self.chat.reposition_near_pet()
        if self.bubble.get_visible():
            self.bubble.reposition(self.pet_win.rect(), self.workarea_for_point(self.pet_win.rect().mid_x, self.pet_win.rect().mid_y))

    # -- motion control ------------------------------------------------------

    def _cancel_motion_tick(self) -> None:
        if self._motion_id is not None:
            GLib.source_remove(self._motion_id)
            self._motion_id = None

    def stop_motion(self, dismiss: bool = False) -> None:
        self._cancel_motion_tick()
        self.motion.stop()
        self.pet_win.move_cue(CUE_REST)
        if dismiss:
            self.bubble.dismiss()

    def motion_paused(self) -> bool:
        return (
            self.shutting_down
            or not self.pet_win.get_visible()
            or self.chat.get_visible()
            or self.pet_win._dragging
            or self.menu_open
            or self.pending_result is not None
            or self.notice_active
            or self.current_working
        )

    def resume_motion(self, returning: bool = False) -> None:
        self._cancel_motion_tick()
        if self.motion_paused():
            return
        now = time.monotonic()
        wa = self.workarea_for_point(self.pet_win.rect().mid_x, self.pet_win.rect().mid_y)
        step = self.motion.resume(self.settings["movement"], now,
                                  (self.pet_win.pos_x, self.pet_win.pos_y),
                                  (self.pet_win.width, self.pet_win.height),
                                  self.home, wa, returning)
        self._apply_motion_step(step, arrival_kind="normal")

    def _apply_motion_step(self, step: MotionStep, arrival_kind: str) -> None:
        self.pet_win.move_cue(step.cue)
        if step.origin is not None:
            self.pet_win.set_position_xy(*step.origin)
            self.on_pet_moved()
        if step.arrived:
            if arrival_kind == "deliver":
                self.deliver_here()
            return
        self._cancel_motion_tick()
        if step.delay is not None and not self.motion_paused():
            self._motion_id = GLib.timeout_add(max(16, round(step.delay * 1000)), self._motion_tick, arrival_kind)

    def _motion_tick(self, arrival_kind: str) -> bool:
        self._motion_id = None
        if self.motion_paused():
            return False
        now = time.monotonic()
        home = self.home
        pos = (self.pet_win.pos_x, self.pet_win.pos_y)
        size = (self.pet_win.width, self.pet_win.height)
        step = self.motion.advance(
            now, pos, size, home,
            lambda: self.workarea_for_point(pos[0] + size[0] / 2, pos[1] + size[1] / 2),
            self.pointer_info,
        )
        self._apply_motion_step(step, arrival_kind)
        return False

    def on_pet_drag_started(self) -> None:
        self.stop_motion(dismiss=True)
        self.pending_result = None
        self.notice_active = False

    def on_pet_drag_finished(self, pos: tuple[float, float]) -> None:
        self.home = (float(pos[0]), float(pos[1]))
        self.settings["pet_x"] = int(self.home[0])
        self.settings["pet_y"] = int(self.home[1])
        self._save_soon()
        self.resume_motion(returning=False)

    # -- observation polling -------------------------------------------------

    def _busy_now(self) -> bool:
        if self.last_carly is None:
            return True
        try:
            return bool(_bridge.busy(self.last_carly))
        except Exception:
            return True

    def _token_now(self, carly: dict | None) -> str:
        if carly is None:
            return "offline"
        try:
            tok = _bridge.status(carly)
            return tok if isinstance(tok, str) and tok else "idle"
        except Exception:
            return "idle"

    def request_poll(self, delay_ms: int = 0, force: bool = False) -> None:
        if self.shutting_down:
            return
        if self._poll_id is not None:
            if force or delay_ms == 0:
                GLib.source_remove(self._poll_id)
                self._poll_id = None
            else:
                return
        if delay_ms <= 0:
            self._poll_tick()
        else:
            self._poll_id = GLib.timeout_add(delay_ms, self._poll_tick)

    def _poll_tick(self) -> bool:
        self._poll_id = None
        if self.shutting_down or not self.pet_win.get_visible():
            return False
        if self.poll_in_flight:
            self._poll_id = GLib.timeout_add(250, self._poll_tick)
            return False
        self.poll_in_flight = True
        self.worker.submit(lambda t: t.observe(), self._on_observed)
        return False

    def _on_observed(self, ok: bool, payload: Any) -> None:
        self.poll_in_flight = False
        if self.shutting_down or not self.pet_win.get_visible():
            return
        carly = payload if (ok and isinstance(payload, dict)) else None
        self.last_carly = carly
        token = self._token_now(carly)
        self.last_token = token

        self.voice_phase = None
        if isinstance(carly, dict):
            v = carly.get("voice")
            if isinstance(v, dict) and isinstance(v.get("phase"), str) and v["phase"]:
                self.voice_phase = v["phase"]
        self.current_working = (token == "working")

        if self.chat.get_visible():
            self.chat.update_state(carly, token, self._busy_now())

        event = self.monitor.receive(carly, token)
        # Losing the relay must not recall an answer already being delivered or dismiss a notice.
        if carly is None:
            if self.pending_result is None and not self.notice_active:
                if self.current_working and self.pet_win.pose != "celebrate":
                    self.pet_win.set_pose("working")
                elif self.pet_win.pose == "working":
                    self.pet_win.set_pose("idle")
                    self.resume_motion(returning=True)
        elif event is not None:
            self._handle_turn_event(event)

        if carly is not None:
            if self.current_working and self.pet_win.pose not in ("celebrate", "error"):
                self.pet_win.set_pose("working")
            elif not self.current_working and self.pet_win.pose == "working":
                self.pet_win.set_pose("idle")
                self.resume_motion(returning=True)

        next_ms = 3000 if (ok and carly is None) else (950 if (self.current_working or self.chat.get_visible()) else 1700)
        if not ok:
            next_ms = 4000
        self.request_poll(delay_ms=next_ms)

    def _handle_turn_event(self, event: tuple) -> None:
        kind = event[0]
        self.stop_motion(dismiss=True)
        self.notice_active = False
        self.pending_result = None
        if kind == "working":
            self.pet_win.set_pose("working")
            if self.settings["chatter"] and self.voice_phase is None and self.pet_win.get_visible() and not self.chat.get_visible():
                self.bubble.show_text("Let me take a look…", self.pet_name, failed=False, seconds=3.0)
                self._anchor_bubble()
        elif kind == "idle":
            self.pet_win.set_pose("idle")
            self.resume_motion(returning=True)
        elif kind == "result":
            failed, preview = bool(event[1]), str(event[2] or "")
            if self.chat.get_visible():
                self.pet_win.set_pose("error" if failed else "celebrate")
                if self.settings["show_previews"] and preview:
                    self.bubble.show_text(preview, self.pet_name, failed=failed, seconds=7.0)
                    self._anchor_bubble()
                return
            self.pending_result = (failed, preview)
            if self.settings["movement"] == "stay":
                self.deliver_here()
                return
            now = time.monotonic()
            pointer, wa = self.pointer_info()
            pos = (self.pet_win.pos_x, self.pet_win.pos_y)
            size = (self.pet_win.width, self.pet_win.height)
            step = self.motion.deliver(now, pos, size, pointer, wa)
            self.pet_win.set_pose("idle")
            self._apply_motion_step(step, arrival_kind="deliver")

    def deliver_here(self) -> None:
        result = self.pending_result
        self.pending_result = None
        if result is None:
            return
        failed, preview = result
        if self.settings["show_previews"] and preview:
            text = preview
        elif failed:
            text = f"Something went wrong. Click to open {self.pet_name}."
        else:
            text = f"Reply ready. Click to open {self.pet_name}."
        self.pet_win.set_pose("error" if failed else "celebrate")
        self.notice_active = True
        self.bubble.show_text(text, self.pet_name, failed=failed, seconds=8.0, on_dismiss=self._on_notice_done)
        self._anchor_bubble()

    def _anchor_bubble(self) -> None:
        rect = self.pet_win.rect()
        self.bubble.reposition(rect, self.workarea_for_point(rect.mid_x, rect.mid_y))

    def _on_notice_done(self) -> None:
        self.notice_active = False
        if self.pet_win.pose not in ("working",):
            self.pet_win.set_pose("working" if self.current_working else "idle")
        self.resume_motion(returning=True)

    # -- menus ---------------------------------------------------------------

    def show_pet_menu(self, event: Gdk.EventButton) -> None:
        self.menu_open = True
        menu = Gtk.Menu()
        menu.get_style_context().add_class("carly-pet-menu")
        menu.connect("hide", self._on_menu_hide)
        self.menu = menu

        def add_item(label: str, cb: Callable[[], None], parent: Gtk.Menu | None = None, check: bool | None = None, active: bool = False):
            target = parent if parent is not None else menu
            item = Gtk.CheckMenuItem(label=label) if check is not None else Gtk.MenuItem(label=label)
            if check is not None:
                item.set_active(check)
            item.connect("activate", lambda *_: cb())
            target.append(item)
            item.show()
            return item

        add_item(f"Ask {self.pet_name}…", self.open_chat)
        add_item("Rename…", self.prompt_rename)
        add_item("Open in Tern…", self.open_tern)
        menu.append(Gtk.SeparatorMenuItem())
        menu.get_children()[-1].show()

        # Pet picker submenu
        pet_item = Gtk.MenuItem(label="Pet")
        pet_sub = Gtk.Menu()
        pet_sub.get_style_context().add_class("carly-pet-menu")
        p_group: list[Gtk.RadioMenuItem] = []
        for spec in self.pets:
            ri = Gtk.RadioMenuItem(group=p_group[-1] if p_group else None, label=spec.name)
            ri.set_active(spec.path.resolve() == self.sheet.pet.path.resolve())
            ri.connect("activate", lambda _w, s=spec: (self.select_pet(s) if _w.get_active() else None))
            pet_sub.append(ri)
            ri.show()
            p_group.append(ri)
        pet_sub.append(Gtk.SeparatorMenuItem())
        pet_sub.get_children()[-1].show()
        add_item("Open Pets Folder…", self.open_pets_folder, parent=pet_sub)
        pet_item.set_submenu(pet_sub)
        menu.append(pet_item)
        pet_item.show()

        # Size submenu
        size_item = Gtk.MenuItem(label="Size")
        size_sub = Gtk.Menu()
        size_sub.get_style_context().add_class("carly-pet-menu")
        s_group: list[Gtk.RadioMenuItem] = []
        for pct in SIZES:
            ri = Gtk.RadioMenuItem(group=s_group[-1] if s_group else None, label=f"{pct}%")
            ri.set_active(abs(self.settings["scale"] - pct / 100.0) < 0.001)
            ri.connect("activate", lambda w, p=pct: (self.set_scale(p / 100.0) if w.get_active() else None))
            size_sub.append(ri)
            ri.show()
            s_group.append(ri)
        size_item.set_submenu(size_sub)
        menu.append(size_item)
        size_item.show()

        # Movement submenu
        move_item = Gtk.MenuItem(label="Movement")
        move_sub = Gtk.Menu()
        move_sub.get_style_context().add_class("carly-pet-menu")
        m_group: list[Gtk.RadioMenuItem] = []
        for key, label in MOVEMENT_MODES:
            ri = Gtk.RadioMenuItem(group=m_group[-1] if m_group else None, label=label)
            ri.set_active(self.settings["movement"] == key)
            ri.connect("activate", lambda w, k=key: (self.set_movement(k) if w.get_active() else None))
            move_sub.append(ri)
            ri.show()
            m_group.append(ri)
        move_item.set_submenu(move_sub)
        menu.append(move_item)
        move_item.show()

        add_item("Little chatter", lambda: self.toggle_setting("chatter"), check=self.settings["chatter"])
        add_item("Show reply previews", lambda: self.toggle_setting("show_previews"), check=self.settings["show_previews"])

        if self.pet_win.get_visible():
            hint = "Ctrl+Alt+P" if self.shortcut else "run again to restore"
            add_item(f"Hide pet ({hint})", self.hide_pet)
        menu.append(Gtk.SeparatorMenuItem())
        menu.get_children()[-1].show()
        add_item("Quit", self.quit)

        menu.popup_at_pointer(event)

    def _on_menu_hide(self, _menu: Gtk.Menu) -> None:
        self.menu_open = False
        self.menu = None
        self.resume_motion(returning=False)

    def toggle_setting(self, key: str) -> None:
        self.settings[key] = not bool(self.settings[key])
        if key == "show_previews" and not self.settings["show_previews"] and self.notice_active:
            self.bubble.dismiss()
            self._on_notice_done()
        self._save_soon()

    def set_scale(self, scale: float) -> None:
        self.settings["scale"] = float(scale)
        self.pet_win.apply_scale(scale)
        self.home = (float(self.pet_win.pos_x), float(self.pet_win.pos_y))
        self.settings["pet_x"] = int(self.home[0])
        self.settings["pet_y"] = int(self.home[1])
        self.on_pet_moved()
        self._save_soon()
        if not self.motion_paused():
            self.resume_motion(returning=False)

    def set_movement(self, mode: str) -> None:
        self.settings["movement"] = mode
        self._save_soon()
        self.stop_motion(dismiss=False)
        self.resume_motion(returning=False)

    def open_pets_folder(self) -> None:
        folder = user_pets_dir()
        try:
            folder.mkdir(parents=True, exist_ok=True)
            uri = folder.as_uri()
            Gio.AppInfo.launch_default_for_uri(uri, None)
        except Exception as exc:
            self.show_dialog("Pets folder", f"Place custom pet folders or PNG/WebP sheets in:\n{folder}\n\n({exc})",
                             parent=self.chat if self.chat.get_visible() else self.pet_win)

    def toggle_visibility(self) -> None:
        if self.pet_win.get_visible():
            self.hide_pet()
        else:
            self.show_pet_from_external()

    def hide_pet(self) -> None:
        self.pet_win.hide()
        self.chat.hide_panel()
        self.stop_motion(dismiss=True)
        self.pet_win.stop_animations()
        self.pending_result = None
        self.notice_active = False
        self.monitor = TurnMonitor()

    def show_pet_from_external(self) -> None:
        self.pet_win.show_all()
        self.pet_win.set_pose("working" if self.current_working else "idle")
        self.resume_motion(returning=False)
        self.request_poll(force=True)

    def open_tern(self) -> None:
        def _done(ok: bool, payload: Any) -> None:
            if self.chat.get_visible():
                self.chat.show_action_result(ok, payload, "open")
            elif self.pet_win.get_visible() and not (ok and payload == "sent"):
                msg = payload if isinstance(payload, str) and payload else "Could not open Tern."
                self.bubble.show_text(msg, self.pet_name, failed=True, seconds=5.0)
                self._anchor_bubble()
        self.worker.submit(lambda t: t.open(), _done)

    # -- persistence & lifecycle --------------------------------------------

    def _save_soon(self) -> None:
        if self.shutting_down:
            return
        if self._save_id is not None:
            return
        self._save_id = GLib.timeout_add(400, self._flush_save)

    def _flush_save(self) -> bool:
        self._save_id = None
        self.settings.save()
        return False

    def quit(self) -> bool:
        if self.shutting_down:
            return False
        self.shutting_down = True
        for attr in ("_poll_id", "_motion_id", "_save_id"):
            sid = getattr(self, attr)
            if sid is not None:
                GLib.source_remove(sid)
                setattr(self, attr, None)
        # Stop voice capture on quit if Tern reports a live voice phase so the mic is never left open.
        if self.voice_phase is not None and self.voice_phase not in ("off", "idle", "stopped"):
            self.worker.submit_sync(lambda t: t.voice(False), timeout=2.5)

        if self.shortcut:
            self.shortcut.close()
        self.settings.save()
        self.pet_win.stop_animations()
        self.bubble.dismiss()
        instance = getattr(self, "single_instance", None)
        if instance is not None:
            instance.close()
        self.worker.stop()
        self.chat.destroy()
        self.pet_win.destroy()
        Gtk.main_quit()
        return False

    def show_dialog(self, title: str, message: str, parent: Gtk.Window) -> None:
        dlg = Gtk.MessageDialog(transient_for=parent, modal=True, message_type=Gtk.MessageType.WARNING,
                                buttons=Gtk.ButtonsType.CLOSE, text=title)
        dlg.format_secondary_text(message)
        dlg.get_style_context().add_class("cp-dialog")
        dlg.set_keep_above(True)
        dlg.run()
        dlg.destroy()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def _layer_shell_library_present() -> bool:
    return GtkLayerShell is not None


def configure_gdk_backend(backend_arg: str) -> str:
    """Choose X11 / XWayland / native Wayland before GDK opens a display."""
    wayland_session = bool(os.environ.get("WAYLAND_DISPLAY")) or os.environ.get("XDG_SESSION_TYPE") == "wayland"
    has_x11 = bool(os.environ.get("DISPLAY"))
    if backend_arg == "x11":
        if not has_x11:
            print("carly-pet: --backend x11 requested, but DISPLAY is not set.", file=sys.stderr)
            sys.exit(2)
        os.environ["GDK_BACKEND"] = "x11"
        return "x11"
    if backend_arg == "wayland":
        if not wayland_session and not os.environ.get("WAYLAND_DISPLAY"):
            print("carly-pet: --backend wayland requested, but no Wayland session is available.", file=sys.stderr)
            sys.exit(2)
        os.environ["GDK_BACKEND"] = "wayland"
        return "wayland"
    # auto: prefer XWayland when layer-shell is unavailable on Wayland so free placement works.
    if wayland_session and has_x11 and not _layer_shell_library_present():
        os.environ["GDK_BACKEND"] = "x11"
        return "x11"
    return "auto"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Carly Pet — a floating Tern companion for your Linux desktop.")
    parser.add_argument("--backend", choices=("auto", "x11", "wayland"), default="auto",
                        help="Display backend (default: auto; uses XWayland on Wayland when layer-shell is missing).")
    parser.add_argument("--x11", action="store_true", help="Shortcut for --backend x11 (X11 or XWayland).")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--show-chat", action="store_true", help="Open the chat panel when starting.")
    action.add_argument("--toggle", action="store_true", help="Show or hide the running pet, or start it if not running.")
    parser.add_argument("--allow-multiple", action="store_true", help="Do not enforce single-instance locking.")
    parser.add_argument("--config-dir", type=Path, default=None, help="Override the settings directory (default: XDG).")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    backend_choice = "x11" if args.x11 else args.backend
    configure_gdk_backend(backend_choice)

    GLib.set_prgname(APP_ID)
    Gdk.set_program_class("CarlyPet")

    ok, _argv = Gtk.init_check([])
    if not ok:
        print("carly-pet: could not open a display. Start inside a graphical X11 or Wayland session.", file=sys.stderr)
        return 1

    settings = Settings(args.config_dir)
    inst_tag = str(settings.dir.resolve())
    instance = SingleInstance(inst_tag, enabled=not args.allow_multiple)
    forward_cmd = "toggle" if args.toggle else "show_chat" if args.show_chat else "show"
    role = instance.acquire_or_forward(forward_cmd)
    if role != "primary":
        instance.close()
        return 0 if role == "forwarded" else 1

    app = CarlyPetApp(settings, start_with_chat=args.show_chat)
    app.single_instance = instance

    def _on_ctl(cmd: str) -> None:
        if cmd == "show_chat":
            app.open_chat()
        elif cmd == "show":
            app.show_pet_from_external()
        elif cmd == "toggle":
            app.toggle_visibility()
        elif cmd == "quit":
            app.quit()

    instance.on_message = _on_ctl

    app.pet_win.connect("destroy", lambda *_: Gtk.main_quit())
    Gtk.main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
