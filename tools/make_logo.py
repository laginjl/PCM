"""Build the PrecisionGate logo set as clean SVGs (text converted to outlines).

    python tools/make_logo.py   # writes pcm/static/brand/*.svg

Symbol, on a 100-unit grid: navy rounded-square shield (corner radius 22) with a
square-bottomed gate notch at the top centre (18 wide, 30 deep) and a data-blue
dot (radius 7) in the open space below the gate.
"""
from pathlib import Path

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

NAVY, BLUE, WHITE = "#142238", "#438BE8", "#FFFFFF"
OUT = Path(__file__).resolve().parent.parent / "pcm" / "static" / "brand"
FONT = "/usr/share/fonts/opentype/inter/Inter-SemiBold.otf"

SHIELD = ("M22 0H41V30H59V0H78A22 22 0 0 1 100 22V78A22 22 0 0 1 78 100"
          "H22A22 22 0 0 1 0 78V22A22 22 0 0 1 22 0Z")
DOT = (50, 63, 7)


def symbol(fill=NAVY, dot=BLUE, x=0, y=0, s=1.0):
    cx, cy, r = DOT
    return (f'<g transform="translate({x} {y}) scale({s})"><path d="{SHIELD}" fill="{fill}"/>'
            f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{dot}"/></g>')


def text_paths(text, x0, baseline, cap_h, tracking=-0.012):
    f = TTFont(FONT)
    gs, cmap, hmtx = f.getGlyphSet(), f.getBestCmap(), f["hmtx"]
    upm, cap = f["head"].unitsPerEm, f["OS/2"].sCapHeight
    k = cap_h / cap
    x, d = x0, []
    for ch in text:
        g = cmap[ord(ch)]
        pen = SVGPathPen(gs)
        gs[g].draw(TransformPen(pen, (k, 0, 0, -k, x, baseline)))
        d.append(pen.getCommands())
        x += (hmtx[g][0] + tracking * upm) * k
    return " ".join(d), x


def wordmark(ink, x0, baseline=76, cap_h=52):
    a, x = text_paths("Precision", x0, baseline, cap_h)
    b, x2 = text_paths("Gate", x, baseline, cap_h)
    return f'<path d="{a}" fill="{ink}"/><path d="{b}" fill="{BLUE}"/>', x2


def svg(w, h, body, title, bg=None):
    rect = f'<rect width="{w}" height="{h}" fill="{bg}"/>' if bg else ""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w:.0f} {h:.0f}" role="img" aria-label="{title}">'
            f'<title>{title}</title>{rect}{body}</svg>\n')


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    wm, end = wordmark(NAVY, 128)
    W = end + 2
    (OUT / "logo-horizontal.svg").write_text(svg(W, 100, symbol() + wm, "PrecisionGate"))
    wm_w, _ = wordmark(WHITE, 128)
    (OUT / "logo-horizontal-white.svg").write_text(svg(W, 100, symbol(WHITE, BLUE) + wm_w, "PrecisionGate"))
    pad = 24
    (OUT / "logo-horizontal-on-navy.svg").write_text(
        svg(W + 2 * pad, 100 + 2 * pad, symbol(WHITE, BLUE, pad, pad) + wordmark(WHITE, 128 + pad, 76 + pad)[0], "PrecisionGate", NAVY))
    # Optional endorsement: "by STRATX", small and muted, after the wordmark
    by, xe = text_paths("by STRATX", W + 14, 76, 17, tracking=0.02)
    (OUT / "logo-horizontal-by-stratx.svg").write_text(
        svg(xe + 2, 100, symbol() + wm + f'<path d="{by}" fill="#5B6B80"/>', "PrecisionGate by STRATX"))
    (OUT / "symbol.svg").write_text(svg(100, 100, symbol(), "PrecisionGate"))
    (OUT / "symbol-white.svg").write_text(svg(100, 100, symbol(WHITE, BLUE), "PrecisionGate"))
    # App icon: white rounded tile with the symbol at 62%; favicon: symbol fills the square
    icon = (f'<rect width="180" height="180" rx="40" fill="{WHITE}"/>' + symbol(NAVY, BLUE, 34, 34, 1.12))
    (OUT / "app-icon.svg").write_text(svg(180, 180, icon, "PrecisionGate"))
    # Favicon: same mark, dot enlarged so it survives at 16 px
    fav = symbol().replace(f'r="{DOT[2]}"', 'r="10"')
    (OUT / "favicon.svg").write_text(svg(100, 100, fav, "PrecisionGate"))
    print("Logo set written to", OUT)


if __name__ == "__main__":
    main()
