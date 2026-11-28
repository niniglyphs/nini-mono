#!/usr/bin/env python3
"""Hints the Nini Mono terminal set to the cell, in place, after ttfautohint.

ttfautohint looks at each glyph alone, so lines that have to meet land on different pixels: ├'s arm is not on ─'s
row, and █ stops a row short of the cell. Here every glyph gets a small program of its own in which an outline height
always lands on one pixel, whichever glyph holds it:

  the cell: its top and bottom round away from the baseline, as FreeType rounds the ascent and descent (TrueType's
            round-down goes towards zero, so RUTG for both); its sides, which overshoot it a little for browsers, land
            exactly on the rounded advance (the phantom points)
  a line:   its lower edge rounds, its upper edge follows at least a pixel on (double lines keep a pixel between them)
  blocks:   every edge rounds, so halves and quadrants share their pixels
  the rest: follows by interpolation (arcs, diagonals, separators, the ends of dashes, the squares of the shades)

Web fonts keep the height hints only: browsers set text unhinted across, and the lines' and blocks' overshoot past the
cell is what closes the seam between neighbours there, so it must not be pulled back onto the cell.

The font's prep also asks for native hinting (INSTCTRL 3), or ClearType-era rasterisers ignore the moves across.

  python fonts/scripts/hint_terminal.py fonts/nini-mono/fonts/ttf fonts/nini-mono/fonts/webfonts
"""
import glob, os, shutil, struct, sys
from fontTools.ttLib import TTFont

SVTCA_Y, SVTCA_X, IUP_Y, IUP_X = 0x00, 0x01, 0x30, 0x31
SRP0, SRP1, SRP2, RTG, SMD, IP, ALIGNRP, RUTG, INSTCTRL = 0x10, 0x11, 0x12, 0x18, 0x1A, 0x39, 0x3C, 0x7C, 0x8E
MDAP_ROUND, FOLLOW, FOLLOW_SET, KEEP = 0x2F, 0xCC, 0xDC, 0xC0  # MDRP: minimum distance + round; KEEP: as drawn


def push(n):
    return bytes([0xB8]) + struct.pack(">h", n)  # PUSHW[1]


def op(code, *args):
    return b"".join(push(a) for a in args) + bytes([code])


def bands(glyf, cmap, u, axis):
    """The (lo, hi) of each line in a plain line glyph (─ ━ ═ for y, │ ┃ ║ for x)."""
    g = glyf[cmap[u]]
    vals = sorted({p[axis] for p in g.coordinates})
    return [tuple(vals[i:i + 2]) for i in range(0, len(vals) - 1, 2)]


def axis_program(g, axis, table, ends, every_edge, sides=(0, 0)):
    """The program for one axis. `table`: the lines by kind; `ends`: the cell's edges and how they round."""
    pts = list(g.coordinates)
    at = {}
    for i, p in enumerate(pts):
        at.setdefault(p[axis], []).append(i)
    code, done = b"", {}

    def peers(v):
        return b"".join(op(ALIGNRP, i) for i in at[v][1:])

    def anchor(v, rounding):
        nonlocal code
        if v not in done:
            code += bytes([rounding]) + op(MDAP_ROUND, at[v][0]) + bytes([RTG]) + peers(v)
            done[v] = at[v][0]

    def follow(v, base):
        nonlocal code
        if v not in done:
            code += op(SRP0, done[base]) + op(FOLLOW_SET, at[v][0]) + peers(v)
            done[v] = at[v][0]

    for v, rounding in ends:
        if v in at:
            anchor(v, rounding)
    for v in sorted(at):
        phantom = len(pts) if axis == 0 and v <= sides[0] else len(pts) + 1 if axis == 0 and v >= sides[1] else None
        if phantom is not None and v not in done:
            code += op(SRP0, phantom) + b"".join(op(ALIGNRP, i) for i in at[v])
            done[v] = at[v][0]
    present = lambda b: b[0] in at and b[1] in at
    double = table.get("double", [])
    if len(double) == 2 and all(present(b) for b in double):
        # the second line keeps a pixel of white after the first
        anchor(double[0][0], RTG)
        follow(double[0][1], double[0][0])
        follow(double[1][0], double[0][1])
        follow(double[1][1], double[1][0])
    for b in table.get("light", []) + table.get("heavy", []):
        if present(b):
            anchor(b[0], RTG)
            follow(b[1], b[0])
    if every_edge:
        for v in sorted(at):
            anchor(v, RTG)
    known = sorted(done)
    for v in sorted(at):
        if v in done:
            continue
        below, above = [k for k in known if k < v], [k for k in known if k > v]
        if below and above:
            code += op(SRP1, done[below[-1]]) + op(SRP2, done[above[0]])
            code += b"".join(op(IP, i) for i in at[v])
        elif known:
            code += op(SRP0, done[below[-1] if below else above[0]]) + b"".join(op(KEEP, i) for i in at[v])
    return code


def hint(path):
    f = TTFont(path)
    glyf, cmap, adv = f["glyf"], f.getBestCmap(), f["hmtx"][f.getBestCmap()[0x2500]][0]
    top, bottom = f["hhea"].ascent, f["hhea"].descent
    ys = {"light": bands(glyf, cmap, 0x2500, 1), "heavy": bands(glyf, cmap, 0x2501, 1), "double": bands(glyf, cmap, 0x2550, 1)}
    xs = {"light": bands(glyf, cmap, 0x2502, 0), "heavy": bands(glyf, cmap, 0x2503, 0), "double": bands(glyf, cmap, 0x2551, 0)}
    size = 0
    for u in [*range(0x2500, 0x25A0), 0xE0B0, 0xE0B1, 0xE0B2, 0xE0B3]:
        g = glyf[cmap[u]]
        block = 0x2580 <= u < 0x25A0 and u not in (0x2591, 0x2592, 0x2593)
        lined = 0x2500 <= u < 0x2580 and u not in (0x2571, 0x2572, 0x2573)  # the diagonals only follow
        code = op(SMD, 64) + bytes([SVTCA_Y]) + axis_program(g, 1, ys if lined else {}, [(bottom, RUTG), (top, RUTG)], block) + bytes([IUP_Y])
        if not path.endswith(".woff2"):
            code += bytes([SVTCA_X]) + axis_program(g, 0, xs if lined else {}, [], block, (0, adv)) + bytes([IUP_X])
        g.program.fromBytecode(code)
        size = max(size, len(code))
    prep = f["prep"].program
    head = bytes([0xB1, 4, 3, INSTCTRL])  # PUSHB[2] 4 3 INSTCTRL: native hinting
    bc = bytes(prep.getBytecode())
    if not bc.startswith(head):
        prep.fromBytecode(head + bc)
    f["maxp"].maxSizeOfInstructions = max(f["maxp"].maxSizeOfInstructions, size)
    f["maxp"].maxStackElements = max(f["maxp"].maxStackElements, 16)
    f.save(path)


if __name__ == "__main__":
    # one font, as a gftools builder step: hint_terminal.py IN OUT (a .woff2 OUT takes the web hints)
    if len(sys.argv) == 3 and os.path.isfile(sys.argv[1]):
        shutil.copyfile(sys.argv[1], sys.argv[2])
        hint(sys.argv[2])
        sys.exit()
    for folder in sys.argv[1:]:
        for path in sorted(glob.glob(os.path.join(folder, "*.ttf")) + glob.glob(os.path.join(folder, "*.woff2"))):
            hint(path)
            print("hinted", path)
