/* The last `wing` analysis played: the lift of each strip as an arrow on the
   wing, grown in from the root out, redder nearer the stall, with faint streaks
   going the way the stream does. Nothing is worked out here but the drawing. */
(window.intuitionSims = window.intuitionSims || {}).wing = function (sim, c) {
  var T = c.T, up = new T.Vector3(0, 1, 0), stream = new T.Vector3().fromArray(sim.stream).normalize();
  var made = [], shape = [], arrows = [], chord = 0, most = 0;
  function add(x) { c.scene.add(x); made.push(x); return x; }
  sim.arrows.forEach(function (a) { chord = Math.max(chord, a.chord); most = Math.max(most, a.load || 0); });
  var at = sim.arrows.map(function (a) { return new T.Vector3().fromArray(a.at); });
  var middle = new T.Vector3();
  at.forEach(function (p) { middle.add(p); });
  middle.divideScalar(at.length || 1);
  var half = at.reduce(function (m, p) { return Math.max(m, p.distanceTo(middle)); }, 1);
  var longest = Math.max(0.25 * c.reach, 1.1 * chord);
  var thick = 0.009 * c.reach;
  var shaft = new T.CylinderGeometry(thick * 0.55, thick * 0.55, 1, 8), head = new T.CylinderGeometry(0, thick * 1.5, 1, 10);
  shape.push(shaft, head);
  var rgb = [0, 0, 0];

  sim.arrows.forEach(function (a, i) {
    var colour = new T.Color(0x8b939c);                        // no figure to colour it by
    if (a.past) colour = new T.Color(0xcc2029);
    else if (a.load !== null) {              // blue, turning orange then red as it nears the stall
      var near = a.near === null ? 0 : Math.max(0, (a.near - 0.55) / 0.45);
      colour = new T.Color(0x2b7fd4).lerp(new T.Color(0xe8a030), Math.min(1, 2 * near));
      if (near > 0.5) colour.lerp(new T.Color(0xcc2029), 2 * near - 1);
    }
    var material = new T.MeshStandardMaterial({ color: colour, roughness: 0.55, metalness: 0, clippingPlanes: c.clip });
    shape.push(material);
    a.colour = colour;
    var group = add(new T.Group()), stem = new T.Mesh(shaft, material), tip = new T.Mesh(head, material);
    group.add(stem, tip);
    group.position.copy(at[i]);
    var dir = new T.Vector3().fromArray(a.dir);
    group.quaternion.setFromUnitVectors(up, dir);
    // what does not hold has no length of its own: every mark is as long as the others
    var length = a.load === null ? 0.3 * longest : longest * a.load / (most || 1);
    arrows.push({ group: group, stem: stem, tip: tip, length: length, late: at[i].distanceTo(middle) / half });
  });

  // a few arrows to a surface, and a sheet joining the tips of them all: the
  // shape of the lift along the span
  var sheets = [], whole = {};
  sim.arrows.forEach(function (a, i) { (whole[a.surface] = whole[a.surface] || []).push(i); });
  Object.keys(whole).forEach(function (name) {
    var list = whole[name], span = new T.Vector3();
    var first = at[list[0]];
    list.forEach(function (i) { var d = at[i].clone().sub(first); if (d.lengthSq() > span.lengthSq()) span.copy(d); });
    list.sort(function (x, y) { return at[x].dot(span) - at[y].dot(span); });
    var every = Math.max(1, Math.round(list.length / 16));
    list.forEach(function (i, k) { arrows[i].shown = k % every === Math.floor(every / 2); });
    if (!sim.holds || list.length < 2) return;
    var g = new T.BufferGeometry(), pts = new Float32Array(list.length * 6), col = new Float32Array(list.length * 6), faces = [], tips = [];
    list.forEach(function (i, k) {
      var cc = arrows[i].stem.material.color;
      col.set([cc.r, cc.g, cc.b, cc.r, cc.g, cc.b], 6 * k);
      if (k) faces.push(2 * k - 2, 2 * k - 1, 2 * k, 2 * k - 1, 2 * k + 1, 2 * k);
    });
    g.setAttribute("position", new T.BufferAttribute(pts, 3));
    g.setAttribute("color", new T.BufferAttribute(col, 3));
    g.setIndex(faces);
    var fill = new T.MeshBasicMaterial({ vertexColors: true, transparent: true, opacity: 0.2, depthWrite: false, side: T.DoubleSide, clippingPlanes: c.clip });
    var edge = new T.BufferGeometry(), line = new Float32Array((list.length - 1) * 6);
    edge.setAttribute("position", new T.BufferAttribute(line, 3));
    var ink = new T.LineBasicMaterial({ color: 0x1b4f9c, clippingPlanes: c.clip });
    shape.push(g, fill, edge, ink);
    var sheet = add(new T.Mesh(g, fill)), outline = add(new T.LineSegments(edge, ink));
    sheet.frustumCulled = outline.frustumCulled = false;
    sheets.push({ list: list, pts: pts, line: line, g: g, edge: edge });
  });
  function drape() {
    sheets.forEach(function (s) {
      var last = null;
      s.list.forEach(function (i, k) {
        var a = arrows[i], base = at[i];
        var tip = base.clone().addScaledVector(new T.Vector3().fromArray(sim.arrows[i].dir), a.now || 0);
        s.pts.set([base.x, base.y, base.z, tip.x, tip.y, tip.z], 6 * k);
        if (k) s.line.set([last.x, last.y, last.z, tip.x, tip.y, tip.z], 6 * (k - 1));
        last = tip;
      });
      s.g.attributes.position.needsUpdate = true; s.edge.attributes.position.needsUpdate = true;
    });
  }

  function grow(a, f) {
    var n = a.length * f, h = Math.min(thick * 5, n * 0.45);
    a.now = n;
    a.group.visible = a.shown && n > 1e-6;
    a.stem.scale.set(1, Math.max(n - h, 1e-6), 1); a.stem.position.y = (n - h) / 2;
    a.tip.scale.set(1, h, 1); a.tip.position.y = n - h / 2;
  }

  // the streaks: above and below the wing, never through it
  var side = new T.Vector3(), lift = new T.Vector3();
  sim.arrows.forEach(function (a) { var d = new T.Vector3().fromArray(a.dir); lift.add(d.dot(lift) < 0 ? d.negate() : d); });
  if (lift.lengthSq() < 1e-9) lift.set(0, 0, 1);
  lift.normalize(); side.crossVectors(lift, stream).normalize();
  var seeds = [], run = Math.max(4 * chord, half), dash = Math.max(0.5 * chord, 0.06 * run), COUNT = at.length ? 56 : 0;
  function part(i, k) { var v = Math.sin(i * 12.9898 + k * 78.233) * 43758.5453; return v - Math.floor(v); }   // the same every time
  for (var i = 0; i < COUNT; i++) {
    var from = at[Math.floor(part(i, 1) * at.length)];
    seeds.push({ p: from.clone().addScaledVector(lift, (i % 2 ? 1 : -1) * (0.25 + 0.9 * part(i, 2)) * chord)
                    .addScaledVector(side, (part(i, 3) - 0.5) * 0.3 * chord), phase: part(i, 4) });
  }
  var points = new Float32Array(COUNT * 6), lines = new T.BufferGeometry();
  lines.setAttribute("position", new T.BufferAttribute(points, 3));
  var faint = new T.LineBasicMaterial({ color: 0x5fa8d8, transparent: true, opacity: 0.45, depthWrite: false, clippingPlanes: c.clip });
  shape.push(lines, faint);
  var streaks = add(new T.LineSegments(lines, faint));
  streaks.frustumCulled = false;

  // bodies the analysis posed stand as it had them
  Object.keys(sim.moves || {}).forEach(function (name) {
    var b = c.bodies[c.byName[name]];
    if (b) { b.group.matrix.set.apply(b.group.matrix, sim.moves[name]); b.group.matrixWorldNeedsUpdate = true; }
  });

  var SECONDS = 7;
  return {
    words: sim.words, keys: sim.keys, solid: sim.solid, seconds: SECONDS,
    frame: function (p, seconds) {
      var t = seconds === undefined ? p * SECONDS : seconds;
      arrows.forEach(function (a) {
        var f = Math.max(0, Math.min(1, (t - 0.3 - 1.4 * a.late) / 1.1));
        grow(a, f * f * (3 - 2 * f) * (1 + 0.025 * Math.sin(t * 2.6 - 4 * a.late)));
      });
      drape();
      seeds.forEach(function (s, i) {
        var u = (s.phase + t / 2.4) % 1, x = (u - 0.45) * run * 1.6;
        var from = s.p.clone().addScaledVector(stream, x), to = from.clone().addScaledVector(stream, dash * Math.sin(u * Math.PI));
        points.set([from.x, from.y, from.z, to.x, to.y, to.z], i * 6);
      });
      lines.attributes.position.needsUpdate = true;
    },
    dispose: function () {
      made.forEach(function (x) { c.scene.remove(x); });
      shape.forEach(function (x) { x.dispose(); });
    }
  };
};
