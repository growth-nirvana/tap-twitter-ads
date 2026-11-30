"""Unit tests for the aria branch: API v12 on ads-api.x.com, exact report windows, flat daily rows,
full entity reads and async jobs that fail loudly. No network."""

import unittest
from datetime import datetime, timedelta
from unittest import mock

import pytz

from tap_twitter_ads import api, schema, streams, transform
from tap_twitter_ads.discover import discover
from twitter_ads.http import Request

NY = pytz.timezone('America/New_York')
REPORTS = [
    {'name': 'campaign_report', 'entity': 'CAMPAIGN', 'segment': 'NO_SEGMENT', 'granularity': 'DAY', 'flat': True},
    {'name': 'promoted_tweet_report', 'entity': 'PROMOTED_TWEET', 'segment': 'NO_SEGMENT', 'granularity': 'DAY', 'flat': True},
]


class TestApi(unittest.TestCase):
    def test_v12_on_x_host(self):
        self.assertEqual(api.API_VERSION, '12')
        self.assertEqual(Request._DEFAULT_DOMAIN, 'https://ads-api.x.com')
        self.assertEqual(streams.TwitterAds.url, 'https://ads-api.x.com')


class TestWindows(unittest.TestCase):
    reports = streams.Reports()

    def test_local_midnight_keeps_the_written_day(self):
        self.assertEqual(streams.local_midnight('2026-11-29T00:00:00Z', NY), NY.localize(datetime(2026, 11, 29)))
        self.assertEqual(streams.local_midnight('2026-11-29', NY, days_after=1), NY.localize(datetime(2026, 11, 30)))

    def test_first_sync_reads_exactly_start_to_end(self):
        start = streams.local_midnight('2026-11-29', NY)
        end = streams.local_midnight('2026-11-29', NY, days_after=1)
        with mock.patch.object(streams.utils, 'now', return_value=datetime(2026, 11, 30, 18, tzinfo=pytz.utc)):
            got = self.reports.get_absolute_start_end_time('DAY', NY, start, 14, from_bookmark=False, end_dttm=end)
        self.assertEqual(got, (start, end))

    def test_bookmark_goes_back_the_attribution_window(self):
        now = datetime(2026, 11, 30, 18, tzinfo=pytz.utc)
        bookmark = datetime(2026, 11, 29, 5, tzinfo=pytz.utc).astimezone(NY)
        with mock.patch.object(streams.utils, 'now', return_value=now):
            start, end = self.reports.get_absolute_start_end_time('DAY', NY, bookmark, 14)
        self.assertEqual(start, NY.localize(datetime(2026, 11, 15)))
        self.assertEqual(end, NY.localize(datetime(2026, 12, 1)))

    def test_end_date_in_the_future_stops_at_now(self):
        now = datetime(2026, 11, 30, 18, tzinfo=pytz.utc)
        start = streams.local_midnight('2026-11-20', NY)
        end = streams.local_midnight('2026-12-31', NY, days_after=1)
        with mock.patch.object(streams.utils, 'now', return_value=now):
            got_start, got_end = self.reports.get_absolute_start_end_time('DAY', NY, start, 14, from_bookmark=False, end_dttm=end)
        self.assertEqual(got_start, start)
        self.assertEqual(got_end, NY.localize(datetime(2026, 12, 1)))


class TestFlatRows(unittest.TestCase):
    def test_flatten_puts_dimensions_and_metrics_on_top_with_the_local_day(self):
        record = {
            '__sdc_dimensions_hash_key': 'h',
            'start_time': '2026-11-29T05:00:00.000000Z',
            'end_time': '2026-11-30T05:00:00.000000Z',
            'dimensions': {'report_name': 'r', 'account_id': '18ce54d4x5t', 'entity': 'CAMPAIGN', 'entity_id': 'c1',
                           'placement': 'ALL_ON_TWITTER', 'granularity': 'DAY', 'segmentation_type': None,
                           'segment_name': None, 'segment_value': None, 'country': None, 'platform': None,
                           'start_time': 'x', 'end_time': 'y'},
            'engagement': {'impressions': 10, 'clicks': 2},
            'billing': {'billed_charge_local_micro': 1500000},
            'web_conversion': {'conversion_purchases': {'metric': 1, 'sale_amount': 5}},
        }
        row = transform.flatten_report_record(record, NY)
        self.assertEqual(row['date'], '2026-11-29')
        self.assertEqual(row['account_id'], '18ce54d4x5t')
        self.assertEqual(row['entity_id'], 'c1')
        self.assertEqual(row['impressions'], 10)
        self.assertEqual(row['billed_charge_local_micro'], 1500000)
        self.assertEqual(row['conversion_purchases'], {'metric': 1, 'sale_amount': 5})
        for gone in ('dimensions', 'report_name', 'segmentation_type', 'country', 'engagement'):
            self.assertNotIn(gone, row)

    def test_flat_schema_and_discovery_need_no_api(self):
        schemas, _ = schema.get_schemas(REPORTS)
        props = schemas['campaign_report']['properties']
        for column in ('date', 'account_id', 'entity_id', 'placement', 'impressions', 'billed_charge_local_micro',
                       'video_total_views', 'conversion_purchases', 'end_time'):
            self.assertIn(column, props)
        self.assertNotIn('dimensions', props)
        self.assertNotIn('segmentation_type', props)
        self.assertEqual(props['date']['format'], 'date')
        catalog = discover(REPORTS)
        names = {s.tap_stream_id for s in catalog.streams}
        self.assertTrue({'accounts', 'campaigns', 'line_items', 'promoted_tweets', 'funding_instruments',
                         'campaign_report', 'promoted_tweet_report'} <= names)
        self.assertIn('account_id', schemas['accounts']['properties'])


class TestEntities(unittest.TestCase):
    def test_full_entities(self):
        self.assertTrue(streams.full_entities({'full_entities': 'true'}, 'campaigns'))
        self.assertTrue(streams.full_entities({'full_entities': True}, 'line_items'))
        self.assertFalse(streams.full_entities({'full_entities': 'true'}, 'tweets'))
        self.assertFalse(streams.full_entities({}, 'campaigns'))


class TestAsyncJobs(unittest.TestCase):
    def setUp(self):
        self.reports = streams.Reports()
        self.sleep = mock.patch.object(streams.time, 'sleep').start()
        self.addCleanup(mock.patch.stopall)

    def statuses(self, *answers):
        return mock.patch.object(self.reports, 'get_resource', side_effect=list(answers))

    def test_success_returns_urls(self):
        with self.statuses([{'id_str': '1', 'status': 'PROCESSING'}], [{'id_str': '1', 'status': 'SUCCESS', 'url': 'u1'}]):
            self.assertEqual(self.reports.get_async_results_urls(None, 'a', 'r', ['1']), ['u1'])

    def test_failed_job_raises(self):
        with self.statuses([{'id_str': '1', 'status': 'FAILED'}]):
            with self.assertRaisesRegex(RuntimeError, 'async job 1 FAILED'):
                self.reports.get_async_results_urls(None, 'a', 'r', ['1'])

    def test_unfinished_jobs_raise(self):
        answers = [[{'id_str': '1', 'status': 'PROCESSING'}]] * streams.ASYNC_STATUS_CHECKS
        with self.statuses(*answers):
            with self.assertRaisesRegex(RuntimeError, 'not finished'):
                self.reports.get_async_results_urls(None, 'a', 'r', ['1'])


if __name__ == '__main__':
    unittest.main()
