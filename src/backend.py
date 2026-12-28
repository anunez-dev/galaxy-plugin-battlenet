import asyncio
import requests
import functools
import logging
import time

logging.getLogger("urllib3").setLevel(logging.WARNING)

from http import HTTPStatus
from urllib.parse import quote

from galaxy.api.jsonrpc import ApplicationError
from galaxy.api.errors import (
    AccessDenied, AuthenticationRequired,
    BackendTimeout, BackendNotAvailable, BackendError, NetworkError, UnknownError,
    TooManyRequests, UnknownBackendResponse
)

from consts import FIREFOX_AGENT
from http_client import ACCOUNT_URL, find_user


class BackendClient(object):
    def __init__(self, plugin, authentication_client):
        self._plugin = plugin
        self._authentication_client = authentication_client
        self._account_lock = asyncio.Lock()
        self._account_retry_after = 0.0

    @staticmethod
    def handle_status_code(status_code):
        if status_code == HTTPStatus.UNAUTHORIZED:
            raise AuthenticationRequired()
        if status_code == HTTPStatus.FORBIDDEN:
            raise AccessDenied()
        if status_code == HTTPStatus.SERVICE_UNAVAILABLE:
            raise BackendNotAvailable()
        if status_code >= 500:
            raise BackendError()
        if status_code >= 400:
            raise UnknownError()

    async def do_request(self, method, url, data=None, json=True, headers=None, ignore_failure=False):
        loop = asyncio.get_running_loop()
        if not headers:
            headers = self._authentication_client.session.headers
        try:
            if data is None:
                data = {}
            params = {
                "method": method,
                "url": url,
                "data": data,
                "timeout": self._authentication_client.timeout,
                "headers": headers
            }
            try:
                response = await loop.run_in_executor(None, functools.partial(self._authentication_client.session.request, **params))
            except (requests.Timeout, requests.ConnectTimeout, requests.ReadTimeout):
                logging.debug(f'Request to {url} timed out')
                raise BackendTimeout()
            except requests.RequestException:
                raise NetworkError

            if not ignore_failure:
                logging.debug(f'Request to {url} responsed with status code {response.status_code}')
                self.handle_status_code(response.status_code)

            if json:
                try:
                    return response.json()
                except ValueError:
                    raise UnknownBackendResponse() from None
            else:
                return response

        except Exception as e:
            raise e

    async def get_user(self):
        """The name is only shown in Galaxy, so a failure here does not stop the sign-in."""
        user = {}
        for endpoint in ('overview', 'details'):
            try:
                user = {**find_user(await self.do_request('GET', f'{ACCOUNT_URL}/api/{endpoint}')), **user}
            except ApplicationError as error:
                logging.warning('Battle.net account %s unavailable (%s)', endpoint, type(error).__name__)
            if 'battletag' in user and 'id' in user:
                break
        name = user.get('battletag', 'Battle.net')
        return {'id': user.get('id', name), 'battletag': name}

    async def get_owned_games(self):
        return await self._account_library_request('games-and-subs', 'gameAccounts')

    async def get_owned_classic_games(self):
        return await self._account_library_request('classic-games', 'classicGames')

    def allow_renewal(self):
        self._account_retry_after = 0.0

    async def _account_library_request(self, endpoint, key):
        client = self._authentication_client
        url = f'{ACCOUNT_URL}/api/{endpoint}'

        async def request():
            data = await self.do_request('GET', url)
            if not isinstance(data, dict) or not isinstance(data.get(key), list):
                raise UnknownBackendResponse()
            return data

        async with self._account_lock:
            try:
                return await request()
            # An expired website session answers 401 or redirects to the HTML login page.
            except (AuthenticationRequired, UnknownBackendResponse):
                if time.monotonic() < self._account_retry_after:
                    raise
                # Bound retries when the website requires interactive login.
                self._account_retry_after = time.monotonic() + 300
                renewed = await asyncio.get_running_loop().run_in_executor(
                    None, client.refresh_account_website_session)
                if not renewed:
                    raise
                client.refresh_credentials()
                self._account_retry_after = 0.0
                logging.info('Battle.net account session restored automatically and saved.')
                return await request()

    async def get_ow_player_data(self):
        player_name = self._authentication_client.user_details['battletag']
        player_id = quote(player_name.replace('#', '-'), safe='')
        url = f"https://overfast-api.tekrop.fr/players/{player_id}/stats/summary"

        def fetch_profile():
            try:
                # Public statistics must never use the authenticated Blizzard session.
                with requests.Session() as session:
                    response = session.get(
                        url, params={'platform': 'pc', 'gamemode': 'quickplay'},
                        headers={'User-Agent': FIREFOX_AGENT},
                        timeout=self._authentication_client.timeout, allow_redirects=False,
                    )
                if response.status_code == HTTPStatus.NOT_FOUND:
                    return None
                if response.status_code == HTTPStatus.TOO_MANY_REQUESTS:
                    raise TooManyRequests()
                self.handle_status_code(response.status_code)
                if response.status_code != HTTPStatus.OK:
                    raise UnknownBackendResponse("Unexpected Overwatch statistics response")
                try:
                    return response.json()
                except ValueError:
                    raise UnknownBackendResponse("Invalid Overwatch statistics response") from None
            except requests.Timeout:
                raise BackendTimeout() from None
            except requests.RequestException:
                raise NetworkError() from None

        return await asyncio.get_running_loop().run_in_executor(None, fetch_profile)
