"""Offline checks for the designated website, CSV selection and report provenance."""
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import app
import bond_site
import reporting
import research as r


def fixture():
    # The two final records belong to the same ISO week.
    return dict(dates=["2004-12-31","2024-09-13","2026-12-11","2026-12-15","2026-12-16"],
                hs300=[1000,4512.07,6013.65,6016.46,6023.07],
                bond_cal=[1000,4528.53,5125.17,5130.88,5124.80],
                bond_core=[1000,3100,3549.55,3553.47,3548.53],
                meta={"generated_at":"2026-12-16 22:48:54","hs300_last":"2026-12-16"})


class SiteTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)
        for p in (patch.object(app,"DATA",self.path),patch.object(r,"DATA",self.path),
                  patch.object(r,"_today",return_value=date(2026,12,17)),
                  patch.object(r,"_jobs",return_value={}),patch.object(r,"_fetch")):
            p.start()
            self.addCleanup(p.stop)
        self.client=app.app.test_client()

    def select(self,mode):
        return self.client.post('/api/bond-source',json={'mode':mode})

    def weekly(self):
        return self.client.get('/api/weekly').json["items"][1]

    def seed(self):
        r._fetch.return_value.json.return_value=fixture()
        r._jobs.return_value={"bondSite":r._fetch_bond_site()}
        r._fetch.assert_called_with(bond_site.DATA_URL, bond_site.URL)
        result=self.weekly()
        r._jobs.return_value={}
        return result

    def test_defaults_to_calibrated_series_and_stock_minus_bond(self):
        item=self.seed()
        self.assertEqual(item["mode"],"cal")
        self.assertIn("重建",item["source"])
        self.assertEqual(item["baseDate"],"2004-12-31")
        self.assertEqual(item["generatedAt"],"2026-12-16 22:48:54")
        self.assertEqual(item["dailyCount"],5)
        self.assertEqual(len(item["points"]),4)
        self.assertEqual([p["gap"] for p in item["points"]],[0,-16.46,888.48,898.27])
        self.assertEqual(item["points"][-1]["value"],89.827)
        self.assertEqual(item["points"][-1]["debt"],5124.80)
        self.assertFalse((self.path/"bond.csv").exists())

    def test_switch_and_import_do_not_mix_data(self):
        item=self.seed()
        self.assertEqual(self.select("csv").status_code,400)
        self.assertEqual(self.select("other").status_code,400)
        self.assertEqual(self.select("core").status_code,200)
        self.assertEqual(self.weekly()["points"][-1]["debt"],3548.53)
        content="date,885007.WI,H00300\n2024-09-13,4500,4512.07"
        preview=self.client.post('/api/bond-import',json=dict(csv=content,preview=True))
        self.assertEqual(self.weekly()["mode"],"core")
        done=self.client.post('/api/bond-import',json=dict(csv=content,token=preview.json["token"]))
        self.assertEqual(done.status_code,200)
        self.assertEqual(self.weekly()["mode"],"csv")
        self.assertEqual(len(self.weekly()["points"]),1)
        self.assertEqual(self.select("cal").status_code,200)
        self.assertTrue(self.weekly()["hasCsv"])
        self.assertEqual(self.weekly()["points"],item["points"])
        self.assertEqual(self.select("csv").status_code,200)
        self.assertEqual(self.weekly()["points"][0]["debt"],4500)

    def test_bad_snapshots_rejected(self):
        for key,value in [("bond_cal",[1000]),("bond_core",None),("hs300",[1000,2,0,4,5]),
                          ("bond_cal",[1000,2,float('nan'),4,5]),("dates",["2004-12-31"]*5),
                          ("meta",{"hs300_last":"2026-12-17"})]:
            with self.subTest(key=key):
                with self.assertRaises((ValueError, TypeError)):
                    bond_site.validate({**fixture(),key:value},r._today())
        with self.assertRaises(ValueError):
            bond_site.validate(fixture(),date(2026,12,15))

    def test_bad_update_cannot_roll_back_history(self):
        item=self.seed()
        cached=r._read("weekly")
        cached["bondSite"]["fetched"]=0
        r._save("weekly",cached)
        older=fixture()
        for k in ("dates","hs300","bond_cal","bond_core"):
            older[k].pop(2)
        r._jobs.return_value={"bondSite":older}
        response=r.weekly()
        self.assertEqual(response["items"][1]["points"],item["points"])
        self.assertTrue(any("二级债基网站更新失败" in x for x in response["errors"]))
        self.assertEqual(len(r._read("weekly")["bondSite"]["values"]["dates"]),5)
        r._jobs.return_value={}
        self.assertEqual(self.weekly()["points"],item["points"])

    def test_new_snapshot_replaces_historical_revisions(self):
        self.seed()
        cached=r._read("weekly")
        cached["bondSite"]["fetched"]=0
        r._save("weekly",cached)
        revised=fixture()
        revised["bond_cal"][1]=4510
        revised["meta"]["generated_at"]="2026-12-17 22:44:00"
        r._jobs.return_value={"bondSite":revised}
        self.assertEqual(self.weekly()["points"][1]["gap"],2.07)
        self.assertEqual(self.select("core").status_code,200)
        self.assertEqual(self.weekly()["points"][1]["debt"],3100)

    def test_report_source_and_cutoff(self):
        self.seed()
        with patch.object(r,"funds",return_value={"items":[]}):
            ctx=app.research_context("2026-12-11")
        self.assertEqual(ctx["二级债基口径"]["mode"],"cal")
        text=reporting.local({**ctx,"市场":{"date":"2026-12-11"}})
        self.assertIn("网站重建",text)
        self.assertIn("888.48",text)
        self.assertNotIn("898.27",text)
        self.assertIn("重建",reporting.PROMPT)

    def test_bundled_snapshot_is_aligned(self):
        import json
        path=Path(__file__).resolve().parent/"seeds"/"research-weekly.json"
        archive=json.loads(path.read_text(encoding="utf-8"))
        data=bond_site.validate(archive["bondSite"]["values"],date.max)
        eq,debt=bond_site.levels(data,"cal")
        weeks=r._bond_points(eq,debt)
        self.assertGreaterEqual(len(weeks),1120)
        self.assertEqual(weeks[0]["gap"],0)
        self.assertEqual(weeks[-1]["date"],data["dates"][-1])
        self.assertEqual(weeks[-1]["gap"],round(data["hs300"][-1]-data["bond_cal"][-1],6))
