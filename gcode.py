import os
import re
import numpy as np
import matplotlib.pyplot as plt

# Tipos de trayectoria que NO son la pieza: se ignoran al construir el mapa de material.
# Cubre la nomenclatura de Cura, PrusaSlicer/SuperSlicer y OrcaSlicer/Bambu:
#   Cura   -> SKIRT, BRIM, RAFT, SUPPORT, SUPPORT-INTERFACE, PRIME-TOWER
#   Prusa  -> Skirt/Brim, Support material, Support material interface, Wipe tower
#   Orca   -> Custom (línea de purga del G-code de inicio), Skirt, Brim, Support
# CUSTOM es importante: Orca/Bambu marcan así el purgado inicial, que se deposita en el BORDE
# de la cama, lejísimos de la pieza. Contarlo como pieza inflaba el bbox del G-code (medido:
# un conector de 55x55 mm se leía como 140x150 mm) y con ello la detección de escala y la
# alineación STL<->G-code. "Custom" nunca es material de la pieza: son bloques de G-code
# propios (inicio, fin, cambio de capa).
TIPOS_AJENOS = ('SKIRT', 'BRIM', 'RAFT', 'SUPPORT', 'PRIME-TOWER', 'PRIME TOWER', 'WIPE',
                'CUSTOM')


def detectar_diametro_filamento(file_path, defecto=1.75):
    """Lee el diámetro de filamento de los comentarios del G-code (típico: '; filament_diameter
    = 1.75'). CRÍTICO: el volumen depositado va con d², así que asumir 1.75 mm en una impresora
    de 2.85 mm (Ultimaker/BCN3D) subestima el material (1.75/2.85)²≈0.38x -> la pieza parece menos
    densa y menos rígida. Por eso se LEE del G-code en vez de hardcodearlo. Fallback al valor por
    defecto si no aparece."""
    pat = re.compile(r'filament[_ ]?diameter\s*[:=]\s*([0-9]*\.?[0-9]+)', re.I)
    try:
        with open(file_path, 'r') as f:
            for line in f:
                if not line.lstrip().startswith(';'):
                    continue                       # solo comentarios (cabecera/config del slicer)
                m = pat.search(line)
                if m:
                    d = float(m.group(1))
                    if 1.0 <= d <= 3.5:            # cordura (1.75 / 2.85 / 3.0)
                        return d
    except Exception:
        pass
    return _deducir_diametro(file_path, defecto)


_DIAMETRO_DEDUCIDO = {}


def _deducir_diametro(file_path, defecto=1.75):
    """Diámetro cuando el G-code no lo declara (Cura no lo escribe): la piel se imprime maciza, así
    que el volumen de piel entre el volumen que barre tiene que salir cerca de 1. Con el diámetro
    equivocado sale 0,38 (se supuso 1,75 y era 2,85) o 2,65 (al revés). Se queda con el que llena."""
    try:
        clave = (os.path.abspath(file_path), os.path.getmtime(file_path))
    except OSError:
        return defecto
    if clave in _DIAMETRO_DEDUCIDO:
        return _DIAMETRO_DEDUCIDO[clave]
    d = defecto
    try:
        p = read_gcode_path_dense(file_path, resolution=0.2, filament_diameter_mm=defecto)
        p = p[p[:, 3] == 2] if p is not None and (p[:, 3] == 2).sum() > 2000 else None
        if p is not None:
            zs, capa = np.unique(np.round(p[:, 2], 3), return_inverse=True)
            alturas = np.diff(zs)
            h = float(np.median(alturas[alturas > 0.02])) if (alturas > 0.02).any() else 0.2
            r = 0.8                                   # más que cualquier cordón: celdas contiguas
            ij = np.floor(p[:, :2] / r).astype(np.int64)
            celdas = len(np.unique(np.column_stack([capa, ij]), axis=0))
            lleno = float(p[:, 4].sum()) / (celdas * r * r * h)
            otro = 2.85 if defecto == 1.75 else 1.75
            lleno_otro = lleno * (otro / defecto) ** 2
            # Solo se cambia con evidencia clara: con el valor por defecto la piel queda a menos de
            # la mitad (o a más del doble) y con el otro queda maciza. La estimación del área barrida
            # falla en piezas con poca piel o con muchos tramos sueltos, y equivocarse aquí multiplica
            # el material por 2,65: ante la duda se avisa y no se toca.
            if not 0.6 <= lleno <= 1.5:
                if 0.75 <= lleno_otro <= 1.3:
                    d = otro
                    print(f"   ⚠️  El G-code no declara el diámetro de filamento. Con {defecto} mm la piel "
                          f"saldría llena al {100 * lleno:.0f} %; con {otro} mm, al {100 * lleno_otro:.0f} %: "
                          f"se usa {otro} mm.")
                else:
                    print(f"   ⚠️  El G-code no declara el diámetro de filamento y no se puede deducir "
                          f"(la piel saldría llena al {100 * lleno:.0f} % con {defecto} mm). Se supone "
                          f"{defecto} mm: si la impresora usa 2,85 mm, el material leído está mal.")
    except Exception:
        pass
    _DIAMETRO_DEDUCIDO[clave] = d
    return d


def read_gcode_path_dense(file_path, min_x=-1e6, max_x=1e6, min_y=-1e6, max_y=1e6,
                          resolution=0.2, filament_diameter_mm=None, con_soportes=False):
    # Devuelve un array (N, 5): [x, y, z, tipo, volumen_depositado_mm3].
    # El volumen de cada segmento extruido es (pi/4)*d^2*delta_E y se reparte por
    # igual entre los puntos densificados de ese segmento. Sirve para calcular una
    # fracción de volumen FÍSICA (mesh-consistente), no una densidad de puntos.
    #
    # MODOS DE EXTRUSIÓN (crítico): M83 = E relativa (cada E es el incremento del
    # movimiento; lo usan PrusaSlicer/Orca por defecto), M82 = E absoluta (acumulada;
    # Cura). Tratar E relativa como absoluta reparte el volumen en los tramos
    # EQUIVOCADOS (el total casi cuadra por compensación, pero el mapa local es ruido).
    # ARCOS G2/G3 (arc fitting de Orca/Klipper): se LINEALIZAN (centro por I/J) para
    # no perder ni la geometría curva ni su material. G90/G91 (XYZ abs/rel) se respeta.
    if filament_diameter_mm is None:               # auto-detectar del G-code (no hardcodear)
        filament_diameter_mm = detectar_diametro_filamento(file_path)
    area_filamento = 0.25 * np.pi * filament_diameter_mm**2
    path_points = []

    current_z = 0.0
    previous_e = 0.0            # solo tiene sentido en modo E absoluta
    e_relativa = False          # M83/M82; por defecto absoluta (Marlin/Cura)
    xyz_relativo = False        # G91/G90
    prev_x, prev_y, prev_z = None, None, None
    current_type_id = 0

    def _depositar(x0, y0, z0, x1, y1, z1, vol, tipo):
        """Reparte 'vol' a lo largo del tramo recto (x0,y0,z0)->(x1,y1,z1) densificado."""
        pts = []
        dist = np.sqrt((x1 - x0)**2 + (y1 - y0)**2 + (z1 - z0)**2)
        if dist > resolution:
            n = int(np.ceil(dist / resolution))
            for xi, yi, zi in zip(np.linspace(x0, x1, n, endpoint=False),
                                  np.linspace(y0, y1, n, endpoint=False),
                                  np.linspace(z0, z1, n, endpoint=False)):
                pts.append([xi, yi, zi, tipo])
        pts.append([x1, y1, z1, tipo])
        vpp = vol / len(pts)
        for p in pts:
            path_points.append(p + [vpp])

    try:
        with open(file_path, 'r') as file:
            for line in file:
                line_raw = line.strip()

                # Detectar tipo de zona
                if line_raw.startswith(';TYPE:') or line_raw.startswith('; TYPE:'):
                    tipo_str = line_raw.upper()
                    # MATERIAL AJENO A LA PIEZA (falda, brim, balsa, soportes, torre de purga).
                    # Se descarta ENTERO: no es la pieza. Si se depositara, (a) inflaría el bbox
                    # del G-code -> el detector de escala STL<->G-code creería que la pieza se
                    # imprimió más grande y podría reescalar la malla, y (b) ensuciaría el mapa
                    # de material y la anchura de cordón. Casi todo G-code real lleva falda o brim.
                    if con_soportes and 'SUPPORT' in tipo_str:
                        current_type_id = -2        # no es la pieza, pero la sostiene al imprimir
                    elif any(k in tipo_str for k in TIPOS_AJENOS):
                        current_type_id = -1
                    elif 'WALL' in tipo_str or 'PERIMETER' in tipo_str or 'SHELL' in tipo_str:
                        current_type_id = 1
                    # Puentes y rellenos de hueco son material MACIZO aunque el nombre diga
                    # "infill"/"fill" ('Bridge infill', 'Gap infill'). Van antes que FILL. Antes
                    # 'Bridge' de Orca quedaba sin tipo y se perdía (hasta un 11% del material).
                    elif 'BRIDGE' in tipo_str or 'GAP' in tipo_str:
                        current_type_id = 2
                    elif 'SKIN' in tipo_str or 'TOP' in tipo_str or 'BOTTOM' in tipo_str or 'SOLID' in tipo_str:
                        current_type_id = 2
                    elif 'FILL' in tipo_str or 'INFILL' in tipo_str:
                        current_type_id = 3
                    else:
                        current_type_id = 0

                line_clean = line_raw.split(';')[0].strip()
                if not line_clean:
                    continue
                cmd = line_clean.split()[0].upper()

                if cmd == 'M83':
                    e_relativa = True
                elif cmd == 'M82':
                    e_relativa = False
                elif cmd == 'G91':
                    xyz_relativo = True
                elif cmd == 'G90':
                    xyz_relativo = False
                elif cmd == 'G92':
                    for part in line_clean.split():
                        if part.startswith('E'):
                            previous_e = float(part[1:])

                elif cmd in ('G0', 'G1', 'G2', 'G3'):
                    w = {}
                    for part in line_clean.split()[1:]:
                        k = part[0].upper()
                        if k in 'XYZEIJPR':
                            try:
                                w[k] = float(part[1:])
                            except ValueError:
                                pass

                    # Destino (respetando G90/G91)
                    if xyz_relativo and prev_x is not None:
                        x = prev_x + w.get('X', 0.0)
                        y = prev_y + w.get('Y', 0.0)
                        z1 = current_z + w.get('Z', 0.0)
                    else:
                        x = w.get('X', prev_x)
                        y = w.get('Y', prev_y)
                        z1 = w.get('Z', current_z)

                    # Material del movimiento (según modo de E)
                    if 'E' in w:
                        delta_e = w['E'] if e_relativa else (w['E'] - previous_e)
                        if not e_relativa:
                            previous_e = w['E']
                    else:
                        delta_e = 0.0

                    if x is None or y is None:      # movimiento sin posición XY (prime/retract)
                        current_z = z1
                        continue

                    # Solo deposita si el movimiento TIENE desplazamiento XY: una E positiva
                    # estacionaria es el deretract (devuelve el retract, no deposita material).
                    # Medido: la E móvil coincide exacta con el 'filament used' del slicer.
                    # current_type_id < 0  =>  falda/brim/balsa/soporte/torre de purga: NO es la
                    # pieza. Se sigue rastreando la posición y la E (para no descuadrar el
                    # contador), pero no se deposita material.
                    extruye = (delta_e > 0 and ('X' in w or 'Y' in w) and current_type_id not in (-1,)
                               and (min_x <= x <= max_x) and (min_y <= y <= max_y))

                    if cmd in ('G2', 'G3') and prev_x is not None and ('I' in w or 'J' in w):
                        # ARCO: linealizar en tramos ~resolution (centro = inicio + I,J)
                        cx, cy = prev_x + w.get('I', 0.0), prev_y + w.get('J', 0.0)
                        r = np.hypot(prev_x - cx, prev_y - cy)
                        a0 = np.arctan2(prev_y - cy, prev_x - cx)
                        a1 = np.arctan2(y - cy, x - cx)
                        if cmd == 'G3':                     # antihorario
                            barrido = (a1 - a0) % (2 * np.pi)
                            if barrido == 0.0:
                                barrido = 2 * np.pi
                        else:                               # G2 horario
                            barrido = -((a0 - a1) % (2 * np.pi))
                            if barrido == 0.0:
                                barrido = -2 * np.pi
                        vueltas_extra = max(int(w.get('P', 1)) - 1, 0)   # P = círculos completos
                        barrido += np.sign(barrido) * 2 * np.pi * vueltas_extra
                        n = max(int(np.ceil(abs(barrido) * max(r, 1e-9) / resolution)), 2)
                        ts = np.linspace(0.0, 1.0, n + 1)
                        xs = cx + r * np.cos(a0 + barrido * ts)
                        ys = cy + r * np.sin(a0 + barrido * ts)
                        zs = np.linspace(prev_z if prev_z is not None else z1, z1, n + 1)
                        if extruye:
                            vol_tramo = area_filamento * delta_e / n
                            for i in range(n):
                                _depositar(xs[i], ys[i], zs[i], xs[i+1], ys[i+1], zs[i+1],
                                           vol_tramo, current_type_id)
                        prev_x, prev_y, prev_z = x, y, z1
                        current_z = z1
                    else:
                        # TRAMO RECTO (G0/G1; o arco degenerado sin I/J)
                        if extruye and prev_x is not None:
                            _depositar(prev_x, prev_y, prev_z, x, y, z1,
                                       area_filamento * delta_e, current_type_id)
                        elif extruye:
                            path_points.append([x, y, z1, current_type_id,
                                                area_filamento * delta_e])
                        prev_x, prev_y, prev_z = x, y, z1
                        current_z = z1

        return np.array(path_points)

    except FileNotFoundError:
        print(f"❌ Error: No se ha encontrado el archivo {file_path}")
        return None


if __name__ == "__main__":
    archivo = "cubo.gcode" 
    
    puntos = read_gcode_path_dense(archivo, min_x=15.0, max_x=220.0, min_y=15.0, max_y=220.0, resolution=0.2)
    
    if puntos is not None and len(puntos) > 0:
        print(f"✅ Lectura y densificación completada: {len(puntos)} puntos generados.")
        
        # Calcular los límites exactos de la pieza para la malla de FEniCSx
        max_coord = np.max(puntos[:, :3], axis=0)
        min_coord = np.min(puntos[:, :3], axis=0)
        print(f"📏 Dimensiones de la pieza detectadas:")
        print(f"   X: {min_coord[0]:.2f} a {max_coord[0]:.2f} mm")
        print(f"   Y: {min_coord[1]:.2f} a {max_coord[1]:.2f} mm")
        print(f"   Z: {min_coord[2]:.2f} a {max_coord[2]:.2f} mm")

        fig = plt.figure(figsize=(10, 8))
        ax = fig.add_subplot(111, projection='3d')
        
        x, y, z, tipos = puntos[:, 0], puntos[:, 1], puntos[:, 2], puntos[:, 3]
        
        mask_walls = (tipos == 1)
        ax.scatter(x[mask_walls], y[mask_walls], z[mask_walls], c='blue', s=0.2, label='Paredes (ID 1)')
        
        mask_skin = (tipos == 2)
        ax.scatter(x[mask_skin], y[mask_skin], z[mask_skin], c='green', s=0.2, label='Top/Bottom (ID 2)')
        
        mask_infill = (tipos == 3)
        ax.scatter(x[mask_infill], y[mask_infill], z[mask_infill], c='red', s=0.2, label='Relleno (ID 3)')
        
        ax.set_title("Identificación de Zonas (Nube de Puntos Densa)")
        ax.legend()
        ax.set_box_aspect([np.ptp(x), np.ptp(y), np.ptp(z)])
        plt.show()