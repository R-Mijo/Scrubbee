# Copyright 2026 Marco Armijo (R-Mijo)
# SPDX-License-Identifier: Apache-2.0
"""What a double-click does: open the copy that is already running, or start one."""
import hmac
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import secrets
import sys
from threading import Thread
import time
import webbrowser

from .web import create_ui_server, instance_proof

USUAL_PORT = 8765


def _instance_file():
    """Holds the running copy's port and a random key. Never document content."""
    return Path(os.environ['LOCALAPPDATA']) / 'Scrubbee' / 'instance.json'


def _running_copy():
    """The address of this user's running copy. Another program on that port cannot pass the check."""
    try:
        saved = json.loads(_instance_file().read_bytes())
        challenge = secrets.token_hex(16)
        connection = HTTPConnection('127.0.0.1', int(saved['port']), timeout=5)
        try:
            connection.request('GET', '/api/instance', headers={'X-Scrubbee-Challenge': challenge})
            proof = json.loads(connection.getresponse().read(1000))['proof']
        finally:
            connection.close()
        if hmac.compare_digest(proof, instance_proof(saved['key'], challenge)):
            return f'http://127.0.0.1:{int(saved["port"])}/'
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError, HTTPException):
        pass
    return None


def _start(key):
    """Return (server, None), or (None, address) when another copy started first."""
    try:
        return create_ui_server(USUAL_PORT, key), None
    except OSError:
        # Another program has the usual port, or a second double-click started a copy just now.
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            url = _running_copy()
            if url:
                return None, url
            time.sleep(0.1)
        return create_ui_server(0, key), None


def _tell(message):
    if os.name == 'nt':
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, message, 'Scrubbee', 0x10040)  # Information icon, in front.
    else:
        print(message)


def _open_browser(url):
    folder = getattr(sys, '_MEIPASS', None)  # Set only in the packaged app.
    if os.name != 'nt' or not folder:
        return webbrowser.open(url)
    # Windows passes the packaged app's library folder on to programs it starts, so the browser
    # could load libraries from it. Clear it while the browser starts, then set it again: the
    # name model is loaded later and needs it.
    import ctypes
    ctypes.windll.kernel32.SetDllDirectoryW(None)
    try:
        return webbrowser.open(url)
    finally:
        ctypes.windll.kernel32.SetDllDirectoryW(folder)


def _open(url):
    if not _open_browser(url):
        # In its own thread, so the page can load while the message is still open.
        Thread(target=_tell, args=(f'Scrubbee is running. Open this address in your browser:\n\n{url}',)).start()


def launch(open_browser=True):
    key = secrets.token_hex(32)
    url = _running_copy()
    server = None
    if not url:
        server, url = _start(key)
    if not server:
        print(f'Scrubbee is already running at {url}')
        if open_browser:
            _open(url)
        return
    with server:
        try:
            _instance_file().parent.mkdir(parents=True, exist_ok=True)
            _instance_file().write_text(json.dumps({'port': server.server_port, 'key': key}), encoding='utf8')
        except (OSError, KeyError):
            pass  # Scrubbee still works. A second double-click then starts a second copy.
        print(f'Scrubbee is running at {server.url} Use Shut Down Scrubbee on the page to stop it.')
        if open_browser:
            _open(server.url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            try:
                _instance_file().unlink()
            except (OSError, KeyError):
                pass


def main():
    """Entry point of Scrubbee.exe. It has no console, so a problem is shown in a message box."""
    for name in ('stdout', 'stderr'):
        if getattr(sys, name) is None:  # Some libraries fail when there is nowhere to print.
            setattr(sys, name, open(os.devnull, 'w', encoding='utf8'))
    open_browser = '--no-browser' not in sys.argv[1:]
    try:
        launch(open_browser)
        return 0
    except Exception as error:
        if open_browser:
            _tell(f'Scrubbee could not start.\n\n{error}')
        return 1
