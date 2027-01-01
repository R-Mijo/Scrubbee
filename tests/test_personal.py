# Copyright 2026 Marco Armijo (R-Mijo)
# SPDX-License-Identifier: Apache-2.0
"""Places, addresses, birth dates, ages, traits, and labeled names and IDs. All data is made up."""
import re
import unittest
from unittest.mock import patch

from scrubbee.core import ScrubVault, restore_text, scrub_text
from scrubbee.documents import prepare
from scrubbee.personal import labeled_cells


def clean(text, **settings):
    """The text with short placeholders, after checking that it restores exactly."""
    report = scrub_text(text, personal=True, **settings)
    assert restore_text(report.scrubbed_text, report.vault) == text
    return re.sub(r'\[\[SCRUB:\w+:(\w+):\d+\]\]', r'<\1>', report.scrubbed_text)


class PersonalTests(unittest.TestCase):
    def test_details_are_hidden(self):
        for text, expected in (
                ('She lives at 1420 W. Main St, Apt 4B, Phoenix, AZ 85004-1234.', 'She lives at <ADDRESS>, <PLACE>.'),
                ('Mail it to P.O. Box 123, Mesa, Arizona 85201', 'Mail it to <ADDRESS>, <PLACE>'),
                ('Office: 100 N 7th Ave Suite 200', 'Office: <ADDRESS>'),
                ('Zip code: 85004', 'Zip code: <PLACE>'),
                ('DOB: 4/12/1961, Date of birth 1961-04-12', 'DOB: <BIRTH_DATE>, Date of birth <BIRTH_DATE>'),
                ('He was born on March 3rd, 1961.', 'He was born on <BIRTH_DATE>.'),
                ('A 62-year-old Hispanic female, age 62.', 'A <AGE>-year-old <TRAIT> <TRAIT>, age <AGE>.'),
                ('Race: Black  Sex: F  Religion: None listed', 'Race: <TRAIT>  Sex: <TRAIT>  Religion: <TRAIT>'),
                ('A white male called.', 'A <TRAIT> <TRAIT> called.'),
                ('MRN 0012345; Member ID: ACME-0042', 'MRN <ID>; Member ID: <ID>'),
                ('Patient name: Ana Ruiz', 'Patient name: <PERSON>'),
                ('Dear Ana,\nHello.\nSincerely,\nTom Reed', 'Dear <PERSON>,\nHello.\nSincerely,\n<PERSON>'),
                ('Patient: Ana Ruiz. Later, Ana and Ms. Ruiz left.', 'Patient: <PERSON>. Later, <PERSON> and Ms. <PERSON> left.')):
            with self.subTest(text):
                self.assertEqual(clean(text), expected)

    def test_numbers_in_health_insurance_and_legal_text(self):
        for text, expected in (
                ('Call me at 6025550142 or +16025550143.', 'Call me at <PHONE> or <PHONE>.'),
                ('Fax: (602)5550142', 'Fax: <PHONE>'),
                ('Med Rec # 485-37-153, MR# A0113127', 'Med Rec # <ID>, MR# <ID>'),
                ('Member ID: XYZ 123 456 789', 'Member ID: <ID>'),
                ('Claim: 96-DAB-51117. We received claim CLM79077859 last week.', 'Claim: <ID>. We received claim <ID> last week.'),
                ('Policy HO-8465141-01 renews in May. Acct. No. 9794 8985 73', 'Policy <ID> renews in May. Acct. No. <ID>'),
                ('Case No.: 2:26-cv-05612-YRY', 'Case No.: <ID>'),
                ('Docket No. FC-2026-13451', 'Docket No. <ID>'),
                ('Social: 513657437, SSN ending in 4864', 'Social: <SSN>, SSN ending in <SSN>'),
                ('last 4 of her Social Security number are 5066', 'last 4 of her Social Security number are <SSN>'),
                ('DL# S84856927, plate ABC1234', 'DL# <ID>, plate <ID>'),
                ('she lives at 5604 old mill street now', 'she lives at <ADDRESS> now')):
            with self.subTest(text=text):
                self.assertEqual(clean(text), expected)
        for text in ('We paid $6025550142 in total.', 'In this case 12 people came.', 'The claim that 45,000 people attended is false.', 'A claim for $12,500 was paid.',
                     'Policy 2026-2027 applies.', 'The case was closed on 12/15/2026.', 'Our policy for 2026 covers 30 days.', 'It is at 500 miles.', 'Open page?id=6025550142'):
            with self.subTest(text=text):
                self.assertEqual(clean(text), text)
        for label in ('MRN ', 'claim ', 'SSN ', 'address '):  # Many spaces must not take long.
            clean(label + ' ' * 50_000 + '.')

    def test_ordinary_text_stays(self):
        for text in ('We signed on 12/01/2024 and have 30 days.', 'The white paper is on page 12.', '5 people are on the way.', 'Name:\nAddress:\n',
                     'Dear Sir,\nThe case is closed.', 'File name: Report', 'The race starts at 9 and the age of steam is over.'):
            with self.subTest(text):
                self.assertEqual(clean(text), text)

    def test_nothing_changes_unless_asked(self):
        text = 'Patient: Ana Ruiz, 62 years old, Tucson, AZ 85701'
        self.assertEqual(scrub_text(text).scrubbed_text, text)

    def test_tables(self):
        self.assertEqual(clean('Client Name\tAmount\tCity\nBob\t12\tMesa\nZo\u00eb Quill\t15\tTempe\n\nBob called.'),
                         'Client Name\tAmount\tCity\n<PERSON>\t12\t<PLACE>\n<PERSON>\t15\t<PLACE>\n\n<PERSON> called.')
        self.assertEqual(clean('Sex\tF\tAge\t63\nName\tBob\tNotes\tok'), 'Sex\t<TRAIT>\tAge\t<AGE>\nName\t<PERSON>\tNotes\tok')
        self.assertEqual(labeled_cells([['Item', 'Price'], ['Name plate', '5']]), {})

    def test_csv_columns(self):
        output = prepare('list.csv', b'first_name,LastName,Total,note\r\nBob,"Quill, Jr",5,"Bob, late"\r\nAl,Vance,6,x\r\n', personal=True)[0]
        text = re.sub(rb'\[\[SCRUB:\w+:(\w+):\d+\]\]', rb'<\1>', output)
        self.assertEqual(text, b'first_name,LastName,Total,note\r\n<PERSON>,"<PERSON>",5,"<PERSON>, late"\r\n<PERSON>,<PERSON>,6,x\r\n')

    def test_the_user_can_show_and_hide(self):
        text = 'Patient: Ana Ruiz, 62 years old, Tucson, AZ. Ana Ruiz has a red car.'
        self.assertEqual(clean(text, keep=['Ana Ruiz', 'Tucson, AZ'], custom_terms=['red car']), 'Patient: Ana Ruiz, <AGE> years old, Tucson, AZ. Ana Ruiz has a <CUSTOM>.')
        for keep in ('Ana', [1], ['x' * 501]):
            with self.assertRaises(ValueError):
                scrub_text(text, personal=True, keep=keep)

    def test_preparing_again_keeps_the_placeholders(self):
        first = scrub_text('Dear Ana,\ncall Bob', personal=True)
        again = scrub_text('Dear Ana,\ncall Bob', ScrubVault.from_dict(first.vault.to_dict()), ['Bob'], personal=True)
        self.assertEqual(restore_text(first.scrubbed_text, again.vault), 'Dear Ana,\ncall Bob')
        self.assertIn(first.scrubbed_text.split('\n')[0], again.scrubbed_text)

    def test_the_model_finds_places_too(self):
        text = 'Ana flew from Tucson. Tucson is hot.'
        with (patch('scrubbee.names.entities', return_value=[(0, 3, 'PERSON'), (14, 20, 'PLACE')]),
              patch('scrubbee.names.unusual_names', return_value=[]), patch('scrubbee.names.rest_of_names', return_value=[])):  # These need the model's dictionary.
            self.assertEqual(clean(text, auto_names=True), '<PERSON> flew from <PLACE>. <PLACE> is hot.')


if __name__ == '__main__':
    unittest.main()
