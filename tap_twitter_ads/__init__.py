#!/usr/bin/env python3

import sys
import json
import argparse
from twitter_ads.client import Client
import singer
from singer import metadata, utils
from tap_twitter_ads.discover import discover
from tap_twitter_ads.sync import sync as _sync
from tap_twitter_ads.streams import TwitterAds
import tap_twitter_ads.api  # noqa: F401  (API v12 on ads-api.x.com)


LOGGER = singer.get_logger()
REQUEST_TIMEOUT = 300 # 5 minutes default timeout

REQUIRED_CONFIG_KEYS = [
    'start_date',
    'consumer_key',
    'consumer_secret',
    'access_token',
    'access_token_secret',
    'account_ids'
]

def check_credentials(client, twitter_ads_client, account_ids):
    """
        Checking credentials for the discover mode
    """
    # check whether tokens are valid or not
    twitter_ads_client.get_resource('accounts', client, 'accounts')
    invalid_account_ids = []
    # check whether account ids are valid or not
    for account_id in account_ids.replace(' ', '').split(','):
        try:
            client.accounts(account_id)
        except Exception as e:
            invalid_account_ids.append(account_id)

    if invalid_account_ids:
        error_message = 'Invalid Twitter Ads accounts provided during the configuration:{}'.format(invalid_account_ids)
        raise Exception(error_message) from None


def account_ids_text(account_ids):
    """account_ids as the comma-delimited text the tap reads (a JSON list is accepted too)."""
    if isinstance(account_ids, (list, tuple)):
        return ','.join(str(a) for a in account_ids)
    return account_ids or ''


def do_discover(reports, client, account_ids, check=True):
    LOGGER.info('Starting discover')
    if check:
        check_credentials(client, TwitterAds(), account_ids) # validating credentials
    catalog = discover(reports)
    json.dump(catalog.to_dict(), sys.stdout, indent=2)
    LOGGER.info('Finished discover')


@singer.utils.handle_top_exception(LOGGER)
def main():

    parsed_args = singer.utils.parse_args(REQUIRED_CONFIG_KEYS)

    config = parsed_args.config
    request_timeout = config.get('request_timeout')
    # if request_timeout is other than 0, "0" or "" then use request_timeout
    if request_timeout and float(request_timeout):
        request_timeout = float(request_timeout)
    else: # If value is 0, "0" or "" then set the default which is 300 seconds.
        request_timeout = REQUEST_TIMEOUT

    # Twitter Ads SDK Reference: https://github.com/twitterdev/twitter-python-ads-sdk
    # Client reference: https://github.com/twitterdev/twitter-python-ads-sdk#rate-limit-handling-and-request-options
    client = Client(
        consumer_key=config.get('consumer_key'),
        consumer_secret=config.get('consumer_secret'),
        access_token=config.get('access_token'),
        access_token_secret=config.get('access_token_secret'),
        options={
            'handle_rate_limit': True, # Handles 429 errors
            'retry_max': 10,
            'retry_delay': 60000, # milliseconds, wait 1 minute for each retry
            # Error codes: https://developer.twitter.com/en/docs/basics/response-codes
            # (aria) not 400: a bad request fails the same way each time, and retrying it ten
            # times a minute apart only delays the error.
            'retry_on_status': [420, 500, 502, 503, 504],
            'retry_on_timeouts': True,
            'timeout': request_timeout}) # connect and read timeout in seconds
    state = {}
    if parsed_args.state:
        state = parsed_args.state

    catalog = parsed_args.catalog

    reports = config.get('reports', {})
    config['account_ids'] = account_ids_text(config.get('account_ids'))

    if parsed_args.discover:
        # (aria) check_credentials: false discovers without calling X (the catalog is static).
        check = str(config.get('check_credentials', 'true')).lower() != 'false'
        do_discover(reports, client, config.get("account_ids"), check)
    elif parsed_args.catalog:
        _sync(client=client,
             config=config,
             catalog=catalog,
             state=state)

if __name__ == '__main__':
    main()
