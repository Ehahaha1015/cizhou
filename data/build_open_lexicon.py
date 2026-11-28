"""Build the bundled TSV from the releases in OPEN-LEXICON.md."""
import argparse
import gzip
from pathlib import Path
import re
import tarfile
import unicodedata
import xml.etree.ElementTree as ET

TEI = {"t": "http://www.tei-c.org/ns/1.0"}
CEDICT_ENTRY = re.compile(r"^(\S+)\s+(\S+)\s+\[\[?(.*?)\]\]?\s+/(.*)/$")
ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")
TERM_BYTES = 120
DEFINITION_BYTES = 6000


def clean(value):
    return " ".join(unicodedata.normalize("NFC", value).split())


def local_key(word):
    return word.translate(ASCII_LOWER)


def has_control(text):
    return any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in text)


def append(rows, word, meanings):
    word = clean(word)
    if not word or len(word.encode()) > TERM_BYTES or has_control(word):
        return
    key = local_key(word)
    _, senses = rows.setdefault(key, (word, {}))
    for meaning in meanings:
        meaning = clean(meaning)
        if meaning and not has_control(meaning):
            senses[meaning] = None


def cedict(path):
    rows = {}
    with gzip.open(path, "rt", encoding="utf-8-sig") as archive:
        for line in archive:
            if not line.strip() or line.startswith("#"):
                continue
            match = CEDICT_ENTRY.fullmatch(line.rstrip("\r\n"))
            if match is None:
                raise ValueError("Unexpected CC-CEDICT row: " + line)
            traditional, simplified, _, glosses = match.groups()
            definitions = glosses.split("/")
            append(rows, simplified, definitions)
            if traditional != simplified:
                append(rows, traditional, definitions)
    return rows


def freedict(path):
    rows = {}
    with tarfile.open(path, "r:xz") as archive, archive.extractfile("eng-zho/eng-zho.tei") as data:
        for _, entry in ET.iterparse(data):
            if entry.tag != f"{{{TEI['t']}}}entry":
                continue
            meanings = []
            for quote in entry.findall(".//t:cit[@type='trans']/t:quote", TEI):
                value = "".join(quote.itertext())
                if re.search(r"[\u3400-\u9fff\U00020000-\U000323af]", value):
                    meanings.append(value)
            if meanings:
                for orth in entry.findall("./t:form/t:orth", TEI):
                    append(rows, "".join(orth.itertext()), meanings)
            entry.clear()
    return rows


def write_rows(out, direction, rows, original):
    count = 0
    for key, (term, senses) in sorted(rows.items()):
        if (direction, key) in original or not senses:
            continue
        delimiter = " / " if direction == "zh-en" else "；"
        definition = delimiter.join(senses)
        if len(definition.encode()) > DEFINITION_BYTES:
            raise ValueError(f"Definition exceeds server field limit: {term}")
        out.write(f"{direction}\t{term}\t{definition}\t\n")
        count += 1
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cedict", type=Path)
    parser.add_argument("freedict", type=Path)
    args = parser.parse_args()
    data = Path(__file__).resolve().parent
    original = set()
    for line in (data / "dictionary.tsv").read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            direction, term, *_ = line.split("\t")
            original.add((direction, local_key(term)))
    combined = data / "open-lexicon.tsv"
    pending = combined.with_suffix(".tmp")
    with pending.open("w", encoding="utf-8", newline="\n") as out:
        out.write("# Derived from CC-CEDICT and FreeDict+WikDict. See OPEN-LEXICON.md.\n")
        print("zh-en", write_rows(out, "zh-en", cedict(args.cedict), original))
        print("en-zh", write_rows(out, "en-zh", freedict(args.freedict), original))
    pending.replace(combined)


if __name__ == "__main__":
    main()
