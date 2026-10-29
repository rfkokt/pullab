"""Save GitLab tokens (one per GitLab host) in the OS secret store. Standard library only.

macOS: Keychain (`security`). Windows: DPAPI-encrypted file via PowerShell.
Linux: Secret Service (`secret-tool`), or a 0600 file only if the user agrees.
The token is passed over stdin, never as a command-line argument.
"""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

SERVICE = 'pullab-cli'


def config_dir():
    if sys.platform == 'win32':
        base = os.environ.get('APPDATA') or Path.home() / 'AppData' / 'Roaming'
    else:
        base = os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config'
    return Path(base) / SERVICE


def load_config():
    try:
        return json.loads((config_dir() / 'config.json').read_text())
    except (OSError, ValueError):
        return {}


def save_config(**values):
    config = dict(load_config(), **values)
    config_dir().mkdir(parents=True, exist_ok=True)
    (config_dir() / 'config.json').write_text(json.dumps(config, indent=2))


def _run(command, stdin=None):
    try:
        result = subprocess.run(command, input=stdin, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def _file_name(host):
    return re.sub(r'[^A-Za-z0-9.-]', '_', host)


def _plain_file(host):
    return config_dir() / f'token-{_file_name(host)}'


def _dpapi_file(host):
    return config_dir() / f'token-{_file_name(host)}.dpapi'


def secure_backend():
    """Name of the secure store on this machine, or None if there is none."""
    if sys.platform == 'darwin' and shutil.which('security'):
        return 'macOS Keychain'
    if sys.platform == 'win32' and shutil.which('powershell'):
        return 'Windows DPAPI'
    if shutil.which('secret-tool'):
        return 'Secret Service'
    return None


def load(host):
    backend = secure_backend()
    token = None
    if backend == 'macOS Keychain':
        token = _run(['security', 'find-generic-password', '-s', SERVICE, '-a', host, '-w'])
    elif backend == 'Windows DPAPI' and _dpapi_file(host).exists():
        token = _run(['powershell', '-NoProfile', '-Command',
                      '$s = [Console]::In.ReadLine() | ConvertTo-SecureString;'
                      '[Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($s))'],
                     _dpapi_file(host).read_text().strip() + '\n')
    elif backend == 'Secret Service':
        token = _run(['secret-tool', 'lookup', 'service', SERVICE, 'account', host])
    if not token and _plain_file(host).exists():
        token = _plain_file(host).read_text().strip()
    return token or None


def save(host, token, allow_plain_file=False):
    """Returns where the token was stored, or None."""
    backend = secure_backend()
    if backend == 'macOS Keychain' and not any(c in token + host for c in '"\\\' '):
        # `security -i` reads the command from stdin so the token stays out of `ps`.
        command = f'add-generic-password -U -s {SERVICE} -a "{host}" -l "pullab {host}" -w "{token}"\n'
        if _run(['security', '-i'], command) is not None and load(host) == token:
            return backend
    elif backend == 'Windows DPAPI':
        encrypted = _run(['powershell', '-NoProfile', '-Command',
                          '[Console]::In.ReadLine() | ConvertTo-SecureString -AsPlainText -Force | ConvertFrom-SecureString'],
                         token + '\n')
        if encrypted:
            config_dir().mkdir(parents=True, exist_ok=True)
            _dpapi_file(host).write_text(encrypted)
            return backend
    elif backend == 'Secret Service':
        if _run(['secret-tool', 'store', f'--label=pullab {host}', 'service', SERVICE, 'account', host], token) is not None:
            return backend
    if allow_plain_file:
        config_dir().mkdir(parents=True, exist_ok=True)
        fd = os.open(_plain_file(host), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w') as handle:
            handle.write(token)
        return str(_plain_file(host))
    return None


def delete(host):
    backend = secure_backend()
    if backend == 'macOS Keychain':
        _run(['security', 'delete-generic-password', '-s', SERVICE, '-a', host])
    elif backend == 'Secret Service':
        _run(['secret-tool', 'clear', 'service', SERVICE, 'account', host])
    for path in (_dpapi_file(host), _plain_file(host)):
        if path.exists():
            path.unlink()
