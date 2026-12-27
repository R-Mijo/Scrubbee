# Copyright 2026 Marco Armijo (R-Mijo)
# SPDX-License-Identifier: Apache-2.0
"""What an AI app can and cannot get from Scrubbee. All data is made up."""
import base64
from io import BytesIO
import json
from pathlib import Path
import re
import subprocess
import sys
from threading import Thread
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request

from scrubbee import assistant
from scrubbee.assistant import Assistant, Connection, _parts
from scrubbee.core import TOKEN_RE, scrub_text
from scrubbee.web import create_ui_server

TEXT = 'Patient: Ana Ruiz, ana@example.invalid'


class AssistantTests(unittest.TestCase):
    def setUp(self):
        self.pages = []
        self.assistant = Assistant(self.pages.append)
        self.report = scrub_text(TEXT, personal=True)

    def ask(self, method, request=1, **params):
        output = BytesIO()
        connection = Connection(self.assistant, output)
        connection.read([json.dumps({'jsonrpc': '2.0', 'id': request, 'method': method, 'params': params}).encode()])
        if method != 'tools/call':
            return json.loads(output.getvalue())
        connection.answer(request, method, params)  # Again in this thread, so the answer is there.
        return json.loads(output.getvalue().splitlines()[-1])

    def use(self, name, **arguments):
        result = self.ask('tools/call', name=name, arguments=arguments)['result']
        return result['content'][0]['text'], result['isError']

    def send(self):
        self.assistant.receive(self.report.scrubbed_text, self.report.vault)

    def test_the_ai_gets_only_what_the_user_sends(self):
        with patch.object(assistant, 'WAIT', 0.01):
            text, failed = self.use('open_scrubbee')
        self.assertFalse(failed)
        self.assertIn('not sent the clean copy yet', text)
        self.assertEqual(set(self.pages), {''})
        self.send()
        text, failed = self.use('get_clean_copy')
        self.assertFalse(failed)
        self.assertIn(self.report.scrubbed_text, text)
        self.assertNotRegex(text, 'Ana|Ruiz|example')

    def test_waits_for_the_user(self):
        self.assistant.open_page = lambda _: Thread(target=self.send).start()
        self.assertIn(self.report.scrubbed_text, self.assistant.open_scrubbee())

    def test_real_details_go_to_the_page_only(self):
        self.send()
        text, failed = self.use('put_details_back', text='Dear ' + self.report.scrubbed_text)
        self.assertFalse(failed)
        self.assertNotRegex(text, 'Ana|Ruiz|example')
        taken = self.assistant.take(self.pages[-1].removeprefix('#back='))
        self.assertEqual(taken, {'text': 'Dear ' + self.report.scrubbed_text, 'vaults': [self.report.vault.to_dict()]})
        with self.assertRaises(ValueError):
            self.assistant.take('0' * 32)

    def test_changed_markers_are_refused(self):
        self.send()
        for text in ('no markers', self.report.scrubbed_text.replace(':EMAIL:1]]', ':EMAIL:9]]'), self.report.scrubbed_text.replace(':EMAIL:1]]', ':EMAIL 1')):
            with self.subTest(text):
                self.assertTrue(self.use('put_details_back', text=text)[1])
        self.assertEqual(self.pages, [])

    def test_a_copy_from_before_a_restart_needs_the_key(self):
        text, failed = self.use('put_details_back', text=self.report.scrubbed_text)
        self.assertFalse(failed)
        self.assertIn('key file', text)
        self.assertEqual(self.assistant.take(self.pages[-1].removeprefix('#back='))['vaults'], [])

    def test_wrong_calls(self):
        self.send()
        for name, arguments in (('get_clean_copy', {'copy': 2}), ('get_clean_copy', {'part': 2}), ('get_clean_copy', {'part': 'x'}),
                                ('open_scrubbee', {'path': 'C:\\x'}), ('put_details_back', {})):
            with self.subTest(name=name, arguments=arguments):
                self.assertTrue(self.use(name, **arguments)[1])

    def test_old_and_new_protocol(self):
        old = self.ask('initialize', protocolVersion='2025-06-18', clientInfo={'name': 'claude-ai'})['result']
        self.assertEqual((old['protocolVersion'], self.assistant.name), ('2025-06-18', 'Claude'))
        self.assertEqual(self.ask('initialize', protocolVersion='1999-01-01')['result']['protocolVersion'], assistant.LEGACY[0])
        meta = {'io.modelcontextprotocol/protocolVersion': '2026-07-28'}
        for method in ('server/discover', 'tools/list'):
            result = self.ask(method, _meta=meta)['result']
            self.assertEqual((result['resultType'], result['cacheScope']), ('complete', 'public'))
        self.assertEqual(self.ask('tools/list', _meta={**meta, 'io.modelcontextprotocol/protocolVersion': '2099-01-01'})['error']['code'], -32022)
        self.assertEqual(self.ask('resources/list')['error']['code'], -32601)
        self.assertEqual(self.ask('tools/call', name='format_disk')['error']['code'], -32602)

    def test_long_copies_come_in_parts(self):
        text = ('x' * 50 + ' [[SCRUB:' + 'a' * 32 + ':PERSON:1]]') * 2000
        parts = _parts(text)
        self.assertEqual(''.join(parts), text)
        self.assertEqual(sum(len(TOKEN_RE.findall(part)) for part in parts), 2000)
        self.assertLessEqual(max(map(len, parts)), assistant.PART + 200)

    def test_only_the_page_can_send(self):
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

        def post(server, token, route='api/send'):
            body = json.dumps({'text': self.report.scrubbed_text, 'vault': self.report.vault.to_dict()}).encode()
            try:
                with opener.open(urllib.request.Request(server.url + route, body, {'Content-Type': 'application/json', 'X-Scrubbee-Token': token}), timeout=5) as response:
                    return response.status
            except urllib.error.HTTPError as error:
                with error:
                    return error.code
        for helper, expected in ((self.assistant, 200), (None, 404)):
            with create_ui_server(0, assistant=helper) as server:
                Thread(target=server.serve_forever, daemon=True).start()
                self.assertEqual(post(server, 'wrong'), 403)
                self.assertEqual(post(server, server.session_token), expected)
                server.shutdown()
        self.assertEqual(len(self.assistant.copies), 1)

    def test_reads_a_document_while_waiting_for_the_ai_app(self):
        """In a real process: Windows once blocked the PDF library until the AI app sent its next message."""
        program = ('import sys; from scrubbee import assistant, desktop; '
                   'desktop._open_browser = lambda url: print(url, file=sys.stderr, flush=True) or True; assistant.serve()')
        root = Path(__file__).resolve().parent.parent
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        process = subprocess.Popen([sys.executable, '-c', program], cwd=root, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        with process:
            try:
                call = {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': 'open_scrubbee'}}
                process.stdin.write(json.dumps(call).encode() + b'\n')
                process.stdin.flush()
                url = process.stderr.readline().decode().strip()
                with opener.open(url, timeout=30) as response:
                    token = re.search("TOKEN='([^']+)'", response.read().decode()).group(1)

                def post(route, payload):
                    request = urllib.request.Request(url + route, json.dumps(payload).encode(), {'Content-Type': 'application/json', 'X-Scrubbee-Token': token})
                    with opener.open(request, timeout=60) as response:
                        return json.loads(response.read())
                document = base64.b64encode((root / 'tests' / 'files' / 'note.pdf').read_bytes()).decode()
                clean = post('api/scrub', {'filename': 'note.pdf', 'file_base64': document, 'custom_terms': ['Jane Smith']})
                post('api/send', {'text': clean['scrubbed_text'], 'vault': clean['vault']})
                answer = json.loads(process.stdout.readline())['result']['content'][0]['text']
                self.assertIn(clean['scrubbed_text'].strip(), answer)
                self.assertNotIn('Jane', answer)
                process.stdin.close()
                self.assertEqual(process.wait(timeout=30), 0)
            finally:
                process.kill()


if __name__ == '__main__':
    unittest.main()
