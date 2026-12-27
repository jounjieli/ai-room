"""Offline Codex desktop fallback, hooks/list and Gateway hand-off, from the built Codex plugin.
No App, real credentials, scheduled tasks, or network. Run python -m unittest tests.test_codex_desktop.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_dcroom as d  # noqa: E402


class Desktop(unittest.TestCase):
    setUp, tearDown = d.Room.setUp, d.Room.tearDown
    plugin, run_py = d.Room.plugin, d.Room.run_py

    def exercise(self, body):
        self.assertEqual(self.run_py(self.plugin("codex"), r'''
import sys, os, json, threading, time
from pathlib import Path
from unittest.mock import patch, Mock
sys.path.insert(0, sys.argv[1])
import plugin_setup as ps, plugin_life as pl, ai_room as room, ai_room_manager as manager
pl.STATE.mkdir(parents=True)
home = pl.APP_HOME['codex']
root = home / 'plugins/cache/trial/discord-ai-room/2.0.2'
source = root / 'hooks/hooks.json'
pl.write_json(source, {})
manifest = root / '.codex-plugin/plugin.json'
pl.write_json(manifest, {'name': pl.PLUGIN_NAME, 'version': '2.0.2'})
pid = 'discord-ai-room@trial'
cwd = Path.cwd()
''' + body + '\nprint(json.dumps("ok"))'), "ok")

    def test_no_cli_in_path_requires_matching_market_id_and_actual_readback(self):
        self.exercise(r'''
pl.shutil.which = lambda name: None
pl.codex_desktop = lambda: ['wrong.exe','right.exe']
calls = []
def fake(exe, side, account, args, timeout):
    assert account == home and side == 'codex'
    calls.append([exe,*args])
    if args == ['plugin','--help']:
        return 0, 'Commands:\n  remove   Uninstall a plugin'
    if args == ['plugin','list','--marketplace','trial','--json']:
        item = dict(name=pl.PLUGIN_NAME, marketplaceName='trial', installed=True, pluginId=pid)
        other = dict(item, pluginId=pid+'-other')
        return 0, json.dumps({'installed':[item if exe=='right.exe' else other], 'available':[item]})
    assert exe == 'right.exe' and args == ['plugin','remove',pid]
    return 0, 'ok'
pl._app_run = fake
assert pl.app_cli('codex',home,[pid]) == ('right.exe','')
pl.shutil.which = lambda name:'wrong.exe'
calls.clear()
assert pl.app_cli('codex',home,[pid]) == ('right.exe','')
assert len([row for row in calls if row[0]=='wrong.exe' and '--help' in row])==1
pl.shutil.which = lambda name:None
r = pl.take_plugin_out('codex',home)
assert r['manual'] and not r['removed'] and r['failed'], r
assert calls[-1] == ['right.exe','plugin','remove',pid]
calls.clear()
assert pl.take_plugin_out('codex',home,still=lambda:False)['skipped']
assert not any('remove' in row for row in calls)
def take(*args):
    result = fake(*args)
    if args[3][1] == 'remove':
        manifest.unlink()
    return result
pl._app_run = take
r = pl.take_plugin_out('codex',home)
assert r['removed']==[pid] and not r['manual'], r
''')

    def test_ambiguous_lists_and_wrong_profiles_never_authorize_removal(self):
        self.exercise(r'''
row = dict(name=pl.PLUGIN_NAME, marketplaceName='trial', installed=True, pluginId=pid)
run_original=pl._app_run
for value in ({'available':[row]}, {'installed':[dict(row,installed=False)]},
              {'installed':[dict(row,marketplaceName='trial2')]}, [], {}, {'installed':[None]}, 'bad'):
    pl._app_run=lambda *args: (0,'  remove    docs') if '--help' in args[3] else (0,json.dumps(value))
    assert not pl.codex_cli_fits('x','home',[pid]), value
pl._app_run=run_original
with patch('subprocess.run') as run:
    run.return_value=Mock(returncode=0, stdout='{}', stderr='note')
    assert pl._app_run('x','codex',home,['plugin','list','--json'],4)==(0,'{}')
    assert run.call_args.kwargs['env']['CODEX_HOME']==str(home.resolve())
    assert run.call_args.kwargs['cwd']==str(home.resolve())
''')

    @unittest.skipUnless(sys.platform == "win32", "uses the Windows desktop package")
    def test_background_finish_can_still_discover_the_app_without_a_cli(self):
        self.exercise(r'''
import runpy
argv=pl.finish_argv('codex',0,take={'home':home, 'mark':'same'})
script=Path(argv[3])
assert script.parent != pl.HERE and script.parent.name.startswith(pl.STAND_IN)
try:
    copied=runpy.run_path(str(script))
    assert copied['HERE']==script.parent
    package=home/'package'
    binary=package/'app/resources/codex.exe'
    binary.parent.mkdir(parents=True)
    binary.write_bytes(b'test stand-in, never run')
    with patch('subprocess.run',return_value=Mock(stdout='PKG|'+str(package))) as call:
        assert copied['codex_desktop']()==[str(binary)]
        call.assert_called_once()
finally:
    assert pl.drop_stand_in(script.parent)
''')

    def test_hooks_are_project_and_source_specific(self):
        self.exercise(r'''
def hook(event, **more):
    return dict(dict(eventName=event, source='plugin', sourcePath=str(source), pluginId=pid,
                     enabled=True,currentHash='sha256:sample',trustStatus='trusted'),**more)
def check(*hooks):
    return ps.hook_states({'data':[{'cwd':str(cwd),'hooks':list(hooks),'errors':[]}]},cwd,pid,source)
assert check(hook('stop'),hook('postToolUse',trustStatus='modified'),hook('interrupt',enabled=False)) == {
    'PostToolUse':'modified','Stop':'trusted','Interrupt':'disabled'}
assert check(hook('stop',trustStatus='untrusted'))['Stop']=='untrusted'
assert check(hook('stop',pluginId=pid+'2'))['Stop']=='missing'
assert check(hook('stop',sourcePath=str(root/'old.json')))['Stop']=='unknown'
assert check(hook('stop'),hook('stop'))['Stop']=='unknown'
assert check(hook('stop',currentHash=None))['Stop']=='unknown'
assert check(hook('stop',trustStatus='unexpected'))['Stop']=='unknown'
assert ps.hook_states({'data':[{'cwd':str(home),'hooks':[]}]},cwd,pid,source) is None
assert ps.hook_states({'data':[{'cwd':str(cwd),'hooks':[],'errors':['oops']}]},cwd,pid,source) is None
''')

    def test_status_distinguishes_lookup_failure_even_with_a_recent_shared_marker(self):
        self.exercise(r'''
ps.WINDOWS=True
pl.record=lambda:{'sides':{'codex':{'root':str(root),'app_home':str(home)}}}
(pl.STATE/'hook-seen-codex.txt').write_text('wait')
pl.codex_desktop=lambda timeout:['synthetic.exe']
pl.shutil.which=lambda *a:None
ps.codex_hook_query=Mock(side_effect=TimeoutError)
out=ps.with_codex_hooks('codex',ps.answer(None,'done','',{'rows':[]}))
assert set(out['facts']['codex_hooks'].values())=={'unknown'} and len(out['facts']['rows'])==3
ps.codex_hook_query.assert_called_once()
ps.codex_hook_query=Mock(return_value={'data':[{'cwd':str(cwd),'hooks':[]}]})
out=ps.with_codex_hooks('codex',ps.answer(None,'done','',{'finished':True}))
assert set(out['facts']['codex_hooks'].values())=={'missing'} and out['say']==''
assert len(out['facts']['codex_hook_rows'])==3 and 'Stop' in out['facts']['codex_hook_rows'][1][0]
ps.with_codex_hooks('claude',ps.answer(None,'done',''))
ps.codex_hook_query.assert_called_once()
''')

    def test_hooks_are_read_where_the_app_loads_them_from_after_a_version_swap(self):
        """The app replaced the plugin with another version; its new hooks have not run yet, so the
        plugins' record still names the old folder. The hooks are read from the file the app's own
        answer names (one file, this plugin's, in the plugin cache); their trust is the app's own."""
        self.exercise(r'''
import shutil
ps.WINDOWS=True
pl.record=lambda:{'sides':{'codex':{'root':str(root),'app_home':str(home)}}}
pl.codex_desktop=lambda timeout:['synthetic.exe']
pl.shutil.which=lambda *a:None
new_root = home / 'plugins/cache/trial/discord-ai-room/2.1.0'
new = new_root / 'hooks/hooks.json'
pl.write_json(new, {})
proj = home.parent / 'proj with space'   # in the test's own temp folder, never the repository
proj.mkdir()
EVENTS = ('postToolUse', 'stop', 'interrupt')
def rows(src, trust='modified', enabled=True, events=EVENTS):
    return [dict(eventName=e, source='plugin', sourcePath=str(src), pluginId=pid, enabled=enabled,
                 currentHash='sha256:sample', trustStatus=trust) for e in events]
def app(by_folder):
    """codex_hook_query answering from {folder: hooks}; the calls it got are app.calls."""
    calls = []
    def ask(exe, h, folder, left):
        calls.append(Path(folder))
        return {'data': [{'cwd': str(folder), 'hooks': by_folder[Path(folder)], 'errors': []}]}
    ps.codex_hook_query = ask
    return calls
def look(given=True):
    out = ps.with_codex_hooks('codex', ps.answer(None, 'done', '', {'rows': []}), str(proj) if given else None)['facts']
    return out['codex_hooks'], out['codex_hooks_enabled'], out['codex_hooks_trust'], out['codex_hooks_project']['why']
def same(d, word):
    return set(d.values()) == {word} and len(d) == 3

# both versions are there, the record names the old one, the app lists the new one's hooks
app({proj: rows(new)})
states, enabled, trust, why = look()
assert same(states, 'modified') and same(enabled, 'yes') and same(trust, 'modified') and why == '', (states, why)
# before the fix this very answer read as unknown: the rows were compared with the old folder's file
assert same(ps.hook_states({'data': [{'cwd': str(proj), 'hooks': rows(new), 'errors': []}]}, proj, pid, source), 'unknown')
app({proj: rows(new, 'untrusted')}); assert same(look()[0], 'untrusted')
app({proj: rows(new, 'trusted')}); assert same(look()[0], 'trusted')   # the app's own word for these rows

# the old folder is gone (the app deleted it): the same, where it used to stop at "hooks.json is not there"
shutil.rmtree(root)
app({proj: rows(new)})
states, enabled, trust, why = look()
assert same(states, 'modified') and same(enabled, 'yes') and why == '', (states, why)

# the project switched the plugin's hooks off (it lists none): "enabled" stays the project's own
# answer; the trust is read where Codex keeps it for every project, from the new folder's rows
calls = app({proj: [], home: rows(new, 'modified')})
states, enabled, trust, why = look()
assert same(enabled, 'missing') and same(trust, 'modified') and why == '' and calls == [proj, home], (enabled, trust, why, calls)
calls = app({proj: [], home: rows(new, 'trusted')})
states, enabled, trust, why = look()
assert same(enabled, 'missing') and same(trust, 'trusted') and same(states, 'missing'), (states, enabled, trust)
# listed nowhere and the recorded folder is not there: unknown, with the cause, as it always was
app({proj: [], home: []})
states, enabled, trust, why = look()
assert same(states, 'unknown') and same(enabled, 'unknown') and 'is not there' in why, (states, why)
app({Path.cwd(): []})
states, enabled, trust, why = look(given=False)
assert same(states, 'unknown') and 'is not there' in why, (states, why)

# the rows name more than one file (the old folder's and the new one's): nothing is said
pl.write_json(source, {})
app({proj: rows(source, 'trusted', events=EVENTS[:1]) + rows(new, 'trusted', events=EVENTS[1:])})
states, enabled, trust, why = look()
assert same(states, 'unknown') and same(trust, 'unknown') and 'more than one place' in why, (states, why)
app({proj: rows(source, 'trusted') + rows(new, 'modified')})
states, enabled, trust, why = look()
assert same(states, 'unknown') and 'more than one place' in why, (states, why)
# a row that does not say its file; a file outside the plugin cache; another plugin's folder in the
# cache; another market's; a file that is not there; not hooks/hooks.json: nothing is said
elsewhere = home.parent / 'elsewhere/hooks/hooks.json'
pl.write_json(elsewhere, {})
other_name = home / 'plugins/cache/trial/another-plugin/2.1.0/hooks/hooks.json'
other_market = home / 'plugins/cache/other-market/discord-ai-room/2.1.0/hooks/hooks.json'
not_hooks = new_root / 'hooks/other.json'
for f in (other_name, other_market, not_hooks):
    pl.write_json(f, {})
absent = home / 'plugins/cache/trial/discord-ai-room/3.0.0/hooks/hooks.json'
for src in (elsewhere, other_name, other_market, not_hooks, absent):
    app({proj: rows(src, 'trusted')})
    states, enabled, trust, why = look()
    assert same(states, 'unknown') and same(enabled, 'unknown') and 'not this plugin' in why, (str(src), states, why)
bad = rows(new, 'trusted'); bad[1]['sourcePath'] = None
app({proj: bad})
states, enabled, trust, why = look()
assert same(states, 'unknown') and 'without the file' in why, (states, why)
# the home's answer (asked for the trust) names more than one file: the trust stays unknown, with the cause
app({proj: [], home: rows(source, 'trusted', events=EVENTS[:1]) + rows(new, 'trusted', events=EVENTS[1:])})
states, enabled, trust, why = look()
assert same(enabled, 'missing') and same(trust, 'unknown') and 'more than one place' in why, (enabled, trust, why)

# nothing swapped: the record's folder is the one the app lists, read as it always was
shutil.rmtree(new_root)
app({proj: rows(source, 'trusted')})
states, enabled, trust, why = look()
assert same(states, 'trusted') and why == '', (states, why)
one = rows(source, 'trusted'); one[2]['enabled'] = False; one[0]['trustStatus'] = 'modified'
app({proj: one})
assert look()[0] == {'PostToolUse': 'modified', 'Stop': 'trusted', 'Interrupt': 'disabled'}
''')

    def test_stdio_sequence_ignores_notifications_and_reaps_timeout(self):
        self.exercise(r'''
import io,queue
class Input(io.BytesIO):
    def close(self):
        self.sent = [json.loads(x) for x in self.getvalue().splitlines()]
p=Mock(stdin=Input(),stdout=io.BytesIO(b'{"method":"hello"}\n{"id":1,"result":{}}\n{"id":2,"result":{"data":[]}}\n'))
with patch('subprocess.Popen',return_value=p) as spawn:
    assert ps.codex_hook_query('synthetic.exe',home,cwd,2)=={'data':[]}
    assert [i['method'] for i in p.stdin.sent]==['initialize','initialized','hooks/list']
    assert p.stdin.sent[-1]['params']=={'cwds':[str(cwd)]}
    assert spawn.call_args.kwargs['env']['CODEX_HOME']==str(home.resolve())
    assert spawn.call_args.kwargs['cwd']==cwd
    p.kill.assert_not_called()
p=Mock(stdin=Input(),stdout=io.BytesIO(b''))
p.wait.side_effect=[ps.subprocess.TimeoutExpired('probe',1),0]
with patch('subprocess.Popen',return_value=p):
    try: ps.codex_hook_query('synthetic.exe',home,cwd,0)
    except TimeoutError: pass
    else: raise AssertionError('probe did not time out')
    p.kill.assert_called_once()
''')

    @unittest.skipUnless(sys.platform == "win32", "uses the same Windows file locks as the programs")
    def test_gateway_handoff_both_ways_with_the_real_lock(self):
        self.exercise(r'''
manager.SIDE='codex'
manager.why_end=lambda:''
room.token_for=lambda side:'mock'
stop=threading.Event()
events=[]
chosen=threading.Event()
release=threading.Event()
original=room._presence_session
class Socket:
    def __init__(self): self.sock=Mock(); self.sent=False
    def recv(self):
        if not self.sent: return {'op':10,'d':{'heartbeat_interval':43000}}
        if len(events)==1:
            pl.write_json(room.CONFIG, {'manage_roles':'codex'})
            chosen.set()
            assert release.wait(4)
        else: stop.set()
    def send(self,data):
        self.sent=True
        events.append(('open',data['d']['intents']))
    def close(self):
        events.append('close')
room._presence_session=lambda *a,**k:original(*a,**k,connect=Socket)
pl.write_json(room.CONFIG,{})
def start(): room._codex_presence(stop,'test',lambda line:None)
worker=threading.Thread(target=start)
worker.start()
assert chosen.wait(3)
def helper(*a):
    assert events==[('open',0),'close'],events
    events.append('manager')
    pl.write_json(room.CONFIG,{})
    start()
    assert events[-1]=='manager'
manager._gateway_session=helper
timer=threading.Timer(0.3,release.set)
timer.start()
manager.session('mock',{},'123')
worker.join(4)
assert not worker.is_alive() and events==[('open',0),'close','manager'],events
start()
assert events==[('open',0),'close','manager',('open',0),'close'],events
assert not pl.lock_in_use('gateway-codex.lock')
''')

    def test_invite_permission_is_chosen_before_registration(self):
        self.exercise(r'''
from urllib.parse import parse_qs,urlparse
ps.load_progress=lambda side:{'flow':'first'}
ps.room_guild=lambda *a:'100000000000000001'
ps.load_result=lambda *a:{'app_id':'140000000000000001','bot_id':'140000000000000001'}
ps.check_step4=lambda *a:{'state':'done'}
guide=(Path(sys.argv[1]).parent/'skills/dcroom-setup/SKILL.md').read_text('utf8')
assert guide.index('邀請之前') < guide.index('facts.invite_url')
for request in [False,True]:
    facts,first=ps.step5_ready('codex',request)
    bits=int(parse_qs(urlparse(facts['invite_url']).query)['permissions'][0])
    assert bool(bits & ps.BIT['manage_roles']) == request
''')
