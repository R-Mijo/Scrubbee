# Copyright 2026 Marco Armijo (R-Mijo)
# SPDX-License-Identifier: Apache-2.0
"""Word files: every place a replaced detail could survive. Synthetic data only."""
from io import BytesIO
import re
import unittest
from unittest.mock import patch
import zipfile
import xml.etree.ElementTree as ET

from scrubbee.core import TOKEN_RE, W, restore_text, scrub_bytes, scrub_text
from scrubbee.documents import prepare, word_text

def setUpModule():
    # A stand-in takes the place of the English model here, so the second search, which needs the model's dictionary, is off.
    unittest.enterModuleContext(patch('scrubbee.names.unusual_names', return_value=[]))

OFFICE = 'http://schemas.openxmlformats.org/officeDocument/2006'
NAMESPACES = (f'xmlns:w="{W}" xmlns:r="{OFFICE}/relationships" xmlns:m="{OFFICE}/math" '
              'xmlns:v="urn:schemas-microsoft-com:vml" xmlns:o="urn:schemas-microsoft-com:office:office" '
              'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
              'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
              'xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml" '
              'xmlns:w15="http://schemas.microsoft.com/office/word/2012/wordml"')
NAME, EMAIL = 'Zelda Quixote', 'zelda.quixote@example.invalid'


def run(text, tag='t', style=''):
    return f'<w:r>{style and f"<w:rPr>{style}</w:rPr>"}<w:{tag} xml:space="preserve">{text}</w:{tag}></w:r>'


def paragraph(*content):
    return f'<w:p>{"".join(content)}</w:p>'


def field(code, shown='', tag='instrText', data=''):
    """A Word field: begin, code, separator, the text it shows, end."""
    return (f'<w:r><w:fldChar w:fldCharType="begin">{data}</w:fldChar></w:r>{run(code, tag)}'
            f'<w:r><w:fldChar w:fldCharType="separate"/></w:r>{run(shown)}<w:r><w:fldChar w:fldCharType="end"/></w:r>')


def control(properties, shown='Choose'):
    return f'<w:sdt><w:sdtPr>{properties}</w:sdtPr><w:sdtContent>{run(shown)}</w:sdtContent></w:sdt>'


def relationships(*items):
    rows = ''.join(f'<Relationship Id="{i}" Type="{OFFICE}/relationships/{kind}" Target="{target}"{mode}/>'
                   for i, kind, target, mode in items)
    return f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{rows}</Relationships>'


EXTERNAL = ' TargetMode="External"'


def part(tag, content):
    return f'<w:{tag} {NAMESPACES}>{content}</w:{tag}>'


def docx(*body, namespace=W, **parts):
    """Build a small Word file. Extra parts are given as word__settings='<xml>' and so on."""
    files = {
        '[Content_Types].xml': '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="xml" ContentType="application/xml"/></Types>',
        '_rels/.rels': relationships(('rId1', 'officeDocument', 'word/document.xml', '')),
        'word/document.xml': part('document', f'<w:body>{"".join(body)}</w:body>').replace(W, namespace),
    }
    files.update({name.replace('__', '/') + '.xml' if not name.endswith('rels') else name.replace('__', '/', 2).replace('_xml_rels', '.xml.rels'): content
                  for name, content in parts.items()})
    output = BytesIO()
    with zipfile.ZipFile(output, 'w') as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return output.getvalue()


def scrub(data, terms=(NAME,), **options):
    return scrub_bytes('sample.docx', data, custom_terms=list(terms), **options)


def files(data):
    with zipfile.ZipFile(BytesIO(data)) as archive:
        return {name: archive.read(name).decode('utf8') for name in archive.namelist()}


def visible(data, name='word/document.xml', skipped=''):
    """The text a reader sees, with breaks and tabs, one line per paragraph. Skip one side of tracked changes if asked."""
    root = ET.fromstring(files(data)[name])
    left_out = {node for change in root.iter(f'{{{W}}}{skipped}') for node in change.iter()} if skipped else set()
    lines = []
    for node in root.iter():
        tag = node.tag.rsplit('}', 1)[-1]
        if tag == 'p':
            lines.append('')
        elif tag in {'t', 'delText', 'tab', 'br', 'noBreakHyphen'} and lines and node not in left_out:
            lines[-1] += {'tab': '\t', 'br': '\n', 'noBreakHyphen': '-'}.get(tag, node.text or '')
    return '\n'.join(lines)


SEEN = paragraph(run(f'Meeting with {NAME} ({EMAIL}) today.'))

HIDDEN_PLACES = {
    # Found by the December 2026 audit.
    'document title in app properties': dict(docProps__app=f'<Properties xmlns="{OFFICE}/extended-properties" xmlns:vt="{OFFICE}/docPropsVTypes"><TitlesOfParts><vt:vector size="1" baseType="lpstr"><vt:lpstr>Review - {NAME}</vt:lpstr></vt:vector></TitlesOfParts></Properties>'),
    'watermark': [paragraph(f'<w:r><w:pict><v:shape id="PowerPlusWaterMarkObject1" type="#_x0000_t136" style="width:400pt"><v:textpath style="font-family:&quot;Calibri&quot;" string="Confidential - {NAME}"/></v:shape></w:pict></w:r>')],
    'dropdown choices': [paragraph(control(f'<w:dropDownList w:lastValue="{NAME}"><w:listItem w:displayText="{NAME}" w:value="{EMAIL}"/><w:listItem w:displayText="Other" w:value="2"/></w:dropDownList>'))],
    'combo box choices': [paragraph(control(f'<w:comboBox w:lastValue="{NAME}"><w:listItem w:displayText="{NAME}" w:value="1"/></w:comboBox>'))],
    'content control title and tag': [paragraph(control(f'<w:alias w:val="{NAME}"/><w:tag w:val="{EMAIL}"/>'))],
    'simple field code': [paragraph(f'<w:fldSimple w:instr=" HYPERLINK &quot;mailto:{EMAIL}&quot; ">{run("mail")}</w:fldSimple>')],
    'link tooltip': [paragraph('<w:bookmarkStart w:id="1" w:name="_Toc1"/><w:bookmarkEnd w:id="1"/>', f'<w:hyperlink w:anchor="_Toc1" w:tooltip="{NAME}" w:docLocation="{NAME}">{run("above")}</w:hyperlink>')],
    'bookmark name': [paragraph(f'<w:bookmarkStart w:id="1" w:name="Zelda_Quixote"/>{run("Section 1")}<w:bookmarkEnd w:id="1"/>', field(' REF Zelda_Quixote \\h ', 'Section 1'))],
    'heading bookmark made by Word': [paragraph('<w:bookmarkStart w:id="1" w:name="_Zelda_Quixote_review"/><w:bookmarkEnd w:id="1"/>', f'<w:hyperlink w:anchor="_Zelda_Quixote_review">{run("see review")}</w:hyperlink>')],
    'deleted field code': [paragraph(f'<w:del w:id="1" w:author="{NAME}">{field(f" HYPERLINK &quot;mailto:{EMAIL}&quot; ", "", "delInstrText")}</w:del>')],
    'equation text': [paragraph(f'<m:oMath><m:r><m:t>{NAME}</m:t></m:r></m:oMath>')],
    'form field help, status, macros and default text': [paragraph(field(' FORMTEXT ', 'blank', data=f'<w:ffData><w:name w:val="Zelda"/><w:entryMacro w:val="{NAME}"/><w:helpText w:type="text" w:val="{NAME}"/><w:statusText w:type="text" w:val="{EMAIL}"/><w:textInput><w:default w:val="{NAME}"/></w:textInput></w:ffData>'))],
    'theme name': dict(word__theme__theme1=f'<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" name="{NAME}"><a:themeElements><a:clrScheme name="{NAME}"/><a:fontScheme name="{NAME}"/><a:fmtScheme name="{NAME}"/></a:themeElements><a:custClrLst><a:custClr name="{NAME}"/></a:custClrLst><a:extLst><a:ext uri="x"><t:themeFamily xmlns:t="urn:test" name="{NAME}"/></a:ext></a:extLst></a:theme>'),
    'custom style name and ID': dict(word__styles=part('styles', f'<w:style w:type="paragraph" w:customStyle="1" w:styleId="ZeldaQuixoteHeading"><w:name w:val="{NAME} Heading"/><w:aliases w:val="{NAME} H"/></w:style>')),
    # From the format's own schemas, and from Microsoft's document inspector list.
    'table caption and description': [f'<w:tbl><w:tblPr><w:tblCaption w:val="{NAME}"/><w:tblDescription w:val="{EMAIL}"/></w:tblPr><w:tr><w:tc>{paragraph(run("cell"))}</w:tc></w:tr></w:tbl>'],
    'picture and shape descriptions': [paragraph(f'<w:r><w:drawing><wp:anchor><wp:docPr id="1" name="{NAME}" descr="{NAME}" title="{NAME}"><a:hlinkClick r:id="rId9" tooltip="{NAME}"/></wp:docPr></wp:anchor></w:drawing></w:r>')],
    'legacy shape attributes': [paragraph(f'<w:r><w:pict><v:shape id="Zelda_x0020_Quixote" alt="{NAME}" title="{NAME}" href="mailto:{EMAIL}" o:gfxdata="UEsDBBQABgAIA" equationxml="{NAME}"/></w:pict></w:r>')],
    'signature request': [paragraph(f'<w:r><w:pict><v:shape id="s1"><o:signatureline o:suggestedsigner="{NAME}" o:suggestedsigneremail="{EMAIL}"/></v:shape></w:pict></w:r>')],
    'smart tag': [paragraph(f'<w:smartTag w:uri="urn:x" w:element="PersonName"><w:smartTagPr><w:attr w:name="ProductID" w:val="{NAME}"/></w:smartTagPr>{run("Smith")}</w:smartTag>')],
    'custom XML markup': [paragraph(f'<w:customXml w:uri="urn:{EMAIL}" w:element="Client"><w:customXmlPr><w:attr w:name="n" w:val="{NAME}"/></w:customXmlPr>{run("kept")}</w:customXml>')],
    'index entry': [paragraph(f'<w:r><w:fldChar w:fldCharType="begin"/></w:r>{run(f" XE &quot;{NAME}&quot; ", "instrText")}<w:r><w:fldChar w:fldCharType="end"/></w:r>')],
    'citation manager data': [paragraph(field(f' ADDIN ZOTERO_ITEM {{"family":"{NAME}"}} ', '(1)', data='<w:fldData xml:space="preserve">WmVsZGEgUXVpeG90ZQ==</w:fldData>'))],
    'merge field name': [paragraph(field(f' MERGEFIELD "{NAME}" ', 'Client'))],
    'field nested inside a field code': [paragraph(f'<w:r><w:fldChar w:fldCharType="begin"/></w:r>{run(" IF ", "instrText")}{field(" MERGEFIELD Who ", NAME)}{run(" = 1 ", "instrText")}<w:r><w:fldChar w:fldCharType="separate"/></w:r>{run("result")}<w:r><w:fldChar w:fldCharType="end"/></w:r>')],
    'table of contents built from a named style': [paragraph(field(f' TOC \\t &quot;{NAME} Heading,1&quot; ', 'Section 1'))],
    'editing permission': [paragraph(f'<w:permStart w:id="1" w:ed="{EMAIL}"/>{run("text")}<w:permEnd w:id="1"/>')],
    'numbering label and list name': dict(word__numbering=part('numbering', f'<w:abstractNum w:abstractNumId="1"><w:name w:val="{NAME}"/><w:lvl w:ilvl="0"><w:lvlText w:val="{NAME} %1."/></w:lvl></w:abstractNum>')),
    'settings': dict(word__settings=part('settings', f'<w:attachedSchema w:val="{NAME}"/><w:docVars><w:docVar w:name="{NAME}" w:val="{EMAIL}"/></w:docVars><w:smartTagType w:namespaceuri="urn:{NAME}" w:name="{NAME}"/><w:captions><w:caption w:name="{NAME}"/></w:captions><w15:docId w15:val="{{0A1B2C3D-0000-0000-0000-000000000000}}"/>')),
    'font named after a client': [paragraph(run('text', style=f'<w:rFonts w:ascii="{NAME} Sans" w:hAnsi="{NAME} Sans"/>')), dict(word__fontTable=part('fonts', f'<w:font w:name="{NAME} Sans"><w:altName w:val="{NAME}"/></w:font><w:font w:name="Arial"/>'))],
    'building blocks': dict(word__glossary__document=part('glossaryDocument', f'<w:docParts><w:docPart><w:docPartPr><w:name w:val="{NAME}"/></w:docPartPr></w:docPart></w:docParts>')),
    'editor data': dict(word__intelligence2=f'<x>{NAME}</x>', word__documenttasks__documenttasks1=f'<x>{EMAIL}</x>', word__people=f'<x>{EMAIL}</x>'),
    'caption labels': dict(word__settings=part('settings', f'<w:captions><w:caption w:name="{NAME}"/><w:autoCaptions><w:autoCaption w:name="x" w:caption="{NAME}"/></w:autoCaptions></w:captions>')),
    'macro behind a button': [paragraph(f'<w:r><w:fldChar w:fldCharType="begin"/></w:r>{run(" MACROBUTTON ZeldaQuixote Click here ", "instrText")}<w:r><w:fldChar w:fldCharType="end"/></w:r>')],
    'field with an old and a new code': [paragraph('<w:r><w:fldChar w:fldCharType="begin"/></w:r>', f'<w:del w:id="1" w:author="A">{run(" PAGE ", "delInstrText")}</w:del>', run(f' LINK {EMAIL} ', 'instrText'), f'<w:r><w:fldChar w:fldCharType="separate"/></w:r>{run("1")}<w:r><w:fldChar w:fldCharType="end"/></w:r>')],
    'field code outside a field': [paragraph(run(f' REF {NAME} ', 'instrText'))],
    'reference to a bookmark that is gone': [paragraph(field(' REF Zelda_old \\h ', 'Error! Reference source not found.'))],
    'style that does not exist': [paragraph('<w:pPr><w:pStyle w:val="ZeldaBody"/></w:pPr>', run('text'))],
    'pronunciation guide': [paragraph(f'<w:r><w:ruby><w:rubyPr><w:lid w:val="en-US"/></w:rubyPr><w:rt>{run(NAME)}</w:rt><w:rubyBase>{run(NAME)}</w:rubyBase></w:ruby></w:r>')],
    'two versions of the same text': [paragraph(f'<mc:AlternateContent xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"><mc:Choice Requires="w14">{run(NAME)}</mc:Choice><mc:Fallback>{run(NAME)}</mc:Fallback></mc:AlternateContent>')],
    'text of an EQ field': [paragraph(f'<w:r><w:fldChar w:fldCharType="begin"/></w:r>{run(f" EQ x(Zelda Qui", "instrText")}{run("xote) ", "instrText")}<w:r><w:fldChar w:fldCharType="end"/></w:r>', f'<w:fldSimple w:instr=" EQ o({NAME}) "/>')],
    'data from other programs': [f'<x:client xmlns:x="urn:zelda-quixote:crm" x:name="{NAME}"><x:mail>{EMAIL}</x:mail></x:client>', paragraph(f'<w:r xmlns:y="urn:zelda" y:owner="{NAME}"><w:t>text</w:t></w:r>')],
    'address of another vocabulary': dict(word__header1=f'<w:hdr xmlns:w="{W}" xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" xmlns:z="http://zelda.quixote.invalid/2010" mc:Ignorable="z"><w:p/></w:hdr>'),
    'XML comment': [f'<!-- {NAME} -->' + paragraph(run('text'))],
    'fallback drawing': ['<mc:AlternateContent xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"><mc:Choice Requires="w14"><w:p><w:r><w:t>new</w:t></w:r></w:p></mc:Choice><mc:Fallback>' + paragraph(run(f'old {NAME}')) + '</mc:Fallback></mc:AlternateContent>'],
    'external link target': [paragraph(f'<w:hyperlink r:id="rId7">{run("open the file")}</w:hyperlink>'), dict(word___rels__document_xml_rels=relationships(('rId7', 'hyperlink', f'https://example.invalid/{NAME}', EXTERNAL)))],
    'attached template path': dict(word__settings=part('settings', '<w:attachedTemplate r:id="rId1"/>'), word___rels__settings_xml_rels=relationships(('rId1', 'attachedTemplate', f'file:///C:/Users/{NAME}/Acme.dotx', EXTERNAL))),
}


class WordPrivacyTests(unittest.TestCase):
    def assertClean(self, output, *details):
        """No detail in any part of the file, even run together or in another case."""
        for name, content in files(output).items():
            squashed = re.sub(r'[\W_]+', '', re.sub(r'\[\[SCRUB:[^\]]+\]\]', '', content)).casefold()
            for detail in details or (NAME, EMAIL, 'zelda', 'quixote'):
                self.assertNotIn(re.sub(r'[\W_]+', '', detail).casefold(), squashed, name)

    def test_hidden_places_do_not_keep_replaced_details(self):
        for place, content in HIDDEN_PLACES.items():
            with self.subTest(place=place):
                if isinstance(content, dict):
                    body, parts = [], content
                else:
                    body = [item for item in content if isinstance(item, str)]
                    parts = next((item for item in content if isinstance(item, dict)), {})
                data = docx(SEEN, *body, **parts)
                self.assertIn('elda', ''.join(files(data).values()).replace(SEEN, ''), 'the test file must hold a second copy')
                output, report, vault = scrub(data)
                self.assertClean(output)
                self.assertGreaterEqual(report['redactions_count'], 2)
                self.assertIn(f'Meeting with {NAME} ({EMAIL}) today.', restore_text(visible(output), vault))

    def test_hidden_names_are_removed_even_when_nobody_listed_them(self):
        # The user listed one client. A reviewer cannot see that the file also names another one.
        styles = part('styles', '<w:style w:type="paragraph" w:styleId="GlobexHeading"><w:name w:val="Globex Heading"/><w:aliases w:val="Globex H"/><w:link w:val="GlobexChar"/></w:style>'
                                '<w:style w:type="character" w:styleId="GlobexChar"><w:name w:val="Globex Heading Char"/></w:style><w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/></w:style>')
        body = [paragraph('<w:pPr><w:pStyle w:val="GlobexHeading"/></w:pPr>', '<w:bookmarkStart w:id="1" w:name="Globex_fees"/>', run('Fees'), '<w:bookmarkEnd w:id="1"/>'),
                paragraph('<w:pPr><w:pStyle w:val="Heading1"/></w:pPr>', field(' REF Globex_fees \\h ', 'Fees'), field(' STYLEREF "Globex Heading" ', 'Fees')),
                paragraph(field(' TOC \\o "1-2" \\t "Globex Heading,3" ', 'Fees'), field(' = Globex_fees*2 ', '10')),
                paragraph(control('<w:alias w:val="Globex"/>'), '<w:r><w:pict><v:shapetype id="Globex_type"/><v:shape id="Globex_x0020_box" type="#Globex_type" style="mso-next-textbox:#Globex_next"/></w:pict></w:r>'),
                paragraph('<w:r><w:drawing><wp:inline><wp:docPr id="1" name="Globex logo" descr="Globex"/></wp:inline></w:drawing></w:r>')]
        output = files(scrub(docx(SEEN, *body, word__styles=styles))[0])
        self.assertNotIn('globex', ''.join(output.values()).casefold())
        content, defined = output['word/document.xml'], re.findall(r'styleId="([^"]+)"', output['word/styles.xml'])
        # Everything still points to the right place.
        self.assertEqual(re.findall(r'pStyle w:val="([^"]+)"', content), [defined[0], 'Heading1'])
        self.assertIn(f'w:link w:val="{defined[1]}"', output['word/styles.xml'])
        for expected in ('w:name="Bookmark1"', ' REF Bookmark1 \\h ', f' STYLEREF "{defined[0]}" ', f'\\t "{defined[0]},3"', ' = Bookmark1*2 ', 'type="#ScrubbeeObject1"', 'shapetype id="ScrubbeeObject1"'):
            self.assertIn(expected, content)

    def test_visible_text_is_matched_the_way_a_reader_sees_it(self):
        tab, line = '<w:r><w:tab/></w:r>', '<w:r><w:br/></w:r>'
        cases = {
            'signature block': (paragraph(run(NAME), line, run('Acme Corp'), line, run('12 Main St')), f'{NAME}\nAcme Corp\n12 Main St', 2),
            'form line with tabs': (paragraph(run('Name:'), tab, run(NAME), tab, run('Dept:')), f'Name:\t{NAME}\tDept:', 1),
            'name broken over two lines': (paragraph(run('Zelda'), line, run('Quixote')), 'Zelda\nQuixote', 1),
            'name split by formatting': (paragraph(run('Zel'), run('da Qui'), run('xote')), NAME, 1),
            'curly apostrophe': (paragraph(run('Call O\u2019Brien now')), 'Call O\u2019Brien now', 1),
            'non-breaking space': (paragraph(run('Ask Zelda\u00a0Quixote')), 'Ask Zelda\u00a0Quixote', 1),
            'optional hyphen': (paragraph('<w:r><w:t>Zelda Qui</w:t><w:softHyphen/><w:t>xote</w:t></w:r>'), NAME, 1),
            'non-breaking hyphens': (paragraph('<w:r><w:t>123</w:t><w:noBreakHyphen/><w:t>45</w:t><w:noBreakHyphen/><w:t>6789</w:t></w:r>'), '123-45-6789', 1),
        }
        for label, (body, expected, count) in cases.items():
            for namespace in (W, 'http://purl.oclc.org/ooxml/wordprocessingml/main'):
                with self.subTest(label=label, namespace=namespace):
                    output, report, vault = scrub(docx(body, namespace=namespace), [NAME, 'Acme Corp', "O'Brien"])
                    self.assertEqual(report['redactions_count'], count)
                    self.assertClean(output, 'zelda', 'quixote', 'brien', 'acme', '6789')
                    self.assertEqual(restore_text(visible(output), vault), expected)

    def test_both_readings_of_a_tracked_change_are_checked(self):
        def changed(old, new):
            return (f'<w:del w:id="1" w:author="A">{run(old, "delText")}</w:del>' if old else '') + (f'<w:ins w:id="2" w:author="A">{run(new)}</w:ins>' if new else '')
        cases = {
            'unrelated deleted text beside the name': paragraph(changed('Bob', NAME), run(' signs')),
            'surname replaced': paragraph(run('Ask Zelda '), changed('Quixote', 'Smith')),
            'end of the name deleted': paragraph(run('Ask Zelda Quix'), changed('ote', '')),
            'middle name deleted': paragraph(run('Ask Zelda '), changed('Marie ', ''), run('Quixote')),
            'typed and then deleted': paragraph(f'<w:ins w:id="1" w:author="A"><w:del w:id="2" w:author="B">{run(NAME, "delText")}</w:del></w:ins>'),
            'moved text': paragraph(f'<w:moveFrom w:id="1" w:author="A">{run(NAME)}</w:moveFrom>', run(' then '), f'<w:moveTo w:id="2" w:author="A">{run(NAME)}</w:moveTo>'),
        }
        for label, body in cases.items():
            with self.subTest(label=label):
                output, _, vault = scrub(docx(body), [NAME, 'Zelda Smith'])
                self.assertClean(output, 'zelda', 'quixote')
                accepted = visible(docx(re.sub('<w:moveFrom .*?</w:moveFrom>', '', body)), skipped='del')
                self.assertEqual(restore_text(visible(output), vault), accepted)

    def test_deleted_text_is_not_in_the_copy(self):
        """Nobody listed or recognized this text, and Word does not have to show it, so it must not leave with the file."""
        secret = 'Diagnosis: HIV positive'
        gone = f'<w:del w:id="1" w:author="A">{run(secret, "delText")}</w:del>'
        moved = f'<w:moveFromRangeStart w:id="3" w:name="move1"/><w:moveFrom w:id="1" w:author="A">{run(secret)}</w:moveFrom><w:moveFromRangeEnd w:id="3"/>'
        mark = '<w:pPr><w:rPr><w:del w:id="2" w:author="A"/></w:rPr></w:pPr>'
        text = paragraph(run('Kept'), gone)

        def table(*rows):
            return f'<w:tbl>{"".join(rows)}</w:tbl>'

        def row(*cells, change=''):
            return f'<w:tr>{change and f"<w:trPr>{change}</w:trPr>"}{"".join(cells)}</w:tr>'

        def cell(content, change=''):
            return f'<w:tc>{change and f"<w:tcPr>{change}</w:tcPr>"}{content}</w:tc>'
        cases = {
            'body': ([text], {}, 'Kept'),
            'moved away': ([paragraph(run('Kept'), moved)], {}, 'Kept'),
            'added and then deleted': ([paragraph(run('Kept'), f'<w:ins w:id="5" w:author="A">{gone}</w:ins>')], {}, 'Kept'),
            'loose deleted text': ([paragraph(run('Kept'), run(secret, 'delText'))], {}, 'Kept'),
            'whole paragraph': ([paragraph(mark, gone), paragraph(run('Kept'))], {}, 'Kept'),
            'end of a paragraph': ([paragraph(mark, run('Ke'), gone), paragraph('<w:pPr><w:jc w:val="center"/></w:pPr>', run('pt'))], {}, 'Kept'),
            'three paragraphs joined': ([paragraph(mark, run('K')), paragraph(mark, run('ep'), gone), paragraph(run('t'))], {}, 'Kept'),
            'table cell': ([table(row(cell(text)))], {}, 'Kept'),
            'table row': ([table(row(cell(text)), row(cell(paragraph(run(secret))), change='<w:del w:id="2" w:author="A"/>'))], {}, 'Kept'),
            'whole table': ([paragraph(run('Kept')), table(row(cell(paragraph(run(secret))), change='<w:del w:id="2" w:author="A"/>'))], {}, 'Kept'),
            'deleted cell': ([table(row(cell(text), cell(paragraph(run(secret)), '<w:cellDel w:id="2" w:author="A"/>')))], {}, 'Kept'),
            'text box': ([paragraph(f'<w:r><w:pict><v:shape id="s1"><v:textbox><w:txbxContent>{text}</w:txbxContent></v:textbox></v:shape></w:pict></w:r>')], {}, '\nKept'),
            'comment': ([paragraph(run('Kept'))], {'word__comments': part('comments', f'<w:comment w:id="0">{text}</w:comment>')}, 'Kept'),
            'footnote': ([paragraph(run('Kept'))], {'word__footnotes': part('footnotes', f'<w:footnote w:id="2">{text}</w:footnote>')}, 'Kept'),
            'header': ([paragraph(run('Kept'))], {'word__header1': part('hdr', text)}, 'Kept'),
        }
        for namespace in (W, 'http://purl.oclc.org/ooxml/wordprocessingml/main'):
            for label, (body, parts, expected) in cases.items():
                with self.subTest(label=label, namespace=namespace):
                    parts = {name: content.replace(W, namespace) for name, content in parts.items()}
                    output, report, _ = scrub(docx(*body, namespace=namespace, **parts), [])
                    everything = ''.join(files(output).values())
                    self.assertNotIn('HIV', everything)
                    self.assertNotRegex(everything, r'<w:(?:ins|del|delText|cellDel|move\w+)\b')
                    root = ET.fromstring(files(output)['word/document.xml'])
                    shown = '\n'.join(''.join(node.text or '' for node in item.iter(f'{{{namespace}}}t')) for item in root.iter(f'{{{namespace}}}p'))
                    self.assertEqual(shown if label == 'text box' else shown.strip('\n'), 'Kept\nKept' if label == 'text box' else expected)
                    self.assertEqual(report['notes'], ['Tracked changes were accepted. Deleted text is not in the copy.'])

    def test_a_file_without_changes_says_nothing_about_them(self):
        self.assertEqual(scrub(docx(SEEN))[1]['notes'], [])

    def test_formatting_changes_leave_no_old_version(self):
        body = paragraph('<w:pPr><w:pPrChange w:id="1" w:author="A"><w:pPr><w:pStyle w:val="Old"/></w:pPr></w:pPrChange></w:pPr>',
                         run('text', style='<w:b/><w:rPrChange w:id="2" w:author="A"><w:rPr><w:rFonts w:ascii="Acme Sans"/></w:rPr></w:rPrChange>'))
        content = files(scrub(docx(body), [])[0])['word/document.xml']
        self.assertNotRegex(content, 'Change|Old|Acme')
        self.assertIn('<w:b', content)

    def test_joining_paragraphs_does_not_put_a_detail_back_together(self):
        mark = '<w:pPr><w:rPr><w:del w:id="2" w:author="A"/></w:rPr></w:pPr>'
        output, _, vault = scrub(docx(paragraph(mark, run('Ask Zelda ')), paragraph(run('Quixote today'))))
        self.assertClean(output)
        self.assertEqual(restore_text(visible(output), vault), 'Ask Zelda Quixote today')

    def test_the_preview_shows_every_word_of_the_file(self):
        """What a reviewer reads on the page is all that leaves with the file."""
        def words(text):
            return set(re.findall(r'\w\w+', TOKEN_RE.sub(' ', text)))
        cases = {**HIDDEN_PLACES,
                 'watermark nobody listed': [paragraph('<w:r><w:pict><v:shape id="s1"><v:textpath string="Globex draft"/></v:shape></w:pict></w:r>')],
                 'list label nobody listed': dict(word__numbering=part('numbering', '<w:abstractNum w:abstractNumId="1"><w:lvl w:ilvl="0"><w:lvlText w:val="Globex exhibit %1."/></w:lvl></w:abstractNum>')),
                 'equation nobody listed': [paragraph(field(' EQ \\o(Globex) ', '')), paragraph('<w:fldSimple w:instr=" EQ \\o(Initech) "/>')],
                 'deletion nobody listed': [paragraph(run('Kept '), f'<w:del w:id="1" w:author="A">{run("Globex", "delText")}</w:del>')]}
        for place, content in cases.items():
            with self.subTest(place=place):
                items = [content] if isinstance(content, dict) else content
                parts = next((item for item in items if isinstance(item, dict)), {})
                output, _, _, suffix = prepare('x.docx', docx(SEEN, *(item for item in items if isinstance(item, str)), **parts), custom_terms=[NAME])
                self.assertEqual(suffix, '.docx')
                preview, found = words(word_text(output)), set()
                for name, xml in files(output).items():
                    if not name.startswith('word/') or name.endswith('.rels'):
                        continue
                    for node in ET.fromstring(xml).iter():
                        tag = node.tag.rsplit('}', 1)[-1]
                        if tag in {'t', 'delText'}:
                            found |= words(node.text or '')
                        elif tag == 'textpath':
                            found |= words(node.get('string', ''))
                        elif tag == 'lvlText':
                            found |= words(node.get(f'{{{W}}}val', ''))
                        elif tag in {'instrText', 'fldSimple'} and re.match(r'\s*EQ\b', code := node.text or node.get(f'{{{W}}}instr', '')):
                            found |= words(code) - {'EQ'}
                self.assertLessEqual(found, preview)

    def test_links_lose_their_target_and_keep_their_text(self):
        body = paragraph(run('Write to '), f'<w:hyperlink r:id="rId7" w:tooltip="mail">{run(EMAIL)}</w:hyperlink>', run(' or see '),
                         field(' HYPERLINK "https://example.invalid/clients/acme" ', 'the site'), run('.'))
        data = docx(body, word___rels__document_xml_rels=relationships(('rId7', 'hyperlink', f'mailto:{EMAIL}', EXTERNAL)))
        output, report, vault = scrub(data, [])
        everything = ''.join(files(output).values())
        self.assertEqual(restore_text(visible(output), vault), f'Write to {EMAIL} or see the site.')
        self.assertNotIn('example.invalid', everything)
        self.assertNotIn('rId7', everything)
        self.assertNotIn('hyperlink', everything)
        self.assertEqual(report['notes'], ['Links were removed. Their visible text stays.'])

    def test_values_under_table_headings_are_hidden(self):
        rows = [('Client', 'Sex', 'Age', 'Item'), ('Bob', 'F', '63', 'Bob bought 63')]
        table = '<w:tbl>' + ''.join('<w:tr>' + ''.join(f'<w:tc>{paragraph(run(cell))}</w:tc>' for cell in row) + '</w:tr>' for row in rows) + '</w:tbl>'
        output, report, vault = scrub(docx(table), [], personal=True)
        self.assertEqual(report['counts_by_type'], {'PERSON': 2, 'TRAIT': 1, 'AGE': 1})
        self.assertEqual(restore_text(visible(output), vault), visible(docx(table)))

    def test_linked_pictures_and_files_are_still_refused(self):
        for kind in ('image', 'oleObject', 'subDocument', 'frame'):
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, 'External document links'):
                scrub(docx(SEEN, word___rels__document_xml_rels=relationships(('rId7', kind, 'file:///C:/x', EXTERNAL))))

    def test_sensitivity_label_is_refused_with_a_reason(self):
        with self.assertRaisesRegex(ValueError, 'sensitivity label'):
            scrub(docx(SEEN, docMetadata__LabelInfo='<labels/>'))

    def test_hidden_text_is_checked_and_made_visible(self):
        table = f'<w:tbl><w:tr><w:trPr><w:hidden/></w:trPr><w:tc>{paragraph(run("hidden row"))}</w:tc></w:tr></w:tbl>'
        output, report, _ = scrub(docx(paragraph(run(f'secret {NAME}', style='<w:vanish/>')), table))
        self.assertClean(output)
        self.assertNotIn('vanish', files(output)['word/document.xml'])
        self.assertNotIn(':hidden', files(output)['word/document.xml'])
        self.assertIn('Hidden content was made visible so you can review it.', report['notes'])

    def test_safe_fields_keep_working(self):
        body = paragraph('<w:bookmarkStart w:id="1" w:name="Totals"/>', run('5'), '<w:bookmarkEnd w:id="1"/>',
                         field(' PAGE ', '1'), field(' REF totals \\h ', '5'), field(' TOC \\o "1-3" \\h ', 'Intro'),
                         f'<w:hyperlink w:anchor="Totals">{run("totals")}</w:hyperlink>', f'<w:fldSimple w:instr=" NUMPAGES ">{run("9")}</w:fldSimple>')
        content = files(scrub(docx(body), [])[0])['word/document.xml']
        for expected in (' PAGE ', ' REF Bookmark1 \\h ', ' TOC \\o "1-3" \\h ', 'w:name="Bookmark1"', 'w:anchor="Bookmark1"', ' NUMPAGES '):
            self.assertIn(expected, content)
        self.assertNotIn('otals"', content)

    def test_password_of_a_protected_file_is_removed(self):
        # Word keeps a scrambled copy of the password, which can be guessed offline.
        settings = part('settings', '<w:documentProtection w:edit="forms" w:enforcement="1" w:hash="9oN7nWkCAyEZib1RomSJTjmPpCY=" w:salt="M0m0c2FsdA=="/><w:writeProtection w:hash="9oN7nWkC" w:salt="M0m0"/>')
        self.assertNotRegex(files(scrub(docx(SEEN, word__settings=settings))[0])['word/settings.xml'], 'rotection|hash|salt')

    def test_a_field_without_an_end_is_refused_instead_of_losing_text(self):
        with self.assertRaisesRegex(ValueError, 'field without an end'):
            scrub(docx(paragraph('<w:r><w:fldChar w:fldCharType="begin"/></w:r>', run('all of this would look like code'))))

    def test_old_style_dropdown_becomes_the_choice_it_shows(self):
        choices = f'<w:ffData><w:ddList><w:result w:val="1"/><w:listEntry w:val="Someone Else"/><w:listEntry w:val="{NAME}"/></w:ddList></w:ffData>'
        output, report, vault = scrub(docx(paragraph(run('Owner: '), field(' FORMDROPDOWN ', data=choices), run('.'))))
        self.assertEqual(restore_text(visible(output), vault), f'Owner: {NAME}.')
        self.assertClean(output, 'zelda', 'someone')
        self.assertEqual(report['notes'], ['Form boxes and other fields became plain text.'])
        button = f'<w:r><w:fldChar w:fldCharType="begin"/></w:r>{run(" MACROBUTTON NoMacro [Type the name] ", "instrText")}<w:r><w:fldChar w:fldCharType="end"/></w:r>'
        self.assertEqual(visible(scrub(docx(paragraph(run('To: '), button)))[0]), 'To: [Type the name]')

    def test_styles_keep_working_after_a_rename(self):
        styles = part('styles', '<w:style w:type="paragraph" w:customStyle="1" w:styleId="AcmeBody"><w:name w:val="ACME Body"/><w:next w:val="AcmeBody"/></w:style><w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/></w:style>')
        body = paragraph('<w:pPr><w:pStyle w:val="AcmeBody"/></w:pPr>', run('Acme news')) + paragraph('<w:pPr><w:pStyle w:val="Heading1"/></w:pPr>', run('Title'))
        output = files(scrub(docx(body, word__styles=styles), ['Acme'])[0])
        used = re.findall(r'pStyle w:val="([^"]+)"', output['word/document.xml'])
        defined = re.findall(r'styleId="([^"]+)"', output['word/styles.xml'])
        self.assertEqual(used, defined)
        self.assertEqual(used[1], 'Heading1')
        self.assertNotIn('acme', ''.join(output.values()).casefold())

    def test_names_that_match_word_vocabulary_do_not_block_a_file(self):
        styles = part('styles', '<w:latentStyles><w:lsdException w:name="Strong"/></w:latentStyles><w:style w:styleId="Strong"><w:name w:val="Strong"/><w:rPr><w:rFonts w:ascii="Times New Roman"/></w:rPr></w:style>')
        shape = '<w:r><w:pict><v:shape id="_x0000_s1026" type="#_x0000_t136" style="position:absolute;mso-position-horizontal:center"/></w:pict></w:r>'
        body = paragraph('<w:pPr><w:jc w:val="center"/></w:pPr>', run('Page Strong met Roman Center.', style='<w:rStyle w:val="Strong"/>'), '<w:r><w:br w:type="page"/></w:r>', shape, field(' PAGE ', '1'))
        output, report, _ = scrub(docx(body, word__styles=styles), ['Page', 'Strong', 'Roman', 'Center'])
        content = files(output)
        self.assertEqual(report['redactions_count'], 4)
        for expected in ('> PAGE <', 'rStyle w:val="Strong"', 'mso-position-horizontal:center'):
            self.assertIn(expected, content['word/document.xml'])
        self.assertIn('w:val="center"', content['word/document.xml'])
        self.assertIn('w:type="page"', content['word/document.xml'])
        self.assertIn('Times New Roman', content['word/styles.xml'])

    def test_final_search_refuses_a_file_with_a_detail_in_an_unknown_place(self):
        for content in (f'<w:p>{NAME}<w:r><w:t>text</w:t></w:r></w:p>', f'<w:p><w:r w:unknown="{NAME}"><w:t>text</w:t></w:r></w:p>',
                        f'<w:p><w:pPr><w:t>{NAME}</w:t></w:pPr></w:p>'):
            with self.subTest(content=content):
                with self.assertRaisesRegex(ValueError, 'still inside this Word file .*Nothing was exported') as caught:
                    scrub(docx(SEEN, content))
                self.assertNotIn(NAME, str(caught.exception))

    def test_a_name_found_once_is_replaced_everywhere(self):
        def only_in_sentences(text):  # A model that misses the name in short labels.
            return [(text.index(NAME), text.index(NAME) + len(NAME))] if f'{NAME} said' in text else []
        body = paragraph(run(NAME.upper())) + paragraph(run(f'Then {NAME} said yes.')) + f'<w:tbl><w:tr><w:tc>{paragraph(run(NAME))}</w:tc></w:tr></w:tbl>'
        with patch('scrubbee.names.person_spans', side_effect=only_in_sentences):
            output, report, vault = scrub(docx(body), [], auto_names=True)
        self.assertEqual(report['counts_by_type'], {'PERSON': 3})
        self.assertClean(output)
        self.assertEqual(restore_text(visible(output), vault), visible(docx(body)))

    def test_spaces_beside_a_placeholder_are_kept(self):
        output, _, _ = scrub(docx('<w:p><w:r><w:t>Mail zelda.quixote@</w:t></w:r><w:r><w:t>example.invalid today</w:t></w:r></w:p>'))
        self.assertRegex(files(output)['word/document.xml'], r'<w:t xml:space="preserve"> today</w:t>')

    def test_every_part_keeps_its_own_prefixes(self):
        # LibreOffice does not open a file whose content list is written as <ns0:Types>.
        data = docx(SEEN, word__styles=part('styles', ''), word__theme__theme1='<theme xmlns="urn:unknown:default"/>',
                    docProps__app=f'<Properties xmlns="{OFFICE}/extended-properties"/>')
        for name, content in files(scrub(data)[0]).items():
            self.assertNotRegex(content, r'<ns\d|xmlns:ns\d', name)
        self.assertIn('<Types xmlns=', files(scrub(data)[0])['[Content_Types].xml'])

    def test_numbered_parts_from_word_for_the_web_are_accepted(self):
        data = docx(SEEN)
        renamed = BytesIO()
        with zipfile.ZipFile(renamed, 'w') as archive:
            for name, content in files(data).items():
                archive.writestr(name.replace('document.xml', 'document2.xml'), content.replace('document.xml', 'document2.xml'))
        output, _, vault = scrub(renamed.getvalue())
        self.assertClean(output)
        self.assertIn(NAME, restore_text(visible(output, 'word/document2.xml'), vault))

    def test_unreadable_word_files_explain_what_to_do(self):
        broken = docx(SEEN).replace(b'</w:p>', b'</w:q>')
        for data, message in [(b'\xd0\xcf\x11\xe0 old or protected', 'save it as a normal .docx'), (broken, 'damaged|save it as a normal'),
                              (docx(paragraph('<w:oops>')), 'damaged')]:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                scrub(data)


class TextMatchingTests(unittest.TestCase):
    def test_lookalike_characters_match_and_restore_exactly(self):
        cases = [('Call O\u2019Brien now', "O'Brien"), ("Call O'Brien now", 'O\u2019Brien'), ('Ask Zelda\u00a0Quixote.', NAME), ('Ask Zelda  Quixote.', NAME),
                 ('Ask Zelda\r\nQuixote.', NAME), ('Zel\u00adda Qui\u200bxote', NAME), ('SSN 123\u201145\u20116789', ''), ('Tel 602\u2013555\u20130199', ''),
                 ('Mr Gri\ufb03n left', 'Griffin'), ('Jose\u0301 Ruiz left', 'Jos\u00e9 Ruiz'), ('The \u201cBig\u201d Co', 'the "big" co')]
        for text, term in cases:
            with self.subTest(text=ascii(text)):
                result = scrub_text(text, custom_terms=[term])
                self.assertEqual(result.redactions_count, 1)
                self.assertEqual(restore_text(result.scrubbed_text, result.vault), text)
                # A placeholder's random code can contain these digits by chance.
                self.assertNotRegex(TOKEN_RE.sub('', result.scrubbed_text), 'Quixote|Brien|6789|0199|Ruiz|Big')

    def test_a_term_does_not_reach_across_a_blank_line(self):
        self.assertEqual(scrub_text('Ann\n\nLee County', custom_terms=['Ann Lee']).redactions_count, 0)

    def test_overlapping_matches_leave_nothing_behind(self):
        text = 'Avery Example Corp LLC and avery@example.invalid'
        result = scrub_text(text, custom_terms=['Avery Example', 'Example Corp LLC'])
        self.assertEqual(re.sub(r'\[\[SCRUB:[^\]]+\]\]', '#', result.scrubbed_text), '# and #')
        self.assertEqual(restore_text(result.scrubbed_text, result.vault), text)

    def test_name_overlapping_an_email_does_not_expose_the_domain(self):
        text = 'Jane jane@example.invalid'
        with patch('scrubbee.names.person_spans', return_value=[(0, 9)]):
            result = scrub_text(text, auto_names=True)
        self.assertNotIn('example', result.scrubbed_text)
        self.assertEqual(restore_text(result.scrubbed_text, result.vault), text)

    def test_single_word_names_repeat_only_in_the_same_spelling(self):
        text = 'Mark said to mark it. MARK agreed. Email: x'
        with patch('scrubbee.names.person_spans', return_value=[(0, 4), (35, 40)]):
            result = scrub_text(text + ' Email me', auto_names=True)
        plain = re.sub(r'\[\[SCRUB:[^\]]+\]\]', '#', result.scrubbed_text)
        self.assertEqual(plain, '# said to mark it. # agreed. #: x Email me')

    def test_text_beside_an_existing_placeholder_is_still_replaced(self):
        first = scrub_text('Mail avery@example.invalid')
        text = first.scrubbed_text + ' Zelda'
        with patch('scrubbee.names.person_spans', return_value=[(0, len(text))]):
            second = scrub_text(text, auto_names=True)
        self.assertNotIn('Zelda', second.scrubbed_text)
        self.assertIn(next(iter(first.vault.token_to_raw)), second.scrubbed_text)


if __name__ == '__main__':
    unittest.main()
