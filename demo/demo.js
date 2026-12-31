"use strict";

const $ = id => document.getElementById(id);
const G = globalThis.LoopGeometry;
const canvas = $("canvas"), paths = $("paths"), travel = $("travel");
const systemTheme = matchMedia("(prefers-color-scheme: dark)");
const url = new URL(location.href);
let ru = (url.searchParams.get("lang") || navigator.language).toLowerCase().startsWith("ru");
let failed = false;
let sample, renderer, revision = "jam", layer = false, drag, pending;
const pose = { angle: -1.09, elevation: .83, zoom: 1 };
const pan = { x: 0, y: 0, zoom: 1 };

const labels = {
  viewer: ["Interactive demo", "Интерактивное демо"], theme: ["Appearance", "Тема"],
  play: ["Play lift from rest or stop", "Показать подъём с начала или остановить"],
  view: ["View", "Вид"], version: ["Revision", "Версия"],
  fit: ["Reset view", "Вернуть исходный вид"], plus: ["Zoom in", "Приблизить"], minus: ["Zoom out", "Отдалить"],
  rotate: ["Drag or use arrows to rotate. Use + or − to zoom.", "Вращение мышью или стрелками. Масштаб клавишами + и −."],
  pan: ["Drag or use arrows to move. Use + or − to zoom.", "Перемещение мышью или стрелками. Масштаб клавишами + и −."],
};
const russian = {
  demo: "Демо", auto: "Как в системе", light: "Светлая", dark: "Тёмная", install: "Установка",
  assembly: "Сборка", see: "Показать решение", stock: "Исходная", jam: "Ручка Ø22", fixed: "Новая панель",
  lift: "Подъём", overlap: "Пересечение", peak: "Максимум", first: "Первое пересечение",
  paths: "Линии экструзии · Слой 2 из 12 · Z = 0,40 мм",
  diff: "Параметры модели", source: "Открыть model.py", profile: "A1 · 0,4 мм · Generic PLA",
  metric: "Панель", time: "Время печати", grams: "Пластик", layers: "Слои",
  blocked: "Для старой панели с новой ручкой Loop заблокировал нарезку.",
  noGL: "Для 3D нужен WebGL. Можно сравнить траектории нарезки.",
  disclosure: "Запись трёх сборок с одним профилем и раскладкой. Проверка дискретная. Реальную посадку нужно проверять на деталях.",
  guide: "Запустить пример у себя",
};
const english = new Map(Array.from(document.querySelectorAll("[data-t]"), el => [el, el.textContent]));
const text = (en, rus) => ru ? rus : en;
const number = n => n.toFixed(2).replace(".", text(".", ","));
const duration = s => Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0");

function translate() {
  document.documentElement.lang = text("en", "ru");
  if (!sample) {
    $("status").hidden = false;
    $("status").textContent = failed
      ? text("Could not load the sample. Reload to retry.", "Не удалось загрузить пример. Обновите страницу.")
      : text("Loading Pocket Control…", "Загрузка Pocket Control…");
  }
  for (const [el, en] of english) el.textContent = text(en, russian[el.dataset.t]);
  for (const el of document.querySelectorAll("[data-label]")) {
    const label = text(...labels[el.dataset.label]);
    el.setAttribute("aria-label", label);
    el.title = label;
  }
  $("language").lang = $("language").textContent = text("RU", "EN");
  $("language").setAttribute("aria-label", text("По-русски", "English"));
  $("install").href = "https://github.com/0x12th/bambu-loop" + text("#install-in-codex", "/blob/main/docs/ru.md#установка-в-codex");
  update();
}

function describe() {
  const peak = sample.contactMesh.index;
  const first = sample.contacts.findIndex(v => v > 0);
  const jam = revision === "jam";
  const fixed = revision === "fixed";
  const info = {
    stock: [
      text("01 / Original assembly", "01 / Штатная сборка"),
      text("The panel", "Панель"), text("lifts clear.", "снимается."),
      text("The original 15 mm knob fits through the opening. Try a wider grip without changing the panel.",
        "Штатная ручка Ø15 мм проходит сквозь панель. Попробуйте поставить ручку пошире и оставить панель как есть."),
    ],
    jam: [
      text("02 / Wider knob", "02 / Новая ручка"),
      text("The panel", "Панель"), text("gets stuck.", "застревает."),
      text("The 22 mm knob fits at rest. Lift the panel and it catches under the rim. Checking only the two endpoints misses the clash.",
        "Ручка Ø22 мм встала на место. При подъёме панель цепляется за её край. В обоих крайних положениях пересечений нет."),
    ],
    fixed: [
      text("03 / Revised faceplate", "03 / Новая панель"),
      text("Same knob.", "Та же ручка."), text("Clear lift.", "Ход свободен."),
      text("Codex gave the rim 0.6 mm of radial clearance and moved the vents into two arcs. Open vent area grew from 53 to 85 mm².",
        "Codex оставил вокруг ручки зазор 0,6 мм и расположил прорези по двум дугам. Их суммарная площадь выросла с 53 до 85 мм²."),
    ],
  }[revision];
  document.body.dataset.revision = revision;
  for (const [i, id] of ["part", "headline", "accent", "intro"].entries()) $(id).textContent = info[i];
  $("jump").hidden = !jam;
  $("first").lastElementChild.textContent = mm(sample.lift[first][0]);
  $("peak").lastElementChild.textContent = mm(sample.lift[peak][0]);
  $("check").hidden = jam;
  $("check").lastElementChild.textContent = text("No overlaps in 111 positions", "111 положений без пересечений");
  $("blocked").hidden = !jam;
  $("source").textContent = "WIDE_KNOB = " + (revision === "stock" ? "False" : "True")
    + "\nSERVICE_PANEL = " + (fixed ? "True" : "False")
    + (fixed ? "\n\nRIM_RADIUS = 11.0\nRADIAL_CLEARANCE = 0.6" : "");
}

function update() {
  if (!sample) return;
  canvas.hidden = $("lift").hidden = layer;
  paths.hidden = $("legend").hidden = !layer;
  $("model").setAttribute("aria-pressed", !layer);
  $("slice").setAttribute("aria-pressed", layer);
  $("caption").textContent = layer ? text("Layer ", "Слой ") + sample.pathLayer
    : Object.keys(sample.parts).length + text(" parts", " деталей");
  $("toggle").firstElementChild.textContent = layer ? text("Back to assembly", "К сборке")
    : text("Compare toolpaths", "Сравнить траектории");
  $("jam").hidden = layer;
  $("chart").toggleAttribute("hidden", revision !== "jam");
  for (const id of ["stock", "jam", "fixed"]) $(id).setAttribute("aria-pressed", revision === id);
  const delta = sample.fixed.seconds - sample.stock.seconds;
  $("delta").textContent = (delta > 0 ? "+" : "−") + duration(Math.abs(delta));
  const rows = document.querySelector("table").rows;
  for (const [i, id] of ["stock", "fixed"].entries()) {
    const {seconds, grams, layers} = sample[id];
    for (const row of rows) row.cells[i + 1].classList.toggle("active", revision === id);
    rows[1].cells[i + 1].textContent = duration(seconds);
    rows[2].cells[i + 1].textContent = number(grams) + text(" g", " г");
    rows[3].cells[i + 1].textContent = layers;
  }
  describe();
  move();
}

const mm = value => number(value) + text(" mm", " мм");
function move() {
  if (!sample) return;
  const height = mm(sample.lift[travel.value][0]);
  const volume = revision === "jam" ? sample.contacts[travel.value] : 0;
  document.querySelector("output").textContent = height;
  $("volume").textContent = number(volume) + text(" mm³", " мм³");
  $("volume").classList.toggle("clash", volume > 0);
  travel.setAttribute("aria-valuetext", height + text(", overlap ", ", пересечение ") + $("volume").textContent);
  invalidate();
}

// Step through recorded geometry, stopping at the first positive sample.
// Manual scrubbing can still inspect the entire interference interval.
let animation;
function stop() {
  cancelAnimationFrame(animation);
  animation = null;
  $("play").setAttribute("aria-pressed", false);
}
function jump(index) {
  stop();
  travel.value = index;
  move();
}
$("play").onclick = () => {
  if (!sample) return;
  if (animation) { stop(); invalidate(); return; }
  const limit = revision === "jam" ? sample.contacts.findIndex(v => v > 0) : sample.lift.length - 1;
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return jump(limit);
  const start = performance.now();
  function frame(now) {
    const index = Math.min(limit, Math.floor((now - start) / 30));
    if (index >= limit) return jump(limit);
    travel.value = index;
    move();
    animation = requestAnimationFrame(frame);
  }
  $("play").setAttribute("aria-pressed", true);
  frame(start);
};
$("first").onclick = () => jump(sample.contacts.findIndex(v => v > 0));
$("peak").onclick = () => jump(sample.contactMesh.index);

function drawAssembly() {
  const {clientWidth: w, clientHeight: h} = canvas;
  if (!w || !h || !renderer) return;
  const parts = {...sample.parts, ...sample.replacements[revision]};
  parts.faceplate = {...parts.faceplate, matrix: sample.lift[travel.value][1]};
  const distance = Math.max(108, (w > 540 ? 126 : 118) * h / w) / pose.zoom;
  const view = renderer.camera([0, 0, 9.5], distance, pose.angle, pose.elevation);
  const jam = revision === "jam";
  const hit = jam && sample.contacts[travel.value] > 0;
  const peak = hit && +travel.value === sample.contactMesh.index;
  // Only the peak frame carries the actual Boolean surface. For other positive
  // samples tint the offending component, never reuse geometry from a different pose.
  renderer.draw(view, parts, id => hit && !peak && id === "knob" ? "#e45d2b" : parts[id].color,
    peak ? [sample.contactMesh] : []);
  if (!jam || animation) return;
  const delta = G.subtract(G.point(parts.knob.matrix, [0, 0, 4.5]), view.eye);
  const depth = G.dot(delta, view.forward);
  if (depth <= 0 || delta[2] >= 0) return;
  const factor = h * view.f / (2 * depth);
  const x = w / 2 + G.dot(delta, view.right) * factor;
  const y = h / 2 - G.dot(delta, view.up) * factor;
  if (x < 16 || x > w - 16 || y < 16 || y > h - 16) return;
  const marker = $("marker");
  marker.hidden = false;
  const half = marker.offsetWidth / 2 + 8;
  const offset = Math.min(115, factor * 10 + 26);
  marker.style.left = G.clamp(x, half, w - half) + "px";
  marker.style.top = G.clamp(y + (y + offset > h - 32 ? -offset : offset), 24, h - 24) + "px";
}

function scaleForLayer() {
  return Math.min(paths.clientWidth / 73, paths.clientHeight / 49) * pan.zoom;
}
function drawPaths() {
  const {clientWidth: w, clientHeight: h} = paths;
  const ratio = Math.min(devicePixelRatio || 1, 2);
  paths.width = Math.round(w * ratio);
  paths.height = Math.round(h * ratio);
  const ctx = paths.getContext("2d");
  const scale = scaleForLayer();
  ctx.scale(ratio, ratio);
  ctx.translate(w / 2 - scale * pan.x, h / 2 + scale * pan.y);
  ctx.scale(scale, -scale);
  ctx.lineCap = "round";
  ctx.lineWidth = .30;
  ctx.strokeStyle = getComputedStyle($("legend")).color;
  ctx.beginPath();
  for (const [x, y, u, v] of sample[revision].paths) {
    ctx.moveTo(x, y);
    ctx.lineTo(u, v);
  }
  ctx.stroke();
}
function invalidate() {
  if (pending || !sample) return;
  pending = requestAnimationFrame(() => {
    pending = null;
    $("marker").hidden = true;
    if (layer) drawPaths();
    else drawAssembly();
  });
}

function zoom(multiplier) {
  const state = layer ? pan : pose;
  state.zoom = G.clamp(state.zoom * multiplier, layer ? .25 : .65, layer ? 4 : 2.2);
  invalidate();
}

function shift(initial, dx, dy) {
  if (layer) {
    const scale = scaleForLayer();
    pan.x = G.clamp(initial.x - dx / scale, -32, 32);
    pan.y = G.clamp(initial.y + dy / scale, -22, 22);
  } else {
    pose.angle = initial.angle - dx * .008;
    pose.elevation = G.clamp(initial.elevation + dy * .008, -1.47, 1.47);
  }
  invalidate();
}

for (const el of [canvas, paths]) {
  el.onpointerdown = e => {
    if (!e.isPrimary || e.button !== 0) return;
    el.setPointerCapture(e.pointerId);
    drag = { startX: e.clientX, startY: e.clientY, ...(layer ? pan : pose) };
  };
  el.onpointermove = e => {
    if (drag && el.hasPointerCapture(e.pointerId)) shift(drag, e.clientX - drag.startX, e.clientY - drag.startY);
  };
  el.onlostpointercapture = () => { drag = null; };
  el.onwheel = e => {
    if (e.ctrlKey || !e.deltaY) return;
    e.preventDefault();
    zoom(Math.exp(-e.deltaY * .0015));
  };
  el.onkeydown = e => {
    const arrows = { ArrowRight: [24, 0], ArrowLeft: [-24, 0], ArrowUp: [0, -24], ArrowDown: [0, 24] };
    if (arrows[e.key]) shift(layer ? pan : pose, ...arrows[e.key]);
    else if (e.key === "+" || e.key === "=") zoom(1.2);
    else if (e.key === "-") zoom(1 / 1.2);
    else return;
    e.preventDefault();
  };
}

$("language").onclick = () => {
  ru = !ru;
  url.searchParams.set("lang", text("en", "ru"));
  history.replaceState(null, "", url);
  translate();
};
$("theme").onchange = invalidate;
systemTheme.onchange = invalidate;
$("reset").onclick = () => {
  if (layer) Object.assign(pan, { x: 0, y: 0, zoom: 1 });
  else Object.assign(pose, { angle: -1.09, elevation: .83, zoom: 1 });
  invalidate();
};
$("plus").onclick = () => zoom(1.2);
$("minus").onclick = () => zoom(1 / 1.2);
let assemblyRevision;
function changeView(showLayer) {
  if (!sample || showLayer === layer) return;
  stop();
  layer = showLayer;
  if (layer) {
    assemblyRevision = revision;
    if (revision === "jam") revision = "fixed";
  } else {
    revision = assemblyRevision;
  }
  update();
}
$("model").onclick = () => changeView(false);
$("slice").onclick = () => changeView(true);
$("toggle").onclick = () => {
  changeView(!layer);
  if (matchMedia("(max-width: 780px)").matches) {
    document.querySelector(".workbench").scrollIntoView({block: "start"});
  }
};
$("marker").onclick = () => { $("fixed").click(); $("fixed").focus({preventScroll: true}); };
for (const id of ["stock", "jam", "fixed"]) {
  $(id).onclick = () => {
    stop();
    revision = id;
    update();
  };
}
travel.oninput = () => { stop(); move(); };
new ResizeObserver(invalidate).observe(canvas.parentElement);

async function start() {
  translate();
  const response = await fetch("pocket.json?v=2");
  if (!response.ok) throw new Error("Missing sample");
  const data = await response.json();
  const gl = canvas.getContext("webgl", {antialias: true, alpha: true});
  if (gl) {
    renderer = globalThis.LoopRenderer(canvas, gl);
    renderer.installMeshes(Object.fromEntries(Object.entries(data.meshes).map(([id, stl]) => [id, {stl}])));
  } else {
    revision = "fixed";
    layer = true;
    $("model").disabled = true;
    $("toggle").hidden = true;
    $("noGL").hidden = false;
  }
  sample = data;
  travel.max = sample.lift.length - 1;
  travel.value = sample.contactMesh.index;
  const peak = Math.max(...sample.contacts);
  const points = sample.contacts.map((v, i) => i + "," + (24 - 22 * v / peak));
  $("chart").firstElementChild.setAttribute("d", "M" + points.join(" L") + "Z");
  $("status").hidden = true;
  update();
}

start().catch(error => {
  console.error(error);
  failed = true;
  translate();
});
