/* A design in the project's own world (`worlds/<name>.py`): the ground and things
   the world put there, and every part where the engine had it. `intuitionWorld` is
   the scene, which a playback below and a person's drive (viewer.js) both pose;
   nothing here works anything out. Poses are [x, y, z (mm), w, x, y, z]. */
window.intuitionWorld = function (told, c) {
  var T = c.T, root = new T.Group(), made = [], parts = {}, things = {}, FAR = Math.max(30000, 40 * c.reach), colours = {}, sized = {};
  c.scene.add(root);
  function keep(x) { made.push(x); return x; }
  function geometry(s) {
    var a = s.size, g, i;
    if (s.shape === "plane") return new T.PlaneGeometry(2 * (a[0] || FAR), 2 * (a[1] || FAR));
    if (s.shape === "sphere") return new T.SphereGeometry(a[0], 32, 20);
    if (s.shape === "ellipsoid") { g = new T.SphereGeometry(1, 32, 20); g.scale(a[0], a[1], a[2]); return g; }
    if (s.shape === "cylinder" || s.shape === "capsule") {
      g = new T.CylinderGeometry(a[0], a[0], 2 * a[1], 32); g.rotateX(Math.PI / 2); return g;
    }
    g = new T.BufferGeometry();
    if (s.shape === "box") {
      var at = [], x = a[0], y = a[1], z = a[2];
      [[x, y, z, 0], [x, y, z, 1], [x, y, z, 2]].forEach(function (_, k) {
        [1, -1].forEach(function (side) {
          var u = (k + 1) % 3, v = (k + 2) % 3, corner = function (p, q) { var o = []; o[k] = side * a[k]; o[u] = p * a[u]; o[v] = q * a[v]; return o; };
          var A = corner(-1, -1), B = corner(1, -1), C = corner(1, 1), D = corner(-1, 1);
          (side > 0 ? [A, B, C, A, C, D] : [A, C, B, A, D, C]).forEach(function (p) { at.push(p[0], p[1], p[2]); });
        });
      });
      g.setAttribute("position", new T.Float32BufferAttribute(at, 3));
    } else if (s.shape === "mesh") {
      g.setAttribute("position", new T.Float32BufferAttribute(s.v, 3)); g.setIndex(s.f);
    } else {                                                          // heights: rows along y, columns along x
      var p = [], f = [], r, q;
      for (r = 0; r < s.rows; r++) for (q = 0; q < s.cols; q++)
        p.push((2 * q / (s.cols - 1) - 1) * a[0], (2 * r / (s.rows - 1) - 1) * a[1], s.z[r * s.cols + q]);
      for (r = 0; r < s.rows - 1; r++) for (q = 0; q < s.cols - 1; q++) {
        i = r * s.cols + q; f.push(i, i + 1, i + s.cols + 1, i, i + s.cols + 1, i + s.cols);
      }
      g.setAttribute("position", new T.Float32BufferAttribute(p, 3)); g.setIndex(f);
    }
    g.computeVertexNormals();
    return g;
  }
  // a picture, as the engine gave it
  function picture(from) {
    var x = keep(new T.Texture(new Image()));
    x.colorSpace = T.SRGBColorSpace; x.wrapS = x.wrapT = T.RepeatWrapping; x.anisotropy = 8;
    x.image.onload = function () { x.needsUpdate = true; c.draw(); };
    x.image.src = from;
    return x;
  }
  /* Where on its picture each corner of a thing lies: `across` in dyn_scene.py, which the design's
     cameras read by, so both see one picture. */
  function lay(g, s) {
    var one = keep(g.index ? g.toNonIndexed() : g), p = one.attributes.position, uv = new Float32Array(2 * p.count), i, j;
    one.computeBoundingBox();
    var box = one.boundingBox, mid = box.getCenter(new T.Vector3()), all = box.getSize(new T.Vector3());
    if (s.shape !== "mesh") mid.set(0, 0, 0);
    var ball = s.shape === "sphere" || s.shape === "ellipsoid", flat = s.shape === "plane" || s.shape === "heights";
    var round = s.shape === "cylinder" || s.shape === "capsule", m = s.image_mm, A = new T.Vector3(), B = new T.Vector3(), C = new T.Vector3();
    for (i = 0; i < p.count; i += 3) {
      A.fromBufferAttribute(p, i); B.fromBufferAttribute(p, i + 1); C.fromBufferAttribute(p, i + 2);
      var n = B.clone().sub(A).cross(C.clone().sub(A)), a = [Math.abs(n.x), Math.abs(n.y), Math.abs(n.z)];
      var k = flat ? 2 : a[2] > a[0] && a[2] > a[1] ? 2 : a[1] > a[0] ? 1 : 0, sign = flat ? 1 : n.getComponent(k) < 0 ? -1 : 1;
      [A, B, C].forEach(function (q, w) {
        q.sub(mid);
        var u, v, turned = Math.atan2(q.y, q.x);
        if (ball) { u = 0.5 + turned / (2 * Math.PI); v = 0.5 + Math.asin(Math.max(-1, Math.min(1, 2 * q.z / all.z))) / Math.PI; }
        else {
          var side = round && k !== 2, x = side ? turned * s.size[0] : k === 2 ? q.x * sign : k === 0 ? q.y * sign : -q.x * sign;
          var wide = m ? m[0] : side ? 2 * Math.PI * s.size[0] : k === 0 ? all.y : all.x, high = m ? m[1] : k === 2 ? all.y : all.z;
          u = x / wide + 0.5; v = (k === 2 ? q.y : q.z) / high + 0.5;
        }
        uv[2 * (i + w)] = u; uv[2 * (i + w) + 1] = v;
      });
      var turn = ball ? 1 : round && k !== 2 ? 2 * Math.PI * s.size[0] / (m ? m[0] : 2 * Math.PI * s.size[0]) : 0;
      for (j = 1; turn && j < 3; j++) uv[2 * (i + j)] += turn * Math.round((uv[2 * i] - uv[2 * (i + j)]) / turn);   // over the seam
    }
    one.setAttribute("uv", new T.BufferAttribute(uv, 2));
    return one;
  }
  if (told.sky) {                                 // everything beyond: a ball round the eye, drawn first
    var ball = keep(new T.SphereGeometry(1, 48, 32)); ball.rotateX(Math.PI / 2);
    var beyond = new T.Mesh(lay(ball, { shape: "sphere" }), keep(new T.MeshBasicMaterial({ map: picture(told.sky), side: T.BackSide, depthWrite: false, depthTest: false })));
    for (var h = 0, uvs = beyond.geometry.attributes.uv; h < uvs.count; h++) uvs.setX(h, 1 - uvs.getX(h));          // (read from inside)
    beyond.renderOrder = -1000; beyond.frustumCulled = false;
    beyond.onBeforeRender = function (_r, _s, eye) { beyond.matrixWorld.makeScale(eye.near * 4, eye.near * 4, eye.near * 4).setPosition(eye.position); };
    root.add(beyond);
  }
  function set(o, p) { o.position.set(p[0], p[1], p[2]); o.quaternion.set(p[4], p[5], p[6], p[3]); }
  function group(of, name) {
    if (!of[name]) { of[name] = new T.Group(); root.add(of[name]); }
    return of[name];
  }
  (told.things || []).forEach(function (s) {
    var colour = new T.Color().setRGB(s.colour[0], s.colour[1], s.colour[2], T.SRGBColorSpace), flat = s.shape === "plane";
    // what lies on the ground (tape, a puddle) is drawn over it, and not flickering with it
    var thin = !flat && s.size && Math.min.apply(null, s.size.slice(0, s.shape === "box" ? 3 : 2)) < 1.5;
    var m = keep(new T.MeshStandardMaterial({ color: colour, roughness: 0.85, metalness: 0, transparent: s.colour[3] < 1,
      opacity: s.colour[3], side: s.shape === "heights" || s.shape === "mesh" ? T.DoubleSide : T.FrontSide,
      polygonOffset: true, polygonOffsetFactor: flat ? 2 : thin ? -2 : 1, polygonOffsetUnits: flat ? 4 : thin ? -4 : 1 }));
    if (s.image) { m.map = picture(s.image); m.color.setRGB(1, 1, 1); }
    var mesh = new T.Mesh(s.image ? lay(keep(geometry(s)), s) : keep(geometry(s)), m), to = new T.Group();
    mesh.receiveShadow = true; mesh.castShadow = !flat && !thin;
    to.add(mesh); set(to, s.at);
    if (s.shape === "capsule") [1, -1].forEach(function (side) {
      var end = new T.Mesh(keep(new T.SphereGeometry(s.size[0], 32, 20)), m);
      end.position.z = side * s.size[1]; end.castShadow = true; to.add(end);
    });
    if (flat && !s.image) {                      // lines a few lengths of the design apart, so that movement shows: not in the world
      var apart = Math.pow(10, Math.round(Math.log10(5 * c.reach))) / 2, n = Math.max(1, Math.min(60, Math.round((s.size[0] || FAR) / apart)));
      var grid = new T.GridHelper(2 * n * apart, 2 * n);
      [].concat(grid.material).forEach(function (l) { l.vertexColors = false; l.color.set(c.dark ? 0xffffff : 0x000000); l.transparent = true; l.opacity = 0.1; l.depthWrite = false; keep(l); });
      keep(grid.geometry); grid.rotation.x = Math.PI / 2; to.add(grid);
    }
    (sized[s.name] = sized[s.name] || []).push(to);
    (colours[s.name] = colours[s.name] || []).push(m);
    (s.on ? group(s.on.part ? parts : things, s.on.part || s.on.thing) : root).add(to);
  });
  var P = new T.Vector3(), Q = new T.Quaternion(), R = new T.Quaternion(), ONE = new T.Vector3(1, 1, 1), M = new T.Matrix4();
  function between(a, b, u) {
    P.set(a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u, a[2] + (b[2] - a[2]) * u);
    Q.set(a[4], a[5], a[6], a[3]).slerp(R.set(b[4], b[5], b[6], b[3]), u);
    return M.compose(P, Q, ONE);
  }
  return {
    /* What a simulation of the project's own says has changed besides where things are: {name: [r, g, b]}
       of a thing, a part or a body, and {thing: how many times its size, or [x, y, z]}, about its own middle. */
    look: function (tints, scales) {
      Object.keys(tints || {}).forEach(function (n) {
        var t = tints[n], of = colours[n] || c.bodies.filter(function (b) { return b.data.name === n || told.bodies[b.data.name] === n; })
          .map(function (b) { return b.front.material; });
        of.forEach(function (m) { m.color.setRGB(t[0], t[1], t[2], T.SRGBColorSpace); });
      });
      Object.keys(scales || {}).forEach(function (n) {
        var k = [].concat(scales[n]);
        (sized[n] || []).forEach(function (to) { to.scale.set(k[0], k.length > 1 ? k[1] : k[0], k.length > 2 ? k[2] : k[0]); });
      });
    },
    /* Everything *u* of the way from one instant to the next; `now` and `then` are {parts, things}. */
    pose: function (now, then, u) {
      var at = {};
      Object.keys(now.parts).forEach(function (n) {
        at[n] = between(now.parts[n], then.parts[n], u).clone();
        if (parts[n]) { parts[n].position.copy(P); parts[n].quaternion.copy(Q); }
      });
      Object.keys(now.things).forEach(function (n) {
        between(now.things[n], then.things[n], u);
        if (things[n]) { things[n].position.copy(P); things[n].quaternion.copy(Q); }
      });
      Object.keys(told.bodies).forEach(function (name) {
        var b = c.bodies[c.byName[name]], m = at[told.bodies[name]];
        if (b && m) { b.group.matrix.copy(m); b.group.matrixWorldNeedsUpdate = true; }
      });
      return at[told.follow] || null;
    },
    root: root,
    dispose: function () { c.bodies.forEach(function (b) { b.front.material.color.copy(b.colour); }); c.scene.remove(root); made.forEach(function (x) { x.dispose(); }); }
  };
};

/* The world the agent last ran, played back at the speed it ran. */
(window.intuitionSims = window.intuitionSims || {}).world = function (sim, c) {
  var T = c.T, world = window.intuitionWorld(sim, c), t = sim.frames.t_s, last = t[t.length - 1];
  function at(k) {
    var one = { parts: {}, things: {} };
    ["parts", "things"].forEach(function (w) {
      Object.keys(sim.frames[w]).forEach(function (n) { one[w][n] = sim.frames[w][n][k]; });
    });
    return one;
  }
  function value(rows, now) {
    var got = null;
    for (var i = 0; i < rows.length && rows[i][0] <= now; i++) got = rows[i][1];
    return got;
  }
  var path = sim.frames.parts[sim.follow], line = null;
  if (path) {                                     // where it went
    var g = new T.BufferGeometry();
    g.setAttribute("position", new T.Float32BufferAttribute([].concat.apply([], path.map(function (p) { return [p[0], p[1], p[2] + 2]; })), 3));
    line = new T.Line(g, new T.LineBasicMaterial({ color: 0x2a78d6, transparent: true, opacity: 0.55 }));
    line.frustumCulled = false; c.scene.add(line);
  }
  var k = 0;
  function moment(of, k) {
    var one = {};
    Object.keys(of || {}).forEach(function (n) { one[n] = of[n][k]; });
    return one;
  }
  c.follow(true);
  return {
    words: sim.title || "In the world “" + sim.world.replace(/^worlds\//, "").replace(/\.py$/, "") + "”",
    keys: [],
    seconds: last + 1.5,
    solid: [],
    frame: function (p, seconds) {
      var now = Math.min(seconds, last);
      if (k >= t.length - 1 || t[k] > now) k = 0;
      while (k < t.length - 2 && t[k + 1] <= now) k++;
      var n = Math.min(k + 1, t.length - 1), u = n === k ? 0 : Math.max(0, Math.min(1, (now - t[k]) / (t[n] - t[k])));
      c.chase(world.pose(at(k), at(n), u));
      world.look(moment(sim.frames.colours, k), moment(sim.frames.scales, k));
      if (line) line.geometry.setDrawRange(0, k + 1);
      var rows = { "time (s)": now };
      [sim.traces, sim.logs].forEach(function (from) {
        Object.keys(from).forEach(function (x) { rows[x] = value(from[x], now); });
      });
      c.readout(rows, now >= last ? sim.checks : []);
    },
    dispose: function () {
      world.dispose(); c.follow(false); c.readout(null);
      if (line) { c.scene.remove(line); line.geometry.dispose(); line.material.dispose(); }
    }
  };
};
/* What a script of the project worked out itself and gave to `show`. */
window.intuitionSims.own = window.intuitionSims.world;
