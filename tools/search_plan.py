#!/usr/bin/env python3
"""Варианты имён и мест, карта проверенного и повтор сорвавшихся проверок.

Работает только с таблицами в case, в сеть не выходит.

  python3 tools/search_plan.py variants P-09     все написания для поиска
  python3 tools/search_plan.py due               что пора повторить сегодня
  python3 tools/search_plan.py next              что делать дальше, по приоритету
  python3 tools/search_plan.py update            обновить карту, реестр людей и контрольные суммы
  python3 tools/search_plan.py check             проверить, что таблицы согласованы
"""
import argparse
import csv
import hashlib
import io
import re
import sys
from datetime import date
from pathlib import Path

CASE = Path(__file__).resolve().parent.parent / "case"
MAP_MD = "01_Исследование/Карта_поиска.md"
SUMS = "SHA256SUMS.txt"

COVERAGE = {"checked": "проверено", "partial": "проверено частично", "blocked": "не открылось",
            "not-searched": "не искали", "request-only": "нужен запрос", "not-applicable": "не ищем"}
VARIANT = {"as-written": "так в документе", "reported": "со слов семьи", "index": "так в каталоге",
           "derived": "по правилу письма", "hypothesis": "предположение", "not-same": "НЕ ПУТАТЬ",
           "unknown": "неизвестно"}


def read(name):
    with open(CASE / name, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        data = list(reader)
    for n, row in enumerate(data, 2):
        if None in row or None in row.values():
            sys.exit(f"{name}: в строке {n} лишняя или пропущенная ячейка, проверьте запятые и кавычки")
    return reader.fieldnames, data


def rows(name):
    return read(name)[1]


def to_csv(fields, data):
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fields, lineterminator="\r\n")
    writer.writeheader()
    writer.writerows(data)
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def ids(value):
    return [x.strip() for x in value.split(";") if x.strip()]


def family_closed(person):
    """Члены семьи, которые живы или могут быть живы. Кандидаты из старых документов сюда не входят.

    Неизвестная судьба считается «возможно жив», пока не известно, что человек родился раньше 1920 года.
    """
    if person["living_status"] == "living":
        return True
    born = re.search(r"\b(1[6-9]\d\d|20\d\d)\b", person["birth_estimate"])
    return (person["living_status"] == "unknown" and person["candidate_status"] == "семья"
            and not (born and int(born[1]) < 1920))


def variants_for(pid):
    names = [r for r in rows("name-variants.csv") if pid in ids(r["person_ids"])]
    places = [r for r in rows("place-variants.csv") if pid in ids(r["person_ids"])]
    return names, places


def synced_persons():
    fields, persons = read("person-register.csv")
    for p in persons:
        names, _ = variants_for(p["person_id"])
        p["normalized_name_variants"] = "; ".join(
            dict.fromkeys(n["variant"] for n in names if n["status"] not in ("unknown", "not-same")))
    return to_csv(fields, persons)


def render():
    data = rows("coverage-map.csv")
    out = ["# Карта поиска", "",
           "Файл собран из `coverage-map.csv` командой `python3 tools/search_plan.py update`. Править надо таблицу, а не этот файл.",
           "", "Люди обозначены номерами из `person-register.csv`. Пустой ответ базы не доказывает, что записи нет.", "",
           "| Состояние | Строк |", "|---|---|"]
    for key, label in COVERAGE.items():
        out.append(f"| {label} | {sum(r['status'] == key for r in data)} |")
    first = [r for r in data if r["priority"] == "1"]
    out += ["", "## С чего начать", ""]
    out += [f"- **{r['source']}** ({', '.join(ids(r['person_ids']))}): {r['next_action']}. Кто: {r['who']}." for r in first]
    out += ["", "## Что повторить", "", "| Повторить с | Источник | Что случилось | Как |", "|---|---|---|---|"]
    for r in sorted((r for r in data if r["status"] == "blocked"), key=lambda r: r["retry_after"]):
        out.append(f"| {r['retry_after']} | {r['source']} | {r['blocker']} | {r['next_action']} |")
    for branch in dict.fromkeys(r["branch"] for r in data):
        out += ["", f"## {branch}", "", "| Люди | Источник | Что ищем | Состояние | Поиски | Дальше |", "|---|---|---|---|---|---|"]
        for r in (r for r in data if r["branch"] == branch):
            src = r["source"] + (f" ({r['reference']})" if r["reference"] else "")
            out.append(f"| {', '.join(ids(r['person_ids']))} | {src} | {r['question']} | {COVERAGE[r['status']]} "
                       f"| {', '.join(ids(r['search_ids']))} | {r['next_action']} |")
    return ("\n".join(out) + "\n").encode("utf-8")


def sums():
    old = (CASE / SUMS).read_text(encoding="utf-8").splitlines()
    names = {line.split("  ", 1)[1] for line in old if "  " in line}
    names |= {p.name for p in CASE.glob("*.csv")} | {MAP_MD}
    lines = [f"{hashlib.sha256((CASE / n).read_bytes()).hexdigest()}  {n}" for n in sorted(names)]
    return ("\n".join(lines) + "\n").encode("utf-8")


def problems():
    bad = []
    persons = {p["person_id"]: p for p in rows("person-register.csv")}
    artifacts = {a["artifact_id"] for a in rows("artifact-register.csv")}
    searches = {s["search_id"]: s for s in rows("search-log.csv")}
    cover, names, places = rows("coverage-map.csv"), rows("name-variants.csv"), rows("place-variants.csv")

    for table, key in ((cover, "coverage_id"), (names, "variant_id")):
        seen = [r[key] for r in table]
        bad += [f"{x}: номер повторяется" for x in sorted({x for x in seen if seen.count(x) > 1})]
    for label, table in (("coverage-map", cover), ("name-variants", names), ("place-variants", places)):
        for r in table:
            tag = f"{label} {r.get('coverage_id') or r.get('variant_id') or r.get('variant')}"
            bad += [f"{tag}: нет человека {p}" for p in ids(r["person_ids"]) if p not in persons]
            bad += [f"{tag}: нет источника {a}" for a in ids(r.get("source_artifact_ids", "")) if a not in artifacts]
            if r["status"] not in (COVERAGE if table is cover else VARIANT):
                bad.append(f"{tag}: неизвестное состояние {r['status']}")
            if table is not cover and r["status"] in ("as-written", "index", "reported") and not r["source_artifact_ids"]:
                bad.append(f"{tag}: для «{VARIANT[r['status']]}» нужен источник")
    place_ids = {r["place_id"] for r in places}
    bad += [f"place-jurisdictions: нет места {r['place_id']}" for r in rows("place-jurisdictions.csv") if r["place_id"] not in place_ids]

    witnesses = rows("witness-register.csv")
    seen = [r["witness_id"] for r in witnesses]
    bad += [f"{x}: номер повторяется" for x in sorted({x for x in seen if seen.count(x) > 1})]
    for r in witnesses:
        if r["artifact_id"] not in artifacts:
            bad.append(f"{r['witness_id']}: нет источника {r['artifact_id']}")
        named = ids(r["record_person_id"]) + ids(r["witness_person_id"]) + ids(r["card_person_ids"])
        bad += [f"{r['witness_id']}: нет человека {p}" for p in named if p not in persons]

    covered, logged = set(), set()
    for r in cover:
        covered |= set(ids(r["person_ids"]))
        logged |= set(ids(r["search_ids"]))
        bad += [f"{r['coverage_id']}: нет поиска {s}" for s in ids(r["search_ids"]) if s not in searches]
        if r["status"] == "blocked":
            try:
                date.fromisoformat(r["retry_after"])
            except ValueError:
                bad.append(f"{r['coverage_id']}: сбой без даты повтора")
            if not r["blocker"]:
                bad.append(f"{r['coverage_id']}: не записано, что помешало")
    bad += [f"{p}: нет ни одной строки в карте" for p in persons if p not in covered]
    bad += [f"{s}: сбой в журнале не попал в карту" for s, r in searches.items() if r["blocker"] and s not in logged]
    bad += [f"{r['coverage_id']}: поиск по человеку, который может быть жив ({p})"
            for r in cover if r["status"] not in ("not-applicable", "request-only")
            for p in ids(r["person_ids"]) if p in persons and family_closed(persons[p])]

    if not bad:
        for name, fresh in (("person-register.csv", synced_persons()), (MAP_MD, render()), (SUMS, sums())):
            path = CASE / name
            if not path.exists() or path.read_bytes() != fresh:
                bad.append(f"{name}: устарел, выполните update")
    return bad


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("variants").add_argument("person")
    sub.add_parser("due").add_argument("--date", type=date.fromisoformat, default=date.today())
    for name in ("next", "update", "check"):
        sub.add_parser(name)
    args = ap.parse_args()

    if args.cmd == "variants":
        person = next((p for p in rows("person-register.csv") if p["person_id"] == args.person), None)
        if person is None:
            sys.exit(f"Нет человека {args.person}")
        if family_closed(person):
            sys.exit(f"{args.person}: человек жив или может быть жив, по имени не ищем")
        names, places = variants_for(args.person)
        for title, key, data in (("Имена", "name_part", names), ("Места", "place_label", places)):
            print(f"\n{title}")
            for r in data:
                note = r.get("basis") or r.get("notes") or ""
                print(f"  {r[key]}: {r['variant']} [{VARIANT[r['status']]}] {note}".rstrip())
    elif args.cmd == "due":
        due = [r for r in rows("coverage-map.csv") if r["status"] == "blocked" and date.fromisoformat(r["retry_after"]) <= args.date]
        for r in sorted(due, key=lambda r: (r["priority"], r["retry_after"])):
            print(f"{r['coverage_id']}  {r['source']}: {r['blocker']}. {r['next_action']} ({r['who']})")
        print(f"Пора повторить: {len(due)}")
    elif args.cmd == "next":
        todo = [r for r in rows("coverage-map.csv") if r["status"] not in ("checked", "not-applicable")]
        for r in sorted(todo, key=lambda r: r["priority"]):
            print(f"{r['priority']}  {r['coverage_id']}  {r['person_ids']}  {r['source']}: {r['next_action']} ({r['who']})")
    elif args.cmd == "update":
        (CASE / "person-register.csv").write_bytes(synced_persons())
        (CASE / MAP_MD).write_bytes(render())
        (CASE / SUMS).write_bytes(sums())
        print("Обновлено")
    if args.cmd in ("update", "check"):
        bad = problems()
        print("\n".join(bad) if bad else "Таблицы согласованы")
        sys.exit(bool(bad))


if __name__ == "__main__":
    main()
