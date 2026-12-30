"""Optional X11 passive grab for Ctrl+Alt+P. Wayland uses the desktop's --toggle binding."""
import sys

from gi.repository import GLib


def bind_visibility(toggle):
    try:
        from Xlib import X, XK, display, error
    except ImportError:
        return None
    try:
        connection = display.Display()
    except error.DisplayError as exc:
        print(f"Carly Pet shortcut unavailable: {exc}", file=sys.stderr)
        return None

    key = connection.keysym_to_keycode(XK.XK_p)
    if not key:
        connection.close()
        return None
    masks = {X.ControlMask | X.Mod1Mask}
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
        print("Carly Pet: Ctrl+Alt+P is already in use.", file=sys.stderr)
        return None

    # X11 auto-repeat emits release/press pairs with identical timestamps.
    released = None

    def dispatch(_fd, condition):
        nonlocal released
        if condition & (GLib.IO_HUP | GLib.IO_ERR):
            return GLib.SOURCE_REMOVE
        while connection.pending_events():
            event = connection.next_event()
            if event.type not in (X.KeyPress, X.KeyRelease) or event.detail != key:
                continue
            if event.type == X.KeyRelease:
                released = event.time
            elif event.time != released:
                toggle()
        return GLib.SOURCE_CONTINUE

    source = GLib.io_add_watch(connection.fileno(), GLib.PRIORITY_DEFAULT,
                               GLib.IO_IN | GLib.IO_HUP | GLib.IO_ERR, dispatch)
    return VisibilityShortcut(connection, source)


class VisibilityShortcut:
    def __init__(self, connection, source):
        self.connection = connection
        self.source = source

    def close(self):
        GLib.source_remove(self.source)
        self.connection.close()
