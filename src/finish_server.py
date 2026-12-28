"""The page where Galaxy closes the sign-in window.

Galaxy 2.1.13 crashes in Qt6WebEngineCore.dll if the window closes on Blizzard's website. So a script leaves the
website as soon as the sign-in is done and opens this small page, served only to this computer.
"""
import re

from aiohttp import web

PATH = '/battlenet-done'
PAGE = '<!DOCTYPE html><meta charset="utf-8"><title>Battle.net</title><body style="background:#15171e;color:#fff;font-family:sans-serif"><p>OK</p>'
# Runs on the login page too, where it only leaves a line in Galaxy's log. The jump does not wait for timers or
# events: the website has a script guard (Source Defense) that can hold them back. They are only used to try again.
SCRIPT = r"""(function () {
    if (window.top !== window || window.__galaxyBattlenet) return;
    window.__galaxyBattlenet = true;
    function finish() {
        if (location.hostname === 'account.battle.net' && !/^\/(oauth2|callback|login|api)(\/|$)/.test(location.pathname))
            location.replace(__URL__);
    }
    console.warn('[battlenet plugin] ' + location.hostname + location.pathname + ' ' + document.readyState);
    finish();
    window.addEventListener('load', finish);
    window.setInterval(finish, 2000);
}());"""


class FinishServer(object):
    def __init__(self):
        self._runner = None
        self.url = ''

    @property
    def end_uri_regex(self):
        return '^' + re.escape(self.url) + '$'

    @property
    def scripts(self):
        return {r'.*account\.battle\.net.*': [SCRIPT.replace('__URL__', repr(self.url))]}

    async def start(self):
        await self.stop()
        app = web.Application()
        app.router.add_get(PATH, self._page)
        self._runner = web.AppRunner(app, access_log=None, shutdown_timeout=1)
        await self._runner.setup()
        site = web.TCPSite(self._runner, '127.0.0.1', 0)
        await site.start()
        self.url = 'http://127.0.0.1:%d%s' % (self._runner.addresses[0][1], PATH)

    async def _page(self, request):
        return web.Response(text=PAGE, content_type='text/html', headers={'Cache-Control': 'no-store', 'Connection': 'close'})

    async def stop(self):
        runner, self._runner = self._runner, None
        if runner is not None:
            await runner.cleanup()
