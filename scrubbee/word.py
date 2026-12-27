# Copyright 2026 Marco Armijo (R-Mijo)
# SPDX-License-Identifier: Apache-2.0
"""Word (.docx) cleaning.

Details a reviewer can see are replaced with placeholders. Content a reviewer cannot see
is removed or made visible, and the names of bookmarks, styles and shapes become numbers.
The finished file is then searched again, and refused if a known detail is still inside it.
"""
from __future__ import annotations
from collections import Counter
from copy import copy
from dataclasses import dataclass, field
from functools import wraps
from io import BytesIO
import posixpath
import re
from threading import RLock
import zipfile
import zlib
import xml.etree.ElementTree as ET

from . import core

_XML_LOCK = RLock()
_XML_SPACE = '{http://www.w3.org/XML/1998/namespace}space'
_COMPATIBILITY = '{http://schemas.openxmlformats.org/markup-compatibility/'
_WORD = re.compile(r'\w+')

# Parts that only hold hidden data. They are left out of the export.
_DROPPED = re.compile(r'docProps/(?:custom\.xml|thumbnail\.[^/]+)|customXml/.+|word/(?:glossary|documenttasks)/.+|'
                      r'word/(?:people|commentsExtended|commentsIds|commentsExtensible|intelligence2?|recipientData)\.xml', re.I)
# Word for the web adds numbers to these names, as in document2.xml.
_SUPPORTED = re.compile(r'\[Content_Types\]\.xml|_rels/\.rels|docProps/(?:core|app)\.xml|'
                        r'word/(?:document|styles|stylesWithEffects|numbering|settings|webSettings|fontTable|'
                        r'footnotes|endnotes|comments|header|footer)\d*\.xml|'
                        r'word/theme/theme\d+\.xml|word/_rels/[^/]+\.rels')
# External links that can be removed without losing anything a reader sees.
_LINKS = ('/hyperlink', '/attachedTemplate', '/mailMergeSource', '/mailMergeHeaderSource', '/transform')
# Parts that hold pictures, charts and diagrams. They can be left out when a marker takes their place.
_PICTURES = re.compile(r'word/(?:media|embeddings|charts|diagrams|drawings|ink|fonts|theme/_rels)/.+|docMetadata/.+', re.I)
_DRAWN = {'drawing', 'pict', 'object'}
_LINKED = ('/image', '/oleObject')
# The vocabularies Word understands. It shows nothing from any other, so that is removed.
_FORMATS = ('http://schemas.openxmlformats.org/', 'http://schemas.microsoft.com/', 'http://purl.oclc.org/ooxml/',
            'urn:schemas-microsoft-com:', 'http://www.w3.org/')

# Hidden elements, removed whether or not they match anything.
_REMOVED = {
    # Data that only software reads, including the scrambled password of a protected file.
    'dataBinding', 'docVars', 'mailMerge', 'rsids', 'attachedTemplate', 'attachedSchema', 'saveThroughXslt',
    'schemaLibrary', 'smartTagType', 'docId', 'fldData', 'smartTagPr', 'customXmlPr', 'numberingChange',
    'documentProtection', 'writeProtection', 'frameset',
    # Labels, help text and unselected choices of forms and content controls.
    'alias', 'tag', 'placeholder', 'listItem', 'sectionTitle', 'dateFormat', 'docPartCategory', 'helpText',
    'statusText', 'entryMacro', 'exitMacro',
    # Other names and descriptions, links on shapes, details of a requested signature.
    'aliases', 'captions', 'tblCaption', 'tblDescription', 'hlinkClick', 'hlinkHover', 'hlinkMouseOver', 'signatureline',
    # The mark that keeps the text below a heading folded away.
    'collapsed',
}
_REMOVED_INSIDE = {('name', 'abstractNum'), ('name', 'ffData'), ('extLst', 'theme')}
_REMOVED_ATTRIBUTES = {'date', 'dateUtc', 'fullDate', 'tooltip', 'docLocation', 'tgtFrame', 'target', 'href', 'ed',
                       'lastValue', 'alt', 'title', 'descr', 'bmk', 'class', 'src', 'gfxdata', 'equationxml', 'fieldCodes'}
_UNWRAPPED = {'smartTag', 'customXml'}
_THEME_NAMES = {'theme', 'clrScheme', 'fontScheme', 'fmtScheme', 'custClr'}

# Fields that are safe to keep. Every other field becomes the plain text it shows.
_KEPT_FIELDS = {'=', 'PAGE', 'NUMPAGES', 'SECTION', 'SECTIONPAGES', 'DATE', 'TIME', 'SEQ', 'TOC', 'REF', 'PAGEREF',
                'NOTEREF', 'STYLEREF', 'FORMCHECKBOX', 'SYMBOL', 'LISTNUM', 'AUTONUM', 'AUTONUMLGL', 'AUTONUMOUT', 'EQ'}
_CODES = {'instrText', 'delInstrText'}
_TEXT = {'t', 'delText'}
_BREAKS = {'tab': '\t', 'ptab': '\t', 'br': '\n', 'cr': '\n', 'noBreakHyphen': '-', 'sym': '\ufffc'}
_MEASURES = {'align', 'posOffset', 'pctWidth', 'pctHeight', 'pctPosHOffset', 'pctPosVOffset'}

# Names that Word makes up by itself.
_AUTOMATIC_BOOKMARK = re.compile(r'_(?:Toc|Ref|Hlk|Hlt|GoBack)\d*|_top|move\d+')
_AUTOMATIC_SHAPE = re.compile(r'_x0000_[a-z]+\d+|PowerPlusWaterMarkObject\d*')
_AUTOMATIC_VALUE = re.compile(r'-?\d{1,9}|[0-9A-Fa-f]{8}|\{[0-9A-Fa-f-]{36}\}')
_BOOKMARKS = {'bookmarkStart', 'moveFromRangeStart', 'moveToRangeStart'}
_STYLE_USES = {'basedOn', 'next', 'link', 'styleLink', 'numStyleLink', 'pStyle', 'rStyle', 'tblStyle',
               'clickAndTypeStyle', 'defaultTableStyle'}
# The words that Word's own style names are made of. A style with any other word was named by somebody.
_STYLE_WORDS = set('''
    accent acronym address annotation authorities balloon bibliography block body book bottom bullet caption char cite
    classic closing code colorful columns contemporary continue d dark date default definition document e effects elegant
    emphasis endnote envelope figures first followed font footer footnote form grid hashtag header heading html hyperlink
    indent index intense keyboard light line link list macro mail map medium mention message no normal note number of
    outline page paragraph placeholder plain preformatted professional quote reference return revision salutation sample
    shading signature simple smart spacing strong subject subtitle subtle table text theme title toa toc top typewriter
    unresolved variable web'''.split())
# Words in the names of everyday fonts that are also names of people or companies.
_FONT_WORDS = set('''
    arial aptos antiqua bell black bodoni book bookman bradley britannic calibri californian calisto cambria candara
    centaur century comic cooper corbel consolas constantia courier david elephant felix footlight forte franklin
    garamond georgia gill gothic goudy hand harlow harrington helvetica high impact informal light lucida microsoft
    miriam modern narrow open palatino papyrus perpetua poor richard rockwell roman sans script segoe serif stencil
    symbol tahoma tempus text times tower trebuchet verdana vladimir'''.split())
_FONTS = {('rFonts', 'ascii'), ('rFonts', 'hAnsi'), ('rFonts', 'eastAsia'), ('rFonts', 'cs'), ('font', 'name'),
          ('altName', 'val'), ('mathFont', 'val')}


def _local(name):
    return name.rsplit('}', 1)[-1]


def _known_format(name):
    return name.startswith('{') and name[1:].startswith(_FORMATS)


def _get(node, name):
    return next((value for key, value in node.attrib.items() if _local(key) == name), None)


def _set(node, name, value):
    for key in node.attrib:
        if _local(key) == name:
            node.attrib[key] = value


def _sibling_tag(node, name):
    return node.tag[:len(node.tag) - len(_local(node.tag))] + name


# Reading and writing ---------------------------------------------------------

def _serialized_xml(function):
    @wraps(function)
    def wrapper(*args, **kwargs):
        # ElementTree's namespace registry is global; serialize our DOCX work.
        with _XML_LOCK:
            return function(*args, **kwargs)
    return wrapper


def _parse_xml(data):
    try:
        data.decode('utf-8-sig', errors='strict')
    except UnicodeDecodeError:
        raise ValueError('This Word file stores its text in an unsupported encoding. Save a new copy from Word and try again.') from None
    if b'<!DOCTYPE' in data.upper() or b'<!ENTITY' in data.upper():
        raise ValueError('DTD/entity XML is unsupported')
    try:
        parser = ET.iterparse(BytesIO(data), events=['start-ns'])
        namespaces = dict((prefix or '', uri) for _, (prefix, uri) in parser)
        return parser.root, namespaces
    except ET.ParseError:
        raise ValueError('This Word file is damaged and cannot be read. Open it in Word, save a new copy and try again.') from None


def _serialize(root, namespaces):
    # Some programs only open a file whose parts keep their original prefixes. A named prefix
    # wins over a default namespace, because attributes need one.
    for prefix, uri in sorted(namespaces.items()):
        if not re.fullmatch(r'ns\d+', prefix):
            ET.register_namespace(prefix, uri)
    # Attributes such as mc:Ignorable="w14" refer to prefixes, so those must stay declared.
    needed = set()
    for node in root.iter():
        for key, value in list(node.attrib.items()):
            if key.startswith(_COMPATIBILITY):
                words = [word for word in value.split() if namespaces.get(word.split(':')[0], '').startswith(_FORMATS)]
                node.attrib[key] = ' '.join(words)
                needed.update(word.split(':')[0] for word in words)
            elif key == 'Requires':
                needed.update(value.split())
    encoded = ET.tostring(root, encoding='utf-8', xml_declaration=True)
    start = encoded[:encoded.index(b'>', encoded.index(b'?>') + 2)]
    missing = {prefix for prefix in needed & namespaces.keys() if f'xmlns:{prefix}='.encode() not in start}
    for prefix in sorted(missing):
        root.set(f'xmlns:{prefix}', namespaces[prefix])
    return ET.tostring(root, encoding='utf-8', xml_declaration=True) if missing else encoded


def _read(data, pictures=None):
    """Parse every part worth keeping. Refuse the file if any part cannot be inspected.

    With a dictionary for pictures, those parts are put there instead of being refused.
    """
    def is_picture(name):
        return pictures is not None and _PICTURES.fullmatch(name)
    if len(data) > (core.MAX_BYTES if pictures is None else 5 * core.MAX_BYTES):
        raise ValueError('Document exceeds the size limit')
    try:
        with zipfile.ZipFile(BytesIO(data)) as archive:
            infos = archive.infolist()
            names = [info.filename for info in infos]
            if len(names) != len(set(names)) or len(names) > 2000 or not any(re.fullmatch(r'word/document\d*\.xml', name) for name in names):
                raise ValueError('Not a supported Word document')
            if sum(info.file_size for info in infos if not is_picture(info.filename)) > core.MAX_BYTES:
                raise ValueError('Expanded document exceeds 20 MiB limit')
            if sum(info.file_size for info in infos) > 25 * core.MAX_BYTES:
                raise ValueError('Expanded pictures exceed the size limit')
            for info in infos:
                name = info.filename.lower()
                if info.flag_bits & 1 or name.startswith('/') or '..' in name.split('/'):
                    raise ValueError('Encrypted or unsafe archive member')
                if is_picture(info.filename):
                    pictures[info.filename] = b'' if name.endswith(('/', '.rels')) else archive.read(info)
                    continue
                if any(x in name for x in ('/media/', '/embeddings/', 'vbaproject', '_xmlsignatures/')):
                    raise ValueError('Documents with images, embedded files, macros or signatures are unsupported; use a text-only copy')
                if name.startswith('docmetadata/'):
                    raise ValueError('This Word file has a Microsoft 365 sensitivity label, so Scrubbee will not process it. '
                                     'Check whether you may share it, then use a copy without the label.')
                if not name.endswith('/') and not _DROPPED.fullmatch(info.filename) and not _SUPPORTED.fullmatch(info.filename):
                    raise ValueError(f'This Word file has content that Scrubbee cannot check ({info.filename}). '
                                     'Charts, SmartArt and embedded fonts are not supported; use a text-only copy.')
            return {name: _parse_xml(archive.read(name)) for name in names
                    if not name.endswith('/') and not _DROPPED.fullmatch(name) and not is_picture(name)}
    except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError):
        raise ValueError('This is not a readable .docx file. If it is password-protected or in the older .doc format, '
                         'open it in Word and save it as a normal .docx first.') from None


def _write(parts):
    output = BytesIO()
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, (root, namespaces) in parts.items():
            # A new entry keeps no ZIP comments or timestamps from the original.
            archive.writestr(name, _serialize(root, namespaces))
    return output.getvalue()


# Removing what a reviewer cannot see -----------------------------------------

class _Tree:
    """An element tree that can also find parents, so elements can be taken out."""

    def __init__(self, root):
        self.root = root
        self.parents = {child: parent for parent in root.iter() for child in parent}

    def remove(self, node):
        parent = self.parents.pop(node, None)
        if parent is not None:
            parent.remove(node)

    def unwrap(self, node):
        """Replace an element with its contents."""
        parent = self.parents.pop(node, None)
        if parent is not None:
            children, index = list(node), list(parent).index(node)
            parent[index:index + 1] = children
            self.parents.update((child, parent) for child in children)

    def parent_name(self, node, levels=1):
        for _ in range(levels):
            node = self.parents.get(node)
            if node is None:
                return ''
        return _local(node.tag)


@dataclass(eq=False)
class _Field:
    """One Word field: its markers (begin, separate, end), its code, and any text stuck inside the code."""
    markers: list
    inside: bool  # It is part of another field's code, so nobody can see it.
    codes: list = field(default_factory=list)
    hidden: list = field(default_factory=list)
    nested: bool = False  # Its code contains another field.

    @property
    def in_code(self):
        return len(self.markers) == 1

    @property
    def code(self):
        return ''.join(node.text or '' for node in self.codes)


def _content(root):
    """Every element in reading order, except formatting, which holds no text."""
    stack = [root]
    while stack:
        node = stack.pop()
        if not _local(node.tag).endswith('Pr'):
            yield node
            stack.extend(reversed(node))


def _fields(root):
    fields, active = [], []
    for node in _content(root):
        name = _local(node.tag)
        if name == 'fldChar':
            if _get(node, 'fldCharType') == 'begin':
                if active and active[-1].in_code:
                    active[-1].nested = True
                active.append(_Field([node], any(outer.in_code for outer in active)))
                fields.append(active[-1])
            elif active:
                active[-1].markers.append(node)
                if _get(node, 'fldCharType') == 'end':
                    active.pop()
        elif active and name in _CODES:
            active[-1].codes.append(node)
        elif active and (name in _TEXT or name in _BREAKS or name in {'fldSimple', 'drawing', 'pict', 'object'}):
            outer = next((outer for outer in active if outer.in_code), None)
            if outer:
                outer.hidden.append(node)
    if active:
        raise ValueError('This Word file has a field without an end. Copy the text into a new Word document and try again.')
    return fields


def _split_code(code):
    """Separate a field code into its keyword and the rest."""
    match = re.match(r'\s*(=|\w+)?', code)
    return (match.group(1) or '').upper(), code[match.end():]


def _drawn_text(kind, rest, begin):
    """The text Word draws for a field that stores no result, or None."""
    if kind in {'MACROBUTTON', 'GOTOBUTTON'}:
        return re.sub(r'^\s*\S+', '', rest).strip()  # The first word names a macro or a bookmark.
    if kind == 'FORMDROPDOWN':
        choices = [_get(node, 'val') or '' for node in begin.iter() if _local(node.tag) == 'listEntry']
        settings = {_local(node.tag): _get(node, 'val') for node in begin.iter()}
        number = settings.get('result') or settings.get('default') or '0'
        return choices[int(number)] if number.isdecimal() and int(number) < len(choices) else ''
    return None


def _flatten_fields(tree, keep):
    """Turn fields into the plain text they show, unless keep(keyword, rest) is true. Return the keywords changed."""
    changed, kept = set(), set()
    for item in _fields(tree.root):
        kind, rest = _split_code(item.code)
        one_reading = len({node.tag for node in item.codes}) < 2  # Not both a deleted and a current code.
        if one_reading and not (item.inside or item.nested or item.hidden) and keep(kind, rest):
            kept.update(item.codes)
            continue
        changed.add(kind)
        begin, gone = item.markers[0], item.markers + item.codes + item.hidden
        text = None if item.inside else _drawn_text(kind, rest, begin)
        if text is not None:
            deleted = any(_local(node.tag) == 'delInstrText' for node in item.codes)
            begin.clear()
            begin.tag, begin.text = _sibling_tag(begin, 'delText' if deleted else 't'), text
            begin.set(_XML_SPACE, 'preserve')
            gone = gone[1:]
        for node in gone:
            tree.remove(node)
    for node in list(tree.root.iter()):
        if _local(node.tag) == 'fldSimple':
            kind, rest = _split_code(_get(node, 'instr') or '')
            if not keep(kind, rest):
                changed.add(kind)
                tree.unwrap(node)
        elif _local(node.tag) in _CODES and node not in kept:
            tree.remove(node)  # A code outside any field is never shown.
    return changed


def _clean_relationships(name, root, parts, keep_text=False):
    """Take out links to the outside and to removed parts. Return the IDs that no longer exist, with their targets."""
    gone = {}
    base = posixpath.dirname(posixpath.dirname(name))
    kept = {part.casefold() for part in parts}
    for relation in list(root):
        kind, target = relation.get('Type', ''), relation.get('Target', '')
        if relation.get('TargetMode', '').lower() == 'external':
            if not kind.endswith(_LINKS + _LINKED if keep_text else _LINKS):
                raise ValueError('External document links are unsupported; remove linked pictures or files before export')
        elif posixpath.normpath(target.lstrip('/') if target.startswith('/') else posixpath.join(base, target)).casefold() in kept:
            continue
        else:
            target = posixpath.normpath(target.lstrip('/') if target.startswith('/') else posixpath.join(base, target))
        gone[relation.get('Id')] = target
        root.remove(relation)
    return gone


def _mark_pictures(root, gone, describe):
    """Put a marker, with any words from the picture, where each picture, chart or diagram was. Return True if there was one."""
    tree, marked = _Tree(root), False

    def targets(node):
        return [gone[value] for part in node.iter() if not _local(part.tag).startswith('hlink')
                for key, value in part.attrib.items() if '/relationships}' in key and value in gone]
    for node in list(root.iter()):
        name = _local(node.tag)
        if name in {'numPicBullet', 'lvlPicBulletId', 'embedRegular', 'embedBold', 'embedItalic', 'embedBoldItalic', 'background'}:
            tree.remove(node)  # Picture bullets, fonts and page backgrounds.
        elif name == 'blipFill' and _local(root.tag) == 'theme':
            fill = node.tag[:-len('blipFill')]
            node.clear()
            node.tag = fill + 'solidFill'
            ET.SubElement(node, fill + 'schemeClr', val='phClr')
        elif name in _DRAWN and node in tree.parents and targets(node):
            parent, marked = tree.parents[node], True
            text, index = describe(targets(node)), list(parent).index(node)
            if any(_local(part.tag) == 'txbxContent' for part in node.iter()):
                for part in list(node.iter()):  # Keep the text boxes that are grouped with a picture.
                    if _local(part.tag) in {'pic', 'graphicFrame', 'imagedata', 'blipFill', 'fill', 'OLEObject'} and targets(part):
                        tree.remove(part)
                index += 1
            else:
                tree.remove(node)
            outer, deleted = parent, False
            while outer is not None:
                deleted, outer = deleted or _local(outer.tag) in {'del', 'moveFrom'}, tree.parents.get(outer)
            for number, line in enumerate(text.split('\n')):
                if number:
                    parent.insert(index, ET.Element(_sibling_tag(node, 'br')))
                    index += 1
                words = ET.Element(_sibling_tag(node, 'delText' if deleted else 't'), {_XML_SPACE: 'preserve'})
                words.text = line
                parent.insert(index, words)
                index += 1
    return marked


def _clean_part(root, gone, shapes, notes):
    def shape(name):
        return name if _AUTOMATIC_SHAPE.fullmatch(name) else shapes.setdefault(name, f'ScrubbeeObject{len(shapes) + 1}')

    tree = _Tree(root)
    flattened = _flatten_fields(tree, lambda kind, rest: kind in _KEPT_FIELDS)
    if 'HYPERLINK' in flattened:
        notes.add('links')
    if flattened - {'HYPERLINK', ''}:
        notes.add('fields')
    for node in list(root.iter()):
        name, inside = _local(node.tag), tree.parent_name(node)
        if name in _REMOVED or (name, inside) in _REMOVED_INSIDE or not _known_format(node.tag):
            tree.remove(node)
            continue
        linked = any(key.endswith('/relationships}id') for key in node.attrib)
        if name in _UNWRAPPED or name == 'hyperlink' and (linked or not _get(node, 'anchor')):
            if name == 'hyperlink':
                notes.add('links')
            tree.unwrap(node)
            continue
        if gone.intersection(value for key, value in node.attrib.items() if '/relationships}' in key):
            raise ValueError('This Word file refers to content that Scrubbee cannot check. Copy the text into a new document and try again.')
        # Hidden text cannot be reviewed, so show it. A hidden paragraph mark holds no text.
        if (name == 'vanish' and tree.parent_name(node, 2) != 'pPr') or (name == 'hidden' and inside == 'trPr'):
            if (_get(node, 'val') or '1').lower() not in {'0', 'false', 'off'}:
                notes.add('hidden')
            tree.remove(node)
            continue
        for key, value in list(node.attrib.items()):
            attribute = _local(key)
            if (attribute in _REMOVED_ATTRIBUTES or attribute.startswith('rsid')
                    or key.startswith('{') and not _known_format(key)):
                del node.attrib[key]
            elif attribute in {'author', 'initials'}:
                node.attrib[key] = ''
            elif name in _THEME_NAMES and attribute == 'name':
                node.attrib[key] = 'Theme'
            elif name in {'docPr', 'cNvPr'} and attribute == 'name':
                node.attrib[key] = 'ScrubbeeObject'
            elif name in {'docPr', 'cNvPr'} and attribute == 'hidden':
                if node.attrib.pop(key).lower() in {'1', 'true'}:
                    notes.add('hidden')
            elif node.tag.startswith('{urn:schemas-microsoft-com:'):  # The older drawing format.
                if key == 'id' or attribute == 'spid':
                    node.attrib[key] = shape(value)
                elif value.startswith('#') and attribute in {'type', 'idref'}:
                    node.attrib[key] = '#' + shape(value[1:])
                elif attribute == 'style':
                    if re.search(r'visibility\s*:\s*hidden', value, re.I):
                        value = re.sub(r'visibility\s*:\s*hidden;?', '', value, flags=re.I)
                        notes.add('hidden')
                    node.attrib[key] = re.sub(r'#([^;]+)', lambda match: '#' + shape(match.group(1)), value)


# Replacing what a reviewer can see -------------------------------------------

@dataclass(eq=False)
class _Piece:
    """A bit of visible text: an element's text, one attribute, or a tab, break or hyphen."""
    node: ET.Element
    text: str
    parent: ET.Element | None = None
    attribute: str | None = None
    inserted: bool = False
    deleted: bool = False
    number: int = 0  # Its place in the paragraph.
    cuts: list = field(default_factory=list)

    def apply(self):
        if not self.cuts:
            return
        result, cursor = [], 0
        for start, end, token in sorted(self.cuts):
            result.extend((self.text[cursor:start], token))
            cursor = end
        text = ''.join(result) + self.text[cursor:]
        self.text, self.cuts = text, []
        if self.attribute:
            self.node.set(self.attribute, text)
            return
        if _local(self.node.tag) in _BREAKS:
            if not text:
                self.parent.remove(self.node)
                return
            self.node.attrib.clear()
            self.node.tag = _sibling_tag(self.node, 'delText' if self.deleted else 't')
        self.node.text = text
        if text != text.strip():
            self.node.set(_XML_SPACE, 'preserve')


def _paragraphs(root):
    """Return the visible text as lists of pieces, one list per paragraph, equation or label."""
    paragraphs, stack = [], [(root, None, None, False, False)]
    while stack:
        node, parent, home, inserted, deleted = stack.pop()
        name = _local(node.tag)
        if name.endswith('Pr'):
            continue  # Formatting holds no text.
        # Pronunciation guides and the two versions of a drawing are read on their own.
        if name in {'p', 'oMath', 'rt', 'Choice', 'Fallback'}:
            home = []
            paragraphs.append(home)
        inserted = inserted or name in {'ins', 'moveTo'}
        deleted = deleted or name in {'del', 'moveFrom', 'delText'}
        if name in _TEXT or name in _BREAKS:
            piece = _Piece(node, _BREAKS.get(name) or node.text or '', parent, None, inserted, deleted)
            if home is None:
                paragraphs.append([piece])
            else:
                home.append(piece)
        for key, value in node.attrib.items():
            if (name, _local(key)) in {('textpath', 'string'), ('lvlText', 'val')} or (
                    name == 'fldSimple' and _local(key) == 'instr' and _split_code(value)[0] == 'EQ'):
                paragraphs.append([_Piece(node, value, parent, key)])
        stack.extend((child, node, home, inserted, deleted) for child in reversed(node))
    # Word draws an EQ field from its code, so a reader sees what is in it.
    paragraphs.extend([_Piece(node, node.text or '') for node in item.codes]
                      for item in _fields(root) if _split_code(item.code)[0] == 'EQ')
    paragraphs = [[piece for piece in pieces if piece.text] for pieces in paragraphs]
    for pieces in paragraphs:
        for number, piece in enumerate(pieces):
            piece.number = number
    return [pieces for pieces in paragraphs if pieces]


def _views(pieces):
    """A tracked change has two readings, before and after. Each has to be checked as a whole."""
    if not any(piece.inserted or piece.deleted for piece in pieces):
        return [pieces]
    views = [[piece for piece in pieces if not piece.deleted],
             [piece for piece in pieces if not piece.inserted],
             [piece for piece in pieces if piece.inserted and piece.deleted]]
    return [view for view in views if view]


def _replace(view, start, end, category, vault):
    """Swap one detail for a placeholder, even when formatting splits it. Return how many were placed."""
    groups, position, last = [[]], 0, None
    for piece in view:
        if position >= end:
            break
        begin, stop = max(start - position, 0), min(end - position, len(piece.text))
        position += len(piece.text)
        if begin >= stop:
            continue
        # Text that was added, deleted or left alone gets its own placeholder, and so does the
        # text on each side of a change. Accepting or rejecting it then still restores correctly.
        if last and (piece.inserted, piece.deleted, piece.number) != (last.inserted, last.deleted, last.number + 1):
            groups.append([])
        last = piece
        # Skip what the other reading of a tracked change already replaced.
        for cut_start, cut_end, _ in sorted(piece.cuts):
            if begin < cut_end and cut_start < stop:
                if begin < cut_start:
                    groups[-1].append((piece, begin, cut_start))
                groups.append([])
                begin = cut_end
        if begin < stop:
            groups[-1].append((piece, begin, stop))
    placed = 0
    for group in groups:
        raw = ''.join(piece.text[begin:stop] for piece, begin, stop in group)
        if raw and (len(groups) == 1 or _WORD.search(raw)):
            token = vault.token(category, raw)
            for number, (piece, begin, stop) in enumerate(group):
                piece.cuts.append((begin, stop, '' if number else token))
            placed += not group[0][0].deleted  # Deleted text is taken out later, so nobody will see this one.
    return placed


def _labeled_paragraphs(roots, paragraphs):
    """Find the paragraphs that hold a value in a table with headings or labels. Return {number: category}."""
    from .personal import labeled_cells
    kinds = {}
    for root in roots:
        for table in root.iter():
            if _local(table.tag) != 'tbl':
                continue
            rows = [[cell for cell in row if _local(cell.tag) == 'tc'] for row in table if _local(row.tag) == 'tr']
            texts = [[''.join(node.text or '' if _local(node.tag) in _TEXT else ' ' if _local(node.tag) == 'p' else '' for node in cell.iter()).strip()
                      for cell in row] for row in rows]
            for (row, column), category in labeled_cells(texts).items():
                kinds.update((node, category) for node in rows[row][column].iter())
    return {number: kinds[pieces[0].node] for number, pieces in enumerate(paragraphs) if pieces[0].node in kinds}


def _replace_visible(roots, finder, vault):
    counts = Counter()
    paragraphs = [pieces for root in roots for pieces in _paragraphs(root)]
    views = [view for pieces in paragraphs for view in _views(pieces)]
    whole = _labeled_paragraphs(roots, views) if finder.personal else None
    for view, spans in zip(views, finder.find([''.join(piece.text for piece in view) for view in views], whole)):
        for start, end, category in spans:
            counts[category] += _replace(view, start, end, category, vault)
    for pieces in paragraphs:
        for piece in pieces:
            piece.apply()
    return counts


# Tracked changes --------------------------------------------------------------

_GONE = {'del', 'moveFrom'}
_ADDED = {'ins', 'moveTo'}
_CHANGE_MARKS = re.compile(r'(?:moveFrom|moveTo|customXml(?:Ins|Del|MoveFrom|MoveTo))Range(?:Start|End)|cellIns|cellMerge|\w+Change')
_BETWEEN_PARAGRAPHS = re.compile(r'(?:bookmark|commentRange|perm)(?:Start|End)|proofErr')


def _is_word(node):
    return node.tag.startswith('{') and node.tag[1:].split('}')[0].endswith(('/wordprocessingml/2006/main', '/wordprocessingml/main'))


def _accept_changes(root):
    """Keep only the newest version of the text, as Word's Accept All does. Return True if there were changes.

    Deleted text stays in a Word file until somebody accepts the change, and Word often does not show it.
    """
    tree, changed, joined = _Tree(root), False, []
    for node in list(root.iter()):
        name, inside = _local(node.tag), tree.parent_name(node)
        if node not in tree.parents or not _is_word(node):
            continue
        if name in _GONE | _ADDED and inside in {'rPr', 'trPr', 'ctrlPr'}:  # The change is to a whole paragraph or table row.
            owner = tree.parents.get(tree.parents[node])
            if name in _GONE and inside == 'trPr':
                tree.remove(owner)
            elif name in _GONE and inside == 'rPr' and _local(owner.tag) == 'pPr':
                joined.append(tree.parents[owner])
            tree.remove(node)
        elif name == 'cellDel':
            tree.remove(tree.parents[tree.parents[node]])
        elif name in _GONE or name in {'delText', 'delInstrText'} or _CHANGE_MARKS.fullmatch(name):
            tree.remove(node)
        elif name in _ADDED:
            tree.unwrap(node)
        else:
            continue
        changed = True
    for node in list(root.iter()):  # Word cannot open a table without rows, or a row without cells.
        for outer, inner in (('tr', {'tc', 'sdt'}), ('tbl', {'tr', 'sdt'})):
            if _local(node.tag) == outer and _is_word(node) and not any(_local(child.tag) in inner for child in node):
                tree.remove(node)
    for paragraph in joined:
        _join_next(tree, paragraph)
    if changed:
        for node in list(root.iter()):
            if _local(node.tag) == 'tc' and _is_word(node) and (not len(node) or _local(node[-1].tag) != 'p'):
                ET.SubElement(node, _sibling_tag(node, 'p'))  # Every cell must end with a paragraph.
    return changed


def _join_next(tree, paragraph):
    """The end of this paragraph was deleted, so what is left of it belongs to the next one."""
    parent = tree.parents.get(paragraph)
    if parent is None:
        return
    properties = [child for child in paragraph if _local(child.tag) == 'pPr']
    if any(_local(child.tag) == 'sectPr' for item in properties for child in item):
        return  # It also ends a section of the document.
    following = next((node for node in list(parent)[list(parent).index(paragraph) + 1:] if not _BETWEEN_PARAGRAPHS.fullmatch(_local(node.tag))), None)
    content = [child for child in paragraph if child not in properties]
    if following is not None and _local(following.tag) == 'p':
        start = 1 if len(following) and _local(following[0].tag) == 'pPr' else 0
        following[start:start] = content
        tree.parents.update((child, following) for child in content)
        tree.remove(paragraph)
    elif not content and following is not None and _local(following.tag) != 'sectPr':
        tree.remove(paragraph)


# Names, fonts and codes that a reviewer would not notice ---------------------

def _spread(label):
    """Split names that were run together: AcmeHeading1 and Acme_Heading become separate words."""
    label = re.sub('_x([0-9A-Fa-f]{4})_', lambda match: chr(int(match.group(1), 16)), label)
    return re.sub(r'(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])|(?<=[^\W\d_])(?=\d)|(?<=\d)(?=[^\W\d_])|_+', ' ', label)


def _tight(text):
    return re.sub(r'[\W_]+', '', text).casefold()


class _Details:
    """Tells whether something out of sight gives away a detail that the finder knows."""

    def __init__(self, finder):
        names = [*finder.terms, *(name for group in finder.names.values() for name in group)]
        phrases = [name for name in names if ' ' in name]
        self.finder = finder
        # Full names of two or more words never look like Word's own vocabulary. Single ones can.
        self.phrases = copy(finder)
        custom = zip(finder.terms, finder.patterns)
        self.phrases.patterns = [pattern for term, pattern in custom if ' ' in term] + core.PATTERNS
        self.phrases.names = {word: {name: pattern for name, pattern in group.items() if ' ' in name}
                              for word, group in finder.names.items()}
        self.tight_phrases = {_tight(name) for name in phrases if len(_tight(name)) > 5}
        self.tight = {_tight(name) for name in names if len(_tight(name)) > 5}
        self.words = {word.casefold() for name in phrases for word in _WORD.findall(name) if len(word) > 3}

    def whole(self, text):
        """True for a complete detail, even one written as a single word."""
        if _AUTOMATIC_VALUE.fullmatch(text):
            return False
        text = core.TOKEN_RE.sub(' ', text)
        return self.phrases.present(text) or any(name in _tight(text) for name in self.tight_phrases)

    def partly(self, label, own_words=frozenset()):
        """True for one word of a detail too, unless that word is part of Word's own vocabulary."""
        spread = _spread(label)
        rest = _WORD.sub(lambda match: '' if match.group().casefold() in own_words else match.group(), spread)
        return (self.whole(label) or self.whole(spread) or self.finder.present(rest)
                or not self.words.isdisjoint(_WORD.findall(rest.casefold())) or any(name in _tight(rest) for name in self.tight))


def _named_by_word(style):
    return all(word.isdecimal() or word in _STYLE_WORDS for word in _WORD.findall(_spread(style).casefold()))


def _number_names(roots, details):
    """Bookmark and style names are out of sight, yet often name a client or a person. Number them everywhere."""
    bookmarks, styles, titles, defined = {}, {}, {}, set()
    for root in roots:
        for node in root.iter():
            name = _local(node.tag)
            if name in _BOOKMARKS:
                old = _get(node, 'name') or ''
                if not _AUTOMATIC_BOOKMARK.fullmatch(old):
                    _set(node, 'name', bookmarks.setdefault(old.casefold(), f'Bookmark{len(bookmarks) + 1}'))
            elif name == 'style' and _get(node, 'styleId'):
                old = _get(node, 'styleId')
                label = next((child for child in node if _local(child.tag) == 'name'), node)
                title = _get(label, 'val') or old
                defined.add(old.casefold())
                if not _named_by_word(title) or details.whole(title) or details.whole(old):
                    new = styles.setdefault(old.casefold(), f'Style{len(styles) + 1}')
                    titles[title.casefold()] = new
                    _set(node, 'styleId', new)
                    _set(label, 'val', new)

    def swap(match):
        text = match.group()
        if text.startswith('"'):  # Such as "Client Heading,1,Client Table,2"
            return re.sub('[^",;]+', lambda part: titles.get(part.group().strip().casefold())
                          or bookmarks.get(part.group().strip().casefold()) or part.group(), text)
        return bookmarks.get(text.casefold()) or titles.get(text.casefold()) or text

    def update(code):
        rest = _split_code(code)[1]
        return code[:len(code) - len(rest)] + re.sub(r'"[^"]*"|(?<!\\)\b\w+', swap, rest)

    def keep(kind, rest):
        if kind in {'REF', 'PAGEREF', 'NOTEREF'}:  # A bookmark that is gone still has a name in the code.
            target = re.match(r'[\s"]*([^\s"]*)', rest).group(1)
            if not _AUTOMATIC_BOOKMARK.fullmatch(target) and target.casefold() not in bookmarks:
                return False
        return kind == 'EQ' or not details.partly(rest)

    for root in roots:
        tree = _Tree(root)
        _flatten_fields(tree, keep)
        for node in list(root.iter()):
            name = _local(node.tag)
            if name in _STYLE_USES:
                used = _get(node, 'val') or ''
                if used.casefold() in styles:
                    _set(node, 'val', styles[used.casefold()])
                elif used.casefold() not in defined and not _named_by_word(used):
                    tree.remove(node)  # The style does not exist, so only its name is left.
            elif name == 'hyperlink':
                target = _get(node, 'anchor') or ''
                if target.casefold() in bookmarks:
                    _set(node, 'anchor', bookmarks[target.casefold()])
                elif not _AUTOMATIC_BOOKMARK.fullmatch(target):
                    tree.unwrap(node)
            elif name == 'fldSimple' and _split_code(_get(node, 'instr') or '')[0] != 'EQ':
                _set(node, 'instr', update(_get(node, 'instr') or ''))
        for item in _fields(root):
            if item.codes and _split_code(item.code)[0] != 'EQ':
                item.codes[0].text, rest = update(item.code), item.codes[1:]
                for node in rest:
                    node.text = ''


def _fonts(root):
    """Yield (element, attribute, font) for every font name."""
    for node in root.iter():
        name = _local(node.tag)
        if name == 'font' and _get(node, 'script'):
            continue  # Word's own list of a font for every language.
        for key, value in node.attrib.items():
            if _local(key) in {'font', 'typeface'} or (name, _local(key)) in _FONTS:
                yield node, key, value
            elif _local(key) == 'style':
                for match in re.finditer(r'font-family:([^;]+)', value):
                    yield node, key, match.group(1)


def _clean_fonts(root, details):
    tree = _Tree(root)
    for node, key, font in list(_fonts(root)):
        if details.partly(font, _FONT_WORDS):
            if _local(node.tag) in {'font', 'altName'}:
                tree.remove(node)
            else:
                node.attrib[key] = node.attrib[key].replace(font, 'Arial')


# Checking the result ---------------------------------------------------------

def _holds_detail(root, namespaces, details):
    fields, paragraphs = _fields(root), _paragraphs(root)
    codes = {item.code for item in fields}
    checked = {node for item in fields for node in item.codes} | {piece.node for pieces in paragraphs for piece in pieces}
    texts = {''.join(piece.text for piece in view) for pieces in paragraphs for view in _views(pieces)}
    values = {uri for uri in namespaces.values() if not uri.startswith(_FORMATS)}
    for node in root.iter():
        values.update(node.attrib.values())
        texts.add((node.tail or '').strip())
        if node not in checked and _local(node.tag) not in _MEASURES:
            texts.add((node.text or '').strip())
        if _local(node.tag) == 'fldSimple':
            codes.add(_get(node, 'instr') or '')
    return (any(map(details.finder.present, texts)) or any(map(details.whole, values))
            or any(details.partly(font, _FONT_WORDS) for font in {font for _, _, font in _fonts(root)})
            or any(details.partly(rest) for kind, rest in map(_split_code, codes) if kind != 'EQ'))


def _verify(data, finder):
    """Search the finished file for every known detail. Refuse it if one is left."""
    details = _Details(finder)
    with zipfile.ZipFile(BytesIO(data)) as archive:
        for name in archive.namelist():
            if _holds_detail(*_parse_xml(archive.read(name)), details):
                raise ValueError(f'Scrubbee stopped because a detail it should have replaced is still inside this Word file ({name}). '
                                 'Nothing was exported. Copy the text into a new Word document and try again.')


_NOTES = {
    'links': 'Links were removed. Their visible text stays.',
    'fields': 'Form boxes and other fields became plain text.',
    'hidden': 'Hidden content was made visible so you can review it.',
    'changes': 'Tracked changes were accepted. Deleted text is not in the copy.',
}


def _marker(read_picture, pictures):
    """Return a function that describes removed parts by the words in them."""
    known = {}

    def words(target):
        kind = re.search(r'/(media|charts/chart|diagrams/data)[^/]*(?:/|\.xml$)', target)
        if target not in known:
            known[target] = read_picture(target, pictures[target]).strip() if kind and pictures.get(target) else ''
        return known[target]

    def describe(targets):
        found = [text for text in dict.fromkeys(map(words, targets)) if text]
        what = 'Chart or diagram' if any('/charts/' in target or '/diagrams/' in target for target in targets) else 'Picture'
        return f'[{what} removed]' if not found else f'[{what} removed. Text in it: ' + '\n'.join(found) + ']'
    return describe


@_serialized_xml
def scrub_docx_bytes(data, vault=None, custom_terms=None, *, auto_names=False, read_picture=None, **settings):
    """Clean a Word file. Pictures are refused, unless read_picture(name, content) can return the text in them."""
    finder = core.Finder(custom_terms, auto_names, **settings)
    v = vault if vault is not None else core.ScrubVault()
    try:
        pictures = None if read_picture is None else {}
        parts, gone, shapes, notes, extra = _read(data, pictures), {}, {}, set(), set()
        for name, (root, _) in list(parts.items()):
            if name == '[Content_Types].xml':
                kept = {part.casefold() for part in parts}
                for item in list(root):
                    if 'PartName' in item.attrib and item.get('PartName').lstrip('/').casefold() not in kept:
                        root.remove(item)
            elif name.endswith('.rels'):
                source = posixpath.join(posixpath.dirname(posixpath.dirname(name)), posixpath.basename(name)[:-len('.rels')])
                if source and source not in parts:
                    del parts[name]
                else:
                    gone[source] = _clean_relationships(name, root, parts, read_picture is not None)
            elif name.startswith('docProps/'):
                root.clear()  # Remove all document properties, not just an author label.
        stories = {name: root for name, (root, _) in parts.items() if name.startswith('word/') and name.endswith('.xml')}
        if read_picture is not None:
            describe = _marker(read_picture, pictures)
            if any([_mark_pictures(root, gone.get(name, {}), describe) for name, root in stories.items()]):
                extra.add('pictures')
            if any(name.lower().startswith('docmetadata/') for name in pictures):
                extra.add('label')
        for name, root in stories.items():
            _clean_part(root, set(gone.get(name, ())), shapes, notes)
        roots = list(stories.values())
        counts = _replace_visible(roots, finder, v)
        # Replacing one detail can expose another right next to it, so look once more.
        finder.auto_names = False
        counts.update(_replace_visible(roots, finder, v))
        if any([_accept_changes(root) for root in roots]):  # After the search, because deleted text can show where a name was.
            notes.add('changes')
            counts.update(_replace_visible(roots, finder, v))
        details = _Details(finder)
        _number_names(roots, details)
        for root in roots:
            _clean_fonts(root, details)
        output = _write(parts)
        _verify(output, finder)
    except RecursionError:
        raise ValueError('This Word file is nested too deeply to check. Copy the text into a new document and try again.') from None
    return output, {**({} if read_picture is None else {'pictures': extra}),
                    'redactions_count': sum(counts.values()), 'counts_by_type': {key: value for key, value in counts.items() if value},
                    'metadata_removed': ['document properties', 'custom properties and custom XML', 'document thumbnails',
                                         'Word author/date attributes', 'document variables and coauthor data', 'link targets',
                                         'field codes and form labels', 'alternative text', 'building blocks',
                                         'names of bookmarks, styles and shapes', 'text deleted with tracked changes', 'ZIP metadata'],
                    'notes': [text for key, text in _NOTES.items() if key in notes]}, v
