"""Forward unmodified right clicks over the parent Tern window, without grabs."""
import os
import select
import sys

from Xlib import X, Xatom, display, error
from Xlib.ext import xinput

owner = os.getppid()
d = display.Display()
root = d.screen().root
pid = d.intern_atom('_NET_WM_PID')


def tern_window():
    clients = root.get_full_property(d.intern_atom('_NET_CLIENT_LIST'), Xatom.WINDOW)
    windows = (d.create_resource_object('window', xid) for xid in clients.value) if clients else root.query_tree().children
    for window in windows:
        try:
            prop = window.get_full_property(pid, Xatom.CARDINAL)
            if prop and prop.value[0] == owner:
                return window
        except error.BadWindow:
            continue
    return None


window = tern_window()
if window is None:
    sys.exit(0)
# XI2 delivers mapped buttons, coordinates and modifiers together at press
# time. Subscribe only to our own window without grabbing its input.
window.xinput_select_events([(xinput.AllMasterDevices, xinput.ButtonPressMask)])
d.flush()
while True:
    if not d.pending_events() and sys.stdin in select.select([d, sys.stdin], [], [])[0]:
        break
    event = d.next_event()
    if getattr(event, 'evtype', None) != xinput.ButtonPress or event.data.detail != 3:
        continue
    if event.data.mods.effective_mods & (X.ShiftMask | X.ControlMask | X.Mod1Mask | X.Mod4Mask):
        continue
    if d.get_input_focus().focus == window:
        print(int(event.data.event_x), int(event.data.event_y), flush=True)
