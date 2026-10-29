# pullab

CLI to check the latest tag, commit, version in the commit message, and React/Next.js
versions for repos on any GitLab instance (gitlab.com or self-hosted).

No Python needed with the one-line install. From source it needs Python 3.9+, no pip dependencies.

## One-line install

macOS / Linux:
```sh
curl -fsSL https://pullab.rdev.web.id/pullab/install.sh | sh
```

Windows (PowerShell):
```powershell
irm https://pullab.rdev.web.id/pullab/install.ps1 | iex
```

No Python needed: it downloads a standalone build (PyInstaller, about 9 MB) for
macOS (Apple Silicon/Intel), Linux (x64/arm64) or Windows (x64; ARM via emulation) into
`~/.local/share/pullab` (Windows: `%LOCALAPPDATA%\pullab`) with a `pullab` command.
If that build cannot run (e.g. very old Linux glibc) and Python 3.9+ is present, it
installs `pullab.pyz` instead. Re-run the same command to update.
Builds are unsigned, so Windows SmartScreen/antivirus may warn on first run.

Hosted on the `vps-oracle` VPS at `https://pullab.rdev.web.id/pullab/`: Cloudflare Tunnel
(`cloudflared` container) in front of the Docker container `pullab-dist` (caddy, read-only
mount of `/srv/pullab`), which also listens on the Tailscale address `100.72.189.59:8390`.
Publish a new version: bump the version in `pullab/__init__.py` and `pyproject.toml`, push a
tag `vX.Y.Z`; `.github/workflows/release.yml` builds every OS and creates a GitHub release.
Then copy the release to the VPS:
```sh
rm -rf dist && python3 build.py --base-url https://pullab.rdev.web.id/pullab
gh release download vX.Y.Z -R rfkokt/pullab -D dist -p 'pullab-*'
ssh vps-oracle mkdir -p /tmp/pullab-dist && scp dist/* vps-oracle:/tmp/pullab-dist/ && ssh vps-oracle 'sudo install -m 644 /tmp/pullab-dist/* /srv/pullab/ && rm -r /tmp/pullab-dist'
```
Container: `docker run -d --name pullab-dist --restart unless-stopped -p 100.72.189.59:8390:80 -v /srv/pullab:/srv/pullab:ro caddy:2-alpine caddy file-server --root /srv --listen :80`
Take it offline: `ssh vps-oracle 'docker rm -f pullab-dist'`

## Install from source (pipx)

Run from this folder. [pipx](https://pipx.pypa.io/) installs the `pullab` command globally
in its own environment.

macOS:
```sh
brew install pipx && pipx ensurepath
pipx install .
```

Linux:
```sh
python3 -m pip install --user pipx && python3 -m pipx ensurepath   # or: sudo apt install pipx
pipx install .
```

Windows (PowerShell):
```powershell
py -3 -m pip install --user pipx; py -3 -m pipx ensurepath
pipx install .
```

Open a new terminal after `ensurepath`. Update after code changes: `pipx install --force .`
Uninstall: `pipx uninstall pullab`.

## Run

```sh
pullab
```

Without installing: `python3 -m pullab` from this folder.

First you are asked which GitLab to pull from; with nothing saved, a short guide is shown:
- `https://gitlab.com` or `https://gitlab.example.com`: every repo you are a member of.
- `https://gitlab.example.com/group/subgroup`: only that group, including subgroups.
- `https://gitlab.example.com/group/repo`: only that repo.
Or pass it directly: `pullab -u https://gitlab.example.com/group`.
After a successful run you can save the URL. Several URLs can be saved; the start menu
lists them so you pick one by number, `t` adds a URL, `h` removes one or more, `k` exits.
From the command line: `--list-urls`, `--new-url` (skip the menu), `--forget-url` (all) or
`--forget-url -u <url>` (just that one). They are stored in `config.json` under
`~/.config/pullab-cli` (Windows: `%APPDATA%\pullab-cli`).

Then paste a personal access token with `read_api` at the hidden prompt; if none is saved
for that host, step-by-step instructions are shown. Tokens are stored per GitLab host.
After a successful run you can choose to save it so later runs skip the prompt:
macOS Keychain, Windows DPAPI, or Linux Secret Service (`secret-tool`). Without
`secret-tool`, a 0600 plain file is used only if you confirm. A saved token that
GitLab rejects (401) is deleted and you are asked again.
When a saved token exists, a menu at start lets you use it, enter a new one, or log out.
The same is available as `--new-token` and `--logout` (with `-u <url>` for another host).
Requires network/VPN access to the GitLab you choose.

The table shows repo, newest updated tag, branch, commit, versions extracted from
the commit message, React/Next.js versions, and the first line of the message;
URLs are listed below it. By default the commit is the one the latest tag points
to; with a branch list (e.g. `production,prod`) it is the HEAD of the first branch
that exists in each repo. React/Next.js come from the root `package.json`, exact
from `package-lock.json` when present. This is not deployed-version detection.

Options:
- `-u <url>` GitLab URL, optionally down to a group or repo.
- `-f "alpha.0.2.230,v1.0.0"` version format by example (digits match any number), or `-f "re:<regex>"`.
- `-b production,prod` branch priority list; empty = latest tag's commit.
- `-o laporan.xlsx` export to Excel without prompting; otherwise a Save dialog is offered.
- `--tsv` tab-separated output.

Tests:
```sh
python3 -m unittest -v
```
