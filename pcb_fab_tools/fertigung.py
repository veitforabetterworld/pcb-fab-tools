"""export: Fertigungsdaten für JLCPCB nach build/<platine>/.

  <stamm>-gerber.zip            Gerber + Excellon (PTH/NPTH getrennt) + Bohrplan, Ursprung links unten
  <stamm>-bom.csv               JLCPCB-Stückliste: nur Teile mit LCSC-Nummer, die JLC bestückt
  <stamm>-cpl.csv               JLCPCB-Bestückungsdatei (Drehung auf JLC-Modelle korrigiert)
  <stamm>-handbestueckung.csv   alle übrigen Bauteile zum Selbstlöten
  <stamm>.step                  3D-Modell (abschaltbar: step = false)
  <stamm>-schaltplan.pdf        falls es eine .kicad_sch gibt (schaltplan_pdf = false)
  <stamm>-bestueckungsplan.pdf  Fab-Lagen mit Referenzen (bestueckungsplan = false)
  <stamm>-oben.png / -unten.png 3D-Ansichten (ansichten = false)

LCSC-Nummer: Footprint-/Symbolfeld „LCSC“, sonst [lcsc]-Tabelle in platinen.toml („Ref“ oder „Wert|Footprint“).
JLC bestückt ein Teil, wenn es eine LCSC-Nummer hat, nicht DNP ist, nicht unter `hand` steht und SMD ist
(Durchsteckteile nur mit jlc_tht = true).
"""

import csv
import os
import re
import shutil
import zipfile

import pcbnew

from . import kicad
from .platine import arbeitskopie, bauteile

FEST = ["F.Paste", "B.Paste", "F.Silkscreen", "B.Silkscreen", "F.Mask", "B.Mask", "Edge.Cuts"]


def natuerlich(ref):
    m = re.match(r"(\D*)(\d*)(.*)", ref)
    return (m.group(1), int(m.group(2) or 0), m.group(3))


def ebenen(p, board):
    kupfer = [pcbnew.BOARD.GetStandardLayerName(lid) for lid in board.GetEnabledLayers().CuStack()]
    return ",".join(e for e in kupfer + FEST if e not in p.ohne_ebenen)


def jlc_drehung(p, footprint, lcsc, rot):
    if lcsc in p.drehung_lcsc:
        return (rot + p.drehung_lcsc[lcsc]) % 360
    for muster, grad in p.drehung.items():
        if re.match(muster, footprint):
            return (rot + grad) % 360
    return rot % 360


def _csv(pfad, kopf, zeilen):
    with open(pfad, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(kopf)
        w.writerows(zeilen)


def gerber(p, pcb, board, ziel):
    tmp = os.path.join(ziel, "gerber")
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    kicad.run("pcb", "export", "gerbers", "--layers", ebenen(p, board), "--subtract-soldermask",
              "--use-drill-file-origin", "--check-zones", "-o", tmp + os.sep, pcb)
    kicad.run("pcb", "export", "drill", "--format", "excellon", "--excellon-units", "mm",
              "--excellon-separate-th", "--generate-map", "--map-format", "gerberx2",
              "--drill-origin", "plot", "-o", tmp + os.sep, pcb)
    pfad = os.path.join(ziel, f"{p.stamm}-gerber.zip")
    with zipfile.ZipFile(pfad, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(os.listdir(tmp)):
            z.write(os.path.join(tmp, f), f.replace(".pft-", ""))
    shutil.rmtree(tmp)
    return pfad


def bestueckung(p, pcb, board, ziel):
    """BOM, CPL und Handliste. Gibt (Anzahl JLC-Teile, Anzahl Handteile, Teile ohne LCSC) zurück."""
    teile = bauteile(p, board)
    roh = os.path.join(ziel, "pos-roh.csv")
    kicad.run("pcb", "export", "pos", "--format", "csv", "--units", "mm", "--side", "both",
              "--use-drill-file-origin", "-o", roh, pcb)
    with open(roh, newline="", encoding="utf-8") as f:
        pos = {r["Ref"]: r for r in csv.DictReader(f)}
    os.remove(roh)

    jlc = {r: t for r, t in teile.items()
           if t["lcsc"] and not t["dnp"] and r not in p.hand and (t["smd"] or p.jlc_tht)}
    hand = {r: t for r, t in teile.items() if r not in jlc and not t["dnp"]}

    cpl = []
    for ref in sorted(jlc, key=natuerlich):
        t, r = jlc[ref], pos.get(ref)
        if r is None:
            raise SystemExit(f"{p.name}: {ref} fehlt in der Positionsdatei von kicad-cli")
        x, y = float(r["PosX"]), float(r["PosY"])
        if t["lcsc"] in p.padmitte:
            x, y = t["padmitte"]
        rot = jlc_drehung(p, t["footprint"], t["lcsc"], float(r["Rot"]))
        cpl.append([ref, f"{x:.4f}mm", f"{y:.4f}mm", "Bottom" if t["unten"] else "Top", f"{rot:g}"])
    _csv(os.path.join(ziel, f"{p.stamm}-cpl.csv"), ["Designator", "Mid X", "Mid Y", "Layer", "Rotation"], cpl)

    gruppen = {}
    for ref, t in jlc.items():
        gruppen.setdefault((t["wert"], t["footprint"], t["lcsc"]), []).append(ref)
    bom = [[w, ",".join(sorted(refs, key=natuerlich)), p.bom_footprint.get(lcsc, fp), lcsc]
           for (w, fp, lcsc), refs in sorted(gruppen.items(), key=lambda kv: natuerlich(min(kv[1], key=natuerlich)))]
    _csv(os.path.join(ziel, f"{p.stamm}-bom.csv"), ["Comment", "Designator", "Footprint", "LCSC Part #"], bom)

    gruppen = {}
    for ref, t in hand.items():
        gruppen.setdefault((t["wert"], t["mpn"], t["footprint"], t["lcsc"]), []).append(ref)
    hl = [[",".join(sorted(refs, key=natuerlich)), w, mpn, fp, lcsc, len(refs)]
          for (w, mpn, fp, lcsc), refs in sorted(gruppen.items(), key=lambda kv: natuerlich(min(kv[1], key=natuerlich)))]
    _csv(os.path.join(ziel, f"{p.stamm}-handbestueckung.csv"),
         ["Designator", "Wert", "Teil", "Footprint", "LCSC", "Anzahl"], hl)
    ohne = sorted({f"{t['wert']} ({t['footprint']})" for t in hand.values() if not t["lcsc"]})
    return len(jlc), len(hand), ohne


def dokumente(p, pcb, board, ziel):
    if p.step:
        r = kicad.run("pcb", "export", "step", "--drill-origin", "--subst-models", "-f", *kicad.modell_var(),
                      "-o", os.path.join(ziel, f"{p.stamm}.step"), pcb, fehler_ok=True)
        if r.returncode != 0:
            # z. B. Bauteile, die nur ein VRML-Modell haben: STEP ist Beiwerk, Fertigungsdaten bleiben gültig
            grund = [z for z in (r.stdout + r.stderr).splitlines() if "VRML" in z or "rror" in z][:3]
            print(f"[{p.name}] Hinweis: STEP nicht erzeugt ({'; '.join(grund) or r.returncode})")
    if p.schaltplan_pdf and p.sch:
        kicad.run("sch", "export", "pdf", "-o", os.path.join(ziel, f"{p.stamm}-schaltplan.pdf"), p.sch)
    if p.bestueckungsplan:
        lagen = ["F.Fab"] + (["B.Fab"] if any(fp.IsFlipped() for fp in board.GetFootprints()) else [])
        kicad.run("pcb", "export", "pdf", "--mode-multipage", "--layers", ",".join(lagen), "--cl", "Edge.Cuts",
                  "--black-and-white", "--exclude-value", "--scale", "0", "--check-zones",
                  "-o", os.path.join(ziel, f"{p.stamm}-bestueckungsplan.pdf"), pcb)
    if p.ansichten:
        for seite, name in (("top", "oben"), ("bottom", "unten")):
            ansicht(pcb, seite, os.path.join(ziel, f"{p.stamm}-{name}.png"))


def ansicht(pcb, seite, pfad, breite=1600, hoehe=1200):
    args = ["pcb", "render", "--quality", "high", "--width", str(breite), "--height", str(hoehe), *kicad.modell_var()]
    if seite == "iso":
        args += ["--side", "top", "--perspective", "--rotate", "-40,0,-30", "--zoom", "0.9"]
    else:
        args += ["--side", seite, "--zoom", "0.9"]   # bei 1,0 schneidet kicad-cli den Platinenrand ab
    kicad.run(*args, "-o", pfad, pcb)


def exportieren(p):
    ziel = p.ziel
    os.makedirs(ziel, exist_ok=True)
    with arbeitskopie(p) as (pcb, board):
        zipdatei = gerber(p, pcb, board, ziel)
        n_jlc, n_hand, ohne = bestueckung(p, pcb, board, ziel)
        dokumente(p, pcb, board, ziel)
    print(f"[{p.name}] {os.path.relpath(zipdatei, p.repo)}: JLC bestückt {n_jlc}, Handbestückung {n_hand}")
    if ohne:
        print(f"[{p.name}]   ohne LCSC-Nummer (Handliste): {', '.join(ohne)}")
