"""Offline tests. Stub the provider boundary to make examples deterministic."""
from concurrent.futures import Future
from datetime import datetime, timezone
import unittest
from unittest.mock import patch

import feeds


class FeedsTest(unittest.TestCase):
    def test_codes_and_validation(self):
        for source, expected in [
            ("SH000300", "sh000300"), ("000001", "sz000001"), ("600519", "sh600519"),
            ("920001", "bj920001"), ("bk0475", "BK0475"), ("BTC", "btc")
        ]:
            self.assertEqual(feeds._symbol(source), expected)
        with patch.object(feeds, "_market_job") as scheduler:
            self.assertTrue(feeds.history("000001,sz000002")["error"])
            self.assertTrue(feeds.history("sh000300", "year")["error"])
            scheduler.assert_not_called()

    def test_china_intraday_session_and_units(self):
        q = [""] * 36
        q[1:6] = ["指数", "000001", "12.21", "12", "12.01"]
        q[6], q[30], q[33], q[34], q[35] = "29", "20250915160155", "13", "11", "12.21/29/34980"
        sample = {"data": {"sh000001": {"qt": {"sh000001": q}, "data": {
            "date": "20250915", "data": [
                "0930 12.01 8 9600", "0931 12.12 24 28800", "1500 12.21 29 34980",
                "1530 12.21 30 36201",
            ]}}}}
        with patch.object(feeds, "_json", return_value=sample):
            result = feeds._cn_minute("sh000001")
        bars, quote = result["bars"], result["quote"]
        self.assertEqual([b["volume"] for b in bars], [800, 1600, 500])
        self.assertEqual([b["amount"] for b in bars], [9600, 19200, 6180])
        self.assertEqual(quote["volume"], sum(b["volume"] for b in bars))
        self.assertEqual(quote["amount"], sum(b["amount"] for b in bars))
        self.assertEqual(quote["spark"], [12.01, 12.12, 12.21])
        self.assertEqual((quote["time"], quote["pct"]), ("2025-09-15 16:01:55", 1.75))
        self.assertEqual(bars[-1]["time"], "2025-09-15 15:00")

    def test_kline_sorting_and_no_missing_amount_fabrication(self):
        d = feeds._bars([["2025-01-02", "10", "11", "12", "9", "23"],
                         ["2025-01-01", "10", "11", "12", "9", "20", "22000"],
                         ["2025-01-03", "10", None, "12", "9", "10"]])
        self.assertEqual(len(d), 2)
        self.assertEqual(d[0]["amount"], 22000)
        self.assertEqual(d[1]["volume"], 2300)
        self.assertIsNone(d[1]["amount"])

    def test_beijing_full_session_fallback_already_in_shares(self):
        tencent = {"data": {"bj920001": {"qt": {"bj920001": ["", "北交测试"]},
                                        "day": [["2025-11-14", "8", "9", "10", "7", "31"]]}}}
        sina = [{"day": "2025-11-14", "open": 8, "close": 9, "high": 10, "low": 7, "volume": 3110}]
        with patch.object(feeds, "_json", side_effect=[tencent, sina]):
            result = feeds._china("bj920001", "day")
        self.assertEqual(result["bars"][0]["volume"], 3110)
        self.assertIn("不复权", result["source"])

    def test_index_without_spark_uses_batch_quote(self):
        backup, job = Future(), Future()
        backup.set_result({"sh000001": {"code": "sh000001", "price": 3432, "spark": []}})
        job.set_exception(ValueError("minute series missing"))
        with patch.object(feeds, "_job", return_value=backup), patch.object(feeds, "_market_job", return_value=job):
            result = feeds.quotes()
        self.assertEqual(result["items"], [{"code": "sh000001", "price": 3432, "spark": []}])
        self.assertNotIn("sh000001", str(result["errors"]))

    def test_world_intraday_timezone_and_no_lot_conversion(self):
        stamp = int(datetime(2025, 1, 1, 23, tzinfo=timezone.utc).timestamp())
        data = {"timestamp": [stamp],
                "meta": {"previousClose": 101, "regularMarketTime": stamp,
                         "regularMarketPrice": 102, "regularMarketDayHigh": 107,
                         "regularMarketDayLow": 98, "regularMarketVolume": 29},
                "indicators": {"quote": [{"open": [100], "high": [107], "low": [98],
                                         "close": [102], "volume": [29]}]}}
        with patch.object(feeds, "_json", return_value={"chart": {"result": [data]}}):
            result = feeds._world("gold", "minute")
        self.assertEqual(result["quote"]["time"], "2025-01-02 07:00:00")
        self.assertEqual(result["bars"][0]["volume"], 29)

    def test_news_tags_html_and_duplicate_ids(self):
        rows = [{"id": 1, "create_time": "2025-11-07 00:02:03",
                 "rich_text": "<b>【重要消息】</b> 央行公布决议", "tag": [{"name": "焦点"}]},
                {"id": 2, "create_time": "2025-11-06 23:59:11", "rich_text": "美联储发布会议纪要。"}]
        with patch.object(feeds, "_json", return_value={
            "result": {"data": {"feed": {"list": [rows[1]]+rows}}}
        }):
            items = feeds._sina_news()
        self.assertEqual(len(items), 2)
        self.assertEqual([x["category"] for x in items], ["国内", "国际"])
        self.assertEqual(items[0]["title"], "重要消息")
        self.assertTrue(all(i["important"] for i in items))

    def test_newer_revision_of_focus_story_wins(self):
        stream, focus = Future(), Future()
        stream.set_result([dict(id="sina-17", time="2025-03-15 09:30:00", title="新版")])
        focus.set_result([dict(id="sina-17", time="2025-03-15 09:30:00", title="初稿")])
        with patch.object(feeds, "_job", side_effect=[stream, focus]):
            item, = feeds.news()["items"]
        self.assertEqual(item["title"], "新版")

    def test_published_and_zero_values(self):
        rows = [{"INDICATOR_ID": "EMG00000733", "PUBLISH_DATE": "2025-11-01",
                 "VALUE": None, "PRE_VALUE": 0, "REPORT_DATE_CH": "2025年10月"},
                {"INDICATOR_ID": "EMG00000733", "PUBLISH_DATE": "2025-10-01",
                 "VALUE": 0, "PRE_VALUE": -0.2, "REPORT_DATE_CH": "2025年09月"}]
        with patch.object(feeds, "_json", return_value={"result": {"data": rows}}):
            data = feeds._us()
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]["value"], 0)
        self.assertEqual(data[0]["report"], "2025年09月")
        self.assertTrue(data[0]["dateOnly"])

    def test_bis_uses_last_change_and_skips_non_trading_days(self):
        sample = (b"REF_AREA,TIME_PERIOD,OBS_VALUE\nGB,2025-05-01,4.5\nGB,2025-05-02,NaN\n"
                  b"GB,2025-05-03,4.25\nGB,2025-05-04,4.25\n")
        with patch.object(feeds, "_get", return_value=sample):
            row, = feeds._bis()
        self.assertEqual((row["prev"], row["value"]), (4.5, 4.25))
        self.assertIn("2025-05-03", row["summary"])
        self.assertIn("-25", row["summary"])

    def test_partial_results_do_not_expose_provider_errors(self):
        ok, bad, slow = Future(), Future(), Future()
        ok.set_result([{"id": 10}])
        bad.set_exception(ValueError("internal diagnostic"))
        result = feeds._collect({"OK": ok, "A": bad, "B": slow}, timeout=0)
        self.assertEqual(result["items"], [{"id": 10}])
        self.assertEqual(len(result["errors"]), 2)
        self.assertNotIn("internal diagnostic", str(result))


if __name__ == "__main__":
    unittest.main()
