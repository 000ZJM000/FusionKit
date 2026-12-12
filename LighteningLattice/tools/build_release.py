"""Create the installable ZIP without development caches or host-specific paths."""
import hashlib
import json
from pathlib import Path
import zipfile

ROOT=Path(__file__).resolve().parents[1]


def main():
    output=ROOT/'dist'
    output.mkdir(exist_ok=True)
    version=json.loads((ROOT/'LighteningLattice'/'LighteningLattice.manifest').read_text(encoding='utf-8'))['version']
    target=output/f'LighteningLattice-{version}-Windows.zip'
    files=[]
    for directory in ('LighteningLattice','docs','examples','tests','tools'):
        files.extend(p for p in (ROOT/directory).rglob('*')
                     if p.is_file() and '__pycache__' not in p.parts and '.user' not in p.parts and p.suffix!='.pyc')
    files.extend(ROOT/name for name in ('README.md','LICENSE','Install.ps1'))
    with zipfile.ZipFile(target,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=9) as archive:
        for path in sorted(files):
            archive.write(path,path.relative_to(ROOT))
    digest=hashlib.sha256(target.read_bytes()).hexdigest()
    (output/(target.name+'.sha256')).write_text(digest+'  '+target.name+'\n',encoding='ascii')
    print(f'{target.name}: {target.stat().st_size:,} bytes; {len(files)} files')
    print(f'SHA256: {digest}')


if __name__=='__main__':
    main()
