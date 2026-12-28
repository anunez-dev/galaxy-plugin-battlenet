"""Runs the plugin with Galaxy's own runner and Python, speaking its JSON-RPC protocol. No login is sent."""
import asyncio, json, os, re, sys, tempfile, urllib.error, urllib.parse, urllib.request
P = os.path.abspath(sys.argv[1]); G = r'C:\Program Files (x86)\GOG Galaxy'
async def main():
    got = asyncio.get_running_loop().create_future()
    srv = await asyncio.start_server(lambda r, w: got.set_result((r, w)), '127.0.0.1', 0, limit=2**24); port = srv.sockets[0].getsockname()[1]
    tmp = tempfile.mkdtemp(); log = os.path.join(tmp, 'p.log')
    pr = await asyncio.create_subprocess_exec(G + r'\python\python.exe', G + r'\plugin_runner.py', P + r'\plugin.py', 'tok', str(port), log, env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1', 'LOCALAPPDATA': tmp})
    r, w = await asyncio.wait_for(got, 25); n = 0
    async def call(m, **p):
        nonlocal n; n += 1; w.write(json.dumps(dict(jsonrpc='2.0', id=str(n), method=m, params=p)).encode() + b'\n')
        while True:
            d = json.loads(await asyncio.wait_for(r.readline(), 25))
            if d.get('id') == str(n): return d
    c = (await call('get_capabilities'))['result']; print('plataforma', c['platform_name'], 'funciones', len(c['features']))
    print('cache', 'error' not in await call('initialize_cache', data={}))
    a = await call('init_authentication'); print('login', a['result']['next_step'], a['result']['auth_params']['start_uri'][:75], a['result']['auth_params']['end_uri_regex'])
    print('locales', await call('import_local_games'))
    # The setup form, with made-up credentials.
    uri = a['result']['auth_params']['start_uri']
    def fill(secret):
        page = urllib.request.urlopen(uri, timeout=10).read().decode(); nonce = re.search('name="nonce" value="([^"]+)', page)[1]
        data = urllib.parse.urlencode(dict(nonce=nonce, client_id='made-up-id-123', client_secret=secret, redirect_confirmed='yes')).encode()
        try: return urllib.request.urlopen(uri + 'save', data, timeout=10).url
        except urllib.error.HTTPError as e: return e.code
    print('clave corta', await asyncio.to_thread(fill, 'x')); end = await asyncio.to_thread(fill, 'made-up-secret-456')
    b = (await call('pass_login_credentials', step='web_session', credentials={'end_uri': end}, cookies=[]))['result']
    print('siguiente', b['next_step'], b['auth_params']['start_uri'][:42], b['auth_params']['end_uri_regex'])
    saved = [open(os.path.join(d, f), encoding='utf8').read() for d, _, fs in os.walk(tmp) for f in fs if f == 'oauth.json']
    print('clave cifrada en disco', len(saved) == 1 and 'made-up' not in saved[0])
    await asyncio.sleep(4)
    print('apagado', 'error' not in await call('shutdown')); w.close()
    print('salida', await asyncio.wait_for(pr.wait(), 15))
    print('clave en el registro', 'made-up-secret' in open(log, encoding='utf8', errors='replace').read())
    print(*[l[:260].rstrip() for l in open(log, encoding='utf8', errors='replace') if any(k in l for k in ("ERROR", "WARNING", "Traceback"))], sep="\n")
asyncio.run(main())
