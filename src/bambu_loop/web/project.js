"use strict";

(() => {
  const $ = id => document.getElementById(id);
  const requested = new URLSearchParams(location.search).get("lang");
  const ru = (requested || navigator.language || "en").toLowerCase().startsWith("ru");
  const words = {
    live: ["Live", "Обновляется"], disconnected: ["Reconnecting…", "Подключение…"],
    waitingTitle: ["Your project will appear here", "Здесь появится твой проект"],
    waiting: ["Bambu Loop is ready. Inspect a 3MF to see its model and print settings.", "Bambu Loop готов. При проверке 3MF здесь появятся модель и параметры печати."],
    variant: ["Project version", "Версия проекта"], baseline: ["Original", "Исходный"], current: ["Current", "Текущий"],
    plate: ["Plate", "Стол"], view: ["View", "Вид"], model: ["Model", "Модель"], layers: ["Layers", "Слои"],
    modelCanvas: ["3D model. Drag to rotate, scroll to zoom. Arrow keys rotate, plus and minus zoom.", "3D-модель. Тяни для вращения, крути колёсико для масштаба. Стрелки вращают, плюс и минус приближают."],
    pathsCanvas: ["G-code layer. Drag to pan, scroll to zoom. Arrow keys pan, plus and minus zoom.", "Слой G-code. Тяни для перемещения, крути колёсико для масштаба. Стрелки перемещают, плюс и минус приближают."],
    reset: ["Center view", "Показать целиком"], layer: ["Layer", "Слой"], mm: ["mm", "мм"], grams: ["g", "г"],
    pathNote: ["Actual G-code paths · top view · line widths are illustrative", "Реальные траектории G-code · вид сверху · ширина линий условная"],
    warnings: ["Project notes", "Примечания к проекту"], time: ["Print time", "Время печати"], weight: ["Filament", "Материал"],
    modelHint: ["Drag to rotate · scroll to zoom", "Тяни для вращения · колёсико для масштаба"],
    pathsHint: ["Drag to pan · scroll to zoom", "Тяни для перемещения · колёсико для масштаба"],
    inspecting: ["Reading project…", "Читаю проект…"], ready: ["Model ready · waiting for a slice", "Модель готова · ожидает нарезки"],
    slicing: ["Slicing… The result will appear automatically.", "Нарезка… Результат появится автоматически."],
    sliced: ["Slice ready · actual G-code", "Нарезка готова · реальные траектории G-code"],
    pending: ["Settings changed · waiting for an exported slice", "Параметры изменены · ожидает сохранения и нарезки"],
    saved: ["Experiment saved · waiting for a slice", "Вариант сохранён · ожидает нарезки"],
    error: ["The last operation failed. Waiting for the next update.", "Последняя операция завершилась ошибкой. Ожидаю обновления."],
    stale: ["Project changed. Inspect it again to refresh the model and slice.", "Проект изменился. Проверь его заново, чтобы обновить модель и нарезку."],
    connectionError: ["Cannot reach Bambu Loop. Retrying automatically…", "Нет связи с Bambu Loop. Подключаюсь снова…"],
    loadError: ["Could not load this view. Waiting for the next update.", "Не удалось загрузить этот вид. Ожидаю обновления."],
    webglError: ["3D rendering is unavailable in this browser. G-code layers remain available.", "Браузер не поддерживает 3D-просмотр. Слои G-code доступны."],
    noScene: ["Waiting for model geometry", "Ожидает геометрии модели"],
    geometryOnly: ["Model ready · save a print profile before slicing", "Модель готова · для нарезки нужен сохранённый профиль печати"],
    noPaths: ["No extrusion paths in this layer", "В этом слое нет траекторий экструзии"],
    wall_loops: ["Wall loops", "Периметры"], sparse_infill_density: ["Infill density", "Заполнение"],
    bottom_shell_layers: ["Bottom shell layers", "Слои основания"], top_shell_layers: ["Top shell layers", "Слои перекрытия"],
    layer_height: ["Layer height", "Высота слоя"], enable_support: ["Supports", "Поддержки"], brim_type: ["Brim", "Кайма"],
    enabled: ["Enabled", "Включены"], disabled: ["Disabled", "Выключены"],
    auto_brim: ["Automatic", "Автоматически"], brim_ears: ["Ears", "Ушки"], outer_only: ["Outer", "Снаружи"],
    inner_only: ["Inner", "Внутри"], outer_and_inner: ["Outer and inner", "Снаружи и внутри"], no_brim: ["None", "Без каймы"],
    updated: ["Updated", "Обновлено"],
  };
  const t = key => words[key]?.[ru ? 1 : 0] || key;
  const number = (value, digits = 2) => Number(value).toLocaleString(ru ? "ru" : "en", { maximumFractionDigits: digits });
  document.documentElement.lang = ru ? "ru" : "en";
  for (const [attribute, target] of [["data-i18n", "textContent"], ["data-label", "aria-label"], ["data-title", "title"]]) {
    for (const node of document.querySelectorAll(`[${attribute}]`)) {
      if (target === "textContent") node.textContent = t(node.getAttribute(attribute));
      else node.setAttribute(target, t(node.getAttribute(attribute)));
    }
  }
  globalThis.LoopI18n = { t: key => key };
  const G = globalThis.LoopGeometry;
  const modelCanvas = $("modelCanvas"), pathsCanvas = $("pathsCanvas"), context = pathsCanvas.getContext("2d");
  const gl = modelCanvas.getContext("webgl", { antialias: true, alpha: true });
  let renderer = null;
  try { if (gl) renderer = globalThis.LoopRenderer(modelCanvas, gl, true); } catch { /* Layer preview stays usable. */ }
  let state = null, lastRevision = null, variant = "current", plateNumber = null, mode = "model", manualPlate = false;
  let scene = null, sceneID = null, pathsID = null, encodedPaths = [], segments = new Float32Array();
  let selectedLayer = 1, selectedHeight = 0, selectedHeightKnown = false, focusRevision = null;
  let geometryKey = null, assetEpoch = 0, disposed = false, loading = false, retryAssets = false;
  const sceneCache = new Map(), pathsCache = new Map();
  let angle = -Math.PI * .29, elevation = .7, distance = 160, target = [0, 0, 0];
  let pathsCenter = [0, 0], pathsScale = 1, pathsFramed = false;
  let pathsExtent = [1, 1], pathsFit = 1, modelFit = 1;
  function fitFactor() {
    return 1.7 * Math.max(1, $("stage").clientHeight / Math.max(1, $("stage").clientWidth));
  }
  function fitPaths() {
    return Math.min(Math.max(1, $("stage").clientWidth - 44) / pathsExtent[0],
      Math.max(1, $("stage").clientHeight - 114) / pathsExtent[1]);
  }
  let framePending = false, pointer = null;

  function selectedModel() { return state?.[variant] || null; }
  function selectedPlate() { return selectedModel()?.plates.find(item => item.plate === plateNumber) || null; }
  function setError(text) { $("error").textContent = text; $("error").hidden = !text; }
  function invalidate() {
    if (framePending || disposed) return;
    framePending = true;
    requestAnimationFrame(() => { framePending = false; render(); });
  }
  function resetView() {
    if (mode === "layers") { framePaths(); }
    else if (renderer && scene) {
      const bounds = G.bounds(scene.parts, renderer.vertices);
      target = bounds.center;
      modelFit = fitFactor();
      distance = Math.max(1, ...bounds.size) * modelFit;
      angle = -Math.PI * .29;
      elevation = .7;
    }
    invalidate();
  }
  function framePaths() {
    if (!segments.length) return;
    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    for (let i = 0; i < segments.length; i += 2) {
      minX = Math.min(minX, segments[i]); maxX = Math.max(maxX, segments[i]);
      minY = Math.min(minY, segments[i + 1]); maxY = Math.max(maxY, segments[i + 1]);
    }
    pathsCenter = [(minX + maxX) / 2, (minY + maxY) / 2];
    pathsExtent = [Math.max(1, maxX - minX), Math.max(1, maxY - minY)];
    pathsScale = pathsFit = fitPaths();
    pathsFramed = true;
  }
  function render() {
    if (mode === "model") {
      if (renderer) renderer.draw(scene ? renderer.camera(target, distance, angle, elevation) : null, scene?.parts || {}, id => /^#[0-9a-f]{6}$/i.test(scene.parts[id].color) ? scene.parts[id].color : "#999c98");
      return;
    }
    const ratio = Math.min(devicePixelRatio || 1, 2), width = pathsCanvas.clientWidth, height = pathsCanvas.clientHeight;
    pathsCanvas.width = Math.max(1, Math.round(width * ratio));
    pathsCanvas.height = Math.max(1, Math.round(height * ratio));
    context.setTransform(ratio, 0, 0, ratio, 0, 0);
    context.clearRect(0, 0, width, height);
    const ink = getComputedStyle(document.body).color;
    context.strokeStyle = ink;
    context.lineWidth = Math.max(.75, Math.min(3, pathsScale * .23));
    context.lineCap = "round"; context.lineJoin = "round";
    const x = value => width / 2 + (value - pathsCenter[0]) * pathsScale;
    const y = value => height / 2 - (value - pathsCenter[1]) * pathsScale;
    context.beginPath();
    for (let i = 0; i + 3 < segments.length; i += 4) {
      context.moveTo(x(segments[i]), y(segments[i + 1]));
      context.lineTo(x(segments[i + 2]), y(segments[i + 3]));
    }
    context.stroke();
    if (!segments.length && encodedPaths.length) {
      context.fillStyle = ink;
      context.font = "12px -apple-system, BlinkMacSystemFont, sans-serif";
      context.textAlign = "center"; context.fillText(t("noPaths"), width / 2, height / 2);
    }
  }
  function updateLayer(explicit = false) {
    const plate = selectedPlate(), heights = plate?.heights || [];
    selectedLayer = Math.max(1, Math.min(selectedLayer, Math.max(1, heights.length)));
    // Keep the requested Z across comparisons to avoid rounding it on every switch.
    const displayedHeight = heights[selectedLayer - 1];
    if (displayedHeight != null && (explicit || !selectedHeightKnown)) {
      selectedHeight = displayedHeight;
      selectedHeightKnown = true;
    }
    const raw = encodedPaths[selectedLayer - 1];
    if (raw) {
      const bytes = Uint8Array.from(atob(raw), value => value.charCodeAt(0));
      if (bytes.length % 16) throw new Error("Invalid layer paths");
      const view = new DataView(bytes.buffer);
      segments = new Float32Array(bytes.length / 4);
      for (let i = 0; i < segments.length; i++) {
        segments[i] = view.getFloat32(i * 4, true);
        if (!Number.isFinite(segments[i])) throw new Error("Invalid path coordinate");
      }
    } else segments = new Float32Array();
    $("layer").max = Math.max(1, heights.length);
    $("layer").value = selectedLayer;
    $("layerValue").textContent = `${selectedLayer} / ${heights.length}`;
    $("height").textContent = displayedHeight == null ? "" : `Z ${number(displayedHeight)} ${t("mm")}`;
    if (!pathsFramed && segments.length) framePaths();
    invalidate();
  }
  function changeMode(value) {
    mode = value === "layers" && selectedPlate()?.paths ? "layers" : "model";
    $("modelCanvas").hidden = mode !== "model";
    $("pathsCanvas").hidden = mode !== "layers";
    $("layerControls").hidden = mode !== "layers";
    $("stage").dataset.mode = mode;
    for (const key of ["model", "layers"]) $(key).setAttribute("aria-pressed", String(mode === key));
    $("gesture").textContent = t(mode === "model" ? "modelHint" : "pathsHint");
    if (mode === "model" && !renderer) setError(t("webglError"));
    if (mode === "layers" && !pathsFramed && segments.length) framePaths();
    invalidate();
  }
  function nearestLayer(heights) {
    if (!heights.length || !selectedHeightKnown) return 1;
    return heights.reduce((best, value, index) => Math.abs(value - selectedHeight) < Math.abs(heights[best] - selectedHeight) ? index : best, 0) + 1;
  }
  async function asset(cache, route, id) {
    if (!cache.has(id)) {
      const promise = fetch(`api/${route}/${encodeURIComponent(id)}`, { cache: "no-store" }).then(response => {
        if (!response.ok) throw new Error("Asset unavailable");
        return response.json();
      }).catch(error => { cache.delete(id); throw error; });
      cache.set(id, promise);
      while (cache.size > 4) cache.delete(cache.keys().next().value);
    }
    return cache.get(id);
  }
  async function loadView({ focus = null, autoLayers = false } = {}) {
    const epoch = ++assetEpoch, model = selectedModel(), plate = selectedPlate();
    if (["stale", "error"].includes(state?.status)) return;
    if (!model || !plate) return;
    const nextScene = plate.scene || null, nextPaths = plate.heights.length ? plate.paths : null;
    const newGeometry = geometryKey !== `${variant}:${plateNumber}`;
    const newPlate = geometryKey && Number(geometryKey.split(":").at(-1)) !== plateNumber;
    const oldPaths = pathsID;
    $("layer").disabled = true;
    selectedLayer = focus?.layer || nearestLayer(plate.heights || []);
    if (newPlate || !geometryKey) pathsFramed = false;
    try {
      const [nextGeometry, nextEncoded] = await Promise.all([
        nextScene ? nextScene !== sceneID ? asset(sceneCache, "scene", nextScene) : scene : null,
        nextPaths && nextPaths !== pathsID ? asset(pathsCache, "paths", nextPaths) : nextPaths ? encodedPaths : [],
      ]);
      if (disposed || epoch !== assetEpoch) return;
      const initialScene = !scene;
      if (nextScene !== sceneID || newGeometry) {
        scene = nextGeometry;
        if (renderer) renderer.installMeshes(scene?.meshes || {});
      }
      sceneID = nextScene; pathsID = nextPaths; encodedPaths = nextEncoded;
      geometryKey = `${variant}:${plateNumber}`;
      setError("");
      if ((initialScene || newPlate) && renderer && scene) {
        const bounds = G.bounds(scene.parts, renderer.vertices);
        target = bounds.center;
        modelFit = fitFactor();
        distance = Math.max(1, ...bounds.size) * modelFit;
      }
      updateLayer(Boolean(focus?.layer));
      $("layer").disabled = false;
      const forced = focus ? (focus.layer ? "layers" : "model") : null;
      changeMode(forced || (autoLayers && nextPaths && nextPaths !== oldPaths ? "layers" : mode));
      $("layers").disabled = !nextPaths;
      $("empty").hidden = true;
      $("viewTabs").hidden = false;
      $("resetView").hidden = false;
      $("gesture").hidden = false;
      if (mode === "model" && !nextScene) setError(t("noScene"));
      retryAssets = false;
    } catch {
      if (epoch === assetEpoch) { setError(t("loadError")); retryAssets = true; }
    }
  }
  function fillPlates(focused = false) {
    const plates = selectedModel()?.plates || [];
    const active = plates.find(plate => plate.plate === plateNumber);
    const preferred = (mode === "layers" || state?.status === "sliced") && plates.find(plate => plate.paths) || plates.find(plate => plate.scene || plate.paths) || plates[0];
    if (!active || !manualPlate && !focused && ((!active.scene && !active.paths) || state?.status === "sliced" && !active.paths && preferred?.paths)) plateNumber = preferred?.plate ?? null;
    const selector = $("plate");
    selector.replaceChildren(...plates.map(plate => {
      const option = document.createElement("option");
      option.value = plate.plate;
      option.textContent = `${plate.plate}${plate.name ? " · " + plate.name : ""}`;
      return option;
    }));
    selector.value = String(plateNumber);
    selector.disabled = plates.length < 2;
  }
  function metadata() {
    const model = selectedModel(), plate = selectedPlate();
    const unavailable = ["stale", "error"].includes(state?.status);
    $("controls").hidden = !model || unavailable;
    $("baseline").disabled = !state?.baseline;
    for (const key of ["baseline", "current"]) $(key).setAttribute("aria-pressed", String(variant === key));
    $("projectName").textContent = model?.name || t("waitingTitle");
    document.title = model?.name ? `${model.name} · Bambu Loop` : "Bambu Loop";
    $("profile").textContent = [model?.printer, model?.process].filter(Boolean).join(" · ");
    $("profile").hidden = !$("profile").textContent;
    $("status").textContent = state?.message || t(state?.status === "ready" && model && (!model.printer || !model.process) ? "geometryOnly" : state?.status || "waiting");
    $("status").className = ["inspecting", "slicing"].includes(state?.status) ? "busy" : ["stale", "error"].includes(state?.status) ? "error" : "";
    const values = [["time", plate?.estimated_time || "—"], ["weight", plate?.grams != null ? `${number(plate.grams)} ${t("grams")}` : "—"], ["layers", plate?.heights?.length || "—"]];
    $("metrics").replaceChildren(...values.map(([key, value]) => {
      const item = document.createElement("div"), label = document.createElement("span"), strong = document.createElement("strong");
      item.className = "metric"; label.textContent = t(key); strong.textContent = value; item.append(label, strong); return item;
    }));
    $("metrics").hidden = !model;
    const format = model?.name.toLowerCase().endsWith(".gcode") ? "G-code" : "3MF";
    $("revision").textContent = model?.sha256 ? `${format} · ${model.sha256.slice(0, 10)}` : "";
    const pending = Object.entries(variant === "current" && state?.pending || {});
    $("changes").replaceChildren(...pending.flatMap(([key, value]) => {
      const name = document.createElement("dt"), result = document.createElement("dd");
      name.textContent = t(key);
      result.textContent = key === "layer_height" ? `${number(value)} ${t("mm")}` : key === "enable_support" ? t([true, 1, "1", "true"].includes(value) ? "enabled" : "disabled") : key === "brim_type" ? t(value) : String(value);
      return [name, result];
    }));
    $("changes").hidden = !pending.length;
    $("warnings").hidden = !model?.warnings?.length;
    $("warningList").replaceChildren(...(model?.warnings || []).map(text => {
      const node = document.createElement("li"); node.textContent = text; return node;
    }));
  }
  async function applyState(next) {
    state = next;
    const changed = next.revision !== lastRevision;
    if (!changed && !retryAssets) return;
    lastRevision = next.revision;
    // Keep a manual comparison between calls, then follow the next tool result.
    if (!state[variant] || (changed && state.status !== "inspecting")) variant = "current";
    let focus = null;
    if (changed && state.focus && focusRevision !== state.revision) {
      focus = state.focus; focusRevision = state.revision;
      variant = focus.variant === "baseline" && state.baseline ? "baseline" : "current";
      plateNumber = focus.plate;
    }
    fillPlates(Boolean(focus)); metadata();
    if (changed) $("updated").textContent = `${t("updated")} ${new Date().toLocaleTimeString(ru ? "ru" : "en", { hour: "2-digit", minute: "2-digit" })}`;
    if (["stale", "error"].includes(state.status)) {
      ++assetEpoch;
      scene = null; sceneID = pathsID = null; encodedPaths = []; segments = new Float32Array();
      $("viewTabs").hidden = $("resetView").hidden = $("gesture").hidden = $("layerControls").hidden = true;
      $("metrics").hidden = true;
      $("empty").hidden = true;
      setError(state.message || t(state.status)); invalidate(); return;
    }
    if (selectedModel()) await loadView({ focus, autoLayers: state.status === "sliced" });
    else {
      ++assetEpoch;
      scene = null; sceneID = pathsID = geometryKey = null; encodedPaths = []; segments = new Float32Array();
      pathsFramed = false;
      if (state.status === "waiting") {
        selectedLayer = 1; selectedHeight = 0; selectedHeightKnown = false; manualPlate = false;
      }
      $("viewTabs").hidden = $("resetView").hidden = $("gesture").hidden = $("layerControls").hidden = true;
      $("empty").hidden = false;
      setError(""); invalidate();
    }
  }
  async function poll() {
    if (disposed || loading) return;
    loading = true;
    try {
      const response = await fetch("api/state", { cache: "no-store" });
      if (!response.ok) throw new Error("State unavailable");
      const next = await response.json();
      $("connection").textContent = t("live"); $("connection").classList.remove("disconnected");
      if (retryAssets || $("error").textContent === t("connectionError")) { retryAssets = true; setError(""); }
      await applyState(next);
    } catch {
      $("connection").textContent = t("disconnected"); $("connection").classList.add("disconnected");
      setError(t("connectionError"));
    } finally { loading = false; if (!disposed) setTimeout(poll, 800); }
  }
  for (const key of ["baseline", "current"]) $(key).addEventListener("click", () => {
    if (variant === key || !state?.[key]) return;
    variant = key; fillPlates(); metadata(); loadView();
  });
  $("plate").addEventListener("change", () => { plateNumber = Number($("plate").value); manualPlate = true; pathsFramed = false; metadata(); loadView(); });
  for (const key of ["model", "layers"]) $(key).addEventListener("click", () => { setError(""); changeMode(key); });
  $("layer").addEventListener("input", () => { selectedLayer = Number($("layer").value); try { updateLayer(true); } catch { setError(t("loadError")); } });
  $("resetView").addEventListener("click", resetView);

  for (const canvas of [modelCanvas, pathsCanvas]) {
    canvas.addEventListener("pointerdown", event => {
      if (event.button !== 0 && event.button !== 2) return;
      pointer = { id: event.pointerId, x: event.clientX, y: event.clientY, pan: event.shiftKey || event.button === 2 };
      canvas.setPointerCapture(event.pointerId);
    });
    canvas.addEventListener("pointermove", event => {
      if (!pointer || pointer.id !== event.pointerId) return;
      const dx = event.clientX - pointer.x, dy = event.clientY - pointer.y;
      pointer.x = event.clientX; pointer.y = event.clientY;
      if (mode === "layers") { pathsCenter[0] -= dx / pathsScale; pathsCenter[1] += dy / pathsScale; }
      else if (pointer.pan && renderer) {
        const camera = renderer.camera(target, distance, angle, elevation), scale = distance / Math.max(1, canvas.clientHeight);
        target = G.add(target, G.add(G.scale(camera.right, -dx * scale), G.scale(camera.up, dy * scale)));
      } else { angle -= dx * .008; elevation = G.clamp(elevation + dy * .008, -Math.PI / 2 + .01, Math.PI / 2 - .01); }
      invalidate();
    });
    for (const event of ["pointerup", "pointercancel", "lostpointercapture"]) canvas.addEventListener(event, () => { pointer = null; });
    canvas.addEventListener("contextmenu", event => event.preventDefault());
    canvas.addEventListener("wheel", event => {
      event.preventDefault();
      const factor = Math.exp(G.clamp(event.deltaY, -150, 150) * .002);
      if (mode === "model") distance = G.clamp(distance * factor, .1, 100000);
      else {
        const rect = canvas.getBoundingClientRect(), x = event.clientX - rect.left - rect.width / 2, y = event.clientY - rect.top - rect.height / 2;
        const old = pathsScale;
        pathsScale = G.clamp(pathsScale / factor, .01, 10000);
        pathsCenter[0] += x / old - x / pathsScale;
        pathsCenter[1] -= y / old - y / pathsScale;
      }
      invalidate();
    }, { passive: false });
    canvas.addEventListener("keydown", event => {
      const key = event.key;
      if (!["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "+", "=", "-", "0", "Home"].includes(key)) return;
      event.preventDefault();
      if (key === "0" || key === "Home") return resetView();
      if (["+", "=", "-"].includes(key)) {
        const factor = key === "-" ? 1.15 : 1 / 1.15;
        if (mode === "model") distance *= factor; else pathsScale /= factor;
      } else if (mode === "model") {
        angle += key === "ArrowLeft" ? .12 : key === "ArrowRight" ? -.12 : 0;
        elevation = G.clamp(elevation + (key === "ArrowUp" ? .1 : key === "ArrowDown" ? -.1 : 0), -Math.PI / 2 + .01, Math.PI / 2 - .01);
      } else {
        pathsCenter[0] += (key === "ArrowLeft" ? -24 : key === "ArrowRight" ? 24 : 0) / pathsScale;
        pathsCenter[1] += (key === "ArrowUp" ? 24 : key === "ArrowDown" ? -24 : 0) / pathsScale;
      }
      invalidate();
    });
  }
  new ResizeObserver(() => {
    // Preserve user zoom as a ratio of the space available in the side panel.
    const nextFit = fitFactor();
    distance *= nextFit / modelFit;
    modelFit = nextFit;
    if (pathsFramed) {
      const next = fitPaths();
      pathsScale *= next / pathsFit;
      pathsFit = next;
    }
    invalidate();
  }).observe($("stage"));
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", invalidate);
  addEventListener("pagehide", () => { disposed = true; ++assetEpoch; });
  poll();
})();
