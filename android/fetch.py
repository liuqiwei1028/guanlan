"""Fetch Maven artifacts for the Chaquopy Android runtime."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256,sha1
from pathlib import Path
import requests, time

base='https://repo.maven.apache.org/maven2/com/chaquo/python/'
v='17.2.0'
py='3.11'
target='3.11.17-0'
abis=('arm64-v8a','armeabi-v7a','x86_64')
root=Path(__file__).resolve().parent/'.tools'
def fetch(url):
    file=root/url.rsplit('/',1)[1]
    for attempt in range(3):
        try:
            if file.exists() and file.with_suffix(file.suffix+'.sha256').read_text().strip()==sha256(file.read_bytes()).hexdigest():
                return
        except OSError: pass
        try:
            r=requests.get(base+url,timeout=(8,60))
            r.raise_for_status()
            digest=sha256(r.content).hexdigest()
            check=requests.get(base+url+'.sha1',timeout=(8,15))
            check.raise_for_status()
            if sha1(r.content).hexdigest()!=check.text.strip().split()[0]:
                raise ValueError('checksum '+url)
            file.write_bytes(r.content)
            file.with_suffix(file.suffix+'.sha256').write_text(digest)
            print(file.name,len(r.content),flush=True)
            return
        except Exception as e:
            if attempt==2: raise
            print(e,flush=True)
            time.sleep(1)
if __name__=='__main__':
    root.mkdir(exist_ok=True)
    files=[f'gradle/{v}/gradle-{v}-sources.jar',f'runtime/chaquopy_java/{v}/chaquopy_java-{v}.jar',f'runtime/chaquopy_java/{v}/chaquopy_java-{v}-sources.jar',f'runtime/bootstrap/{v}/bootstrap-{v}-{py}.imy',f'target/{target}/target-{target}-stdlib-pyc.zip']
    for abi in abis:
        files.append(f'target/{target}/target-{target}-{abi}.zip')
        for n in ('libchaquopy_java','chaquopy'):
            files.append(f'runtime/{n}/{v}/{n}-{v}-{py}-{abi}.so')
    with ThreadPoolExecutor(10) as pool: list(pool.map(fetch,files))
