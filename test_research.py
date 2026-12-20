"""Offline tests for source units, calculations, cache safety and CSV overrides."""
import io
import json
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import research as r


class ResearchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        where = patch.object(r, "DATA", Path(tmp.name))
        where.start()
        self.addCleanup(where.stop)

    def test_removed_demo_modes(self):
        for getter in (r.weekly, r.funds):
            with self.assertRaises(TypeError):
                getter(demo=True)

    @patch("research._jobs", return_value={})
    def test_missing_data_does_not_turn_into_simulation(self, _):
        for result in [r.funds(), r.weekly()]:
            self.assertFalse(result["demo"])
            self.assertTrue(result["errors"])
            self.assertFalse(any(i["points"] for i in result["items"]))
        self.assertEqual(r.funds()["ratio"], [])

    @patch("research._jobs", return_value={})
    def test_stale_cache_disclosed(self, _):
        r._save("weekly", {"buffett": {"fetched": time.time() - 86400,
                                       "values": {"2025-10-13": 72}}})
        result = r.weekly()
        self.assertEqual(result["items"][0]["points"], [{"date": "2025-10-13", "value": 72}])
        self.assertIn("更新失败", result["errors"][0])

    def test_weekly_same_day_and_no_future_rate(self):
        th, fri, tue, wed = "2025-01-02", "2025-01-03", "2025-01-07", "2025-01-08"
        data = {"000300": {th: [110, 12], fri: [100, 10], tue: [103, 20]},
                "buffett": {th: 99, fri: 95, tue: 90},
                "yield1": {fri: 1.5, tue: 2, wed: 2.2},
                "fed": {th: 4.5, wed: 4.25},
                "cyb": {fri: 1000, tue: 900}, "000922": {fri: [2000, 10], wed: [1850, 10]}}
        data["H00300"] = {fri: [1000, 0], tue: [1030, 0]}
        data["885007"] = {fri: 2000, tue: 2020}
        rows = r._week_points(data)
        self.assertEqual([row["value"] for row in rows["bond"]], [0, 2])
        self.assertEqual(rows["bond"][-1]["gap"], -990)
        self.assertEqual(rows["dividend"], [{"date": fri, "value": .5}])
        self.assertEqual(rows["fed"][-1], {"date": tue, "value": 4.5, "value2": 900})
        self.assertEqual(rows["spread"][-1], {"date": tue, "value": 3})
        self.assertEqual([p["value"] for p in rows["buffett"]], [95, 90])

    def test_daily_flow_excludes_price_returns_and_skips_missing_days(self):
        d1, d2, d3, d4 = "2025-01-02", "2025-01-03", "2025-01-06", "2025-01-07"
        raw = dict(calendar=[d1, d2, d3, d4], caps={}, groups={"000300": ["a", "b"]},
                   shares={d1: {"a": 20, "b": 10}, d2: {"a": 21, "b": 8}, d4: {"a": 23, "b": 12}},
                   nav={d1: {"a": 9, "b": 7}, d2: {"a": 4, "b": 3}, d4: {"a": 5, "b": 4}})
        rows, ratio = r._aggregate(raw)
        self.assertFalse(ratio)
        self.assertEqual(rows["000300"], [{"date": d2, "shares": 29, "flow": -2, "count": 2}])
        del raw["nav"][d2]["b"]
        self.assertFalse(r._aggregate(raw)[0]["000300"])

    def test_new_listing_does_not_invalidate_prior_dates(self):
        days = ["2025-01-02", "2025-01-03", "2025-01-06", "2025-01-07"]
        old, new = {"000300": ["a"]}, {"000300": ["a", "b"]}
        raw = dict(calendar=days, caps={}, groups=new, nav={},
                   baskets={"0001-01-01": old, days[2]: new},
                   shares={d: ({"a": 5} if d < days[2] else {"a": 5, "b": 2}) for d in days})
        result = r._aggregate(raw)[0]["000300"]
        self.assertEqual([p["date"] for p in result], [days[1], days[3]])
        self.assertEqual([p["shares"] for p in result], [5, 7])

    @patch("research._fetch")
    def test_exchange_units(self, get):
        date = "2025-01-02"
        get.return_value.json.return_value = {
            "result": [{"STAT_DATE": date, "SEC_CODE": "510300", "TOT_VOL": "6000000"}]}
        self.assertEqual(r._sh_shares(date)["510300"], 600)
        xlsx = io.BytesIO()
        with zipfile.ZipFile(xlsx, "w") as z:
            z.writestr("xl/worksheets/sheet1.xml",
                       '<row><t>基金规模(份)</t></row>'
                       '<row><t>2025-01-02</t><t xml:space="preserve">159919  </t>'
                       '<t>沪深300ETF嘉实</t><t>21400000000.00</t></row>')
        get.return_value.content = xlsx.getvalue()
        self.assertEqual(r._sz_shares(date, date)[date]["159919"], 214)

    @patch("research._jobs", side_effect=AssertionError("CSV covers all requested data"))
    def test_offline_csv_inputs(self, _):
        (r.DATA / "funds.csv").write_text("id,date,shares,flow\n" +
            "".join(f"{k},2025-01-02,112.43,-3.2\n" for k in r.GROUPS))
        (r.DATA / "ratio.csv").write_text("date,cap,510300,510310,159919,510330\n2025-01-02,1000,5,3,1,1\n")
        (r.DATA / "weekly.csv").write_text("id,date,value,value2\n" +
            "".join(f"{k},2025-01-02,4.5,2050\n" for k in r.WEEKLY if k != "bond"))
        (r.DATA / "bond.csv").write_text("date,885007,H00300\n2025-01-03,4210,5274\n")
        funds, weekly = r.funds(), r.weekly()
        self.assertEqual(funds["ratio"][0]["value"], 1)
        self.assertEqual([e["code"] for e in funds["ratio"][0]["etfs"]], list(r.TOP))
        self.assertEqual(funds["items"][0]["points"][0]["flow"], -3.2)
        self.assertEqual(weekly["items"][1]["points"][0]["gap"], 1064)
        self.assertEqual(weekly["items"][3]["points"][0]["value2"], 2050)
        self.assertEqual(funds["errors"] + weekly["errors"], [])

    @patch("research._jobs", return_value={})
    def test_invalid_import_is_never_partially_used(self, _):
        (r.DATA / "weekly.csv").write_text("id,date,value\nbond,2025-01-03,1\nbond,2025-01-10,NaN\n")
        result = r.weekly()
        self.assertIn("第 3 行", result["errors"][0])
        self.assertFalse(result["items"][1]["points"])


if __name__ == "__main__":
    unittest.main()
