# Copyright 2026 Marco Armijo (R-Mijo)
# SPDX-License-Identifier: Apache-2.0
"""Packs the finished Windows app as an extension for the Claude desktop app.

    python scripts/build_extension.py dist/Scrubbee-1.0.0

Result: dist/Scrubbee-<version>-for-Claude.mcpb. Double-clicking it installs it in Claude.
An .mcpb file is a zip file with a manifest: https://github.com/modelcontextprotocol/mcpb
"""
from io import BytesIO
import json
from pathlib import Path
import sys
import zipfile

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from scrubbee import __version__
from scrubbee.assistant import TOOLS

PROGRAM = 'scrubbee-cli.exe'
MANIFEST = {
    'manifest_version': '0.3',
    'name': 'scrubbee',
    'display_name': 'Scrubbee',
    'version': __version__.replace('rc', '-rc.'),  # The way version numbers are written there.
    'description': 'Hide private details in a file before Claude sees it.',
    'long_description': 'Ask Claude to open Scrubbee, choose your file, check the clean copy and press Send to Claude. The original file, its name and your key '
                        'stay on your computer. Scrubbee can miss things, so read the clean copy before you send it.',
    'author': {'name': 'Marco Armijo (R-Mijo)'},
    'icon': 'icon.png',
    'server': {'type': 'binary', 'entry_point': f'server/{PROGRAM}',
               'mcp_config': {'command': f'${{__dirname}}/server/{PROGRAM}', 'args': ['mcp'], 'env': {}}},
    'tools': [{'name': tool['name'], 'description': tool['title']} for tool in TOOLS],
    'compatibility': {'platforms': ['win32']},
    'keywords': ['privacy', 'documents', 'redaction'],
    'license': 'Apache-2.0',
}


def main():
    app = Path(sys.argv[1]).resolve()
    if not (app / PROGRAM).is_file():
        raise SystemExit(f'{PROGRAM} is not in {app}')
    target = app.parent / f'Scrubbee-{__version__}-for-Claude.mcpb'
    icon = BytesIO()
    Image.open(ROOT / 'scripts' / 'scrubbee.ico').convert('RGBA').resize((512, 512), Image.Resampling.LANCZOS).save(icon, 'PNG')
    with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('manifest.json', json.dumps(MANIFEST, indent=2))
        archive.writestr('icon.png', icon.getvalue())
        for path in sorted(app.rglob('*')):
            if path.is_file() and path.name != 'Scrubbee.exe':  # Claude starts the other program, which needs the same files.
                archive.write(path, 'server/' + path.relative_to(app).as_posix())
    print(f'{target} ({target.stat().st_size / 1e6:.0f} MB)')


if __name__ == '__main__':
    main()
