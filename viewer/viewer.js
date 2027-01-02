/* Intuition CAD's design page: one design, drawn with three.js. Z is up, as in
 * the kernel; every length is in millimetres.
 *
 * It turns as the Mac app's view did (gui/Sources/AthenaApp/PartView.swift,
 * removed 2026-12-08): two fingers on a trackpad turn the part, which follows
 * them; shift and two fingers slide it; a pinch or a mouse's wheel zooms; the
 * part stays upright and never rolls; no perspective; lit from over the
 * viewer's shoulder; a click picks a face or an edge. A plain drag moves the part
 * it starts on along its joint, and never turns the view. A mouse has no second
 * finger, so its right or middle button held turns it. As the Mac app did:
 * holding Shift and moving the pointer draws on the part, and Option-click pins a
 * comment. What is picked, pinned and drawn is saved as it is made, and the
 * agent reads it with the person's next message (`page_marks.py`). */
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
    if (n.indexOf(".") >= 0) n = n.replace(/0+$/, "").replace(/\.$/, "");
    return n === "-0" ? "0" : n;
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
  // sky above and the floor's bounce below, a soft light that follows the eye
  // so no side is ever dark, and a sun that stays put and throws shadows
  var sky = new T.HemisphereLight(0xffffff, 0xb9b4ac, 1.55);
  sky.position.set(0, 0, 1);
  scene.add(sky);
  var key = new T.DirectionalLight(0xffffff, 0.8);
  key.position.set(0.38, 0.48, 0.79);
  key.target.position.set(0, 0, 0);
  camera.add(key); camera.add(key.target);
  var sun = new T.DirectionalLight(0xfff6ea, 1.7);
  scene.add(sun); scene.add(sun.target);
  renderer.shadowMap.enabled = true;
  sun.castShadow = true;
  sun.shadow.mapSize.set(2048, 2048);
  sun.shadow.radius = 3;
  function shine(middle, r) {               // round the design, whatever its size
    sun.target.position.copy(middle);
    sun.position.set(middle.x - 1.1 * r, middle.y - 1.9 * r, middle.z + 2.4 * r);
    var c = sun.shadow.camera;
    c.left = c.bottom = -1.7 * r; c.right = c.top = 1.7 * r; c.near = 0.1 * r; c.far = 7 * r;
    c.updateProjectionMatrix();
    sun.shadow.normalBias = r * 0.004;
  }
  // how rough, how metallic: the finishes of the design's program (looks.py)
  var FINISH = { plastic: [0.5, 0], matte: [0.85, 0], gloss: [0.2, 0], metal: [0.38, 0.35],
    brushed: [0.55, 0.3], rubber: [0.95, 0], board: [0.6, 0] };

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
    if (lens) aim(w, h);
    putAway();
    draw();
  }
  /* The eye in a world: a lens with perspective that stays behind what moves, or
   * stands still and looks at it. `eye` still says from which side and how far. */
  var lens = null, heading = 0, riding = true, stood = null, before = null;
  function follow_(on, far) {                    // *far*: there is a sky to see, so look less steeply down
    document.documentElement.classList.toggle("outside", !!on);
    if (on && !lens) {
      before = { az: eye.az, el: eye.el, scale: eye.scale, at: eye.at.clone() };
      lens = new T.PerspectiveCamera(42, 1, 1, 1e5); lens.up.set(0, 0, 1);
      eye.az = Math.PI; eye.el = far ? 0.2 : 0.42; eye.scale = reach * 1.5; heading = 0; stood = null;
      renderer.setClearColor(dark() ? 0x20262e : 0xcfdde8, 1);
    } else if (!on && lens) {
      lens = null; eye.az = before.az; eye.el = before.el; eye.scale = before.scale; eye.at.copy(before.at);
      shine(all.getCenter(new T.Vector3()), reach); place(); paper();
    }
  }
  function chase(m) {                        // m: where the followed part is
    if (!lens) return;
    if (m) {
      var e = m.elements, to = all.getCenter(new T.Vector3()).applyMatrix4(m), turned = Math.atan2(e[1], e[0]);
      if (stood === null) { heading = turned; eye.at.copy(to); }
      if (riding) heading += Math.atan2(Math.sin(turned - heading), Math.cos(turned - heading)) * 0.07;
      eye.at.lerp(to, 0.35); stood = true;
    }
    shine(eye.at, Math.max(reach * 4, 500));
    place();
  }
  function aim(w, h) {
    var far = eye.scale * 2.9, az = eye.az + heading, el = Math.max(0.03, eye.el);
    lens.position.set(Math.cos(el) * Math.cos(az), Math.cos(el) * Math.sin(az), Math.sin(el)).multiplyScalar(far).add(eye.at);
    lens.lookAt(eye.at);
    lens.aspect = w / h; lens.near = Math.max(1, far / 40); lens.far = Math.max(8e4, far * 4);
    lens.updateProjectionMatrix();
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
  function wheel(e) {
    if (!mine(e)) return;
    e.preventDefault();
    if (e.ctrlKey) { zoom(Math.exp(e.deltaY * 0.01)); return; }      // a pinch
    if (fromMouse(e)) { zoom(Math.exp(Math.sign(e.deltaY || e.deltaX) * 0.1)); return; }
    if (e.shiftKey) slide(-e.deltaX, -e.deltaY);
    else turn(-e.deltaX, -e.deltaY);
  }
  canvas.addEventListener("wheel", wheel, { passive: false });
  $("handles").addEventListener("wheel", wheel, { passive: false });
  // Safari tells of a pinch in events of its own.
  var pinch = 1;
  canvas.addEventListener("gesturestart", function (e) { e.preventDefault(); pinch = e.scale; });
  canvas.addEventListener("gesturechange", function (e) { e.preventDefault(); zoom(pinch / e.scale); pinch = e.scale; });

  var held = null, fingers = {}, hinted = false;
  canvas.addEventListener("contextmenu", function (e) { e.preventDefault(); });
  canvas.addEventListener("pointerdown", function (e) {
    canvas.focus({ preventScroll: true });
    if (e.button === 0 && !lens && live && data && (drawMode || e.shiftKey)) {
      canvas.setPointerCapture(e.pointerId);
      pressed = { x: e.clientX, y: e.clientY };
      endStroke(); ink(e);
      return;
    }
    held = { x: e.clientX, y: e.clientY, sx: e.clientX, sy: e.clientY, button: e.button, touch: e.pointerType === "touch" };
    if (held.touch) fingers[e.pointerId] = [e.clientX, e.clientY];
    else if (e.button === 0 && !measuring && !lens) held.hit = under(e);
    if (e.button !== 0 || held.touch || held.hit || lens) canvas.setPointerCapture(e.pointerId);
  });
  canvas.addEventListener("pointermove", function (e) {
    if (pressed) { ink(e); return; }
    if (!held) {
      if (lens) return;
      // Shift held over the part is drawing, with no button: as in the Mac app
      if (e.shiftKey && !e.metaKey && !e.ctrlKey && !e.altKey && live && data && !measuring) { ink(e); return; }
      endStroke(); hover(e); return;
    }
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
    if (held.button === 0 && !held.touch && !lens) {                // a plain drag moves the part it is on, or says what turns it
      if (!held.drag && held.hit && Math.hypot(e.clientX - held.sx, e.clientY - held.sy) > 4) held.drag = grab(held.hit);
      if (held.drag) { pull(held.drag, e.clientX, e.clientY); return; }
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
    if (pressed) {
      var start = pressed; pressed = null; endStroke();
      // Shift-click that did not move is still a click
      if (!drawMode && e.type === "pointerup" && Math.hypot(e.clientX - start.x, e.clientY - start.y) <= 4) click(e);
      return;
    }
    var h = held;
    delete fingers[e.pointerId];
    held = null;
    if (h && h.drag) { letGo(); return; }
    if (lens) return;
    if (h && e.type === "pointerup" && h.button === 0 && Math.hypot(e.clientX - h.sx, e.clientY - h.sy) <= 4) click(e);
  }
  canvas.addEventListener("pointerup", up);
  canvas.addEventListener("pointercancel", up);
  canvas.addEventListener("pointerleave", function () { if (!held) { over(null); if (!pressed) endStroke(); } });
  canvas.addEventListener("dblclick", function (e) { if (!measuring && !drawMode && !under(e)) { fit("home"); section(); } });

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
    empty(world); empty(overlaps); clearMarks(); dropPicks();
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
      var front = new T.Mesh(g, new T.MeshStandardMaterial({ color: colour, roughness: (FINISH[b.finish] || FINISH.plastic)[0],
        metalness: (FINISH[b.finish] || FINISH.plastic)[1],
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
      front.castShadow = front.receiveShadow = true;
      world.add(group);
      all.union(g.boundingBox);
      bodies.push({ data: b, group: group, front: front, back: back, edges: lines, snap: seg, colour: colour, visible: true });
      byName[b.name] = i;
    });
    if (all.isEmpty()) all.set(new T.Vector3(-10, -10, -10), new T.Vector3(10, 10, 10));
    reach = Math.max(all.getSize(new T.Vector3()).length() / 2, 1);
    shine(all.getCenter(new T.Vector3()), reach);
    listBodies(); section(); recompile();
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
    var b = bodies[i], hit = !!colliding[b.data.name], sel = i === selected && !chosen.length, m = b.front.material;
    var was = m.transparent;
    m.emissive.setHex(hit ? RED : sel ? 0x2f6fde : 0);
    m.emissiveIntensity = hit ? 0.28 : sel ? 0.3 : 0;
    m.transparent = hit; m.opacity = hit ? 0.55 : 1; m.depthWrite = !hit;
    b.back.visible = !hit;
    b.edges.material.color.setHex(hit ? RED : sel ? 0x2f6fde : INK);
    b.edges.material.opacity = hit || sel ? 0.95 : 0.6;
    // left out of the simulation being played: grey and seen through
    m.color.copy(b.colour); front_(b, true);
    if (b.dimmed) {
      m.color.setHex(0x9a9a9a); m.transparent = true; m.opacity = 0.2; m.depthWrite = false;
      b.back.visible = false; b.edges.material.opacity = 0.2; front_(b, false);
    }
    if (m.transparent !== was) m.needsUpdate = true;               // or it stays solid
  }
  function front_(b, shadows) { b.front.castShadow = b.front.receiveShadow = shadows; }
  function paintAll() { bodies.forEach(function (_, i) { paint(i); }); draw(); }

  function listBodies() {
    var list = $("bodies"); list.textContent = "";
    bodies.forEach(function (b, i) {
      var li = el("li"), box = el("input"), sw = el("span", "sw"), name = el("button", "", b.data.name);
      box.type = "checkbox"; box.checked = true; box.setAttribute("aria-label", "Show " + b.data.name);
      box.onchange = function () { setVisible(i, box.checked); };
      sw.style.background = "rgb(" + b.data.colour.join(",") + ")";
      name.onclick = function () { dropPicks(); select(selected === i ? -1 : i); changedMarks(); };
      li.append(box, sw, name, el("span", "sub", b.data.kind === "made" ? "" : b.data.kind));
      b.li = li; b.check = box;
      list.append(li);
    });
  }
  function setVisible(i, on) {
    var b = bodies[i];
    b.visible = on; b.group.visible = on; b.check.checked = on; follow();
    if (!on && selected === i) select(-1);
    if (!on && chosen.some(function (c) { return c.b === i; })) {
      chosen.filter(function (c) { return c.b === i; }).forEach(unpick); changedMarks();
    }
    draw();
  }
  $("all").onclick = function () { bodies.forEach(function (_, i) { setVisible(i, true); }); };

  function select(i) {
    if (bodies[selected]) bodies[selected].li.classList.remove("sel");
    selected = i;
    if (i >= 0) bodies[i].li.classList.add("sel");
    paintAll();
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
    show("handles", !on); pin(null);
    clearMarks();
    if (on) tell("Click two points");
  }
  $("measure").onclick = function () { setMeasuring(!measuring); };
  function click(e) {
    var h = under(e);
    if (!$("menu").hidden && !measuring) menu(false);
    if (!measuring) {
      pin(null);
      if (e.altKey) { if (h && live) compose(h); return; }
      choose(h, e); return;
    }
    if (!h) return;
    if (picks.length === 2) clearMarks();
    picks.push(snap(h, e)); dot(picks[picks.length - 1].point);
    if (picks.length === 2) measured(); else tell("Click the second point");
  }

  // ── faces and edges, picked ──────────────────────────────────────────────
  var BLUE = 0x1a80fa, EDGE_REACH = 6, chosen = [];
  function mm(v) { return fmt(Math.abs(v) < 0.05 ? 0 : v, 1); }
  function edgeSays(r) {                    // "25 mm", "25.1 mm  (Ø8)"
    var round = r.radius_mm && (r.kind === "circle" ? "Ø" + mm(2 * r.radius_mm) : r.kind === "arc" ? "R" + mm(r.radius_mm) : "");
    return mm(r.length_mm) + " mm" + (round ? "  (" + round + ")" : "");
  }
  function said(c) {
    if (c.kind === "edge") return "edge " + edgeSays(c.info);
    var f = c.info, round = f.radius_mm !== undefined;
    return (f.kind === "plane" ? "flat face" : round && f.concave ? "hole Ø" + mm(2 * f.radius_mm) + " mm"
      : round ? "round face Ø" + mm(2 * f.radius_mm) + " mm" : "curved face") + ", " + mm(f.area_mm2) + " mm²";
  }
  function faceOf(b, triangle) {
    var list = b.data.faces || [];
    for (var i = 0; i < list.length; i++)
      if (triangle >= list[i].first_triangle && triangle < list[i].first_triangle + list[i].triangle_count) return i;
    return -1;
  }
  function runPoints(b, run) {
    var out = [];
    for (var s = run.first; s < run.first + run.count; s++) {
      if (s === run.first) out.push(new T.Vector3(b.snap[s * 6], b.snap[s * 6 + 1], b.snap[s * 6 + 2]));
      out.push(new T.Vector3(b.snap[s * 6 + 3], b.snap[s * 6 + 4], b.snap[s * 6 + 5]));
    }
    return out;
  }
  /* The drawn edge within a few pixels of the click that is not behind the part. */
  function edgeAt(e, hit) {
    var r = canvas.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top;
    var look = camera.getWorldDirection(new T.Vector3()), deep = hit ? hit.point.dot(look) : Infinity;
    var slack = Math.max(reach * 0.02, 0.3), best = null, bestD = EDGE_REACH;
    bodies.forEach(function (b, i) {
      if (!b.visible) return;
      (b.data.edge_runs || []).forEach(function (run, k) {
        var pts = runPoints(b, run).map(function (p) { return p.applyMatrix4(b.group.matrix); });
        var on = pts.map(screen);
        for (var n = 0; n + 1 < pts.length; n++) {
          var ax = on[n][0], ay = on[n][1], dx = on[n + 1][0] - ax, dy = on[n + 1][1] - ay, l2 = dx * dx + dy * dy;
          var t = l2 > 0 ? Math.max(0, Math.min(1, ((x - ax) * dx + (y - ay) * dy) / l2)) : 0;
          var d = Math.hypot(x - ax - t * dx, y - ay - t * dy);
          if (d > bestD) continue;
          var at = pts[n].clone().lerp(pts[n + 1], t);
          if (at.dot(look) > deep + slack || (clip.length && plane.distanceToPoint(at) < -1e-6)) continue;
          best = { b: i, run: k }; bestD = d;
        }
      });
    });
    return best;
  }
  function choose(h, e) {
    var adds = e.metaKey || e.ctrlKey, edge = edgeAt(e, h), c = null;
    if (edge) {
      var b = bodies[edge.b], run = b.data.edge_runs[edge.run], mid = new T.Vector3(), pts = runPoints(b, run);
      pts.forEach(function (p) { mid.add(p); });
      mid.divideScalar(pts.length);
      c = { b: edge.b, kind: "edge", index: run.index, info: run, at: run.centre_mm || mid.toArray(), on: pts.length === 2 ? pts[0].clone().lerp(pts[1], 0.5) : pts[pts.length >> 1], pts: pts };
    } else if (h) {
      var i = h.object.userData.index, f = faceOf(bodies[i], h.faceIndex), info = bodies[i].data.faces[f];
      if (info) c = { b: i, kind: "face", index: f, info: info, at: info.centroid_mm,
        on: h.point.clone().applyMatrix4(bodies[i].group.matrix.clone().invert()) };
    }
    var again = c && chosen.filter(function (o) { return o.b === c.b && o.kind === c.kind && o.index === c.index; })[0];
    if (!adds) dropPicks();
    if (c && again && adds) unpick(again);
    else if (c) light(c);
    select(chosen.length ? chosen[chosen.length - 1].b : -1);
    share(); changedMarks();
  }
  function light(c) {
    var b = bodies[c.b], look = { color: BLUE, clippingPlanes: clip };
    if (c.kind === "face") {
      var g = new T.BufferGeometry(), f = c.info, idx = b.front.geometry.index.array;
      g.setAttribute("position", b.front.geometry.attributes.position);
      g.setIndex(new T.BufferAttribute(idx.slice(f.first_triangle * 3, (f.first_triangle + f.triangle_count) * 3), 1));
      c.drawn = new T.Mesh(g, new T.MeshBasicMaterial(Object.assign(look, { transparent: true, opacity: 0.6,
        side: T.DoubleSide, depthWrite: false, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2 })));
    } else {                                // an edge is one pixel: drawn thick, as a run of rods
      c.drawn = new T.Group();
      var up_ = new T.Vector3(0, 1, 0), mat = new T.MeshBasicMaterial(look);
      for (var n = 0; n + 1 < c.pts.length; n++) {
        var d = c.pts[n + 1].clone().sub(c.pts[n]), long = d.length();
        if (long < 1e-5) continue;
        var rod = new T.Mesh(new T.CylinderGeometry(reach * 0.006, reach * 0.006, long, 8), mat);
        rod.position.copy(c.pts[n]).addScaledVector(d, 0.5);
        rod.quaternion.setFromUnitVectors(up_, d.normalize());
        c.drawn.add(rod);
      }
    }
    c.drawn.renderOrder = 4; b.group.add(c.drawn);
    if (c.kind === "edge" || c.info.radius_mm !== undefined) {
      c.tag = el("span", "tag", c.kind === "edge" ? edgeSays(c.info) : "Ø" + mm(2 * c.info.radius_mm) + " mm");
      $("tags").append(c.tag);
    }
    chosen.push(c); paintAll(); tags();
  }
  function unpick(c) {
    if (c.drawn.parent) c.drawn.parent.remove(c.drawn);
    c.drawn.traverse(function (o) { if (o.material) o.material.dispose(); });
    if (c.tag) c.tag.remove();
    chosen.splice(chosen.indexOf(c), 1);
    paintAll();
  }
  function dropPicks() { chosen.slice().forEach(unpick); }

  // ── comments pinned on the part ──────────────────────────────────────────
  var pins = [], writing = null;
  function compose(h) {
    var i = h.object.userData.index;
    write_({ body: bodies[i].data.name,
      at: h.point.clone().applyMatrix4(bodies[i].group.matrix.clone().invert()).toArray() });
  }
  function write_(pinned_, old) {
    if (writing) writing.done(true);
    var box = el("input", "compose"), gone_ = false;
    box.type = "text"; box.placeholder = "Add a comment"; box.value = old ? old.text : "";
    box.setAttribute("aria-label", "Comment");
    function done(keep) {
      if (gone_) return;
      gone_ = true; writing = null; box.remove();
      var words = box.value.trim();
      if (!keep) return;
      if (old) {
        if (words === old.text) return;
        if (words) { old.text = words; old.sent = false; } else pins.splice(pins.indexOf(old), 1);
      } else if (words) {
        pins.push({ id: Date.now().toString(36) + Math.random().toString(36).slice(2, 6), text: words,
          body: pinned_.body, at: pinned_.at, sent: false });
      } else return;
      listPins(); changedMarks();
    }
    box.onkeydown = function (e) {
      e.stopPropagation();
      if (e.key === "Enter") done(true); else if (e.key === "Escape") done(false);
    };
    box.onblur = function () { done(true); };
    writing = { at: pinned_.at, body: pinned_.body, box: box, done: done };
    $("tags").append(box); tags(); box.focus();
  }
  function listPins() {
    pins.forEach(function (p) { if (p.badge) p.badge.remove(); p.badge = null; });
    pins.forEach(function (p, n) {
      var badge = el("button", "pin" + (p.sent ? " sent" : ""), String(n + 1));
      badge.title = p.text + " (Option-click to delete)";
      badge.setAttribute("aria-label", "Comment " + (n + 1) + ": " + p.text);
      badge.onclick = function (e) {
        if (e.altKey) { pins.splice(pins.indexOf(p), 1); listPins(); changedMarks(); } else write_(p, p);
      };
      p.badge = badge; $("tags").append(badge);
    });
    tags();
  }
  function onScreen_(body, at) {            // a point of a body as built, where it is drawn now
    var b = bodies[byName[body]], p = new T.Vector3().fromArray(at);
    return screen(b ? p.applyMatrix4(b.group.matrix) : p);
  }
  function tags() {
    function put(node, at, dx, dy) {
      node.style.transform = "translate(" + Math.round(at[0] + dx) + "px," + Math.round(at[1] + dy) + "px)";
    }
    chosen.forEach(function (c) { if (c.tag) put(c.tag, onScreen_(bodies[c.b].data.name, c.on.toArray()), 8, -26); });
    pins.forEach(function (p) { if (p.badge) put(p.badge, onScreen_(p.body, p.at), -11, -11); });
    if (writing) put(writing.box, onScreen_(writing.body, writing.at), 16, -14);
  }

  // ── drawing over the part ────────────────────────────────────────────────
  var strokes = [], stroke = null, drawing = null, drawMode = false, pressed = null, stale = false;
  function ink(e) {
    var r = canvas.getBoundingClientRect(), p = [e.clientX - r.left, e.clientY - r.top];
    if (!stroke) {
      if (stale) { strokes = []; stale = false; }        // the part was moved: a new page
      stroke = []; stop(); over(null); canvas.style.cursor = "crosshair";
    }
    var last = stroke[stroke.length - 1];
    if (!last || Math.hypot(p[0] - last[0], p[1] - last[1]) >= 1.5) stroke.push(p);
    showInk();
  }
  function smooth(points) {                  // the pointer's jitters evened out, the ends kept
    var out = points;
    for (var k = 0; k < 2; k++) out = out.map(function (p, i) {
      if (!i || i === out.length - 1) return p;
      return [0.25 * out[i - 1][0] + 0.5 * p[0] + 0.25 * out[i + 1][0], 0.25 * out[i - 1][1] + 0.5 * p[1] + 0.25 * out[i + 1][1]];
    });
    return out;
  }
  function showInk() {
    var all_ = stale ? [] : strokes.concat(stroke ? [smooth(stroke)] : []);
    $("ink").setAttribute("d", all_.map(function (s) {
      return "M" + s.map(function (p) { return p[0].toFixed(1) + " " + p[1].toFixed(1); }).join("L");
    }).join(""));
  }
  function endStroke() {
    if (!stroke) return;
    var s = smooth(stroke); stroke = null; canvas.style.cursor = drawMode ? "crosshair" : "";
    var long = 0;                              // a nudge with Shift held is not a drawing
    for (var i = 1; i < s.length; i++) long += Math.hypot(s[i][0] - s[i - 1][0], s[i][1] - s[i - 1][1]);
    if (long < 8) { showInk(); return; }
    strokes.push(s); showInk(); picture(); changedMarks();
  }
  /* The view was turned or a joint moved: the lines no longer lie on the part.
   * They leave the screen, and the picture taken of them is kept to be sent. */
  function putAway() {
    if (stroke) endStroke();
    if (strokes && strokes.length && !stale) { stale = true; showInk(); }
    if (writing) tags();
  }
  function undoStroke() {
    if (stale || !strokes.length) { strokes = []; drawing = null; stale = false; }
    else { strokes.pop(); if (strokes.length) picture(); else drawing = null; }
    showInk(); changedMarks();
  }
  function dropDrawing() { strokes = []; stroke = null; drawing = null; stale = false; showInk(); }
  function inPolygon(p, s) {
    var inside = false;
    for (var i = 0, j = s.length - 1; i < s.length; j = i++)
      if ((s[i][1] > p[1]) !== (s[j][1] > p[1])
          && p[0] < (s[j][0] - s[i][0]) * (p[1] - s[i][1]) / (s[j][1] - s[i][1]) + s[i][0]) inside = !inside;
    return inside;
  }
  /* The faces under the strokes, and inside a stroke that closes on itself. */
  function facesAt(points) {
    var r = canvas.getBoundingClientRect(), seen = {};
    points.forEach(function (p) {
      var h = under({ clientX: p[0] + r.left, clientY: p[1] + r.top });
      if (!h) return;
      var i = h.object.userData.index, f = faceOf(bodies[i], h.faceIndex), info = bodies[i].data.faces[f];
      if (!info) return;
      var key = i + ":" + f;
      if (!seen[key]) seen[key] = { n: 0, mark: { kind: "face", body: bodies[i].data.name, index: f, at: info.centroid_mm, info: info } };
      seen[key].n++;
    });
    return Object.keys(seen).map(function (k) { return seen[k]; }).sort(function (a, b) { return b.n - a.n; })
      .slice(0, 8).map(function (s) { return s.mark; });
  }
  function picture() {
    var along_ = [], within = [];
    strokes.forEach(function (s) {
      var xs = s.map(function (p) { return p[0]; }), ys = s.map(function (p) { return p[1]; });
      var x0 = Math.min.apply(null, xs), x1 = Math.max.apply(null, xs), y0 = Math.min.apply(null, ys), y1 = Math.max.apply(null, ys);
      for (var i = 0; i < s.length; i += Math.max(1, Math.floor(s.length / 60))) along_.push(s[i]);
      var ends = Math.hypot(s[0][0] - s[s.length - 1][0], s[0][1] - s[s.length - 1][1]), across = Math.hypot(x1 - x0, y1 - y0);
      if (s.length < 8 || ends > across * 0.3) return;
      var step_ = Math.max(4, across / 24);
      for (var x = x0; x <= x1; x += step_) for (var y = y0; y <= y1; y += step_)
        if (inPolygon([x, y], s)) within.push([x, y]);
    });
    var w = view.clientWidth, h = view.clientHeight, k = Math.min(2, 1400 / Math.max(w, h));
    var sheet = document.createElement("canvas"), c = sheet.getContext("2d");
    sheet.width = Math.round(w * k); sheet.height = Math.round(h * k);
    renderer.render(scene, camera);
    c.fillStyle = "#ffffff"; c.fillRect(0, 0, sheet.width, sheet.height);
    c.drawImage(canvas, 0, 0, sheet.width, sheet.height);
    c.scale(k, k); c.lineWidth = 3; c.lineCap = c.lineJoin = "round"; c.strokeStyle = "#e5322d";
    strokes.forEach(function (s) {
      c.beginPath(); s.forEach(function (p, i) { if (i) c.lineTo(p[0], p[1]); else c.moveTo(p[0], p[1]); }); c.stroke();
    });
    c.font = "600 12px sans-serif"; c.textAlign = "center"; c.textBaseline = "middle";
    pins.forEach(function (p, n) {
      var at = onScreen_(p.body, p.at);
      c.fillStyle = "#1a80fa"; c.beginPath(); c.arc(at[0], at[1], 10, 0, 2 * Math.PI); c.fill();
      c.fillStyle = "#ffffff"; c.fillText(String(n + 1), at[0], at[1]);
    });
    drawing = { image: sheet.toDataURL("image/png"), over: facesAt(along_), inside: facesAt(within) };
   
  }

  // ── kept for the agent ───────────────────────────────────────────────────
  var sendTimer = null, sentStamp = "", sending = 0;
  function changedMarks() {
    if (!live || !data) return;
    sentStamp = ""; sending++;
    clearTimeout(sendTimer);
    sendTimer = setTimeout(function () {
      var mine = sending, design = data && data.design;
      if (!design) return;
      api("marks", { design: design, joints: Object.assign({}, values), drawing: drawing,
        picks: chosen.map(function (c) { return { kind: c.kind, body: bodies[c.b].data.name, index: c.index, at: c.at, info: c.info }; }),
        comments: pins.map(function (p) { return { id: p.id, text: p.text, at: p.at, body: p.body, sent: p.sent }; })
      }).then(function (got) { if (got.ok && mine === sending) sentStamp = got.stamp; });
    }, 150);
  }
  /* The agent has read them: that is when they are sent. */
  function wasRead() {
    sentStamp = "";
    dropPicks(); dropDrawing(); select(-1);
    pins.forEach(function (p) { p.sent = true; });
    listPins();
  }
  function setDrawMode(on) {
    drawMode = on; $("drawBtn").classList.toggle("on", on); $("drawBtn").setAttribute("aria-pressed", String(on));
    canvas.style.cursor = on ? "crosshair" : "";
    if (on) { if (measuring) setMeasuring(false); menu(false); }
  }
  $("drawBtn").onclick = function () { setDrawMode(!drawMode); };
  window.addEventListener("keyup", function (e) { if (e.key === "Shift" && !pressed) endStroke(); });
  window.addEventListener("blur", function () { pressed = null; endStroke(); });

  // ── what was simulated, played ───────────────────────────────────────────
  // The agent's own analyses, drawn moving. Nothing is measured or run again.
  var show_ = null, SHOW_S = 6;
  var RAMP = [[0.16, 0.26, 0.72], [0.10, 0.62, 0.86], [0.30, 0.78, 0.46], [0.98, 0.83, 0.22], [0.96, 0.47, 0.15], [0.80, 0.12, 0.16]];
  function tint(out, i, t) {
    var x = Math.max(0, Math.min(1, t)) * (RAMP.length - 1), k = Math.min(Math.floor(x), RAMP.length - 2), f = x - k;
    var c = new T.Color().setRGB(RAMP[k][0] + (RAMP[k + 1][0] - RAMP[k][0]) * f, RAMP[k][1] + (RAMP[k + 1][1] - RAMP[k][1]) * f,
      RAMP[k][2] + (RAMP[k + 1][2] - RAMP[k][2]) * f, T.SRGBColorSpace);
    out[3 * i] = c.r; out[3 * i + 1] = c.g; out[3 * i + 2] = c.b;
  }
  function skin(sim) {
    var at = new Float32Array(bytes(sim.positions)), values = new Float32Array(bytes(sim.values));
    var g = new T.BufferGeometry(), colours = new Float32Array(at.length);
    for (var i = 0; i < values.length; i++) tint(colours, i, (values[i] - sim.low) / (sim.top - sim.low));
    g.setAttribute("position", new T.BufferAttribute(at.slice(), 3));
    g.setAttribute("color", new T.BufferAttribute(colours, 3));
    g.setIndex(new T.BufferAttribute(new Uint32Array(bytes(sim.indices)), 1));
    g.computeVertexNormals();
    var mesh = new T.Mesh(g, new T.MeshStandardMaterial({ vertexColors: true, roughness: 0.65, metalness: 0, side: T.DoubleSide, clippingPlanes: clip }));
    var moved = sim.moved && new Float32Array(bytes(sim.moved)), most = 0;
    for (var k = 0; moved && k < moved.length; k += 3) most = Math.max(most, Math.hypot(moved[k], moved[k + 1], moved[k + 2]));
    var scale = most > 0 ? Math.max(1, Number((0.12 * reach / most).toPrecision(1))) : 0;
    return { mesh: mesh, at: at, moved: moved, scale: scale };
  }
  function playSims() {
    if (working || !data) return;
    api("sims?design=" + encodeURIComponent(data.design)).then(function (got) {
      if (!got.ok || !got.sims.length || show_) return;
      pin(null); dropPicks(); select(-1); stop(); setDrawMode(false); setMeasuring(false);
      show_ = { sims: got.sims, n: -1, began: 0, was: Object.assign({}, values), skin: null };
      $("run").textContent = "Stop"; $("app").classList.add("showing"); ready();
      nextSim(); requestAnimationFrame(frame);
    });
  }
  /* Everything back as it was built, before the next one or at the end. */
  function unshow() {
    if (show_.skin) { scene.remove(show_.skin.mesh); show_.skin.mesh.geometry.dispose(); show_.skin.mesh.material.dispose(); show_.skin = null; }
    showKey([]);
    bodies.forEach(function (b) { b.group.visible = b.visible; b.dimmed = false; });
    paintAll();
    Object.keys(values).forEach(function (k) { values[k] = show_.was[k] || 0; });
    if (show_.air) { show_.air.dispose(); show_.air = null; }
    motions();
  }
  /* What the colours and shapes mean: [{label, colours: [css, ...]}]. */
  function showKey(rows) {
    var box = $("key");
    box.textContent = "";
    rows.forEach(function (r) {
      var item = el("div", "item"), swatch = el("span", "swatch");
      if (r.colours) swatch.style.background = r.colours.length > 1 ? "linear-gradient(90deg," + r.colours.join(",") + ")" : r.colours[0];
      else swatch.hidden = true;
      if (r.ends) {                     // a colour bar with its numbers, under its name
        item.className = "item bar";
        var row = el("div", "scale");
        row.append(el("span", "", r.ends[0]), swatch, el("span", "", r.ends[1]));
        item.append(el("span", "", r.label), row);
      } else item.append(swatch, el("span", "", r.label));
      box.append(item);
    });
    box.hidden = !rows.length;
  }
  var RAMP_CSS = RAMP.map(function (c) { return "rgb(" + c.map(function (v) { return Math.round(v * 255); }).join(",") + ")"; });
  /* A player from `sim_<kind>.js`: `intuitionSims[kind](sim, c)` adds what it
     draws to `c.scene` and returns {words, frame(p, seconds), dispose(),
     solid: the bodies to leave solid (none: all), hide: those it draws instead of,
     seconds: how long it plays, keys: for `key`, view: {az, el, scale} to see it from}. `c.dark`: the page is in its dark theme. */
  function dark() {                  // the computer's theme, or the host's
    var theme = document.documentElement.dataset.theme;
    return theme ? theme === "dark" : window.matchMedia("(prefers-color-scheme: dark)").matches;
  }
  function air(sim) {
    var make = (window.intuitionSims || {})[sim.kind];
    return make && make(sim, { T: T, scene: scene, reach: reach, bodies: bodies, byName: byName, clip: clip,
                               bytes: bytes, tint: tint, fmt: fmt, dark: dark(), follow: follow_, chase: chase, readout: readout, draw: draw });
  }
  /* The bodies a simulation is about: the ones stress or heat was solved on,
     else the ones it moves. The rest are faded while it plays. */
  function tested(sim) {
    if (sim.kind === "stress" || sim.kind === "heat") return sim.names;
    var away = function (m) {                  // m: 16 numbers, not where it was built
      return m.some(function (v, i) { return Math.abs(v - (i % 5 ? 0 : 1)) > (i % 4 === 3 || (i > 11 && i < 15) ? 0.1 : 0.002); });
    };
    return bodies.filter(function (b) {
      if (sim.kind === "motion") return (sim.moves[b.data.name] || []).some(away);
      return b.data.part && sim.sequences.some(function (q) {
        return [0, 0.3, 0.7, 1].some(function (f) {
          var at = {};
          q.joints.forEach(function (j) { at[j] = q.range[j][0] + (q.range[j][1] - q.range[j][0]) * f; });
          return away(placed(b.data.part, linked(at), {}).elements);
        });
      });
    }).map(function (b) { return b.data.name; });
  }
  function nextSim() {
    unshow();
    show_.n = (show_.n + 1) % show_.sims.length; show_.began = performance.now();
    var sim = show_.sims[show_.n], words = "";
    if (sim.kind === "stress" || sim.kind === "heat") {
      show_.skin = skin(sim); scene.add(show_.skin.mesh);
      sim.names.forEach(function (n) { if (bodies[byName[n]]) bodies[byName[n]].group.visible = false; });
      var stress = sim.kind === "stress";
      words = stress ? "Stress under load: peak " + fmt(sim.peak, 1) + " MPa" : "Temperature: up to " + fmt(sim.top, 1) + " °C";
      showKey([{ colours: RAMP_CSS, label: stress ? "low stress to high stress" : fmt(sim.low, 1) + " °C (blue) to " + fmt(sim.top, 1) + " °C (red)" }]
        .concat(show_.skin.scale > 1 ? [{ label: "Bending drawn " + show_.skin.scale + "× larger than real" }] : []));
    } else if (sim.kind === "motion" || sim.kind === "sweep") words = sim.kind === "motion" ? "Motion" : "Joints through their range";
    else {
      show_.air = air(sim);
      words = show_.air ? show_.air.words : sim.kind;
      if (show_.air) showKey(show_.air.keys || []);
      if (show_.air) (show_.air.hide || []).forEach(function (n) { if (bodies[byName[n]]) bodies[byName[n]].group.visible = false; });
    }
    var on = show_.air ? show_.air.solid || [] : tested(sim);
    if (on.length) bodies.forEach(function (b) { b.dimmed = on.indexOf(b.data.name) < 0; });
    paintAll();
    hits("wait", words);
  }
  function frame(now) {
    if (!show_) return;
    var sim = show_.sims[show_.n], t = Math.max(0, (now - show_.began) / 1000);
    var length = sim.kind === "motion" ? Math.max(SHOW_S / 2, sim.seconds) : (show_.air && show_.air.seconds) || SHOW_S;
    var p = Math.min(1, t / length);
    var swing = (1 - Math.cos(p * 4 * Math.PI)) / 2;            // there and back, twice
    if (show_.air) show_.air.frame(p, t);
    else if (show_.skin && show_.skin.moved) {
      var s = show_.skin, to = s.mesh.geometry.attributes.position;
      for (var i = 0; i < s.at.length; i++) to.array[i] = s.at[i] + s.moved[i] * s.scale * swing;
      to.needsUpdate = true; s.mesh.geometry.computeVertexNormals();
    } else if (sim.kind === "motion") {
      Object.keys(sim.moves).forEach(function (name) {
        var b = bodies[byName[name]], list = sim.moves[name];
        if (!b) return;
        var m = list[Math.min(list.length - 1, Math.floor(p * list.length))];
        b.group.matrix.set.apply(b.group.matrix, m); b.group.matrixWorldNeedsUpdate = true;
      });
    } else if (sim.kind === "sweep") {
      var q = sim.sequences[Math.min(sim.sequences.length - 1, Math.floor(p * sim.sequences.length))];
      var u = p === 1 ? 1 : (p * sim.sequences.length) % 1, wave = (1 - Math.cos(u * 2 * Math.PI)) / 2;
      Object.keys(values).forEach(function (k) { values[k] = 0; });
      q.joints.forEach(function (j) { var r = q.range[j]; values[j] = r[0] + (r[1] - r[0]) * wave; });
      var all_ = linked(values);
      Object.keys(all_).forEach(function (k) { values[k] = all_[k]; });
      motions();
    }
    draw();
    if (p >= 1) nextSim();
    requestAnimationFrame(frame);
  }
  function stopShow() {
    if (!show_) return;
    unshow(); show_ = null;
    $("run").textContent = "Run"; $("app").classList.remove("showing"); hits("wait", ""); ready(); askPose(); draw();
  }

  // ── joints ───────────────────────────────────────────────────────────────
  // The kernel's own rules (`assembly.linked_values`, `pose_state`), so a part
  // moves under the finger; the kernel's answer then says what runs into what.
  var values = {}, playing = null;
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
  function along(j, v) {                     // what the joint alone does at v
    var m = new T.Matrix4();
    if (!v || !j.axis || j.motion === "rigid") return m;
    var a = new T.Vector3().fromArray(j.axis).normalize(), o = new T.Vector3().fromArray(j.origin_mm);
    if (j.motion === "slider") return m.makeTranslation(a.x * v, a.y * v, a.z * v);
    return m.makeTranslation(o.x, o.y, o.z).multiply(new T.Matrix4().makeRotationAxis(a, v * Math.PI / 180))
      .multiply(new T.Matrix4().makeTranslation(-o.x, -o.y, -o.z));
  }
  function carrier(part) { return data.joints.find(function (k) { return k.moving === part && !k.suppressed && !k.loop; }); }
  function placed(part, at, made, trail) {   // where a part is with its joints at `at`
    made = made || {}; trail = trail || [];
    if (made[part]) return made[part];
    var m = new T.Matrix4(), j = trail.indexOf(part) >= 0 ? null : carrier(part);
    if (trail.indexOf(part) >= 0) return m;
    if (j) m.copy(placed(j.fixed, at, made, trail.concat(part))).multiply(along(j, at[j.name] || 0));
    return (made[part] = m);
  }
  function motions() {
    var made = {};
    putAway();
    bodies.forEach(function (b) {
      if (b.data.part) b.group.matrix.copy(placed(b.data.part, values, made)); else b.group.matrix.identity();
      b.group.matrixWorldNeedsUpdate = true;
    });
    draw();
  }
  function set(name, v, ask) {
    var t = train(name);
    Object.keys(t).forEach(function (k) { values[k] = t[k] * v; });
    if (picks.length) clearMarks();
    motions(); card();
    if (ask !== false) askPose();
  }
  function stop() { playing = null; card(); }
  function play(j) {
    if (playing && playing.name === j.name) { stop(); return; }
    var r = range(j), full = !isFinite(j.min === null ? NaN : j.min) && j.motion !== "slider" && r[1] - r[0] >= 360;
    playing = { name: j.name, lo: r[0], hi: r[1], at: null, way: 1, full: full, rate: j.motion === "slider" ? (r[1] - r[0]) / 4 : 60 };
    card();
  }
  function step(now) {
    var p = playing;
    if (!p) return;
    var dt = p.at === null ? 0 : Math.min(now - p.at, 60) / 1000, v = (values[p.name] || 0) + p.way * p.rate * dt;
    p.at = now;
    if (!p.full) {                           // one with no limit just keeps turning
      if (v >= p.hi) { v = p.hi; p.way = -1; }
      if (v <= p.lo && p.way < 0) { v = p.lo; p.way = 1; }
    }
    set(p.name, v);
  }

  // ── the joints, moved on the parts themselves ────────────────────────────
  // Each moving part carries a small handle; the part itself can be dragged too.
  var handles = {}, hovered = null, pinned = null, dragged = null;
  function joint(name) { return data && data.joints.find(function (j) { return j.name === name; }); }
  function mover(part) {                     // the joint that moves a part, or what carries it
    var list = movable(), seen = {}, j = part && carrier(part);
    while (j && !seen[j.name]) {
      if (list.indexOf(j) >= 0) return j;
      seen[j.name] = 1; j = carrier(j.fixed);
    }
    return null;
  }
  /* Where the handle sits: the moving part's point farthest from the axis it
   * turns about (nearest its middle along the axis), or its far end on a slide. */
  function anchor(j) {
    var a = new T.Vector3().fromArray(j.axis).normalize(), o = new T.Vector3().fromArray(j.origin_mm), pts = [], p = new T.Vector3();
    bodies.forEach(function (b) {
      if (b.data.part !== j.moving) return;
      var v = b.front.geometry.attributes.position, skip = Math.max(1, Math.floor(v.count / 4000));
      for (var i = 0; i < v.count; i += skip) {
        p.fromBufferAttribute(v, i);
        var up = p.clone().sub(o).dot(a);
        pts.push({ p: p.clone(), up: up, out: p.clone().sub(o).addScaledVector(a, -up).length() });
      }
    });
    if (!pts.length) return null;
    var lo = Infinity, hi = -Infinity, out = 0;
    pts.forEach(function (q) { lo = Math.min(lo, q.up); hi = Math.max(hi, q.up); out = Math.max(out, q.out); });
    if (j.motion === "slider") {
      var ends = pts.filter(function (q) { return q.up > hi - (hi - lo) * 0.01 - 1e-6; }), mid = new T.Vector3();
      ends.forEach(function (q) { mid.add(q.p); });
      return mid.divideScalar(ends.length);
    }
    // the top of the rim rather than its underside, so it is seen from above
    var rim = pts.filter(function (q) { return q.out >= out * 0.985 - 1e-6; });
    rim.sort(function (m, n) { return n.p.z - m.p.z || n.out - m.out; });
    return rim[0].p;
  }
  function screen(p) {
    var q = p.clone().project(camera);
    return [(q.x + 1) / 2 * view.clientWidth, (1 - q.y) / 2 * view.clientHeight];
  }
  /* How far the joint must go for a point of a part to come under (x, y): a few
   * steps along the way that point moves on the screen. Any axis, any view. */
  function pull(g, x, y) {
    var r = canvas.getBoundingClientRect(), j = g.joint, lim = limits(j), v = values[j.name] || 0, h = j.motion === "slider" ? reach * 1e-3 : 0.5;
    var most = j.motion === "slider" ? reach : 40;
    x -= r.left + g.dx; y -= r.top + g.dy;
    function at(u) { var all_ = Object.assign({}, values); train_(j.name, u, all_); return screen(g.point.clone().applyMatrix4(placed(g.part, all_))); }
    for (var i = 0; i < 6; i++) {
      var a = at(v), b = at(v + h), sx = (b[0] - a[0]) / h, sy = (b[1] - a[1]) / h, s2 = sx * sx + sy * sy;
      if (s2 < 1e-6) break;
      var by = ((x - a[0]) * sx + (y - a[1]) * sy) / (s2 + g.least);
      v = Math.max(lim[0], Math.min(lim[1], v + Math.max(-most, Math.min(most, by))));
      if (Math.abs(by) < h * 0.02) break;
    }
    set(j.name, v);
  }
  function train_(name, v, into) { var t = train(name); Object.keys(t).forEach(function (k) { into[k] = t[k] * v; }); }
  function limits(j) {                       // as `range`, but a joint with no limit turns on for ever
    var r = range(j), t = train(j.name);
    var lo = false, hi = false;
    data.joints.forEach(function (k) {
      var f = t[k.name];
      if (!f) return;
      if (typeof k.min === "number") { if (f > 0) lo = true; else hi = true; }
      if (typeof k.max === "number") { if (f > 0) hi = true; else lo = true; }
    });
    return [lo ? r[0] : -Infinity, hi ? r[1] : Infinity];
  }
  function holding(j, part, point, dx, dy) {
    stop(); dragged = j.name; over(j.name); canvas.style.cursor = "grabbing"; document.documentElement.dataset.drag = "1";
    // a point next to the axis hardly moves on the screen: damped, it never spins wildly
    return { joint: j, part: part, point: point, dx: dx || 0, dy: dy || 0, least: j.motion === "slider" ? 0 : 0.02 };
  }
  function grab(hit) {
    var b = bodies[hit.object.userData.index], j = b && mover(b.data.part);
    if (!j) return null;
    return holding(j, b.data.part, hit.point.clone().applyMatrix4(b.group.matrix.clone().invert()));
  }
  function letGo() {
    dragged = null; canvas.style.cursor = ""; delete document.documentElement.dataset.drag; follow(); askPose();
    if (chosen.length || drawing || pins.some(function (p) { return !p.sent; })) changedMarks();
  }

  var looked = 0, cost = 0, next_ = null;
  function hover(e) {                        // which part the pointer is on, at most once a frame
    var first = !next_;
    next_ = { clientX: e.clientX, clientY: e.clientY };
    if (!first) return;
    requestAnimationFrame(function () {
      var at = next_, began = performance.now();
      next_ = null;
      if (held || stroke || drawMode || measuring || !data || !Object.keys(handles).length || began - looked < cost * 8) return;
      var h = under(at), j = h && mover(bodies[h.object.userData.index].data.part);
      looked = performance.now(); cost = looked - began;
      canvas.style.cursor = j ? "grab" : "";
      over(j ? j.name : null);
    });
  }
  function over(name) { if (name === hovered) return; hovered = name; follow(); card(); }
  function pin(name) { if (pinned === name) return; pinned = name; follow(); card(); }

  function clearJoints() {
    Object.keys(handles).forEach(function (k) { handles[k].grip.remove(); });
    handles = {}; hovered = pinned = dragged = playing = null;
    hits("", ""); card();
  }
  function listJoints() {
    var box = $("handles");
    clearJoints();
    movable().forEach(function (j) {
      var p = anchor(j);
      if (!p) return;
      var grip = el("button", "grip"), r = range(j), g = null, sx = 0, sy = 0;
      grip.append(icon(""));
      grip.setAttribute("role", "slider"); grip.setAttribute("aria-label", j.name);
      grip.setAttribute("aria-valuemin", fmt(r[0], 1)); grip.setAttribute("aria-valuemax", fmt(r[1], 1));
      grip.onpointerenter = function () { if (!held && !dragged) over(j.name); };
      grip.onpointerleave = function () { if (!g) over(null); };
      grip.onfocus = function () { if (grip.matches(":focus-visible")) pin(j.name); };
      grip.onpointerdown = function (e) {
        if (e.button !== 0) return;
        e.preventDefault(); grip.setPointerCapture(e.pointerId);
        var b = canvas.getBoundingClientRect(), at = screen(p.clone().applyMatrix4(placed(j.moving, values)));
        sx = e.clientX; sy = e.clientY;
        g = holding(j, j.moving, p.clone(), e.clientX - b.left - at[0], e.clientY - b.top - at[1]);
        g.moved = false;
      };
      grip.onpointermove = function (e) {
        if (!g) return;
        if (!g.moved && Math.hypot(e.clientX - sx, e.clientY - sy) <= 3) return;
        g.moved = true; pull(g, e.clientX, e.clientY);
      };
      grip.onpointerup = grip.onpointercancel = function () {
        if (!g) return;
        var moved = g.moved;
        g = null; letGo();
        if (!moved) pin(pinned === j.name ? null : j.name);
      };
      grip.onkeydown = function (e) {
        var way = { ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1 }[e.key], lim = limits(j);
        if (way) { e.preventDefault(); stop(); set(j.name, Math.max(lim[0], Math.min(lim[1], (values[j.name] || 0) + way * (e.shiftKey ? 10 : 1)))); }
        else if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pin(pinned === j.name ? null : j.name); if (pinned) $("jointAt").focus(); }
      };
      handles[j.name] = { joint: j, point: p, grip: grip };
      box.append(grip);
    });
    card();
  }
  /* The arrow on a handle, as the point under it moves on the screen: straight
   * for a slide; for a turn, bent round the axis as its real path is seen from
   * here, and never so flat that it reads as a slide. (a, b: the path's points
   * on either side of m.) */
  function arrow(grip, turns, a, m, b, ahead) {
    var dx = b[0] - a[0], dy = b[1] - a[1], chord = Math.hypot(dx, dy), bend = 0;
    if (chord < 6) { dx = ahead[0] - m[0]; dy = ahead[1] - m[1]; }     // seen along its path
    var long = Math.hypot(dx, dy) || 1;
    if (turns) {
      bend = (((a[0] + b[0]) / 2 - m[0]) * -dy + ((a[1] + b[1]) / 2 - m[1]) * dx) / long / Math.max(chord, 6);
      bend = (bend < 0 ? -1 : 1) * Math.max(0.3, Math.min(0.45, Math.abs(bend)));
    }
    var X = 5.6, h = bend * 2 * X, lean = Math.atan2(2 * h, X), d = "";
    function at(x, y) { return (8 + x).toFixed(2) + " " + (8 + y - h / 2).toFixed(2); }
    d = "M" + at(-X, h) + "Q" + at(0, -h) + " " + at(X, h);
    [-1, 1].forEach(function (end) {                                  // a head on each end, along the path there
      var back = end > 0 ? Math.PI + lean : -lean;
      d += "M" + at(end * X + 2.9 * Math.cos(back + 0.75), h + 2.9 * Math.sin(back + 0.75)) + "L" + at(end * X, h)
        + "L" + at(end * X + 2.9 * Math.cos(back - 0.75), h + 2.9 * Math.sin(back - 0.75));
    });
    grip.firstChild.firstChild.setAttribute("d", d);
    grip.firstChild.style.transform = "rotate(" + (Math.atan2(dy, dx) * 180 / Math.PI).toFixed(1) + "deg)";
  }
  /* Puts the handles, and the path of the joint in hand, over the parts as they
   * are now drawn. */
  function follow() {
    var name = dragged || hovered || pinned || (playing && playing.name), made = {}, path = "";
    Object.keys(handles).forEach(function (k) {
      var h = handles[k], j = h.joint, m = placed(j.moving, values, made), at = screen(h.point.clone().applyMatrix4(m));
      var turns = j.motion !== "slider", base = placed(j.fixed, values, made);
      function near(by) { return screen(h.point.clone().applyMatrix4(along(j, (values[k] || 0) + by)).applyMatrix4(base)); }
      h.at = at;
      h.grip.hidden = !bodies.some(function (b) { return b.visible && b.data.part === j.moving; });
      h.grip.style.transform = "translate(" + at[0].toFixed(1) + "px," + at[1].toFixed(1) + "px)";
      arrow(h.grip, turns, near(turns ? -50 : -reach * 0.2), at, near(turns ? 50 : reach * 0.2), near(turns ? 2 : reach * 0.01));
      h.grip.classList.toggle("on", k === name);
      h.grip.setAttribute("aria-valuenow", fmt(values[k] || 0, 1));
      h.grip.setAttribute("aria-valuetext", fmt(values[k] || 0, 1) + (j.motion === "slider" ? " mm" : " degrees"));
    });
    var on = handles[name];
    if (on && !on.grip.hidden) {
      var under_ = placed(on.joint.fixed, values, made), r = range(on.joint), bits = [];
      for (var i = 0; i <= 72; i++) {
        var q = screen(on.point.clone().applyMatrix4(along(on.joint, r[0] + (r[1] - r[0]) * i / 72)).applyMatrix4(under_));
        bits.push(q[0].toFixed(1) + " " + q[1].toFixed(1));
      }
      path = "M" + bits.join("L");
    }
    $("path").setAttribute("d", path);
    var c = $("joint");
    if (!c.hidden && on) {
      var w = c.offsetWidth, x = on.at[0] + 18, y = on.at[1] - c.offsetHeight / 2;
      if (x + w > view.clientWidth - 8) x = on.at[0] - 18 - w;
      c.style.transform = "translate(" + Math.round(Math.max(8, x)) + "px," + Math.round(Math.max(44, Math.min(view.clientHeight - c.offsetHeight - 8, y))) + "px)";
    }
  }
  /* The joint in hand: its name and where it is; pinned by a click on its
   * handle, the value can be typed and the joint played. */
  var cardOf = null;
  function card() {
    var name = dragged || hovered || pinned || (playing && playing.name), h = data && handles[name];
    show("joint", !!h);
    cardOf = h ? h.joint : null;
    if (h) {
      var j = h.joint, runs = !!playing && playing.name === j.name, num = $("jointAt");
      $("joint").classList.toggle("pinned", pinned === j.name || runs);
      $("jointName").textContent = j.name;
      if (document.activeElement !== num) num.value = fmt(values[j.name] || 0, 1);
      num.setAttribute("aria-label", j.name + (j.motion === "slider" ? ", mm" : ", degrees"));
      $("jointUnit").textContent = j.motion === "slider" ? "mm" : "°";
      $("jointPlay").replaceChildren(icon(runs ? PAUSE : PLAY));
      $("jointPlay").setAttribute("aria-label", (runs ? "Pause " : "Play ") + j.name);
    }
    show("reset", !!data && Object.keys(values).some(function (k) { return Math.abs(values[k]) > 1e-6; }));
    follow();
  }
  $("jointAt").onchange = function () {
    var v = Number(this.value), j = cardOf;
    if (!j || !isFinite(v)) return;
    var lim = limits(j);
    stop(); v = Math.max(lim[0], Math.min(lim[1], v)); this.value = fmt(v, 1); set(j.name, v);
  };
  $("jointPlay").onclick = function () { if (cardOf) { pin(cardOf.name); play(cardOf); } };
  $("reset").onclick = function () { stop(); movable().forEach(function (j) { set(j.name, 0, false); }); askPose(); };

  // ── what runs into what: asked of the kernel, the latest pose only ───────
  var asking = false, again = false, slow = false, epoch = 0;
  function hits(kind, text) { $("hits").className = kind; $("hits").textContent = text; show("hits", !!text); }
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
      + (chosen.length ? " (" + chosen.map(said).join("; ") + "; call `marks` for selectors)" : "")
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
    else hits("clear", Object.keys(values).some(function (k) { return values[k]; }) ? "Nothing runs into anything here." : "");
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

  var working = false, sims = [];
  var code = {};                             // {design: whether its file holds any code}
  function ready() {
    var d = $("design").value, none = !d || code[d] === false;
    $("run").disabled = !show_ && (working || !sims.length);
    $("run").title = sims.length ? "Play what was simulated" : "Nothing has been simulated on this design yet";
    $("design").disabled = working || !d;
    return !none;
  }
  function busy(on) { working = on; ready(); }
  function bare() { if (!data) say($("design").value.replace(/\.py$/, "") + " has no code yet."); }
  function take(next, home) {
    stopDrive();
    var keep = data && data.design === next.design ? values : {}, sameView = data && data.design === next.design && !home;
    stopShow();
    // pins stay where they were put; a rebuild renumbers faces, so picks and lines go
    var same = data && data.design === next.design;
    if (writing) writing.done(false);
    dropDrawing();
    data = next; epoch++;
    values = {};
    data.joints.forEach(function (j) { values[j.name] = 0; });
    build(); listJoints();
    if (!same) {
      pins.forEach(function (p) { if (p.badge) p.badge.remove(); });
      pins = ((next.marks || {}).comments || []).map(function (c) { return Object.assign({}, c); });
    }
    listPins();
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
    if (working) return Promise.resolve();
    if (!ready()) { bare(); return Promise.resolve(); }
    busy(true);
    if (!data) say("Building " + $("design").value + "…");
    return api("run", { design: $("design").value }).then(function (got) {
      busy(false); if (!gone) say("");
      if (!got.ok) { if (!gone) failed(got.text); return; }
      take(got.data);
      results();
    });
  }
  function failed(text) {
    var box = panel("failed"), kept = data && data.design === $("design").value;
    box.append(el("p", "st fail", "It did not build." + (kept ? " The last version that did is still shown." : "")), el("pre", "", text));
  }
  function panel(kind) {
    var box = $("results"), x = el("button", "quiet close", "Close");
    box.textContent = ""; box.dataset.kind = kind; box.hidden = false;
    x.onclick = results;
    box.append(x);
    return box;
  }
  function results() { $("results").hidden = true; $("results").dataset.kind = ""; }

  // The file is followed: when it changes, by the agent or by hand, it is built
  // and shown.
  var onScreen = true;
  if (inChat && window.IntersectionObserver) new IntersectionObserver(function (seen) { onScreen = seen[seen.length - 1].isIntersecting; }).observe(view);
  function watch() {
    if (document.hidden || !onScreen || working || (driving && !driving.over) || !$("design").value) return;
    var design = $("design").value;
    api("status?design=" + encodeURIComponent(design)).then(function (got) {
      if (gone || working || design !== $("design").value) return;
      code[design] = got.ok && got.code;       // a file that was emptied or deleted has none
      sims = (got.ok && got.sims) || [];
      if (!driving) offerWorlds((got.ok && got.worlds) || []);
      if (!ready()) { if (!show_) bare(); return; }
      if (sentStamp && got.marks_read === sentStamp) wasRead();
      if (got.changed) run(true);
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
  $("run").onclick = function () { if (show_) stopShow(); else playSims(); };
  $("save").onclick = function () {
    api("save", { design: data ? data.design : "" }).then(function (got) { tell(got.ok ? "Saved" : "Not saved", got.ok ? got.path : got.text); });
  };
  $("design").onchange = function () {
    stopDrive(); offerWorlds([]); stopShow(); sims = []; results(); stop();
    if (writing) writing.done(false);
    dropPicks(); dropDrawing(); sentStamp = "";
    pins.forEach(function (p) { if (p.badge) p.badge.remove(); }); pins = [];
    data = null; epoch++; bodies = []; byName = {}; empty(world); empty(overlaps); clearMarks(); select(-1);
    clearJoints(); $("bodies").textContent = "";
    run();
  };
  window.addEventListener("keydown", function (e) {
    if (/INPUT|SELECT/.test((e.target && e.target.tagName) || "")) return;
    if ((e.metaKey || e.ctrlKey) && (e.key === "z" || e.key === "Z") && drawing) { e.preventDefault(); undoStroke(); return; }
    if (e.metaKey || e.ctrlKey) return;
    if (e.key === "Escape") { if (show_) stopShow(); else if (drawMode) setDrawMode(false); else if (measuring) setMeasuring(false); else if (!$("menu").hidden) menu(false); else { pin(null); dropPicks(); select(-1); changedMarks(); } }
    else if (e.key === "f" || e.key === "F") fit("home");
  });

  // ── trying it: the person in one of the project's worlds ─────────────────
  // The server runs the engine; here the inputs are read and its frames drawn a
  // moment late, so that they can be drawn between.
  var worlds = [], driving = null, LATE = 0.05;
  function offerWorlds(list) {
    if (String(list) !== String(worlds)) {
      worlds = list; $("worldPick").textContent = "";
      worlds.forEach(function (w) { var o = el("option", "", w.replace(/^worlds\//, "").replace(/\.py$/, "")); o.value = w; $("worldPick").append(o); });
    }
    show("try", live && (worlds.length > 0 || !!driving)); show("worldPick", live && worlds.length > 1);
    $("worldPick").disabled = !!driving; $("try").disabled = !driving && (working || !data);
  }
  function readout(rows, checks) {
    if (!rows) { if (!driving) show("drive", false); return; }
    show("drive", true); show("driveInputs", !!driving); show("again", !!driving);
    var list = $("driveReads"), names = Object.keys(rows);
    if (list.dataset.names !== names.join("|")) {
      list.dataset.names = names.join("|"); list.textContent = "";
      names.forEach(function (n) { list.append(el("dt", "", n), el("dd", "", "")); });
    }
    names.forEach(function (n, i) {
      var v = rows[n], text = typeof v === "number" ? fmt(v, 2) : v === null || v === undefined ? "" : Array.isArray(v) ? v.join(" ") : String(v);
      if (list.children[2 * i + 1].textContent !== text) list.children[2 * i + 1].textContent = text;
    });
    if (checks) verdicts("", checks);
  }
  function verdicts(words, checks) {
    var box = $("driveSays"), key = JSON.stringify([words, checks]);
    if (box.dataset.key === key) return;
    box.dataset.key = key; box.textContent = words;
    (checks || []).forEach(function (c) {
      box.append(el("p", c.verdict === "PASS" ? "pass" : c.verdict === "FAIL" ? "fail" : "", c.verdict + " " + c.name + (c.says ? ": " + c.says : "")));
    });
  }
  function held_(k) { return k.length === 1 ? k.toLowerCase() : k; }
  function padOf(name) {                     // "-axis1", "axis2", "button7" of the first game controller
    var m = /^(-?)(axis|button)(\d+)$/.exec(name || ""), pads = navigator.getGamepads ? navigator.getGamepads() : [];
    var pad = Array.prototype.find.call(pads || [], function (p) { return p; });
    if (!m || !pad) return 0;
    var v = m[2] === "axis" ? pad.axes[+m[3]] || 0 : (pad.buttons[+m[3]] || {}).value || 0;
    return Math.abs(v) < 0.08 ? 0 : m[1] ? -v : v;
  }
  function inputsNow() {
    var out = {};
    driving.inputs.forEach(function (i) {
      var s = i.spec, v = i.slid, keys = Object.keys(s.keys || {}).filter(function (k) { return driving.keys[held_(k)]; }), p = padOf(s.pad);
      if (keys.length) v = keys.reduce(function (sum, k) { return sum + s.keys[k]; }, 0);
      else if (p) v = s.rest + (p > 0 ? p * (s.high - s.rest) : p * (s.rest - s.low));
      v = Math.max(s.low, Math.min(s.high, v));
      if (!i.sliding && i.bar.value !== String(v)) i.bar.value = v;
      out[s.name] = v;
    });
    return out;
  }
  var KEYS = { ArrowUp: "↑", ArrowDown: "↓", ArrowLeft: "←", ArrowRight: "→", " ": "Space" };
  function listInputs(specs) {
    var box = $("driveInputs"); box.textContent = "";
    driving.inputs = specs.map(function (s) {
      var i = { spec: s, slid: s.rest, sliding: false, bar: el("input") }, row = el("label", "", s.name + (s.unit ? " (" + s.unit + ")" : ""));
      var springs = s.pad || Object.keys(s.keys || {}).length;      // let go, it goes back; one with neither stays
      i.bar.type = "range"; i.bar.min = s.low; i.bar.max = s.high; i.bar.step = "any"; i.bar.value = s.rest;
      i.bar.oninput = function () { i.sliding = true; i.slid = Number(i.bar.value); };
      i.bar.onchange = i.bar.onpointerup = function () { i.sliding = false; if (springs) i.slid = s.rest; i.bar.blur(); };
      row.prepend(el("span", "keys", Object.keys(s.keys || {}).map(function (k) { return KEYS[k] || k.toUpperCase(); }).join(" ")));
      row.append(i.bar); box.append(row);
      return i;
    });
  }
  function startDrive() {
    if (working || !data || driving) return;
    stopShow(); results(); pin(null); dropPicks(); select(-1); stop(); setDrawMode(false); setMeasuring(false); menu(false);
    var mine = driving = { world: $("worldPick").value || worlds[0], keys: {}, inputs: [], frames: [], n: 0, scene: null, t: null, over: false,
                           was: Object.assign({}, values) };
    $("try").textContent = "Stop"; $("app").classList.add("showing", "driving"); show("run", false); offerWorlds(worlds);
    collisions({ ok: true, collisions: [], untested: [] });
    $("driveReads").textContent = ""; $("driveReads").dataset.names = ""; $("driveInputs").textContent = "";
    show("drive", true); verdicts("Getting the world ready…"); canvas.focus({ preventScroll: true });
    api("drive", { design: data.design, do: "start", world: mine.world }).then(function (got) {
      if (driving !== mine) return;
      if (!got.ok) { ended({ error: got.text }); return; }
      ask(mine);
    });
  }
  function ask(mine) {
    if (driving !== mine || mine.over) return;
    api("drive", { design: data.design, do: "go", inputs: inputsNow(), after: mine.n, told: !!mine.scene }).then(function (got) {
      if (driving !== mine || mine.over) return;
      if (!got.ok) { ended({ error: got.text }); return; }
      if (got.told && !mine.scene) {
        follow_(true, !!got.told.sky);
        mine.scene = window.intuitionWorld(got.told, { T: T, scene: scene, bodies: bodies, byName: byName, dark: dark(), reach: reach, draw: draw });
        show("driveInputs", true); show("again", true); verdicts(""); listInputs(got.told.inputs);
      }
      if (got.frame && got.frame.pictures) window.intuitionEyes(got.frame.pictures);
      if (got.frame && got.frame.colours && mine.scene) mine.scene.look(got.frame.colours);
      if (got.frame) { mine.n = got.n; mine.frames.push(got.frame); if (mine.frames.length > 90) mine.frames.shift(); }
      if (got.done) { ended(got.done); return; }
      setTimeout(function () { ask(mine); }, got.frame ? 0 : 20);
    });
  }
  function drawDrive(now) {
    var d = driving, f = d && d.frames;
    if (!d || !d.scene || !f.length) return;
    var newest = f[f.length - 1].t, pace = f[f.length - 1].speed || 1;
    d.t = d.t === null ? newest - LATE : d.t + Math.min(now - d.at, 100) / 1000 * Math.min(1, pace);
    d.at = now;
    d.t += (newest - LATE - d.t) * 0.05;       // drawn a little behind the newest, smoothly
    while (f.length > 2 && f[1].t <= d.t) f.shift();
    var a = f[0], b = f[1] || a, u = b === a ? 0 : Math.max(0, Math.min(1, (d.t - a.t) / (b.t - a.t)));
    chase(d.scene.pose(a, b, u));
    if (d.over) return;
    var rows = { "time (s)": b.t };
    Object.keys(b.logs).forEach(function (k) { rows[k] = b.logs[k]; });
    readout(rows);
    if (pace < 0.9) verdicts("Running at " + fmt(pace, 2) + "× real time: this computer cannot keep up");
  }
  function ended(done) {                       // what it came to, until the person starts again or stops
    driving.over = true;
    var words = done.error ? "It stopped: " + done.error + (done.where && done.where.line ? " (line " + done.where.line + ")" : "")
      : (done.ended ? done.ended.why : "Ended") + ".";
    verdicts(words, done.checks);
    $("driveInputs").textContent = ""; $("driveInputs").append(el("span", "sub", done.kept ? "Your agent can run this drive again." : ""));
    show("again", true);
  }
  function stopDrive() {
    var was = driving;
    if (!was) return Promise.resolve();
    driving = null;
    if (was.scene) was.scene.dispose();
    window.intuitionEyes(null);
    follow_(false); show("drive", false); show("run", true); verdicts("");
    $("try").textContent = "Try it"; $("app").classList.remove("showing", "driving"); offerWorlds(worlds);
    motions(); askPose(); ready();
    return was.over ? Promise.resolve() : api("drive", { do: "stop" });
  }
  $("try").onclick = function () { if (!driving) startDrive(); else if (driving.over || !driving.scene) stopDrive(); else api("drive", { do: "stop" }); };
  $("again").onclick = function () { stopDrive().then(startDrive); };
  $("driveView").onclick = function () {
    riding = !riding; this.textContent = riding ? "Hold the view" : "Turn with it"; this.setAttribute("aria-pressed", String(!riding));
    canvas.focus({ preventScroll: true });
  };
  window.addEventListener("keydown", function (e) {
    if (!driving || e.metaKey || e.ctrlKey || e.altKey) return;
    if (e.key === "Escape") { stopDrive(); e.preventDefault(); return; }
    if (!driving.inputs.some(function (i) { return Object.keys(i.spec.keys || {}).some(function (k) { return held_(k) === held_(e.key); }); })) return;
    e.preventDefault(); e.stopImmediatePropagation(); driving.keys[held_(e.key)] = true;
  }, true);
  window.addEventListener("keyup", function (e) { if (driving) delete driving.keys[held_(e.key)]; }, true);
  window.addEventListener("blur", function () { if (driving) driving.keys = {}; });

  (function loop(now) {
    requestAnimationFrame(loop);
    if (driving) drawDrive(now);
    if (data) step(now);
    if (!wanted) return;
    wanted = false;
    renderer.render(scene, lens || camera);
    if (data && !lens) { follow(); tags(); }
  })(performance.now());

  paper(); resize();
  function start(first) {
    show("name", false);
    return api("designs?design=" + encodeURIComponent(first)).then(function (got) {
      if (!got.ok && !got.designs) return;
      if (!got.designs.length) {
        say("There are no designs in " + got.project + " yet."); ready();
        setTimeout(function () { start(first); }, 4000);
        return;
      }
      say("");
      got.designs.forEach(function (d) { code[d] = (got.empty || []).indexOf(d) < 0; });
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
    handle: function (name) { return handles[name] ? handles[name].at.slice() : null; },
    selected: function () { return selected < 0 ? null : bodies[selected].data.name; }, idle: function () { return !asking && !working; },
    picks: function () { return chosen.map(function (c) { return { body: bodies[c.b].data.name, kind: c.kind, index: c.index, says: said(c) }; }); },
    pins: function () { return pins.map(function (p) { return { text: p.text, sent: p.sent }; }); },
    drawing: function () { return drawing; }, sent: function () { return sentStamp; },
    driving: function () { return driving && { scene: !!driving.scene, frames: driving.n, t: driving.t, over: driving.over, world: driving.world }; },
    where: function (name, at) { return onScreen_(name, at); }
  };
})();
