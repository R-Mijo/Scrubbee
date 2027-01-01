# Copyright 2026 Marco Armijo (R-Mijo)
# SPDX-License-Identifier: Apache-2.0
"""PyInstaller recipe, run by scripts/build_windows.ps1.

It makes one folder with two programs: Scrubbee.exe (double-click, no console window)
and scrubbee-cli.exe (command line). Both use the same _internal folder.
"""
from importlib.metadata import distributions
from pathlib import Path
import re

from PyInstaller.utils.hooks import collect_data_files, collect_delvewheel_libs_directory, collect_dynamic_libs, collect_submodules, copy_metadata
from PyInstaller.utils.win32.versioninfo import (FixedFileInfo, StringFileInfo, StringStruct, StringTable,
                                                 VarFileInfo, VarStruct, VSVersionInfo)

ROOT = Path(SPECPATH).parent
VERSION = re.search(r"__version__ = '([^']+)'", (ROOT / 'scrubbee' / '__init__.py').read_text(encoding='utf8')).group(1)
NUMBERS = (*map(int, re.match(r'(\d+)\.(\d+)\.(\d+)', VERSION).groups()), 0)

# PyInstaller finds imports by reading Python files. It cannot see the ones made by compiled files,
# or modules that are looked up by name while the app runs.
FROM_COMPILED_FILES = ['spacy', 'thinc', 'blis', 'cymem', 'preshed', 'murmurhash', 'srsly']
BY_NAME = ['spacy_legacy', 'spacy_loggers', 'en_core_web_sm', 'pypdfium2', 'pypdfium2_raw']
WITHOUT_TESTS = [f'{name}.tests' for name in FROM_COMPILED_FILES + ['catalogue']]
BUILD_TOOLS = {'altgraph', 'pefile', 'pip', 'pyinstaller', 'pyinstaller-hooks-contrib', 'pywin32-ctypes', 'setuptools'}


def is_needed(module):
    return not any(module == skipped or module.startswith(skipped + '.') for skipped in WITHOUT_TESTS)


# spaCy finds its model by package details, and some libraries read their own version from theirs.
# These folders also hold each package's license.
packages = {re.sub(r'[-_.]+', '-', package.metadata['Name']).lower() for package in distributions()} - BUILD_TOOLS
details = [item for package in sorted(packages) for item in copy_metadata(package)]

# The PDF and text recognition libraries come with Windows libraries of their own.
data, libraries = collect_delvewheel_libs_directory('tesserocr', binaries=collect_dynamic_libs('pypdfium2_raw'),
                                                    datas=[*collect_data_files('pypdfium2'), *collect_data_files('pypdfium2_raw')])

a = Analysis(
    [str(ROOT / 'scripts' / 'scrubbee_app.py'), str(ROOT / 'scrubbee_cli.py')],
    pathex=[str(ROOT)],
    binaries=libraries,
    datas=[(str(ROOT / 'scrubbee' / 'ui.html'), 'scrubbee'), (str(ROOT / 'scrubbee' / 'first_names.txt'), 'scrubbee'), (str(ROOT / 'scrubbee' / 'ocr'), 'scrubbee/ocr'), *data, *collect_data_files('en_core_web_sm'), *details],
    hiddenimports=[module for name in FROM_COMPILED_FILES + BY_NAME for module in collect_submodules(name, filter=is_needed)],
    excludes=[*WITHOUT_TESTS, 'tkinter', 'setuptools', 'pkg_resources', 'pip'],
)
# Leave out test files and the source code of compiled files.
a.datas = [item for item in a.datas if not re.search(r'[\\/]tests[\\/]|\.(?:pyx|pxd|pxi|pyi|lib|exp|c|cpp|h|hpp)$', item[0])]
pyz = PYZ(a.pure)


def program(name, script, description, console):
    scripts = [item for item in a.scripts if item[0] not in {'scrubbee_app', 'scrubbee_cli'} - {script}]
    assert script in {item[0] for item in scripts}
    details = {'CompanyName': 'Marco Armijo (R-Mijo)', 'FileDescription': description, 'FileVersion': VERSION,
               'InternalName': name, 'LegalCopyright': 'Copyright 2026 Marco Armijo (R-Mijo)',
               'OriginalFilename': name + '.exe', 'ProductName': 'Scrubbee', 'ProductVersion': VERSION}
    version = VSVersionInfo(ffi=FixedFileInfo(filevers=NUMBERS, prodvers=NUMBERS), kids=[
        StringFileInfo([StringTable('040904B0', [StringStruct(*pair) for pair in details.items()])]),
        VarFileInfo([VarStruct('Translation', [1033, 1200])])])
    return EXE(pyz, scripts, exclude_binaries=True, name=name, console=console, upx=False,
               icon=str(ROOT / 'scripts' / 'scrubbee.ico'), version=version)


COLLECT(program('Scrubbee', 'scrubbee_app', 'Scrubbee', console=False),
        program('scrubbee-cli', 'scrubbee_cli', 'Scrubbee command line', console=True),
        a.binaries, a.datas, name=f'Scrubbee-{VERSION}', upx=False)
