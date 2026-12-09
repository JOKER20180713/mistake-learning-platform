"""Project-local Windows GNU Make, pinned by SHA-256. Linux uses system make."""
from pathlib import Path
import hashlib,urllib.request
ROOT=Path(__file__).resolve().parents[1]
URL='https://raw.githubusercontent.com/mbuilov/gnumake-windows/master/gnumake-4.4.1-x64.exe'
EXPECTED='368df1dcb3d768cda767809c21e4084c3398c9c9817f5819a8851e95782b44a5'
p=ROOT/'.work/tools/make.exe';p.parent.mkdir(parents=True,exist_ok=True)
body=p.read_bytes() if p.is_file() else urllib.request.urlopen(URL,timeout=30).read()
if hashlib.sha256(body).hexdigest()!=EXPECTED:raise SystemExit('GNU Make digest mismatch')
p.write_bytes(body);print(p)
