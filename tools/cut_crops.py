#!/usr/bin/env python3
"""Вырезает фрагменты документов для карточек древа в tree/crops. В сеть не выходит.

  python3 tools/cut_crops.py            вырезать все, для которых исходник под рукой
  python3 tools/cut_crops.py P-09       только для этого человека

Рамка: (файл, поворот в градусах, (x0, y0, x1, y1) в пикселях исходника).
Запись на развороте книги — список таких рамок: левая страница сверху, правая под ней.
Размер не уменьшаем: крупно открытая картинка должна быть такой же чёткой, как скан.
В кадр не берём номера свидетельств и актовых записей, подписи, домашние адреса и чужие записи.
Нужны Pillow и poppler-utils (pdfimages, pdftoppm).
"""
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
DOCS, FINDS = ROOT / "case/02_Документы", ROOT / "case/03_Находки"
# Пример строки (замени на свои сканы):
# "P-04_A-02": (DOCS / "свидетельство.pdf", 0, (330, 395, 2110, 1452)),
CUTS = {
}


def load(path):
    name, _, page = str(path).partition("#")
    if not Path(name).exists():
        return None
    if not name.endswith(".pdf"):
        return Image.open(name).convert("RGB")
    with tempfile.TemporaryDirectory() as tmp:
        if page:
            subprocess.run(["pdftoppm", "-r", "220", "-f", page, "-l", page, "-png", name, f"{tmp}/p"], check=True)
        else:
            subprocess.run(["pdfimages", "-j", name, f"{tmp}/p"], check=True)
        return Image.open(sorted(Path(tmp).iterdir())[0]).convert("RGB")


def stack(parts):
    """Складывает части записи одну под другой с узким просветом."""
    if len(parts) == 1:
        return parts[0]
    im = Image.new("RGB", (max(p.width for p in parts), sum(p.height + 14 for p in parts) - 14), "#e9ebe6")
    y = 0
    for p in parts:
        im.paste(p, (0, y))
        y += p.height + 14
    return im


def main():
    out = ROOT / "tree/crops"
    out.mkdir(exist_ok=True)
    for name, cut in CUTS.items():
        if sys.argv[1:] and name.split("_")[0] not in sys.argv[1:]:
            continue
        parts = []
        for path, angle, box in cut if isinstance(cut, list) else [cut]:
            im = load(path)
            if im is None:
                break
            if angle:
                im = im.rotate(angle, Image.Resampling.BICUBIC, fillcolor="white", expand=angle % 90 == 0)
            parts.append(im.crop(box))
        else:
            im = stack(parts)
            im.save(out / f"{name}.webp", quality=42, method=6)
            print(name, im.size, (out / f"{name}.webp").stat().st_size // 1024, "КБ")
            continue
        print(name, "нет исходника, прежняя картинка не тронута")


if __name__ == "__main__":
    main()
