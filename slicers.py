"""
slicers.py  —  Dónde están los slicers (solo para validación y tests; el análisis no los necesita)
===============================================================================================
Orden: variable de entorno > PATH > sitios habituales en macOS y Linux. Devuelve None si no está:
quien lo use debe saltarse la prueba con un aviso, nunca fallar.

    LAMINAX_CURAENGINE   ruta al ejecutable CuraEngine
    LAMINAX_CURA_DEFS    ruta a fdmprinter.def.json (si no, se busca junto a CuraEngine)
    LAMINAX_ORCASLICER   ruta al ejecutable de OrcaSlicer (o de un fork con la misma línea de comandos)
"""
import glob
import os
import shutil


def _primero(rutas):
    for r in rutas:
        for p in sorted(glob.glob(os.path.expanduser(r))):
            if os.path.isfile(p):
                return p
    return None


def curaengine():
    v = os.environ.get("LAMINAX_CURAENGINE")
    if v:
        return v if os.path.isfile(v) else None
    return shutil.which("CuraEngine") or _primero([
        "/Applications/Ultimaker-Cura.app/Contents/MacOS/CuraEngine",
        "/Applications/UltiMaker Cura.app/Contents/MacOS/CuraEngine",
        "~/Applications/Ultimaker-Cura.app/Contents/MacOS/CuraEngine",
        "/usr/bin/CuraEngine", "/usr/local/bin/CuraEngine",
        "/opt/cura/CuraEngine", "~/cura/CuraEngine",
    ])


def cura_definiciones():
    v = os.environ.get("LAMINAX_CURA_DEFS")
    if v:
        return v if os.path.isfile(v) else None
    motor = curaengine()
    base = [os.path.join(os.path.dirname(motor), "share/cura/resources/definitions/fdmprinter.def.json"),
            os.path.join(os.path.dirname(motor), "../share/cura/resources/definitions/fdmprinter.def.json")] \
        if motor else []
    return _primero(base + ["/usr/share/cura/resources/definitions/fdmprinter.def.json",
                            "/opt/cura/share/cura/resources/definitions/fdmprinter.def.json"])


def orcaslicer():
    v = os.environ.get("LAMINAX_ORCASLICER")
    if v:
        return v if os.path.isfile(v) else None
    return shutil.which("orca-slicer") or shutil.which("OrcaSlicer") or _primero([
        "/Applications/OrcaSlicer.app/Contents/MacOS/OrcaSlicer",
        "~/Applications/OrcaSlicer.app/Contents/MacOS/OrcaSlicer",
        "/opt/OrcaSlicer/bin/orca-slicer", "/usr/bin/orca-slicer",
    ])


def orca_perfiles(fabricante="BBL"):
    exe = orcaslicer()
    if not exe:
        return None
    for d in (os.path.join(os.path.dirname(exe), "../Resources/profiles", fabricante),
              os.path.join(os.path.dirname(exe), "../resources/profiles", fabricante)):
        if os.path.isdir(d):
            return os.path.normpath(d)
    return None
