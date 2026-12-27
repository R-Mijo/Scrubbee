# Copyright 2026 Marco Armijo (R-Mijo)
# SPDX-License-Identifier: Apache-2.0
"""Double-click launcher, local server and command line. Synthetic data only."""
import base64
from contextlib import redirect_stderr, redirect_stdout
import ctypes
import importlib
from io import StringIO
import json
import os
from pathlib import Path
from queue import Empty, Queue
import re
import socket
import sys
import tempfile
from threading import Thread
import unittest
from unittest.mock import Mock, patch
import urllib.error
import urllib.request

from scrubbee import __version__, desktop
from scrubbee.cli import main as command_line
from scrubbee.names import available
from scrubbee.web import create_ui_server

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def ask(url, route='', payload=None, token=None):
    """Return (status, body) from a running copy. Without a token, use the one on its page."""
    if payload is None:
        request = urllib.request.Request(url + route)
    else:
        if token is None:
            token = re.search("TOKEN='([^']+)'", ask(url)[1]).group(1)
        request = urllib.request.Request(url + route, json.dumps(payload).encode(),
                                         {'Content-Type': 'application/json', 'X-Scrubbee-Token': token})
    try:
        with OPENER.open(request, timeout=10) as response:
            return response.status, response.read().decode()
    except urllib.error.HTTPError as error:
        with error:
            return error.code, error.read().decode()


def free_port():
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        return probe.getsockname()[1]


class LocalServerTests(unittest.TestCase):
    def setUp(self):
        self.server = create_ui_server(0)
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def test_shutdown_needs_the_session_token(self):
        self.assertEqual(ask(self.server.url, 'api/shutdown', {}, token='wrong')[0], 403)
        self.assertEqual(ask(self.server.url)[0], 200)
        self.assertEqual(ask(self.server.url, 'api/shutdown', {}), (200, '{"stopped": true}'))
        self.thread.join(timeout=5)
        self.assertFalse(self.thread.is_alive())

    def test_the_port_is_never_shared(self):
        with self.assertRaises(OSError):
            create_ui_server(self.server.server_port)
        with socket.socket() as other:
            # What Python's own server does. On Windows it could otherwise take over a port in use.
            other.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            with self.assertRaises(OSError):
                other.bind(('127.0.0.1', self.server.server_port))

    def test_starting_looks_up_no_names(self):
        with patch('socket.getfqdn', side_effect=AssertionError('no name lookups')):
            create_ui_server(0).server_close()

    def test_page_is_complete(self):
        status, page = ask(self.server.url)
        self.assertEqual(status, 200)
        self.assertEqual(re.findall('__[A-Z_]+__', page), [])
        self.assertIn('Version ' + __version__, page)
        self.assertIn('Shut Down Scrubbee', page)

    def test_browsers_are_told_not_to_send_private_text_away(self):
        # Some browsers check spelling or translate online when the user has turned that on.
        page = ask(self.server.url)[1]
        boxes = re.findall('<textarea[^>]*>', page)
        self.assertEqual(len(boxes), 3)
        for box in boxes:
            self.assertIn('spellcheck="false"', box)
        self.assertIn('translate="no"', page)

    def test_unexpected_problems_do_not_repeat_the_content(self):
        with patch('scrubbee.web.scrub_text', side_effect=KeyError('Zelda Quixote')):
            status, body = ask(self.server.url, 'api/scrub', {'text': 'Zelda Quixote'})
        self.assertEqual(status, 500)
        self.assertIn('KeyError', body)
        self.assertNotIn('Zelda', body)

    def test_a_map_too_large_to_load_is_refused(self):
        text = ' '.join(f'person{n}@example.invalid' for n in range(40))
        with patch('scrubbee.core.MAX_BYTES', 3000):
            status, body = ask(self.server.url, 'api/scrub', {'text': text})
        self.assertEqual(status, 400)
        self.assertIn('restoration map', body)

    def test_preview_leaves_out_the_excel_marker(self):
        data = base64.b64encode(b'\xef\xbb\xbfmail\r\na@example.invalid\r\n').decode()
        body = json.loads(ask(self.server.url, 'api/scrub', {'filename': 'x.csv', 'file_base64': data})[1])
        self.assertTrue(body['scrubbed_text'].startswith('mail'))
        self.assertTrue(base64.b64decode(body['file_base64']).startswith(b'\xef\xbb\xbfmail\r\n'))


class LauncherTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.saved = Path(folder.name) / 'Scrubbee' / 'instance.json'
        self.opened = Queue()
        for patcher in (patch.dict(os.environ, LOCALAPPDATA=folder.name), patch('sys.stdout', new_callable=StringIO),
                        patch('webbrowser.open', lambda url: self.opened.put(url) or True),
                        patch.object(desktop, 'USUAL_PORT', free_port())):
            patcher.start()
            self.addCleanup(patcher.stop)

    def launch(self):
        thread = Thread(target=desktop.launch, daemon=True)
        thread.start()
        return thread

    def address(self):
        return self.opened.get(timeout=15)

    def stop(self, url, *threads):
        ask(url, 'api/shutdown', {})
        for thread in threads:
            thread.join(timeout=5)
            self.assertFalse(thread.is_alive())

    def test_a_second_launch_opens_the_running_copy(self):
        thread = self.launch()
        url = self.address()
        self.assertEqual(url, f'http://127.0.0.1:{desktop.USUAL_PORT}/')
        self.assertEqual(set(json.loads(self.saved.read_bytes())), {'port', 'key'})
        desktop.launch()  # Returns at once, because it only opens the page.
        self.assertEqual(self.address(), url)
        self.stop(url, thread)
        self.assertFalse(self.saved.exists())

    def test_two_launches_at_the_same_moment_share_one_copy(self):
        threads = [self.launch(), self.launch()]
        first, second = self.address(), self.address()
        self.assertEqual(first, second)
        self.stop(first, *threads)

    def test_a_busy_port_is_replaced_by_a_free_one(self):
        with socket.socket() as other:
            other.bind(('127.0.0.1', desktop.USUAL_PORT))
            other.listen()
            other.settimeout(0)
            thread = self.launch()
            url = self.address()
            self.assertNotEqual(url, f'http://127.0.0.1:{desktop.USUAL_PORT}/')
            self.assertIn('Keep the details yours', ask(url)[1])
            self.stop(url, thread)

    def test_another_program_on_the_saved_port_is_not_trusted(self):
        with create_ui_server(0, 'a different key') as other:
            Thread(target=other.serve_forever, daemon=True).start()
            self.saved.parent.mkdir()
            self.saved.write_text(json.dumps({'port': other.server_port, 'key': 'the saved key'}))
            thread = self.launch()
            url = self.address()
            self.assertNotEqual(url, other.url)
            self.stop(url, thread)
            other.shutdown()

    def test_a_damaged_or_old_instance_file_does_not_stop_a_launch(self):
        self.saved.parent.mkdir()
        for content in ('', '[]', '{"port": "x", "key": 1}', json.dumps({'port': free_port(), 'key': 'old'})):
            with self.subTest(content=content):
                self.saved.write_text(content)
                thread = self.launch()
                self.stop(self.address(), thread)

    def test_works_without_a_place_for_the_instance_file(self):
        with patch.dict(os.environ):
            del os.environ['LOCALAPPDATA']
            thread = self.launch()
            self.stop(self.address(), thread)

    def test_the_address_is_shown_when_no_browser_opens(self):
        shown = Queue()
        with patch('webbrowser.open', return_value=False), patch.object(desktop, '_tell', shown.put):
            thread = self.launch()
            message = shown.get(timeout=15)
        url = re.search(r'http://127\.0\.0\.1:\d+/', message).group()
        self.stop(url, thread)

    def test_a_failed_start_is_shown_and_never_silent(self):
        shown = []
        with patch.object(desktop, 'launch', side_effect=OSError('no ports left')), patch.object(desktop, '_tell', shown.append):
            with patch.object(sys, 'argv', ['Scrubbee.exe', 'C:\\dropped file.docx']):
                self.assertEqual(desktop.main(), 1)
            with patch.object(sys, 'argv', ['Scrubbee.exe', '--no-browser']):
                self.assertEqual(desktop.main(), 1)
        self.assertEqual(shown, ['Scrubbee could not start.\n\nno ports left'])

    def test_no_browser_option_opens_nothing(self):
        with patch.object(desktop, 'launch') as launch, patch.object(sys, 'argv', ['Scrubbee.exe', '--no-browser']):
            self.assertEqual(desktop.main(), 0)
        launch.assert_called_once_with(False)
        with self.assertRaises(Empty):
            self.opened.get_nowait()


class PackagedAppTests(unittest.TestCase):
    def test_the_browser_does_not_inherit_the_library_folder(self):
        calls = []
        windows = Mock()
        windows.kernel32.SetDllDirectoryW.side_effect = calls.append
        with patch.object(os, 'name', 'nt'), patch.object(sys, '_MEIPASS', 'app folder', create=True), \
                patch.object(ctypes, 'windll', windows, create=True), \
                patch.object(desktop.webbrowser, 'open', side_effect=lambda url: calls.append(url) or True):
            self.assertTrue(desktop._open_browser('page'))
        self.assertEqual(calls, [None, 'page', 'app folder'])  # Set again, because the name model loads later.

    def test_printing_without_a_console_is_not_an_error(self):
        def launch(open_browser):
            with sys.stdout, sys.stderr:
                print('ready')
                print('note', file=sys.stderr)
        with patch.object(sys, 'stdout', None), patch.object(sys, 'stderr', None), \
                patch.object(sys, 'argv', ['Scrubbee.exe', '--no-browser']), patch.object(desktop, 'launch', launch):
            self.assertEqual(desktop.main(), 0)


class CommandLineTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def run_command(self, *arguments):
        output, errors = StringIO(), StringIO()
        with redirect_stdout(output), redirect_stderr(errors):
            try:
                code = command_line([str(argument) for argument in arguments])
            except SystemExit as exit_:
                code = exit_.code
        return code, output.getvalue() + errors.getvalue()

    def test_restored_files_are_byte_for_byte_the_original(self):
        source = self.folder / 'list.csv'
        original = '\ufeffname,mail\r\nZo\u00eb,zoe@example.invalid\r\nlast line\n\ttab\r'.encode()
        source.write_bytes(original)
        prepared, saved, restored = (self.folder / name for name in ('out.csv', 'map.json', 'back.csv'))
        self.assertEqual(self.run_command('scrub', source, '--out', prepared, '--vault', saved, '--name', 'Zo\u00eb')[0], 0)
        self.assertNotIn(b'zoe@', prepared.read_bytes())
        self.assertEqual(self.run_command('restore', prepared, '--vault', saved, '--out', restored)[0], 0)
        self.assertEqual(restored.read_bytes(), original)

    def test_common_mistakes_are_explained(self):
        saved = self.folder / 'map.json'
        saved.write_text('{"format": 1}')
        for name, content, expected in (('reply.docx', b'PK', 'not on Word files'), ('reply.txt', b'caf\xe9', 'not saved as UTF-8')):
            (self.folder / name).write_bytes(content)
            with self.subTest(name=name):
                code, message = self.run_command('restore', self.folder / name, '--vault', saved, '--out', self.folder / 'x.txt')
                self.assertEqual(code, 2)
                self.assertIn(expected, message)
        self.assertFalse((self.folder / 'x.txt').exists())

    def test_version(self):
        self.assertEqual(self.run_command('--version'), (0, f'Scrubbee {__version__}\n'))

    def test_names_are_not_ready_without_the_model_package_details(self):
        # spaCy cannot load a model whose files are there but whose package details are not.
        for package in ('spacy', 'en_core_web_sm'):
            (self.folder / package).mkdir()
            (self.folder / package / '__init__.py').touch()
        with patch.object(sys, 'path', [str(self.folder)]):
            self.assertFalse(available())
            details = self.folder / 'en_core_web_sm-3.8.0.dist-info'
            details.mkdir()
            (details / 'METADATA').write_text('Metadata-Version: 2.1\nName: en_core_web_sm\nVersion: 3.8.0\n')
            importlib.invalidate_caches()  # Python may remember the folder as it was a moment ago.
            self.assertTrue(available())


if __name__ == '__main__':
    unittest.main()
