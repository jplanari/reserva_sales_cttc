#!/usr/bin/env python3
"""Servidor de reserves de sales per a la xarxa interna del grup.

Versió sense identificació UPC: qualsevol persona de la xarxa pot reservar,
modificar o cancel·lar, i cada reserva porta el nom de qui la fa.

- index.html: gestió de reserves (sense login).
- /vista i /vista?sala=ID: pantalles de disponibilitat, sense noms.

Només usa la biblioteca estàndard de Python (3.8+).

Ús:
    python3 server.py                       # http://0.0.0.0:8080
    PORT=9000 python3 server.py
    RESERVES_DATA=/ruta/reserves.json python3 server.py

Variables:
    HOST, PORT          adreça d'escolta (per defecte 0.0.0.0:8080)
    RESERVES_DATA       fitxer JSON de dades (per defecte reserves-data.json)
"""
import json
import os
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE = os.path.dirname(os.path.abspath(__file__))
INDEX = os.path.join(BASE, 'index.html')
VISTA = os.path.join(BASE, 'vista.html')
DATA = os.environ.get('RESERVES_DATA', os.path.join(BASE, 'reserves-data.json'))
HOST = os.environ.get('HOST', '0.0.0.0')
PORT = int(os.environ.get('PORT', '8080'))
MAX_BODY = 2 * 1024 * 1024  # 2 MiB
LOCK = threading.Lock()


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


def public_view(s):
    """Dades mínimes per a les pantalles: sense noms ni motius."""
    return {
        'rooms': [{'id': r.get('id'), 'name': r.get('name'), 'cap': r.get('cap')} for r in s['rooms']],
        'bookings': [{'roomId': b.get('roomId'), 'date': b.get('date'),
                      'start': b.get('start'), 'end': b.get('end')} for b in s['bookings']],
    }


class Handler(BaseHTTPRequestHandler):
    server_version = 'ReservesSales/4.0'

    def _send(self, code, body, ctype):
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code, obj):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode('utf-8'), 'application/json; charset=utf-8')

    def _file(self, path):
        with open(path, 'rb') as f:
            self._send(200, f.read(), 'text/html; charset=utf-8')

    def do_GET(self):
        path = self.path.split('?', 1)[0]
        if path in ('/', '/index.html'):
            return self._file(INDEX)
        if path == '/vista':
            return self._file(VISTA)
        if path == '/api/state':
            with LOCK:
                return self._json(200, read_state())
        if path == '/api/public':
            with LOCK:
                return self._json(200, public_view(read_state()))
        self._json(404, {'error': 'no trobat'})

    def do_PUT(self):
        if self.path.split('?', 1)[0] != '/api/state':
            return self._json(404, {'error': 'no trobat'})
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
            write_state(s)
        self._json(200, {'ok': True})

    def log_message(self, fmt, *args):
        sys.stderr.write('%s - %s\n' % (self.address_string(), fmt % args))


if __name__ == '__main__':
    print(f'Reserves de sales: http://{HOST}:{PORT}  (dades: {DATA})', flush=True)
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
