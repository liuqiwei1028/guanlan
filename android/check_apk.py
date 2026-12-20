"""Exercise exactly the APK's Python packages, assets and data in an isolated host process."""
import json, sys, hashlib, os, re, time
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
from io import BytesIO
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

apk = Path(__file__).resolve().parent/'build/guanlan.apk'

def unpack(root):
    with ZipFile(apk) as z:
        assert z.testzip() is None
        cfg=json.loads(z.read("assets/chaquopy/build.json"))
        for name,digest in cfg["assets"].items():
            content=z.read("assets/chaquopy/"+name)
            assert hashlib.sha1(content).hexdigest()==digest
            if name.endswith('.imy'):
                with ZipFile(BytesIO(content)) as sub:
                    assert sub.testzip() is None
                    if name in ('app.imy','requirements-common.imy'):
                        assert not any(n.endswith(('.pyd','.exe','.dll')) for n in sub.namelist())
                        sub.extractall(root/'modules')
            if name=="cacert.pem":
                (root/'cacert.pem').write_bytes(content)
        for abi in ("arm64-v8a","armeabi-v7a","x86_64"):
            for name in ['libcrypto_chaquopy','libssl_chaquopy','libsqlite3_chaquopy','libcrypto_python','libssl_python','libsqlite3_python','libpython3.11','libpython3','libchaquopy_java']:
                assert z.read('lib/'+abi+'/'+name+'.so').startswith(b'\x7fELF')
            assert z.read('assets/chaquopy/bootstrap-native/'+abi+'/java/chaquopy.so').startswith(b'\x7fELF')
        for name in z.namelist():
            if name.startswith("assets/seeds/"):
                dest=root/'data/cache'/Path(name).name
                dest.parent.mkdir(parents=True,exist_ok=True)
                dest.write_bytes(z.read(name))
        html=z.read('assets/static/index.html').decode()
        for name in re.findall(r'(?:href|src)="(/static/[^"]+)"',html):
            assert 'assets'+name in z.namelist()
    sys.path.insert(0,str(root/'modules'))
    for k in ['MARKET_AI_KEY','MARKET_AI_MODEL','MARKET_AI_URL']:
        os.environ.pop(k,None)
    import phone
    phone.initialize(str(root))
    return phone

def check(root):
    phone=unpack(root)
    import research, requests, flask
    for mod in [phone,requests,flask,research]:
        assert Path(mod.__file__).is_relative_to(root)
    def call(path, payload=None):
        return json.loads(phone.call(path,json.dumps(payload,ensure_ascii=False) if payload is not None else ""))
    with patch("requests.sessions.Session.request",side_effect=ConnectionError("offline")):
        assert call('health')==dict(app='guanlan',version='2.3.2')
        assert call('ai')['ready'] is False
        assert 'error' in call('ai',dict(url="http://localhost",key="dummy",model="dummy"))
        with ThreadPoolExecutor(4) as pool:
            weekly,funds,recap,demo=list(pool.map(call,['weekly','funds','review?date=2026-12-17','weekly?demo=1']))
        assert not demo['demo'] and demo['items']==weekly['items']
        assert call('account',{'action':'profile'})['uid'] is None
        assert len(funds['items'])==5
        assert len(recap["stockInflow"])==10
        index=weekly['items'][1]
        assert len(index['points'])>=1120 and index['mode']=='cal'
        print('Offline APK resources:',index['points'][-1],len(funds['ratio']),recap['date'])
        assert call('bond-source',{'mode':'core'})['mode']=='core'
        assert call('weekly')['items'][1]['mode']=='core'
        raw='date,885007.WI,H00300\n2026-12-16,5000,6000'
        preview=call('bond-import',dict(csv=raw,preview=True))
        assert preview['count']==1
        call('bond-import',dict(csv=raw,token=preview['token']))
        assert call('weekly')['items'][1]['points'][0]['gap']==1000
        call('bond-source',{'mode':'cal'})
        assert call('weekly')['items'][1]['mode']=='cal'
        report=call('report',dict(date=recap['date'],ai=False))
        assert "网站重建" in report["content"]
        print('Local report:',len(report["content"]))
    if '--online' in sys.argv:
        with ThreadPoolExecutor(4) as pool:
            for key,data in zip(('quotes','news','stock','gold'),pool.map(call,('quotes','news','history?code=sz300750','history?code=gold'))):
                count=len(data.get('bars',data.get('items',[])))
                print(key,count,str(data.get('error',''))[:90])
                assert count
        for path in ("history?code=us.aapl&period=day","history?code=us.aapl&period=minute",
                     "world-history?code=nq&period=minute","world-history?code=kospi&period=week"):
            data=call(path)
            print(path,len(data.get('bars',[])))
            assert data.get('bars')
    print("PASS")
if __name__=='__main__':
    with TemporaryDirectory() as tmp:check(Path(tmp))
