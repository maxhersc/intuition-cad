/* Intuition CAD's design page: one design, drawn with three.js. Z is up, as in
 * the kernel; every length is in millimetres.
 *
 * It turns as the Mac app's view did (gui/Sources/AthenaApp/PartView.swift,
 * removed 2026-12-08): two fingers on a trackpad turn the part, which follows
 * them; shift and two fingers slide it; a pinch or a mouse's wheel zooms; the
 * part stays upright and never rolls; no perspective; lit from over the
 * viewer's shoulder; a click picks, and a plain drag turns nothing. A mouse has
 * no second finger, so its right or middle button held turns the part. */
(function () {
  "use strict";
  var T = THREE;
  var boot = JSON.parse(document.getElementById("design-data").textContent);
  var live = boot.live, inChat = boot.app;
  var data = null;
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
  /* Text only: a name comes from a person's file and is never markup. */
  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined && text !== null) e.textContent = text;
    return e;
  }
  function show(id, on) { $(id).hidden = !on; }
  function say(text) { $("message").textContent = text || ""; show("message", !!text); }

  function icon(path) {
    var s = document.createElementNS("http://www.w3.org/2000/svg", "svg"), p = document.createElementNS(s.namespaceURI, "path");
    s.setAttribute("viewBox", "0 0 16 16"); s.setAttribute("aria-hidden", "true"); p.setAttribute("d", path); s.append(p);
    return s;
  }
  var PLAY = "M5 3.2v9.6L12.6 8z", PAUSE = "M4.5 3.5h2.4v9H4.5zM9.1 3.5h2.4v9H9.1z";

  // ── shown in a conversation: the client is asked, over postMessage (MCP Apps) ──
  var waiting = {}, asked = 0, host = {}, can = {}, pageLink = "";
  function tellHost(method, params) { parent.postMessage({ jsonrpc: "2.0", method: method, params: params || {} }, "*"); }
  function askHost(method, params) {
    return new Promise(function (yes, no) {
      var id = ++asked; waiting[id] = { yes: yes, no: no };
      parent.postMessage({ jsonrpc: "2.0", id: id, method: method, params: params || {} }, "*");
    });
  }
  var shown = function () {}, design0 = new Promise(function (yes) { shown = yes; });
  if (inChat) window.addEventListener("message", function (e) {
    var m = e.data;
    if (e.source !== parent || !m || m.jsonrpc !== "2.0") return;
    if (!m.method) {
      var w = waiting[m.id]; delete waiting[m.id];
      if (w) { if (m.error) w.no(m.error); else w.yes(m.result || {}); }
    } else if (m.method === "ui/notifications/tool-input") shown(((m.params || {}).arguments || {}).design || "");
    else if (m.method === "ui/notifications/tool-result") pageLink = (/http:\/\/127\.0\.0\.1:\S+/.exec(JSON.stringify(((m.params || {}).content) || "")) || [""])[0].replace(/["\\].*$/, "");
    else if (m.method === "ui/notifications/host-context-changed") context(m.params || {});
    else if (m.id !== undefined) parent.postMessage({ jsonrpc: "2.0", id: m.id, result: {} }, "*");
  });
  function context(c) {
    Object.keys(c).forEach(function (k) { host[k] = c[k]; });
    var root = document.documentElement, vars = (c.styles || {}).variables || {}, fonts = ((c.styles || {}).css || {}).fonts;
    Object.keys(vars).forEach(function (k) { if (vars[k]) root.style.setProperty(k, vars[k]); });
    if (fonts) $("fonts").textContent = fonts;
    if (c.theme) root.dataset.theme = c.theme;
    var full = host.displayMode === "fullscreen";
    root.dataset.mode = full ? "full" : "chat";
    $("big").hidden = !full && (host.availableDisplayModes || []).indexOf("fullscreen") < 0;
    $("big").setAttribute("aria-label", full ? "Make smaller" : "Make bigger");
    if (!full) tellHost("ui/notifications/size-changed", { width: document.documentElement.clientWidth, height: root.offsetHeight });
    paper(); resize();
  }
  function greet() {
    return askHost("ui/initialize", { protocolVersion: "2026-01-26", appInfo: { name: "Intuition CAD", version: "1" },
      clientInfo: { name: "Intuition CAD", version: "1" }, appCapabilities: { availableDisplayModes: ["inline", "fullscreen"] } })
      .then(function (got) { can = got.hostCapabilities || {}; tellHost("ui/notifications/initialized"); context(got.hostContext || {}); });
  }

  // ── renderer, camera, light ──────────────────────────────────────────────
  var renderer = new T.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.localClippingEnabled = true;
  view.insertBefore(renderer.domElement, view.firstChild);
  var canvas = renderer.domElement;
  canvas.tabIndex = 0;
  canvas.setAttribute("aria-label", "The design in 3D");

  var scene = new T.Scene();
  var camera = new T.OrthographicCamera(-1, 1, 1, -1, 0.1, 1000);
  camera.up.set(0, 0, 1);
  scene.add(camera);
  scene.add(new T.AmbientLight(0xffffff, 1.35));
  var key = new T.DirectionalLight(0xffffff, 2.3);
  key.position.set(0.38, 0.48, 0.79);
  key.target.position.set(0, 0, 0);
  camera.add(key); camera.add(key.target);

  // the page's own ground shows through, so the part stands on the harness's
  function paper() { renderer.setClearColor(0x000000, 0); draw(); }

  // Where the eye is: a turn about Z, a height above the bed, what it looks
  // at, and half of the shorter side of the view in millimetres.
  var HOME = { az: -Math.PI / 4, el: Math.atan(1 / Math.SQRT2) };
  var SIDES = { home: HOME, front: { az: -Math.PI / 2, el: 0 }, back: { az: Math.PI / 2, el: 0 },
    left: { az: Math.PI, el: 0 }, right: { az: 0, el: 0 }, top: { az: -Math.PI / 2, el: Math.PI / 2 } };
  var TOP = Math.PI / 2 - 1e-4;
  var eye = { az: HOME.az, el: HOME.el, scale: 50, at: new T.Vector3() };
  var reach = 50, wanted = true;
  function draw() { wanted = true; }

  function place() {
    var w = view.clientWidth || 800, h = view.clientHeight || 600, short = Math.min(w, h);
    var halfW = eye.scale * w / short, halfH = eye.scale * h / short;
    var far = Math.max(reach * 6, eye.scale * 4);
    eye.el = Math.max(-TOP, Math.min(TOP, eye.el));
    camera.position.set(Math.cos(eye.el) * Math.cos(eye.az), Math.cos(eye.el) * Math.sin(eye.az), Math.sin(eye.el))
      .multiplyScalar(far).add(eye.at);
    camera.lookAt(eye.at);
    camera.left = -halfW; camera.right = halfW; camera.top = halfH; camera.bottom = -halfH;
    camera.near = 0.1; camera.far = far * 2;
    camera.updateProjectionMatrix();
    draw();
  }
  function perPixel() { return eye.scale * 2 / Math.min(view.clientWidth || 800, view.clientHeight || 600); }
  function resize() {
    renderer.setSize(view.clientWidth || 800, view.clientHeight || 600, false);
    place();
  }
  if (window.ResizeObserver) new ResizeObserver(resize).observe(view);
  window.addEventListener("resize", resize);

  // ── turning, sliding, zooming ────────────────────────────────────────────
  var TURN = 0.4 * Math.PI / 180;           // radians a pixel of finger travel
  function turn(dx, dy) { eye.az -= dx * TURN; eye.el += dy * TURN; place(); }   // the part follows (dx, dy)
  function slide(dx, dy) {
    var m = camera.matrixWorld.elements, k = perPixel();
    camera.updateMatrixWorld();
    eye.at.addScaledVector(new T.Vector3(m[0], m[1], m[2]), -dx * k)
          .addScaledVector(new T.Vector3(m[4], m[5], m[6]), dy * k);
    place();
  }
  function zoom(by) { eye.scale = Math.max(0.25, Math.min(1e5, eye.scale * by)); place(); }

  /* A wheel event says nothing of what made it. A mouse's wheel comes in lines,
   * or in steps of 120 that are not three times the distance; a trackpad's come
   * in whole pixels, often with a sideways part. What one gesture is, it stays. */
  var lastWheel = 0, wasMouse = false;
  function fromMouse(e) {
    var now = e.timeStamp || Date.now();
    if (now - lastWheel > 180) {
      var steps = e.wheelDeltaY;
      wasMouse = e.deltaMode !== 0
        || (e.deltaX === 0 && e.deltaY !== Math.round(e.deltaY))
        || (e.deltaX === 0 && !!steps && steps % 120 === 0 && steps !== -3 * e.deltaY);
    }
    lastWheel = now;
    return wasMouse;
  }
  /* In a conversation the same two fingers scroll the chat. A gesture is the
   * part's only when the pointer was moved over the part since the last one
   * that was the chat's, so scrolling past never turns it. */
  var aimed = !inChat, forPart = true, lastAny = 0;
  function mine(e) {
    var now = e.timeStamp || Date.now();
    if (now - lastAny > 250) { forPart = aimed || e.ctrlKey || host.displayMode === "fullscreen"; if (!forPart) aimed = false; }
    lastAny = now;
    return forPart;
  }
  canvas.addEventListener("mousemove", function (e) { if (e.movementX || e.movementY) aimed = true; });
  canvas.addEventListener("mouseleave", function () { if (inChat) aimed = false; });
  canvas.addEventListener("wheel", function (e) {
    if (!mine(e)) return;
    e.preventDefault();
    if (e.ctrlKey) { zoom(Math.exp(e.deltaY * 0.01)); return; }      // a pinch
    if (fromMouse(e)) { zoom(Math.exp(Math.sign(e.deltaY || e.deltaX) * 0.1)); return; }
    if (e.shiftKey) slide(-e.deltaX, -e.deltaY);
    else turn(-e.deltaX, -e.deltaY);
  }, { passive: false });
  // Safari tells of a pinch in events of its own.
  var pinch = 1;
  canvas.addEventListener("gesturestart", function (e) { e.preventDefault(); pinch = e.scale; });
  canvas.addEventListener("gesturechange", function (e) { e.preventDefault(); zoom(pinch / e.scale); pinch = e.scale; });

  var held = null, fingers = {}, hinted = false;
  canvas.addEventListener("contextmenu", function (e) { e.preventDefault(); });
  canvas.addEventListener("pointerdown", function (e) {
    canvas.focus({ preventScroll: true });
    held = { x: e.clientX, y: e.clientY, sx: e.clientX, sy: e.clientY, button: e.button, touch: e.pointerType === "touch" };
    if (held.touch) fingers[e.pointerId] = [e.clientX, e.clientY];
    if (e.button !== 0 || held.touch) canvas.setPointerCapture(e.pointerId);
  });
  canvas.addEventListener("pointermove", function (e) {
    if (!held) return;
    var ids = Object.keys(fingers);
    if (held.touch && ids.length === 2 && fingers[e.pointerId]) {
      var other = fingers[ids[0] === String(e.pointerId) ? ids[1] : ids[0]], was = fingers[e.pointerId];
      var a = Math.hypot(was[0] - other[0], was[1] - other[1]), b = Math.hypot(e.clientX - other[0], e.clientY - other[1]);
      if (a > 1 && b > 1) zoom(a / b);
      slide((e.clientX - was[0]) / 2, (e.clientY - was[1]) / 2);
      fingers[e.pointerId] = [e.clientX, e.clientY];
      return;
    }
    var dx = e.clientX - held.x, dy = e.clientY - held.y;
    held.x = e.clientX; held.y = e.clientY;
    if (held.touch) fingers[e.pointerId] = [e.clientX, e.clientY];
    if (held.button === 0 && !held.touch) {                // a plain drag turns nothing, and says what does
      if (!hinted && Math.hypot(e.clientX - held.sx, e.clientY - held.sy) > 24) {
        hinted = true;
        tell("Turn it with two fingers", "Pinch to zoom, hold Shift to slide. With a mouse: hold the right button to turn, wheel to zoom.");
        setTimeout(function () { if (!picks.length && !measuring) show("readout", false); }, 6000);
      }
      return;
    }
    if (e.shiftKey) slide(dx, dy); else turn(dx, dy);
  });
  function up(e) {
    var h = held;
    delete fingers[e.pointerId];
    held = null;
    if (h && e.type === "pointerup" && h.button === 0 && Math.hypot(e.clientX - h.sx, e.clientY - h.sy) <= 4) click(e);
  }
  canvas.addEventListener("pointerup", up);
  canvas.addEventListener("pointercancel", up);

  // ── bodies ───────────────────────────────────────────────────────────────
  var INK = 0x262c36, RED = 0xd93025;
  var plane = new T.Plane(new T.Vector3(-1, 0, 0), 0), clip = [];
  var bodies = [], byName = {}, all = new T.Box3(), world = new T.Group(), overlaps = new T.Group(), marks = new T.Group();
  scene.add(world); scene.add(overlaps); scene.add(marks);
  var selected = -1, edgesOn = true, colliding = {};

  function empty(group) {
    group.traverse(function (o) { if (o.geometry) o.geometry.dispose(); if (o.material) o.material.dispose(); });
    group.clear();
  }
  function build() {
    empty(world); empty(overlaps); clearMarks();
    bodies = []; byName = {}; selected = -1; colliding = {}; all.makeEmpty();
    data.bodies.forEach(function (b, i) {
      var g = new T.BufferGeometry();
      g.setAttribute("position", new T.BufferAttribute(new Float32Array(bytes(b.positions)), 3));
      var normals = new Float32Array(bytes(b.normals));
      g.setIndex(new T.BufferAttribute(new Uint32Array(bytes(b.indices)), 1));
      if (normals.length === b.vertex_count * 3) g.setAttribute("normal", new T.BufferAttribute(normals, 3));
      else g.computeVertexNormals();
      g.computeBoundingBox(); g.computeBoundingSphere();
      var colour = new T.Color().setRGB(b.colour[0] / 255, b.colour[1] / 255, b.colour[2] / 255, T.SRGBColorSpace);
      var front = new T.Mesh(g, new T.MeshStandardMaterial({ color: colour, roughness: 0.65, metalness: 0,
        clippingPlanes: clip, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 }));
      // the inside, seen where the cut opens the solid: a flat, darker face
      var back = new T.Mesh(g, new T.MeshBasicMaterial({ color: colour.clone().multiplyScalar(0.5),
        side: T.BackSide, clippingPlanes: clip }));
      var seg = new Float32Array(bytes(b.edges)), eg = new T.BufferGeometry();
      eg.setAttribute("position", new T.BufferAttribute(seg, 3));
      var lines = new T.LineSegments(eg, new T.LineBasicMaterial({ color: INK, transparent: true, opacity: 0.6, clippingPlanes: clip }));
      lines.visible = edgesOn;
      var group = new T.Group();
      group.matrixAutoUpdate = false;
      group.add(front); group.add(back); group.add(lines);
      front.userData.index = i;
      world.add(group);
      all.union(g.boundingBox);
      bodies.push({ data: b, group: group, front: front, back: back, edges: lines, snap: seg, visible: true });
      byName[b.name] = i;
    });
    if (all.isEmpty()) all.set(new T.Vector3(-10, -10, -10), new T.Vector3(10, 10, 10));
    reach = Math.max(all.getSize(new T.Vector3()).length() / 2, 1);
    listBodies(); info(); section(); recompile();
  }
  function fit(side) {
    var to = SIDES[side];
    if (to) { eye.az = to.az; eye.el = to.el; }
    all.getCenter(eye.at);
    eye.scale = reach * 1.08;
    place();
  }

  // ── what a body looks like now ───────────────────────────────────────────
  function paint(i) {
    var b = bodies[i], hit = !!colliding[b.data.name], sel = i === selected, m = b.front.material;
    m.emissive.setHex(hit ? RED : sel ? 0x2f6fde : 0);
    m.emissiveIntensity = hit ? 0.28 : sel ? 0.3 : 0;
    m.transparent = hit; m.opacity = hit ? 0.55 : 1; m.depthWrite = !hit;
    b.back.visible = !hit;
    b.edges.material.color.setHex(hit ? RED : sel ? 0x2f6fde : INK);
    b.edges.material.opacity = hit || sel ? 0.95 : 0.6;
  }
  function paintAll() { bodies.forEach(function (_, i) { paint(i); }); draw(); }

  function listBodies() {
    var list = $("bodies"); list.textContent = "";
    bodies.forEach(function (b, i) {
      var li = el("li"), box = el("input"), sw = el("span", "sw"), name = el("button", "", b.data.name);
      box.type = "checkbox"; box.checked = true; box.setAttribute("aria-label", "Show " + b.data.name);
      box.onchange = function () { setVisible(i, box.checked); };
      sw.style.background = "rgb(" + b.data.colour.join(",") + ")";
      name.onclick = function () { select(selected === i ? -1 : i); };
      li.append(box, sw, name, el("span", "sub", b.data.kind === "made" ? "" : b.data.kind));
      b.li = li; b.check = box;
      list.append(li);
    });
  }
  function setVisible(i, on) {
    var b = bodies[i];
    b.visible = on; b.group.visible = on; b.check.checked = on;
    if (!on && selected === i) select(-1);
    draw();
  }
  $("all").onclick = function () { bodies.forEach(function (_, i) { setVisible(i, true); }); };

  function select(i) {
    if (bodies[selected]) bodies[selected].li.classList.remove("sel");
    selected = i;
    if (i >= 0) bodies[i].li.classList.add("sel");
    paintAll(); info();
  }
  function info() {
    var box = $("info"); box.textContent = "";
    show("info", selected >= 0);
    if (selected < 0) return;
    var d = bodies[selected].data, bits = [];
    box.append(el("b", "", d.name));
    if (d.size_mm) bits.push(d.size_mm.map(function (v) { return fmt(v); }).join(" × ") + " mm");
    if (d.mass_g !== null && d.mass_g !== undefined) bits.push(fmt(d.mass_g) + " g");
    if (bits.length) box.append(el("div", "num", bits.join("   ")));
    var words = [d.material, d.kind === "made" ? "" : d.kind, d.library].filter(Boolean).join(", ");
    if (words) box.append(el("div", "sub", words));
  }

  // ── the cut ──────────────────────────────────────────────────────────────
  var flip = false;
  function section() {
    var axis = $("secAxis").value;
    $("secAt").disabled = $("secFlip").disabled = !axis;
    if (!axis) { clip.length = 0; draw(); return; }
    var k = { x: 0, y: 1, z: 2 }[axis], lo = all.min.getComponent(k), hi = all.max.getComponent(k);
    var at = lo + (hi - lo) * Number($("secAt").value) / 1000;
    // keep the half away from the viewer, so the cut faces them; Flip keeps the other
    var keepHigh = (camera.position.getComponent(k) - eye.at.getComponent(k) < 0) !== flip;
    plane.normal.set(0, 0, 0).setComponent(k, keepHigh ? 1 : -1);
    plane.constant = (keepHigh ? -1 : 1) * at;
    if (!clip.length) clip.push(plane);
    draw();
  }
  // every material holds the same array; one compiled without a plane must be compiled again
  function recompile() {
    bodies.forEach(function (b) { [b.front, b.back, b.edges].forEach(function (o) { o.material.needsUpdate = true; }); });
    draw();
  }
  $("secAxis").onchange = function () { section(); recompile(); };
  $("secAt").oninput = section;
  $("secFlip").onclick = function () { flip = !flip; this.classList.toggle("on", flip); section(); };

  // ── picking and measuring ────────────────────────────────────────────────
  var ray = new T.Raycaster(), mouse = new T.Vector2(), measuring = false, picks = [];
  function under(e) {
    var r = canvas.getBoundingClientRect();
    mouse.set((e.clientX - r.left) / r.width * 2 - 1, -(e.clientY - r.top) / r.height * 2 + 1);
    camera.updateMatrixWorld();
    ray.setFromCamera(mouse, camera);
    var found = ray.intersectObjects(bodies.filter(function (b) { return b.visible; }).map(function (b) { return b.front; }), false);
    return found.find(function (f) { return !clip.length || plane.distanceToPoint(f.point) >= -1e-6; }) || null;
  }
  // a point near a drawn edge snaps to it: those points lie on the exact edges
  function snap(h, e) {
    var r = canvas.getBoundingClientRect(), b = bodies[h.object.userData.index], s = b.snap;
    var p = new T.Vector3(), q = new T.Vector3(), best = null, bestD = 10;
    for (var i = 0; i < s.length; i += 3) {
      p.set(s[i], s[i + 1], s[i + 2]).applyMatrix4(b.group.matrixWorld);
      if (p.distanceTo(h.point) > 12 * perPixel()) continue;
      q.copy(p).project(camera);
      var d = Math.hypot((q.x + 1) / 2 * r.width - (e.clientX - r.left), (1 - q.y) / 2 * r.height - (e.clientY - r.top));
      if (d < bestD) { bestD = d; best = p.clone(); }
    }
    return { point: best || h.point.clone(), snapped: !!best };
  }
  function clearMarks() { empty(marks); picks = []; show("readout", false); draw(); }
  function dot(p) {
    var m = new T.Mesh(new T.SphereGeometry(4 * perPixel(), 14, 10), new T.MeshBasicMaterial({ color: 0x2f6fde, depthTest: false }));
    m.position.copy(p); m.renderOrder = 10; marks.add(m);
  }
  function tell(strong, rest) {
    $("readout").textContent = ""; $("readout").append(el("b", /\d/.test(strong) ? "num" : "", strong));
    if (rest) $("readout").append(el("div", "sub", rest));
    show("readout", true); draw();
  }
  function measured() {
    var d = picks[1].point.clone().sub(picks[0].point);
    var l = new T.Line(new T.BufferGeometry().setFromPoints([picks[0].point, picks[1].point]),
      new T.LineBasicMaterial({ color: 0x2f6fde, depthTest: false }));
    l.renderOrder = 10; marks.add(l);
    tell(fmt(d.length()) + " mm", "x " + fmt(Math.abs(d.x)) + "   y " + fmt(Math.abs(d.y)) + "   z " + fmt(Math.abs(d.z))
      + (picks[0].snapped && picks[1].snapped ? "" : "   (within " + fmt(data.deflection_mm, 3) + " mm)"));
  }
  function setMeasuring(on) {
    measuring = on; $("measure").classList.toggle("on", on); $("measure").setAttribute("aria-pressed", String(on));
    canvas.style.cursor = on ? "crosshair" : "";
    clearMarks();
    if (on) tell("Click two points");
  }
  $("measure").onclick = function () { setMeasuring(!measuring); };
  function click(e) {
    var h = under(e);
    if (!$("menu").hidden && !measuring) menu(false);
    if (!measuring) { select(h ? h.object.userData.index : -1); share(); return; }
    if (!h) return;
    if (picks.length === 2) clearMarks();
    picks.push(snap(h, e)); dot(picks[picks.length - 1].point);
    if (picks.length === 2) measured(); else tell("Click the second point");
  }

  // ── joints ───────────────────────────────────────────────────────────────
  // The kernel's own rules (`assembly.linked_values`, `pose_state`), so a part
  // moves under the finger; the kernel's answer then says what runs into what.
  var values = {}, rows = {}, playing = null;
  function movable() {
    return data.joints.filter(function (j) { return j.axis && /^(revolute|cylindrical|slider)$/.test(j.motion) && !j.suppressed && !j.loop; });
  }
  function linked(from) {
    var known = {}, more = true;
    Object.keys(from).forEach(function (k) { known[k] = from[k]; });
    while (more) {
      more = false;
      data.links.forEach(function (l) {
        var one = l.joint_one in known, two = l.joint_two in known;
        if (one && !two) { known[l.joint_two] = known[l.joint_one] * l.ratio; more = true; }
        else if (two && !one) { known[l.joint_one] = known[l.joint_two] / l.ratio; more = true; }
      });
    }
    return known;
  }
  function train(name) { var one = {}; one[name] = 1; return linked(one); }   // {joint: how far it goes for 1 of name}
  function range(j) {
    var t = train(j.name), lo = -Infinity, hi = Infinity;
    data.joints.forEach(function (k) {
      var r = t[k.name];
      if (!r) return;
      var a = k.min === null || k.min === undefined ? -Infinity : k.min, b = k.max === null || k.max === undefined ? Infinity : k.max;
      lo = Math.max(lo, r > 0 ? a / r : b / r); hi = Math.min(hi, r > 0 ? b / r : a / r);
    });
    var free = j.motion === "slider" ? Math.ceil(reach) : 180;
    return [isFinite(lo) ? lo : Math.min(-free, hi - 2 * free), isFinite(hi) ? hi : Math.max(free, lo + 2 * free)];
  }
  function motions() {
    var made = {};
    function of(part, trail) {
      if (made[part]) return made[part];
      var m = new T.Matrix4();
      if (trail.indexOf(part) >= 0) return m;
      var j = data.joints.find(function (k) { return k.moving === part && !k.suppressed && !k.loop; });
      if (j) {
        m.copy(of(j.fixed, trail.concat(part)));
        var v = values[j.name] || 0;
        if (v && j.axis) {
          var a = new T.Vector3().fromArray(j.axis).normalize(), o = new T.Vector3().fromArray(j.origin_mm);
          if (j.motion === "slider") m.multiply(new T.Matrix4().makeTranslation(a.x * v, a.y * v, a.z * v));
          else if (j.motion !== "rigid") m.multiply(new T.Matrix4().makeTranslation(o.x, o.y, o.z))
            .multiply(new T.Matrix4().makeRotationAxis(a, v * Math.PI / 180))
            .multiply(new T.Matrix4().makeTranslation(-o.x, -o.y, -o.z));
        }
      }
      return (made[part] = m);
    }
    bodies.forEach(function (b) {
      if (b.data.part) b.group.matrix.copy(of(b.data.part, [])); else b.group.matrix.identity();
      b.group.matrixWorldNeedsUpdate = true;
    });
    draw();
  }
  function set(name, v, ask) {
    var t = train(name);
    Object.keys(t).forEach(function (k) { values[k] = t[k] * v; });
    Object.keys(t).forEach(function (k) {
      if (!rows[k]) return;
      rows[k].slide.value = values[k];
      if (document.activeElement !== rows[k].num) rows[k].num.value = fmt(values[k], 1);
    });
    if (picks.length) clearMarks();
    motions();
    if (ask !== false) askPose();
  }
  function stop() {
    if (!playing) return;
    rows[playing.name].play.replaceChildren(icon(PLAY)); rows[playing.name].play.setAttribute("aria-label", "Play " + playing.name);
    playing = null;
  }
  function play(j) {
    var was = playing && playing.name;
    stop();
    if (was === j.name) return;
    var r = range(j), full = !isFinite(j.min === null ? NaN : j.min) && j.motion !== "slider" && r[1] - r[0] >= 360;
    playing = { name: j.name, lo: r[0], hi: r[1], at: null, way: 1, full: full, rate: j.motion === "slider" ? (r[1] - r[0]) / 4 : 60 };
    rows[j.name].play.replaceChildren(icon(PAUSE)); rows[j.name].play.setAttribute("aria-label", "Pause " + j.name);
  }
  function step(now) {
    var p = playing;
    if (!p) return;
    var dt = p.at === null ? 0 : Math.min(now - p.at, 60) / 1000, v = (values[p.name] || 0) + p.way * p.rate * dt;
    p.at = now;
    if (v >= p.hi) { v = p.full ? p.lo + (v - p.hi) : p.hi; if (!p.full) p.way = -1; }
    if (v <= p.lo && p.way < 0) { v = p.lo; p.way = 1; }
    set(p.name, v);
  }
  function listJoints() {
    var box = $("joints"), list = movable();
    stop(); box.textContent = ""; rows = {};
    show("motion", list.length > 0);
    list.forEach(function (j) {
      var r = range(j), row = el("div", "joint"), slide_ = el("input"), num = el("input"), val = el("span", "val"), go = el("button", "icon");
      go.append(icon(PLAY));
      var name = el("span", "jn", j.name);
      name.title = j.moving + " on " + j.fixed;
      slide_.type = "range"; slide_.min = r[0]; slide_.max = r[1]; slide_.step = "any"; slide_.value = values[j.name] || 0;
      slide_.setAttribute("aria-label", j.name);
      slide_.oninput = function () { stop(); set(j.name, Number(slide_.value)); };
      slide_.ondblclick = function () { set(j.name, 0); };
      num.type = "number"; num.step = 1; num.className = "num"; num.value = fmt(values[j.name] || 0, 1);
      num.setAttribute("aria-label", j.name + (j.motion === "slider" ? ", mm" : ", degrees"));
      num.onchange = function () { stop(); var v = Number(num.value); if (isFinite(v)) { v = Math.max(r[0], Math.min(r[1], v)); num.value = fmt(v, 1); set(j.name, v); } };
      go.onclick = function () { play(j); };
      go.setAttribute("aria-label", "Play " + j.name);
      val.append(num, el("span", "unit", j.motion === "slider" ? "mm" : "°"));
      row.append(name, slide_, val, go);
      rows[j.name] = { slide: slide_, num: num, play: go };
      box.append(row);
    });
    if (list.length) {
      var back = el("button", "quiet", "Reset joints");
      back.style.width = "auto";
      back.onclick = function () { stop(); movable().forEach(function (j) { set(j.name, 0, false); }); askPose(); };
      box.append(back);
    }
  }

  // ── what runs into what: asked of the kernel, the latest pose only ───────
  var asking = false, again = false, slow = false, epoch = 0;
  function hits(kind, text) { $("hits").className = kind; $("hits").textContent = text; }
  function askPose() {
    if (!data || !movable().length) return;
    if (!live) { hits("wait", "Open the design with “intuition-cad open” to see collisions."); return; }
    if (asking) { again = true; return; }
    asking = true; again = false;
    var mine = epoch, began = performance.now();
    if (slow) hits("wait", "Looking for collisions…");
    api("pose", { design: data.design, pose: Object.assign({}, values), shapes: true }).then(function (got) {
      asking = false;
      slow = performance.now() - began > 400;
      if (mine === epoch) { collisions(got); if (!again) share(got); }
      if (again) askPose();
    });
  }
  /* What the person is looking at, for the agent to read when they next ask. */
  function share(got) {
    if (!inChat || !can.updateModelContext) return;
    var moved = Object.keys(values).filter(function (k) { return values[k]; }).map(function (k) { return k + " " + fmt(values[k], 1); });
    askHost("ui/update-model-context", { content: [{ type: "text", text: "The person has " + data.design + " open on the design page"
      + (selected >= 0 ? ", with the body " + bodies[selected].data.name + " selected" : "")
      + (moved.length ? ", joints at " + moved.join(", ") : "") + ". " + ((got && got.summary) || "") }] }).catch(function () {});
  }
  function collisions(got) {
    empty(overlaps); colliding = {};
    if (!got.ok) { hits("wait", got.text); paintAll(); return; }
    got.collisions.forEach(function (c) {
      colliding[c.a] = colliding[c.b] = true;
      if (!c.shape) return;
      var g = new T.BufferGeometry();
      g.setAttribute("position", new T.BufferAttribute(new Float32Array(c.shape.vertices), 3));
      g.setIndex(new T.BufferAttribute(new Uint32Array(c.shape.triangles), 1));
      var m = new T.Mesh(g, new T.MeshBasicMaterial({ color: RED, side: T.DoubleSide, depthTest: false }));
      m.renderOrder = 6; overlaps.add(m);
    });
    if (got.collisions.length) {
      var c = got.collisions[0], more = got.collisions.length - 1;
      hits("hit", c.a + " runs into " + c.b + " by " + fmt(c.overlap_mm3 - c.as_built_mm3) + " mm³"
        + (more ? ", and " + more + " more" : ""));
    } else if (got.untested.length) hits("wait", got.summary);
    else hits("clear", "Nothing runs into anything here.");
    paintAll();
  }

  // ── the server ───────────────────────────────────────────────────────────
  var gone = false;
  function relay(what, send) {
    if (!send) {
      var q = new URLSearchParams(what.split("?")[1] || "");
      what = what.split("?")[0]; send = { design: q.get("design") || "" };
    }
    function call(w, s) {
      return askHost("tools/call", { name: "page_call", arguments: { what: w, send: s } }).then(function (got) {
        var t = (got.content || []).map(function (c) { return c.text || ""; }).join("");
        if (got.isError) throw new Error(t);
        return JSON.parse(t);
      });
    }
    return call(what, send).then(function (got) {
      if (!got.parts) return got;
      var text = "";
      return (function next() {
        return call("part", { id: got.parts }).then(function (p) { text += p.part; return p.left ? next() : JSON.parse(text); });
      })();
    });
  }
  function api(what, send) {
    var ask = send ? { method: "POST", body: JSON.stringify(send), headers: { "Content-Type": "application/json" } } : {};
    var sent = inChat ? relay(what, send) : fetch("api/" + what, ask).then(function (r) { return r.json(); });
    return sent.then(function (got) {
      if (gone) { gone = false; say(""); }
      return got;
    }, function () {
      gone = true;
      say("This page’s server has stopped. Ask your agent for the page again, or run “intuition-cad open”.");
      return { ok: false, text: "The page’s server has stopped." };
    });
  }

  var working = false;
  function busy(on, which) {
    working = on;
    $("run").disabled = $("check").disabled = $("design").disabled = on;
    $("run").textContent = on && which === "run" ? "Running…" : "Run";
    $("check").textContent = on && which === "check" ? "Checking…" : "Check";
  }
  function take(next, home) {
    var keep = data && data.design === next.design ? values : {}, sameView = data && data.design === next.design && !home;
    data = next; epoch++;
    values = {};
    data.joints.forEach(function (j) { values[j.name] = 0; });
    build(); listJoints();
    movable().forEach(function (j) {
      if (!keep[j.name]) return;
      var r = range(j);
      set(j.name, Math.max(r[0], Math.min(r[1], keep[j.name])), false);
    });
    motions();
    if (!sameView) fit("home");
    document.title = data.design + " - Intuition CAD";
    askPose();
  }
  function run(quiet) {
    if (working || !$("design").value) return Promise.resolve();
    busy(true, "run");
    if (!data) say("Building " + $("design").value + "…");
    return api("run", { design: $("design").value }).then(function (got) {
      busy(false); if (!gone) say("");
      if (!got.ok) { if (!gone) failed(got.text); return; }
      take(got.data);
      changed(false);
      if (!quiet || !$("results").dataset.kind) results(null);
    });
  }
  function check() {
    if (working || !$("design").value) return;
    busy(true, "check");
    api("check", { design: $("design").value }).then(function (got) {
      busy(false);
      if (!got.ok) { if (!gone) failed(got.text); return; }
      take(got.data); changed(false);
      results(got.results, "Checked just now", got.facts);
    });
  }
  function failed(text) {
    var box = panel("failed"), kept = data && data.design === $("design").value;
    box.append(el("p", "st fail", "It did not build." + (kept ? " The last version that did is still shown." : "")), el("pre", "", text));
  }
  function panel(kind) {
    var box = $("results"), x = el("button", "quiet close", "Close");
    box.textContent = ""; box.dataset.kind = kind; box.hidden = false;
    x.onclick = function () { results(null); };
    box.append(x);
    return box;
  }
  var WORDS = { pass: "Passed", fail: "Failed", unmeasured: "Not measured", given_up: "Given up", unchecked: "Not measured" };
  function results(list, title, facts, brief) {
    if (!list) { $("results").hidden = true; $("results").dataset.kind = ""; return; }
    var box = panel("check"), bad = list.filter(function (r) { return r.status === "fail"; }).length, ul = el("ul");
    box.append(el("p", "", title + ": " + (bad ? bad + " of " + list.length + " failed" :
      list.filter(function (r) { return r.status === "pass"; }).length + " of " + list.length + " passed") + "."));
    list.slice().sort(function (a, b) { return (a.status === "pass") - (b.status === "pass"); }).forEach(function (r) {
      var li = el("li"), says = el("div");
      li.append(el("span", "st " + (r.status === "pass" || r.status === "fail" ? r.status : "other"), WORDS[r.status] || r.status));
      says.append(el("div", "", r.says || r.id));
      if (r.measured) says.append(el("div", "sub", r.measured));
      li.append(says); ul.append(li);
    });
    // the agent's own check is one line until it is asked for: the part comes first
    if (brief) {
      var more = el("button", "quiet more", "Show");
      more.onclick = function () { ul.hidden = !ul.hidden; more.textContent = ul.hidden ? "Show" : "Hide"; };
      box.querySelector("p").append(" ", more); ul.hidden = true;
    }
    box.append(ul);
    (facts || []).forEach(function (f) { box.append(el("p", "sub", f)); });
  }
  function changed(on) { $("run").textContent = on ? "Run changes" : "Run"; }

  // What the agent does is followed: a file it has built is shown, one that
  // only changed is said to have changed, and its last check is offered.
  var agentAt = null, onScreen = true;
  if (inChat && window.IntersectionObserver) new IntersectionObserver(function (seen) { onScreen = seen[seen.length - 1].isIntersecting; }).observe(view);
  function watch() {
    if (document.hidden || !onScreen || working || !$("design").value) return;
    var design = $("design").value;
    api("status?design=" + encodeURIComponent(design)).then(function (got) {
      if (!got.ok || working || design !== $("design").value) return;
      if (got.changed && got.agent_built) { run(true); return; }
      changed(got.changed);
      var c = got.agent_check;
      if (c && c.current && c.results.length && c.at !== agentAt) {
        agentAt = c.at;
        if ($("results").dataset.kind !== "failed") results(c.results, "Your agent’s last check", null, true);
      }
    });
  }

  // ── buttons and keys ─────────────────────────────────────────────────────
  function menu(on) { show("menu", on); $("viewBtn").setAttribute("aria-expanded", String(on)); }
  $("viewBtn").onclick = function () { menu($("menu").hidden); };
  document.querySelectorAll("[data-cam]").forEach(function (b) { b.onclick = function () { fit(b.dataset.cam); section(); }; });
  $("edges").onclick = function () {
    edgesOn = !edgesOn; this.classList.toggle("on", edgesOn); this.setAttribute("aria-pressed", String(edgesOn));
    bodies.forEach(function (b) { b.edges.visible = edgesOn; }); draw();
  };
  $("big").onclick = function () {
    askHost("ui/request-display-mode", { mode: host.displayMode === "fullscreen" ? "inline" : "fullscreen" })
      .then(function (got) { if (got.mode) context({ displayMode: got.mode }); }, function () {});
  };
  $("run").onclick = function () { run(); };
  $("check").onclick = check;
  $("save").onclick = function () {
    api("save", { design: data ? data.design : "" }).then(function (got) { tell(got.ok ? "Saved" : "Not saved", got.ok ? got.path : got.text); });
  };
  $("design").onchange = function () {
    agentAt = null; results(null); stop();
    data = null; epoch++; bodies = []; byName = {}; empty(world); empty(overlaps); clearMarks(); select(-1);
    show("motion", false); $("bodies").textContent = "";
    run();
  };
  window.addEventListener("keydown", function (e) {
    if (/INPUT|SELECT/.test((e.target && e.target.tagName) || "") || e.metaKey || e.ctrlKey) return;
    if (e.key === "Escape") { if (measuring) setMeasuring(false); else if (!$("menu").hidden) menu(false); else select(-1); }
    else if (e.key === "f" || e.key === "F") fit("home");
  });

  (function loop(now) {
    requestAnimationFrame(loop);
    if (data) step(now);
    if (!wanted) return;
    wanted = false;
    renderer.render(scene, camera);
  })(performance.now());

  paper(); resize();
  function start(first) {
    show("name", false);
    return api("designs?design=" + encodeURIComponent(first)).then(function (got) {
      if (!got.ok && !got.designs) return;
      if (!got.designs.length) { say("There are no designs in " + got.project + " yet."); busy(true); return; }
      got.designs.forEach(function (d) { var o = el("option", "", d.replace(/\.py$/, "")); o.value = d; $("design").append(o); });
      if (got.shown) $("design").value = got.shown;
      run().then(watch);
      setInterval(watch, inChat ? 4000 : 1500);
    });
  }
  if (inChat) {
    document.documentElement.dataset.mode = "chat";
    greet().then(function () {
      return Promise.race([design0, new Promise(function (yes) { setTimeout(function () { yes(""); }, 1500); })]);
    }).then(function (first) {
      if (can.serverTools) return start(first);
      // a client that shows the page but passes nothing on for it
      document.querySelectorAll(".live").forEach(function (b) { b.hidden = true; });
      show("design", false);
      var go = el("button", "", "Open the design");
      go.onclick = function () { askHost("ui/open-link", { url: pageLink }).catch(function () {}); };
      setTimeout(function () { $("message").textContent = ""; $("message").hidden = false; $("message").style.pointerEvents = "auto";
        $("message").append(pageLink ? go : el("span", "", "This app cannot run the design page here.")); }, 1000);
    });
  } else if (live) start(boot.design);
  else {
    document.querySelectorAll(".live").forEach(function (b) { b.hidden = true; });
    show("design", false);
    $("name").textContent = boot.data.design;
    take(boot.data, true);
  }

  // for tests and scripts: what is drawn, read from the scene
  window.intuitionPage = {
    eye: function () { return { az: eye.az, el: eye.el, scale: eye.scale, at: eye.at.toArray(), roll: camera.up.toArray() }; },
    set: set, select: select, values: function () { return Object.assign({}, values); },
    place: function (name) { return bodies[byName[name]].group.matrix.clone().transpose().toArray(); },
    colliding: function () { return Object.keys(colliding); }, overlaps: function () { return overlaps.children.length; },
    selected: function () { return selected < 0 ? null : bodies[selected].data.name; }, idle: function () { return !asking && !working; }
  };
})();
