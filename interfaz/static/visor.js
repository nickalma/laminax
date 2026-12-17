/* visor.js — Malla y resultados de LAMINAX en 3D (formato de exportar_web.py).
   Colorea por cualquier campo con el mapa de color en el shader (cambiar rango o paleta no
   reconstruye nada), corta por un plano enseñando el interior, filtra por umbral y responde a la
   sonda con los valores del elemento pinchado. */
import * as THREE from "three";

const PALETAS = {
  laminax: ["#3b4cc0", "#6f92f3", "#aac7fd", "#dddcdc", "#f7b89c", "#e7745b", "#b40426"],
  turbo: ["#30123b", "#4145ab", "#4675ed", "#39a2fc", "#1bcfd4", "#24eca6", "#61fc6c", "#a4fc3b", "#d1e834", "#f3c63a", "#fe9b2d", "#f36315", "#d93806", "#b11901", "#7a0403"],
  jet: ["#00007f", "#0000ff", "#007fff", "#00ffff", "#7fff7f", "#ffff00", "#ff7f00", "#ff0000", "#7f0000"],
  arcoiris: ["#0000ff", "#00ffff", "#00ff00", "#ffff00", "#ff0000"],
  viridis: ["#440154", "#3b528b", "#21918c", "#5ec962", "#fde725"],
  inferno: ["#000004", "#1b0c41", "#4a0c6b", "#781c6d", "#a52c60", "#cf4446", "#ed6925", "#fb9b06", "#f7d13d", "#fcffa4"],
  grises: ["#111111", "#f2f2f2"],
};
const BANDAS_OBJ = { mal: "#e24b4a", aviso: "#ef9f27", ok: "#97c459" };
const CATEGORIAS = ["#888780", "#378add", "#ef9f27", "#d3d1c7", "#d4537e", "#1d9e75"];
const CARAS_TET = [[1, 2, 3], [0, 3, 2], [0, 1, 3], [0, 2, 1]];
const ARISTAS_TET = [[0, 1], [0, 2], [0, 3], [1, 2], [1, 3], [2, 3]];

// Nombres visibles por id: los ficheros viejos de la caché los traen en castellano.
const NOMBRES = {
  fos: ["FoS (worst)", "Failure"], fos_paredes: ["FoS walls and skins", "Failure"], fos_relleno: ["FoS infill", "Failure"],
  tsai_wu: ["Tsai-Wu index", "Failure"], u: ["Displacement", "Displacement"], vm: ["Von Mises in the material", "Stress"],
  s1: ["Max principal σ1", "Element mean stress"], s3: ["Min principal σ3", "Element mean stress"],
  sxx: ["σxx", "Element mean stress"], syy: ["σyy", "Element mean stress"], szz: ["σzz", "Element mean stress"],
  sxy: ["τxy", "Element mean stress"], sxz: ["τxz", "Element mean stress"], syz: ["τyz", "Element mean stress"],
  fase: ["Dominant phase", "Material read"], vf_pared: ["Wall fraction", "Material read"], vf_piel: ["Skin fraction", "Material read"],
  vf_relleno: ["Infill fraction", "Material read"], material_total: ["Deposited material", "Material read"],
  theta: ["Bead direction", "Material read"], calidad: ["Element quality", "Mesh"],
};
function traducir(c) {
  const t = NOMBRES[c.id];
  if (t) [c.nombre, c.grupo] = t;
  if (c.id === "fase") c.categorias = ["Wall", "Skin", "Infill", "Void"];
}
function hexRgb(h) { const n = parseInt(h.slice(1), 16); return [(n >> 16) & 255, (n >> 8) & 255, n & 255]; }
function paleta(nombre, t) {
  const p = PALETAS[nombre] || PALETAS.laminax, x = Math.min(Math.max(t, 0), 1) * (p.length - 1);
  const i = Math.min(Math.floor(x), p.length - 2), f = x - i, a = hexRgb(p[i]), b = hexRgb(p[i + 1]);
  return a.map((v, k) => v + (b[k] - v) * f);
}

const VERT = `attribute float valor; varying float vValor; varying vec3 vPos;
void main(){ vValor = valor; vec4 mv = modelViewMatrix * vec4(position, 1.0); vPos = mv.xyz; gl_Position = projectionMatrix * mv; }`;
const FRAG = `uniform sampler2D mapa; uniform float vmin; uniform float vmax; uniform int logEscala; uniform int fueraGris;
uniform float opacidad; uniform vec3 colorFijo; uniform int fijo; varying float vValor; varying vec3 vPos;
void main(){
  vec3 n = normalize(cross(dFdx(vPos), dFdy(vPos)));
  // Luz de cámara más una luz de relleno arriba a la izquierda, con un brillo especular suave.
  vec3 l2 = normalize(vec3(-0.45, 0.55, 0.7));
  float dif = abs(n.z), rel = max(dot(n, l2), 0.0) * 0.5 + max(dot(-n, l2), 0.0) * 0.15;
  float esp = pow(dif, 40.0) * 0.12;
  float luz = 0.30 + 0.58 * dif + 0.22 * rel;
  vec3 c;
  if (fijo == 1) c = colorFijo;
  else {
    float a = vmin, b = vmax, v = vValor;
    if (logEscala == 1) { a = log(max(a, 1e-6)); b = log(max(b, 1e-6)); v = log(max(v, 1e-6)); }
    float t = (v - a) / max(b - a, 1e-12);
    if ((t < -1e-4 || t > 1.0001) && fueraGris == 1) c = vec3(0.6);
    else c = texture2D(mapa, vec2(clamp(t, 0.0, 1.0), 0.5)).rgb;
  }
  gl_FragColor = vec4(c * luz + esp, opacidad);
}`;

export class Visor {
  constructor(escena, dibuja) {
    this.escena = escena;
    this.dibuja = dibuja;
    this.grupo = new THREE.Group();
    this.grupo.visible = false;
    escena.add(this.grupo);
    this.cab = null;
    this.texData = new Uint8Array(1024 * 4);
    this.tex = new THREE.DataTexture(this.texData, 1024, 1, THREE.RGBAFormat);
    this.tex.magFilter = this.tex.minFilter = THREE.NearestFilter;
    const uni = (op, fijo) => ({ mapa: { value: this.tex }, vmin: { value: 0 }, vmax: { value: 1 }, logEscala: { value: 0 },
      fueraGris: { value: 1 }, opacidad: { value: op }, fijo: { value: fijo }, colorFijo: { value: new THREE.Color(0.62, 0.64, 0.64) } });
    this.material = new THREE.ShaderMaterial({ vertexShader: VERT, fragmentShader: FRAG, uniforms: uni(1, 0), side: THREE.DoubleSide,
      polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 });
    this.matFantasma = new THREE.ShaderMaterial({ vertexShader: VERT, fragmentShader: FRAG, uniforms: uni(0.13, 1), side: THREE.DoubleSide,
      transparent: true, depthWrite: false });
    this.malla = new THREE.Mesh(new THREE.BufferGeometry(), this.material);
    this.fantasma = new THREE.Mesh(new THREE.BufferGeometry(), this.matFantasma);
    this.aristas = new THREE.LineSegments(new THREE.BufferGeometry(), new THREE.LineBasicMaterial({ color: 0x24302f, transparent: true, opacity: 0.35 }));
    this.marca = new THREE.Mesh(new THREE.SphereGeometry(1, 20, 14), new THREE.MeshBasicMaterial({ color: 0xa32d2d, depthTest: false, transparent: true, opacity: 0.85 }));
    this.marca.renderOrder = 10;
    this.marca.visible = false;
    this.grupo.add(this.malla, this.fantasma, this.aristas, this.marca);
    this.opc = { campo: null, comp: "mag", rango: "auto", min: 0, max: 1, escala: "continua", bandas: 10, paleta: "laminax",
      log: false, fueraGris: true, deformada: 0, verAristas: false, cortes: { x: { pos: 1, inv: false }, y: { pos: 1, inv: false }, z: { pos: 1, inv: false } },
      umbral: { activo: false, modo: "bajo", valor: 1 }, objetivo: 2 };
  }

  async cargar(url) {
    const buf = await (await fetch(url, { cache: "no-store" })).arrayBuffer();
    const dv = new DataView(buf);
    if (String.fromCharCode(dv.getUint8(0), dv.getUint8(1), dv.getUint8(2), dv.getUint8(3)) !== "LMXW") throw new Error("Not a LAMINAX viewer file.");
    const n = dv.getUint32(4, true);
    const cab = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 8, n)));
    const b = {};
    for (const x of cab.bloques) b[x.nombre] = x.tipo === "f32" ? new Float32Array(buf, x.offset, x.n) : new Uint32Array(buf, x.offset, x.n);
    for (const c of cab.campos) traducir(c);   // ficheros de antes de traducir la interfaz
    this.cab = cab;
    this.P = b.puntos; this.T = b.tets; this.caraTet = b.cara_tet; this.datos = {};
    for (const c of cab.campos) this.datos[c.id] = b[`campo:${c.id}`];
    this.U = this.datos.u || null;
    this.vecinos = new Int32Array(b.vecinos.buffer, b.vecinos.byteOffset, b.vecinos.length);   // 0xFFFFFFFF -> -1
    this._derivado = {};
    this.caja = new THREE.Box3().setFromArray(this.P);
    this.radio = this.caja.getSize(new THREE.Vector3()).length() / 2;
    this.marca.scale.setScalar(this.radio * 0.025);
    if (!this.opc.campo || !this.datos[this.opc.campo]) this.opc.campo = cab.campos[0].id;
    this.construir();
    return cab;
  }

  campos() { return this.cab ? this.cab.campos : []; }
  info(id) { return this.cab.campos.find((c) => c.id === id); }

  /* Valores del campo elegido: uno por elemento o uno por punto. */
  valores(id = this.opc.campo, comp = this.opc.comp) {
    const c = this.info(id), d = this.datos[id];
    if (c.comp === 1) return d;
    const k = `${id}:${comp}`;
    if (!this._derivado[k]) {
      const n = d.length / 3, r = new Float32Array(n);
      for (let i = 0; i < n; i++) r[i] = comp === "mag" ? Math.hypot(d[3 * i], d[3 * i + 1], d[3 * i + 2]) : d[3 * i + comp];
      this._derivado[k] = r;
    }
    return this._derivado[k];
  }
  rangoDatos(id = this.opc.campo, comp = this.opc.comp) {
    const v = this.valores(id, comp);
    let a = Infinity, b = -Infinity;
    for (let i = 0; i < v.length; i++) { if (v[i] < a) a = v[i]; if (v[i] > b) b = v[i]; }
    return [a, b];
  }
  esFoS(id = this.opc.campo) { return id === "fos" || id === "fos_paredes" || id === "fos_relleno"; }

  poner(cambios) {
    const geom = ["campo", "comp", "deformada", "cortes", "umbral", "verAristas"].some((k) => k in cambios);
    Object.assign(this.opc, cambios);
    if (geom) this.construir(); else this._colores();
  }

  /* Rango efectivo [min, max] según el modo elegido. */
  rango() {
    const o = this.opc, c = this.info(o.campo);
    if (c.categorias) return [-0.5, c.categorias.length - 0.5];
    if (o.rango === "manual") return [o.min, o.max];
    let [a, b] = o.rango === "visible" && this.visibles ? this.visibles : this.rangoDatos();
    if (this.esFoS() && o.rango !== "visible") b = Math.min(b, Math.max(3 * o.objetivo, a + 1));
    if (b - a < 1e-9) b = a + 1;
    return [a, b];
  }

  modoEscala() {
    const c = this.info(this.opc.campo);
    if (c.categorias) return "categorias";
    return this.opc.escala === "objetivo" && !this.esFoS() ? "continua" : this.opc.escala;
  }

  /* Textura del mapa de color, muestreada por valor para que las bandas de objetivo caigan donde tocan. */
  _colores() {
    if (!this.cab) return;
    const o = this.opc, [a, b] = this.rango(), modo = this.modoEscala(), c = this.info(o.campo);
    const log = o.log && a > 0 && modo !== "categorias";
    const inv = (t) => (log ? Math.exp(Math.log(a) + t * (Math.log(b) - Math.log(a))) : a + t * (b - a));
    for (let i = 0; i < 1024; i++) {
      const t = (i + 0.5) / 1024, v = inv(t);
      let rgb;
      if (modo === "categorias") rgb = hexRgb(CATEGORIAS[Math.min(Math.floor(t * c.categorias.length), CATEGORIAS.length - 1)]);
      else if (modo === "objetivo") rgb = hexRgb(v < 1 ? BANDAS_OBJ.mal : v < o.objetivo ? BANDAS_OBJ.aviso : BANDAS_OBJ.ok);
      else if (modo === "bandas") rgb = paleta(o.paleta, (Math.min(Math.floor(t * o.bandas), o.bandas - 1) + 0.5) / o.bandas);
      else rgb = paleta(o.paleta, t);
      this.texData.set([...rgb, 255], 4 * i);
    }
    this.tex.needsUpdate = true;
    const u = this.material.uniforms;
    u.vmin.value = a; u.vmax.value = b; u.logEscala.value = log ? 1 : 0;
    u.fueraGris.value = o.fueraGris && modo !== "categorias" && modo !== "objetivo" ? 1 : 0;
    this.dibuja();
  }

  /* Leyenda lista para pintar: barra continua, bandas o categorías. */
  leyenda() {
    if (!this.cab) return null;
    const o = this.opc, c = this.info(o.campo), modo = this.modoEscala(), [a, b] = this.rango();
    const nombre = c.comp === 3 ? `${c.nombre} ${o.comp === "mag" ? "(magnitude)" : "XYZ"[o.comp]}` : c.nombre;
    const titulo = c.unidad ? `${nombre} (${c.unidad})` : nombre;
    if (modo === "categorias") return { titulo, items: c.categorias.map((t, i) => [CATEGORIAS[i], t]) };
    if (modo === "objetivo") {
      const f = (x) => x.toLocaleString("en-US", { maximumFractionDigits: 2 });
      return { titulo, items: [[BANDAS_OBJ.mal, "< 1: breaks"], [BANDAS_OBJ.aviso, `1 – ${f(o.objetivo)}: below target`], [BANDAS_OBJ.ok, `≥ ${f(o.objetivo)}: meets target`]] };
    }
    const log = o.log && a > 0;
    const stops = [];
    for (let i = 0; i <= 32; i++) { const t = i / 32; const tt = modo === "bandas" ? (Math.min(Math.floor(t * o.bandas), o.bandas - 1) + 0.5) / o.bandas : t; stops.push(`rgb(${paleta(o.paleta, tt).map(Math.round).join(",")}) ${(t * 100).toFixed(1)}%`); }
    const marcas = [0, 0.25, 0.5, 0.75, 1].map((t) => (log ? Math.exp(Math.log(a) + t * (Math.log(b) - Math.log(a))) : a + t * (b - a)));
    return { titulo, gradiente: `linear-gradient(to top, ${stops.join(",")})`, marcas };
  }

  /* Valor del campo en un elemento (en los campos por punto, la media de sus vértices). */
  _valorTet(v, porPunto, t) {
    if (!porPunto) return v[t];
    const T = this.T;
    return (v[T[4 * t]] + v[T[4 * t + 1]] + v[T[4 * t + 2]] + v[T[4 * t + 3]]) / 4;
  }

  construir() {
    if (!this.cab) return;
    const o = this.opc, P = this.P, T = this.T, U = this.U, M = T.length / 4, N = P.length / 3;
    const info = this.info(o.campo), porPunto = info.donde === "punto", val = this.valores();
    const k = U ? o.deformada : 0;
    const X = new Float32Array(3 * N);
    for (let i = 0; i < 3 * N; i++) X[i] = P[i] + (U ? k * U[i] : 0);
    // Elementos activos (umbral) y planos de sección: cada eje deja la parte por debajo de su
    // posición (o por encima si se invierte). Se decide con la pieza sin deformar.
    const activo = new Uint8Array(M).fill(1);
    if (o.umbral.activo) for (let t = 0; t < M; t++) { const v = this._valorTet(val, porPunto, t); activo[t] = o.umbral.modo === "bajo" ? v < o.umbral.valor : v > o.umbral.valor; }
    const planos = [];
    ["x", "y", "z"].forEach((eje, e) => {
      const c = o.cortes[eje], lo = this.caja.min.getComponent(e), hi = this.caja.max.getComponent(e);
      if (c.inv ? c.pos > 0.001 : c.pos < 0.999) planos.push({ e, d: lo + c.pos * (hi - lo), s: c.inv ? -1 : 1 });
    });
    const lado = (q, pl) => pl.s * (q.u[pl.e] - pl.d);
    const pos = [], vals = [], triTet = [];
    const vtx = (i) => ({ x: [X[3 * i], X[3 * i + 1], X[3 * i + 2]], u: [P[3 * i], P[3 * i + 1], P[3 * i + 2]], v: porPunto ? val[i] : 0 });
    const mezcla = (a, b, f) => ({ x: a.x.map((x, k) => x + f * (b.x[k] - x)), u: a.u.map((x, k) => x + f * (b.u[k] - x)), v: a.v + f * (b.v - a.v) });
    const recorta = (poli, pl) => {
      const r = [];
      for (let j = 0; j < poli.length; j++) {
        const a = poli[j], b = poli[(j + 1) % poli.length], sa = lado(a, pl), sb = lado(b, pl);
        if (sa <= 0) r.push(a);
        if ((sa <= 0) !== (sb <= 0)) r.push(mezcla(a, b, sa / (sa - sb)));
      }
      return r;
    };
    const recortaTodos = (poli, excepto) => {
      for (const pl of planos) { if (pl === excepto) continue; poli = recorta(poli, pl); if (poli.length < 3) return null; }
      return poli;
    };
    const emite = (poli, t) => {
      for (let j = 1; j + 1 < poli.length; j++) {
        for (const q of [poli[0], poli[j], poli[j + 1]]) { pos.push(q.x[0], q.x[1], q.x[2]); vals.push(porPunto ? q.v : val[t]); }
        triTet.push(t);
      }
    };
    for (let t = 0; t < M; t++) {
      if (!activo[t]) continue;
      const vs = [0, 1, 2, 3].map((j) => vtx(T[4 * t + j]));
      let fuera = false;
      const cruza = [];
      for (const pl of planos) {
        const n = vs.filter((q) => lado(q, pl) <= 0).length;
        if (n === 0) { fuera = true; break; }
        if (n < 4) cruza.push(pl);
      }
      if (fuera) continue;
      for (let f = 0; f < 4; f++) {
        const nb = this.vecinos[4 * t + f];
        if (nb >= 0 && activo[nb]) continue;
        const tri = CARAS_TET[f].map((j) => vs[j]);
        const p = cruza.length ? recortaTodos(tri) : tri;
        if (p) emite(p, t);
      }
      // Cara de corte: la sección del tetraedro con cada plano que lo atraviesa, recortada por los demás.
      for (const pl of cruza) {
        const sec = [];
        for (const [i, j] of ARISTAS_TET) {
          const si = lado(vs[i], pl), sj = lado(vs[j], pl);
          if ((si <= 0) !== (sj <= 0)) sec.push(mezcla(vs[i], vs[j], si / (si - sj)));
        }
        if (sec.length < 3) continue;
        const [a, b] = [[1, 2], [0, 2], [0, 1]][pl.e];
        const ca = sec.reduce((m, q) => m + q.u[a], 0) / sec.length, cb = sec.reduce((m, q) => m + q.u[b], 0) / sec.length;
        sec.sort((p, q) => Math.atan2(p.u[b] - cb, p.u[a] - ca) - Math.atan2(q.u[b] - cb, q.u[a] - ca));
        const p = recortaTodos(sec, pl);
        if (p) emite(p, t);
      }
    }
    const g = this.malla.geometry;
    g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
    g.setAttribute("valor", new THREE.Float32BufferAttribute(vals, 1));
    g.computeBoundingSphere();
    this.triTet = triTet;
    this.X = X;
    let a = Infinity, b = -Infinity;
    for (const v of vals) { if (v < a) a = v; if (v > b) b = v; }
    this.visibles = vals.length ? [a, b] : null;
    // Con umbral, el resto de la pieza queda como silueta translúcida para no perder la referencia.
    const gf = this.fantasma.geometry, fp = [];
    if (o.umbral.activo) {
      const F = this.caraTetPiel || (this.caraTetPiel = this._piel());
      for (const [t, f] of F) {
        const vs = CARAS_TET[f].map((j) => vtx(T[4 * t + j]));
        if (planos.every((pl) => vs.every((q) => lado(q, pl) <= 0))) for (const q of vs) fp.push(...q.x);
      }
    }
    gf.setAttribute("position", new THREE.Float32BufferAttribute(fp, 3));
    gf.setAttribute("valor", new THREE.Float32BufferAttribute(new Float32Array(fp.length / 3), 1));
    this.fantasma.visible = fp.length > 0;
    const ga = this.aristas.geometry, ap = [];
    if (o.verAristas) for (let i = 0; i < pos.length; i += 9) ap.push(pos[i], pos[i + 1], pos[i + 2], pos[i + 3], pos[i + 4], pos[i + 5], pos[i + 3], pos[i + 4], pos[i + 5], pos[i + 6], pos[i + 7], pos[i + 8], pos[i + 6], pos[i + 7], pos[i + 8], pos[i], pos[i + 1], pos[i + 2]);
    ga.setAttribute("position", new THREE.Float32BufferAttribute(ap, 3));
    this.aristas.visible = o.verAristas;
    this._colores();
  }

  _piel() {
    const r = [];
    for (let t = 0; t < this.T.length / 4; t++) for (let f = 0; f < 4; f++) if (this.vecinos[4 * t + f] < 0) r.push([t, f]);
    return r;
  }

  /* Valores de todos los campos en el punto pinchado. */
  sonda(raycaster) {
    if (!this.grupo.visible || !this.cab) return null;
    const h = raycaster.intersectObject(this.malla, false)[0];
    if (!h) return null;
    const t = this.triTet[h.faceIndex];
    return this.valoresEn(t, h.point);
  }
  valoresEn(t, punto) {
    const filas = [];
    const T = this.T;
    // Desplazamiento interpolado dentro del tetraedro (coordenadas baricéntricas en la deformada).
    let w = [0.25, 0.25, 0.25, 0.25];
    if (punto) {
      const v = [0, 1, 2, 3].map((j) => new THREE.Vector3().fromArray(this.X, 3 * T[4 * t + j]));
      const m = new THREE.Matrix3().set(v[1].x - v[0].x, v[2].x - v[0].x, v[3].x - v[0].x, v[1].y - v[0].y, v[2].y - v[0].y, v[3].y - v[0].y, v[1].z - v[0].z, v[2].z - v[0].z, v[3].z - v[0].z);
      if (Math.abs(m.determinant()) > 1e-18) {
        const l = punto.clone().sub(v[0]).applyMatrix3(m.invert());
        w = [1 - l.x - l.y - l.z, l.x, l.y, l.z].map((x) => Math.min(Math.max(x, 0), 1));
      }
    }
    for (const c of this.cab.campos) {
      const d = this.datos[c.id];
      let v;
      if (c.donde === "celda") v = c.comp === 1 ? d[t] : [0, 1, 2].map((k) => d[3 * t + k]);
      else v = [0, 1, 2].map((k) => w.reduce((s, wi, j) => s + wi * d[3 * T[4 * t + j] + k], 0));
      filas.push({ c, v });
    }
    return { tet: t, punto: punto ? [punto.x, punto.y, punto.z] : null, filas };
  }
  /* Elemento más cercano a un punto (para el punto crítico del reporte). */
  tetCercano(p) {
    const T = this.T, P = this.P;
    let mejor = -1, dmin = Infinity;
    for (let t = 0; t < T.length / 4; t++) {
      let x = 0, y = 0, z = 0;
      for (let j = 0; j < 4; j++) { const i = T[4 * t + j]; x += P[3 * i]; y += P[3 * i + 1]; z += P[3 * i + 2]; }
      const d = (x / 4 - p[0]) ** 2 + (y / 4 - p[1]) ** 2 + (z / 4 - p[2]) ** 2;
      if (d < dmin) { dmin = d; mejor = t; }
    }
    return mejor;
  }
  ponMarca(p) {
    if (!p) { this.marca.visible = false; } else { this.marca.position.set(...p); this.marca.visible = true; }
    this.dibuja();
  }
  visible(si) { this.grupo.visible = si; }
}
