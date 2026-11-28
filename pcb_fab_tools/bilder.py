"""render: das eine README-Bild einer Platine (readme_bild, readme_ansicht in platinen.toml).

Das Bild wird eingecheckt; alle anderen Ansichten erzeugt `export` nach build/.
"""

import os

from .fertigung import ansicht
from .platine import arbeitskopie, erzeugen, kante


def readme_bild(p):
    if not p.readme_bild:
        raise SystemExit(f"{p.name}: kein readme_bild in platinen.toml")
    erzeugen(p)
    os.makedirs(os.path.dirname(p.readme_bild), exist_ok=True)
    with arbeitskopie(p) as (pcb, board):
        x0, y0, x1, y1 = kante(board)
        verh = (y1 - y0) / max(x1 - x0, 1)
        breite = 1000                       # reicht fürs README, hält das eingecheckte Bild klein
        hoehe = int(min(max(breite * verh * 1.05, 500), 1600))
        seite = {"oben": "top", "unten": "bottom", "iso": "iso"}.get(p.readme_ansicht)
        if not seite:
            raise SystemExit(f"{p.name}: readme_ansicht muss oben, unten oder iso sein")
        ansicht(pcb, seite, p.readme_bild, breite, hoehe)
    print(f"[{p.name}] {os.path.relpath(p.readme_bild, p.repo)}")

