# Validación frente a ensayos publicados

4 de noviembre de 2026, ampliado el 16 de noviembre (flexión, §3) · `python validacion/literatura.py`, `validacion/flexion.py` y `validacion/flexion_porter.py`

La verificación (`VERIFICACION.md`) demuestra que el código resuelve bien sus ecuaciones. Esto es otra
cosa: se reproducen ensayos de **tres laboratorios independientes**, con su geometría y sus ajustes de
laminado, y se mira si el modelo se parece a la realidad. En tracción no se ha ajustado ningún
parámetro para que cuadre: los cambios del motor que salieron de ahí son correcciones de fallos con
causa física identificada (§5). En flexión sí hay una ley ajustada, la de la piel impresa en puente
(tres parámetros): se ajustó con las vigas finas de [P19] y se comprobó con las gruesas (§3).

## Resumen

| Qué | Resultado | Lectura |
|---|---|---|
| Rigidez: pérdida al quitar relleno (tracción, 2 laboratorios) | entre −3 % y +8 % | **Coincide** |
| Rigidez absoluta con el PLA de referencia | entre −6 % y +6 % en 10 de 13 probetas; hasta −17 % con el PLA de Ultimaker | **Coincide** salvo un filamento |
| Resistencia: pérdida al quitar relleno | entre −14 % y +4 % | Coincide, algo conservadora |
| Resistencia absoluta con el PLA de referencia | del 48 % al 120 % de la medida, según el laboratorio | **Depende del filamento y la impresora** |
| Orden de resistencia entre patrones | Grid el más fuerte (Sarajevo) | Coincide |
| Flexión, rigidez con relleno de 0 a 100 % ([P19], 15 vigas) | entre −5 % y +6 % en absoluto, con el módulo que da el fabricante del filamento | **Coincide** tras modelar la piel en puente (§3) |
| Flexión ([H21]) | el modelo cae menos que el ensayo (+4 a +30 %) | No coincide; el dato es dudoso (§3) |

**Conclusión:** la rigidez se puede predecir desde el G-code con un ±8 %, en dos laboratorios y dos
impresoras distintas. La resistencia absoluta no: el mismo modelo con el mismo PLA de referencia da la
mitad en un laboratorio y un 20 % de más en otro. Eso es la dispersión real entre filamentos e
impresoras. Para dar cargas de rotura hace falta el dato del material concreto, con una probeta de
calibración (`calibrar.py`), o trabajar con un valor admisible del lado seguro (§6).

## Fuentes

| Ref. | Artículo | Ensayo | Datos usados |
|---|---|---|---|
| [P21a] | Pandžić, Hodžić, Kadrić (2021). *TEM Journal* 10(3):1195–1201. [DOI](https://doi.org/10.18421/TEM103-25) | Tracción ISO 527-2, Ultimaker S3, Cura 4.8 | Tough PLA, Triangles, 20/60/80/100 % (tabla 3) |
| [P21b] | Pandžić, Hodžić (2021). *IOP Conf. Ser.: Mater. Sci. Eng.* 1208:012019. [DOI](https://doi.org/10.1088/1757-899X/1208/1/012019) | Ídem | PLA al 60 %: Triangles, Grid, Cubic (tabla 2) |
| [H21] | Hodžić, Pandžić (2021). *Proc. 32nd DAAAM Symp.*, 0191–0199. [DOI](https://doi.org/10.2507/32nd.daaam.proceedings.029) | Flexión ISO 178, Ultimaker 3, Cura 4.8 | PLA, Triangles/Grid/Gyroid, 20–100 % (etiquetas de las figuras 13 y 15) |
| [P19] | Porter, Cain, Fox, Harvey (2019). *Virtual and Physical Prototyping* 14(2):148–159. [DOI](https://doi.org/10.1080/17452759.2018.1537064) | Flexión en tres puntos, luz 101,6 mm, LulzBot Taz 6, Cura LulzBot 2.6 | PolyLite PLA, rejilla, 0–100 %, vigas de 2,55 y 3,825 mm. EI al 20 % y al 100 % del texto y la tabla 3; el resto, leído de la figura 7 |
| [G20] | Gonabadi, Yadav, Bull (2020). *Int J Adv Manuf Technol* 111:695–709. [DOI](https://doi.org/10.1007/s00170-020-06138-4) | Tracción ASTM D638-IV de 2 mm con DIC y cortante Iosipescu, Ender-3, Cura 4.0 | PLA, Grid 25/50/75/100 %, patrones al 50 % (tablas 5 y 6). Resistencias a cortante (tabla 7), usadas en `pla.json` |

[P21a], [P21b] y [H21] son de la Universidad de Sarajevo. [G20] es de la Universidad de Newcastle.

## Cómo se reproduce

- **Probetas:**
  - [P21] usa la de la figura 8 de [P21b]: 155 mm de largo, con una zona estrecha de 80 × 10 × 4 mm.
  - [G20] usa una ASTM D638 tipo IV con el espesor de 2 mm del artículo.
  - [H21] usa una barra de 80 × 10 × 4 mm con una luz de 64 mm.
- **Laminado:** con CuraEngine y el perfil de la versión de Cura que usó cada artículo, sacado del repositorio de Cura:
  - **4.8 (Ultimaker):**
    - capa de 0,15 mm;
    - línea de 0,35 mm, pared interior de 0,30 y relleno de 0,42–0,45 mm;
    - pared de 3 líneas en PLA y de 4 en Tough PLA (los 1,23 mm que declara [P21a]);
    - pieles de 1,0 o 1,2 mm;
    - flujo de piel del 95 %.
  - **4.0 (Ender-3):**
    - línea de 0,4 mm;
    - pared de 1,2 mm, que declara [G20];
    - pieles de 0,6 mm y flujo del 100 %.

  `initial_bottom_layers` se fija a mano, porque CuraEngine en línea de comandos no lo recalcula y deja 6 capas de base (§5).
- **E:** tensión nominal entre la deformación media en la base del extensómetro (50 mm en ISO, 25 mm en ASTM IV).
  - **Rm** es la tensión nominal multiplicada por el FoS de la pieza, que es el primer fallo local en un análisis lineal.
  - **Flexión:** se fija la zona bajo el punzón y se carga en los apoyos, que es el mismo problema estático. Si se fijan los apoyos, coartan el giro y la barra sale el doble de rígida.
- **Material:** `MATERIALES/pla.json`, el mismo en todos los casos. Las resistencias son de Li et al. (2024) y los cortantes de [G20].
- **Malla:** de 49 000 a 142 000 tetraedros cuadráticos, con h = 0,39 mm.
  - Con una malla 1,5 veces más gruesa, el desplazamiento cambia un 3,5 % y el FoS un 6,5 %.
  - El equilibrio se cumple al 0,0 %.

## 1. Tracción frente al relleno

![Tracción](literatura.png)

| Probeta | E medido | E LAMINAX | E/E100 medido → LAMINAX | Rm medida | Rm LAMINAX | Rm/Rm100 medido → LAMINAX |
|---|---|---|---|---|---|---|
| [P21a] 100 % | 2,50 GPa | 2,47 | 1 | 49,5 MPa | 32,4 | 1 |
| [P21a] 80 % | 2,20 | 2,34 | 0,88 → 0,95 (+8 %) | 41,6 | 24,9 | 0,84 → 0,77 (−9 %) |
| [P21a] 60 % | 2,10 | 2,17 | 0,84 → 0,88 (+4 %) | 38,9 | 22,0 | 0,79 → 0,68 (−14 %) |
| [P21a] 20 % | 1,90 | 1,98 | 0,76 → 0,80 (+5 %) | 35,4 | 21,6 | 0,72 → 0,67 (−7 %) |
| [G20] 100 % | 2,75 | 2,67 | 1 | 38,0 | 43,6 | 1 |
| [G20] 75 % | 2,50 | 2,36 | 0,91 → 0,88 (−3 %) | 36,0 | 37,0 | 0,95 → 0,85 (−10 %) |
| [G20] 50 % | 2,15 | 2,14 | 0,78 → 0,80 (+2 %) | 30,0 | 35,4 | 0,79 → 0,81 (+3 %) |
| [G20] 25 % | 2,05 | 2,10 | 0,75 → 0,79 (+6 %) | 29,0 | 34,7 | 0,76 → 0,80 (+4 %) |

**Rigidez:** sale bien en las dos series, incluso en valor absoluto (±6 %), con dos filamentos, dos
impresoras y dos probetas distintas. En [G20] el módulo se midió con DIC, sin la incertidumbre del
extensómetro.

**Resistencia:** en relativo, la caída con el relleno sale bien (−14 % a +4 %). En absoluto, no: con el
mismo PLA de referencia el modelo da el 57–65 % de lo medido en Sarajevo y el 103–120 % en Newcastle.

Los dos laboratorios no se parecen entre sí. El PLA macizo de Newcastle rompe a 38 MPa y el Tough PLA de
Sarajevo a 49,5. Un modelo con un único material no puede acertar en los dos; la diferencia está en el
filamento y en la impresora.

## 2. Patrones

| Probeta | E medido | E LAMINAX | Rm medida | Rm LAMINAX |
|---|---|---|---|---|
| [P21b] Triangles 60 % | 2,2 GPa | 2,03 | 39,9 MPa | 19,2 |
| [P21b] Grid 60 % | 2,3 | 1,90 | 45,5 | 22,9 |
| [P21b] Cubic 60 % | 2,2 | 2,05 | 39,5 | 21,2 |
| [G20] Gyroid 50 % | 2,20 ± 0,05 | 2,27 | 30 ± 1 | 28,6 |
| [G20] Triangles 50 % | 2,15 ± 0,05 | 2,27 | 31 ± 1 | 30,7 |

- En [G20] aciertan la rigidez (+3 % y +6 %) y la resistencia (−5 % y −1 %).
- En [P21b], Grid sale un 7 % menos rígido que Triangles y el ensayo da un 5 % más. El ensayo da E con un solo decimal, así que no permite saber más.
- El orden de resistencia sale bien: Grid es el más resistente.

## 3. Flexión

### 3.1 Rigidez con el relleno de 0 a 100 % ([P19])

[P19] es el ensayo adecuado para esto: declara las pieles (2 capas abajo y 3 arriba, de 0,2125 mm),
barre el relleno de 0 a 100 % y mide la rigidez EI con la pendiente de los primeros 0,4 mm de flecha.
No declara el número de paredes: se suponen 2. Con esa hipótesis la masa que lee LAMINAX queda a un
1–3 % de la medida en las tres vigas de las que el artículo da el peso.

El modelo anterior acertaba con relleno del 50 % o más y sobrestimaba la rigidez por debajo, tanto
más cuanto mayor era el hueco entre líneas de relleno: +9 % al 30 %, +17 % al 10 %, +57 % sin
relleno. La teoría de vigas del propio artículo falla igual. La causa es la **piel impresa en
puente**: la primera capa de la piel superior se deposita en el aire entre las líneas de relleno. Los
cordones no se aplastan contra nada, quedan sin soldar con sus vecinos y, en una piel a ±45°, la
rigidez a lo largo de la pieza depende de esa unión. Lo apoya que la viga sale un 5–10 % más rígida
boca abajo que boca arriba, cosa que un defecto simétrico no explica.

Ahora el lector detecta en el G-code, capa a capa, qué cordones de piel no tienen material debajo
(`material._perdida_por_puentes`), con la media luz *a* del hueco que salvan:

- la primera capa en puente pierde de 0 (*a* ≤ 0,6 mm) a todo (*a* ≥ 1,3 mm);
- cada capa de encima hereda la pérdida de la de abajo multiplicada por *a* / 23 mm;
- una línea de relleno suelta no salva al cordón que la cruza; una pared o una zona maciza, sí.

Los tres números se ajustaron con las vigas finas, comparando la rigidez relativa a la viga al
100 %. Después se corrigió el reparto de capas de altura distinta (§5, punto 9), que subió un 4 % la
viga maciza; la ley no se ha vuelto a ajustar.

La comparación buena es en absoluto y con el módulo de ese filamento. El fabricante da 3283 MPa a
flexión para PolyLite PLA, un dato independiente del ensayo. `MATERIALES/pla_polylite.json` es
`pla.json` con los módulos escalados para que la viga maciza dé ese valor
(`flexion_porter.py --mat MATERIALES/pla_polylite.json`; al ser un cálculo lineal, EI escala igual).

EI en kN·mm². «Antes» es el modelo sin la ley de puentes, con el mismo módulo:

| Viga | Relleno | Hueco | Medido | Antes | Ahora | Error |
|---|---|---|---|---|---|---|
| Fina (ajuste) | 0 % | 24 mm | 63,0 | 102 | 64,5 | +2 % |
| | 5 % | 20 mm | 78,0 | 103 | 75,5 | −3 % |
| | 10 % | 10 mm | 85,0 | 102 | 81,6 | −4 % |
| | 15 % | 6,7 mm | 87,0 | 103 | 84,5 | −3 % |
| | 20 % | 5 mm | 90,1 | 103 | 85,9 | −5 % |
| | 30 % | 3,3 mm | 91,0 | 102 | 90,7 | 0 % |
| | 50 % | 2 mm | 99,0 | 103 | 99,1 | 0 % |
| | 70 % | 1,4 mm | 102,0 | 106 | 102,6 | +1 % |
| | 100 % | — | 111,9 | 115 | 115,2 | +3 % |
| Gruesa (comprobación) | 0 % | 24 mm | 157 | 255 | 161 | +3 % |
| | 5 % | 20 mm | 198 | 285 | 206 | +4 % |
| | 10 % | 10 mm | 217 | 290 | 225 | +4 % |
| | 15 % | 6,7 mm | 224 | 289 | 232 | +4 % |
| | 20 % | 5 mm | 226 | 291 | 236 | +4 % |
| | 30 % | 3,3 mm | 238 | 296 | 252 | +6 % |

Las 15 vigas quedan entre −5 % y +6 %. Las gruesas no entraron en el ajuste y su error apenas depende
del relleno (+3 a +6 %); antes iba de +24 % a +62 %. Con `pla.json` sin escalar, todas salen entre un
9 % y un 18 % bajas: es la ficha de material, no el modelo. La columna «Antes» se calculó antes de
corregir el reparto de capas; con esa corrección subiría unos puntos más.

Límites de esta ley:
- Está ajustada con un solo artículo, una impresora, pieles a ±45° y capas de 0,21 mm.
- Rebaja toda la rigidez de la capa. Con cordones alineados con la carga, un puente tenso
  conservaría parte de su rigidez longitudinal y la ley sería pesimista.
- No distingue tracción de compresión (la viga real es más rígida con la piel mala a tracción).
- Solo corrige la rigidez. La resistencia de la piel en puente no se ha tocado.
- La piel que apoya en soportes de impresión no cuenta como puente, pero tampoco se rebaja por el
  mal acabado de esa cara.
- En un voladizo sin soportes la pérdida se mide con la distancia al apoyo y se atenúa capa a capa
  (tope 0,6 por capa); no hay ensayos de voladizos que lo respalden.

### 3.2 Barras ISO 178 ([H21])

![Flexión](flexion.png)

Aquí la piel tiene 7 capas y perder una pesa poco: el modelo sigue cayendo menos que el ensayo al
quitar relleno (rigidez relativa entre +5 % y +31 % por encima de la medida; antes, hasta +33 %).

El dato no permite ir más lejos. [H21] no declara las pieles, las paredes ni la orientación de
impresión (solo «perfil Normal 0,15 mm»), y da un módulo de flexión de 5,54 GPa para PLA macizo, que
es imposible (el PLA inyectado ronda 3,5 GPa). Sus curvas (figura 8) muestran además que la barra
plastifica mucho antes del máximo y no rompe: su «resistencia a flexión» es una carga de
plastificación, que un cálculo lineal de primer fallo no puede dar. En absoluto, la del modelo está
entre el 65 % y el 92 % de la medida.

## 4. Lo que esto permite decir

- **Rigidez:** «LAMINAX predice la rigidez de piezas de PLA impresas a partir del G-code con un ±8 %,
  validado frente a ensayos de dos laboratorios (Sarajevo, Newcastle), dos impresoras y tres
  geometrías». En flexión, la rigidez de las 15 vigas de [P19] sale entre −5 % y +6 % con el módulo del fabricante.
- **Resistencia:** «La predicción de resistencia depende del dato del material. Con datos de
  literatura, entre el 48 % y el 120 % de lo medido; con el material calibrado, pendiente de ensayo
  propio».
- **Lo que no se puede decir:** «validado» sin más, ni ninguna precisión en resistencia.

## 5. Fallos del motor encontrados y corregidos

Todos tienen una causa física comprobada y su arreglo no depende de los datos de ningún ensayo.

1. **Pieles alternas leídas como 0°.** El lector promediaba la dirección del cordón en celdas de
   ~1 mm. Con cordones a +45 y −45 capa a capa, el promedio de doble ángulo se anula y salía 0°: toda la
   piel a lo largo de X, su dirección más resistente. Ahora pared y piel son un laminado de dos capas:
   la rigidez es la media de las dos y el fallo se comprueba en cada una. Lo cubre T15.
2. **Pieza boca abajo y desplazada en altura.** El alineador STL/G-code encaja la superficie del STL con
   el eje de los cordones. La primera capa está a 0,2 mm aunque el material empiece en la cama, y en
   piezas simétricas elegía cualquier orientación, incluso volteada. En una barra de 4 mm la capa
   inferior salía con un 76 % de material o con un 97 %, según el laminado, y la rigidez a flexión no
   crecía con el relleno. Ahora la pieza se apoya en la cama y, entre orientaciones equivalentes, se
   queda la del STL.
3. **`laminar.py`: base de 6 capas en vez de 4.** `initial_bottom_layers` es un ajuste calculado que
   CuraEngine en línea de comandos deja en su valor por defecto. Afectaba a todas las piezas que lamina
   LAMINAX cuando solo se tiene el STL.
4. **Cortantes estimados.** `pla.json` tenía S_XY = 28 MPa y S_XZ, S_YZ = 21–23 MPa, estimados como
   fracciones de X_T. Ahora son los medidos con Iosipescu por [G20]: 35 MPa en el plano de capa y 18 MPa
   entre capas.
5. **Referencia de macizo.** Los datos del material vienen de probetas impresas al 100 %. Ahora lo que el
   lector ve en las zonas macizas de cada G-code equivale a ese material, en lugar de descontar la
   porosidad dos veces.
6. **Densidad del relleno en núcleos delgados.** La fase de relleno se medía con la ventana de tres capas
   de la piel, y la piel invadía las capas de relleno vecinas. Ahora se mide capa a capa en Z.

7. **Piel impresa en puente.** El lector contaba como buena toda la piel. La primera capa sobre
   relleno ralo se imprime en el aire y casi no trabaja (§3.1). Lo cubre T18.
8. **Diámetro de filamento no declarado.** Cura no lo escribe en el G-code y el lector suponía 1,75 mm:
   con filamento de 2,85 mm leía el 38 % del material sin avisar. Ahora lo deduce de lo llena que sale
   la piel y, si no puede, avisa. `laminar.py` lo anota en los G-code que genera. Lo cubre T18.

9. **Capas de altura distinta.** El lector metía cada capa entera en una rebanada de la rejilla con la
   altura media. Con capa adaptativa (0,10–0,30 mm) o primera capa más alta, unas rebanadas se
   desbordaban y otras quedaban vacías: una esfera maciza se leía con bandas al 80 %. Ahora cada capa
   se reparte entre las rebanadas que ocupa según su altura real. Lo cubre T13.
10. **Memoria.** La prueba T7 mallaba fino alrededor de toda la placa y su factorización pasaba de
   10 GB. En piezas huecas (plástico junto a huecos un millón de veces más blandos) el multigrid fallaba
   y el de reserva (BoomerAMG) pasaba de 8 GB sin converger: ahora se reintenta antes con GAMG y
   suavizador SOR, que converge con 2,7 GB.

**Sigue abierto:** el relleno al 100 % de Cura (zigzag con un 95 % de flujo y sin solape con las
paredes) se lee al 90 % y se trata con la ley de relleno a esa densidad. Esa ley está interpolada entre
el 70 % calculado y el macizo, así que entre el 70 % y el 100 % la precisión es menor.

## 6. Qué falta para dar cargas de rotura

1. **Calibrar el material de cada usuario.** Con 3–5 probetas de tracción de su filamento y su impresora
   bastan para fijar X_T y la resistencia entre capas (`calibrar.py`). Es lo que se hace con cualquier
   material de ingeniería.
2. **Mientras tanto, un admisible del lado seguro.** Con datos de literatura, el modelo da hasta un 20 %
   de más (Newcastle). Un factor de 0,8 sobre las resistencias de `pla.json` dejaría todos los casos del
   lado seguro. Es una decisión de diseño que falta tomar, no un ajuste.
3. **Fallo no lineal.** El FoS es el primer fallo local de un análisis lineal. La probeta real plastifica
   antes de romper (PLA al 2–6 % de deformación), y eso explica parte de que el modelo quede corto en
   Sarajevo y a flexión.
4. **Flexión:** la rigidez cuadra con [P19]. La resistencia a flexión necesita el punto 3 y un ensayo
   propio (diciembre).

## Límites

- La rigidez y la resistencia se miden en tracción y flexión de probetas. No hay ensayos de piezas
  reales con concentraciones de tensión.
- [P21] y [H21] no dan desviaciones típicas ni dicen cómo midieron E. [G20] sí (±0,05 GPa, DIC).
- Las resistencias de [H21] están leídas de las etiquetas de sus figuras.
- Descartados:
  - Sanchaniya et al. (2025): no tiene probeta maciza de referencia y la pared está mal definida.
  - Pandžić et al. (2019): solo Rm, sin macizo, y no monótona con la densidad.
  - Liber-Kneć et al. (2025): usa un patrón que LAMINAX no calcula.

## Reproducir

```bash
cd Motor
python validacion/literatura.py   # 13 casos de tracción, unos 8 min
python validacion/flexion.py      # 13 casos de flexión, unos 5 min
python validacion/flexion_porter.py   # 15 vigas de [P19], unos 14 min
```
