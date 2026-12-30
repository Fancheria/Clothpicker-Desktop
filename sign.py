import os
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from update import verify
import hashlib

file = Path('dist/Clothpicker.exe')
data = file.read_bytes()
version = os.environ['GITHUB_RUN_NUMBER']
key = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(os.environ['SIGN_KEY'].strip()))
signature = key.sign(version.encode() + b':' + hashlib.sha256(data).digest())
verify(data,signature,version)
file.with_suffix('.exe.sig').write_bytes(signature)
