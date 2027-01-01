"""Optional X11 passive grabs. Wayland uses the desktop's own key bindings."""
import sys

from gi.repository import GLib


def bind_shortcut(action, *, snapshot=False):
    try:
        from Xlib import X, XK, display, error
    except ImportError:
        return None
    try:
        connection = display.Display()
    except error.DisplayError as exc:
        print(f"Carly Pet shortcut unavailable: {exc}", file=sys.stderr)
        return None

    key = connection.keysym_to_keycode(XK.XK_period if snapshot else XK.XK_p)
    if not key:
        connection.close()
        return None
    mask = X.ControlMask if snapshot else X.ControlMask | X.Mod1Mask
    if snapshot and connection.keycode_to_keysym(key, 0) != XK.XK_period:
        if connection.keycode_to_keysym(key, 1) != XK.XK_period:
            connection.close()
            return None
        mask |= X.ShiftMask
    masks = {mask}
    locks = {connection.keysym_to_keycode(sym) for sym in (XK.XK_Num_Lock, XK.XK_Scroll_Lock)} - {0}
    for index, codes in enumerate(connection.get_modifier_mapping()):
        if index == X.LockMapIndex or locks.intersection(codes):
            masks |= {mask | (1 << index) for mask in masks}
    root = connection.screen().root
    conflict = error.CatchError(error.BadAccess)
    for mask in masks:
        root.grab_key(key, mask, False, X.GrabModeAsync, X.GrabModeAsync, onerror=conflict)
    connection.sync()
    if conflict.get_error():
        connection.close()
        chord = "Ctrl+." if snapshot else "Ctrl+Alt+P"
        print(f"Carly Pet: {chord} is already in use.", file=sys.stderr)
        return None

    # X11 auto-repeat emits release/press pairs with identical timestamps.
    released = None
    shortcut = Shortcut(connection)

    def after_release():
        shortcut.release_timer = None
        action()
        return GLib.SOURCE_REMOVE

    def dispatch(_fd, condition):
        nonlocal released
        if condition & (GLib.IO_HUP | GLib.IO_ERR):
            return GLib.SOURCE_REMOVE
        while connection.pending_events():
            event = connection.next_event()
            if event.type not in (X.KeyPress, X.KeyRelease) or event.detail != key:
                continue
            if snapshot:
                # Let the passive grab end before maim tries to grab Escape.
                # A repeat press cancels the immediately preceding release.
                shortcut.cancel_release()
                if event.type == X.KeyRelease:
                    shortcut.release_timer = GLib.timeout_add(30, after_release)
            elif event.type == X.KeyRelease:
                released = event.time
            elif event.time != released:
                action()
        return GLib.SOURCE_CONTINUE

    shortcut.source = GLib.io_add_watch(connection.fileno(), GLib.PRIORITY_DEFAULT,
                                        GLib.IO_IN | GLib.IO_HUP | GLib.IO_ERR, dispatch)
    return shortcut


class Shortcut:
    def __init__(self, connection):
        self.connection = connection
        self.release_timer = None

    def cancel_release(self):
        if self.release_timer is not None:
            GLib.source_remove(self.release_timer)
            self.release_timer = None

    def close(self):
        self.cancel_release()
        GLib.source_remove(self.source)
        self.connection.close()
