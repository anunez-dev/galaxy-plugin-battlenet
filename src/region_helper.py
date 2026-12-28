#!/usr/bin/env python
# -*-coding:utf-8-*-

import logging
import requests

def _found_region(cookies):
    try:
        for cookie in cookies:
            if cookie['name'] == 'JSESSIONID':
                _region = cookie['domain'].split('.')[0]
                # China uses different endpoints and is not supported by this plugin.
                if _region.lower() in ['eu', 'us', 'kr']:
                    return _region
                else:
                    raise ValueError(f'Unknown region {_region}')
        else:
            raise ValueError('JSESSIONID cookie not found')
    except Exception:
        return 'eu'


def guess_region(local_client):
    """
    1. read the consts.py
    2. try read the battlenet db OR config get the region info.
    3. try query https://www.blizzard.com/en-us/user
    4. failed return ""
    """
    from consts import REGION
    if REGION:
        return REGION

    try:
        # The database can name the region even while the config file is missing.
        local_client._load_local_files()
        for parser in (local_client.config_parser, local_client.database_parser):
            if parser is not None and parser.region:
                return parser.region.lower()

        response = requests.get('https://www.blizzard.com/en-us/user', timeout=10)
        assert response.status_code == 200
        return response.json()['region'].lower()
    except Exception as e:
        logging.error(f'{e}')
        return ""
