"use strict";

(() => {
  const G = globalThis.LoopGeometry;
  const { language, t, number, metricValue } = globalThis.LoopI18n;
  const $ = id => document.getElementById(id);
  const canvas = $("canvas");
  const gl = canvas.getContext("webgl", { antialias: true, alpha: true });
  const colors = {
    base: "#b5b5b3", key: "#eeede9", inner: "#dd9654", outer: "#747471", bearing: "#e7c999",
    head: "#858582", spring: "#b1b1af", lock: "#6d6d6b", play: "#939391", tip: "#7c7c79", fit: "#b5b5b3", pin: "#dd9654",
  };
  const names = {
    base: t("base"), key: t("key"), inner: t("inner"), outer: t("outer"),
    bearing: t("bearing"), bearing1: t("bearingRight"), "bearing-1": t("bearingLeft"), head1: t("headRight"), "head-1": t("headLeft"),
    spring1: t("springRight"), "spring-1": t("springLeft"), lockB: t("lockB"), lockK: t("lockK"),
    play: "PLAY", tip: t("tip"), fit: t("coupon"), pin: t("shaft"),
  };
  let assembly = null;
  const assemblyColors = new Map();
  const label = id => assembly ? assembly.labels[id] || id : names[id] || names[id.replace(/^aux-/, "")] || id;
  const color = id => assembly ? assemblyColors.get(id) : colors[id] || colors[Object.keys(colors).find(key => id.startsWith(key))] || "#aaaaaa";
  const shortHash = value => String(value || "—").slice(0, 10);
  const coordinates = value => Array.isArray(value) ? value.map(v => number(v, 4)).join(" · ") : "—";
  const create = (tag, text, className) => {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (className) node.className = className;
    return node;
  };
  const message = (text, error = false) => {
    $("selectionMessage").textContent = text;
    $("selectionMessage").classList.toggle("error", error);
  };

  let state = null, geometry = null, geometryRevision = null, scene = "assembly", frameIndex = 0;
  let hidden = new Set(), selectedPin = null, pointer = null;
  let selectionBusy = false, queuedSelection, sendingSelection = null, selectionEpoch = 0, selectionError = "", restoredSelection = false;
  let angle = -Math.PI * .29, elevation = .7, distance = 160, target = [0, 0, 17];
  let refreshPending = false, disposed = false, lastStateText = null;
  const vertices = {}, buffers = {};
  let program, uniforms, positionAttribute, normalAttribute, contactBuffer;

  function showError(text) {
    $("loadError").textContent = text;
    $("loadError").hidden = false;
  }

  function shader(type, source) {
    const item = gl.createShader(type);
    gl.shaderSource(item, source);
    gl.compileShader(item);
    if (!gl.getShaderParameter(item, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(item));
    return item;
  }

  function initializeWebGL() {
    program = gl.createProgram();
    gl.attachShader(program, shader(gl.VERTEX_SHADER, `
      attribute vec3 position, normal;
      uniform mat4 model, view, projection;
      varying vec3 surfaceNormal;
      void main() {
        gl_Position = projection * view * model * vec4(position, 1.0);
        surfaceNormal = mat3(model) * normal;
      }
    `));
    gl.attachShader(program, shader(gl.FRAGMENT_SHADER, `
      precision mediump float;
      uniform vec3 color;
      varying vec3 surfaceNormal;
      void main() {
        vec3 n = normalize(surfaceNormal);
        float light = .51 + .36 * max(dot(n, normalize(vec3(.4, -.6, 1.))), 0.)
          + .13 * abs(dot(n, normalize(vec3(-.6, .4, .5))));
        gl_FragColor = vec4(color * light, 1.);
      }
    `));
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(program));
    gl.useProgram(program);
    uniforms = Object.fromEntries(["model", "view", "projection", "color"].map(name => [name, gl.getUniformLocation(program, name)]));
    positionAttribute = gl.getAttribLocation(program, "position");
    normalAttribute = gl.getAttribLocation(program, "normal");
    gl.enableVertexAttribArray(positionAttribute);
    gl.enableVertexAttribArray(normalAttribute);
    gl.enable(gl.DEPTH_TEST);
    contactBuffer = gl.createBuffer();
    gl.clearColor(0, 0, 0, 0);
  }

  function installMeshes(meshes) {
    for (const buffer of Object.values(buffers)) gl.deleteBuffer(buffer);
    for (const key of Object.keys(buffers)) delete buffers[key];
    for (const key of Object.keys(vertices)) delete vertices[key];
    for (const [id, mesh] of Object.entries(meshes)) {
      const points = G.readSTL(mesh.stl);
      vertices[id] = points;
      const data = [];
      for (let i = 0; i < points.length; i += 3) {
        const vector = G.cross(G.subtract(points[i + 1], points[i]), G.subtract(points[i + 2], points[i]));
        const normal = Math.hypot(...vector) > 1e-12 ? G.normalize(vector) : [0, 0, 1];
        for (let j = 0; j < 3; j++) data.push(...points[i + j], ...normal);
      }
      const buffer = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(data), gl.STATIC_DRAW);
      buffers[id] = buffer;
    }
  }

  function currentFrame() {
    return geometry?.frames?.[frameIndex] || { stroke_mm: 0, parts: {}, hits: [] };
  }

  function allParts() {
    return scene === "fit" ? geometry?.fit?.parts || {} : currentFrame().parts;
  }

  function visibleParts() {
    return Object.fromEntries(Object.entries(allParts()).filter(([id]) => !hidden.has(id)));
  }

  // Keep the user's angle and zoom when a narrow Codex panel changes size.
  let framing = 1;
  function fitScale() {
    const aspect = canvas.clientWidth / canvas.clientHeight;
    if (assembly) {
      return scene === "fit" ? Math.max(1.72, 1.38 / aspect) : Math.max(2.06, 1.95 / aspect);
    }
    return scene === "fit" ? Math.max(1.19, 1.75 / aspect) : Math.max(2.3, 2.1 / aspect);
  }

  function resetView() {
    const bounds = G.bounds(allParts(), vertices);
    target = bounds.center;
    framing = fitScale();
    distance = Math.max(...bounds.size) * framing;
    angle = scene === "fit" ? -Math.PI / 2 : assembly ? -Math.PI * .395 : -Math.PI * .29;
    elevation = scene === "fit" ? (assembly ? 1.40 : 1.03) : assembly ? .57 : .7;
  }

  function camera() {
    const f = 1 / Math.tan(42 * Math.PI / 360), aspect = canvas.clientWidth / canvas.clientHeight;
    const eye = G.add(target, [distance * Math.cos(elevation) * Math.cos(angle), distance * Math.cos(elevation) * Math.sin(angle), distance * Math.sin(elevation)]);
    const forward = G.normalize(G.subtract(target, eye));
    const right = G.normalize(G.cross(forward, [0, 0, 1]));
    const up = G.cross(right, forward);
    const view = [right[0], up[0], -forward[0], 0, right[1], up[1], -forward[1], 0,
      right[2], up[2], -forward[2], 0, -G.dot(right, eye), -G.dot(up, eye), G.dot(forward, eye), 1];
    const near = Math.max(.1, distance / 1200), far = Math.max(3000, distance * 3);
    const projection = [f / aspect, 0, 0, 0, 0, f, 0, 0, 0, 0, (far + near) / (near - far), -1, 0, 0, 2 * far * near / (near - far), 0];
    return { f, aspect, eye, forward, right, up, view, projection };
  }

  function visibleHits() {
    return scene === "assembly" ? currentFrame().hits.filter(hit => hit.pair.every(id => !hidden.has(id))) : [];
  }

  function renderContacts(hits) {
    // Reveal buried interference even through the lid. Picking uses the visible source geometry.
    if (!hits.length) return;
    gl.disable(gl.DEPTH_TEST);
    gl.disableVertexAttribArray(normalAttribute);
    gl.vertexAttrib3f(normalAttribute, 0, 0, 1);
    gl.uniformMatrix4fv(uniforms.model, false, [1,0,0,0, 0,1,0,0, 0,0,1,0, 0,0,0,1]);
    gl.uniform3f(uniforms.color, 1, .14, .04);
    gl.bindBuffer(gl.ARRAY_BUFFER, contactBuffer);
    gl.vertexAttribPointer(positionAttribute, 3, gl.FLOAT, false, 0, 0);
    for (const hit of hits) {
      if (!hit.triangles_f32) continue;
      hit.vertices ??= new Float32Array(Uint8Array.from(atob(hit.triangles_f32), c => c.charCodeAt(0)).buffer);
      gl.bufferData(gl.ARRAY_BUFFER, hit.vertices, gl.STREAM_DRAW);
      gl.drawArrays(gl.TRIANGLES, 0, hit.vertices.length / 3);
    }
    gl.enableVertexAttribArray(normalAttribute);
    gl.enable(gl.DEPTH_TEST);
  }

  function render() {
    if (disposed || !gl) return;
    const ratio = Math.min(devicePixelRatio || 1, 2);
    const width = Math.max(1, Math.round(canvas.clientWidth * ratio)), height = Math.max(1, Math.round(canvas.clientHeight * ratio));
    if (canvas.width !== width || canvas.height !== height) { canvas.width = width; canvas.height = height; }
    gl.viewport(0, 0, width, height);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    if (geometry) {
      const view = camera();
      gl.uniformMatrix4fv(uniforms.view, false, view.view);
      gl.uniformMatrix4fv(uniforms.projection, false, view.projection);
      for (const [id, part] of Object.entries(visibleParts())) {
        if (!buffers[part.mesh]) continue;
        gl.bindBuffer(gl.ARRAY_BUFFER, buffers[part.mesh]);
        gl.vertexAttribPointer(positionAttribute, 3, gl.FLOAT, false, 24, 0);
        gl.vertexAttribPointer(normalAttribute, 3, gl.FLOAT, false, 24, 12);
        gl.uniformMatrix4fv(uniforms.model, false, part.matrix);
        const hex = color(id);
        gl.uniform3fv(uniforms.color, [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16) / 255));
        gl.drawArrays(gl.TRIANGLES, 0, vertices[part.mesh].length);
      }
      renderContacts(visibleHits());
      renderMarker(view);
    }
  }

  // Coalesce pointer events and keep the GPU idle when the view is stationary.
  let pendingFrame = false;
  function invalidate() {
    if (pendingFrame) return;
    pendingFrame = true;
    requestAnimationFrame(() => { pendingFrame = false; render(); });
  }

  function pinIsStale(pin) {
    return Boolean(state?.stale || pin?.stale || pin?.revision !== geometryRevision);
  }

  function renderMarker(view) {
    $("marker").hidden = true;
    if (!selectedPin || selectionBusy || queuedSelection !== undefined) return;
    const stale = pinIsStale(selectedPin);
    const bubble = $("selectionLabel");
    if (stale || selectedPin.scene !== scene) { bubble.hidden = true; return; }
    const part = visibleParts()[selectedPin.part_id];
    if (!part) { bubble.hidden = true; return; }
    // Coordinates always belong to the acknowledged revision and local mesh.
    const world = G.point(part.matrix, selectedPin.local_mm), relative = G.subtract(world, view.eye);
    const depth = G.dot(relative, view.forward);
    if (depth <= 0) { bubble.hidden = true; return; }
    const x = G.dot(relative, view.right) * view.f / (depth * view.aspect);
    const y = G.dot(relative, view.up) * view.f / depth;
    if (Math.abs(x) > 1 || Math.abs(y) > 1) { bubble.hidden = true; return; }
    const px = (x + 1) * canvas.clientWidth / 2, py = (1 - y) * canvas.clientHeight / 2;
    $("marker").hidden = false;
    $("marker").style.left = `${px}px`;
    $("marker").style.top = `${py}px`;
    bubble.hidden = false;
    bubble.style.left = `${G.clamp(px - bubble.offsetWidth / 2, 8, Math.max(8, canvas.clientWidth - bubble.offsetWidth - 8))}px`;
    bubble.style.top = `${G.clamp(py + 14, 8, Math.max(8, canvas.clientHeight - bubble.offsetHeight - 8))}px`;
  }

  function configureAssembly(report) {
    assembly = report.assembly;
    const title = assembly?.title || "PLAY v12b";
    document.title = "Bambu Loop · " + title;
    $("modelTitle").textContent = title;
    if (!assembly) return;
    const {part} = assembly;
    $("fitTab").textContent = t("plate");
    $("plateTitle").textContent = label(part);
    $("plateDetails").textContent = t("profileDetails");
    $("motionTitle").textContent = t("lift");
    const end = report.check.stroke_mm[1];
    $("stroke").max = end;
    $("stroke").setAttribute("aria-label", t("liftLabel", label(part)));
    $("pressed").textContent = end.toLocaleString(language);
    $("pressed").title = t("liftEnd", $("pressed").textContent);
    $("pressed").setAttribute("aria-label", $("pressed").title);
    $("rest").title = t("returnPart");
    $("checkInfo").textContent = t("liftCheck", label(part), report.check.samples);
    $("checkLimits").textContent = t("liftLimits");
    $("fitInfo").firstChild.textContent = label(part) + " · " + t("size");
    $("fitDiameters").textContent = report.dimensions_mm[part].map(v => number(v, 1)).join(" × ") + " " + t("mm");
    const columns = new Map();
    const palette = [
      ["#858585", "#9a9a9a", "#afafaf", "#c4c4c4", "#d9d9d9", "#eeeeee"],
      ["#967d68", "#ad937c", "#c3a990", "#d6bfa6", "#e7d4be", "#f6e8d6"],
    ];
    for (const [id, body] of Object.entries(geometry.frames[0].parts)) {
      const key = body.matrix.slice(12, 14).join(",");
      if (!columns.has(key)) columns.set(key, []);
      columns.get(key).push([id, body.matrix[14]]);
    }
    [...columns.values()].forEach((group, i) => {
      const colors = palette[i % palette.length];
      group.sort((a,b) => a[1] - b[1]).forEach(([id], j) => {
        const index = group.length === 1 ? 2 : Math.round(j * (colors.length-1) / (group.length-1));
        assemblyColors.set(id, assembly.colors?.[id] ?? colors[index]);
      });
    });
  }

  function updateMotion() {
    const frame = currentFrame();
    $("strokeValue").textContent = number(frame.stroke_mm);
    $("stroke").value = frame.stroke_mm;
    $("motion").hidden = scene !== "assembly";
    $("fitInfo").hidden = scene !== "fit";
    $("hideKey").hidden = Boolean(assembly) || scene !== "assembly";
    $("sceneName").textContent = assembly
      ? "· " + label(assembly.part)
      : scene === "assembly" ? "· Stand" : "· Fit";
    const hits = visibleHits();
    $("currentHit").textContent = scene === "assembly" && hits.length
      ? `${hits.length === 1 ? hits[0].pair.map(label).join(" / ") : t("visibleSum")} · ${number(hits.reduce((sum, hit) => sum + hit.volume_mm3, 0), 4)} ${t("cubic")}`
      : "";
    const diameters = state?.current?.diameters_mm;
    if (!assembly) $("fitDiameters").textContent = diameters ? `Ø ${number(diameters.left)} / Ø ${number(diameters.right)} ${t("mm")}` : t("noSize");
    canvas.dataset.scene = scene;
    canvas.dataset.strokeMm = String(frame.stroke_mm);
    canvas.dataset.revision = geometryRevision || "";
  }

  function setStroke(value) {
    if (!geometry?.frames?.length) return;
    frameIndex = geometry.frames.reduce((best, frame, i) => Math.abs(frame.stroke_mm - value) < Math.abs(geometry.frames[best].stroke_mm - value) ? i : best, 0);
    updateMotion();
  }

  function setScene(value, clearSelection = true) {
    if (value !== scene && clearSelection && ((selectedPin && !pinIsStale(selectedPin)) || selectionBusy || queuedSelection !== undefined)) queueSelection(null);
    scene = value;
    hidden = new Set();
    $("assemblyTab").setAttribute("aria-pressed", String(value === "assembly"));
    $("fitTab").setAttribute("aria-pressed", String(value === "fit"));
    resetView();
    updateMotion();
    renderParts();
  }

  function renderParts() {
    if (queuedSelection !== null && [selectedPin, sendingSelection, queuedSelection].some(point => point && point.scene === scene && hidden.has(point.part_id))) queueSelection(null);
    $("parts").replaceChildren();
    for (const id of Object.keys(allParts())) {
      const item = create("label", undefined, "part-label");
      const input = document.createElement("input");
      input.type = "checkbox";
      input.checked = !hidden.has(id);
      input.addEventListener("change", () => {
        if (input.checked) hidden.delete(id);
        else {
          hidden.add(id);
          if (selectedPin?.part_id === id || sendingSelection?.part_id === id || queuedSelection?.part_id === id) queueSelection(null);
        }
        updateMotion();
      });
      const swatch = create("span", undefined, "swatch");
      swatch.style.backgroundColor = color(id);
      const name = create("span", label(id));
      name.title = `${label(id)} · ${id}`;
      item.append(input, swatch, name);
      $("parts").append(item);
    }
    updateMotion();
  }

  function renderCollisions() {
    const items = state?.current?.collisions || [];
    $("collisionCount").textContent = state?.current && !state.stale ? String(items.length) : "—";
    $("collisionCount").classList.toggle("danger", items.length > 0);
    $("collisions").replaceChildren();
    if (!state?.current) {
      $("collisions").append(create("p", t("unchecked")));
      return;
    }
    if (!items.length) {
      $("collisions").append(create("p", state.stale ? t("oldCheck") : t("noHit"), "collision-clear"));
    }
    for (const collision of items) {
      const button = create("button", undefined, "collision-item");
      button.append(create("strong", collision.pair.map(label).join(" / ")));
      const onset = collision.onset_bracket_mm;
      const beginning = collision.first_mm === 0 ? t("atRest")
        : onset ? t("bracket", number(onset[1]), number(onset[0]))
        : t("first", number(collision.first_mm));
      button.append(create("span", `${beginning} · ${t("peak", number(collision.max_mm3, 4), number(collision.peak_mm))}`));
      button.append(create("span", t("showHit")));
      button.addEventListener("click", () => {
        showPanel(null);
        if (scene !== "assembly") setScene("assembly");
        setStroke(collision.first_mm);
        hidden = new Set(Object.keys(allParts()).filter(id => !collision.pair.includes(id)));
        resetView();
        renderParts();
        $("stage").scrollIntoView({block: "nearest"});
      });
      $("collisions").append(button);
    }
  }

  function makeMetric(title, value, previous, baseline, unit = "", warning = false) {
    const card = create("div", undefined, "metric-card");
    card.append(create("span", title, "metric-label"));
    card.append(create("strong", `${value == null ? "—" : metricValue(value)}${value != null && unit ? ` ${unit}` : ""}`, warning ? "warn" : ""));
    if (previous != null) card.append(create("small", `${t("was")} ${metricValue(previous)}${unit ? ` ${unit}` : ""}`));
    if (baseline != null && baseline !== previous && (previous != null || baseline !== value)) card.append(create("small", `${t("original")} ${metricValue(baseline)}${unit ? ` ${unit}` : ""}`));
    return card;
  }

  function renderStand() {
    const report = state?.current, stand = report?.stand;
    $("standPanel").hidden = !stand;
    if (!stand) return;
    const sliced = stand.slice, baseline = stand.baseline, plate = stand.plate;
    $("standState").textContent = state.stale ? t("outdated") : stand.error ? t("sliceError") : sliced ? t("sliced") : t("unsliced");
    $("standMetrics").replaceChildren(
      makeMetric(t("standTime"), sliced?.estimated_time, null, baseline?.estimated_time),
      makeMetric(t("standWeight"), sliced?.grams, null, baseline?.grams, t("grams")),
      makeMetric(t("standLayers"), sliced?.layers, null, baseline?.layers),
    );
    $("standChanges").replaceChildren();
    if (plate?.changed_parts?.length) $("standChanges").append(create("span", `${t("standChanged")} · ${plate.changed_parts.map(label).join(", ")}`));
    if (plate) $("standChanges").append(create("span", `${t("profile")} ${shortHash(plate.profile_sha256)} · ${t("layout")} ${shortHash(plate.layout_sha256)}`));
    $("standResult").replaceChildren();
    if (stand.error) $("standResult").append(create("span", `${t("badStand")} ${stand.error}`));
    if (sliced?.warning) $("standResult").append(create("span", `${t("standWarning")} ${sliced.warning}`));
    if (sliced && plate?.changed_parts?.length && !state.stale) {
      const download = create("a", t("getStand"));
      download.id = "standDownload";
      download.href = "api/stand/" + encodeURIComponent(report.revision);
      download.download = "Stand-" + shortHash(report.revision) + ".3mf";
      $("standResult").append(download);
    } else {
      const reason = state.stale ? t("oldResults") : !sliced ? t("noVerified") : t("sameStand");
      $("standResult").append(create("span", t("unavailable", reason)));
    }
  }

  function renderComparison() {
    renderStand();
    const report = state?.current, previous = state?.previous, baseline = state?.baseline;
    if (!report) return;
    $("comparisonState").textContent = state.stale ? t("outdated") : report.status === "collision" ? t("conflict") : report.status === "slice_error" ? t("sliceError") : t("verified");
    $("comparison").className = "metric-grid";
    $("comparison").replaceChildren(
      makeMetric(t("printTime"), report.slice?.estimated_time, previous?.slice?.estimated_time, baseline?.slice?.estimated_time),
      makeMetric(t("filament"), report.slice?.grams, previous?.slice?.grams, baseline?.slice?.grams, t("grams")),
      makeMetric(t("layers"), report.slice?.layers, previous?.slice?.layers, baseline?.slice?.layers),
      makeMetric(t("pairs"), report.collisions?.length || 0, previous ? previous.collisions?.length || 0 : null, baseline ? baseline.collisions?.length || 0 : null, "", Boolean(report.collisions?.length)),
    );
    if (report.assembly) {
      const id = report.assembly.part;
      const volume = row => row?.cad_volumes_mm3?.[id];
      const reference = volume(previous) ?? volume(baseline);
      const change = volume(report) - reference;
      if (Number.isFinite(change) && Math.abs(change) >= .005) {
        $("comparison").append(makeMetric(t("volume"), (change > 0 ? "+" : "−") + number(Math.abs(change)), null, null, t("cubic")));
      }
    }
    $("dimensions").replaceChildren();
    const table = document.createElement("table"), header = document.createElement("tr");
    for (const title of [t("part"), t("now"), t("previous"), t("baseline")]) header.append(create("th", title));
    const head = document.createElement("thead");
    head.append(header);
    const body = document.createElement("tbody");
    for (const [id, size] of Object.entries(report.dimensions_mm || {})) {
      const row = document.createElement("tr");
      row.append(create("td", label(id)), create("td", size.map(v => number(v)).join(" × ")),
        create("td", previous?.dimensions_mm?.[id]?.map(v => number(v)).join(" × ") || "—"),
        create("td", baseline?.dimensions_mm?.[id]?.map(v => number(v)).join(" × ") || "—"));
      body.append(row);
    }
    const diameters = report.diameters_mm;
    if (diameters) {
      const row = document.createElement("tr");
      row.append(create("td", t("ends")), create("td", `${number(diameters.left)} / ${number(diameters.right)}`),
        create("td", previous?.diameters_mm ? `${number(previous.diameters_mm.left)} / ${number(previous.diameters_mm.right)}` : "—"),
        create("td", baseline?.diameters_mm ? `${number(baseline.diameters_mm.left)} / ${number(baseline.diameters_mm.right)}` : "—"));
      body.prepend(row);
    }
    table.append(head, body);
    $("dimensions").append(table);
    $("profileEvidence").replaceChildren();
    $("fitResult").replaceChildren();
    $("resultsToggle").classList.toggle("error", Boolean(report.error || report.stand?.error));
    if (report.error) $("fitResult").append(create("span", `${t("unverified")} ${report.error}`));
    if (report.slice?.warning) $("fitResult").append(create("span", `${t("warning")} ${report.slice.warning}`));
    if (!report.slice && !report.error) $("fitResult").append(create("span", t("noSlice")));
    if (report.plate) {
      const plate = report.plate;
      const preservedProfile = !baseline?.plate || plate.profile_sha256 === baseline.plate.profile_sha256;
      const preservedLayout = !baseline?.plate || plate.layout_sha256 === baseline.plate.layout_sha256;
      $("profileEvidence").append(create("span", `${preservedProfile ? "✓" : "⚠"} ${t("profile")} ${shortHash(plate.profile_sha256)} · ${preservedLayout ? "✓" : "⚠"} ${t("layout")} ${shortHash(plate.layout_sha256)}`));
      $("profileEvidence").append(create("span", plate.changed_parts?.length ? `${t("changed")} ${plate.changed_parts.map(label).join(", ")}` : t("same")));
      const path = create("span", plate.path, "mono");
      path.title = t("path");
      $("profileEvidence").append(path);
      if (!state.stale && report.status === "checked" && plate.changed_parts.length) {
        const download = create("a", assembly ? t("getPlate") + " · " + label(assembly.part) : t("getFit"));
        download.href = (assembly ? "api/plate/" : "api/fit/") + encodeURIComponent(report.revision);
        download.download = (assembly ? assembly.part : "Fit") + "-" + shortHash(report.revision) + ".3mf";
        $("fitResult").append(download);
      }
    }
  }

  const panelButtons = document.querySelectorAll("nav button[aria-controls]");
  function showPanel(active) {
    for (const button of panelButtons) {
      const open = active === button;
      button.setAttribute("aria-expanded", String(open));
      $(button.getAttribute("aria-controls")).hidden = !open;
    }
  }

  for (const button of panelButtons) {
    button.addEventListener("click", () => {
      showPanel(button.getAttribute("aria-expanded") === "true" ? null : button);
    });
  }

  function renderSelectedPin() {
    const pin = selectedPin, stale = pin && pinIsStale(pin);
    const pending = selectionBusy || queuedSelection !== undefined;
    $("selectionLabel").hidden = !pin || stale || pending || pin.scene !== scene;
    $("selectionLabel").classList.toggle("stale", Boolean(stale));
    $("pinDescription").textContent = pin ? `${label(pin.part_id)} · ${stale ? t("oldPoint") : t("inChat")}` : "";
    $("gestureHint").textContent = (!pin || stale) && !pending && !selectionError ? (stale ? t("reselect") : t("hint")) : "";
    message(selectionError || (pending ? queuedSelection === null ? t("clearing") : t("selecting") : ""), Boolean(selectionError));
    if (!pin || stale || pending) $("marker").hidden = true;
    $("selectionDetails").replaceChildren();
    if (!pin) {
      $("selectionDetails").append(create("p", t("none"), "muted"));
    } else {
      const top = create("div", undefined, "saved-pin-top");
      top.append(create("strong", `${t("point")} · ${label(pin.part_id)}`), create("span", stale ? t("oldSelection") : t("forCodex"), `pin-badge${stale ? " stale" : ""}`));
      const detail = create("details");
      const source = typeof pin.source === "string" ? pin.source : pin.source?.path || "";
      detail.append(create("summary", t("coords")),
        create("div", `${t("local")} ${coordinates(pin.local_mm)} ${t("mm")}`),
        create("div", `${t("world")} ${coordinates(pin.world_mm)} ${t("mm")}`),
        create("div", pin.scene === "assembly" ? `${assembly ? t("lift") : t("travel")} ${number(pin.stroke_mm)} ${t("mm")}` : assembly ? t("onPlate") : t("onCoupon")),
        create("small", `${shortHash(pin.revision)} · ${source}`));
      $("selectionDetails").append(top, detail);
      if (stale) $("selectionDetails").append(create("p", t("oldDetails"), "stale"));
    }
    $("pinCount").textContent = String((state?.pins?.length || 0) + Boolean(pin));
    invalidate();
  }

  function renderPins() {
    const pins = state?.pins || [];
    $("pins").replaceChildren();
    if (!pins.length) { $("pins").textContent = t("noPins"); return; }
    $("pins").append(create("h2", t("history")));
    for (const pin of [...pins].reverse().sort((a, b) => Number(pinIsStale(a)) - Number(pinIsStale(b)))) {
      const stale = pinIsStale(pin), item = create("article", undefined, "saved-pin");
      const top = create("div", undefined, "saved-pin-top");
      top.append(create("strong", label(pin.part_id)), create("span", stale ? t("stalePin") : t("saved"), `pin-badge${stale ? " stale" : ""}`));
      item.append(top, create("p", pin.note));
      const source = typeof pin.source === "string" ? pin.source : pin.source?.path || "";
      const details = create("details");
      details.append(create("summary", t("coords")),
        create("div", `${t("local")} ${coordinates(pin.local_mm)} ${t("mm")}`),
        create("div", `${t("world")} ${coordinates(pin.world_mm)} ${t("mm")}`),
        create("small", `${shortHash(pin.revision)} · ${source}`));
      item.append(details);
      $("pins").append(item);
    }
  }

  // One acknowledged point is shared with Codex. The newest unsent click replaces
  // older queued clicks, while every POST uses the previous acknowledged id.
  function queueSelection(point) {
    if (point === null && !selectedPin && !selectionBusy && queuedSelection === undefined) return;
    selectionEpoch++;
    queuedSelection = point;
    selectionError = "";
    void drainSelections();
  }

  async function drainSelections() {
    if (selectionBusy) { renderSelectedPin(); return; }
    selectionBusy = true;
    renderSelectedPin();
    try {
      while (queuedSelection !== undefined) {
        const point = queuedSelection;
        queuedSelection = undefined;
        sendingSelection = point;
        const expected_id = selectedPin?.id || null;
        const payload = point ? { ...point, expected_id } : {
          revision: state?.current?.revision || state?.revision || geometryRevision || selectedPin?.revision,
          clear: true, expected_id,
        };
        const response = await fetch("api/selection", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
        const result = await response.json();
        if (!response.ok) throw new Error(response.status === 409 ? t("selectionConflict") : `HTTP ${response.status}`);
        selectedPin = result.selection;
        if (state) state.selection = selectedPin;
      }
    } catch (error) {
      queuedSelection = undefined;
      selectionError = `${t("selectionError")} ${error.message}`;
      try {
        const actual = await fetchJSON("api/state");
        selectedPin = actual.selection || null;
        if (state) state.selection = selectedPin;
      } catch {
        state = { ...state, stale: true, offline: true };
        updateFreshness();
      }
    } finally {
      selectionBusy = false;
      sendingSelection = null;
      lastStateText = null;
      renderSelectedPin();
      if (queuedSelection !== undefined) void drainSelections();
    }
  }

  function surfaceAt(clientX, clientY) {
    const view = camera(), rect = canvas.getBoundingClientRect();
    const x = 2 * (clientX - rect.left) / rect.width - 1, y = 1 - 2 * (clientY - rect.top) / rect.height;
    const ray = G.normalize(G.add(view.forward, G.add(G.scale(view.right, x * view.aspect / view.f), G.scale(view.up, y / view.f))));
    return G.pick(view.eye, ray, visibleParts(), vertices);
  }

  function selectSurface(clientX, clientY) {
    if (!geometry) return;
    const hit = surfaceAt(clientX, clientY);
    if (!hit) { queueSelection(null); return; }
    if (state?.stale) {
      selectionError = t("blocked");
      renderSelectedPin();
      return;
    }
    queueSelection({ revision: geometryRevision, scene, part_id: hit.part_id,
      stroke_mm: scene === "assembly" ? currentFrame().stroke_mm : null,
      local_mm: hit.local_mm, triangle: hit.triangle });
  }

  async function fetchJSON(path) {
    const response = await fetch(path, { cache: "no-store" });
    const value = await response.json();
    if (!response.ok) throw new Error(value.error || `HTTP ${response.status}`);
    return value;
  }

  function updateFreshness() {
    const stale = Boolean(state?.stale);
    document.querySelector("main").classList.toggle("waiting", !state?.current);
    $("staleBanner").hidden = !stale;
    const building = !state?.offline && state?.build_state === "building";
    $("staleTitle").textContent = building ? t("building") : state?.current ? t("stale") : t("waiting");
    $("staleReason").textContent = state?.offline ? t("connection") : building ? ""
      : state?.build_state === "failed" ? t("failed") : t("rebuild", state?.rebuild_command || "rebuild_play");
  }

  async function refresh() {
    if (refreshPending || disposed || selectionBusy || queuedSelection !== undefined) return;
    const observedSelectionEpoch = selectionEpoch;
    refreshPending = true;
    $("refresh").disabled = true;
    try {
      const nextState = await fetchJSON("api/state");
      if (observedSelectionEpoch !== selectionEpoch || selectionBusy || queuedSelection !== undefined) nextState.selection = selectedPin;
      const stateText = JSON.stringify(nextState);
      if (stateText === lastStateText) {
        return;
      }
      const revision = nextState.current?.revision || nextState.revision;
      const changed = Boolean(nextState.current && revision !== geometryRevision);
      if (changed) {
        const nextGeometry = await fetchJSON(`api/scene/${encodeURIComponent(revision)}`);
        installMeshes(nextGeometry.meshes);
        geometry = nextGeometry;
        configureAssembly(nextState.current);
        geometryRevision = revision;
        frameIndex = Math.min(frameIndex, geometry.frames.length - 1);
        hidden = new Set();
        resetView();
      }
      if (observedSelectionEpoch !== selectionEpoch || selectionBusy || queuedSelection !== undefined) nextState.selection = selectedPin;
      state = nextState;
      selectedPin = nextState.selection || null;
      if (!restoredSelection && geometry) {
        restoredSelection = true;
        if (selectedPin && !pinIsStale(selectedPin)) {
          setScene(selectedPin.scene, false);
          if (selectedPin.scene === "assembly") setStroke(selectedPin.stroke_mm);
        }
      }
      lastStateText = JSON.stringify(nextState);
      $("loadError").hidden = true;
      updateFreshness();
      $("revisionLabel").textContent = state.current ? `${t("revision")} ${shortHash(geometryRevision)}` : t("build");
      if (changed) { renderParts(); updateMotion(); }
      renderCollisions();
      renderComparison();
      renderPins();
      renderSelectedPin();
      invalidate();
    } catch (error) {
      state = { ...state, stale: true, offline: true };
      lastStateText = null;
      updateFreshness();
      renderSelectedPin();
      renderPins();
      renderCollisions();
      renderComparison();
      invalidate();
      showError(t("refreshError"));
    } finally {
      refreshPending = false;
      $("refresh").disabled = false;
    }
  }

  canvas.addEventListener("pointerdown", event => {
    canvas.setPointerCapture(event.pointerId);
    if (event.button !== 0) return;
    pointer = { x: event.clientX, y: event.clientY, angle, elevation, moved: false };
  });
  canvas.addEventListener("pointermove", event => {
    if (!pointer) return;
    const dx = event.clientX - pointer.x, dy = event.clientY - pointer.y;
    if (Math.hypot(dx, dy) > 3) pointer.moved = true;
    if (pointer.moved) { angle = pointer.angle - dx * .008; elevation = G.clamp(pointer.elevation + dy * .008, -1.47, 1.47); }
  });
  canvas.addEventListener("pointerup", event => {
    if (pointer && !pointer.moved && event.button === 0) selectSurface(event.clientX, event.clientY);
    pointer = null;
  });
  canvas.addEventListener("pointercancel", () => { pointer = null; });
  canvas.addEventListener("wheel", event => {
    event.preventDefault();
    if (!geometry) return;
    if (pointer) pointer.moved = true;
    const next = G.clamp(distance * Math.exp(event.deltaY * .001), 10, Math.max(1500, framing * 1000));
    if (next === distance) return;
    // Scale the camera about the visible surface. A small off-centre
    // feature stays under the cursor without creating or moving a Pin.
    const anchor = surfaceAt(event.clientX, event.clientY)?.world_mm;
    if (anchor) target = G.add(anchor, G.scale(G.subtract(target, anchor), next / distance));
    distance = next;
  }, { passive: false });
  canvas.addEventListener("webglcontextlost", event => {
    event.preventDefault();
    disposed = true;
    showError(t("lost"));
  });
  $("assemblyTab").addEventListener("click", () => setScene("assembly"));
  const theme = $("theme");
  try {
    const saved = sessionStorage.getItem("loop-theme");
    if (saved === "dark" || saved === "light") theme.value = saved;
  } catch { /* The native selector also works with storage disabled. */ }
  theme.addEventListener("change", () => {
    try { sessionStorage.setItem("loop-theme", theme.value); } catch { /* Tab storage is optional. */ }
  });
  $("fitTab").addEventListener("click", () => setScene("fit"));
  $("resetView").addEventListener("click", resetView);
  $("stroke").addEventListener("input", event => setStroke(Number(event.target.value)));
  $("rest").addEventListener("click", () => setStroke(0));
  $("pressed").addEventListener("click", () => setStroke(Number($("stroke").max)));
  $("showAll").addEventListener("click", () => { hidden.clear(); renderParts(); });
  $("hideKey").addEventListener("click", () => {
    hidden.add("key");
    if (selectedPin?.part_id === "key" || sendingSelection?.part_id === "key" || queuedSelection?.part_id === "key") queueSelection(null);
    renderParts();
    $("partsPanel").hidePopover();
  });
  $("clearPin").addEventListener("click", () => queueSelection(null));
  document.addEventListener("keydown", event => {
    if (event.key !== "Escape" || event.target === theme) return;
    if (selectedPin || selectionBusy || queuedSelection !== undefined) queueSelection(null);
    else if (document.querySelector("nav [aria-expanded=true]")) showPanel(null);
    invalidate();
  });
  $("refresh").addEventListener("click", refresh);
  window.addEventListener("pagehide", () => { disposed = true; });

  if (!gl) {
    showError(t("noWebGL"));
    return;
  }
  try {
    initializeWebGL();
    for (const event of ["input", "click", "change", "pointerup", "wheel"]) {
      document.addEventListener(event, invalidate, { passive: true });
    }
    canvas.addEventListener("pointermove", () => { if (pointer) invalidate(); });
    new ResizeObserver(() => {
      const next = fitScale();
      if (geometry && next > 0 && Number.isFinite(next)) {
        distance *= next / framing;
        framing = next;
      }
      invalidate();
    }).observe(canvas);
    refresh();
    setInterval(refresh, 2000);
  }
  catch (error) { showError(error.message); }
})();
