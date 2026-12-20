import unittest
from datetime import date, timedelta
from unittest.mock import patch
import vip_tracking as t


class Tracking(unittest.TestCase):
    def setUp(self):
        self.days=[(date(2026,1,1)+timedelta(days=i)).isoformat() for i in range(25)]
        self.bars=[dict(time=d,open=i+9,high=i+11,low=i+9,close=i+10,volume=i+100)
                   for i,d in enumerate(self.days)]

    def test_order_bucket_is_not_all_orders(self):
        sample=[dict(opendate=d,r0_net="5",netamount="-100") for d in self.days]
        with patch.object(t,"get_json",return_value=sample):
            self.assertEqual(t.main_flow("sz000001")[self.days[-1]],5)

    def test_price_signals(self):
        self.assertEqual(t.run_length(self.bars,self.days),24)
        self.assertEqual(t.run_length(self.bars[:-3]+self.bars[-2:],self.days),1)
        full=dict.fromkeys(self.days,1)
        a=t.analyze(self.bars,full)
        self.assertAlmostEqual(a["cost"],29.5)
        self.assertEqual(a["target"],[36,38])
        self.assertTrue(a["invalid"]<min(a["entry"])<=max(a["entry"])<=34)
        del full[self.days[-1]]
        a=t.analyze(self.bars,full)
        self.assertIsNone(a["cost"])
        self.assertIsNotNone(a["proxy"])
        self.bars[-1].update(high=34,low=34,open=34)
        self.assertIsNone(t.analyze(self.bars,full)["entry"])

    def test_sector_needs_both_flow_and_news(self):
        for i,b in enumerate(self.bars):
            b.update(close=1+i*.001,volume=100 if i<20 else 125)
        shares={d:{"512480":100+i} for i,d in enumerate(self.days)}
        news=[dict(title="芯片",time=self.days[-1])]
        def calculate():
            return t.sector("512480",self.bars,self.days,shares,news,self.days[-7])
        self.assertEqual(calculate()["state"],"蓄势观察")
        news.clear()
        self.assertNotEqual(calculate()["state"],"蓄势观察")
        del shares[self.days[-2]]
        self.assertIsNone(calculate()["recent"])
        self.assertEqual(calculate()["state"],"数据不足")

    def test_limit_fallback_excludes_broken_streak(self):
        data={"date":"20260121","info":[dict(code="600001",name="样本",high_days="3天3板"),
                                        dict(code="600002",name="样本",high_days="3天2板")]}
        with patch.object(t,"em_limits",side_effect=ValueError), patch.object(t,"get_json",return_value={"data":data}):
            self.assertEqual(list(t.limits("2026-01-21")),["sh600001"])
            with self.assertRaises(ValueError):
                t.limits("2026-01-20")
