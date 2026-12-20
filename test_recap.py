"""离线复盘单元测试，不读取本机行情或用户 CSV。"""
import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

import recap


class RecapTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.data = Path(directory.name)
        self.now = datetime(2026, 12, 16, 16, 30, tzinfo=recap.TZ)
        override = patch.multiple(recap, DATA=self.data, CACHE=self.data / 'cache',
                                  _now=lambda: self.now,
                                  _get=Mock(side_effect=AssertionError('不应访问网络')))
        override.start()
        self.addCleanup(override.stop)

    def test_trin_uses_share_volume_not_amount(self):
        rows = [dict(volume=vol, amount=amount, pricechange=move)
                for vol, amount, move in [(300, 8e8, 0.2), (500, 3e8, 0.6), (200, 4e8, -0.1), (800, 2e8, 0)]]
        summary = recap._breadth(rows)
        self.assertEqual((summary['up'], summary['down'], summary['flat']), (2, 1, 1))
        self.assertEqual((summary['upAmount'], summary['downAmount']), (11, 4))
        self.assertEqual(recap._trin(summary), 0.5)
        self.assertIsNone(recap._trin(dict(summary, upVolume=0)))
        self.assertIsNone(recap._trin({}))

    def test_mcl_warmup_and_cutoff(self):
        history = {d: dict(up=100, down=100) for d in range(39)}
        history[39] = dict(up=300, down=100)
        history[40] = dict(up=0, down=500)
        self.assertIsNone(recap._mcl(history, 37))
        self.assertEqual(recap._mcl(history, 38), 0)
        # 新增值为 500，EMA19 与 EMA39 分别变化 50 与 25。
        self.assertEqual(recap._mcl(history, 39), 25)

    def test_rank_and_no_demo(self):
        with self.assertRaises(TypeError):
            recap.review(demo=True)
        result=recap._leaders((str(i),i,-i) for i in range(-15,15))
        for key in recap.RANKS:
            values = [x['value'] for x in result[key]]
            self.assertEqual(len(values), 10)
            self.assertEqual(values, sorted(values, reverse=key in ('strong', 'inflow')))
        self.assertGreater(result['inflow'][-1]['value'], 0)
        self.assertLess(result['outflow'][-1]['value'], 0)
        self.assertFalse((self.data / 'cache').exists())

    def test_csv_isolated_from_public_snapshots(self):
        (self.data / 'recap.csv').write_text(
            'date,up,down,flat,upAmount,downAmount,upVolume,downVolume,limitUp,limitDown,sh,shChange,cyb,cybChange\n'
            '2026-12-16,500,250,21,6088,3000,1000,500,25,7,3510,-0.5,2401,1.2\n'
            '2026-12-15,1,2,3,NaN,0,0,0,0,0,,,,\n', encoding='utf-8-sig')
        (self.data / 'recap_boards.csv').write_text(
            'date,name,change,flow\n2026-12-16,电子,2.15,0.1\n2026-12-16,机械,-1.02,-24.33\n',
            encoding='utf-8')
        recap._write('recap.json', {'2026-12-16': {'complete': True, 'up': 6234, 'down': 4}})
        recap._write('recap_breadth.json', {
            str(self.now.date() - timedelta(days=i)): {'up': 200, 'down': 100} for i in range(80)})
        result = recap.review()
        self.assertEqual(result['up'], 500)
        self.assertEqual(result['trin'], 1)
        self.assertEqual(result['indices'][0]['change'], -0.5)
        self.assertEqual(result['strong'][0], {'name': '电子', 'value': 2.15})
        self.assertEqual(result['outflow'], [{'name': '机械', 'value': -24.33}])
        self.assertIsNone(result['mcl'])
        self.assertIn('第 3 行', result['errors'][0])
        json.dumps(result, allow_nan=False)

    def test_latest_cache_and_partial_history(self):
        history = {str(self.now.date() - timedelta(days=i)): dict(up=10, down=5, flat=1)
                   for i in range(70)}
        recap._write('recap_breadth.json', history)
        recap._write('recap.json', {'2026-12-16': dict(up=10, down=5, upVolume=20, downVolume=6,
                                                      flat=1, complete=True, limitUp=2)})
        with patch.object(recap, '_ensure_cache', side_effect=AssertionError):
            self.assertEqual(recap.review()['trin'], 0.6)
            prior = recap.review('2026-12-15')
            self.assertEqual(prior['mcl'], 0)
            self.assertIsNone(prior['limitUp'])
            self.assertEqual(prior['strong'], [])
            unknown = recap.review('2025-01-02')
            self.assertIsNone(unknown['up'])
            self.assertTrue(unknown['errors'])
            with self.assertRaises(ValueError):
                recap.review('2026-13-11')

    def test_live_limits_validated_by_exchange_prices_and_day(self):
        def quote(code, close, date):
            fields = [''] * 50
            fields[3], fields[30], fields[47], fields[48] = close, date + '153500', '11.00', '9.00'
            return f'v_{code}="' + '~'.join(fields) + '";'

        rows = [dict(settlement=10, symbol=symbol, pricechange=chg) for symbol, chg in
                [('sh600001', 1), ('sz000001', -1), ('sh600002', 0.12)]]
        up = quote('sh600001', '11', '20261216')
        down = quote('sz000001', '9', '20261216')
        with patch.object(recap, '_get') as get:
            get.return_value.content = (up + down).encode()
            self.assertEqual(recap._limits(rows, '2026-12-16'), {'limitUp': 1, 'limitDown': 1})
            get.return_value.content = up.encode()
            with self.assertRaises(ValueError):
                recap._limits(rows, '2026-12-16')
            get.return_value.content = (up + down).encode()
            with self.assertRaises(ValueError):
                recap._limits(rows, '2026-12-15')

    def test_midday_snapshot_is_not_written(self):
        noon = self.now.replace(hour=12)
        with patch.object(recap, '_fetch_history'), patch.object(recap, '_indices', return_value=(None, [])):
            recap._refresh(noon)
        self.assertEqual(recap._read('recap.json'), {})
        record = dict(complete=True, final=False)
        self.assertTrue(recap._ready(record, self.now.replace(hour=15), '2026-12-16'))
        self.assertFalse(recap._ready(record, self.now, '2026-12-16'))


if __name__ == '__main__':
    unittest.main()
