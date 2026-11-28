#!/usr/bin/env python3
"""Writes the STAT table of the static release fonts, in place: the weight and italic axes, and where this font sits.

Upright and italic are one family, so Google Fonts asks every font to say so. Regular and upright are elidable: they
drop from a style name, as in "Nini Sans Bold".

  python fonts/scripts/stat.py fonts/nini-sans/fonts/ttf fonts/nini-sans/fonts/webfonts
"""
import glob, os, shutil, sys
from fontTools.otlLib.builder import buildStatTable
from fontTools.ttLib import TTFont

WEIGHTS = [("Thin", 100), ("Light", 300), ("Regular", 400), ("SemiBold", 600), ("Bold", 700)]


def stat(path):
    f = TTFont(path)
    wt, italic = f["OS/2"].usWeightClass, bool(f["OS/2"].fsSelection & 1)
    name = next(n for n, w in WEIGHTS if w == wt)
    axes = [
        dict(tag="wght", name="Weight", values=[dict(value=wt, name=name, **({"flags": 2} if wt == 400 else {}), **({"linkedValue": 700} if wt == 400 else {}))]),
        dict(tag="ital", name="Italic", values=[dict(value=1, name="Italic") if italic else dict(value=0, name="Roman", flags=2, linkedValue=1)]),
    ]
    buildStatTable(f, axes, elidedFallbackName="Regular")
    f.save(path)


if __name__ == "__main__":
    # one font, as a gftools builder step: stat.py IN OUT
    if len(sys.argv) == 3 and os.path.isfile(sys.argv[1]):
        shutil.copyfile(sys.argv[1], sys.argv[2])
        stat(sys.argv[2])
        sys.exit()
    for folder in sys.argv[1:]:
        for path in sorted(glob.glob(os.path.join(folder, "*.ttf")) + glob.glob(os.path.join(folder, "*.woff2"))):
            stat(path)
            print("stat", path)
