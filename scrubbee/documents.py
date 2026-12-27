# Copyright 2026 Marco Armijo (R-Mijo)
# SPDX-License-Identifier: Apache-2.0
"""Reads PDFs, Office files, emails, web pages, scans and photos as text, on this computer only.

Ordinary Word files stay Word files (see word.py). Everything else is exported as new plain text,
so nothing hidden in the original can come along, and a reviewer sees all of what is shared.
"""
from __future__ import annotations
from codecs import BOM_UTF8, BOM_UTF16_BE, BOM_UTF16_LE
from collections import Counter
from contextlib import chdir
from datetime import datetime, time
from functools import lru_cache
from html.parser import HTMLParser
from io import BytesIO
from pathlib import Path
import posixpath
import re
import struct
from threading import RLock
import zipfile
import zlib
import xml.etree.ElementTree as ET

from . import core

MAX_FILE = 100 * 1024 * 1024  # Scans are much larger than the text in them.
MAX_EXPANDED = 500 * 1024 * 1024
MAX_PIXELS = 150_000_000
_LOCK = RLock()  # The PDF and text recognition libraries handle one document at a time.
_BLOCK = 900_000  # Characters per name scan.
_WRAPPED = 45  # A line at least this long probably continues on the next one.

# Text files that keep their own type. Any other readable text is exported as .txt.
_PLAIN = core.TEXT_SUFFIXES | {'.tsv', '.json', '.jsonl', '.xml', '.yaml', '.yml', '.ini', '.sql', '.ics', '.vcf', '.srt', '.vtt', '.tex', '.rst'}
# Files that are never plain text. One that does not start the way its type should is damaged.
_BINARY = {'.pdf', '.docx', '.docm', '.dotx', '.doc', '.xlsx', '.xlsm', '.xls', '.pptx', '.pptm', '.ppsx', '.ppt', '.odt', '.ods', '.odp', '.epub',
           '.msg', '.png', '.jpg', '.jpeg', '.tif', '.tiff', '.bmp', '.gif', '.webp', '.heic', '.heif'}
_HEIC = {b'heic', b'heix', b'heim', b'heis', b'hevc', b'hevx', b'hevm', b'hevs', b'mif1', b'msf1'}  # How such a photo starts, whatever its name.
_PDF_ADVICE = 'Open it in the program that made it, save or print it as a PDF, and add that PDF.'
_PASSWORD = 'This file is password-protected or encrypted. Open it, save a copy without the password, and add that copy.'
_IPHONE = 'Scrubbee cannot read iPhone photos saved as HEIC. Open the photo, save a copy as JPG or PNG, and add that copy.'
_DAMAGED = 'This file is damaged or is not what its name says, so Scrubbee cannot read it. ' + _PDF_ADVICE

_NOTES = {
    'text': 'Prepared as plain text. Pictures, layout and hidden file details are not in the copy.',
    'ocr': 'Text in scans and pictures was read by text recognition, which makes mistakes. Compare names and numbers with the original.',
    'unclear': 'Some scans or pictures were hard to read. Text in them may be wrong or missing.',
    'pictures': 'Pictures, charts and diagrams were removed and marked. Text found in them was kept.',
    'skipped': 'Some pictures or attachments could not be read, so they are not in the copy.',
    'hidden': 'Hidden sheets or slides are included, so you can review them.',
    'label': 'This file has a Microsoft 365 sensitivity label. Check whether you may share it. The copy does not have the label.',
    'encoding': 'This file uses an older text encoding. Check accented letters.',
}


_EQUATION = re.compile(r'\s*EQ\b', re.I)


class _Unreadable(ValueError):
    pass


def _missing(error):
    return ValueError(f'Reading this kind of file needs a part that is not installed ({error.name}). '
                      'Run: python -m pip install . in the Scrubbee folder. Nothing was saved.')


# Text recognition ------------------------------------------------------------

@lru_cache(maxsize=1)
def _recognizer():
    import tesserocr
    # Tesseract cannot open folders with accents in their name on Windows, but a relative path always works.
    with chdir(Path(__file__).with_name('ocr')):
        return tesserocr.PyTessBaseAPI(path='./', lang='eng')


def _recognize(image):
    api = _recognizer()
    api.SetImage(image)
    api.SetSourceResolution(300)
    text = api.GetUTF8Text().strip()
    scores = [score for word, score in zip(text.split(), api.AllWordConfidences()) if re.search(r'\w', word)]
    api.Clear()
    return text, (sum(scores) / len(scores) if scores else 0)


def _picture_text(image, notes):
    """Read a picture, turning it when it seems to be sideways or upside down."""
    from PIL import Image, ImageOps
    if image.width * image.height > MAX_PIXELS:
        raise _Unreadable('This picture is too large to read. Save a smaller copy and try again.')
    image = ImageOps.exif_transpose(image)
    if image.mode in {'RGBA', 'LA', 'PA'} or 'transparency' in image.info:
        image = image.convert('RGBA')
        image = Image.alpha_composite(Image.new('RGBA', image.size, 'white'), image)
    image = image.convert('L')
    if min(image.size) < 12 or max(image.size) < 40:
        return ''
    # Letters about 30 pixels tall are read best.
    factor = min(3, 2400 / max(image.size)) if max(image.size) < 1600 else min(1, 5000 / max(image.size))
    if not 0.99 < factor < 1.01:
        image = image.resize([max(1, round(side * factor)) for side in image.size], Image.Resampling.LANCZOS)
    image = ImageOps.expand(image, 20, 255)
    text, score = _recognize(image)
    if score < 65:
        tries = [(text, score)] + [_recognize(image.transpose(turn)) for turn in
                                   (Image.Transpose.ROTATE_90, Image.Transpose.ROTATE_180, Image.Transpose.ROTATE_270)]
        text, score = max(tries, key=lambda result: result[1] * min(len(result[0]), 200))
    if score < 65 and max(image.size) > 300:
        notes.add('unclear')
    if score < 35 or len(re.findall(r'\w', text)) < 2:
        return ''  # Only noise, as from a photo or a logo without words.
    notes.add('ocr')
    return text


def _open_image(data):
    from PIL import Image
    try:
        return Image.open(BytesIO(data))
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None


def _image(data, notes):
    from PIL import Image, ImageSequence
    image = _open_image(data)
    if image is None:
        raise _Unreadable(_DAMAGED)
    try:
        if image.format == 'TIFF':  # A fax or a scanned document can have many pages.
            pages = [_picture_text(frame.copy(), notes) for frame in ImageSequence.Iterator(image)]
        else:
            pages = [_picture_text(image, notes)]
    except (OSError, SyntaxError, Image.DecompressionBombError):
        raise _Unreadable(_DAMAGED) from None
    return _pages('Page', pages)


def _embedded_picture(data, notes):
    """The text in a picture inside a document. A picture that cannot be read must not stop the document."""
    try:
        return _image(data, notes)
    except (ValueError, ImportError):  # Text recognition is not available for every version of Python on Windows.
        notes.add('skipped')
        return ''


def _carved_pictures(blob, notes):
    """Older Office files store whole JPEG and PNG files in one block."""
    texts = [_embedded_picture(blob[match.start():], notes) for match in re.finditer(rb'\x89PNG\r\n\x1a\n|\xff\xd8\xff[\xe0\xe1\xee\xdb]', blob)]
    return _from_pictures(texts)


def _from_pictures(texts):
    return ''.join(f'\n[Text in a picture]\n{text}\n' for text in dict.fromkeys(texts) if text)


def _pages(label, pages):
    if len(pages) == 1:
        return pages[0]
    return '\n\n'.join(f'--- {label} {number} ---\n{text.strip()}' for number, text in enumerate(pages, 1))


# PDF -------------------------------------------------------------------------

def _pdf_line_ends(text):
    text = text.replace('\r\n', '\n').replace('\r', '\n')
    # PDFium marks a hyphen at the end of a line. Join the word, but keep hyphens in numbers and double names.
    text = re.sub(r'(?<=[^\W\d_])[\ufffe\x02]\n?(?=[^\W\d_A-Z])', '', text)
    return re.sub(r'[\ufffe\x02]\n?', '-', text)


def _readable(text):
    """False when a PDF stores letters in a way that only its own font understands."""
    letters = re.sub(r'\s', '', text)
    strange = sum(1 for letter in letters if letter == '\ufffd' or '\ue000' <= letter <= '\uf8ff' or letter < ' ' or '\x7f' <= letter < '\xa0')
    return len(letters) > 0 and strange <= len(letters) * 0.1


def _pdf_comments(raw, page):
    comments = []
    for index in range(raw.FPDFPage_GetAnnotCount(page)):
        annotation = raw.FPDFPage_GetAnnot(page, index)
        if not annotation:
            continue
        try:
            # Links have no text, text boxes and form fields are drawn on the page, and pop-ups repeat their parent.
            if raw.FPDFAnnot_GetSubtype(annotation) not in {raw.FPDF_ANNOT_LINK, raw.FPDF_ANNOT_FREETEXT, raw.FPDF_ANNOT_WIDGET, raw.FPDF_ANNOT_POPUP}:
                size = raw.FPDFAnnot_GetStringValue(annotation, b'Contents', None, 0)
                if size > 2:
                    buffer = (raw.FPDF_WCHAR * (size // 2))()
                    raw.FPDFAnnot_GetStringValue(annotation, b'Contents', buffer, size)
                    comments.append(bytes(buffer).decode('utf-16-le', 'replace').rstrip('\0').strip())
        finally:
            raw.FPDFPage_CloseAnnot(annotation)
    return ''.join(f'\n[Comment] {comment}' for comment in comments if comment)


def _pdf_page(document, index, seen, notes):
    import pypdfium2.raw as raw
    page = document[index]
    comments = _pdf_comments(raw, page)
    # Draw filled-in form fields and stamps onto the page, so they are read like everything else.
    if raw.FPDFPage_GetAnnotCount(page) and raw.FPDFPage_Flatten(page, raw.FLAT_PRINT) == raw.FLATTEN_SUCCESS:
        page.close()
        page = document[index]
    try:
        text = _pdf_line_ends(page.get_textpage().get_text_range())
        items = list(page.get_objects(max_depth=8))
        images = [item for item in items if item.type == raw.FPDF_PAGEOBJ_IMAGE]
        width, height = page.get_size()
        scale = min(300 / 72, 5000 / max(width, height, 1))
        if not _readable(text):
            # A scan, or drawn letters. An empty page has nothing to read.
            text = _picture_text(page.render(scale=scale).to_pil(), notes) if items else ''
        else:
            layer = any(item.type == raw.FPDF_PAGEOBJ_TEXT and raw.FPDFTextObj_GetTextRenderMode(item) == raw.FPDF_TEXTRENDERMODE_INVISIBLE
                        for item in items)
            found = []
            for image in images:
                left, bottom, right, top = image.get_bounds()
                if layer and (right - left) * (top - bottom) > width * height * 0.5:
                    continue  # A scan that already has its text behind it.
                if right - left < 30 or top - bottom < 8:
                    continue
                try:
                    # As the page shows it: a PDF can store a picture upside down or sideways.
                    picture = image.get_bitmap(render=True, scale_to_original=True).to_pil()
                except Exception:  # PDFium cannot decode every kind of picture.
                    picture = None
                if picture is None:
                    notes.add('skipped')
                    continue
                key = hash((picture.size, picture.tobytes()))
                if key not in seen:  # A logo on every page is read once.
                    seen.add(key)
                    try:
                        found.append(_picture_text(picture, notes))
                    except (ValueError, ImportError):
                        notes.add('skipped')
            text += _from_pictures(found)
        return text + comments
    finally:
        page.close()


def _pdf(data, notes):
    import logging
    import pypdfium2 as pdfium
    logging.getLogger('pypdfium2').setLevel(logging.ERROR)  # Its advice about form types is for programmers.
    try:
        document = pdfium.PdfDocument(data)
    except pdfium.PdfiumError as error:
        raise _Unreadable(_PASSWORD if 'password' in str(error).lower() or 'security' in str(error).lower() else _DAMAGED) from None
    try:
        document.init_forms()
        seen = set()
        return _pages('Page', [_pdf_page(document, index, seen, notes) for index in range(len(document))])
    except pdfium.PdfiumError:
        raise _Unreadable(_DAMAGED) from None
    finally:
        document.close()


# Office Open XML and OpenDocument --------------------------------------------

def _xml(data):
    if b'<!DOCTYPE' in data[:4096].upper() or b'<!ENTITY' in data.upper():
        raise _Unreadable('This file contains XML definitions that Scrubbee does not open. ' + _PDF_ADVICE)
    return ET.fromstring(data)


def _local(tag):
    return tag.rsplit('}', 1)[-1] if isinstance(tag, str) else ''


def _office_text(root):
    """The visible text of a Word or PowerPoint part, one line per paragraph and tabs between table cells."""
    lines, line = [], []

    def walk(node, in_cell):
        name = _local(node.tag)
        if name in {'Fallback', 'del', 'moveFrom', 'instrText', 'delText'}:
            return
        if name == 't':
            line.append(node.text or '')
        elif name in {'tab', 'ptab'} and not len(node) and not node.get('pos'):
            line.append('\t')
        elif name in {'br', 'cr'}:
            line.append('\n')
        elif name == 'noBreakHyphen':
            line.append('-')
        for child in node:
            if not _local(child.tag).endswith('Pr') or _local(child.tag) == 'sdtPr':
                walk(child, in_cell or name == 'tc')
        if name == 'p':
            line.append(' ' if in_cell else '\n')
        elif name == 'tc':
            line.append('\t')
        elif name == 'tr':
            line.append('\n')
    walk(root, False)
    lines.append(''.join(line))
    return re.sub(r'[ \t]+\n', '\n', ''.join(lines)).strip('\n')


def drawn_words(data):
    """The labels and values in a chart or diagram."""
    try:
        words = [node.text.strip() for node in _xml(data).iter() if _local(node.tag) in {'t', 'v'} and node.text and node.text.strip()]
    except (ET.ParseError, ValueError):
        return ''
    return ', '.join(dict.fromkeys(words))


class _Package:
    """A zip-based document."""

    def __init__(self, data):
        try:
            self.archive = zipfile.ZipFile(BytesIO(data))
        except zipfile.BadZipFile:
            raise _Unreadable(_DAMAGED) from None
        infos = self.archive.infolist()
        if len(infos) > 20000 or sum(info.file_size for info in infos) > MAX_EXPANDED:
            raise _Unreadable('This file is too large when opened. Split it into smaller files.')
        if any(info.flag_bits & 1 for info in infos):
            raise _Unreadable(_PASSWORD)
        self.names = {info.filename for info in infos}

    def read(self, name):
        try:
            return self.archive.read(name)
        except (KeyError, zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError):
            raise _Unreadable(_DAMAGED) from None

    def xml(self, name):
        return _xml(self.read(name))

    def matching(self, pattern):
        """Part names in number order, so slide10 comes after slide9."""
        return sorted((name for name in self.names if re.fullmatch(pattern, name, re.I)),
                      key=lambda name: [int(part) if part.isdecimal() else part for part in re.split(r'(\d+)', name)])

    def related(self, name):
        """The parts that a part uses, by ID."""
        relations = posixpath.join(posixpath.dirname(name), '_rels', posixpath.basename(name) + '.rels')
        if relations not in self.names:
            return {}
        targets = {}
        for item in self.xml(relations):
            target = item.get('Target', '')
            if item.get('TargetMode', '').lower() != 'external':
                target = target.lstrip('/') if target.startswith('/') else posixpath.normpath(posixpath.join(posixpath.dirname(name), target))
                if target in self.names:
                    targets[item.get('Id')] = target
        return targets

    def drawings(self, targets, notes):
        """The text in the pictures, charts and diagrams among these parts."""
        texts = []
        for target in dict.fromkeys(targets):
            if '/media/' in target:
                texts.append(_embedded_picture(self.read(target), notes))
            elif re.search(r'/(?:charts/chart|diagrams/data)[^/]*\.xml$', target):
                words = drawn_words(self.read(target))
                if words:
                    texts.append(words)
        return _from_pictures(texts).replace('[Text in a picture]', '[Text in a picture or chart]')


def _word_as_text(package, notes):
    main = package.matching(r'word/document\d*\.xml')[:1]
    texts = []
    for pattern, label in ((r'word/header\d*\.xml', 'Header'), (None, ''), (r'word/footnotes\d*\.xml', 'Footnotes'),
                           (r'word/endnotes\d*\.xml', 'Endnotes'), (r'word/comments\d*\.xml', 'Comments'), (r'word/footer\d*\.xml', 'Footer')):
        for name in package.matching(pattern) if pattern else main:
            text = _office_text(package.xml(name)) + package.drawings(package.related(name).values(), notes)
            if text.strip() and text not in texts:
                texts.append(f'[{label}]\n{text}' if label else text)
    return '\n\n'.join(texts)


def word_text(data):
    """The text of a prepared Word file, for the review box and for pasting.

    It must hold every word that is in the file, or the reviewer approves words they never saw.
    """
    package = _Package(data)
    text = _word_as_text(package, set())
    more = [words for name in package.matching(r'word/[^/]+\.xml') for words in _drawn_by_word(package.xml(name)) if words not in text]
    if more:
        text += '\n\n[Also in this file: watermarks, list labels, equations or older versions of a drawing]\n' + '\n'.join(dict.fromkeys(more))
    return _tidy(text)


def _drawn_by_word(root):
    """Words that Word draws from settings instead of text: watermarks, list labels such as "Exhibit 1", and EQ fields.

    Also the copy of a drawing that is kept for older programs, which can say something else.
    """
    for node in root.iter():
        name = _local(node.tag)
        if name == 'Fallback':
            yield from filter(str.strip, '\n'.join(map(_office_text, node)).split('\n'))
        for key, value in node.attrib.items():
            if (name, _local(key)) in {('textpath', 'string'), ('lvlText', 'val')} or name == 'fldSimple' and _local(key) == 'instr' and _EQUATION.match(value):
                words = _EQUATION.sub('', re.sub(r'%\d', '', value) if name == 'lvlText' else value).strip()
                if len(re.findall(r'[^\W_]', words)) > 1:  # Not a bullet, which can be the letter "o".
                    yield words
    codes = ''.join('\0' if _local(node.tag) == 'fldChar' else node.text or '' for node in root.iter() if _local(node.tag) in {'fldChar', 'instrText'})
    yield from (_EQUATION.sub('', code).strip() for code in codes.split('\0') if _EQUATION.match(code))


def _slides(package, notes):
    order = package.related('ppt/presentation.xml')
    listed = [next((value for key, value in node.attrib.items() if key.endswith('/relationships}id')), '')
              for node in package.xml('ppt/presentation.xml').iter() if _local(node.tag) == 'sldId']
    pages = []
    for name in [order[key] for key in listed if key in order] or package.matching(r'ppt/slides/slide\d+\.xml'):
        root, related = package.xml(name), package.related(name)
        if root.get('show') == '0':
            notes.add('hidden')
        text = _office_text(root) + package.drawings(related.values(), notes)
        for target in related.values():
            if '/notesslides/' in target.lower():
                text += '\n[Speaker notes]\n' + _office_text(package.xml(target))
            elif '/comments/' in target.lower():
                text += '\n[Comments]\n' + '\n'.join(node.text or '' for node in package.xml(target).iter() if _local(node.tag) in {'text', 't'})
        pages.append(text)
    return _pages('Slide', pages)


def _shown_number(value, form):
    """Numbers such as 123456789 shown as 123-45-6789 must be exported the way a reader sees them."""
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e15:
        value = int(value)
    form = re.sub(r'\\(.)|"([^"]*)"|_.|\*.', lambda match: match.group(1) or match.group(2) or '', form or '')
    if type(value) is not int or value < 0:
        return str(value)
    sections = form.split(';')
    limit = re.match(r'\[<=(\d+)\]', sections[0])
    form = sections[1] if limit and len(sections) > 1 and value > int(limit.group(1)) else sections[0]
    form = re.sub(r'\[[^\]]*\]', '', form).strip()
    if not re.fullmatch(r'[0#() +\-./]*', form) or '.' in form and form.count('.') < 2 or not re.search(r'[0#][^0#]+[0#]|^0{2,}$', form):
        return str(value)
    digits, shown = list(str(value).rjust(form.count('0'), '0')), []
    for mark in reversed(form):
        if mark in '0#':
            if digits:
                shown.append(digits.pop())
        elif digits or mark in '(+':
            shown.append(mark)
    return ''.join(digits) + ''.join(reversed(shown))


def _cell(value, form=''):
    if value is None:
        return ''
    if isinstance(value, datetime) and value.time() == time():
        value = value.date()
    text = _shown_number(value, form) if type(value) in {int, float} else str(value)
    return re.sub(r'\s*[\r\n\t]+\s*', ' ', text).strip()


def _table(rows):
    lines = ['\t'.join(row).rstrip() for row in rows]
    return re.sub(r'\n{3,}', '\n\n', '\n'.join(lines)).strip('\n')


def _workbook(data, package, notes):
    from openpyxl import load_workbook
    try:
        values, formulas = (load_workbook(BytesIO(data), read_only=True, data_only=only, keep_links=False) for only in (True, False))
        pages = []
        for sheet, source in zip(values.worksheets, formulas.worksheets):
            for each in (sheet, source):
                each.reset_dimensions()  # Some programs store the wrong size here.
            if sheet.sheet_state != 'visible':
                notes.add('hidden')
            # A formula that was never calculated has no value, so show the formula.
            rows = ([_cell(cell.value if cell.value is not None else other.value, getattr(cell, 'number_format', ''))
                     for cell, other in zip(row, others)] for row, others in zip(sheet.iter_rows(), source.iter_rows()))
            pages.append(f'--- Sheet: {sheet.title} ---\n{_table(rows)}')
    except (KeyError, IndexError, TypeError, AttributeError, zipfile.BadZipFile, ET.ParseError):
        raise _Unreadable(_DAMAGED) from None
    boxes = [_office_text(package.xml(name)) for name in package.matching(r'xl/drawings/drawing\d+\.xml')]
    comments = [''.join(node.text or '' for node in item.iter() if _local(node.tag) == 't')
                for name in package.matching(r'xl/(?:comments|threadedComments/threadedComment)\d+\.xml')
                for item in package.xml(name).iter() if _local(item.tag) == 'comment']
    return '\n\n'.join([*pages, *(box for box in boxes if box.strip()), *(f'[Comment] {comment}' for comment in comments if comment.strip())]
                       ) + package.drawings(package.matching(r'xl/(?:media/.+|charts/chart\d+\.xml|diagrams/data\d+\.xml)'), notes)


def _open_document(package, notes):
    if b'encryption-data' in (package.read('META-INF/manifest.xml') if 'META-INF/manifest.xml' in package.names else b''):
        raise _Unreadable(_PASSWORD)
    pieces = []

    def repeated(node, kind):
        count = next((value for key, value in node.attrib.items() if _local(key) == kind), '1')
        return min(int(count), 1000) if count.isdecimal() else 1

    def walk(node, in_cell):
        name = _local(node.tag)
        if name in {'tracked-changes', 'script', 'font-face-decls', 'automatic-styles', 'forms'}:
            return
        start = len(pieces)
        if node.text and name in {'p', 'h', 'span', 'a', 'ruby-base', 'title', 'desc'} or node.text and node.text.strip():
            pieces.append(node.text)
        if name == 's':
            pieces.append(' ' * repeated(node, 'c'))
        elif name == 'tab':
            pieces.append('\t')
        elif name == 'line-break':
            pieces.append('\n')
        elif name == 'table' and node.tag.startswith('{urn:oasis:names:tc:opendocument:xmlns:table'):
            title = next((value for key, value in node.attrib.items() if _local(key) == 'name'), '')
            pieces.append(f'\n--- Table: {title} ---\n')
        elif name == 'page':
            pieces.append('\n--- Slide ---\n')
        for child in node:
            walk(child, in_cell or name in {'table-cell', 'covered-table-cell'})
            if child.tail and name in {'p', 'h', 'span', 'a', 'ruby-base'}:
                pieces.append(child.tail)
        if name in {'p', 'h'}:
            pieces.append(' ' if in_cell else '\n')
        elif name in {'table-cell', 'covered-table-cell'}:
            text = re.sub(r'\s*[\n\t]+\s*', ' ', ''.join(pieces[start:])).strip()
            count = repeated(node, 'number-columns-repeated')
            pieces[start:] = [(text + '\t') * (count if text else min(count, 50))]
        elif name == 'table-row':
            text = ''.join(pieces[start:]).rstrip()
            pieces[start:] = [(text + '\n') * (repeated(node, 'number-rows-repeated') if text else 1)]

    for part in ('content.xml', 'styles.xml'):  # Headers and footers are stored with the styles.
        if part in package.names:
            root = package.xml(part)
            if part == 'content.xml':
                walk(root, False)
                if not any(_local(node.tag) == 'text' and node.tag.startswith('{urn:oasis:names:tc:opendocument:xmlns:office') for node in root.iter()):
                    break  # In slides and spreadsheets these are only sample text.
            else:
                walk(next((node for node in root if _local(node.tag) == 'master-styles'), ET.Element('none')), False)
    pictures = [_embedded_picture(package.read(name), notes) for name in package.matching(r'Pictures/.+')]
    return re.sub(r'\n{3,}', '\n\n', ''.join(pieces)).strip('\n') + _from_pictures(pictures)


def _book(package, notes):
    container = package.xml('META-INF/container.xml')
    name = next((node.get('full-path') for node in container.iter() if _local(node.tag) == 'rootfile'), '')
    root = package.xml(name)
    items = {node.get('id'): posixpath.normpath(posixpath.join(posixpath.dirname(name), node.get('href', '')))
             for node in root.iter() if _local(node.tag) == 'item'}
    chapters = [items.get(node.get('idref'), '') for node in root.iter() if _local(node.tag) == 'itemref']
    return '\n\n'.join(_html(read_text(package.read(chapter))[0]) for chapter in chapters if chapter in package.names)


def _zipped(data, notes):
    package = _Package(data)
    if any(name.lower().startswith('docmetadata/') for name in package.names):
        notes.add('label')
    if package.matching(r'word/document\d*\.xml'):
        return _word_as_text(package, notes)
    if 'xl/workbook.xml' in package.names:
        return _workbook(data, package, notes)
    if 'ppt/presentation.xml' in package.names:
        return _slides(package, notes)
    if 'content.xml' in package.names:
        return _open_document(package, notes)
    if 'META-INF/container.xml' in package.names:
        return _book(package, notes)
    if 'xl/workbook.bin' in package.names:
        raise _Unreadable('Open this file in Excel, save it as a normal .xlsx workbook, and add that copy.')
    if any(name.startswith('Index') for name in package.names):
        raise _Unreadable('This is a Pages, Numbers or Keynote file. Open it there, choose File > Export To > PDF, and add that PDF.')
    raise _Unreadable('This is a zip file or a type that Scrubbee cannot read. Extract a zip file and add the documents one at a time. '
                      'For other types: ' + _PDF_ADVICE)


# Older Office files and Outlook messages -------------------------------------

def _old_word(container, notes):
    main = container.openstream('WordDocument').read()
    version, flags = struct.unpack_from('<H', main, 2)[0], struct.unpack_from('<H', main, 10)[0]
    if flags & 0x0100:
        raise _Unreadable(_PASSWORD)
    if version < 0x00C1:
        raise _Unreadable('This file is from Word 95 or earlier. Open it in Word, save it as .docx, and add that copy.')
    table = container.openstream('1Table' if flags & 0x0200 else '0Table').read()
    position, size = struct.unpack_from('<II', main, 0x01A2)
    pieces, end = table[position:position + size], 0
    while pieces[end] == 1:  # Formatting that comes before the list of text pieces.
        end += 3 + struct.unpack_from('<H', pieces, end + 1)[0]
    length = struct.unpack_from('<I', pieces, end + 1)[0]
    pieces = pieces[end + 5:end + 5 + length]
    count = (length - 4) // 12
    places = struct.unpack_from(f'<{count + 1}I', pieces)
    text = []
    for number in range(count):
        start = struct.unpack_from('<I', pieces, 4 * (count + 1) + 8 * number + 2)[0]
        letters = places[number + 1] - places[number]
        if start & 0x40000000:
            start = (start & 0x3FFFFFFF) // 2
            text.append(main[start:start + letters].decode('cp1252', 'replace'))
        else:
            text.append(main[start:start + 2 * letters].decode('utf-16-le', 'replace'))
    text = ''.join(text)
    # Fields are stored as code and result. Keep only what a reader sees.
    while True:
        text, changed = re.subn('\x13[^\x13\x14\x15]*(?:\x14([^\x13\x15]*))?\x15', lambda match: match.group(1) or '', text)
        if not changed:
            break
    text = text.replace('\x07\x07', '\n').replace('\x07', '\t').replace('\x1e', '-').replace('\x1f', '').replace('\x0b', '\n').replace('\x0c', '\n\n')
    pictures = [container.openstream(name).read() for name in ('Data', 'WordDocument') if container.exists(name)]
    return text.replace('\r', '\n') + _carved_pictures(b''.join(pictures), notes)


def _old_workbook(data, notes):
    import xlrd
    try:
        book = xlrd.open_workbook(file_contents=data, formatting_info=True, logfile=_Silent())
    except xlrd.XLRDError as error:
        raise _Unreadable(_PASSWORD if 'encrypted' in str(error).lower() else _DAMAGED) from None

    def shown(sheet, row, column):
        cell = sheet.cell(row, column)
        if cell.ctype == xlrd.XL_CELL_DATE:
            try:
                return _cell(xlrd.xldate_as_datetime(cell.value, book.datemode))
            except (ValueError, OverflowError):
                return _cell(cell.value)
        if cell.ctype == xlrd.XL_CELL_BOOLEAN:
            return str(bool(cell.value))
        if cell.ctype == xlrd.XL_CELL_ERROR:
            return xlrd.error_text_from_code.get(cell.value, '')
        form = book.format_map.get(book.xf_list[cell.xf_index].format_key) if cell.xf_index is not None else None
        return _cell(cell.value, form.format_str if form else '')
    pages = []
    for sheet in book.sheets():
        if sheet.visibility:
            notes.add('hidden')
        pages.append(f'--- Sheet: {sheet.name} ---\n' + _table([shown(sheet, row, column) for column in range(sheet.row_len(row))]
                                                               for row in range(sheet.nrows)))
        pages.extend(f'[Comment] {note.text}' for note in sheet.cell_note_map.values() if note.text)
    return '\n\n'.join(pages)


class _Silent:
    """Libraries must not print file contents."""

    def write(self, _):
        pass

    def flush(self):
        pass


def _old_slides(container, notes):
    user = container.openstream('Current User').read() if container.exists('Current User') else b''
    if len(user) >= 16 and struct.unpack_from('<I', user, 12)[0] == 0xF3D1C4DF:
        raise _Unreadable(_PASSWORD)
    data, texts = container.openstream('PowerPoint Document').read(), []
    stack = [(0, len(data))]
    while stack:
        position, end = stack.pop()
        if position + 8 > end:
            continue
        kind, name, size = struct.unpack_from('<HHI', data, position)
        body, following = position + 8, position + 8 + size
        stack.append((following, end))
        if name == 0x0FA0:
            texts.append(data[body:following].decode('utf-16-le', 'replace'))
        elif name == 0x0FA8:
            texts.append(data[body:following].decode('latin-1'))
        elif kind & 0x0F == 0x0F and name not in {0x03F8, 0x0FC9}:  # Not the master slide's sample text.
            stack.append((body, min(following, end)))
    text = '\n\n'.join(text.replace('\r', '\n').replace('\x0b', '\n') for text in texts if text.strip() and text.strip() != '*')
    return text + (_carved_pictures(container.openstream('Pictures').read(), notes) if container.exists('Pictures') else '')


def _outlook(container, notes, depth):
    def text(name, folder=()):
        for kind, encoding in (('001F', 'utf-16-le'), ('001E', 'cp1252')):
            path = [*folder, f'__substg1.0_{name}{kind}']
            if container.exists(path):
                return container.openstream(path).read().decode(encoding, 'replace').rstrip('\0').strip()
        return ''
    sender = text('0C1A')
    address = text('5D01') or text('0C1F')
    lines = [f'{label}: {value}' for label, value in (('From', ' '.join(filter(None, (sender, address if address != sender else '')))), ('To', text('0E04')),
                                                      ('Cc', text('0E03')), ('Subject', text('0037'))) if value]
    body = text('1000')
    if not body and container.exists('__substg1.0_10130102'):
        body = _html(read_text(container.openstream('__substg1.0_10130102').read())[0])
    attachments = []
    for folder in sorted({entry[0] for entry in container.listdir() if entry[0].startswith('__attach_version1.0_')}):
        path = [folder, '__substg1.0_37010102']
        name = text('3707', (folder,)) or text('3704', (folder,))
        attachments.append(_attachment(name, container.openstream(path).read() if container.exists(path) else b'', notes, depth))
    return '\n'.join(lines) + '\n\n' + body + ''.join(attachments)


def _old_office(data, notes, depth):
    import olefile
    try:
        with olefile.OleFileIO(BytesIO(data)) as container:
            if container.exists('EncryptedPackage') or container.exists('\x06DataSpaces'):
                raise _Unreadable(_PASSWORD)
            if container.exists('WordDocument'):
                return _old_word(container, notes)
            if container.exists('Workbook') or container.exists('Book'):
                return _old_workbook(data, notes)
            if container.exists('PowerPoint Document'):
                return _old_slides(container, notes)
            if container.exists('__properties_version1.0'):
                return _outlook(container, notes, depth)
    except (OSError, struct.error, IndexError):
        raise _Unreadable(_DAMAGED) from None
    raise _Unreadable('Scrubbee cannot read this type of file. ' + _PDF_ADVICE)


# Email, web pages, RTF and plain text ----------------------------------------

def _attachment(name, data, notes, depth):
    title = f'\n\n--- Attachment: {name or "unnamed"} ---\n'
    if data and depth < 3:
        try:
            text = _read(name or 'attachment', data, notes, depth + 1)
            return title + (read_text(data)[0] if text is None else text)
        except (ValueError, UnicodeError):
            pass
    notes.add('skipped')
    return title + '[This attachment could not be read.]'


def _email(data, notes, depth):
    from email import message_from_bytes, policy
    message = message_from_bytes(data, policy=policy.default)
    lines = [f'{name}: {message[name]}' for name in ('From', 'To', 'Cc', 'Date', 'Subject') if message[name]]

    def content(part):
        try:
            return part.get_content()
        except (LookupError, KeyError, ValueError):
            return (part.get_payload(decode=True) or b'').decode('utf8', 'replace')
    plain, page = message.get_body(('plain',)), message.get_body(('html',))
    text = content(plain) if plain else ''
    if not text.strip() and page:
        text = _html(content(page))
    attachments = []
    for part in message.walk():
        if part in (plain, page) or part.is_multipart() and part.get_content_type() != 'message/rfc822':
            continue
        if part.get_content_type() == 'message/rfc822':
            attachments.append(_attachment(part.get_filename() or 'message.eml', part.get_payload(0).as_bytes(), notes, depth))
        elif part.get_filename() or part.get_content_maintype() == 'image':
            attachments.append(_attachment(part.get_filename(), part.get_payload(decode=True), notes, depth))
    return '\n'.join(lines) + '\n\n' + text + ''.join(attachments)


class _Page(HTMLParser):
    BLOCKS = {'p', 'div', 'br', 'li', 'tr', 'table', 'ul', 'ol', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'section', 'article', 'header',
              'footer', 'blockquote', 'pre', 'title', 'dt', 'dd', 'hr', 'option', 'figcaption', 'address'}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.pieces, self.skipping, self.cells = [], None, 0

    def handle_starttag(self, tag, attributes):
        if tag in {'script', 'style', 'template'} and not self.skipping:
            self.skipping = tag
        elif tag in {'td', 'th'}:
            self.cells += 1
        elif tag in self.BLOCKS and tag != 'tr':
            self.pieces.append(' ' if self.cells and tag != 'table' else '\n')
        elif tag == 'input':  # What a saved form shows in its boxes.
            attributes = dict(attributes)
            if attributes.get('type', 'text').lower() not in {'hidden', 'password', 'checkbox', 'radio'}:
                self.pieces.append(' ' + (attributes.get('value') or '') + ' ')

    def handle_endtag(self, tag):
        if tag == self.skipping:
            self.skipping = None
        elif tag in {'td', 'th'}:
            self.cells = max(0, self.cells - 1)
            self.pieces.append('\t')
        elif tag in self.BLOCKS:
            self.pieces.append(' ' if self.cells and tag not in {'table', 'tr'} else '\n')

    def handle_data(self, data):
        if not self.skipping:
            self.pieces.append(re.sub(r'\s+', ' ', data))


def _html(text):
    page = _Page()
    page.feed(text)
    page.close()
    return re.sub(r'\n{3,}', '\n\n', re.sub(r'[ \t]*\n[ ]*', '\n', ''.join(page.pieces))).strip()


def _rtf(data):
    from striprtf.striprtf import rtf_to_text
    text = rtf_to_text(data.decode('latin-1'), errors='ignore')
    return re.sub(r'(?m)^.*\|$', lambda row: row.group()[:-1].replace('|', '\t'), text)  # Table rows.


def read_text(data):
    """Decode a text file. Return the text, and whether the encoding had to be guessed."""
    if data.startswith((BOM_UTF16_LE, BOM_UTF16_BE)):
        try:
            return data.decode('utf-16'), False
        except UnicodeDecodeError:
            pass
    try:
        return data.decode('utf8'), False
    except UnicodeDecodeError:
        # Older Windows programs. Their files are mostly plain letters; other files are not text at all.
        sample = data[:100_000]
        if b'\0' not in data and sum(byte in b'\t\r\n' or 32 <= byte < 127 for byte in sample) >= len(sample) * 0.6:
            return data.decode('cp1252', 'replace'), True
    raise _Unreadable('Scrubbee cannot read this type of file. ' + _PDF_ADVICE)


# Putting it together ---------------------------------------------------------

def _is_email(suffix, data):
    return suffix in {'.eml', '.mht', '.mhtml'} or bool(re.match(rb'(?:(?:received|return-path|delivered-to|mime-version|message-id|x-[\w-]+):)', data, re.I))


def _is_page(suffix, data):
    return suffix in {'.html', '.htm', '.xhtml'} or data[:200].lstrip(BOM_UTF8 + b' \r\n\t').lower().startswith((b'<!doctype html', b'<html'))


def _extract(name, data, notes, depth):
    """Decide by content, because names are often wrong. Return None for plain text."""
    suffix = Path(name).suffix.lower()
    if b'%PDF-' in data[:1024]:
        return _pdf(data, notes)
    if data.startswith(b'PK\x03\x04'):
        return _zipped(data, notes)
    if data.startswith(b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'):
        return _old_office(data, notes, depth)
    if data.startswith(b'{\\rtf'):
        return _rtf(data)
    if _is_email(suffix, data):
        return _email(data, notes, depth)
    if _is_page(suffix, data):
        return _html(read_text(data)[0])
    if suffix not in _PLAIN and _open_image(data) is not None:
        return _image(data, notes)
    if suffix in {'.heic', '.heif'} or data[4:8] == b'ftyp' and data[8:12] in _HEIC:
        raise _Unreadable(_IPHONE)
    if suffix in _BINARY:
        raise _Unreadable(_DAMAGED)
    return None


def _tidy(text):
    text = text.replace('\r\n', '\n').replace('\r', '\n')
    return re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffe\uffff]|[\ud800-\udfff]', '', text).strip() + '\n'


def _read(name, data, notes, depth=0):
    """The text of a document, or None for a plain text file."""
    if len(data) > MAX_FILE:
        raise ValueError('File exceeds the 100 MB limit')
    with _LOCK:
        try:
            text = _extract(name, data, notes, depth)
        except ImportError as error:
            raise _missing(error) from None
        except ET.ParseError:
            raise _Unreadable(_DAMAGED) from None
        except RecursionError:
            raise _Unreadable('This file is nested too deeply to read. ' + _PDF_ADVICE) from None
    return None if text is None else _tidy(text)


def _wrapped_lines(text):
    """The same text with long lines joined to the next, so a name or number split by a line end is found."""
    return re.sub(r'(?<=[^\n\t]{%d})\n(?=(?:[^\W_]|\()[^\t\n]*(?:\n|\Z))' % _WRAPPED, ' ', text)


def _blocks(text):
    start = 0
    while len(text) - start > _BLOCK:
        end = text.rfind('\n', start, start + _BLOCK) + 1 or start + _BLOCK
        yield text[start:end]
        start = end
    yield text[start:]


def scrub_extracted(text, custom_terms=None, auto_names=False, vault=None, **settings):
    """Like core.scrub_text, but also finds what a line end splits."""
    if len(text.encode('utf8')) > core.MAX_BYTES:
        raise ValueError('This document has more than 20 MB of text. Split it into smaller files.')
    finder, vault = core.Finder(custom_terms, auto_names, **settings), vault or core.ScrubVault()
    blocks = list(_blocks(text))
    found = finder.find(blocks + [_wrapped_lines(block) for block in blocks])
    pieces, counts = [], Counter()
    for block, spans, joined in zip(blocks, found, found[len(blocks):]):
        merged = []
        for start, end, category in sorted([*spans, *joined], key=lambda span: (span[0], -span[1])):
            if merged and start < merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], end)
            else:
                merged.append([start, end, category])
        cursor = 0
        for start, end, category in merged:
            pieces += block[cursor:start], vault.token(category, block[start:end])
            counts[category] += 1
            cursor = end
        pieces.append(block[cursor:])
    return ''.join(pieces), {'redactions_count': sum(counts.values()), 'counts_by_type': dict(counts)}, vault


def _delimiter(text):
    """What separates the columns of a CSV file."""
    return max(',;\t|', key=text.split('\n', 1)[0].count)


def scrub_document(name, data, *, custom_terms=None, auto_names=False, vault=None, **settings):
    """Prepare any file that is not an ordinary Word file. Return (output, report, vault, suffix)."""
    notes, suffix = set(), Path(name).suffix.lower()
    text = _read(name, data, notes)
    if text is None:
        # Excel uses this marker to recognize UTF-8, so keep it when it is there.
        marker = BOM_UTF8 if data.startswith(BOM_UTF8) else b''
        text, guessed = read_text(data[len(marker):])
        if '\0' in text:
            raise ValueError('Binary data is not a supported text file')
        if guessed:
            notes.add('encoding')
            marker = BOM_UTF8 if suffix == '.csv' else b''
        report = core.scrub_text(text, vault, custom_terms, auto_names=auto_names, delimiter=_delimiter(text) if suffix == '.csv' else None, **settings)
        output, vault = marker + report.scrubbed_text.encode('utf8'), report.vault
        summary = {'redactions_count': report.redactions_count, 'counts_by_type': report.counts_by_type}
        suffix = suffix if suffix in _PLAIN else '.txt'
    else:
        if not re.search(r'\w', text):
            raise ValueError('Scrubbee found no readable text in this file. If it is a scan or photo, try a sharper one. Nothing was saved.')
        notes.add('text')
        prepared, summary, vault = scrub_extracted(text, custom_terms, auto_names, vault, **settings)
        output, suffix = prepared.encode('utf8'), '.txt'
    return output, dict(summary, notes=[note for key, note in _NOTES.items() if key in notes]), vault, suffix


def prepare(name, data, *, custom_terms=None, auto_names=False, vault=None, **settings):
    """Prepare any supported file. Return (output, report, vault, suffix); suffix is the type of the output.

    With a vault, details it already knows get the same placeholders again.
    """
    core.Finder(custom_terms, auto_names, **settings)  # Report wrong settings before reading anything.
    if Path(name).suffix.lower() == '.docx' and data.startswith(b'PK'):
        from .word import scrub_docx_bytes
        notes = set()

        def read_picture(part, content):
            with _LOCK:
                return drawn_words(content) if part.endswith('.xml') else _embedded_picture(content, notes)
        try:
            output, report, used = scrub_docx_bytes(data, vault and core.ScrubVault.from_dict(vault.to_dict()), custom_terms, auto_names=auto_names,
                                                     read_picture=read_picture, **settings)
            notes.update(report.pop('pictures'))
            report['notes'] = [*report['notes'], *(note for key, note in _NOTES.items() if key in notes)]
            return output, report, used, '.docx'
        except ImportError as error:
            raise _missing(error) from None
        except ValueError:
            pass  # Word features that cannot be cleaned in place. The text can still be prepared.
    return scrub_document(name, data, custom_terms=custom_terms, auto_names=auto_names, vault=vault, **settings)
