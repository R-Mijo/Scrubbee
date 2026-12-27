# Copyright 2026 Marco Armijo (R-Mijo)
# SPDX-License-Identifier: Apache-2.0
"""Runs a finished Scrubbee build the way a user would, and stops at the first problem.

    python scripts/smoke_windows.py "C:\\path to\\Scrubbee-1.0.0" ["C:\\path to\\Scrubbee-1.0.0-for-Claude.mcpb"]

Close Scrubbee first. Uses made-up data and a temporary folder. The app itself never uses this Python.
"""
import base64
from io import BytesIO
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
import xml.etree.ElementTree as ET

W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
OFFICE = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
PACKAGE = 'http://schemas.openxmlformats.org/package/2006'
TEXT = 'Jane Smith spoke with Michael Johnson about the renewal. Email: jane.smith@example.invalid.'
PRIVATE = re.compile(rb'jane|smith|michael|johnson|example\.invalid|555-0142|45-6789', re.I)
SAMPLES = Path(__file__).resolve().parent.parent / 'tests' / 'files'  # One made-up document of every type.
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def check(name, passed, detail=''):
    if not passed:
        raise SystemExit(f'FAILED: {name}. {detail}')
    print(f'ok      {name}', flush=True)


def word_file(more=''):
    """TEXT with a name split across formatting and an email link, plus a header and private file properties."""
    def run(text, style=''):
        return f'<w:r>{style}<w:t xml:space="preserve">{text}</w:t></w:r>'
    paragraph = (run('Jane ', '<w:rPr><w:b/></w:rPr>') + run('Smith spoke with Michael Johnson about the renewal. Email: ')
                 + f'<w:hyperlink r:id="rId2">{run("jane.smith@example.invalid")}</w:hyperlink>' + run('.'))
    parts = {
        '[Content_Types].xml': f'<Types xmlns="{PACKAGE}/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            '<Override PartName="/word/header1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"/>'
            '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/></Types>',
        '_rels/.rels': f'<Relationships xmlns="{PACKAGE}/relationships"><Relationship Id="rId1" Type="{OFFICE}/officeDocument" Target="word/document.xml"/>'
            f'<Relationship Id="rId2" Type="{PACKAGE}/relationships/metadata/core-properties" Target="docProps/core.xml"/></Relationships>',
        'word/_rels/document.xml.rels': f'<Relationships xmlns="{PACKAGE}/relationships"><Relationship Id="rId1" Type="{OFFICE}/header" Target="header1.xml"/>'
            f'<Relationship Id="rId2" Type="{OFFICE}/hyperlink" Target="mailto:jane.smith@example.invalid" TargetMode="External"/></Relationships>',
        'word/document.xml': f'<w:document xmlns:w="{W}" xmlns:r="{OFFICE}"><w:body><w:p>{paragraph}</w:p>{more}'
            '<w:sectPr><w:headerReference w:type="default" r:id="rId1"/></w:sectPr></w:body></w:document>',
        'word/header1.xml': f'<w:hdr xmlns:w="{W}"><w:p>{run("Prepared by Michael Johnson for Jane Smith.")}</w:p></w:hdr>',
        'docProps/core.xml': f'<cp:coreProperties xmlns:cp="{PACKAGE}/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/">'
            '<dc:creator>Jane Smith</dc:creator><cp:lastModifiedBy>Michael Johnson</cp:lastModifiedBy></cp:coreProperties>',
    }
    output = BytesIO()
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, content in parts.items():
            archive.writestr(name, content)
    return output.getvalue()


def check_word_file(name, data):
    """Nothing private may be left in any part. Returns the prepared text."""
    with zipfile.ZipFile(BytesIO(data)) as archive:
        for part in archive.namelist():
            found = PRIVATE.search(archive.read(part)) or PRIVATE.search(part.encode())
            check(f'{name}: {part} holds no names or email', not found, str(found))
        document = ET.fromstring(archive.read('word/document.xml'))
    return ''.join(node.text or '' for node in document.iter(f'{{{W}}}t'))


def long_word_file(pages=50):
    """About 500 different words of ordinary text on each page."""
    names = ['Maria Lopez', 'David Chen', 'Sarah Miller', 'Robert Brown', 'Linda Davis', 'James Wilson', 'Emily Clark']
    lines = [f'On day {number} {names[number % 7]} called {names[number * 3 % 7]} from the Phoenix office about invoice {number * 37} and asked when the '
             f'repair of unit {number % 90} would be finished, because the tenant had waited {number % 12 + 2} weeks already. ' for number in range(pages * 15)]
    return word_file(''.join(f'<w:p><w:r><w:t xml:space="preserve">{"".join(lines[start:start + 3])}</w:t></w:r></w:p>' for start in range(0, len(lines), 3)))


def check_personal_details(app):
    """Places, addresses, birth dates, ages and traits, with the real model."""
    note = ('Maria Lopez is a 62-year-old Hispanic female. She was born on 4/12/1961, grew up in Tucson and moved to Chicago with her husband. '
            'She now lives at 1420 W Main St, Phoenix, AZ 85004. Marital status: Widowed. Member ID: ACME-0042. The meeting is on Friday.')
    status, body = app.ask('api/scrub', {'text': note, 'auto_names': True, 'personal': True})
    check('hides personal details', status == 200, body[:300])
    result = json.loads(body)
    left = re.findall(r'Maria|Lopez|62|Hispanic|female|1961|Tucson|Chicago|1420|Main|Phoenix|AZ|85004|Widowed|0042', re.sub(r'\[\[SCRUB.*?\]\]', '', result['scrubbed_text']))
    check('  all of them', not left, str(left))
    check('  and nothing else', 'The meeting is on Friday.' in result['scrubbed_text'], result['scrubbed_text'])
    check('  restores them', json.loads(app.ask('api/restore', {'text': result['scrubbed_text'], 'vault': result['vault']})[1])['restored_text'] == note)


def check_locked_key(app, result):
    """The finished app has the library that locks a key with a password."""
    password = 'made-up words for a test'
    started = time.monotonic()
    status, body = app.ask('api/key/lock', {'vault': result['vault'], 'password': password})
    check('locks a key with a password', status == 200 and not PRIVATE.search(body.encode()), body[:300])
    print(f'        it took {time.monotonic() - started:.1f} seconds')
    key = json.loads(json.loads(body)['key'])
    status, body = app.ask('api/key/unlock', {'key': key, 'password': password})
    check('  which opens it again', status == 200 and json.loads(body)['vault'] == result['vault'], body[:300])
    check('  and a wrong password does not', app.ask('api/key/unlock', {'key': key, 'password': password + 'x'})[0] == 400)


def check_every_type(app):
    """The app must read each sample, take out every private detail, and be able to put them back."""
    samples = sorted(SAMPLES.iterdir())
    check('has the sample documents', len(samples) >= 18, str(len(samples)))
    for sample in samples:
        started = time.monotonic()
        status, body = app.ask('api/scrub', {'filename': sample.name, 'file_base64': base64.b64encode(sample.read_bytes()).decode(),
                                             'auto_names': True, 'personal': True, 'custom_terms': ['Jane Smith', 'Michael Johnson']})
        check(f'reads {sample.name}', status == 200, body[:300])
        result = json.loads(body)
        output, text = base64.b64decode(result['file_base64']), result['scrubbed_text']
        if result['is_word']:
            check_word_file(sample.name, output)
        found = PRIVATE.search(text.encode()) or (not result['is_word'] and PRIVATE.search(output))
        check(f'  leaves nothing private in it ({time.monotonic() - started:.1f} seconds)', not found, str(found))
        restored = json.loads(app.ask('api/restore', {'text': text, 'vault': result['vault']})[1])['restored_text']
        check('  restores the details', all(detail in restored for detail in ('Jane Smith', 'jane.smith@example.invalid', '555-0142')), restored[:300])


class App:
    """One run of Scrubbee.exe."""

    def __init__(self, program, folder, environment, *arguments):
        self.instance = folder / 'Scrubbee' / 'instance.json'
        before = self.saved()
        started = time.monotonic()
        self.process = subprocess.Popen([program, *arguments], env=environment, cwd=folder)
        while self.saved() == before or not self.saved().endswith(b'}'):
            if self.process.poll() is not None or time.monotonic() - started > 120:
                self.process.kill()
                raise SystemExit(f'FAILED: Scrubbee.exe did not start. Exit code: {self.process.poll()}')
            time.sleep(0.05)
        self.port = json.loads(self.saved())['port']
        self.url = f'http://127.0.0.1:{self.port}/'
        self.page = self.ask()[1]
        self.token = re.search("TOKEN='([^']+)'", self.page).group(1)
        print(f'        page ready after {time.monotonic() - started:.1f} seconds', flush=True)

    def saved(self):
        return self.instance.read_bytes() if self.instance.exists() else b''

    def ask(self, route='', payload=None, **headers):
        body = None if payload is None else json.dumps(payload).encode()
        if payload is not None:
            headers = {'Content-Type': 'application/json', 'X-Scrubbee-Token': self.token, **headers}
        try:
            with OPENER.open(urllib.request.Request(self.url + route, body, headers), timeout=180) as response:
                return response.status, response.read().decode()
        except urllib.error.HTTPError as error:
            with error:
                return error.code, error.read().decode()

    def shut_down(self):
        self.ask('api/shutdown', {})
        return self.process.wait(timeout=30)


class AiApp:
    """Talks to Scrubbee the way Claude does."""

    def __init__(self, command, environment, folder):
        self.process = subprocess.Popen(command, env=environment, cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.count = 0
        greeting = self.ask('initialize', protocolVersion='2025-11-25', capabilities={}, clientInfo={'name': 'claude-ai', 'version': '1'})
        check('answers an AI app', greeting['serverInfo']['name'] == 'scrubbee', str(greeting))
        tools = [tool['name'] for tool in self.ask('tools/list')['tools']]
        check('  and offers its tools', tools == ['open_scrubbee', 'get_clean_copy', 'put_details_back'], str(tools))

    def send(self, method, **params):
        self.count += 1
        self.process.stdin.write(json.dumps({'jsonrpc': '2.0', 'id': self.count, 'method': method, 'params': params}).encode() + b'\n')
        self.process.stdin.flush()

    def ask(self, method, **params):
        self.send(method, **params)
        return self.receive()

    def receive(self):
        return json.loads(self.process.stdout.readline())['result']

    def close(self):
        self.process.stdin.close()
        try:
            return self.process.wait(timeout=30)
        finally:
            self.process.kill()


def check_ai_connection(program, folder, environment):
    opened = folder / 'opened-by-ai.txt'
    environment = dict(environment)
    environment['BROWSER'] = ('cmd /c echo %s>>' + str(opened).replace('\\', '\\\\')) if os.name == 'nt' else f'sh -c "echo %s >> {opened}"'

    def page(number):
        deadline = time.monotonic() + 30
        while not (opened.exists() and len(opened.read_text().split()) >= number) and time.monotonic() < deadline:
            time.sleep(0.1)
        check('  opens its page for the user', opened.exists() and len(opened.read_text().split()) == number)
        return opened.read_text().split()[-1]
    ai = AiApp([program, 'mcp'], environment, folder)
    try:
        ai.send('tools/call', name='open_scrubbee', arguments={})
        user = App.__new__(App)
        user.url = page(1)
        user.token = re.search("TOKEN='([^']+)'", user.ask()[1]).group(1)
        prepared = json.loads(user.ask('api/scrub', {'filename': 'Jane Smith.pdf', 'file_base64': base64.b64encode((SAMPLES / 'scan.pdf').read_bytes()).decode(),
                                                     'auto_names': True, 'personal': True, 'custom_terms': ['Jane Smith', 'Michael Johnson']})[1])
        check('  sends only what the user sends', user.ask('api/send', {'text': prepared['scrubbed_text'], 'vault': prepared['vault']})[0] == 200)
        answer = ai.receive()['content'][0]['text']
        check('  which holds nothing private', prepared['scrubbed_text'].strip() in answer and not PRIVATE.search(answer.encode()), answer[:300])
        reply = ai.ask('tools/call', name='put_details_back', arguments={'text': 'Letter: ' + prepared['scrubbed_text']})
        check('  never returns the real details', not reply['isError'] and not PRIVATE.search(json.dumps(reply).encode()), str(reply)[:300])
        number = page(2).split('#back=')[1]
        text = json.loads(user.ask('api/incoming', {'number': number})[1])
        restored = json.loads(user.ask('api/restore', {'text': text['text'], 'vault': text['vaults'][0]})[1])['restored_text']
        check('  but shows them to the user', restored.startswith('Letter: Jane Smith spoke with Michael Johnson'), restored[:200])
    finally:
        check('  stops when the AI app closes', ai.close() == 0)


def check_licenses(name, folder):
    texts = [folder / 'LICENSE.txt', folder / 'NOTICE.txt', folder / 'THIRD_PARTY_LICENSES.txt']
    check(f'{name} has the license and the notices', all(text.is_file() and text.stat().st_size > 100 for text in texts))


def check_extension(package, folder, environment):
    """Unpack the extension and start it by its manifest, as Claude does."""
    target = folder / 'extension'
    with zipfile.ZipFile(package) as archive:
        archive.extractall(target)
    check_licenses('the extension for Claude', target / 'server')
    settings = json.loads((target / 'manifest.json').read_text(encoding='utf8'))['server']['mcp_config']
    check('the extension for Claude starts', AiApp([part.replace('${__dirname}', str(target)) for part in [settings['command'], *settings['args']]],
                                                   environment, folder).close() == 0)


def powershell(command):
    command = '[Console]::OutputEncoding = [Text.Encoding]::UTF8; ' + command  # Folder names can have accents.
    result = subprocess.run(['powershell', '-NoProfile', '-NonInteractive', '-Command', command],
                            capture_output=True, encoding='utf8', errors='replace', timeout=120)
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def check_process(app, folder):
    """What Windows itself reports about the running app, after the name model was used."""
    pid = app.process.pid
    listening = powershell(f'Get-NetTCPConnection -OwningProcess {pid} -State Listen | ForEach-Object {{ $_.LocalAddress + " " + $_.LocalPort }}')
    check('listens on 127.0.0.1 only', listening == [f'127.0.0.1 {app.port}'], str(listening))
    remote = powershell(f'Get-NetTCPConnection -OwningProcess {pid} | Where-Object State -ne Listen | ForEach-Object {{ $_.RemoteAddress }}')
    check('has no connection to another computer', set(remote) <= {'127.0.0.1', '0.0.0.0'}, str(remote))
    udp = powershell(f'Get-NetUDPEndpoint -OwningProcess {pid} -ErrorAction SilentlyContinue | ForEach-Object {{ $_.LocalAddress }}')
    check('uses no UDP', udp == [], str(udp))
    # A library loaded from anywhere else would be missing on a user's PC.
    modules = [Path(line) for line in powershell(f'(Get-Process -Id {pid}).Modules.FileName')]
    windows = Path(os.environ['SystemRoot'])
    runtime = re.compile(r'(?:vcruntime|msvcp|concrt|vccorlib|vcomp)\d+(?!\d|_win)', re.I)  # Not part of Windows.
    foreign = [str(module) for module in modules if not module.is_relative_to(folder)
               and (runtime.match(module.name) or not module.is_relative_to(windows) and 'Windows Defender' not in str(module))]
    check('loads its libraries from its own folder', len(modules) > 50 and not foreign, f'{len(modules)} loaded, from elsewhere: {foreign}')


def check_command_line(program, folder, environment):
    def run(*arguments):
        return subprocess.run([program, *arguments], env=environment, cwd=folder, capture_output=True, text=True, timeout=180)
    result = run('--version')
    check('command line starts', result.returncode == 0 and result.stdout.startswith('Scrubbee '), result.stdout + result.stderr)
    print(f'        {result.stdout.strip()}')
    source, prepared, saved, back = (folder / name for name in ('note.txt', 'prepared.txt', 'map.json', 'restored.txt'))
    source.write_bytes(TEXT.encode() + b'\r\n')
    result = run('scrub', str(source), '--auto-names', '--out', str(prepared), '--vault', str(saved))
    check('command line replaces names and email', result.returncode == 0 and not PRIVATE.search(prepared.read_bytes()), result.stdout + result.stderr)
    result = run('restore', str(prepared), '--vault', str(saved), '--out', str(back))
    check('command line restores every byte', result.returncode == 0 and back.read_bytes() == source.read_bytes(), result.stdout + result.stderr)
    result = run('scrub', str(source), '--out', str(prepared))
    check('command line never overwrites a file', result.returncode == 2 and 'already exists' in result.stderr, result.stdout + result.stderr)


def main():
    build = Path(sys.argv[1]).resolve()
    program, command_line = str(build / 'Scrubbee.exe'), str(build / 'scrubbee-cli.exe')
    # A user's PC has no Python and none of this computer's tools.
    environment = {name: value for name, value in os.environ.items() if 'PYTHON' not in name.upper() and name.upper() != 'VIRTUAL_ENV'}
    if os.name == 'nt':
        environment['PATH'] = f'{os.environ["SystemRoot"]}\\System32;{os.environ["SystemRoot"]}'
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temporary:
        folder = Path(temporary)
        environment['LOCALAPPDATA'] = temporary
        check_licenses('the app', build)
        check_command_line(command_line, folder, environment)
        check_ai_connection(command_line, folder, environment)
        if len(sys.argv) > 2:
            check_extension(sys.argv[2], folder, environment)

        with socket.socket() as other_program:
            if os.name != 'nt':
                other_program.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # Allows quick repeats on Linux.
            other_program.bind(('127.0.0.1', 8765))
            other_program.listen()
            app = App(program, folder, environment, '--no-browser')
            try:
                check('uses another port when 8765 is taken', app.port != 8765 and app.ask()[0] == 200, str(app.port))
                second = subprocess.run([program, '--no-browser'], env=environment, cwd=folder, timeout=30)
                check('a second start finds it there and exits', second.returncode == 0, str(second.returncode))
            finally:
                app.process.kill()  # Leaves the instance file behind, as a crash would.
                app.process.wait(timeout=30)
        check('the crash left its instance file', app.instance.exists())

        # Python opens the page with the program named in BROWSER, so this shows what a real browser would get.
        opened = folder / 'opened.txt'
        environment['BROWSER'] = ('cmd /c echo %s>>' + str(opened).replace('\\', '\\\\')) if os.name == 'nt' else f'sh -c "echo %s >> {opened}"'
        app = App(program, folder, environment)
        try:
            check('starts again after a crash, on the usual port', app.port == 8765, str(app.port))
            check('page says that names are ready', 'NAMES_AVAILABLE=true' in app.page)
            deadline = time.monotonic() + 20
            while not (opened.exists() and opened.read_text().strip()) and time.monotonic() < deadline:
                time.sleep(0.1)
            check('opens its page in the browser', opened.exists() and opened.read_text().split() == [app.url])

            started = time.monotonic()
            status, body = app.ask('api/scrub', {'filename': 'review.docx', 'file_base64': base64.b64encode(word_file()).decode(), 'auto_names': True})
            check('accepts a Word file', status == 200, body[:300])
            print(f'        first file took {time.monotonic() - started:.1f} seconds, including loading the name model')
            result = json.loads(body)
            check('used the name model', result['automatic_names'] and result['counts_by_type'].get('PERSON', 0) >= 2, str(result['counts_by_type']))
            text = check_word_file('prepared Word file', base64.b64decode(result['file_base64']))
            status, body = app.ask('api/restore', {'text': text, 'vault': result['vault']})
            check('restores the exact text', status == 200 and json.loads(body)['restored_text'] == TEXT, body[:300])

            check_locked_key(app, result)
            check_personal_details(app)
            check_every_type(app)
            started = time.monotonic()
            status, body = app.ask('api/scrub', {'filename': 'long.docx', 'file_base64': base64.b64encode(long_word_file()).decode(), 'auto_names': True, 'personal': True})
            check('accepts a 50-page Word file', status == 200, body[:300])
            print(f'        it took {time.monotonic() - started:.1f} seconds with the name model')

            check('refuses a wrong Host', app.ask(Host='example.invalid')[0] == 403)
            check('refuses a wrong Origin', app.ask('api/scrub', {'text': 'x'}, Origin='https://example.invalid')[0] == 403)
            check('refuses a missing session token', app.ask('api/shutdown', {}, **{'X-Scrubbee-Token': ''})[0] == 403)
            if os.name == 'nt':
                check_process(app, build)

            second = subprocess.run([program], env=environment, cwd=folder, timeout=30)
            check('a second double-click exits', second.returncode == 0, str(second.returncode))
            check('and opens the page of the first copy', opened.read_text().split() == [app.url, app.url], opened.read_text())
            check('the first copy still answers', app.ask()[0] == 200)
            check('Shut Down ends the app', app.shut_down() == 0)
        finally:
            app.process.kill()

        app = App(program, folder, environment, '--no-browser')
        try:
            check('starts again right after Shut Down', app.ask()[0] == 200)
            print(f'        on port {app.port}')
            check('and shuts down again', app.shut_down() == 0)
        finally:
            app.process.kill()
    print('\nAll checks passed.')


if __name__ == '__main__':
    main()
