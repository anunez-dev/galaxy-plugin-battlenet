"""Regression tests. Nothing here contacts Blizzard or uses an account.  py -X utf8 -W ignore tests/test_regressions.py"""
import asyncio, json, os, sys, tempfile, threading, time, unittest
from pathlib import Path
from unittest import mock

SRC = Path(__file__).resolve().parent.parent / 'src'
sys.path[:0] = [str(SRC), str(SRC / 'modules')]
import requests
import plugin as plugin_module, local_client_base, parsers, product_db_pb2, definitions
from definitions import Blizzard, WebsiteAuthData
from galaxy.api.errors import AuthenticationRequired
from galaxy.api.types import LicenseType

ACCOUNT = 'https://account.battle.net/api/'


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
        p = mock.patch('plugin.read_oauth_config', return_value=None); p.start(); self.addCleanup(p.stop)
        self.p = plugin_module.BNetPlugin(mock.Mock(), mock.Mock(), 'x')
        self.sent = []
        self.p.update_local_game_status = lambda g: self.sent.append((g.game_id, g.local_game_state.value))
        self.p.store_credentials = self.p.push_cache = self.p.update_game_time = self.p.add_game = mock.Mock()

    def write_db(self, *extra): (self.tmp / 'product.db').write_bytes(product_db(('bna', self.tmp), ('diablo3', self.game), *extra))
    def write_config(self, **extra):
        (self.tmp / 'bnet.config').write_text(json.dumps({'Client': {'Language': 'esMX'}, 'Services': {'LastLoginRegion': 'US'}, 'Games': {'battle_net': {}, 'diablo3': {'ServerUid': 'diablo3', 'LastPlayed': '1700000000'}}, **extra}))

    def sign_in(self, handler):
        a = self.p.authentication_client; a.region = 'us'; a.auth_data = WebsiteAuthData(requests.cookies.RequestsCookieJar(), 't', 'us')
        a.user_details = {'id': 1, 'battletag': 'Tester#1'}; a.session = mock.Mock(cookies=a.auth_data.cookie_jar, headers={}); self.asked = []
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
