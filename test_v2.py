import tempfile
from datetime import date
from pathlib import Path
import unittest
from unittest.mock import patch
import app
import feeds
import monitor
import reporting
import research


class ImportTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)
        self.client=app.app.test_client()
        for p in (patch.object(app,'DATA',self.path),patch.object(research,'DATA',self.path),
                  patch.object(research,'_jobs',return_value={})):
            p.start()
            self.addCleanup(p.stop)

    def upload(self,content,preview=True,token=''):
        return self.client.post('/api/bond-import',json={'csv':content,'token':token,'preview':preview})

    def test_preview_pair_commit_and_backup(self):
        content='\ufeffdate,885007.WI,H00300\n2025-01-03,101,115\n2025-01-10,202,230'
        prev=self.upload(content)
        self.assertEqual(prev.json['count'],2)
        self.assertFalse((self.path/'bond.csv').exists())
        self.assertEqual(self.upload(content,False,prev.json['token']).status_code,200)
        result=self.client.get('/api/weekly').json['items'][1]
        self.assertEqual(result['points'][-1]['gap'],28)
        self.assertAlmostEqual(result['points'][-1]['value'],0)
        self.assertEqual(self.upload(content,False,prev.json['token']).status_code,400)
        newer=content.replace('202,230','203,211')
        self.upload(newer,False,self.upload(newer).json['token'])
        self.assertIn('202.0,230.0',(self.path/'bond.previous.csv').read_text())

    def test_no_invalid_csv_applied(self):
        for source in ['date,885007\n','date,885007\n2020-01-03,NaN',
                       'date,885007\n2025-01-03,23\n2025-01-03,42',
                       'date,885007\n2020-01-04,5','date,885007\n2099-02-08,101',
                       'id,date,value\nbond,2025-01-02,1']:
            self.assertEqual(self.upload(source).status_code,400)
        self.assertFalse((self.path/'bond.csv').exists())

    def test_official_equity_source_and_ranking(self):
        content='date,885007\n2025-03-07,2010\n2025-03-14,2100'
        research._save('weekly',{'H00300':{'values':{'2025-03-07':[2200,0],'2025-03-14':[2110,0]}}})
        res=self.upload(content)
        self.assertFalse(res.json['paired'])
        self.upload(content,False,res.json['token'])
        self.assertEqual(self.client.get('/api/weekly').json['items'][1]['points'][-1]['gap'],10)


class MarketTest(unittest.TestCase):
    def test_local_recap_marks_etf_lag_without_mixing_days(self):
        report=reporting.local({"市场":{"date":"2026-12-17"},"ETF":{
            "沪深300":[dict(date="2026-12-16",flow=697.88)],
            "科创50":[dict(date="2026-12-17",flow=1.23)],"创业板指":[]}})
        self.assertIn("沪深300（最近 2026-12-16）",report)
        self.assertIn("创业板指（缺数据）",report)
        self.assertIn("科创50 +1.23 亿",report)
        self.assertNotIn("697.88",report)

    @patch('monitor.requests.get')
    def test_batch_one_request_separate_timestamps(self,get):
        codes=['sz'+str(i) for i in range(300001,300010)]
        def quote(i,c):
            row=['']*31
            row[1:7]=['示例',c[2:],str(i+1),'10','10','750']
            row[30]="20251215103000"
            return 'v_'+c+'="'+'~'.join(row)+'";'
        get.return_value.content='\n'.join(quote(i,c) for i,c in enumerate(codes)).encode('gbk')
        with patch.object(monitor,'streams',{}),patch.object(monitor.pool,'submit',side_effect=lambda f,*args:f(*args)):
            monitor.watch_many(codes,60)
            rows=monitor.watch_many(codes,60)
        get.assert_called_once()
        self.assertEqual([q['price'] for q in rows],list(range(1,10)))

    @patch('feeds._json')
    def test_five_year_request(self,fetch):
        fetch.return_value={'chart':{'result':[dict(meta={},timestamp=[1717755600],indicators={
            'quote':[dict(open=[10],close=[10],high=[10],low=[10],volume=[0])]})]}}
        for k in ('btc','gold'):
            feeds._world(k,'day')
            self.assertIn('range=5y',fetch.call_args.args[0])

    def test_focus_requires_both_lists_and_positive_change(self):
        def rows(values):return [dict(name=name,value=val) for name,val in values.items()]
        r=dict(strong=rows(dict(A=8,B=6,C=1,D=-2)),inflow=rows(dict(B=100,D=22,A=9)))
        self.assertEqual([x['name'] for x in reporting.focus(r)],['B','A'])
        r.update(date='2026-01-02',source='离线样本',stockInflow=[dict(name='样本甲',change=-1,value=3)])
        data=reporting.local({'市场':r})
        self.assertIn('样本甲',data)
        self.assertIn('重点方向',data)
        self.assertIn('1 至 4 周',data)
        self.assertIn('个股净额',reporting.PROMPT)
        self.assertNotIn('600字以内',reporting.PROMPT)
