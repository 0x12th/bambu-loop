"use strict";

const $ = id => document.getElementById(id);
const G = globalThis.LoopGeometry;
const canvas = $("canvas"), paths = $("paths"), travel = $("travel");
const systemTheme = matchMedia("(prefers-color-scheme: dark)");
const url = new URL(location.href);
let ru = (url.searchParams.get("lang") || navigator.language).toLowerCase().startsWith("ru");
let failed = false;
let sample, renderer, revision = "before", layer = false, drag, pending;
const pose = { angle: -1.09, elevation: .83, zoom: 1 };
const pan = { x: 0, y: 0, zoom: 1 };

const labels = {
  viewer: ["Interactive demo", "Интерактивное демо"], theme: ["Appearance", "Тема"],
  view: ["View", "Вид"], version: ["Revision", "Версия"],
  fit: ["Reset view", "Вернуть исходный вид"], plus: ["Zoom in", "Приблизить"], minus: ["Zoom out", "Отдалить"],
  rotate: ["Drag or use arrows to rotate. Use + or − to zoom.", "Вращение мышью или стрелками. Масштаб клавишами + и −."],
  pan: ["Drag or use arrows to move. Use + or − to zoom.", "Перемещение мышью или стрелками. Масштаб клавишами + и −."],
};
const russian = {
  demo: "Демо", auto: "Как в системе", light: "Светлая", dark: "Тёмная", install: "Установка",
  assembly: "Сборка", see: "Показать правку", before: "До", after: "После",
  lift: "Подъём панели", infill: "Заполнение", walls: "Стенки", new: "Новые стенки", part: "Лицевая панель",
  edit: "Сделай сквозное отверстие Ø3 мм", here: "здесь.",
  intro: "По метке Codex вырезал отверстие в панели. Остальные десять деталей остались без изменений.",
  diff: "Показать правку в коде", source: "Исходный model.py", profile: "A1 · 0,4 мм · Generic PLA",
  metric: "Оценка", time: "Время печати", grams: "Пластик", layers: "Слои",
  noGL: "Для 3D нужен WebGL. Можно сравнить траектории нарезки.",
  disclosure: "В демо показаны две готовые версии с одинаковым профилем и раскладкой. Правки и нарезка выполняются локально на Mac.",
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

function update() {
  if (!sample) return;
  canvas.hidden = $("lift").hidden = layer;
  paths.hidden = $("legend").hidden = !layer;
  $("model").setAttribute("aria-pressed", !layer);
  $("slice").setAttribute("aria-pressed", layer);
  $("caption").textContent = layer ? text("Layer ", "Слой ") + sample.pathLayer
    : Object.keys(sample.parts).length + text(" parts", " деталей");
  $("toggle").firstElementChild.textContent = layer ? text("Back to assembly", "Вернуться к сборке")
    : text("Inspect the new walls", "Показать новые стенки");
  $("legend").lastElementChild.hidden = revision === "before";
  const delta = sample.after.seconds - sample.before.seconds;
  $("delta").textContent = (delta > 0 ? "+" : "") + delta + text(" s", " с");
  const rows = document.querySelector("table").rows;
  for (const [i, id] of ["before", "after"].entries()) {
    const {seconds, grams, layers} = sample[id];
    $(id).setAttribute("aria-pressed", revision === id);
    for (const row of rows) row.cells[i + 1].classList.toggle("active", revision === id);
    rows[1].cells[i + 1].textContent = duration(seconds);
    rows[2].cells[i + 1].textContent = number(grams) + text(" g", " г");
    rows[3].cells[i + 1].textContent = layers;
  }
  const positions = sample.lift.length;
  $("check").lastElementChild.textContent = text(
    sample[revision].overlaps + " overlaps at " + positions + " sampled positions",
    "Проверено позиций " + positions + " · пересечений " + sample[revision].overlaps);
  move();
}

function move() {
  if (!sample) return;
  const height = number(sample.lift[travel.value][0]) + text(" mm", " мм");
  document.querySelector("output").textContent = height;
  travel.setAttribute("aria-valuetext", height);
  invalidate();
}

function drawAssembly() {
  const {clientWidth: w, clientHeight: h} = canvas;
  if (!w || !h || !renderer) return;
  const parts = {...sample.parts};
  const plate = parts.faceplate = {...parts.faceplate, matrix: sample.lift[travel.value][1]};
  if (revision === "after") plate.mesh = sample.afterMesh;
  const distance = Math.max(108, (w > 540 ? 126 : 118) * h / w) / pose.zoom;
  const view = renderer.camera([0, 0, 8], distance, pose.angle, pose.elevation);
  renderer.draw(view, parts, id => parts[id].color);

  // The recorded pin is valid only on the unmodified faceplate.
  if (revision !== "before") return;
  const local = G.local(sample.parts.faceplate.matrix, sample.pin);
  const delta = G.subtract(G.point(plate.matrix, local), view.eye);
  const depth = G.dot(delta, view.forward);
  if (depth <= 0 || delta[2] >= 0) return;
  const factor = h * view.f / (2 * depth);
  const x = w / 2 + G.dot(delta, view.right) * factor;
  const y = h / 2 - G.dot(delta, view.up) * factor;
  if (x < 16 || x > w - 16 || y < 16 || y > h - 16) return;
  const marker = $("marker");
  marker.style.left = x + "px";
  marker.style.top = y + "px";
  marker.hidden = false;
  const bubble = marker.lastElementChild;
  const half = bubble.offsetWidth / 2 + 5;
  bubble.style.transform = "translate(" + (G.clamp(x, half, w - half) - x) + "px," + (y > h - 60 ? "-74px" : "0") + ")";
}

function drawPaths() {
  const {clientWidth: w, clientHeight: h} = paths;
  const ratio = Math.min(devicePixelRatio || 1, 2);
  paths.width = Math.round(w * ratio);
  paths.height = Math.round(h * ratio);
  const ctx = paths.getContext("2d");
  const scale = Math.min(w / 23, h / 14) * pan.zoom;
  ctx.scale(ratio, ratio);
  ctx.translate(w / 2 - scale * pan.x, h / 2 + scale * pan.y);
  ctx.scale(scale, -scale);
  // Resolve light-dark() through the actual legend, including manual theme changes.
  const [fill, outline, cut] = Array.from($("legend").children,
    item => getComputedStyle(item, "::before").backgroundColor);
  ctx.lineCap = "round";
  // Coordinates in this recorded layer are relative to the centre of the cut.
  for (const [x, y, u, v, wall] of sample[revision].paths) {
    const rim = revision === "after" && wall && Math.hypot(x, y) < 2.6;
    ctx.strokeStyle = rim ? cut : wall ? outline : fill;
    ctx.lineWidth = wall ? .33 : .31;
    ctx.beginPath();
    ctx.moveTo(x, y);
    ctx.lineTo(u, v);
    ctx.stroke();
  }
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
    const scale = Math.min(paths.clientWidth / 23, paths.clientHeight / 14) * pan.zoom;
    pan.x = G.clamp(initial.x - dx / scale, -13, 50);
    pan.y = G.clamp(initial.y + dy / scale, -6, 37);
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
$("model").onclick = () => { layer = false; update(); };
$("slice").onclick = () => { layer = true; update(); };
$("toggle").onclick = () => {
  layer = !layer;
  if (layer) { revision = "after"; $("reset").click(); }
  update();
  if (matchMedia("(max-width: 780px)").matches) {
    document.querySelector(".workbench").scrollIntoView({block: "start"});
  }
};
$("marker").onclick = () => { $("after").click(); $("after").focus({preventScroll: true}); };
$("before").onclick = () => { revision = "before"; update(); };
$("after").onclick = () => { revision = "after"; update(); };
travel.oninput = move;
new ResizeObserver(invalidate).observe(canvas.parentElement);

async function start() {
  translate();
  const response = await fetch("pocket.json");
  if (!response.ok) throw new Error("Missing sample");
  const data = await response.json();
  const gl = canvas.getContext("webgl", {antialias: true, alpha: true});
  if (gl) {
    renderer = globalThis.LoopRenderer(canvas, gl);
    renderer.installMeshes(Object.fromEntries(Object.entries(data.meshes).map(([id, stl]) => [id, {stl}])));
  } else {
    layer = true;
    $("model").disabled = true;
    $("toggle").hidden = true;
    $("noGL").hidden = false;
  }
  sample = data;
  travel.max = sample.lift.length - 1;
  $("status").hidden = true;
  update();
}

start().catch(error => {
  console.error(error);
  failed = true;
  translate();
});
