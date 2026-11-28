#!/usr/bin/env python3
"""Tidies the release fonts' TrueType outlines, in place, before they are hinted: the last of what a cubic source leaves behind
once cu2qu has made it quadratic.

A TrueType curve carries on-curve points that exist only as the middle of two handles, and cu2qu puts them where it likes: a
bottom a unit off the baseline, a shoulder half a unit under the x-height. Each on-curve point, spelled or implied, within two
units of the baseline, the cap height, the x-height (lowercase) or the ascent and descent is set on its line. Points that then
coincide become one, a point between two lines that it barely turns goes, and a spur where a line folds back into a curve is
smoothed. Box drawing and blocks are drawn to their cell
and stay as they are.

  python fonts/scripts/align.py fonts/nini-sans/fonts/ttf
"""
import array, glob, math, os, shutil, sys
from fontTools.ttLib import TTFont
from fontTools.ttLib.tables._g_l_y_f import GlyphCoordinates
from fontTools.pens.recordingPen import DecomposingRecordingPen
from fontTools.pens.ttGlyphPen import TTGlyphPen

EPS = 2


def lines_of(f, name):
    os2 = f["OS/2"]
    out = [0, os2.sTypoAscender, os2.sTypoDescender, os2.sCapHeight]
    # FontBakery reads a glyph as lowercase Latin by its name; a one-letter name is all that takes the x-height.
    if len(name) == 1 and name.islower():
        out.append(os2.sxHeight)
    return out


def target(y, lines):
    for v in lines:
        if y != v and abs(y - v) <= EPS:
            return v
    return None


def bend_off(p, n, q):
    """How far a point turns the line from p to q: the angle in radians, and its distance from the chord."""
    a, b = math.atan2(n[1] - p[1], n[0] - p[0]), math.atan2(q[1] - n[1], q[0] - n[0])
    d = abs(a - b)
    L = math.hypot(q[0] - p[0], q[1] - p[1]) or 1
    return min(d, 2 * math.pi - d), abs((n[0] - p[0]) * (q[1] - p[1]) - (n[1] - p[1]) * (q[0] - p[0])) / L


def fold(n, a, b):
    """The angle at n between the way in and the way out, 0 where the outline doubles back on itself."""
    u, v = (a[0] - n[0], a[1] - n[1]), (b[0] - n[0], b[1] - n[1])
    lu, lv = math.hypot(*u), math.hypot(*v)
    if not lu or not lv:
        return math.pi
    return math.acos(max(-1, min(1, (u[0] * v[0] + u[1] * v[1]) / (lu * lv))))


def tidy(pts, lines):
    """One contour as [x, y, on]: implied points near a line spelled out on it, on-curve points set on theirs, duplicates and
    points that do not turn removed."""
    out = []
    for k, p in enumerate(pts):
        q = pts[(k + 1) % len(pts)]
        out.append(list(p))
        if not p[2] and not q[2]:
            v = target((p[1] + q[1]) / 2, lines)
            if v is not None:
                out.append([round((p[0] + q[0]) / 2), v, 1])
    for p in out:
        if p[2]:
            v = target(p[1], lines)
            if v is not None:
                p[1] = v
    changed = True
    while changed and len(out) > 3:
        changed = False
        for k in range(len(out)):
            p, n, q = out[k - 1], out[k], out[(k + 1) % len(out)]
            if n[:2] == q[:2] and (n[2] or q[2]):
                # two points as one: the on-curve one stays
                if n[2]:
                    del out[(k + 1) % len(out)]
                else:
                    del out[k]
                changed = True
                break
            if p[2] and n[2] and q[2]:
                bend, off = bend_off(p, n, q)
                if bend < 0.1 and off < 3.5:
                    del out[k]
                    changed = True
                    break
            # a spur: the outline folds back at n within FontBakery's 14°
            if n[2] and fold(n, p, q) < 0.26:
                if p[2] and math.hypot(n[0] - p[0], n[1] - p[1]) <= 3:
                    del out[k]
                    changed = True
                    break
                r = out[(k + 2) % len(out)]
                if not q[2]:
                    end = r if r[2] else [(q[0] + r[0]) / 2, (q[1] + r[1]) / 2]
                    mid = [round((n[0] + end[0]) / 2), round((n[1] + end[1]) / 2)]
                    if q[:2] != mid:
                        q[0], q[1] = mid
                        changed = True
                        break
    return out


def on_curve_ys(g):
    """A simple glyph's on-curve heights, spelled and implied."""
    out, start = [], 0
    for end in g.endPtsOfContours:
        pts = [(g.coordinates[i], g.flags[i] & 1) for i in range(start, end + 1)]
        for k, (p, on) in enumerate(pts):
            q, qon = pts[(k + 1) % len(pts)]
            if on:
                out.append(p[1])
            elif not qon:
                out.append((p[1] + q[1]) / 2)
        start = end + 1
    return out


def align_components(f):
    """A component lands where its glyph never stood alone (an accent over a letter): moved up or down as a whole, by the
    step of at most two units that leaves the fewest of its points just off a line (the composite's lines), the smaller
    step on a tie."""
    glyf, n, loose = f["glyf"], 0, []
    for name in f.getGlyphOrder():
        g = glyf[name]
        if not g.isComposite():
            continue
        lines = lines_of(f, name)
        for c in g.components:
            base = glyf[c.glyphName]
            if base.isComposite() or base.numberOfContours <= 0 or c.glyphName.startswith("uni25"):
                continue
            ys = on_curve_ys(base)
            misses = lambda d: sum(target(y + c.y + d, lines) is not None for y in ys)
            d = min(range(-EPS, EPS + 1), key=lambda d: (misses(d), abs(d)))
            if misses(d):
                loose.append(name)
                break
            if d:
                c.y += d
                n += 1
    # a composite no step sets clean (the perispomeni straddles the cap height) is drawn as an outline, to be tidied as
    # the simple glyphs are
    gs = f.getGlyphSet()
    for name in loose:
        rec = DecomposingRecordingPen(gs)
        gs[name].draw(rec)
        pen = TTGlyphPen(None)
        rec.replay(pen)
        glyf[name] = pen.glyph()
    return n, loose


def align(path):
    """Simple glyphs first, then the components placed over them, then the composites drawn as outlines."""
    f = TTFont(path)
    n = tidy_glyphs(f, f.getGlyphOrder())
    m, loose = align_components(f)
    n += m + tidy_glyphs(f, loose)
    f.save(path)
    return n


def tidy_glyphs(f, names):
    glyf, n = f["glyf"], 0
    for name in names:
        g = glyf[name]
        if g.numberOfContours <= 0 or name.startswith("uni25"):
            continue
        lines, start, contours = lines_of(f, name), 0, []
        for end in g.endPtsOfContours:
            pts = [[*g.coordinates[i], g.flags[i] & 1] for i in range(start, end + 1)]
            contours.append(tidy(pts, lines))
            start = end + 1
        flat = [p for c in contours for p in c]
        if [tuple(p[:2]) for p in flat] != list(g.coordinates):
            n += 1
        g.coordinates = GlyphCoordinates([(p[0], p[1]) for p in flat])
        g.flags = array.array("B", [p[2] for p in flat])
        ends, c = [], -1
        for con in contours:
            c += len(con)
            ends.append(c)
        g.endPtsOfContours = ends
    return n


if __name__ == "__main__":
    # one font, as a gftools builder step: align.py IN OUT
    if len(sys.argv) == 3 and os.path.isfile(sys.argv[1]):
        shutil.copyfile(sys.argv[1], sys.argv[2])
        print("align", sys.argv[2], align(sys.argv[2]))
        sys.exit()
    for folder in sys.argv[1:]:
        for path in sorted(glob.glob(os.path.join(folder, "*.ttf"))):
            print("align", path, align(path))
