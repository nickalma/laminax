/* app.js — Interfaz local de LAMINAX.
   Cada caso es un proyecto project.laminax.json normal (el de la línea de comandos). Los paneles de
   ajustes se generan del esquema de ajustes.py (/api/schema): árbol tipo FEA Geometry → Print →
   Material → Mesh → Boundary conditions → Solver → Results, con un interruptor «Advanced» como en los
   slicers. Todo lo que ve el usuario va en inglés. */
import * as THREE from "three";
import { OrbitControls } from "/static/vendor/OrbitControls.js";
import { Visor } from "/static/visor.js";

const $ = (s) => document.querySelector(s);
const esc = (t) => String(t ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const LOC = "en-US";
const n1 = (x, d = 1) => Number(x).toLocaleString(LOC, { minimumFractionDigits: d, maximumFractionDigits: d });
const nv = (x, d = 3) => (Math.abs(x) >= 1000 ? Math.round(x).toLocaleString(LOC) : Number(x).toLocaleString(LOC, { maximumSignificantDigits: d }));
const ent = (x) => Number(x).toLocaleString(LOC);
// Iconos de línea (trazos de lucide, licencia ISC), un tamaño y un trazo en toda la interfaz.
const ic = (d, t = 16) => `<svg class="ic" width="${t}" height="${t}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${d}</svg>`;
const IC = {
  restaurar: ic('<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/>', 14),
  girar: ic('<path d="M8 3 4 7l4 4"/><path d="M4 7h16"/><path d="m16 21 4-4-4-4"/><path d="M20 17H4"/>', 14),
  hecho: ic('<path d="M20 6 9 17l-5-5"/>'),
  alerta: ic('<circle cx="12" cy="12" r="10"/><path d="M12 8v4"/><path d="M12 16h.01"/>'),
  subir: ic('<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="m17 8-5-5-5 5"/><path d="M12 3v12"/>'),
};
// Lectura de ingeniería: cifra en mono tabular, unidad atenuada.
const lec = (v, u) => `${v}${u ? `<span class="u">${u}</span>` : ""}`;
const gb = (b) => (b >= 1024 ** 3 ? `${n1(b / 1024 ** 3, 1)} GB` : `${Math.round(b / 1024 ** 2)} MB`);
// Meshing does not depend on supports or loads: only the other errors block it.
const erroresMalla = () => E.errors.filter(e => !String(e.path || "").startsWith("boundary_conditions"));

// Números de un eje: los decimales los marca el ancho del rango, y lo que es ruido frente a él es 0.
function nEje(x, a, b) {
  const ancho = Math.abs(b - a) || Math.abs(x) || 1;
  if (Math.abs(x) < ancho * 1e-6) x = 0;
  const dec = Math.min(4, Math.max(0, 2 - Math.floor(Math.log10(ancho))));
  return Number(x).toLocaleString(LOC, { minimumFractionDigits: 0, maximumFractionDigits: dec, useGrouping: false });
}
const COLOR = { base: [0.72, 0.75, 0.75], supports: [0.22, 0.54, 0.87], loads: [0.89, 0.29, 0.29], previo: [0.92, 0.6, 0.2] };
const SECCIONES = [["geometry", "Geometry"], ["print", "Print"], ["material", "Material"], ["mesh", "Mesh"],
  ["boundary_conditions", "Boundary conditions"], ["solver", "Solver"], ["results", "Results"]];
const EJES = { "+X": [1, 0, 0], "-X": [-1, 0, 0], "+Y": [0, 1, 0], "-Y": [0, -1, 0], "+Z": [0, 0, 1], "-Z": [0, 0, -1] };
const ETQ_UNION = { tensile_limit_MPa: ["Tensile limit", "MPa"], shear_limit_MPa: ["Shear limit", "MPa"], bearing_limit_MPa: ["Bearing limit", "MPa"], shear_limit_N: ["Shear limit", "N"] };
const AYUDA_UNION = {
  ideal: "Perfectly rigid support: the part cannot move there. Stress right next to it is not reliable.",
  adhesive: "Glued joint: rigid support, and the glue line is checked against its tensile and shear limits.",
  bolt: "Bolted joint: rigid support, and the hole is checked for bearing and the bolt for shear.",
};

const E = {
  schema: null, caso: null, project: null, gui: { anguloVecino: 15, anguloSemilla: 45 },
  errors: [], check: null, stl: null, gcode: null, fileErrors: {},
  mesh: { ready: false, meta: null }, job: { running: false, kind: null, step: "", exit_code: null, busy: null }, log: "", logOffset: 0,
  result: null, seccion: "geometry", avanzado: localStorage.getItem("laminax.advanced") === "1",
  activa: null, sonda: null, verCondiciones: true, aviso: "",
};

/* ---------- Escena ---------- */
const G = { tri: 0, normal: null, area: null, vecinos: null, malla: null, duenio: null, previo: null, centro: null };
const lienzo = $("#lienzo");
const render = new THREE.WebGLRenderer({ canvas: lienzo, antialias: true, preserveDrawingBuffer: true });
render.setPixelRatio(Math.min(window.devicePixelRatio, 2));
const escena = new THREE.Scene();
// Fondo de la vista: un solo neutro pizarra, más claro arriba, como la vista de render de ParaView.
escena.background = (() => {
  const c = document.createElement("canvas"); c.width = 2; c.height = 512;
  const g = c.getContext("2d"), d = g.createLinearGradient(0, 0, 0, 512);
  d.addColorStop(0, "#525867"); d.addColorStop(1, "#1e2128");
  g.fillStyle = d; g.fillRect(0, 0, 2, 512);
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; return t;
})();
const camara = new THREE.PerspectiveCamera(35, 1, 0.1, 1e6);
camara.up.set(0, 0, 1);
const control = new OrbitControls(camara, lienzo);
control.enableDamping = false;
escena.add(new THREE.HemisphereLight(0xffffff, 0x8a9496, 1.5));
const luz = new THREE.DirectionalLight(0xffffff, 1.5);
escena.add(luz);
const flechas = new THREE.Group(), guias = new THREE.Group();
escena.add(flechas, guias);
let bordes = null, ejes = null, marcas = null;

/* Triedro de orientación abajo a la izquierda (X rojo, Y amarillo, Z verde), que gira con la cámara. */
const TRIEDRO = 120;
const EJ = (() => {
  const esc = new THREE.Scene(), cam = new THREE.OrthographicCamera(-1.45, 1.45, 1.45, -1.45, 0.1, 10);
  const y = new THREE.Vector3(0, 1, 0);
  for (const [d, col, t] of [[[1, 0, 0], "#e5484d", "X"], [[0, 1, 0], "#e8c547", "Y"], [[0, 0, 1], "#4cc38a", "Z"]]) {
    const v = new THREE.Vector3(...d), q = new THREE.Quaternion().setFromUnitVectors(y, v), m = new THREE.MeshBasicMaterial({ color: col });
    const tubo = new THREE.Mesh(new THREE.CylinderGeometry(0.045, 0.045, 0.8, 12), m);
    tubo.quaternion.copy(q); tubo.position.copy(v.clone().multiplyScalar(0.4));
    const punta = new THREE.Mesh(new THREE.ConeGeometry(0.12, 0.3, 16), m);
    punta.quaternion.copy(q); punta.position.copy(v.clone().multiplyScalar(0.92));
    const c = document.createElement("canvas"); c.width = c.height = 64;
    const g = c.getContext("2d"); g.font = '500 40px "IBM Plex Sans", sans-serif'; g.textAlign = "center"; g.textBaseline = "middle";
    g.fillStyle = col; g.fillText(t, 32, 34);
    const tex = new THREE.CanvasTexture(c); tex.colorSpace = THREE.SRGBColorSpace;
    const et = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, depthTest: false }));
    et.scale.setScalar(0.5); et.position.copy(v.clone().multiplyScalar(1.22));
    esc.add(tubo, punta, et);
  }
  return { esc, cam };
})();
const tam = new THREE.Vector2();

function dibuja() {
  luz.position.copy(camara.position);
  render.render(escena, camara);
  if (!G.malla) return;
  // Triedro en su propia esquina, sin borrar la imagen principal.
  const dir = camara.position.clone().sub(control.target).normalize();
  EJ.cam.position.copy(dir.multiplyScalar(4)); EJ.cam.quaternion.copy(camara.quaternion); EJ.cam.updateMatrixWorld();
  render.getSize(tam);
  render.autoClear = false; render.clearDepth();
  render.setScissorTest(true); render.setScissor(8, 8, TRIEDRO, TRIEDRO); render.setViewport(8, 8, TRIEDRO, TRIEDRO);
  render.render(EJ.esc, EJ.cam);
  render.setScissorTest(false); render.setViewport(0, 0, tam.x, tam.y); render.autoClear = true;
}
function ajusta() {
  const r = $("#vista").getBoundingClientRect();
  render.setSize(r.width, r.height, false);
  camara.aspect = r.width / Math.max(r.height, 1);
  // Con el panel de controles abierto, el centro de la vista se corre a su derecha.
  const c = $("#controles");
  const ancho = c && !c.hidden ? c.getBoundingClientRect().width + 10 : 0;
  if (ancho && r.width > 2 * ancho) camara.setViewOffset(r.width, r.height, -ancho / 2, 0, r.width, r.height);
  else camara.clearViewOffset();
  camara.updateProjectionMatrix();
  dibuja();
}
new ResizeObserver(ajusta).observe($("#vista"));
new ResizeObserver(ajusta).observe($("#controles"));
control.addEventListener("change", dibuja);

// Un visor para la malla y otro para los resultados: cada uno guarda su vista.
const VM = new Visor(escena, dibuja), VR = new Visor(escena, dibuja);
VM.opc.verAristas = true;
VR.opc.escala = "objetivo";
const cargado = { malla: null, resultados: null };

function cargaGeometria(buf) {
  const dv = new DataView(buf);
  const n = dv.getUint32(80, true);
  const pos = new Float32Array(9 * n), nor = new Float32Array(9 * n), col = new Float32Array(9 * n);
  G.tri = n; G.normal = new Float32Array(3 * n); G.area = new Float32Array(n); G.centro = new Float32Array(3 * n);
  const mapa = new Map(), ids = new Int32Array(3 * n);
  const a = new THREE.Vector3(), b = new THREE.Vector3(), c = new THREE.Vector3(), m = new THREE.Vector3();
  for (let i = 0, o = 84; i < n; i++, o += 50) {
    for (let v = 0; v < 3; v++) {
      for (let k = 0; k < 3; k++) pos[9 * i + 3 * v + k] = dv.getFloat32(o + 12 + 12 * v + 4 * k, true);
      const x = 9 * i + 3 * v;
      const clave = `${Math.round(pos[x] * 1e4)},${Math.round(pos[x + 1] * 1e4)},${Math.round(pos[x + 2] * 1e4)}`;
      let id = mapa.get(clave);
      if (id === undefined) { id = mapa.size; mapa.set(clave, id); }
      ids[3 * i + v] = id;
    }
    a.fromArray(pos, 9 * i); b.fromArray(pos, 9 * i + 3); c.fromArray(pos, 9 * i + 6);
    for (let k = 0; k < 3; k++) G.centro[3 * i + k] = (pos[9 * i + k] + pos[9 * i + 3 + k] + pos[9 * i + 6 + k]) / 3;
    m.copy(b).sub(a).cross(c.clone().sub(a));
    G.area[i] = m.length() / 2;
    m.normalize();
    for (let v = 0; v < 3; v++) nor.set([m.x, m.y, m.z], 9 * i + 3 * v);
    G.normal.set([m.x, m.y, m.z], 3 * i);
  }
  // Vecinos por arista
  const aristas = new Map();
  G.vecinos = Array.from({ length: n }, () => []);
  for (let i = 0; i < n; i++) for (let v = 0; v < 3; v++) {
    const p = ids[3 * i + v], q = ids[3 * i + (v + 1) % 3];
    const k = p < q ? p * 4294967296 + q : q * 4294967296 + p;
    const l = aristas.get(k);
    if (l) { for (const j of l) { G.vecinos[i].push(j); G.vecinos[j].push(i); } l.push(i); } else aristas.set(k, [i]);
  }
  // Aristas vivas para distinguir las caras a simple vista
  const lineas = [];
  for (const [k, l] of aristas) {
    if (l.length !== 2) continue;
    const [i, j] = l;
    if (G.normal[3 * i] * G.normal[3 * j] + G.normal[3 * i + 1] * G.normal[3 * j + 1] + G.normal[3 * i + 2] * G.normal[3 * j + 2] > 0.9) continue;
    for (let v = 0; v < 3; v++) {
      const p = ids[3 * i + v], q = ids[3 * i + (v + 1) % 3];
      if ((p < q ? p * 4294967296 + q : q * 4294967296 + p) === k) lineas.push(...pos.slice(9 * i + 3 * v, 9 * i + 3 * v + 3), ...pos.slice(9 * i + 3 * ((v + 1) % 3), 9 * i + 3 * ((v + 1) % 3) + 3));
    }
  }
  quitaGeometria();
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  g.setAttribute("normal", new THREE.BufferAttribute(nor, 3));
  g.setAttribute("color", new THREE.BufferAttribute(col, 3));
  g.computeBoundingSphere();
  g.computeBoundingBox();
  G.malla = new THREE.Mesh(g, new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.75, metalness: 0, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 }));
  escena.add(G.malla);
  const gb_ = new THREE.BufferGeometry();
  gb_.setAttribute("position", new THREE.Float32BufferAttribute(lineas, 3));
  bordes = new THREE.LineSegments(gb_, new THREE.LineBasicMaterial({ color: 0x3c4a4d }));
  escena.add(bordes);
  G.duenio = new Int32Array(n).fill(-1);
  G.previo = null;
  ponVista("iso");
  $("#vacio").hidden = true;
  $("#vista-botones").hidden = false;
  pintaTodo();
}
function quitaGeometria() {
  if (G.malla) { escena.remove(G.malla); G.malla.geometry.dispose(); G.malla = null; }
  if (bordes) { escena.remove(bordes); bordes.geometry.dispose(); bordes = null; }
  if (ejes) { escena.remove(ejes); ejes = null; }
  flechas.clear(); guias.clear();
}

function ponVista(v) {
  if (!G.malla) return;
  const s = G.malla.geometry.boundingSphere;
  const r = $("#vista").getBoundingClientRect(), c = $("#controles");
  const libre = r.width - (c && !c.hidden ? c.getBoundingClientRect().width + 10 : 0);
  const d = 1.15 * s.radius / Math.sin((camara.fov * Math.PI) / 360) / Math.min(1, libre / Math.max(r.height, 1));
  const dir = { iso: [1, -1, 0.8], x: [1, 0, 0], "-x": [-1, 0, 0], y: [0, 1, 0], "-y": [0, -1, 0], z: [0, -0.0001, 1], "-z": [0, -0.0001, -1] }[v];
  control.target.copy(s.center);
  camara.position.copy(s.center).add(new THREE.Vector3(...dir).normalize().multiplyScalar(d));
  camara.near = s.radius / 50; camara.far = s.radius * 20;
  camara.updateProjectionMatrix();
  if (ejes) escena.remove(ejes);
  ejes = new THREE.AxesHelper(s.radius * 0.25);
  ejes.position.copy(G.malla.geometry.boundingBox.min);
  escena.add(ejes);
  control.update();
  dibuja();
}
function miraA(p) {
  const s = G.malla.geometry.boundingSphere;
  const dir = camara.position.clone().sub(control.target).normalize();
  control.target.set(...p);
  camara.position.copy(control.target).add(dir.multiplyScalar(s.radius * 1.2 / Math.sin((camara.fov * Math.PI) / 360) * 0.45));
  control.update();
  dibuja();
}

/* ---------- Proyecto ---------- */
const cc = () => (E.project.boundary_conditions ??= { supports: [], loads: [] });
function condiciones() {
  if (!E.project) return [];
  const b = cc();
  b.supports ??= []; b.loads ??= [];
  return [...b.supports.map((c, i) => ({ c, lista: "supports", i })), ...b.loads.map((c, i) => ({ c, lista: "loads", i }))];
}
const activa = () => (E.activa ? cc()[E.activa.lista]?.[E.activa.i] : null);
const ajuste = (ruta) => E.schema.settings.find((a) => a.path === ruta);
function valor(a) {
  const s = E.project?.[a.section];
  return s && a.key in s ? s[a.key] : a.default;
}
function pon(a, v) {
  (E.project[a.section] ??= {})[a.key] = v;
  cambio(a.section === "mesh" || a.path.startsWith("print.") || a.path.startsWith("geometry."));
}
function restaura(a) {
  if (E.project[a.section]) delete E.project[a.section][a.key];
  cambio(true);
}

/* Triángulos del STL que caen en la región (vista previa; el motor lo decide sobre su malla). */
function trianglesDe(r) {
  if (!G.malla || !r) return [];
  if (r.type === "faces") return (r.triangles || []).filter((t) => t < G.tri);
  const bb = G.malla.geometry.boundingBox, C = G.centro, N = G.normal, out = [];
  const diag = bb.min.distanceTo(bb.max), tol = Math.max(0.3, 0.01 * diag);
  const nd = r.normal ? EJES[String(r.normal).toUpperCase().replace(/\s/g, "")] : null;
  let dentro;
  if (r.type === "box") {
    const lo = r.min || [0, 0, 0], hi = r.max || [0, 0, 0];
    dentro = (i) => [0, 1, 2].every((k) => C[3 * i + k] >= Math.min(lo[k], hi[k]) - 1e-6 && C[3 * i + k] <= Math.max(lo[k], hi[k]) + 1e-6);
  } else if (r.type === "cylinder") {
    const ax = "XYZ".indexOf(String(r.axis || "Z").toUpperCase()), [p, q] = [0, 1, 2].filter((k) => k !== ax), c0 = r.center || [0, 0, 0], R = +r.radius || 0;
    dentro = (i) => { const d = Math.hypot(C[3 * i + p] - c0[p], C[3 * i + q] - c0[q]); return Math.abs(d - R) <= tol; };
  } else if (r.type === "end") {
    const f = r.face || "X_min", k = "XYZ".indexOf(f[0]), plano = f.endsWith("min") ? bb.min.getComponent(k) : bb.max.getComponent(k);
    dentro = (i) => Math.abs(C[3 * i + k] - plano) <= tol;
  } else return [];
  for (let i = 0; i < G.tri; i++) {
    if (!dentro(i)) continue;
    if (nd && N[3 * i] * nd[0] + N[3 * i + 1] * nd[1] + N[3 * i + 2] * nd[2] <= 0.5) continue;
    out.push(i);
  }
  return out;
}
const areaDe = (tris) => tris.reduce((s, t) => s + (G.area[t] || 0), 0);
function normalMedia(tris) {
  const m = [0, 0, 0];
  for (const t of tris) for (let k = 0; k < 3; k++) m[k] += G.normal[3 * t + k] * G.area[t];
  const l = Math.hypot(...m) || 1;
  return m.map((x) => x / l);
}

function colorea(i, c) {
  const a = G.malla.geometry.attributes.color.array;
  for (let v = 0; v < 3; v++) a.set(c, 9 * i + 3 * v);
}
let cacheTris = new Map();
function pintaTodo() {
  if (!G.malla) return;
  for (let i = 0; i < G.tri; i++) colorea(i, COLOR.base);
  G.duenio.fill(-1);
  cacheTris = new Map();
  condiciones().forEach(({ c, lista, i }, k) => {
    const tris = trianglesDe(c.region);
    cacheTris.set(`${lista}:${i}`, tris);
    for (const t of tris) { if (c.region?.type === "faces") G.duenio[t] = k; colorea(t, COLOR[lista]); }
  });
  if (G.previo) for (const t of G.previo) if (G.duenio[t] < 0) colorea(t, COLOR.previo);
  G.malla.geometry.attributes.color.needsUpdate = true;
  pintaFlechas();
  pintaGuias();
  pintaMarcas();
  actualizaEscena();
}
const trisDe = (lista, i) => cacheTris.get(`${lista}:${i}`) || [];
/* Caras de apoyos y cargas encima de los resultados (solo esas caras del STL). */
function pintaMarcas() {
  if (marcas) { escena.remove(marcas); marcas.geometry.dispose(); marcas = null; }
  if (!G.malla) return;
  const pos = G.malla.geometry.attributes.position.array, p = [], c = [];
  for (const { lista, i } of condiciones()) for (const t of trisDe(lista, i)) { p.push(...pos.slice(9 * t, 9 * t + 9)); for (let v = 0; v < 3; v++) c.push(...COLOR[lista]); }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.Float32BufferAttribute(p, 3));
  g.setAttribute("color", new THREE.Float32BufferAttribute(c, 3));
  marcas = new THREE.Mesh(g, new THREE.MeshBasicMaterial({ vertexColors: true, transparent: true, opacity: 0.55, depthWrite: false, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2, side: THREE.DoubleSide }));
  escena.add(marcas);
}
function pintaFlechas() {
  flechas.clear();
  if (!G.malla) return;
  const R = G.malla.geometry.boundingSphere.radius;
  for (const [i, c] of (cc().loads || []).entries()) {
    const tris = trisDe("loads", i), f = c.force_N;
    if (!tris.length || !Array.isArray(f) || !Math.hypot(...f)) continue;
    const q = [0, 0, 0]; let A = 0;
    for (const t of tris) { for (let k = 0; k < 3; k++) q[k] += G.area[t] * G.centro[3 * t + k]; A += G.area[t]; }
    const d = new THREE.Vector3(...f).normalize(), L = R * 0.4;
    const o = new THREE.Vector3(q[0] / A, q[1] / A, q[2] / A);
    if (d.dot(new THREE.Vector3(...normalMedia(tris))) < 0) o.sub(d.clone().multiplyScalar(L));   // empuja: la punta en la cara
    flechas.add(new THREE.ArrowHelper(d, o, L, 0xa32d2d, L * 0.28, L * 0.14));
  }
}
/* Caja y cilindro dibujados en alambre: así se ve qué se ha escrito aunque no coja ninguna cara. */
function pintaGuias() {
  guias.clear();
  if (!G.malla || E.seccion !== "boundary_conditions") return;
  const bb = G.malla.geometry.boundingBox;
  for (const { c, lista } of condiciones()) {
    const r = c.region || {}, color = lista === "supports" ? 0x1f5fa8 : 0xa32d2d;
    if (r.type === "box" && r.min && r.max) {
      const b = new THREE.Box3(new THREE.Vector3(...r.min.map((x, k) => Math.min(x, r.max[k]))), new THREE.Vector3(...r.max.map((x, k) => Math.max(x, r.min[k]))));
      guias.add(new THREE.Box3Helper(b, color));
    } else if (r.type === "cylinder" && r.center && r.radius > 0) {
      const ax = "XYZ".indexOf(String(r.axis || "Z").toUpperCase()), largo = bb.max.getComponent(ax) - bb.min.getComponent(ax) || 1;
      const g = new THREE.EdgesGeometry(new THREE.CylinderGeometry(r.radius, r.radius, largo * 1.1, 32, 1, true));
      const m = new THREE.LineSegments(g, new THREE.LineBasicMaterial({ color }));
      const centro = new THREE.Vector3(...r.center); centro.setComponent(ax, (bb.min.getComponent(ax) + bb.max.getComponent(ax)) / 2);
      m.position.copy(centro);
      if (ax === 0) m.rotation.z = Math.PI / 2; else if (ax === 2) m.rotation.x = Math.PI / 2;
      guias.add(m);
    }
  }
}

/* Qué se ve según la sección: la malla en Mesh, los resultados en Results y el STL en el resto. */
function visorActivo() {
  if (E.seccion === "mesh" && cargado.malla) return VM;
  if (E.seccion === "results" && cargado.resultados) return VR;
  return null;
}
function actualizaEscena() {
  const v = visorActivo();
  VM.visible(v === VM); VR.visible(v === VR);
  if (G.malla) G.malla.visible = !v;
  if (bordes) bordes.visible = !v;
  const verCond = !v || (v === VR && E.verCondiciones);
  flechas.visible = verCond;
  guias.visible = !v;
  if (marcas) marcas.visible = v === VR && E.verCondiciones;
  if ($("#controles").hidden !== !v) { $("#controles").hidden = !v; ajusta(); }
  $("#leyenda").hidden = !v;
  if (!v) { $("#sonda").hidden = true; VM.ponMarca(null); VR.ponMarca(null); }
  const eligiendo = E.seccion === "boundary_conditions" && activa()?.region?.type === "faces";
  $("#ayuda-vista").hidden = !(G.malla && (eligiendo || v));
  $("#ayuda-vista").textContent = eligiendo ? "Click: add face · Right-click: remove · Drag: rotate · Wheel: zoom"
    : "Click: values at that point · Drag: rotate · Wheel: zoom";
  dibuja();
}
async function cargaVisores() {
  if (E.mesh.ready && E.caso) {
    const clave = `${E.caso}:${JSON.stringify(E.mesh.meta)}`;
    if (cargado.malla !== clave) {
      try { await VM.cargar(`/api/mesh.bin?name=${encodeURIComponent(E.caso)}&t=${Date.now()}`); cargado.malla = clave; } catch { cargado.malla = null; }
    }
  } else cargado.malla = null;
  const web = E.result?.web;
  if (web) {
    const clave = `${web}:${E.result.elements}:${E.result.deflection_mm}`;
    if (cargado.resultados !== clave) {
      VR.opc.objetivo = E.result.target;
      if (VR.opc.umbral.activo === false) VR.opc.umbral.valor = E.result.target;
      try { await VR.cargar(`${web}&t=${Date.now()}`); cargado.resultados = clave; } catch { cargado.resultados = null; }
    }
  } else cargado.resultados = null;
  actualizaEscena();
}

/* Cara alrededor de un triángulo: crece mientras el pliegue con el vecino y el giro respecto al
   triángulo inicial queden bajo los dos umbrales. */
function region(semilla) {
  const cv = Math.cos(E.gui.anguloVecino * Math.PI / 180), cs = Math.cos(E.gui.anguloSemilla * Math.PI / 180);
  const N = G.normal, s = 3 * semilla, vis = new Set([semilla]), pila = [semilla];
  while (pila.length) {
    const i = pila.pop();
    for (const j of G.vecinos[i]) {
      if (vis.has(j)) continue;
      const dv = N[3 * i] * N[3 * j] + N[3 * i + 1] * N[3 * j + 1] + N[3 * i + 2] * N[3 * j + 2];
      const ds = N[s] * N[3 * j] + N[s + 1] * N[3 * j + 1] + N[s + 2] * N[3 * j + 2];
      if (dv >= cv && ds >= cs) { vis.add(j); pila.push(j); }
    }
  }
  return vis;
}
const ray = new THREE.Raycaster(), pt = new THREE.Vector2();
function apunta(ev) {
  const r = lienzo.getBoundingClientRect();
  pt.set(((ev.clientX - r.left) / r.width) * 2 - 1, -((ev.clientY - r.top) / r.height) * 2 + 1);
  ray.setFromCamera(pt, camara);
  return ray;
}
function trianguloEn(ev) {
  if (!G.malla) return -1;
  const h = apunta(ev).intersectObject(G.malla, false);
  return h.length ? h[0].faceIndex : -1;
}
const eligeCaras = () => E.seccion === "boundary_conditions" && activa()?.region?.type === "faces" && G.malla;

let desde = null;
lienzo.addEventListener("pointerdown", (e) => { desde = [e.clientX, e.clientY, e.button]; });
lienzo.addEventListener("contextmenu", (e) => e.preventDefault());
lienzo.addEventListener("pointerup", (e) => {
  if (!desde || Math.hypot(e.clientX - desde[0], e.clientY - desde[1]) > 4) return;
  const v = visorActivo();
  if (v) {
    E.sonda = desde[2] === 0 ? v.sonda(apunta(e)) : null;
    v.ponMarca(E.sonda?.punto || null);
    return pintaSonda();
  }
  if (!eligeCaras()) return;
  const t = trianguloEn(e);
  if (t < 0) return;
  const r = activa().region, reg = region(t), k = condiciones().findIndex((x) => x.lista === E.activa.lista && x.i === E.activa.i);
  if (desde[2] === 2) r.triangles = (r.triangles || []).filter((x) => !reg.has(x));
  else {
    const ya = new Set(r.triangles || []);
    for (const x of reg) if (G.duenio[x] < 0 || G.duenio[x] === k) ya.add(x);
    r.triangles = [...ya].sort((a, b) => a - b);
  }
  G.previo = null;
  cambio(false); pintaTodo(); pinta();
});
let pendiente = null;
lienzo.addEventListener("pointermove", (e) => {
  if (!eligeCaras() || e.buttons || G.tri > 300000 || pendiente) return;
  pendiente = requestAnimationFrame(() => {
    pendiente = null;
    const t = trianguloEn(e);
    G.previo = t >= 0 ? region(t) : null;
    pintaTodo();
  });
});
lienzo.addEventListener("pointerleave", () => { if (G.previo) { G.previo = null; pintaTodo(); } });

/* ---------- Guardar, comprobar, trabajos ---------- */
async function api(ruta, cuerpo) {
  const r = await fetch(ruta, cuerpo === undefined ? {} : { method: "POST", headers: { "X-Laminax": "1" }, body: cuerpo instanceof ArrayBuffer ? cuerpo : JSON.stringify(cuerpo) });
  let d = {};
  try { d = await r.json(); } catch { /* sin cuerpo JSON */ }
  if (!r.ok) throw new Error(d.error || `The request failed (${r.status}).`);
  return d;
}
let tGuardar = null, tComprobar = null;
function cambio(afectaMalla) {
  if (afectaMalla) { E.mesh = { ready: false, meta: E.mesh.meta }; }
  guardar();
}
function guardar(despues) {
  if (!E.caso) return Promise.resolve();
  clearTimeout(tGuardar);
  $("#guardado").textContent = "Saving…";
  return new Promise((ok) => {
    tGuardar = setTimeout(async () => {
      try {
        const d = await api(`/api/save?name=${encodeURIComponent(E.caso)}`, { project: E.project, gui: E.gui });
        E.errors = d.errors; E.mesh = d.mesh;
        $("#guardado").textContent = "Saved";
        if (E.result) E.result.stale = true;
        programaComprobar();
        await cargaVisores();
        // Rehacer el panel (filas con su marca de error...) salvo mientras se escribe en un campo.
        refresca();
        if (despues) await despues();
      } catch (e) { $("#guardado").textContent = e.message; }
      ok();
    }, 300);
  });
}
async function guardarYa() { clearTimeout(tGuardar); await guardar(); }
function programaComprobar() {
  clearTimeout(tComprobar);
  tComprobar = setTimeout(comprobar, 900);
}
async function comprobar() {
  if (!E.caso) return;
  try { E.check = await api(`/api/check?name=${encodeURIComponent(E.caso)}`); } catch (e) { E.check = { valid: false, errors: [{ path: "", message: e.message }], warnings: [] }; }
  refresca();
}
async function sondeaTrabajo() {
  if (!E.caso) return;
  const caso = E.caso;
  const j = await api(`/api/job?name=${encodeURIComponent(caso)}&from=${E.logOffset}`);
  if (caso !== E.caso) return;
  const antes = E.job.running;
  E.job = j;
  if (j.offset < E.logOffset) E.log = "";
  E.log += j.log && E.log && !E.log.endsWith("\n") ? "\n" + j.log : j.log;
  E.logOffset = j.offset;
  pintaLog();
  if (j.mesh) E.mesh = j.mesh;
  if (antes && !j.running) {
    const r = await api(`/api/result?name=${encodeURIComponent(caso)}`);
    E.result = r.result;
    await comprobar();
    await cargaVisores();
    pinta();
  } else { pintaArbol(); pintaTrabajo(); }
  if (j.running) setTimeout(sondeaTrabajo, 1000);
}
async function lanzar(tipo) {
  await guardarYa();
  E.aviso = "";
  try {
    await api(`/api/${tipo}?name=${encodeURIComponent(E.caso)}`, {});
    E.log = ""; E.logOffset = 0;
    if (tipo === "run") { E.result = null; cargado.resultados = null; }
    E.job = { ...E.job, running: true, kind: tipo, step: "Starting", busy: E.caso };
    pinta();
    sondeaTrabajo();
  } catch (e) { E.aviso = e.message; pinta(); }
}

/* Rehacer el panel (filas con su marca de error...) salvo mientras se escribe en un campo o corre un trabajo. */
function refresca() {
  if (document.activeElement?.matches?.("#panel input[type=text], #panel input[type=number]") || !E.caso) { pintaArbol(); pintaMensajes(); pintaRecursos(); }
  else pinta();
}
/* ---------- Mensajes por ajuste ---------- */
function mensajes() {
  const m = [...E.errors.map((x) => ({ ...x, nivel: "mal" }))];
  if (E.check) {
    const ya = new Set(m.map((x) => x.path + x.message));
    for (const x of E.check.errors) if (!ya.has(x.path + x.message)) m.push({ ...x, nivel: "mal" });
    for (const x of E.check.warnings) m.push({ ...x, nivel: "aviso" });
  }
  for (const [p, t] of Object.entries(E.fileErrors || {})) m.push({ path: p, message: t, nivel: "mal" });
  return m;
}
const deRuta = (ruta) => mensajes().filter((x) => x.path === ruta);
/* Sección a la que pertenece un mensaje: «boundary_conditions.loads[0].force_N» -> boundary_conditions. */
function seccionDe(p) {
  if (p === "geometry/print") return "print";
  const s = p.split(/[.[]/)[0];
  return SECCIONES.some(([k]) => k === s) ? s : "results";
}
function notas(ruta, exacta = true) {
  const l = exacta ? deRuta(ruta) : mensajes().filter((x) => x.path === ruta || x.path.startsWith(ruta + ".") || x.path.startsWith(ruta + "["));
  return l.map((x) => `<div class="campo-nota ${x.nivel}">${esc(x.message)}</div>`).join("");
}
function pintaMensajes() {
  // Mensajes de ajustes ya pintados: se cambian en su sitio sin rehacer el panel (no perder el foco).
  for (const el of document.querySelectorAll("[data-notas]")) {
    el.innerHTML = notas(el.dataset.notas, el.dataset.exacta !== "0");
  }
  const g = $("#notas-generales");
  if (g) g.innerHTML = generales();
}
function generales() {
  // Lo que no tiene un campo propio en la sección (p. ej. geometry/print o «mesh: …»).
  const pintadas = new Set([...document.querySelectorAll("[data-notas]")].map((e) => e.dataset.notas));
  const l = mensajes().filter((x) => seccionDe(x.path) === E.seccion && ![...pintadas].some((p) => x.path === p || x.path.startsWith(p + ".") || x.path.startsWith(p + "[")));
  return l.map((x) => `<div class="nota ${x.nivel}">${x.path ? `<code>${esc(x.path)}</code> ` : ""}${esc(x.message)}</div>`).join("");
}

/* ---------- Árbol ---------- */
function estadoSeccion(s) {
  const l = mensajes().filter((x) => seccionDe(x.path) === s);
  return l.some((x) => x.nivel === "mal") ? "mal" : l.length ? "aviso" : "";
}
function pintaArbol() {
  if (!E.schema) return;
  let h = "";
  for (const [s, t] of SECCIONES) {
    const est = estadoSeccion(s);
    h += `<button class="paso ${E.seccion === s ? "activo" : ""}" data-seccion="${s}"><span class="marca ${est}">${est === "mal" ? IC.alerta : ""}</span>${t}</button>`;
    if (s === "boundary_conditions" && E.project) {
      for (const { c, lista, i } of condiciones()) {
        const act = E.activa?.lista === lista && E.activa?.i === i;
        h += `<button class="paso hijo ${act && E.seccion === s ? "activo" : ""}" data-cond="${lista}:${i}"><span class="punto" style="background:var(${lista === "supports" ? "--azul" : "--rojo"})"></span>${esc(c.name || (lista === "supports" ? "support" : "load"))}</button>`;
      }
    }
  }
  const listo = E.caso && !E.errors.length && E.check?.valid && !E.job.running;
  const motivo = !E.caso ? "Create or open a case" : E.job.running ? `${E.job.kind === "mesh" ? "Meshing" : "Analysing"}: ${E.job.step || "…"}`
    : E.errors.length ? "Fix the settings marked in red" : !E.check ? "Checking…" : !E.check.valid ? "Fix the pre-check errors" : E.result && !E.result.stale ? "Results are up to date" : "Ready to run";
  h += `<div id="analizar-caja"><button class="principal" id="analizar" ${listo ? "" : "disabled"}>${E.job.running && E.job.kind === "run" ? "Analysing…" : E.result ? "Run again" : "Run analysis"}</button><p>${esc(motivo)}</p></div>`;
  $("#pasos").innerHTML = h;
}

/* ---------- Campos generados del esquema ---------- */
function etiqueta(a) {
  let t = a.key.replace(/_(mm|deg|n|mpa|c)$/i, "").replace(/_/g, " ");
  t = t.replace(/\bgcode\b/g, "G-code").replace(/\bstl\b/g, "STL").replace(/\bdof\b/g, "DOF").replace(/\bpdf\b/g, "PDF").replace(/\bz\b/g, "Z");
  return t[0].toUpperCase() + t.slice(1);
}
function campo(a, opciones = {}) {
  const v = valor(a), propio = E.project?.[a.section] && a.key in E.project[a.section];
  const id = `f-${a.path.replace(".", "-")}`;
  let entrada;
  const num = (x, extra = "") => `<input type="number" step="any" id="${id}" data-ruta="${a.path}" value="${x ?? ""}" ${a.nullable ? 'placeholder="auto"' : ""} ${a.min !== null ? `min="${a.min}"` : ""} ${a.max !== null ? `max="${a.max}"` : ""} ${extra}>`;
  if (opciones.materiales) {
    const ids = E.schema.materials.map((m) => m.id);
    entrada = `<select id="${id}" data-ruta="${a.path}">${E.schema.materials.map((m) => `<option value="${esc(m.id)}" ${m.id === v ? "selected" : ""}>${esc(m.name)} (${esc(m.id)})</option>`).join("")}${ids.includes(v) ? "" : `<option selected value="${esc(v)}">${esc(v)}</option>`}</select>`;
  } else if (a.type === "bool") entrada = `<input type="checkbox" id="${id}" data-ruta="${a.path}" ${v ? "checked" : ""}>`;
  else if (a.type === "enum" || a.options.length) entrada = `<select id="${id}" data-ruta="${a.path}">${a.options.map((o) => `<option value="${esc(o)}" ${String(o) === String(v) ? "selected" : ""}>${esc(o)}</option>`).join("")}</select>`;
  else if (a.type === "float" || a.type === "int") entrada = num(v);
  else if (a.type === "vector3") entrada = `<span class="tres">${[0, 1, 2].map((k) => `<input type="number" step="any" data-ruta="${a.path}" data-k="${k}" value="${(v || [])[k] ?? ""}" aria-label="${esc(etiqueta(a))} ${k + 1}">`).join("")}</span>`;
  else if (a.type === "path" && opciones.soloLectura) entrada = `<code>${esc(v ?? "—")}</code>`;
  else entrada = `<input type="text" id="${id}" data-ruta="${a.path}" value="${esc(v ?? "")}" ${a.nullable ? 'placeholder="default"' : ""}>`;
  const restaurar = propio && JSON.stringify(v) !== JSON.stringify(a.default) && !opciones.soloLectura
    ? `<button class="mini restaurar" data-restaurar="${a.path}" title="Restore default (${esc(a.default === null ? "auto" : JSON.stringify(a.default))})" aria-label="Restore default">${IC.restaurar}</button>` : "";
  return `<div class="campo ${a.level === "advanced" ? "avanzado" : ""}">
    <label for="${id}" title="${esc(a.help)}">${esc(opciones.etiqueta || etiqueta(a))}${a.required ? " *" : ""}<span class="ayuda" title="${esc(a.help)}">?</span></label>
    <span class="entrada">${entrada}${a.unit ? `<span class="unidad">${esc(a.unit)}</span>` : ""}${restaurar}</span>
    <div data-notas="${a.path}">${notas(a.path)}</div></div>`;
}
/* Los ajustes de una sección según el nivel; un avanzado con error se enseña siempre. */
function campos(seccion, omitir = [], opciones = {}) {
  const l = E.schema.settings.filter((a) => a.section === seccion && !omitir.includes(a.key));
  const ver = l.filter((a) => a.level === "basic" || E.avanzado || deRuta(a.path).length || (E.project?.[seccion] && a.key in E.project[seccion] && JSON.stringify(E.project[seccion][a.key]) !== JSON.stringify(a.default)));
  const ocultos = l.length - ver.length;
  return ver.map((a) => campo(a, opciones[a.key] || {})).join("") + (ocultos ? `<p class="pista">${ocultos} advanced setting${ocultos > 1 ? "s" : ""} hidden. Turn on <b>Advanced</b> to see ${ocultos > 1 ? "them" : "it"}.</p>` : "");
}

/* ---------- Paneles ---------- */
function pinta() {
  pintaArbol();
  if (!E.caso) $("#panel").innerHTML = panelInicio();
  else $("#panel").innerHTML = { geometry: pGeometria, print: pImpresion, material: pMaterial, mesh: pMalla, boundary_conditions: pContorno, solver: pSolver, results: pResultados }[E.seccion]()
    + `<div id="notas-generales"></div>`;
  pintaMensajes();
  pintaControles();
  pintaGuias();
  actualizaEscena();
  const l = $("#log");
  if (l) l.scrollTop = l.scrollHeight;
}
function panelInicio() {
  return `<h2>LAMINAX</h2><p>Structural analysis of FDM-printed parts, with the material built from the G-code.</p>
    <p class="pista">Create a case with <b>New case</b>, or open one from the list. Each case is a normal <code>project.laminax.json</code> that <code>python laminax.py run</code> also accepts.</p>
    <div class="nota aviso">LAMINAX is free MIT software with no warranty. Results are estimates, not a certification: have a competent engineer review them, and test the part.</div>`;
}
const soltar = (tipo, tit, ext, dato) => `<label class="soltar ${dato ? "cargado" : ""}" data-tipo="${tipo}">
  <input type="file" accept="${ext}" data-tipo="${tipo}">${dato ? `${IC.hecho}<span>${tit} loaded · click or drop to replace</span>` : `${IC.subir}<span>${tit}: drop the file here or click</span>`}</label>`;
function pGeometria() {
  const s = E.stl;
  let h = `<h2>Geometry</h2>${soltar("stl", "STL", ".stl", s)}`;
  if (s) h += `<dl class="datos"><dt>Size</dt><dd>${s.size_mm.map((x) => n1(x)).join(" × ")} mm</dd><dt>Triangles</dt><dd>${ent(s.triangles)}</dd><dt>Volume</dt><dd>${n1(s.volume_mm3 / 1000)} cm³</dd><dt>Surface</dt><dd>${n1(s.area_mm2 / 100)} cm²</dd></dl>`;
  return h + campos("geometry", [], { stl: { soloLectura: true, etiqueta: "STL file" } });
}
const tiempo = (s) => (s >= 3600 ? `${Math.floor(s / 3600)} h ${String(Math.round((s % 3600) / 60)).padStart(2, "0")} min` : `${Math.round(s / 60)} min`);
function datosGcode() {
  const g = E.gcode;
  return `<dl class="datos">
    <dt>Infill pattern</dt><dd>${esc(g.pattern || "not declared")}</dd>
    ${g.infill_density ? `<dt>Infill density</dt><dd>${esc(g.infill_density)}</dd>` : ""}
    ${g.walls ? `<dt>Walls</dt><dd>${esc(g.walls)}</dd>` : ""}
    ${g.top_layers ? `<dt>Top / bottom layers</dt><dd>${esc(g.top_layers)} / ${esc(g.bottom_layers ?? "—")}</dd>` : ""}
    ${g.layer_height ? `<dt>Layer height</dt><dd>${esc(g.layer_height)} mm</dd>` : ""}
    <dt>Printed size</dt><dd>${g.size_mm.map((x) => n1(x)).join(" × ")} mm</dd>
    <dt>Deposited material</dt><dd>${n1(g.volume_mm3 / 1000)} cm³</dd>
    ${g.slicer_mass_g ? `<dt>Mass (slicer)</dt><dd>${n1(g.slicer_mass_g)} g</dd>` : ""}
    ${g.time_s ? `<dt>Print time</dt><dd>${tiempo(g.time_s)}</dd>` : ""}
    <dt>Wall · skin · infill</dt><dd>${n1(g.wall_pct, 0)} · ${n1(g.skin_pct, 0)} · ${n1(g.infill_pct, 0)} %</dd></dl>`;
}
function pImpresion() {
  const g = E.gcode;
  let h = `<h2>Print</h2>${soltar("gcode", "G-code", ".gcode,.gco,.g", g)}`;
  if (g) {
    h += datosGcode();
    if (!g.pattern) h += `<div class="nota aviso">The G-code does not declare its infill pattern: it is inferred from the toolpaths.</div>`;
    else if (!g.pattern_exact) h += `<div class="nota aviso">${esc(g.pattern)} has no law of its own: the closest one (${esc(g.cell || "rectilinear")}) is used.</div>`;
  }
  return h + campos("print", [], { gcode: { soloLectura: true, etiqueta: "G-code file" } });
}
function pMaterial() {
  return `<h2>Material</h2>${campos("material", [], { name: { materiales: true, etiqueta: "Material" } })}
    <p class="pista">The library is in <code>MATERIALES/</code>. Strengths there are from the literature unless the material was calibrated with test coupons (<code>calibrar.py</code>); without calibration the safety factor is indicative.</p>`;
}
function estimaElementos() {
  const nivel = valor(ajuste("mesh.level")), tope = valor(ajuste("mesh.max_elements")) || E.schema.mesh_levels[nivel];
  if (!E.stl) return null;
  const arista = nivel === "custom" ? valor(ajuste("mesh.surface_edge_mm")) : null;
  return arista ? Math.min(4 * E.stl.volume_mm3 / arista ** 3, 5e6) : tope;
}
function pMalla() {
  const m = E.mesh.meta;
  let h = `<h2>Mesh</h2>${campos("mesh")}`;
  const est = estimaElementos();
  if (est) h += `<p class="pista">${E.mesh.ready ? "" : `Up to about ${ent(Math.round(est / 1000))} thousand elements.`}</p>`;
  if (valor(ajuste("mesh.element_order")) === 1) h += `<div class="nota aviso">Linear elements are too stiff in bending with few elements through the thickness: use them only to try things out.</div>`;
  const ocupado = E.job.running || (E.job.busy && E.job.busy !== E.caso);
  h += `<button class="principal" id="mallar" ${erroresMalla().length || ocupado ? "disabled" : ""}>${E.job.running && E.job.kind === "mesh" ? "Meshing…" : E.mesh.ready ? "Mesh again" : "Generate mesh"}</button>
    ${erroresMalla().length ? `<p class="pista">Fix the settings marked in red first (supports and loads are not needed to mesh).</p>` : ""}
    <p class="pista">Optional: <b>Run analysis</b> meshes too. Meshing first lets you check the mesh and the material read from the G-code.</p>`;
  h += trabajo("mesh");
  if (E.mesh.ready && m) {
    h += `<h3>Current mesh</h3><dl class="datos">
      <dt>Elements</dt><dd>${ent(m.n_tets)} tetrahedra, order ${m.orden_elemento}</dd>
      <dt>Surface edge</dt><dd>${n1(m.arista_superficie_mm, 2)} mm</dd>
      <dt>Mean size</dt><dd>${n1(m.h_mm, 2)} mm</dd>
      <dt>Quality min · mean</dt><dd>${n1(m.calidad_min, 2)} · ${n1(m.calidad_media, 2)}</dd>
      <dt>Low-quality elements</dt><dd>${n1(m.pct_calidad_baja, 1)} %</dd>
      <dt>STL scale</dt><dd>×${n1(m.escala_stl, 3)}</dd>
      <dt>STL–G-code fit</dt><dd>${n1(m.alineacion_mm, 2)} mm · ${n1(m.alineacion_deg, 1)}°</dd>
      <dt>Material in the volume</dt><dd>${n1(100 * m.densidad_pieza, 1)} %</dd>
      <dt>Infill density</dt><dd>${n1(100 * m.rho_relleno, 1)} %</dd>
      <dt>Bead width</dt><dd>${n1(m.w_cordon_mm, 2)} mm</dd></dl>
      <p class="pista">Quality 1 is a regular tetrahedron. Below 0.2 an element is flattened; a few do not affect the result.</p>`;
    if (m.alineacion_ambigua) h += `<div class="nota aviso">The part is almost symmetric, so the STL to G-code rotation is ambiguous. Check in “Material read” that walls and infill fall where they should, or set <code>geometry.rotation_z_deg</code>.</div>`;
  } else if (!E.job.running) h += `<p class="pista">No mesh for the current settings yet</p>`;
  return h;
}

function editorRegion(lista, i, c) {
  const r = c.region || (c.region = { type: "faces", triangles: [] });
  const base = `boundary_conditions.${lista}[${i}]`, tris = trisDe(lista, i), A = areaDe(tris);
  const tipos = [["faces", "Faces picked on the part"], ["box", "Box"], ["cylinder", "Cylinder (e.g. a hole)"], ["end", "End of the part"]];
  const xyz = (k, etq) => `<div class="campo"><label>${etq}<span class="ayuda" title="Point [x, y, z] in mm, in the STL coordinates shown in the view.">?</span></label><span class="entrada tres">${[0, 1, 2].map((j) => `<input type="number" step="any" data-reg="${k}" data-k="${j}" value="${(r[k] || [])[j] ?? ""}" aria-label="${etq} ${"XYZ"[j]}">`).join("")}<span class="unidad">mm</span></span><div data-notas="${base}.region.${k}">${notas(`${base}.region.${k}`)}</div></div>`;
  let h = `<div class="campo"><label for="reg-tipo">Region</label><span class="entrada"><select id="reg-tipo">${tipos.map(([v, t]) => `<option value="${v}" ${r.type === v ? "selected" : ""}>${t}</option>`).join("")}</select></span></div>`;
  if (r.type === "faces") {
    h += `<p class="pista">Click faces in the view to add them, right-click to remove. ${tris.length ? `${ent(tris.length)} triangles, ${n1(A)} mm².` : "No faces yet"}</p>
      <div class="rango-et"><label for="ang-v">Max fold between triangles</label><span>${E.gui.anguloVecino}°</span></div>
      <input id="ang-v" type="range" min="1" max="60" step="1" value="${E.gui.anguloVecino}">
      <div class="pista">Lower it if too much is selected; raise it to follow a curved surface.</div>
      <div class="rango-et"><label for="ang-s">Max turn from the clicked point</label><span>${E.gui.anguloSemilla}°</span></div>
      <input id="ang-s" type="range" min="1" max="180" step="1" value="${E.gui.anguloSemilla}">
      <div class="pista">Stops the selection running round a fillet. 180° turns it off.</div>
      ${tris.length ? `<button class="mini" id="reg-vaciar">Clear faces</button>` : ""}`;
  } else {
    if (r.type === "box") h += xyz("min", "Min corner") + xyz("max", "Max corner") + `<button class="mini" id="reg-ajustar">Fit to the part</button>`;
    if (r.type === "cylinder") h += xyz("center", "Point on the axis")
      + `<div class="campo"><label for="reg-radio">Radius</label><span class="entrada"><input id="reg-radio" type="number" step="any" min="0" value="${r.radius ?? ""}"><span class="unidad">mm</span></span><div data-notas="${base}.region.radius">${notas(`${base}.region.radius`)}</div></div>
         <div class="campo"><label for="reg-eje">Axis</label><span class="entrada"><select id="reg-eje">${["X", "Y", "Z"].map((x) => `<option ${String(r.axis || "Z").toUpperCase() === x ? "selected" : ""}>${x}</option>`).join("")}</select></span></div>`;
    if (r.type === "end") h += `<div class="campo"><label for="reg-cara">Face</label><span class="entrada"><select id="reg-cara">${E.schema.faces.map((f) => `<option ${r.face === f ? "selected" : ""}>${f}</option>`).join("")}</select></span></div>`;
    h += `<div class="campo"><label for="reg-normal" title="Keep only the surfaces facing this direction (within about 60°).">Facing<span class="ayuda" title="Keep only the surfaces facing this direction (within about 60°). Useful when a box catches several faces.">?</span></label><span class="entrada"><select id="reg-normal"><option value="">any direction</option>${E.schema.normals.map((x) => `<option ${String(r.normal || "").toUpperCase() === x ? "selected" : ""}>${x}</option>`).join("")}</select></span><div data-notas="${base}.region.normal">${notas(`${base}.region.normal`)}</div></div>
      <p class="pista">Preview: ${tris.length ? `${ent(tris.length)} STL triangles, ${n1(A)} mm²` : "catches no STL triangles"}. The engine applies it to its own mesh.</p>`;
  }
  return h + `<div data-notas="${base}.region" data-exacta="1">${notas(`${base}.region`)}</div><div data-notas="${base}.region.type">${notas(`${base}.region.type`)}</div>`;
}
function editorCondicion() {
  const a = E.activa, c = activa();
  if (!c) return "";
  const base = `boundary_conditions.${a.lista}[${a.i}]`;
  let h = `<div class="editor"><div class="editor-cab"><b>${a.lista === "supports" ? "Support" : "Load"}</b><button class="mini" id="cond-borrar">Delete</button></div>
    <div class="campo"><label for="cond-nombre">Name</label><span class="entrada"><input id="cond-nombre" type="text" value="${esc(c.name || "")}"></span><div data-notas="${base}.name">${notas(`${base}.name`)}</div></div>
    ${editorRegion(a.lista, a.i, c)}`;
  if (a.lista === "supports") {
    const u = c.joint || { type: "ideal" };
    h += `<div class="campo"><label for="union-tipo" title="${esc(AYUDA_UNION[u.type] || "")}">Joint<span class="ayuda" title="${esc(Object.entries(AYUDA_UNION).map(([k, v]) => `${k}: ${v}`).join("\n"))}">?</span></label><span class="entrada"><select id="union-tipo">${Object.keys(E.schema.joints).map((t) => `<option ${u.type === t ? "selected" : ""}>${t}</option>`).join("")}</select></span><div data-notas="${base}.joint.type">${notas(`${base}.joint.type`)}</div></div>
      <p class="pista">${esc(AYUDA_UNION[u.type] || "")}</p>`;
    for (const k of E.schema.joints[u.type || "ideal"]) {
      const [t, un] = ETQ_UNION[k] || [k, ""];
      h += `<div class="campo"><label>${t}</label><span class="entrada"><input type="number" step="any" min="0" data-union="${k}" value="${u[k] ?? ""}"><span class="unidad">${un}</span></span><div data-notas="${base}.joint.${k}">${notas(`${base}.joint.${k}`)}</div></div>`;
    }
  } else {
    const f = Array.isArray(c.force_N) ? c.force_N : [0, 0, 0], mag = Math.hypot(...f);
    h += `<div class="campo"><label>Force<span class="ayuda" title="Total force on the region, as a vector [Fx, Fy, Fz] in newtons, in the STL axes. It is spread over the region as a uniform traction.">?</span></label><span class="entrada tres">${[0, 1, 2].map((k) => `<input type="number" step="any" data-fuerza="${k}" value="${f[k]}" aria-label="F${"xyz"[k]}">`).join("")}<span class="unidad">N</span></span><div data-notas="${base}.force_N">${notas(`${base}.force_N`)}</div></div>
      <div class="campo"><label for="f-mag">Magnitude</label><span class="entrada"><input id="f-mag" type="number" step="any" min="0" value="${+mag.toFixed(4)}"><span class="unidad">N</span></span></div>
      <div class="pista">Set the direction:</div>
      <div class="ejes">${["+X", "+Y", "+Z", "-X", "-Y", "-Z"].map((d) => `<button class="mini" data-dir="${d}">${d}</button>`).join("")}
      <button class="mini" data-dir="push" title="Along the mean normal of the region, into the part">Push face</button><button class="mini" data-dir="pull" title="Along the mean normal of the region, out of the part">Pull face</button></div>`;
  }
  return h + `</div>`;
}
function pContorno() {
  const b = cc(), t = b.thermal || {};
  const fila = (lista, c, i) => {
    const tris = trisDe(lista, i), act = E.activa?.lista === lista && E.activa?.i === i;
    const extra = lista === "loads" && Array.isArray(c.force_N) ? ` · ${n1(Math.hypot(...c.force_N), 0)} N` : "";
    const err = mensajes().some((x) => x.nivel === "mal" && x.path.startsWith(`boundary_conditions.${lista}[${i}]`));
    return `<button class="cond ${act ? "activa" : ""}" data-cond="${lista}:${i}"><span class="cond-cab"><span class="punto" style="background:var(${lista === "supports" ? "--azul" : "--rojo"})"></span>${esc(c.name || "")}${err ? `<span class="mal-txt" title="Has errors">${IC.alerta}</span>` : ""}
      <span class="cond-area">${esc(c.region?.type || "?")}${tris.length ? ` · ${n1(areaDe(tris))} mm²` : " · no faces"}${extra}</span></span></button>`;
  };
  return `<h2>Boundary conditions</h2>
    <div data-notas="boundary_conditions" data-exacta="1">${notas("boundary_conditions")}</div>
    <h3>Supports (fixed)</h3><div data-notas="boundary_conditions.supports">${notas("boundary_conditions.supports")}</div>${b.supports.map((c, i) => fila("supports", c, i)).join("")}
    <button data-nueva="supports">Add support</button>
    <h3>Loads</h3>${b.loads.map((c, i) => fila("loads", c, i)).join("")}
    <button data-nueva="loads">Add load</button>
    ${editorCondicion()}
    <h3>Thermal load</h3>
    <div class="campo"><label for="t-act" title="Temperature change that grows linearly with height: 0 at the bed, ΔT at the top (warping).">Apply a temperature change<span class="ayuda" title="Temperature change that grows linearly with height: 0 at the bed, ΔT at the top (warping).">?</span></label><span class="entrada"><input type="checkbox" id="t-act" ${t.enabled ? "checked" : ""}></span><div data-notas="boundary_conditions.thermal.enabled">${notas("boundary_conditions.thermal.enabled")}</div></div>
    ${t.enabled ? `<div class="campo"><label for="t-dt">ΔT</label><span class="entrada"><input id="t-dt" type="number" step="any" value="${t.delta_T_C ?? -40}"><span class="unidad">°C</span></span><div data-notas="boundary_conditions.thermal.delta_T_C">${notas("boundary_conditions.thermal.delta_T_C")}</div></div>` : ""}
    <p class="pista">Coordinates are in the STL frame (mm), as shown by the axes in the view.</p>`;
}
function pSolver() {
  return `<h2>Solver</h2>${campos("solver")}<p class="pista">The defaults suit almost every part. The solve is linear and static.</p>`;
}
function recursos() {
  const ch = E.check, m = ch?.memory, ram = E.schema.ram_total;
  if (!ch) return `<p class="pista">Checking…</p>`;
  let h = "";
  if (m) {
    const frac = ram ? m.bytes / ram : 0, cl = frac > 0.8 ? "mal" : frac > 0.6 ? "aviso" : "ok";
    h += `<div class="recurso ${cl}"><div class="rec-cab"><span>Memory needed</span><b>up to ${gb(m.bytes)}${ram ? ` of ${gb(ram)}` : ""}</b></div>
      ${ram ? `<div class="medidor"><i style="width:${Math.min(100, 100 * frac).toFixed(1)}%"></i></div>` : ""}
      <small>${m.from_mesh ? `Current mesh: ${ent(m.elements)} elements` : `At the mesh limit: ${ent(m.elements)} elements`}, order ${m.order}, ${ent(m.dof)} degrees of freedom.</small></div>`;
  }
  const todos = [...ch.errors.map((x) => ["mal", x]), ...ch.warnings.map((x) => ["aviso", x])];
  h += todos.length ? todos.map(([c, x]) => `<div class="nota ${c}">${x.path ? `<a href="#" data-ir="${esc(x.path)}"><code>${esc(x.path)}</code></a> ` : ""}${esc(x.message)}</div>`).join("")
    : `<div class="nota ok">Pre-checks passed</div>`;
  return h;
}
function pintaRecursos() { const r = $("#recursos"); if (r) r.innerHTML = recursos(); }
function trabajo(tipo) {
  if (!E.log && !(E.job.running && E.job.kind === tipo)) return E.aviso ? `<div class="nota mal">${esc(E.aviso)}</div>` : "";
  if (E.job.kind && E.job.kind !== tipo && !E.job.running) return "";
  let h = "";
  if (E.aviso) h += `<div class="nota mal">${esc(E.aviso)}</div>`;
  if (E.job.running && E.job.kind === tipo) h += `<div id="trabajo"><p>${esc(E.job.step || "Starting")}…</p><div class="barra"><i></i></div><button id="cancelar">Cancel</button></div>`;
  else if (E.job.exit_code) h += `<div class="nota mal">The ${tipo === "mesh" ? "mesh" : "analysis"} did not finish (exit code ${E.job.exit_code}). The log below says why.</div>`;
  return h + `<details class="log" ${E.job.running || E.job.exit_code ? "open" : ""}><summary>Engine log</summary><pre id="log">${esc(E.log)}</pre></details>`;
}
function pintaTrabajo() {
  const t = $("#trabajo p");
  if (t) t.textContent = `${E.job.step || "Starting"}…`;
}
function pintaLog() {
  const l = $("#log");
  if (!l) return;
  const abajo = l.scrollHeight - l.scrollTop - l.clientHeight < 30;
  l.textContent = E.log;
  if (abajo) l.scrollTop = l.scrollHeight;
}

const fm = (x) => (x >= 14.995 ? "≥ 15" : n1(x, 2));
function pResultados() {
  let h = `<h2>Results</h2>${campos("results")}<h3>Before running</h3><div id="recursos">${recursos()}</div>`;
  const listo = E.caso && !E.errors.length && E.check?.valid && !E.job.running;
  h += `<button class="principal" id="analizar2" ${listo ? "" : "disabled"}>${E.job.running && E.job.kind === "run" ? "Analysing…" : E.result ? "Run again" : "Run analysis"}</button>`;
  h += trabajo("run");
  const r = E.result;
  if (!r) return h + (E.job.running ? "" : `<p class="pista">No results yet</p>`);
  if (r.stale) h += `<div class="nota aviso">Settings changed since this analysis: these results no longer match them.</div>`;
  const obj = r.target, cl = (x) => (x < 1 ? "mal" : x >= obj ? "ok" : "");
  h += `<h3>Last analysis</h3><div class="veredicto ${r.class}">${esc(r.verdict)}<small>target FoS ${n1(obj, 1)}</small></div>
    <div class="metricas">
    <div class="metrica ${cl(r.fos_walls)}"><small>FoS walls and skins</small><b>${lec(fm(r.fos_walls))}</b></div>
    <div class="metrica ${cl(r.fos_infill)}"><small>FoS infill</small><b>${lec(fm(r.fos_infill))}</b></div>
    <div class="metrica"><small>Max deflection</small><b>${lec(n1(r.deflection_mm, 2), "mm")}</b></div>
    <div class="metrica"><small>First local failure</small><b>${lec(n1(r.failure_load_N, 0), "N")}</b></div></div>
    <p class="pista">${esc(r.failure_mode)}</p>
    <details class="explica"><summary>How to read the FoS</summary>
      <p><b>FoS = how many times the load the part carries before it starts to break.</b> With ${n1(r.fos, 2)}, the part starts to fail at about ${n1(r.failure_load_N, 0)} N (${n1(r.fos, 2)} × ${n1(r.load_N, 0)} N). 1 means it breaks at this load; 2, that it carries twice as much.</p>
      <p><b>Two numbers because there are two materials.</b> Walls and skins are solid plastic; the infill is a lattice of thin lines, weaker. If the infill fails first the part is damaged inside but the walls still hold it, so the verdict uses the walls to say whether it holds and the infill to add reservations.</p>
      <p><b>Verdict</b> with target ${n1(r.target, 1)}: PASSES if walls and infill reach the target; WITH RESERVATIONS if the walls do but the infill does not; BELOW TARGET if the walls carry the load (FoS ≥ 1) without the margin; FAILS if they do not.</p>
      <p><b>The map and the number differ on purpose.</b> The map shows each element. At sharp corners or right next to supports stress peaks at a point, but a crack needs a minimum size to start, so the part's number averages over a radius of ${n1(r.critical_radius_mm ?? 0, 2)} mm (about 2.5 beads). A tiny red spot is not a failure; a broad red zone is.</p>
      <p><b>What it does not cover:</b> short-term static failure only. Sustained load (creep), repeated load (fatigue) or slender parts in compression (buckling) need more margin.</p>
    </details>`;
  for (const a of r.alerts) h += `<div class="nota ${/^CRITICAL|^CRÍTICO/.test(a) ? "mal" : "aviso"}">${esc(a)}</div>`;
  const sec = (t, cuerpo, abierta = false) => `<details ${abierta ? "open" : ""}><summary>${t}</summary>${cuerpo}</details>`;
  const dl = (filas) => `<dl class="datos">${filas.filter(Boolean).map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("")}</dl>`;
  h += sec("Summary", dl([
    ["Applied load", `${n1(r.load_N, 0)} N`],
    ["First local failure", `${n1(r.failure_load_N, 0)} N (×${n1(r.fos, 2)} the load)`],
    r.stiffness_N_mm && ["Apparent stiffness", `${n1(r.stiffness_N_mm, 0)} N/mm`],
    ["Von Mises max · p99", `${n1(r.vm_max, 1)} · ${n1(r.vm_p99 ?? 0, 1)} MPa`],
    r.fos_peak !== null && r.fos_peak !== undefined && ["Minimum local FoS", fm(r.fos_peak)],
    r.fos_supports !== null && ["FoS next to supports", `${fm(r.fos_supports)} (ideal support)`],
    r.critical_point && ["Critical point", `(${r.critical_point.map((x) => n1(x, 1)).join(", ")}) mm`],
  ]) + (r.critical_point ? `<button id="ir-critico" class="mini">Go to the critical point</button>` : ""), true);
  if (E.gcode) h += sec("Part read from the G-code", datosGcode() + dl([
    ["Pattern used", `${esc(r.pattern)} (${esc(r.pattern_source || "")})`],
    r.infill_angle !== null && r.infill_angle !== undefined && ["Infill angle", `${n1(r.infill_angle, 0)}°`]]));
  h += sec("Load case", dl([
    ...condiciones().map(({ c, lista, i }) => [esc(c.name), lista === "loads" ? `${n1(Math.hypot(...(c.force_N || [0])), 0)} N on ${n1(areaDe(trisDe(lista, i)))} mm²` : `${esc(c.joint?.type || "ideal")} support, ${n1(areaDe(trisDe(lista, i)))} mm²`]),
    ["Support reaction", `${n1(r.reaction_N ?? 0, 1)} N`],
    ["Equilibrium", r.equilibrium_ok ? "correct" : "check"]]));
  const cv = r.convergence;
  h += sec("Mesh and convergence", dl([
    ["Elements", ent(r.elements)], ["Type", esc(r.element_type)], ["Mean size", `${n1(r.h_mm, 2)} mm`],
    r.mesh_quality && ["Scaled Jacobian min · mean", `${n1(r.mesh_quality.jacobiano_escalado_min, 2)} · ${n1(r.mesh_quality.jacobiano_escalado_media, 2)}`],
    cv?.ok && ["With edges ×1.5", `deflection ${n1(cv.variacion_despl_pct, 1)} %, FoS ${n1(cv.variacion_fos_pct, 1)} % (${ent(cv.tets_gruesa)} elements)`],
    cv && !cv.ok && ["With edges ×1.5", "could not be meshed"],
    !cv && ["Convergence", "not checked (turn on mesh.check_convergence)"]]));
  h += sec("Quality and limits", dl([
    ["STL–G-code fit", `${n1(r.alignment_mm ?? 0, 2)} mm · ${n1(r.alignment_deg ?? 0, 1)}°`],
    ["Solver", `${esc(r.solver.method)}, ${r.solver.iterations ?? "—"} iterations`],
    ["Engine", `v${esc(r.version)}`]])
    + `<p class="pista">Linear, static, short-term analysis. It does not cover buckling, creep under sustained load or fatigue: those need more margin. Supports are ideal (rigid): stress right next to them is not reliable.</p>`);
  h += `<h3>Download</h3><div class="botonera">
    ${r.pdf ? `<a class="boton" href="${r.pdf}" target="_blank" rel="noopener">PDF report</a>` : ""}
    ${r.vtu ? `<a class="boton" href="${r.vtu}" download="${esc(E.caso)}.vtu">ParaView (.vtu)</a>` : ""}
    <a class="boton" href="${r.csv}" download>CSV</a>
    <button id="captura">PNG screenshot</button></div>`;
  if (!r.web) h += `<div class="nota aviso">This analysis has no 3D results file: run it again to see the fields.</div>`;
  return h;
}

/* ---------- Controles de la vista (malla y resultados) ---------- */
function pintaControles() {
  const V = visorActivo(), caja = $("#controles");
  if (!V) { caja.innerHTML = ""; return; }
  const o = V.opc, c = V.info(o.campo), esFoS = V.esFoS(), cat = !!c.categorias;
  const grupos = [...new Set(V.campos().map((x) => x.grupo))];
  const opciones = grupos.map((g) => `<optgroup label="${esc(g)}">${V.campos().filter((x) => x.grupo === g).map((x) => `<option value="${x.id}" ${x.id === o.campo ? "selected" : ""}>${esc(x.nombre)}</option>`).join("")}</optgroup>`).join("");
  const [a, b] = V.rango();
  const umax = V.U ? V.rangoDatos("u", "mag")[1] : 0;
  const kmax = umax > 0 ? Math.max(1, Math.round(0.4 * V.radio / umax)) : 1;
  const sel = (id, ops, actual) => `<select id="${id}">${ops.map(([v, t]) => `<option value="${v}" ${String(actual) === String(v) ? "selected" : ""}>${t}</option>`).join("")}</select>`;
  caja.innerHTML = `<details open><summary>Display</summary>
    <div class="grupo"><h4>Colouring</h4>
    <label class="et" for="v-campo">Field</label><select id="v-campo">${opciones}</select>
    ${c.comp === 3 ? `<label class="et" for="v-comp">Component</label>${sel("v-comp", [["mag", "Magnitude"], [0, "X"], [1, "Y"], [2, "Z"]], o.comp)}` : ""}
    ${cat ? "" : `<label class="et" for="v-escala">Mode</label>
    <select id="v-escala">${esFoS ? `<option value="objetivo" ${o.escala === "objetivo" ? "selected" : ""}>Target bands</option>` : ""}<option value="continua" ${V.modoEscala() === "continua" ? "selected" : ""}>Continuous</option><option value="bandas" ${o.escala === "bandas" ? "selected" : ""}>Banded</option></select>`}
    ${cat || V.modoEscala() === "objetivo" ? "" : `<label class="et" for="v-paleta">Colour map</label>
    ${sel("v-paleta", [["laminax", "Cool to Warm"], ["turbo", "Turbo"], ["jet", "Jet"], ["arcoiris", "Rainbow"], ["viridis", "Viridis"], ["inferno", "Inferno"], ["grises", "Grayscale"]], o.paleta)}
    ${o.escala === "bandas" ? `<label class="et fila-et">Bands<input id="v-bandas" type="number" min="2" max="32" value="${o.bandas}"></label>` : ""}
    <label class="et" for="v-rango">Range</label>
    ${sel("v-rango", [["auto", "Rescale to data"], ["visible", "Rescale to visible"], ["manual", "Custom range"]], o.rango)}
    <div class="dos"><input id="v-min" type="number" step="any" value="${+nEje(a, a, b)}" ${o.rango === "manual" ? "" : "disabled"} aria-label="Minimum"><span>to</span><input id="v-max" type="number" step="any" value="${+nEje(b, a, b)}" ${o.rango === "manual" ? "" : "disabled"} aria-label="Maximum"></div>
    <label class="chk"><input type="checkbox" id="v-log" ${o.log ? "checked" : ""} ${a > 0 ? "" : "disabled"}> Log scale</label>
    <label class="chk"><input type="checkbox" id="v-fuera" ${o.fueraGris ? "checked" : ""}> Out of range in grey</label>`}
    </div>
    ${V.U ? `<div class="grupo"><h4>Warp by displacement</h4><div class="et">Scale factor <b id="v-def-t">×${o.deformada}</b></div><input id="v-def" type="range" min="0" max="${kmax}" step="${Math.max(1, Math.round(kmax / 40))}" value="${o.deformada}" aria-label="Deformation scale"></div>` : ""}
    <div class="grupo"><div class="et"><h4>Slice</h4><button class="mini" id="v-sin-cortes">Reset</button></div>
    ${["x", "y", "z"].map((e) => `<div class="corte"><span>${e.toUpperCase()}</span><input id="v-c${e}" type="range" min="0" max="1" step="0.005" value="${o.cortes[e].pos}" aria-label="Section along ${e.toUpperCase()}"><button class="mini ${o.cortes[e].inv ? "activo" : ""}" id="v-i${e}" title="Keep the other side" aria-label="Flip the ${e.toUpperCase()} section">${IC.girar}</button></div>`).join("")}
    </div>
    ${cat ? "" : `<div class="grupo"><h4>Threshold</h4><label class="chk"><input type="checkbox" id="v-umb" ${o.umbral.activo ? "checked" : ""}> Show only where the field</label>
    ${o.umbral.activo ? `<div class="dos"><select id="v-umbm"><option value="bajo" ${o.umbral.modo === "bajo" ? "selected" : ""}>is below</option><option value="sobre" ${o.umbral.modo === "sobre" ? "selected" : ""}>is above</option></select><input id="v-umbv" type="number" step="any" value="${o.umbral.valor}"></div>` : ""}</div>`}
    <div class="grupo"><h4>Show</h4>
    <label class="chk"><input type="checkbox" id="v-aris" ${o.verAristas ? "checked" : ""}> Mesh edges</label>
    ${V === VR ? `<label class="chk"><input type="checkbox" id="v-cond" ${E.verCondiciones ? "checked" : ""}> Supports and loads</label>` : ""}
    </div>
    </details>`;
  pintaLeyenda();
}
function pintaLeyenda() {
  const V = visorActivo(), l = V && V.leyenda(), caja = $("#leyenda");
  if (!l) { caja.innerHTML = ""; return; }
  if (l.items) { caja.innerHTML = `<span class="tit">${esc(l.titulo)}</span><div class="items">${[...l.items].reverse().map(([c, t]) => `<span><i style="background:${c}"></i>${esc(t)}</span>`).join("")}</div>`; return; }
  const [d0, d1] = V.rangoDatos(), f = (x) => nEje(x, l.marcas[0], l.marcas[4]);
  caja.innerHTML = `<span class="tit">${esc(l.titulo)}</span>
    <div class="escala"><div class="marcas">${l.marcas.map((x, i) => `<span style="bottom:${25 * i}%">${f(x)}</span>`).join("")}</div><div class="barra-color" style="background:${l.gradiente}"></div></div>
    <span class="rango">data ${nEje(d0, d0, d1)} … ${nEje(d1, d0, d1)}</span>`;
}
/* La imagen de la vista con su barra de escala, como una captura de ParaView. */
function captura() {
  const src = render.domElement, k = src.width / Math.max(src.clientWidth, 1);
  const c = document.createElement("canvas"); c.width = src.width; c.height = src.height;
  const g = c.getContext("2d"); g.drawImage(src, 0, 0);
  const V = visorActivo(), l = V && V.leyenda();
  if (!l) return c;
  const px = (x) => Math.round(x * k), d = V.texData;
  g.textBaseline = "middle"; g.textAlign = "right"; g.fillStyle = "#e6e8ec";
  const x0 = c.width - px(36), alto = px(200), y0 = c.height - px(40) - alto;
  g.font = `500 ${px(12)}px "IBM Plex Sans", sans-serif`;
  g.fillText(l.titulo, c.width - px(20), y0 - px(16));
  if (l.items) {
    [...l.items].reverse().forEach(([col, t], i) => {
      const y = y0 + i * px(22);
      g.fillStyle = col; g.fillRect(x0, y, px(16), px(12)); g.fillStyle = "#e6e8ec"; g.fillText(t, x0 - px(8), y + px(6));
    });
    return c;
  }
  for (let y = 0; y < alto; y++) {
    const i = Math.min(1023, Math.floor((1 - y / alto) * 1024));
    g.fillStyle = `rgb(${d[4 * i]},${d[4 * i + 1]},${d[4 * i + 2]})`; g.fillRect(x0, y0 + y, px(16), 1);
  }
  g.strokeStyle = "rgba(255,255,255,.35)"; g.lineWidth = Math.max(1, px(1)); g.strokeRect(x0, y0, px(16), alto);
  g.font = `${px(11)}px "IBM Plex Mono", monospace`; g.fillStyle = "#b3b8c2";
  l.marcas.forEach((x, i) => { const y = y0 + alto * (1 - i / 4); g.fillRect(x0 - px(6), y, px(4), Math.max(1, px(1))); g.fillText(nEje(x, l.marcas[0], l.marcas[4]), x0 - px(10), y); });
  return c;
}
function pintaSonda() {
  const s = E.sonda, caja = $("#sonda");
  if (!s) { caja.hidden = true; return; }
  const V = visorActivo();
  const val = (f) => {
    if (f.c.categorias) return esc(f.c.categorias[Math.round(f.v)] ?? "—");
    if (Array.isArray(f.v)) return `${nv(Math.hypot(...f.v))} ${f.c.unidad} (${f.v.map((x) => nv(x, 2)).join(", ")})`;
    if (V.esFoS(f.c.id) && f.v >= 14.995) return "≥ 15";
    return `${nv(f.v)} ${f.c.unidad}`;
  };
  const principales = ["fos", "fos_paredes", "fos_relleno", "u", "vm", "s1", "s3", "fase", "vf_relleno", "theta", "calidad"];
  const filas = s.filas.filter((f) => principales.includes(f.c.id) || f.c.id === V.opc.campo);
  caja.innerHTML = `<button class="mini cerrar" id="sonda-cerrar" aria-label="Close">×</button>
    <b>Point (${s.punto.map((x) => n1(x, 1)).join(", ")}) mm</b><dl class="datos">${filas.map((f) => `<dt>${esc(f.c.nombre)}</dt><dd>${val(f)}</dd>`).join("")}</dl>
    <p class="pista">Element ${ent(s.tet)}</p>`;
  caja.hidden = false;
}

/* ---------- Casos ---------- */
async function refrescaSelector() {
  const [l, ej] = await Promise.all([api("/api/cases"), api("/api/examples")]);
  $("#selector-caso").innerHTML = `<option value="">Open case…</option>` + l.map((n) => `<option ${n === E.caso ? "selected" : ""}>${esc(n)}</option>`).join("")
    + (ej.length ? `<optgroup label="Examples (copied as a new case)">${ej.map((n) => `<option value="ejemplo:${esc(n)}">${esc(n)}</option>`).join("")}</optgroup>` : "");
}
function aplicaCaso(d) {
  E.caso = d.name; E.project = d.project; E.gui = { anguloVecino: 15, anguloSemilla: 45, ...d.gui };
  E.errors = d.errors; E.stl = d.stl; E.gcode = d.gcode; E.fileErrors = d.file_errors; E.mesh = d.mesh;
}
async function abreCaso(nombre) {
  Object.assign(E, { activa: null, result: null, sonda: null, check: null, log: "", logOffset: 0, aviso: "" });
  cargado.malla = cargado.resultados = null;
  quitaGeometria(); G.tri = 0;
  VM.visible(false); VR.visible(false); dibuja();
  $("#vacio").hidden = false;
  aplicaCaso(await api(`/api/case?name=${encodeURIComponent(nombre)}`));
  localStorage.setItem("laminax.case", E.caso);
  if (E.stl) cargaGeometria(await (await fetch(`/api/part.stl?name=${encodeURIComponent(E.caso)}&t=${Date.now()}`)).arrayBuffer());
  E.result = (await api(`/api/result?name=${encodeURIComponent(E.caso)}`)).result;
  E.seccion = !E.stl ? "geometry" : !E.gcode ? "print" : !condiciones().length ? "boundary_conditions" : E.result ? "results" : E.seccion;
  await refrescaSelector();
  await cargaVisores();
  pintaTodo();
  pinta();
  comprobar();
  sondeaTrabajo();
}
async function subir(tipo, archivo) {
  await guardarYa();
  $("#guardado").textContent = "Reading the file…";
  E.aviso = "";
  try {
    const d = await api(`/api/upload?kind=${tipo}&name=${encodeURIComponent(E.caso)}`, await archivo.arrayBuffer());
    aplicaCaso(d);
    if (tipo === "stl") cargaGeometria(await (await fetch(`/api/part.stl?name=${encodeURIComponent(E.caso)}&t=${Date.now()}`)).arrayBuffer());
    if (E.result) E.result.stale = true;
    $("#guardado").textContent = "Saved";
  } catch (e) { E.fileErrors = { ...E.fileErrors, [tipo === "stl" ? "geometry.stl" : "print.gcode"]: e.message }; $("#guardado").textContent = ""; }
  await cargaVisores();
  pintaTodo(); pinta();
  comprobar();
}
function pideNombre() {
  $("#panel").innerHTML = `<h2>New case</h2><form id="form-nuevo"><div class="campo"><label for="nombre-nuevo">Name</label><span class="entrada"><input id="nombre-nuevo" type="text" placeholder="motor_bracket" autofocus></span></div><div id="err" class="nota mal" hidden></div><button class="principal">Create</button></form>
    <p class="pista">Letters, numbers, - and _. The case is saved in the LAMINAX work folder (<code>.trabajo/projects/gui/</code>).</p>`;
  $("#form-nuevo").addEventListener("submit", async (e) => {
    e.preventDefault();
    const n = $("#nombre-nuevo").value.trim();
    try { await api(`/api/new?name=${encodeURIComponent(n)}`, {}); await abreCaso(n.replace(/[^A-Za-z0-9_-]/g, "_")); E.seccion = "geometry"; pinta(); }
    catch (err) { $("#err").hidden = false; $("#err").textContent = err.message; }
  });
}

/* ---------- Eventos ---------- */
function nuevoNombre(lista) {
  const usados = new Set(condiciones().map(({ c }) => c.name));
  for (let n = 1; ; n++) { const t = `${lista === "supports" ? "support" : "load"} ${n}`; if (!usados.has(t)) return t; }
}
function irA(ruta) {
  const s = seccionDe(ruta);
  const m = ruta.match(/^boundary_conditions\.(supports|loads)\[(\d+)\]/);
  if (m) E.activa = { lista: m[1], i: +m[2] };
  if (E.schema.settings.some((a) => a.path === ruta && a.level === "advanced")) { E.avanzado = true; $("#avanzado").checked = true; }
  E.seccion = s; pintaTodo(); pinta();
}
document.addEventListener("click", async (ev) => {
  const ir = ev.target.closest("[data-ir]");
  if (ir) { ev.preventDefault(); return irA(ir.dataset.ir); }
  const t = ev.target.closest("button");
  if (!t) return;
  if (t.dataset.seccion) {
    E.seccion = t.dataset.seccion; G.previo = null; E.sonda = null; $("#sonda").hidden = true;
    if (E.seccion === "results") comprobar();
    pintaTodo(); return pinta();
  }
  if (t.dataset.cond) {
    const [lista, i] = t.dataset.cond.split(":");
    E.activa = { lista, i: +i }; E.seccion = "boundary_conditions";
    pintaTodo(); return pinta();
  }
  if (t.dataset.vista) return ponVista(t.dataset.vista);
  if (t.dataset.restaurar) { restaura(ajuste(t.dataset.restaurar)); return pinta(); }
  if (t.dataset.nueva) {
    const l = cc()[t.dataset.nueva];
    l.push(t.dataset.nueva === "supports" ? { name: nuevoNombre("supports"), region: { type: "faces", triangles: [] }, joint: { type: "ideal" } }
      : { name: nuevoNombre("loads"), region: { type: "faces", triangles: [] }, force_N: [0, 0, -100] });
    E.activa = { lista: t.dataset.nueva, i: l.length - 1 };
    cambio(false); pintaTodo(); return pinta();
  }
  if (t.dataset.dir) {
    const c = activa(), f = c.force_N || [0, 0, 0], mag = Math.hypot(...f) || 100;
    let d = EJES[t.dataset.dir];
    if (!d) { const nm = normalMedia(trisDe(E.activa.lista, E.activa.i)); d = nm.map((x) => (t.dataset.dir === "push" ? -x : x)); }
    c.force_N = d.map((x) => +(x * mag).toFixed(4));
    cambio(false); pintaFlechas(); dibuja(); return pinta();
  }
  if (t.id === "cond-borrar") {
    cc()[E.activa.lista].splice(E.activa.i, 1); E.activa = null;
    cambio(false); pintaTodo(); return pinta();
  }
  if (t.id === "reg-vaciar") { activa().region.triangles = []; cambio(false); pintaTodo(); return pinta(); }
  if (t.id === "reg-ajustar" && G.malla) {
    const bb = G.malla.geometry.boundingBox, r = activa().region;
    r.min = bb.min.toArray().map((x) => +x.toFixed(3)); r.max = bb.max.toArray().map((x) => +x.toFixed(3));
    cambio(false); pintaTodo(); return pinta();
  }
  if (t.id === "nuevo-caso") return pideNombre();
  if (t.id === "cancelar") { await api("/api/cancel", {}); return; }
  if (t.id === "mallar") return lanzar("mesh");
  if (t.id === "analizar" || t.id === "analizar2") { E.seccion = "results"; return lanzar("run"); }
  if (t.id === "v-sin-cortes" || /^v-i[xyz]$/.test(t.id)) {
    const V = visorActivo(), c = V.opc.cortes;
    if (t.id === "v-sin-cortes") V.poner({ cortes: { x: { pos: 1, inv: false }, y: { pos: 1, inv: false }, z: { pos: 1, inv: false } } });
    else { const e = t.id.slice(-1), inv = !c[e].inv; V.poner({ cortes: { ...c, [e]: { inv, pos: inv ? 0 : 1 } } }); }
    return pintaControles();
  }
  if (t.id === "sonda-cerrar") { E.sonda = null; visorActivo()?.ponMarca(null); return pintaSonda(); }
  if (t.id === "ir-critico") {
    const p = E.result.critical_point;
    miraA(p); VR.ponMarca(p);
    E.sonda = VR.valoresEn(VR.tetCercano(p), new THREE.Vector3(...p));
    return pintaSonda();
  }
  if (t.id === "captura") {
    dibuja();
    const a = document.createElement("a");
    a.href = captura().toDataURL("image/png"); a.download = `${E.caso}_${VR.opc.campo}.png`; a.click();
  }
});
/* Controles de la vista: los que cambian la geometría reconstruyen; los de color solo el mapa. */
function controlVista(t) {
  const V = visorActivo();
  if (!V || !t.id.startsWith("v-")) return false;
  const o = V.opc, num = (x) => parseFloat(x);
  switch (t.id) {
    case "v-campo": {
      const c = V.info(t.value);
      const cambios = { campo: t.value, comp: c.comp === 3 ? "mag" : o.comp, rango: o.rango === "manual" ? "auto" : o.rango };
      if (V.esFoS(t.value)) Object.assign(cambios, { escala: "objetivo" }); else if (o.escala === "objetivo") cambios.escala = "continua";
      if (o.umbral.activo) cambios.umbral = { ...o.umbral, activo: false };
      V.poner(cambios); break;
    }
    case "v-comp": V.poner({ comp: t.value === "mag" ? "mag" : +t.value }); break;
    case "v-rango": { const [a, b] = V.rango(); V.poner({ rango: t.value, min: a, max: b }); break; }
    case "v-min": if (Number.isFinite(num(t.value))) V.poner({ min: num(t.value) }); pintaLeyenda(); return true;
    case "v-max": if (Number.isFinite(num(t.value))) V.poner({ max: num(t.value) }); pintaLeyenda(); return true;
    case "v-escala": V.poner({ escala: t.value }); break;
    case "v-bandas": V.poner({ bandas: Math.min(32, Math.max(2, Math.round(num(t.value)) || 10)) }); pintaLeyenda(); return true;
    case "v-paleta": V.poner({ paleta: t.value }); break;
    case "v-log": V.poner({ log: t.checked }); break;
    case "v-fuera": V.poner({ fueraGris: t.checked }); break;
    case "v-def": V.poner({ deformada: +t.value }); $("#v-def-t").textContent = `×${t.value}`; return true;
    case "v-cx": case "v-cy": case "v-cz": {
      const e = t.id.slice(-1);
      V.poner({ cortes: { ...o.cortes, [e]: { ...o.cortes[e], pos: +t.value } } }); if (o.rango === "visible") pintaLeyenda(); return true;
    }
    case "v-umb": {
      const [a, b] = V.rangoDatos();
      const valor_ = V.esFoS() ? o.objetivo : V.info(o.campo).id === "calidad" ? 0.2 : +((a + b) / 2).toPrecision(3);
      V.poner({ umbral: { activo: t.checked, modo: o.umbral.modo, valor: o.umbral.activo ? o.umbral.valor : valor_ } }); break;
    }
    case "v-umbm": V.poner({ umbral: { ...o.umbral, modo: t.value } }); break;
    case "v-umbv": if (Number.isFinite(num(t.value))) V.poner({ umbral: { ...o.umbral, valor: num(t.value) } }); return true;
    case "v-aris": V.poner({ verAristas: t.checked }); break;
    case "v-cond": E.verCondiciones = t.checked; actualizaEscena(); return true;
    default: return false;
  }
  if (E.sonda) { E.sonda = null; V.ponMarca(null); pintaSonda(); }
  pintaControles();
  return true;
}
const VIVOS = ["v-def", "v-cx", "v-cy", "v-cz", "v-min", "v-max", "v-umbv", "v-bandas"];
/* Un ajuste del esquema: el valor tal como lo guarda el proyecto (número, null = auto, texto...). */
function leeCampo(t) {
  const a = ajuste(t.dataset.ruta);
  if (a.type === "bool") return t.checked;
  if (a.type === "vector3") {
    const v = [...(valor(a) || [0, 0, 0])];
    v[+t.dataset.k] = t.value === "" ? 0 : parseFloat(t.value);
    return v;
  }
  if (a.type === "float" || a.type === "int" || (a.options.length && typeof a.options[0] === "number")) {
    if (t.value === "") return a.nullable ? null : a.default;
    const x = Number(t.value);
    return Number.isFinite(x) ? x : t.value;
  }
  if (a.type === "path" && a.nullable && t.value === "") return null;
  return t.value;
}
document.addEventListener("input", (ev) => {
  const t = ev.target;
  if (VIVOS.includes(t.id)) return controlVista(t);
  if (t.id === "ang-v" || t.id === "ang-s") {
    if (t.id === "ang-v") E.gui.anguloVecino = +t.value; else E.gui.anguloSemilla = +t.value;
    t.previousElementSibling.lastElementChild.textContent = `${t.value}°`;
    guardar();
  }
});
document.addEventListener("change", async (ev) => {
  const t = ev.target;
  if (t.id?.startsWith("v-") && !VIVOS.includes(t.id)) return controlVista(t);
  if (t.id === "selector-caso" && t.value.startsWith("ejemplo:")) {
    return api(`/api/new?example=${encodeURIComponent(t.value.slice(8))}`, {}).then(async (d) => { await refrescaSelector(); await abreCaso(d.name); }, (err) => { E.aviso = err.message; pinta(); });
  }
  if (t.id === "selector-caso" && t.value) return abreCaso(t.value);
  if (t.id === "avanzado") { E.avanzado = t.checked; localStorage.setItem("laminax.advanced", t.checked ? "1" : "0"); return pinta(); }
  if (t.matches("input[type=file]") && t.files[0]) return subir(t.dataset.tipo, t.files[0]);
  if (!E.project) return;
  if (t.dataset.ruta) {
    const a = ajuste(t.dataset.ruta);
    pon(a, leeCampo(t));
    // Los que cambian qué se enseña (nivel de malla, orden...) rehacen el panel; los demás no.
    if (a.type === "enum" || a.type === "bool" || a.options.length) pinta(); else pintaArbol();
    return;
  }
  const c = activa();
  if (t.id === "cond-nombre" && c) { c.name = t.value; cambio(false); return pinta(); }
  if (t.id === "reg-tipo" && c) {
    const bb = G.malla?.geometry.boundingBox, lo = bb ? bb.min.toArray().map((x) => +x.toFixed(2)) : [0, 0, 0], hi = bb ? bb.max.toArray().map((x) => +x.toFixed(2)) : [10, 10, 10];
    const mid = lo.map((x, k) => +((x + hi[k]) / 2).toFixed(2));
    c.region = { faces: { type: "faces", triangles: [] }, box: { type: "box", min: lo, max: hi }, cylinder: { type: "cylinder", center: mid, radius: 2, axis: "Z" }, end: { type: "end", face: "X_min" } }[t.value];
    cambio(false); pintaTodo(); return pinta();
  }
  if (t.dataset.reg && c) {
    const k = t.dataset.reg, v = [...(c.region[k] || [0, 0, 0])];
    v[+t.dataset.k] = t.value === "" ? 0 : parseFloat(t.value);
    c.region[k] = v; cambio(false); pintaTodo(); return pinta();
  }
  if (t.id === "reg-radio" && c) { c.region.radius = t.value === "" ? null : parseFloat(t.value); cambio(false); pintaTodo(); return pinta(); }
  if (t.id === "reg-eje" && c) { c.region.axis = t.value; cambio(false); pintaTodo(); return pinta(); }
  if (t.id === "reg-cara" && c) { c.region.face = t.value; cambio(false); pintaTodo(); return pinta(); }
  if (t.id === "reg-normal" && c) { if (t.value) c.region.normal = t.value; else delete c.region.normal; cambio(false); pintaTodo(); return pinta(); }
  if (t.id === "union-tipo" && c) {
    const viejo = c.joint || {}, nuevo = { type: t.value };
    for (const k of E.schema.joints[t.value]) if (viejo[k] !== undefined) nuevo[k] = viejo[k];
    c.joint = nuevo; cambio(false); return pinta();
  }
  if (t.dataset.union && c) {
    if (t.value === "") delete c.joint[t.dataset.union]; else c.joint[t.dataset.union] = parseFloat(t.value);
    cambio(false); return pintaArbol();
  }
  if (t.dataset.fuerza && c) {
    const f = [...(c.force_N || [0, 0, 0])];
    f[+t.dataset.fuerza] = t.value === "" ? 0 : parseFloat(t.value);
    c.force_N = f; cambio(false); pintaFlechas(); dibuja(); return pinta();
  }
  if (t.id === "f-mag" && c) {
    const f = c.force_N || [0, 0, -1], m0 = Math.hypot(...f) || 1, m = Math.max(0, parseFloat(t.value) || 0);
    c.force_N = (Math.hypot(...f) ? f : [0, 0, -1]).map((x) => +(x * m / m0).toFixed(4));
    cambio(false); pintaFlechas(); dibuja(); return pinta();
  }
  if (t.id === "t-act") { const th = (cc().thermal ??= { enabled: false, delta_T_C: -40 }); th.enabled = t.checked; cambio(false); return pinta(); }
  if (t.id === "t-dt") { cc().thermal.delta_T_C = parseFloat(t.value); cambio(false); return pintaArbol(); }
});
for (const ev of ["dragover", "drop"]) document.addEventListener(ev, (e) => {
  const z = e.target.closest?.(".soltar");
  e.preventDefault();
  if (ev === "drop" && z && e.dataTransfer.files[0]) subir(z.dataset.tipo, e.dataTransfer.files[0]);
});

(async () => {
  ajusta();
  $("#avanzado").checked = E.avanzado;
  E.schema = await api("/api/schema");
  await refrescaSelector();
  const ultimo = localStorage.getItem("laminax.case");
  const casos = [...$("#selector-caso").options].map((o) => o.value);
  if (ultimo && casos.includes(ultimo)) await abreCaso(ultimo);
  else pinta();
})();
