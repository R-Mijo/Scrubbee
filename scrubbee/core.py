# Copyright 2026 Marco Armijo (R-Mijo)
# SPDX-License-Identifier: Apache-2.0
"""Local pattern-assisted pseudonymization. Detection is deliberately not exhaustive."""
from __future__ import annotations
from bisect import bisect_right
from collections import Counter
from dataclasses import dataclass, field
from itertools import accumulate
import json
import os
from pathlib import Path
import re
import secrets
import unicodedata

MAX_BYTES = 20 * 1024 * 1024
TEXT_SUFFIXES = {'.txt', '.md', '.csv', '.log'}
W = 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
PATTERNS = [
    ('API_KEY', re.compile(r'\b(?:sk-[A-Za-z0-9_-]{20,}|AIza[0-9A-Za-z_-]{35}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})\b')),
    # Starts only where a run of address characters starts, or a long run would be read again from every place in it.
    ('EMAIL', re.compile(r'(?<![A-Za-z0-9._%+\-])[.%+\-]*+(?P<v>(?:[A-Za-z0-9._%+\-]++@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b)+)')),
    ('SSN', re.compile(r'\b\d{3}[- ]\d{2}[- ]\d{4}\b')),
    ('MEDICARE_ID', re.compile(r'\b[1-9][A-NP-RT-Y][A-NP-RT-Y0-9]\d[- ]?[A-NP-RT-Y][A-NP-RT-Y0-9]\d[- ]?[A-NP-RT-Y]{2}\d{2}\b', re.I)),
    ('CREDIT_CARD', re.compile(r'(?<!\w)(?:\d[ -]?){12,18}\d(?!\w)')),
    ('PHONE', re.compile(r'(?<![\w])(?:\+?1[ .-]?)?(?:\(\d{3}\)[ .-]?|\d{3}[ .-])\d{3}[ .-]\d{4}(?!\w)')),
    # Without separators, or with only some: 6025550142. Not after a sign that it is an amount or a part of a link.
    ('PHONE', re.compile(r'(?<![\w$/=-])(?<!\d[.,])(?:\+?1[ .-]?)?(?:\([2-9]\d{2}\)|[2-9]\d{2})[ .-]?[2-9]\d{2}[ .-]?\d{4}(?![\w-]|[.,]\d)')),
    ('IPV4', re.compile(r'\b(?:(?:25[0-5]|2[0-4]\d|[01]?\d\d?)\.){3}(?:25[0-5]|2[0-4]\d|[01]?\d\d?)\b')),
]
TOKEN_RE = re.compile(r'\[\[SCRUB:[a-f0-9]{32}:[A-Z0-9_]+:\d+\]\]')

# Characters that look alike on the page but differ in the file. Word swaps many of
# these in while people type. They match as equals; the map keeps the original ones.
_LOOKALIKES = str.maketrans({
    **dict.fromkeys('\u2018\u2019\u201b\u02bc\u2032\u00b4\uff07', "'"),
    **dict.fromkeys('\u201c\u201d\u201e\u201f\u2033\uff02', '"'),
    **dict.fromkeys('\u2010\u2011\u2012\u2013\u2212\ufe63\uff0d', '-'),
    **dict.fromkeys('\u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u202f\u205f\u3000', ' '),
})
# Invisible characters, joined letters such as the "fi" ligature, and accents stored separately.
_RESHAPED = re.compile('([\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]+)|[\ufb00-\ufb06]|[^\\W\\d_][\u0300-\u036f]+')
# The space between two words of a term may be a tab, several spaces or one line break.
_GAP = r'(?:[^\S\r\n]+|[^\S\r\n]*(?:\r\n|\r|\n)[^\S\r\n]*)'
_WORD = re.compile(r'\w+')
_LETTER = re.compile(r'[^\W\d_]')
_BETWEEN = '\x00'  # Separates texts searched together, so no match can span two of them.


def _write_new(path, data):
    """Never replace an original, existing export, symlink or previous vault."""
    target = Path(path)
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
    except BaseException:
        target.unlink(missing_ok=True)
        raise


@dataclass
class ScrubVault:
    session_id: str = field(default_factory=lambda: secrets.token_hex(16))
    token_to_raw: dict[str, str] = field(default_factory=dict)
    raw_to_token: dict[str, str] = field(default_factory=dict)
    counts_by_type: dict[str, int] = field(default_factory=dict)

    def token(self, category, raw):
        # Exact raw spelling is the key: case variants need separate tokens so
        # restoration can reproduce each occurrence's original capitalization.
        if raw in self.raw_to_token:
            return self.raw_to_token[raw]
        index = self.counts_by_type.get(category, 0) + 1
        self.counts_by_type[category] = index
        token = f'[[SCRUB:{self.session_id}:{category}:{index}]]'
        self.raw_to_token[raw] = token
        self.token_to_raw[token] = raw
        return token

    def to_dict(self):
        return {'format': 1, 'session_id': self.session_id,
                'token_to_raw': dict(self.token_to_raw), 'counts_by_type': dict(self.counts_by_type)}

    @classmethod
    def from_dict(cls, data):
        if not isinstance(data, dict) or data.get('format') != 1:
            raise ValueError('Unsupported restoration map')
        session = data.get('session_id')
        mapping = data.get('token_to_raw')
        counts = data.get('counts_by_type')
        if not isinstance(session, str) or not re.fullmatch('[a-f0-9]{32}', session):
            raise ValueError('Invalid restoration session')
        if not isinstance(mapping, dict) or not isinstance(counts, dict):
            raise ValueError('Invalid restoration mapping')
        for token, raw in mapping.items():
            if not isinstance(token, str) or not TOKEN_RE.fullmatch(token) or f':{session}:' not in token or not isinstance(raw, str):
                raise ValueError('Invalid restoration entry')
        if len(set(mapping.values())) != len(mapping):
            raise ValueError('Duplicate restoration values')
        for cat, count in counts.items():
            if not isinstance(cat, str) or not re.fullmatch('[A-Z0-9_]+', cat) or type(count) is not int or count < 0:
                raise ValueError('Invalid token counters')
        for token in mapping:
            _, _, category, number = token[2:-2].split(':')
            if counts.get(category, 0) < int(number):
                raise ValueError('Restoration map counters are inconsistent')
        return cls(session, dict(mapping), {v: k for k, v in mapping.items()}, dict(counts))

    def to_json(self):
        """The map as saved to a file. Refuse one that would be too large to load again."""
        content = json.dumps(self.to_dict(), indent=2).encode('utf8')
        if len(content) > MAX_BYTES:
            raise ValueError('This content has too many details for one restoration map (20 MiB limit). Split it into smaller files. Nothing was saved.')
        return content

    def save(self, path, password=None):
        # Without a password this is sensitive plaintext. Mode 0600 on POSIX; Windows inherits directory ACLs.
        if password is None:
            content = self.to_json()
        else:
            from .keys import lock
            content = lock(self, password)
        _write_new(path, content)

    @classmethod
    def load(cls, path, password=None):
        from .keys import MAX_LOCKED, is_locked, unlock
        content = Path(path).read_bytes()
        if len(content) > MAX_LOCKED:
            raise ValueError('Restoration map exceeds size limit')
        try:
            data = json.loads(content)
        except (ValueError, RecursionError):
            raise ValueError('This file is not a Scrubbee restoration map') from None
        if is_locked(data):
            return unlock(data, password)
        if len(content) > MAX_BYTES:
            raise ValueError('Restoration map exceeds size limit')
        return cls.from_dict(data)


@dataclass(frozen=True)
class Finding:
    start: int
    end: int
    category: str
    replacement: str


@dataclass
class ScrubReport:
    scrubbed_text: str
    findings: list[Finding]
    counts_by_type: dict[str, int]
    vault: ScrubVault

    @property
    def redactions_count(self):
        return len(self.findings)


def _luhn(raw):
    digits = [int(c) for c in raw if c.isdigit() and c.isascii()]
    if not 13 <= len(digits) <= 19 or len(set(digits)) == 1:
        return False
    total = 0
    for i, value in enumerate(reversed(digits)):
        if i % 2:
            value *= 2
            value = value - 9 if value > 9 else value
        total += value
    return total % 10 == 0


def _matching_form(text):
    """Return text with look-alike characters unified, and a function that maps a span of it back."""
    def same(start, end):
        return start, end
    if text.isascii():
        return text, same
    text = text.translate(_LOOKALIKES)
    pieces, marks, cursor, length = [], [], 0, 0
    for match in _RESHAPED.finditer(text):
        length += match.start() - cursor
        new = '' if match.group(1) else unicodedata.normalize('NFKC' if len(match.group()) == 1 else 'NFC', match.group())
        pieces.extend((text[cursor:match.start()], new))
        marks.append((length, len(new), match.start(), match.end()))
        length += len(new)
        cursor = match.end()
    if not marks:
        return text, same
    pieces.append(text[cursor:])
    positions = [mark[0] for mark in marks]

    def locate(index):
        number = bisect_right(positions, index) - 1
        if number < 0:
            return index, index + 1
        at, size, start, end = marks[number]
        if index < at + size:
            return start, end
        return end + index - at - size, end + index - at - size + 1
    return ''.join(pieces), lambda start, end: (locate(start)[0], locate(end - 1)[1])


def _custom_pattern(term):
    # Word-like edges match whole identifiers, not substrings of other words.
    # Punctuation remains literal, including punctuation at a term's edges.
    left = r'(?<!\w)' if term[0].isalnum() or term[0] == '_' else ''
    right = r'(?!\w)' if term[-1].isalnum() or term[-1] == '_' else ''
    return re.compile(left + _GAP.join(re.escape(word) for word in term.split()) + right, re.I)


class Finder:
    """Finds the details to replace: the user's terms, known patterns and detected names."""

    def __init__(self, custom_terms=None, auto_names=False, *, personal=False, keep=None, delimiter=None):
        """personal also finds places, birth dates, ages, traits, and labeled names and IDs. keep lists what must stay visible."""
        if type(personal) is not bool:
            raise ValueError('Personal details must be true or false')
        if keep is not None and (not isinstance(keep, (tuple, list)) or len(keep) > 1000 or any(not isinstance(t, str) or len(t) > 500 for t in keep)):
            raise ValueError('Too many details were set to stay visible')
        self.personal, self.delimiter, self.kinds = personal, delimiter, {}
        kept = [' '.join(_matching_form(t.replace(_BETWEEN, ' '))[0].split()) for t in keep or ()]
        self.kept = {term.casefold() for term in kept if term}
        self.keep = [_custom_pattern(term) for term in kept if term]
        terms = custom_terms if custom_terms is not None else []
        if not isinstance(terms, (tuple, list)) or len(terms) > 100 or any(not isinstance(t, str) or len(t) > 200 for t in terms):
            raise ValueError('Provide at most 100 custom terms of up to 200 characters')
        if type(auto_names) is not bool:
            raise ValueError('Automatic names must be true or false')
        self.auto_names = auto_names
        self.terms = [term for term in (' '.join(_matching_form(t.replace(_BETWEEN, ' '))[0].split()) for t in terms) if term]
        self.patterns = [('CUSTOM', _custom_pattern(term)) for term in self.terms] + PATTERNS
        if personal:
            from .personal import PATTERNS as more
            self.patterns += more
        self.names = {}  # First word of a detected name -> {name: pattern}

    def _remember(self, name, kind='PERSON', guessed=False, typed=False):
        """A name spotted once is replaced everywhere, even where the model misses it. typed: with missing or odd capital letters."""
        from .names import LABELS
        name = ' '.join(re.sub(r'^\W+|\W+$', '', name).split())
        if typed:  # Hide the usual spelling of each part too, and the typed one when it is not also a word.
            from .names import _ordinary
            for word in name.split():
                start = _WORD.match(word)
                if start and len(word) > 3 and not _ordinary(word) and word.casefold() not in self.kept:
                    self.names.setdefault(start.group().casefold(), {})[word] = re.compile(re.escape(word) + r'(?!\w)')
            name = ' '.join(word[:1].upper() + word[1:] for word in name.split())
        if name.casefold() in self.kept:
            return
        if self.personal:
            from .personal import NOT_NAMES
            words = name.split()
            if len(words) == 1 and (name.casefold() in NOT_NAMES or len(name) < 3):
                return
            # Someone introduced as Jane Smith is often just Jane, or Ms. Smith, later on.
            if kind == 'PERSON' and 1 < len(words) < 5 and all(word[0].isupper() and word.strip(',.').casefold() not in NOT_NAMES for word in words):
                from .names import _ordinary
                for number, word in enumerate(words):
                    if len(word.strip(',.')) > 2 and not (guessed and number and _ordinary(word.strip(',.'))):
                        self._remember(word)
        self.kinds.setdefault(name, kind)
        if len(_LETTER.findall(name)) < 2 or name.casefold() in LABELS or (' ' not in name and name.islower()):
            return
        if ' ' in name:
            pattern = re.compile(_GAP.join(re.escape(word) for word in name.split()) + r'(?!\w)', re.I)
        else:  # Exact spelling only, so finding "Mark" does not hide the word "mark".
            forms = {name, name.upper()} if len(name) > 3 else {name}
            pattern = re.compile('(?:' + '|'.join(map(re.escape, sorted(forms))) + r')(?!\w)')
        self.names.setdefault(_WORD.match(name).group().casefold(), {})[name] = pattern

    def _matches(self, text):
        """Yield (start, end, priority, category) for everything except new name detection."""
        for priority, (category, pattern) in enumerate(self.patterns):
            part = 'v' if 'v' in pattern.groupindex else 0
            for match in pattern.finditer(text):
                if category != 'CREDIT_CARD' or _luhn(match.group()):
                    yield *match.span(part), priority, category
        yield from self._name_matches(text)

    def _name_matches(self, text):
        if self.names:
            for word in _WORD.finditer(text):
                for name, pattern in self.names.get(word.group().casefold(), {}).items():
                    match = pattern.match(text, word.start())
                    if match:
                        yield match.start(), match.end(), len(self.patterns), self.kinds.get(name, 'PERSON')

    def _outside_placeholders(self, text, spans):
        """Never replace part of an existing placeholder, but keep what sticks out of it."""
        taken = [match.span() for match in TOKEN_RE.finditer(text)]
        ends = [end for _, end in taken]
        visible = [match.span() for pattern in self.keep for match in pattern.finditer(text)]
        for start, end, priority, category in spans:
            if category != 'CUSTOM' and any(first <= start and end <= last for first, last in visible):
                continue  # The user chose to show this.
            number, whole = bisect_right(ends, start), True
            while number < len(taken) and taken[number][0] < end:
                if start < taken[number][0] and _WORD.search(text, start, taken[number][0]):
                    yield start, taken[number][0], priority, category
                start, whole = taken[number][1], False
                number += 1
            if start < end and (whole or _WORD.search(text, start, end)):
                yield start, end, priority, category

    def find(self, texts, whole=None):
        """Return one list of (start, end, category) per text, in order and never overlapping.

        whole gives the category of texts that are one detail from start to end, by number.
        """
        forms = [_matching_form(text) for text in texts]
        joined = _BETWEEN.join(form for form, _ in forms)
        offsets = [0, *accumulate(len(form) + 1 for form, _ in forms)][:len(forms)]
        spans = []
        if self.personal:
            from .personal import table_spans
            labeled = [(offset, form, start, end, category) for offset, (form, _) in zip(offsets, forms)
                       for start, end, category in table_spans(form, self.delimiter)]
            labeled += [(offsets[number], forms[number][0], 0, len(forms[number][0]), category) for number, category in (whole or {}).items()]
            for offset, form, start, end, category in labeled:
                spans.append((offset + start, offset + end, len(self.patterns), category))
                if category == 'PERSON':
                    self._remember(form[start:end])
            for category, pattern in self.patterns:
                if category == 'PERSON':
                    for match in pattern.finditer(joined):
                        self._remember(match.group('v'))
                        spans.append((*match.span('v'), len(self.patterns), 'PERSON'))
        if self.auto_names and self.personal:
            from .names import entities
            known = {form: entities(form) for form in dict.fromkeys(form for form, _ in forms) if _LETTER.search(form)}
            for offset, (form, _) in zip(offsets, forms):
                for start, end, kind in known.get(form, ()):
                    self._remember(form[start:end], kind)
                    spans.append((offset + start, offset + end, len(self.patterns), kind))
        elif self.auto_names:
            from .names import person_spans
            people = {form: person_spans(form) for form in dict.fromkeys(form for form, _ in forms) if _LETTER.search(form)}
            for offset, (form, _) in zip(offsets, forms):
                for start, end in people.get(form, ()):
                    self._remember(form[start:end])
                    spans.append((offset + start, offset + end, len(self.patterns), 'PERSON'))
        if self.auto_names:
            from .names import unusual_names
            seen = {span[:2] for span in spans}
            for offset, (form, _) in zip(offsets, forms):
                for start, end in unusual_names(form):
                    if (offset + start, offset + end) in seen:
                        continue  # Already found, perhaps as a place.
                    self._remember(form[start:end], guessed=True)
                    spans.append((offset + start, offset + end, len(self.patterns), 'PERSON'))
            if self.personal:
                from .names import rest_of_names
                from .personal import name_values
                known = {span[:2]: span[3] for span in (*spans, *self._name_matches(joined))}
                people = {span for span, kind in known.items() if kind == 'PERSON'}
                for start, end in rest_of_names(joined, people, name_values(joined), known.keys() - people):
                    self._remember(joined[start:end], typed=True)
                    spans.append((start, end, len(self.patterns), 'PERSON'))
        spans.extend(self._matches(joined))
        # Overlapping matches become one, so no part of either is left behind.
        # The longest match names the category.
        merged = []
        for start, end, priority, category in sorted(self._outside_placeholders(joined, spans)):
            rank = (end - start, -priority)
            if merged and start < merged[-1][1]:
                last = merged[-1]
                last[1] = max(last[1], end)
                if rank > last[2]:
                    last[2:] = rank, category
            else:
                merged.append([start, end, rank, category])
        found = [[] for _ in forms]
        for start, end, _, category in merged:
            index = bisect_right(offsets, start) - 1
            offset = offsets[index]
            found[index].append((*forms[index][1](start - offset, end - offset), category))
        return found

    def present(self, text):
        """True when text still holds a detail this finder knows about."""
        form = _matching_form(text)[0]
        return any(True for _ in self._outside_placeholders(form, self._matches(form)))


def scrub_text(text, vault=None, custom_terms=None, *, auto_names=False, **settings):
    if not isinstance(text, str) or len(text.encode('utf8')) > MAX_BYTES:
        raise ValueError('Text must be UTF-8 text within the 20 MiB limit')
    finder = Finder(custom_terms, auto_names, **settings)
    v = vault if vault is not None else ScrubVault()
    # Find against the original text once: generated tokens cannot be redacted.
    findings = [Finding(start, end, category, v.token(category, text[start:end]))
                for start, end, category in finder.find([text])[0]]
    pieces = []
    cursor = 0
    for finding in findings:
        pieces.extend((text[cursor:finding.start], finding.replacement))
        cursor = finding.end
    pieces.append(text[cursor:])
    return ScrubReport(''.join(pieces), findings, dict(Counter(f.category for f in findings)), v)


def restore_text(text, vault):
    if not isinstance(text, str) or not isinstance(vault, ScrubVault):
        raise ValueError('Text and restoration map are required')
    # One substitution pass prevents cascade when a raw value looks like a token.
    return TOKEN_RE.sub(lambda m: vault.token_to_raw.get(m.group(), m.group()), text)


def decode_text(data):
    try:
        return data.decode('utf8', errors='strict')
    except UnicodeDecodeError:
        raise ValueError('This file is not saved as UTF-8 text. In Excel, use Save As and choose "CSV UTF-8". '
                         'In Notepad, use Save As and set Encoding to UTF-8. Then try again.') from None


def scrub_bytes(filename, data, *, custom_terms=None, auto_names=False, **settings):
    """Strict: refuses Word files with pictures. The app uses documents.prepare, which accepts them."""
    suffix = Path(filename).suffix.lower()
    if suffix == '.docx':
        from .word import scrub_docx_bytes
        return scrub_docx_bytes(data, custom_terms=custom_terms, auto_names=auto_names, **settings)
    from .documents import scrub_document
    return scrub_document(filename, data, custom_terms=custom_terms, auto_names=auto_names, **settings)[:3]


def scrub_file(input_path, output_path=None, vault_path=None, custom_terms=None, *, auto_names=False, personal=False, password=None):
    """With a password, the restoration map is locked with it."""
    from .documents import MAX_FILE, prepare
    if password is not None:
        from .keys import check_password
        check_password(password)  # Before the work, not after it.
    source = Path(input_path)
    # The type of the export is known only after reading: a PDF becomes a text file.
    target = Path(output_path) if output_path else source.with_name('scrubbed-' + secrets.token_hex(4))
    vault_target = Path(vault_path) if vault_path else target.with_name(target.name + '.restore-' + secrets.token_hex(4) + '.json')
    if len({source.resolve(), target.resolve(), vault_target.resolve()}) != 3:
        raise ValueError('Input, output and restoration map must be different files')
    if target.exists() or vault_target.exists():
        raise FileExistsError('Export already exists; choose new output and restoration map names')
    if source.stat().st_size > MAX_FILE:
        raise ValueError('File exceeds the 100 MB limit')
    output, report, vault, suffix = prepare(source.name, source.read_bytes(), custom_terms=custom_terms, auto_names=auto_names, personal=personal)
    if not output_path:
        target = target.with_name(target.name + suffix)
    elif suffix != source.suffix.lower() and target.suffix.lower() != suffix:
        raise ValueError(f'The prepared copy of this file is a {suffix} file. Choose an --out name that ends in {suffix}')
    # Write the sensitive map first. An output is never created without its map.
    vault.save(vault_target, password)
    try:
        _write_new(target, output)
    except BaseException:
        vault_target.unlink(missing_ok=True)
        raise
    return dict(report, output_file=str(target), restoration_map=str(vault_target))
