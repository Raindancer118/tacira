import io, sys
import uharfbuzz as hb
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen

src = TTFont("/home/tom/.claude/skills/marktfaehigkeit/assets/fonts/jakarta.woff2")
font = instantiateVariableFont(src, {"wght": 600})
font.flavor = None
buf = io.BytesIO(); font.save(buf); data = buf.getvalue()
gs = font.getGlyphSet()
face = hb.Face(data); hbfont = hb.Font(face)
UPM = 1000
TRACK = -15  # -0.015em like the drafts

def shape(text):
    b = hb.Buffer(); b.add_str(text); b.guess_segment_properties()
    hb.shape(hbfont, b, {"kern": True, "liga": False})
    order = font.getGlyphOrder()
    x, paths, xs = 0, [], []
    for info, pos in zip(b.glyph_infos, b.glyph_positions):
        name = order[info.codepoint]
        pen = SVGPathPen(gs)
        gs[name].draw(TransformPen(pen, (1, 0, 0, -1, x + pos.x_offset, 0)))
        paths.append(pen.getCommands()); xs.append((x, pos.x_advance, name))
        x += pos.x_advance + TRACK
    return " ".join(paths), x - TRACK, xs

def dot_for(xs, idx):
    # dotless i stem: centre of its advance, dot sits where the regular i dot would
    x, adv, _ = xs[idx]
    glyph = gs["i"]
    from fontTools.pens.boundsPen import BoundsPen
    bp = BoundsPen(gs); gs["dotlessi"].draw(bp)
    x0, y0, x1, y1 = bp.bounds
    cx = x + (x0 + x1) / 2
    r = 0.095 * UPM
    cy = -(y1 + 0.06 * UPM + r)   # gap above the stem, y flipped
    return cx, cy, r

ASC = 760; DESC = 230  # generous box around x-height text with dot

def wordmark(fill, accent, path_out):
    d, w, xs = shape("tacıra")
    cx, cy, r = dot_for(xs, 3)
    top = min(-ASC, cy - r) - 40; h = DESC - top + 40 - 200
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="-40 {top:.0f} {w+80:.0f} {(-top)+60:.0f}"><title>tacira</title><path fill="{fill}" d="{d}"/><circle fill="{accent}" cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}"/></svg>'
    open(path_out, "w").write(svg)

def icon(bg, fill, accent, path_out, size=1024, radius=0.22):
    d, w, xs = shape("tı")
    cx, cy, r = dot_for(xs, 1)
    from fontTools.pens.boundsPen import BoundsPen
    # vertical extent: from dot top to baseline
    top, bottom = cy - r, 0
    scale = size * 0.50 / (bottom - top)
    tx = size / 2 - w * scale / 2
    ty = size / 2 - (top + bottom) / 2 * scale
    rr = size * radius
    bgrect = f'<rect width="{size}" height="{size}" rx="{rr:.0f}" fill="{bg}"/>' if bg else ""
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}">{bgrect}'
           f'<g transform="translate({tx:.1f} {ty:.1f}) scale({scale:.4f})"><path fill="{fill}" d="{d}"/>'
           f'<circle fill="{accent}" cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}"/></g></svg>')
    open(path_out, "w").write(svg)

wordmark("#121417", "#3fa596", "tacira-wortmarke-hell.svg")
wordmark("#eceef0", "#4fb3a6", "tacira-wortmarke-dunkel.svg")
wordmark("#121417", "#c0392b", "tacira-wortmarke-hell-aufnahme.svg")
icon("#121417", "#eceef0", "#4fb3a6", "tacira-icon.svg")
icon("#f3f3f1", "#121417", "#3fa596", "tacira-icon-hell.svg")
print("ok")

def wordmark_without_dot(fill, path_out):
    """For the app header: the dot is drawn by the UI as status light. Prints its geometry."""
    d, w, xs = shape("tacıra")
    cx, cy, r = dot_for(xs, 3)
    top = min(-ASC, cy - r) - 40
    vb = (-40, top, w + 80, (-top) + 60)
    open(path_out, "w").write(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{vb[0]} {vb[1]:.0f} {vb[2]:.0f} {vb[3]:.0f}"><path fill="{fill}" d="{d}"/></svg>')
    # dot centre and radius as fractions of the viewBox, for positioning in the UI
    print(f"dot_x={(cx - vb[0]) / vb[2]:.4f} dot_y={(cy - vb[1]) / vb[3]:.4f} dot_r_w={r / vb[2]:.4f} aspect={vb[2] / vb[3]:.4f}")


if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] == "ui":
    wordmark_without_dot("#eceef0", "../../client/ui/wortmarke.svg")
