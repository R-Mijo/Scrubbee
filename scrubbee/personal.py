# Copyright 2026 Marco Armijo (R-Mijo)
# SPDX-License-Identifier: Apache-2.0
"""Finds places, addresses, birth dates, ages, traits, and labeled names and IDs by how they are written.

Names and places inside sentences come from the local English model (names.py). This file covers what a
model misses: forms such as "DOB: 4/12/1961", and tables with a heading such as "Client name".
"""
from __future__ import annotations
import re

_MONTH = r'(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sept?|Oct|Nov|Dec)[a-z]*\.?'
_DATE = (rf'(?:\d{{1,2}}[/.-]\d{{1,2}}[/.-](?:\d{{4}}|\d{{2}})\b|\d{{4}}-\d{{1,2}}-\d{{1,2}}\b|{_MONTH}\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+\d{{4}}\b'
         rf'|\d{{1,2}}(?:st|nd|rd|th)?\s+{_MONTH},?\s+\d{{4}}\b|(?:19|20)\d{{2}}\b)')
_STATES = '''Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|Florida|Georgia|Hawaii|Idaho|Illinois|Indiana|Iowa|Kansas|Kentucky
    |Louisiana|Maine|Maryland|Massachusetts|Michigan|Minnesota|Mississippi|Missouri|Montana|Nebraska|Nevada|New Hampshire|New Jersey|New Mexico|New York
    |North Carolina|North Dakota|Ohio|Oklahoma|Oregon|Pennsylvania|Rhode Island|South Carolina|South Dakota|Tennessee|Texas|Utah|Vermont|Virginia
    |Washington|West Virginia|Wisconsin|Wyoming|Puerto Rico'''
_STATES = re.sub(r'\s*\n\s*', '', _STATES)
_CODES = 'AL|AK|AZ|AR|CA|CO|CT|DE|DC|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|PR|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY'
_SURE_CODES = '|'.join(code for code in _CODES.split('|') if code not in {'MD', 'PA', 'OK', 'IN', 'OR', 'ME', 'HI', 'MA', 'ID'})  # Not words or degrees.
_CITY = r"[A-Z][\w.'-]{1,40}(?:[ ][A-Z][\w.'-]{1,40}){0,2}"
_COMPASS = r'(?:N|S|E|W|NE|NW|SE|SW|North|South|East|West|Northeast|Northwest|Southeast|Southwest)'
_STREET = ('Street|St|Avenue|Ave|Boulevard|Blvd|Road|Rd|Drive|Dr|Lane|Ln|Court|Ct|Circle|Cir|Place|Pl|Way|Terrace|Ter|Trail|Trl|Parkway|Pkwy|Highway|Hwy'
           '|Loop|Plaza|Square|Sq|Alley|Aly|Path|Pike|Crossing|Xing')
_PERSON_WORDS = ('patient|client|member|customer|tenant|employee|student|spouse|guardian|insured|subscriber|applicant|borrower|beneficiary|claimant|resident'
                 '|dependent|plaintiff|defendant|husband|wife|mother|father|caregiver|caretaker|emergency contact|contact|account holder|landlord|witness')
_NAME = r"[A-Z][\w'-]+(?:,?[ ](?:[A-Z]\.?(?![\w'-])|[A-Z][\w'-]+)){0,3}"
_TRAITS = ('race(?:/ethnicity)?|ethnicity|ethnic origin|ethnic group|gender(?: identity)?|sex|religion|religious affiliation|faith|marital status|nationality'
           '|citizenship(?: status)?|national origin|sexual orientation|pronouns|(?:primary|preferred|native) language|language(?: spoken)?|immigration status'
           '|veteran status|disability(?: status)?|political affiliation|tribal affiliation')
_ID_OWNERS = ('medical record|social security|member|patient|client|customer|account|acct|policy|claim|case|group|subscriber|employee|student|passport|license'
              "|driver'?s? licen[sc]e|tax|taxpayer|medicaid|medicare|insurance|routing|bank account|card|prescription|chart|file|badge|visa|plate"
              r'|docket|cause|matter|civil action|enrollee|policyholder|health plan|loan|certificate|med\.? ?rec\.?|acct\.?|referral|authorization|encounter')
# Words that say an ID follows, even without "number" behind them: "Claim: 96-DAB-51117", or "policy HO-1234567" in a sentence.
_ID_ALONE = (r"claim|policy|case|docket|matter|account|acct\.?|loan|subscriber|enrollee|certificate|chart|record number|driver'?s? licen[sc]e|passport|DL|MR|RX")
# One group such as 2:26-cv-01234-ABC, or several such as XYZ 123 456 789.
_ID = (r'(?:(?-i:[A-Z]{1,4})[ ](?=\d{3}))?(?=[A-Z:/-]{0,8}\d)[A-Z0-9](?:[A-Z0-9]|[:/-](?=[A-Z0-9])){2,30}(?:(?<=\d)[ ]\d{3,6}(?![\w/:-])){0,4}'
       r'(?:(?<=\d[ ]\d{4})[ ]\d{2}(?!\w))?')
# At least five digits, and not a date or two years such as 2026-2027.
_LONG_ID = (r'(?=(?:[A-Z:/-]{0,8}[ ]?\d){5})(?!\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}\b|\d{4}-\d{1,2}-\d{1,2}\b|(?:19|20)\d{2}[-/](?:(?:19|20)\d{2}|\d{2})\b)' + _ID)
_LINE = r'(?<![^\n\x00])[ \t]*'  # Start of a line, or of a text searched together with others.

# The part named "v" is replaced. Without one, the whole match is.
PATTERNS = [
    ('ADDRESS', re.compile(
        rf"\b\d{{1,6}}(?:-\d{{1,5}}|[A-Z])?[ ]+(?:(?i:{_COMPASS})\b\.?[ ]+)?(?:(?:[A-Z][\w.'-]*|\d+(?i:st|nd|rd|th))[ ]+){{1,4}}(?i:{_STREET})\b\.?(?:[ ]+{_COMPASS}\b\.?)?"
        r'(?:,?[ ]*(?i:apartment|apt|unit|suite|ste|building|bldg|floor|room|rm|lot|space|#)\.?[ ]*#?[ ]*[\w-]+)?')),
    ('ADDRESS', re.compile(r'\bP\.?[ ]?O\.?[ ]+Box[ ]+\d+\b', re.I)),
    # In small letters only behind words that lead to an address, since "a 500 mile drive" is written the same way.
    ('ADDRESS', re.compile(rf"\b(?:address|at|to|from|near)[ \t]*+[:-]?[ \t]*+(?P<v>\d{{2,6}}[ ]+(?:{_COMPASS}\.?[ ]+)?(?!miles?\b|feet\b|foot\b|minutes?\b|hours?\b|days?\b)"
                           rf"(?:[a-z][\w.'-]*[ ]+){{1,3}}(?:{_STREET})\b\.?)", re.I)),
    ('PLACE', re.compile(rf'\b(?:{_CITY},?[ ]+)?(?:{_CODES}|{_STATES})\.?,?[ ]+\d{{5}}(?:-\d{{4}})?\b')),
    ('PLACE', re.compile(rf'\b{_CITY},[ ]*(?:{_SURE_CODES}|{_STATES})\b')),
    ('PLACE', re.compile(rf'\b(?:{_STATES}|{_STATES.upper()})\b')),
    ('PLACE', re.compile(r'\b(?:zip|postal)(?:[ ]?code)?[ \t]*[:#]?[ \t]*(?P<v>\d{5}(?:-\d{4})?)\b', re.I)),
    ('PLACE', re.compile(r"\b(?i:city|county|town|place of birth|birthplace|country)[ \t]*[:=][ \t]*(?P<v>[A-Z][\w.'-]+(?:[ ][A-Z][\w.'-]+){0,3})(?![\w'-]|[ \t]*:)")),
    ('BIRTH_DATE', re.compile(rf'\b(?:DOB|D\.O\.B\.?|date of birth|birth[ ]?date|birthday|born(?:[ ](?:on|in))?|b\.)[ \t]*(?:is|was|[:=(-])?\s?[ \t]*(?P<v>{_DATE})', re.I)),
    ('AGE', re.compile(r'\b(?P<v>\d{1,3})(?:[ -]?(?:years?|yrs?|months?|mos?)[ -]?old\b|[ -]?y/?o\b|[ -]?y\.o\.)', re.I)),
    ('AGE', re.compile(r'\b(?:age[ds]?|turned|turns|turning)[ \t]*(?:[:=]|is|of)?[ \t]*(?P<v>\d{1,3})\b(?![/.-]\d|[ ]*%)', re.I)),
    ('TRAIT', re.compile(rf"\b(?:{_TRAITS})[ \t]*[:=][ \t]*(?P<v>[^\W\d_](?:[\w/'&()-]|[ ](?![ ])|,[ ]){{0,60}}?)(?=[ \t]*(?:[\n\r\t\x00;|.]|$)|[ ]{{2}}|[ ]+[\w/]+(?:[ ][\w/]+)?[ \t]*:)", re.I)),
    ('TRAIT', re.compile(r"\b(?:caucasian|hispanic|non-hispanic|latin[oax]|african[ -]american|asian(?:[ -]american)?|native american|american indian|alaskan? native|pacific islander"
                         r'|native hawaiian|bi-?racial|multi-?racial|males?|females?|transgender|non-?binary|gay|lesbian|bisexual|heterosexual|homosexual|queer'
                         r"|catholic|christian|protestant|baptist|lutheran|methodist|presbyterian|episcopalian|evangelical|mormon|jewish|muslim|hindu|buddhist|sikh|atheist|agnostic"
                         r"|jehovah's witness(?:es)?|married|divorced|widow(?:ed|er)?|single (?:mother|father|mom|dad|parent)|undocumented|[a-z]+-speaking)\b", re.I)),
    ('TRAIT', re.compile(r'\b(?P<v>black|white)(?=[ ](?:males?|females?|m[ae]n|wom[ae]n|boys?|girls?|persons?|people|patients?|non-hispanic)\b)', re.I)),
    ('SSN', re.compile(r'\b(?:SSN|SS(?=[ ]?#)|social(?:[ ]security)?|soc\.?[ ]?sec\.?|tax(?:payer)?[ ]id|ITIN)(?:[ ](?:number|no\.?))?[ \t]*+(?:[ \t]*+(?:[:#=]|is\b))*+[ \t]*+(?P<v>\d{9})\b', re.I)),
    ('SSN', re.compile(r'\b(?:SSN|social(?:[ ]security)?)\b[^\n.;\d]{0,30}?(?:\b(?:last|final)[ ](?:4|four)\b|\bend(?:s|ing)\b|[x*#\u2022]{2})[^\n.;\d]{0,25}(?P<v>\d{4})\b', re.I)),
    ('SSN', re.compile(r'\b(?:last|final)[ ](?:4|four)\b[^\n.;\d]{0,30}\b(?:SSN|social)\b[^\n.;\d]{0,30}(?P<v>\d{4})\b', re.I)),
    ('ID', re.compile(rf"\b(?:MRN|SSN|TIN|EIN|VIN|NPI|(?:{_ID_OWNERS})[ ]*(?:id|no|number|num|record|#)\b\.?|(?:{_ID_OWNERS})[ ]*#)[ \t]*+(?:number|no\.?|id)?[ \t]*+(?:[:#=]|is)?[ \t]*+#?[ \t]*+"
                      rf'(?P<v>{_ID})(?!\w)', re.I)),
    ('ID', re.compile(rf'\b(?:{_ID_ALONE})(?![^\W_])[ \t]*+(?:[:#=,-]|is\b)?[ \t]*+#?[ \t]*+(?P<v>{_LONG_ID})(?!\w)', re.I)),
    ('ID', re.compile(r'\bplate(?:[ ](?:number|no\.?))?[ \t]*+[:#]?[ \t]*+(?P<v>(?=[A-Z-]{0,7}\d)(?-i:[A-Z0-9][A-Z0-9-]{3,8}))\b', re.I)),
    ('PERSON', re.compile(rf"\b(?i:(?:(?:{_PERSON_WORDS}|full|first|last|middle|maiden|legal|given|family|preferred)(?:'s)?[ ]+){{0,2}}(?<!file )(?<!user )name|{_PERSON_WORDS})"
                          rf"[ \t]*[:=][ \t]*\n?[ \t]*(?P<v>{_NAME})(?![\w'-]|[ \t]*:)")),
    ('PERSON', re.compile(r"\b(?:Mr|Mrs|Ms|Miss|Mx|Dr|Prof|Rev)\.?[ ]+(?P<v>[A-Z][\w'-]+(?:[ ][A-Z]\.)?(?:[ ][A-Z][\w'-]+)?)")),
    ('PERSON', re.compile(rf"{_LINE}(?:Dear|Hi|Hello|Hey)[ ]+(?!(?:Sirs?|Madam|Team|All|Everyone|Customers?|Hiring|Colleagues?|Friends?|Valued|Members?|There)\b)(?P<v>{_NAME})(?=[ ]*(?:[,:!\n]|$))")),
    ('PERSON', re.compile(rf"{_LINE}(?i:sincerely|regards|best regards|kind regards|warm regards|best|thanks|thank you|respectfully|yours truly),?[ \t]*\n\s*(?P<v>{_NAME})(?=[ \t]*(?:[\n,]|$))")),
]

# Where a form names people: the text behind "Patient:", up to the next field. It is split where one person ends.
_VALUE = re.compile(rf"\b(?i:(?:(?:{_PERSON_WORDS}|full|first|last|middle|maiden|legal|given|family|preferred)(?:'s)?[ ]+){{0,2}}(?<!file )(?<!user )names?|(?:{_PERSON_WORDS})s?)"
                    r"[ \t]*[:=][ \t]*\n?[ \t]*(?P<v>[^\n\r\t\x00;|:=()\[\]]{1,200})(?P<label>[:=])?")


def name_values(text):
    """Yield (start, end) of each value behind a label that asks for a person."""
    for match in _VALUE.finditer(text):
        value = match.group('v')
        if match.group('label'):  # The last word belongs to the next field, as in "Name: Jane Doe DOB:".
            value = value.rstrip().rpartition(' ')[0]
        start = 0
        for gap in re.finditer(r'[ ]*(?:[,&/]|[ ]{2,}|[.](?=[ ]|$)(?<![ ][A-Za-z][.])|\b(?:and|or)\b|$)[ ]*', value):
            if start < gap.start():
                yield match.start('v') + start, match.start('v') + gap.start()
            start = max(start, gap.end())


# What the headings of table columns and the labels on forms mean.
_LABELS = [(category, re.compile(f'(?:{pattern})')) for category, pattern in (
    ('EMAIL', r'(?:(?:home|work|personal|contact|client|customer) )?e-?mail(?: address(?:es)?)?'),
    ('PHONE', r'(?:(?:home|work|cell|mobile|office|daytime|evening|contact|primary|alternate|client|customer) )?(?:tele)?(?:phone|cell|mobile|fax)(?: (?:number|no|#))?(?: ?\d)?'),
    ('BIRTH_DATE', r'dob|d\.o\.b|(?:patient |client |member )?(?:date of birth|birth ?date|birth ?day)|birth year'),
    ('AGE', r'age(?: \(?(?:years|yrs)\)?)?'),
    ('SSN', r'ssn|ss ?#|social security(?: (?:number|no|#))?'),
    ('ADDRESS', r'(?:(?:home|mailing|street|billing|shipping|property|current|permanent|residential|client|customer|patient) )?address(?: ?line)?(?: ?\d)?|street(?: name)?'),
    ('PLACE', r'(?:(?:home|mailing|billing|shipping) )?(?:city|state|town|county|country|province|zip(?: ?code)?|postal ?code|city,? ?/?(?:and )?state(?:,? ?/?zip)?)|place of birth|birthplace|neighborhood'),
    ('TRAIT', _TRAITS),
    ('ID', rf"mrn|tin|ein|vin|npi|(?:{_ID_OWNERS})[ _]?(?:id|no|number|num|record|#)(?: number)?"),
    ('PERSON', rf"(?:(?:{_PERSON_WORDS}|full|first|last|middle|maiden|legal|given|family|preferred|nick|provider|doctor|physician|attorney|owner|agent|manager|parent|child)(?:'s)? ?)*names?"
               rf'|name of (?:{_PERSON_WORDS})|surname|{_PERSON_WORDS}|first|last|assigned to'),
)]
_EMPTY = {'', '-', '--', 'n/a', 'na', 'none', 'unknown', 'null', 'tbd', 'yes', 'no', 'x', 'total', 'totals'}

# Capitalized words that are not a name by themselves, even when they are next to one.
NOT_NAMES = set('''
    january february march april may june july august september october november december monday tuesday wednesday thursday friday saturday sunday
    will can note notes date name dear sir madam team all everyone customer client patient member manager hiring phone email address city state zip page
    section table total report summary invoice policy claim case account company corporation inc llc corp bank hospital clinic center medical health care
    insurance services service department office university school college county court street avenue road drive north south east west new old united
    states american the and for from with this that these those subject regarding attached please thank thanks renewal agreement contract letter form
    first last middle full high low open closed yes true false doctor judge officer president director chief general human resources project plan
    social security number medicare medicaid english spanish second third signed review chart lab test results visit appointment mark'''.split())


def label(text):
    """What a heading or form label says its values are, or None."""
    text = re.sub(r'[\s_]+', ' ', re.sub(r'(?<=[a-z])(?=[A-Z])', ' ', text)).strip(' *:.?()').casefold()
    if not text or len(text) > 40:
        return None
    return next((category for category, pattern in _LABELS if pattern.fullmatch(text)), None)


def labeled_cells(rows):
    """Find the values in a table that has headings on top, or labels on the left. Return {(row, column): category}."""
    labels = [[label(cell) for cell in row] for row in rows]
    if not any(any(row) for row in labels):
        return {}
    found = {}

    def add(row, column, category):
        cell = rows[row][column].strip()
        if category and not labels[row][column] and cell.casefold() not in _EMPTY and len(cell) <= 120:
            found[row, column] = category
    left = sum(1 for row in labels if row and row[0])
    # Labels on the left, and perhaps again further along each row: Name | Jane | DOB | 4/12/1961
    if left > 1 or len(rows) == 1 or any(row[0].rstrip().endswith(':') for row, names in zip(rows, labels) if row and names[0]):
        for number, row in enumerate(labels):
            for column, category in enumerate(row[:-1]):
                add(number, column + 1, category)
        return found
    heading = None
    for number, row in enumerate(labels):
        if sum(map(bool, row)) > 1 or heading is None and any(row):
            heading = row
        elif heading:
            for column, category in enumerate(heading[:len(row)]):
                add(number, column, category)
    return found


def _cells(text, delimiter):
    """Yield tables as lists of rows, each a list of (start, end) of a cell."""
    if delimiter == '\t':
        table, position = [], 0
        for line in text.split('\n'):
            if '\t' in line:
                row, start = [], position
                for cell in line.split('\t'):
                    row.append((start, start + len(cell)))
                    start += len(cell) + 1
                table.append(row)
            elif table:
                yield table
                table = []
            position += len(line) + 1
        if table:
            yield table
        return
    table, row, position = [], [], 0
    cell = re.compile(rf'"((?:[^"]|"")*)"|[^{re.escape(delimiter)}\r\n]*')
    while position <= len(text):
        match = cell.match(text, position)
        row.append(match.span(1) if match.group(1) is not None else match.span())
        position = match.end()
        if text[position:position + 1] == delimiter:
            position += 1
            continue
        table.append(row)
        row = []
        ending = re.compile(r'[^\r\n]*(?:\r\n|\r|\n)').match(text, position)
        if not ending:
            break
        position = ending.end()
    yield table


def table_spans(text, delimiter=None):
    """Yield (start, end, category) for the values under a heading or beside a label."""
    for table in _cells(text, delimiter or '\t') if (delimiter or '\t') in text else ():
        for (row, column), category in labeled_cells([[text[start:end] for start, end in cells] for cells in table]).items():
            start, end = table[row][column]
            cell = text[start:end]
            yield start + len(cell) - len(cell.lstrip()), end - len(cell) + len(cell.rstrip()), category
