# Copyright 2026 Marco Armijo (R-Mijo)
# SPDX-License-Identifier: Apache-2.0
from io import BytesIO
import re
import time
import unittest
import zipfile
from scrubbee.names import _cued, available, unusual_names
from scrubbee.core import scrub_text, scrub_bytes, restore_text

@unittest.skipUnless(available(), 'Optional local English model is not installed')
class LocalModelTests(unittest.TestCase):
    def test_real_names_and_roundtrip(self):
        text='Jane Smith spoke with Michael Johnson. Email: jane@example.invalid.'
        result=scrub_text(text,auto_names=True)
        self.assertNotIn('Jane Smith',result.scrubbed_text)
        self.assertNotIn('Michael Johnson',result.scrubbed_text)
        self.assertIn('Email:',result.scrubbed_text)
        self.assertEqual(result.counts_by_type['PERSON'],2)
        self.assertEqual(restore_text(result.scrubbed_text,result.vault),text)
    def test_real_names_across_word_runs(self):
        stream=BytesIO()
        with zipfile.ZipFile(stream,'w') as archive:
            archive.writestr('[Content_Types].xml','<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
            archive.writestr('word/document.xml','<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Jane </w:t></w:r><w:r><w:t>Smith spoke with Michael Johnson.</w:t></w:r></w:p></w:body></w:document>')
        output,report,vault=scrub_bytes('sample.docx',stream.getvalue(),auto_names=True)
        with zipfile.ZipFile(BytesIO(output)) as archive:
            xml=archive.read('word/document.xml')
        self.assertNotIn(b'Jane',xml)
        self.assertNotIn(b'Michael',xml)
        self.assertEqual(report['counts_by_type']['PERSON'],2)


@unittest.skipUnless(available(), 'Optional local English model is not installed')
class UnusualNamesTests(unittest.TestCase):
    """Names that the model does not know. All are made up."""
    def left(self,text,**settings):
        result=scrub_text(text,auto_names=True,personal=True,**settings)
        self.assertEqual(restore_text(result.scrubbed_text,result.vault),text)
        return re.sub(r'\[\[SCRUB.*?\]\]','_',result.scrubbed_text)
    def test_unusual_names_in_a_word_file(self):
        """Promise Quillstead and Thornwick Mauvrel were missed, and one name is split by bold text."""
        W='http://schemas.openxmlformats.org/wordprocessingml/2006/main'
        run=lambda text,style='':f'<w:r>{style}<w:t xml:space="preserve">{text}</w:t></w:r>'
        body=('<w:p>'+run('Jane ','<w:rPr><w:b/></w:rPr>')+run('Smith spoke with Michael Johnson about the renewal. Also wanted to add a Promise Quillstead, '
              'Brynlee Harlow Zanterovane and a Thornwick Mauvrel to the mix.')+'<w:del w:id="1" w:author="x"><w:r><w:delText> SECRET ONE</w:delText></w:r></w:del></w:p>'
              '<w:p>'+run('Promise will call. The contract review is on Friday.')+'</w:p>')
        stream=BytesIO()
        with zipfile.ZipFile(stream,'w') as archive:
            archive.writestr('[Content_Types].xml','<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
            archive.writestr('word/document.xml',f'<w:document xmlns:w="{W}"><w:body>{body}</w:body></w:document>')
        output,report,vault=scrub_bytes('test.docx',stream.getvalue(),auto_names=True,personal=True)
        with zipfile.ZipFile(BytesIO(output)) as archive:
            xml=archive.read('word/document.xml').decode()
        for word in 'Jane Smith Michael Johnson Promise Quillstead Brynlee Harlow Zanterovane Thornwick Mauvrel SECRET'.split():
            self.assertNotIn(word,xml)
        self.assertIn('The contract review is on Friday.',xml)
        self.assertTrue({'Jane Smith','Michael Johnson','Promise Quillstead','Brynlee Harlow Zanterovane','Thornwick Mauvrel'}<=set(vault.token_to_raw.values()))
    def test_names_of_many_kinds(self):
        for name in ('Promise Quillstead','Peregrine Featherstonhaugh','Summer Rivers','Faith Banks','Amara Whitlock-Dunne','Jean-Luc Barrineau','Łukasz Wójtowicz',
                     'Siân Prŷs','Kwabena Asante','Priyanka Venkataraghavan','Maria de la Fuente',"Fiona O'Shaughnessy",'Lucas MacGillivray','Dana K. Vossberg','PROMISE QUILLSTEAD'):
            for text in ('Also wanted to add a {} to the mix.','The claim filed by {} was approved.','- {}'):
                with self.subTest(name=name,text=text):
                    self.assertEqual(self.left(text.format(name)),text.format('_'))
    def test_words_beside_a_name_stay(self):
        self.assertEqual(self.left('Call Zebulon Quackenbush Tuesday.'),'Call _ Tuesday.')
        self.assertEqual(self.left('Promise Quillstead Lease Agreement'),'_ Lease Agreement')
        self.assertEqual(self.left('We told Saoirse that Braxtynn moved.'),'We told _ that _ moved.')
    def test_last_names_in_small_letters(self):
        for name in ('Jenkins peperoni','Maria lopez','DANIEL nguyen','luis Delgado',"Sean o'malley",'Itzel huamani'):
            for text in ('Patient: {}','Client: Itzel Moreno and {}','Insured: {}, Mesa office','I met {} at the clinic.','The claim from {} was approved.'):
                with self.subTest(name=name,text=text):
                    self.assertNotRegex(self.left(text.format(name)),'(?i)'+'|'.join(name.split()))
        for name in ('John smith','Emma stone','maria lopez','Robert KOWALSKI'):  # Also everyday words, or no capital at all: behind a label only.
            self.assertEqual(self.left(f'Patient: {name}\nSeen today.'),'Patient: _\nSeen today.')
    def test_a_last_name_in_small_letters_is_hidden_again_later(self):
        result=scrub_text('Patient: Jenkins peperoni\nMr. Peperoni called. Then peperoni left.',auto_names=True,personal=True)
        self.assertNotRegex(result.scrubbed_text,'(?i)jenkins|peperoni')
        self.assertIn('Jenkins peperoni',result.vault.token_to_raw.values())
        self.assertEqual(restore_text(result.scrubbed_text,result.vault),'Patient: Jenkins peperoni\nMr. Peperoni called. Then peperoni left.')
    def test_odd_marks_beside_a_name(self):
        for text in ("Patient: Maria 'lopez","Patient: \u0130 lopez \u00f1","Patient: Maria lopez- 'Sean o'malley",'Patient: : lopez jenkins & , Peperoni'):
            with self.subTest(text=text):
                self.left(text)
    def test_small_words_after_a_name_stay(self):
        for text in ('Jenkins called today.','Moreno and staff met on Monday.',"Maria didn't answer.",'Maria didnt answer.','Jenkins recieved the letter.','We mailed Maria a card.',
                     'Patient: Maria Lopez reports knee pain','Contact: Karen Fitzwilliam work phone','Claimant: Emma Stone via email','Insured: Kevin Brown et al','Contact: front desk',
                     'Patient: new patient intake','Client: see attached','Name: not provided'):
            with self.subTest(text=text):
                small=[word for word in re.findall(r"[\w']+",text) if word.islower()]
                self.assertEqual([word for word in re.findall(r"[\w']+",self.left(text)) if word.islower()],small)
    def test_names_beside_clue_words(self):
        """The words around these names say that a person is meant, even with no capital letter."""
        clues=('Name: {}','Patient: {}','Member: {}','Client: {}','Dear {},','dear {},','Mr. {} called.','ms. {} called.','Dr. {} will see you.','saw dr {} on tuesday',
               'We spoke with {} about the bill.','We met with {} on Monday.','Yesterday {} asked for a refund.','{}, DOB 4/12/1961','{}\nDOB: 04/12/1961','{} 602-555-0142','{} cell (602) 555-0142','{} <someone@example.com>')
        for name in ('Precious Alabaxter','Muhammed Chevy Chewy Jones','precious alabaxter','muhammed chevy chewy jones','maria jones'):
            for text in clues:
                with self.subTest(name=name,text=text):
                    self.assertNotRegex(self.left(text.format(name)),'(?i)'+'|'.join(name.split()))
    def test_first_names_from_the_list(self):
        for text,expected in (('The file for Itzel is missing.','The file for _ is missing.'),('payment for muhammed alabaxter posted today.','payment for _ posted today.'),
                              ('phoenix dunleavy was seen on monday.','_ was seen on monday.'),('Mr. heavenly buttersworth called.','Mr. _ called.')):
            with self.subTest(text=text):
                self.assertEqual(self.left(text),expected)
        for text in ('The phoenix rose again.','we hope everything is fine','His patience paid off.','a major update is ready'):
            with self.subTest(text=text):
                self.assertEqual(self.left(text),text)
    def test_a_form_that_asks_for_a_name(self):
        for name in ('muhammed','alabaxter','phoenix larkspur'):  # One word, or everyday words.
            for text in ('First name: {}\nState: open','last name: {}','Name: {}\nSeen today.','Patient name: {}, room 4'):
                with self.subTest(name=name,text=text):
                    self.assertNotIn(name,self.left(text.format(name)))
        for text in ('name: unknown','Name: not provided','Name: illegible','company name: acme plumbing','product name: blue widget','file name: quarterly report','user name: admin'):
            with self.subTest(text=text):
                self.assertEqual(self.left(text),text)
    def test_a_name_and_a_birth_date_in_two_word_paragraphs(self):
        W='http://schemas.openxmlformats.org/wordprocessingml/2006/main'
        stream=BytesIO()
        with zipfile.ZipFile(stream,'w') as archive:
            archive.writestr('[Content_Types].xml','<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
            archive.writestr('word/document.xml',f'<w:document xmlns:w="{W}"><w:body>'+''.join(f'<w:p><w:r><w:t>{text}</w:t></w:r></w:p>' for text in ('precious alabaxter','DOB: 04/12/1961'))+'</w:body></w:document>')
        output,report,vault=scrub_bytes('test.docx',stream.getvalue(),auto_names=True,personal=True)
        self.assertIn('precious alabaxter',vault.token_to_raw.values())
    def test_ordinary_words_beside_clue_words_stay(self):
        for text in ('dear sir or madam,','dear valued customer,','dear hiring manager,','hi there,','hello everyone,','dear billing department,','name: not provided','patient: knee pain',
                     'patient: severe dyspnea','client: small business','contact: front desk','the dr. will see you now','the dr. recommends rest','turn on sunset dr today',
                     '123 oak dr suite 4','it took 30 ms longer','main office 602-555-0142','customer service 602-555-0142','roadside assistance 602-555-0142','please verify patient dob',
                     'customer support <help@example.com>','progress note\nDOB: 1/2/1990','We met several deadlines.','The insurance company called.','Ask customer support.','The patient denied dyspnea.'):
            with self.subTest(text=text):
                self.assertEqual(scrub_text(text,auto_names=True,personal=True).counts_by_type.get('PERSON',0),0)
    def test_many_clue_words_are_fast(self):
        for text in (' '*100000,'dr. '*25000,'mr. a b c d '*8000,'602-555-0142 '*8000,'dob\n'*20000,'dear '*20000,'zq zx 602-555-0142\n'*2000,'told a b c d '*8000,'a b c d called '*8000,'name: a '*12000,'name:'+' '*100000):
            started=time.monotonic()
            list(_cued(text))
            self.assertLess(time.monotonic()-started,3)
    def test_many_unknown_words_are_fast(self):
        started=time.monotonic()
        scrub_text('Patient: Itzel Moreno and Jenkins peperoni. '*3000,auto_names=True,personal=True)
        self.assertLess(time.monotonic()-started,20)
    def test_ordinary_capitals_are_not_names(self):
        text=('Quarterly Sales Review. The Blue Ridge Consulting team asked for the Master Service Agreement. The Human Resources Department will post a Benefits Summary. '
              'A Precious Metals report and a Used Car Listing are attached. The Honda Civic needs work. Open Microsoft Excel, then Print Preview. The Fair Housing Act applies. '
              'Virtualization-based Security and the Online Login page changed. The Summer Sale and the Grant Application are ready. Azure DevOps and GitHub Actions are set up. '
              'Security Deposit, First Month Rent and Pet Fee are due. Coworking Space Stipend. Kowalski Medical Center. We asked Zapier about it.')
        found=unusual_names(text)
        self.assertEqual([text[start:end] for start,end in found],['Zapier'])  # Reads like a person there. A click shows it again.
        self.assertEqual(self.left('Promise Quillstead Lease Agreement',keep=['Promise Quillstead']),'Promise Quillstead Lease Agreement')
    def test_long_unbroken_text_is_fast(self):
        for text in ('A'*200000,'Ab '*70000,'Aa-'*70000,'Zq Zx '*30000,"O'"*90000):
            started=time.monotonic()
            unusual_names(text)
            self.assertLess(time.monotonic()-started,3)
