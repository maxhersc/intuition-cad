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

  var range = sim.pressure.top - sim.pressure.low;
  sim.skins.forEach(function (s) {
    var at = floats(s.positions), values = floats(s.values), colours = new Float32Array(at.length);
    for (var i = 0; i < values.length; i++) c.tint(colours, i, (values[i] - sim.pressure.low) / range);
    var g = new T.BufferGeometry();
    g.setAttribute("position", new T.BufferAttribute(at, 3));
    g.setAttribute("color", new T.BufferAttribute(colours, 3));
    g.setIndex(new T.BufferAttribute(new Uint32Array(c.bytes(s.indices)), 1));
    g.computeVertexNormals();
    add(g, new T.MeshStandardMaterial({ vertexColors: true, roughness: 0.7, metalness: 0, side: T.DoubleSide,
      transparent: s.glass, opacity: s.glass ? 0.22 : 1, depthWrite: !s.glass, clippingPlanes: c.clip }));
  });

  // each path as a thin three-sided tube, so it has a width on every screen
  var points = floats(sim.points), speeds = floats(sim.speeds), times = floats(sim.times);
  var close = new Uint8Array(c.bytes(sim.close));
  var count = speeds.length, radius = c.reach * 0.0032;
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
      c.tint(rgb, 0, speeds[i] / sim.speed_top);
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
      // strong where the path runs by a body, faint out in the open stream
      strength[i] = 0.2 + 0.8 * close[i] / 255;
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
    tubes = add(g, new T.MeshBasicMaterial({ vertexColors: true, transparent: true, depthWrite: false,
                                             side: T.DoubleSide, clippingPlanes: c.clip }));
    tubes.frustumCulled = false; tubes.renderOrder = 2;
  }
  var PERIOD = 1.1, TAIL = 0.65, FAINT = 0.1;
  function flow(seconds) {
    if (!tubes) return;
    for (var i = 0; i < count; i++) {
      var since = (seconds - when[i]) / PERIOD + offset[i];       // how long ago a parcel's head passed
      since -= Math.floor(since);
      var left = Math.max(0, 1 - since / TAIL), a = strength[i] * (FAINT + (1 - FAINT) * left * left);
      colours[12 * i + 3] = colours[12 * i + 7] = colours[12 * i + 11] = a;
    }
    tubes.geometry.attributes.color.needsUpdate = true;
  }
  flow(0);

  var names = sim.skins.map(function (s) { return s.body; });
  var speed = c.fmt(sim.fastest_m_s, sim.fastest_m_s < 1 ? 2 : 1);
  var words = (sim.fluid === "water" ? "Water flow" : sim.fluid === "air" ? "Airflow" : "Flow") + ", up to " + speed + " m/s";
  if (names.length) words += "; surface pressure " + c.fmt(sim.pressure.low, 1) + " to " + c.fmt(sim.pressure.top, 1) + " Pa";
  if (!sim.settled) words += " (the flow had not settled)";
  return {
    words: words, seconds: 10, solid: names, hide: names,
    frame: function (p, seconds) { flow(seconds); },
    dispose: function () {
      parts.forEach(function (m) { c.scene.remove(m); m.geometry.dispose(); m.material.dispose(); });
    }
  };
};
