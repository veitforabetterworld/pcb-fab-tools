"""Git-pre-commit-Hook: prüft jede Platine, deren Dateien im Commit stehen.

Einrichten (einmal pro Klon):  python tools/kicad/pft.py hook
Notfalls überspringen:          git commit --no-verify
"""

import os
import subprocess


def _git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, encoding="utf-8").stdout


def einrichten(repo):
    hooks = os.path.relpath(os.path.join(os.path.dirname(os.path.dirname(__file__)), "hooks"), repo)
    subprocess.run(["git", "config", "core.hooksPath", hooks.replace("\\", "/")], cwd=repo, check=True)
    print(f"core.hooksPath = {hooks}  (pre-commit prüft geänderte Platinen)")


def pre_commit(repo, platinen):
    gestaged = [z for z in _git(repo, "diff", "--cached", "--name-only", "--diff-filter=ACMR").splitlines() if z]
    betroffen = [p for p in platinen if any(p.betrifft(d) for d in gestaged)]
    if not betroffen:
        return 0
    # Geprüft wird der Arbeitsstand; nicht gestagte Änderungen an denselben Dateien verfälschen das Ergebnis.
    offen = [d for d in _git(repo, "diff", "--name-only").splitlines() if any(p.betrifft(d) for p in betroffen)]
    if offen:
        print("pre-commit: nicht gestagte Änderungen an Platinendateien, erst stagen oder verwerfen:")
        for d in offen:
            print("  " + d)
        return 1
    from .pruefen import pruefen   # braucht pcbnew, erst hier laden (hook-Befehl läuft ohne)
    print(f"pre-commit: prüfe {', '.join(p.name for p in betroffen)}", flush=True)
    ok = all([pruefen(p) for p in betroffen])
    if not ok:
        print("pre-commit: Prüfung fehlgeschlagen, Commit abgebrochen (git commit --no-verify zum Überspringen).")
    return 0 if ok else 1
