"""Assemble a private development snapshot using only approved paths."""
import hashlib
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import os

root=Path(__file__).resolve().parent
os.chdir(root)
dist=Path('Guanlan-Dev-2.3.2.zip')
win=Path('观澜投研 2.1.0')
mobile=Path('观澜投研 安卓版')
files=[Path(n) for n in """
app.py world_market.py flow_signal.py derivatives.py vip_tracking.py hosted.py admin_service.py account_client.py account_server.py requirements-server.txt ACCOUNTS.md bond_import.py bond_site.py desktop.py feeds.py monitor.py recap.py reporting.py research.py technical.py
requirements.txt requirements-dev.txt start_dev.py Start-Dev.cmd build.ps1 make_transfer.py .gitignore
HANDOFF.md README.md
seeds/recap.json seeds/recap_breadth.json seeds/research-funds.json seeds/research-weekly.json
android/.gitignore android/AndroidManifest.xml android/build.ps1 android/build.py android/check_apk.py
android/check_bridge.js android/fetch.py android/MainActivity.java android/UpdateRelease.java android/AppUpdate.java android/UpdateProvider.java android/update-notes.txt android/UpdateReleaseTest.java android/phone.css android/phone.js
android/phone.py android/preview.py android/requirements.txt android/transfer-signing.ps1
""".split()]
files.extend(sorted(Path('.').glob('test_*.py')))
files.extend(Path('deploy')/f for f in ['README.md','nginx.conf','guanlan-web.service','guanlan-tracking.service','guanlan-tracking.timer','guanlan-derivatives.service','guanlan-derivatives.timer','guanlan-auth.service','guanlan-smtp'])
files.extend(sorted(p for p in Path('static').iterdir() if p.suffix in ('.js','.html','.svg','.ico','.css') or p.name=='LUCIDE-LICENSE.txt'))
files.extend(sorted(Path('android/res').rglob('*.xml')))
files.extend(sorted(Path('transfer-cache/wheels').glob('*.whl')))
files.extend([win/n for n in ('使用说明.md','观澜投研.exe','万得二级债基导入模板.csv')])
files.extend([mobile/n for n in ('Guanlan-2.3.2.apk','Guanlan-2.3.2.sha256','latest.json','安装与使用说明.txt','万得二级债基导入模板.csv')])
files.extend([Path('使用说明.md'),Path('账号服务 2.1.0/Start-Accounts.ps1'),Path('账号服务 2.1.0/GuanlanAccounts.exe')])
temp=dist.with_suffix('.zip.tmp')
digests={}
with ZipFile(temp,'w',ZIP_DEFLATED,compresslevel=6) as archive:
    for file in files:
        if not file.resolve().is_relative_to(root) or file.is_symlink():
            raise ValueError(file)
        data=file.read_bytes()
        if file.suffix=='.cmd':
            data=data.replace(b'\r\n',b'\n').replace(b'\n',b'\r\n')
        if file.suffix=='.ps1' and not data.startswith(b'\xef\xbb\xbf'):
            data=b'\xef\xbb\xbf'+data
        name=file.as_posix()
        digests[name]=hashlib.sha256(data).hexdigest()
        archive.writestr('Guanlan/'+name,data)
    archive.writestr('Guanlan/CHECKSUMS.sha256',''.join(f'{d}  {n}\n' for n,d in digests.items()))
with ZipFile(temp) as archive:
    assert archive.testzip() is None
    assert len(archive.namelist())==len(digests)+1
temp.replace(dist)
print(dist,dist.stat().st_size,len(digests),hashlib.sha256(dist.read_bytes()).hexdigest())
