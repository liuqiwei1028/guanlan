"""Checks for the long history, total-return and Wind weekly pipeline."""
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import research as r


class WeeklyUpgradeTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for mock in (patch.object(r, "DATA", Path(tmp.name)), patch.object(r, "_jobs", return_value={})):
            mock.start()
            self.addCleanup(mock.stop)

    def test_weekly_does_not_cut_history_to_five_years(self):
        start = date(2000, 1, 7)
        dates = [(start + timedelta(weeks=i)).isoformat() for i in range(1050)]
        (r.DATA / "weekly.csv").write_text("id,date,value\n"+"".join(
            f"buffett,{d},82.1\n" for d in dates), encoding="utf-8")
        points = r.weekly()["items"][0]["points"]
        self.assertEqual([x["date"] for x in points], dates)

    def test_early_period_only_has_actual_annual_observations(self):
        sample = r._week_points({"annual": True, "buffett": {"2005-04-08": 23.7707}})["buffett"]
        self.assertEqual([x["date"] for x in sample if x.get("frequency") == "year"],
                         [str(y)+"-12-31" for y in range(2000, 2005)])
        self.assertEqual(len(sample), 6)
        self.assertAlmostEqual(sample[0]["value"], 47456/89677.1*100, places=4)

    def test_old_price_and_three_fund_cache_are_not_a_bond_index(self):
        days = {"2025-01-03": 1.03, "2025-01-10": 1.1}
        old = {k: {"values": days} for k in ("110007", "000171", "485111")}
        old["000300"] = {"values": {d: [1000, 12] for d in days}}
        old["H00300"] = {"values": {d: [1100, 12] for d in days}}
        r._save("weekly", old)
        (r.DATA / "weekly.csv").write_text("id,date,value\nbond,2025-01-03,0.9\n", encoding="utf-8")
        d = r.weekly()
        self.assertEqual(d["items"][1]["points"], [])
        self.assertEqual(d["items"][1]["totalHistory"][-1]["value"], 1100)
        self.assertTrue(any("旧版" in err for err in d["errors"]))

    def test_bond_csv_uses_actual_common_dates_and_fixed_base(self):
        (r.DATA / "bond.csv").write_text(
            "date,885007.WI\n2025-01-02,2000\n2025-01-03,2010\n2025-01-10,2020\n"
            "2025-01-16,2150\n2025-01-17,2200\n", encoding="utf-8-sig")
        r._save("weekly", {"H00300": {"values": {
            "2025-01-02": [1000, 10], "2025-01-03": [1100, 12],
            "2025-01-09": [1010, 10], "2025-01-17": [1200, 10]}}})
        item = r.weekly()["items"][1]
        self.assertEqual(item["baseDate"], "2025-01-02")
        self.assertEqual([x["date"] for x in item["points"]], ["2025-01-03", "2025-01-17"])
        self.assertEqual(item["points"][0]["value"], 9.5)
        self.assertEqual(item["points"][-1], dict(date="2025-01-17", total=1200, debt=2200,
                                                 totalBase=1200, debtBase=1100, gap=-1000, value=10))

    def test_malformed_bond_file_never_partially_applied(self):
        for bad in ("0", "NaN", "inf", "-20", ""):
            (r.DATA / "bond.csv").write_text(
                "date,885007,H00300\n2025-01-02,2000,1000\n2025-01-03,"+bad+",1100\n")
            response = r.weekly()
            self.assertEqual(response["items"][1]["points"], [])
            self.assertTrue(any("bond.csv" in s for s in response["errors"]))

    @patch("research._fetch")
    def test_csi_discards_synthetic_pre_inception_quote(self, fetch):
        fetch.return_value.json.return_value = {"data": [
            {"tradeDate": d, "indexCode": "H00300", "close": 1000}
            for d in ("20000101", "20041231")]}
        self.assertEqual(r._csi("H00300"), {"2004-12-31": [1000, 0]})
