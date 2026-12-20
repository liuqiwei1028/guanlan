"""Offline regression tests for 2.3. The public providers are exercised separately."""
from datetime import datetime, timezone, timedelta
import math
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

import app
import derivatives as der
import feeds
from flow_signal import evaluate
import world_market as world


class Signals(unittest.TestCase):
    def test_flow_direction_warmup_and_no_future_input(self):
        rows=[[f"2026-01-{i:02}",12,8,10,100] for i in range(1,19)]
        rows[10][3:]=[12,200]
        rows[11][3:]=[12,200]
        rows[15][3:]=[8,300]
        first=evaluate(rows[:11])["points"]
        self.assertEqual(first[0]["signal"],"B")
        self.assertEqual(evaluate(rows)["points"][:1],first)
        self.assertEqual([p["signal"] for p in evaluate(rows)["points"] if p["signal"]],["B","S"])
        rows[9][4]=None
        self.assertFalse(evaluate(rows)["points"])

    def test_invalid_bars(self):
        good=["2026-01-01",10,6,9,300]
        for bad in (None,[good]*129,[good]*2,[[*good[:4],-1]],[["2026-01-02",9,8,10,1]]):
            with self.assertRaises(ValueError):
                evaluate(bad)


class Contracts(unittest.TestCase):
    def test_ratio_totals_and_zero_denominators(self):
        a=dict(callVolume=10,putVolume=20,callOI=5,putOI=0,oiChange=-3)
        b=dict(callVolume=0,putVolume=10,callOI=0,putOI=20,oiChange=5)
        self.assertIsNone(der.option_totals([b])["oiPCR"])
        t=der.option_totals([a,b])
        self.assertEqual((t["volumePCR"],t["oiPCR"],t["oi"],t["oiChange"]),(3,4,25,2))

    def test_iv_reprices_equal_strike_forward(self):
        # At forward = strike the Black price simplifies to F erf(sigma sqrt(T/8)).
        premium=4000*math.erf(.20*math.sqrt(30/365/8))
        self.assertAlmostEqual(der.implied_vol(4000,premium,premium,30),20)
        self.assertIsNone(der.implied_vol(4000,premium,premium,0))
        self.assertIsNone(der.implied_vol(4000,None,premium,30))

    def test_changes_ignore_expired_contracts(self):
        now=dict(futures=[dict(code='IF2701',net=105)],options=[dict(code='IO2701',iv=19)])
        old=dict(futures=[dict(code='IF2612',net=300),dict(code='IF2701',net=100)],
                 options=[dict(code='IO2612',iv=30)])
        der.changes(now,old)
        self.assertEqual(now["netChange"],5)
        self.assertIsNone(now["options"][0]["ivChange"])

    def test_top20_sides_not_turnover(self):
        root=ET.Element("positionRank")
        for side,value in [(0,1000),(1,50),(2,75)]:
            for rank in range(1,21):
                node=ET.SubElement(root,"data")
                for k,v in dict(instrumentid="IF2701",tradingday=20261218,rank=rank,volume=value,datatypeid=side).items():
                    ET.SubElement(node,k).text=str(v)
        with patch.object(der,"xml",return_value=root):
            self.assertEqual(der.positions("2026-12-18","IF")["IF2701"],dict(long=1000,short=1500,net=500))
            with self.assertRaises(ValueError):
                der.positions("2026-12-17","IF")
        self.assertFalse(der.FUTURE.fullmatch("T2701"))
        self.assertFalse(der.OPTION.fullmatch("ETF2701-C-1000"))


class Markets(unittest.TestCase):
    def test_world_session_preserves_date_break_and_gaps(self):
        t=datetime(2026,12,17,23,59)
        data=world._session([(t,10),(t+timedelta(minutes=2),13)])
        self.assertEqual(data["bars"][2]["time"],"2026-12-18 00:01")
        self.assertIsNone(data["bars"][1]["close"])
        self.assertEqual(data["samples"],2)

    def test_world_weekly_complete_range(self):
        sample=dict(bars=[dict(time="2026-12-14",open=5,close=6,low=4,high=7,volume=10),
                          dict(time="2026-12-18",open=6,close=9,low=5,high=11,volume=20)])
        with patch("world_market._job") as job:
            job.return_value.result.return_value=sample
            b=world.history('kospi','week')['bars'][0]
            self.assertEqual((b['open'],b['close'],b['high'],b['low'],b['volume']),(5,9,11,4,30))
        self.assertEqual(app.app.test_client().get('/api/world-history?code=other').status_code,400)

    def test_us_equity_day_and_session(self):
        meta=dict(symbol='AAPL',currency='USD',exchangeTimezoneName='America/New_York',
                  instrumentType='EQUITY',gmtoffset=-18000,previousClose=8)
        q=dict(open=[9,10],close=[10,11],high=[11,12],low=[8,9],volume=[40,50])
        t=int(datetime(2026,12,18,14,30,tzinfo=timezone.utc).timestamp())
        fixture=dict(chart=dict(result=[dict(meta=meta,indicators=dict(quote=[q]),timestamp=[t,t+60])]))
        with patch.object(feeds,'_json',return_value=fixture):
            d=feeds._us_stock('us.aapl','minute')
            self.assertEqual(d['bars'][0]['time'],'2026-12-18 09:30')
            self.assertEqual(d['quote']['prev'],8)
            self.assertEqual(d['bars'][1]['volume'],50)
            self.assertEqual(feeds._us_stock('us.aapl','day')['bars'][0]['time'],'2026-12-18')
        self.assertEqual(feeds._symbol('US.BRK-B'),'us.brk-b')
        with self.assertRaises(ValueError):
            feeds._symbol("us.aapl?x=1")
        with patch.object(feeds,'_job') as job:
            feeds._market_job("us.aapl","day")
            self.assertIs(job.call_args.args[2],feeds._us_stock)
