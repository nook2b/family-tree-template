#!/usr/bin/env python3
"""Выгружает древо в GEDCOM 5.5.1 для родословных программ (Gramps и другие). В сеть не выходит.

  python3 tools/export_gedcom.py                 файл family.ged в корне (в git не попадает)
  python3 tools/export_gedcom.py -o путь.ged

Правила (.claude/skills/ex-ussr-kinship-research/references/gedcom.md):
- только семья: кандидаты и связи-гипотезы остаются в реестрах;
- про живых и возможно живых ничего, кроме пола и места в древе: ни имени, ни дат, ни мест;
- даты «по старому стилю» помечаются юлианским календарём и не пересчитываются.
"""
import argparse
import json
import re
from pathlib import Path

from build_tree import ROOT, load, split

MONTHS = "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split()
HIDDEN = "Скрыт (жив или возможно жив)"


def date(text):
    """Дата GEDCOM и остаток строки после запятой (место смерти). Нераспознанное — None."""
    if not text or text.startswith("неизвестно") or text == "жив":
        return None, ""
    head, _, place = text.partition(", ")
    julian = "@#DJULIAN@ " if re.search(r"ст\. ст\.|старый стиль", head) else ""
    about = "ABT " if head.startswith("около") else ""
    if m := re.search(r"\b(\d\d)\.(\d\d)\.(\d{4})\b", head):
        value = f"{int(m[1])} {MONTHS[int(m[2]) - 1]} {m[3]}"
    elif m := re.search(r"\b(1[6-9]\d\d|20\d\d)\b", head):
        value = m[1]
    else:
        return None, ""
    return julian + about + value, place.strip()


def lines(level, tag, text):
    """Длинный текст режется на CONC: в строке GEDCOM 5.5.1 не больше 255 байт."""
    text = " ".join(str(text).split()).replace("@", "@@")
    parts = []
    while len(text) > 100:
        cut = 100
        while cut > 1 and " " in (text[cut - 1], text[cut]):
            cut -= 1
        parts.append(text[:cut])
        text = text[cut:]
    parts.append(text)
    return [f"{level} {tag} {parts[0]}"] + [f"{level + 1} CONC {p}" for p in parts[1:]]


def names_hidden(notes, hidden, visible):
    """Проверка «есть ли в подписи имя скрытого человека», в любом падеже. Тёзки видимых не в счёт."""
    given = lambda i: notes["people"][i]["name"].split(",")[0].split("(")[0].split()
    patterns = []
    for i in sorted(hidden):
        words = given(i)
        if len(words) > 1:
            pattern = r"\w* ".join(w[:-1] if len(w) > 3 else w for w in words) + r"\w*"
            if not any(re.search(pattern, " ".join(given(v))) for v in visible):
                patterns.append(pattern)
    return lambda text: any(re.search(x, text) for x in patterns)


def export(tables, notes):
    persons, rels = tables["person-register"], tables["relationship-register"]
    sources = tables["artifact-register"]
    family = {i: p for i, p in persons.items() if p["candidate_status"] == "семья"}
    hidden = {i for i, p in family.items() if p["living_status"] != "deceased"}
    info = notes["people"]
    links = [r for r in rels.values() if r["relationship_type"] == "parent"
             and r["status"] in ("single-source", "corroborated")
             and r["person_a_id"] in family and r["person_b_id"] in family]

    units = {}
    for r in links:
        units.setdefault(r["person_b_id"], []).append(r)
    families = {}
    for child, rs in units.items():
        families.setdefault(tuple(sorted(r["person_a_id"] for r in rs)), []).append(child)
    families = {f"@F{n}@": v for n, v in enumerate(sorted(families.items()), 1)}

    used, ref = [], lambda i: "@" + i.replace("-", "") + "@"

    def cite(level, ids):
        out = []
        for a in ids:
            if a not in sources:
                continue
            used.append(a) if a not in used else None
            out.append(f"{level} SOUR {ref(a)}")
        return out

    body = []
    for i, p in family.items():
        body.append(f"0 {ref(i)} INDI")
        n = info[i]
        if i in hidden:
            body += [f"1 NAME {HIDDEN}", f"1 SEX {'M' if n['sex'] == 'м' else 'F'}", "1 RESN privacy"]
        else:
            given = n["name"].split(",")[0]
            surname = "" if "неизвест" in n["surname"] else n["surname"]
            body += [f"1 NAME {given} /{surname}/", f"1 SEX {'M' if n['sex'] == 'м' else 'F'}", f"1 REFN {i}"]
            for tag, field in (("BIRT", "birth_estimate"), ("DEAT", "death_estimate")):
                value, place = date(p[field])
                if value or (tag == "DEAT"):
                    body.append(f"1 {tag}" if value else f"1 {tag} Y")
                    if value:
                        body.append(f"2 DATE {value}")
                    if place:
                        body += lines(2, "PLAC", place)
                if p[field] and not re.fullmatch(r"неизвестно|жив|(\d\d\.\d\d\.)?\d{4}(, .+)?", p[field]):
                    body += lines(1, "NOTE", f"{'Рождение' if tag == 'BIRT' else 'Смерть'} в реестре: {p[field]}")
            if p["places"] and not p["places"].startswith("неизвестно"):
                body += lines(1, "NOTE", f"Места: {p['places']}")
            body += cite(1, split(p["source_artifact_ids"]))
        body += [f"1 FAMS {f}" for f, (pair, _) in families.items() if i in pair]
        body += [f"1 FAMC {f}" for f, (_, kids) in families.items() if i in kids]

    for f, (pair, kids) in families.items():
        body.append(f"0 {f} FAM")
        taken = set()
        for parent in pair:
            role = "HUSB" if info[parent]["sex"] == "м" else "WIFE"
            if role not in taken:
                body.append(f"1 {role} {ref(parent)}")
                taken.add(role)
        body += [f"1 CHIL {ref(k)}" for k in kids]
        for k in kids:
            for r in units[k]:
                if k in hidden or r["person_a_id"] in hidden:
                    continue
                word = "два источника" if r["status"] == "corroborated" else "один источник"
                body += lines(1, "NOTE", f"Связь {r['relationship_id']}: {word}.")
                body += cite(1, split(r["supporting_artifact_ids"]))

    private = names_hidden(notes, hidden, set(family) - hidden)
    records = []
    for a in used:
        records.append(f"0 {ref(a)} SOUR")
        # короткие названия из древа: в названиях реестра есть имена файлов и живых людей
        title = notes["sources"].get(a, "")
        records += lines(1, "TITL", f"{a}. {title if title and not private(title) else 'Источник из реестра архива'}")
        if sources[a]["archival_reference"] and sources[a]["originality"] != "testimony":
            records += lines(1, "NOTE", sources[a]["archival_reference"])

    head = ["0 HEAD", "1 SOUR FAMILY_TREE", "1 SUBM @SUBM@", "1 GEDC", "2 VERS 5.5.1",
            "2 FORM LINEAGE-LINKED", "1 CHAR UTF-8", "0 @SUBM@ SUBM", "1 NAME Family archive"]
    text = "\r\n".join(head + body + records + ["0 TRLR"]) + "\r\n"
    return text, {"people": len(family), "hidden": len(hidden), "families": len(families), "sources": len(used)}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-o", "--out", default=str(ROOT / "family.ged"))
    args = ap.parse_args()
    notes = json.loads((ROOT / "tree/notes.json").read_text(encoding="utf-8"))
    text, s = export(load([]), notes)
    Path(args.out).write_bytes(text.encode("utf-8"))
    print(f"{args.out}: людей {s['people']} (из них скрыты {s['hidden']}), семей {s['families']}, источников {s['sources']}")


if __name__ == "__main__":
    main()
