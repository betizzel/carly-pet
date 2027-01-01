"""Run with xvfb-run -a python3 tests/desktop.py. No live Tern window or microphone."""
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import time

from PIL import Image, ImageOps

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'linux'))


def check_facing(pet, app, home):
    # Same silhouette in either direction: only the colored eye gives it away.
    right = Image.new('RGBA', (96, 104))
    right.paste('orange', (16, 12, 80, 92))
    right.paste('black', (56, 24, 72, 40))
    left = ImageOps.mirror(right)
    path = home / 'custom.png'
    spec = pet.PetSpec(id='custom', name='Custom', path=path)
    screen = app.pet_win.get_display().get_primary_monitor() or app.pet_win.get_display().get_monitor(0)
    bounds = screen.get_geometry()
    for idle, run_left in ((right, left), (left, left), (right, right)):
        sheet = Image.new('RGBA', (768, 624))
        for row, cell in enumerate((idle, right, run_left, idle, idle, idle)):
            sheet.paste(cell, (0, row * 104))
        # Unequal row lengths and transparent padding are valid.
        sheet.paste(right, (96, 104))
        sheet.save(path)
        win = pet.PetWindow(app, pet.SpriteSheet(spec))
        try:
            win.apply_scale(1)
            for x, expected in ((bounds.x, right), (bounds.x + bounds.width - 96, left)):
                win.set_position_xy(x, bounds.y)
                surface = pet.cairo.ImageSurface(pet.cairo.FORMAT_ARGB32, 96, 104)
                win._on_draw(win, pet.cairo.Context(surface))
                assert bytes(surface.get_data()) == expected.tobytes('raw', 'BGRa')
        finally:
            win.destroy()


def exercise(home):
    os.environ.update(GDK_BACKEND='wayland' if '--wayland' in sys.argv else 'x11',
                      XDG_DATA_HOME=str(home), XDG_CONFIG_HOME=str(home),
                      CARLY_PET_CONTROL=str(home / 'offline.sock'))
    import carly_pet as pet
    import bridge

    settings = pet.Settings()
    settings.dir.mkdir()
    settings.path.write_text(json.dumps({'show_previews': 'false', 'movement': [], 'pet_x': float('inf')}))
    settings.load()
    assert not settings['show_previews'] and settings['movement'] == 'wander' and settings['pet_x'] is None
    settings.save()
    assert settings.path.stat().st_mode & 0o777 == 0o600

    source = Image.new('RGB', (3600, 900), 'red')
    tags = Image.Exif()
    tags[274] = 6  # Rotate clockwise before dropping metadata.
    tags[315] = 'Private author'
    source.save(home / 'image.png', exif=tags)
    png, thumb = pet.image_to_png_and_thumb(home / 'image.png')
    with Image.open(io.BytesIO(png)) as clean:
        assert clean.size == (768, 3072) and not clean.getexif()
    assert (thumb.get_width(), thumb.get_height()) == (12, 48)
    assert bridge.status({'voice': None}) == 'idle'
    for phase in ('', 'listening', 'muted', 'error', 'connecting'):
        assert bridge.status({'voice': {'phase': phase}}) == 'voice'
    task = {'when': 'agent_finished', 'by': 'plugin:carly-pet', 'title': 'Carly Pet · Agent #9', 'pane': 9}
    assert bridge.watch_panes({'tasks': [task, task, dict(task, paused=True)]}) == [9]

    done = {'turns': [{'done': True, 'asked': 'question', 'answer': 'private reply'}]}
    monitor = pet.TurnMonitor()
    assert monitor.receive(done, 'ended') is None
    assert monitor.receive(None, 'offline') is None
    assert monitor.receive(done, 'ended') is None
    working = {'turns': [{'asked': 'question', 'started': True}]}
    assert monitor.receive(working, 'working') == ('working',)
    assert monitor.receive(None, 'offline') == ('idle',)
    assert monitor.receive(None, 'offline') is None
    assert monitor.receive(done, 'ended') == ('result', False, 'private reply')
    assert monitor.receive(done, 'ended') is None

    app = pet.CarlyPetApp(settings)
    try:
        # Drive observations directly; no scheduled poll should replace them.
        pet.GLib.source_remove(app._poll_id)
        app._poll_id = None
        check_facing(pet, app, home)
        (px, _), area = app.pointer_info()
        x = area.x + 20 if px > area.mid_x else area.right - app.pet_win.width - 20
        app.pet_win.set_position_xy(x, area.mid_y)
        app._on_observed(True, {'phase': 'thinking'})
        app._on_observed(True, done)
        start = time.monotonic()
        frames = set()
        while app.pending_result is not None and time.monotonic() - start < 3:
            pet.Gtk.main_iteration_do(False)
            frames.add(app.pet_win.frame_index)
            time.sleep(0.003)
        assert len(frames) > 1, 'movement ticks starved the running animation'
        assert app.notice_active and 'Reply ready' in app.bubble.current_text
        assert 'private reply' not in app.bubble.current_text
        app.pet_win.set_position_xy(x, area.mid_y)
        app.open_chat()
        app.chat.entry.set_text('keep this draft')
        app.chat.update_state(done, 'ended')
        assert app.chat.get_focus() == app.chat.entry
        app.set_scale(1.25)
        assert app.home == (x + 12, round(area.mid_y) + 26)
        app.chat._toggle_expanded()
        assert [w.get_text() for w in app.chat.messages_box.get_children()] == ['question', 'private reply']
        app.chat._toggle_expanded()
        app.toggle_setting('show_previews')
        app._handle_turn_event(('result', False, 'preview'))
        assert app.bubble.current_text == 'preview'
        app.toggle_setting('show_previews')
        assert not app.bubble.get_visible()
        # Finish the offline refresh before feeding a live turn.
        while app.poll_in_flight:
            pet.Gtk.main_iteration_do(True)
        app._on_observed(True, working)
        assert app.bubble.get_visible() and not app.chat.recent.get_visible()
        assert app.chat.entry.get_sensitive() and app.chat.send_btn.get_sensitive()
        assert not app.chat.voice_btn.get_sensitive()
        queued = {'phase': 'thinking', 'turns': [
            dict(working['turns'][0], steps=[{'state': 'done'}]),
            {'asked': 'first follow-up', 'started': False, 'done': False},
            {'asked': 'second follow-up', 'started': False, 'done': False},
        ]}
        app._on_observed(True, queued)
        assert '2 queued' in app.bubble.current_text and '1/1 steps done' in app.bubble.current_text
        queued['turns'][0].update(done=True, answer='do not leak this answer')
        queued['turns'][1]['started'] = True
        app._on_observed(True, queued)
        assert 'Reply ready' in app.bubble.current_text and '1 queued' in app.bubble.current_text
        assert 'do not leak' not in app.bubble.current_text
        app.toggle_setting('show_previews')
        queued['turns'][1].update(done=True, answer='first follow-up answer')
        queued['turns'][2]['started'] = True
        app._on_observed(True, queued)
        assert 'first follow-up answer' in app.bubble.current_text and app.current_working
        app.toggle_setting('show_previews')
        assert 'first follow-up answer' not in app.bubble.current_text
        app.chat._on_send_done(True, bridge.UNCONFIRMED)
        app._on_observed(True, queued)
        assert not app.chat.send_btn.get_sensitive() and app.chat.recent.get_visible()
        assert 'Check Tern' in app.chat.recent_detail.get_text()
        app.chat.entry.set_text('keep this draft!')
        assert app.chat.send_btn.get_sensitive() and not app.chat.recent.get_visible()
        app.chat.entry.set_text('keep this draft')
        app._on_observed(True, dict(queued, field='unsent in Tern'))
        assert not app.chat.send_btn.get_sensitive() and app.chat.entry.get_text() == 'keep this draft'
        app._on_observed(True, working)
        assert app.chat.send_btn.get_sensitive()
        assert app.chat.add_image_attachment(Image.new('RGB', (48, 24), 'blue'))
        assert not app.chat.send_btn.get_sensitive()
        timer = app.chat._idle_source
        assert 59_000_000 < timer.get_ready_time() - pet.GLib.get_monotonic_time() <= 60_000_000
        timer.set_ready_time(pet.GLib.get_monotonic_time() + 5_000_000)
        soon = timer.get_ready_time()
        steps = [{'state': 'done'}, {'state': 'running'}]
        working['turns'][0]['steps'] = steps
        app._on_observed(True, working)
        assert '1/2 steps done' in app.bubble.current_text
        steps[1]['state'] = 'done'
        app._on_observed(True, working)
        assert '2/2 steps done' in app.bubble.current_text and timer.get_ready_time() == soon
        assert 'question' not in app.bubble.current_text
        app.chat.entry.set_text('draft after activity')
        assert timer.get_ready_time() > soon
        app.chat._toggle_expanded()
        assert not app.bubble.get_visible() and app.chat._idle_source is None
        app.chat._toggle_expanded()
        assert app.bubble.get_visible() and app.chat._idle_source is not None
        app.chat._idle_source.set_ready_time(0)
        deadline = time.monotonic() + 1
        while app.chat.get_visible() and time.monotonic() < deadline:
            pet.Gtk.main_iteration_do(False)
        assert not app.chat.get_visible() and app.bubble.get_visible()
        assert app.chat.entry.get_text() == 'draft after activity' and len(app.chat.attachments) == 1
        app.open_chat()
        app._on_observed(True, done)
        assert app.chat.recent.get_visible() and not app.bubble.get_visible()
        assert app.chat.send_btn.get_sensitive() and len(app.chat.attachments) == 1
        app.chat.update_state({'voice': {'phase': 'listening'}}, 'voice')
        assert not app.chat.send_btn.get_sensitive()
        assert app.chat._idle_source is None
        app.hide_pet()
        assert not app.chat.messages_box.get_children()
        assert app.chat.entry.get_text() == 'draft after activity'
        assert not app.pet_win.get_visible() and not app.chat.get_visible()
        app.show_pet_from_external()
        assert app.pet_win.get_visible() and app.pet_win.pose == 'idle'
    finally:
        pet.GLib.idle_add(app.quit)
        pet.Gtk.main()
        app.worker.stop()
    print('PASS: settings, images, voice, watches, reconnect, delivery, previews, live progress and quick chat timeout')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder:
        exercise(Path(folder))
