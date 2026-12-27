# Automatic document preparation

Scrubbee can automatically prepare a supported file when it is selected or dropped into the local app, and prepare pasted text after a short pause. Review and download are deliberate actions. Names no longer need to be typed one by one when the English recognition model is installed.

## One-time local setup

The Windows app (`Scrubbee.exe`) needs no setup. To run from source, use Python 3.11 or newer. In the repository folder:

```sh
python -m venv .venv
```

On Windows, run `Install Automatic Names.cmd`, then `Start Scrubbee.cmd`. The installer creates its own environment, installs the optional names package and downloads the English model. On macOS/Linux:

```sh
.venv/bin/python -m pip install '.[names]'
.venv/bin/python -m spacy download en_core_web_sm
.venv/bin/python -m scrubbee ui
```

Installation needs internet. Subsequent name recognition is local. The page says so when the model is not installed; a requested name scan fails visibly if its model cannot load. It never silently downgrades a requested name scan to pattern matching.

## Daily workflow

1. Open the local app. There is nothing to set.
2. Drop a PDF, Office file, email, text file, scan or photo. No list of names is required.
3. Read the result. Highlight anything that was missed, and click anything that should be visible. Then copy or save it. For Word files, inspect the saved document before sharing.

CLI automation: `python -m scrubbee scrub note.docx --all` hides everything Scrubbee can find; `--auto-names` adds only names to the basic patterns. Use unique output and map names for each run. Originals are never overwritten. Existing unsupported-format and document-structure checks still apply.

## Detection versus encryption

The local spaCy English model recognizes people, places, and nationalities, religions or political groups. Addresses, birth dates, ages, traits and labeled values are found by how they are written. Name detection is statistical; it can miss unfamiliar, ambiguous or non-English names and can incorrectly classify ordinary words. Optional custom terms remain useful. It is not automatic detection of every identifier, guaranteed anonymization or a compliance certification. A single text block is limited to 1,000,000 characters with automatic names enabled.

Scrubbee substitutes placeholders and keeps a private restoration map. That map is plaintext, not encrypted, unless you lock it with a password when you save it (`--encrypt-map` on the command line, which asks for the password). There is no way to recover a forgotten password. Permanent non-reversible redaction is a separate future capability; it is not implied by the word "scrub."

Custom terms match without regard to capitalization. A term beginning or ending in a word character must have a word boundary at that edge, so `Art` matches a standalone name without changing `started`, `chart`, or `Art_2`. Enter the full identifier you want replaced; custom terms are no longer arbitrary substrings inside longer words or identifiers. Punctuation is treated literally. Distinct spellings such as `Art`, `ART` and `art` receive separate placeholders so restoration preserves their exact original capitalization. This behavior also applies across formatting runs in supported Word documents.

The optional spaCy software and downloaded model keep their own licenses. Scrubbee's license does not cover them. See [spaCy model installation](https://spacy.io/usage/models) and the installed model's metadata for license and evaluation details.
