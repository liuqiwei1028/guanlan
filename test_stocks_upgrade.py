"""个股资金榜离线测试，覆盖数据口径、日期隔离、缓存迁移及导入。"""
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

import recap


class StockFlowTests(unittest.TestCase):
    day = '2026-12-17'
    now = datetime(2026, 12, 17, 17, tzinfo=recap.TZ)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.data = Path(temp.name)
        patched = patch.multiple(recap, DATA=self.data, CACHE=self.data / 'cache',
                                 _now=lambda: self.now,
                                 _get=Mock(side_effect=AssertionError('禁止访问外网')),
                                 _pending=None, _next_refresh=0.)
        patched.start()
        self.addCleanup(patched.stop)

    def test_leaders_sign_zero_and_order_before_rounding(self):
        rows = [dict(code=f'sh60{i:04d}', name=str(i), value=val, change=None)
                for i, val in enumerate((1.000001, 1.000002, 0., -100, -1))]
        result = recap._stock_leaders(rows)
        self.assertEqual([x['name'] for x in result['stockInflow']], ['1', '0'])
        self.assertEqual([x['value'] for x in result['stockOutflow']], [-100, -1])

    def test_rejects_non_stocks_and_normalizes_csv_codes(self):
        for symbol in ['sh511990', 'sh510300', 'sz159919', 'sz900123', 'sh000001', 'sz399006', 'BAD']:
            self.assertIsNone(recap._stock_code(symbol))
        for sym in ['sh600001', 'sh688825', 'sz000001', 'sz301011', 'bj920001']:
            self.assertEqual(recap._stock_code(sym[2:]), sym)
            self.assertEqual(recap._stock_code(sym.upper()), sym)

    @staticmethod
    def _fixture(url):
        if 'ssl_bkzj_ssggzj' in url:
            side = -1 if 'asc=1' in url else 1
            rows = [dict(symbol='sh510300', name='ETF', netamount=side * 20e8)]
            for i in range(10):
                code = ('sh6000' if side > 0 else 'sz0000') + f'{i:02d}'
                rows.append(dict(symbol=code, name='股票'+str(i), netamount=side*(10-i)*1e8,
                                 r0_net=side*200e8))
        else:
            code = url.split('daima=')[1].split('&')[0]
            side = 1 if code.startswith('sh') else -1
            rows = [dict(opendate=StockFlowTests.day, netamount=side*(10-int(code[-2:]))*1e8,
                         changeratio=-side*.03456)]
        return Mock(json=lambda: rows)

    def test_uses_signed_full_net_amount_and_converts_to_yi(self):
        with patch.object(recap, '_get', side_effect=self._fixture):
            result = recap._stock_flows(self.day)
        self.assertEqual(result['stockSource'], recap.STOCK_SOURCE)
        for i, key in enumerate(recap.STOCK_RANKS):
            self.assertEqual(len(result[key]), 10)
            self.assertNotIn('ETF', [x['name'] for x in result[key]])
            self.assertEqual(result[key][0]['value'], [10, -10][i])
            self.assertEqual(result[key][0]['change'], [-3.46, 3.46][i])

    def test_date_or_amount_mismatch_blocks_both_public_rankings(self):
        with patch.object(recap, '_get', side_effect=self._fixture):
            with self.assertRaises(ValueError):
                recap._stock_flows('2026-12-16')
            with self.assertRaises(ValueError):
                recap._verified_flow(dict(code='sh600000', name='A', net=5e8), self.day)

    def test_upgrade_archive_preserves_existing_board_and_breadth(self):
        market = dict(indices=[dict(name='上证指数')], strong=[dict(name='电子', value=2.2)],
                      up=127, down=10, complete=True, final=True)
        older = '2026-12-16'
        recap._write('recap.json', {self.day:market, older:market})
        recap._write('recap_breadth.json', {str(self.now.date()-timedelta(days=i)):dict(up=5, down=5)
                                            for i in range(40)})
        with patch.object(recap, '_get', side_effect=self._fixture), \
                patch.object(recap, '_indices', return_value=(self.day,market['indices'])), \
                patch.object(recap, '_fetch_history'), patch.object(recap, '_all_stocks') as all_stocks:
            first = recap.review()
            all_stocks.assert_not_called()
        self.assertEqual(first['strong'], market['strong'])
        self.assertEqual(first['up'], market['up'])
        self.assertEqual(len(first['stockInflow']), 10)
        with patch.object(recap, '_ensure_cache', side_effect=AssertionError):
            self.assertEqual(recap.review(self.day)['stockOutflow'], first['stockOutflow'])
            self.assertEqual(recap.review(older)['stockInflow'], [])

    def test_stale_or_failed_flow_does_not_damage_valid_market_snapshot(self):
        initial = dict(indices=[dict(name='上证指数')], up=100, down=20, complete=True, final=True)
        recap._write('recap.json', {self.day:initial})
        with patch.object(recap, '_indices', return_value=(self.day, initial['indices'])), \
                patch.object(recap, '_fetch_history'), \
                patch.object(recap, '_stock_flows', side_effect=ValueError('过期')), \
                self.assertLogs('recap', 'WARNING'):
            recap._refresh(self.now)
        saved = recap._read('recap.json')[self.day]
        self.assertTrue(saved['complete'])
        self.assertTrue(saved['stockError'])
        self.assertNotIn('stockInflow', saved)
        self.assertEqual(saved['up'], 100)

    def test_csv_rows_do_not_borrow_live_data(self):
        (self.data / 'recap.csv').write_text('date,up,down\n2026-12-17,20,40\n', encoding='utf-8')
        (self.data / 'recap_stocks.csv').write_text(
            'date,code,name,change,flow\n'
            '2026-12-17,000001,甲,1.1,6\n2026-12-17,sh600123,乙,-2.2,-9\n'
            '2026-12-17,sz000001,重复,1,999\n2026-12-17,510300,基金,1,999\n'
            '2026-12-17,300999,异常,1,NaN\n2026-12-16,600001,不同日期,1,888\n',
            encoding='utf-8-sig')
        recap._write('recap.json', {self.day:dict(stockInflow=[dict(name='真实股票')])})
        result = recap.review()
        self.assertEqual(result['stockInflow'], [dict(code='sz000001',name='甲',change=1.1,value=6)])
        self.assertEqual(result['stockOutflow'], [dict(code='sh600123',name='乙',change=-2.2,value=-9)])
        self.assertIn('recap_stocks.csv', result['stockSource'])
        self.assertEqual(sum('未导入' in e for e in result['errors']), 3)


if __name__ == '__main__':
    unittest.main()
