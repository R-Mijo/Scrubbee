![Product banner](docs/assets/banner.svg)

# Scrubbee

"The Digital Disguise" - A local privacy shield that masks names, numbers, and personal details before text is sent to cloud AI tools like ChatGPT, then restores them on your own device.

> **Human review is required.** Scrubbee misses things; the numbers are below. It is not a compliance tool, it has not been certified
> or independently tested, and using it does not make a document anonymous. Read every clean copy before you share it.

## Install

You need Python 3.11 or newer and about 500 MB of free space. On Windows, use Python 3.14 if you want to read scans and photos.
Internet is needed once, for the install.

**Windows**

```powershell
git clone https://github.com/R-Mijo/Scrubbee.git
cd Scrubbee
py -m venv .venv
.venv\Scripts\python -m pip install ".[names]"
.venv\Scripts\python -m spacy download en_core_web_sm
.venv\Scripts\python -m scrubbee ui
```

**Linux or macOS**

```sh
git clone https://github.com/R-Mijo/Scrubbee.git
cd Scrubbee
python3 -m venv .venv
.venv/bin/python -m pip install '.[names]'
.venv/bin/python -m spacy download en_core_web_sm
.venv/bin/python -m scrubbee ui
```

A page opens in your browser. Drop in a file or paste text, read the result, and fix it: highlight anything Scrubbee missed, and click
anything it should not have hidden. Then copy or save it. Try it with made-up data first.

The tests run on Windows and Linux. macOS has not been tested.

## What stays on your computer

- **Scrubbee itself is local.** It reads files on your computer and sends nothing over the internet. It has no account, no analytics and
  no online model. The page is served only to your own computer, at `127.0.0.1`.
- **How that was checked:** on Windows, an earlier packaged version ran with its network access blocked, and Windows logged no attempt
  by it to connect. On Linux, it cleaned a scanned PDF with no network at all.
- **The install is not offline.** It downloads Python packages and the English name model once.
- **The optional Claude extension is different.** It opens Scrubbee for you, and when you press **Send to Claude**, the clean copy goes
  to Claude, which runs online. Anything you missed goes with it. The original file and your key are not sent.
- **What you do with the clean copy is up to you.** Once you paste it somewhere, it is on that service.

## What it looks for

- Names of people and places, street addresses, ZIP codes with a state
- Email addresses, US phone numbers, Social Security numbers, card numbers, IP addresses, some API keys
- Birth dates and ages, and traits such as gender, race, religion and marital status
- Medical record, member, claim, policy, case, account and license numbers, when a word such as "claim" or "MRN" is next to them

It reads PDF, Word, Excel, PowerPoint, email, web pages, text, scans and photos. Word files stay Word files. Other types become plain text.

## What it misses

These counts come from made-up examples that were written for this project and kept apart while the code was improved. They are not an
independent test, and real documents are messier.

| Detail | Fully hidden |
| --- | --- |
| Unusual first and last names together | 461 of 470 |
| One unusual first name alone, such as "Itzel" | 16 of 50 |
| Names in small letters or odd capitals, after a label such as "Patient:" | 240 of 256 |
| The same in a sentence | 148 of 224 |
| US phone numbers, with or without dashes | 360 of 360 |
| Social Security numbers behind a label | 156 of 156 |
| Birth dates behind a label or "born" | 96 of 96 |
| Street addresses with a street word such as "Road" | 84 of 84 |
| Medical record numbers | 94 of 96 |
| Member or subscriber numbers | 84 of 84 |
| Claim, policy and case numbers | 240 of 240 |
| Account numbers | 60 of 72 |
| Driver license and plate numbers | 66 of 72 |

A full score here means that the patterns fit these examples. It does not mean that Scrubbee finds every one.

**Not hidden at all, so look for these yourself:**

- **Other dates:** admission, discharge, service, death, accident and hearing dates.
- **Health conditions, medicines and test results.**
- **Names of companies, hospitals and clinics.**
- **Numbers with no word next to them**, such as a member number alone on a line, or nine digits with no label.
- **Nicknames, initials, job titles and descriptions** that point to one person, such as "the mayor's daughter".
- **Many names in small letters in a sentence**, such as "Maria brown" or "maria lopez", and some names inside web addresses.
- **Handwriting**, and words that the text reader gets wrong in a poor scan.
- **Languages other than English**, and phone numbers outside the US.

It also hides some things that are not private, such as a product name that looks like a person's name.

## Known limitations and roadmap

- **No word list covers every name.** Rare, international and creative names can be missed, above all when they are typed in small letters
  or are also everyday words.
- **Clue words help, but they do not catch everything.** Scrubbee looks harder for a name after words such as "Name:", "Patient:", "Dear"
  and "Dr.", and right before a birth date, phone number or email address. A person must still read every clean copy before it is shared.
- **Planned, not built yet:** an optional second name model that runs offline, such as GLiNER, next to the spaCy model that Scrubbee
  already uses.

## The key

To put details back, Scrubbee needs the key, a file with the original values. Keep it private and never share it with the clean copy. The
key can be read by anyone who has it, unless you lock it with a password when you save it. Nobody can recover a forgotten password.

## Windows app

The Python install above is the main way to run Scrubbee. The scripts can also build a Windows app (`Scrubbee.exe`), but it is not
code-signed. Windows Smart App Control blocks unsigned apps like it, and other PCs can show a warning.

Smart App Control can also block parts of the Python install, because some Python packages contain unsigned files. Please leave it on. If
it blocks Scrubbee, use a different computer.

## Command line

```sh
python -m scrubbee scrub report.pdf --all
python -m scrubbee scrub note.docx --all --out clean.docx --vault key.json
python -m scrubbee restore reply.txt --vault key.json --out restored.txt
python -m unittest discover -s tests
```

Use the Python inside `.venv`, as in the install steps.

## How it is built

- **Local first:** a small Python server on `127.0.0.1` with checks on every request, and a single page with no outside scripts.
- **Three kinds of detection:** written patterns, the spaCy English name model, and a word list check for names the model does not know.
- **A final search:** a finished Word file is searched again for every hidden detail. If one is still in it, Scrubbee does not use it.
- **AI workflow:** the Claude extension lets a person stay in charge. Claude cannot pick a file, skip the review or read the key.

Built by Marco Armijo. AI helped.

Bug reports are welcome: see [how to contribute](CONTRIBUTING.md). Please use
made-up data only, and never attach a real document or key. More detail is in [docs/AUTOMATION.md](docs/AUTOMATION.md).

## License

[Apache License 2.0](LICENSE). Copyright 2026 Marco Armijo. The English text reader data in `scrubbee/ocr` comes from the Tesseract
project, also under Apache License 2.0; see [NOTICE](NOTICE). The installed packages keep their own licenses.
