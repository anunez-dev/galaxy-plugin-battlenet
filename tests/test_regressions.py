"""Regression tests. Nothing here contacts Blizzard or uses an account.  py -X utf8 -W ignore tests/test_regressions.py"""
import asyncio, json, os, sys, tempfile, threading, time, unittest
from pathlib import Path
from unittest import mock

SRC = Path(__file__).resolve().parent.parent / 'src'
sys.path[:0] = [str(SRC), str(SRC / 'modules')]
import requests
import plugin as plugin_module, local_client_base, parsers, product_db_pb2, definitions
from definitions import Blizzard
from fake_blizzard import FakeBlizzard
from http_client import find_user
from galaxy.api.errors import InvalidCredentials, NetworkError
from galaxy.api.types import LicenseType, NextStep

END_URI = 'https://oauth.battle.net/authorize?state=x&ST=ticket'


def response(status=200, body=None, text=None):
    r = requests.Response(); r.status_code = status; r._content = (text if text is not None else json.dumps(body)).encode(); return r


def product_db(*products):
    db = product_db_pb2.ProductDb()
    for code, path in products:
        p = db.product_installs.add(); p.uid = p.product_code = code; p.settings.install_path = str(path)
        s = p.cached_product_state.base_product_state; s.installed = s.playable = True; s.current_version_str = '1'
        if code == 'bna': p.settings.play_region = 'us'
    return db.SerializeToString()


class Base(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = Path(tempfile.mkdtemp()); self.game = self.tmp / 'Diablo III'; self.game.mkdir(); (self.game / 'Diablo III.exe').write_bytes(b'x' * 10)
        C = local_client_base.BaseLocalClient
        for name, value in (('PRODUCT_DB_PATH', self.tmp / 'product.db'), ('AGGREGATE_PATH', self.tmp / 'aggregate.json'), ('CONFIG_PATH', self.tmp / 'bnet.config')):
            p = mock.patch.object(C, name, value); p.start(); self.addCleanup(p.stop)
        for target in ('subprocess.Popen', 'webbrowser.open', 'os.startfile'):
            p = mock.patch(target); p.start(); self.addCleanup(p.stop)
        self.p = plugin_module.BNetPlugin(mock.Mock(), mock.Mock(), 'x')
        self.sent = []
        self.p.update_local_game_status = lambda g: self.sent.append((g.game_id, g.local_game_state.value))
        self.p.store_credentials = self.p.push_cache = self.p.update_game_time = self.p.add_game = mock.Mock()

    def write_db(self, *extra): (self.tmp / 'product.db').write_bytes(product_db(('bna', self.tmp), ('diablo3', self.game), *extra))
    def write_config(self, **extra):
        (self.tmp / 'bnet.config').write_text(json.dumps({'Client': {'Language': 'esMX'}, 'Services': {'LastLoginRegion': 'US'}, 'Games': {'battle_net': {}, 'diablo3': {'ServerUid': 'diablo3', 'LastPlayed': '1700000000'}}, **extra}))

    def sign_in(self, handler):
        a = self.p.authentication_client; a.region = 'us'
        a.user_details = {'id': 1, 'battletag': 'Tester#1'}; a.session = mock.Mock(cookies=requests.cookies.RequestsCookieJar(), headers={}); self.asked = []
        def request(**kw): self.asked.append(kw['url']); return handler(kw['url'])
        a.session.request = request; self.renew = mock.patch.object(a, 'refresh_account_website_session', return_value=False).start(); self.addCleanup(mock.patch.stopall)

    async def owned(self): return {g.game_id: g.license_info.license_type for g in await self.p.get_owned_games()}

    @staticmethod
    def account(*titles):
        return lambda url: response(body={'gameAccounts': [{'titleId': t, 'gameAccountStatus': 'Good'} for t in titles]} if 'games-and-subs' in url else {'classicGames': []})


class Library(Base):
    async def test_paid_games_are_not_given_for_free(self):
        self.sign_in(self.account()); g = await self.owned()
        self.assertEqual(sorted(set(g) & {'w1', 'w1r', 'w2be', 'w2r', 'auks', 'coop', 'spot', 'odin'}), [])
        self.assertTrue({'s1', 's2', 'hs_beta', 'heroes'} <= set(g))
    async def test_purchases_are_listed(self):
        self.sign_in(self.account(5714258, 1329875278)); g = await self.owned()
        self.assertEqual((g.get('w1r'), g.get('odin')), (LicenseType.SinglePurchase,) * 2)
    async def test_title_number_missing_from_the_table(self):
        self.sign_in(self.account(int.from_bytes(b'AUKS', 'big'))); self.assertEqual((await self.owned()).get('auks'), LicenseType.SinglePurchase)
    async def test_unknown_title_is_skipped(self):
        self.sign_in(self.account(12, 'x', 1146311730)); self.assertIn('s1', await self.owned())
    async def test_refused_account_page(self):
        self.sign_in(lambda url: response(403, {})); self.assertIn('s1', await self.owned())
    async def test_login_page_instead_of_data(self):
        self.sign_in(lambda url: response(text='<html>login</html>')); self.assertIn('s1', await self.owned()); self.assertTrue(self.renew.called)
    async def test_unexpected_answers(self):
        for body in ({}, [], None, {'gameAccounts': None, 'classicGames': None}):
            with self.subTest(body=body): self.sign_in(lambda url: response(body=body)); self.assertIn('s1', await self.owned())
    async def test_redirect_loop(self):
        def loop(url): raise requests.TooManyRedirects()
        self.sign_in(loop); self.assertIn('s1', await self.owned())
    async def test_failure_keeps_the_saved_library(self):
        self.sign_in(self.account(4613486)); await self.owned(); self.p.authentication_client.session.request = lambda **k: response(403, {})
        self.assertEqual((await self.owned()).get('fenris'), LicenseType.SinglePurchase)
    async def test_installed_game_missing_from_the_account(self):
        d = self.tmp / 'cod'; d.mkdir(); (d / 'cod.exe').write_bytes(b''); self.write_db(('auks', d)); self.write_config(Games={'auks': {'ServerUid': 'auks'}})
        self.sign_in(self.account()); self.assertEqual((await self.owned()).get('auks'), LicenseType.Unknown)
    async def test_expired_page_is_renewed(self):
        state = {'ok': False}
        self.sign_in(lambda url: self.account(4613486)(url) if state['ok'] else response(401, {})); self.renew.side_effect = lambda: state.update(ok=True) or True
        self.assertIn('fenris', await self.owned())


class Local(Base):
    def client(self): return self.p.local_client
    async def test_installed(self):
        self.write_db(); self.write_config(); await self.client().refresh_local_games()
        self.assertEqual([(g.game_id, g.local_game_state.value) for g in await self.p.get_local_games()], [('diablo3', 1)])
    async def test_config_without_language_or_region(self):
        for extra in ({'abc': {'Client': {}}}, {'abc': {'Services': {}}}, {'abc': 'text'}, {'abc': {'Client': None, 'Services': None}}):
            with self.subTest(extra=extra):
                self.write_db(); self.write_config(**extra); await self.client().refresh_local_games(); self.assertIn('diablo3', self.client().get_installed_games())
    async def test_region_without_config(self):
        self.write_db()
        with mock.patch('region_helper.requests.get', side_effect=requests.ConnectionError): self.assertEqual(self.p.authentication_client.region, 'us')
    async def watch(self, first, then, wait):
        with mock.patch.object(local_client_base, 'FileWatcher', lambda path, event, interval, **k: real(path, event, interval / 20, **k)):
            first(); t = asyncio.create_task(self.client().register_local_data_watcher()); await asyncio.sleep(.5); then()
            end = time.time() + wait
            while time.time() < end and not self.sent: await asyncio.sleep(.05)
            t.cancel()
        return self.sent
    async def test_battlenet_started_for_the_first_time_later(self):
        self.assertEqual(await self.watch(lambda: None, lambda: (self.write_db(), self.write_config()), 3), [('diablo3', 1)])
    async def test_config_read_while_it_is_being_written(self):
        real_load = local_client_base.load_config; n = []
        def load(path): n.append(1); return json.loads('{"Cli') if len(n) == 1 else real_load(path)
        with mock.patch.object(local_client_base, 'load_config', load): r = await self.watch(lambda: (self.write_db(), self.write_config()), lambda: None, 4)
        self.assertEqual(r, [('diablo3', 1)])
    async def test_no_process_scan_without_wow(self):
        with mock.patch('process.psutil.process_iter', return_value=[]) as it: await self.p._poll_classic_processes(); await self.p._poll_forever_processes()
        self.assertEqual(it.call_count, 0)
    async def test_size(self):
        self.write_db(); self.write_config(); await self.client().refresh_local_games()
        self.assertEqual(await self.p.get_local_size('diablo3', None), 10); self.assertIsNone(await self.p.get_local_size('s2', None))
        with mock.patch('osutils.os.stat', side_effect=FileNotFoundError): self.assertEqual(await self.p.get_local_size('diablo3', None), 0)
    async def test_closing_galaxy_during_a_game(self):
        self.write_db(); self.write_config(); await self.client().refresh_local_games(); g = self.client().get_installed_games()['diablo3']
        with mock.patch.object(type(g), 'is_running', lambda s: not stop), mock.patch('process.psutil.process_iter', return_value=[]):
            stop = []; t = asyncio.create_task(self.p._notify_about_game_stop(g, 0)); await asyncio.sleep(.4); t.cancel(); await asyncio.wait([t]); await asyncio.sleep(.1)
            busy = [x for x in threading.enumerate() if 'wait_until_game_stops' in ''.join(f.f_code.co_name for f in frames(x))]; stop.append(1)
        self.assertEqual(busy, [])
    async def test_game_not_started_directly_by_battlenet(self):
        self.write_db(); self.write_config(); await self.client().refresh_local_games(); g = self.client().get_installed_games()['diablo3']
        proc = mock.Mock(); proc.exe.return_value = str(self.game / 'Diablo III.exe').upper(); proc.name.return_value = 'Diablo III.exe'; launcher = mock.MagicMock(); launcher.children.return_value = []
        self.client()._process = launcher
        with mock.patch('process.psutil.process_iter', return_value=[proc]): self.assertTrue(self.client()._check_for_game_process(g))


class Login(Base):
    async def asyncSetUp(self):
        await super().asyncSetUp(); p = mock.patch.object(requests.adapters.HTTPAdapter, 'send'); p.start(); self.addCleanup(p.stop)
        self.site = FakeBlizzard(); self.site.install(); self.stored = []; self.p.store_credentials = lambda c: self.stored.append(json.loads(json.dumps(c))); self.p.authentication_client.region = 'us'
    async def sign_in_window(self):
        await self.p.authenticate(); return await self.p.pass_login_credentials('web_session', {'end_uri': END_URI}, self.site.cookies())
    async def test_first_time_opens_the_login_page(self):
        s = await self.p.authenticate(); self.assertIsInstance(s, NextStep); self.assertEqual(s.auth_params['start_uri'], 'https://us.account.battle.net/login/en/?ref=x'); self.assertIsNone(s.js)
    async def test_window_never_reaches_the_account_website(self):
        import re
        s = await self.p.authenticate(); end = s.auth_params['end_uri_regex']
        for uri, closes in ((s.auth_params['start_uri'], 0), ('https://us.account.battle.net/login/en/?ref=https://oauth.battle.net/authorize', 0), ('https://us.account.battle.net/login/signin/google', 0), (END_URI, 1)):
            with self.subTest(uri=uri): self.assertEqual(bool(re.fullmatch(end, uri)), bool(closes))
    async def test_first_time_without_internet(self):
        self.site.down = True
        with self.assertRaises(NetworkError): await self.p.authenticate()
    async def test_window_already_used_the_ticket(self):
        self.site.tickets = set(); self.assertEqual((await self.sign_in_window()).user_id, '77')
    async def test_old_cookies_of_the_window(self):
        self.site.remembered = False; await self.p.authenticate()
        old = [dict(name='SESSIONID', value='old', domain='account.battle.net', path='/')]
        user = await self.p.pass_login_credentials('web_session', {'end_uri': END_URI}, self.site.cookies() + old); self.assertEqual(user.user_id, '77')
    async def test_not_remembered(self):
        self.site.remembered = False; self.assertEqual((await self.sign_in_window()).user_id, '77'); self.assertIn('fenris', await self.owned())
    async def test_sign_in(self):
        a = await self.sign_in_window(); self.assertEqual((a.user_id, a.user_name), ('77', 'Tester#1234')); self.assertIn('fenris', await self.owned())
        self.assertEqual(self.stored[-1]['user'], {'id': '77', 'battletag': 'Tester#1234'}); self.assertNotIn('private', json.dumps(self.stored)); self.assertNotIn('foreign', json.dumps(self.stored))
    async def test_name_unavailable(self):
        self.site.api = {'overview': (403, {}), 'details': (200, None, '<html>')}; a = await self.sign_in_window(); self.assertEqual(a.user_name, 'Battle.net')
    async def test_window_without_a_session(self):
        self.site.tickets = set(); self.site.remembered = False
        with self.assertRaises(InvalidCredentials): await self.sign_in_window()
        self.assertEqual(self.stored, []); self.site.tickets = {'ticket'}; self.assertEqual((await self.sign_in_window()).user_id, '77')
    async def restart(self):
        await self.sign_in_window(); saved = self.stored[-1]; cache = dict(self.p.persistent_cache); await self.owned(); cache = dict(self.p.persistent_cache)
        self.p = plugin_module.BNetPlugin(mock.Mock(), mock.Mock(), 'x'); self.p.store_credentials = lambda c: self.stored.append(c); self.p.push_cache = mock.Mock(); self.p.authentication_client.region = 'us'
        self.p.persistent_cache.update(cache); return saved
    async def test_restart(self):
        saved = await self.restart(); a = await self.p.authenticate(saved); self.assertEqual(a.user_name, 'Tester#1234'); self.assertIn('fenris', await self.owned())
    async def test_restart_with_an_expired_session(self):
        saved = await self.restart(); self.site.valid = set(); self.site.titles = [4613486, 5198665]; await self.p.authenticate(saved)
        self.assertIn('osi', await self.owned()); self.assertEqual([c['value'] for c in self.stored[-1]['cookies'] if c['name'] == 'SESSION'], ['session-two'])
    async def test_restart_when_blizzard_wants_the_password(self):
        saved = await self.restart(); self.site.valid = set(); self.site.remembered = False; await self.p.authenticate(saved); self.assertIn('fenris', await self.owned())
    async def test_restart_without_internet(self):
        saved = await self.restart(); self.site.down = True; await self.p.authenticate(saved); self.assertIn('fenris', await self.owned())
    async def test_no_saved_games_and_no_session(self):
        saved = await self.restart(); self.p.persistent_cache.clear(); self.site.valid = set(); self.site.remembered = False
        with self.assertRaises(InvalidCredentials): await self.p.authenticate(saved)
    async def test_redirect_to_a_foreign_host(self):
        await self.sign_in_window(); self.site.valid = set(); real_reply = self.site.reply
        self.site.reply = lambda request, status, *a, **k: real_reply(request, status, *a, **({**k, 'to': 'https://evil.example/'} if k.get('to') else k)); await self.owned()
        self.assertNotIn('evil.example', [h for h, _ in self.site.asked])
    def test_find_user(self):
        self.assertEqual(find_user({'a': [{'battleTag': 'Ñandú#12345'}], 'accountId': 5, 'x': 'a@b.c'}), {'id': '5', 'battletag': 'Ñandú#12345'}); self.assertEqual(find_user(None), {})


class Privacy(Base):
    async def test_battletag_is_not_sent_to_a_third_party(self):
        self.sign_in(self.account())
        with mock.patch.object(self.p.backend_client, 'get_ow_player_data', return_value=None) as s: await self.p.get_game_time('prometheus', None)
        self.assertFalse(s.called)


def frames(thread):
    f = sys._current_frames().get(thread.ident)
    while f: yield f; f = f.f_back


real = local_client_base.FileWatcher
if __name__ == '__main__': unittest.main()
