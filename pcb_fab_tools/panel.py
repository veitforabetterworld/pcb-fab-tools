"""panel: mehrere Kopien einer Platine mit Rahmen, Frässpalt und Stegen mit Mausbissen.

Konfiguration in platinen.toml (Maße in mm):

    [platinen.name.panel]
    spalt = 2.0                 # Frässpalt um jede Platine
    rahmen = [3.0, 4.0]         # Rahmenbreite links/rechts, oben/unten
    max = [100.0, 100.0]        # Höchstmaß (Abbruch, wenn überschritten)
    steg = 5.0                  # Stegbreite (Standard)
    mausbiss = [0.5, 0.8, 0.25] # Bohrung, Abstand, Versatz der Lochreihe in die Platine
    kopien = [                  # linke obere Ecke der (gedrehten) Platine im Panel, Drehung wie in KiCad
      { x = 5.0, y = 6.0, drehung = 0, stege = "hochkant" },
      { x = 5.0, y = 65.0, drehung = -90, stege = "quer" },
    ]
    [platinen.name.panel.stege] # Kante der ungedrehten Platine, Lage entlang der Kante ab links/oben[, Breite]
    hochkant = [["oben", 7.0], ["links", 15.0], ["rechts", 55.0, 3.0]]
    quer = [["oben", 7.0], ["rechts", 15.0]]

Stege nur dort setzen, wo kein Kupfer nah an der Kante liegt. Ergebnis: build/<platine>/panel/<stamm>-panel.kicad_pcb
und build/<platine>/<stamm>-panel-gerber.zip.
"""

import dataclasses
import math
import os
import shutil

import pcbnew

from .fertigung import gerber
from .platine import arbeitskopie, erzeugen, kante

mm = pcbnew.FromMM
V = lambda x, y: pcbnew.VECTOR2I(mm(x), mm(y))  # noqa: E731


def _dreh(x, y, grad):
    """Drehung wie EDA_ITEM.Rotate in KiCad (y nach unten)."""
    c, s = round(math.cos(math.radians(grad)), 12), round(math.sin(math.radians(grad)), 12)
    return x * c + y * s, -x * s + y * c


def _rechteck(x0, y0, x1, y1):
    poly = pcbnew.SHAPE_POLY_SET()
    poly.NewOutline()
    for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
        poly.Append(mm(x), mm(y))
    return poly


def panelisieren(p):
    cfg = p.panel
    if not cfg or not cfg.get("kopien"):
        raise SystemExit(f"{p.name}: keine [platinen.{p.name}.panel] mit kopien in platinen.toml")
    erzeugen(p)
    spalt = float(cfg.get("spalt", 2.0))
    rand_x, rand_y = (float(v) for v in cfg.get("rahmen", [5.0, 5.0]))
    steg_std = float(cfg.get("steg", 5.0))
    mb_d, mb_abst, mb_vers = (float(v) for v in cfg.get("mausbiss", [0.5, 0.8, 0.25]))
    stege = cfg.get("stege", {})

    board = pcbnew.LoadBoard(p.pcb)
    x0, y0, x1, y1 = (pcbnew.ToMM(v) for v in kante(board))
    bw, bh = x1 - x0, y1 - y0

    kopien = []
    for k in cfg["kopien"]:
        grad = float(k.get("drehung", 0))
        ecken = [_dreh(cx, cy, grad) for cx, cy in ((0, 0), (bw, 0), (0, bh), (bw, bh))]
        mx, my = min(e[0] for e in ecken), min(e[1] for e in ecken)
        breite, hoehe = max(e[0] for e in ecken) - mx, max(e[1] for e in ecken) - my
        tabs = k.get("stege", [])
        if isinstance(tabs, str):
            tabs = stege[tabs]
        kopien.append(dict(x=float(k["x"]), y=float(k["y"]), grad=grad, m=(mx, my), w=breite, h=hoehe, stege=tabs))

    def ins_panel(k, lx, ly):
        rx, ry = _dreh(lx, ly, k["grad"])
        return x0 + k["x"] + rx - k["m"][0], y0 + k["y"] + ry - k["m"][1]

    def rechteck_lokal(k, a, b):
        pa, pb = ins_panel(k, *a), ins_panel(k, *b)
        return min(pa[0], pb[0]), min(pa[1], pb[1]), max(pa[0], pb[0]), max(pa[1], pb[1])

    W = max(k["x"] + k["w"] for k in kopien) + spalt + rand_x
    H = max(k["y"] + k["h"] for k in kopien) + spalt + rand_y
    gross = cfg.get("max")
    if gross and (W > gross[0] + 1e-6 or H > gross[1] + 1e-6):
        raise SystemExit(f"{p.name}: Panel {W:.2f} x {H:.2f} mm größer als {gross[0]} x {gross[1]} mm")

    # Erst alles einsammeln, dann entfernen: Iterieren nach board.Remove() stürzt in KiCad 10 ab.
    zeichnungen = list(board.GetDrawings())
    original = list(board.GetFootprints()) + list(board.GetTracks()) + list(board.Zones())
    original += [d for d in zeichnungen if d.GetLayer() != pcbnew.Edge_Cuts]
    for d in zeichnungen:
        if d.GetLayer() == pcbnew.Edge_Cuts:
            board.Remove(d)

    def setzen(item, k):
        if k["grad"]:
            item.Rotate(V(x0, y0), pcbnew.EDA_ANGLE(k["grad"], pcbnew.DEGREES_T))
        item.Move(V(k["x"] - k["m"][0], k["y"] - k["m"][1]))

    for k in kopien[1:]:
        for it in original:
            dup = it.Duplicate(False) if isinstance(it, pcbnew.FOOTPRINT) else it.Duplicate()
            board.Add(dup)
            setzen(dup, k)
    for it in original:
        setzen(it, kopien[0])

    umriss = _rechteck(x0, y0, x0 + W, y0 + H)
    for k in kopien:
        a, b, c, d = rechteck_lokal(k, (0, 0), (bw, bh))
        umriss.BooleanSubtract(_rechteck(a - spalt, b - spalt, c + spalt, d + spalt))
    for k in kopien:
        umriss.BooleanAdd(_rechteck(*rechteck_lokal(k, (0, 0), (bw, bh))))

    loecher = set()
    for k in kopien:
        for t in k["stege"]:
            seite, lage = t[0], float(t[1])
            w = float(t[2]) if len(t) > 2 else steg_std
            if seite == "oben":
                r, richtung, basis = ((lage - w / 2, -spalt), (lage + w / 2, 0)), (1, 0), (lage, mb_vers)
            elif seite == "unten":
                r, richtung, basis = ((lage - w / 2, bh), (lage + w / 2, bh + spalt)), (1, 0), (lage, bh - mb_vers)
            elif seite == "links":
                r, richtung, basis = ((-spalt, lage - w / 2), (0, lage + w / 2)), (0, 1), (mb_vers, lage)
            elif seite == "rechts":
                r, richtung, basis = ((bw, lage - w / 2), (bw + spalt, lage + w / 2)), (0, 1), (bw - mb_vers, lage)
            else:
                raise SystemExit(f"{p.name}: Stegseite {seite!r} unbekannt (oben, unten, links, rechts)")
            umriss.BooleanAdd(_rechteck(*rechteck_lokal(k, *r)))
            n = int((w - mb_d) / mb_abst) + 1
            for i in range(n):
                o = (i - (n - 1) / 2) * mb_abst
                hx, hy = ins_panel(k, basis[0] + richtung[0] * o, basis[1] + richtung[1] * o)
                loecher.add((round(hx, 3), round(hy, 3)))   # gemeinsamer Steg zweier Nachbarn nur einmal

    umriss.Simplify()

    def kette(ch):
        pkt = [ch.CPoint(i) for i in range(ch.PointCount())]
        for i in range(len(pkt)):
            s = pcbnew.PCB_SHAPE(board, pcbnew.SHAPE_T_SEGMENT)
            s.SetStart(pkt[i])
            s.SetEnd(pkt[(i + 1) % len(pkt)])
            s.SetLayer(pcbnew.Edge_Cuts)
            s.SetWidth(mm(0.1))
            board.Add(s)

    for i in range(umriss.OutlineCount()):
        kette(umriss.Outline(i))
        for j in range(umriss.HoleCount(i)):
            kette(umriss.Hole(i, j))

    mb = pcbnew.FOOTPRINT(board)
    mb.SetReference("MB")
    mb.Reference().SetVisible(False)
    mb.Value().SetVisible(False)
    mb.SetAttributes(pcbnew.FP_EXCLUDE_FROM_BOM | pcbnew.FP_EXCLUDE_FROM_POS_FILES | pcbnew.FP_BOARD_ONLY)
    mb.SetPosition(V(x0, y0))
    board.Add(mb)
    for hx, hy in sorted(loecher):
        pad = pcbnew.PAD(mb)
        pad.SetAttribute(pcbnew.PAD_ATTRIB_NPTH)
        pad.SetShape(pcbnew.PAD_SHAPE_CIRCLE)
        pad.SetSize(V(mb_d, mb_d))
        pad.SetDrillSize(V(mb_d, mb_d))
        pad.SetLayerSet(pcbnew.PAD.UnplatedHoleMask())
        pad.SetPosition(V(hx, hy))
        mb.Add(pad)

    ordner = os.path.join(p.ziel, "panel")
    os.makedirs(ordner, exist_ok=True)
    ziel_pcb = os.path.join(ordner, f"{p.stamm}-panel.kicad_pcb")
    pro = os.path.splitext(p.pcb)[0] + ".kicad_pro"
    if os.path.isfile(pro):
        shutil.copyfile(pro, os.path.splitext(ziel_pcb)[0] + ".kicad_pro")
    board.Save(ziel_pcb)
    print(f"[{p.name}] Panel {W:.2f} x {H:.2f} mm, {len(kopien)} Platinen, {len(loecher)} Mausbiss-Bohrungen"
          f" -> {os.path.relpath(ziel_pcb, p.repo)}")

    q = dataclasses.replace(p, pcb=ziel_pcb, ohne_ebenen=list(p.ohne_ebenen))
    with arbeitskopie(q) as (pcb, b):
        z = gerber(q, pcb, b, p.ziel)
    print(f"[{p.name}] {os.path.relpath(z, p.repo)}")
