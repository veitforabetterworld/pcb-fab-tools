"""step: CAD-Teile (Python-Skripte, z. B. mit build123d) lokal als STEP und/oder 3MF erzeugen (nicht in Git).

    [[step]]
    skript = "gehaeuse/gehaeuse.py"
    name = "deckel"                          # Standard: Dateiname des Skripts
    datei = "build/step/deckel.step"         # Standard: build/step/<name>.step
    parameter = { teil = "deckel", t = 25 }  # -> python gehaeuse.py -o <datei> teil="deckel" t=25
    formate = ["step", "3mf"]                # Standard: ["step"]

Aufruf je Teil mit demselben Python wie pft.py (build123d muss dort installiert sein), ein `-o` je Format:

    python <skript> -o build/step/<name>.step [-o build/3mf/<name>.3mf] [name=wert …]

Die Werte kommen als JSON (Zahl, true/false, "Text"). Das Skript schreibt genau diese Dateien und erkennt das
Format an der Endung; Arbeitsverzeichnis ist das Repo. Die Teile laufen parallel. STEP statt STL: echte
Zylinder, Kegel und Gewinde statt Dreiecksnetz; Slicer wie PrusaSlicer, OrcaSlicer und Bambu Studio lesen STEP
direkt.

3MF ist die Druckdatei mit Filament je Teil und Slicer-Einstellungen je Objekt (Bambu Studio / OrcaSlicer,
Geometrie und Namen in jedem Slicer). PYTHONPATH enthält tools/kicad, das Skript schreibt sie mit

    from pcb_fab_tools import dreimf
    dreimf.schreiben(datei, [{"name": "deckel", "teile": [{"name": "deckel", "form": teil, "filament": 1}],
                              "einstellungen": {"wall_generator": "arachne"}}],
                     filamente=[{"typ": "PETG", "farbe": "#2B2B2B"}, {"typ": "TPU", "farbe": "#E0E0E0"}])

(siehe pcb_fab_tools/dreimf.py).

[[stl]] (OpenSCAD) gibt es nicht mehr: Teile als Python-Skript nachbauen und als [[step]] eintragen.
"""

import fnmatch
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor


FORMATE = ("step", "3mf")


def _aufruf(repo, roh, t):
    name = t.get("name") or os.path.splitext(os.path.basename(t["skript"]))[0]
    formate = t.get("formate") or ["step"]
    if isinstance(formate, str) or not set(formate) <= set(FORMATE):
        raise SystemExit(f"[[step]] {name}: formate muss eine Liste aus {', '.join(FORMATE)} sein")
    aus = roh.get("ausgabe", "build")
    dateien = []
    for f in formate:
        if f == "step" and t.get("datei"):
            dateien.append(os.path.join(repo, t["datei"]))
        else:
            dateien.append(os.path.join(repo, aus, f, f"{name}.{f}"))
    args = [sys.executable, os.path.join(repo, t["skript"])]
    for d in dateien:
        args += ["-o", d]
    args += [f"{k}={json.dumps(v, ensure_ascii=False)}" for k, v in (t.get("parameter") or {}).items()]
    return name, dateien, args


def erzeugen(repo, roh, namen):
    if roh.get("stl"):
        raise SystemExit("[[stl]] (OpenSCAD) wird nicht mehr unterstützt: Teile als Python-Skript nachbauen und als "
                         "[[step]] eintragen (siehe pcb_fab_tools/step.py)")
    teile = roh.get("step") or []
    if not teile:
        raise SystemExit("keine [[step]]-Einträge in platinen.toml")
    auftraege = [_aufruf(repo, roh, t) for t in teile]
    if namen:
        auftraege = [a for a in auftraege if any(fnmatch.fnmatchcase(a[0], n) for n in namen)]
        if not auftraege:
            raise SystemExit(f"kein STEP-Teil passt zu: {' '.join(namen)}")

    werkzeug = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # tools/kicad: pcb_fab_tools
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(
        p for p in (werkzeug, os.environ.get("PYTHONPATH")) if p))

    def lauf(a):
        name, dateien, args = a
        for d in dateien:
            os.makedirs(os.path.dirname(d), exist_ok=True)
        t0 = time.time()
        r = subprocess.run(args, cwd=repo, env=env, capture_output=True, text=True, encoding="utf-8",
                           errors="replace")
        return name, dateien, r, t0, time.time() - t0

    fehler = []
    with ThreadPoolExecutor(max_workers=max(1, min(len(auftraege), (os.cpu_count() or 2)))) as ex:
        for name, dateien, r, t0, dt in ex.map(lauf, auftraege):
            fehlt = [d for d in dateien if not os.path.isfile(d) or os.path.getmtime(d) < t0 - 1]
            if r.returncode != 0 or fehlt:
                sys.stderr.write(r.stdout + r.stderr)
                fehler.append(name)
                grund = f" (nicht geschrieben: {', '.join(os.path.relpath(d, repo) for d in fehlt)})" if fehlt else ""
                print(f"[step] {name}: FEHLER{grund}", flush=True)
            else:
                ziele = ", ".join(os.path.relpath(d, repo) for d in dateien)
                print(f"[step] {name} -> {ziele} ({dt:.0f} s)", flush=True)
    if fehler:
        raise SystemExit(f"STEP fehlgeschlagen: {' '.join(fehler)}")
