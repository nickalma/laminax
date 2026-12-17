# LAMINAX — Dossier de Verificación del motor

**Motor:** LAMINAX v0.11.0 · **Fecha:** 2026-07-03 · **Ejecutar:** `verificacion/run_all.py`

## Qué es esto (y qué no)

**Verificación** ≠ **validación**. Este documento responde a *"¿el motor resuelve BIEN las
ecuaciones?"* comparando sus resultados contra **soluciones analíticas exactas** de la teoría de
la elasticidad — no contra ensayos físicos. Es, por tanto, **independiente de la calibración del
material**: se usa material isótropo/ortótropo con respuesta conocida al 100%, de modo que
cualquier discrepancia es error numérico del motor, no del material.

La **validación** experimental (comparar contra piezas rotas en un banco de ensayos) es la fase de
**calibración**, en curso, y se documentará aparte.

> **Regla de lectura:** donde la solución analítica está *contenida en el espacio de elementos*
> (campos polinómicos con elementos de orden 2), el error debe ser de **precisión de máquina**
> (~10⁻¹⁵). Donde la solución tiene gradientes no representables exactamente (picos de tensión,
> singularidades), el error es de **discretización** y decrece al refinar la malla.

## Resultados

| # | Caso | Qué verifica | Referencia analítica | Resultado del motor | Error | Veredicto |
|---|------|--------------|----------------------|---------------------|-------|-----------|
| **T1** | Barra a tracción uniaxial | Ensamblaje + ley constitutiva + unidades (N/mm/MPa) | $u=\sigma L/E$, $\sigma_{xx}=\sigma$ | $u,\sigma$ exactos | **1.3·10⁻¹³** | ✅ |
| **T2** | Viga cantilever (flexión) | Convergencia a teoría de vigas; cuantifica el *shear locking* | Deflexión de Timoshenko | Converge al refinar (orden 2 ≈1%) | O(h) → 0 | ✅ |
| **T3** | Rotación de la rigidez C | Signos de acoplamiento monoclínico C₁₆/C₂₆/C₃₆ | Rotación tensorial de 4º orden (einsum) | Coincide a todo ángulo (0–90°) | **~2·10⁻¹⁶** | ✅ |
| **T4** | Termoelasticidad | Eigenstrain térmica: bloque libre no genera tensión | $\sigma\approx0$ (dilatación libre) | Tensión falsa eliminada | O(h) → 0 | ✅ |
| **T5** | Solución manufacturada (MMS) | **Operador ortótropo rotado completo** (campo cuadrático, θ=30°) | Campo impuesto $u$, $f=-\nabla\!\cdot\sigma$ | Recupera $u$ exacto | **4.2·10⁻¹⁵** | ✅ |
| **T6** | Tracción fuera de eje | Acoplamiento cortante-extensión del material rotado | Rigidez rotada 4º-orden **independiente** (numpy) | $\sigma_{xy}/\sigma_{xx}=0.141$ | **3.4·10⁻¹⁶** | ✅ |
| **T7** | Placa con agujero (Kirsch) | Concentración de tensiones $K_t\approx3$ | $\sigma_{\theta\theta}^{\max}=3\sigma$ (Timoshenko) | $K_t=2.87$ | **4.5 %** | ✅ |
| **T8** | Mapa de material y ley de rigidez | G-code sintético → densidad, masa, borde; rigidez admisible | Densidad conocida de antemano; λmin(C) > 0 | ρ ±5 %, masa ±2 % | ±5 % | ✅ |
| **T9** | G-code real → desplazamiento | Cadena completa sobre el gancho | Macizo forzado; balance de masa del G-code | Macizo +0.56 %; ρ ±5 % | ±1 % | ✅ |
| **T10** | Factor de seguridad de la pieza | Invariancia al tamaño, concentradores, apoyos; barra a tracción; malla | $Z_T A/F$ | Volumen sin carga no cambia el FoS; barra −0.6 % | ±2 % | ✅ |
| **T11** | Leyes de relleno calculadas | Solver FFT y celdas de cada patrón | Laminado exacto; teoría de vigas; cubic medido y publicado | Laminado exacto; cubic ±10 % | ±15 % | ✅ |
| **T12** | Regiones elegidas sobre el STL | Selección de la interfaz -> facetas de la malla, también con STL escalado | Área real de la cara | 115.0 de 115.0 mm² | ±5 % | ✅ |
| **T13** | Lector de G-code frente al slicer | G-codes de OrcaSlicer y CuraEngine con ajustes conocidos | Ajustes del slicer y balance de masa | Pared −5 % a +1 %; pieles ±0,04 mm; patrón 14/15 | ±12 % | ✅ |
| **T14** | Formato del visor de la interfaz | Cubo de 2×3×4 mm en tetraedros | Área y volumen de la piel, vecinos, campos | Área 52,0000 mm²; volumen +24,0000 mm³ | 1e-4 | ✅ |
| **T15** | Pieles alternas como laminado de dos capas | Momentos de dirección de paredes y pieles conocidas | Dos capas de cordón por celda; C16 del laminado ±45; densidad de macizo | ±45 → +45 y −45; 0/90 → 0 y 90; C16 = 0 | 1e-6 | ✅ |

**15 de 15 — TODO VERDE.** La validación frente a ensayos publicados está aparte, en `validacion/VALIDACION_LITERATURA.md`.

## Notas de método

- **T1–T2** ejercitan el núcleo isótropo y el elemento (orden 2 anti-locking). T2 es el caso que
  motivó usar elementos cuadráticos: el hexaedro lineal sobreestima la rigidez a flexión hasta un
  15–60% según la malla; orden 2 da ~1% con muchas menos incógnitas.
- **T3** compara la rotación de la matriz de rigidez del motor contra una rotación tensorial de 4º
  orden calculada de forma **independiente** (así se cazó y corrigió un signo invertido en el
  acoplamiento monoclínico).
- **T5 (MMS)** es la prueba más fuerte: se elige un campo de desplazamiento cuadrático, se deriva
  con UFL la fuerza de volumen $f=-\nabla\!\cdot\sigma(u)$ que lo produce y se resuelve. Como el
  campo está en el espacio de elementos de orden 2, el motor debe recuperarlo **exacto** — y lo
  hace a 4·10⁻¹⁵. Verifica de una vez el ensamblaje, la ley constitutiva ortótropa y la rotación.
- **T6** confirma que un material con el cordón a 30° produce el **acoplamiento cortante-extensión**
  correcto (una tracción pura genera cortante), comparado contra una rotación independiente en numpy.
- **T7** es el caso "de libro" reconocible: reproduce la concentración de tensiones de Kirsch. El
  ligero defecto (2.87 vs 3.0) es de **discretización** —el pico es puntual— y se acerca a 3 al
  refinar; el 4.5% está dentro de la tolerancia de ingeniería.

- **T8–T9** existen porque T1–T7 parten de un material dado y nunca ejecutan la cadena G-code →
  material → rigidez: una pieza maciza pudo salir un 65 % más blanda con todo en verde.

## Conclusión

El núcleo numérico de LAMINAX está **verificado contra la teoría de la elasticidad** a precisión
de máquina en los casos con solución exacta, y dentro de tolerancias de ingeniería en los casos
con concentración de tensiones. El motor **resuelve correctamente las ecuaciones que plantea**.

Lo que separa "correcto matemáticamente" de "predice la realidad" es la **calibración del
material** (los parámetros $E$, resistencias y las leyes de infill contra ensayos físicos de la
combinación material–impresora concreta), que es la fase siguiente.
