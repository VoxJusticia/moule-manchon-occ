"""Aide des paramètres : schéma coté (SVG) + explication, pour l'interface et pour la documentation.

    python -m moule_manchon.aide        régénère docs/PARAMETRES.md et docs/schemas/*.svg

Les schémas sont des vues de principe (pas à l'échelle) : seule la cote du paramètre choisi est
dessinée, en rouge. La même source sert à la fenêtre « ? » de l'interface et à la documentation.
"""
from __future__ import annotations

import math
from pathlib import Path

W, H = 560, 380
INK, FAINT, ACC = "#3d4b5c", "#9aa7b5", "#d62828"
CORE, SIL, SHELL, FRAME, BLUE = "#e9dcc6", "#f2b6c6", "#c7d6ea", "#a9bdd6", "#2e86de"


# ====================================================================== petit dessinateur SVG
class S:
    def __init__(self, view):
        self.el = []
        self.view = view

    def add(self, s):
        self.el.append(s)

    def rect(self, x, y, w, h, fill="none", stroke=INK, sw=1.5, dash=None, rx=0):
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.add(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx}" fill="{fill}" '
                 f'stroke="{stroke}" stroke-width="{sw}"{d}/>')

    def path(self, d, fill="none", stroke=INK, sw=1.5, dash=None):
        da = f' stroke-dasharray="{dash}"' if dash else ""
        self.add(f'<path d="{d}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}" '
                 f'stroke-linejoin="round"{da}/>')

    def poly(self, pts, fill="none", stroke=INK, sw=1.5, dash=None, close=True):
        d = "M " + " L ".join(f"{x:.1f},{y:.1f}" for x, y in pts) + (" Z" if close else "")
        self.path(d, fill, stroke, sw, dash)

    def ellipse(self, cx, cy, rx, ry, fill="none", stroke=INK, sw=1.5, dash=None):
        d = f' stroke-dasharray="{dash}"' if dash else ""
        self.add(f'<ellipse cx="{cx}" cy="{cy}" rx="{rx}" ry="{ry}" fill="{fill}" stroke="{stroke}" '
                 f'stroke-width="{sw}"{d}/>')

    def circle(self, cx, cy, r, fill="none", stroke=INK, sw=1.5, dash=None):
        self.ellipse(cx, cy, r, r, fill, stroke, sw, dash)

    def line(self, x1, y1, x2, y2, stroke=INK, sw=1.2, dash=None, arrow=False):
        d = f' stroke-dasharray="{dash}"' if dash else ""
        m = ' marker-end="url(#a)"' if arrow else ""
        self.add(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{stroke}" '
                 f'stroke-width="{sw}"{d}{m}/>')

    def text(self, x, y, s, color=INK, size=12, anchor="middle", bold=False):
        b = ' font-weight="bold"' if bold else ""
        s = s.replace("&", "&amp;").replace("<", "&lt;")
        self.add(f'<text x="{x:.1f}" y="{y:.1f}" fill="{color}" font-size="{size}" text-anchor="{anchor}"{b}>'
                 f'{s}</text>')

    def label(self, x, y, s, anchor="middle"):
        """Étiquette de cote : texte rouge sur fond blanc."""
        w = 6.6 * len(s) + 8
        x0 = x - w / 2 if anchor == "middle" else (x if anchor == "start" else x - w)
        self.rect(x0, y - 12, w, 16, fill="white", stroke="none", sw=0, rx=3)
        self.text(x, y, s, ACC, 12, anchor, bold=True)

    def dim(self, x1, y1, x2, y2, s, off=20, tpos=0.5, tdx=0, tdy=0):
        """Cote entre deux points : lignes d'attache, ligne cotée fléchée, texte."""
        dx, dy = x2 - x1, y2 - y1
        L = math.hypot(dx, dy) or 1
        nx, ny = -dy / L, dx / L
        ax, ay, bx, by = x1 + nx * off, y1 + ny * off, x2 + nx * off, y2 + ny * off
        sg = 1 if off >= 0 else -1
        for (px, py), (qx, qy) in (((x1, y1), (ax, ay)), ((x2, y2), (bx, by))):
            if abs(off) > 2:
                self.line(px + nx * 3 * sg, py + ny * 3 * sg, qx + nx * 5 * sg, qy + ny * 5 * sg, ACC, 1)
        self.add(f'<line x1="{ax:.1f}" y1="{ay:.1f}" x2="{bx:.1f}" y2="{by:.1f}" stroke="{ACC}" stroke-width="1.6" '
                 f'marker-start="url(#d)" marker-end="url(#d)"/>')
        tx, ty = ax + (bx - ax) * tpos + nx * 14 * sg + tdx, ay + (by - ay) * tpos + ny * 14 * sg + 4 + tdy
        self.label(tx, ty, s)

    def leader(self, x, y, tx, ty, s, anchor="start"):
        self.add(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="2.5" fill="{ACC}"/>')
        self.line(x, y, tx, ty - 4, ACC, 1.3)
        self.label(tx + (4 if anchor == "start" else -4), ty, s, anchor)

    def arc(self, cx, cy, r, a0, a1, s, tr=None):
        """Arc d'angle (degrés, sens trigonométrique, 0° vers la droite) avec flèche et texte."""
        p = lambda a: (cx + r * math.cos(math.radians(a)), cy - r * math.sin(math.radians(a)))
        (x0, y0), (x1, y1) = p(a0), p(a1)
        large = 1 if abs(a1 - a0) > 180 else 0
        sweep = 0 if a1 > a0 else 1
        self.add(f'<path d="M {x0:.1f},{y0:.1f} A {r},{r} 0 {large} {sweep} {x1:.1f},{y1:.1f}" fill="none" '
                 f'stroke="{ACC}" stroke-width="1.6" marker-end="url(#d)"/>')
        tx, ty = p((a0 + a1) / 2) if tr is None else (cx + tr * math.cos(math.radians((a0 + a1) / 2)),
                                                      cy - tr * math.sin(math.radians((a0 + a1) / 2)))
        self.label(tx, ty + 4, s)

    def svg(self):
        head = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
                f'font-family="Segoe UI, Arial, sans-serif">'
                '<defs><marker id="d" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
                f'orient="auto-start-reverse"><path d="M0,1 L10,5 L0,9 z" fill="{ACC}"/></marker>'
                '<marker id="a" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
                f'orient="auto-start-reverse"><path d="M0,1 L10,5 L0,9 z" fill="{INK}"/></marker>'
                '<pattern id="h" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
                f'<line x1="0" y1="0" x2="0" y2="6" stroke="{FAINT}" stroke-width="1"/></pattern></defs>'
                f'<rect width="{W}" height="{H}" fill="white"/>')
        foot = f'<text x="10" y="{H - 8}" fill="{FAINT}" font-size="11">{self.view} — schéma de principe, pas à l\'échelle</text>'
        return head + "".join(self.el) + foot + "</svg>"


def _ell(cx, cy, rx, ry, a):
    t = math.radians(a)
    return cx + rx * math.cos(t), cy - ry * math.sin(t)


# ====================================================================== vues
def v_dessus(k):
    """Coupe horizontale du moule assemblé (vue de dessus)."""
    s = S("Vue de dessus, coupe horizontale du moule")
    cx, cy = 280, 195
    off = 18 if k == "partOffset" else 0
    py = cy + off
    s.ellipse(cx, cy, 150, 108, SHELL)
    s.rect(62, py - 8, 436, 16, FRAME, INK, 1.2)                  # plaque de joint (2 demi-plaques)
    s.line(62, py, 498, py, INK, 0.8, "2,2")
    s.ellipse(cx, cy, 124, 84, SIL)
    s.ellipse(cx, cy, 104, 64, CORE)
    for x0 in (48, 498):                                          # cadre : parois d'extrémité + rebords
        s.rect(x0, 70, 14, 250, FRAME)
    for x0 in (48, 440):
        for y0 in (70, 306):
            s.rect(x0, y0, 72, 14, FRAME)
    s.text(cx, cy + 4, "moignon (noyau)", INK, 11)
    s.text(cx, cy - 72, "silicone", INK, 11)
    s.text(cx + 128, cy - 78, "coque", INK, 11, "start")
    s.text(128, 82, "cadre", INK, 11, "start")
    s.text(cx, 352, "plaque de joint : un demi-moule de chaque côté", FAINT, 11)
    s.line(280, 340, 280, py + 10, FAINT, 1, arrow=True)
    if k == "plateT":
        s.dim(440, py - 8, 440, py, "", off=-14)
        s.label(440, py - 40, "plaque d'un demi-moule")
    elif k == "frameWall":
        s.dim(48, 250, 62, 250, "épaisseur", off=-16, tdx=50)
    elif k == "frameLip":
        s.dim(48, 70, 120, 70, "rebord de prise", off=-14, tdx=40)
    elif k == "frameGap":
        s.line(30, 70, 530, 70, ACC, 1, "4,3")
        s.dim(cx + 60, 70, cx + 60, cy - 108, "jeu", off=-14, tdx=4)
        s.leader(cx, cy - 108, 330, 40, "point le plus haut de la coque")
    elif k == "sideMargin":
        s.dim(48, 150, 130, 150, "marge latérale", off=-30)
    elif k == "shell":
        s.dim(cx, cy - 84, cx, cy - 108, "coque", off=-16, tdx=16)
    elif k == "partOffset":
        s.line(30, cy, 530, cy, BLUE, 1.2, "6,4")
        s.text(70, cy - 14, "axe du moignon", BLUE, 11, "start")
        s.dim(440, cy, 440, py, "décalage", off=-20, tdx=20)
    return s


def v_face(k):
    """Face de la plaque de joint d'un demi-moule (regard perpendiculaire à la plaque)."""
    s = S("Vue de face, sur la plaque de joint d'un demi-moule")
    X0, X1, ZT, ZB = 60, 500, 18, 350
    s.rect(X0, ZT, X1 - X0, ZB - ZT, "#e3ebf5")
    s.rect(X0, ZT, 14, ZB - ZT, FRAME, INK, 1)
    s.rect(X1 - 14, ZT, 14, ZB - ZT, FRAME, INK, 1)
    s.rect(X0, ZB - 16, X1 - X0, 16, FRAME, INK, 1)
    sil = lambda r: (f"M {280 - r},{ZB - 16} L {280 - r},150 A {r},{80 + r - 115} 0 0 1 {280 + r},150 "
                     f"L {280 + r},{ZB - 16}")
    s.path(sil(115) + " Z", SHELL)
    # paroi autour du support : dépasse la coque (silicone + coque + dépassement)
    s.rect(280 - 127, 270, 254, ZB - 16 - 270, SHELL, ACC if k == "ringExtra" else INK, 1.6 if k == "ringExtra" else 1.5)
    s.rect(281 - 115, 268, 228, 6, SHELL, SHELL, 0)
    s.path(sil(88) + " Z", SIL)
    s.path("M 222,270 L 222,165 A 58,62 0 0 1 338,165 L 338,270 Z", CORE)
    s.rect(222, 270, 116, ZB - 16 - 270, CORE)
    s.line(150, 270, 410, 270, "#e07b39", 1.4, "6,4")
    s.text(282, 264, "coupe", "#e07b39", 10)
    s.text(280, 210, "moignon", INK, 11)
    s.text(280, 316, "support", INK, 11)
    # vis : centres sur le contour de la coque décalé
    R0 = 115 + 28
    pts = []
    L1 = (ZB - 16 - 22) - 150
    arc_len = math.pi * R0 * 0.80
    total = 2 * L1 + arc_len
    n = 9
    for i in range(n):
        t = (i + 0.5) / n * total
        if t < L1:
            pts.append((280 - R0, ZB - 38 - t))
        elif t < L1 + arc_len:
            a = 180 - (t - L1) / arc_len * 180
            pts.append((280 + R0 * math.cos(math.radians(a)), 150 - (R0 - 5) * 0.82 * math.sin(math.radians(a))))
        else:
            pts.append((280 + R0, 150 + (t - L1 - arc_len)))
    hi = k in ("boltD", "boltPitch", "boltN", "boltOffset", "boltMode")
    for i, (x, y) in enumerate(pts):
        s.circle(x, y, 6, "white", ACC if hi else INK, 1.6 if hi else 1.2)
        if k in ("boltN", "boltMode"):
            s.text(x + (14 if x >= 280 else -14), y + 4, str(i + 1), ACC, 11, bold=True)
    pins = k in ("pinOn", "pinD", "pinInset")
    if pins:
        for x in (X0 + 30, X1 - 30):
            for y in (ZT + 18, ZB - 34):
                s.circle(x, y, 5, "white", ACC, 1.6)
    air = k in ("airD", "airZ")
    if air:
        s.circle(280, 190, 6, "white", ACC, 1.8)
    s.text(X0 + 20, ZT + 34, "cadre", INK, 11, "start")
    if k == "topMargin":
        s.dim(420, 70, 420, ZT, "marge en haut", off=0, tdx=50)
        s.line(280, 70, 425, 70, ACC, 1, "3,3")
        s.line(400, ZT, 425, ZT, ACC, 1)
    elif k == "bottomT":
        s.dim(440, ZB, 440, ZB - 16, "fond", off=20)
    elif k == "ringExtra":
        s.dim(165, 300, 153, 300, "dépassement", off=0, tdx=-40, tdy=-26)
        s.text(280, 46, "paroi du moule autour du support", ACC, 12, bold=True)
    elif k == "boltD":
        x, y = pts[1]
        s.leader(x + 4, y - 4, x + 60, y - 40, "Ø trou")
    elif k == "boltPitch":
        (xa, ya), (xb, yb) = pts[0], pts[1]
        s.dim(xa, ya, xb, yb, "pas", off=-26)
    elif k == "boltOffset":
        x, y = pts[1]
        s.dim(165, y, x + 6, y, "bord du trou / coque", off=-22, tdx=-10)
    elif k == "pinD":
        s.leader(X0 + 34, ZT + 22, X0 + 90, ZT + 60, "Ø trou d'angle")
    elif k == "pinInset":
        s.dim(X0 + 30, ZT, X0 + 30, ZT + 13, "retrait", off=-40, tdx=30)
    elif k == "airZ":
        s.dim(460, ZB, 460, 190, "hauteur depuis le bas", off=0, tdx=-40)
        s.line(286, 190, 465, 190, ACC, 1, "3,3")
    elif k == "airD":
        s.leader(284, 186, 330, 150, "Ø trou d'air")
    return s


def v_support(k):
    """Section horizontale du support (vue de dessus) : ergots, drain, plan de joint."""
    s = S("Vue de dessus du support (section à la hauteur de coupe)")
    cx, cy, rx, ry = 270, 190, 120, 95
    s.ellipse(cx, cy, rx, ry, CORE)
    for a in (-16, 142, -107):
        x, y = _ell(cx, cy, rx, ry, a)
        nx, ny = math.cos(math.radians(a)) / rx, -math.sin(math.radians(a)) / ry
        L = math.hypot(nx, ny)
        nx, ny = nx / L, ny / L
        rot = math.degrees(math.atan2(ny, nx))
        hi = k in ("ergW", "ergDepth", "ergAngles")
        s.add(f'<g transform="translate({x:.1f},{y:.1f}) rotate({rot:.1f})">'
              f'<rect x="-4" y="-20" width="22" height="40" fill="{CORE}" stroke="{ACC if hi else INK}" '
              f'stroke-width="{1.6 if hi else 1.3}"/></g>')
        if k == "ergW" and a == -16:
            s.add(f'<g transform="translate({x:.1f},{y:.1f}) rotate({rot:.1f})">'
                  f'<line x1="34" y1="-20" x2="34" y2="20" stroke="{ACC}" stroke-width="1.6" '
                  'marker-start="url(#d)" marker-end="url(#d)"/>'
                  f'<line x1="20" y1="-20" x2="38" y2="-20" stroke="{ACC}"/><line x1="20" y1="20" x2="38" y2="20" '
                  f'stroke="{ACC}"/></g>')
            s.label(x + 76, y + 30, "largeur")
        if k == "ergDepth" and a == -16:
            s.add(f'<g transform="translate({x:.1f},{y:.1f}) rotate({rot:.1f})">'
                  f'<line x1="0" y1="30" x2="18" y2="30" stroke="{ACC}" stroke-width="1.6" '
                  'marker-start="url(#d)" marker-end="url(#d)"/>'
                  f'<line x1="18" y1="20" x2="18" y2="34" stroke="{ACC}"/></g>')
            s.label(x + 50, y + 52, "saillie")
    # drain
    drain = k in ("drainOn", "drainD", "drainDepth", "drainAngle")
    a = 75
    x, y = _ell(cx, cy, rx, ry, a)
    nx, ny = math.cos(math.radians(a)) / rx, -math.sin(math.radians(a)) / ry
    L = math.hypot(nx, ny)
    nx, ny = nx / L, ny / L
    r, dpt = 22, 9
    ccx, ccy = x + nx * (r - dpt), y + ny * (r - dpt)
    s.circle(ccx, ccy, r, "white", ACC if drain else INK, 1.6 if drain else 1.2, "4,3")
    s.add(f'<ellipse cx="{cx}" cy="{cy}" rx="{rx}" ry="{ry}" fill="none" stroke="{INK}" stroke-width="1.5"/>')
    s.text(ccx + 30, ccy - 18, "drain", INK, 11, "start")
    # repère : 0° = +X = normale au plan de joint
    s.line(cx, cy, cx + 200, cy, FAINT, 1, arrow=True)
    s.text(cx + 205, cy + 4, "0°", INK, 11, "start")
    s.text(cx + 198, cy - 8, "normale au plan de joint", FAINT, 10, "end")
    if k == "partAngle":
        s.line(cx - 200, cy, cx + 200, cy, FAINT, 1, "2,3")
        s.text(cx - 205, cy + 4, "X du scan", FAINT, 10, "end")
        t = math.radians(30)
        s.line(cx, cy, cx + 170 * math.cos(t), cy - 170 * math.sin(t), ACC, 1.6, arrow=True)
        s.line(cx + 150 * math.sin(t), cy + 150 * math.cos(t), cx - 150 * math.sin(t), cy - 150 * math.cos(t),
               BLUE, 2, "8,4")
        s.arc(cx, cy, 120, 0, 30, "angle", tr=140)
        s.text(cx - 150 * math.sin(t) - 6, cy - 150 * math.cos(t) + 4, "plan de joint", BLUE, 11, "end")
    else:
        s.line(cx, cy - 150, cx, cy + 150, BLUE, 2, "8,4")
        s.text(cx + 6, cy - 136, "plan de joint", BLUE, 11, "start")
    s.text(cx, cy + 4, "support", INK, 11)
    if k == "ergAngles":
        s.arc(cx, cy, 70, 0, -16, "-16°", tr=88)
        s.arc(cx, cy, 52, 0, 142, "142°", tr=70)
        s.arc(cx, cy, 34, 0, -107, "-107°", tr=50)
    elif k == "drainAngle":
        s.arc(cx, cy, 60, 0, 75, "angle du drain", tr=82)
    elif k == "drainD":
        s.leader(ccx - 15, ccy - 15, ccx - 80, ccy - 40, "Ø", "end")
    elif k == "drainDepth":
        s.dim(x, y, x - nx * dpt, y - ny * dpt, "profondeur", off=-36, tdx=-30)
    return s


def v_noyau(k):
    """Vue de côté du noyau : moignon, support, ergots, logement."""
    s = S("Vue de côté du noyau (moignon + support)")
    G, Z = 340, 260
    s.path(f"M 190,{Z} C 185,170 205,70 270,62 C 335,70 355,170 350,{Z} Z", CORE)
    s.rect(190, Z, 160, G - Z, CORE)
    s.rect(230, Z, 32, G - Z, "url(#h)", INK, 1)
    s.text(246, Z - 6, "drain", INK, 10)
    for x0 in (172, 350):
        s.rect(x0, 280, 18, 40, CORE, ACC if k.startswith("erg") else INK, 1.4)
    s.line(140, Z, 420, Z, "#e07b39", 1.6 if k == "zCut" else 1.2, "6,4")
    s.text(425, Z + 4, "plan de coupe", "#e07b39", 11, "start")
    s.line(60, G, 500, G, INK, 1)
    s.text(270, 170, "moignon", INK, 11)
    s.text(300, 305, "support", INK, 11)
    if k in ("baseClear", "ergClear"):
        g = 8
        if k == "baseClear":
            s.rect(190 - g, Z, 160 + 2 * g, G - Z + g, "none", ACC, 1.2, "5,3")
            s.dim(350, 240, 358, 240, "jeu", off=0, tdy=-20)
            s.text(270, 30, "logement du support dans le moule (pointillés)", ACC, 12, bold=True)
        else:
            s.rect(350, 280 - g, 18 + g, 40 + 2 * g, "none", ACC, 1.2, "5,3")
            s.dim(368, 300, 376, 300, "jeu", off=0, tdy=-26, tdx=20)
            s.text(270, 30, "poche de l'ergot dans le moule (pointillés)", ACC, 12, bold=True)
    elif k == "baseH":
        s.dim(120, Z, 120, G, "hauteur du support", off=0, tdx=-60)
        s.line(120, Z, 190, Z, ACC, 1, "3,3")
        s.line(120, G, 190, G, ACC, 1)
    elif k == "ergH":
        s.dim(368, 280, 368, 320, "hauteur", off=-24)
    elif k == "ergZ":
        s.dim(400, G, 400, 320, "depuis le bas", off=0, tdx=50)
        s.line(368, 320, 405, 320, ACC, 1, "3,3")
    elif k == "ergDepth":
        s.dim(350, 280, 368, 280, "saillie", off=-14)
    elif k == "ergFillet":
        s.leader(350, 320, 410, 340, "congé au pied (R)")
    elif k == "zCut":
        s.leader(160, Z, 20, Z - 60, "hauteur de coupe (curseur)")
    elif k == "drainOn":
        s.leader(246, 300, 140, 300, "rainure de drain", "end")
    return s


def v_tube(k):
    """Vue de côté du tube d'injection et de son renfort à 45°."""
    s = S("Vue de côté du tube d'injection")
    s.rect(40, 40, 340, 300, "#e3ebf5", INK, 1)
    s.path("M 40,90 C 160,80 215,120 230,180 C 245,250 160,300 40,300 Z", SIL)
    s.path("M 40,120 C 130,115 175,140 190,180 C 200,230 140,270 40,270 Z", CORE)
    s.text(90, 200, "moignon", INK, 11)
    s.text(120, 100, "silicone", INK, 11)
    s.text(300, 60, "demi-moule", INK, 11)
    s.line(380, 20, 380, 360, ACC if k == "tubeExt" else INK, 1.2, "6,4")
    s.text(384, 30, "face extérieure du cadre", INK, 10, "start")
    q, xe, ty, od, idd = 228, 450, 150, 26, 16
    xg = xe - 40
    sup = k in ("tubeSupport", "tubeFree", "tubeSupportW")
    s.poly([(q, ty + od / 2), (xg, ty + od / 2), (q, ty + od / 2 + (xg - q))], SHELL, ACC if sup else INK,
           1.6 if sup else 1.2)
    s.text(q + 40, ty + 110, "renfort 45°", INK, 11, "start")
    s.rect(q, ty - od / 2, xe - q, od, SHELL, ACC if k in ("tubeOD", "tubeID") else INK, 1.4)
    s.line(q, ty - idd / 2, xe, ty - idd / 2, INK, 1, "4,3")
    s.line(q, ty + idd / 2, xe, ty + idd / 2, INK, 1, "4,3")
    s.add(f'<circle cx="{q}" cy="{ty}" r="4" fill="#8e44ad"/>')
    s.text(q - 8, ty - 18, "point d'injection", "#8e44ad", 11, "end")
    if k == "tubeExt":
        s.dim(380, ty - od / 2, xe, ty - od / 2, "dépassement", off=-26)
    elif k == "tubeFree":
        s.dim(xg, ty + od / 2, xe, ty + od / 2, "longueur libre", off=30, tdx=20)
    elif k == "tubeOD":
        s.dim(xe, ty - od / 2, xe, ty + od / 2, "Ø ext.", off=-16, tdx=16)
    elif k == "tubeID":
        s.dim(xe, ty - idd / 2, xe, ty + idd / 2, "Ø int.", off=-34, tdx=20)
    if k == "tubeSupportW":
        cx, cy = 490, 240
        s.text(cx, cy - 40, "tube vu de bout", INK, 10)
        s.poly([(cx - 13, cy), (cx + 13, cy), (cx + 13, cy + 70), (cx - 13, cy + 70)], SHELL, ACC, 1.4)
        s.circle(cx, cy, 13, SHELL, INK, 1.4)
        s.circle(cx, cy, 8, "white", INK, 1)
        s.dim(cx - 13, cy + 70, cx + 13, cy + 70, "largeur", off=-16)
    return s


def v_conges(k):
    """Détail des congés : angle rentrant et arête externe."""
    s = S("Détail en coupe : congés")
    s.path("M 60,330 L 60,90 Q 60,70 80,70 L 200,70 L 200,200 Q 200,250 250,250 L 500,250 L 500,330 Z", SHELL)
    s.text(320, 300, "pièce imprimée (coupe)", INK, 11)
    s.add(f'<circle cx="250" cy="200" r="2" fill="{FAINT}"/>')
    if k == "filletIn":
        s.path("M 200,200 Q 200,250 250,250", "none", ACC, 3)
        s.dim(250, 200, 250, 250, "R", off=-20, tdx=-10)
        s.text(330, 180, "angle rentrant (ex. coque / plaque)", ACC, 12, bold=True)
    elif k == "filletOut":
        s.path("M 60,90 Q 60,70 80,70", "none", ACC, 3)
        s.leader(64, 76, 130, 40, "R : arête externe")
    return s


def v_silicone(k):
    """Coupe de la peau : épaisseur de base et zone plus épaisse."""
    s = S("Coupe de la peau : épaisseur du silicone")
    s.path("M 40,300 L 40,220 C 200,215 360,215 520,220 L 520,300 Z", CORE)
    s.path("M 40,220 C 200,215 360,215 520,220 L 520,180 C 440,178 400,178 370,165 C 330,130 230,130 190,165 "
           "C 160,178 120,178 40,180 Z", SIL)
    s.text(280, 265, "moignon (peau)", INK, 11)
    s.text(470, 205, "silicone", INK, 11)
    s.add(f'<rect x="190" y="110" width="180" height="16" fill="white"/>')
    s.text(280, 122, "zone tracée sur la peau", INK, 11)
    if k == "liner":
        s.dim(100, 218, 100, 179, "base", off=-20)
    elif k == "zoneThick":
        s.dim(280, 217, 280, 141, "zone", off=-26)
    return s


VIEWS = dict(dessus=v_dessus, face=v_face, support=v_support, noyau=v_noyau, tube=v_tube, conges=v_conges,
             silicone=v_silicone)

# ====================================================================== textes
# clé : (titre FR, titre EN, vue ou None, texte FR, texte EN)
DOC = {
    "zCut": ("Hauteur de coupe", "Cut height", "noyau",
             "Hauteur (repère du scan) où le moignon est coupé. Au-dessus : la partie moulée en silicone. "
             "En dessous : remplacée par le support du noyau.",
             "Height (scan coordinates) where the limb is cut. Above: the part moulded in silicone. Below: "
             "replaced by the core support."),
    "partAngle": ("Plan de joint : angle", "Parting plane: angle", "support",
                  "Orientation du plan qui sépare les deux demi-moules, donnée par l'angle de sa normale. "
                  "« auto » : inclinaison du moignon + 90°.",
                  "Orientation of the plane splitting the two mold halves, given by the angle of its normal. "
                  "\"auto\": limb inclination + 90°."),
    "partOffset": ("Plan de joint : décalage", "Parting plane: offset", "dessus",
                   "Déplace le plan de joint parallèlement à lui-même (peut être négatif).",
                   "Moves the parting plane parallel to itself (may be negative)."),
    "liner": ("Épaisseur de silicone de base", "Base silicone thickness", "silicone",
              "Épaisseur du liner partout où aucune zone n'est tracée. C'est un vrai décalage : chaque point de la "
              "peau est au moins à cette distance de la surface extérieure du silicone.",
              "Liner thickness wherever no zone is drawn. It is a true offset: every point of the skin is at least "
              "this far from the outer surface of the silicone."),
    "zoneThick": ("Épaisseur de la zone", "Zone thickness", "silicone",
                  "Épaisseur du silicone dans la zone sélectionnée (ou la prochaine zone tracée). La transition "
                  "avec l'épaisseur de base est progressive.",
                  "Silicone thickness in the selected zone (or the next one drawn). The transition with the base "
                  "thickness is smooth."),
    "baseH": ("Hauteur du support", "Support height", "noyau",
              "Hauteur du support du noyau, sous le plan de coupe. Il tient le noyau dans son logement au fond du "
              "moule.",
              "Height of the core support, below the cut plane. It holds the core in its pocket at the bottom of "
              "the mold."),
    "ergAngles": ("Ergots : angles", "Locating pins: angles", "support",
                  "Position des ergots autour du support, en degrés, séparés par des virgules. 0° = normale au "
                  "plan de joint, sens trigonométrique. Un ergot coupé par le plan de joint s'affiche en rouge.",
                  "Positions of the locating pins around the support, in degrees, comma-separated. 0° = parting "
                  "plane normal, counter-clockwise. A pin cut by the parting plane is shown in red."),
    "ergW": ("Largeur ergot", "Pin width", "support",
             "Largeur de chaque ergot, mesurée le long du contour du support.",
             "Width of each pin, measured along the support outline."),
    "ergDepth": ("Saillie ergot", "Pin protrusion", "noyau",
                 "De combien l'ergot dépasse du support.", "How far the pin sticks out of the support."),
    "ergH": ("Hauteur ergot", "Pin height", "noyau", "Hauteur de chaque ergot.", "Height of each pin."),
    "ergZ": ("Ergot : hauteur depuis le bas", "Pin: height from bottom", "noyau",
             "Distance entre le bas du support et le bas de l'ergot.",
             "Distance from the bottom of the support to the bottom of the pin."),
    "ergClear": ("Jeu ergot / poche", "Pin / pocket clearance", "noyau",
                 "Jeu entre l'ergot et sa poche dans le moule, sur chaque face.",
                 "Clearance between the pin and its pocket in the mold, on each face."),
    "ergFillet": ("Congé du pied des ergots", "Pin foot fillet", "noyau",
                  "Petit arrondi entre l'ergot et le support (les autres arêtes de l'ergot restent vives).",
                  "Small fillet between the pin and the support (the other pin edges stay sharp)."),
    "baseClear": ("Jeu support / logement", "Support / pocket clearance", "noyau",
                  "Jeu entre le support du noyau et son logement dans le moule, sur chaque face.",
                  "Clearance between the core support and its pocket in the mold, on each face."),
    "drainOn": ("Rainure de drain", "Drain groove", "support",
                "Rainure verticale creusée dans le support : elle reste vide (le liner est calculé sans elle).",
                "Vertical groove cut into the support: it stays empty (the liner is computed without it)."),
    "drainAngle": ("Drain : angle", "Drain: angle", "support",
                   "Position du drain autour du support (même repère que les ergots).",
                   "Position of the drain around the support (same reference as the pins)."),
    "drainD": ("Drain : Ø", "Drain: diameter", "support", "Diamètre de la rainure de drain.",
               "Diameter of the drain groove."),
    "drainDepth": ("Drain : profondeur", "Drain: depth", "support",
                   "Profondeur de la rainure dans le support, mesurée depuis son contour.",
                   "Depth of the groove into the support, measured from its outline."),
    "ringExtra": ("Paroi du support : dépassement de la coque", "Support wall: protrusion past the shell", "face",
                  "Paroi du moule autour du logement du support (en bas du moule). Elle est plus épaisse que la coque "
                  "pour faciliter l'impression : épaisseur = silicone au bord de coupe + coque + cette valeur, "
                  "donc elle dépasse la coque de cette valeur.",
                  "Mold wall around the support pocket (bottom of the mold). It is thicker than the shell to ease "
                  "printing: thickness = silicone at the cut edge + shell + this value, so it sticks out past the "
                  "shell by this value."),
    "shell": ("Épaisseur de coque", "Shell thickness", "dessus",
              "Épaisseur de la coque du moule autour du silicone.", "Thickness of the mold shell around the silicone."),
    "tubeID": ("Tube : Ø intérieur", "Tube: inner diameter", "tube", "Diamètre du passage du silicone.",
               "Diameter of the silicone channel."),
    "tubeOD": ("Tube : Ø extérieur", "Tube: outer diameter", "tube", "Diamètre extérieur du tube d'injection.",
               "Outer diameter of the injection tube."),
    "tubeExt": ("Tube : dépassement hors cadre", "Tube: extension past frame", "tube",
                "Longueur du tube qui dépasse de la face extérieure du cadre (pour brancher la seringue ou le "
                "tuyau).",
                "Length of tube sticking out past the outer face of the frame (to connect the syringe or hose)."),
    "tubeSupport": ("Renfort à 45° sous le tube", "45° support under the tube", "tube",
                    "Ajoute sous le tube un renfort incliné à 45° : il soutient le tube et s'imprime sans support.",
                    "Adds a 45° rib under the tube: it supports the tube and prints without supports."),
    "tubeFree": ("Renfort : longueur libre", "Support: free length", "tube",
                 "Longueur au bout du tube laissée sans renfort.", "Length at the end of the tube left without rib."),
    "tubeSupportW": ("Renfort : largeur", "Support: width", "tube",
                     "Largeur du renfort. 0 = Ø extérieur du tube (flancs tangents au tube).",
                     "Width of the rib. 0 = tube outer diameter (sides tangent to the tube)."),
    "airD": ("Trous d'air : Ø", "Air holes: diameter", "face",
             "Diamètre des trous d'air (un par demi-moule), pour démouler à l'air sous pression.",
             "Diameter of the air holes (one per mold half), to release the part with compressed air."),
    "airZ": ("Trous d'air : hauteur", "Air holes: height", "face",
             "Hauteur des trous d'air depuis le bas du moule. « auto » : milieu de la cavité.",
             "Height of the air holes from the bottom of the mold. \"auto\": middle of the cavity."),
    "boltD": ("Ø des trous de vis", "Bolt hole diameter", "face", "Diamètre des trous de vis traversant les deux "
              "plaques de joint.", "Diameter of the bolt holes through both parting plates."),
    "boltMode": ("Répartition des vis", "Bolt layout", "face",
                 "« pas » : la distance entre vis est imposée ; « nombre » : le nombre de vis est imposé. Les vis "
                 "sont réparties régulièrement autour de la coque.",
                 "\"pas\" (pitch): the distance between bolts is set; \"nombre\" (count): the number of bolts is "
                 "set. Bolts are spread evenly around the shell."),
    "boltPitch": ("Pas entre trous", "Bolt pitch", "face", "Distance entre deux vis voisines (mode « pas »).",
                  "Distance between two neighbouring bolts (\"pas\" mode)."),
    "boltN": ("Nombre de trous", "Number of bolts", "face", "Nombre de vis (mode « nombre »).",
              "Number of bolts (\"nombre\" mode)."),
    "boltOffset": ("Distance bord du trou / coque", "Hole edge / shell distance", "face",
                   "Distance entre le bord des trous de vis et la silhouette de la coque.",
                   "Distance between the edge of the bolt holes and the outline of the shell."),
    "pinOn": ("Trous d'angle", "Corner holes", "face", "Ajoute quatre trous dans les angles de la plaque.",
              "Adds four holes in the corners of the plate."),
    "pinD": ("Trous d'angle : Ø", "Corner holes: diameter", "face", "Diamètre des trous d'angle.",
             "Diameter of the corner holes."),
    "pinInset": ("Trous d'angle : retrait en haut", "Corner holes: top inset", "face",
                 "Distance entre le haut du cadre et le bord des trous d'angle du haut.",
                 "Distance from the top of the frame to the edge of the upper corner holes."),
    "plateT": ("Plaque de joint", "Parting plate", "dessus",
               "Épaisseur de la plaque de joint de chaque demi-moule (le joint fait donc deux fois cette valeur).",
               "Parting plate thickness of each mold half (the joint is therefore twice this value)."),
    "bottomT": ("Fond", "Bottom", "face", "Épaisseur du fond du moule.", "Thickness of the mold bottom."),
    "frameWall": ("Cadre (poignées) : épaisseur", "Frame (handles): thickness", "dessus",
                  "Épaisseur des parois du cadre aux deux extrémités de la plaque et de leurs rebords.",
                  "Thickness of the frame walls at both ends of the plate and of their lips."),
    "frameLip": ("Cadre : rebord de prise", "Frame: grip lip", "dessus",
                 "Longueur des rebords du cadre, sur lesquels on tire pour séparer les demi-moules.",
                 "Length of the frame lips, pulled on to separate the mold halves."),
    "frameGap": ("Jeu coque / cadre", "Shell / frame gap", "dessus",
                 "Retrait de la coque par rapport aux faces extérieures du cadre : la coque reste en retrait de "
                 "cette distance.",
                 "Set-back of the shell from the outer faces of the frame: the shell stays this far behind them."),
    "sideMargin": ("Marge latérale", "Side margin", "dessus",
                   "Distance minimale entre la coque et l'extérieur des parois d'extrémité du cadre (agrandie "
                   "automatiquement si les vis l'exigent).",
                   "Minimum distance between the shell and the outside of the frame end walls (enlarged "
                   "automatically if the bolts need it)."),
    "topMargin": ("Marge en haut", "Top margin", "face", "Hauteur du cadre au-dessus du haut de la coque.",
                  "Height of the frame above the top of the shell."),
    "filletIn": ("Congés des angles rentrants", "Inner fillets", "conges",
                 "Rayon des arrondis dans les angles rentrants, dont la jonction coque / plaque (moins de "
                 "concentration de contraintes).",
                 "Radius of the fillets in inner corners, including the shell / plate junction (less stress "
                 "concentration)."),
    "filletOut": ("Congés des arêtes externes", "Outer fillets", "conges",
                  "Rayon des arrondis sur les arêtes extérieures (pièces plus agréables, meilleure impression).",
                  "Radius of the rounds on outer edges (nicer parts, better printing)."),
    "pas": ("Pas de grille", "Grid step", None,
            "Finesse du calcul de l'épaississement (taille des cellules de la grille). Plus petit = plus précis "
            "mais plus lent et plus gourmand en mémoire.",
            "Resolution of the thickening computation (grid cell size). Smaller = more accurate but slower and "
            "more memory-hungry."),
    "surfaces": ("Surfaces organiques", "Organic surfaces", None,
                 "nurbs : peau et cavité en vraies surfaces lisses (B-spline), extérieur à facettes avec congés. "
                 "facettes : tout en petites faces planes. nurbs-integral : tout en NURBS (expérimental).",
                 "nurbs: skin and cavity as true smooth surfaces (B-spline), faceted outside with fillets. "
                 "facettes: everything as small flat faces. nurbs-integral: everything NURBS (experimental)."),
    "nfaces": ("Faces des surfaces organiques", "Organic surface faces", None,
               "Nombre de triangles des surfaces à facettes (coque extérieure). Plus = plus fidèle, fichiers plus "
               "lourds, calcul plus long. Option « triangles uniformes » (expérimentale) : triangles réguliers, plus "
               "simples à reprendre dans un logiciel de CAO.",
               "Number of triangles of the faceted surfaces (outer shell). More = more faithful, heavier files, "
               "longer computation. \"Uniform triangles\" option (experimental): regular triangles, easier to edit "
               "in CAD software."),
}


def svg(key):
    d = DOC.get(key)
    if not d or not d[2]:
        return None
    return VIEWS[d[2]](key).svg()


def _defaut(key):
    from .moule import DEFAULTS
    v = DEFAULTS.get(key, "—")
    if key == "tubeSupportW" and v is None:
        return "Ø ext. du tube"
    if v is None:
        return "auto"
    return str(v)


# ====================================================================== fenêtre « ? »
_DLG = {}


def show_help(parent, key):
    from PySide6 import QtCore, QtWidgets
    from PySide6.QtSvgWidgets import QSvgWidget
    d = DOC[key]
    dlg = _DLG.get("w")
    if dlg is None:
        dlg = QtWidgets.QDialog(parent)
        dlg.setWindowFlag(QtCore.Qt.WindowContextHelpButtonHint, False)
        v = QtWidgets.QVBoxLayout(dlg)
        dlg.view = QSvgWidget()
        dlg.view.setFixedSize(W, H)
        v.addWidget(dlg.view, 0, QtCore.Qt.AlignHCenter)
        dlg.txt = QtWidgets.QLabel(wordWrap=True)
        dlg.txt.setTextFormat(QtCore.Qt.RichText)
        dlg.txt.setMinimumWidth(W)
        v.addWidget(dlg.txt)
        b = QtWidgets.QPushButton("Fermer")
        b.clicked.connect(dlg.close)
        v.addWidget(b, 0, QtCore.Qt.AlignRight)
        _DLG["w"] = dlg
    s = svg(key)
    dlg.view.setVisible(s is not None)
    if s is not None:
        dlg.view.load(QtCore.QByteArray(s.encode("utf-8")))
    dlg.setWindowTitle(f"Paramètre : {d[0]}")
    dlg.txt.setText(f"<b>{d[0]}</b> <span style='color:#7a8794'>({key}, défaut : {_defaut(key)})</span>"
                    f"<p>{d[3]}</p>")
    dlg.adjustSize()
    dlg.show()
    dlg.raise_()
    dlg.activateWindow()


# ====================================================================== documentation
def write_docs(root=None):
    root = Path(root or Path(__file__).resolve().parent.parent) / "docs"
    (root / "schemas").mkdir(parents=True, exist_ok=True)
    groups = [("Coupe et plan de joint", "Cut and parting plane", ["zCut", "partAngle", "partOffset"]),
              ("Silicone", "Silicone", ["liner", "zoneThick"]),
              ("Moule moignon (support)", "Core (support)",
               ["baseH", "ergAngles", "ergW", "ergDepth", "ergH", "ergZ", "ergClear", "ergFillet", "baseClear",
                "drainOn", "drainAngle", "drainD", "drainDepth"]),
              ("Moule", "Mold", ["shell", "ringExtra"]),
              ("Injection", "Injection", ["tubeID", "tubeOD", "tubeExt", "tubeSupport", "tubeFree", "tubeSupportW"]),
              ("Air sous pression", "Compressed air", ["airD", "airZ"]),
              ("Vis d'assemblage", "Assembly bolts", ["boltD", "boltMode", "boltPitch", "boltN", "boltOffset",
                                                      "pinOn", "pinD", "pinInset"]),
              ("Cadre et plaque de joint", "Frame and parting plate",
               ["plateT", "bottomT", "frameWall", "frameLip", "frameGap", "sideMargin", "topMargin"]),
              ("Congés", "Fillets", ["filletIn", "filletOut"]),
              ("Calcul", "Computation", ["pas", "surfaces", "nfaces"])]
    out = ["# Paramètres / Parameters", "",
           "Chaque réglage de l'interface a un bouton **?** qui ouvre le même schéma et la même explication. "
           "Les schémas sont des vues de principe, pas à l'échelle ; la cote du paramètre est en rouge. "
           "En ligne de commande, tout paramètre se change avec `--param nom=valeur`.", "",
           "*Every setting in the interface has a **?** button showing the same diagram and explanation. "
           "Diagrams are not to scale; the dimension of the parameter is in red. On the command line, any "
           "parameter can be changed with `--param name=value`. Diagram labels are in French.*", "",
           "Parties activables dans l'interface (case dans le titre du groupe) : support et cadre (indispensables), "
           "injection, vis, congés (cochées par défaut), air sous pression (décochée par défaut).", "",
           "*Parts that can be switched on/off in the interface (check box in the group title): support and frame "
           "(required), injection, bolts, fillets (on by default), compressed air (off by default).*", ""]
    for fr, en, keys in groups:
        out += [f"## {fr} / {en}", ""]
        for k in keys:
            t_fr, t_en, view, x_fr, x_en = DOC[k]
            out += [f"### {t_fr} / {t_en}", "", f"`{k}` — défaut / default : `{_defaut(k)}`", ""]
            s = svg(k)
            if s:
                (root / "schemas" / f"{k}.svg").write_text(s, encoding="utf-8")
                out += [f"![{t_fr}](schemas/{k}.svg)", ""]
            out += [x_fr, "", f"*{x_en}*", ""]
    (root / "PARAMETRES.md").write_text("\n".join(out), encoding="utf-8")
    return root


if __name__ == "__main__":
    print("Documentation :", write_docs())
