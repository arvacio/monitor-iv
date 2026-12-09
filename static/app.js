"use strict";

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];

// ================================================================ utilidades
async function api(ruta, opciones = {}) {
  const r = await fetch(ruta, {
    cache: "no-store",
    ...opciones,
    headers: { "Content-Type": "application/json", ...(opciones.headers || {}) },
  });
  let datos = null;
  try { datos = await r.json(); } catch { datos = null; }
  if (!r.ok) throw new Error(textoError(datos) || `Error ${r.status}`);
  return datos;
}

const enviar = (ruta, cuerpo) =>
  api(ruta, { method: "POST", body: cuerpo === undefined ? undefined : JSON.stringify(cuerpo) });

function textoError(d) {
  if (!d) return "";
  if (typeof d.detail === "string") return d.detail;
  if (Array.isArray(d.detail)) {
    return "Revisa este valor: " + d.detail.map((x) => (x.loc || []).slice(-1)[0]).join(", ") + ".";
  }
  return "";
}

const fmtNum = (v) => (v == null || !isFinite(v) ? "—" : v < 10 ? v.toFixed(1) : String(Math.round(v)));
const fmtHora = (t) =>
  new Date(t * 1000).toLocaleTimeString("es-MX", {
    hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
  });
const fmtFechaHora = (t) => {
  const d = new Date(t * 1000);
  const hoy = new Date().toDateString() === d.toDateString();
  return hoy ? fmtHora(t) : d.toLocaleDateString("es-MX", { day: "2-digit", month: "2-digit" }) + " " + fmtHora(t);
};

const fmtDur = (s) => {
  if (s == null || !isFinite(s)) return "—";
  const total = Math.floor(s);
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}`;
};
const fmtMB = (bytes) => (bytes >= 1e9 ? (bytes / 1e9).toFixed(1) + " GB" : Math.max(0.1, bytes / 1e6).toFixed(1) + " MB");

function mensaje(el, texto, tipo = "ok") {
  el.textContent = texto;
  el.className = "mensaje " + tipo;
}

function crear(etiqueta, clase, texto) {
  const el = document.createElement(etiqueta);
  if (clase) el.className = clase;
  if (texto != null) el.textContent = texto;
  return el;
}

// ================================================================ pestañas
const PESTANAS = ["monitor", "suero", "ajustes", "historial"];

function pestanaActual() {
  const id = location.hash.slice(1);
  return PESTANAS.includes(id) ? id : "monitor";
}

function mostrarPestana() {
  const actual = pestanaActual();
  for (const id of PESTANAS) $("#p-" + id).hidden = id !== actual;
  for (const a of $$(".pestanas a")) {
    a.setAttribute("aria-current", a.hash === "#" + actual ? "page" : "false");
  }
  // El Monitor también la usa (zona de análisis): se carga al abrir la página en cualquier pestaña.
  if (actual === "suero" || actual === "ajustes" || !cfg) cargarConfig();
  if (actual === "historial") cargarEventos();
  if (actual === "monitor" && ultimoEstado) requestAnimationFrame(() => dibujarGrafica(ultimoEstado));
}

window.addEventListener("hashchange", () => {
  mostrarPestana();
  window.scrollTo(0, 0);
});

// ================================================================ estado en vivo
let ultimoEstado = null;
let fallos = 0;

async function actualizar() {
  try {
    const e = await api("/api/estado");
    fallos = 0;
    ponerConexion(true);
    ultimoEstado = e;
    pintarEstado(e);
  } catch {
    fallos += 1;
    if (fallos >= 3) ponerConexion(false);
  }
  setTimeout(actualizar, 500);
}

function ponerConexion(ok) {
  $("#conexion").classList.toggle("caida", !ok);
  $("#conexion span").textContent = ok ? "En línea" : "Sin conexión";
  $("#aviso-desconexion").hidden = ok;
  if (!ok) alarmaDesconexion();
}

function pintarEstado(e) {
  $("#tarjeta-estado").dataset.nivel = e.nivel;
  $("#estado-titulo").textContent = e.titulo;
  $("#estado-detalle").textContent = e.detalle;

  $("#m-ritmo").textContent = fmtNum(e.ritmo);
  $("#m-objetivo").textContent = fmtNum(e.objetivo_ritmo);
  $("#m-objetivo-unidad").textContent = e.objetivo_ritmo
    ? `gotas/min · ±${Math.round(e.tolerancia * 100)} %`
    : "sin objetivo";
  $("#m-ultima").textContent = e.sin_gotas == null ? "—" : fmtNum(e.sin_gotas);
  $("#m-total").textContent = e.total_gotas;
  $("#m-fps").textContent = e.fps
    ? `${Math.round(e.fps)} imágenes/s` + (e.fuente.procesador ? ` · ${e.fuente.procesador}` : "")
    : "";

  for (const chip of $$(".chip")) chip.classList.toggle("visto", !!e.detecciones[chip.dataset.rol]);
  $("#btn-pausa").textContent = e.pausado ? "Reanudar alertas" : "Pausar alertas";

  pintarAlertas(e.alertas.slice(1)); // la primera ya está en la tarjeta de estado
  pintarFuente(e.fuente);
  if (pestanaActual() === "monitor") dibujarGrafica(e);
  revisarSonido(e);

  const alerta = e.nivel === "urgente" || e.nivel === "aviso";
  document.title = alerta ? `⚠ ${e.titulo} · Monitor IV` : "Monitor IV";
}

function pintarAlertas(lista) {
  const cont = $("#lista-alertas");
  cont.hidden = lista.length === 0;
  if (!lista.length) return cont.replaceChildren();
  const items = lista.map((a) => {
    const d = crear("div", "alerta " + a.nivel);
    d.append(crear("b", null, a.titulo), crear("span", null, a.mensaje), crear("small", null, "Desde las " + fmtHora(a.desde)));
    return d;
  });
  cont.replaceChildren(crear("div", "alertas-titulo", "También activas"), ...items);
}

function pintarFuente(f) {
  const insignia = $("#insignia-demo");
  insignia.hidden = f.tipo === "camara";
  insignia.textContent = f.tipo === "video" ? "Video de prueba" : "Simulador";

  const disp = $("#disp-actual");
  disp.hidden = !f.procesador && f.tipo !== "simulador";
  const sinGpu = f.procesador === "CPU" && cfg && cfg.dispositivo === "gpu";
  disp.textContent = !f.procesador
    ? "El simulador no usa el modelo; el procesador se usa con una cámara o un video."
    : sinGpu ? "En uso ahora: CPU (esta computadora no tiene una GPU que se pueda usar)."
    : `En uso ahora: ${f.procesador}.`;

  const info = $("#video-info");
  const v = f.video;
  info.hidden = !v;
  if (v) {
    const posicion = v.terminado && v.duracion ? v.duracion : v.posicion;
    let texto = `${v.nombre} · ${fmtDur(posicion)} / ${fmtDur(v.duracion)}`;
    if (v.terminado) texto += " · terminado";
    else if (v.vueltas) texto += ` · vuelta ${v.vueltas + 1}`;
    info.textContent = texto;
  }

  let texto = "";
  if (f.estado === "cargando") texto = "Cargando el modelo…";
  else if (f.error) texto = f.error;
  else if (f.advertencia) texto = f.advertencia;
  const banda = $("#aviso-fuente");
  banda.textContent = texto;
  banda.hidden = !texto;
  $("#video-vacio").textContent =
    f.estado === "error" && f.tipo === "video" ? "No se pudo reproducir el video. Revisa el modelo y el video en Ajustes."
    : f.estado === "error" ? "No hay video. Revisa la cámara y el modelo en Ajustes."
      : f.estado === "cargando" ? "Cargando el modelo…"
        : f.tipo === "simulador" && f.escenario === "sin_video" ? "El simulador no envía imágenes (escenario «sin video»)."
          : "Esperando video…";
}

// ================================================================ video
function iniciarVideo() {
  const img = $("#video");
  img.addEventListener("load", () => { img.style.visibility = "visible"; });
  img.addEventListener("error", () => {
    img.style.visibility = "hidden";
    setTimeout(() => { img.src = "/video?t=" + Date.now(); }, 2000);
  });
  img.src = "/video";
}

// ================================================================ zona de análisis (ROI)
// Se marca arrastrando sobre el video. Se guarda como [x1, y1, x2, y2] en fracciones de la imagen.
let marcando = false;  // false | "zona" | "linea"
let arrastre = null;  // { area, contenedor, inicio } mientras se arrastra

/** Rectángulo (en pantalla) donde se ve la imagen: el video se ajusta sin deformarse. */
function areaImagen() {
  const img = $("#video");
  const w = img.naturalWidth, h = img.naturalHeight;
  if (!w || !h || img.style.visibility === "hidden") return null;
  const c = img.getBoundingClientRect();
  const escala = Math.min(c.width / w, c.height / h);
  const ancho = w * escala, alto = h * escala;
  return { x: c.left + (c.width - ancho) / 2, y: c.top + (c.height - alto) / 2, ancho, alto };
}

const entre0y1 = (v) => Math.min(1, Math.max(0, v));
const puntoEnImagen = (ev, a) => [entre0y1((ev.clientX - a.x) / a.ancho), entre0y1((ev.clientY - a.y) / a.alto)];

function pintarZona() {
  const hay = Array.isArray(cfg && cfg.roi);
  const hayLinea = typeof (cfg && cfg.linea_conteo) === "number";
  $("#btn-zona").textContent = marcando === "zona" ? "Cancelar" : hay ? "Cambiar zona" : "Marcar zona";
  $("#btn-quitar-zona").hidden = !!marcando || !hay;
  $("#btn-zona").disabled = marcando === "linea";
  $("#btn-linea").textContent = marcando === "linea" ? "Cancelar" : hayLinea ? "Cambiar línea" : "Marcar línea de conteo";
  $("#btn-quitar-linea").hidden = !!marcando || !hayLinea;
  $("#btn-linea").disabled = marcando === "zona";
  $("#zona-capa").hidden = !marcando;
  // Textos fijos de la app (no del usuario): las sugerencias van en negritas.
  $("#txt-linea").innerHTML = marcando === "linea"
    ? "Haz clic en el video a la altura donde la gota debe contarse. "
      + "<b>Trata de que la línea quede encima de la gota cuando esta cuelga de la boquilla.</b>"
    : hayLinea ? "Línea de conteo: la línea magenta. Cada gota se cuenta una vez, en cuanto su recuadro toca la línea."
      : "Línea de conteo: sin marcar. Se cuenta una gota cada vez que el modelo la ve aparecer.";
  $("#txt-zona").innerHTML = marcando === "zona"
    ? "Arrastra sobre el video un rectángulo alrededor de la cámara de goteo. <b>Trata de que la zona no contenga "
      + "la marca de agua de DroidCam y que sea lo suficientemente grande para capturar toda la cámara de goteo.</b>"
    : hay ? "Zona de análisis: el recuadro amarillo. El modelo ignora lo que queda afuera (se ve oscuro)."
      : "Zona de análisis: toda la imagen. <b>¿Detecta objetos fuera de la cámara de goteo? "
        + "Intenta crear un área de interés con «Marcar zona».</b>";
}

function modoMarcar(activo) {
  marcando = activo;
  arrastre = null;
  $("#zona-rect").hidden = true;
  $("#linea-guia").hidden = true;
  pintarZona();
}

function dibujarArrastre(a, b) {
  const { area, contenedor } = arrastre;
  const r = $("#zona-rect");
  r.style.left = `${area.x - contenedor.left + Math.min(a[0], b[0]) * area.ancho}px`;
  r.style.top = `${area.y - contenedor.top + Math.min(a[1], b[1]) * area.alto}px`;
  r.style.width = `${Math.abs(b[0] - a[0]) * area.ancho}px`;
  r.style.height = `${Math.abs(b[1] - a[1]) * area.alto}px`;
  r.hidden = false;
}

async function guardarZona(roi) {
  const ok = await guardar({ roi }, $("#msg-zona"),
    roi.length ? "Zona guardada: el modelo solo analiza el recuadro amarillo." : "Listo: se analiza toda la imagen.");
  if (ok) modoMarcar(false);
  else $("#zona-rect").hidden = true;
}

async function guardarLinea(y) {
  const ok = await guardar({ linea_conteo: y }, $("#msg-zona"),
    y ? "Línea guardada: las gotas se cuentan al cruzarla." : "Línea quitada.");
  if (ok) modoMarcar(false);
}

/** Muestra la línea guía donde quedaría la línea de conteo. */
function dibujarGuia(ev) {
  const area = areaImagen();
  if (!area) return;
  const contenedor = $("#zona-capa").getBoundingClientRect();
  const g = $("#linea-guia");
  g.style.left = `${area.x - contenedor.left}px`;
  g.style.width = `${area.ancho}px`;
  g.style.top = `${area.y - contenedor.top + puntoEnImagen(ev, area)[1] * area.alto}px`;
  g.hidden = false;
}

function iniciarZona() {
  const capa = $("#zona-capa");
  pintarZona();
  const alternar = (modo) => {
    if (!marcando && !areaImagen()) {
      mensaje($("#msg-zona"), "Espera a que aparezca el video para marcar.", "error");
      return;
    }
    mensaje($("#msg-zona"), "");
    modoMarcar(marcando ? false : modo);
  };
  $("#btn-zona").addEventListener("click", () => alternar("zona"));
  $("#btn-linea").addEventListener("click", () => alternar("linea"));
  $("#btn-quitar-zona").addEventListener("click", () => guardarZona([]));
  $("#btn-quitar-linea").addEventListener("click", () => guardarLinea(0));
  document.addEventListener("keydown", (ev) => { if (ev.key === "Escape" && marcando) modoMarcar(false); });

  capa.addEventListener("pointerdown", (ev) => {
    const area = areaImagen();
    if (!area) return;
    if (marcando === "linea") {
      const y = +puntoEnImagen(ev, area)[1].toFixed(4);
      if (y <= 0.01 || y >= 0.99) return mensaje($("#msg-zona"), "Marca la línea dentro de la imagen.", "error");
      dibujarGuia(ev);
      guardarLinea(y);
      return;
    }
    arrastre = { area, contenedor: capa.getBoundingClientRect(), inicio: puntoEnImagen(ev, area) };
    capa.setPointerCapture(ev.pointerId);
    dibujarArrastre(arrastre.inicio, arrastre.inicio);
  });
  capa.addEventListener("pointermove", (ev) => {
    if (marcando === "linea") dibujarGuia(ev);
    if (arrastre) dibujarArrastre(arrastre.inicio, puntoEnImagen(ev, arrastre.area));
  });
  capa.addEventListener("pointerup", (ev) => {
    if (!arrastre) return;
    const a = arrastre.inicio, b = puntoEnImagen(ev, arrastre.area);
    arrastre = null;
    const roi = [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[0], b[0]), Math.max(a[1], b[1])]
      .map((v) => +v.toFixed(4));
    if (roi[2] - roi[0] < 0.05 || roi[3] - roi[1] < 0.05) {
      $("#zona-rect").hidden = true;
      mensaje($("#msg-zona"), "La zona es muy pequeña: arrastra un rectángulo más grande.", "error");
      return;
    }
    guardarZona(roi);
  });
  capa.addEventListener("pointercancel", () => { arrastre = null; $("#zona-rect").hidden = true; });
}

// ================================================================ gráfica
function redondearArriba(v) {
  // Pasos pares para que la línea de la mitad también sea un número entero.
  const paso = v <= 20 ? 4 : v <= 60 ? 10 : v <= 150 ? 20 : 50;
  return Math.ceil(v / paso) * paso;
}

function dibujarGrafica(e) {
  const c = $("#grafica");
  const dpr = window.devicePixelRatio || 1;
  const w = c.clientWidth;
  const h = c.clientHeight;
  if (!w || !h) return;
  if (c.width !== Math.round(w * dpr) || c.height !== Math.round(h * dpr)) {
    c.width = Math.round(w * dpr);
    c.height = Math.round(h * dpr);
  }
  const ctx = c.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);

  const m = { izq: 34, der: 8, arr: 8, aba: 22 };
  const ancho = w - m.izq - m.der;
  const alto = h - m.arr - m.aba;
  const fin = e.hora;
  const inicio = fin - 600;
  const puntos = e.serie.filter((p) => p[0] >= inicio);
  const valores = puntos.map((p) => p[1]).filter((v) => v != null);
  const obj = e.objetivo_ritmo;
  const tol = e.tolerancia;
  const tope = redondearArriba(Math.max(10, ...valores.map((v) => v * 1.15), obj ? obj * (1 + tol) * 1.3 : 0));
  const X = (t) => m.izq + ((t - inicio) / 600) * ancho;
  const Y = (v) => m.arr + alto - (Math.min(v, tope) / tope) * alto;

  ctx.font = "11px system-ui, sans-serif";
  ctx.lineWidth = 1;
  ctx.strokeStyle = "#e6e9ed";
  ctx.fillStyle = "#5b6573";
  ctx.textAlign = "right";
  ctx.textBaseline = "middle";
  for (const v of [0, tope / 2, tope]) {
    const y = Math.round(Y(v)) + 0.5;
    ctx.beginPath();
    ctx.moveTo(m.izq, y);
    ctx.lineTo(w - m.der, y);
    ctx.stroke();
    ctx.fillText(String(Math.round(v)), m.izq - 6, y);
  }
  ctx.textBaseline = "top";
  [[inicio, "hace 10 min", "left"], [inicio + 300, "hace 5 min", "center"], [fin, "ahora", "right"]].forEach(
    ([t, texto, alin]) => { ctx.textAlign = alin; ctx.fillText(texto, X(t), h - m.aba + 6); });

  if (obj) {
    const y1 = Y(obj * (1 + tol));
    const y2 = Y(obj * (1 - tol));
    ctx.fillStyle = "rgba(21, 128, 61, .13)";
    ctx.fillRect(m.izq, y1, ancho, y2 - y1);
    ctx.setLineDash([5, 4]);
    ctx.strokeStyle = "#15803d";
    ctx.beginPath();
    ctx.moveTo(m.izq, Y(obj));
    ctx.lineTo(w - m.der, Y(obj));
    ctx.stroke();
    ctx.setLineDash([]);
  }

  if (!valores.length) {
    ctx.fillStyle = "#5b6573";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText("Todavía no hay ritmo medido.", m.izq + ancho / 2, m.arr + alto / 2);
    return;
  }
  ctx.strokeStyle = "#0f766e";
  ctx.lineWidth = 2;
  ctx.lineJoin = "round";
  ctx.beginPath();
  let abierto = false;
  for (const [t, v] of puntos) {
    if (v == null) { abierto = false; continue; }
    if (abierto) ctx.lineTo(X(t), Y(v));
    else { ctx.moveTo(X(t), Y(v)); abierto = true; }
  }
  ctx.stroke();
  const ultimo = [...puntos].reverse().find((p) => p[1] != null);
  ctx.fillStyle = "#0f766e";
  ctx.beginPath();
  ctx.arc(X(ultimo[0]), Y(ultimo[1]), 3.5, 0, Math.PI * 2);
  ctx.fill();
}

window.addEventListener("resize", () => { if (ultimoEstado) dibujarGrafica(ultimoEstado); });

// ================================================================ sonido
let audio = null;
let sonidoActivo = false;
let ultimoPitido = 0;
let tiposAntes = new Set();

function pitar(frecuencia, duracion, veces = 1) {
  if (!audio) return;
  const t0 = audio.currentTime;
  for (let i = 0; i < veces; i++) {
    const osc = audio.createOscillator();
    const g = audio.createGain();
    const ini = t0 + i * (duracion + 0.08);
    osc.type = "sine";
    osc.frequency.value = frecuencia;
    g.gain.setValueAtTime(0.0001, ini);
    g.gain.exponentialRampToValueAtTime(0.3, ini + 0.02);
    g.gain.exponentialRampToValueAtTime(0.0001, ini + duracion);
    osc.connect(g).connect(audio.destination);
    osc.start(ini);
    osc.stop(ini + duracion + 0.02);
  }
}

function revisarSonido(e) {
  const tipos = new Set(e.alertas.map((a) => a.tipo));
  const nuevas = [...tipos].some((t) => !tiposAntes.has(t));
  tiposAntes = tipos;
  if (!sonidoActivo) return;
  const ahora = Date.now();
  if (e.nivel === "urgente" && ahora - ultimoPitido > 1500) {
    pitar(990, 0.16, 3);
    ultimoPitido = ahora;
  } else if (nuevas) {
    pitar(740, 0.25);
    ultimoPitido = ahora;
  }
}

function alarmaDesconexion() {
  if (sonidoActivo && Date.now() - ultimoPitido > 3000) {
    pitar(520, 0.3, 2);
    ultimoPitido = Date.now();
  }
}

$("#btn-sonido").addEventListener("click", async () => {
  const Contexto = window.AudioContext || window.webkitAudioContext;
  if (!audio && Contexto) audio = new Contexto();
  if (audio) await audio.resume();
  sonidoActivo = !sonidoActivo;
  const b = $("#btn-sonido");
  b.setAttribute("aria-pressed", String(sonidoActivo));
  b.textContent = sonidoActivo ? "Sonido activado" : "Activar sonido";
  if (sonidoActivo) pitar(880, 0.12);
});

// ================================================================ controles del monitor
$("#btn-pausa").addEventListener("click", async () => {
  const accion = ultimoEstado && ultimoEstado.pausado ? "reanudar" : "pausar";
  try { pintarEstado(await enviar("/api/control/" + accion)); } catch { /* el sondeo lo reintentará */ }
});

$("#btn-reiniciar").addEventListener("click", async () => {
  if (!confirm("¿Borrar las gotas contadas y el ritmo medido?")) return;
  try { pintarEstado(await enviar("/api/control/reiniciar")); } catch { /* idem */ }
});

// ================================================================ configuración
let cfg = null;

async function cargarConfig() {
  try {
    cfg = await api("/api/config");
    pintarConfig();
    await cargarVideos();
  } catch { /* sin conexión: ya se muestra la banda roja */ }
}

const videoDeFuente = (f) => (String(f).startsWith("video:") ? String(f).slice(6) : null);

function pintarConfig() {
  // --- Suero
  const obj = cfg.intervalo_objetivo;
  const actual = $("#objetivo-actual");
  if (obj) {
    actual.replaceChildren("Actual: ", crear("b", null, `${fmtNum(60 / obj)} gotas/min`),
      ` (una gota cada ${obj.toFixed(2)} s), tolerancia ±${Math.round(cfg.tolerancia * 100)} %.`);
    if (!$("#in-gpm").value) $("#in-gpm").value = +(60 / obj).toFixed(1);
    if (!$("#in-seg").value) $("#in-seg").value = +obj.toFixed(2);
  } else {
    actual.textContent = "Sin objetivo: solo se vigilan el flujo continuo, la cámara y el video.";
  }
  $("#in-tol").value = Math.round(cfg.tolerancia * 100);
  $("#tol-valor").textContent = $("#in-tol").value;
  for (const el of $$("[data-cfg]")) el.textContent = cfg[el.dataset.cfg];
  pintarResultado();

  // --- Cámara y modelo
  const f = String(cfg.fuente);
  const tipo = f === "simulador" ? "simulador" : videoDeFuente(f) ? "video" : /^\d+$/.test(f) ? "webcam" : "red";
  $(`input[name="fuente"][value="${tipo}"]`).checked = true;
  if (tipo === "webcam") $("#in-webcam").value = f;
  if (tipo === "red") $("#in-url").value = f;
  if (tipo === "video" && [...$("#in-video").options].some((o) => o.value === videoDeFuente(f))) {
    $("#in-video").value = videoDeFuente(f);
  }
  $("#in-repetir-video").checked = cfg.repetir_video;
  const sel = $("#in-escenario");
  sel.replaceChildren(...Object.entries(cfg.escenarios).map(([valor, texto]) => {
    const o = crear("option", null, texto);
    o.value = valor;
    return o;
  }));
  sel.value = cfg.escenario_simulador;
  $("#bloque-escenario").hidden = f !== "simulador";
  $("#in-modelo").value = cfg.modelo;
  $("#in-conf").value = cfg.confianza;
  $("#conf-valor").textContent = Number(cfg.confianza).toFixed(2);
  $("#in-disp").value = cfg.dispositivo;

  // --- Notificaciones y acceso
  $("#in-ntfy").checked = cfg.ntfy_activo;
  $("#txt-tema").textContent = cfg.ntfy_tema;
  $("#in-servidor").value = cfg.ntfy_servidor;
  $("#in-tema").value = cfg.ntfy_tema;
  $("#qr-ntfy").src = "/api/qr/ntfy.svg?t=" + Date.now();
  $("#txt-url").textContent = cfg.url_app;
  $("#qr-app").src = "/api/qr/app.svg?t=" + Date.now();

  // --- Avanzados
  $("#in-hueco").value = cfg.hueco_gota;
  $("#in-persist").value = cfg.persistencia_flujo;
  $("#in-ausencia").value = cfg.ausencia_camara;
  $("#in-repetir").value = cfg.repetir_alerta;

  pintarZona();
}

async function guardar(cambios, elMensaje, textoOk) {
  try {
    cfg = await enviar("/api/config", cambios);
    pintarConfig();
    mensaje(elMensaje, textoOk);
    return true;
  } catch (err) {
    mensaje(elMensaje, err.message, "error");
    return false;
  }
}

// ---------------------------------------------------------------- Suero
let modo = "gpm";

for (const b of $$(".segmentado button")) {
  b.addEventListener("click", () => {
    modo = b.dataset.modo;
    for (const x of $$(".segmentado button")) {
      x.classList.toggle("activo", x === b);
      x.setAttribute("aria-pressed", String(x === b));
    }
    for (const d of $$(".modo")) d.hidden = d.dataset.modo !== modo;
    pintarResultado();
  });
}

function numero(sel) {
  return parseFloat(String($(sel).value).replace(",", "."));
}

function intervaloElegido() {
  if (modo === "gpm") { const v = numero("#in-gpm"); return v > 0 ? 60 / v : null; }
  if (modo === "seg") { const v = numero("#in-seg"); return v > 0 ? v : null; }
  const volumen = numero("#in-vol");
  const minutos = (numero("#in-horas") || 0) * 60 + (numero("#in-min") || 0);
  const factor = numero("#in-factor");
  if (!(volumen > 0) || !(minutos > 0)) return null;
  return 60 / ((volumen * factor) / minutos);
}

function pintarResultado() {
  const s = intervaloElegido();
  const el = $("#resultado-objetivo");
  el.classList.remove("error");
  if (!s) { el.textContent = "Escribe los datos para ver el ritmo."; return; }
  el.textContent = `${fmtNum(60 / s)} gotas/min · una gota cada ${s.toFixed(2)} s`;
  if (s < 0.3) {
    el.textContent += " (demasiado rápido para contarlo: máximo 200 gotas/min)";
    el.classList.add("error");
  }
}

for (const id of ["#in-gpm", "#in-seg", "#in-vol", "#in-horas", "#in-min", "#in-factor"]) {
  $(id).addEventListener("input", pintarResultado);
}
$("#in-tol").addEventListener("input", () => { $("#tol-valor").textContent = $("#in-tol").value; });

$("#btn-guardar-objetivo").addEventListener("click", async () => {
  const s = intervaloElegido();
  const msg = $("#msg-suero");
  if (!s) return mensaje(msg, "Escribe un ritmo primero.", "error");
  await guardar({ intervalo_objetivo: Math.round(s * 1000) / 1000, tolerancia: Number($("#in-tol").value) / 100 },
    msg, "Objetivo guardado. El monitor ya compara contra este ritmo.");
});

$("#btn-quitar-objetivo").addEventListener("click", () =>
  guardar({ intervalo_objetivo: 0 }, $("#msg-suero"), "Objetivo eliminado."));

// ---------------------------------------------------------------- Cámara y modelo
$("#in-webcam").addEventListener("focus", () => { $('input[name="fuente"][value="webcam"]').checked = true; });
$("#in-url").addEventListener("focus", () => { $('input[name="fuente"][value="red"]').checked = true; });
// Enter en los campos de cámara equivale a pulsar «Aplicar».
["#in-url", "#in-webcam"].forEach((s) => $(s).addEventListener("keydown", (ev) => {
  if (ev.key === "Enter") { ev.preventDefault(); $("#btn-aplicar-fuente").click(); }
}));
$("#in-conf").addEventListener("input", () => { $("#conf-valor").textContent = Number($("#in-conf").value).toFixed(2); });

$("#btn-aplicar-fuente").addEventListener("click", async () => {
  const msg = $("#msg-fuente");
  const tipo = $('input[name="fuente"]:checked').value;
  let fuente = "simulador";
  if (tipo === "webcam") fuente = String(Math.max(0, parseInt($("#in-webcam").value, 10) || 0));
  if (tipo === "red") {
    fuente = $("#in-url").value.trim();
    if (!fuente) return mensaje(msg, "Escribe la dirección de la cámara.", "error");
    if (!/^(https?|rtsp):\/\//i.test(fuente)) fuente = "http://" + fuente;
    // DroidCam muestra «http://IP:4747/», pero el video sale en /video.
    if (/^https?:\/\/[^/]+:4747\/?$/i.test(fuente)) fuente = fuente.replace(/\/?$/, "/video");
    $("#in-url").value = fuente;
  }
  if (tipo === "video") {
    if (!$("#in-video").value) return mensaje(msg, "Sube un video primero.", "error");
    fuente = "video:" + $("#in-video").value;
  }
  const boton = $("#btn-aplicar-fuente");
  boton.disabled = true;
  const ok = await guardar({
    fuente,
    modelo: $("#in-modelo").value.trim(),
    confianza: Number($("#in-conf").value),
    dispositivo: $("#in-disp").value,
  }, msg, "Aplicado.");
  boton.disabled = false;
  if (ok && tipo === "video") mensaje(msg, "Aplicado. Cargando el modelo y reproduciendo el video… Míralo en la pestaña Monitor.");
  else if (ok && fuente !== "simulador") mensaje(msg, "Aplicado. Cargando el modelo y conectando la cámara…");
});

$("#in-escenario").addEventListener("change", () =>
  guardar({ escenario_simulador: $("#in-escenario").value }, $("#msg-fuente"), "Escenario cambiado."));

// ---------------------------------------------------------------- Videos de prueba
const TAMANO_MAXIMO = 1024 ** 3;
let videos = [];

async function cargarVideos(seleccion) {
  try { videos = await api("/api/videos"); } catch { return; }
  const sel = $("#in-video");
  const elegido = seleccion || sel.value || (cfg && videoDeFuente(cfg.fuente));
  if (!videos.length) {
    const o = crear("option", null, "Todavía no hay videos. Sube uno.");
    o.value = "";
    sel.replaceChildren(o);
  } else {
    sel.replaceChildren(...videos.map((v) => {
      const o = crear("option", null, `${v.nombre} · ${fmtDur(v.duracion)} · ${fmtMB(v.tamano)}`);
      o.value = v.nombre;
      return o;
    }));
    if (videos.some((v) => v.nombre === elegido)) sel.value = elegido;
  }
  sel.disabled = !videos.length;
  $("#btn-borrar-video").disabled = !videos.length;
}

function elegirVideo() { $("#fuente-video").checked = true; }

function subirVideo(archivo) {
  const msg = $("#msg-fuente");
  if (!archivo) return Promise.resolve(false);
  if (archivo.size > TAMANO_MAXIMO) {
    mensaje(msg, "El video pesa más de 1 GB. Recórtalo o grábalo más corto.", "error");
    return Promise.resolve(false);
  }
  const barra = $("#progreso-subida");
  const boton = $("#btn-subir-video");
  barra.value = 0;
  barra.hidden = false;
  boton.disabled = true;
  mensaje(msg, `Subiendo «${archivo.name}»…`);

  return new Promise((resolve) => {
    const terminar = (ok, texto) => {
      barra.hidden = true;
      boton.disabled = false;
      mensaje(msg, texto, ok ? "ok" : "error");
      resolve(ok);
    };
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/videos?nombre=" + encodeURIComponent(archivo.name));
    xhr.setRequestHeader("Content-Type", "application/octet-stream");
    xhr.upload.addEventListener("progress", (ev) => {
      if (!ev.lengthComputable) return;
      const pct = Math.round((ev.loaded / ev.total) * 100);
      barra.value = pct;
      mensaje(msg, pct < 100 ? `Subiendo «${archivo.name}»… ${pct} %` : "Revisando el video…");
    });
    xhr.addEventListener("load", async () => {
      let datos = null;
      try { datos = JSON.parse(xhr.responseText); } catch { datos = null; }
      if (xhr.status < 200 || xhr.status >= 300) {
        return terminar(false, textoError(datos) || `No se pudo subir el video (error ${xhr.status}).`);
      }
      await cargarVideos(datos.nombre);
      elegirVideo();
      terminar(true, `Listo: «${datos.nombre}» (${fmtDur(datos.duracion)}). Pulsa Aplicar para analizarlo.`);
    });
    xhr.addEventListener("error", () => terminar(false, "No se pudo subir el video. Revisa la conexión."));
    xhr.send(archivo);
  });
}

$("#btn-subir-video").addEventListener("click", () => { elegirVideo(); $("#in-archivo").click(); });
$("#in-archivo").addEventListener("change", async () => {
  const entrada = $("#in-archivo");
  const archivo = entrada.files[0];
  await subirVideo(archivo);
  entrada.value = ""; // permite volver a elegir el mismo archivo
});
$("#in-video").addEventListener("change", elegirVideo);
$("#in-video").addEventListener("focus", elegirVideo);
// Es un <div> (no puede ser <label> porque lleva botones y otra etiqueta dentro): hacer que todo el recuadro elija la opción.
$("#fuente-video").closest(".opcion").addEventListener("click", elegirVideo);

$("#btn-borrar-video").addEventListener("click", async () => {
  const nombre = $("#in-video").value;
  const msg = $("#msg-fuente");
  if (!nombre || !confirm(`¿Borrar el video «${nombre}» de la computadora?`)) return;
  try {
    await api("/api/videos/" + encodeURIComponent(nombre), { method: "DELETE" });
    await cargarVideos();
    mensaje(msg, `Video «${nombre}» borrado.`);
  } catch (err) {
    mensaje(msg, err.message, "error");
  }
});

$("#in-repetir-video").addEventListener("change", async () => {
  // Guardar repinta Ajustes con la fuente guardada; conserva lo que la persona eligió sin aplicar.
  const marcado = $('input[name="fuente"]:checked').value;
  const video = $("#in-video").value;
  const repetir = $("#in-repetir-video").checked;
  await guardar({ repetir_video: repetir }, $("#msg-fuente"),
    repetir ? "El video se repetirá al terminar." : "El video se detendrá al terminar.");
  $(`input[name="fuente"][value="${marcado}"]`).checked = true;
  if (video) $("#in-video").value = video;
});

// ---------------------------------------------------------------- Notificaciones
$("#in-ntfy").addEventListener("change", () =>
  guardar({ ntfy_activo: $("#in-ntfy").checked }, $("#msg-ntfy"),
    $("#in-ntfy").checked ? "Alertas por ntfy activadas." : "Alertas por ntfy desactivadas."));

$("#btn-prueba").addEventListener("click", async () => {
  const msg = $("#msg-ntfy");
  const boton = $("#btn-prueba");
  boton.disabled = true;
  mensaje(msg, "Enviando…");
  try {
    const r = await enviar("/api/notificacion-prueba");
    mensaje(msg, r.ok ? "Enviada. Revisa el celular." : r.detalle, r.ok ? "ok" : "error");
  } catch (err) {
    mensaje(msg, err.message, "error");
  }
  boton.disabled = false;
});

$("#btn-guardar-ntfy").addEventListener("click", () =>
  guardar({ ntfy_servidor: $("#in-servidor").value.trim(), ntfy_tema: $("#in-tema").value.trim() },
    $("#msg-ntfy-cfg"), "Guardado. Vuelve a suscribirte en el celular si cambiaste el tema."));

$("#btn-avanzado").addEventListener("click", () =>
  guardar({
    hueco_gota: numero("#in-hueco"),
    persistencia_flujo: numero("#in-persist"),
    ausencia_camara: numero("#in-ausencia"),
    repetir_alerta: numero("#in-repetir"),
  }, $("#msg-avanzado"), "Guardado."));

// ================================================================ historial
const NOMBRE_EVENTO = { urgente: "Urgente", aviso: "Aviso" };

async function cargarEventos() {
  let lista;
  try { lista = await api("/api/eventos"); } catch { return; }
  const cuerpo = $("#tabla-eventos tbody");
  if (!lista.length) {
    const td = crear("td", "vacio", "Todavía no hay eventos.");
    td.colSpan = 3;
    const tr = crear("tr");
    tr.append(td);
    return cuerpo.replaceChildren(tr);
  }
  cuerpo.replaceChildren(...lista.map((ev) => {
    const tr = crear("tr");
    const clase = ev.evento === "resuelta" ? "resuelta" : ev.nivel;
    const nombre = ev.evento === "resuelta" ? "Resuelta" : ev.evento === "activada" ? NOMBRE_EVENTO[ev.nivel] : "Info";
    const tipo = crear("td");
    tipo.append(crear("span", "etiqueta " + clase, nombre));
    const detalle = crear("td");
    detalle.append(crear("b", null, ev.titulo), crear("br"), crear("span", "detalle", ev.mensaje));
    tr.append(crear("td", "hora", fmtFechaHora(ev.hora)), tipo, detalle);
    return tr;
  }));
}

setInterval(() => { if (pestanaActual() === "historial") cargarEventos(); }, 3000);

// ================================================================ arranque
mostrarPestana();
iniciarVideo();
iniciarZona();
actualizar();
pintarResultado();
