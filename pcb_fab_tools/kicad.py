"""KiCad finden und aufrufen.

Reihenfolge für kicad-cli und KiCad-Python (mit pcbnew):
  1. Umgebungsvariablen KICAD_CLI und KICAD_PYTHON
  2. extrahiertes AppImage: KICAD_APPDIR oder ~/.local/share/kicad/squashfs-root
  3. Windows-Installation unter %LOCALAPPDATA%\\Programs\\KiCad bzw. %ProgramFiles%\\KiCad (neueste Version)
  4. kicad-cli im PATH, Python mit importierbarem pcbnew (Linux-Paket)
"""

import glob
import os
import shutil
import subprocess
import sys


def _windows_bins():
    roots = [os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "KiCad"),
             os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "KiCad")]
    found = [p for r in roots for p in glob.glob(os.path.join(r, "*", "bin", "kicad-cli.exe"))]

    def version(p):
        v = os.path.basename(os.path.dirname(os.path.dirname(p)))
        return tuple(int(x) if x.isdigit() else 0 for x in v.split("."))

    return [os.path.dirname(p) for p in sorted(found, key=version, reverse=True)]


def _apprun():
    appdir = os.environ.get("KICAD_APPDIR", os.path.expanduser("~/.local/share/kicad/squashfs-root"))
    apprun = os.path.join(appdir, "AppRun")
    return apprun if os.path.isfile(apprun) else None


def cli():
    """kicad-cli als Befehlsliste."""
    if os.environ.get("KICAD_CLI"):
        return [os.environ["KICAD_CLI"]]
    apprun = _apprun()
    if apprun:
        return [apprun, "kicad-cli"]
    for b in _windows_bins():
        return [os.path.join(b, "kicad-cli.exe")]
    exe = shutil.which("kicad-cli")
    if exe:
        return [exe]
    raise SystemExit("kicad-cli nicht gefunden. KiCad 10 installieren oder KICAD_CLI setzen.")


def python():
    """Python mit pcbnew als Befehlsliste, oder None."""
    if os.environ.get("KICAD_PYTHON"):
        return [os.environ["KICAD_PYTHON"]]
    apprun = _apprun()
    if apprun:
        return [apprun, "python3"]
    for b in _windows_bins():
        py = os.path.join(b, "python.exe")
        if os.path.isfile(py):
            return [py]
    for name in ("python3", "python"):
        exe = shutil.which(name)
        if exe and subprocess.run([exe, "-c", "import pcbnew"], capture_output=True).returncode == 0:
            return [exe]
    return None


def modelle():
    """Ordner der KiCad-3D-Modelle oder None (dann rendert kicad-cli ohne Bauteile)."""
    kandidaten = [os.environ.get("KICAD10_3DMODEL_DIR"),
                  os.path.expanduser("~/.local/share/kicad/10.0/3dmodels"),
                  "/usr/share/kicad/3dmodels",
                  "/Applications/KiCad/KiCad.app/Contents/SharedSupport/3dmodels"]
    kandidaten += [os.path.join(os.path.dirname(b), "share", "kicad", "3dmodels") for b in _windows_bins()]
    for k in kandidaten:
        if k and os.path.isdir(os.path.join(k, "Resistor_SMD.3dshapes")):
            return k
    return None


def modell_var():
    m = modelle()
    return ["--define-var", f"KICAD10_3DMODEL_DIR={m}"] if m else []


def run(*args, still=True, fehler_ok=False):
    """kicad-cli ausführen. Bei Fehler wird die Ausgabe gezeigt und abgebrochen (fehler_ok: nur zurückgeben)."""
    r = subprocess.run([*cli(), *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0 and fehler_ok:
        return r
    if r.returncode != 0:
        sys.stderr.write(r.stdout + r.stderr)
        raise SystemExit(f"kicad-cli {' '.join(args[:3])} fehlgeschlagen ({r.returncode})")
    if not still:
        sys.stdout.write(r.stdout)
    return r
