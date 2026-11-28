"""platinen.toml im Wurzelverzeichnis des Projekt-Repos lesen.

Aufbau (alle Schlüssel außer `pcb` sind optional):

    ausgabe = "build"                       # Ausgabeordner, relativ zum Repo

    [lcsc]                                  # Rückfall-Tabelle für alle Platinen des Repos
    "100nF|C_0402_1005Metric" = "C1525"     # "Wert|Footprint" oder Referenz ("R1")
    [drehung]                               # zusätzliche Gehäuse-Regeln (Regex -> Grad)
    [drehung_lcsc]                          # Drehkorrektur für einzelne LCSC-Teile
    [bom_footprint]                         # LCSC -> Footprint-Name in der BOM (JLC-Bibliotheksname, gleiches Land Pattern)

    [platinen.name]
    pcb = "hardware/name.kicad_pcb"
    erzeugen = ["hardware/gen.py", "arg"]   # Generator-Platine: Skript läuft mit KiCad-Python
    abhaengig = ["hardware/*.py"]           # weitere Dateien, deren Änderung der Hook prüft
    ohne_ebenen = ["B.Silkscreen"]
    ohne_teil = ["E*", "A1"]                # Kupfer-Footprints ohne Bauteil (nicht in BOM/CPL/Handliste)
    hand = ["J1"]                           # trotz LCSC-Nummer selbst löten
    jlc_tht = false                         # true: Durchsteckteile mit LCSC-Nummer von JLC bestücken lassen
    padmitte = ["C49450282"]                # CPL-Position = Mitte des Padfelds statt Footprint-Anker
    step = true
    schaltplan_pdf = true
    bestueckungsplan = true
    ansichten = true
    readme_bild = "bilder/platine.png"
    readme_ansicht = "oben"                 # oben, unten, iso
    pruefung = ["hardware/pruefe_design.py"] # zusätzliche Prüfung, läuft mit KiCad-Python, Argument: Pfad der .kicad_pcb
    drc_ausnahmen = ["lib_footprint_issues"] # NUR für Generator-Platinen, deren .kicad_pro der Generator neu schreibt:
                                            # DRC-Meldungstypen, die nicht zählen. Sonst Ausnahmen in .kicad_pro/.kicad_dru.
    [platinen.name.lcsc]                    # wie oben, nur für diese Platine (hat Vorrang)
    [platinen.name.drehung]
    [platinen.name.drehung_lcsc]
    [platinen.name.panel]                   # siehe panel.py

    [[stl]]                                 # siehe stl.py
"""

import fnmatch
import os
import sys
import tomllib
from dataclasses import dataclass, field

DATEI = "platinen.toml"

# Gehäuse-Regeln für die Drehung bei JLCPCB (Pin 1 woanders als in KiCad). Erster Treffer gilt.
# Geprüft im JLCPCB-Bestückungsviewer an den in pegel-mesh und sumpsense verwendeten Teilen (10-11/2026).
DREHUNG_STANDARD = {
    r"^SOT-23-5": 270,
    r"^SOT-23": 180,
    r"^SOT-89": 180,
    r"^SOT-323": 180,
    r"^SOIC-": 270,
}


@dataclass
class Platine:
    name: str
    repo: str
    pcb: str
    ausgabe: str
    erzeugen: list = field(default_factory=list)
    abhaengig: list = field(default_factory=list)
    ohne_ebenen: list = field(default_factory=list)
    ohne_teil: list = field(default_factory=list)
    hand: list = field(default_factory=list)
    jlc_tht: bool = False
    padmitte: list = field(default_factory=list)
    step: bool = True
    schaltplan_pdf: bool = True
    bestueckungsplan: bool = True
    ansichten: bool = True
    readme_bild: str = ""
    readme_ansicht: str = "oben"
    pruefung: list = field(default_factory=list)
    drc_ausnahmen: list = field(default_factory=list)
    lcsc: dict = field(default_factory=dict)
    drehung: dict = field(default_factory=dict)
    drehung_lcsc: dict = field(default_factory=dict)
    bom_footprint: dict = field(default_factory=dict)
    panel: dict = field(default_factory=dict)

    @property
    def stamm(self):
        return os.path.splitext(os.path.basename(self.pcb))[0]

    @property
    def ordner(self):
        return os.path.dirname(self.pcb)

    @property
    def sch(self):
        s = os.path.splitext(self.pcb)[0] + ".kicad_sch"
        return s if os.path.isfile(s) else None

    @property
    def ziel(self):
        return os.path.join(self.ausgabe, self.name)

    def ist_generator(self):
        return bool(self.erzeugen)

    def ohne_bauteil(self, ref):
        return any(fnmatch.fnmatchcase(ref, m) for m in self.ohne_teil)

    def betrifft(self, pfad):
        """Gehört die (repo-relative) Datei zu dieser Platine?"""
        pfad = pfad.replace("\\", "/")
        ordner = os.path.relpath(self.ordner, self.repo).replace("\\", "/")
        if ordner != "." and pfad.startswith(ordner + "/"):
            return True
        muster = list(self.abhaengig) + [os.path.relpath(self.pcb, self.repo).replace("\\", "/")]
        if self.erzeugen:
            muster.append(self.erzeugen[0])
        return any(fnmatch.fnmatchcase(pfad, m) for m in muster)


def repo_wurzel(start=None):
    d = os.path.abspath(start or os.getcwd())
    while True:
        if os.path.isfile(os.path.join(d, DATEI)):
            return d
        oben = os.path.dirname(d)
        if oben == d:
            raise SystemExit(f"{DATEI} nicht gefunden (im aktuellen Ordner und darüber).")
        d = oben


def laden(repo=None):
    repo = repo or repo_wurzel()
    with open(os.path.join(repo, DATEI), "rb") as f:
        roh = tomllib.load(f)
    ausgabe = os.path.join(repo, roh.get("ausgabe", "build"))
    platinen = []
    for name, p in (roh.get("platinen") or {}).items():
        if "pcb" not in p:
            raise SystemExit(f"{DATEI}: [platinen.{name}] braucht pcb = \"…\"")
        bekannte = set(Platine.__dataclass_fields__) - {"name", "repo", "ausgabe"}
        fremd = set(p) - bekannte
        if fremd:
            raise SystemExit(f"{DATEI}: [platinen.{name}] unbekannte Schlüssel: {', '.join(sorted(fremd))}")
        if p.get("drc_ausnahmen") and not p.get("erzeugen"):
            raise SystemExit(f"{DATEI}: [platinen.{name}] drc_ausnahmen nur für Generator-Platinen; "
                             "sonst Ausnahmen in .kicad_pro/.kicad_dru eintragen")
        werte = dict(p)
        werte["pcb"] = os.path.join(repo, p["pcb"])
        if "readme_bild" in p:
            werte["readme_bild"] = os.path.join(repo, p["readme_bild"])
        werte["lcsc"] = {**roh.get("lcsc", {}), **p.get("lcsc", {})}
        # Reihenfolge = Vorrang (erster Treffer gilt): Platine, Repo, Standard
        werte["drehung"] = {}
        for quelle in (p.get("drehung", {}), roh.get("drehung", {}), DREHUNG_STANDARD):
            for muster, grad in quelle.items():
                werte["drehung"].setdefault(muster, grad)
        werte["drehung_lcsc"] = {**roh.get("drehung_lcsc", {}), **p.get("drehung_lcsc", {})}
        werte["bom_footprint"] = {**roh.get("bom_footprint", {}), **p.get("bom_footprint", {})}
        platinen.append(Platine(name=name, repo=repo, ausgabe=ausgabe, **werte))
    return repo, roh, platinen


def auswahl(platinen, namen):
    if not namen:
        return platinen
    bekannt = {p.name: p for p in platinen}
    fehlt = [n for n in namen if n not in bekannt]
    if fehlt:
        print(f"unbekannte Platine(n): {', '.join(fehlt)} (möglich: {', '.join(bekannt)})", file=sys.stderr)
        raise SystemExit(2)
    return [bekannt[n] for n in namen]
