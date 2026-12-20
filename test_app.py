"""Offline integration checks for the dashboard, technical indicators and watch windows."""
import json
import unittest
from collections import deque
from datetime import date, datetime, timedelta
from unittest.mock import patch

import app
import monitor
import technical


def bar(day, price, volume=100):
    return dict(time=day, open=price - 0.25, high=price + 1, low=price - 1,
                close=price, volume=volume, amount=price * volume)


def daily(count=120, step=1):
    d = date(2026, 1, 5)
    result = []
    while len(result) < count:
        if d.weekday() < 5:
            result.append(bar(str(d), 1000 + step * len(result)))
        d += timedelta(days=1)
    return result


class TechnicalTest(unittest.TestCase):
    def test_week_spans_year_boundary_but_month_does_not(self):
        bars = [bar('2025-12-29', 10), bar('2025-12-31', 13),
                bar('2026-01-02', 9), bar('2026-01-05', 11)]
        result = technical.enrich({'bars': bars}, 'week')
        self.assertEqual(len(result['bars']), 2)
        expected = dict(time='2026-01-02', open=9.75, high=14, low=8, close=9, volume=300, amount=3200)
        self.assertEqual({k: result['bars'][0][k] for k in expected}, expected)
        self.assertEqual(result['analysis'], result['week'])
        self.assertEqual(technical.aggregate(bars, 'month')[0]['close'], 13)
        self.assertNotIn('ma5', bars[0])
        self.assertEqual(bars[0]['close'], 10)

    def test_direction_and_warmup(self):
        for step, trend, kdj, rsi in ((1, '上升', '超买区', 100), (-1, '下跌', '超卖区', 0)):
            result = technical.enrich({'bars': daily(step=step)}, 'day')
            info = result['analysis']
            self.assertEqual(info['trend'], trend)
            self.assertEqual(result['week']['trend'], trend)
            self.assertEqual(info['rsi'], rsi)
            self.assertEqual(info['kdj'], kdj)
            self.assertIsNone(result['bars'][13]['rsi'])
            self.assertIsNone(result['bars'][18]['ma20'])
            self.assertEqual(result['bars'][19]['ma20'], 1000 + 9.5 * step)
            if step > 0:
                self.assertLess(info['support'], info['close'])
            else:
                self.assertGreater(info['resistance'], info['close'])

    def test_zero_range_and_sparse_data(self):
        bars = [dict(b, open=1000, low=1000, high=1000) for b in daily(40, 0)]
        _, stats = technical.compute(bars)
        self.assertEqual([stats[k] for k in ('k', 'd', 'j', 'rsi', 'macd')], [50, 50, 50, 50, 0])
        self.assertEqual(stats['momentum'], '趋于平稳')
        self.assertEqual(technical.compute([]), ([], {}))
        self.assertIsNone(technical.compute(bars[:1])[1]['pct'])
        self.assertEqual(technical.compute(bars[:8])[1]['kdj'], '样本不足')


class MonitorTest(unittest.TestCase):
    def test_price_direction_volume_and_gaps(self):
        buying = [(0, 100, 90), (5, 101, 120), (10, 101, 130)]
        result = monitor.analyze(buying, 10)
        self.assertAlmostEqual(result['move'], 1)
        self.assertEqual(result['volume'], 40)
        self.assertEqual(result['bias'], .75)
        self.assertEqual(result['signal'], '疑似吸筹')
        selling = [(0, 100, 90), (5, 99, 120), (10, 98, 130)]
        self.assertEqual(monitor.analyze(selling, 10)['signal'], '疑似出货')
        self.assertNotIn('signal', monitor.analyze([(0, 100, 90), (10, 101, 5)], 10))
        self.assertNotIn('signal', monitor.analyze([(0, 100, None), (10, 101, None)], 10))
        self.assertEqual(monitor.analyze(buying, 30), {})
        self.assertEqual(monitor.analyze([(0, 100, 1), (30, 101, 2)], 30), {})

    def test_duplicates_late_ticks_and_retention(self):
        state = {'points': deque()}
        for ts, price in [(0, 100), (2, 101), (2, 102), (1, 103)]:
            monitor.record(state, dict(ts=ts, price=price, vol=ts))
        self.assertEqual(list(state['points']), [(0, 100, 0), (2, 102, 2)])
        self.assertEqual(state['data']['price'], 102)
        monitor.record(state, dict(ts=601, price=110, vol=800))
        self.assertEqual(len(state['points']), 2)
        self.assertEqual(monitor.analyze(list(state['points']), 60), {})

    def test_expired_closed_and_future_quotes_cannot_trigger_signals(self):
        instant = datetime(2026, 3, 18, 10, 0, tzinfo=monitor.CN)
        ts = int(instant.timestamp())
        with patch.object(monitor, 'streams', {}), patch.object(monitor, 'now', return_value=instant):
            for age, closed, fresh in ((0, False, True), (12, False, False),
                                       (0, True, False), (-10, False, False)):
                state = {'points': deque(), 'next': float('inf')}
                for offset, price in [(-10, 100), (0, 101)]:
                    monitor.record(state, dict(ts=ts - age + offset, price=price,
                                               vol=100 + offset, closed=closed))
                monitor.streams['sh600000'] = state
                out = monitor.watch('sh600000', 10)
                self.assertEqual(out['fresh'], fresh)
                self.assertEqual('signal' in out, fresh)
                self.assertEqual('move' in out, fresh)

    @patch.object(monitor.requests, 'get')
    def test_kospi_conversion_and_poll_interval(self, get):
        get.return_value.json.return_value = {
            'pollingInterval': 5000, 'datas': [dict(closePriceRaw='3030',
                compareToPreviousClosePriceRaw='30', localTradedAt='2026-03-18T09:30:10+09:00',
                accumulatedTradingVolumeRaw=12000, marketStatus='OPEN')]}
        quote = monitor.fetch('kospi')
        self.assertAlmostEqual(quote['pct'], 1)
        self.assertEqual(quote['time'], '2026-03-18 08:30:10')
        self.assertEqual(quote['interval'], 5)
        self.assertFalse(quote['closed'])

    @patch.object(monitor.requests, 'get')
    def test_nq_reads_source_time_without_inventing_volume(self, get):
        row = [''] * 13
        row[0], row[6], row[7], row[12] = '20200', '20:01:10', '20000', '2026-03-18'
        get.return_value.content = ('var hq_str_hf_NQ="' + ','.join(row) + '";').encode()
        quote = monitor.fetch('nq')
        self.assertEqual(quote['time'], '2026-03-18 20:01:10')
        self.assertAlmostEqual(quote['pct'], 1)
        self.assertIsNone(quote['vol'])
        row[0] = 'nan'
        get.return_value.content = ('var hq_str_hf_NQ="' + ','.join(row) + '";').encode()
        with self.assertRaises(ValueError):
            monitor.fetch('nq')

    def test_watch_failure_does_not_create_a_tick(self):
        state = dict(points=deque([(1, 100, 200)]), pending=True, next=0)
        with patch.object(monitor, 'fetch', side_effect=TimeoutError):
            monitor._update('sh600000', state)
        self.assertFalse(state['pending'])
        self.assertTrue(state['error'])
        self.assertEqual(list(state['points']), [(1, 100, 200)])


class DashboardTest(unittest.TestCase):
    def setUp(self):
        self.client = app.app.test_client()
        self.bars = daily()
        self.day = self.bars[-2]['time']
        self.report = {'date': self.day, 'up': 1300, 'down': 3100, 'limitUp': 17,
                       'limitDown': 30, 'trin': .91, 'mcl': 23.1, 'source': '测试样本',
                       'strong': [{'name': '机器人', 'value': 2.75}], 'errors': [], 'dates': []}
        self.config = dict(url='https://example.invalid/v1', model='test-model', key='mock-value')
        for item in (patch.object(app, 'config', self.config.copy()),
                     patch.object(app.feeds, 'history', return_value={'bars': self.bars}),
                     patch.object(app.recap, 'review', return_value=self.report),
                     patch('requests.sessions.Session.request', side_effect=AssertionError('仅使用离线样本'))):
            item.start()
            self.addCleanup(item.stop)

    def test_intraday_and_weekly_history(self):
        minute = [bar('2026-03-18 09:30', 100), bar('2026-03-18 09:31', 102)]
        app.feeds.history.return_value = {'bars': minute, 'period': 'minute'}
        self.assertEqual(self.client.get('/api/history?code=SH600000&period=minute').json['bars'], minute)
        app.feeds.history.assert_called_with('sh600000', 'minute')
        app.feeds.history.return_value = {'bars': self.bars, 'period': 'day'}
        weekly = self.client.get('/api/history?code=bk0490&period=week').json
        app.feeds.history.assert_called_with('bk0490', 'day')
        self.assertEqual(len(weekly['bars']), 24)
        self.assertEqual(weekly['analysis']['trend'], '上升')
        self.assertEqual(self.client.get('/api/history?code=600000&period=hour').status_code, 400)
        self.assertEqual(self.client.get('/api/review?date=2026-02-29').status_code, 400)

    def test_report_cutoff_and_missing_dates(self):
        output = self.client.post('/api/report', json={'date': self.day})
        self.assertEqual(output.status_code, 200)
        self.assertEqual(output.json['source'], '本地规则')
        content = output.json['content']
        for value in ('上证指数', '创业板指', '1,118.00', '上涨 1300 家', '机器人', 'TRIN', 'MCL'):
            self.assertIn(value, content)
        self.assertNotIn('1,119.00', content)
        self.assertIsNone(app.index_stats('sh000001', '2026-01-10'))  # 周六
        self.assertEqual(self.client.post('/api/report', json={'date': '2026-01-01'}).status_code, 400)

    def test_account_ai_report_autosave(self):
        params=dict(date=self.day,uid='abc',ai=True)
        with patch.object(app.account_client,'private',side_effect=[self.config,dict(saved=True,updated=1)]) as private, \
                patch.object(app,'ask_ai',return_value='深度报告'):
            res=self.client.post('/api/report',json=params)
            self.assertTrue(res.json['saved'])
            private.assert_called_with('reports',dict(uid='abc',op='save',date=self.day,content='深度报告',source='test-model'))
        with patch.object(app.account_client,'private',return_value=self.config) as private, \
                patch.object(app,'ask_ai',side_effect=RuntimeError()):
            self.assertEqual(self.client.post('/api/report',json=params).status_code,502)
            private.assert_called_once_with('credential',dict(uid='abc'))
        with patch.object(app.recap,'review',return_value={'date':self.day}) as review:
            self.assertNotIn('demo',self.client.get('/api/review?demo=1').json)
            review.assert_called_once_with(None)

    def test_demo_removed(self):
        params = {'date': self.day, 'demo': True}
        with patch.object(app, 'ask_ai') as model:
            rejected = self.client.post('/api/report', json=dict(params, ai=True))
            self.assertEqual(rejected.status_code, 400)
            local = self.client.post('/api/report', json=params)
            self.assertEqual(local.status_code,400)
            app.feeds.history.assert_not_called()
            model.assert_not_called()

    @patch.object(app.requests, 'post')
    def test_model_context_and_mock_reply(self, post):
        points = [{'date': b['time'], 'value': b['close']} for b in self.bars[-4:]]
        weekly = dict(items=[dict(name='股债利差', points=points)])
        etfs = dict(items=[dict(name='沪深300', points=points)], ratio=points)
        post.return_value.json.return_value = {'choices': [{'message': {'content': '  测试报告  '}}]}
        with patch.object(app.research, 'weekly', return_value=weekly), \
                patch.object(app.research, 'funds', return_value=etfs):
            result = self.client.post('/api/report', json={'date': self.day, 'ai': True})
        self.assertEqual(result.json['content'], '测试报告')
        self.assertEqual(result.json['source'], 'test-model')
        self.assertEqual(post.call_args.args, (self.config['url'] + '/chat/completions',))
        body = post.call_args.kwargs['json']
        self.assertEqual(body['model'], self.config['model'])
        context = json.loads(body['messages'][-1]['content'])
        for name in ('上证指数', '创业板指'):
            self.assertEqual(context[name]['time'], self.day)
            self.assertIn('weekTrend', context[name])
        self.assertEqual(context['周频指标']['股债利差'], points[1:3])
        self.assertEqual(context['ETF']['四只ETF占比'], [points[2]])
        self.assertNotIn('dates', context['市场'])

    def test_excludes_simulations_from_research_context(self):
        with patch.object(app.research, 'weekly', return_value={'demo': True, 'items': []}), \
                patch.object(app.research, 'funds', side_effect=TimeoutError):
            result = app.research_context(self.day)
        self.assertNotIn('周频指标', result)
        self.assertEqual(result['ETF'], '无可用数据')

    @patch.object(app, 'research_context', return_value={})
    @patch.object(app.requests, 'post')
    def test_empty_model_response_unlocks_local_fallback(self, post, _):
        post.return_value.json.return_value = {'choices': [{'message': {'content': '   '}}]}
        params = {'date': self.day, 'ai': True}
        result = self.client.post('/api/report', json=params)
        self.assertEqual(result.status_code, 502)
        self.assertFalse(app.report_lock.locked())
        self.assertEqual(self.client.post('/api/report', json=dict(params, ai=False)).status_code, 200)

    def test_configuration_can_be_cleared(self):
        known = self.client.post('/api/ai', json=self.config).json
        self.assertTrue(known['ready'])
        self.assertNotIn('key', known)
        self.assertFalse(self.client.post('/api/ai', json={'clear': True}).json['ready'])
        rejected = self.client.post('/api/report', json={'date': self.day, 'ai': True})
        self.assertEqual(rejected.status_code, 400)
        app.recap.review.assert_not_called()


if __name__ == '__main__':
    unittest.main()
