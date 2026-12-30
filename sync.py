"""One-shot, account-matched LAN transfer for Clothpicker Desktop."""

import base64
import hashlib
import hmac
import io
import ipaddress
import json
import secrets
import socket
import ssl
import tempfile
import threading
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from PIL import Image
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

import auth
import wardrobe

MAX_BODY = 256 * 1024 * 1024
CATEGORIES = wardrobe.CATEGORIES.split(', ')


def lan_ip():
    # UDP connect chooses a route without sending any network traffic.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.connect(('192.0.2.1', 9))
        address = sock.getsockname()[0]
    if not any(ipaddress.ip_address(address) in ipaddress.ip_network(net)
               for net in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16')):
        raise ValueError('Connect to a private Wi-Fi network / Подключитесь к локальной сети')
    return address


def certificate(address):
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'Clothpicker')])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5))
            .not_valid_after(now + timedelta(minutes=15))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(address))]), False)
            .sign(key, hashes.SHA256()))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    with tempfile.TemporaryDirectory(dir=wardrobe.HOME_DIR) as folder:
        pem = Path(folder) / 'pair.pem'
        pem.write_bytes(cert.public_bytes(serialization.Encoding.PEM) + key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        context.load_cert_chain(str(pem))
    return context, cert.fingerprint(hashes.SHA256()).hex()


def account():
    with auth.lock:
        session = auth.read()
        if session.get('subject') and session.get('access_token'):
            return hashlib.sha256(session['subject'].encode()).hexdigest()
    raise ValueError('Sign in to ChatGPT / Войдите в ChatGPT')


def field(value, limit=128):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or '\x00' in value:
        raise ValueError('Invalid field')
    return value


def prepare(payload):
    items, looks = {}, {}
    for item in payload['items']:
        key = field(item['id'])
        if key in items or item['category'] not in CATEGORIES:
            raise ValueError('Invalid item')
        raw = base64.b64decode(item['photo'], validate=True)
        with Image.open(io.BytesIO(raw)) as image:
            if image.width * image.height > 50_000_000 or image.format not in ('JPEG', 'PNG', 'WEBP'):
                raise ValueError('Invalid photo')
            image.load()
        notes = item.get('notes') or ''
        if not isinstance(notes, str) or len(notes) > 100_000:
            raise ValueError('Invalid notes')
        items[key] = dict(id=key, name=field(item['name'], 2048), category=item['category'],
                          notes=notes, photo=raw)
    for look in payload['outfits']:
        key = field(look['id'])
        ids = look['ids']
        if key in looks or not isinstance(ids, list) or not ids or not set(ids) <= items.keys():
            raise ValueError('Invalid outfit')
        looks[key] = dict(id=key, name=field(look['name'], 2048), ids=ids)
    return items, looks


def fingerprint(record):
    return {k: hashlib.sha256(v).hexdigest() if k == 'photo' else v
            for k, v in record.items()}


def reconcile(db, table, remote, owner):
    # The previous exchange is the common ancestor. Preserve edits made only on
    # desktop, including photo changes. A missing record is never a deletion.
    baseline = {key: json.loads(data) for key, data in db.execute(
        'SELECT id,data FROM sync_base WHERE owner=? AND kind=?', (owner, table))}
    local = {row['id']: dict(row) for row in db.execute('SELECT * FROM '+table)}
    if table == 'outfits':
        for entry in local.values():
            entry['ids'] = json.loads(entry['ids'])
    for key, mobile in remote.items():
        entry = local.get(key)
        if entry is None:
            local[key] = mobile
        else:
            previous = baseline.get(key, {})
            for column, value in fingerprint(mobile).items():
                if value != previous.get(column):
                    entry[column] = mobile[column]
        merged = local[key].copy()
        if table == 'outfits':
            merged['ids'] = json.dumps(merged['ids'])
            db.execute('INSERT OR REPLACE INTO outfits(id,name,ids) VALUES(:id,:name,:ids)', merged)
        else:
            db.execute('INSERT OR REPLACE INTO items(id,name,category,notes,photo) '
                       'VALUES(:id,:name,:category,:notes,:photo)', merged)
    db.executemany('INSERT OR REPLACE INTO sync_base VALUES(?,?,?,?)',
                   ((owner, table, key, json.dumps(fingerprint(entry))) for key, entry in local.items()))
    return list(local.values())


def merge(payload, owner, cancelled):
    items, looks = prepare(payload)
    with closing(wardrobe.connect()) as db, db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('CREATE TABLE IF NOT EXISTS sync_base(owner TEXT,kind TEXT,id TEXT,data TEXT,'
                   'PRIMARY KEY(owner,kind,id))')
        clothes = reconcile(db, 'items', items, owner)
        outfits = reconcile(db, 'outfits', looks, owner)
        for item in clothes:
            item['photo'] = base64.b64encode(item['photo']).decode()
        reply = json.dumps(dict(items=clothes, outfits=outfits), ensure_ascii=False).encode()
        if len(reply) > MAX_BODY or cancelled.is_set() or account() != owner:
            raise ValueError('Transfer cancelled')
    return reply


def start(callback):
    owner = account()
    host = lan_ip()
    context, pin = certificate(host)
    token = secrets.token_hex(16)
    stop = threading.Event()
    deadline = time.monotonic() + 300

    class Endpoint(HTTPServer):
        def get_request(self):
            sock, address = super().get_request()
            sock.settimeout(15)
            try:
                return context.wrap_socket(sock, server_side=True), address
            except OSError:
                sock.close()
                raise

        def handle_error(self, request, client_address):
            pass

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            if self.path != '/sync' or stop.is_set() or time.monotonic() >= deadline or not hmac.compare_digest(
                    self.headers.get('Authorization','').encode(), b'Bearer ' + token.encode()):
                self.send_error(403)
                return
            try:
                size = int(self.headers.get('Content-Length', '-1'))
                if not 0 < size <= MAX_BODY or self.headers.get('Transfer-Encoding'):
                    raise ValueError('Invalid length')
                self.connection.settimeout(90)
                raw = self.rfile.read(size)
                if len(raw) != size:
                    raise ValueError('Incomplete request')
                payload = json.loads(raw)
                del raw
                if not hmac.compare_digest(payload['account'], owner) or owner != account():
                    self.send_error(403)
                    callback('account')
                    return
                body = merge(payload, owner, stop)
            except Exception:
                self.send_error(400)
                callback('invalid')
                return
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            stop.set()
            callback('ok')

    server = Endpoint((host, 0), Handler)
    server.timeout = .5

    def listen():
        with server:
            while not stop.is_set() and time.monotonic() < deadline:
                server.handle_request()
            if not stop.is_set():
                callback('expired')

    threading.Thread(target=listen, daemon=True).start()
    return f'https://{host}:{server.server_port}/#{pin}:{token}', stop.set
