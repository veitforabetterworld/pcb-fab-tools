"""stl: OpenSCAD-Teile lokal als STL erzeugen (nicht in Git).

    [[stl]]
    scad = "gehaeuse/gehaeuse.scad"
    datei = "build/stl/gehaeuse.stl"        # Standard: build/stl/<name>.stl
    name = "gehaeuse"                        # Standard: Dateiname der .scad
    parameter = { teil = "gehaeuse", fn = 96 }   # wird zu -D teil="gehaeuse" -D fn=96

Zusätzliche Aufrufoptionen für alle Teile (z. B. schnelleres Backend ab OpenSCAD 2025):

    stl_optionen = ["--backend=manifold"]

OpenSCAD wird über OPENSCAD, den PATH oder die Windows-Standardinstallation gefunden.
"""

import fnmatch
import glob
import os
import shutil
import subprocess
import sys


def openscad():
    if os.environ.get("OPENSCAD"):
        return os.environ["OPENSCAD"]
    for name in ("openscad", "openscad-nightly"):
        exe = shutil.which(name)
        if exe:
            return exe
    for root in (os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("LOCALAPPDATA", "")):
        for exe in sorted(glob.glob(os.path.join(root, "OpenSCAD*", "openscad.com"))):
            return exe
    raise SystemExit("OpenSCAD nicht gefunden. Installieren oder OPENSCAD setzen.")


def _wert(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, str):
        return '"' + v.replace('"', '\\"') + '"'
    return str(v)


def erzeugen(repo, roh, namen):
    teile = roh.get("stl") or []
    if not teile:
        raise SystemExit("keine [[stl]]-Einträge in platinen.toml")
    exe = openscad()
    fertig = 0
    for t in teile:
        name = t.get("name") or os.path.splitext(os.path.basename(t["scad"]))[0]
        if namen and not any(fnmatch.fnmatchcase(name, n) for n in namen):
            continue
        datei = os.path.join(repo, t.get("datei") or os.path.join(roh.get("ausgabe", "build"), "stl", name + ".stl"))
        os.makedirs(os.path.dirname(datei), exist_ok=True)
        args = [exe, *roh.get("stl_optionen", []), "-o", datei]
        for k, v in (t.get("parameter") or {}).items():
            args += ["-D", f"{k}={_wert(v)}"]
        print(f"[stl] {name} -> {os.path.relpath(datei, repo)}", flush=True)
        r = subprocess.run([*args, os.path.join(repo, t["scad"])], cwd=repo, capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        if r.returncode != 0:
            sys.stderr.write(r.stdout + r.stderr)
            raise SystemExit(f"OpenSCAD fehlgeschlagen: {name}")
        fertig += 1
    if namen and not fertig:
        raise SystemExit(f"kein STL-Teil passt zu: {' '.join(namen)}")
