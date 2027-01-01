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
import re
import shutil
import signal
import socket
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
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
MAX_ATTACHMENTS = _bridge.MAX_IMAGES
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
.carly-pet-root {
  background: transparent;
  color: #ffffff;
  font-family: "Inter", "Helvetica Neue", "Noto Sans", Sans;
  font-size: 14.5px;
}
.carly-pet-root.cp-expanded, .carly-pet-root .cp-glass {
  background: linear-gradient(165deg, rgba(44,44,61,0.91), rgba(27,27,37,0.93));
  border: 1px solid rgba(255,255,255,0.18);
  border-radius: 34px;
  box-shadow: 0 3px 9px rgba(0,0,0,0.23), inset 0 1px rgba(255,255,255,0.035);
}
.carly-pet-root.cp-expanded { padding: 9px; }
.carly-pet-root label { color: inherit; background: transparent; text-shadow: none; }
.carly-pet-root label.cp-muted { color: #bbbbca; font-size: 11.5px; }
.carly-pet-root label.cp-warning { color: #ffc07c; font-size: 11.5px; }
.carly-pet-root button {
  padding: 0;
  min-width: 0;
  min-height: 0;
  color: white;
  text-shadow: none;
  background: transparent;
  box-shadow: none;
  border: 0;
  border-radius: 24px;
  outline-offset: -3px;
}
.carly-pet-root button:hover { background-color: rgba(255,255,255,0.11); }
.carly-pet-root button:disabled { color: rgba(255,255,255,0.38); }
.carly-pet-root button.cp-name-btn {
  background: rgba(255,255,255,0.13);
  border: 1px solid rgba(255,255,255,0.16);
  border-radius: 14px;
  font-weight: 600;
  font-size: 14px;
  padding: 0 12px;
}
.carly-pet-root button.cp-name-btn:hover { background: rgba(255,255,255,0.20); }
.carly-pet-root .cp-glass, .carly-pet-root button.cp-glass {
  background: linear-gradient(170deg, rgba(55,55,71,0.89), rgba(38,38,49,0.91));
  border: 1px solid rgba(255,255,255,0.22);
  border-radius: 24px;
  box-shadow: 0 2px 6px rgba(0,0,0,0.18), inset 0 1px rgba(255,255,255,0.05);
}
.carly-pet-root.cp-expanded .cp-glass {
  background: linear-gradient(175deg, rgba(255,255,255,0.105), rgba(255,255,255,0.055));
  box-shadow: inset 0 1px rgba(255,255,255,0.04);
}
.carly-pet-root button.cp-glass:hover { background: #48485b; }
.carly-pet-root button.cp-recent {
  border-radius: 28px;
  padding: 0 15px;
  color: #e8e8f0;
  font-size: 13.5px;
}
.carly-pet-root label.cp-summary { font-weight: 600; }
.carly-pet-root label.cp-detail { color: rgba(255,255,255,0.66); }
.carly-pet-root button.cp-voice-on { color: #ff779a; }
.carly-pet-root button.cp-chip-close {
  background: rgba(12,11,18,0.88);
  border: 1px solid rgba(255,255,255,0.30);
  border-radius: 10px;
  font-size: 12px;
  min-height: 18px;
  min-width: 18px;
}
.carly-pet-root entry.cp-entry {
  background: transparent;
  border: none;
  box-shadow: none;
  outline: none;
  color: white;
  caret-color: white;
  padding: 0 3px;
  min-height: 0;
  font-size: 14.5px;
}
.carly-pet-root entry.cp-entry:disabled { color: rgba(255,255,255,0.5); }
.carly-pet-root selection { background-color: rgba(130,176,248,0.44); color: white; }
.carly-pet-root button.cp-send { background: rgba(94,163,242,0.92); }
.carly-pet-root button.cp-send:hover { background: #78b6ff; }
.carly-pet-root button.cp-send:disabled { background: rgba(94,163,242,0.32); }
.carly-pet-root .cp-scroll, .carly-pet-root .cp-scroll viewport,
.carly-pet-root scrollbar, .carly-pet-root scrollbar trough {
  background: transparent;
  border: none;
  box-shadow: none;
}
.carly-pet-root scrollbar slider {
  background: rgba(255,255,255,0.18);
  border-radius: 4px;
  min-width: 4px;
}
.carly-pet-root label.cp-message {
  color: white;
  padding: 11px 15px;
  border-radius: 21px;
  background: rgba(255,255,255,0.12);
}
.carly-pet-root label.cp-user { background: rgba(69,122,201,0.58); }
.carly-pet-root label.cp-failed { background: rgba(255,159,67,0.22); }
.carly-pet-root label.cp-message link { color: #bad4ff; }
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
        if not isinstance(scale, (int, float)) or isinstance(scale, bool) or not (0.5 <= scale <= 4.0):
            self.values["scale"] = DEFAULT_SETTINGS["scale"]
        else:
            self.values["scale"] = float(scale)
        if self.values["movement"] not in (m[0] for m in MOVEMENT_MODES):
            self.values["movement"] = DEFAULT_SETTINGS["movement"]
        for key in ("chatter", "show_previews"):
            if not isinstance(self.values[key], bool):
                self.values[key] = DEFAULT_SETTINGS[key]
        if not isinstance(self.values.get("pet_name"), str):
            self.values["pet_name"] = ""
        if not isinstance(self.values.get("pet"), str):
            self.values["pet"] = "Pippin"
        for key in ("pet_x", "pet_y"):
            v = self.values.get(key)
            if type(v) not in (int, float) or not -(2**31) <= v < 2**31:
                self.values[key] = None

    def __getitem__(self, key: str) -> Any:
        return self.values[key]

    def __setitem__(self, key: str, value: Any) -> None:
        self.values[key] = value

    def save(self) -> None:
        try:
            self.dir.mkdir(parents=True, exist_ok=True, mode=0o700)
            tmp = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.dir, delete=False)
            try:
                with tmp:
                    json.dump(self.values, tmp, indent=2, sort_keys=True)
                    tmp.write("\n")
                os.replace(tmp.name, self.path)
            finally:
                Path(tmp.name).unlink(missing_ok=True)
        except OSError as exc:
            print(f"{APP_ID}: could not save settings: {exc}", file=sys.stderr)


def user_pets_dir() -> Path:
    return xdg_data_home() / APP_ID / "pets"


# ---------------------------------------------------------------------------
# Sprites and pixel art helpers
# ---------------------------------------------------------------------------

def pil_to_surface(img: Image.Image) -> cairo.ImageSurface:
    if img.mode != "RGBA":
        img = img.convert("RGBA")
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, img.width, img.height)
    surf.get_data()[:] = img.tobytes("raw", "BGRa")  # Premultiplied little-endian BGRA == CAIRO_FORMAT_ARGB32.
    surf.mark_dirty()
    return surf


def surface_to_pixbuf(surf: cairo.ImageSurface) -> GdkPixbuf.Pixbuf:
    return Gdk.pixbuf_get_from_surface(surf, 0, 0, surf.get_width(), surf.get_height())


def image_to_png_and_thumb(source: str | Path | Image.Image) -> tuple[bytes, GdkPixbuf.Pixbuf]:
    """Decode the first frame, apply orientation and send only its pixels."""
    if isinstance(source, (str, Path)):
        with Image.open(source) as raw:
            img = ImageOps.exif_transpose(raw)
    else:
        source.seek(0)
        img = ImageOps.exif_transpose(source)
    if img.mode != "RGBA":
        img = img.convert("RGBA")
    img.info.clear()
    img.thumbnail((MAX_IMAGE_EDGE, MAX_IMAGE_EDGE), Image.LANCZOS)
    out = io.BytesIO()
    img.save(out, format="PNG")
    # Shrink before allocating the Cairo surface and GDK pixbuf.
    img.thumbnail((66, 48), Image.BILINEAR)
    return out.getvalue(), surface_to_pixbuf(pil_to_surface(img))


@dataclass(frozen=True)
class PetSpec:
    id: str
    name: str
    path: Path
    package: Path | None = None

    @property
    def seat_path(self) -> Path:
        return self.path.parent / ".seated" / self.path.name

    def revision(self) -> tuple:
        paths = [self.path, self.seat_path]
        if self.package:
            paths.extend((self.package, self.package / "pet.json"))
        stamps = []
        for path in paths:
            try:
                st = path.stat()
                stamps.append((st.st_ino, st.st_mtime_ns, st.st_ctime_ns, st.st_size))
            except OSError:
                stamps.append(None)
        return tuple(stamps)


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
            result.append(PetSpec(id=str(path), name=label, path=path, package=entry if entry != path else None))
    return result


def pose_duration(pose: str, frame: int) -> float:
    if pose == "idle":
        return IDLE_DURATIONS[frame % len(IDLE_DURATIONS)]
    if pose == "working":
        return 0.16
    if pose == "error":
        return 0.15
    return 0.105


def _add_asymmetry(cell: Image.Image, profile: list[int]) -> None:
    # Premultiplied channels ignore any color hidden under transparent pixels.
    thumb = cell.resize((24, 26), Image.Resampling.BOX).convert("RGBa")
    left = thumb.crop((0, 0, 12, 26)).tobytes()
    right = ImageOps.mirror(thumb.crop((12, 0, 24, 26))).tobytes()
    for i, (a, b) in enumerate(zip(left, right)):
        profile[i] += a - b


def _faces_left(profiles: list[list[int]], rows: dict[str, list[cairo.ImageSurface]]) -> bool:
    # Compare the average idle pose to the difference between the two travel
    # directions. Only reverse the right-facing default for a clear match.
    ni, nr, nl = len(rows["idle"]), len(rows["right"]), len(rows["left"])
    normal = flipped = 0.0
    for idle, right, left in zip(*profiles):
        direction = (right / nr - left / nl) / 2
        normal += (idle / ni - direction) ** 2
        flipped += (idle / ni + direction) ** 2
    return flipped < normal * 0.8


class SpriteSheet:
    """Decodes an 8-column atlas with 96×104 (or 192×208) cells into Cairo surfaces."""

    def __init__(self, pet: PetSpec) -> None:
        self.pet = pet
        try:
            with Image.open(pet.path) as raw:
                # Bound the decode even for rotated sheets and Linux's larger custom cells.
                if max(raw.size) > 17 * (256 * 13 // 12) or min(raw.size) > 8 * 256:
                    raise ValueError("Pet sheet is too large.")
                image = ImageOps.exif_transpose(raw)
                if image.mode != "RGBA":
                    image = image.convert("RGBA")
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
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
        profiles = [[0] * (12 * 26 * 4) for _ in range(3)]

        def cells(row: int, count: int = 8, strip: Image.Image | None = None) -> list[cairo.ImageSurface]:
            source = strip if strip is not None else image
            frames: list[cairo.ImageSurface] = []
            for col in range(count):
                cell = source.crop((col * cw, row * ch, (col + 1) * cw, (row + 1) * ch))
                # Transparent padding in a short animation is skipped, never compacted over time.
                if cell.getchannel("A").getextrema()[1] == 0:
                    continue
                if strip is None and row < 3:
                    _add_asymmetry(cell, profiles[row])
                cell_surf = pil_to_surface(cell)
                if (cw, ch) == (96, 104):
                    frames.append(cell_surf)
                    continue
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

        self.faces_left = _faces_left(profiles, self.rows)
        directions = cells(9) + cells(10) if directional else []
        self.looks: list[cairo.ImageSurface] = directions if len(directions) == 16 else []

        seat_path = pet.seat_path
        self.seated: list[cairo.ImageSurface] = []
        if seat_path.is_file():
            try:
                with Image.open(seat_path) as strip:
                    if strip.size == (w, ch):
                        frames = cells(0, strip=strip.convert("RGBA"))
                        self.seated = frames if len(frames) == 8 else []
            except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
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

    MARGIN = 112
    LINE_MARGIN = 64

    def should_yield(self, frame: Rect, pointer: tuple[float, float], home: tuple[float, float],
                     screen: Rect) -> bool:
        return (self.state == "rise" and not frame.contains(*pointer)
                and frame.inset(-self.MARGIN, -self.LINE_MARGIN).contains(*pointer)
                and self._walk_bounds(frame, home, screen, pointer) is not None)

    def _walk_bounds(self, frame: Rect, home: tuple[float, float], screen: Rect,
                     pointer: tuple[float, float]) -> tuple[float, float] | None:
        # Leave the middle third for work, but honor a manually placed home.
        radius = min(320.0, screen.w * 0.24)
        left = max(screen.x, home[0] - radius)
        right = min(screen.right - frame.w, home[0] + radius)
        if home[0] + frame.w / 2 < screen.mid_x:
            right = min(right, max(home[0], screen.x + screen.w / 3 - frame.w))
        else:
            left = max(left, min(home[0], screen.right - screen.w / 3))
        px, py = pointer
        if abs(py - frame.mid_y) < frame.h / 2 + self.LINE_MARGIN:
            if px < frame.mid_x:
                left = max(left, px + self.MARGIN)
            else:
                right = min(right, px - frame.w - self.MARGIN)
        if left > right or max(frame.x - left, right - frame.x) < 48:
            return None
        return left, right

    def __init__(self) -> None:
        self.state = "stopped"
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
        gap = w / 2 + self.MARGIN
        center = (pos[0] + w / 2, pos[1] + h / 2)
        if (screen.contains(*center) and abs(center[0] - pointer[0]) >= gap
                and math.hypot(center[0] - pointer[0], center[1] - pointer[1]) <= gap + 10):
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
            bounds = self._walk_bounds(Rect(*pos, *size), home, screen, cursor_fn()[0])
            if bounds is None:
                return self._finish("stroll", pos)
            left, right = bounds
            go_left = pos[0] - left >= 48 and (right - pos[0] < 48 or random.random() < 0.5)
            stride = random.uniform(100, 240)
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
            trip["last_tick"] = now
            t = min(1.0, elapsed / trip["duration"])
            progress = t * t * (3 - 2 * t)
            fx, fy = trip["from"]
            tx, ty = trip["to"]
            point = (fx + (tx - fx) * progress, fy + (ty - fy) * progress)
            if trip["purpose"] != "reply":
                (px, py), _ = cursor_fn()
                dx, dy = px - pos[0] - size[0] / 2, py - pos[1] - size[1] / 2
                sx, sy = point[0] - pos[0], point[1] - pos[1]
                if (abs(dx - sx) < size[0] / 2 + self.MARGIN
                        and abs(dy - sy) < size[1] / 2 + self.LINE_MARGIN and dx * sx + dy * sy > 0):
                    # Freeze a blocked return at the same step until it clears.
                    if trip["purpose"] == "stroll":
                        self.state = "walk"
                        self.trip = None
                    return MotionStep(delay=1.5)
            if t == 1:
                return self._finish(trip["purpose"], trip["to"])
            trip["elapsed"] = elapsed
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
    cr.set_source_rgb(0.09, 0.08, 0.13)
    cr.move_to(cx - (ink.x + ink.width / 2) / Pango.SCALE, cy - (ink.y + ink.height / 2) / Pango.SCALE)
    PangoCairo.show_layout(cr, layout)


# ---------------------------------------------------------------------------
# Speech / result bubble
# ---------------------------------------------------------------------------

class BubbleWindow(Gtk.Window):
    MAX_TEXT_W = 312
    MAX_TEXT_H = 110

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
        self._natural_h = self._card_h = 90
        self._tip_x = 80.0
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
                gdk_win.input_shape_combine_region(cairo.Region(), 0, 0)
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
        s_fd = Pango.FontDescription.from_string("Sans Semi-Bold")
        s_fd.set_absolute_size(12 * Pango.SCALE)
        s_layout.set_font_description(s_fd)
        s_layout.set_ellipsize(Pango.EllipsizeMode.END)
        s_layout.set_width((self.MAX_TEXT_W - 26) * Pango.SCALE)
        s_layout.set_text(self._speaker, -1)

        b_layout = PangoCairo.create_layout(cr)
        b_fd = Pango.FontDescription.from_string("Sans")
        b_fd.set_absolute_size(13 * Pango.SCALE)
        b_layout.set_font_description(b_fd)
        b_layout.set_width(self.MAX_TEXT_W * Pango.SCALE)
        b_layout.set_wrap(Pango.WrapMode.WORD_CHAR)
        b_layout.set_ellipsize(Pango.EllipsizeMode.END)
        b_layout.set_spacing(int(2 * Pango.SCALE))
        b_layout.set_height(self.MAX_TEXT_H * Pango.SCALE)
        b_layout.set_text(self._text, -1)
        return s_layout, b_layout

    def show_text(self, text: str, speaker: str, pet_rect: Rect, workarea: Rect, failed: bool, seconds: float | None,
                  on_dismiss: Callable[[], None] | None = None) -> None:
        self._cancel_timer()
        self._text = text
        self._speaker = speaker
        self._failed = failed
        self.on_dismiss = on_dismiss
        self.current_text = text
        cr = cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1))
        s_layout, b_layout = self._build_layouts(cr)
        speaker_w, _ = s_layout.get_pixel_size()
        text_w, text_h = b_layout.get_pixel_size()
        self._card_w = min(self.MAX_TEXT_W, max(94, speaker_w + 26, text_w + 2)) + 28
        self._natural_h = min(self.MAX_TEXT_H, text_h + 2) + 47
        # Choose the Wayland monitor before mapping the bubble.
        self.reposition(pet_rect, workarea)
        self.show_all()
        self._clear_input_shape()
        if seconds is not None:
            self._timer_id = GLib.timeout_add(round(max(0.5, seconds) * 1000), self._on_expire)

    def _on_expire(self) -> bool:
        self._timer_id = None
        self.dismiss(notify=True)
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

    def reposition(self, pet_rect: Rect, workarea: Rect, *, above_chat: bool = False) -> None:
        self._pet_pos = (pet_rect.mid_x, pet_rect.mid_y)
        available = int(pet_rect.y - workarea.y) - 34
        self._card_h = min(self._natural_h, max(68, available)) if above_chat else self._natural_h
        win_w = self._card_w + 2 * SHADOW_PAD
        win_h = self._card_h + 2 * SHADOW_PAD + 10
        if self.get_size_request() != (win_w, win_h):
            self.set_size_request(win_w, win_h)
            self.resize(win_w, win_h)
        above = above_chat or available >= self._card_h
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
        b_layout.set_height((ch - 47) * Pango.SCALE)
        cr.set_source_rgb(*((0.91, 0.91, 0.94) if not self._failed else (1.0, 0.62, 0.26)))
        cr.move_to(x + 38, y + 12)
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
# Wayland layer positioning
# ---------------------------------------------------------------------------

def _move_layer(win: Gtk.Window, x: int, y: int) -> None:
    display = win.get_display()
    monitor = display.get_monitor_at_point(x + win.get_allocated_width() // 2,
                                           y + win.get_allocated_height() // 2)
    if monitor is None:
        return
    if GtkLayerShell.get_monitor(win) != monitor:
        GtkLayerShell.set_monitor(win, monitor)
    area = monitor.get_workarea()
    GtkLayerShell.set_margin(win, GtkLayerShell.Edge.LEFT, x - area.x)
    GtkLayerShell.set_margin(win, GtkLayerShell.Edge.TOP, y - area.y)


def _track_drag(source: Gtk.Window, move_to: Callable[[float, float], None]) -> int:
    # GTK may drop the motion that crosses a surface edge. Sample Wayland's
    # cached position once per frame, from press until release, even outside.
    pointer = source.get_display().get_default_seat().get_pointer()

    def track(_win: Gtk.Widget, _clock: Gdk.FrameClock) -> bool:
        _, px, py, mask = source.get_window().get_device_position_double(pointer)
        if mask & Gdk.ModifierType.BUTTON1_MASK:
            move_to(px, py)
        return True

    return source.add_tick_callback(track)


class _DragLayer(Gtk.Window):
    """Move only the artwork. Wayland reports motion relative to the grabbed surface."""

    def __init__(self, source: Gtk.Window, x: int, y: int, draw: Callable | None = None) -> None:
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.set_decorated(False)
        self.set_app_paintable(True)
        self.set_accept_focus(False)
        self.set_visual(source.get_visual())
        self.set_size_request(*source.get_size())
        setup_layer_shell_for_window(self, keyboard=False, top_layer=False)
        GtkLayerShell.set_namespace(self, GtkLayerShell.get_namespace(source))
        if draw is None:
            # The conversation is static during a header drag. Paint it just
            # once, at the display scale, without taking a desktop screenshot.
            surface = source.get_window().create_similar_surface(cairo.CONTENT_COLOR_ALPHA, *source.get_size())
            source.draw(cairo.Context(surface))

            def draw(_widget: Gtk.Widget, cr: cairo.Context) -> bool:
                cr.set_operator(cairo.OPERATOR_SOURCE)
                cr.set_source_surface(surface, 0, 0)
                cr.paint()
                return True

        self.connect("draw", draw)
        self.connect("map", lambda win: win.get_window().input_shape_combine_region(cairo.Region(), 0, 0))
        _move_layer(self, x, y)
        self.show()
        Gtk.Widget.set_opacity(source, 0)

    def finish(self, source: Gtk.Window, x: int, y: int) -> None:
        _move_layer(source, x, y)
        Gtk.Widget.set_opacity(source, 1)
        self.destroy()


# ---------------------------------------------------------------------------
# Quick chat and expanded conversation
# ---------------------------------------------------------------------------

def _chat_icon(symbol: str) -> Gtk.DrawingArea:
    """Line icons in logical pixels, independent of the desktop's icon theme."""
    def draw(widget: Gtk.Widget, cr: cairo.Context) -> bool:
        cr.translate(widget.get_allocated_width() / 2, widget.get_allocated_height() / 2)
        Gdk.cairo_set_source_rgba(cr, widget.get_style_context().get_color(widget.get_state_flags()))
        cr.set_line_width(1.7)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)

        def line(x: float, y: float, *points: float) -> None:
            cr.move_to(x, y)
            for i in range(0, len(points), 2):
                cr.line_to(points[i], points[i + 1])

        if symbol == "plus":
            line(-7, 0, 7, 0)
            line(0, -7, 0, 7)
        elif symbol == "send":
            line(-5, -1, 0, -6, 5, -1)
            line(0, -6, 0, 6)
        elif symbol == "down":
            line(-5, -2, 0, 3, 5, -2)
        elif symbol == "wave":
            cr.set_line_width(2.2)
            for x, h in ((-7, 2), (-3.5, 6), (0, 4), (3.5, 7.5), (7, 2)):
                line(x, -h, x, h)
        elif symbol == "phone":
            line(-6, -7, -3, -7, -1, -2.5, -3, -1)
            cr.curve_to(-2, 1, -1, 2, 1, 3)
            cr.line_to(2.5, 1)
            cr.line_to(7, 3)
            cr.line_to(7, 6)
            cr.curve_to(7, 10, -10, -1, -6, -7)
        elif symbol == "mic":
            rounded_rect_path(cr, -2.8, -7, 5.6, 9.5, 2.8)
            cr.new_sub_path()
            cr.arc(0, -1, 6, 0, math.pi)
            line(0, 5, 0, 7)
        elif symbol == "clock":
            cr.set_line_width(1.25)
            cr.arc(0, 0, 6, 0, 2 * math.pi)
            line(0, -3.5, 0, 0, -2, 1.5)
        elif symbol == "stop":
            rounded_rect_path(cr, -5, -5, 10, 10, 2)
            cr.fill()
        cr.stroke()
        return True

    icon = Gtk.DrawingArea()
    icon.set_size_request(16, 16)
    icon.connect("draw", draw)
    return icon


def _chat_button(symbol: str, title: str, action: Callable, size: int, glass: bool = False) -> Gtk.Button:
    button = Gtk.Button()
    button.set_size_request(size, size)
    button.set_valign(Gtk.Align.CENTER)
    button.set_tooltip_text(title)
    button.get_accessible().set_name(title)
    if glass:
        button.get_style_context().add_class("cp-glass")
    button.add(_chat_icon(symbol))
    button.connect("clicked", action)
    return button


class ChatWindow(Gtk.Window):
    QUICK_W = 340
    EXPANDED_W = 600
    EXPANDED_H = 820

    def __init__(self, app: "CarlyPetApp") -> None:
        super().__init__(type=Gtk.WindowType.TOPLEVEL)
        self.app = app
        self.set_title(APP_TITLE)
        self.set_decorated(False)
        self.set_app_paintable(True)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_keep_above(True)
        self.set_resizable(False)
        self.expanded = False
        self._anchor: tuple[int, int] | None = None
        self.presentation_id = 0
        self._panel_pos = (0, 0)
        self._voice_active = False
        self.stick()
        self.get_style_context().add_class("carly-pet-window")
        screen = self.get_screen() or Gdk.Screen.get_default()
        if screen is not None:
            visual = screen.get_rgba_visual()
            if visual is not None:
                self.set_visual(visual)

        self.attachments: list[dict[str, Any]] = []  # [{"png": bytes, "thumb": Pixbuf, "label": str}]
        self.send_pending = False
        self._unconfirmed = False
        self.voice_pending = False
        self._selector: Gio.Subprocess | None = None
        self._feedback: tuple[str, str] | None = None  # (kind, text) kind in info|warn
        self._feedback_timer: int | None = None
        self._history_sig: tuple | None = None
        self._user_dragging = False
        self._drag_layer: _DragLayer | None = None
        self._drag_tick: int | None = None
        self._drag_start_root = (0.0, 0.0)
        self._drag_start_win = (0, 0)
        self.offset_from_pet: tuple[int, int] | None = None

        self._last_carly: dict | None = None
        self._last_token: str = "offline"
        self._focus_when_ready = False
        self._idle_source: GLib.Source | None = None
        self._choosing_files = False

        self.layer_active = setup_layer_shell_for_window(self, keyboard=True, top_layer=False)

        if self.layer_active:
            GtkLayerShell.set_namespace(self, "carly-pet-chat")

        self.outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.outer.get_style_context().add_class("carly-pet-root")
        for edge in ("start", "end", "top", "bottom"):
            getattr(self.outer, "set_margin_" + edge)(SHADOW_PAD)
        self.add(self.outer)

        self.header = Gtk.EventBox()
        self.header.set_visible_window(False)
        self.header.connect("button-press-event", self._on_header_press)
        self.header.connect("motion-notify-event", self._on_header_motion)
        self.header.connect("button-release-event", self._on_header_release)
        self.outer.pack_start(self.header, False, False, 0)
        header = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.header.add(header)
        top = Gtk.Box()
        header.pack_start(top, False, False, 0)
        self.back_btn = _chat_button("down", "Back to quick chat", self._toggle_expanded, 36, True)
        self.call_btn = _chat_button("phone", "Start voice chat", self._on_voice_clicked, 36, True)
        top.pack_start(self.back_btn, False, False, 0)
        self.open_btn = Gtk.Button(label="Open in Tern")
        self.open_btn.get_style_context().add_class("cp-name-btn")
        self.open_btn.set_tooltip_text("Open this conversation in a Carly block in Tern")
        self.open_btn.connect("clicked", lambda *_: self.app.open_tern())
        top.pack_start(self.open_btn, False, False, 8)
        top.pack_end(self.call_btn, False, False, 0)
        self.avatar = Gtk.Image()
        top.set_center_widget(self.avatar)
        self.name_btn = Gtk.Button(label="Pet")
        self.name_btn.get_style_context().add_class("cp-name-btn")
        self.name_btn.set_halign(Gtk.Align.CENTER)
        self.name_btn.set_size_request(-1, 28)
        self.name_btn.get_child().set_ellipsize(Pango.EllipsizeMode.END)
        self.name_btn.get_child().set_max_width_chars(20)
        self.name_btn.set_tooltip_text("Rename pet…")
        self.name_btn.connect("clicked", lambda *_: self.app.prompt_rename())
        header.pack_start(self.name_btn, False, False, 0)
        self.status_label = Gtk.Label()
        self.status_label.set_size_request(-1, 17)
        self.status_label.set_ellipsize(Pango.EllipsizeMode.END)
        self.status_label.set_max_width_chars(1)
        header.pack_start(self.status_label, False, False, 0)

        self.scroller = Gtk.ScrolledWindow()
        self.scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.scroller.set_shadow_type(Gtk.ShadowType.NONE)
        self.scroller.get_style_context().add_class("cp-scroll")
        self.scroller.set_margin_bottom(9)
        self.outer.pack_start(self.scroller, True, True, 0)
        self.messages_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.messages_box.set_margin_start(2)
        self.messages_box.set_margin_end(2)
        self.messages_box.set_margin_top(3)
        self.messages_box.set_margin_bottom(6)
        self.scroller.add(self.messages_box)
        self._follow_reply = False
        self.scroller.get_vadjustment().connect("changed", self._on_scroll_range_changed)
        self.strip_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.strip_box.set_halign(Gtk.Align.CENTER)
        self.strip_box.set_size_request(-1, 52)
        self.strip_box.set_margin_bottom(10)
        self.outer.pack_start(self.strip_box, False, False, 0)

        # Both sizes share the actual entry, pending attachments and bridge state.
        self.controls = Gtk.Box(spacing=8)
        self.outer.pack_start(self.controls, False, False, 0)
        self.composer = Gtk.Box()
        self.composer.get_style_context().add_class("cp-glass")
        self.controls.pack_start(self.composer, True, True, 0)
        self.attach_btn = _chat_button("plus", "Attach images (or paste with Ctrl+V)", self._on_attach_clicked, 32)
        self.attach_btn.set_margin_start(2)
        self.composer.pack_start(self.attach_btn, False, False, 0)
        self.entry = Gtk.Entry()
        self.entry.get_style_context().add_class("cp-entry")
        self.entry.set_width_chars(1)
        self.entry.set_valign(Gtk.Align.CENTER)
        self.entry.connect("activate", lambda *_: self._on_send_clicked())
        self.entry.connect("changed", self._entry_changed)
        self.entry.connect("button-press-event", lambda *_: self._sync_idle(activity=True))
        self.entry.connect("key-press-event", self._on_entry_key_press)
        self.composer.pack_start(self.entry, True, True, 0)
        self.mic_btn = _chat_button("mic", "Start voice chat", self._on_voice_clicked, 30)
        self.composer.pack_start(self.mic_btn, False, False, 0)
        self.send_btn = _chat_button("send", "Send (Enter)", self._on_send_clicked, 26)
        self.send_btn.get_style_context().add_class("cp-send")
        self.send_btn.set_margin_end(5)
        self.composer.pack_start(self.send_btn, False, False, 0)

        self.voice_btn = _chat_button("wave", "Start voice chat", self._on_voice_clicked, 42, True)
        self.expand_btn = _chat_button("down", "Expand conversation", self._toggle_expanded, 42, True)
        self.controls.pack_start(self.voice_btn, False, False, 0)
        self.controls.pack_start(self.expand_btn, False, False, 0)
        self.recent = Gtk.Button()
        self.recent.get_style_context().add_class("cp-glass")
        self.recent.get_style_context().add_class("cp-recent")
        self.recent.set_size_request(-1, 56)
        self.recent.set_tooltip_text("Open conversation")
        self.recent.connect("clicked", self._toggle_expanded)
        self.outer.pack_start(self.recent, False, False, 0)
        summary = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        summary.set_valign(Gtk.Align.CENTER)
        self.recent.add(summary)
        title = Gtk.Box(spacing=5)
        title.pack_start(_chat_icon("clock"), False, False, 0)
        summary.pack_start(title, False, False, 0)
        self.recent_title = Gtk.Label()
        self.recent_detail = Gtk.Label()
        for label, style, parent in ((self.recent_title, "cp-summary", title),
                                     (self.recent_detail, "cp-detail", summary)):
            label.set_ellipsize(Pango.EllipsizeMode.END)
            label.set_max_width_chars(1)
            label.set_xalign(0)
            label.set_single_line_mode(True)
            label.get_style_context().add_class(style)
            parent.pack_start(label, True, True, 0)

        self.outer.show_all()
        self._update_controls()
        self.connect("key-press-event", self._on_window_key_press)
        self.connect("delete-event", self._on_delete_event)

    def _on_delete_event(self, *_args: Any) -> bool:
        self.hide_panel()
        return True

    def set_portrait(self, pixbuf: GdkPixbuf.Pixbuf) -> None:
        self.avatar.set_from_pixbuf(pixbuf.scale_simple(35, 38, GdkPixbuf.InterpType.BILINEAR))

    def set_identity(self, name: str) -> None:
        self.set_title(f"{name} · Carly Pet")
        self.name_btn.set_label(name)
        self.entry.get_accessible().set_name(f"Message {name}")
        self._refresh_summary()
        if self.expanded:
            self._rebuild_history_if_needed(self._last_carly)

    def _on_header_press(self, _widget: Gtk.Widget, event: Gdk.EventButton) -> bool:
        if event.button != 1 or event.type != Gdk.EventType.BUTTON_PRESS:
            return False
        # Buttons handle their own clicks.
        target = Gtk.get_event_widget(event)
        while target is not None and target is not self:
            if isinstance(target, Gtk.Button):
                return False
            target = target.get_parent()
        self._user_dragging = True
        self._drag_start_root = event.get_root_coords()
        self._drag_start_win = self._panel_pos
        if self.layer_active:
            self._drag_tick = _track_drag(self, self._drag_header_to)
        return True

    def _on_header_motion(self, _widget: Gtk.Widget, event: Gdk.EventMotion) -> bool:
        if not self._user_dragging or not (event.state & Gdk.ModifierType.BUTTON1_MASK):
            return False
        if not self.layer_active:
            self._drag_header_to(*event.get_root_coords())
        return True

    def _drag_header_to(self, rx: float, ry: float) -> None:
        nx = round(self._drag_start_win[0] + (rx - self._drag_start_root[0]))
        ny = round(self._drag_start_win[1] + (ry - self._drag_start_root[1]))
        if (nx, ny) == self._panel_pos:
            return
        if self.layer_active and self._drag_layer is None:
            self._drag_layer = _DragLayer(self, *self._panel_pos)
        self.offset_from_pet = (nx - self.app.pet_win.pos_x, ny - self.app.pet_win.pos_y)
        self.reposition_near_pet()

    def _on_header_release(self, _widget: Gtk.Widget, event: Gdk.EventButton) -> bool:
        if event.button == 1 and self._user_dragging:
            self._drag_header_to(*event.get_root_coords())
            self._finish_header_drag()
        return False

    def _finish_header_drag(self) -> None:
        self._user_dragging = False
        if self._drag_tick is not None:
            self.remove_tick_callback(self._drag_tick)
            self._drag_tick = None
        if self._drag_layer is not None:
            self._drag_layer.finish(self, *self._panel_pos)
            self._drag_layer = None

    def _on_window_key_press(self, _widget: Gtk.Widget, event: Gdk.EventKey) -> bool:
        if self.capturing:
            return True
        self._sync_idle(activity=True)
        key = Gdk.keyval_name(event.keyval) or ""
        state = event.state & Gdk.ModifierType.CONTROL_MASK
        if key in ("Escape",):
            self.hide_panel()
            return True
        if key.lower() == "o" and state:
            self.app.open_tern()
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

    def _entry_changed(self, _entry: Gtk.Entry) -> None:
        self._draft_edited()
        self._sync_idle(activity=True)
        self._update_controls()

    def _sync_idle(self, activity: bool = False) -> None:
        # Only actual interaction extends the deadline, never a Tern poll.
        if (not self.get_visible() or self.expanded or self._choosing_files or self.send_pending or self.capturing
                or self.voice_pending or self._last_token == "voice"):
            if self._idle_source is not None:
                self._idle_source.destroy()
                self._idle_source = None
        elif self._idle_source is None:
            self._idle_source = GLib.timeout_source_new(60_000)
            self._idle_source.set_callback(self._idle_expired)
            self._idle_source.attach(None)
        elif activity:
            self._idle_source.set_ready_time(GLib.get_monotonic_time() + 60_000_000)

    def _idle_expired(self, *_args: Any) -> bool:
        self._idle_source = None
        self.hide_panel(timed_out=True)
        return False

    def show_panel(self) -> None:
        self.presentation_id += 1
        if not self.get_visible():
            pet = self.app.pet_win
            self._anchor = (pet.pos_x, pet.pos_y)
            self._arrange(False)
        self.present()
        self._sync_idle(activity=True)
        self._focus_entry()

    def _focus_entry(self) -> None:
        self._focus_when_ready = not self.entry.get_sensitive()
        if self.get_visible() and not self._focus_when_ready:
            self.entry.grab_focus_without_selecting()

    def hide_panel(self, *, timed_out: bool = False) -> None:
        if self.get_visible():
            self._finish_header_drag()
            self.hide()
            self._show_pet(True)
            if self._anchor is not None:
                self.app.pet_win.set_position_xy(*self._anchor)
                self._anchor = None
            self.expanded = False
            self._history_sig = None
            for child in self.messages_box.get_children():
                self.messages_box.remove(child)
            self.update_state(None, "offline")
            self.app.on_chat_hidden(timed_out)

    def _show_pet(self, visible: bool) -> None:
        # Keep the pet mapped: polling and the visibility shortcut depend on it.
        pet = self.app.pet_win
        pet.set_opacity(1.0 if visible else 0.0)
        if pet.get_window() is not None:
            pet.get_window().set_pass_through(not visible)

    def _toggle_expanded(self, *_args: Any) -> None:
        self._arrange(not self.expanded)
        self._sync_idle(activity=True)
        self._focus_entry()

    def _arrange(self, expanded: bool) -> None:
        self.expanded = expanded
        self.offset_from_pet = None
        ctx = self.outer.get_style_context()
        if expanded:
            ctx.add_class("cp-expanded")
        else:
            ctx.remove_class("cp-expanded")
        for widget in (self.header, self.scroller, self.mic_btn):
            widget.set_visible(expanded)
        for widget in (self.voice_btn, self.expand_btn):
            widget.set_visible(not expanded)
        self.recent.set_visible(not expanded and (self._unconfirmed or not self.app.current_working))
        self.strip_box.set_visible(bool(self.attachments))
        self.outer.reorder_child(self.strip_box, 2 if expanded else 3)
        self.controls.set_margin_bottom(0 if expanded else 12)
        self.composer.set_size_request(-1, 38 if expanded else 42)
        if expanded:
            self.app.bubble.dismiss()
        self._show_pet(not expanded)
        self._refresh_summary()
        self.reposition_near_pet()
        if not expanded:
            self.app.show_progress()
        if expanded:
            self._rebuild_history_if_needed(self._last_carly)
            self._follow_reply = True
            self._scroll_to_bottom()

    def reposition_near_pet(self, moved: bool = False) -> None:
        pet = self.app.pet_win
        if moved or self._anchor is None:
            self._anchor = (pet.pos_x, pet.pos_y)
        x, y = self._anchor
        cx, cy = x + pet.width / 2, y + pet.height / 2
        wa = self.app.workarea_for_point(cx, cy)
        width = min(self.EXPANDED_W + 2 * SHADOW_PAD, int(wa.w)) if self.expanded else self.QUICK_W + 2 * SHADOW_PAD
        height = (min(self.EXPANDED_H, int(wa.h) - 2 * SHADOW_PAD) if self.expanded
                  else (110 if self.recent.get_visible() else 54) + (62 if self.attachments else 0)) + 2 * SHADOW_PAD
        if self.get_size_request() != (width, height):
            self.set_size_request(width, height)
            self.resize(width, height)
        nx = min(max(cx - width / 2, wa.x), wa.right - width)
        if self.expanded:
            ny = cy - height / 2
            if self.offset_from_pet is not None:
                nx = pet.pos_x + self.offset_from_pet[0]
                ny = pet.pos_y + self.offset_from_pet[1]
        else:
            # Leave the same headroom as AppKit for the progress bubble.
            if (self.app.current_working or self.app.notice_active) and not pet._dragging:
                y = max(y, wa.y + 196)
            ny = min(y + pet.height + 4 - SHADOW_PAD, wa.bottom - height)
            if not pet._dragging:
                pet.set_position_xy(nx + width / 2 - pet.width / 2, max(wa.y, ny + SHADOW_PAD - 4 - pet.height))
        nx = round(max(wa.x, min(nx, wa.right - width)))
        ny = round(max(wa.y, min(ny, wa.bottom - height)))
        self._panel_pos = (nx, ny)
        if self.layer_active:
            _move_layer(self._drag_layer or self, nx, ny)
        else:
            self.move(nx, ny)
        if not self.expanded and self.app.bubble.get_visible():
            self.app.bubble.reposition(pet.rect(), wa, above_chat=True)

    def open_rename_dialog(self) -> None:
        self.app.prompt_rename()

    # -- attachments --------------------------------------------------------

    @property
    def capturing(self) -> bool:
        return self._selector is not None

    def snapshot(self) -> None:
        if self.capturing or self.send_pending or self.voice_pending or self._choosing_files:
            return
        if len(self.attachments) >= MAX_ATTACHMENTS:
            self.app.open_chat()
            self.set_feedback("warn", f"Up to {MAX_ATTACHMENTS} images per message.")
            return
        wayland = bool(os.environ.get("WAYLAND_DISPLAY")) or not self.app.is_x11
        tools = ("slurp", "grim") if wayland else ("maim",)
        if not all(shutil.which(tool) for tool in tools):
            self.app.open_chat()
            self.set_feedback("warn", f"Install {' and '.join(tools)} for region capture.")
            return
        for win in (self, self.app.pet_win, self.app.bubble):
            win.set_opacity(0)
        self.get_display().flush()
        self._capture_step(["slurp"] if wayland else ["maim", "--select", "--hidecursor", "--format=png"])
        self._update_controls()

    def _capture_step(self, command: list[str]) -> None:
        flags = Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_PIPE
        try:
            self._selector = Gio.Subprocess.new(command, flags)
            self._selector.communicate_async(None, None, self._capture_done, command[0])
        except GLib.Error:
            self._finish_snapshot(None, failed=True)

    def _capture_done(self, process: Gio.Subprocess, result: Gio.AsyncResult, tool: str) -> None:
        if self.app.shutting_down:
            return
        try:
            _, out, err = process.communicate_finish(result)
        except GLib.Error:
            self._finish_snapshot(None, failed=True)
            return
        if not process.get_successful():
            cancelled = tool != "grim" and b"cancel" in err.get_data().lower()
            self._finish_snapshot(None, failed=not cancelled)
            return
        data = out.get_data()
        if tool == "slurp" and data.strip():
            self._capture_step(["grim", "-g", data.decode().strip(), "-"])
        else:
            self._finish_snapshot(data or None, failed=not data)

    def stop_capture(self) -> None:
        if self._selector is not None:
            self._selector.force_exit()
            self._selector = None

    def _finish_snapshot(self, data: bytes | None, *, failed: bool) -> None:
        self._selector = None
        self.set_opacity(1)
        self.app.bubble.set_opacity(1)
        self._show_pet(not self.expanded)
        self._update_controls()
        if data is None and not failed:
            if self.get_visible():
                self._focus_entry()
            return
        self.app.open_chat()
        if data is not None:
            try:
                with Image.open(io.BytesIO(data)) as image:
                    self.add_image_attachment(image, label="Screenshot")
                    return
            except OSError:
                pass
        self.set_feedback("warn", "Could not capture the selected region.")

    def add_pixbuf_attachment(self, pixbuf: GdkPixbuf.Pixbuf) -> bool:
        if pixbuf.get_width() < 1 or pixbuf.get_height() < 1:
            return False
        mode = "RGBA" if pixbuf.get_n_channels() == 4 else "RGB"
        img = Image.frombytes(mode, (pixbuf.get_width(), pixbuf.get_height()), pixbuf.get_pixels(),
                              "raw", mode, pixbuf.get_rowstride(), 1)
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

    def _draft_edited(self) -> None:
        if self._unconfirmed:
            self._unconfirmed = False
            self.update_state(self._last_carly, self._last_token)

    def _rebuild_strip(self) -> None:
        self._draft_edited()
        self._sync_idle(activity=True)
        self._refresh_summary()
        for child in self.strip_box.get_children():
            self.strip_box.remove(child)
        for idx, item in enumerate(self.attachments):
            card = Gtk.Overlay()
            img = Gtk.Image.new_from_pixbuf(item["thumb"])
            img.set_size_request(70, 52)
            img.set_tooltip_text(item["label"])
            card.add(img)
            rm = Gtk.Button(label="×")
            rm.get_style_context().add_class("cp-chip-close")
            rm.set_valign(Gtk.Align.START)
            rm.set_halign(Gtk.Align.END)
            rm.set_tooltip_text("Remove attachment")
            rm.connect("clicked", self._remove_attachment_cb, idx)
            card.add_overlay(rm)
            self.strip_box.pack_start(card, False, False, 0)
        if self.attachments:
            for child in self.strip_box.get_children():
                child.show_all()
            self.strip_box.show()
        else:
            self.strip_box.hide()
        if self.get_visible() and not self.expanded:
            self.reposition_near_pet()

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
        self._choosing_files = True
        self._sync_idle()
        response = chooser.run()
        files = chooser.get_files() if response == Gtk.ResponseType.ACCEPT else []
        chooser.destroy()
        self._choosing_files = False
        self._sync_idle(activity=True)
        added = 0
        for gfile in files:
            if len(self.attachments) >= MAX_ATTACHMENTS:
                self.set_feedback("warn", f"Up to {MAX_ATTACHMENTS} images per message.")
                return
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
        self._refresh_summary()
        if kind == "warn" and not timeout_ms:
            timeout_ms = 6000
        if text and timeout_ms > 0:
            self._feedback_timer = GLib.timeout_add(timeout_ms, self._clear_timed_feedback)

    def _clear_timed_feedback(self) -> bool:
        self._feedback_timer = None
        self._feedback = None
        self._refresh_summary()
        return False

    def _greeting(self) -> str:
        name = self.app.pet_name
        skin = self.app.sheet.pet.name.split(" — ")[-1]
        return f"Hi, I’m {name}" + (f" ({skin})" if name != skin else "")

    def _refresh_summary(self) -> None:
        token = self._last_token
        turns = _conversation_turns(self._last_carly or {}, limit=1)
        last = turns[-1] if turns else {}
        title = str(last.get("asked") or self._greeting())
        detail = str(last.get("error") or last.get("answer") or "What’s on your mind?")
        warning = False
        status = ""
        if self._unconfirmed:
            status, warning = _bridge.UNCONFIRMED, True
        elif self._feedback:
            kind, status = self._feedback
            warning = kind == "warn"
        elif self._last_carly is None or token == "offline":
            status, warning = "Open Tern to connect", True
        elif token == "voice":
            phase = _bridge.voice_phase(self._last_carly)
            warning = phase == "error"
            status = "Voice error · check Tern" if warning else f"Voice · {(phase or 'active').capitalize()}"
        elif token == "working":
            status = self.app.progress or "Working on it…"
        elif token == "watch":
            panes = _bridge.watch_panes(self._last_carly)
            status = f"Watching agent #{panes[0]}" if len(panes) == 1 else f"Watching {len(panes)} agents"
        elif token in ("draft", "busy"):
            status, warning = ("Finish your draft in Tern first" if token == "draft" else "Busy in Tern"), True
        self.status_label.set_text(status)
        self.status_label.set_tooltip_text(status or None)
        ctx = self.status_label.get_style_context()
        ctx.remove_class("cp-muted" if warning else "cp-warning")
        ctx.add_class("cp-warning" if warning else "cp-muted")
        self.recent_title.set_text(" ".join(title.split()))
        self.recent_detail.set_text(" ".join((status or detail).split()))
        self.recent.set_tooltip_text(status or "Open conversation")
        if token == "working":
            hint = "Send images after reply" if self.attachments else f"Follow up with {self.app.pet_name}"
            tip = "Send images after this reply" if self.attachments else "Queue follow-up (Enter)"
            if _bridge.has_draft(self._last_carly or {}):
                tip = "Finish your draft in Tern first"
        else:
            hint = "Send a message" if self.expanded else (f"Message {self.app.pet_name}" if last else "Start new chat")
            tip = f"Send message to {self.app.pet_name} (Enter)"
        self.send_btn.set_tooltip_text(tip)
        if self.entry.get_placeholder_text() != hint:
            self.entry.set_placeholder_text(hint)

    def update_state(self, carly: dict | None, token: str) -> None:
        self._last_carly = carly
        self._last_token = token
        show_recent = self._unconfirmed or token != "working"
        if self.get_visible() and not self.expanded and self.recent.get_visible() != show_recent:
            self.recent.set_visible(show_recent)
            self.reposition_near_pet()
        self._refresh_summary()
        if self.expanded:
            self._rebuild_history_if_needed(carly)
        self._update_controls()

    def _update_controls(self) -> None:
        self._sync_idle()
        voice_on = self._last_token == "voice"
        pending = self.send_pending or self.voice_pending or self.capturing
        working = self._last_token == "working"
        can_compose = not pending and self._last_token in ("idle", "watch", "ended", "working")
        self.entry.set_sensitive(can_compose)
        if can_compose and self._focus_when_ready:
            self._focus_entry()
        self.attach_btn.set_sensitive(can_compose and len(self.attachments) < MAX_ATTACHMENTS)
        has_content = bool(self.entry.get_text().strip() or self.attachments)
        blocked = working and (bool(self.attachments) or _bridge.has_draft(self._last_carly or {}))
        self.send_btn.set_sensitive(can_compose and has_content and not blocked and not self._unconfirmed)
        can_toggle_voice = (voice_on and not pending) or (can_compose and not working and not self.attachments)
        for button, symbol in ((self.voice_btn, "wave"), (self.call_btn, "phone"), (self.mic_btn, "mic")):
            button.set_sensitive(can_toggle_voice)
            if self._voice_active != voice_on:
                title = "Stop voice chat" if voice_on else "Start voice chat"
                button.set_tooltip_text(title)
                button.get_accessible().set_name(title)
                button.remove(button.get_child())
                button.add(_chat_icon("stop" if voice_on else symbol))
                button.get_child().show()
                ctx = button.get_style_context()
                if voice_on:
                    ctx.add_class("cp-voice-on")
                else:
                    ctx.remove_class("cp-voice-on")
        self._voice_active = voice_on

    def _rebuild_history_if_needed(self, carly: dict | None) -> None:
        turns = _conversation_turns(carly, limit=30) if carly is not None else []
        sig = tuple(
            (str(t.get("asked") or ""), str(t.get("answer") or ""), str(t.get("error") or ""),
             bool(t.get("done")))
            for t in turns
        ) + (self._greeting(), carly is None)
        if sig == self._history_sig:
            return
        self._history_sig = sig
        adj = self.scroller.get_vadjustment()
        self._follow_reply = adj.get_value() + adj.get_page_size() >= adj.get_upper() - 12

        for child in self.messages_box.get_children():
            self.messages_box.remove(child)

        if not turns:
            self._add_message(self._greeting())
        for turn in turns:
            asked = str(turn.get("asked") or "").strip()
            if asked:
                self._add_message(asked, user=True)
            error = str(turn.get("error") or "").strip()
            answer = str(turn.get("answer") or "").strip()
            if error or answer:
                self._add_message(error or answer, failed=bool(error))
            elif turn.get("done"):
                self._add_message("(No text reply — check Tern)")
        self.messages_box.show_all()

    def _on_scroll_range_changed(self, _adj: Gtk.Adjustment) -> None:
        # GTK can allocate wrapped labels a frame after the history changes.
        if self._follow_reply:
            self._scroll_to_bottom()

    def _scroll_to_bottom(self) -> None:
        adj = self.scroller.get_vadjustment()
        adj.set_value(max(0.0, adj.get_upper() - adj.get_page_size()))

    def _add_message(self, text: str, user: bool = False, failed: bool = False) -> None:
        label = Gtk.Label()
        label.set_halign(Gtk.Align.END if user else Gtk.Align.START)
        label.set_xalign(0)
        label.set_line_wrap(True)
        label.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        label.set_max_width_chars(56)
        label.set_selectable(True)
        ctx = label.get_style_context()
        ctx.add_class("cp-message")
        if user:
            ctx.add_class("cp-user")
            label.set_text(text)
        else:
            if failed:
                ctx.add_class("cp-failed")
            # Escape the entire reply before admitting inline formatting and web links.
            markup = GLib.markup_escape_text(text)
            label.set_markup(re.sub(
                r"\[([^\[\]\n]+)\]\((https?://[^\s()]+)\)|\*\*([^*\n]+)\*\*",
                lambda m: f'<a href="{m[2]}">{m[1]}</a>' if m[2] else f"<b>{m[3]}</b>", markup))
        self.messages_box.pack_start(label, False, False, 0)

    # -- bridge actions ------------------------------------------------------

    def _on_send_clicked(self, *_args: Any) -> None:
        if self.send_pending or not self.send_btn.get_sensitive():
            return
        text = self.entry.get_text().strip()
        images = [item["png"] for item in self.attachments]
        if not text and not images:
            return
        self.send_pending = True
        self._update_controls()
        self.set_feedback("info", f"Sending to {self.app.pet_name}…")
        self.app.worker.submit(
            lambda t: t.send(text, images),
            self._on_send_done, finish_on_quit=True,
        )

    def _on_send_done(self, ok: bool, payload: Any) -> None:
        self.send_pending = False
        self.entry.set_sensitive(True)
        if ok and payload == "sent":
            self.entry.set_text("")
            self.clear_attachments()
            self.set_feedback("info", "Message sent.", timeout_ms=2500)
        elif not ok or payload == _bridge.UNCONFIRMED:
            self._unconfirmed = True
            self.set_feedback("info", "")
            self.update_state(self._last_carly, self._last_token)
        else:
            msg = payload if isinstance(payload, str) and payload.strip() else "Could not send message. Check Tern and try again."
            self.set_feedback("warn", msg)
        self._update_controls()
        if self.get_visible():
            self.entry.grab_focus_without_selecting()
        self.app.request_poll(delay_ms=60, force=True)

    def _on_voice_clicked(self, *_args: Any) -> None:
        if self.voice_pending:
            return
        start = self._last_token != "voice"
        self.voice_pending = True
        self._update_controls()
        self.set_feedback("info", "Connecting voice…" if start else "Ending voice…")
        self.app.worker.submit(lambda t: t.voice(start), self._on_voice_done, start, finish_on_quit=not start)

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
        GtkLayerShell.set_anchor(win, GtkLayerShell.Edge.LEFT, True)
        GtkLayerShell.set_anchor(win, GtkLayerShell.Edge.TOP, True)
        return True
    except Exception as exc:
        print(f"{APP_ID}: layer-shell setup skipped: {exc}", file=sys.stderr)
        return False


PET_HINT = "Click to chat · Rub head to pat · Drag to move · Right-click for options"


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
        self.set_tooltip_text(PET_HINT)
        self.stick()
        self.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
            | Gdk.EventMask.BUTTON1_MOTION_MASK
            | Gdk.EventMask.ENTER_NOTIFY_MASK
            | Gdk.EventMask.LEAVE_NOTIFY_MASK
        )
        screen = self.get_screen() or Gdk.Screen.get_default()
        if screen is not None:
            visual = screen.get_rgba_visual()
            if visual is not None:
                self.set_visual(visual)

        self.layer_active = setup_layer_shell_for_window(self, keyboard=False, top_layer=False)
        if self.layer_active:
            GtkLayerShell.set_namespace(self, "carly-pet-sprite")
        self._drag_layer: _DragLayer | None = None
        self._drag_tick: int | None = None
        self.width = 144
        self.height = 156
        self.pos_x = 0
        self.pos_y = 0

        self.pose = "idle"
        self.motion_cue = CUE_REST
        self.direction: str | None = None  # Drag facing override ("left" | "right")
        self.frame_index = 0
        self._anim_id: int | None = None
        self._stroke_x: float | None = None
        self._stroke_high = 0.0
        self._stroke_direction = 0
        self._last_stroke = 0.0
        self._heart_id: int | None = None
        self._heart_start = 0.0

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
        self.connect("hide", lambda *_: self._finish_drag())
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
            _move_layer(self._drag_layer or self, self.pos_x, self.pos_y)
        else:
            self.move(self.pos_x, self.pos_y)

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
        if self.pose == pose and self._anim_id is not None:
            return
        self.pose = pose
        self.frame_index = 0
        self._restart_anim_timer()
        self.queue_draw()

    def move_cue(self, cue: str) -> None:
        # Movement ticks can arrive much faster than animation frames.
        if self.motion_cue == cue and self._anim_id is not None:
            return
        prev_pose = self._effective_pose()
        was_sitting = self._is_sitting()
        self.motion_cue = cue
        if self._effective_pose() != prev_pose or was_sitting != self._is_sitting():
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
        self._stop_frame_timer()
        if self.get_visible():
            self._anim_id = GLib.timeout_add(self._frame_interval_ms(), self._advance_frame)

    def _stop_frame_timer(self) -> None:
        if self._anim_id is not None:
            GLib.source_remove(self._anim_id)
            self._anim_id = None

    def stop_animations(self) -> None:
        self._stop_frame_timer()
        self._end_pat()

    PAT_DURATION = 0.9

    def being_petted(self, now: float) -> bool:
        return self._heart_id is not None or (
            self._stroke_x is not None and now - self._last_stroke < 0.5
        )

    def _stroke(self, x: float, y: float) -> None:
        if self._heart_id is not None or not (0.16 <= x <= 0.84 and 0 <= y <= 0.45):
            self._stroke_x = None
            return
        now = time.monotonic()
        if self._stroke_x is None or now - self._last_stroke >= 0.5:
            self._stroke_direction = 0
            self._stroke_x = x
            self._stroke_high = x
        self._last_stroke = now
        dx = x - self._stroke_x
        if not self._stroke_direction:
            # The pointer may start in the middle of the first sweep.
            self._stroke_x = min(self._stroke_x, x)
            self._stroke_high = max(self._stroke_high, x)
            if self._stroke_high - self._stroke_x >= 0.12:
                self._stroke_direction = 1 if x == self._stroke_high else -1
                self._stroke_x = x
        elif dx * self._stroke_direction > 0:
            self._stroke_x = x
        elif dx * self._stroke_direction <= -0.12:
            self._stroke_x = None
            self._heart_start = now
            self._heart_id = GLib.timeout_add(33, self._animate_pat)
            self.queue_draw()

    def _animate_pat(self) -> bool:
        if time.monotonic() - self._heart_start >= self.PAT_DURATION:
            self._heart_id = None
        self.queue_draw()
        return self._heart_id is not None

    def _end_pat(self) -> None:
        self._stroke_x = None
        if self._heart_id is not None:
            GLib.source_remove(self._heart_id)
            self._heart_id = None
            self.queue_draw()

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
        (self._drag_layer or self).queue_draw()
        self._anim_id = GLib.timeout_add(self._frame_interval_ms(), self._advance_frame)
        return False

    def _on_draw(self, _widget: Gtk.Widget, cr: cairo.Context) -> bool:
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0, 0, 0, 0)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)

        cur = self._effective_pose()
        surf: cairo.ImageSurface
        looking = cur == "idle" and self.motion_cue.startswith(CUE_LOOK_PREFIX) and self.sheet.looks
        if looking:
            try:
                angle = int(self.motion_cue[len(CUE_LOOK_PREFIX):])
                surf = self.sheet.looks[angle % 16]
            except ValueError:
                surf = self._frames()[self.frame_index % len(self._frames())]
        else:
            frames = self._frames()
            surf = frames[self.frame_index % len(frames)]
        cr.save()
        if not looking and cur not in ("left", "right"):
            cx, cy = self.pos_x + self.width // 2, self.pos_y + self.height // 2
            monitor = self.get_display().get_monitor_at_point(cx, cy)
            if monitor is not None:
                screen = monitor.get_geometry()
                if (cx > screen.x + screen.width / 2) != self.sheet.faces_left:
                    cr.translate(self.width, 0)
                    cr.scale(-1, 1)
        dip = 0.0
        if self._heart_id is not None:
            t = min(1.0, (time.monotonic() - self._heart_start) / self.PAT_DURATION)
            dip = self.height * 0.055 * math.sin(min(1.0, t * 4) * math.pi)
            cr.translate(0, dip)
        cr.scale(self.width / 96.0, (self.height - dip) / 104.0)
        cr.set_source_surface(surf, 0, 0)
        cr.get_source().set_filter(cairo.FILTER_NEAREST)
        cr.paint()
        cr.restore()
        if self._heart_id is not None:
            self._draw_heart(cr, t)
        return True

    def _draw_heart(self, cr: cairo.Context, t: float) -> None:
        pixel = max(2, round(self.width / 48))
        x = round(self.width * 0.83 - 3.5 * pixel)
        bottom = round(self.height * (0.26 - 0.10 * t))
        alpha = min(1.0, (1 - t) * 4)
        cr.set_source_rgba(1, 0.28, 0.48, alpha)
        for col, row, width in ((1, 5, 2), (4, 5, 2), (0, 4, 7), (0, 3, 7),
                                (1, 2, 5), (2, 1, 3), (3, 0, 1)):
            cr.rectangle(x + col * pixel, bottom - (row + 1) * pixel, width * pixel, pixel)
        cr.fill()
        cr.set_source_rgba(1, 1, 1, alpha)
        cr.rectangle(x + pixel, bottom - 5 * pixel, pixel, pixel)
        cr.fill()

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
        self._stroke_x = None
        if not self._dragging:
            self._set_cursor("")
        return False

    def _on_button_press(self, _widget: Gtk.Widget, event: Gdk.EventButton) -> bool:
        if event.type != Gdk.EventType.BUTTON_PRESS:
            return False
        self._end_pat()
        if event.button == 1:
            self._button_down = True
            self._dragging = False
            self._press_root = event.get_root_coords()
            self._press_win = (self.pos_x, self.pos_y)
            self._last_motion_x = self._press_root[0]
            if self.layer_active:
                self._drag_tick = _track_drag(self, self._drag_to)
            return True
        if event.button == 3:
            self.app.show_pet_menu(event)
            return True
        return False

    def _on_motion(self, _widget: Gtk.Widget, event: Gdk.EventMotion) -> bool:
        if not self._button_down or not (event.state & Gdk.ModifierType.BUTTON1_MASK):
            if self._button_down or event.state & (
                Gdk.ModifierType.BUTTON1_MASK | Gdk.ModifierType.BUTTON2_MASK | Gdk.ModifierType.BUTTON3_MASK
            ):
                self._stroke_x = None
            else:
                self._stroke(event.x / self.width, event.y / self.height)
            self._set_cursor("pointer")
            return False
        if not self.layer_active:
            self._drag_to(*event.get_root_coords())
        return True

    def _drag_to(self, rx: float, ry: float) -> None:
        dx, dy = rx - self._press_root[0], ry - self._press_root[1]
        if not self._dragging and abs(dx) + abs(dy) >= 5:
            self._dragging = True
            self._set_cursor("grabbing")
            self.app.on_pet_drag_started()
            if self.layer_active:
                self._drag_layer = _DragLayer(self, *self._press_win, self._on_draw)
        if not self._dragging:
            return
        nx, ny = round(self._press_win[0] + dx), round(self._press_win[1] + dy)
        if (nx, ny) == (self.pos_x, self.pos_y):
            return
        mdx = rx - self._last_motion_x
        self._last_motion_x = rx
        if abs(mdx) >= 1:
            direction = "left" if mdx < 0 else "right"
            if self.direction != direction:
                self.direction = direction
                self.frame_index = 0
                self._restart_anim_timer()
                (self._drag_layer or self).queue_draw()
        self.set_position_xy(nx, ny)
        self.app.on_pet_moved()

    def _finish_drag(self) -> None:
        self._button_down = False
        self._dragging = False
        if self.direction is not None:
            self.direction = None
            self.frame_index = 0
            self._restart_anim_timer()
        if self._drag_tick is not None:
            self.remove_tick_callback(self._drag_tick)
            self._drag_tick = None
        if self._drag_layer is not None:
            self._drag_layer.finish(self, self.pos_x, self.pos_y)
            self._drag_layer = None
        self._set_cursor("pointer")
        self.queue_draw()

    def _on_button_release(self, _widget: Gtk.Widget, event: Gdk.EventButton) -> bool:
        if event.button != 1 or not self._button_down:
            return False
        self._drag_to(*event.get_root_coords())
        was_drag = self._dragging
        self._finish_drag()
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
        self.stopping = threading.Event()
        self.thread = threading.Thread(target=self._run, name="carly-pet-bridge", daemon=True)
        self.thread.start()

    def submit(self, fn: Callable[[_bridge.Tern], Any], callback: Callable[..., Any],
               *extra: Any, finish_on_quit: bool = False) -> None:
        self.jobs.put((finish_on_quit, (fn, callback, extra)))

    def _run(self) -> None:
        tern = _bridge.Tern()
        for finish_on_quit, job in iter(self.jobs.get, None):
            if finish_on_quit or not self.stopping.is_set():
                self._dispatch(tern, *job)
            del job  # Release sent text and images before waiting for the next job.
        if tern.end_pet_voice() != "sent":
            print("Carly Pet: could not confirm voice stopped. Check Tern.", file=sys.stderr)

    @staticmethod
    def _dispatch(tern: _bridge.Tern, fn: Callable, callback: Callable, extra: tuple) -> None:
        try:
            payload = fn(tern)
        except Exception as exc:
            GLib.idle_add(_deliver_callback, callback, False, exc, extra)
        else:
            GLib.idle_add(_deliver_callback, callback, True, payload, extra)

    def stop(self) -> None:
        self.stopping.set()
        self.jobs.put(None)
        self.thread.join()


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
            return "primary"
        try:
            fd = os.open(self.lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        except OSError as exc:
            print(f"{APP_ID}: cannot open instance lock: {exc}", file=sys.stderr)
            return "error"
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(fd)
            return "forwarded" if self._forward(forward_cmd) else "error"
        except OSError as exc:
            os.close(fd)
            print(f"{APP_ID}: cannot lock instance: {exc}", file=sys.stderr)
            return "error"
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

def _conversation_turns(carly: dict, limit: int = 30) -> list[dict]:
    turns = carly.get("turns")
    if not isinstance(turns, list):
        return []
    active = []
    for turn in reversed(turns):
        if isinstance(turn, dict) and turn.get("past") is not True:
            active.append(turn)
            if len(active) == limit:
                break
    active.reverse()
    return active


class TurnMonitor:
    """Edge-triggered turn state monitor (first observation is only a baseline)."""

    def __init__(self) -> None:
        self.last_key: tuple | None = None
        self.working_turn: int | None = None

    def receive(self, carly: dict | None, token: str) -> tuple | None:
        previous = self.last_key
        if carly is None:
            self.last_key = None
            return ("idle",) if previous == ("working",) else None
        last = _bridge.last_turn(carly)
        turn = hash((len(carly["turns"]), str(last.get("asked") or ""))) if last else None
        # Retain the in-flight question across a disconnect, not the conversation.
        resumed = turn is not None and turn == self.working_turn
        self.working_turn = turn if token == "working" else None
        if token == "working":
            self.last_key = ("working",)
        elif last and last.get("done") is True and last.get("past") is not True:
            error = str(last.get("error") or "")
            reply = error or str(last.get("answer") or "")
            self.last_key = ("completed", turn, bool(error), hash(reply))
            if (previous is None and not resumed) or previous == self.last_key:
                return None
            return ("result", bool(error), " ".join(reply[:240].split()))
        else:
            self.last_key = ("idle",)
        return self.last_key if previous != self.last_key else None


# ---------------------------------------------------------------------------
# Main application controller
# ---------------------------------------------------------------------------

def hypr_pointer(path: str) -> tuple[float, float]:
    # Wayland's GDK position is surface-local and goes stale outside our
    # windows. Ask Hyprland for just the logical coordinates, off the UI thread.
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(0.05)
        client.connect(path)
        client.sendall(b"j/cursorpos")
        with client.makefile("rb") as stream:
            point = json.loads(stream.read(256))
    return float(point["x"]), float(point["y"])


class CarlyPetApp:
    def __init__(self, settings: Settings, artwork_dir: Path | None = None,
                 start_with_chat: bool = False) -> None:
        self.settings = settings
        self.artwork_dir = artwork_dir
        self.is_x11 = "x11" in type(Gdk.Display.get_default()).__name__.lower()
        instance = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
        runtime = os.environ.get("XDG_RUNTIME_DIR")
        self._hypr_socket = (f"{runtime}/hypr/{instance}/.socket.sock"
                             if instance and runtime and not self.is_x11 else None)
        self._pointer_pool = ThreadPoolExecutor(max_workers=1) if self._hypr_socket else None
        self._pointer: tuple[float, float] | None = None
        self._pointer_due = 0.0
        self._pointer_expires = 0.0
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
        self._watched_pet = self.sheet.pet
        self._art_revision = self._watched_pet.revision()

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
        self.progress: str | None = None
        self._finished_count: int | None = None
        self._interim_reply: tuple[str, float] | None = None

        self.pending_result: tuple[bool, str] | None = None

        self._poll_id: int | None = None
        self.poll_in_flight = False
        self._opening_tern = False
        self._motion_id: int | None = None
        self._save_id: int | None = None

        self.pet_win.set_has_tooltip(False)
        self.bubble.connect("notify::visible", self._sync_pet_tooltip)
        self.chat.connect("notify::visible", self._sync_pet_tooltip)
        self.shortcut = self.snapshot_shortcut = None
        if self.is_x11 and not os.environ.get("WAYLAND_DISPLAY"):
            from shortcut import bind_shortcut
            self.shortcut = bind_shortcut(self.toggle_visibility)
            if shutil.which("maim"):
                self.snapshot_shortcut = bind_shortcut(self.chat.snapshot, snapshot=True)
        self.pet_win.show_all()
        self.pet_win.move_cue(CUE_REST)
        self.resume_motion()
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
        self._apply_sheet(sheet)

    def _apply_sheet(self, sheet: SpriteSheet) -> None:
        self.sheet = sheet
        self._watched_pet = sheet.pet
        self._art_revision = sheet.pet.revision()
        self.pet_win.set_sheet(sheet)
        self.chat.set_portrait(sheet.portrait_pixbuf)
        self.chat.set_identity(self.pet_name)
        if self.settings["pet"] != sheet.pet.id:
            self.settings["pet"] = sheet.pet.id
            self._save_soon()

    def _refresh_artwork(self) -> None:
        # Reuse the existing wake-up; never decode images on unchanged ticks.
        target = self._watched_pet
        if self.pet_win._button_down or target.revision() == self._art_revision:
            return
        self.pets = discover_pets(artwork_dir=self.artwork_dir)
        current = next((p for p in self.pets if p.id == target.id or
                        (target.package and p.package == target.package)), None)
        self._watched_pet = current or target
        self._art_revision = self._watched_pet.revision()
        if current is None:
            return
        try:
            sheet = SpriteSheet(current)
        except ValueError:
            # An editor may still be writing. Keep the last good frames and
            # try again on the next change, including an atomic replacement.
            return
        if current.revision() == self._art_revision:
            self._apply_sheet(sheet)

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
            self.pet_win.set_tooltip_text(f"{self.pet_name} · {PET_HINT}")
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

    def _sample_pointer(self, now: float) -> None:
        path = self._hypr_socket
        if not path or self._pointer_pool is None or now < self._pointer_due:
            return
        self._pointer_due = math.inf  # One outstanding read, independent of the Tern worker.

        def sample() -> None:
            try:
                point = hypr_pointer(path)
            except (OSError, ValueError, KeyError, TypeError):
                point = None
            GLib.idle_add(self._pointer_sampled, point, time.monotonic())

        self._pointer_pool.submit(sample)

    def _pointer_sampled(self, point: tuple[float, float] | None, when: float) -> None:
        self._pointer = point
        self._pointer_expires = when + 0.3
        self._pointer_due = when + (0.08 if point is not None else 2.0)

    def pointer_info(self) -> tuple[tuple[float, float], Rect]:
        if self._pointer is not None and time.monotonic() < self._pointer_expires:
            return self._pointer, self.workarea_for_point(*self._pointer)
        display = Gdk.Display.get_default()
        seat = display.get_default_seat() if display is not None else None
        dev = seat.get_pointer() if seat is not None else None
        if dev is not None:
            _scr, px, py = dev.get_position()
        else:
            px, py = self.home[0], self.home[1]
        return (float(px), float(py)), self.workarea_for_point(px, py)

    def _place_initial_pet(self) -> None:
        screens = self.screen_rects_union()
        px, py = self.settings["pet_x"], self.settings["pet_y"]
        pw, ph = self.pet_win.width, self.pet_win.height
        if px is not None and py is not None and screens.contains(px + pw / 2, py + ph / 2):
            pos = (px, py)
        else:
            wa = self.workarea_for_point(screens.mid_x, screens.mid_y)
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
        self.bubble.dismiss()
        if not self.current_working:
            self.pet_win.set_pose("idle")
        self.chat.show_panel()
        self.request_poll(force=True)

    def on_chat_hidden(self, timed_out: bool) -> None:
        if self.shutting_down:
            return
        self.worker.submit(lambda t: t.end_pet_voice(), self._on_voice_closed)
        if timed_out and self.notice_active:
            self.on_pet_moved()
            return
        self.bubble.dismiss()
        self.show_progress()
        self.resume_motion(returning=False)

    def _on_voice_closed(self, ok: bool, payload: Any) -> None:
        if not ok or payload != "sent":
            self.show_dialog("Could not confirm voice stopped", "Check the microphone in Tern.", self.pet_win)

    def on_pet_moved(self) -> None:
        if self.chat.get_visible():
            self.chat.reposition_near_pet(moved=True)
        elif self.bubble.get_visible():
            rect = self.pet_win.rect()
            self.bubble.reposition(rect, self.workarea_for_point(rect.mid_x, rect.mid_y))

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

    @property
    def notice_active(self) -> bool:
        return self.bubble.on_dismiss is not None

    def motion_paused(self) -> bool:
        return (
            self.shutting_down
            or not self.pet_win.get_visible()
            or self.chat.get_visible()
            or self.pet_win._button_down
            or self.menu_open
            or self.notice_active
            or self.current_working
        )

    def resume_motion(self, returning: bool = False) -> None:
        self._cancel_motion_tick()
        if self.motion_paused():
            return
        if self.pending_result is not None:
            # A menu or mode change interrupted a delivery. Don't lose the notice.
            self.deliver_here()
            return
        now = time.monotonic()
        wa = self.workarea_for_point(self.home[0] + self.pet_win.width / 2, self.home[1] + self.pet_win.height / 2)
        step = self.motion.resume(self.settings["movement"], now,
                                  (self.pet_win.pos_x, self.pet_win.pos_y),
                                  (self.pet_win.width, self.pet_win.height),
                                  self.home, wa, returning)
        self._apply_motion_step(step)

    def _apply_motion_step(self, step: MotionStep) -> None:
        self.pet_win.move_cue(step.cue)
        if step.origin is not None:
            self.pet_win.set_position_xy(*step.origin)
            self.on_pet_moved()
        if step.arrived:
            self.deliver_here()
        elif step.delay is not None and not self.motion_paused():
            self._motion_id = GLib.timeout_add(max(16, round(step.delay * 1000)), self._motion_tick)

    def _motion_tick(self) -> bool:
        self._motion_id = None
        if self.motion_paused():
            return False
        now = time.monotonic()
        if self.pending_result is None and self.pet_win.being_petted(now):
            self._motion_id = GLib.timeout_add(150, self._motion_tick)
            return False
        starting_reply = self.pending_result is not None and self.motion.state == "stopped"
        if self.pending_result is None or starting_reply:
            self._sample_pointer(now)
            if self._pointer_due == math.inf and now >= self._pointer_expires:
                self._motion_id = GLib.timeout_add(32, self._motion_tick)
                return False
        home = self.home
        pos = (self.pet_win.pos_x, self.pet_win.pos_y)
        size = (self.pet_win.width, self.pet_win.height)
        if starting_reply:
            # Take a single fresh snapshot, never the stale Wayland surface
            # coordinates if the compositor couldn't answer this time.
            if self._hypr_socket and self._pointer is None:
                self.deliver_here()
                return False
            pointer, wa = self.pointer_info()
            self._apply_motion_step(self.motion.deliver(now, pos, size, pointer, wa))
            return False
        step = self.motion.advance(
            now, pos, size, home,
            lambda: self.workarea_for_point(home[0] + size[0] / 2, home[1] + size[1] / 2),
            self.pointer_info,
        )
        self._apply_motion_step(step)
        return False

    def on_pet_drag_started(self) -> None:
        self.stop_motion(dismiss=True)
        self.pending_result = None

    def on_pet_drag_finished(self, pos: tuple[float, float]) -> None:
        self.home = (float(pos[0]), float(pos[1]))
        if self.chat.get_visible():
            self.chat.reposition_near_pet(moved=True)
        self.settings["pet_x"] = int(self.home[0])
        self.settings["pet_y"] = int(self.home[1])
        self._save_soon()
        self.resume_motion(returning=False)

    # -- observation polling -------------------------------------------------

    @property
    def current_working(self) -> bool:
        return self.progress is not None

    def _working_line(self, carly: dict) -> str:
        # Tern appends queued questions after the turn whose steps are streaming.
        turns = carly.get("turns")
        if not isinstance(turns, list):
            turns = []
        finished = len(turns)
        while finished and isinstance(turns[finished - 1], dict) and not turns[finished - 1].get("done"):
            finished -= 1
        if self._finished_count is not None and finished > self._finished_count:
            last = turns[finished - 1]
            if isinstance(last, dict) and last.get("done") and not last.get("past"):
                error = last.get("error")
                text = "A reply failed. Open chat for details." if error else "Reply ready. Open chat to read it."
                if self.settings["show_previews"]:
                    text = " ".join(str(error or last.get("answer") or "")[:240].split()) or text
                self._interim_reply = (text, time.monotonic() + 15)
        self._finished_count = finished
        active = turns[finished] if finished < len(turns) else None
        queued = len(turns) - finished
        if active and active.get("started") is not False:
            queued -= 1
        steps = active.get("steps") if active else None
        line = "Working on it…" if self.settings["chatter"] else "Working…"
        if isinstance(steps, list) and steps:
            done = sum(1 for step in steps if isinstance(step, dict) and step.get("state") == "done")
            line = f"Working on it… ({done}/{len(steps)} steps done)"
        return f"{line} · {queued} queued" if queued else line

    def show_progress(self) -> None:
        if not self.progress or not self.pet_win.get_visible() or self.chat.expanded:
            return
        text = self.progress
        if self._interim_reply:
            reply, until = self._interim_reply
            if time.monotonic() < until:
                text += "\n" + reply
            else:
                self._interim_reply = None
        if self.bubble.current_text != text:
            self._show_bubble(text, failed=False, seconds=None)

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
        self._refresh_artwork()
        if self.settings["movement"] != "stay" and not self.chat.get_visible():
            self._sample_pointer(time.monotonic())
        self.poll_in_flight = True
        self.worker.submit(lambda t: t.observe(), self._on_observed)
        return False

    def _on_observed(self, ok: bool, payload: Any) -> None:
        self.poll_in_flight = False
        if self.shutting_down or not self.pet_win.get_visible():
            return
        carly = payload if (ok and isinstance(payload, dict)) else None
        token = _bridge.status(carly)
        self.progress = self._working_line(carly) if token == "working" else None
        if self.progress is None:
            self._finished_count = self._interim_reply = None
        if self.chat.get_visible():
            self.chat.update_state(carly, token)

        # A relay outage must not cancel a reply already on its way.
        if carly is not None or (self.pending_result is None and not self.notice_active):
            event = self.monitor.receive(carly, token)
            if event is not None:
                self._handle_turn_event(event)
        self.show_progress()
        if self.motion.state == "rise" and not self.motion_paused():
            frame = self.pet_win.rect()
            if self.motion.should_yield(frame, self.pointer_info()[0], self.home,
                                        self.workarea_for_point(frame.mid_x, frame.mid_y)):
                self._cancel_motion_tick()
                self._motion_tick()

        next_ms = 3000 if (ok and carly is None) else (950 if (self.current_working or self.chat.get_visible()) else 1700)
        if not ok:
            next_ms = 4000
        self.request_poll(delay_ms=next_ms)

    def _handle_turn_event(self, event: tuple) -> None:
        kind = event[0]
        self.stop_motion(dismiss=True)
        self.pending_result = None
        if kind == "working":
            self.pet_win.set_pose("working")
        elif kind == "idle":
            self.pet_win.set_pose("idle")
            self.resume_motion(returning=True)
        elif kind == "result":
            failed, preview = bool(event[1]), str(event[2] or "")
            if self.chat.get_visible():
                self.pet_win.set_pose("error" if failed else "celebrate")
                if not self.chat.expanded and self.settings["show_previews"] and preview:
                    self._show_reply(preview, failed)
                return
            self.pending_result = (failed, preview)
            if self.settings["movement"] == "stay":
                self.deliver_here()
                return
            self.pet_win.set_pose("idle")
            self._motion_tick()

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
        self._show_reply(text, failed)

    def _show_reply(self, text: str, failed: bool) -> None:
        self._show_bubble(text, failed=failed, seconds=15.0, on_dismiss=self._on_notice_done)

    def _show_bubble(self, text: str, failed: bool, seconds: float | None,
                     on_dismiss: Callable[[], None] | None = None) -> None:
        rect = self.pet_win.rect()
        area = self.workarea_for_point(rect.mid_x, rect.mid_y)
        self.bubble.show_text(text, self.pet_name, rect, area, failed, seconds, on_dismiss)
        if self.chat.get_visible() and not self.chat.expanded:
            self.chat.reposition_near_pet()

    def _on_notice_done(self) -> None:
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
        add_item("Take Screenshot…" + ("    Ctrl+." if self.snapshot_shortcut else ""), self.chat.snapshot)
        add_item("Rename…", self.prompt_rename)
        add_item("Open in Tern…", self.open_tern)
        menu.append(Gtk.SeparatorMenuItem())
        menu.get_children()[-1].show()

        # Pet picker submenu
        pet_item = Gtk.MenuItem(label="Pet")
        pet_sub = Gtk.Menu()
        pet_sub.get_style_context().add_class("carly-pet-menu")
        p_group: list[Gtk.RadioMenuItem] = []
        self.pets = discover_pets(artwork_dir=self.artwork_dir)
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
        if key == "show_previews" and not self.settings["show_previews"]:
            self._interim_reply = None
            self.bubble.dismiss(notify=True)
            self.show_progress()
        self._save_soon()

    def set_scale(self, scale: float) -> None:
        self.settings["scale"] = float(scale)
        if self.chat._anchor is not None:
            self.pet_win.set_position_xy(*self.chat._anchor)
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
        if self.chat.capturing:
            return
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
        self.monitor = TurnMonitor()
        self.progress = None
        self._finished_count = self._interim_reply = None

    def show_pet_from_external(self) -> None:
        self.pet_win.show_all()
        self.pet_win.set_pose("working" if self.current_working else "idle")
        self.resume_motion(returning=False)
        self.request_poll(force=True)

    def open_tern(self) -> None:
        if self._opening_tern:
            return
        self._opening_tern = True
        presentation = self.chat.presentation_id

        def _done(ok: bool, payload: Any) -> None:
            self._opening_tern = False
            if presentation != self.chat.presentation_id:
                return
            if self.chat.get_visible():
                if ok and payload == "sent" and not (self.chat.voice_pending or self.chat._voice_active or self.chat.capturing):
                    self.chat.hide_panel()
                else:
                    self.chat.show_action_result(ok, payload, "open")
            elif self.pet_win.get_visible() and not (ok and payload == "sent"):
                msg = payload if isinstance(payload, str) and payload else "Could not open Tern."
                self._show_bubble(msg, failed=True, seconds=5.0)
        self.worker.submit(lambda t: t.open_conversation(), _done)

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
        if self._pointer_pool is not None:
            self._pointer_pool.shutdown(wait=False, cancel_futures=True)
        if self.shortcut:
            self.shortcut.close()
        if self.snapshot_shortcut:
            self.snapshot_shortcut.close()
        self.chat.stop_capture()
        self.settings.save()
        self.pet_win.stop_animations()
        self.bubble.dismiss()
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
    action.add_argument("--snapshot", action="store_true", help="Select a region and attach it to the chat draft.")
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
    forward_cmd = "snapshot" if args.snapshot else "toggle" if args.toggle else "show_chat" if args.show_chat else "show"
    role = instance.acquire_or_forward(forward_cmd)
    if role != "primary":
        instance.close()
        return 0 if role == "forwarded" else 1

    app = CarlyPetApp(settings, start_with_chat=args.show_chat)
    if args.snapshot:
        GLib.idle_add(app.chat.snapshot)

    def _on_ctl(cmd: str) -> None:
        if cmd == "show_chat":
            app.open_chat()
        elif cmd == "snapshot":
            app.chat.snapshot()
        elif cmd == "show":
            app.show_pet_from_external()
        elif cmd == "toggle":
            app.toggle_visibility()
        elif cmd == "quit":
            app.quit()

    instance.on_message = _on_ctl

    app.pet_win.connect("destroy", lambda *_: Gtk.main_quit())
    try:
        Gtk.main()
    finally:
        app.worker.stop()
        instance.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
