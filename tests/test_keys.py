# Copyright 2026 Marco Armijo (R-Mijo)
# SPDX-License-Identifier: Apache-2.0
"""Optional password for key files. Synthetic data only."""
import base64
from contextlib import redirect_stderr, redirect_stdout
import copy
import hashlib
from io import StringIO
import json
from pathlib import Path
import tempfile
from threading import Barrier, Lock, Thread
import time
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request

try:
    import cryptography
except ImportError:
    cryptography = None
from scrubbee import core, keys
from scrubbee.assistant import Assistant
from scrubbee.cli import main as command_line
from scrubbee.core import ScrubVault, scrub_text
from scrubbee.keys import PasswordNeeded, is_locked, lock, unlock
from scrubbee.web import create_ui_server

PASSWORD = 'four plain words here'
# Locked by the first version that had passwords. Never change it: every later version must open it.
FIRST = json.loads('''{"format": 2, "session_id": "ab40a6a130f258b2aeefb3ea703971d0",
 "kdf": {"name": "scrypt", "n": 131072, "r": 8, "p": 1, "salt": "wWduXiIBahL4jntLLI1EIA=="},
 "cipher": {"name": "AES-256-GCM", "nonce": "3XlqzjkI3RLdhS5+"},
 "ciphertext": "KQ5twi+H3zlwblhJGvEwafd/R1nwxpiEQ0uGnxvG10SHanDYMnf457UkS/atxq+xxdBmlF9vTghYuLSmQ2CX39d7XUNRb/819U5B4zOs8ajhwk+JrXiiB+2Q54/WTrZ1d/7agK1e4L0gI4TGX5Ds79DoFT19rvbi7Z7PE8WrKk7tCYCWAprSg73LSIBMaaJ7Bea8V8l+nhG5HhiLJ59bOh0/NzxKZFVc9zismowDnZxbkXRiUbojO1atOYlU6ui+1gTTIKN2ph0W7BrEqgGHRogRWvOW4ZXXfZJK9hir4wjpBjo7RZ9JUnKx+s/wS4EdLnFmVe5piqrp/aBl9SBUcFavly/JgGKenha2rhZSZH2fIYiKYImJy97liaMK/IBSI9++XJJtPGmeriIgvGYvag9INAWucqwAkIVSEqIPhcEpW6qglXNmdv4="}''')


def vault_of(*details):
    vault = ScrubVault()
    for detail in details:
        vault.token('CUSTOM', detail)
    return vault


def locked(vault, password=PASSWORD):
    return json.loads(lock(vault, password))


def refusal(action, *arguments):
    try:
        action(*arguments)
    except ValueError as error:
        return str(error)
    return None


class WithoutLibraryTests(unittest.TestCase):
    def test_keys_without_a_password_need_no_library(self):
        with patch.dict('sys.modules', {'cryptography.hazmat.primitives.ciphers.aead': None}), tempfile.TemporaryDirectory() as folder:
            path, vault = Path(folder) / 'key.json', vault_of('Jane Smith')
            vault.save(path)
            self.assertEqual(path.read_bytes(), json.dumps(vault.to_dict(), indent=2).encode())  # The file is the same as before passwords.
            self.assertEqual(ScrubVault.load(path), vault)
            self.assertIn('not installed', refusal(lock, vault, PASSWORD))

    def test_scrypt_matches_its_published_example(self):
        # RFC 7914, section 12.
        self.assertEqual(hashlib.scrypt(b'password', salt=b'NaCl', n=1024, r=8, p=16, dklen=64).hex(),
                         'fdbabe1c9d3472007856e7190d01e9fe7c6ad7cbc8237830e77376634b373162'
                         '2eaf30d92e22a3886ff109279d9830dac727afb94a83ee6d8360cbdfa2cc0640')


@unittest.skipUnless(cryptography, 'cryptography is not installed')
class LockTests(unittest.TestCase):
    def setUp(self):
        # Easier settings, to save time. The classes below use the real ones.
        easier = patch.dict(keys._KDF, n=1024)
        easier.start()
        self.addCleanup(easier.stop)

    def test_a_locked_key_opens_with_its_password(self):
        for details in ((), ('Jane Smith',), ('José Ñúñez', 'Zoë 🐝', '佐藤', 'a "quoted"\\\n line\u2028\x00')):
            with self.subTest(details=details):
                vault = vault_of(*details)
                self.assertEqual(unlock(locked(vault), PASSWORD), vault)

    def test_nothing_private_is_readable_in_the_file(self):
        vault = vault_of('Jane Smith')
        content = lock(vault, PASSWORD)
        for word in (b'Jane', b'Smith', b'CUSTOM', b'token', PASSWORD.encode()):
            self.assertNotIn(word, content)
        self.assertEqual(json.loads(content)['session_id'], vault.session_id)
        self.assertNotEqual(json.loads(content)['ciphertext'], locked(vault)['ciphertext'])  # New salt and nonce every time.

    def test_the_largest_key_opens_again(self):
        with patch.object(core, 'MAX_BYTES', 300_000), patch.object(keys, 'MAX_LOCKED', 404_096), tempfile.TemporaryDirectory() as folder:
            vault = vault_of('x')
            size = len(vault.to_json())
            vault = ScrubVault()
            vault.token('CUSTOM', 'x' * (300_000 - size + 1))
            self.assertEqual(len(vault.to_json()), 300_000)
            path = Path(folder) / 'key.json'
            vault.save(path, PASSWORD)
            self.assertGreater(path.stat().st_size, 300_000)
            self.assertEqual(ScrubVault.load(path, PASSWORD), vault)
            vault = ScrubVault()
            vault.token('CUSTOM', 'x' * (300_000 - size + 2))
            self.assertIn('Nothing was saved', refusal(vault.save, Path(folder) / 'too-large.json', PASSWORD))
            self.assertFalse((Path(folder) / 'too-large.json').exists())
            path.write_bytes(b' ' * 404_097)
            self.assertIn('size limit', refusal(ScrubVault.load, path, PASSWORD))

    def test_only_a_usable_password_is_accepted(self):
        vault = vault_of('Jane Smith')
        for password in ('', 'x' * 11, 'e\u0301' * 11, 'x' * 1025, '\ud800' * 12, None, 123456789012, ['x'] * 12):
            with self.subTest(password=password):
                self.assertTrue(refusal(lock, vault, password))
        for password in ('x' * 12, 'x' * 1024, ' ' * 12, '🐝' * 1024):
            with self.subTest(password=password[:12]):
                self.assertEqual(unlock(locked(vault, password), password), vault)

    def test_a_wrong_password_opens_nothing(self):
        key = locked(vault_of('Jane Smith'))
        for password in (PASSWORD + ' ', PASSWORD.upper(), 'x', 'x' * 5000):
            with self.subTest(password=password[:30]):
                self.assertEqual(refusal(unlock, key, password), keys._WRONG)
        for password in (None, ''):
            with self.assertRaises(PasswordNeeded):
                unlock(key, password)

    def test_the_same_accents_typed_two_ways(self):
        vault = vault_of('Jane Smith')
        self.assertEqual(unlock(locked(vault, 'contrase\u00f1a caf\u00e9'), 'contrasen\u0303a cafe\u0301'), vault)
        self.assertEqual(unlock(locked(vault, 'contrasen\u0303a cafe\u0301'), 'contrase\u00f1a caf\u00e9'), vault)

    def test_any_change_to_the_file_is_refused(self):
        key = locked(vault_of('Jane Smith'))

        def flipped(text):
            data = bytearray(base64.b64decode(text))
            data[len(data) // 2] ^= 1
            return base64.b64encode(data).decode()
        for name, change in {
                'content': lambda k: k.update(ciphertext=flipped(k['ciphertext'])),
                'end of the content': lambda k: k.update(ciphertext=base64.b64encode(base64.b64decode(k['ciphertext'])[:-1]).decode()),
                'salt': lambda k: k['kdf'].update(salt=flipped(k['kdf']['salt'])),
                'nonce': lambda k: k['cipher'].update(nonce=flipped(k['cipher']['nonce'])),
                'session': lambda k: k.update(session_id='0' * 32),
                'session type': lambda k: k.update(session_id=None),
                'extra field': lambda k: k.update(note='x'),
                'content of another key': lambda k: k.update(ciphertext=locked(vault_of('Bob'))['ciphertext'])}.items():
            with self.subTest(change=name):
                changed = copy.deepcopy(key)
                change(changed)
                self.assertIn(refusal(unlock, changed, PASSWORD), (keys._WRONG, keys._BROKEN))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'key.json'
            path.write_bytes(lock(vault_of('Jane Smith'), PASSWORD)[:-20])
            self.assertIn('not a Scrubbee', refusal(ScrubVault.load, path, PASSWORD))

    def test_a_file_cannot_choose_its_own_settings(self):
        """Refused at once, before any work that a file could make slow or large."""
        key = locked(vault_of('Jane Smith'))
        changes = [('kdf', name, value) for name, values in {
            'n': (2 ** 40, 2, 0, -1, '131072', True, None, 131072.0), 'r': (2 ** 30, '8', True), 'p': (2 ** 30, True), 'name': ('pbkdf2', None, []),
            'salt': ('', 'AAAA', base64.b64encode(bytes(17)).decode(), 'not base64', 5, None)}.items() for value in values]
        changes += [('cipher', name, value) for name, values in {
            'name': ('none', 'AES-128-GCM', None), 'nonce': ('', base64.b64encode(bytes(16)).decode(), 7)}.items() for value in values]
        for part, name, value in changes:
            with self.subTest(part=part, name=name, value=value), patch.object(keys, '_cipher', side_effect=AssertionError('did the work')):
                changed = copy.deepcopy(key)
                changed[part][name] = value
                started = time.monotonic()
                self.assertEqual(refusal(unlock, changed, PASSWORD), keys._BROKEN)
                self.assertLess(time.monotonic() - started, 0.1)
        for part in ('kdf', 'cipher', 'ciphertext', 'session_id'):
            for value in (None, [], 'x', 5):
                with self.subTest(part=part, value=value), patch.object(keys, '_cipher', side_effect=AssertionError('did the work')):
                    if part != 'session_id':
                        self.assertEqual(refusal(unlock, {**key, part: value}, PASSWORD), keys._BROKEN)
                    self.assertEqual(refusal(unlock, {name: key[name] for name in key if name != part}, PASSWORD), keys._BROKEN)
        for kind in (True, 2.0, '2', 3, None):
            self.assertFalse(is_locked({**key, 'format': kind}))

    def test_two_keys_never_open_at_the_same_time(self):
        """Each one takes 128 MB of memory for a moment."""
        key, running, most, guard = locked(vault_of('Jane Smith')), 0, 0, Lock()
        real, together = hashlib.scrypt, Barrier(3)

        def counted(*arguments, **settings):
            nonlocal running, most
            with guard:
                running += 1
                most = max(most, running)
            time.sleep(0.02)
            try:
                return real(*arguments, **settings)
            finally:
                with guard:
                    running -= 1

        def one():
            together.wait()
            unlock(key, PASSWORD)
        with patch.object(keys.hashlib, 'scrypt', side_effect=counted) as scrypt:
            threads = [Thread(target=one) for _ in range(3)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertEqual((scrypt.call_count, most), (3, 1))


@unittest.skipUnless(cryptography, 'cryptography is not installed')
class RealSettingsTests(unittest.TestCase):
    def test_the_first_locked_key_still_opens(self):
        vault = unlock(FIRST, PASSWORD)
        self.assertEqual(sorted(vault.token_to_raw.values()), ['Jane Smith', 'jane.smith@example.invalid'])

    def test_new_keys_use_the_same_settings(self):
        key = locked(vault_of('Jane Smith'))
        for part, name in (('kdf', 'salt'), ('cipher', 'nonce')):
            self.assertEqual({**key[part], name: ''}, {**FIRST[part], name: ''})


@unittest.skipUnless(cryptography, 'cryptography is not installed')
class PasswordOnThePageTests(unittest.TestCase):
    def setUp(self):
        self.assistant = Assistant(lambda address: None)
        self.server = create_ui_server(0, assistant=self.assistant)
        Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def ask(self, route, payload, **headers):
        headers = {'Content-Type': 'application/json', 'X-Scrubbee-Token': self.server.session_token, **headers}
        try:
            with self.opener.open(urllib.request.Request(self.server.url + route, json.dumps(payload).encode(), headers), timeout=20) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            with error:
                return error.code, json.load(error)

    def test_lock_and_unlock(self):
        prepared = self.ask('api/scrub', {'text': 'Call José at jose@example.invalid', 'custom_terms': ['José']})[1]
        status, answer = self.ask('api/key/lock', {'vault': prepared['vault'], 'password': PASSWORD})
        self.assertEqual((status, list(answer)), (200, ['key']))
        self.assertNotIn('example.invalid', answer['key'])
        key = json.loads(answer['key'])
        self.assertEqual(self.ask('api/key/unlock', {'key': key, 'password': PASSWORD}), (200, {'vault': prepared['vault']}))
        for route, payload, words in (
                ('api/key/unlock', {'key': key, 'password': 'a wrong password'}, 'did not open'), ('api/key/unlock', {'key': key}, 'Type its password'),
                ('api/key/unlock', {'key': prepared['vault'], 'password': PASSWORD}, 'not locked'), ('api/key/unlock', {}, 'not locked'),
                ('api/key/lock', {'vault': prepared['vault'], 'password': 'too short'}, 'at least 12'), ('api/key/lock', {'vault': prepared['vault']}, 'must be text'),
                ('api/key/lock', {'password': PASSWORD}, 'Unsupported')):
            with self.subTest(route=route, words=words):
                status, answer = self.ask(route, payload)
                self.assertEqual(status, 400)
                self.assertIn(words, answer['error'])
                self.assertNotIn(payload.get('password', PASSWORD), answer['error'])

    def test_the_ai_app_learns_nothing(self):
        report = scrub_text('Jane Smith called', None, ['Jane Smith'])
        key = json.loads(self.ask('api/key/lock', {'vault': report.vault.to_dict(), 'password': PASSWORD})[1]['key'])
        self.assertEqual(self.ask('api/key/unlock', {'key': key, 'password': PASSWORD})[0], 200)
        self.assertEqual((self.assistant.copies, self.assistant.keys, self.assistant.waiting), ([], {}, {}))
        answer = self.assistant.put_details_back(report.scrubbed_text)
        self.assertIn('needs the key for this copy', answer)  # The user opens the locked key on the page.
        self.assertNotIn('password', answer)

    def test_other_programs_cannot_use_the_routes(self):
        for route in ('api/key/lock', 'api/key/unlock'):
            for headers in ({'Origin': 'https://attacker.invalid'}, {'Host': 'attacker.invalid'}, {'X-Scrubbee-Token': ''}):
                with self.subTest(route=route, headers=headers):
                    self.assertEqual(self.ask(route, {}, **headers)[0], 403)


@unittest.skipUnless(cryptography, 'cryptography is not installed')
class PasswordOnTheCommandLineTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.note, self.clean, self.map, self.back = (Path(folder.name) / name for name in ('note.txt', 'clean.txt', 'map.json', 'back.txt'))
        self.note.write_text('Email jane.smith@example.invalid', encoding='utf8')

    def run_it(self, *arguments, typed=()):
        output, prompts = StringIO(), []
        answers = iter(typed)

        def answer(prompt):
            prompts.append(prompt)
            return next(answers)
        with patch('scrubbee.cli.getpass', answer), redirect_stdout(output), redirect_stderr(output):
            try:
                code = command_line([str(argument) for argument in arguments]) or 0
            except SystemExit as stop:
                code = stop.code
        self.assertFalse([word for word in typed if word and word in output.getvalue()])
        return code, output.getvalue(), len(prompts)

    def scrub(self, *more, typed=()):
        return self.run_it('scrub', self.note, '--out', self.clean, '--vault', self.map, *more, typed=typed)

    def test_lock_the_map_and_restore(self):
        code, output, asked = self.scrub('--encrypt-map', typed=[PASSWORD, PASSWORD])
        self.assertEqual((code, asked), (0, 2), output)
        self.assertTrue(is_locked(json.loads(self.map.read_bytes())))
        restore = ('restore', self.clean, '--vault', self.map, '--out', self.back)
        code, output, asked = self.run_it(*restore, typed=['not the password'])
        self.assertEqual((code, asked, self.back.exists()), (2, 1, False), output)
        self.assertIn('did not open', output)
        self.assertEqual(self.run_it(*restore, typed=[PASSWORD])[::2], (0, 1))
        self.assertEqual(self.back.read_bytes(), self.note.read_bytes())

    def test_a_bad_new_password_saves_nothing(self):
        for typed, words in ((['short'], 'at least 12'), ([PASSWORD, PASSWORD + 'x'], 'not the same')):
            with self.subTest(words=words):
                code, output, _ = self.scrub('--encrypt-map', typed=typed)
                self.assertEqual(code, 2)
                self.assertIn(words, output)
                self.assertFalse(self.clean.exists() or self.map.exists())

    def test_without_the_option_nothing_is_asked(self):
        self.assertEqual(self.scrub()[::2], (0, 0))
        self.assertEqual(json.loads(self.map.read_bytes())['format'], 1)
        self.assertEqual(self.run_it('restore', self.clean, '--vault', self.map, '--out', self.back)[::2], (0, 0))
        self.assertEqual(self.back.read_bytes(), self.note.read_bytes())


if __name__ == '__main__':
    unittest.main()
