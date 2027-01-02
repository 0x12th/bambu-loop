"use strict";

// Shared source-mesh renderer for the local viewer and the public sample.
globalThis.LoopRenderer = (canvas, gl, studioLighting = false) => {
  const G = globalThis.LoopGeometry;
  const vertices = {}, buffers = {};
  let program, uniforms, positionAttribute, normalAttribute, contactBuffer;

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
        surfaceNormal = ${studioLighting ? "mat3(view) *" : ""} mat3(model) * normal;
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
        if (${studioLighting ? "true" : "false"}) {
          vec3 key = normalize(vec3(-.6,.8,.55));
          float diffuse = max(dot(n, key), 0.);
          float rim = pow(1. - abs(n.z), 3.);
          float gloss = pow(max(dot(n, normalize(key + vec3(0.,0.,1.))),0.), 18.);
          vec3 fill = vec3(.09,.10,.12) * (.55 + .45 * n.y);
          gl_FragColor = vec4(color * (.36 + .57 * diffuse + .13 * n.y)
            + fill + vec3(.14 * gloss + .08 * rim), 1.);
        } else {
          gl_FragColor = vec4(color * light, 1.);
        }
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

  function camera(target, distance, angle, elevation) {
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

  function draw(view, parts, color, hits = []) {
    const ratio = Math.min(devicePixelRatio || 1, 2);
    const width = Math.max(1, Math.round(canvas.clientWidth * ratio)), height = Math.max(1, Math.round(canvas.clientHeight * ratio));
    if (canvas.width !== width || canvas.height !== height) { canvas.width = width; canvas.height = height; }
    gl.viewport(0, 0, width, height);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    if (view) {
      gl.uniformMatrix4fv(uniforms.view, false, view.view);
      gl.uniformMatrix4fv(uniforms.projection, false, view.projection);
      for (const [id, part] of Object.entries(parts)) {
        if (!buffers[part.mesh]) continue;
        gl.bindBuffer(gl.ARRAY_BUFFER, buffers[part.mesh]);
        gl.vertexAttribPointer(positionAttribute, 3, gl.FLOAT, false, 24, 0);
        gl.vertexAttribPointer(normalAttribute, 3, gl.FLOAT, false, 24, 12);
        gl.uniformMatrix4fv(uniforms.model, false, part.matrix);
        const hex = color(id);
        gl.uniform3fv(uniforms.color, [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16) / 255));
        gl.drawArrays(gl.TRIANGLES, 0, vertices[part.mesh].length);
      }
      renderContacts(hits);
    }
  }

  initializeWebGL();
  return { vertices, installMeshes, camera, draw };
};
