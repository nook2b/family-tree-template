#!/usr/bin/env python3
"""Добавляет семейную фотографию в карточку древа. В сеть не выходит.

  python3 tools/add_photo.py P-05 путь/к/фото.jpg --text "Таисия Примерова, Образцовка, 1965 год"
  python3 tools/add_photo.py P-05 путь/к/фото.jpg --main      сделать заглавной

Первая фотография человека становится заглавной, следующие идут в галерею под ней.
Скрипт поворачивает снимок как надо, уменьшает его, убирает данные съёмки (место, время, камеру),
кладёт в tree/crops и дописывает строку photos в tree/notes.json. Потом нужна сборка: tools/build_tree.py.
Исходный файл не меняется и в репозиторий не попадает. Нужен Pillow.
"""
import argparse
import json
import re
import sys
from pathlib import Path

from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent.parent
NOTES, CROPS = ROOT / "tree/notes.json", ROOT / "tree/crops"
SIDE, LIMIT = 1600, 400_000  # длинная сторона в пикселях, предел веса в байтах


def person_span(text, pid):
    """Где в файле стоит запись человека. Остальной файл остаётся как был."""
    people = re.search(r'^ "people": \{', text, re.M)
    start = re.compile(rf'^  "{pid}": (?=\{{)', re.M).search(text, people.end())
    if not start:
        sys.exit(f"{pid}: такого человека нет в tree/notes.json")
    _, end = json.JSONDecoder().raw_decode(text, start.end())
    return start.end(), end


def with_photos(entry, photos):
    lines = ",\n    ".join(json.dumps(p, ensure_ascii=False) for p in photos)
    block = f'"photos": [\n    {lines}]'
    old = re.search(r'"photos": (?=\[)', entry)
    if not old:
        return entry[:-1].rstrip() + ",\n   " + block + "}"
    _, end = json.JSONDecoder().raw_decode(entry, old.end())
    return entry[:old.start()] + block + entry[end:]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("person", help="номер человека, например P-05")
    ap.add_argument("image", type=Path)
    ap.add_argument("--text", default="", help="подпись: кто, где, когда")
    ap.add_argument("--main", action="store_true", help="сделать заглавной")
    args = ap.parse_args()

    text = NOTES.read_text(encoding="utf-8")
    start, end = person_span(text, args.person)
    entry = text[start:end]
    photos = json.loads(entry).get("photos", [])
    try:
        im = ImageOps.exif_transpose(Image.open(args.image)).convert("RGB")
    except OSError as e:
        sys.exit(f"Не удалось открыть {args.image.name}: {e}. Снимок HEIC сначала сохрани как JPEG.")
    im.thumbnail((SIDE, SIDE))

    used = [int(f.stem.rsplit("-", 1)[1]) for f in CROPS.glob(f"{args.person}_foto-*.webp")]
    name = f"{args.person}_foto-{max(used, default=0) + 1}"
    out = CROPS / f"{name}.webp"
    clean = Image.new("RGB", im.size)  # новая картинка без данных съёмки
    clean.paste(im)
    for quality in (82, 72, 62, 50, 40):
        clean.save(out, quality=quality, method=6)
        if out.stat().st_size <= LIMIT:
            break

    item = {"file": name, **({"text": args.text} if args.text else {})}
    photos = [item, *photos] if args.main else [*photos, item]
    text = text[:start] + with_photos(entry, photos) + text[end:]
    json.loads(text)
    NOTES.write_text(text, encoding="utf-8")
    print(f"{name}: {im.size[0]}×{im.size[1]}, {out.stat().st_size // 1024} КБ, {'заглавная' if photos[0] is item else 'в галерее'}. Теперь: python3 tools/build_tree.py")


if __name__ == "__main__":
    main()
