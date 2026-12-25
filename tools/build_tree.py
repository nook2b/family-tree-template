#!/usr/bin/env python3
"""Собирает интерактивное древо из реестров. В сеть не выходит.

  python3 tools/build_tree.py                      собрать tree/index.html
  python3 tools/build_tree.py --overlay ВЕТКА      добавить строки реестров из ещё не слитой ветки git
  python3 tools/build_tree.py --check              только проверить

Имена, даты, места, связи и очередь поисков берутся из CSV. В tree/notes.json лежат подписи,
пояснения и ссылки на источники. Новый человек или связь в реестре без места в notes.json — ошибка,
чтобы страница не отставала от реестра молча.
"""
import argparse
import csv
import io
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TABLES = ("person-register", "relationship-register", "claims-register", "artifact-register", "coverage-map")
STATUS = {"checked": "проверено", "partial": "проверено частично", "blocked": "не открылось",
          "not-searched": "не искали", "request-only": "нужен запрос", "not-applicable": "не ищем"}
CROPS = ROOT / "tree/crops"
# Куда можно вести с карточки. Ссылку открывает сам читатель, картинки с этих сайтов на страницу не вставляются
SITES = ("familysearch.org", "commons.wikimedia.org", "uk.wikisource.org", "ru.wikipedia.org", "pamyat-naroda.ru",
         "podvignaroda.ru", "ru.openlist.wiki", "web.archive.org")
GRADE = {"doc": "документ", "word": "со слов семьи", "index": "каталог или указатель"}


def parse(text):
    data = list(csv.DictReader(io.StringIO(text.lstrip("\ufeff"), newline="")))
    key = next(iter(data[0]))
    return {row[key]: row for row in data}


def load(overlays):
    out = {}
    for table in TABLES:
        path = f"case/{table}.csv"
        rows = parse((ROOT / path).read_bytes().decode("utf-8"))
        for ref in overlays:
            base = subprocess.check_output(["git", "merge-base", "HEAD", ref], cwd=ROOT, text=True).strip()
            show = lambda r: parse(subprocess.check_output(["git", "show", f"{r}:{path}"], cwd=ROOT).decode("utf-8"))
            old, new = show(base), show(ref)
            rows.update({k: v for k, v in new.items() if old.get(k) != v})
        out[table] = rows
    # таблица крёстных есть не во всех старых ветках, поэтому берётся только из рабочей копии
    out["witness-register"] = parse((ROOT / "case/witness-register.csv").read_bytes().decode("utf-8"))
    return out


def split(value):
    return [x.strip() for x in value.split(";") if x.strip()]


def grade(ids, sources):
    """Лучший вид доказательства среди источников."""
    kinds = set()
    for i in ids:
        a = sources.get(i)
        if not a:
            continue
        if a["originality"] == "testimony":
            kinds.add("word")
        elif a["directness"] == "direct" and a["originality"] == "image-of-original":
            kinds.add("doc")
        else:
            kinds.add("index")
    return next((k for k in ("doc", "word", "index") if k in kinds), "index")


def clean(text):
    """Без адресов сайтов: номер источника ведёт в реестр."""
    return re.sub(r"\s+", " ", re.sub(r"\(?https?://\S+\)?", "", text)).strip()


def webp_size(path):
    """Ширина и высота, чтобы место под картинку было занято до загрузки."""
    head = path.read_bytes()[:30]
    if head[8:16] != b"WEBPVP8 ":
        raise ValueError(f"{path.name}: нужен обычный WebP без прозрачности")
    return [int.from_bytes(head[i:i + 2], "little") & 0x3FFF for i in (26, 28)]


def documents(pid, person, items, sources, errors):
    """Фрагменты документов для карточки: картинка из tree/crops или ссылка на снимок в чужом архиве."""
    out = []
    for d in items:
        a = sources.get(d["src"], {})
        where = f"{pid}, фрагмент {d.get('file', d['src'])}"
        if pid not in split(a.get("person_ids", "")):
            errors.append(f"{where}: источник {d['src']} в реестре не относится к этому человеку")
        if person["candidate_status"] == "семья" and person["living_status"] != "deceased" and not d.get("link"):
            errors.append(f"{where}: документы живых и возможно живых не показываем")
        item = {"s": d["src"], "shows": d["shows"], "ref": d["ref"], "read": d.get("read", "")}
        if d.get("link"):
            item["link"] = 1
        else:
            path = CROPS / f"{d['file']}.webp"
            if not re.fullmatch(rf"P-\d+_{d['src']}(_\d)?", d["file"]) or not path.exists():
                errors.append(f"{where}: нет картинки {path.name} или имя не по образцу P-00_A-00")
                continue
            if path.stat().st_size > 270_000:
                errors.append(f"{where}: картинка тяжелее 270 КБ")
            item["file"], (item["w"], item["h"]) = path.name, webp_size(path)
        out.append(item)
    return out


def photographs(pid, items, errors):
    """Фотографии для карточки: первая заглавная, остальные в галерее. Готовит их tools/add_photo.py.

    Простой WebP не может нести данные съёмки, другой не пропустит webp_size.
    """
    out = []
    for f in items:
        path = CROPS / f"{f['file']}.webp"
        if not re.fullmatch(rf"{pid}_foto-\d{{1,2}}", f["file"]) or not path.exists():
            errors.append(f"{pid}, фото {f['file']}: нет картинки {path.name} или имя не по образцу P-00_foto-1")
            continue
        if path.stat().st_size > 400_000:
            errors.append(f"{pid}, фото {f['file']}: картинка тяжелее 400 КБ")
        width, height = webp_size(path)
        out.append({"file": path.name, "t": f.get("text", ""), "w": width, "h": height})
    return out


def papers(pid, items, errors):
    """Письма и стихи: лист целиком и расшифровка с орфографией автора."""
    out = []
    for f in items:
        path = CROPS / f"{f['file']}.webp"
        if not re.fullmatch(rf"{pid}_{f['src']}(_\d)?", f["file"]) or not path.exists():
            errors.append(f"{pid}, лист {f['file']}: нет картинки {path.name} или имя не по образцу P-00_A-00")
            continue
        if path.stat().st_size > 400_000:
            errors.append(f"{pid}, лист {f['file']}: картинка тяжелее 400 КБ")
        width, height = webp_size(path)
        out.append({"file": path.name, "s": f["src"], "t": f["t"], "text": f["text"], "w": width, "h": height})
    return out


def opening(s, row, how, shown, errors):
    """Что открывается по источнику: точная страница в сети и пояснение. Источник без снимка, ссылки и пояснения — ошибка."""
    url = how.get("u") or row.get("source_url_or_path", "").split(" ; ")[0].strip()
    host = re.match(r"https://([^/]+)/", url)
    out = {}
    if host and any(host[1] == x or host[1].endswith("." + x) for x in SITES):
        if "t" not in how:
            errors.append(f"источник {s}: в open в notes.json нет слов для ссылки")
        out = {"u": url, "l": how.get("t", "")}
    elif "t" in how:
        errors.append(f"источник {s}: слова для ссылки есть, а адрес не из списка SITES")
    note = how.get("w") or ("Рассказ семьи, документа нет." if row.get("originality") == "testimony" and not out else "")
    if note:
        out["w"] = note
    if not out and s not in shown:
        errors.append(f"источник {s}: нет ни снимка, ни ссылки. Добавьте пояснение в open в notes.json")
    return out


def build(tables, notes):
    persons, rels = tables["person-register"], tables["relationship-register"]
    # отклонённые кандидаты и объединённые записи остаются в реестре, но на страницу не идут
    persons = {i: p for i, p in persons.items() if p["candidate_status"] not in ("отклонён", "объединён")}
    claims, sources, cover = tables["claims-register"], tables["artifact-register"], tables["coverage-map"]
    sources = {**sources, "HITS": {"originality": "image-of-original", "directness": "direct"}}
    errors = []

    if set(persons) != set(notes["people"]):
        errors.append(f"люди: в реестре и в notes.json разные номера {sorted(set(persons) ^ set(notes['people']))}")

    def refs(ids, where):
        for i in ids:
            if i.startswith("C-"):
                if i not in claims:
                    errors.append(f"{where}: нет утверждения {i}")
            elif i not in notes["sources"] or i not in sources:
                errors.append(f"{where}: нет источника {i}")
        return ids

    def lines(items, where):
        return [{"t": t, "s": refs(s, where)} for t, s in items]

    nodes = {}
    for pid, n in list(notes["people"].items()) + list(notes["pending"].items()):
        p = persons.get(pid)
        family = bool(p) and p["candidate_status"] == "семья"
        node = {"id": pid, "kind": "family" if family else "cand", "first": n["first"], "name": n["name"],
                "surname": n["surname"], "sex": n["sex"], "role": n["role"]}
        if n.get("tag"):
            node["tag"] = n["tag"]
        if p:
            known = lambda v: "" if v in ("", "жив") or v.startswith("неизвестно") and ";" not in v else v
            node["birth"], node["death"] = known(p["birth_estimate"]), known(p["death_estimate"]).replace("неизвестно; ", "")
            node["place"], node["register"] = known(p["places"]), p["preferred_label"]
            node["then"] = re.sub(r"\s*\(L-\d+\)", "", p["historical_jurisdictions"])
            node["written"] = re.sub(r"\s*\((A-\d+(, )?)+\)", "", p["names_as_written"])
            node["sources"] = split(p["source_artifact_ids"])
            for part in re.split(r"[ ,()]", n["name"].split(",")[0]) + [n["surname"].split()[0]]:
                flat = lambda s: s.lower().replace("ё", "е")
                if part and n["surname"] != "фамилия неизвестна" and flat(part) not in flat(p["preferred_label"]):
                    errors.append(f"{pid}: «{part}» нет в имени из реестра")
        else:
            node.update(birth=n["birth_text"], death="", place=n["place"], register="", then="", written="", sources=[])
        y = lambda v: (re.findall(r"\d{4}", v) or [""])[0]
        node["by"] = n.get("year") or y(node["birth"])
        node["dy"] = y(node["death"])
        node["bs"], node["ds"] = refs(n.get("birth", []), pid), refs(n.get("death", []), pid)
        node["bg"], node["dg"] = grade(node["bs"], sources), grade(node["ds"], sources)
        for k in ("notes", "conflicts", "for", "against"):
            node[k] = lines(n.get(k, []), pid)
        node["kin"] = [{"i": i, "t": t, "s": refs(s, pid), "g": grade(s, sources)} for i, t, s in n.get("kin", [])]
        for k in node["kin"]:
            if k["i"] not in persons:
                errors.append(f"{pid}: в kin нет человека {k['i']}")
        node["same_as"], node["parent_of"] = n.get("same_as"), n.get("parent_of")
        node["docs"] = documents(pid, p, n.get("docs", []), sources, errors) if p else []
        node["photos"] = photographs(pid, n.get("photos", []), errors)
        node["papers"] = papers(pid, n.get("papers", []), errors)
        used = node["sources"] + [d["s"] for d in node["docs"] + node["papers"] + node["kin"] if isinstance(d["s"], str)] + [s for k in node["kin"] for s in k["s"]] + node["bs"] + node["ds"] + [s for k in ("notes", "conflicts", "for", "against") for x in node[k] for s in x["s"]]
        node["sources"] = refs(sorted({s for s in used if not s.startswith("C-")}), pid)
        node["todo"] = [m for m, r in cover.items() if pid in split(r["person_ids"]) and r["status"] not in ("checked", "not-applicable")]
        born = node["by"]
        node["past"] = bool(born) and (p is None or p["living_status"] == "deceased" or int(born) < 1920)
        node["env"] = []
        nodes[pid] = node

    for wid, w in tables["witness-register"].items():
        if w["artifact_id"] not in sources:
            errors.append(f"{wid}: нет источника {w['artifact_id']}")
        for pid in split(w["card_person_ids"]):
            if pid not in nodes:
                continue
            nodes[pid]["env"].append({"date": w["record_date"], "rite": w["rite"], "of": w["record_of"], "role": w["role"],
                                      "who": w["witness_as_written"], "s": w["artifact_id"], "read": w["reading"],
                                      "own": w["record_person_id"] == pid, "gave": w["witness_person_id"] == pid})

    shown = {d["file"] for n in nodes.values() for d in n["docs"] + n["photos"] + n["papers"] if "file" in d}
    for extra in sorted({f.name for f in CROPS.iterdir()} - shown):
        errors.append(f"tree/crops/{extra}: лишний файл, он попал бы на сайт без карточки")

    # сайт отдаёт только картинки, имя которых пропускает замок: другое имя открылось бы здесь, но не на сайте
    lock = re.search(r"cropPattern = /\^\\/crops\(\\/(.+)\)\$/;", (ROOT / "hosting/worker.mjs").read_text(encoding="utf-8"))
    for name in sorted(shown):
        if not lock or not re.fullmatch(lock[1], name):
            errors.append(f"tree/crops/{name}: такое имя сайт не отдаст, см. cropPattern в hosting/worker.mjs")

    links = []
    for rid, r in rels.items():
        if r["relationship_type"] != "parent":
            errors.append(f"{rid}: тип связи {r['relationship_type']} страница не умеет рисовать")
        a = refs(split(r["supporting_artifact_ids"]), rid)
        for x in (r["person_a_id"], r["person_b_id"]):
            if nodes.get(x, {}).get("kind") != "family":
                errors.append(f"{rid}: {x} не член семьи")
        links.append({"id": rid, "p": r["person_a_id"], "c": r["person_b_id"], "g": grade(a, sources), "s": a, "status": r["status"]})

    gaps = {}
    parents = {}
    for l in links:
        parents.setdefault(l["c"], []).append(l["p"])
    for gid, g in notes["gaps"].items():
        gaps[gid] = {**g, "id": gid, "known": lines(g["known"], gid), "cands": [i for i, n in nodes.items() if n["parent_of"] == g["child"]]}
        for m in g["coverage"]:
            if m not in cover:
                errors.append(f"{gid}: нет строки {m} в карте поиска")
        if len(parents.get(g["child"], [])) > 1:
            errors.append(f"{gid}: у {g['child']} уже есть оба родителя, пробел устарел")
    for pid, n in nodes.items():
        if n["kind"] == "family" and not notes["people"].get(pid, {}).get("side") and len(parents.get(pid, [])) < 2 and pid not in {g["child"] for g in gaps.values()}:
            errors.append(f"{pid}: родителей меньше двух, а пробел не описан")

    # предполагаемые связи: «это он» из same_as, остальные из tree/ties.json, каждая держится на утверждении из реестра
    ties = [{"a": i, "b": n["same_as"], "kind": "same", "sure": False} for i, n in nodes.items() if n["same_as"]]
    for t in json.loads((ROOT / "tree/ties.json").read_text(encoding="utf-8"))["ties"]:
        where, claim = f"ties.json, {t['a']} и {t['b']}", claims.get(t["claim"])
        if t["kind"] not in ("same", "sibling", "child", "cousin", "wife"):
            errors.append(f"{where}: неизвестный вид связи {t['kind']}")
        if t["a"] not in nodes or t["b"] not in nodes:
            errors.append(f"{where}: такого человека нет")
        elif not claim or not {t["a"], t["b"]} <= set(split(claim["subject_person_ids"])):
            errors.append(f"{where}: утверждение {t['claim']} не говорит об этих двоих")
        elif any((t["a"], t["b"]) == (x["a"], x["b"]) for x in ties):
            errors.append(f"{where}: такая связь уже есть, проверь same_as в notes.json")
        elif claim["status"] == "contradicted":
            errors.append(f"{where}: утверждение {t['claim']} опровергнуто, связь надо убрать")
        else:
            ties.append({"a": t["a"], "b": t["b"], "kind": t["kind"], "sure": claim["status"] != "hypothesis" or t["kind"] != "same" and all(nodes[i]["kind"] == "family" for i in (t["a"], t["b"]))})

    def depth(pid):
        kids = [l["c"] for l in links if l["p"] == pid]
        return 1 + max((depth(k) for k in kids), default=0)
    family = [i for i, n in nodes.items() if n["kind"] == "family"]

    queue = {m: {"who": split(r["person_ids"]), "src": r["source"], "ref": r["reference"], "q": r["question"], "st": r["status"],
                 "stt": STATUS[r["status"]], "why": r["blocker"], "retry": r["retry_after"], "next": clean(r["next_action"]),
                 "by": r["who"], "pr": int(r["priority"])}
             for m, r in cover.items() if r["status"] not in ("checked", "not-applicable")}
    used = sorted({s for n in nodes.values() for s in n["sources"]} | {s for l in links for s in l["s"]}
                  | {s for g in gaps.values() for k in g["known"] for s in k["s"] if not s.startswith("C-")})
    seen = {d["s"] for n in nodes.values() for d in n["docs"] + n["papers"] if "file" in d}
    hows = notes["open"]
    for s in sorted(set(hows) - set(sources)):
        errors.append(f"open в notes.json: нет источника {s}")
    for pid, n in nodes.items():
        for d in n["docs"]:
            if d.get("link") and "u" not in opening(d["s"], sources.get(d["s"], {}), hows.get(d["s"], {}), seen, []):
                errors.append(f"{pid}, документ {d['s']}: link без адреса")
    data = {"nodes": nodes, "links": links, "ties": ties, "gaps": gaps, "missing": notes["missing"], "queue": queue,
            "sources": {s: {"t": notes["sources"][s], "g": grade([s], sources), **opening(s, sources[s], hows.get(s, {}), seen, errors)} for s in used}, "grade": GRADE,
            "asof": ".".join(reversed(max(r["last_checked"] for r in cover.values()).split("-"))),
            "stats": {"family": len(family), "gens": max(depth(p) for p in family), "cands": len(nodes) - len(family),
                      "links": len(links), "doc": sum(l["g"] == "doc" for l in links), "word": sum(l["g"] == "word" for l in links),
                      "proved": sum(l["status"] == "corroborated" for l in links)}}
    return data, errors


def main():
    from check_dates import check as check_dates
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--overlay", action="append", default=[], help="ветка git, из которой взять новые строки реестров")
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    notes = json.loads((ROOT / "tree/notes.json").read_text(encoding="utf-8"))
    tables = load(args.overlay)
    data, errors = build(tables, notes)
    template = (ROOT / "tree/template.html").read_text(encoding="utf-8")
    ids = lambda text: re.findall(r"(?<!at:)'([PG]-\d+)'", text)
    area = {name: ids(re.search(rf"^const {name}=(.*?);$", template, re.S | re.M).group(1)) for name in ("PLACE", "STACK", "SHELF")}
    everyone, tied = set(data["nodes"]) | set(data["gaps"]), {i for t in data["ties"] for i in (t["a"], t["b"])}
    spots = area["PLACE"] + area["STACK"] + area["SHELF"]
    for i in sorted(everyone ^ set(spots)):
        errors.append(f"{i}: {'нет места' if i in everyone else 'лишнее место'} в PLACE, STACK или SHELF в tree/template.html")
    for i in sorted({i for i in spots if spots.count(i) > 1}):
        errors.append(f"{i}: место в tree/template.html записано дважды")
    for i in sorted(set(area["SHELF"]) & tied):
        errors.append(f"{i}: есть предполагаемая связь, перенеси с полки SHELF в STACK или PLACE")
    for i, n in data["nodes"].items():
        if n["kind"] == "cand" and i not in area["SHELF"] and i not in tied:
            errors.append(f"{i}: кандидат без связи, его место на полке SHELF")
    if errors:
        sys.exit("Страница не собрана:\n- " + "\n- ".join(errors))
    for line in check_dates(tables, notes, json.loads((ROOT / "tree/ties.json").read_text(encoding="utf-8"))["ties"]):
        print("Проверь даты:", line)
    s = data["stats"]
    print(f"людей {s['family']}, поколений {s['gens']}, кандидатов {s['cands']}, связей {s['links']} "
          f"(документ {s['doc']}, со слов семьи {s['word']}, два независимых источника {s['proved']})")
    if not args.check:
        blob = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
        page = template.replace("/*DATA*/null", blob)
        (ROOT / "tree/index.html").write_text(page, encoding="utf-8")
        print("tree/index.html", len(page) // 1024, "КБ")


if __name__ == "__main__":
    main()
