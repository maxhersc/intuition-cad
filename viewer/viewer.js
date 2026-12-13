/* Intuition CAD's viewer: one design, drawn with three.js, read from the JSON
 * block `design-data` that view_page.py writes into the page. No network: the
 * page is one file. Z is up, as in the kernel; every length is in millimetres. */
(function () {
  "use strict";
  var T = THREE;
  var data = JSON.parse(document.getElementById("design-data").textContent);
  var view = document.getElementById("view");
  var $ = function (id) { return document.getElementById(id); };

  function bytes(b64) {
    var s = atob(b64 || ""), u = new Uint8Array(s.length);
    for (var i = 0; i < s.length; i++) u[i] = s.charCodeAt(i);
    return u.buffer;
  }
  function fmt(v, d) {
    if (v === null || v === undefined || !isFinite(v)) return "?";
    var n = Number(v).toFixed(d === undefined ? 2 : d);
    return n.indexOf(".") >= 0 ? n.replace(/0+$/, "").replace(/\.$/, "") : n;
  }
  function esc(s) {
    return String(s === null || s === undefined ? "" : s).replace(/[&<>"]/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c];
    });
  }

  // ── renderer, camera, light ──────────────────────────────────────────────
  var renderer = new T.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.localClippingEnabled = true;
  renderer.setClearColor(0xf4f5f7, 1);
  view.appendChild(renderer.domElement);
  renderer.domElement.tabIndex = 0;

  var scene = new T.Scene();
  var camera = new T.PerspectiveCamera(32, 1, 0.1, 100000);
  camera.up.set(0, 0, 1);
  scene.add(camera);
  scene.add(new T.HemisphereLight(0xffffff, 0x9aa1ad, 1.6));
  var key = new T.DirectionalLight(0xffffff, 1.6);
  key.position.set(0.6, 1.0, 1.4);
  camera.add(key);                       // the light comes from over the viewer's shoulder

  var controls = new T.OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  controls.dampingFactor = 0.12;
  controls.screenSpacePanning = true;

  // ── the section plane, shared by every material ─────────────────────────
  var plane = new T.Plane(new T.Vector3(-1, 0, 0), 0);
  var clip = [];                          // [] = off, [plane] = on

  // ── bodies ───────────────────────────────────────────────────────────────
  var bodies = [], meshes = [];
  var all = new T.Box3();
  data.bodies.forEach(function (b, i) {
    var g = new T.BufferGeometry();
    g.setAttribute("position", new T.BufferAttribute(new Float32Array(bytes(b.positions)), 3));
    var normals = new Float32Array(bytes(b.normals));
    if (normals.length === b.vertex_count * 3) g.setAttribute("normal", new T.BufferAttribute(normals, 3));
    g.setIndex(new T.BufferAttribute(new Uint32Array(bytes(b.indices)), 1));
    if (normals.length !== b.vertex_count * 3) g.computeVertexNormals();
    g.computeBoundingBox();
    g.computeBoundingSphere();
    var colour = new T.Color(b.colour[0] / 255, b.colour[1] / 255, b.colour[2] / 255);
    var mat = new T.MeshStandardMaterial({
      color: colour, roughness: 0.62, metalness: 0.04, clippingPlanes: clip,
      polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1
    });
    var front = new T.Mesh(g, mat);
    // the inside, seen only where the section opens the solid: a flat, darker cut face
    var back = new T.Mesh(g, new T.MeshBasicMaterial({
      color: colour.clone().multiplyScalar(0.55), side: T.BackSide, clippingPlanes: clip
    }));
    var seg = new Float32Array(bytes(b.edges));
    var eg = new T.BufferGeometry();
    eg.setAttribute("position", new T.BufferAttribute(seg, 3));
    var edges = new T.LineSegments(eg, new T.LineBasicMaterial({
      color: 0x262c38, transparent: true, opacity: 0.55, clippingPlanes: clip
    }));
    var group = new T.Group();
    group.add(front); group.add(back); group.add(edges);
    scene.add(group);
    front.userData.index = i;
    if (g.boundingBox) all.union(g.boundingBox);
    bodies.push({ data: b, group: group, front: front, back: back, edges: edges,
                  box: g.boundingBox, snap: seg, visible: true, li: null });
    meshes.push(front);
  });
  if (all.isEmpty()) all.set(new T.Vector3(-10, -10, -10), new T.Vector3(10, 10, 10));
  var size = all.getSize(new T.Vector3());
  var centre = all.getCenter(new T.Vector3());
  var diag = Math.max(size.length(), 1);

  // a quiet floor grid on the lowest point, in 10 mm (or coarser) squares
  (function () {
    var span = Math.max(size.x, size.y) * 1.6 + 20;
    var step = Math.pow(10, Math.max(1, Math.floor(Math.log10(span / 8))));
    var n = Math.max(2, Math.ceil(span / step));
    var grid = new T.GridHelper(n * step, n, 0xd5d9e0, 0xe4e7ec);
    grid.rotation.x = Math.PI / 2;
    grid.position.set(centre.x, centre.y, all.min.z - diag * 0.002);
    grid.material.transparent = true; grid.material.opacity = 0.9;
    scene.add(grid);
  })();

  // ── joints: each axis drawn through its origin ──────────────────────────
  var jointLines = new T.Group();
  scene.add(jointLines);
  (data.joints || []).forEach(function (j) {
    if (!j.axis || !j.origin_mm || j.mount) return;
    var a = new T.Vector3().fromArray(j.axis).normalize();
    var o = new T.Vector3().fromArray(j.origin_mm);
    var half = diag * 0.35;
    var g = new T.BufferGeometry().setFromPoints([
      o.clone().addScaledVector(a, -half), o.clone().addScaledVector(a, half)]);
    var line = new T.Line(g, new T.LineBasicMaterial({
      color: 0xd9480f, transparent: true, opacity: 0.85, depthTest: false }));
    line.renderOrder = 5;
    var dot = new T.Mesh(new T.SphereGeometry(diag * 0.006, 12, 8),
      new T.MeshBasicMaterial({ color: 0xd9480f, depthTest: false }));
    dot.position.copy(o); dot.renderOrder = 5;
    jointLines.add(line); jointLines.add(dot);
  });

  // ── camera ───────────────────────────────────────────────────────────────
  var DIRS = { iso: [1, -1.15, 0.85], front: [0, -1, 0], top: [0, -0.0001, 1], right: [1, 0, 0] };
  function visibleBox() {
    var box = new T.Box3();
    bodies.forEach(function (b) { if (b.visible && b.box) box.union(b.box); });
    return box.isEmpty() ? all : box;
  }
  function fit(dir, box) {
    box = box || visibleBox();
    var sphere = box.getBoundingSphere(new T.Sphere());
    var r = Math.max(sphere.radius, 0.5);
    var d = dir ? new T.Vector3().fromArray(dir).normalize()
                : camera.position.clone().sub(controls.target).normalize();
    var aspect = Math.max(camera.aspect, 0.2);
    var fov = camera.fov * Math.PI / 180;
    var dist = r / Math.sin(Math.min(fov, fov * aspect) / 2) * 1.08;
    controls.target.copy(sphere.center);
    camera.position.copy(sphere.center).addScaledVector(d, dist);
    camera.near = dist / 200; camera.far = dist * 50;
    camera.updateProjectionMatrix();
    controls.update();
  }

  function resize() {
    var w = view.clientWidth || 800, h = view.clientHeight || 600;
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
  }
  if (window.ResizeObserver) new ResizeObserver(resize).observe(view);
  window.addEventListener("resize", resize);
  resize();
  fit(DIRS.iso, all);

  // ── side panel ───────────────────────────────────────────────────────────
  $("title").textContent = data.design || "design";
  var tris = data.bodies.reduce(function (s, b) { return s + b.triangle_count; }, 0);
  $("counts").textContent = data.bodies.length + " bod" + (data.bodies.length === 1 ? "y" : "ies")
    + (data.parts.length ? ", " + data.parts.length + " part" + (data.parts.length === 1 ? "" : "s") : "")
    + (data.joints.length ? ", " + data.joints.length + " joint" + (data.joints.length === 1 ? "" : "s") : "")
    + " · " + tris.toLocaleString() + " triangles";

  var selected = -1;
  var list = $("bodies");
  bodies.forEach(function (b, i) {
    var li = document.createElement("li");
    li.className = "body";
    var c = b.data.colour;
    li.innerHTML = '<input type="checkbox" checked title="show or hide">'
      + '<span class="sw" style="background:rgb(' + c.join(",") + ')"></span>'
      + '<span class="nm">' + esc(b.data.name) + '</span>'
      + '<span class="kd">' + esc(b.data.kind) + "</span>";
    li.dataset.body = b.data.name;
    var box = li.querySelector("input");
    box.addEventListener("click", function (e) { e.stopPropagation(); setVisible(i, box.checked); });
    li.addEventListener("click", function () { select(selected === i ? -1 : i); });
    li.addEventListener("dblclick", function () { select(i); fit(null, b.box); });
    b.li = li; b.check = box;
    list.appendChild(li);
  });

  function setVisible(i, on) {
    var b = bodies[i];
    b.visible = on; b.group.visible = on; b.check.checked = on;
    if (!on && selected === i) select(-1);
  }
  $("all").onclick = function () { bodies.forEach(function (_, i) { setVisible(i, true); }); };
  $("only").onclick = function () {
    if (selected < 0) return;
    bodies.forEach(function (_, i) { setVisible(i, i === selected); });
    fit(null);
  };

  function select(i) {
    if (selected >= 0) {
      var old = bodies[selected];
      old.front.material.emissive.setHex(0x000000);
      old.edges.material.color.setHex(0x262c38); old.edges.material.opacity = 0.55;
      old.li.classList.remove("sel");
    }
    selected = i;
    if (i < 0) { $("info").className = "sub"; $("info").textContent = "Nothing selected. Click a body here or in the view."; return; }
    var b = bodies[i], d = b.data;
    b.front.material.emissive.setHex(0x1f4fb8);
    b.front.material.emissiveIntensity = 0.32;
    b.edges.material.color.setHex(0x1f4fb8); b.edges.material.opacity = 0.95;
    b.li.classList.add("sel");
    b.li.scrollIntoView({ block: "nearest" });
    var rows = [["Name", esc(d.name)],
      ["Kind", esc(d.kind) + (d.kind_stated ? "" : ' <span class="sub">(not stated, read as made)</span>')]];
    if (d.part) rows.push(["Part", esc(d.part)]);
    rows.push(["Material", d.material ? esc(d.material) : '<span class="sub">none stated</span>']);
    if (d.library) rows.push(["Library", "<code>" + esc(d.library) + "</code>"]);
    if (d.size_mm) rows.push(["Size", d.size_mm.map(function (v) { return fmt(v); }).join(" × ") + " mm"]);
    if (d.volume_cm3 !== null && d.volume_cm3 !== undefined) rows.push(["Volume", fmt(d.volume_cm3, 3) + " cm³"]);
    rows.push(["Mass", d.mass_g === null || d.mass_g === undefined ? '<span class="sub">not known</span>' : fmt(d.mass_g) + " g"]);
    rows.push(["Triangles", d.triangle_count.toLocaleString()]);
    $("info").className = "";
    $("info").innerHTML = "<dl>" + rows.map(function (r) { return "<dt>" + r[0] + "</dt><dd>" + r[1] + "</dd>"; }).join("") + "</dl>";
  }

  // ── joints list ──────────────────────────────────────────────────────────
  if (data.joints.length) {
    $("jointsBox").style.display = "";
    $("joints").innerHTML = data.joints.map(function (j) {
      var unit = j.motion === "slider" ? " mm" : "°";
      var lim = (j.min !== null && j.min !== undefined) || (j.max !== null && j.max !== undefined)
        ? ", " + fmt(j.min) + " to " + fmt(j.max) + unit : "";
      return '<li class="joint"><b>' + esc(j.name) + "</b> " + esc(j.motion || "")
        + '<div class="sub">' + esc(j.moving) + " on " + esc(j.fixed) + lim
        + (j.mount ? " (a mount)" : "") + "</div></li>";
    }).join("");
    $("axes").onchange = function () { jointLines.visible = this.checked; };
  }

  // ── section ──────────────────────────────────────────────────────────────
  var secFlip = false;
  function section() {
    var axis = $("secAxis").value;
    $("secAt").disabled = $("secFlip").disabled = !axis;
    if (!axis) { clip.length = 0; $("secText").textContent = ""; return; }
    var k = { x: 0, y: 1, z: 2 }[axis];
    var lo = all.min.getComponent(k), hi = all.max.getComponent(k);
    var at = lo + (hi - lo) * Number($("secAt").value) / 1000;
    // keep the half away from the viewer, so the cut faces them; Flip keeps the other
    var towards = camera.position.getComponent(k) - controls.target.getComponent(k);
    var keepHigh = (towards < 0) !== secFlip;
    var n = new T.Vector3(); n.setComponent(k, keepHigh ? 1 : -1);
    plane.normal.copy(n);
    plane.constant = -n.getComponent(k) * at;
    if (!clip.length) clip.push(plane);
    $("secText").textContent = "cut at " + axis + " = " + fmt(at) + " mm, keeping "
      + axis + (keepHigh ? " ≥ " : " ≤ ") + fmt(at);
  }
  // every material holds the same array, so this one change reaches them all;
  // a material compiled without a plane must be compiled again
  function recompile() {
    bodies.forEach(function (b) {
      b.front.material.needsUpdate = true; b.back.material.needsUpdate = true; b.edges.material.needsUpdate = true;
    });
  }
  $("secAxis").onchange = function () { section(); recompile(); };
  $("secAt").oninput = section;
  $("secFlip").onclick = function () { secFlip = !secFlip; this.classList.toggle("on", secFlip); section(); };

  // ── picking ──────────────────────────────────────────────────────────────
  var ray = new T.Raycaster();
  var mouse = new T.Vector2();
  function hit(ev) {
    var r = renderer.domElement.getBoundingClientRect();
    mouse.set((ev.clientX - r.left) / r.width * 2 - 1, -(ev.clientY - r.top) / r.height * 2 + 1);
    ray.setFromCamera(mouse, camera);
    var found = ray.intersectObjects(meshes.filter(function (m) { return bodies[m.userData.index].visible; }), false);
    for (var i = 0; i < found.length; i++) {
      if (!clip.length || plane.distanceToPoint(found[i].point) >= -1e-6) return found[i];
    }
    return null;
  }
  function toScreen(p) {
    var v = p.clone().project(camera), r = renderer.domElement.getBoundingClientRect();
    return [(v.x + 1) / 2 * r.width, (1 - v.y) / 2 * r.height];
  }
  // a point near a drawn edge snaps to it: those points lie on the exact edges
  function snap(h, ev) {
    var r = renderer.domElement.getBoundingClientRect();
    var mx = ev.clientX - r.left, my = ev.clientY - r.top, best = null, bestD = 10;
    var s = bodies[h.object.userData.index].snap, p = new T.Vector3();
    for (var i = 0; i < s.length; i += 3) {
      p.set(s[i], s[i + 1], s[i + 2]);
      if (p.distanceTo(h.point) > diag * 0.05) continue;
      var q = toScreen(p), d = Math.hypot(q[0] - mx, q[1] - my);
      if (d < bestD) { bestD = d; best = p.clone(); }
    }
    return best ? { point: best, snapped: true } : { point: h.point.clone(), snapped: false };
  }

  // ── measure ──────────────────────────────────────────────────────────────
  var measuring = false, picks = [];
  var marks = new T.Group(); scene.add(marks);
  function clearMarks() {
    while (marks.children.length) marks.remove(marks.children[0]);
    picks = []; $("readout").style.display = "none";
  }
  function dot(p) {
    var m = new T.Mesh(new T.SphereGeometry(diag * 0.005, 14, 10),
      new T.MeshBasicMaterial({ color: 0x2f6fde, depthTest: false }));
    m.position.copy(p); m.renderOrder = 10; marks.add(m);
  }
  function showMeasure() {
    var a = picks[0].point, b = picks[1].point, d = b.clone().sub(a);
    var g = new T.BufferGeometry().setFromPoints([a, b]);
    var l = new T.Line(g, new T.LineBasicMaterial({ color: 0x2f6fde, depthTest: false }));
    l.renderOrder = 10; marks.add(l);
    $("readout").style.display = "block";
    $("readout").innerHTML = "<b>" + fmt(d.length(), 3) + " mm</b> &nbsp; Δx " + fmt(Math.abs(d.x), 3)
      + " &nbsp; Δy " + fmt(Math.abs(d.y), 3) + " &nbsp; Δz " + fmt(Math.abs(d.z), 3)
      + '<div class="sub">' + (picks[0].snapped && picks[1].snapped ? "both ends on edges"
        : "on the drawn surface, within " + fmt(data.deflection_mm, 3) + " mm of the exact solid")
      + "</div>";
  }
  function setMeasuring(on) {
    measuring = on; $("measure").classList.toggle("on", on);
    renderer.domElement.style.cursor = on ? "crosshair" : "";
    if (!on) clearMarks();
    else { $("readout").style.display = "block"; $("readout").textContent = "Click the first point."; }
  }
  $("measure").onclick = function () { setMeasuring(!measuring); };

  var down = null;
  renderer.domElement.addEventListener("pointerdown", function (e) { down = [e.clientX, e.clientY]; });
  renderer.domElement.addEventListener("pointerup", function (e) {
    if (!down || Math.hypot(e.clientX - down[0], e.clientY - down[1]) > 4 || e.button !== 0) return;
    var h = hit(e);
    if (measuring) {
      if (!h) return;
      if (picks.length === 2) clearMarks();
      var p = snap(h, e);
      picks.push(p); dot(p.point);
      if (picks.length === 2) showMeasure();
      else { $("readout").style.display = "block"; $("readout").textContent = "Click the second point."; }
      return;
    }
    select(h ? h.object.userData.index : -1);
  });

  // ── buttons and keys ─────────────────────────────────────────────────────
  $("fit").onclick = function () { fit(null); };
  Array.prototype.forEach.call(document.querySelectorAll("[data-cam]"), function (btn) {
    btn.onclick = function () { fit(DIRS[btn.dataset.cam]); };
  });
  var edgesOn = true;
  function toggleEdges() {
    edgesOn = !edgesOn; $("edges").classList.toggle("on", edgesOn);
    bodies.forEach(function (b) { b.edges.visible = edgesOn; });
  }
  $("edges").onclick = toggleEdges;
  window.addEventListener("keydown", function (e) {
    if (e.target && /INPUT|SELECT/.test(e.target.tagName)) return;
    if (e.key === "f" || e.key === "F") fit(null);
    else if (e.key === "e" || e.key === "E") toggleEdges();
    else if (e.key === "m" || e.key === "M") setMeasuring(!measuring);
    else if (e.key === "Escape") { if (measuring) setMeasuring(false); else select(-1); }
  });

  // ── the note at the foot ─────────────────────────────────────────────────
  $("foot").innerHTML = "A picture of the exact solids, drawn from triangles within "
    + fmt(data.deflection_mm, 3) + " mm of them. Sizes, volumes and masses are the kernel's;"
    + " a distance measured here is taken on the drawing."
    + " This page does not follow the file: <code>build</code> the design again, then run "
    + "<code>view</code> again to refresh it." + (data.generated ? "<br>Written " + esc(data.generated) + "." : "");

  // a hook for tests and scripts: what is drawn, read from the scene
  window.intuitionView = {
    bodies: function () { return bodies.map(function (b) { return { name: b.data.name, visible: b.visible, triangles: b.data.triangle_count }; }); },
    select: select, fit: fit, setSection: function (axis, frac, flip) {
      $("secAxis").value = axis || ""; $("secAt").value = String(Math.round((frac === undefined ? 0.5 : frac) * 1000));
      secFlip = !!flip; section(); recompile();
    },
    measure: function (a, b) {
      clearMarks();
      picks = [{ point: new T.Vector3().fromArray(a), snapped: true }, { point: new T.Vector3().fromArray(b), snapped: true }];
      dot(picks[0].point); dot(picks[1].point); showMeasure();
      return picks[1].point.distanceTo(picks[0].point);
    }
  };

  (function loop() {
    requestAnimationFrame(loop);
    controls.update();
    renderer.render(scene, camera);
  })();
})();
