# Copyright 2026 Marco Armijo (R-Mijo)
# SPDX-License-Identifier: Apache-2.0
"""Build scrubbee/first_names.txt from the national baby names file of the US Social Security Administration.

    python scripts/build_first_names.py names.zip

The file lists first names only, with nothing about any person. Needs the English name model, which brings the dictionary.
"""
from collections import Counter
from pathlib import Path
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scrubbee.names import _NO_FIELD, _dictionary, _ordinary  # noqa: E402

RARE, WORD = 100, 1000  # Births since 1880 that a name needs, and the same for one that is also an everyday word.
NOT_NAMES = {'baby', 'child', 'doctor', 'infant', 'said', 'unknown', 'young'}  # Entered where a child had no name yet, or too common as words.


def main(source):
    births = Counter()
    with zipfile.ZipFile(source) as archive:
        for name in archive.namelist():
            if name.startswith('yob') and name.endswith('.txt'):
                for line in archive.read(name).decode('ascii').split():
                    first, _, count = line.split(',')
                    births[first.casefold()] += int(count)
    _dictionary()
    names = sorted(name for name, count in births.items() if len(name) > 2 and name not in NOT_NAMES | _NO_FIELD and count >= (WORD if _ordinary(name) else RARE))
    target = ROOT / 'scrubbee' / 'first_names.txt'
    target.write_text('\n'.join(names) + '\n', encoding='ascii', newline='\n')
    print(len(names), 'names,', target.stat().st_size, 'bytes')


if __name__ == '__main__':
    main(sys.argv[1])
