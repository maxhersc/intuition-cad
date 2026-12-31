/* A `simulate("propeller")` played: the rotor turning, much slower than it does, each blade
   coloured by the thrust along it, and streaks for the fluid it moves. */
(window.intuitionSims = window.intuitionSims || {}).propeller = function (sim, c) {
  "use strict";
  var T = c.T, TURNS = 0.45, STREAKS = 48, PLAIN = [0.62, 0.66, 0.70], HUB = [0.34, 0.36, 0.39];
  var centre = new T.Vector3().fromArray(sim.centre), axis = new T.Vector3().fromArray(sim.axis);
  var made = [], root = new T.Group(), rotor = new T.Group();
  rotor.matrixAutoUpdate = false;
  root.add(rotor);
  c.scene.add(root);

  function geometry(part) {
    var g = new T.BufferGeometry(), values = new Float32Array(c.bytes(part.values));
    var colours = new Float32Array(3 * values.length), grey = new T.Color();
    for (var i = 0; i < values.length; i++) {
      if (values[i] >= 0) { c.tint(colours, i, values[i]); continue; }
      var as = values[i] < -1.5 ? HUB : PLAIN;
      grey.setRGB(as[0], as[1], as[2], T.SRGBColorSpace).toArray(colours, 3 * i);
    }
    g.setAttribute("position", new T.BufferAttribute(new Float32Array(c.bytes(part.positions)), 3));
    g.setAttribute("color", new T.BufferAttribute(colours, 3));
    g.setIndex(new T.BufferAttribute(new Uint32Array(c.bytes(part.indices)), 1));
    g.computeVertexNormals();
    made.push(g);
    return g;
  }
  var skin = new T.MeshStandardMaterial({ vertexColors: true, roughness: 0.5, metalness: 0.05, side: T.DoubleSide,
    clippingPlanes: c.clip });
  made.push(skin);
  function add(g, group) {
    var mesh = new T.Mesh(g, skin);
    mesh.castShadow = mesh.receiveShadow = true;
    group.add(mesh);
    return mesh;
  }
  var one = geometry(sim.blade);
  for (var k = 0; k < sim.count; k++) {          // every blade, turned about the axis from the first
    var at = new T.Group();
    at.matrixAutoUpdate = false;
    at.matrix.copy(about(2 * Math.PI * k / sim.count));
    add(one, at);
    rotor.add(at);
  }
  if (sim.hub) add(geometry(sim.hub), rotor);

  function about(angle) {
    return new T.Matrix4().makeTranslation(centre.x, centre.y, centre.z)
      .multiply(new T.Matrix4().makeRotationAxis(axis, angle))
      .multiply(new T.Matrix4().makeTranslation(-centre.x, -centre.y, -centre.z));
  }

  // the fluid through the disc: short lines along the axis, drawn in as they leave and fade
  var streaks = null, seeds = [];
  if (sim.flow) {
    var flow = new T.Vector3().fromArray(sim.flow).normalize(), tip = sim.tip_mm;
    var side = new T.Vector3(Math.abs(flow.z) < 0.9 ? 0 : 1, 0, Math.abs(flow.z) < 0.9 ? 1 : 0).cross(flow).normalize();
    var other = new T.Vector3().crossVectors(flow, side);
    for (var i = 0; i < STREAKS; i++)            // spread by the golden angle, the same every time
      seeds.push({ a: i * 2.39996, r: Math.sqrt(0.08 + 0.85 * ((i * 0.61803) % 1)), at: (i * 0.7548) % 1 });
    var g = new T.BufferGeometry();
    g.setAttribute("position", new T.BufferAttribute(new Float32Array(6 * STREAKS), 3));
    g.setAttribute("color", new T.BufferAttribute(new Float32Array(8 * STREAKS), 4));
    var m = new T.LineBasicMaterial({ vertexColors: true, transparent: true, depthWrite: false, clippingPlanes: c.clip });
    made.push(g, m);
    streaks = new T.LineSegments(g, m);
    streaks.frustumCulled = false;
    root.add(streaks);
  }
  function blow(seconds) {
    var p = streaks.geometry.attributes.position, col = streaks.geometry.attributes.color;
    var blue = new T.Color().setRGB(0.24, 0.55, 0.85, T.SRGBColorSpace);
    seeds.forEach(function (s, i) {
      var u = (s.at + seconds * 0.55) % 1;
      for (var end = 0; end < 2; end++) {
        var v = u + end * 0.09;                  // from a little before the disc to past a tip's radius behind it
        var far = (v * 1.7 - 0.5) * tip, narrow = 1 - 0.18 * Math.max(0, Math.min(1, v * 1.7 - 0.5));
        var a = s.a + sim.turn * (axis.dot(flow) < 0 ? -1 : 1) * Math.max(0, far / tip) * 0.5;
        var out = s.r * tip * narrow, x = Math.cos(a) * out, y = Math.sin(a) * out, j = 2 * i + end;
        p.setXYZ(j, centre.x + flow.x * far + side.x * x + other.x * y,
          centre.y + flow.y * far + side.y * x + other.y * y,
          centre.z + flow.z * far + side.z * x + other.z * y);
        col.setXYZW(j, blue.r, blue.g, blue.b, (end ? 0.95 : 0.1) * Math.max(0, Math.sin(Math.PI * Math.min(1, u))));
      }
    });
    p.needsUpdate = col.needsUpdate = true;
  }

  var hide = sim.hide || [];
  return {
    words: sim.words,
    keys: sim.keys,
    view: sim.view,
    seconds: 8,
    hide: hide,
    solid: hide.length ? hide : ["(none)"],      // everything else is faded
    frame: function (p, seconds) {
      rotor.matrix.copy(about(sim.turn * 2 * Math.PI * TURNS * seconds));
      rotor.matrixWorldNeedsUpdate = true;
      if (streaks) blow(seconds);
    },
    dispose: function () {
      c.scene.remove(root);
      made.forEach(function (x) { x.dispose(); });
    }
  };
};
