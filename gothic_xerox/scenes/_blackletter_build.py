#!/usr/bin/env python3
"""DEV-TIME ONLY -- regenerates _blackletter_glyphs.py from the UnifrakturCook font.

Not imported by the show.  Needs fontTools (``pip install fonttools``) and the
font + licence from Google Fonts (ofl/unifrakturcook):

    python3 gothic_xerox/scenes/_blackletter_build.py \
        UnifrakturCook-Bold.ttf OFL.txt gothic_xerox/scenes/_blackletter_glyphs.py

It stores the quadratic TrueType contours (on-curve flags + delta-coded
coordinates) and the GPOS kerning pairs for the characters in CHARS as a
zlib+base64 blob, prefixed by the font's copyright lines and the OFL 1.1 text.
"""
import base64
import struct
import sys
import zlib

CHARS = (
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    "abcdefghijklmnopqrstuvwxyz"
    "0123456789"
    " .,;:!?&-'\"()·"
)


def kerning_pairs(font, cmap_rev, wanted):
    """Flatten the GPOS kern PairPos lookups into {(left, right): xAdvance}."""
    pairs = {}
    gpos = font["GPOS"].table
    glyph_to_char = {g: c for c, g in cmap_rev.items() if c in wanted}
    for lookup in gpos.LookupList.Lookup:
        subs = lookup.SubTable
        if lookup.LookupType == 9:
            subs = [s.ExtSubTable for s in subs]
        elif lookup.LookupType != 2:
            continue
        for st in subs:
            cov = st.Coverage.glyphs
            if st.Format == 1:
                for i, first in enumerate(cov):
                    if first not in glyph_to_char:
                        continue
                    for pvr in st.PairSet[i].PairValueRecord:
                        second = pvr.SecondGlyph
                        if second not in glyph_to_char:
                            continue
                        v = getattr(pvr.Value1, "XAdvance", 0) if pvr.Value1 else 0
                        if v:
                            pairs.setdefault((glyph_to_char[first], glyph_to_char[second]), v)
            elif st.Format == 2:
                cd1 = st.ClassDef1.classDefs if st.ClassDef1 else {}
                cd2 = st.ClassDef2.classDefs if st.ClassDef2 else {}
                for first in cov:
                    if first not in glyph_to_char:
                        continue
                    c1 = cd1.get(first, 0)
                    rec1 = st.Class1Record[c1]
                    for second, sc in glyph_to_char.items():
                        c2 = cd2.get(second, 0)
                        r2 = rec1.Class2Record[c2]
                        v = getattr(r2.Value1, "XAdvance", 0) if r2.Value1 else 0
                        if v:
                            pairs.setdefault((glyph_to_char[first], sc), v)
    return pairs


def main(src, ofl_path, dst):
    from fontTools.ttLib import TTFont  # dev-time dependency only

    font = TTFont(src)
    upm = font["head"].unitsPerEm
    hhea = font["hhea"]
    cmap = font.getBestCmap()
    glyf = font["glyf"]
    hmtx = font["hmtx"]
    cmap_rev = {}
    for cp, name in cmap.items():
        ch = chr(cp)
        if ch in CHARS:
            cmap_rev[ch] = name

    def bbox_top(ch):
        g = glyf[cmap_rev[ch]]
        coords, _, _ = g.getCoordinates(glyf)
        return max(y for _, y in coords)

    xheight = int(round(sum(bbox_top(c) for c in "xvwz") / 4))
    capheight = int(round(sum(bbox_top(c) for c in "HIEL") / 4))

    out = bytearray()
    out += b"BLK1"
    glyphs = [c for c in CHARS if c in cmap_rev]
    out += struct.pack("<HhhhhH", upm, hhea.ascent, hhea.descent, xheight, capheight, len(glyphs))
    for ch in glyphs:
        name = cmap_rev[ch]
        adv, lsb = hmtx[name]
        g = glyf[name]
        if g.numberOfContours == 0:
            out += struct.pack("<IHH", ord(ch), adv, 0)
            continue
        coords, ends, flags = g.getCoordinates(glyf)
        out += struct.pack("<IHH", ord(ch), adv, len(ends))
        start = 0
        for e in ends:
            out += struct.pack("<H", e - start + 1)
            start = e + 1
        out += bytes(int(f) & 1 for f in flags)
        px, py = 0, 0
        for (x, y) in coords:
            x, y = int(x), int(y)
            out += struct.pack("<hh", x - px, y - py)
            px, py = x, y
    pairs = kerning_pairs(font, cmap_rev, set(glyphs))
    out += struct.pack("<H", len(pairs))
    for (a, b), v in sorted(pairs.items()):
        out += struct.pack("<HHh", ord(a), ord(b), v)
    blob = base64.b64encode(zlib.compress(bytes(out), 9)).decode("ascii")
    lines = [blob[i:i + 76] for i in range(0, len(blob), 76)]
    ofl = open(ofl_path, encoding="utf-8").read().replace("\r\n", "\n").strip()
    header = (
        '"""Blackletter glyph outlines for GOTHIC XEROX (embedded data, no runtime font needed).\n'
        "\n"
        "Quadratic TrueType contours and kerning pairs derived from the font\n"
        "UnifrakturCook (Bold) by j. 'mach' wust, after Peter Wiegel, distributed\n"
        "under the SIL Open Font License 1.1.  This data module is a Modified\n"
        "Version of that Font Software and is therefore itself licensed under the\n"
        "OFL 1.1 (full text below).  It is not named or offered as a font and does\n"
        "not use the Reserved Font Name; the rest of GOTHIC XEROX is not affected.\n"
        "\n"
        "Encoding: base64(zlib(...)) of the little-endian 'BLK1' record decoded by\n"
        "gothic_xerox/scenes/_blackletter.py.  Regenerate with\n"
        "gothic_xerox/scenes/_blackletter_build.py (needs fontTools, dev-time only).\n"
        "\n"
        "Copyright (c) 2010 j. 'mach' wust (j.mach.wust@gmail.com), with Reserved Font\n"
        "Name UnifrakturCook.\n"
        "Copyright (c) 2009 Peter Wiegel (wiegel@peter-wiegel.de).\n"
        "\n"
        "----------------------------------------------------------------------------\n"
        + ofl.replace('"""', "'''").replace("\\", "/")
        + "\n----------------------------------------------------------------------------\n"
        '"""\n'
    )
    body = "\nDATA = (\n" + "\n".join('    "%s"' % ln for ln in lines) + "\n)\n"
    with open(dst, "w", encoding="utf-8") as fh:
        fh.write(header + body)
    print("glyphs", len(glyphs), "pairs", len(pairs), "raw", len(out), "b64", len(blob),
          "xheight", xheight, "capheight", capheight, "asc", hhea.ascent, "desc", hhea.descent)


if __name__ == "__main__":
    main(*sys.argv[1:4])
