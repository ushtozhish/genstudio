// «Камера»: 3D-сцена (three.js r187, локально из vendor/) — объект в центре, камера вокруг него.
// Два вида: «редактор» (облёт мышью/пальцами) и «Что видит камера» (картинка-в-картинке с пропорциями кадра).
// Геометрия совпадает с genstudio/camera.py: длинная сторона кадра = 36 мм, азимут 0 — камера спереди,
// +90 — слева от объекта (объект смотрит вдоль +Z, его левая сторона — +X).
import * as THREE from "./vendor/three/three.module.js";

const D2R = Math.PI / 180;

function vfovDeg(focal, aspect) {
  if (aspect >= 1) { const hf = 2 * Math.atan(18 / focal); return 2 * Math.atan(Math.tan(hf / 2) / aspect) / D2R; }
  return 2 * Math.atan(18 / focal) / D2R;
}

const MAT = {
  body: new THREE.MeshStandardMaterial({ color: 0xc9c2b8, roughness: 0.8 }),
  body2: new THREE.MeshStandardMaterial({ color: 0x9fb4c8, roughness: 0.8 }),
  face: new THREE.MeshStandardMaterial({ color: 0xe05a47, roughness: 0.6 }),
  wood: new THREE.MeshStandardMaterial({ color: 0x8a6a4a, roughness: 0.9 }),
  obj: new THREE.MeshStandardMaterial({ color: 0xd9a441, roughness: 0.5 }),
  car: new THREE.MeshStandardMaterial({ color: 0x3d6fbf, roughness: 0.4, metalness: 0.3 }),
  glass: new THREE.MeshStandardMaterial({ color: 0x223344, roughness: 0.1 }),
  tire: new THREE.MeshStandardMaterial({ color: 0x1a1a1a, roughness: 0.9 }),
  arrow: new THREE.MeshBasicMaterial({ color: 0xe05a47, transparent: true, opacity: 0.85 }),
  eye: new THREE.MeshStandardMaterial({ color: 0x2a2a2a, roughness: 0.5 }),
  frustum: new THREE.LineBasicMaterial({ color: 0xffb02e }),
  cam: new THREE.MeshStandardMaterial({ color: 0x222222, roughness: 0.5 }),
  lensm: new THREE.MeshStandardMaterial({ color: 0x6aa3ff, roughness: 0.3 }),
};

function capsule(r, len, mat) { return new THREE.Mesh(new THREE.CapsuleGeometry(r, len, 6, 12), mat); }

// манекен ≈1,75 м: ступни, ноги, таз, торс, шея, голова, руки с кистями; лицо — глаза и маленький нос (без ярких деталей)
function person(mat) {
  const g = new THREE.Group();
  const add = (m, x, y, z) => { m.position.set(x, y, z); g.add(m); return m; };
  for (const sx of [-1, 1]) {
    add(new THREE.Mesh(new THREE.BoxGeometry(0.09, 0.06, 0.24), mat), 0.1 * sx, 0.03, 0.05);           // ступня
    add(capsule(0.06, 0.36, mat), 0.1 * sx, 0.3, 0);                                                     // голень
    add(capsule(0.075, 0.34, mat), 0.1 * sx, 0.7, 0);                                                    // бедро
    const ua = add(capsule(0.048, 0.24, mat), 0.215 * sx, 1.32, 0); ua.rotation.z = 0.06 * sx;          // плечо
    const fa = add(capsule(0.04, 0.22, mat), 0.23 * sx, 1.03, 0.01); fa.rotation.z = 0.04 * sx;         // предплечье
    add(new THREE.Mesh(new THREE.SphereGeometry(0.045, 12, 10), mat), 0.235 * sx, 0.84, 0.015).scale.set(0.8, 1.2, 0.6);  // кисть
  }
  add(new THREE.Mesh(new THREE.SphereGeometry(0.16, 20, 14), mat), 0, 0.93, 0).scale.set(1.05, 0.62, 0.72);    // таз
  add(capsule(0.15, 0.3, mat), 0, 1.22, 0).scale.set(1.12, 1, 0.62);                                           // торс
  add(new THREE.Mesh(new THREE.CylinderGeometry(0.045, 0.05, 0.1, 12), mat), 0, 1.53, 0);                      // шея
  add(new THREE.Mesh(new THREE.SphereGeometry(0.105, 22, 16), mat), 0, 1.635, 0).scale.set(0.86, 1.1, 0.98);   // голова
  for (const sx of [-1, 1]) add(new THREE.Mesh(new THREE.SphereGeometry(0.011, 8, 6), MAT.eye), 0.034 * sx, 1.645, 0.093);
  add(new THREE.Mesh(new THREE.SphereGeometry(0.016, 10, 8), mat), 0, 1.615, 0.1).scale.set(0.8, 1.1, 1);     // нос
  return g;
}

// плоская стрелка на полу: куда смотрит объект (его «перед»)
function facingArrow(len = 0.7) {
  const g = new THREE.Group();
  const shaft = new THREE.Mesh(new THREE.BoxGeometry(0.03, 0.004, len), MAT.arrow); shaft.position.set(0, 0.004, len / 2 + 0.2); g.add(shaft);
  const tri = new THREE.Shape(); tri.moveTo(-0.09, 0); tri.lineTo(0.09, 0); tri.lineTo(0, 0.2); tri.closePath();
  const head = new THREE.Mesh(new THREE.ShapeGeometry(tri), MAT.arrow); head.rotation.x = Math.PI / 2; head.position.set(0, 0.006, len + 0.2); g.add(head);
  return g;
}

function buildSubject(kind) {
  const g = new THREE.Group();
  if (kind === "person") { g.add(person(MAT.body)); g.add(facingArrow()); }
  else if (kind === "two") {
    const a = person(MAT.body); a.position.x = 0.45; a.rotation.y = -0.45; g.add(a);
    const b = person(MAT.body2); b.position.x = -0.45; b.rotation.y = 0.45; g.add(b);
    g.add(facingArrow(0.9));
  } else if (kind === "group") {
    const xs = [-1.2, -0.4, 0.4, 1.2];
    xs.forEach((x, i) => { const p = person(i % 2 ? MAT.body2 : MAT.body); p.position.set(x, 0, -Math.abs(x) * 0.25); p.rotation.y = -x * 0.12; g.add(p); });
    g.add(facingArrow(1.0));
  } else if (kind === "object") {
    const top = new THREE.Mesh(new THREE.BoxGeometry(1.2, 0.05, 0.7), MAT.wood); top.position.y = 0.735; g.add(top);
    for (const [x, z] of [[-0.55, -0.3], [0.55, -0.3], [-0.55, 0.3], [0.55, 0.3]]) {
      const leg = new THREE.Mesh(new THREE.BoxGeometry(0.05, 0.71, 0.05), MAT.wood); leg.position.set(x, 0.355, z); g.add(leg);
    }
    const box = new THREE.Mesh(new THREE.BoxGeometry(0.22, 0.3, 0.16), MAT.obj); box.position.y = 0.91; g.add(box);
    const label = new THREE.Mesh(new THREE.BoxGeometry(0.12, 0.08, 0.005), MAT.face); label.position.set(0, 0.93, 0.083); g.add(label);
    g.add(facingArrow(0.5));
  } else {
    const body = new THREE.Mesh(new THREE.BoxGeometry(1.8, 0.6, 4.4), MAT.car); body.position.y = 0.6; g.add(body);
    const cab = new THREE.Mesh(new THREE.BoxGeometry(1.6, 0.5, 2.2), MAT.glass); cab.position.set(0, 1.15, -0.2); g.add(cab);
    for (const [x, z] of [[-0.85, -1.4], [0.85, -1.4], [-0.85, 1.4], [0.85, 1.4]]) {
      const w = new THREE.Mesh(new THREE.CylinderGeometry(0.34, 0.34, 0.25, 18), MAT.tire); w.rotation.z = Math.PI / 2; w.position.set(x, 0.34, z); g.add(w);
    }
    for (const x of [-0.6, 0.6]) { const l = new THREE.Mesh(new THREE.BoxGeometry(0.3, 0.12, 0.05), MAT.face); l.position.set(x, 0.7, 2.21); g.add(l); }
    g.add(facingArrow(1.0)); g.children[g.children.length - 1].position.z = 1.9;
  }
  return g;
}

function cameraModel() {
  const g = new THREE.Group();
  const body = new THREE.Mesh(new THREE.BoxGeometry(0.16, 0.12, 0.22), MAT.cam); g.add(body);
  const lens = new THREE.Mesh(new THREE.CylinderGeometry(0.045, 0.055, 0.1, 16), MAT.lensm); lens.rotation.x = Math.PI / 2; lens.position.z = -0.15; g.add(lens);
  return g;
}

export function create(opts) {
  const { orbitEl, pipEl, subjects, onChange } = opts;
  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0x1b2028);
  scene.fog = new THREE.Fog(0x1b2028, 35, 120);
  scene.add(new THREE.HemisphereLight(0xdfe8ff, 0x2a2620, 1.6));
  const sun = new THREE.DirectionalLight(0xffffff, 1.6); sun.position.set(4, 8, 6); scene.add(sun);
  const ground = new THREE.Mesh(new THREE.PlaneGeometry(400, 400), new THREE.MeshStandardMaterial({ color: 0x2b2f36, roughness: 1 }));
  ground.rotation.x = -Math.PI / 2; ground.position.y = -0.002; scene.add(ground);
  const grid = new THREE.GridHelper(40, 40, 0x56606e, 0x3a414c); scene.add(grid);
  const horizon = new THREE.Mesh(new THREE.CylinderGeometry(110, 110, 0.4, 64, 1, true), new THREE.MeshBasicMaterial({ color: 0x4d5a6b, side: THREE.BackSide }));
  horizon.position.y = 0.2; scene.add(horizon);

  let state = null, subjectKind = null, subject = null, aspect = 1.5;
  const shotCam = new THREE.PerspectiveCamera(40, aspect, 0.03, 400);
  // «риг» = корпус камеры + конус обзора в ОДНИХ локальных координатах: вершина конуса — в точке камеры (0,0,0),
  // ось — вдоль её взгляда (−Z). Риг копирует положение/поворот рабочей камеры shotCam — то же, что видно в PIP.
  const rig = new THREE.Group(); scene.add(rig);
  const camModel = cameraModel(); rig.add(camModel);
  const frGeo = new THREE.BufferGeometry(); frGeo.setAttribute("position", new THREE.BufferAttribute(new Float32Array(16 * 3), 3));
  const helper = new THREE.LineSegments(frGeo, MAT.frustum); helper.frustumCulled = false; rig.add(helper);
  function updateFrustum(fov, far) {
    const hh = Math.tan(fov * D2R / 2) * far, hw = hh * aspect, z = -far;
    const c = [[-hw, -hh], [hw, -hh], [hw, hh], [-hw, hh]];
    const v = [];
    for (const [x, y] of c) v.push(0, 0, 0, x, y, z);                                   // от вершины к углам
    for (let i = 0; i < 4; i++) { const [x1, y1] = c[i], [x2, y2] = c[(i + 1) % 4]; v.push(x1, y1, z, x2, y2, z); }  // рамка кадра
    frGeo.attributes.position.array.set(v); frGeo.attributes.position.needsUpdate = true; frGeo.computeBoundingSphere();
  }
  function syncRig() {
    rig.position.copy(shotCam.position); rig.quaternion.copy(shotCam.quaternion);
    updateFrustum(shotCam.fov, Math.max(0.3, state ? state.dist : 2));
  }
  const targetDot = new THREE.Mesh(new THREE.SphereGeometry(0.03, 10, 8), new THREE.MeshBasicMaterial({ color: 0x6aa3ff })); scene.add(targetDot);
  const viewCam = new THREE.PerspectiveCamera(45, 4 / 3, 0.05, 500);

  const r1 = new THREE.WebGLRenderer({ antialias: true }); r1.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
  const r2 = new THREE.WebGLRenderer({ antialias: true }); r2.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
  orbitEl.append(r1.domElement); pipEl.prepend(r2.domElement);
  r1.domElement.className = "cam-canvas"; r2.domElement.className = "cam-canvas";

  function targetY(s) { const sub = subjects[s.subject]; return (sub && sub.targets[s.target]) ?? 0.9; }
  function placeShot(cam, s) {
    const t = new THREE.Vector3(0, targetY(s), 0);
    const el = s.el * D2R, az = s.az * D2R;
    const dir = new THREE.Vector3(Math.sin(az) * Math.cos(el), Math.sin(el), Math.cos(az) * Math.cos(el));
    cam.position.copy(t).addScaledVector(dir, s.dist);
    cam.up.set(0, 1, 0);
    if (Math.abs(s.el) > 89.5) cam.up.set(-Math.sin(az), 0, -Math.cos(az));
    cam.lookAt(t);
    cam.rotateZ(-(s.roll || 0) * D2R);
    cam.fov = vfovDeg(s.focal, aspect); cam.aspect = aspect; cam.updateProjectionMatrix();
    return t;
  }
  let dirty = true;
  function render() {
    if (!state) return;
    const t = placeShot(shotCam, state);
    syncRig();
    targetDot.position.copy(t);
    renderViews(t);
  }
  let lastT = new THREE.Vector3();
  function renderViews(t) {
    lastT.copy(t);
    // вид «редактора»: сзади-сбоку и выше рабочей камеры, чтобы видеть и её, и объект
    const size = Math.max(1.8, subjects[state.subject].height * (state.subject === "group" ? 2 : 1.2));
    const vaz = (state.az + 32) * D2R, vel = Math.min(75, Math.max(12, state.el + 24)) * D2R;
    const vd = Math.max(state.dist * 1.35 + size * 1.6, 3.5);
    viewCam.position.set(Math.sin(vaz) * Math.cos(vel) * vd, t.y + Math.sin(vel) * vd, Math.cos(vaz) * Math.cos(vel) * vd);
    viewCam.lookAt(new THREE.Vector3(0, t.y * 0.6, 0).lerp(shotCam.position, 0.25));
    const w1 = orbitEl.clientWidth || 300, h1 = orbitEl.clientHeight || 225;
    r1.setSize(w1, h1, false); viewCam.aspect = w1 / h1; viewCam.updateProjectionMatrix();
    rig.visible = true;
    r1.render(scene, viewCam);
    const w2 = pipEl.clientWidth || 200, h2 = Math.round(w2 / aspect);
    r2.setSize(w2, h2, false); r2.domElement.style.height = h2 + "px";
    rig.visible = false; targetDot.visible = false;
    r2.render(scene, shotCam);
    targetDot.visible = true; rig.visible = true;
  }
  function loop() { if (dirty) { dirty = false; render(); } raf = requestAnimationFrame(loop); }
  let raf = requestAnimationFrame(loop);
  const ro = new ResizeObserver(() => { dirty = true; }); ro.observe(orbitEl); ro.observe(pipEl);

  function setState(s) {
    state = { ...s };
    if (s.subject !== subjectKind) {
      if (subject) scene.remove(subject);
      subject = buildSubject(s.subject); scene.add(subject); subjectKind = s.subject;
    }
    dirty = true;
  }
  function emit() { dirty = true; onChange && onChange({ ...state }); }

  // --- жесты: перетаскивание — облёт; колесо/щипок — расстояние; правая кнопка / два пальца вверх-вниз — высота
  const pts = new Map(); let last = null, pinch = null, mode = null;
  const el = r1.domElement;
  el.style.touchAction = "none";
  el.addEventListener("contextmenu", (e) => e.preventDefault());
  el.addEventListener("pointerdown", (e) => {
    if (animating) return;
    el.setPointerCapture(e.pointerId); pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
    mode = e.button === 2 || e.shiftKey ? "height" : "orbit";
    last = { x: e.clientX, y: e.clientY };
    if (pts.size === 2) { const [a, b] = [...pts.values()]; pinch = { d: Math.hypot(a.x - b.x, a.y - b.y), y: (a.y + b.y) / 2 }; mode = "pinch"; }
  });
  el.addEventListener("pointermove", (e) => {
    if (!pts.has(e.pointerId) || !state) return;
    pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (mode === "pinch" && pts.size >= 2) {
      const [a, b] = [...pts.values()];
      const d = Math.hypot(a.x - b.x, a.y - b.y), y = (a.y + b.y) / 2;
      if (pinch.d > 0) state.dist = Math.min(200, Math.max(0.15, state.dist * pinch.d / Math.max(1, d)));
      changeHeight((pinch.y - y) * 0.01);
      pinch = { d, y }; emit(); return;
    }
    const dx = e.clientX - last.x, dy = e.clientY - last.y; last = { x: e.clientX, y: e.clientY };
    if (mode === "height") changeHeight(-dy * 0.01);
    else {
      state.az = ((state.az - dx * 0.5 + 540) % 360) - 180;
      const minEl = Math.asin(Math.max(-1, Math.min(1, (0.03 - targetY(state)) / state.dist))) / D2R;   // не под землю
      state.el = Math.max(Math.max(-89, minEl), Math.min(89, state.el + dy * 0.35));
    }
    emit();
  });
  const up = (e) => { pts.delete(e.pointerId); if (pts.size < 2) pinch = null; if (!pts.size) mode = null; };
  el.addEventListener("pointerup", up); el.addEventListener("pointercancel", up);
  el.addEventListener("wheel", (e) => { if (!state || animating) return; e.preventDefault(); state.dist = Math.min(200, Math.max(0.15, state.dist * Math.exp(e.deltaY * 0.0012))); emit(); }, { passive: false });
  function changeHeight(dh) {
    const ty = targetY(state); const el0 = state.el * D2R;
    const horiz = Math.max(0.05, state.dist * Math.cos(el0));
    const h = Math.max(-ty + 0.02, state.dist * Math.sin(el0) + dh);
    state.dist = Math.hypot(horiz, h); state.el = Math.atan2(h, horiz) / D2R;
  }

  // --- анимация между позами (пресеты, проигрывание движения)
  let animating = false, animId = 0;
  function lerpAngle(a, b, t) { const d = ((b - a + 540) % 360) - 180; return a + d * t; }
  function animateTo(target, ms = 450, done) {
    const from = { ...state }, id = ++animId; animating = true;
    const t0 = performance.now();
    if (target.subject !== state.subject) setState({ ...state, subject: target.subject });
    const step = (now) => {
      if (id !== animId) return;
      const k = Math.min(1, (now - t0) / ms), e = k < 0.5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2;
      state = { ...target, az: lerpAngle(from.az, target.az, e), el: from.el + (target.el - from.el) * e,
        dist: Math.exp(Math.log(from.dist) + (Math.log(target.dist) - Math.log(from.dist)) * e),
        focal: from.focal + (target.focal - from.focal) * e, roll: (from.roll || 0) + ((target.roll || 0) - (from.roll || 0)) * e };
      dirty = true;
      if (k < 1) requestAnimationFrame(step);
      else { animating = false; state = { ...target }; dirty = true; done && done(); }
    };
    requestAnimationFrame(step);
  }
  function playMove(startPose, endPose, seconds, done, handheld) {
    const base = { ...state, ...startPose }; setState(base);
    const id = ++animId; animating = true; const t0 = performance.now(), ms = Math.max(800, seconds * 1000);
    const step = (now) => {
      if (id !== animId) return;
      const k = Math.min(1, (now - t0) / ms);
      state = { ...base, az: lerpAngle(startPose.az, endPose.az, k), el: startPose.el + (endPose.el - startPose.el) * k,
        dist: Math.exp(Math.log(startPose.dist) + (Math.log(endPose.dist) - Math.log(startPose.dist)) * k),
        focal: startPose.focal + (endPose.focal - startPose.focal) * k };
      if (handheld) { state.az += Math.sin(now / 170) * 0.6; state.el += Math.cos(now / 230) * 0.5; state.roll = Math.sin(now / 300) * 1.2; }
      dirty = true;
      if (k < 1) requestAnimationFrame(step); else { animating = false; setState(base); done && done(); }
    };
    requestAnimationFrame(step);
  }
  function panPreview(kind, amount, seconds, done) {   // панорама/наклон: камера на месте, поворачивается
    const base = { ...state }; const id = ++animId; animating = true; const t0 = performance.now(), ms = Math.max(800, seconds * 1000);
    const step = (now) => {
      if (id !== animId) return;
      const k = Math.min(1, (now - t0) / ms);
      placeShot(shotCam, base);
      const a = 40 * amount * k * D2R;
      if (kind === "pan_left") shotCam.rotateOnWorldAxis(new THREE.Vector3(0, 1, 0), a);
      if (kind === "pan_right") shotCam.rotateOnWorldAxis(new THREE.Vector3(0, 1, 0), -a);
      if (kind === "tilt_up") shotCam.rotateX(a);
      if (kind === "tilt_down") shotCam.rotateX(-a);
      if (kind.startsWith("truck")) { const side = new THREE.Vector3(1, 0, 0).applyQuaternion(shotCam.quaternion); shotCam.position.addScaledVector(side, (kind === "truck_left" ? -1 : 1) * 2.5 * amount * k); }
      syncRig(); renderViews(targetDot.position.clone());   // корпус и конус поворачиваются вместе с кадром
      if (k < 1) requestAnimationFrame(step); else { animating = false; dirty = true; done && done(); }
    };
    requestAnimationFrame(step);
  }
  return {
    setState(s) { animId++; animating = false; setState(s); },
    setAspect(a) { aspect = Math.max(0.2, Math.min(5, a || 1.5)); dirty = true; },
    animateTo, playMove, panPreview,
    stop() { animId++; animating = false; dirty = true; },
    get state() { return { ...state }; },
    refresh() { dirty = true; },
    // самопроверка (тесты/скриншоты): вершина конуса = точка камеры, ось конуса = взгляд камеры PIP, корпус там же
    check() {
      scene.updateMatrixWorld(true);
      const apex = new THREE.Vector3().fromBufferAttribute(frGeo.attributes.position, 0).applyMatrix4(helper.matrixWorld);
      const body = new THREE.Vector3().setFromMatrixPosition(camModel.matrixWorld);
      const lens = new THREE.Vector3(); camModel.children[1].getWorldPosition(lens);
      const fwd = new THREE.Vector3(0, 0, -1).applyQuaternion(shotCam.quaternion);
      const far = new THREE.Vector3(), c0 = new THREE.Vector3(), c2 = new THREE.Vector3();
      c0.fromBufferAttribute(frGeo.attributes.position, 1).applyMatrix4(helper.matrixWorld);
      c2.fromBufferAttribute(frGeo.attributes.position, 5).applyMatrix4(helper.matrixWorld);
      far.addVectors(c0, c2).multiplyScalar(0.5);                     // центр дальней рамки
      const axis = far.clone().sub(apex).normalize();
      const toTarget = lastT.clone().sub(shotCam.position).normalize();
      const ndc = lastT.clone().project(shotCam);
      return { apexErr: apex.distanceTo(shotCam.position), bodyErr: body.distanceTo(shotCam.position),
        axisDot: axis.dot(fwd), lensAhead: lens.clone().sub(body).normalize().dot(fwd),
        targetDot: toTarget.dot(fwd), targetNdc: [ndc.x, ndc.y] };
    },
    dispose() { cancelAnimationFrame(raf); ro.disconnect(); r1.dispose(); r2.dispose(); },
  };
}

window.GSCam3D = { create, vfovDeg };
window.dispatchEvent(new Event("gscam3d-ready"));
