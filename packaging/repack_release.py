"""Repack unchanged 1.3.2 runtimes with the repository's current application.
Run after preparing build/tools and linux-old.tar (see BUILD.md).
"""
import copy,hashlib,io,re,shutil,struct,subprocess,tarfile,zipfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
BUILD=ROOT/'build'
VERSION=re.search(r'APP_VERSION = "([^"]+)"', (ROOT/'app/__init__.py').read_text(encoding="utf-8")).group(1)
OUT=ROOT.parent/f'Pylon-{VERSION}/Downloads'
BASE=ROOT.parent/'Pylon-1.3.2/Downloads'

def sources():
 files={f'app/{p.name}':p.read_bytes() for p in (ROOT/'app').glob('*.py')}
 for name in ('main.py','LICENSE','THIRD_PARTY_NOTICES.md','pylon.ico','pylon.png','diag.py','diag.bat'):
  files[name]=(ROOT/name).read_bytes()
 return files

def macos():
 replacements={f'Pylon.app/Contents/Resources/pylon/{n}':b for n,b in sources().items()}
 replacements.pop('Pylon.app/Contents/Resources/pylon/diag.bat')
 replacements.pop('Pylon.app/Contents/Resources/pylon/pylon.ico')
 replacements['Pylon.app/Contents/Info.plist']=(ROOT/'packaging/macos/Info.plist').read_bytes()
 replacements['Pylon.app/Contents/MacOS/Pylon']=(ROOT/'packaging/macos/Pylon-launcher.sh').read_bytes()
 with zipfile.ZipFile(BASE/'Pylon-1.3.2-macOS.zip') as old,zipfile.ZipFile(OUT/f'Pylon-{VERSION}-macOS.zip','w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as new:
  for info in old.infolist():
   if '__pycache__/' in info.filename or info.filename.endswith('.pyc'):continue
   data=replacements.pop(info.filename,None)
   if data is None:data=old.read(info)
   new.writestr(info,data)
  for name in list(replacements):
   if name.startswith('Pylon.app/Contents/Resources/pylon/app/') and name.endswith('.py'):
    info=zipfile.ZipInfo(name);info.create_system=3;info.external_attr=0o100644<<16
    info.compress_type=zipfile.ZIP_DEFLATED
    new.writestr(info,replacements.pop(name))
  assert not replacements, sorted(replacements)
 print('macOS package written',flush=True)

def linux():
 replacements={f'usr/share/pylon/{n}':b for n,b in sources().items()}
 # Linux payload has no Windows diagnostics/ICO in the baseline; add only existing files.
 replacements.pop('usr/share/pylon/diag.bat');replacements.pop('usr/share/pylon/pylon.ico');replacements.pop('usr/share/pylon/pylon.png')
 replacements['usr/share/metainfo/io.github.nirmaljosephukken.pylon.appdata.xml']=(ROOT/'packaging/linux/io.github.nirmaljosephukken.pylon.appdata.xml').read_bytes()
 replacements['AppRun']=(ROOT/'packaging/linux/AppRun').read_bytes().replace(b'\r\n',b'\n')
 # #28: a bundled libxkbcommon-x11 paired with a newer system libxkbcommon crashes Qt.
 # Ship it only as a fallback, together with the libxkbcommon it was built against.
 moves={'usr/lib/libxkbcommon-x11.so.0':'usr/lib/fallback/libxkbcommon-x11.so.0'}
 fallback=ROOT/'packaging/linux/fallback'
 additions={'usr/lib/fallback/libxkbcommon.so.0':(fallback/'libxkbcommon.so.0').read_bytes(),
            'usr/share/pylon/licenses/libxkbcommon0-copyright.txt':(fallback/'libxkbcommon0-copyright.txt').read_bytes()}
 fallback_dir=False
 with tarfile.open(BUILD/'linux-old.tar') as old,tarfile.open(BUILD/'linux-new.tar','w',format=tarfile.PAX_FORMAT) as new:
  for info in old:
   if '__pycache__/' in info.name or info.name.endswith('.pyc'):continue
   if info.name in additions:continue      # re-added below from packaging/linux/fallback
   if info.name=='usr/lib/fallback':
    if not fallback_dir:new.addfile(info);fallback_dir=True
    continue
   if info.name in moves:
    if not fallback_dir:
     d=tarfile.TarInfo('usr/lib/fallback');d.type=tarfile.DIRTYPE;d.mode=0o755;d.mtime=info.mtime;new.addfile(d);fallback_dir=True
    moved=copy.copy(info);moved.name=moves.pop(info.name)
    new.addfile(moved,old.extractfile(info));continue
   data=replacements.pop(info.name,None)
   if data is not None:
    info=copy.copy(info);info.size=len(data);new.addfile(info,io.BytesIO(data))
   else:new.addfile(info,old.extractfile(info) if info.isfile() else None)
  for name in list(replacements):
   if name.startswith('usr/share/pylon/app/') and name.endswith('.py'):
    data=replacements.pop(name);info=tarfile.TarInfo(name);info.mode=0o644;info.size=len(data)
    new.addfile(info,io.BytesIO(data))
  if not fallback_dir:
   d=tarfile.TarInfo('usr/lib/fallback');d.type=tarfile.DIRTYPE;d.mode=0o755;new.addfile(d)
  for name,data in additions.items():
   info=tarfile.TarInfo(name);info.mode=0o644;info.size=len(data);new.addfile(info,io.BytesIO(data))
  assert not replacements,sorted(replacements)
 tool=BUILD/'tools/squashfs/squashfs-tools-ng-1.3.2-mingw64/bin/tar2sqfs.exe'
 if not tool.exists():tool=Path(shutil.which('tar2sqfs') or tool)
 with (BUILD/'linux-new.tar').open('rb') as src:
  subprocess.run([str(tool),'-f','-q','-c','zstd','-j','4',str(BUILD/'linux-new.sqfs')],stdin=src,check=True)
 validate_squashfs(BUILD/'linux-new.sqfs')
 with (OUT/f'Pylon-{VERSION}-x86_64.AppImage').open('wb') as dest:
  for p in (BUILD/'linux-runtime',BUILD/'linux-new.sqfs'):
   with p.open('rb') as src:shutil.copyfileobj(src,dest)
 print('Linux package written',flush=True)

def validate_squashfs(path):
 # The bundled AppImage runtime supports zlib and zstd, but NOT xz.
 # Check the actual superblock before assembling a distributable.
 with path.open('rb') as src:header=src.read(96)
 if len(header)!=96 or header[:4]!=b'hsqs':
  raise ValueError('Invalid SquashFS header')
 compressor=struct.unpack_from('<H',header,20)[0]
 if compressor not in (1,6):
  raise ValueError(f'Compressor {compressor} is unsupported by the bundled AppImage runtime; use gzip or zstd')

def tree_digest(folder):
 """One SHA-256 over every file's relative path and contents (caches left out), to pin a runtime tree."""
 h=hashlib.sha256()
 for p in sorted(folder.rglob('*')):
  if p.is_file() and '__pycache__' not in p.parts and p.suffix!='.pyc':
   h.update(p.relative_to(folder).as_posix().encode()+b'\0')
   with p.open('rb') as src:h.update(hashlib.file_digest(src,'sha256').digest())
 return h.hexdigest()

RUNTIME_PINS=ROOT/'packaging/windows/runtime.sha256'

def check_runtime(installed):
 """The Windows Python and licences come from outside the repository (BUILD.md); make sure they are the
 ones this release was tested with. The first run records them in packaging/windows/runtime.sha256."""
 found={name:tree_digest(installed/name) for name in ('Python','licenses')}
 if not RUNTIME_PINS.exists():
  RUNTIME_PINS.write_text(''.join(f'{d}  {n}\n' for n,d in found.items()))
  print(f'Recorded the runtime hashes in {RUNTIME_PINS.relative_to(ROOT)}; commit that file',flush=True);return
 for line in RUNTIME_PINS.read_text().splitlines():
  expected,name=line.split(maxsplit=1)
  assert found[name]==expected,f'{installed/name} is not the runtime pinned in {RUNTIME_PINS.name}'

def windows_stage():
 stage=BUILD/'windows/Pylon';stage.mkdir(parents=True,exist_ok=True)
 installed=ROOT.parent/'Pylon-1.1/Pylon'
 check_runtime(installed)
 for name in ('Python','licenses'):
  shutil.copytree(installed/name,stage/name,dirs_exist_ok=True,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
 for name,data in sources().items():
  p=stage/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data)
 shutil.copy2(ROOT/'Pylon.exe',stage/'Pylon.exe')
 print('Windows payload staged',flush=True)

if __name__=='__main__':
 import sys
 assert sys.version_info>=(3,11),'repack_release.py needs Python 3.11 or newer (hashlib.file_digest)'
 import sync_metadata
 stale=sync_metadata.out_of_date()
 assert not stale,'Version or file types out of date, run python packaging/sync_metadata.py: '+', '.join(stale)
 OUT.mkdir(parents=True,exist_ok=True)
 for line in (BASE/'SHA256SUMS.txt').read_text().splitlines():
  expected,name=line.split(maxsplit=1)
  with (BASE/name).open('rb') as src:
   assert hashlib.file_digest(src,'sha256').hexdigest()==expected,name
 {'macos':macos,'linux':linux,'windows':windows_stage}[sys.argv[1]]()

