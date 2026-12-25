#!/usr/bin/env python3
"""Ищет невозможные возрасты и даты: так чаще всего выдаёт себя тёзка. В сеть не выходит.

  python3 tools/check_dates.py

Это подсказки, а не выводы: статусы в реестрах скрипт не меняет и сборку не останавливает.
Пороги взяты из проекта glm02/arbre-genealogique (MIT).
"""
import json
import re

from build_tree import ROOT, load

FATHER, MOTHER = (16, 65), (15, 50)
OLDEST = 105


def year(text):
    """Первый год в записи; судьба «неизвестно; …» годом смерти не считается."""
    if not text or text.startswith("неизвестно"):
        return None
    found = re.search(r"\b(1[6-9]\d\d|20\d\d)\b", text)
    return int(found[1]) if found else None


def check(tables, notes, ties):
    persons = tables["person-register"]
    info = {**notes["people"], **notes.get("pending", {})}
    born = {i: year(p["birth_estimate"]) for i, p in persons.items()}
    died = {i: year(p["death_estimate"]) for i, p in persons.items()}
    sex = {i: n["sex"] for i, n in info.items()}
    name = lambda i: f"{i} {persons[i]['preferred_label']}" if i in persons else i
    out = []

    def pair(parent, child, why):
        if parent not in persons or child not in persons:
            return
        father = sex.get(parent) == "м"
        low, high = FATHER if father else MOTHER
        if born[parent] and born[child]:
            age = born[child] - born[parent]
            if not low <= age <= high:
                out.append(f"{name(parent)}: {age} лет при рождении ребёнка {name(child)} ({why})")
        if died[parent] and born[child] and born[child] > died[parent] + father:
            out.append(f"{name(parent)}: смерть в {died[parent]}, а ребёнок {name(child)} родился в {born[child]} ({why})")

    for i in persons:
        if born[i] and died[i] and not 0 <= died[i] - born[i] <= OLDEST:
            out.append(f"{name(i)}: годы жизни {born[i]}–{died[i]}")

    parents, children = {}, {}
    for rid, r in tables["relationship-register"].items():
        if r["relationship_type"] != "parent":
            continue
        a, b = r["person_a_id"], r["person_b_id"]
        parents.setdefault(b, []).append(a)
        children.setdefault(a, []).append(b)
        pair(a, b, rid)
    for child, both in parents.items():
        for s, word in (("м", "отцов"), ("ж", "матерей")):
            same = [p for p in both if sex.get(p) == s]
            if len(same) > 1:
                out.append(f"{name(child)}: записано {word} {len(same)}: {', '.join(same)}")

    for i, n in info.items():
        if n.get("parent_of"):
            pair(i, n["parent_of"], "кандидат в родители")
        other = n.get("same_as")
        if other and other in persons and i in persons:
            if born[i] and born[other] and abs(born[i] - born[other]) > 2:
                out.append(f"{name(i)} и {name(other)}: один человек? Годы рождения {born[i]} и {born[other]}")
            for child in children.get(other, []):
                pair(i, child, f"если это {other}")
    for t in ties:
        if t["kind"] == "child":
            pair(t["b"], t["a"], f"предположение {t['claim']}")
        elif t["kind"] == "sibling" and born.get(t["a"]) and born.get(t["b"]) and abs(born[t["a"]] - born[t["b"]]) > 30:
            out.append(f"{name(t['a'])} и {name(t['b'])}: братья или сёстры? Разница {abs(born[t['a']] - born[t['b']])} лет")
    return out


def main():
    notes = json.loads((ROOT / "tree/notes.json").read_text(encoding="utf-8"))
    ties = json.loads((ROOT / "tree/ties.json").read_text(encoding="utf-8"))["ties"]
    found = check(load([]), notes, ties)
    print("\n".join(f"- {line}" for line in found) if found else "Невозможных возрастов и дат не найдено.")


if __name__ == "__main__":
    main()
