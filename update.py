import hashlib
import json
import logging
import os
import subprocess
import sys
import tempfile
import threading
import urllib.request
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

ROOT = Path(__file__).resolve().parent


def download(url, limit):
    req = urllib.request.Request(url, headers={'User-Agent':'Clothpicker-Desktop'})
    with urllib.request.urlopen(req, timeout=30) as response:
        data = response.read(limit + 1)
        if len(data) > limit:
            raise ValueError('Oversized update')
        return data


def verify(data, signature, version):
    key = Ed25519PublicKey.from_public_bytes(bytes.fromhex((ROOT/'public.key').read_text().strip()))
    key.verify(signature, str(version).encode() + b':' + hashlib.sha256(data).digest())


def check():
    try:
        repo, current = (ROOT/'version.txt').read_text().split()
        release = json.loads(download(f'https://api.github.com/repos/{repo}/releases/latest', 1000000))
        version = int(release['tag_name'].removeprefix('v1.0.'))
        if version <= int(current):
            return
        base = f'https://github.com/{repo}/releases/download/v1.0.{version}/Clothpicker.exe'
        signature = download(base+'.sig',64)
        data = download(base,250_000_000)
        verify(data,signature,version)
        target = Path(sys.executable)
        with tempfile.NamedTemporaryFile(dir=target.parent,suffix='.pending',delete=False) as f:
            f.write(data)
        env = dict(os.environ, CP_TARGET=str(target), CP_NEXT=f.name,
                   CP_HASH=hashlib.sha256(data).hexdigest(), CP_PID=str(os.getpid()))
        script = """
        $ErrorActionPreference='Stop'
        Wait-Process -Id $env:CP_PID -ErrorAction SilentlyContinue
        for ($i=0; $i -lt 30; $i++) {
            try {
                $sha=[Security.Cryptography.SHA256]::Create()
                $stream=[IO.File]::OpenRead($env:CP_NEXT)
                try { $digest=[BitConverter]::ToString($sha.ComputeHash($stream)).Replace('-','') }
                finally { $stream.Dispose(); $sha.Dispose() }
                if ($digest -ne $env:CP_HASH) { break }
                $backup=$env:CP_NEXT+'.old'
                [IO.File]::Replace($env:CP_NEXT,$env:CP_TARGET,$backup)
                Remove-Item -LiteralPath $backup -ErrorAction SilentlyContinue
                break
            } catch { Start-Sleep -Seconds 1 }
        }
        """
        subprocess.Popen(['powershell.exe','-NoProfile','-NonInteractive','-Command',script],
                         env=env,creationflags=subprocess.CREATE_NO_WINDOW,close_fds=True)
    except Exception:
        logging.exception('Update check failed')


def start():
    if getattr(sys,'frozen',False) and '--test' not in sys.argv:
        threading.Thread(target=check,daemon=True).start()
