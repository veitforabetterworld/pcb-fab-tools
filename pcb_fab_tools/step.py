"""step: CAD-Teile (Python-Skripte, z. B. mit build123d) lokal als STEP erzeugen (nicht in Git).

    [[step]]
    skript = "gehaeuse/gehaeuse.py"
    name = "deckel"                          # Standard: Dateiname des Skripts
    datei = "build/step/deckel.step"         # Standard: build/step/<name>.step
    parameter = { teil = "deckel", t = 25 }  # -> python gehaeuse.py -o <datei> teil="deckel" t=25

Aufruf je Teil mit demselben Python wie pft.py (build123d muss dort installiert sein):

    python <skript> -o <datei> [name=wert …]

Die Werte kommen als JSON (Zahl, true/false, "Text"). Das Skript schreibt genau diese eine STEP-Datei, im Repo
als Arbeitsverzeichnis. Die Teile laufen parallel. STEP statt STL: echte Zylinder, Kegel und Gewinde statt
Dreiecksnetz; Slicer wie PrusaSlicer, OrcaSlicer und Bambu Studio lesen STEP direkt.

[[stl]] (OpenSCAD) gibt es nicht mehr: Teile als Python-Skript nachbauen und als [[step]] eintragen.
"""

import fnmatch
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor


def _aufruf(repo, roh, t):
    name = t.get("name") or os.path.splitext(os.path.basename(t["skript"]))[0]
    datei = os.path.join(repo, t.get("datei") or os.path.join(roh.get("ausgabe", "build"), "step", name + ".step"))
    args = [sys.executable, os.path.join(repo, t["skript"]), "-o", datei]
    args += [f"{k}={json.dumps(v, ensure_ascii=False)}" for k, v in (t.get("parameter") or {}).items()]
    return name, datei, args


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

    def lauf(a):
        name, datei, args = a
        os.makedirs(os.path.dirname(datei), exist_ok=True)
        t0 = time.time()
        r = subprocess.run(args, cwd=repo, capture_output=True, text=True, encoding="utf-8", errors="replace")
        return name, datei, r, time.time() - t0

    fehler = []
    with ThreadPoolExecutor(max_workers=max(1, min(len(auftraege), (os.cpu_count() or 2)))) as ex:
        for name, datei, r, dt in ex.map(lauf, auftraege):
            if r.returncode != 0 or not os.path.isfile(datei):
                sys.stderr.write(r.stdout + r.stderr)
                fehler.append(name)
                print(f"[step] {name}: FEHLER", flush=True)
            else:
                print(f"[step] {name} -> {os.path.relpath(datei, repo)} ({dt:.0f} s)", flush=True)
    if fehler:
        raise SystemExit(f"STEP fehlgeschlagen: {' '.join(fehler)}")
