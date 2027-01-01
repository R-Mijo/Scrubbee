# Copyright 2026 Marco Armijo (R-Mijo)
# SPDX-License-Identifier: Apache-2.0
"""Optional local English PERSON recognition. No content is sent to a service."""
from functools import lru_cache
from importlib.metadata import PackageNotFoundError, distribution
from importlib.util import find_spec
from pathlib import Path
import re
import sys
from threading import RLock

from .personal import _PERSON_WORDS

_lock = RLock()
# Small models sometimes call form labels people.
LABELS = {'email', 'phone', 'address', 'patient', 'member', 'name', 'date', 'dob', 'ssn'}


def available():
    try:
        distribution('en_core_web_sm')  # spaCy finds a model by its package details, not only its files.
    except PackageNotFoundError:
        return False
    return find_spec('spacy') is not None and find_spec('en_core_web_sm') is not None


@lru_cache(maxsize=1)
def _model():
    if not available():
        if getattr(sys, 'frozen', False):
            raise ValueError('Part of Scrubbee is missing. Extract the whole zip file again and keep its files together. No name scan was completed.')
        raise ValueError('Automatic names need local setup: install Scrubbee[names] and run python -m spacy download en_core_web_sm. No name scan was completed.')
    import spacy
    try:
        return spacy.load('en_core_web_sm', exclude=['parser','tagger','attribute_ruler','lemmatizer'])
    except (OSError, ValueError) as error:
        raise ValueError('The local English name model could not load. Reinstall the model before using automatic names.') from error


# What the model's own labels mean here: people, places, and nationalities, religions or political groups.
KINDS = {'PERSON': 'PERSON', 'GPE': 'PLACE', 'LOC': 'PLACE', 'FAC': 'PLACE', 'NORP': 'TRAIT'}
# Too general to tell anybody apart.
GENERAL = {'us', 'u.s.', 'u.s', 'usa', 'u.s.a.', 'united states', 'the united states', 'the united states of america', 'america', 'american', 'americans'}


def person_spans(text):
    return [(start, end) for start, end, kind in entities(text) if kind == 'PERSON']


# The model knows common names best. The part below finds what it misses: capitalized words side by side of
# which at least one is not in an English dictionary, such as "Promise Quillstead". It runs without any list
# of people's names, so it works the same for names from anywhere.
_SMALL = "(?:de la|de las|de los|van der|van den|van de|von der|van|von|der|den|de|da|dos|das|di|del|della|du|la|le|bin|ibn|al|el|ter|ten)"
_CAPITAL = r"(?=[^\W\d_])(?-i:(?![a-z\u00df-\u00f6\u00f8-\u00ff]))[^\W\d_][^\W\d_'-]{0,40}(?:['-][^\W\d_]{1,40}){0,3}"
_RUN = re.compile(rf"(?<![\w'@/.\\-]){_CAPITAL}(?:[ ](?:[^\W\d_]\.(?=[ ])|(?:{_SMALL}[ ])?{_CAPITAL})){{0,5}}(?![\w@/\\]|-\w|\.\w|[(]\w*[)]?;)")
_WHOLE_NAME = re.compile(r"(?:Mc|Mac|Mhic|O'|D'|L'|Al-|El-|De|Di|Du|La|Le|Van|Von|Fitz|St)?[^\W\d_][^\W\d_A-Z]*")
# Companies, products and new words that no dictionary of this age has.
_KNOWN = frozenset('''
    acer adidas adobe airbnb amazon android asus audi azure bing bluetooth bmw boeing buick cadillac camry canva cessna chevrolet chevy chrome chromebook chrysler cisco
    citibank comcast conda costco dropbox ebay epson etsy excel expedia facebook fedex firefox fitbit garmin geico github gmail google honda hulu hyundai ibm ikea infiniti
    instagram intel intuit ipad iphone kindle kleenex kubernetes lego lenovo lexus linkedin linux logitech macbook mastercard mazda medicaid medicare
    microsoft mitsubishi mozilla netflix nike nikon nintendo nissan nvidia onedrive oracle outlook paypal pdf pepsi pinterest playstation porsche
    powerpoint python quickbooks reddit roku safari salesforce samsung sharepoint shopify siemens skype slack snapchat sony spotify starbucks
    subaru tesla tiktok toshiba toyota trello twitter uber ubuntu unix venmo verizon visa volkswagen volvo walgreens walmart whatsapp wikipedia windows
    wordpress xbox xerox yahoo yelp youtube zillow
    addon admin app autofill backend blogs carpool changelog checkbox copay copays coworking covid crowdfunding datacenter dataset datasets devops dropdown
    ebook ecommerce emails emoji fintech freelancers frontend fulltime homeowners hostname influencer infographic inkjet inbox livestream login logins logout
    malware multifamily nondisclosure nonprofits offboarding offline onboarding outsourcing permalink phishing plugin plugins podcasts preapproval reimbursable
    repo roadmap runtime screenshot screenshots selfie smartphone smartwatch spreadsheets startups subcontractors takeaways telehealth telework timesheet
    timesheets toolbar traceback upsell username usernames vape webinar webinars websites whiteboard widgets wildcard workflows'''.split())
# After a name, these say that it belongs to a company, a place or a thing.
_NOT_PEOPLE = frozenset('''
    academy act agency airlines airport api apis apartments app association authority avenue bank bar beach blog blvd boulevard bridge building cafe center centre
    chapel church city clinic club co code college company consulting corp corporation council county court creek database department dental deli district documentation
    drive edition elementary engine enterprise enterprises file files font foundation framework fund gmbh group guide guidelines heights highway hills holdings hospital
    hotel inc incorporated industries inn institute insurance island journal kit lab laboratories labs lake lane library llc llp logistics ltd magazine mall manual
    market mg ml module motors mountain museum news organization park parkway partners pharmacy pizza place plaza plc podcast press products protocol railway
    realty reference repository resort restaurant river road roofing salon school server services shop software solutions square stadium station store street
    studio studios supply syndrome system systems tablet tablets technologies technology test theater theatre times tower towers township trail trust tutorial
    union university valley village way'''.split())
_PLACES = frozenset({'san', 'santa', 'los', 'las', 'fort', 'port', 'lake', 'mount', 'monte', 'puerto', 'rio'})
# May stand at either end of a name in a title or at the start of a sentence, and is not part of it.
_BESIDE = frozenset('''
    about access add after all also and announcing any appendix are as ask asked at attn before both but by call called cc chapter contact deliver did do does draft during each
    either email emailed enclosed every example figure find first follow for forward from get give given had has have hello her here hi hiring his how if in invite
    is it its join just last left let like likewise meet meeting message miss mr mrs ms mx dr prof rev my neither new next no nor not note notify of on one only open or other our page pay
    paid per please print re read remind reply report see sees send sent she he so some speak step such tell thank thanks that the their then there these they this those
    to today tomorrow two under update upon use using via visit was we welcome were what when where which while who whose why will with without write yes yesterday you your
    account address addendum agreement appointment assessment authorization balance benefits bill billing biography birthday case certificate chart claim client complaint
    contract customer decision deposition discharge employee estimate evaluation exhibit family form guardian history id interview invoice lease letter ltr manager
    medical member memo mortgage notes notice obituary order patient payment personnel photo policy profile progress proposal receipt record records referral refund release
    renewal request resident resume review signature signed statement student summary supervisor tenant testimony transcript trial visit
    january february march april may june july august september october november december monday tuesday wednesday thursday friday saturday sunday'''.split())
# First and last names that are also everyday words. Only one of each together counts: Summer Rivers, but not Summer Sale.
_WORD_FIRST = frozenset('''
    amber angel april art ash autumn basil bill blossom brandy bud buddy candy carol chance charity chase chastity cherry christian clay cliff colt coral cricket
    crystal daisy dale dawn dean destiny drew earl eve faith fern flint flora forest forrest frank gene genesis ginger glen grace grant guy happy harmony harry hazel
    heath heather heaven holly honor hope hunter iris ivory ivy jack jade jasmine jewel joy june justice king lance laurel liberty lily major mark marsh mason may melody
    mercy merry miles misty myrtle nick noble olive opal pat patience pearl penny pepper piper poppy precious prince princess promise prudence queen rain randy raven
    ray reed rich river rob robin rocky rose rowan royal ruby rusty saffron sage sandy scarlet scout serenity sierra skip sky sonny stormy sue summer sunny tad temperance
    tiffany trace trinity trip unity victor viola violet ward wade will willow winter woody wren'''.split())
_WORD_LAST = frozenset('''
    abbot archer bacon bailey baker banks barber barker barrow beach bean beck bell berry best birch bird bishop black blank bliss bloom bolt bond booker booth bowman
    boyd branch bridges brook brooks brown buck burns bush butcher butler carpenter carter case cash castle chambers chase cherry church clay cook cooper crane cross
    dale day dean decker diamond dove downs drake draper dyer east english farmer farrow field fields finch fish fisher flood flowers ford forest foster fountain fowler
    fox france freeman french friend frost fuller gamble garland garner gates glass glover gold good goodman grace grant graves gray green greene grey griffin gross
    hale hall hammer hammond hand hardy hare harper hart hawk hawkins hayes head heath hedges hill hills holiday holland hood hooks hope hunt hunter jewel jordan joy judge
    keen key keys king kitchen knight knights lamb land lane law lawless leaf little lock london long love low lowe lynch major mann marks marsh marshall mason masters
    may mayor meadows mercer merchant miller mills minor money moody moon moore moss nail newman noble north oaks page pace painter palmer park parker parks parish
    peacock penny perch pickle pike piper poole pope porter post potter pound powder power powers pratt price prince pruitt quick rains ray read redman reed rhodes rice rich
    rider rivers roach robin roe roots rose rush sage sands savage sawyer self sharp sheets shepherd shields short silver singer singleton skinner slaughter small smart
    smith snow spears spring sparks star steel stern stone storm street strong summer summers swan sweet swift tanner taylor temple thorn thorne tinker towns turner
    underwood vale vine wade walker wall walls ward ware washington waters weaver webb webster weeks wells west whale wheeler white wild wilder winter winters wise wolf
    wood woods wren wright young'''.split())
# One unusual word alone may be a product or a town, so it counts only where the sentence speaks of a person.
_DOES = ('(?:said|says|told|tells|asked|asks|called|calls|wrote|writes|spoke|speaks|replied|answered|agreed|agrees|apologized|complained|explained|emailed|texted|phoned|signed|visited'
         '|arrived|lives|lived|moved|resigned|retired|married|died|thinks|believes|wants|wanted|forgot|remembers|remembered|prefers|refused|refuses|promised|admitted|denied|confirmed'
         '|declined|smiled|cried|laughed|graduated|testified)')
_ASIDE = r"(?:(?:also|already|never|then|later|has|had|will|just|still|recently|and I|and we)[ ])?"
_ALONE = re.compile(rf"(?<![\w'@/.\\-])(?P<a>{_CAPITAL})(?=[ ]{_ASIDE}{_DOES}\b|,[ ](?:who|whom|whose|aged?|\d{{1,3}},)[ ])"
                    rf"|\b(?i:told|tell|asked|ask|met|helped|invited|hired|fired|thanked|contacted|emailed|texted|remind|reminded|thanks to|thank you|married to|named|speak (?:to|with)|spoke (?:to|with)"
                    rf"|talked (?:to|with))[ ](?P<b>{_CAPITAL})(?![\w@/\\]|-\w|\.\w|[ ](?-i:[A-Z]))")
_ONE = re.compile(rf"(?<![\w'@/.\\-]){_CAPITAL}(?![\w@/\\]|-\w|\.\w|[(]\w*[)]?;)")
_ENDINGS = (("'s", ''), ('s', ''), ('es', ''), ('ies', 'y'), ('ing', ''), ('ing', 'e'), ('ed', ''), ('ed', 'e'), ('d', ''), ('er', ''), ('er', 'e'), ('est', ''),
            ('ly', ''), ('ness', ''), ('iness', 'y'), ('less', ''), ('able', ''), ('ization', 'ize'), ('ization', ''), ('ize', ''))
_PREFIXES = ('un', 're', 'non', 'pre', 'sub', 'co', 'over', 'under', 'multi', 'anti', 'inter', 'mis', 'semi')


@lru_cache(maxsize=1)
def _dictionary():
    """The English words that come with the name model (from WordNet), in lower case."""
    import en_core_web_sm
    from spacy.lookups import Lookups
    folder = next(Path(en_core_web_sm.__file__).parent.glob('en_core_web_sm-*'))
    lookups = Lookups().from_bytes((folder / 'lemmatizer' / 'lookups' / 'lookups.bin').read_bytes())
    words = set(_model().Defaults.stop_words)
    for table in ('lemma_index', 'lemma_exc'):
        for entries in lookups.get_table(table).values():
            words.update(entries)
    return frozenset(words)


@lru_cache(maxsize=1)
def _first_names():
    """First names given to children in the United States (see scripts/build_first_names.py), in lower case."""
    return frozenset((Path(__file__).parent / 'first_names.txt').read_text(encoding='ascii').split())


@lru_cache(maxsize=50000)
def _ordinary(word):
    """True for an English word in any common form, a company everyone knows, or an abbreviation."""
    if '-' in word:
        return all(len(part) < 4 and part.islower() or _ordinary(part) for part in word.split('-') if part)
    word, words = word.casefold(), _dictionary()
    if word in words or word in _KNOWN or len(word) < 2:
        return True
    bases = {word[:-len(old)] + new for old, new in _ENDINGS if word.endswith(old) and len(word) - len(old) > 2}
    bases |= {base[:-1] for base in bases if len(base) > 3 and base[-1] == base[-2]}  # shipping, shipp, ship
    if any(base in words or base in _KNOWN for base in bases):
        return True
    return any(word.startswith(prefix) and len(word) - len(prefix) > 3 and (word[len(prefix):] in words) for prefix in _PREFIXES)


def unusual_names(text):
    """Return (start, end) of names that the model may not know."""
    found = []
    for run in _RUN.finditer(text):
        words = [(run.start() + word.start(), run.start() + word.end(), word.group()) for word in re.finditer(r'[^ ]+', run.group())]
        while words and words[0][2].casefold() in _BESIDE:
            words.pop(0)
        while words and words[-1][2].casefold().removesuffix("'s") in _BESIDE:
            words.pop()
        if len(words) < 2 or words[-1][2].casefold() in _NOT_PEOPLE or words[0][2].casefold() in _KNOWN | _PLACES:
            continue
        upper = all(word.isupper() for _, _, word in words)
        unknown = [word for _, _, word in words if len(word) > 2 and word[0].isupper() and not _ordinary(word)]
        if any(not upper and (word.isupper() and len(word) > 1 or word[0].isupper() and not all(_WHOLE_NAME.fullmatch(part) for part in word.split('-')))
               for _, _, word in words if not word.endswith('.')):
            continue  # Abbreviations and names of programs, such as GPU or PowerShell.
        both = [word.casefold() for _, _, word in words if not word.endswith('.')]
        if (any(len(word) > 4 or not upper for word in unknown)
                or len(both) == 2 and both[0] != both[1] and both[0] in _WORD_FIRST and both[1] in _WORD_LAST):
            found.append((words[0][0], words[-1][1]))
    for match in _ALONE.finditer(text):
        word = match.group(match.lastgroup)
        if len(word) > 2 and not word.isupper() and word.casefold() not in _BESIDE and _WHOLE_NAME.fullmatch(word) and not _ordinary(word):
            found.append(match.span(match.lastgroup))
    for match in _ONE.finditer(text):  # One word with a capital letter that is a first name, and in no dictionary.
        word = match.group()
        if not word.isupper() and word.casefold() in _first_names() and word.casefold() not in _BESIDE | _KNOWN | _PLACES and not _ordinary(word):
            found.append(match.span())
    return found


# Someone in a hurry types "Maria lopez" or "maria Lopez". The word beside a found name belongs to it when no dictionary has it.
_NEXT = re.compile(rf"[ ](?P<w>(?:{_SMALL}[ ])?[^\W\d_][\w'-]*)(?![\w@/\\]|\.\w)")
_PREVIOUS = re.compile(r"(?<![\w@/.\\'-])[^\W\d_][\w'-]*(?=[ ]\Z)")
_SMALL_WORDS = frozenset(_SMALL[3:-1].replace('|', ' ').split())
# Not in the dictionary, and still not a name: endings of names, short forms, and words typed without their apostrophe.
_SHORT = frozenset('''
    abt aka approx apt arent asap attn btw cant cellphone cntr couldnt dba didnt dnt doesnt dont dept dob ect esq et etc ext fka fwd fyi hadnt hasnt havent
    ii iii isnt iv jr lpn mgr misc msg nka pls postop preop pts pt recd req rn rsvp shouldnt sr ssn tbd tel thru txt versus vm vs wasnt werent whos wont
    wouldnt'''.split())
_TYPED_VERB = re.compile(r"[a-z]{3,}(?<![me])ed|.*(?:n't|'(?:s|d|ll|re|ve|m))")
_LAST_HERE = _WORD_LAST | _WORD_FIRST | _SMALL_WORDS


def _name_like(word):
    word = word.casefold()
    return len(word) > 2 and word not in _SHORT and word not in _BESIDE and not _TYPED_VERB.fullmatch(word) and not _ordinary(word)


def _people_among(names):
    """Ask the model about these names again, now with capital letters. Return the ones that it takes for a person."""
    names, texts = sorted(names), []
    for name in names:
        name = ' '.join(word if word.casefold() in _SMALL_WORDS else word[:1].upper() + word[1:].lower() for word in name.split())
        texts += [(before + name + after, (len(before), len(before + name))) for before, after in (('', ' called yesterday.'), ('I spoke with ', ' about it.'))]
    with _lock:
        answers = [any(ent.label_ == 'PERSON' and ent.start_char <= start and ent.end_char >= end for ent in doc.ents)
                   for doc, (start, end) in _model().pipe(texts, as_tuples=True, batch_size=256)]
    return {name for number, name in enumerate(names) if any(answers[2 * number:2 * number + 2])}


# Words around a name that say a person is meant, for names typed with no capital letter at all: "dr. precious alabaxter".
_TITLE = re.compile(r"(?<![\w.'@/-])(?<!\d[ ])(?:(?:mr|mrs|ms|mx|dr|prof|rev)\.|mr|mrs|ms|dr)[ ]+(?=[^\W\d_])", re.I)
_HELLO = re.compile(r"(?<![^\n\x00])[ \t]*(?:dear|hi|hello|hey)[ ]+(?=[^\W\d_])", re.I)
# What stands right behind a name in a list of contacts: a birth date, a phone number or an email address.
_CONTACT = re.compile(r"(?<![\w.+-])(?:(?:dob|d\.o\.b|date of birth|birth ?date)\b|(?:\+?1[ .-]?)?(?:\(\d{3}\)|\d{3})[ .-]?\d{3}[ .-]?\d{4}(?!\w)|[\w.+-]{1,64}@[\w-]{1,63}\.\w)", re.I)
_STREET_BEFORE = re.compile(r"\d[\w-]*(?:[ ][\w.'-]+){1,4}[ ]\Z")
_WORDS_AHEAD = re.compile(r"[^\W\d_][\w'-]{0,40}(?![\w@/\\]|\.\w)(?:[ ][^\W\d_][\w'-]{0,40}(?![\w@/\\]|\.\w)){0,3}")
_WORDS_BEHIND = re.compile(r"(?<![\w'@/.\\-])(?P<v>[^\W\d_][\w'-]{0,40}(?:[ ][^\W\d_][\w'-]{0,40}){1,3}?)[ \t]{0,3}[,;:(<|/-]?[ \t]{0,3}[\n\x00]?[ \t]{0,3}"
                           r"(?:(?<![\w'-])(?:tel|phone|ph|cell|mobile|e-?mail)[.:]{0,2}[ \t]{1,3})?[(<]?\Z", re.I)
_NO_NAME = _BESIDE | _SHORT | _NOT_PEOPLE | frozenset('bud buddy cell desk email fax front home landlord line main mobile neighbor number phone sweetheart tel voicemail work'.split())

# In a sentence: "spoke with precious alabaxter about it", "precious alabaxter called".
_LEAD = re.compile(r"(?<![\w'-])(?:told|tell|asked|ask|met(?: with)?|helped|invited|hired|fired|thanked|contacted|emailed|texted|called|remind|reminded|thanks to|thank you|married to|named"
                   r"|(?:speak|spoke|talk|talked|meet|meeting|visit|visited|appointment) (?:to|with)|signed by|filed by|sent by|written by|requested by|letter from|claim from|call from|email from|message from)"
                   r"[ ](?=[^\W\d_])", re.I)
_VERB = re.compile(rf"(?<=[\w'-])[ ]{_ASIDE}{_DOES}\b", re.I)
# A form that asks for a name and nothing else. What follows is a name even when it is made of everyday words.
_NAME_FIELD = re.compile(rf"(?:\A|(?<=[\n\x00;|,.(]))[ \t]*(?:(?:{_PERSON_WORDS}|full|first|last|middle|maiden|legal|given|family|preferred)(?:'s)?[ ]){{0,2}}(?:sur)?name[ \t]*[:=][ \t]*"
                         r"(?P<v>[^\W\d_][\w'-]{0,40}(?:[ ][^\W\d_][\w'-]{0,40}){0,3})(?=[ \t]*(?:[\n\r\x00;,|(]|\.(?!\w)|\Z))", re.I)
_NO_FIELD = _BESIDE | _SHORT | _NOT_PEOPLE | frozenset('''
    above anonymous applicable available below blank confidential declined field hidden illegible missing na nil none null omitted pending private provided redacted required
    same signature unclear unknown unnamed unreadable unsure withheld'''.split())


_SMALL_PAIR = re.compile(rf"(?<![\w'@/.\\-])(?=(?P<a>[^\W\d_A-Z][^\W\d_A-Z]{{2,20}})[ ](?P<b>(?:{_SMALL}[ ])?[^\W\d_A-Z](?-i:[^\W\d_A-Z]|['-])*)(?![\w@/\\]|\.\w))")


def _cued(text):
    """Yield lists of (start, end) that may be a name because of the words around them, the longest first."""
    def until_stop(words):
        count = next((number for number, word in enumerate(words) if word.group().casefold() in _NO_NAME), len(words))
        return words[:count]
    for match in _TITLE.finditer(text):
        ahead = _WORDS_AHEAD.match(text, match.end())
        if not ahead or match.group()[:2].casefold() == 'dr' and _STREET_BEFORE.search(text, max(0, match.start() - 80), match.start()):
            continue  # "12 Oak Dr Phoenix" is an address.
        words = until_stop(list(re.compile('[^ ]+').finditer(text, *ahead.span())))
        yield [(words[0].start(), word.end()) for word in reversed(words)]
    for match in _LEAD.finditer(text):
        ahead = _WORDS_AHEAD.match(text, match.end())
        words = until_stop(list(re.compile('[^ ]+').finditer(text, *ahead.span()))) if ahead else []
        yield [(words[0].start(), word.end()) for word in reversed(words[1:])]
    for match in _VERB.finditer(text):
        behind = _WORDS_BEHIND.search(text, max(0, match.start() - 200), match.start())
        if behind:
            words = until_stop(list(re.compile('[^ ]+').finditer(text, *behind.span('v')))[::-1])
            yield [(word.start(), words[0].end()) for word in words[:0:-1]]
    for match in _HELLO.finditer(text):
        ahead = _WORDS_AHEAD.match(text, match.end())
        if ahead and re.compile(r'[ ]*(?:[,:!\n\x00]|\Z)').match(text, ahead.end()) and not any(word in _NO_NAME for word in ahead.group().casefold().split()):
            yield [ahead.span()]
    for match in _CONTACT.finditer(text):
        behind = _WORDS_BEHIND.search(text, max(0, match.start() - 200), match.start())
        if behind:
            words = until_stop(list(re.compile('[^ ]+').finditer(text, *behind.span('v')))[::-1])
            yield [(word.start(), words[0].end()) for word in words[:0:-1]]


_PAIR = re.compile(rf"(?<![\w'@/.\\-])(?=(?P<a>[^\W\d_][\w'-]*)[ ](?P<b>[^\W\d_][\w'-]*)(?![\w@/\\]|\.\w))")


def rest_of_names(text, people, values=(), others=()):
    """Return (start, end) of names that go on beside a found one, in small letters or odd capitals.

    people holds the spans found so far. values holds the spans behind labels such as "Patient:", where a name is
    expected, so a last name that is also a word, such as "stone", counts there too. others holds the spans of places
    and groups, because the model takes some first names for one.
    """
    maybe = []  # Each with the names that the model has to take for a person first.
    for start, end in sorted(people):
        if '\n' in text[start:end]:
            continue
        first, last = start, end
        for _ in range(2):
            match = _NEXT.match(text, last)
            if not match or not _name_like(match.group('w').split()[-1]):
                break
            last = match.end()
        before = _PREVIOUS.search(text, max(0, first - 60), first)
        if before and not before.group().istitle() and _name_like(before.group()):
            first = before.start()
        if (first, last) != (start, end):
            maybe.append((first, last, {text[first:last]}))
    for pair in _PAIR.finditer(text):  # The model did not see a person, or saw a place. Ask it about the two words together.
        first, second = pair.group('a'), pair.group('b')
        if (first[0].isupper() != second[0].isupper() and not second.isupper() and first.casefold() not in _BESIDE
                and (first[0].isupper() or _name_like(first)) and _name_like(second)):
            maybe.append((pair.start('a'), pair.end('b'), {f'{first} {second}'} if _name_like(first) else {first, f'{first} {second}'}))
    sure = _people_among(set().union(*(names for _, _, names in maybe)))
    found = [(start, end) for start, end, names in maybe if names <= sure]
    covered = bytearray(len(text))
    for start, end in (*people, *found, *others):
        covered[start:end] = b'\1' * (end - start)
    maybe = []  # Each with the spans to try in turn, and for each the sets of words that the model has to take for a person.

    def consider(choices, cued=False):
        ready = []
        for start, end in choices:
            words = [(start + word.start(), start + word.end(), word.group().casefold()) for word in re.finditer('[^ ]+', text[start:end])]
            small = [word for first, last, word in words if not all(covered[first:last])]
            if not small:
                break
            if any(word in _SHORT or word in _BESIDE or word in _NOT_PEOPLE for word in small):
                continue
            sets = []
            if not any(text[first].isupper() for first, _, _ in words):
                # Typed with no capital letter. Such a name begins and ends with words that are in no dictionary, or that the model
                # or the lists above know as names.
                sets.append({word for number, word in ((0, words[0][2]), (-1, words[-1][2])) if word in small and word not in _LAST_HERE and _ordinary(word)
                             and (number or word not in _first_names())})
            elif cued:
                continue  # Names with capital letters are found without these cues.
            elif len(small) < len(words) and all(not _ordinary(word) or word in _LAST_HERE for word in small):
                sets.append(set())
            if any(not _ordinary(word) for word in small):
                sets.append({text[start:end]} if any(_ordinary(word) for word in small) else set())
            ready.append((start, end, sets))
        if ready:
            maybe.append(ready)
    for value_start, value_end in values:
        for piece in re.finditer(r"[^\W\d_][\w'-]*(?:[ ][^\W\d_](?:[\w'-]*|\.)){1,3}", text[value_start:value_end]):
            consider([(value_start + piece.start(), value_start + piece.end())])
    for choices in _cued(text):
        consider(choices, cued=True)
    for match in _SMALL_PAIR.finditer(text):  # With no clue beside it, the first word has to be a first name, and the last one in no dictionary.
        if match.group('a') in _first_names() and _name_like(match.group('b').split()[-1]) and not any(covered[match.start('a'):match.end('b')]):
            found.append((match.start('a'), match.end('b')))
    for match in _NAME_FIELD.finditer(text):
        if not _NO_FIELD & set(match.group('v').casefold().split()) and not any(letter.isupper() for letter in match.group('v')):
            found.append(match.span('v'))
    sure = _people_among({name for choices in maybe for _, _, sets in choices for names in sets for name in names})
    for choices in maybe:
        found += [(start, end) for start, end, sets in choices if any(names <= sure for names in sets)][:1]
    return found


def entities(text):
    """Return (start, end, kind) of the people, places and groups in a text."""
    if len(text) > 1000000:
        raise ValueError('Automatic name detection supports at most 1,000,000 characters per text block. Split this content before processing.')
    spans = set()
    with _lock:
        model = _model()
        # Overlap avoids dropping names cut by a processing boundary.
        for start in range(0, len(text), 49000):
            doc = model(text[start:start+50000])
            for ent in doc.ents:
                kind = KINDS.get(ent.label_)
                if not kind or ent.text.strip().casefold() in GENERAL:
                    continue
                # Preserve these labels only when immediately followed by a colon.
                if ent.text.strip().casefold() in LABELS and text[start+ent.end_char:].lstrip().startswith(':'):
                    continue
                spans.add((start+ent.start_char,start+ent.end_char,kind))
    return sorted(spans)
