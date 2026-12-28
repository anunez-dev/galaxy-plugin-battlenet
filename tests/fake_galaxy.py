"""Runs the plugin with Galaxy's own runner and Python against fake_blizzard.py. No account and no network.  py -X utf8 tests/fake_galaxy.py [folder]"""
import asyncio, json, os, sys, tempfile
from pathlib import Path
T = Path(__file__).resolve().parent; P = Path(sys.argv[1] if len(sys.argv) > 1 else T.parent / 'src').resolve(); G = r'C:\Program Files (x86)\GOG Galaxy'
sys.path[:0] = [str(P / 'modules')]


async def run(tmp, stored, use):
    got = asyncio.get_running_loop().create_future(); log = tmp / f'{len(list(tmp.iterdir()))}.log'
    srv = await asyncio.start_server(lambda r, w: got.set_result((r, w)), '127.0.0.1', 0, limit=2**24)
    pr = await asyncio.create_subprocess_exec(G + r'\python\python.exe', G + r'\plugin_runner.py', str(tmp / 'plugin.py'), 'tok', str(srv.sockets[0].getsockname()[1]), str(log), env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'})
    r, w = await asyncio.wait_for(got, 25); n = 0; notes = []
    async def call(m, **p):
        nonlocal n; n += 1; w.write(json.dumps(dict(jsonrpc='2.0', id=str(n), method=m, params=p)).encode() + b'\n')
        while True:
            d = json.loads(await asyncio.wait_for(r.readline(), 25))
            if 'method' in d: notes.append(d)
            if d.get('id') == str(n): return d.get('result', d.get('error'))
    c = await call('get_capabilities'); print('plataforma', c['platform_name'], 'funciones', len(c['features'])); await call('initialize_cache', data={})
    await use(call, await (call('init_authentication', stored_credentials=stored) if stored else call('init_authentication')))
    await asyncio.sleep(3); print('apagado', await call('shutdown')); w.close(); print('salida', await asyncio.wait_for(pr.wait(), 15))
    text = log.read_text(encoding='utf8', errors='replace'); print('datos privados en el registro', [s for s in ('private@example.com', 'SESSION', 'session-', 'remember', 'ST=', 'code=') if s in text])
    print(*[l[:220] for l in text.splitlines() if any(k in l for k in ('ERROR', 'WARNING', 'Traceback')) and 'config file not found' not in l], sep='\n')
    return [x['params'] for x in notes if x['method'] == 'store_credentials']


async def main():
    from fake_blizzard import FakeBlizzard
    tmp = Path(tempfile.mkdtemp())
    (tmp / 'plugin.py').write_text(f'import sys\nsys.path[:0] = [{str(P)!r}, {str(P / "modules")!r}, {str(T)!r}]\nimport importlib.util as u\ns = u.spec_from_file_location("bnet", {str(P / "plugin.py")!r}); m = u.module_from_spec(s); s.loader.exec_module(m)\n'
                                   'from fake_blizzard import FakeBlizzard\nFakeBlizzard().install()\nmain = m.main\nif __name__ == "__main__": main()\n', encoding='utf-8')
    async def first(call, a):
        print('login', a['next_step'], a['auth_params']['start_uri']); end = 'https://oauth.battle.net/authorize?state=x&ST=ticket'
        print('usuario', await call('pass_login_credentials', step='web_session', credentials={'end_uri': end}, cookies=FakeBlizzard().cookies()))
        print('juegos', [g['game_id'] for g in (await call('import_owned_games'))['owned_games']]); print('locales', await call('import_local_games'))
    async def second(call, a): print('usuario', a); print('fenris', 'fenris' in [g['game_id'] for g in (await call('import_owned_games'))['owned_games']])
    saved = await run(tmp, None, first); print('--- reinicio con la sesion guardada'); await run(tmp, saved[-1], second)
if __name__ == '__main__': asyncio.run(main())
