# Copyright 2026 Marco Armijo (R-Mijo)
# SPDX-License-Identifier: Apache-2.0
import argparse
from getpass import getpass
import json
from pathlib import Path
import zipfile
import xml.etree.ElementTree as ET
from . import __version__
from .core import ScrubVault, decode_text, scrub_file, scrub_text, restore_text, _write_new
from .keys import PasswordNeeded, check_password


def _new_password():
    """Asked for on the screen. As an option it would stay in the history of the command line."""
    password = getpass('Password for the restoration map (at least 12 characters): ')
    check_password(password)
    if getpass('Type it again: ') != password:
        raise ValueError('The two passwords are not the same. Nothing was saved.')
    return password


def _open_map(path):
    try:
        return ScrubVault.load(path)
    except PasswordNeeded:
        return ScrubVault.load(path, getpass('Password of the restoration map: '))


def main(argv=None):
    parser = argparse.ArgumentParser(description='Scrubbee: prepare content locally; review before sharing')
    parser.add_argument('--version', action='version', version=f'Scrubbee {__version__}')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('demo')
    scrub = sub.add_parser('scrub')
    scrub.add_argument('file', type=Path)
    scrub.add_argument('--out', type=Path)
    scrub.add_argument('--vault', type=Path)
    scrub.add_argument('--name', action='append', default=[])
    scrub.add_argument('--auto-names', action='store_true', help='Detect English person names using the installed local model')
    scrub.add_argument('--all', action='store_true', help='Hide everything Scrubbee can find: names, places, birth dates, ages, traits and labeled IDs')
    scrub.add_argument('--encrypt-map', action='store_true', help='Lock the restoration map with a password that you type when asked. A forgotten password cannot be recovered')
    restore = sub.add_parser('restore')
    restore.add_argument('file', type=Path)
    restore.add_argument('--vault', required=True, type=Path)
    restore.add_argument('--out', required=True, type=Path)
    ui = sub.add_parser('ui')
    ui.add_argument('--port', type=int, help='Use exactly this port. By default Scrubbee uses 8765, or any free port when that is taken')
    ui.add_argument('--no-browser', action='store_true')
    sub.add_parser('mcp', help='Used by AI apps such as Claude to ask for a clean copy that you check first')
    args = parser.parse_args(argv)
    try:
        if args.command == 'demo':
            raw = 'Example: Avery Example, email avery@example.invalid, SSN 123-45-6789.'
            report = scrub_text(raw, custom_terms=['Avery Example'])
            print(json.dumps({'synthetic_input': raw, 'scrubbed': report.scrubbed_text,
                              'restored': restore_text(report.scrubbed_text, report.vault),
                              'notice': 'Pattern detection is incomplete. Review before sharing.'}, indent=2))
        elif args.command == 'scrub':
            password = _new_password() if args.encrypt_map else None
            print(json.dumps(scrub_file(args.file, args.out, args.vault, args.name, auto_names=args.auto_names or args.all, personal=args.all, password=password), indent=2))
        elif args.command == 'restore':
            if args.file.suffix.lower() == '.docx':
                raise ValueError('Restoring works on text, not on Word files. Save the text as a .txt file and restore that.')
            # Read and write exact bytes, so the restored file keeps its line endings.
            restored = restore_text(decode_text(args.file.read_bytes()), _open_map(args.vault))
            _write_new(args.out, restored.encode('utf8'))
            print(f'Restored locally: {args.out}')
        elif args.command == 'mcp':
            from .assistant import serve as serve_assistant
            serve_assistant()
        elif args.port is None:
            from .desktop import launch
            launch(open_browser=not args.no_browser)
        else:
            from .web import serve
            serve(args.port, open_browser=not args.no_browser)
        return 0
    except (ValueError, OSError, EOFError, UnicodeError, zipfile.BadZipFile, ET.ParseError) as error:
        parser.exit(2, f'Scrubbee: {error}\n')
