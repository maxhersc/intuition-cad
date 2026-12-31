/* The design page's player for `flow`: the bodies coloured by the pressure on
   them, and the fluid's paths round them with parcels running along each at the
   solved speed (slowed to be seen). `sim` is `sim_view_flow.view`'s. */
(window.intuitionSims = window.intuitionSims || {}).flow = function (sim, c) {
  var T = c.T, parts = [];
  function floats(b64) { return new Float32Array(c.bytes(b64)); }
  function add(geometry, material) {
    var mesh = new T.Mesh(geometry, material);
    c.scene.add(mesh); parts.push(mesh);
    return mesh;
  }

  // the colours CFD pictures are read in: dark blue least, red most
  var TURBO = [0x0b1fd6, 0x0068ff, 0x00c8ff, 0x00e6a0, 0x14e014, 0x8cf000, 0xf2f200, 0xffb400, 0xff6a00, 0xf01400]
    .map(function (h) { return [(h >> 16) / 255, (h >> 8 & 255) / 255, (h & 255) / 255]; });
  var css = TURBO.map(function (k) { return "rgb(" + k.map(function (v) { return Math.round(v * 255); }).join(",") + ")"; });
  var lin = new T.Color();
  function turbo(out, i, t) {
    var x = Math.max(0, Math.min(1, t)) * (TURBO.length - 1), k = Math.min(Math.floor(x), TURBO.length - 2), f = x - k;
    lin.setRGB(TURBO[k][0] + (TURBO[k + 1][0] - TURBO[k][0]) * f, TURBO[k][1] + (TURBO[k + 1][1] - TURBO[k][1]) * f,
      TURBO[k][2] + (TURBO[k + 1][2] - TURBO[k][2]) * f, T.SRGBColorSpace);
    out[3 * i] = lin.r; out[3 * i + 1] = lin.g; out[3 * i + 2] = lin.b;
  }
  // the bodies keep their own colours; only one that encloses the flow is
  // drawn as glass, or it would hide it
  var glass = sim.skins.filter(function (s) { return s.glass; });
  glass.forEach(function (s) {
    var g = new T.BufferGeometry();
    g.setAttribute("position", new T.BufferAttribute(floats(s.positions), 3));
    g.setIndex(new T.BufferAttribute(new Uint32Array(c.bytes(s.indices)), 1));
    g.computeVertexNormals();
    add(g, new T.MeshStandardMaterial({ color: 0x9aa7b4, roughness: 0.4, transparent: true, opacity: 0.18,
      depthWrite: false, side: T.DoubleSide, clippingPlanes: c.clip }));
  });

  // each path as a thin three-sided tube, so it has a width on every screen
  var points = floats(sim.points), speeds = floats(sim.speeds), times = floats(sim.times);
  var close = new Uint8Array(c.bytes(sim.close));
  var count = speeds.length, radius = c.reach * 0.0018;
  var at = new Float32Array(count * 9), colours = new Float32Array(count * 12), faces = [], rgb = [0, 0, 0];
  var when = new Float32Array(count), offset = new Float32Array(count), totals = [], strength = new Float32Array(count);
  var along = new T.Vector3(), side = new T.Vector3(), over = new T.Vector3();
  var first = 0;
  sim.lengths.forEach(function (n, line) {
    totals.push(times[first + n - 1]);
    for (var i = first; i < first + n; i++) {
      var a = Math.max(first, i - 1), b = Math.min(first + n - 1, i + 1);
      along.set(points[3 * b] - points[3 * a], points[3 * b + 1] - points[3 * a + 1], points[3 * b + 2] - points[3 * a + 2]).normalize();
      side.set(0, 0, 1); if (Math.abs(along.z) > 0.9) side.set(1, 0, 0);
      side.cross(along).normalize(); over.crossVectors(along, side);
      turbo(rgb, 0, 0.06 + 0.94 * (speeds[i] - sim.speed_low) / (sim.speed_top - sim.speed_low || 1));
      for (var k = 0; k < 3; k++) {
        var turn = k * 2 * Math.PI / 3, u = Math.cos(turn) * radius, v = Math.sin(turn) * radius;
        at[9 * i + 3 * k] = points[3 * i] + side.x * u + over.x * v;
        at[9 * i + 3 * k + 1] = points[3 * i + 1] + side.y * u + over.y * v;
        at[9 * i + 3 * k + 2] = points[3 * i + 2] + side.z * u + over.z * v;
        colours.set([rgb[0], rgb[1], rgb[2], 0], 12 * i + 4 * k);
        if (i < first + n - 1) {
          var p = 3 * i + k, q = 3 * i + (k + 1) % 3;
          faces.push(p, q, p + 3, q, q + 3, p + 3);
        }
      }
      offset[i] = (line * 0.618034) % 1;
      // whole where the path runs by a body, thinner out in the stream
      var along_ = (i - first) / Math.max(1, n - 1);          // and ends that melt away
      strength[i] = Math.max(0, Math.min(1, along_ / 0.25, (1 - along_) / 0.2)) * (0.45 + 0.55 * close[i] / 255);
    }
    first += n;
  });
  // screen seconds: a parcel on the middle path takes three to go its length
  totals.sort(function (a, b) { return a - b; });
  var slower = 3 / (totals[Math.floor(totals.length / 2)] || 1);
  for (var i = 0; i < count; i++) when[i] = times[i] * slower;
  var tubes = null;
  if (count) {
    var g = new T.BufferGeometry();
    g.setAttribute("position", new T.BufferAttribute(at, 3));
    g.setAttribute("color", new T.BufferAttribute(colours, 4));
    g.setIndex(new T.BufferAttribute(new Uint32Array(faces), 1));
    tubes = add(g, new T.MeshBasicMaterial({ vertexColors: true, transparent: true, depthWrite: true,
                                             side: T.DoubleSide, clippingPlanes: c.clip }));
    tubes.frustumCulled = false; tubes.renderOrder = 2;
  }
  // the lines stay whole, and brighter stretches run along them
  var PERIOD = 0.9, TAIL = 0.7, DIM = 0.55, plain = colours.slice();
  for (var j = 0; j < count; j++)
    for (var k = 0; k < 3; k++) colours[12 * j + 4 * k + 3] = strength[j];
  function flow(seconds) {
    if (!tubes) return;
    for (var i = 0; i < count; i++) {
      var since = (seconds - when[i]) / PERIOD + offset[i];       // how long ago a parcel's head passed
      since -= Math.floor(since);
      var lit = DIM + (1 - DIM) * Math.sqrt(Math.max(0, 1 - since / TAIL));
      for (var k = 12 * i; k < 12 * i + 12; k++) if (k % 4 !== 3) colours[k] = plain[k] * lit;
    }
    tubes.geometry.attributes.color.needsUpdate = true;
  }
  flow(0);

  var names = sim.skins.map(function (s) { return s.body; });
  var speed = c.fmt(sim.speed_top, sim.speed_top < 1 ? 2 : 1);
  var fluid = sim.fluid === "water" ? "Water" : "Air";
  var words = fluid + (fluid === "Water" ? " flow" : "flow") + " \u00b7 up to " + c.fmt(sim.fastest_m_s, sim.fastest_m_s < 1 ? 2 : 1) + " m/s";
  var keys = [{ colours: css.slice(1), label: fluid + " speed", ends: ["slow", speed + " m/s"] }];
  if (!sim.settled) keys.push({ label: "Rough: the flow had not settled" });
  return {
    words: words, keys: keys, seconds: 10, solid: names, hide: glass.map(function (s) { return s.body; }),
    frame: function (p, seconds) { flow(seconds); },
    dispose: function () {
      parts.forEach(function (m) { c.scene.remove(m); m.geometry.dispose(); m.material.dispose(); });
    }
  };
};
