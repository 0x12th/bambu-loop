"use strict";

// Coordinates and matrices come from the rebuilt source. No mechanism is defined here.
globalThis.LoopGeometry = (() => {
  const add = (a, b) => a.map((v, i) => v + b[i]);
  const subtract = (a, b) => a.map((v, i) => v - b[i]);
  const scale = (a, s) => a.map(v => v * s);
  const dot = (a, b) => a.reduce((s, v, i) => s + v * b[i], 0);
  const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
  const normalize = a => scale(a, 1 / Math.hypot(...a));
  const clamp = (v, min, max) => Math.max(min, Math.min(max, v));
  const point = (matrix, v) => [0, 1, 2].map(i => matrix[i] * v[0] + matrix[4 + i] * v[1] + matrix[8 + i] * v[2] + matrix[12 + i]);

  function local(matrix, world) {
    const a = matrix.slice(0, 3), b = matrix.slice(4, 7), c = matrix.slice(8, 11);
    const d = subtract(world, matrix.slice(12, 15));
    const determinant = dot(a, cross(b, c));
    if (Math.abs(determinant) < 1e-12) throw new Error(globalThis.LoopI18n.t("invalidMatrix"));
    return [dot(d, cross(b, c)), dot(d, cross(c, a)), dot(d, cross(a, b))].map(x => x / determinant);
  }

  function readSTL(base64) {
    const bytes = Uint8Array.from(atob(base64), c => c.charCodeAt(0));
    const view = new DataView(bytes.buffer);
    if (bytes.length < 84) throw new Error(globalThis.LoopI18n.t("incomplete"));
    const count = view.getUint32(80, true);
    if (84 + count * 50 !== bytes.length) throw new Error(globalThis.LoopI18n.t("invalidSTL"));
    const vertices = [];
    for (let i = 0; i < count; i++) {
      for (let j = 0; j < 3; j++) {
        const offset = 84 + i * 50 + 12 + j * 12;
        vertices.push([view.getFloat32(offset, true), view.getFloat32(offset + 4, true), view.getFloat32(offset + 8, true)]);
      }
    }
    return vertices;
  }

  function intersect(origin, direction, vertices) {
    let distance = Infinity, triangle = -1;
    for (let i = 0; i < vertices.length; i += 3) {
      const a = vertices[i], e1 = subtract(vertices[i + 1], a), e2 = subtract(vertices[i + 2], a);
      const h = cross(direction, e2), determinant = dot(e1, h);
      if (Math.abs(determinant) < 1e-12) continue;
      const relative = subtract(origin, a), u = dot(relative, h) / determinant;
      if (u < -1e-8 || u > 1 + 1e-8) continue;
      const q = cross(relative, e1), v = dot(direction, q) / determinant;
      if (v < -1e-8 || u + v > 1 + 1e-8) continue;
      const t = dot(e2, q) / determinant;
      if (t > 1e-6 && t < distance) { distance = t; triangle = i / 3; }
    }
    return { distance, triangle };
  }

  function pick(origin, direction, parts, meshes) {
    let best = null;
    for (const [id, part] of Object.entries(parts)) {
      if (!meshes[part.mesh]) continue;
      const start = local(part.matrix, origin);
      const vector = subtract(local(part.matrix, add(origin, direction)), start);
      const hit = intersect(start, vector, meshes[part.mesh]);
      if (hit.triangle >= 0 && (!best || hit.distance < best.distance)) {
        best = { part_id: id, mesh: part.mesh, triangle: hit.triangle, distance: hit.distance,
          local_mm: add(start, scale(vector, hit.distance)), world_mm: add(origin, scale(direction, hit.distance)) };
      }
    }
    return best;
  }

  function bounds(parts, meshes) {
    const min = [Infinity, Infinity, Infinity], max = [-Infinity, -Infinity, -Infinity];
    for (const part of Object.values(parts)) {
      for (const vertex of meshes[part.mesh] || []) {
        const v = point(part.matrix, vertex);
        for (let i = 0; i < 3; i++) { min[i] = Math.min(min[i], v[i]); max[i] = Math.max(max[i], v[i]); }
      }
    }
    if (!min.every(Number.isFinite)) return { center: [0, 0, 0], size: [80, 80, 40] };
    return { center: scale(add(min, max), .5), size: subtract(max, min) };
  }

  return { add, subtract, scale, dot, cross, normalize, clamp, point, local, readSTL, pick, bounds };
})();
