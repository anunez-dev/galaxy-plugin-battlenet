"""Blizzard's account website, answered inside the process: redirects and cookies like the real one, no network."""
import http.client, io, json
from types import SimpleNamespace
from urllib.parse import urlsplit
import requests


class FakeBlizzard:
    def __init__(self):
        self.asked = []; self.remembered = True; self.down = False; self.valid = set(); self.tickets = {'ticket'}; self.titles = [4613486]; self.api = {}
        self.user = {'overview': {'accountId': 77, 'friends': [{'accountId': 99, 'battletag': 'Other#1111'}], 'accountDetails': {'battleTag': 'Tester#1234', 'email': 'private@example.com'}}, 'details': {}}

    def cookies(self):
        """What Galaxy's window hands over after a sign-in."""
        return [dict(name='remember', value='yes', domain='.battle.net', path='/'), dict(name='foreign', value='x', domain='example.com', path='/')]

    def install(self):
        fake = self
        def send(adapter, request, **kw): return fake.answer(request)
        requests.adapters.HTTPAdapter.send = send

    def answer(self, request):
        if self.down: raise requests.ConnectionError()
        u = urlsplit(request.url); jar = dict(p.split('=', 1) for p in request.headers.get('Cookie', '').split('; ') if '=' in p)
        self.asked.append((u.hostname, u.path)); assert 'foreign' not in jar
        if u.hostname == 'account.battle.net' and u.path.startswith('/api/'):
            name = u.path[5:]
            if jar.get('SESSION') not in self.valid: return self.reply(request, 401)
            if name in self.api: return self.reply(request, *self.api[name])
            return self.reply(request, 200, {'games-and-subs': {'gameAccounts': [{'titleId': t, 'gameAccountStatus': 'Good'} for t in self.titles]}, 'classic-games': {'classicGames': []}, **self.user}[name])
        if u.path == '/oauth2/authorization/account-settings': return self.reply(request, 302, to='https://oauth.battle.net/authorize?state=x', cookie='SESSIONID=pending; Path=/')
        ticket = u.query.rpartition('ST=')[2] in self.tickets; self.tickets = set() if ticket else self.tickets
        steps = {
('oauth.battle.net', '/authorize'): 'https://account.battle.net/callback/oauth2/code/account-settings?code=c' if ticket or self.remembered and jar.get('remember') else 'https://us.account.battle.net/login/en/?ref=x'}
        if (u.hostname, u.path) in steps: return self.reply(request, 302, to=steps[u.hostname, u.path])
        if u.path.startswith('/callback'):
            if jar.get('SESSIONID') != 'pending': return self.reply(request, 302, to='/login?error')
            self.valid = {'session-two'}; return self.reply(request, 302, to='/overview', cookie='SESSION=session-two; Domain=account.battle.net; Path=/; Secure')
        if u.path in ('/overview', '/login/en/', '/login'): return self.reply(request, 200, text='<html></html>')
        raise AssertionError('unexpected request ' + request.url)

    @staticmethod
    def reply(request, status, body=None, text=None, to=None, cookie=None):
        r = requests.Response(); r.status_code = status; r.url = request.url; r.request = request; msg = http.client.HTTPMessage()
        if to: r.headers['Location'] = to
        if cookie: msg['Set-Cookie'] = cookie
        r._content = (json.dumps(body) if text is None else text).encode(); r.raw = SimpleNamespace(_original_response=SimpleNamespace(msg=msg), close=lambda: None, release_conn=lambda: None)
        requests.cookies.extract_cookies_to_jar(r.cookies, request, r.raw); return r
