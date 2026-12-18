"""
T22 — La interfaz local por dentro (interfaz/servidor.py), sin navegador y sin mallar: un servidor de
verdad en un puerto libre, con los casos en una carpeta temporal de .trabajo/. Comprueba que

  · solo atiende a este ordenador (Host) y que las escrituras llevan la cabecera X-Laminax;
  · el esquema de ajustes sale de ajustes.py (rutas, niveles, uniones, materiales);
  · un caso nuevo es un project.laminax.json que valida igual que en la línea de comandos;
  · un STL ASCII subido queda en binario (los índices de las caras deben ser estables);
  · los errores de validación y de las comprobaciones previas llegan con la ruta del ajuste;
  · un error interno llega como mensaje, nunca como traceback.
Tarda unos segundos.
"""
import http.client
import json
import os
import shutil
import socket
import struct
import sys
import threading

MOTOR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, MOTOR)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rutas  # noqa: E402
import ajustes  # noqa: E402
from test_fallo import _stl_caja  # noqa: E402
from test_material import _gcode_bloque  # noqa: E402

sys.path.insert(0, os.path.join(MOTOR, "interfaz"))
import servidor  # noqa: E402


def _puerto_libre():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test():
    print("\n" + "=" * 70 + "\nT22: SERVIDOR DE LA INTERFAZ\n" + "=" * 70)
    ok = True

    def comprueba(cond, txt):
        nonlocal ok
        print(f"   {'✓' if cond else '✗'} {txt}")
        ok &= bool(cond)

    tmp = os.path.join(rutas.TRABAJO, "_t22")
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    puerto = _puerto_libre()
    servidor.CASOS = os.path.join(tmp, "gui")
    servidor.HOSTS_LOCALES = {f"127.0.0.1:{puerto}", f"localhost:{puerto}"}
    srv = servidor.servidor(puerto)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def pide(metodo, ruta, cuerpo=None, host=None, cabecera=True):
        c = http.client.HTTPConnection("127.0.0.1", puerto, timeout=60)
        h = {"Host": host or f"127.0.0.1:{puerto}"}
        if metodo == "POST" and cabecera:
            h["X-Laminax"] = "1"
        if isinstance(cuerpo, (dict, list)):
            cuerpo = json.dumps(cuerpo).encode()
        c.request(metodo, ruta, body=cuerpo, headers=h)
        r = c.getresponse()
        datos = r.read()
        c.close()
        try:
            return r.status, json.loads(datos)
        except ValueError:
            return r.status, datos

    try:
        # --- solo este ordenador
        st, _ = pide("GET", "/api/schema", host="evil.example:80")
        comprueba(st == 403, "un Host ajeno (DNS rebinding) recibe 403")
        st, _ = pide("POST", "/api/new?name=x", {}, cabecera=False)
        comprueba(st == 403, "una escritura sin la cabecera X-Laminax recibe 403")

        # --- esquema
        st, s = pide("GET", "/api/schema")
        rutas_ = {a["path"] for a in s["settings"]}
        comprueba(st == 200 and rutas_ == {a.ruta for a in ajustes.AJUSTES},
                  f"el esquema trae los {len(rutas_)} ajustes de ajustes.py")
        comprueba({a["level"] for a in s["settings"]} == {"basic", "advanced"} and
                  all("help" in a and "unit" in a for a in s["settings"]), "con nivel, unidad y ayuda")
        comprueba(s["joints"]["bolt"] == list(ajustes.CAMPOS_UNION["bolt"]) and "pla" in [m["id"] for m in s["materials"]],
                  "uniones y materiales de la biblioteca")
        st, f = pide("GET", "/fonts/IBMPlexSans-Regular.ttf")
        st2, _ = pide("GET", "/fonts/..%2F..%2Finterfaz%2Fservidor.ttf")
        comprueba(st == 200 and isinstance(f, bytes) and len(f) > 10000 and st2 == 404,
                  "sirve la letra de la interfaz (IBM Plex) y nada fuera de recursos/fuentes")

        # --- caso nuevo = proyecto normal
        st, c = pide("POST", "/api/new?name=viga%20t22", {})
        comprueba(st == 200 and c["name"] == "viga_t22", "crear un caso limpia el nombre (viga t22 -> viga_t22)")
        d = os.path.join(servidor.CASOS, "viga_t22")
        comprueba(os.path.isfile(os.path.join(d, "project.laminax.json")), "el caso es un project.laminax.json")
        st, c2 = pide("POST", "/api/new?name=viga_t22", {})
        comprueba(st == 400 and "already exists" in c2["error"], "no se pisa un caso que ya existe")

        # --- ejemplos: se copian como caso nuevo, ya listos
        st, ej = pide("GET", "/api/examples")
        if st == 200 and ej:
            st, c = pide("POST", f"/api/new?example={ej[0]}", {})
            de = os.path.join(servidor.CASOS, "example_" + ej[0])
            comprueba(st == 200 and c["name"] == "example_" + ej[0] and not c["errors"]
                      and os.path.isfile(os.path.join(de, "part.stl")) and os.path.isfile(os.path.join(de, "part.gcode"))
                      and c["project"]["boundary_conditions"]["loads"],
                      f"un ejemplo ({ej[0]}) se copia como caso con sus apoyos y cargas, sin errores")
            st, c2 = pide("POST", f"/api/new?example={ej[0]}", {})
            st3, c3 = pide("POST", "/api/new?example=..%2Fetc", {})
            comprueba(st == 200 and c2["name"] == c["name"] and st3 == 400,
                      "abrirlo otra vez reutiliza el caso; un ejemplo que no existe se rechaza")

        # --- subir: STL ASCII -> binario
        L, B, Hh = 40.0, 10.0, 6.0
        _stl_caja(os.path.join(tmp, "b.stl"), L, B, Hh)
        from comprobaciones import leer_stl
        tri, _ = leer_stl(os.path.join(tmp, "b.stl"))
        ascii_ = "solid t\n" + "".join("facet normal 0 0 0\nouter loop\n" + "".join(f"vertex {x} {y} {z}\n" for x, y, z in t)
                                       + "endloop\nendfacet\n" for t in tri) + "endsolid t\n"
        st, c = pide("POST", "/api/upload?kind=stl&name=viga_t22", ascii_.encode())
        with open(os.path.join(d, "part.stl"), "rb") as f:
            datos = f.read()
        binario = len(datos) == 84 + 50 * struct.unpack("<I", datos[80:84])[0]
        comprueba(st == 200 and binario and c["stl"]["triangles"] == 12, "un STL ASCII queda en binario, con sus 12 triángulos")
        st, c = pide("POST", "/api/upload?kind=gcode&name=viga_t22", b"G1 X1 Y1\nG1 X2 Y2\n")
        comprueba(st == 400 and "error" in c and not os.path.exists(os.path.join(d, "part.gcode")),
                  "un G-code sin extrusiones se rechaza con un mensaje y no se guarda")
        _gcode_bloque(os.path.join(tmp, "b.gcode"), L, B, Hh, rho=0.5, tipo_relleno="FILL", paredes=2)
        with open(os.path.join(tmp, "b.gcode"), "rb") as f:
            st, c = pide("POST", "/api/upload?kind=gcode&name=viga_t22", f.read())
        comprueba(st == 200 and c["gcode"] is not None, "el G-code bueno se acepta y se resume")

        # --- validación con ruta
        p = c["project"]
        p["mesh"] = {"level": "custom", "max_elements": 5}
        p["boundary_conditions"] = {"supports": [{"name": "a", "region": {"type": "end", "face": "X_min"}}],
                                    "loads": [{"name": "b", "region": {"type": "box", "min": [500, 500, 500], "max": [600, 600, 600]},
                                               "force_N": [0, 0, -10]}]}
        st, r = pide("POST", "/api/save?name=viga_t22", {"project": p})
        rutas_err = {e["path"] for e in r["errors"]}
        comprueba(st == 200 and not r["valid"] and {"mesh.surface_edge_mm", "mesh.max_elements"} <= rutas_err,
                  f"guardar devuelve los errores con su ruta ({', '.join(sorted(rutas_err))})")
        with open(os.path.join(d, "project.laminax.json")) as f:
            comprueba(json.load(f)["mesh"]["level"] == "custom", "y el proyecto queda guardado tal cual, para corregirlo")

        p["mesh"] = {"level": "coarse"}
        st, r = pide("POST", "/api/save?name=viga_t22", {"project": p, "gui": {"anguloVecino": 20}})
        comprueba(r["valid"] and r["errors"] == [], "corregido, el proyecto valida")
        comprueba(ajustes.cargar(os.path.join(d, "project.laminax.json"))["mesh"]["level"] == "coarse",
                  "y la línea de comandos lo lee igual (ajustes.cargar)")
        st, k = pide("GET", "/api/check?name=viga_t22")
        caja = [e for e in k["errors"] if e["path"] == "boundary_conditions.loads[0].region"]
        comprueba(st == 200 and not k["valid"] and caja and "does not touch" in caja[0]["message"],
                  "las comprobaciones previas señalan la caja que no toca la pieza, con su ruta")
        comprueba(k["memory"] and k["memory"]["bytes"] > 0 and k["ram_total"], "y estiman la memoria frente a la del equipo")

        # --- trabajo y errores internos
        st, j = pide("GET", "/api/job?name=viga_t22")
        comprueba(st == 200 and j["running"] is False and j["mesh"]["ready"] is False, "sin trabajo en marcha ni malla todavía")
        st, r = pide("POST", "/api/run?name=viga_t22", {})
        comprueba(st == 200, "lanzar el análisis acepta un proyecto válido")
        while servidor._trabajo["proceso"].poll() is None:
            servidor._trabajo["proceso"].wait(timeout=60)
        st, j = pide("GET", "/api/job?name=viga_t22")
        comprueba(j["exit_code"] == 2 and "does not touch the part" in j["log"] and "Traceback" not in j["log"],
                  "laminax.py run se para en las comprobaciones previas y el log lo dice sin traceback")
        sucio = servidor._limpiar_log("a\nTraceback (most recent call last):\n  File \"x.py\", line 1\n    1/0\nZeroDivisionError: division by zero\nb")
        comprueba("Traceback" not in sucio and "ZeroDivisionError" in sucio and sucio.endswith("b"),
                  "un traceback en la salida del motor se resume en una línea")
        st, r = pide("GET", "/api/case?name=no_existe")
        comprueba(st == 400 and "no case" in r["error"], "un caso que no existe da un mensaje claro")
        original = servidor._esquema
        servidor._esquema = lambda: 1 / 0
        st, r = pide("GET", "/api/schema")
        servidor._esquema = original
        comprueba(st == 500 and "Internal error" in r["error"] and "Traceback" not in json.dumps(r),
                  "un fallo interno llega como mensaje, sin traceback")
    finally:
        srv.shutdown()
        srv.server_close()
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n   {'✅ PASA' if ok else '❌ FALLA'} T22")
    return ok


if __name__ == "__main__":
    sys.exit(0 if test() else 1)
