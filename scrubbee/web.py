# Copyright 2026 Marco Armijo (R-Mijo)
# SPDX-License-Identifier: Apache-2.0
"""Loopback-only local UI. No telemetry, outbound requests or server-side file storage."""
import base64
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import socket
from socketserver import TCPServer
from threading import Thread
import webbrowser
import zipfile
import xml.etree.ElementTree as ET

from . import __version__
from .core import MAX_BYTES, ScrubVault, scrub_text, restore_text
from .documents import MAX_FILE, prepare, word_text
from .keys import is_locked, lock, unlock
from .names import available

MAX_REQUEST = MAX_FILE * 3 // 2  # Room for the largest file, which grows by a third on the way here.


class _LocalServer(ThreadingHTTPServer):
    daemon_threads = True
    # Never share the port. On Windows, "reuse address" lets a second program take it over.
    allow_reuse_address = os.name != 'nt'
    allow_reuse_port = False

    def server_bind(self):
        if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        TCPServer.server_bind(self)  # HTTPServer's own version would also look up a name for 127.0.0.1.
        self.server_name, self.server_port = self.server_address
        self.url = f'http://127.0.0.1:{self.server_port}/'

    def handle_error(self, *_):
        pass  # A traceback could show submitted text.


def instance_proof(key, challenge):
    """Shows that a running copy knows the key its launcher saved, without revealing the key."""
    return hmac.new(key.encode(), challenge.encode(), 'sha256').hexdigest()


def create_ui_server(port=8765, instance_key=None, assistant=None):
    """With an assistant (see assistant.py), the page can send a clean copy to the AI app that started Scrubbee."""
    if type(port) is not int or not 0 <= port <= 65535:
        raise ValueError('Port must be between 0 and 65535')
    token = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(24)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass  # Never log submitted text, mappings, or filenames.

        def _host_ok(self):
            return self.headers.get('Host') == f'127.0.0.1:{self.server.server_port}'

        def _send(self, status, payload, html=False):
            data = payload.encode('utf8') if html else json.dumps(payload).encode('utf8')
            self.send_response(status)
            self.send_header('Content-Type', 'text/html; charset=utf-8' if html else 'application/json')
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('X-Frame-Options', 'DENY')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('Connection', 'close')
            self.send_header('Content-Security-Policy', f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if not self._host_ok():
                return self._send(403, {'error': 'Unexpected host'})
            if self.path == '/api/instance' and instance_key:
                return self._send(200, {'proof': instance_proof(instance_key, self.headers.get('X-Scrubbee-Challenge', ''))})
            if self.path != '/':
                return self._send(404, {'error': 'Not found'})
            page = Path(__file__).with_name('ui.html').read_text(encoding='utf8')
            for name, value in {'__NONCE__': nonce, '__TOKEN__': token, '__VERSION__': __version__, '__MAX_REQUEST__': str(MAX_REQUEST), '__MAX_FILE__': str(MAX_FILE), '__ASSISTANT__': assistant.name if assistant else '',
                                '__NAMES_AVAILABLE__': 'true' if available() else 'false'}.items():
                page = page.replace(name, value)
            self._send(200, page, html=True)

        def do_POST(self):
            origin = f'http://127.0.0.1:{self.server.server_port}'
            if (not self._host_ok() or self.headers.get('X-Scrubbee-Token') != token
                    or self.headers.get('Origin', origin) != origin
                    or self.headers.get('Sec-Fetch-Site') == 'cross-site'):
                return self._send(403, {'error': 'This page is from an earlier Scrubbee session. Save what you need from it, then reload it.'})
            if self.headers.get_content_type() != 'application/json':
                return self._send(415, {'error': 'JSON content required'})
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= MAX_REQUEST:
                    return self._send(413, {'error': 'Request exceeds size limit'})
                self.connection.settimeout(60)
                raw = self.rfile.read(length)
                if len(raw) != length:
                    raise ValueError('Incomplete request')
                payload = json.loads(raw)
                if not isinstance(payload, dict):
                    raise ValueError('Request must be an object')
                if self.path == '/api/scrub':
                    terms = payload.get('custom_terms', [])
                    auto_names = payload.get('auto_names', False)
                    settings = {'personal': payload.get('personal', False), 'keep': payload.get('keep')}
                    # Preparing the same content again keeps its placeholders, so an earlier copy can still be restored.
                    vault = ScrubVault.from_dict(payload['vault']) if payload.get('vault') else None
                    if type(auto_names) is not bool:
                        raise ValueError('Automatic names must be true or false')
                    if 'file_base64' in payload:
                        filename = payload.get('filename')
                        if not isinstance(filename, str) or len(filename) > 255:
                            raise ValueError('Filename required')
                        data = base64.b64decode(payload['file_base64'], validate=True)
                        output, report, vault, suffix = prepare(filename, data, custom_terms=terms, auto_names=auto_names, vault=vault, **settings)
                        response = dict(report, file_base64=base64.b64encode(output).decode('ascii'),
                                        filename='clean-copy-' + vault.session_id[:8] + suffix, is_word=suffix == '.docx')
                        response['scrubbed_text'] = word_text(output) if suffix == '.docx' else output.decode('utf-8-sig')
                    else:
                        report = scrub_text(payload.get('text'), vault, terms, auto_names=auto_names, **settings)
                        vault = report.vault
                        response = {'scrubbed_text': report.scrubbed_text, 'redactions_count': report.redactions_count,
                                    'counts_by_type': report.counts_by_type}
                    vault.to_json()  # Refuse a map that could be saved but not loaded again.
                    response['vault'] = vault.to_dict()
                    response['automatic_names'] = auto_names
                    self._send(200, response)
                elif self.path == '/api/restore':
                    vault = ScrubVault.from_dict(payload.get('vault'))
                    text = payload.get('text')
                    if not isinstance(text, str) or len(text.encode('utf8')) > MAX_BYTES:
                        raise ValueError('Text exceeds size limit')
                    self._send(200, {'restored_text': restore_text(text, vault)})
                elif self.path == '/api/key/lock':
                    self._send(200, {'key': lock(ScrubVault.from_dict(payload.get('vault')), payload.get('password')).decode('ascii')})
                elif self.path == '/api/key/unlock':
                    if not is_locked(payload.get('key')):
                        raise ValueError('This key is not locked.')
                    self._send(200, {'vault': unlock(payload['key'], payload.get('password')).to_dict()})
                elif self.path == '/api/send' and assistant:
                    assistant.receive(payload.get('text'), ScrubVault.from_dict(payload.get('vault')))
                    self._send(200, {'sent': True})
                elif self.path == '/api/incoming' and assistant:
                    self._send(200, assistant.take(payload.get('number')))
                elif self.path == '/api/shutdown':
                    self._send(200, {'stopped': True})
                    # From another thread, so this reply is complete before the app exits.
                    Thread(target=self.server.shutdown, daemon=True).start()
                else:
                    self._send(404, {'error': 'Unknown endpoint'})
            except (ValueError, TypeError, UnicodeError, zipfile.BadZipFile, ET.ParseError, OSError) as error:
                self._send(400, {'error': str(error)})
            except Exception as error:  # The error's own text could hold submitted text, so name only its type.
                self._send(500, {'error': f'Scrubbee could not process this content ({type(error).__name__}). Nothing was saved.'})

    server = _LocalServer(('127.0.0.1', port), Handler)
    server.session_token = token  # For trusted local clients and integration tests.
    return server


def serve(port=8765, open_browser=True):
    with create_ui_server(port) as server:
        print(f'Scrubbee is running at {server.url} Press Ctrl+C to stop it. No submitted files are saved by the server.')
        if open_browser:
            webbrowser.open(server.url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
