# Copyright 2026 Marco Armijo (R-Mijo)
# SPDX-License-Identifier: Apache-2.0
"""The license and the notices that go into the app."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parent.parent
BUILD_TOOLS = {'altgraph', 'pefile', 'pyinstaller-hooks-contrib', 'pywin32-ctypes', 'setuptools'}  # Not part of the app.


class LicenseFileTests(unittest.TestCase):
    def test_every_package_in_the_app_is_in_the_notices(self):
        """After a package update, rebuild the notices before a release."""
        def form(name):
            return re.sub(r'[-_.]+', '-', name).lower()
        notices = (ROOT / 'THIRD_PARTY_LICENSES.txt').read_text(encoding='utf-8-sig')
        listed = notices[notices.index('PART B.'):notices.index('PART C.')]
        entries = {(form(name), version) for name, version in re.findall(r'(?m)^ *\d+\. (\S+)(?: [^\d\n][^\n]*?)? (\d\S*)  ', listed)}
        locked = re.findall(r'(?m)^([\w.-]+)==(\S+)', (ROOT / 'scripts' / 'requirements-windows.lock').read_text(encoding='utf8'))
        self.assertGreater(len(locked), 50)
        self.assertEqual([package for package in locked if package[0] not in BUILD_TOOLS and (form(package[0]), package[1]) not in entries], [])
        for library in ('libheif', 'libde265'):
            self.assertNotIn(library, notices)

    def test_every_source_file_names_the_license(self):
        self.assertIn('Apache License', (ROOT / 'LICENSE').read_text(encoding='ascii'))
        for folder in ('scrubbee', 'scripts', 'tests'):
            for path in (ROOT / folder).glob('*.py'):
                self.assertIn('SPDX-License-Identifier: Apache-2.0', path.read_text(encoding='utf8'), path.name)


if __name__ == '__main__':
    unittest.main()
