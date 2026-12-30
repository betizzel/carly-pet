"""Exercise the real plugin against disposable Tern state, without a model."""
import json
import os
from pathlib import Path
import select
import shutil
import subprocess
import tempfile


PLUGIN = Path(__file__).resolve().parents[1] / 'plugin'


def exercise(tern, home):
    sock = str(home / 'control.sock')
    env = dict(HOME=str(home), CFFIXED_USER_HOME=str(home), PATH=os.defpath,
               TERN_CONFIG_DIR=str(home / 'config'), TERN_DAEMON_SOCKET=str(home / 'daemon.sock'),
               XDG_STATE_HOME=str(home / 'state'), STENCIL_LOG_DIR=str(home / 'logs'))
    server = subprocess.Popen([tern, 'serve', '--control', sock, '--out', str(home)],
                              env=env, cwd=home, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

    def ctl(action):
        raw = subprocess.check_output([tern, 'ctl', '--control', sock, action],
                                      env=env, cwd=home, timeout=8)
        reply = json.loads(raw)
        assert reply['ok'], reply
        return reply

    def state():
        return ctl('state')['carly']

    def lua(code):
        ctl('carly lua ' + json.dumps(code))
        result = state()['last_tool']
        assert not result['error'], result

    try:
        assert select.select([server.stdout], [], [], 8)[0] and server.stdout.readline() and Path(sock).exists()
        ctl('plugins load ' + json.dumps(str(PLUGIN)))
        ctl('carly context')
        assert 'carly-pet' in state()['last_tool']['text']
        lua('return await(plugins["carly-pet"].start({prompt="Test",cwd="/tmp",how="tab"}))')
        agent, = ctl('agents list')['agents']
        pane = agent['pane']
        lua(f'return await(plugins["carly-pet"].watch({pane}))')
        watch, = [t for t in state()['tasks'] if t.get('on') == 'agent_finished']
        assert watch['pane'] == pane and not watch['paused']
        lua('return cx.agents:start({prompt="Other",cwd="/tmp",how="tab"})')
        other, = [a['pane'] for a in ctl('agents list')['agents'] if a['pane'] != pane]
        lua(f'cx.agents:stop({other}); return true')
        ctl('wait 300')
        assert not any(t['kind'] == 'alert' for t in state()['turns'])
        lua(f'cx.agents:stop({pane}); return true')
        ctl('wait 300')
        result = state()
        alert, = [t for t in result['turns'] if t['kind'] == 'alert']
        assert f'Agent #{pane} closed before a result was confirmed' in alert['answer']
        assert next(t for t in result['tasks'] if t.get('id') == watch['id'])['paused']
        print('PASS: duplicate watch, unrelated closure, one-shot close alert')
    finally:
        server.terminate()
        server.wait(timeout=5)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder:
        exercise(shutil.which('tern') or '/Applications/Tern.app/Contents/MacOS/tern', Path(folder))
