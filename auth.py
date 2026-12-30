import base64, ctypes, hashlib, http.server, json, os, secrets, threading, time, urllib.request, uuid, webbrowser
from pathlib import Path
from urllib.parse import urlencode, urlsplit, parse_qs

ISSUER = "https://auth.openai.com"
API = "https://api.openai.com/v1"
ROOT = Path(os.environ["LOCALAPPDATA"]) / "ClothpickerDesktop"
SESSION = ROOT / "session.bin"
PLAN = "chatgpt.tokens.use.direct"
lock = threading.RLock()
pending = None


class Blob(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]


def protect(data, encrypt):
    source = Blob(len(data), ctypes.cast(ctypes.c_char_p(data), ctypes.c_void_p))
    output = Blob()
    dll = ctypes.windll.crypt32
    func = dll.CryptProtectData if encrypt else dll.CryptUnprotectData
    if not func(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(output)):
        raise ctypes.WinError()
    try:
        return ctypes.string_at(output.data, output.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(output.data))


def read():
    return json.loads(protect(SESSION.read_bytes(), False)) if SESSION.exists() else {}


def connected():
    with lock:
        return bool(read().get("access_token"))


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def request(url, form=None, token=None, payload=None):
    headers = {"User-Agent": "ClothpickerDesktop/1.0 Windows"}
    data = urlencode(form).encode() if form else None
    if token:
        headers["Authorization"] = "Bearer " + token
    if payload:
        headers.update({"Content-Type": "application/json", "Accept": "text/event-stream"})
        data = json.dumps(payload).encode()
    req = urllib.request.Request(url, data, headers)
    return urllib.request.build_opener(NoRedirect).open(req, timeout=100 if payload else 20)


def decode(value):
    return base64.urlsafe_b64decode(value + '=' * (-len(value) % 4))


def verify(jwt, client, nonce, subject):
    from cryptography.hazmat.primitives.asymmetric import rsa, padding
    from cryptography.hazmat.primitives import hashes
    head, body, signature = jwt.split(".")
    header = json.loads(decode(head))
    if header["alg"] != "RS256" or not header["kid"]:
        raise ValueError("Invalid ID token")
    with request(ISSUER + "/.well-known/jwks.json") as response:
        key, = [k for k in json.load(response)["keys"] if k.get("kid") == header["kid"]
                and k["kty"] == "RSA" and k.get("alg", "RS256") == "RS256"
                and k.get("use", "sig") == "sig"]
    public = rsa.RSAPublicNumbers(int.from_bytes(decode(key["e"]), "big"),
                                  int.from_bytes(decode(key["n"]), "big")).public_key()
    public.verify(decode(signature), (head + "." + body).encode(), padding.PKCS1v15(), hashes.SHA256())
    claims = json.loads(decode(body))
    aud = claims["aud"]
    if isinstance(aud, str):
        aud = [aud]
    if (claims["iss"] != ISSUER or claims["exp"] <= time.time() or not claims["sub"]
            or not isinstance(aud, list) or client not in aud
            or claims.get("azp", client if len(aud) == 1 else None) != client
            or (nonce and claims.get("nonce") != nonce)
            or (subject and claims["sub"] != subject)):
        raise ValueError("Invalid ID token claims")
    return claims["sub"]


def exchange(grant, nonce=None, old=None):
    old = old or {}
    client = grant["client_id"]
    with request(ISSUER + "/api/accounts/oauth/token", {**grant, "resource": API}) as response:
        data = json.load(response)
    subject = old.get("subject")
    if nonce or data.get("id_token"):
        subject = verify(data["id_token"], client, nonce, subject)
    if (not data["access_token"] or data["token_type"].lower() != "bearer"
            or PLAN not in data.get("scope", old.get("scope", "")).split()
            or data["expires_in"] <= 0):
        raise ValueError("Разрешите использование плана ChatGPT при входе.")
    session = {**old, **data, "client_id": client, "subject": subject,
               "expires": time.time() + data["expires_in"]}
    tmp = SESSION.with_suffix(".tmp")
    tmp.write_bytes(protect(json.dumps(session).encode(), True))
    tmp.replace(SESSION)
    return session


def login():
    global pending
    with lock:
        ROOT.mkdir(parents=True, exist_ok=True)
        host = ROOT / "host.txt"
        if not host.exists():
            host.write_text(uuid.uuid4().urn)
        state = secrets.token_urlsafe(32)
        pending = state
        nonce = secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(32)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")

        class Callback(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                url = urlsplit(self.path)
                query = parse_qs(url.query, keep_blank_values=True)
                if (self.headers.get("Host") != address or url.path != "/auth/callback"
                        or query.get("state") != [state] or query.get("iss", [ISSUER]) != [ISSUER]
                        or any(len(v) != 1 for v in query.values())):
                    self.send_error(404)
                    return
                self.server.done = True
                message = "Вход отменён. Повторите вход и разрешите использование плана ChatGPT."
                try:
                    client = query["client_id"][0]
                    code = query["code"][0]
                    with lock:
                        if pending == state and client and client != "dynamic_agent_client" and code and "error" not in query:
                            exchange(dict(grant_type="authorization_code", client_id=client,
                                          code=code, code_verifier=verifier, redirect_uri=redirect), nonce)
                            message = "ChatGPT подключён. Вернитесь в Clothpicker."
                except Exception:
                    message = "Не удалось завершить вход. Проверьте доступ к плану ChatGPT и повторите попытку."
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(message.encode())

            def setup(self):
                self.request.settimeout(5)
                super().setup()

        server = http.server.HTTPServer(("127.0.0.1", 0), Callback)
        address = "127.0.0.1:" + str(server.server_port)
        redirect = "http://" + address + "/auth/callback"
        server.timeout = 1
        server.done = False

        def listen():
            deadline = time.monotonic() + 300
            with server:
                while not server.done and pending == state and time.monotonic() < deadline:
                    server.handle_request()

        threading.Thread(target=listen, daemon=True).start()
        params = dict(client_id="dynamic_agent_client", agent_name_hint="Clothpicker Desktop",
                      ext_agent_host_id=host.read_text(), response_type="code", redirect_uri=redirect,
                      scope="openid profile email offline_access " + "resource.invoke " + PLAN,
                      resource=API, state=state, nonce=nonce, code_challenge_method="S256",
                      code_challenge=challenge, prompt="consent")
        return webbrowser.open(ISSUER + "/api/accounts/authorize?" + urlencode(params))


def logout():
    global pending
    with lock:
        pending = None
        try:
            session = read()
        finally:
            SESSION.unlink(missing_ok=True)
    if session.get("refresh_token"):
        try:
            with request(ISSUER + "/api/accounts/oauth/revoke",
                         dict(client_id=session["client_id"], token=session["refresh_token"],
                              token_type_hint="refresh_token")):
                pass
        except OSError:
            pass


def account_name():
    with lock:
        session = read()
    if not session:
        return ''
    try:
        claims = json.loads(decode(session['id_token'].split('.')[1]))
        if claims.get('sub') == session['subject'] and claims.get('email'):
            return str(claims['email'])
    except (KeyError, ValueError, IndexError, AttributeError):
        pass
    return 'ChatGPT · …' + str(session.get('subject', ''))[-6:]


def renew(session):
    if not session.get('refresh_token'):
        raise ValueError("Войдите через ChatGPT повторно.")
    return exchange(dict(grant_type="refresh_token", client_id=session["client_id"],
                         refresh_token=session["refresh_token"]), old=session)


def ask(prompt, image=None):
    try:
        with lock:
            session = read()
            if not session:
                raise ValueError("Войдите через ChatGPT.")
            refreshed = session["expires"] < time.time() + 60
            if refreshed:
                session = renew(session)
        try:
            return send_request(prompt, image, session["access_token"])
        except urllib.error.HTTPError as error:
            if error.code != 401 or refreshed:
                raise
            with lock:
                current = read()
                if not current or current.get('subject') != session.get('subject') or current['client_id'] != session['client_id']:
                    raise ValueError("Аккаунт изменился. Повторите запрос.")
                if current['access_token'] == session['access_token']:
                    current = renew(current)
            return send_request(prompt, image, current["access_token"])
    except urllib.error.HTTPError as error:
        message = {401: "Войдите через ChatGPT повторно.", 403: "Проверьте доступ к плану ChatGPT.",
                   429: "Достигнут лимит ChatGPT. Попробуйте позже."}
        raise ValueError(message.get(error.code, f"Ошибка OpenAI HTTP {error.code}")) from None



def send_request(prompt, image, token):
    with request(API + "/models", token=token) as result:
        catalog = json.load(result)
    models = [m["slug"] for m in catalog.get("models", []) if m.get("visibility") == "list"
              and "image" in (m.get("input_modalities") or ["image"])]
    if not models:
        models = [m["id"] for m in catalog.get("data", []) if m["id"].startswith(("gpt-4o", "gpt-4.1", "gpt-5"))]
    if not models:
        raise ValueError("Нет доступных моделей ChatGPT с поддержкой фото.")
    content = [{"type": "input_text", "text": prompt}]
    if image:
        content.append({"type": "input_image", "image_url": image})
    payload = dict(model=models[0], stream=True, store=False,
                   instructions="Отвечай строго в формате JSON.",
                   input=[dict(role="user", content=content)])
    with request(API + "/responses", token=token, payload=payload) as result:
        for line in result:
            if not line.startswith(b"data:") or line.strip() == b"data: [DONE]":
                continue
            event = json.loads(line[5:])
            if event.get("type") == "response.completed":
                return "".join(c["text"] for item in event["response"]["output"]
                               for c in item.get("content", []) if c["type"] == "output_text")
    raise ValueError("ChatGPT прервал ответ. Повторите запрос.")
