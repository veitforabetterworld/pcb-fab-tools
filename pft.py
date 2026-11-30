#!/usr/bin/env python3
"""pcb-fab-tools: Prüfung, Fertigungsdaten, Panel, Bilder, STEP und 3MF für KiCad-10-Projekte.

  python tools/kicad/pft.py liste                  Platinen aus platinen.toml
  python tools/kicad/pft.py check  [platine …]     DRC (+ Parität, ERC, Zusatzprüfung)
  python tools/kicad/pft.py export [platine …]     check, danach Fertigungsdaten nach build/<platine>/
  python tools/kicad/pft.py panel  [platine …]     Panel + Gerber-ZIP nach build/<platine>/
  python tools/kicad/pft.py render [platine …]     README-Bild (readme_bild) neu rendern
  python tools/kicad/pft.py gen    [platine …]     nur Generator-Platinen neu erzeugen
  python tools/kicad/pft.py step   [teil …]        CAD-Teile aus [[step]] (Python/build123d) als STEP/3MF
  python tools/kicad/pft.py hook                   pre-commit-Hook in diesem Klon einrichten

Ohne Platinennamen gilt der Befehl für alle. Läuft mit jedem Python 3.11+; Befehle, die pcbnew brauchen,
starten sich selbst im Python der KiCad-Installation neu (siehe pcb_fab_tools/kicad.py).
"""

import argparse
import os
import subprocess
import sys

HIER = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HIER)

OHNE_PCBNEW = {"liste", "step", "hook"}


def _utf8():
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except AttributeError:
            pass


def _in_kicad_python():
    """Mit KiCad-Python neu starten, falls pcbnew hier fehlt."""
    try:
        import pcbnew  # noqa: F401
        return
    except ImportError:
        pass
    if os.environ.get("PFT_NEUSTART"):
        raise SystemExit("pcbnew lässt sich auch im KiCad-Python nicht laden.")
    from pcb_fab_tools import kicad
    py = kicad.python()
    if not py:
        raise SystemExit("KiCad-Python mit pcbnew nicht gefunden (KICAD_PYTHON setzen).")
    env = dict(os.environ, PFT_NEUSTART="1", PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    sys.exit(subprocess.run([*py, os.path.abspath(__file__), *sys.argv[1:]], env=env).returncode)


def main():
    _utf8()
    ap = argparse.ArgumentParser(prog="pft.py", description=__doc__.split("\n")[0])
    ap.add_argument("befehl", choices=["liste", "check", "export", "panel", "render", "gen", "step", "hook",
                                       "pre-commit"])
    ap.add_argument("namen", nargs="*", help="Platinen (bzw. STEP-Teile); leer = alle")
    ap.add_argument("--ohne-pruefung", action="store_true", help="export: check überspringen")
    a = ap.parse_args()

    from pcb_fab_tools import konfig
    repo, roh, platinen = konfig.laden()

    if a.befehl == "liste":
        for p in platinen:
            art = "Generator" if p.ist_generator() else "KiCad"
            extra = [x for x, an in (("Schaltplan", p.sch), ("Panel", p.panel)) if an]
            print(f"{p.name:24} {os.path.relpath(p.pcb, repo):48} {art}{'; ' + ', '.join(extra) if extra else ''}")
        return 0
    if a.befehl == "step":
        from pcb_fab_tools import step
        step.erzeugen(repo, roh, a.namen)
        return 0
    if a.befehl == "hook":
        from pcb_fab_tools import haken
        haken.einrichten(repo)
        return 0

    _in_kicad_python()
    auswahl = konfig.auswahl(platinen, a.namen)

    if a.befehl == "pre-commit":
        from pcb_fab_tools import haken
        return haken.pre_commit(repo, platinen)
    if a.befehl == "gen":
        from pcb_fab_tools.platine import erzeugen
        for p in [p for p in auswahl if p.ist_generator()]:
            erzeugen(p)
        return 0
    if a.befehl == "check":
        from pcb_fab_tools.pruefen import pruefen
        return 0 if all([pruefen(p) for p in auswahl]) else 1
    if a.befehl == "export":
        from pcb_fab_tools.fertigung import exportieren
        from pcb_fab_tools.platine import erzeugen
        from pcb_fab_tools.pruefen import pruefen
        fehler = []
        for p in auswahl:
            if a.ohne_pruefung:
                erzeugen(p)
            elif not pruefen(p):
                fehler.append(p.name)
                continue
            exportieren(p)
        if fehler:
            print(f"keine Fertigungsdaten wegen Befunden: {', '.join(fehler)}")
            return 1
        return 0
    if a.befehl == "panel":
        from pcb_fab_tools.panel import panelisieren
        for p in [p for p in auswahl if p.panel or a.namen]:
            panelisieren(p)
        return 0
    if a.befehl == "render":
        from pcb_fab_tools.bilder import readme_bild
        for p in [p for p in auswahl if p.readme_bild or a.namen]:
            readme_bild(p)
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
