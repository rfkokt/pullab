"""Build dist/ for the one-line installer.

    python3 build.py --base-url https://example.com/pullab

Upload everything in dist/ to that URL, then users run:
    curl -fsSL <base-url>/install.sh | sh        (macOS / Linux)
    irm <base-url>/install.ps1 | iex             (Windows PowerShell)
"""
import argparse
import shutil
import tempfile
import zipapp
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def build(base_url, out=ROOT / 'dist'):
    base_url = base_url.rstrip('/')
    out.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp)
        shutil.copytree(ROOT / 'pullab', stage / 'pullab', ignore=shutil.ignore_patterns('__pycache__'))
        (stage / '__main__.py').write_text('import sys\n\nfrom pullab.cli import main\n\nsys.exit(main())\n')
        zipapp.create_archive(stage, out / 'pullab.pyz', interpreter='/usr/bin/env python3', compressed=True)
    for name in ('install.sh', 'install.ps1'):
        text = (ROOT / 'installer' / name).read_text().replace('__BASE_URL__', base_url)
        # Keep LF endings: `sh` chokes on CRLF.
        (out / name).write_bytes(text.encode())
    return out


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--base-url', required=True, help='URL publik tempat isi dist/ di-upload.')
    out = build(parser.parse_args().base_url)
    for path in sorted(out.iterdir()):
        print(path.relative_to(ROOT))
