"""dreimf: Druckdatei (3MF) mit Filament-Zuordnung und Slicer-Einstellungen aus build123d-Teilen schreiben.

    from pcb_fab_tools import dreimf
    dreimf.schreiben("build/3mf/gehaeuse.3mf", [
        {"name": "gehaeuse",
         "teile": [{"name": "schale", "form": schale, "filament": 1},
                   {"name": "dichtung", "form": dichtung, "filament": 2}],
         "einstellungen": {"wall_generator": "arachne", "wall_loops": 3}},
    ], filamente=[{"typ": "PETG", "farbe": "#2B2B2B"}, {"typ": "TPU", "farbe": "#E0E0E0"}])

Ein Objekt besteht aus einem oder mehreren Teilen (z. B. PETG-Schale mit angeformter TPU-Dichtung); jedes Teil
wird ein eigenes Netz mit eigenem Filament (1-basiert). `einstellungen` sind Prozess-Schlüssel von Bambu Studio /
OrcaSlicer, die nur für dieses Objekt gelten (Werte als Text oder Zahl, wie in der Profil-JSON); ein Teil darf
ebenfalls `einstellungen` haben. Ein Filament darf `profil` (Name des Bambu-Filamentprofils) mitbringen, sonst
gilt das Standardprofil zum Typ (`FILAMENTPROFILE`), und `duese` (Extruder-Nummer wie in Bambus filament_map,
1 oder 2): steht sie bei einem Filament, ist die Zuordnung Filament -> Düse fest ("Manual", fehlende = 1),
sonst wählt Bambu Studio sie selbst ("Auto For Flush").

Die Objekte stehen schon in Druckrichtung: sie werden nur verschoben, nicht gedreht, auf z = 0 gestellt und in
Reihen mit 10 mm Abstand angeordnet, mittig in dem Bereich, den beim Bambu Lab H2D beide Düsen erreichen
(x 25…325 mm). Bei mehr als einem Filament bleibt hinten rechts Platz für den Wischturm. Anderer Drucker:
`drucker=` mit eigenem Wörterbuch nach dem Muster von `H2D`.

Netz: direkt aus der B-Rep trianguliert (absolute Sehnenabweichung `toleranz` = 0,005 mm, Winkel 0,05 rad),
Knoten an Flächengrenzen verschweißt, jedes Teil ein eigenes, geschlossenes Netz. Innere Schalen (geschlossene
Luftkammern) bleiben erhalten; ihre Dreiecke zeigen mit der Normalen in die Kammer (Volumen = B-Rep-Volumen),
so dass der Slicer sie als Hohlraum druckt.

Inhalt der Datei:
  3D/3dmodel.model                 3MF-Kern: je Teil ein Netz-Objekt (Name, Grundmaterial = Filament), je
                                   Objekt ein Sammelobjekt mit <components>, Build-Item mit Verschiebung.
                                   Daraus liest jeder Slicer Geometrie, Namen und Farben.
  Metadata/model_settings.config   Bambu Studio / OrcaSlicer: Objekt- und Teilnamen, Filament je Teil
                                   ("extruder"), Einstellungen je Objekt/Teil, Platte 1 mit allen Objekten
                                   (bei `duese`: filament_map_mode "Manual" und filament_maps).
  Metadata/project_settings.config Bambu/Orca: Drucker-, Prozess- und Filamentprofil (Namen), Filamenttyp
                                   und -farbe, Platte, Wischturm. Nur diese Schlüssel; alles andere kommt aus
                                   den Profilen gleichen Namens.
  Metadata/Slic3r_PE_model.config  PrusaSlicer: Name und Extruder je Teil. PrusaSlicer löst <components> in
                                   eigene Objekte auf, die Teile eines Objekts stehen dort also als getrennte
                                   (deckungsgleich platzierte) Objekte.

Bambu Studio übernimmt Einstellungen und Filament-Zuordnung nur aus 3MF-Dateien, die es für eigene hält
(Application "BambuStudio-…", sonst "load geometry data and color data only"); deshalb steht dieser Name im
Kopf.
"""

import json
import os
import sys
import uuid
import zipfile
from xml.sax.saxutils import quoteattr

# ab 2.8 setzt Bambu beim Laden keine Einstellungen für "alte" Dateien zurück (z. B. skirt_per_object)
ANWENDUNG = "BambuStudio-02.08.00.00"
ABSTAND = 10.0

H2D = {
    "drucker": "Bambu Lab H2D 0.4 nozzle",      # printer_settings_id
    "prozess": "0.20mm Standard @BBL H2D",      # print_settings_id
    "duesen": ["0.4", "0.4"],
    "hoehe": 325,
    "bereich": (25.0, 0.0, 325.0, 320.0),       # x0, y0, x1, y1: von beiden Düsen erreichbar
    "platte": "Textured PEI Plate",
    "turm": (260.0, 250.0),                     # Wischturm (vordere linke Ecke), nur bei > 1 Filament
    "turm_platz": (65.0, 70.0),                 # dafür freigehaltene Fläche ab "turm"
}

FILAMENTPROFILE = {
    "PLA": "Bambu PLA Basic @BBL H2D",
    "PETG": "Bambu PETG Basic @BBL H2D 0.4 nozzle",
    "TPU": "Bambu TPU 95A @BBL H2D",
    "ABS": "Bambu ABS @BBL H2D",
    "ASA": "Bambu ASA @BBL H2D 0.4 nozzle",
}

_NS = uuid.UUID("8f5c1a43-5d0e-4a0f-9a55-2f0c6c3b7d11")


def _uuid(*teile):
    return str(uuid.uuid5(_NS, "/".join(str(t) for t in teile)))


def netz(form, toleranz=0.005, winkel=0.05):
    """B-Rep -> (Knoten, Dreiecke), verschweißt; Orientierung aus der Topologie (innere Schalen nach innen)."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.BRepTools import BRepTools
    from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS

    w = form.wrapped
    BRepTools.Clean_s(w)                                        # vorhandene (gröbere) Triangulierung verwerfen
    BRepMesh_IncrementalMesh(w, toleranz, False, winkel, True)  # absolute Toleranz, parallel
    knoten, index, dreiecke = [], {}, []
    ex = TopExp_Explorer(w, TopAbs_FACE)                        # Orientierung inkl. der Schale (innen: umgekehrt)
    while ex.More():
        f = TopoDS.Face(ex.Current())
        ex.Next()
        loc = TopLoc_Location()
        tri = BRep_Tool.Triangulation_s(f, loc)
        for grob in (4, 20, 100):                              # einzelne Fläche (z. B. Gewindeauslauf) gröber
            if tri is not None:
                break
            BRepMesh_IncrementalMesh(f, toleranz * grob, False, winkel * min(grob, 5), False)
            tri = BRep_Tool.Triangulation_s(f, loc)
        if tri is None:
            from OCP.BRepGProp import BRepGProp
            from OCP.GProp import GProp_GProps
            gp = GProp_GProps()
            BRepGProp.SurfaceProperties_s(f, gp)
            if gp.Mass() > 0.01:
                raise ValueError(f"Fläche ohne Triangulierung ({gp.Mass():.3f} mm²)")
            print(f"dreimf: winzige Fläche ohne Triangulierung übersprungen ({gp.Mass():.4f} mm²)", file=sys.stderr)
            continue
        trsf = loc.Transformation()
        umkehr = f.Orientation() == TopAbs_REVERSED
        nr = []
        for i in range(1, tri.NbNodes() + 1):
            p = tri.Node(i).Transformed(trsf)
            k = (round(p.X() * 1e5), round(p.Y() * 1e5), round(p.Z() * 1e5))
            j = index.get(k)
            if j is None:
                j = index[k] = len(knoten)
                knoten.append((p.X(), p.Y(), p.Z()))
            nr.append(j)
        for i in range(1, tri.NbTriangles() + 1):
            a, b, c = tri.Triangle(i).Get()
            a, b, c = nr[a - 1], nr[b - 1], nr[c - 1]
            if a == b or b == c or a == c:
                continue
            dreiecke.append((a, c, b) if umkehr else (a, b, c))
    return knoten, dreiecke


def pruefen(knoten, dreiecke):
    """-> (offene Kanten, Volumen). Geschlossen: jede gerichtete Kante genau einmal und mit Gegenkante."""
    kanten = {}
    vol = 0.0
    for a, b, c in dreiecke:
        for k in ((a, b), (b, c), (c, a)):
            kanten[k] = kanten.get(k, 0) + 1
        (x1, y1, z1), (x2, y2, z2), (x3, y3, z3) = knoten[a], knoten[b], knoten[c]
        vol += (x1 * (y2 * z3 - y3 * z2) - x2 * (y1 * z3 - y3 * z1) + x3 * (y1 * z2 - y2 * z1)) / 6
    offen = sum(1 for (a, b), n in kanten.items() if n != 1 or kanten.get((b, a)) != 1)
    return offen, vol


def _f(x):
    s = f"{x:.6f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def _netz_xml(knoten, dreiecke):
    teile = ["   <mesh>", "    <vertices>"]
    teile += [f'     <vertex x="{_f(x)}" y="{_f(y)}" z="{_f(z)}"/>' for x, y, z in knoten]
    teile += ["    </vertices>", "    <triangles>"]
    teile += [f'     <triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in dreiecke]
    teile += ["    </triangles>", "   </mesh>"]
    return "\n".join(teile)


def _anordnen(groessen, bereich, sperre=None, abstand=ABSTAND):
    """Regal-Packung in `bereich` (x0, y0, x1, y1): Reihen entlang x, neue Reihe in y, das Ganze mittig.
    `sperre` (x0, y0, x1, y1) wird freigehalten, indem der nutzbare Bereich davor endet, falls das reicht.
    -> linke vordere Ecken (x, y)."""
    x0, y0, x1, y1 = bereich
    ecken, x, y, h = [], 0.0, 0.0, 0.0
    for b, t in groessen:
        if x > 0 and x + b > x1 - x0:
            y += h + abstand
            x, h = 0.0, 0.0
        ecken.append((x, y))
        x += b + abstand
        h = max(h, t)
    breite = max((e[0] + g[0] for e, g in zip(ecken, groessen)), default=0)
    tiefe = max((e[1] + g[1] for e, g in zip(ecken, groessen)), default=0)
    if sperre and tiefe <= sperre[1] - abstand - y0:
        y1 = sperre[1] - abstand                 # vor dem Wischturm bleiben
    elif sperre:
        print("[3mf] WARNUNG: kein Platz vor dem Wischturm, Turm im Slicer verschieben")
    if breite > x1 - x0 or tiefe > y1 - y0:
        print(f"[3mf] WARNUNG: Objekte belegen {breite:.0f} x {tiefe:.0f} mm, "
              f"frei sind {x1 - x0:.0f} x {y1 - y0:.0f} mm")
    dx, dy = x0 + (x1 - x0 - breite) / 2, y0 + max(0.0, (y1 - y0 - tiefe) / 2)
    return [(ex + dx, ey + dy) for ex, ey in ecken]


def _wert(v):
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, (list, tuple)):
        return ",".join(_wert(x) for x in v)
    return str(v)


def _farbe(f):
    f = (f or "#808080").upper()
    return f if len(f) == 9 else f + "FF"


def schreiben(datei, objekte, filamente=None, toleranz=0.005, winkel=0.05, drucker=None):
    """3MF schreiben (siehe Moduldoku). -> [{name, teile: [(teil, dreiecke, volumen_mm3)]}]"""
    d_ = dict(H2D, **(drucker or {}))
    filamente = [dict(f) for f in (filamente or [])]
    benutzt = sorted({t.get("filament", 1) for o in objekte for t in o["teile"]})
    if benutzt and benutzt[0] < 1:
        raise ValueError("filament ist 1-basiert")
    while len(filamente) < (benutzt[-1] if benutzt else 1):
        filamente.append({"typ": "PLA", "farbe": "#808080"})

    # Netze und Umrisse
    naechste_id = 1
    daten = []
    for o in objekte:
        teile = []
        for t in o["teile"]:
            kn, dr = netz(t["form"], toleranz, winkel)
            if not dr:
                raise ValueError(f"{o['name']}/{t['name']}: leeres Netz")
            offen, vol = pruefen(kn, dr)
            if offen:
                print(f"[3mf] WARNUNG: {o['name']}/{t['name']}: {offen} offene Kanten")
            if vol <= 0:
                print(f"[3mf] WARNUNG: {o['name']}/{t['name']}: Volumen {vol:.1f} mm³ (Normalen verdreht?)")
            teile.append(dict(t, id=naechste_id, knoten=kn, dreiecke=dr, volumen=vol))
            naechste_id += 1
        lo = [min(p[i] for t in teile for p in t["knoten"]) for i in range(3)]
        hi = [max(p[i] for t in teile for p in t["knoten"]) for i in range(3)]
        daten.append(dict(o, id=naechste_id, teile=teile, lo=lo, hi=hi))
        naechste_id += 1
    mat_id = naechste_id

    turm = d_.get("turm") if len(benutzt) > 1 else None
    sperre = (turm[0], turm[1], turm[0] + d_["turm_platz"][0], turm[1] + d_["turm_platz"][1]) if turm else None
    ecken = _anordnen([(d["hi"][0] - d["lo"][0], d["hi"][1] - d["lo"][1]) for d in daten], d_["bereich"], sperre)
    for d, (x, y) in zip(daten, ecken):
        d["versatz"] = (x - d["lo"][0], y - d["lo"][1], -d["lo"][2])
        if d["hi"][2] - d["lo"][2] > d_["hoehe"]:
            print(f"[3mf] WARNUNG: {d['name']} ist höher als {d_['hoehe']} mm")

    einheit = "1 0 0 0 1 0 0 0 1 0 0 0"
    titel = os.path.splitext(os.path.basename(datei))[0]

    # 3D/3dmodel.model: 3MF-Kern; p:UUID (Production-Erweiterung) für Bambu, nicht als "required" markiert,
    # damit auch Programme ohne diese Erweiterung die Datei öffnen
    m = ['<?xml version="1.0" encoding="UTF-8"?>',
         '<model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02"'
         ' xmlns:BambuStudio="http://schemas.bambulab.com/package/2021"'
         ' xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06">',
         f' <metadata name="Application">{ANWENDUNG}</metadata>',
         ' <metadata name="BambuStudio:3mfVersion">1</metadata>',
         f' <metadata name="Title">{titel}</metadata>',
         ' <resources>',
         f'  <basematerials id="{mat_id}">']
    for i, f in enumerate(filamente):
        name = quoteattr(f.get("typ", f"Filament {i + 1}"))
        m.append(f'   <base name={name} displaycolor="{_farbe(f.get("farbe"))}"/>')
    m.append('  </basematerials>')
    for d in daten:
        for t in d["teile"]:
            m.append(f'  <object id="{t["id"]}" p:UUID="{_uuid(titel, d["name"], t["name"])}" type="model"'
                     f' name={quoteattr(t["name"])} pid="{mat_id}" pindex="{t.get("filament", 1) - 1}">')
            m.append(_netz_xml(t["knoten"], t["dreiecke"]))
            m.append('  </object>')
        m.append(f'  <object id="{d["id"]}" p:UUID="{_uuid(titel, d["name"])}" type="model"'
                 f' name={quoteattr(d["name"])}>')
        m.append('   <components>')
        for t in d["teile"]:
            m.append(f'    <component objectid="{t["id"]}" p:UUID="{_uuid(titel, d["name"], t["name"], "k")}"'
                     f' transform="{einheit}"/>')
        m.append('   </components>')
        m.append('  </object>')
    m.append(' </resources>')
    m.append(f' <build p:UUID="{_uuid(titel, "build")}">')
    for d in daten:
        x, y, z = d["versatz"]
        m.append(f'  <item objectid="{d["id"]}" p:UUID="{_uuid(titel, d["name"], "item")}"'
                 f' transform="1 0 0 0 1 0 0 0 1 {_f(x)} {_f(y)} {_f(z)}" printable="1"/>')
    m.append(' </build>')
    m.append('</model>')

    # Metadata/model_settings.config (Bambu Studio / OrcaSlicer); part id = id des Netz-Objekts
    c = ['<?xml version="1.0" encoding="UTF-8"?>', '<config>']
    for d in daten:
        c.append(f'  <object id="{d["id"]}">')
        c.append(f'    <metadata key="name" value={quoteattr(d["name"])}/>')
        c.append(f'    <metadata key="extruder" value="{d["teile"][0].get("filament", 1)}"/>')
        for k, v in (d.get("einstellungen") or {}).items():
            c.append(f'    <metadata key={quoteattr(k)} value={quoteattr(_wert(v))}/>')
        for t in d["teile"]:
            c.append(f'    <part id="{t["id"]}" subtype="normal_part">')
            c.append(f'      <metadata key="name" value={quoteattr(t["name"])}/>')
            c.append('      <metadata key="matrix" value="1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1"/>')
            c.append(f'      <metadata key="extruder" value="{t.get("filament", 1)}"/>')
            for k, v in (t.get("einstellungen") or {}).items():
                c.append(f'      <metadata key={quoteattr(k)} value={quoteattr(_wert(v))}/>')
            c.append(f'      <mesh_stat face_count="{len(t["dreiecke"])}" edges_fixed="0" degenerate_facets="0"'
                     ' facets_removed="0" facets_reversed="0" backwards_edges="0"/>')
            c.append('    </part>')
        c.append('  </object>')
    c += ['  <plate>',
          '    <metadata key="plater_id" value="1"/>',
          '    <metadata key="plater_name" value=""/>',
          '    <metadata key="locked" value="false"/>']
    if any("duese" in f for f in filamente):         # sonst wählt Bambu die Düse (Auto For Flush)
        duesen = " ".join(str(f.get("duese", 1)) for f in filamente)
        c += ['    <metadata key="filament_map_mode" value="Manual"/>',
              f'    <metadata key="filament_maps" value="{duesen}"/>']
    for i, d in enumerate(daten):
        c += ['    <model_instance>',
              f'      <metadata key="object_id" value="{d["id"]}"/>',
              '      <metadata key="instance_id" value="0"/>',
              f'      <metadata key="identify_id" value="{1000 + i}"/>',
              '    </model_instance>']
    c.append('  </plate>')
    c.append('  <assemble>')
    for d in daten:
        x, y, z = d["versatz"]
        c.append(f'   <assemble_item object_id="{d["id"]}" instance_id="0"'
                 f' transform="1 0 0 0 1 0 0 0 1 {_f(x)} {_f(y)} {_f(z)}" offset="0 0 0"/>')
    c.append('  </assemble>')
    c.append('</config>')

    # Metadata/project_settings.config (Bambu/Orca): nur Profilnamen und was zum Projekt gehört. Ohne die
    # Profilnamen, nozzle_diameter und printable_height stürzt die Bambu-CLI 2.9 beim Laden ab; eine
    # flush_volumes_matrix fehlt absichtlich (falsche Größe -> Absturz bzw. "do not match"; Bambu berechnet sie).
    projekt = {
        "printer_settings_id": d_["drucker"],
        "print_settings_id": d_["prozess"],
        "filament_settings_id": [f.get("profil") or FILAMENTPROFILE.get(f.get("typ", "").upper(), "")
                                 for f in filamente],
        "filament_type": [f.get("typ", "PLA") for f in filamente],
        "filament_colour": [_farbe(f.get("farbe"))[:7] for f in filamente],
        "nozzle_diameter": list(d_["duesen"]),
        "printable_height": str(d_["hoehe"]),
        "curr_bed_type": d_["platte"],
    }
    if turm:
        projekt["wipe_tower_x"] = [_f(turm[0])]
        projekt["wipe_tower_y"] = [_f(turm[1])]

    # Metadata/Slic3r_PE_model.config (PrusaSlicer): Komponenten werden dort eigene Objekte (id = Netz-Objekt)
    s = ['<?xml version="1.0" encoding="UTF-8"?>', '<config>']
    for d in daten:
        for t in d["teile"]:
            s += [f' <object id="{t["id"]}" instances_count="1">',
                  f'  <metadata type="object" key="name" value={quoteattr(d["name"] + "." + t["name"])}/>',
                  f'  <metadata type="object" key="extruder" value="{t.get("filament", 1)}"/>',
                  f'  <volume firstid="0" lastid="{len(t["dreiecke"]) - 1}">',
                  f'   <metadata type="volume" key="name" value={quoteattr(t["name"])}/>',
                  f'   <metadata type="volume" key="extruder" value="{t.get("filament", 1)}"/>',
                  '  </volume>',
                  ' </object>']
    s.append('</config>')

    typen = ('<?xml version="1.0" encoding="UTF-8"?>\n'
             '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
             ' <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
             ' <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>\n'
             ' <Default Extension="config" ContentType="text/xml"/>\n'
             '</Types>\n')
    rels = ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
            ' <Relationship Target="/3D/3dmodel.model" Id="rel-1"'
            ' Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>\n'
            '</Relationships>\n')

    os.makedirs(os.path.dirname(os.path.abspath(datei)), exist_ok=True)
    tmp = datei + ".tmp"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        z.writestr("[Content_Types].xml", typen)
        z.writestr("_rels/.rels", rels)
        z.writestr("3D/3dmodel.model", "\n".join(m) + "\n")
        z.writestr("Metadata/model_settings.config", "\n".join(c) + "\n")
        z.writestr("Metadata/project_settings.config", json.dumps(projekt, indent=4) + "\n")
        z.writestr("Metadata/Slic3r_PE_model.config", "\n".join(s) + "\n")
    os.replace(tmp, datei)
    return [{"name": d["name"], "teile": [(t["name"], len(t["dreiecke"]), round(t["volumen"], 3)) for t in d["teile"]]}
            for d in daten]
