"""Update only disposable GitHub Windows Python to a hash-verified upstream SQLite."""
from pathlib import Path
import sys,os,urllib.request,hashlib,zipfile,io,subprocess
assert os.environ.get('GITHUB_ACTIONS')=='true' and sys.platform=='win32'
url='https://www.sqlite.org/2026/sqlite-dll-win-x64-3550000.zip'
expected='5f7a30b2c16df8173222e9f2d32713ee894c0b8bc71e378d5880043ed3820a14'
body=urllib.request.urlopen(url,timeout=60).read()
assert hashlib.sha3_256(body).hexdigest()==expected, 'SQLite download hash mismatch'
target=Path(sys.base_prefix)/'DLLs/sqlite3.dll'
assert target.is_file() and 'hostedtoolcache' in str(target).lower()
with zipfile.ZipFile(io.BytesIO(body)) as z:
    name=next(n for n in z.namelist() if n.endswith('sqlite3.dll'))
    target.write_bytes(z.read(name))
subprocess.run([sys.executable,'-c','import sqlite3; print("SQLite",sqlite3.sqlite_version); assert sqlite3.sqlite_version_info >= (3,51,3)'],check=True)
