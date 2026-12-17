import * as THREE from "three";
import { OrbitControls } from "/static/vendor/OrbitControls.js";
import { Visor } from "/static/visor.js";

const $ = (s) => document.querySelector(s);
const esc = (t) => String(t ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const n1 = (x, d = 1) => Number(x).toLocaleString("es-ES", { minimumFractionDigits: d, maximumFractionDigits: d });
const nv = (x, d = 3) => (Math.abs(x) >= 1000 ? Math.round(x).toLocaleString("es-ES") : Number(x).toLocaleString("es-ES", { maximumSignificantDigits: d }));
// Números de un eje: los decimales los marca el ancho del rango, y lo que es ruido frente a él es 0.
function nEje(x, a, b) {
  const ancho = Math.abs(b - a) || Math.abs(x) || 1;
  if (Math.abs(x) < ancho * 1e-6) x = 0;
  const dec = Math.min(4, Math.max(0, 2 - Math.floor(Math.log10(ancho))));
  return Number(x).toLocaleString("es-ES", { minimumFractionDigits: 0, maximumFractionDigits: dec });
}
const COLOR = { base: [0.72, 0.75, 0.75], apoyo: [0.22, 0.54, 0.87], carga: [0.89, 0.29, 0.29], previo: [0.92, 0.6, 0.2] };
// Modos de malla: arista en cordones y tope de elementos, los mismos que MODOS_MALLA del servidor.
const MODOS = [
  ["rapida", "Rápida", "borrador: para probar la configuración", 4.0, 60000],
  ["auto", "Automática", "recomendada: 2,5 cordones, con tope según el tamaño", 2.5, 150000],
  ["fina", "Fina", "aristas ×0,64: unas 4 veces más elementos", 1.6, 450000],
  ["personalizada", "Personalizada", "eliges la arista, el tope y el orden", null, null],
];
const MALLA_DEF = { modo: "auto", arista_mm: null, tope: 150000, orden: 2, convergencia: false };

const E = {
  caso: null, stl: null, gcode: null, comparacion: null, dudosoAceptado: false,
  condiciones: [], activa: null, modo: "clic", anguloVecino: 15, anguloSemilla: 45,
  malla: { ...MALLA_DEF }, mallaEstado: { lista: false, en_marcha: false, meta: null, error: null, paso: "" },
  revision: { fos_objetivo: 2.0, material: "pla.json", cliente: "", confirmada: false },
  paso: 1, resultado: null, error: null, enMarcha: false, pasoMotor: "", desfasado: false, materiales: ["pla.json"],
  verCondiciones: true, sonda: null,
};

/* ---------- Escena ---------- */
const G = { tri: 0, normal: null, area: null, vecinos: null, malla: null, duenio: null, previo: null };
const lienzo = $("#lienzo");
const render = new THREE.WebGLRenderer({ canvas: lienzo, antialias: true, preserveDrawingBuffer: true });
render.setPixelRatio(Math.min(window.devicePixelRatio, 2));
const escena = new THREE.Scene();
escena.background = new THREE.Color(0xe9ecea);
const camara = new THREE.PerspectiveCamera(35, 1, 0.1, 1e6);
camara.up.set(0, 0, 1);
const control = new OrbitControls(camara, lienzo);
control.enableDamping = false;
escena.add(new THREE.HemisphereLight(0xffffff, 0x8a9496, 1.5));
const luz = new THREE.DirectionalLight(0xffffff, 1.5);
escena.add(luz);
const flechas = new THREE.Group();
escena.add(flechas);
let bordes = null, ejes = null, marcas = null;

function dibuja() {
  luz.position.copy(camara.position);
  render.render(escena, camara);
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

// Un visor para la malla (paso 2) y otro para los resultados (paso 5): cada uno guarda su vista.
const VM = new Visor(escena, dibuja), VR = new Visor(escena, dibuja);
VM.opc.verAristas = true;
VR.opc.escala = "objetivo";
const cargado = { malla: null, resultados: null };

function cargaGeometria(buf) {
  const dv = new DataView(buf);
  const n = dv.getUint32(80, true);
  const pos = new Float32Array(9 * n), nor = new Float32Array(9 * n), col = new Float32Array(9 * n);
  G.tri = n; G.normal = new Float32Array(3 * n); G.area = new Float32Array(n);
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
  if (G.malla) { escena.remove(G.malla); G.malla.geometry.dispose(); }
  if (bordes) { escena.remove(bordes); bordes.geometry.dispose(); }
  if (ejes) escena.remove(ejes);
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  g.setAttribute("normal", new THREE.BufferAttribute(nor, 3));
  g.setAttribute("color", new THREE.BufferAttribute(col, 3));
  g.computeBoundingSphere();
  G.malla = new THREE.Mesh(g, new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.75, metalness: 0, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 }));
  escena.add(G.malla);
  const gb = new THREE.BufferGeometry();
  gb.setAttribute("position", new THREE.Float32BufferAttribute(lineas, 3));
  bordes = new THREE.LineSegments(gb, new THREE.LineBasicMaterial({ color: 0x3c4a4d }));
  escena.add(bordes);
  G.duenio = new Int32Array(n).fill(-1);
  G.previo = null;
  ponVista("iso");
  $("#vacio").hidden = true;
  $("#vista-botones").hidden = false;
  pintaTodo();
}

function ponVista(v) {
  if (!G.malla) return;
  const s = G.malla.geometry.boundingSphere;
  const r = $("#vista").getBoundingClientRect(), c = $("#controles");
  const libre = r.width - (c && !c.hidden ? c.getBoundingClientRect().width + 10 : 0);
  const d = 1.15 * s.radius / Math.sin((camara.fov * Math.PI) / 360) / Math.min(1, libre / Math.max(r.height, 1));
  const dir = { iso: [1, -1, 0.8], x: [1, 0, 0], y: [0, -1, 0], z: [0, 0.0001, 1] }[v];
  control.target.copy(s.center);
  camara.position.copy(s.center).add(new THREE.Vector3(...dir).normalize().multiplyScalar(d));
  camara.near = s.radius / 50; camara.far = s.radius * 20;
  camara.updateProjectionMatrix();
  if (ejes) escena.remove(ejes);
  G.malla.geometry.computeBoundingBox();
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

function colorea(i, c) {
  const a = G.malla.geometry.attributes.color.array;
  for (let v = 0; v < 3; v++) a.set(c, 9 * i + 3 * v);
}
function pintaTodo() {
  if (!G.malla) return;
  for (let i = 0; i < G.tri; i++) colorea(i, COLOR.base);
  G.duenio.fill(-1);
  E.condiciones.forEach((c, k) => { for (const t of c.triangulos) if (t < G.tri) { G.duenio[t] = k; colorea(t, COLOR[c.tipo]); } });
  if (G.previo) for (const t of G.previo) if (G.duenio[t] < 0) colorea(t, COLOR.previo);
  G.malla.geometry.attributes.color.needsUpdate = true;
  pintaFlechas();
  pintaMarcas();
  actualizaEscena();
}
/* Caras de apoyos y cargas encima de los resultados (solo esas caras del STL). */
function pintaMarcas() {
  if (marcas) { escena.remove(marcas); marcas.geometry.dispose(); marcas = null; }
  if (!G.malla) return;
  const pos = G.malla.geometry.attributes.position.array, p = [], c = [];
  for (const x of E.condiciones) for (const t of x.triangulos) if (t < G.tri) { p.push(...pos.slice(9 * t, 9 * t + 9)); for (let v = 0; v < 3; v++) c.push(...COLOR[x.tipo]); }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.Float32BufferAttribute(p, 3));
  g.setAttribute("color", new THREE.Float32BufferAttribute(c, 3));
  marcas = new THREE.Mesh(g, new THREE.MeshBasicMaterial({ vertexColors: true, transparent: true, opacity: 0.55, depthWrite: false, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2, side: THREE.DoubleSide }));
  escena.add(marcas);
}

/* Qué se ve según el paso: el STL para elegir caras, la malla en el paso 2 y los resultados en el 5. */
function visorActivo() {
  if (E.paso === 2 && cargado.malla) return VM;
  if (E.paso === 5 && cargado.resultados) return VR;
  return null;
}
function actualizaEscena() {
  const v = visorActivo();
  VM.visible(v === VM); VR.visible(v === VR);
  if (G.malla) G.malla.visible = !v;
  if (bordes) bordes.visible = !v;
  const verCond = !v || (v === VR && E.verCondiciones);
  flechas.visible = verCond;
  if (marcas) marcas.visible = v === VR && E.verCondiciones;
  if ($("#controles").hidden !== !v) { $("#controles").hidden = !v; ajusta(); }
  $("#leyenda").hidden = !v;
  if (!v) { $("#sonda").hidden = true; VM.ponMarca(null); VR.ponMarca(null); }
  $("#ayuda-vista").hidden = !(G.malla && (E.paso === 3 || v));
  $("#ayuda-vista").textContent = E.paso === 3 ? "Clic: añadir cara · Clic derecho: quitar · Arrastrar: girar · Rueda: zoom"
    : "Clic: ver valores en ese punto · Arrastrar: girar · Rueda: zoom";
  dibuja();
}
async function cargaVisores() {
  if (E.mallaEstado.lista && E.caso) {
    const clave = `${E.caso}:${JSON.stringify(E.mallaEstado.meta)}`;
    if (cargado.malla !== clave) {
      try { await VM.cargar(`/api/malla_bin?nombre=${encodeURIComponent(E.caso)}`); cargado.malla = clave; } catch { cargado.malla = null; }
    }
  } else cargado.malla = null;
  const web = E.resultado?.web;
  if (web) {
    const clave = `${web}:${E.resultado.tets}:${E.resultado.flecha_mm}`;
    if (cargado.resultados !== clave) {
      VR.opc.objetivo = E.resultado.fos_objetivo;
      if (VR.opc.umbral.activo === false) VR.opc.umbral.valor = E.resultado.fos_objetivo;
      try { await VR.cargar(`${web}?t=${Date.now()}`); cargado.resultados = clave; } catch { cargado.resultados = null; }
    }
  } else cargado.resultados = null;
  actualizaEscena();
}

/* Cara alrededor de un triángulo: crece mientras el pliegue con el vecino y el giro respecto al
   triángulo inicial queden bajo los dos umbrales. */
function region(semilla) {
  const cv = Math.cos(E.anguloVecino * Math.PI / 180), cs = Math.cos(E.anguloSemilla * Math.PI / 180);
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
function areaDe(c) { let a = 0; for (const t of c.triangulos) a += G.area[t] || 0; return a; }
function normalMedia(c) {
  const m = [0, 0, 0];
  for (const t of c.triangulos) for (let k = 0; k < 3; k++) m[k] += G.normal[3 * t + k] * G.area[t];
  const l = Math.hypot(...m) || 1;
  return m.map((x) => x / l);
}
function vectorDe(c) {
  const f = Number(c.fuerza) || 0;
  if (c.direccion === "dentro" || c.direccion === "fuera") {
    const s = c.direccion === "dentro" ? -1 : 1;
    return normalMedia(c).map((x) => +(s * f * x).toFixed(4));
  }
  const eje = { "+X": [1, 0, 0], "-X": [-1, 0, 0], "+Y": [0, 1, 0], "-Y": [0, -1, 0], "+Z": [0, 0, 1], "-Z": [0, 0, -1] }[c.direccion];
  return eje.map((x) => x * f);
}
function pintaFlechas() {
  flechas.clear();
  if (!G.malla) return;
  const pos = G.malla.geometry.attributes.position.array, R = G.malla.geometry.boundingSphere.radius;
  for (const c of E.condiciones) {
    if (c.tipo !== "carga" || !c.triangulos.length || !(c.fuerza > 0)) continue;
    const q = [0, 0, 0]; let A = 0;
    for (const t of c.triangulos) { for (let k = 0; k < 3; k++) q[k] += G.area[t] * (pos[9 * t + k] + pos[9 * t + 3 + k] + pos[9 * t + 6 + k]) / 3; A += G.area[t]; }
    const d = new THREE.Vector3(...vectorDe(c)).normalize(), L = R * 0.4;
    const o = new THREE.Vector3(q[0] / A, q[1] / A, q[2] / A);
    if (c.direccion === "dentro") o.sub(d.clone().multiplyScalar(L));
    flechas.add(new THREE.ArrowHelper(d, o, L, 0xa32d2d, L * 0.28, L * 0.14));
  }
}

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
  if (E.paso !== 3 || E.activa === null) return;
  const t = trianguloEn(e);
  if (t < 0) return;
  const c = E.condiciones[E.activa], reg = region(t);
  if (desde[2] === 2) c.triangulos = c.triangulos.filter((x) => !reg.has(x));
  else {
    const ya = new Set(c.triangulos);
    for (const x of reg) if (G.duenio[x] < 0 || G.duenio[x] === E.activa) ya.add(x);
    c.triangulos = [...ya];
  }
  G.previo = null;
  cambioConfig(); pintaTodo(); pinta();
});
let pendiente = null;
lienzo.addEventListener("pointermove", (e) => {
  if (E.paso !== 3 || E.activa === null || !G.malla || e.buttons) return;
  if (G.tri > 300000 || pendiente) return;
  pendiente = requestAnimationFrame(() => {
    pendiente = null;
    const t = trianguloEn(e);
    const nuevo = t >= 0 ? region(t) : null;
    G.previo = nuevo;
    pintaTodo();
  });
});
lienzo.addEventListener("pointerleave", () => { if (G.previo) { G.previo = null; pintaTodo(); } });

/* ---------- Estado de los pasos ---------- */
const tick1 = () => !!(E.stl && E.gcode && E.comparacion && (E.comparacion.estado !== "dudoso" || E.dudosoAceptado));
const tick2 = () => tick1() && E.mallaEstado.lista;
function problemas3() {
  const p = [];
  if (!E.condiciones.some((c) => c.tipo === "apoyo" && c.triangulos.length)) p.push("Falta al menos un apoyo con caras.");
  if (!E.condiciones.some((c) => c.tipo === "carga" && c.triangulos.length)) p.push("Falta al menos una carga con caras.");
  for (const c of E.condiciones) {
    if (!c.triangulos.length) p.push(`${c.nombre} no tiene caras.`);
    else if (c.tipo === "carga" && !(c.fuerza > 0)) p.push(`${c.nombre} necesita una fuerza mayor que 0.`);
  }
  return p;
}
const tick3 = () => tick1() && problemas3().length === 0;
const tick4 = () => tick2() && tick3() && E.revision.confirmada;
const tick5 = () => !!E.resultado && !E.desfasado;
const PASOS = [[1, "Archivos", tick1], [2, "Malla", tick2], [3, "Apoyos y cargas", tick3], [4, "Revisar", tick4], [5, "Resultados", tick5]];

function faltan() {
  if (!tick1()) return "Faltan los archivos.";
  if (!tick2()) return E.mallaEstado.en_marcha ? "Esperando a que termine la malla." : "Falta generar la malla.";
  if (!tick3()) return "Faltan apoyos o cargas.";
  if (!tick4()) return "Falta confirmar la revisión.";
  return "";
}
function cambioConfig() {
  E.revision.confirmada = false;
  if (E.resultado) E.desfasado = true;
  guardar();
}
let tGuardar = null;
function estadoGuardable(extra = {}) {
  const c = E.condiciones.map((x) => ({ ...x, area: G.area ? areaDe(x) : 0, vector_N: x.tipo === "carga" && x.triangulos.length ? vectorDe(x) : null }));
  return { condiciones: c, revision: E.revision, malla: E.malla, dudosoAceptado: E.dudosoAceptado, anguloVecino: E.anguloVecino, anguloSemilla: E.anguloSemilla, desfasado: E.desfasado, ...extra };
}
function guardar(despues) {
  if (!E.caso) return;
  clearTimeout(tGuardar);
  $("#guardado").textContent = "Guardando…";
  tGuardar = setTimeout(async () => {
    await api(`/api/guardar?nombre=${encodeURIComponent(E.caso)}`, estadoGuardable());
    $("#guardado").textContent = "Guardado";
    if (despues) await despues();
  }, 250);
}
async function api(ruta, cuerpo) {
  const r = await fetch(ruta, cuerpo === undefined ? {} : { method: "POST", headers: { "X-Laminax": "1" }, body: cuerpo instanceof ArrayBuffer ? cuerpo : JSON.stringify(cuerpo) });
  const d = await r.json();
  if (!r.ok) throw new Error(d.error || "No se pudo completar la operación.");
  return d;
}

/* ---------- Paneles ---------- */
function htmlPasos() {
  return PASOS.map(([n, t, f]) => `<button class="paso ${E.paso === n ? "activo" : ""} ${f() ? "hecho" : ""}" data-paso="${n}"><span class="marca">${f() ? "✓" : n}</span>${t}</button>`).join("")
    + `<div id="analizar-caja"><button class="principal" id="analizar" ${tick4() && !E.enMarcha && !E.mallaEstado.en_marcha ? "" : "disabled"}>${E.enMarcha ? "Analizando…" : E.resultado && !E.desfasado ? "Analizar de nuevo" : "Analizar"}</button><p>${esc(E.enMarcha ? E.pasoMotor : faltan())}</p></div>`;
}
function pinta() {
  $("#pasos").innerHTML = htmlPasos();
  ({ 1: panel1, 2: panel2, 3: panel3, 4: panel4, 5: panel5 })[E.paso]();
  pintaControles();
  actualizaEscena();
}
function pintaPasos() {
  $("#pasos").innerHTML = htmlPasos();
  const b = $("#confirmar");
  if (b) b.textContent = E.revision.confirmada ? "✓ Revisión confirmada" : "Confirmar revisión";
}

function panel1() {
  const zona = (tipo, tit, ext, dato) => `<label class="soltar ${dato ? "cargado" : ""}" data-tipo="${tipo}">
    <input type="file" accept="${ext}" data-tipo="${tipo}">${dato ? `✓ ${tit} cargado. Clic para cambiarlo.` : `${tit}: arrastra el archivo o haz clic`}</label>`;
  let h = `<h2>Archivos</h2>`;
  if (!E.caso) h += `<p class="pista">Crea un caso con «Nuevo caso» para empezar.</p>`;
  else {
    h += zona("stl", "STL", ".stl", E.stl) + zona("gcode", "G-code", ".gcode,.gco,.g", E.gcode);
    if (E.errorArchivo) h += `<div class="nota mal">${esc(E.errorArchivo)}</div>`;
    if (E.comparacion) {
      const c = E.comparacion, cl = { ok: "ok", aviso: "aviso", dudoso: "mal" }[c.estado];
      h += `<div class="nota ${cl}">${esc(c.mensaje)}</div>`;
      if (c.estado === "dudoso") h += `<div class="fila"><label><input type="checkbox" id="acepta" ${E.dudosoAceptado ? "checked" : ""}> Es la misma pieza, continuar</label></div>`;
    }
    if (E.stl) h += `<h3>Pieza (STL)</h3><dl class="datos"><dt>Tamaño</dt><dd>${E.stl.dimensiones_mm.map((x) => n1(x)).join(" × ")} mm</dd><dt>Triángulos</dt><dd>${E.stl.triangulos.toLocaleString("es-ES")}</dd><dt>Volumen</dt><dd>${n1(E.stl.volumen_mm3 / 1000)} cm³</dd></dl>`;
    if (E.gcode) {
      h += `<h3>Leído del G-code</h3>${datosGcode()}`;
      const g = E.gcode;
      if (!g.patron) h += `<div class="nota aviso">El G-code no declara el patrón de relleno: se deducirá de las trayectorias.</div>`;
      else if (!g.patron_exacto) h += `<div class="nota aviso">${esc(g.patron)} no tiene ley propia: se usará la de ${esc(g.celda || "rectilinear")}, la más parecida.</div>`;
    }
  }
  $("#panel").innerHTML = h;
}
const tiempo = (s) => (s >= 3600 ? `${Math.floor(s / 3600)} h ${String(Math.round((s % 3600) / 60)).padStart(2, "0")} min` : `${Math.round(s / 60)} min`);
function datosGcode() {
  const g = E.gcode;
  return `<dl class="datos">
    <dt>Patrón</dt><dd>${esc(g.patron || "No declarado")}</dd>
    ${g.relleno_pedido ? `<dt>Relleno pedido</dt><dd>${esc(g.relleno_pedido)}</dd>` : ""}
    ${g.paredes ? `<dt>Paredes</dt><dd>${esc(g.paredes)}</dd>` : ""}
    ${g.capas_sup ? `<dt>Capas sup. / inf.</dt><dd>${esc(g.capas_sup)} / ${esc(g.capas_inf ?? "—")}</dd>` : ""}
    ${g.altura_capa ? `<dt>Altura de capa</dt><dd>${esc(g.altura_capa)} mm</dd>` : ""}
    <dt>Envolvente impresa</dt><dd>${g.dimensiones_mm.map((x) => n1(x)).join(" × ")} mm</dd>
    <dt>Material depositado</dt><dd>${n1(g.volumen_mm3 / 1000)} cm³</dd>
    <dt>Masa</dt><dd>${g.masa_slicer_g ? `${n1(g.masa_slicer_g)} g (slicer)` : `${n1(g.masa_g)} g (estimada, PLA)`}</dd>
    ${g.tiempo_s ? `<dt>Tiempo de impresión</dt><dd>${tiempo(g.tiempo_s)}</dd>` : ""}
    <dt>Pared · piel · relleno</dt><dd>${n1(g.pared_pct, 0)} · ${n1(g.piel_pct, 0)} · ${n1(g.relleno_pct, 0)} %</dd></dl>`;
}

function estimaElementos() {
  if (!E.stl) return null;
  const w = 0.42, m = MODOS.find((x) => x[0] === E.malla.modo);
  const s = E.malla.modo === "personalizada" ? Number(E.malla.arista_mm) || 2.5 * w : m[3] * w;
  const tope = E.malla.modo === "personalizada" ? (E.malla.arista_mm ? Infinity : E.malla.tope) : m[4];
  return Math.min(4 * E.stl.volumen_mm3 / s ** 3, tope);
}
function panel2() {
  const M = E.malla, S = E.mallaEstado;
  let h = `<h2>Malla</h2>`;
  if (!tick1()) h += `<div class="nota aviso">Completa antes los archivos.</div>`;
  h += MODOS.map(([id, t, d]) => `<button class="opcion ${M.modo === id ? "activa" : ""}" data-modo="${id}"><b>${t}</b><small>${d}</small></button>`).join("");
  if (M.modo === "personalizada") h += `
    <div class="fila"><label for="m-arista">Arista en superficie (mm)</label><input id="m-arista" type="number" min="0.2" step="0.1" value="${M.arista_mm ?? ""}" placeholder="auto"></div>
    <div class="fila"><label for="m-tope">Tope de elementos</label><input id="m-tope" type="number" min="5000" step="10000" value="${M.tope}"></div>
    <div class="pista">El tope solo se aplica si dejas la arista en automático: con arista fija manda la arista.</div>
    <div class="fila"><label for="m-orden">Orden del elemento</label><select id="m-orden"><option value="2" ${M.orden === 2 ? "selected" : ""}>2 · cuadrático</option><option value="1" ${M.orden === 1 ? "selected" : ""}>1 · lineal, rápido</option></select></div>
    ${M.orden === 1 ? `<div class="nota aviso">El elemento lineal es demasiado rígido a flexión con pocas capas de elementos: úsalo solo para probar.</div>` : ""}`;
  const est = estimaElementos();
  if (est) h += `<p class="pista">Unos ${Math.round(est / 1000).toLocaleString("es-ES")} mil elementos (orientativo).</p>`;
  h += `<div class="fila"><label><input type="checkbox" id="m-conv" ${M.convergencia ? "checked" : ""}> Comprobar la malla al analizar: repite el cálculo con aristas ×1,5 y dice cuánto cambia (tarda más)</label></div>`;
  if (S.en_marcha) h += `<p>${esc(S.paso || "Mallando")}…</p><div class="barra"><i></i></div><p class="pista">Puedes seguir eligiendo apoyos y cargas mientras se malla.</p>`;
  else h += `<button class="principal" id="mallar" ${tick1() && !E.enMarcha ? "" : "disabled"}>${S.lista ? "Volver a mallar" : "Generar malla"}</button>`;
  if (S.error) h += `<div class="nota mal">No se pudo mallar.</div><pre>${esc(S.error)}</pre>`;
  if (S.lista && S.meta) {
    const m = S.meta;
    h += `<h3>Malla generada</h3><dl class="datos">
      <dt>Elementos</dt><dd>${m.n_tets.toLocaleString("es-ES")} tetraedros, orden ${m.orden_elemento}</dd>
      <dt>Arista en superficie</dt><dd>${n1(m.arista_superficie_mm, 2)} mm</dd>
      <dt>Tamaño medio</dt><dd>${n1(m.h_mm, 2)} mm</dd>
      <dt>Calidad mínima · media</dt><dd>${n1(m.calidad_min, 2)} · ${n1(m.calidad_media, 2)}</dd>
      <dt>Elementos de baja calidad</dt><dd>${n1(m.pct_calidad_baja, 1)} %</dd>
      <dt>Escala del STL</dt><dd>×${n1(m.escala_stl, 3)}</dd>
      <dt>Ajuste STL–G-code</dt><dd>${n1(m.alineacion_mm, 2)} mm · ${n1(m.alineacion_deg, 1)}°</dd>
      <dt>Material sobre el volumen</dt><dd>${n1(100 * m.densidad_pieza, 1)} %</dd>
      <dt>Densidad del relleno</dt><dd>${n1(100 * m.rho_relleno, 1)} %</dd>
      <dt>Anchura de cordón</dt><dd>${n1(m.w_cordon_mm, 2)} mm</dd></dl>
      <p class="pista">Calidad: 1 es un tetraedro regular. Por debajo de 0,2 el elemento está aplastado; unos pocos no afectan al resultado.</p>`;
    if (m.alineacion_ambigua) h += `<div class="nota aviso">La pieza es casi simétrica: el giro entre STL y G-code es ambiguo. Comprueba en «Material leído» que paredes y relleno caen donde tocan.</div>`;
  }
  $("#panel").innerHTML = h;
}

function panel3() {
  const cond = (c, k) => `<div class="cond ${E.activa === k ? "activa" : ""}" data-cond="${k}" role="button" tabindex="0">
    <div class="cond-cab"><span class="punto" style="background:var(${c.tipo === "apoyo" ? "--azul" : "--rojo"})"></span>${esc(c.nombre)}
    <span class="cond-area">${c.triangulos.length ? n1(areaDe(c)) + " mm²" : "sin caras"}</span>
    <button class="mini" data-borrar="${k}" aria-label="Eliminar ${esc(c.nombre)}">×</button></div>
    ${c.tipo === "carga" && E.activa === k ? `
      <div class="fila"><label for="fuerza">Fuerza (N)</label><input id="fuerza" type="number" min="0" step="1" value="${c.fuerza ?? ""}" placeholder="250"></div>
      <div class="pista">Dirección</div>
      <div class="ejes">${["dentro", "fuera"].map((d) => `<button class="mini ${c.direccion === d ? "activo" : ""}" data-dir="${d}">${d === "dentro" ? "Empuja la cara" : "Tira de la cara"}</button>`).join("")}<span></span>
      ${["+X", "+Y", "+Z", "-X", "-Y", "-Z"].map((d) => `<button class="mini ${c.direccion === d ? "activo" : ""}" data-dir="${d}">${d}</button>`).join("")}</div>` : ""}</div>`;
  const apoyos = E.condiciones.map((c, k) => [c, k]).filter(([c]) => c.tipo === "apoyo");
  const cargas = E.condiciones.map((c, k) => [c, k]).filter(([c]) => c.tipo === "carga");
  const p = problemas3();
  $("#panel").innerHTML = `<h2>Apoyos y cargas</h2>
    ${tick1() ? "" : `<div class="nota aviso">Completa antes los archivos.</div>`}
    ${E.mallaEstado.en_marcha ? `<div class="nota">Mallando en segundo plano…</div>` : ""}
    <h3>Apoyos (empotrados)</h3>${apoyos.map(([c, k]) => cond(c, k)).join("")}
    <button data-nueva="apoyo">Añadir apoyo</button>
    <h3>Cargas</h3>${cargas.map(([c, k]) => cond(c, k)).join("")}
    <button data-nueva="carga">Añadir carga</button>
    <h3>Cómo se selecciona una cara</h3>
    <div class="rango-et"><label for="ang-v">Pliegue máximo entre triángulos</label><span>${E.anguloVecino}°</span></div>
    <input id="ang-v" type="range" min="1" max="60" step="1" value="${E.anguloVecino}">
    <div class="pista">Bájalo si se seleccionan caras de más; súbelo para seguir una superficie curva.</div>
    <div class="rango-et"><label for="ang-s">Giro máximo desde el punto pinchado</label><span>${E.anguloSemilla}°</span></div>
    <input id="ang-s" type="range" min="1" max="180" step="1" value="${E.anguloSemilla}">
    <div class="pista">Evita que la selección dé la vuelta a un redondeo. 180° lo desactiva.</div>
    ${E.activa === null ? `<div class="nota aviso">Elige o añade un apoyo o una carga para poder pinchar.</div>` : ""}
    ${p.length && tick1() ? `<div class="nota aviso">${p.map(esc).join("<br>")}</div>` : tick3() ? `<div class="nota ok">Listo: apoyos y cargas definidos.</div>` : ""}`;
}

function avisosRevision() {
  const a = [];
  for (const c of E.condiciones) {
    const A = areaDe(c);
    if (c.tipo === "carga" && A > 0 && A < 3) a.push(["aviso", `${c.nombre} se reparte en solo ${n1(A)} mm²: casi una carga puntual. La zona de alrededor no será fiable.`]);
    if (c.tipo === "carga" && A > 0 && c.fuerza / A > 30) a.push(["aviso", `${c.nombre} ejerce ${n1(c.fuerza / A)} MPa sobre su cara: la presión es alta para PLA. Revisa la fuerza o la zona.`]);
    if (c.tipo === "apoyo" && A > 0 && A < 3) a.push(["aviso", `${c.nombre} ocupa solo ${n1(A)} mm²: la tensión alrededor de un apoyo tan pequeño no será fiable.`]);
  }
  if (E.comparacion?.estado === "aviso") a.push(["aviso", E.comparacion.mensaje]);
  if (E.comparacion?.estado === "dudoso") a.push(["mal", "Has indicado que STL y G-code son la misma pieza aunque sus dimensiones no encajan. Si no lo son, el resultado no servirá."]);
  if (G.tri > 500000) a.push(["aviso", "El STL tiene muchos triángulos: la selección y el análisis irán más lentos."]);
  if (E.malla.modo === "rapida") a.push(["aviso", "La malla es rápida (borrador): el FoS es orientativo."]);
  return a;
}
function panel4() {
  const R = E.revision;
  const fila = (c) => `<dt>${esc(c.nombre)}</dt><dd>${c.tipo === "carga" ? `${n1(c.fuerza, 0)} N · ` : ""}${n1(areaDe(c))} mm²</dd>`;
  const a = avisosRevision();
  const m = MODOS.find((x) => x[0] === E.malla.modo);
  $("#panel").innerHTML = `<h2>Revisar</h2>
    ${tick2() && tick3() ? "" : `<div class="nota aviso">Completa antes los pasos anteriores.</div>`}
    <dl class="datos">${E.condiciones.map(fila).join("")}
      <dt>Malla</dt><dd>${m[1]}${E.mallaEstado.meta ? ` · ${E.mallaEstado.meta.n_tets.toLocaleString("es-ES")} elementos` : ""}</dd></dl>
    <h3>Ajustes</h3>
    <div class="fila"><label for="mat">Material</label><select id="mat">${E.materiales.map((x) => `<option ${x === R.material ? "selected" : ""}>${esc(x)}</option>`).join("")}</select></div>
    <div class="fila"><label for="fos">FoS objetivo</label><input id="fos" type="number" min="1" step="0.1" value="${R.fos_objetivo}"></div>
    <div class="fila"><label for="cli">Cliente (para el informe)</label><input id="cli" type="text" value="${esc(R.cliente)}" style="width:130px"></div>
    <h3>Comprobaciones</h3>
    ${a.length ? a.map(([c, t]) => `<div class="nota ${c}">${esc(t)}</div>`).join("") : `<div class="nota ok">Sin avisos.</div>`}
    <div class="nota aviso">El análisis es lineal y estático: no cubre pandeo, fluencia con carga mantenida ni fatiga.</div>
    <button class="principal" id="confirmar" ${tick2() && tick3() ? "" : "disabled"}>${R.confirmada ? "✓ Revisión confirmada" : "Confirmar revisión"}</button>`;
}

const fm = (x) => (x >= 14.995 ? "≥ 15" : n1(x, 2));
function panel5() {
  const r = E.resultado;
  let h = `<h2>Resultados</h2>`;
  if (E.enMarcha) h += `<p>${esc(E.pasoMotor)}…</p><div class="barra"><i></i></div><button id="cancelar">Cancelar</button>`;
  if (E.error) h += `<div class="nota mal">El análisis no terminó.</div><pre>${esc(E.error)}</pre>`;
  if (!r && !E.enMarcha && !E.error) h += `<p class="pista">Todavía no hay resultados. Completa los pasos y pulsa «Analizar».</p>`;
  if (r) {
    if (E.desfasado) h += `<div class="nota aviso">Has cambiado algo desde este análisis: estos resultados ya no corresponden.</div>`;
    const obj = r.fos_objetivo;
    const cl = (x) => (x < 1 ? "mal" : x >= obj ? "ok" : "");
    h += `<div class="veredicto ${r.clase}">${esc(r.veredicto)}<small>objetivo FoS ${n1(obj, 1)}</small></div>
      <div class="metricas">
      <div class="metrica ${cl(r.fos_paredes)}"><small>FoS paredes y pieles</small><b>${fm(r.fos_paredes)}</b></div>
      <div class="metrica ${cl(r.fos_relleno)}"><small>FoS relleno</small><b>${fm(r.fos_relleno)}</b></div>
      <div class="metrica"><small>Flecha máxima</small><b>${n1(r.flecha_mm, 2)} mm</b></div>
      <div class="metrica"><small>Primer fallo local</small><b>${n1(r.rotura_N, 0)} N</b></div></div>
      <p class="pista">${esc(r.modo_fallo)}.</p>
      <details class="ayuda"><summary>Cómo leer el FoS</summary>
        <p><b>FoS = cuántas veces más carga aguanta la pieza antes de que empiece a romper.</b> Con ${n1(r.fos, 2)}, la pieza empieza a fallar hacia ${n1(r.rotura_N, 0)} N (${n1(r.fos, 2)} × ${n1(r.carga_N, 0)} N). 1 significa que rompe justo con esta carga; 2, que aguanta el doble.</p>
        <p><b>Dos números porque hay dos materiales.</b> Paredes y pieles son plástico macizo; el relleno es una red de líneas finas, más débil. Si el relleno falla antes, la pieza se daña por dentro pero las paredes aún la sostienen: por eso el veredicto mira las paredes para decir si aguanta y el relleno para poner reservas.</p>
        <p><b>Veredicto</b> con objetivo ${n1(r.fos_objetivo, 1)}: APTA si las paredes llegan al objetivo y el relleno también; CON RESERVAS si las paredes llegan pero el relleno no; NO APTA si las paredes no llegan.</p>
        <p><b>El mapa y el número no coinciden, y es a propósito.</b> El mapa da el valor de cada elemento. En esquinas vivas o pegado a los apoyos la tensión se dispara en un punto, pero una grieta necesita un tamaño mínimo para empezar; por eso el número de la pieza promedia en un radio de ${n1(r.radio_critico_mm ?? 0, 2)} mm (unos 2,5 cordones). Una mancha roja diminuta no es una rotura; una zona roja amplia, sí.</p>
        <p><b>Lo que no cubre:</b> es rotura estática a corto plazo. Con carga mantenida (fluencia), repetida (fatiga) o piezas esbeltas a compresión (pandeo) hace falta más margen.</p>
      </details>`;
    for (const a of r.alertas) h += `<div class="nota ${a.startsWith("CRÍTICO") ? "mal" : "aviso"}">${esc(a)}</div>`;
    const sec = (t, cuerpo, abierta = false) => `<details ${abierta ? "open" : ""}><summary>${t}</summary>${cuerpo}</details>`;
    const dl = (filas) => `<dl class="datos">${filas.filter(Boolean).map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("")}</dl>`;
    h += sec("Resumen", dl([
      ["Carga aplicada", `${n1(r.carga_N, 0)} N`],
      ["Primer fallo local", `${n1(r.rotura_N, 0)} N (×${n1(r.fos, 2)} la carga)`],
      r.rigidez_N_mm && ["Rigidez aparente", `${n1(r.rigidez_N_mm, 0)} N/mm`],
      ["Von Mises máx. · p99", `${n1(r.vm_max, 1)} · ${n1(r.vm_p99 ?? 0, 1)} MPa`],
      r.fos_pico !== null && r.fos_pico !== undefined && ["FoS local mínimo", fm(r.fos_pico)],
      r.fos_apoyos !== null && ["FoS junto a los apoyos", `${fm(r.fos_apoyos)} (apoyo ideal)`],
      r.punto_critico && ["Punto crítico", `(${r.punto_critico.map((x) => n1(x, 1)).join("; ")}) mm`],
    ]) + (r.punto_critico ? `<button id="ir-critico" class="mini">Ir al punto crítico</button>` : ""), true);
    if (E.gcode) h += sec("Pieza leída del G-code", datosGcode() + dl([
      ["Patrón usado", `${esc(r.patron)} (${esc(r.patron_fuente || "")})`],
      r.angulo_relleno !== null && ["Ángulo del relleno", `${n1(r.angulo_relleno, 0)}°`]]));
    h += sec("Caso de carga", dl([
      ...E.condiciones.map((c) => [esc(c.nombre), c.tipo === "carga" ? `${n1(c.fuerza, 0)} N sobre ${n1(areaDe(c))} mm²` : `empotrado, ${n1(areaDe(c))} mm²`]),
      ["Reacción en los apoyos", `${n1(r.equilibrio.reaccion_total_N ?? 0, 1)} N`],
      ["Equilibrio", r.equilibrio.equilibrio_ok ? "correcto" : "revisar"]]));
    const cv = r.convergencia;
    h += sec("Malla y convergencia", dl([
      ["Elementos", `${r.tets.toLocaleString("es-ES")}`], ["Tipo", esc(r.tipo_elemento)], ["Tamaño medio", `${n1(r.h_mm, 2)} mm`],
      r.calidad_malla && ["Jacobiano mín · medio", `${n1(r.calidad_malla.jacobiano_escalado_min, 2)} · ${n1(r.calidad_malla.jacobiano_escalado_media, 2)}`],
      cv?.ok && ["Con aristas ×1,5", `flecha ${n1(cv.variacion_despl_pct, 1)} %, FoS ${n1(cv.variacion_fos_pct, 1)} % (${cv.tets_gruesa.toLocaleString("es-ES")} elementos)`],
      cv && !cv.ok && ["Con aristas ×1,5", "no se pudo mallar"],
      !cv && ["Convergencia", "no comprobada (actívala en el paso Malla)"]]));
    h += sec("Calidad y límites", dl([
      ["Ajuste STL–G-code", `${n1(r.alineacion_mm ?? 0, 2)} mm · ${n1(r.alineacion_deg ?? 0, 1)}°`],
      ["Solver", `${esc(r.solver.metodo)}, ${r.solver.iteraciones ?? "—"} iteraciones`],
      ["Motor", `v${esc(r.version)}`]])
      + `<p class="pista">Análisis lineal y estático a corto plazo. No cubre pandeo, fluencia con carga mantenida ni fatiga: para esos casos hace falta más margen. Los apoyos son ideales (empotrados): la tensión pegada a ellos no es fiable.</p>`);
    h += `<h3>Descargar</h3><div class="botonera">
      ${r.pdf ? `<a class="boton" href="${r.pdf}" target="_blank" rel="noopener">Informe PDF</a>` : ""}
      ${r.vtu ? `<a class="boton" href="${r.vtu}" download="${esc(E.caso)}.vtu">ParaView (.vtu)</a>` : ""}
      <a class="boton" href="${r.csv}" download>CSV</a>
      <button id="captura">Captura PNG</button></div>`;
    if (!r.web) h += `<div class="nota aviso">Este análisis es anterior al visor 3D: vuelve a analizar para ver los campos.</div>`;
  }
  $("#panel").innerHTML = h;
}

/* ---------- Controles de la vista (pasos 2 y 5) ---------- */
function pintaControles() {
  const V = visorActivo(), caja = $("#controles");
  if (!V) { caja.innerHTML = ""; return; }
  const o = V.opc, c = V.info(o.campo), esFoS = V.esFoS(), cat = !!c.categorias;
  const grupos = [...new Set(V.campos().map((x) => x.grupo))];
  const opciones = grupos.map((g) => `<optgroup label="${esc(g)}">${V.campos().filter((x) => x.grupo === g).map((x) => `<option value="${x.id}" ${x.id === o.campo ? "selected" : ""}>${esc(x.nombre)}</option>`).join("")}</optgroup>`).join("");
  const [a, b] = V.rango();
  const umax = V.U ? V.rangoDatos("u", "mag")[1] : 0;
  const kmax = umax > 0 ? Math.max(1, Math.round(0.4 * V.radio / umax)) : 1;
  caja.innerHTML = `<details open><summary>Vista</summary>
    <label class="et">Campo<select id="v-campo">${opciones}</select></label>
    ${c.comp === 3 ? `<label class="et">Componente<select id="v-comp">${[["mag", "Magnitud"], [0, "X"], [1, "Y"], [2, "Z"]].map(([v, t]) => `<option value="${v}" ${String(o.comp) === String(v) ? "selected" : ""}>${t}</option>`).join("")}</select></label>` : ""}
    ${cat ? "" : `<div class="et">Color</div>
    <select id="v-escala">${esFoS ? `<option value="objetivo" ${o.escala === "objetivo" ? "selected" : ""}>Bandas del objetivo</option>` : ""}<option value="continua" ${V.modoEscala() === "continua" ? "selected" : ""}>Continua</option><option value="bandas" ${o.escala === "bandas" ? "selected" : ""}>Por bandas</option></select>`}
    ${cat || V.modoEscala() === "objetivo" ? "" : `<div class="et">Rango de color</div>
    <select id="v-rango"><option value="auto" ${o.rango === "auto" ? "selected" : ""}>Auto (toda la pieza)</option><option value="visible" ${o.rango === "visible" ? "selected" : ""}>Auto (lo visible)</option><option value="manual" ${o.rango === "manual" ? "selected" : ""}>Manual</option></select>
    <div class="dos"><input id="v-min" type="number" step="any" value="${+nEje(a, a, b).replace(/\./g, "").replace(",", ".")}" ${o.rango === "manual" ? "" : "disabled"} aria-label="Mínimo"><span>a</span><input id="v-max" type="number" step="any" value="${+nEje(b, a, b).replace(/\./g, "").replace(",", ".")}" ${o.rango === "manual" ? "" : "disabled"} aria-label="Máximo"></div>
    ${o.escala === "bandas" ? `<label class="et fila-et">Nº de bandas<input id="v-bandas" type="number" min="2" max="32" value="${o.bandas}"></label>` : ""}
    <select id="v-paleta">${[["laminax", "Frío a cálido"], ["arcoiris", "Arcoíris (ParaView)"], ["viridis", "Viridis"], ["grises", "Grises (imprimir)"]].map(([v, t]) => `<option value="${v}" ${o.paleta === v ? "selected" : ""}>${t}</option>`).join("")}</select>
    <label class="chk"><input type="checkbox" id="v-log" ${o.log ? "checked" : ""} ${a > 0 ? "" : "disabled"}> Escala logarítmica</label>
    <label class="chk"><input type="checkbox" id="v-fuera" ${o.fueraGris ? "checked" : ""}> Fuera de rango en gris</label>`}
    ${V.U ? `<div class="et">Deformada <span id="v-def-t">×${o.deformada}</span></div><input id="v-def" type="range" min="0" max="${kmax}" step="${Math.max(1, Math.round(kmax / 40))}" value="${o.deformada}">` : ""}
    <div class="et">Sección <button class="mini" id="v-sin-cortes">Quitar</button></div>
    ${["x", "y", "z"].map((e) => `<div class="corte"><span>${e.toUpperCase()}</span><input id="v-c${e}" type="range" min="0" max="1" step="0.005" value="${o.cortes[e].pos}" aria-label="Sección en ${e.toUpperCase()}"><button class="mini ${o.cortes[e].inv ? "activo" : ""}" id="v-i${e}" title="Quedarse con el otro lado" aria-label="Invertir la sección en ${e.toUpperCase()}">⇄</button></div>`).join("")}
    ${cat ? "" : `<label class="chk"><input type="checkbox" id="v-umb" ${o.umbral.activo ? "checked" : ""}> Mostrar solo donde</label>
    ${o.umbral.activo ? `<div class="dos"><select id="v-umbm"><option value="bajo" ${o.umbral.modo === "bajo" ? "selected" : ""}>es menor que</option><option value="sobre" ${o.umbral.modo === "sobre" ? "selected" : ""}>es mayor que</option></select><input id="v-umbv" type="number" step="any" value="${o.umbral.valor}"></div>` : ""}`}
    <label class="chk"><input type="checkbox" id="v-aris" ${o.verAristas ? "checked" : ""}> Aristas de la malla</label>
    ${V === VR ? `<label class="chk"><input type="checkbox" id="v-cond" ${E.verCondiciones ? "checked" : ""}> Apoyos y cargas</label>` : ""}
    </details>`;
  pintaLeyenda();
}
function pintaLeyenda() {
  const V = visorActivo(), l = V && V.leyenda(), caja = $("#leyenda");
  if (!l) { caja.innerHTML = ""; return; }
  if (l.items) caja.innerHTML = `<b>${esc(l.titulo)}</b><div class="items">${l.items.map(([c, t]) => `<span><i style="background:${c}"></i>${esc(t)}</span>`).join("")}</div>`;
  else caja.innerHTML = `<b>${esc(l.titulo)}</b><div class="barra-color" style="background:${l.gradiente}"></div><div class="marcas">${l.marcas.map((x) => `<span>${nEje(x, l.marcas[0], l.marcas[4])}</span>`).join("")}</div>`;
}
function pintaSonda() {
  const s = E.sonda, caja = $("#sonda");
  if (!s) { caja.hidden = true; return; }
  const V = visorActivo();
  const val = (f) => {
    if (f.c.categorias) return esc(f.c.categorias[Math.round(f.v)] ?? "—");
    if (Array.isArray(f.v)) return `${nv(Math.hypot(...f.v))} ${f.c.unidad} (${f.v.map((x) => nv(x, 2)).join("; ")})`;
    if (V.esFoS(f.c.id) && f.v >= 14.995) return "≥ 15";
    return `${nv(f.v)} ${f.c.unidad}`;
  };
  const principales = ["fos", "fos_paredes", "fos_relleno", "u", "vm", "s1", "s3", "fase", "vf_relleno", "theta", "calidad"];
  const filas = s.filas.filter((f) => principales.includes(f.c.id) || f.c.id === V.opc.campo);
  caja.innerHTML = `<button class="mini cerrar" id="sonda-cerrar" aria-label="Cerrar">×</button>
    <b>Punto (${s.punto.map((x) => n1(x, 1)).join("; ")}) mm</b><dl class="datos">${filas.map((f) => `<dt>${esc(f.c.nombre)}</dt><dd>${val(f)}</dd>`).join("")}</dl>
    <p class="pista">Elemento ${s.tet.toLocaleString("es-ES")}</p>`;
  caja.hidden = false;
}

/* ---------- Casos ---------- */
function nuevoNombre(tipo) {
  const n = E.condiciones.filter((c) => c.tipo === tipo).length + 1;
  return `${tipo === "apoyo" ? "Apoyo" : "Carga"} ${n}`;
}
async function refrescaSelector() {
  const l = await api("/api/casos");
  $("#selector-caso").innerHTML = `<option value="">Elegir caso…</option>` + l.map((n) => `<option ${n === E.caso ? "selected" : ""}>${esc(n)}</option>`).join("");
}
async function abreCaso(nombre) {
  Object.assign(E, { caso: nombre, stl: null, gcode: null, comparacion: null, condiciones: [], activa: null, resultado: null, error: null, desfasado: false, errorArchivo: null, dudosoAceptado: false, enMarcha: false, sonda: null,
    malla: { ...MALLA_DEF }, mallaEstado: { lista: false, en_marcha: false, meta: null, error: null, paso: "" },
    revision: { fos_objetivo: 2.0, material: "pla.json", cliente: "", confirmada: false } });
  cargado.malla = cargado.resultados = null;
  if (G.malla) { escena.remove(G.malla); G.malla = null; if (bordes) escena.remove(bordes); flechas.clear(); }
  VM.visible(false); VR.visible(false); dibuja();
  $("#vacio").hidden = false;
  const d = await api(`/api/caso?nombre=${encodeURIComponent(nombre)}`);
  E.caso = d.nombre; E.stl = d.stl; E.gcode = d.gcode; E.comparacion = d.comparacion;
  if (d.interfaz) {
    E.condiciones = d.interfaz.condiciones || [];
    Object.assign(E.revision, d.interfaz.revision || {});
    // Casos de antes del paso Malla: el nivel vivía en la revisión.
    const nivel = d.interfaz.revision?.nivel_malla;
    Object.assign(E.malla, d.interfaz.malla || (nivel ? { modo: { 2: "rapida", 3: "auto", 4: "fina" }[nivel] || "auto" } : {}));
    E.dudosoAceptado = !!d.interfaz.dudosoAceptado;
    E.desfasado = !!d.interfaz.desfasado;
    E.anguloVecino = d.interfaz.anguloVecino ?? E.anguloVecino;
    E.anguloSemilla = d.interfaz.anguloSemilla ?? E.anguloSemilla;
  }
  if (d.stl) cargaGeometria(await (await fetch(`/casos/${d.nombre}/pieza.stl`)).arrayBuffer());
  await sondeaMalla();
  await sondea();
  E.paso = !tick1() ? 1 : !tick2() ? 2 : !tick3() ? 3 : !tick4() ? 4 : 5;
  await refrescaSelector();
  await cargaVisores();
  pinta();
}
async function subir(tipo, archivo) {
  E.errorArchivo = null;
  $("#guardado").textContent = "Leyendo el archivo…";
  try {
    const d = await api(`/api/subir?tipo=${tipo}&nombre=${encodeURIComponent(E.caso)}`, await archivo.arrayBuffer());
    E.stl = d.stl; E.gcode = d.gcode; E.comparacion = d.comparacion;
    if (tipo === "stl") {
      for (const c of E.condiciones) c.triangulos = [];   // los índices ya no corresponden a la pieza nueva
      cargaGeometria(await (await fetch(`/casos/${E.caso}/pieza.stl?t=${Date.now()}`)).arrayBuffer());
    }
    E.dudosoAceptado = false;
    cambioMalla();
    $("#guardado").textContent = "Guardado";
  } catch (e) { E.errorArchivo = e.message; $("#guardado").textContent = ""; }
  pinta();
}
/* Cambiar archivos u opciones de malla cambia la huella del caso: la malla vieja ya no vale. */
function cambioMalla() {
  E.mallaEstado.lista = false;
  cargado.malla = null;
  cambioConfig();
  guardar(async () => { await sondeaMalla(); await cargaVisores(); pinta(); });
}
let tSondeo = null, tSondeoMalla = null;
async function sondea() {
  if (!E.caso) return;
  const p = await api(`/api/progreso?nombre=${encodeURIComponent(E.caso)}`);
  const antes = E.enMarcha;
  E.enMarcha = p.en_marcha; E.pasoMotor = p.paso; E.error = p.error;
  if (p.resultado) E.resultado = p.resultado;
  if (antes && !p.en_marcha && p.resultado) { E.desfasado = false; guardar(); await cargaVisores(); }
  clearTimeout(tSondeo);
  if (p.en_marcha) tSondeo = setTimeout(async () => { await sondea(); pinta(); }, 2000);
}
async function sondeaMalla() {
  if (!E.caso) return;
  const antes = E.mallaEstado.en_marcha;
  E.mallaEstado = await api(`/api/malla?nombre=${encodeURIComponent(E.caso)}`);
  if (antes && !E.mallaEstado.en_marcha) await cargaVisores();
  clearTimeout(tSondeoMalla);
  if (E.mallaEstado.en_marcha) tSondeoMalla = setTimeout(async () => { await sondeaMalla(); if (E.paso === 2 || E.paso === 4) pinta(); else pintaPasos(); }, 1500);
}
async function mallar() {
  clearTimeout(tGuardar);
  try {
    await api(`/api/guardar?nombre=${encodeURIComponent(E.caso)}`, estadoGuardable());
    await api(`/api/mallar?nombre=${encodeURIComponent(E.caso)}`, {});
    E.mallaEstado.error = null;
  } catch (e) { E.mallaEstado.error = e.message; }
  await sondeaMalla();
  pinta();
}

/* ---------- Eventos ---------- */
document.addEventListener("click", async (ev) => {
  const t = ev.target.closest("button,[data-cond]");
  if (!t) return;
  if (t.dataset.paso) {
    E.paso = +t.dataset.paso; G.previo = null; E.sonda = null; $("#sonda").hidden = true;
    // Al pasar a elegir apoyos sin malla, se malla en segundo plano mientras tanto.
    if (E.paso >= 3 && tick1() && !E.mallaEstado.lista && !E.mallaEstado.en_marcha && !E.enMarcha && !E.mallaEstado.error) await mallar();
    pintaTodo(); return pinta();
  }
  if (t.dataset.vista) return ponVista(t.dataset.vista);
  if (t.dataset.modo) { E.malla.modo = t.dataset.modo; cambioMalla(); return pinta(); }
  if (t.dataset.borrar !== undefined) {
    ev.stopPropagation();
    E.condiciones.splice(+t.dataset.borrar, 1); E.activa = null;
    cambioConfig(); pintaTodo(); return pinta();
  }
  if (t.dataset.nueva) {
    E.condiciones.push({ tipo: t.dataset.nueva, nombre: nuevoNombre(t.dataset.nueva), triangulos: [], fuerza: t.dataset.nueva === "carga" ? 100 : undefined, direccion: "dentro" });
    E.activa = E.condiciones.length - 1;
    cambioConfig(); return pinta();
  }
  if (t.dataset.dir) { E.condiciones[E.activa].direccion = t.dataset.dir; cambioConfig(); pintaFlechas(); dibuja(); return pinta(); }
  if (t.dataset.cond !== undefined) { if (E.activa !== +t.dataset.cond) { E.activa = +t.dataset.cond; pinta(); } return; }
  if (t.id === "nuevo-caso") { $("#nombre-dlg")?.remove(); return pideNombre(); }
  if (t.id === "confirmar") { E.revision.confirmada = true; guardar(); return pinta(); }
  if (t.id === "cancelar") { await api("/api/cancelar", {}); return; }
  if (t.id === "mallar") return mallar();
  if (t.id === "v-sin-cortes" || /^v-i[xyz]$/.test(t.id)) {
    const V = visorActivo(), c = V.opc.cortes;
    if (t.id === "v-sin-cortes") V.poner({ cortes: { x: { pos: 1, inv: false }, y: { pos: 1, inv: false }, z: { pos: 1, inv: false } } });
    else { const e = t.id.slice(-1), inv = !c[e].inv; V.poner({ cortes: { ...c, [e]: { inv, pos: inv ? 0 : 1 } } }); }
    return pintaControles();
  }
  if (t.id === "sonda-cerrar") { E.sonda = null; visorActivo()?.ponMarca(null); return pintaSonda(); }
  if (t.id === "ir-critico") {
    const p = E.resultado.punto_critico;
    miraA(p); VR.ponMarca(p);
    E.sonda = VR.valoresEn(VR.tetCercano(p), new THREE.Vector3(...p));
    return pintaSonda();
  }
  if (t.id === "captura") {
    dibuja();
    const a = document.createElement("a");
    a.href = render.domElement.toDataURL("image/png"); a.download = `${E.caso}_${VR.opc.campo}.png`; a.click();
    return;
  }
  if (t.id === "analizar") {
    clearTimeout(tGuardar);
    try {
      await api(`/api/guardar?nombre=${encodeURIComponent(E.caso)}`, estadoGuardable());
      await api(`/api/analizar?nombre=${encodeURIComponent(E.caso)}`, { material: E.revision.material, comprobar_malla: E.malla.convergencia });
      E.resultado = null; E.error = null; E.paso = 5; cargado.resultados = null;
      await sondea();
    } catch (e) { E.error = e.message; E.paso = 5; }
    pinta();
  }
});
function pideNombre() {
  const panel = $("#panel");
  panel.innerHTML = `<h2>Nuevo caso</h2><form id="form-nuevo"><div class="fila"><input id="nombre-nuevo" type="text" placeholder="soporte_motor" style="flex:1" autofocus></div><div id="err" class="nota mal" hidden></div><button class="principal">Crear</button></form>`;
  $("#form-nuevo").addEventListener("submit", async (e) => {
    e.preventDefault();
    const n = $("#nombre-nuevo").value.trim();
    if (!n) { $("#err").hidden = false; $("#err").textContent = "Pon un nombre al caso."; return; }
    await abreCaso(n);
  });
}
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
      const valor = V.esFoS() ? o.objetivo : V.info(o.campo).id === "calidad" ? 0.2 : +((a + b) / 2).toPrecision(3);
      V.poner({ umbral: { activo: t.checked, modo: o.umbral.modo, valor: o.umbral.activo ? o.umbral.valor : valor } }); break;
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
document.addEventListener("input", (ev) => {
  const t = ev.target;
  if (["v-def", "v-cx", "v-cy", "v-cz", "v-min", "v-max", "v-umbv", "v-bandas"].includes(t.id)) return controlVista(t);
  if (t.id === "ang-v" || t.id === "ang-s") {
    if (t.id === "ang-v") E.anguloVecino = +t.value; else E.anguloSemilla = +t.value;
    t.previousElementSibling.lastElementChild.textContent = `${t.value}°`;
    guardar();
  } else if (t.id === "fuerza") { E.condiciones[E.activa].fuerza = parseFloat(t.value); cambioConfig(); pintaFlechas(); dibuja(); pintaPasos(); }
  else if (t.id === "fos") { E.revision.fos_objetivo = parseFloat(t.value) || 2; cambioConfig(); pintaPasos(); }
  else if (t.id === "cli") { E.revision.cliente = t.value; guardar(); }
});
document.addEventListener("change", async (ev) => {
  const t = ev.target;
  if (t.id?.startsWith("v-") && !["v-def", "v-cx", "v-cy", "v-cz", "v-min", "v-max", "v-umbv", "v-bandas"].includes(t.id)) return controlVista(t);
  if (t.id === "selector-caso" && t.value) return abreCaso(t.value);
  if (t.matches('input[type=file]') && t.files[0]) return subir(t.dataset.tipo, t.files[0]);
  if (t.id === "acepta") { E.dudosoAceptado = t.checked; cambioConfig(); return pinta(); }
  if (t.id === "mat") { E.revision.material = t.value; cambioConfig(); return pinta(); }
  if (t.id === "m-arista") { const v = parseFloat(t.value); E.malla.arista_mm = v > 0 ? v : null; cambioMalla(); return pinta(); }
  if (t.id === "m-tope") { E.malla.tope = Math.max(5000, Math.round(+t.value) || 150000); cambioMalla(); return pinta(); }
  if (t.id === "m-orden") { E.malla.orden = +t.value; cambioMalla(); return pinta(); }
  if (t.id === "m-conv") { E.malla.convergencia = t.checked; return guardar(); }
});
for (const ev of ["dragover", "drop"]) document.addEventListener(ev, (e) => {
  const z = e.target.closest?.(".soltar");
  e.preventDefault();
  if (ev === "drop" && z && e.dataTransfer.files[0]) subir(z.dataset.tipo, e.dataTransfer.files[0]);
});

(async () => {
  ajusta();
  try { E.materiales = await api("/api/materiales"); } catch { /* se queda con pla.json */ }
  await refrescaSelector();
  pinta();
})();
