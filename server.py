#!/usr/bin/env python3
"""Servidor de reserves de sales per a la xarxa interna del grup.

Només usa la biblioteca estàndard de Python (3.8+).

- Gestió de reserves (index.html): requereix login UPC (CAS 2.0, login.upc.edu).
  Cada reserva és propietat de qui la crea; només el propietari la pot
  modificar o cancel·lar, i el servidor ho fa complir.
- Pantalles de visualització (/vista): de només lectura, sense login i sense
  noms de les persones. Admet /vista?sala=ID per a la pantalla d'una sala.

Ús:
    PUBLIC_URL=http://IP_DEL_CLUSTER:8080 python3 server.py

Variables:
    PUBLIC_URL          obligatòria: URL per la qual els usuaris arriben al servidor
    HOST, PORT          adreça d'escolta (per defecte 0.0.0.0:8080)
    RESERVES_DATA       fitxer JSON de dades (per defecte reserves-data.json)
    CAS_BASE            per defecte https://login.upc.edu/realms/upc/protocol/cas
"""
import json
import os
import secrets
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE = os.path.dirname(os.path.abspath(__file__))
INDEX = os.path.join(BASE, 'index.html')
VISTA = os.path.join(BASE, 'vista.html')
DATA = os.environ.get('RESERVES_DATA', os.path.join(BASE, 'reserves-data.json'))
HOST = os.environ.get('HOST', '0.0.0.0')
PORT = int(os.environ.get('PORT', '8080'))
MAX_BODY = 2 * 1024 * 1024  # 2 MiB
LOCK = threading.Lock()

CAS_BASE = os.environ.get('CAS_BASE', 'https://login.upc.edu/realms/upc/protocol/cas').rstrip('/')
PUBLIC_URL = os.environ.get('PUBLIC_URL', '').rstrip('/')
SESSION_TTL = 8 * 3600
COOKIE = 'reserves_sid'
SESSIONS = {}  # token -> (usuari, caduca)
SLOCK = threading.Lock()
CAS_NS = {'cas': 'http://www.yale.edu/tp/cas'}


def is_state(s):
    return isinstance(s, dict) and isinstance(s.get('rooms'), list) and isinstance(s.get('bookings'), list)


def read_state():
    try:
        with open(DATA, encoding='utf-8') as f:
            s = json.load(f)
        if is_state(s):
            return s
    except (OSError, ValueError):
        pass
    return {'rooms': [], 'bookings': []}


def write_state(s):
    folder = os.path.dirname(os.path.abspath(DATA))
    fd, tmp = tempfile.mkstemp(dir=folder, suffix='.tmp')
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        json.dump(s, f, ensure_ascii=False, indent=2)
    os.replace(tmp, DATA)  # escriptura atòmica


def check_ownership(old, new, user):
    """Retorna un missatge d'error si l'usuari no pot aplicar el canvi, o None.

    Marca com a propietari qui crea cada reserva nova i manté el propietari
    de les existents.
    """
    old_b = {b.get('id'): b for b in old['bookings']}
    seen = set()
    for b in new['bookings']:
        bid = b.get('id')
        if not isinstance(bid, str) or bid in seen:
            return 'identificador de reserva no vàlid'
        seen.add(bid)
        prev = old_b.get(bid)
        if prev is None or prev.get('owner') == user:
            b['owner'] = user
        elif b == prev:
            continue  # sense canvis en una reserva d'altri
        else:
            return 'només qui ha fet la reserva la pot modificar'
    for bid, prev in old_b.items():
        if bid not in seen and prev.get('owner') != user:
            return 'només qui ha fet la reserva la pot cancel·lar'
    return None


def public_view(s):
    """Dades mínimes per a les pantalles: sense noms ni motius."""
    return {
        'rooms': [{'id': r.get('id'), 'name': r.get('name'), 'cap': r.get('cap')} for r in s['rooms']],
        'bookings': [{'roomId': b.get('roomId'), 'date': b.get('date'),
                      'start': b.get('start'), 'end': b.get('end')} for b in s['bookings']],
    }


def new_session(user):
    token = secrets.token_urlsafe(32)
    with SLOCK:
        now = time.time()
        for k in [k for k, (_, exp) in SESSIONS.items() if exp < now]:
            del SESSIONS[k]
        SESSIONS[token] = (user, now + SESSION_TTL)
    return token


def session_user(token):
    if not token:
        return None
    with SLOCK:
        item = SESSIONS.get(token)
        if not item or item[1] < time.time():
            SESSIONS.pop(token, None)
            return None
        return item[0]


def cas_validate(ticket, service):
    """Valida un ticket CAS 2.0 i retorna el nom d'usuari, o None."""
    q = urllib.parse.urlencode({'ticket': ticket, 'service': service})
    with urllib.request.urlopen(f'{CAS_BASE}/serviceValidate?{q}', timeout=10) as r:
        root = ET.fromstring(r.read())
    node = root.find('cas:authenticationSuccess/cas:user', CAS_NS)
    return node.text.strip() if node is not None and node.text else None


class Handler(BaseHTTPRequestHandler):
    server_version = 'ReservesSales/3.0'

    def _send(self, code, body, ctype, headers=()):
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code, obj, headers=()):
        body = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        self._send(code, body, 'application/json; charset=utf-8', headers)

    def _redirect(self, location, headers=()):
        self._send(302, b'', 'text/plain; charset=utf-8', [('Location', location), *headers])

    def _file(self, path):
        with open(path, 'rb') as f:
            self._send(200, f.read(), 'text/html; charset=utf-8')

    def _user(self):
        jar = SimpleCookie(self.headers.get('Cookie', ''))
        return session_user(jar[COOKIE].value) if COOKIE in jar else None

    def _cookie(self, value, max_age):
        return ('Set-Cookie', f'{COOKIE}={value}; Path=/; HttpOnly; SameSite=Lax; Max-Age={max_age}')

    def do_GET(self):
        path, _, query = self.path.partition('?')
        params = urllib.parse.parse_qs(query)

        # ---- pantalles de visualització: sense login ----
        if path == '/vista':
            return self._file(VISTA)
        if path == '/api/public':
            with LOCK:
                return self._json(200, public_view(read_state()))

        # ---- login UPC ----
        if path == '/login':
            service = urllib.parse.quote(PUBLIC_URL + '/cas/callback', safe='')
            return self._redirect(f'{CAS_BASE}/login?service={service}')

        if path == '/cas/callback':
            ticket = params.get('ticket', [''])[0]
            if not ticket:
                return self._json(400, {'error': 'falta el ticket'})
            try:
                user = cas_validate(ticket, PUBLIC_URL + '/cas/callback')
            except Exception as e:
                sys.stderr.write(f'CAS: error de validació: {e}\n')
                return self._json(502, {'error': 'no s\'ha pogut validar amb el servei de la UPC'})
            if not user:
                return self._json(403, {'error': 'accés denegat'})
            token = new_session(user)
            return self._redirect('/', [self._cookie(token, SESSION_TTL)])

        if path == '/logout':
            jar = SimpleCookie(self.headers.get('Cookie', ''))
            if COOKIE in jar:
                with SLOCK:
                    SESSIONS.pop(jar[COOKIE].value, None)
            clear = self._cookie('', 0)
            return self._redirect(f'{CAS_BASE}/logout?service={urllib.parse.quote(PUBLIC_URL + "/", safe="")}', [clear])

        # ---- gestió: requereix sessió ----
        if path == '/api/me':
            user = self._user()
            if not user:
                return self._json(401, {'user': None})
            return self._json(200, {'user': user})

        if path == '/api/state':
            if not self._user():
                return self._json(401, {'error': 'cal iniciar sessió'})
            with LOCK:
                return self._json(200, read_state())

        if path in ('/', '/index.html'):
            if not self._user():
                return self._redirect('/login')
            return self._file(INDEX)

        self._json(404, {'error': 'no trobat'})

    def do_PUT(self):
        if self.path.split('?', 1)[0] != '/api/state':
            return self._json(404, {'error': 'no trobat'})
        user = self._user()
        if not user:
            return self._json(401, {'error': 'cal iniciar sessió'})
        try:
            n = int(self.headers.get('Content-Length', '-1'))
        except ValueError:
            n = -1
        if n < 0 or n > MAX_BODY:
            return self._json(413, {'error': 'mida no vàlida'})
        try:
            s = json.loads(self.rfile.read(n).decode('utf-8'))
        except (ValueError, UnicodeDecodeError):
            return self._json(400, {'error': 'JSON no vàlid'})
        if not is_state(s):
            return self._json(400, {'error': 'format no vàlid'})
        with LOCK:
            err = check_ownership(read_state(), s, user)
            if err:
                return self._json(403, {'error': err})
            write_state(s)
        self._json(200, {'ok': True})

    def log_message(self, fmt, *args):
        sys.stderr.write('%s - %s\n' % (self.address_string(), fmt % args))


if __name__ == '__main__':
    if not PUBLIC_URL.startswith(('http://', 'https://')):
        sys.exit('Cal definir PUBLIC_URL, p. ex. PUBLIC_URL=http://IP_DEL_CLUSTER:8080 python3 server.py')
    print(f'Reserves de sales: {PUBLIC_URL}  (escolta {HOST}:{PORT}, dades: {DATA})', flush=True)
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
