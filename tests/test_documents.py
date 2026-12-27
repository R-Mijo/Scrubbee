# Copyright 2026 Marco Armijo (R-Mijo)
# SPDX-License-Identifier: Apache-2.0
"""Every document type. The samples in tests/files hold made-up data."""
from importlib.util import find_spec
from io import BytesIO
from pathlib import Path
import re
import tempfile
import unittest
import zipfile

from scrubbee.core import restore_text, scrub_file
from scrubbee.documents import _pdf_line_ends, _shown_number, prepare, scrub_extracted, word_text

FILES = Path(__file__).with_name('files')
NAMES = ['Jane Smith', 'Michael Johnson']
PRIVATE = re.compile(r'jane|smith|michael|johnson|example\.invalid|555-0142|45-6789', re.I)
SCANS = {'scan.pdf', 'fax.tif', 'photo.jpg', 'upside-down.png'}
CAN_SCAN = find_spec('tesserocr') is not None
INSTALLED = all(map(find_spec, ('pypdfium2', 'PIL', 'openpyxl', 'xlrd', 'olefile', 'striprtf')))


def read(name, data=None, terms=NAMES):
    output, report, vault, suffix = prepare(name, (FILES / name).read_bytes() if data is None else data, custom_terms=terms)
    return word_text(output) if suffix == '.docx' else output.decode('utf-8-sig'), report, vault, suffix


@unittest.skipUnless(INSTALLED, 'install the packages in pyproject.toml')
class EveryTypeTests(unittest.TestCase):
    def test_every_sample_is_read_cleaned_and_restored(self):
        for path in sorted(FILES.iterdir()):
            if path.name in SCANS and not CAN_SCAN:
                continue
            with self.subTest(path.name):
                text, _, vault, suffix = read(path.name)
                self.assertNotRegex(text, PRIVATE)
                self.assertEqual(suffix, '.docx' if path.suffix == '.docx' else '.txt')
                restored = restore_text(text, vault)
                for detail in ('Jane Smith', 'Michael Johnson', 'jane.smith@example.invalid', '(602) 555-0142', '123-45-6789'):
                    self.assertIn(detail, restored)

    def test_iphone_photos_get_a_plain_message(self):
        photo = b'\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic' + bytes(200)
        for name in ('IMG_0142.HEIC', 'photo.heif', 'photo.jpg', 'photo'):  # Phones and websites sometimes rename them.
            with self.subTest(name), self.assertRaisesRegex(ValueError, 'save a copy as JPG or PNG'):
                read(name, photo)
        with self.assertRaisesRegex(ValueError, 'damaged'):
            read('photo.png', bytes(200))
        self.assertIsNone(find_spec('pi_heif'))  # Its libraries must not come back into the app.

    @unittest.skipUnless(CAN_SCAN, 'text recognition is not installed')
    def test_scans_and_pictures(self):
        text, report, vault, _ = read('fax.tif')
        self.assertIn('Second page, signed by Michael Johnson.', restore_text(text, vault))
        self.assertTrue(any('text recognition' in note for note in report['notes']))
        for name in ('note.docx', 'note.pdf', 'note.odt', 'note.doc', 'deck.pptx', 'deck.ppt', 'message.eml'):
            with self.subTest(name):  # These say everything twice: as text, and in a picture or attached scan.
                text, _, vault, _ = read(name)
                self.assertEqual(restore_text(text, vault).count('Social Security number: 123-45-6789'), 2)

    def test_word_file_keeps_its_type_and_loses_its_picture(self):
        output, _, _, suffix = prepare('note.docx', (FILES / 'note.docx').read_bytes(), custom_terms=NAMES)
        with zipfile.ZipFile(BytesIO(output)) as archive:
            self.assertFalse([name for name in archive.namelist() if 'media' in name])
            document = archive.read('word/document.xml').decode()
        self.assertIn('[Picture removed', document)
        self.assertNotIn('<w:drawing', document)
        self.assertNotRegex(document, PRIVATE)

    def test_word_files_that_cannot_be_cleaned_become_text(self):
        source = BytesIO()
        with zipfile.ZipFile(BytesIO((FILES / 'note.docx').read_bytes())) as old, zipfile.ZipFile(source, 'w') as new:
            for name in old.namelist():
                new.writestr(name, old.read(name))
            new.writestr('word/vbaProject.bin', b'macro of Jane Smith')
        text, _, _, suffix = read('note.docx', source.getvalue())
        self.assertEqual(suffix, '.txt')
        self.assertIn('Renewal note', text)
        self.assertNotRegex(text, PRIVATE)

    def test_content_decides_the_type(self):
        text, _, _, _ = read('wrong-name.txt', (FILES / 'note.pdf').read_bytes())
        self.assertIn('Renewal note', text)

    def test_files_that_cannot_be_read_say_what_to_do(self):
        archive = BytesIO()
        with zipfile.ZipFile(archive, 'w') as new:
            new.writestr('a.txt', 'x')
        for name, data, expected in (('a.pdf', b'%PDF-1.7 broken', 'damaged'), ('a.docx', b'text', 'damaged'), ('a.zip', archive.getvalue(), 'Extract a zip'),
                                     ('a.exe', b'MZ\0\0\xff', 'PDF'), ('a.html', b'<html><script>x</script></html>', 'no readable text')):
            with self.subTest(name), self.assertRaisesRegex(ValueError, expected):
                read(name, data)

    def test_command_line_export_gets_the_right_type(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'note.pdf'
            source.write_bytes((FILES / 'note.pdf').read_bytes())
            self.assertTrue(scrub_file(source, custom_terms=NAMES)['output_file'].endswith('.txt'))
            with self.assertRaisesRegex(ValueError, r'ends in \.txt'):
                scrub_file(source, Path(folder) / 'clean.pdf')


class TextTests(unittest.TestCase):
    def test_details_split_by_a_line_end_are_found(self):
        text = 'The long first line of this paragraph was written by Jane\nSmith, who can be reached during the day on (602)\n555-0142.\n'
        prepared, _, vault = scrub_extracted(text, ['Jane Smith'])
        self.assertNotRegex(prepared, PRIVATE)
        self.assertEqual(restore_text(prepared, vault), text)

    def test_short_lines_are_not_joined(self):
        text = '123\n45\n6789\n'
        self.assertEqual(scrub_extracted(text)[0], text)

    def test_hyphens_at_line_ends(self):
        self.assertEqual(_pdf_line_ends('agree\ufffe\r\nment, Smith\ufffe\r\nJones, 555\ufffe\r\n0142'), 'agreement, Smith-Jones, 555-0142')

    def test_numbers_look_like_they_do_in_excel(self):
        for value, form, expected in ((123456789, '000\\-00\\-0000', '123-45-6789'), (12345678, '000-00-0000', '012-34-5678'), (2134, '00000', '02134'),
                                      (6025550142.0, '[<=9999999]###\\-####;\\(###\\)\\ ###\\-####', '(602) 555-0142'), (5550142, '[<=9999999]###\\-####;\\(###\\)\\ ###\\-####', '555-0142'),
                                      (1234.5, '#,##0.00', '1234.5'), (12, 'General', '12'), (7, None, '7'), (45, '0%', '45')):
            with self.subTest(form=form):
                self.assertEqual(_shown_number(value, form), expected)


if __name__ == '__main__':
    unittest.main()
