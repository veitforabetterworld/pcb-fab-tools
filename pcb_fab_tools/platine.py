"""Gemeinsame Schritte an einer Platine: Generator laufen lassen, Arbeitskopie, Bauteile auslesen.

Dieses Modul braucht pcbnew, läuft also im KiCad-Python (pft.py startet sich selbst darin neu).
"""

import contextlib
import os
import shutil
import subprocess
import sys

import pcbnew

mm = pcbnew.ToMM


def erzeugen(p):
    """Generator-Platine neu erzeugen. Normale Platinen bleiben unberührt."""
    if not p.ist_generator():
        if not os.path.isfile(p.pcb):
            raise SystemExit(f"{p.name}: {p.pcb} fehlt")
        return
    skript, *args = p.erzeugen
    print(f"[{p.name}] erzeuge {os.path.relpath(p.pcb, p.repo)} mit {skript} {' '.join(args)}".rstrip())
    r = subprocess.run([sys.executable, os.path.join(p.repo, skript), *args], cwd=p.repo,
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        sys.stderr.write(r.stdout + r.stderr)
        raise SystemExit(f"{p.name}: Generator fehlgeschlagen")
    if not os.path.isfile(p.pcb):
        raise SystemExit(f"{p.name}: Generator hat {p.pcb} nicht geschrieben")


def kante(board):
    """Umriss (Edge.Cuts) als (x0, y0, x1, y1) in internen Einheiten."""
    # Polygon des Umrisses statt GetBoardEdgesBoundingBox(): Letztere zählt die halbe Linienbreite mit.
    poly = pcbnew.SHAPE_POLY_SET()
    if not board.GetBoardPolygonOutlines(poly, False) or poly.OutlineCount() == 0:
        raise SystemExit("Platine hat keinen geschlossenen Umriss auf Edge.Cuts")
    bb = poly.BBox()
    return bb.GetLeft(), bb.GetTop(), bb.GetRight(), bb.GetBottom()


@contextlib.contextmanager
def arbeitskopie(p):
    """Kopie neben der Originaldatei (damit ${KIPRJMOD} gilt) mit gefüllten Zonen und dem
    Bohr-/Platzierungsursprung in der linken unteren Ecke des Umrisses. Gerber, Bohrdaten, CPL und STEP
    beziehen sich alle darauf. Wird danach wieder gelöscht."""
    stamm = os.path.join(p.ordner, ".pft-" + p.stamm)
    pro = os.path.splitext(p.pcb)[0] + ".kicad_pro"
    try:
        if os.path.isfile(pro):
            shutil.copyfile(pro, stamm + ".kicad_pro")
        board = pcbnew.LoadBoard(p.pcb)
        x0, _, _, y1 = kante(board)
        board.GetDesignSettings().SetAuxOrigin(pcbnew.VECTOR2I(x0, y1))
        pcbnew.ZONE_FILLER(board).Fill(board.Zones())
        pcbnew.SaveBoard(stamm + ".kicad_pcb", board)
        yield stamm + ".kicad_pcb", board
    finally:
        for endung in (".kicad_pcb", ".kicad_pro", ".kicad_prl"):
            with contextlib.suppress(FileNotFoundError):
                os.remove(stamm + endung)


def feld(fp, *namen):
    """Wert des ersten vorhandenen Footprint-Felds (Groß-/Kleinschreibung egal)."""
    gesucht = [n.lower() for n in namen]
    for f in fp.GetFields():
        if f.GetName().lower() in gesucht and f.GetText().strip():
            return f.GetText().strip()
    return ""


def bauteile(p, board):
    """Bauteile für BOM, CPL und Handliste: dict ref -> Angaben. Koordinaten relativ zum Hilfsursprung,
    y nach oben (wie kicad-cli pos)."""
    ox = board.GetDesignSettings().GetAuxOrigin()
    teile = {}
    for fp in board.GetFootprints():
        ref = fp.GetReference()
        a = fp.GetAttributes()
        if a & pcbnew.FP_EXCLUDE_FROM_BOM or a & pcbnew.FP_BOARD_ONLY or p.ohne_bauteil(ref):
            continue
        name = str(fp.GetFPID().GetLibItemName())
        wert = fp.GetValue()
        lcsc = (feld(fp, "LCSC", "LCSC Part", "LCSC Part #", "LCSC#", "JLCPCB")
                or p.lcsc.get(ref, "") or p.lcsc.get(f"{wert}|{name}", ""))
        pads = [q.GetPosition() for q in fp.Pads()] or [fp.GetPosition()]
        mx = (min(q.x for q in pads) + max(q.x for q in pads)) // 2
        my = (min(q.y for q in pads) + max(q.y for q in pads)) // 2
        teile[ref] = dict(
            ref=ref, wert=wert, footprint=name, lcsc=lcsc, mpn=feld(fp, "MPN", "Manufacturer Part Number"),
            smd=bool(a & pcbnew.FP_SMD), dnp=bool(a & pcbnew.FP_DNP), unten=fp.IsFlipped(),
            padmitte=(mm(mx - ox.x), mm(ox.y - my)),
        )
    return teile
