"""Regression tests for multi-year ETF histories, cohort changes and CSV priority."""
from datetime import date, timedelta
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
import tempfile
import time

import research as r


class FundHistoryTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patcher = patch.object(r, "DATA", Path(tmp.name))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_calendar_keeps_2010_when_new_data_arrives(self):
        days = [(date(2010, 1, 4) + timedelta(days=i)).isoformat() for i in range(4500)]
        merged = r._fund_calendar(["2009-12-31", *days], ["2026-12-16", days[0]])
        self.assertEqual(merged, days + ["2026-12-16"])

    def test_trackers_are_only_included_after_conversion_with_comparable_prior(self):
        days = ["2023-02-21", "2023-02-22", "2023-02-23", "2023-02-24"]
        raw = dict(groups={"000016": ["510050", "510190"]}, calendar=days,
                   caps={}, nav={}, shares={d: {"510050": 10, "510190": 3} for d in days},
                   partial={"000016": [[days[0], days[1]]]})
        r._archive_baskets(raw, days[-1])
        rows = r._aggregate(raw)[0]["000016"]
        self.assertEqual([v["shares"] for v in rows], [10, 13, 13])
        self.assertTrue(rows[0]["partial"])
        self.assertNotIn("partial", rows[1])
        self.assertEqual(rows[1]["flow"], 0)
        del raw["shares"][days[2]]["510190"]
        self.assertEqual(len(r._aggregate(raw)[0]["000016"]), 1)

    def test_csv_history_from_2010_is_not_truncated(self):
        lines = ["id,date,shares,flow"]
        for i in range(1000):
            day = date(2010, 1, 4) + timedelta(days=i)
            lines.extend(f"{k},{day},123,-0.25" for k in r.GROUPS)
        (r.DATA / "funds.csv").write_text("\n".join(lines))
        (r.DATA / "ratio.csv").write_text(
            "date,cap,510300,510310,159919,510330\n2014-01-02,1000,1,2,3,4")
        with patch.object(r, "_fund_raw", side_effect=AssertionError("unexpected network call")):
            result = r.funds()
        self.assertEqual(result["items"][0]["points"][0]["date"], "2010-01-04")
        self.assertTrue(all(len(x["points"]) == 1000 for x in result["items"]))
        self.assertEqual(result["ratio"][0]["value"], 1)

    def test_live_refresh_preserves_historical_cache(self):
        days = [(date(2012, 1, 4) + timedelta(days=i)).isoformat() for i in range(800)]
        sample = {"000016": ["510050"]}
        raw = dict(calendar=days, shares={d: {"510050": 12} for d in days}, caps={},
                   nav={}, groups=sample, fetched=time.time() - 1000, archive={"a": True})
        r._archive_baskets(raw, days[-1])
        r._save("funds", raw)
        with patch.object(r, "_jobs", return_value={"交易日": {"2026-01-05": 1}}):
            reloaded = r._fund_raw([])
        self.assertEqual(len(reloaded["calendar"]), 801)
        self.assertIn("archive", reloaded)
        self.assertEqual(r._aggregate(reloaded)[0]["000016"][0]["date"], "2012-01-05")
