"""Build the signed local APK with the Android SDK command-line tools."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED
import hashlib, io, json, os, shutil, subprocess
from fetch import abis, v, py, target

os.chdir(Path(__file__).resolve().parent)
custom_sdk=os.getenv("ANDROID_HOME") or os.getenv("ANDROID_SDK_ROOT")
sdk_paths=[Path(custom_sdk)] if custom_sdk else [Path(os.environ['LOCALAPPDATA'])/'Android/Sdk']
sdk=next((p for p in sdk_paths if p.is_dir() and (p/'platforms').is_dir()),None)
if sdk is None:
    raise SystemExit("Set ANDROID_HOME to an Android SDK with platform and build tools 33 or newer")
bt=next((p for p in sorted((sdk/'build-tools').iterdir(),reverse=True) if (p/'aapt2.exe').exists()),None)
android=next((p/'android.jar' for p in sorted((sdk/'platforms').iterdir(),reverse=True)
              if p.name[8:].isdigit() and int(p.name[8:])>=33 and (p/'android.jar').is_file()),None)
if not bt or not android:
    raise SystemExit('Missing Android SDK platform or build tools')
debug=os.getenv('GL_DEBUG')=='1'
tools=Path('.tools')
deps=tools/'deps'
jar=tools/f'chaquopy_java-{v}.jar'
out=Path('build')
parent=Path('..')
web=parent/'web'
dist=parent/'观澜投研 安卓版'
for d in [out/'classes',out/'dex',dist]: d.mkdir(exist_ok=True,parents=True)

def run(*args):
    subprocess.run(list(map(str,args)),check=True)

def bundle(entries):
    stream=io.BytesIO()
    dirs=set()
    with ZipFile(stream,'w',ZIP_DEFLATED) as z:
        for name,content in entries.items():
            for p in reversed(Path(name).parents):
                d=p.as_posix()+'/'
                if d!='./' and d not in dirs:
                    z.writestr(d,b'')
                    dirs.add(d)
            z.writestr(name,content)
    return stream.getvalue()

def python_runtime():
    assets={}
    native={}
    assets['bootstrap.imy']=(tools/f'bootstrap-{v}-{py}.imy').read_bytes()
    assets['stdlib-common.imy']=(tools/f'target-{target}-stdlib-pyc.zip').read_bytes()
    assets['cacert.pem']=(deps/'certifi/cacert.pem').read_bytes()
    boot='_bz2 _ctypes _datetime _lzma _random _sha512 _struct binascii math mmap zlib'.split()
    for abi in abis:
        other={}
        with ZipFile(tools/f'target-{target}-{abi}.zip') as z:
            for path in z.namelist():
                if not path.endswith('.so'): continue
                name=path.split('/')[-1]
                if path.startswith('jniLibs/'):
                    native[f'lib/{abi}/{name}']=z.read(path)
                elif path.startswith('lib-dynload/'):
                    if name.split('.')[0] in boot:
                        assets[f'bootstrap-native/{abi}/{name}']=z.read(path)
                    else: other[name]=z.read(path)
        assets[f'stdlib-{abi}.imy']=bundle(other)
        assets[f'bootstrap-native/{abi}/java/chaquopy.so']=(tools/f'chaquopy-{v}-{py}-{abi}.so').read_bytes()
        native[f'lib/{abi}/libchaquopy_java.so']=(tools/f'libchaquopy_java-{v}-{py}-{abi}.so').read_bytes()
    assets['requirements-common.imy']=bundle({
        f.relative_to(deps).as_posix():f.read_bytes() for f in deps.rglob('*')
        if f.is_file() and f.suffix not in ('.pyd','.pyc','.exe','.dll') and f.relative_to(deps).parts[0]!='bin'
    })
    modules='app account_client bond_import bond_site feeds news_archive world_market monitor recap market_breadth reporting portfolio_review research technical'.split()
    sources={n+'.py':(web/(n+'.py')).read_bytes() for n in modules}
    sources['phone.py']=Path('phone.py').read_bytes()
    assets['app.imy']=bundle(sources)
    assets['build.json']=json.dumps(dict(python_version=py,extract_packages=['certifi'],
        assets={n:hashlib.sha1(b).hexdigest() for n,b in assets.items()})).encode()
    return assets,native

run(bt/'aapt2.exe','compile','--dir','res','-o','build/res.zip')
import xml.etree.ElementTree as ET
manifest=Path('AndroidManifest.xml')
root=ET.parse(manifest).getroot()
ns='{http://schemas.android.com/apk/res/android}'
version=root.attrib[ns+'versionName']
version_code=int(root.attrib[ns+'versionCode'])
app_id=root.attrib['package']+('.preview' if debug else '')
if debug:
    source=manifest.read_text(encoding='utf8')
    manifest=Path('build/AndroidManifest.xml')
    manifest.write_text(source.replace('cn.guanlan.research.updates',app_id+'.updates'),encoding='utf8')
run(bt/'aapt2.exe','link','-I',android,'--manifest',manifest,'--java','build',
    *(['--rename-manifest-package',app_id] if debug else []),
    '--min-sdk-version','24','--target-sdk-version','33','-o','build/base.apk','build/res.zip')
run('javac','-encoding','UTF-8','-source','8','-target','8','-classpath',str(android)+';'+str(jar),
    '-d','build/classes','MainActivity.java','UpdateRelease.java','AppUpdate.java','UpdateProvider.java','build/cn/guanlan/research/R.java')
run('jar','cf','build/app.jar','-C','build/classes','.')
run('java','-cp',bt/'lib/d8.jar','com.android.tools.r8.D8','--release','--min-api','24','--lib',android,
    '--output','build/dex','build/app.jar',jar)
assets,native=python_runtime()
shutil.copyfile('build/base.apk','build/mobile.apk')
with ZipFile('build/mobile.apk','a',ZIP_DEFLATED) as apk:
    apk.write('build/dex/classes.dex','classes.dex')
    for name,data in native.items():apk.writestr(name,data)
    for name,data in assets.items():
        apk.writestr('assets/chaquopy/'+name,data,compress_type=ZIP_STORED if name.endswith('.imy') else ZIP_DEFLATED)
    for f in (web/'static').iterdir():
        if f.suffix in ('.js','.svg','.css') and f.stem!='admin':
            apk.write(f,'assets/static/'+f.name)
    for f in ('phone.js','phone.css'):apk.write(f,'assets/static/'+f)
    page=(web/'static/index.html').read_text(encoding='utf-8')
    import re
    page=re.sub(r'\?v=\d+','',page)
    page=page.replace('</head>','<link rel="stylesheet" href="/static/phone.css">\n<script defer src="/static/phone.js"></script>\n</head>')
    apk.writestr('assets/static/index.html',page.encode())
    for f in ['recap.json','recap_breadth.json','research-weekly.json','research-funds.json']:
        apk.write(web/'seeds'/f,'assets/seeds/'+f)
run(bt/'zipalign.exe','-f','4','build/mobile.apk','build/aligned.apk')
key=Path(os.environ['LOCALAPPDATA'])/'GuanlanSigning'/'release.p12'
if debug:
    key=Path.home()/'.android'/'debug.keystore'
    os.environ['GL_SIGN']='android'
    if not key.is_file():
        raise SystemExit('Missing Android debug keystore')
elif not key.exists():
    if os.getenv('GL_NEW_KEY')!='1':
        raise SystemExit("Missing signing key. See README.md.")
    run('keytool','-genkeypair','-alias','guanlan','-keystore',key,'-storetype','PKCS12','-storepass:env','GL_SIGN',
        '-keyalg','RSA','-keysize','3072','-validity','10950','-dname','CN=Guanlan Android')
sign=['java','-jar',bt/'lib/apksigner.jar']
run(*sign,'sign','--ks',key,'--ks-pass','env:GL_SIGN','--ks-key-alias','androiddebugkey' if debug else 'guanlan','--v4-signing-enabled','false',
    '--out','build/guanlan.apk','build/aligned.apk')
run(*sign,'verify','--verbose','--print-certs','build/guanlan.apk')
run(bt/'zipalign.exe','-c','4','build/guanlan.apk')
with ZipFile('build/guanlan.apk') as z:
    assert z.testzip() is None
    assert not any(n.endswith(('.p12','.pyd','.exe','.key','.csv')) for n in z.namelist())
file=dist/('Guanlan-'+version+('.apk' if debug else '-release.apk'))
shutil.copyfile('build/guanlan.apk',file)
digest=hashlib.sha256(file.read_bytes()).hexdigest()
file.with_suffix('.sha256').write_text(digest+'  '+file.name+'\n',encoding='ascii')
notes=Path('update-notes.txt').read_text(encoding='utf8').strip()
if len(notes)>600:
    raise ValueError("Release notes too long")
metadata=dict(package=app_id,versionCode=version_code,versionName=version,
              size=file.stat().st_size,sha256=digest,notes=notes)
(dist/('latest.json' if debug else 'release.json')).write_text(
    json.dumps(metadata,ensure_ascii=False,indent=2),encoding='utf8')
print(file.stat().st_size,digest)
