"""
laminax.py  —  Línea de comandos de LAMINAX (lo que ve el usuario va en inglés)
==============================================================================
    python laminax.py new my_part --stl part.stl --gcode part.gcode
    python laminax.py validate my_part.laminax.json
    python laminax.py run my_part.laminax.json
    python laminax.py mesh my_part.laminax.json
    python laminax.py gui
    python laminax.py settings [--all | --markdown]
    python laminax.py materials
    python laminax.py clean [--all]
"""
import argparse
import json
import os
import subprocess
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
import rutas     # noqa: E402  (antes que nada que importe dolfinx)
import ajustes   # noqa: E402
import comprobaciones  # noqa: E402

from version import VERSION  # noqa: E402


def _gb(n):
    return f"{n / 1024 ** 3:.2f} GB" if n >= 1024 ** 3 else f"{n / 1024 ** 2:.0f} MB"


def _cargar(ruta, solo_malla=False):
    try:
        return ajustes.cargar(ruta, solo_malla=solo_malla)
    except ajustes.ErrorProyecto as e:
        print(f"✗ {ruta}\n{e}", file=sys.stderr)
        sys.exit(2)


def carpeta_salida(p, ruta_proyecto):
    if p["results"]["output_dir"]:
        return ajustes.resolver(p["results"]["output_dir"], os.path.dirname(os.path.abspath(ruta_proyecto)))
    return os.path.join(rutas.PROYECTOS, ajustes_nombre(p["name"]))


def ajustes_nombre(n):
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in n)[:60] or "project"


# ----------------------------------------------------------------------------- comandos
def cmd_new(a):
    ruta = a.name if a.name.endswith(".laminax.json") else a.name + ".laminax.json"
    if os.path.exists(ruta) and not a.force:
        sys.exit(f"✗ {ruta} already exists (use --force to overwrite)")
    base = os.path.basename(ruta)[:-len(".laminax.json")]
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(ajustes.plantilla(base, a.stl or base + ".stl", a.gcode or base + ".gcode"), f, indent=2)
        f.write("\n")
    print(f"✓ Created {ruta}. Edit the supports and loads, then: python laminax.py validate {ruta}")


def _comprobar(p, ruta):
    """Comprobaciones previas: errores -> no se sigue; avisos -> se enseñan."""
    errores, avisos, info = comprobaciones.comprobar(p, os.path.dirname(os.path.abspath(ruta)))
    for t in avisos:
        print(f"⚠ {t}")
    if errores:
        print(f"✗ {ruta} cannot be analysed:", file=sys.stderr)
        for t in errores:
            print(f"  - {t}", file=sys.stderr)
        sys.exit(2)
    return info


def cmd_validate(a):
    p = _cargar(a.project)
    info = _comprobar(p, a.project)
    cc = p["boundary_conditions"]
    print(f"✓ {a.project} is valid")
    print(f"   part:      {p['geometry']['stl']}  +  {p['print']['gcode']}")
    print(f"   material:  {p['material']['name']}")
    print(f"   mesh:      {p['mesh']['level']}, order {p['mesh']['element_order']}")
    print(f"   supports:  {len(cc['supports'])}   loads: {len(cc['loads'])}"
          f"{'   thermal: ' + str(cc['thermal']['delta_T_C']) + ' °C' if cc['thermal']['enabled'] else ''}")
    print(f"   results:   {carpeta_salida(p, a.project)}")
    s_mm, g_mm = info.get("stl_mm"), info.get("gcode_mm")
    if s_mm is not None and g_mm is not None:
        print(f"   STL:       {info['stl_triangulos']:,} triangles, {' × '.join(f'{v:.1f}' for v in s_mm)} mm")
        print(f"   G-code:    {info['gcode_capas']} layers, printed {' × '.join(f'{v:.1f}' for v in g_mm)} mm")
    print(f"   memory:    up to {_gb(info['memoria_max'])} (meshing {_gb(info.get('memoria_malla', 0))}, solving {_gb(info['memoria_solve'])} at the mesh limit)")


def preparar(ruta, solo_malla=False):
    """Lo común a `run` y `mesh` (y a la interfaz): validar, comprobaciones previas y escribir la
    configuración del motor. Devuelve (proyecto, carpeta de salida, ruta del engine_config.json)."""
    p = _cargar(ruta, solo_malla)
    _comprobar(p, ruta)
    salida = carpeta_salida(p, ruta)
    os.makedirs(salida, exist_ok=True)
    config = ajustes.a_config_motor(p, os.path.dirname(os.path.abspath(ruta)), salida)
    ruta_cfg = os.path.join(salida, "engine_config.json")
    with open(ruta_cfg, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2)
    return p, salida, ruta_cfg


def cmd_run(a):
    p, salida, ruta_cfg = preparar(a.project)
    cmd = [sys.executable, os.path.join(AQUI, "analizar.py"), "--config", ruta_cfg,
           "--mat", ajustes.ruta_material(p["material"]["name"], os.path.dirname(os.path.abspath(a.project))),
           "--reusar-malla"]
    if p["mesh"]["check_convergence"]:
        cmd.append("--comprobar-malla")
    if not p["results"]["pdf_report"]:
        cmd.append("--sin-informe")
    sys.exit(subprocess.run(cmd, cwd=AQUI).returncode)


def cmd_mesh(a):
    _, salida, ruta_cfg = preparar(a.project, solo_malla=True)
    sys.exit(subprocess.run([sys.executable, os.path.join(AQUI, "prepara_pieza.py"), "--config", ruta_cfg],
                            cwd=AQUI).returncode)


def cmd_gui(a):
    env = dict(os.environ, LAMINAX_PUERTO=str(a.port))
    print(f"LAMINAX running at http://127.0.0.1:{a.port}  (Ctrl+C to stop)")
    try:
        subprocess.run([sys.executable, os.path.join(AQUI, "interfaz", "servidor.py")], cwd=AQUI, env=env)
    except KeyboardInterrupt:
        pass


def cmd_settings(a):
    if a.write_docs:
        p = os.path.join(AQUI, "docs", "settings.md")
        with open(p, encoding="utf-8") as f:
            s = f.read()
        marca = "<!-- The table is generated from ajustes.py"
        ini = s.index("-->\n", s.index(marca)) + len("-->\n")
        fin = s.index("\n<!-- end of generated table -->")
        with open(p, "w", encoding="utf-8") as f:
            f.write(s[:ini] + ajustes.referencia_markdown() + s[fin:])
        print(f"✓ Updated {p}")
        return
    if a.markdown:
        print(ajustes.referencia_markdown())
        return
    seccion = None
    for s in ajustes.AJUSTES:
        if s.nivel == "advanced" and not a.all:
            continue
        if s.seccion != seccion:
            seccion = s.seccion
            print(f"\n[{seccion}]")
        defecto = "required" if s.obligatorio else ("auto" if s.defecto is None else json.dumps(s.defecto))
        extra = f" {s.unidad}" if s.unidad else ""
        print(f"  {s.clave:<26} = {defecto}{extra}")
        print(f"      {s.ayuda}")
    print("\n[boundary_conditions]\n  supports, loads, thermal — see docs/settings.md")
    if not a.all:
        print("\n(advanced settings hidden; use --all)")


def cmd_materials(a):
    for n in ajustes.materiales_disponibles():
        with open(os.path.join(AQUI, "MATERIALES", n + ".json"), encoding="utf-8") as f:
            print(f"  {n:<20} {json.load(f).get('nombre', '')}")


def cmd_clean(a):
    total = rutas.tamano(rutas.TRABAJO) if os.path.isdir(rutas.TRABAJO) else 0
    print(f"Work folder: {rutas.TRABAJO}  ({_gb(total)})")
    try:
        n = rutas.limpiar(todo=a.all)
    except RuntimeError as e:
        sys.exit(f"✗ {e}")
    print(f"✓ Freed {_gb(n)}" + ("" if a.all else "  (projects kept; use --all to delete them too)"))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="laminax", description="FEA of FDM-printed parts from their G-code")
    ap.add_argument("--version", action="version", version=f"LAMINAX {VERSION}")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("new", help="create a project file from a template")
    s.add_argument("name")
    s.add_argument("--stl")
    s.add_argument("--gcode")
    s.add_argument("--force", action="store_true")
    s.set_defaults(f=cmd_new)
    s = sub.add_parser("validate", help="check a project file without running it")
    s.add_argument("project")
    s.set_defaults(f=cmd_validate)
    s = sub.add_parser("run", help="mesh, solve and report a project")
    s.add_argument("project")
    s.set_defaults(f=cmd_run)
    s = sub.add_parser("mesh", help="only mesh the part and read its material (no solve)")
    s.add_argument("project")
    s.set_defaults(f=cmd_mesh)
    s = sub.add_parser("gui", help="open the graphical interface in the browser")
    s.add_argument("--port", type=int, default=8765)
    s.set_defaults(f=cmd_gui)
    s = sub.add_parser("settings", help="list every project setting")
    s.add_argument("--all", action="store_true", help="include advanced settings")
    s.add_argument("--markdown", action="store_true", help="print the reference table")
    s.add_argument("--write-docs", action="store_true", help="update the table in docs/settings.md")
    s.set_defaults(f=cmd_settings)
    s = sub.add_parser("materials", help="list the material library")
    s.set_defaults(f=cmd_materials)
    s = sub.add_parser("clean", help="delete cached meshes and results")
    s.add_argument("--all", action="store_true", help="also delete projects saved in the work folder")
    s.set_defaults(f=cmd_clean)
    a = ap.parse_args(argv)
    a.f(a)


if __name__ == "__main__":
    main()
