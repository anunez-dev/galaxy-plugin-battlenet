"""Sign-in through Blizzard's own account website; no API client is needed.

Only the website's cookies, the BattleTag and the account number are kept.
"""
import asyncio
import logging
import re
from typing import Any, Dict, Optional
from urllib.parse import urljoin, urlsplit

import requests
import requests.cookies

from galaxy.api.errors import BackendTimeout, InvalidCredentials, NetworkError, UnknownBackendResponse
from galaxy.api.types import Authentication, NextStep

from consts import FIREFOX_AGENT
from region_helper import guess_region

log = logging.getLogger(__name__)

ACCOUNT_URL = 'https://account.battle.net'
LOGIN_URL = ACCOUNT_URL + '/oauth2/authorization/account-settings'
# The login page goes here once the password is accepted; the account website would come next. The window must not get
# that far: the website is isolated (Cross-Origin-Opener-Policy), so Galaxy 2.1.13 runs no scripts there and crashes in
# Qt6WebEngineCore.dll when it closes the window. The plugin takes the remaining steps itself.
END_URI_REGEX = r'^https://oauth\.battle\.net/.*'
# Any page of the account website, except the steps of the sign-in itself.
SIGNED_IN_REGEX = r'^https://account\.battle\.net/(?!oauth2|callback|login|api)'
# Blizzard sends the sign-in to the region of the account, which can differ from the region of the games.
LOGIN_HOSTS = frozenset(['account.battle.net', 'oauth.battle.net'] + [
    host for region in ('eu', 'us', 'kr', 'tw') for host in (f'{region}.account.battle.net', f'{region}.battle.net')])
BATTLETAG = re.compile(r'[^\s#@]{2,32}#\d{3,10}')


def find_user(data: Any) -> Dict[str, str]:
    """BattleTag and account number, wherever the answer has them. Nothing else is taken from it."""
    user: Dict[str, str] = {}
    queue = [data]
    for item in queue:  # The outermost values come first: they are the ones of the account.
        if isinstance(item, list):
            queue.extend(item)
        elif isinstance(item, dict):
            queue.extend(item.values())
            for key, value in item.items():
                if key.lower() == 'accountid' and isinstance(value, (int, str)) and value:
                    user.setdefault('id', str(value))
        elif isinstance(item, str) and BATTLETAG.fullmatch(item):
            user.setdefault('battletag', item)
    return user


class AuthenticatedHttpClient(object):
    def __init__(self, plugin):
        self._plugin = plugin
        self.user_details: Optional[Dict[str, Any]] = None
        self._region: Optional[str] = None
        self.session: Optional[requests.Session] = None
        self.timeout = 40.0
        self._login_cookies = None

    def is_authenticated(self):
        return self.session is not None

    async def shutdown(self):
        if self.session:
            self.session.close()
            self.session = None

    async def login_step(self) -> NextStep:
        start_uri = await asyncio.get_running_loop().run_in_executor(None, self._login_page)
        return NextStep('web_session', {
            'window_title': 'Battle.net',
            'window_width': 540,
            'window_height': 760,
            'start_uri': start_uri,
            'end_uri_regex': END_URI_REGEX,
        })

    def _login_page(self) -> str:
        """Address of the login page. The cookies of the way there belong to this sign-in and finish it later."""
        with self._new_session() as session:
            page = self._follow(session, LOGIN_URL)
            if page is None or urlsplit(page).hostname == 'account.battle.net':
                raise UnknownBackendResponse()
            self._login_cookies = session.cookies
            return page

    @staticmethod
    def _new_session() -> requests.Session:
        session = requests.Session()
        session.headers['User-Agent'] = FIREFOX_AGENT
        return session

    def finish_login(self, end_uri: str) -> bool:
        return self._follow_sign_in(self._require_session(), end_uri)

    def create_session(self, cookies) -> requests.Session:
        session = self._new_session()
        signing_in = self._login_cookies is not None
        if signing_in:
            session.cookies.update(self._login_cookies)
            self._login_cookies = None
        for cookie in cookies:
            domain = cookie.get('domain') or '.battle.net'
            if domain.lstrip('.') != 'battle.net' and not domain.endswith('.battle.net'):
                continue
            if signing_in and domain.lstrip('.') == 'account.battle.net':
                continue  # Left in the window by an older sign-in: it would replace the one that is being finished.
            session.cookies.set_cookie(requests.cookies.create_cookie(
                cookie['name'], cookie['value'], domain=domain, path=cookie.get('path') or '/',
                secure=bool(cookie.get('secure', True))))
        self.session = session
        return session

    def _require_session(self) -> requests.Session:
        if self.session is None:
            raise InvalidCredentials()
        return self.session

    def refresh_credentials(self):
        if not self.user_details:
            return  # Still signing in.
        self._plugin.store_credentials({
            'cookies': [{'name': c.name, 'value': c.value, 'domain': c.domain, 'path': c.path, 'secure': c.secure}
                        for c in self._require_session().cookies],
            'user': self.user_details,
        })

    def authentication(self) -> Authentication:
        user = self.user_details or {}
        return Authentication(user['id'], user['battletag'])

    def refresh_account_website_session(self) -> bool:
        session = self._require_session()
        before = session.cookies.copy()
        # The expired session must not travel next to the new one.
        for cookie in before:
            if cookie.domain.lstrip('.') == 'account.battle.net':
                session.cookies.clear(cookie.domain, cookie.path, cookie.name)
        renewed = False
        try:
            renewed = self._follow_sign_in(session, LOGIN_URL)
        finally:
            if not renewed:
                session.cookies = before
        return renewed

    def _follow_sign_in(self, session, url) -> bool:
        """False if a person has to sign in again: the redirects then end on the login page, on another host."""
        page = self._follow(session, url)
        return page is not None and re.match(SIGNED_IN_REGEX, page) is not None

    def _follow(self, session, url) -> Optional[str]:
        """Address of the page where Blizzard's redirects end, or None. The query is never logged: it has codes."""
        try:
            for _ in range(10):
                parsed = urlsplit(url)
                if (parsed.scheme != 'https' or parsed.hostname not in LOGIN_HOSTS
                        or parsed.port not in (None, 443) or parsed.username or parsed.password):
                    log.warning('Battle.net sign-in stopped: unexpected redirect.')
                    return None
                response = session.get(url, allow_redirects=False, timeout=self.timeout)
                if response.status_code not in (301, 302, 303, 307, 308):
                    log.info('Battle.net sign-in: %s%s HTTP %s', parsed.hostname, parsed.path, response.status_code)
                    return url if response.status_code == 200 else None
                location = response.headers.get('Location')
                if not location:
                    return None
                url = urljoin(url, location)
            log.warning('Battle.net sign-in stopped: too many redirects.')
            return None
        except requests.Timeout:
            raise BackendTimeout() from None
        except requests.RequestException:
            raise NetworkError() from None
        except ValueError:
            return None

    @property
    def region(self) -> str:
        if not self._region:
            guessed = guess_region(self._plugin.local_client)
            self._region = guessed if isinstance(guessed, str) and guessed else 'eu'
        return self._region

    @region.setter
    def region(self, value: str) -> None:
        self._region = value

    @property
    def blizzard_battlenet_download_url(self):
        if self.region == 'cn':
            return "https://cn.blizzard.com/zh-cn/apps/battle.net/desktop"
        return "https://www.blizzard.com/apps/battle.net/desktop"
