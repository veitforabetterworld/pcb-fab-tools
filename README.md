# pcb-fab-tools

Gemeinsame Werkzeuge für meine KiCad-10-Projekte: Prüfung (DRC/ERC), Fertigungsdaten für JLCPCB, Panel,
README-Bild sowie STEP und 3MF-Druckdateien für CAD-Teile (Python/build123d). Jedes Projekt bindet das Repo als
Git-Submodul unter `tools/kicad` ein und beschreibt seine Platinen in einer `platinen.toml`. Im Projekt-Repo liegen nur Quellen; alles, was diese
Werkzeuge erzeugen, landet im ignorierten Ordner `build/`.

## Einbinden

```sh
git submodule add https://github.com/veitforabetterworld/pcb-fab-tools.git tools/kicad
cp tools/kicad/vorlagen/platinen.toml .          # anpassen
cat tools/kicad/vorlagen/gitignore >> .gitignore
python tools/kicad/pft.py hook                   # pre-commit-Hook in diesem Klon einrichten
```

Klonen eines Projekts mit Submodul: `git clone --recurse-submodules …` oder danach `git submodule update --init`.

## Befehle

```sh
python tools/kicad/pft.py liste                  # Platinen aus platinen.toml
python tools/kicad/pft.py check  [platine …]     # DRC (+ Schaltplan-Parität, ERC, Zusatzprüfung)
python tools/kicad/pft.py export [platine …]     # check, danach Fertigungsdaten nach build/<platine>/
python tools/kicad/pft.py panel  [platine …]     # Panel + Gerber-ZIP nach build/<platine>/
python tools/kicad/pft.py render [platine …]     # das eine README-Bild (readme_bild) neu rendern
python tools/kicad/pft.py gen    [platine …]     # nur Generator-Platinen neu erzeugen
python tools/kicad/pft.py step   [teil …]        # CAD-Teile aus [[step]] (Python/build123d) als STEP/3MF
```

Ohne Namen gilt ein Befehl für alle Platinen. `pft.py` läuft mit jedem Python 3.11+ und startet sich für alles,
was `pcbnew` braucht, selbst im Python der KiCad-Installation neu.

KiCad wird gesucht über `KICAD_CLI`/`KICAD_PYTHON`, ein extrahiertes AppImage (`KICAD_APPDIR` oder
`~/.local/share/kicad/squashfs-root`), die Windows-Installation unter `%LOCALAPPDATA%\Programs\KiCad` bzw.
`%ProgramFiles%\KiCad` (neueste Version) oder den `PATH`. `pft.py step` braucht im aufrufenden Python die Pakete,
die die Skripte importieren (meist `build123d`).

## CAD-Teile: STEP und 3MF

Jeder `[[step]]`-Eintrag ruft ein Python-Skript auf, mit einem `-o` je Format aus `formate` (Standard `["step"]`):
`build/step/<name>.step` und/oder `build/3mf/<name>.3mf`. Das Skript erkennt das Format an der Endung.
`PYTHONPATH` enthält `tools/kicad`, so dass das Skript die 3MF mit
[`pcb_fab_tools/dreimf.py`](pcb_fab_tools/dreimf.py) schreiben kann:

```python
from pcb_fab_tools import dreimf
dreimf.schreiben(datei, [
    {"name": "gehaeuse",
     "teile": [{"name": "schale", "form": schale, "filament": 1},        # build123d-Part
               {"name": "dichtung", "form": dichtung, "filament": 2}],
     "einstellungen": {"wall_generator": "arachne"}},                   # Bambu-/Orca-Schlüssel, nur dieses Objekt
], filamente=[{"typ": "PETG", "farbe": "#2B2B2B"}, {"typ": "TPU", "farbe": "#E0E0E0"}])
```

Die 3MF ist für Bambu Studio / OrcaSlicer gemacht (Ziel: Bambu Lab H2D, Filament 1 und 2 auf den beiden
Düsen): Filament je Teil, Einstellungen je Objekt, Profilnamen, Platte und Wischturm. Das Netz entsteht fein
aus der B-Rep (0,005 mm Sehnenfehler), innere Luftkammern bleiben hohl; die Objekte werden in Druckrichtung
nebeneinander aufs Bett gestellt. Andere Slicer lesen aus dem 3MF-Kern Geometrie, Objekt-/Teilnamen und
Farben; für PrusaSlicer steht zusätzlich der Extruder je Teil in der Datei (dort wird jedes Teil ein eigenes
Objekt; mit PrusaSlicer nicht geprüft).

## Grundsätze

- **Quelle ist die KiCad-Datei.** Geroutet wird von Hand in KiCad, kein Autorouter. `.kicad_pcb`, `.kicad_sch`,
  `.kicad_pro`, `.kicad_dru` und eigene Bibliotheken liegen in Git.
- **Generator-Platinen** (`erzeugen = [...]`) sind die Ausnahme für echte parametrische Entwürfe (Raster,
  berechnete Geometrie). Dort ist das Skript die Quelle; die `.kicad_pcb` wird vor jedem `check`/`export`
  neu erzeugt und gehört nicht in Git.
- **Prüfung ist streng:** Fehler und Warnungen aus DRC, Schaltplan-Parität und ERC brechen ab. Ausnahmen gibt es
  nicht: in KiCad ausgeschlossene Meldungen (`.kicad_pro`) zählen selbst als Befund. Befunde werden in der
  Platine bzw. im Generator behoben; Fertigungsregeln stehen in `.kicad_dru`. `export` schreibt nur bei sauberem `check`.
- **Ein Ursprung für alles:** Gerber, Bohrdaten, CPL und STEP beziehen sich auf die linke untere Ecke des Umrisses.
  Das Werkzeug setzt ihn in einer Arbeitskopie (`.pft-*`, wird danach gelöscht), in KiCad muss nichts gepflegt
  werden.
- **LCSC-Nummern** stehen im Symbolfeld `LCSC` (wandert mit „PCB aus Schaltplan aktualisieren“ in den
  Footprint). Für ältere Platinen ohne Feld gibt es die Tabelle `[lcsc]` in `platinen.toml`.
- **Eingecheckt wird pro Platine genau ein Bild** fürs README (`pft.py render`).

## Ausgabe von `export`

| Datei | Inhalt |
|---|---|
| `<stamm>-gerber.zip` | Gerber aller Kupferlagen, Paste, Silk, Maske, Umriss; Excellon PTH/NPTH getrennt, Bohrplan |
| `<stamm>-bom.csv` | JLCPCB-Stückliste: Teile mit LCSC-Nummer, die JLC bestückt |
| `<stamm>-cpl.csv` | JLCPCB-Bestückungsdatei, Drehung auf die JLC-Modelle korrigiert |
| `<stamm>-handbestueckung.csv` | alle übrigen Teile zum Selbstlöten |
| `<stamm>.step` | 3D-Modell (`step = false` schaltet ab) |
| `<stamm>-schaltplan.pdf` | falls es eine `.kicad_sch` gibt |
| `<stamm>-bestueckungsplan.pdf` | Fab-Lagen mit Referenzen, je Seite eine Seite |
| `<stamm>-oben.png`, `-unten.png` | 3D-Ansichten |

JLC bestückt ein Teil, wenn es eine LCSC-Nummer hat, nicht DNP ist, nicht unter `hand` steht und SMD ist
(Durchsteckteile nur mit `jlc_tht = true`). Drehkorrektur: zuerst `drehung_lcsc` (einzelne Teile), dann die
Gehäuse-Regeln aus `drehung` (Platine, Repo, Standard in `pcb_fab_tools/konfig.py`). `padmitte` setzt für einzelne
LCSC-Teile die Mitte des Padfelds statt des Footprint-Ankers in die CPL.

## platinen.toml

Siehe [`vorlagen/platinen.toml`](vorlagen/platinen.toml) und die Docstrings in
[`pcb_fab_tools/konfig.py`](pcb_fab_tools/konfig.py), [`panel.py`](pcb_fab_tools/panel.py) und
[`step.py`](pcb_fab_tools/step.py).

## KiCad-10-Fallen (pcbnew)

- Nach `board.Remove()` nicht weiter über dieselbe Sammlung iterieren (Absturz): erst `list(...)` bilden.
- `FOOTPRINT.Duplicate(False)` braucht das Argument, andere Elemente `Duplicate()` ohne.
- `BOARD.GetBoardPolygonOutlines(poly, False)` braucht das zweite Argument;
  `GetBoardEdgesBoundingBox()` zählt die halbe Linienbreite mit.

## Lizenz

[PolyForm Noncommercial 1.0.0](LICENSE).
