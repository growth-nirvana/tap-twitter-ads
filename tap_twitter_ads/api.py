"""The X Ads API version and host this tap calls.

The twitter-ads SDK (11.0.0, its last release) pins API v11 on ads-api.twitter.com; X serves v12 on
ads-api.x.com. Every resource path is built from API_VERSION here, and the SDK's default domain is
pointed at ADS_API_DOMAIN (results URLs of async jobs keep their own host).
"""

from twitter_ads.http import Request

API_VERSION = '12'
ADS_API_DOMAIN = 'https://ads-api.x.com'

Request._DEFAULT_DOMAIN = ADS_API_DOMAIN
