"""check: DRC (Zonen neu gefüllt, mit Schaltplan-Parität, falls es einen Schaltplan gibt) und ERC.

Fehler UND Warnungen zählen als Befund. Erlaubte Ausnahmen gehören in die Projektdateien
(Regeln in <platine>.kicad_dru, ausgeschlossene Meldungen und ERC-Pin-Matrix in <platine>.kicad_pro),
damit KiCad-Oberfläche und Skript dasselbe melden.
"""

import json
import os
import subprocess
import sys
import tempfile

from . import kicad
from .platine import erzeugen

SCHWERE = ("--severity-error", "--severity-warning")


def _orte(v):
    return " ; ".join(i.get("description", "") for i in v.get("items", []))


def drc(p, tmp):
    rep = os.path.join(tmp, p.name + "-drc.json")
    args = ["pcb", "drc", "--refill-zones", *SCHWERE, "--format", "json", "-o", rep]
    if p.sch:
        args.append("--schematic-parity")
    kicad.run(*args, p.pcb)
    with open(rep, encoding="utf-8") as f:
        d = json.load(f)
    befunde = []
    for schluessel in ("violations", "unconnected_items", "schematic_parity"):
        for v in d.get(schluessel) or []:
            if v.get("type") in p.drc_ausnahmen:
                continue
            befunde.append(f"DRC {v.get('severity', '?')}: {v['description']} | {_orte(v)}")
    return befunde


def erc(p, tmp):
    if not p.sch:
        return []
    rep = os.path.join(tmp, p.name + "-erc.json")
    kicad.run("sch", "erc", *SCHWERE, "--format", "json", "-o", rep, p.sch)
    with open(rep, encoding="utf-8") as f:
        d = json.load(f)
    return [f"ERC {v.get('severity', '?')}: {v['description']} | {_orte(v)}"
            for s in d.get("sheets", []) for v in s.get("violations", [])]


def zusatz(p):
    befunde = []
    for skript in p.pruefung:
        r = subprocess.run([sys.executable, os.path.join(p.repo, skript), p.pcb], cwd=p.repo,
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.returncode != 0:
            text = (r.stdout + r.stderr).strip() or f"Exit-Code {r.returncode}"
            befunde += [f"{skript}: {zeile}" for zeile in text.splitlines()]
    return befunde


def pruefen(p, neu_erzeugen=True):
    """True, wenn die Platine ohne Befund ist. Gibt die Befunde aus."""
    if neu_erzeugen:
        erzeugen(p)
    with tempfile.TemporaryDirectory() as tmp:
        befunde = drc(p, tmp) + erc(p, tmp) + zusatz(p)
    teile = ["DRC"] + (["Parität", "ERC"] if p.sch else []) + (["Zusatz"] if p.pruefung else [])
    if befunde:
        print(f"[{p.name}] {len(befunde)} Befund(e) ({', '.join(teile)}):")
        for b in befunde:
            print("  " + b)
    else:
        print(f"[{p.name}] OK ({', '.join(teile)})")
    return not befunde
