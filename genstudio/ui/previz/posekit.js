// Позируемый манекен «Сцены» (и панели «Камера»): женщина / мужчина, сплошное «глиняное» тело без зазоров,
// иерархия суставов (плечо несёт всю руку), пределы как у человека, IK для кистей/стоп, пресеты поз, зеркало.
// Локальные координаты фигуры — как у рига превиза: x — ЛЕВАЯ сторона фигуры, y — вверх, z — вперёд (лицо).
// Поза хранится в объекте сцены: o.pose = {sex, build, root, spine, head, armL, armR, legL, legR, sit} (градусы).
import * as THREE from "../vendor/three/three.module.js";

const D = Math.PI / 180;
const V = (x, y, z) => new THREE.Vector3(x, y, z);
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));

// ---------- пределы (градусы)
export const LIMITS = {
  root: { pitch: [-90, 90], roll: [-90, 90] },
  spine: { pitch: [-35, 90], roll: [-40, 40], twist: [-50, 50] },
  head: { yaw: [-80, 80], pitch: [-60, 60], roll: [-40, 40] },
  arm: { pitch: [-60, 180], side: [-35, 170], twist: [-90, 90], elbow: [0, 150] },
  leg: { pitch: [-45, 130], side: [-35, 80], twist: [-90, 45], knee: [0, 155] },
};
export const JOINT_TITLES = {
  root: "Всё тело (таз)", spine: "Корпус", head: "Голова",
  armL: "Левая рука", armR: "Правая рука", legL: "Левая нога", legR: "Правая нога",
};
export const PARAM_TITLES = {
  pitch: "вперёд / назад", roll: "наклон вбок", twist: "поворот", yaw: "поворот", side: "в сторону",
  elbow: "локоть", knee: "колено",
};

// ---------- пресеты (руки/ноги: pitch — вперёд, side — наружу; локоть/колено — сгиб)
const ST = { root: { pitch: 0, roll: 0 }, spine: { pitch: 0, roll: 0, twist: 0 }, head: { yaw: 0, pitch: 0, roll: 0 },
  armL: { pitch: 0, side: 8, twist: 0, elbow: 8 }, armR: { pitch: 0, side: 8, twist: 0, elbow: 8 },
  legL: { pitch: 0, side: 3, twist: 0, knee: 0 }, legR: { pitch: 0, side: 3, twist: 0, knee: 0 } };
const P = (o) => {
  const p = JSON.parse(JSON.stringify(ST));
  for (const [k, v] of Object.entries(o)) p[k] = Object.assign(p[k] || {}, v);
  return p;
};
export const PRESETS = {
  stand: ["Стоит", P({})],
  walk: ["Идёт (шаг)", P({ legL: { pitch: 24, knee: 8 }, legR: { pitch: -18, knee: 28 }, armL: { pitch: -22, elbow: 15 }, armR: { pitch: 24, elbow: 25 } })],
  sit_chair: ["Сидит на стуле", P({ spine: { pitch: 4 }, legL: { pitch: 88, side: 6, knee: 88 }, legR: { pitch: 88, side: 6, knee: 88 }, armL: { pitch: 5, side: -8, elbow: 60 }, armR: { pitch: 5, side: -8, elbow: 60 } })],
  sit_floor: ["Сидит по-турецки", P({ spine: { pitch: 8 }, legL: { pitch: 95, side: 30, twist: -90, knee: 110 }, legR: { pitch: 95, side: 30, twist: -90, knee: 110 }, armL: { pitch: 0, side: 5, elbow: 75 }, armR: { pitch: 0, side: 5, elbow: 75 } })],
  kneel: ["На коленях", P({ legL: { pitch: 0, knee: 92 }, legR: { pitch: 0, knee: 92 }, armL: { pitch: 10, elbow: 20 }, armR: { pitch: 10, elbow: 20 } })],
  kneel_one: ["На одном колене", P({ spine: { pitch: 6 }, legL: { pitch: 92, knee: 92 }, legR: { pitch: -8, knee: 96 }, armL: { pitch: 45, elbow: 55 }, armR: { pitch: 8, elbow: 15 } })],
  fours: ["На четвереньках", P({ root: { pitch: 85 }, head: { pitch: -50 }, legL: { pitch: 65, knee: 92 }, legR: { pitch: 65, knee: 92 }, armL: { pitch: 85, side: 4, elbow: 60 }, armR: { pitch: 85, side: 4, elbow: 60 } })],
  lie_back: ["Лежит на спине", P({ root: { pitch: -90 }, armL: { side: 14 }, armR: { side: 14 } })],
  lie_side: ["Лежит на боку", P({ root: { roll: 88 }, legL: { pitch: 30, knee: 40 }, legR: { pitch: 15, knee: 25 }, armL: { pitch: 60, elbow: 70 }, armR: { pitch: 50, elbow: 40 } })],
  lie_front: ["Лежит на животе", P({ root: { pitch: 90 }, head: { yaw: 70 }, armL: { side: 70, elbow: 90 }, armR: { side: 70, elbow: 90 } })],
  crouch: ["Присела", P({ spine: { pitch: 28 }, legL: { pitch: 105, side: 12, knee: 135 }, legR: { pitch: 105, side: 12, knee: 135 }, armL: { pitch: 45, elbow: 45 }, armR: { pitch: 45, elbow: 45 } })],
  bend: ["Наклонилась", P({ spine: { pitch: 70 }, head: { pitch: -25 }, armL: { pitch: 55, elbow: 10 }, armR: { pitch: 55, elbow: 10 } })],
  hips: ["Руки на поясе", P({ armL: { pitch: -40, side: 20, twist: 45, elbow: 110 }, armR: { pitch: -40, side: 20, twist: 45, elbow: 110 } })],
  crossed: ["Руки скрещены", P({ armL: { pitch: 60, side: -10, twist: 90, elbow: 90 }, armR: { pitch: 55, side: -8, twist: 90, elbow: 95 } })],
  hand_table: ["Рука на столе", P({ spine: { pitch: 6 }, armR: { pitch: 50, side: 6, elbow: 28 } })],
  hand_up: ["Рука поднята", P({ armR: { pitch: 168, side: 12, elbow: 10 } })],
};

// ---------- тело: женщина / мужчина, худой–плотный
export function body(p) {
  const fem = (p && p.sex) === "female";
  const H = fem ? 1.68 : 1.8, b = clamp(p && p.build != null ? +p.build : 0.5, 0, 1), k = 0.82 + 0.42 * b;
  return {
    H, fem, k,
    thigh: 0.245 * H, shin: 0.245 * H, ankle: 0.042 * H, foot: 0.13 * H,
    torso: (fem ? 0.255 : 0.26) * H, neck: 0.04 * H, headR: (fem ? 0.066 : 0.064) * H,
    ua: 0.17 * H, fa: 0.148 * H, hand: 0.055 * H,
    shW: (fem ? 0.098 : 0.112) * H, hipW: (fem ? 0.058 : 0.05) * H,
    r: { // радиусы (м)
      thigh: (fem ? 0.082 : 0.08) * k, knee: 0.052 * k, calf: 0.05 * k, ankle: 0.033 * k,
      ua: (fem ? 0.042 : 0.048) * k, elbow: 0.036 * k, fa: 0.034 * k, wrist: 0.026 * k, hand: 0.03 * k,
      neck: (fem ? 0.042 : 0.05) * k, foot: 0.032 * k,
      chest: [(fem ? 0.15 : 0.175) * k, 0.13, (fem ? 0.105 : 0.115) * k],   // полуоси эллипсоидов: x (ширина), y, z (глубина)
      waist: [(fem ? 0.12 : 0.145) * k, 0.12, (fem ? 0.09 : 0.1) * k],
      pelvis: [(fem ? 0.165 : 0.15) * k, 0.1, (fem ? 0.11 : 0.105) * k],
    },
  };
}

export function defaultPose(sex = "male") { return Object.assign({ sex, build: 0.5, preset: "stand" }, JSON.parse(JSON.stringify(PRESETS.stand[1]))); }
export function presetPose(name, cur) {
  const p = JSON.parse(JSON.stringify((PRESETS[name] || PRESETS.stand)[1]));
  return Object.assign({ sex: (cur && cur.sex) || "male", build: cur && cur.build != null ? cur.build : 0.5, preset: name, sit: cur && cur.sit || "" }, p);
}
// старые объекты превиза (hf / lean) → поза манекена (без записи в данные)
export function fromLegacy(o) {
  const hf = o.hf == null ? 1 : +o.hf, lean = +o.lean || 0;
  let p = presetPose(lean <= -60 ? "lie_back" : lean >= 60 ? "lie_front" : hf <= 0.58 ? "sit_floor" : hf < 0.95 ? "crouch" : "stand");
  if (Math.abs(lean) < 60 && Math.abs(lean) > 5) p.spine.pitch = clamp(lean, -35, 90);
  p.sex = /(female|woman|girl|lady|женщ|девуш)/i.test(`${o.tag || ""} ${o.label || ""}`) ? "female" : "male";
  return p;
}
export function normPose(p) {
  const src = JSON.parse(JSON.stringify(p || {}));
  // незаданные части — из пресета позы (если он указан), иначе из «стоит»
  const base = src.preset && PRESETS[src.preset] ? presetPose(src.preset, src) : defaultPose(src.sex);
  const q = Object.assign({}, base, src);
  for (const g of ["root", "spine", "head", "armL", "armR", "legL", "legR"]) q[g] = Object.assign({}, base[g], src[g] || {});
  const lim = (part, L) => { q[part] = Object.assign({}, ST[part], q[part]); for (const [k, [a, b]] of Object.entries(L)) q[part][k] = clamp(+q[part][k] || 0, a, b); };
  lim("root", LIMITS.root); lim("spine", LIMITS.spine); lim("head", LIMITS.head);
  for (const s of ["armL", "armR"]) lim(s, LIMITS.arm);
  for (const s of ["legL", "legR"]) lim(s, LIMITS.leg);
  q.build = clamp(+q.build, 0, 1); q.sex = q.sex === "female" ? "female" : "male";
  return q;
}
export function mirror(p) {
  const q = JSON.parse(JSON.stringify(p));
  [q.armL, q.armR] = [p.armR, p.armL]; [q.legL, q.legR] = [p.legR, p.legL];
  q.head.yaw = -p.head.yaw; q.head.roll = -p.head.roll; q.spine.roll = -p.spine.roll; q.spine.twist = -p.spine.twist; q.root.roll = -p.root.roll;
  return q;
}

// ---------- кинематика: поза → суставы (локально, до поворота фигуры по азимуту)
// направление конечности из (pitch, side): из «вниз» вперёд на pitch, затем наружу на side
// side — отведение наружу (не зависит от pitch), pitch — подъём вперёд оставшейся части (работает и выше 90°)
function limbDir(pitch, side, sgn) {
  const p = pitch * D, a = side * D;
  return V(sgn * Math.sin(a), -Math.cos(a) * Math.cos(p), Math.cos(a) * Math.sin(p));
}
function limbAngles(u, sgn) { // обратное к limbDir
  const a = Math.asin(clamp(sgn * u.x, -1, 1)) / D;
  const p = Math.atan2(u.z, -u.y) / D;
  return { pitch: p, side: a };
}
// сгиб: рука — кисть вперёд/вверх (опорное направление F, у поднятой руки — вверх); нога — голень назад
function bendDir(u, bend, forwardBend, twist = 0, sgn = 1, pitch = 0, side = 0) {
  let n;
  if (!forwardBend) {
    // нога: ось колена поворачивается вместе с бедром (как в суставе) — голень остаётся в «своей» плоскости
    const ph = side * D * sgn, p = pitch * D;
    n = V(-Math.cos(ph), -Math.sin(ph) * Math.cos(p), Math.sin(ph) * Math.sin(p)).normalize();
  } else {
    const F = V(0, 0, 1), U = V(0, 1, 0);
    const ref = F.clone().addScaledVector(U, Math.max(0, u.z) * 2).normalize();
    n = new THREE.Vector3().crossVectors(u, ref);
    if (n.lengthSq() < 1e-6) n = V(-1, 0, 0);
    n.normalize();
    if (n.x > 1e-6) n.negate();            // ось сгиба «влево→вправо»: при подъёме руки выше 90° сгиб не переворачивается
  }
  if (twist) n.applyAxisAngle(u, sgn * twist * D);   // поворот плеча/бедра вокруг своей оси: плоскость сгиба наружу/внутрь
  return u.clone().applyAxisAngle(n, (forwardBend ? 1 : -1) * bend * D).normalize();
}

export function solve(pose, opts = {}) {
  const p = normPose(pose), B = body(p);
  const qRoot = new THREE.Quaternion().setFromEuler(new THREE.Euler(p.root.pitch * D, 0, -p.root.roll * D, "XZY"));
  const qSpine = new THREE.Quaternion().setFromEuler(new THREE.Euler(p.spine.pitch * D, p.spine.twist * D, -p.spine.roll * D, "YXZ"));
  const qHead = new THREE.Quaternion().setFromEuler(new THREE.Euler(-p.head.pitch * D, p.head.yaw * D, -p.head.roll * D, "YXZ"));
  const hipY = B.thigh + B.shin + B.ankle;
  const pelvis = V(0, hipY + 0.02 * B.H, 0);
  const J = { pelvis: pelvis.clone() };
  // корпус (в системе таза)
  const qS = qSpine;
  const up = V(0, 1, 0).applyQuaternion(qS);
  J.waist = pelvis.clone().addScaledVector(up, B.torso * 0.45);
  J.chest = pelvis.clone().addScaledVector(up, B.torso);
  J.neck = J.chest.clone().addScaledVector(up, B.neck);
  const qH = qS.clone().multiply(qHead);
  const hup = V(0, 1, 0).applyQuaternion(qH);
  J.head = J.neck.clone().addScaledVector(hup, B.headR * 1.05);
  J.face = J.head.clone().add(V(0, 0, 1).applyQuaternion(qH).multiplyScalar(B.headR));
  J.headUp = hup; J.headFwd = V(0, 0, 1).applyQuaternion(qH); J.qHead = qH; J.qSpine = qS;
  // руки (в системе груди)
  for (const [s, sgn] of [["L", 1], ["R", -1]]) {
    const a = p["arm" + s];
    const sh = J.chest.clone().add(V(sgn * B.shW, -0.022 * B.H, -0.01).applyQuaternion(qS));
    const u = limbDir(a.pitch, a.side, sgn), v = bendDir(u, a.elbow, true, a.twist, sgn);
    const el = sh.clone().add(u.clone().applyQuaternion(qS).multiplyScalar(B.ua));
    const wr = el.clone().add(v.clone().applyQuaternion(qS).multiplyScalar(B.fa));
    J["shoulder" + s] = sh; J["elbow" + s] = el; J["wrist" + s] = wr;
    J["hand" + s] = wr.clone().add(v.clone().applyQuaternion(qS).multiplyScalar(B.hand));
  }
  // ноги (в системе таза)
  for (const [s, sgn] of [["L", 1], ["R", -1]]) {
    const l = p["leg" + s];
    const hp = pelvis.clone().add(V(sgn * B.hipW, -0.035 * B.H, 0));
    const u = limbDir(l.pitch, l.side, sgn), v = bendDir(u, l.knee, false, l.twist, sgn, l.pitch, l.side);
    const kn = hp.clone().addScaledVector(u, B.thigh), an = kn.clone().addScaledVector(v, B.shin + B.ankle * 0.6);
    // стопа: вперёд, перпендикулярно голени
    // стопа: вперёд поперёк голени; если голень лежит (на коленях, на четвереньках) — носок вытянут назад по голени
    let f = V(0, 0, 1).sub(v.clone().multiplyScalar(v.z));
    if (Math.abs(v.y) < 0.5 || f.lengthSq() < 1e-4) f = v.clone().multiplyScalar(1).add(V(0, -0.15, 0));
    f.normalize();
    J["hip" + s] = hp; J["knee" + s] = kn; J["ankle" + s] = an; J["foot" + s] = an.clone().addScaledVector(f, B.foot * 0.75).addScaledVector(v, B.ankle * 0.4);
  }
  // всё тело: поворот вокруг таза, затем на землю (или на сиденье)
  const keys = Object.keys(J).filter((k) => J[k] instanceof THREE.Vector3 && !["headUp", "headFwd"].includes(k));
  const piv = pelvis.clone();
  for (const k of keys) J[k].sub(piv).applyQuaternion(qRoot).add(piv);
  J.headUp.applyQuaternion(qRoot); J.headFwd.applyQuaternion(qRoot);
  J.qRoot = qRoot;
  const R = B.r;
  const low = [["footL", R.foot], ["footR", R.foot], ["ankleL", R.ankle], ["ankleR", R.ankle], ["kneeL", R.knee], ["kneeR", R.knee],
    ["handL", R.hand], ["handR", R.hand], ["head", B.headR], ["pelvis", R.pelvis[1] * 0.9], ["chest", R.chest[2]], ["elbowL", R.elbow], ["elbowR", R.elbow]];
  let dy;
  if (opts.seatY != null) dy = opts.seatY - (J.pelvis.y - R.pelvis[1] * 0.8);
  else dy = -Math.min(...low.map(([k, r]) => J[k].y - r));
  for (const k of keys) J[k].y += dy;
  return { J, B, pose: p };
}

// ---------- IK: кисть/стопа к точке (локально, в координатах фигуры) — меняет pitch/side и локоть/колено.
// Сгиб — из расстояния до цели; направление — численным подбором через ту же FK (кисть ровно там, где её рисуем).
function limbEnd(B, sh, q, pitch, side, bend, sgn, arm, twist = 0) {
  const u = limbDir(pitch, side, sgn), v = bendDir(u, bend, arm, twist, sgn, pitch, side);
  const a = arm ? B.ua : B.thigh, b = arm ? B.fa : B.shin + B.ankle * 0.6;
  return sh.clone().add(u.applyQuaternion(q).multiplyScalar(a)).add(v.applyQuaternion(q).multiplyScalar(b));
}
export function ik(pose, limb, target, opts = {}) {
  const p = normPose(pose);
  const s = limb.slice(-1), sgn = s === "L" ? 1 : -1, arm = limb.startsWith("arm");
  const { J, B } = solve(p, opts);
  const q = arm ? J.qRoot.clone().multiply(J.qSpine) : J.qRoot.clone();
  const base = arm ? J["shoulder" + s] : J["hip" + s];
  const a = arm ? B.ua : B.thigh, b = arm ? B.fa : B.shin + B.ankle * 0.6;
  const L = clamp(target.distanceTo(base), Math.abs(a - b) + 1e-3, a + b - 1e-3);
  const LIM = arm ? LIMITS.arm : LIMITS.leg, bk = arm ? "elbow" : "knee";
  const bend = clamp(180 - Math.acos(clamp((a * a + b * b - L * L) / (2 * a * b), -1, 1)) / D, LIM[bk][0], LIM[bk][1]);
  let { pitch, side } = p[limb];
  const tw = p[limb].twist || 0;
  const err = (pp, ss) => limbEnd(B, base, q, pp, ss, bend, sgn, arm, tw).distanceToSquared(target);
  // старт: лучший из сетки, затем спуск
  let best = err(pitch, side);
  for (let pp = LIM.pitch[0]; pp <= LIM.pitch[1]; pp += 15) for (let ss = LIM.side[0]; ss <= LIM.side[1]; ss += 15) {
    const e = err(pp, ss); if (e < best) { best = e; pitch = pp; side = ss; }
  }
  for (let step = 8; step > 0.05; step *= 0.5) {
    let moved = true;
    while (moved) {
      moved = false;
      for (const [dp, ds] of [[step, 0], [-step, 0], [0, step], [0, -step]]) {
        const pp = clamp(pitch + dp, LIM.pitch[0], LIM.pitch[1]), ss = clamp(side + ds, LIM.side[0], LIM.side[1]);
        const e = err(pp, ss); if (e < best - 1e-12) { best = e; pitch = pp; side = ss; moved = true; }
      }
    }
  }
  p[limb] = Object.assign({}, p[limb], { pitch, side, [bk]: bend });
  return normPose(p);
}

// ---------- сетка: сплошное тело из скруглённых сегментов и эллипсоидов (без зазоров в суставах)
const GEO = { sph: new THREE.SphereGeometry(1, 24, 16) };
function taper(rA, rB) {
  const key = `t${rA.toFixed(3)}_${rB.toFixed(3)}`;
  return GEO[key] || (GEO[key] = new THREE.CylinderGeometry(rB, rA, 1, 20, 1, true));
}
export function mesh(o, color) {
  const g = new THREE.Group();
  const p = normPose(o.pose || fromLegacy(o)), B = body(p), R = B.r;
  // нейтральная «глина»; цвет объекта — лёгким оттенком, чтобы персонажей можно было различить
  const clay = new THREE.Color("#d2c8bb");
  if (color || o.color) clay.lerp(new THREE.Color(color || o.color), color ? 1 : 0.22);
  const mat = new THREE.MeshStandardMaterial({ color: clay, roughness: 0.85 });
  const dark = new THREE.MeshStandardMaterial({ color: "#2a2a2a", roughness: 0.6 });
  const part = (geo, m) => { const x = new THREE.Mesh(geo, m || mat); x.castShadow = true; x.receiveShadow = true; g.add(x); return x; };
  const segs = {
    thighL: ["hipL", "kneeL", R.thigh, R.knee], shinL: ["kneeL", "ankleL", R.calf, R.ankle], thighR: ["hipR", "kneeR", R.thigh, R.knee], shinR: ["kneeR", "ankleR", R.calf, R.ankle],
    uaL: ["shoulderL", "elbowL", R.ua, R.elbow], faL: ["elbowL", "wristL", R.fa, R.wrist], uaR: ["shoulderR", "elbowR", R.ua, R.elbow], faR: ["elbowR", "wristR", R.fa, R.wrist],
    neck: ["chest", "head", R.neck, R.neck * 0.9],
  };
  const U = { segs: {}, balls: {}, ell: {} };
  for (const [k, [, , ra, rb]] of Object.entries(segs)) U.segs[k] = part(taper(ra, rb));
  const balls = { kneeL: R.knee, kneeR: R.knee, ankleL: R.ankle, ankleR: R.ankle, elbowL: R.elbow, elbowR: R.elbow, wristL: R.wrist, wristR: R.wrist,
    shoulderL: R.ua * 1.02, shoulderR: R.ua * 1.02, hipL: R.thigh, hipR: R.thigh };
  for (const k of Object.keys(balls)) U.balls[k] = part(GEO.sph);
  for (const k of ["pelvis", "waist", "chest", "head", "handL", "handR", "footL", "footR"]) U.ell[k] = part(GEO.sph);
  U.nose = part(GEO.sph); U.eyeL = part(GEO.sph, dark); U.eyeR = part(GEO.sph, dark);
  if (B.fem) { U.bustL = part(GEO.sph); U.bustR = part(GEO.sph); }
  g.userData.gsPose = { U, segs, balls, mat, sig: `${p.sex}|${p.build}` };
  update(g, o);
  return g;
}
const _q = new THREE.Quaternion(), _y = V(0, 1, 0);
function place(m, a, b) {
  const d = b.clone().sub(a), L = Math.max(1e-4, d.length());
  m.position.copy(a).addScaledVector(d, 0.5); m.quaternion.copy(_q.setFromUnitVectors(_y, d.multiplyScalar(1 / L))); m.scale.set(1, L, 1);
}
export function update(g, o, opts) {
  const st = g.userData.gsPose; if (!st) return null;
  const { J, B } = solve(o.pose || fromLegacy(o), opts || o.__seat || {}), R = B.r, U = st.U;
  for (const [k, [a, b]] of Object.entries(st.segs)) place(U.segs[k], J[a], J[b]);
  for (const [k, r] of Object.entries(st.balls)) { U.balls[k].position.copy(J[k]); U.balls[k].scale.setScalar(r); }
  const qT = J.qRoot.clone().multiply(J.qSpine), qP = J.qRoot;
  const ell = (m, pos, q, r) => { m.position.copy(pos); m.quaternion.copy(q); m.scale.set(r[0], r[1], r[2]); };
  ell(U.ell.pelvis, J.pelvis.clone().add(V(0, -0.01, 0).applyQuaternion(qP)), qP, [R.pelvis[0], R.pelvis[1] * 1.15, R.pelvis[2]]);
  ell(U.ell.waist, J.waist, qT, [R.waist[0], (J.chest.distanceTo(J.pelvis)) * 0.42, R.waist[2]]);
  ell(U.ell.chest, J.chest.clone().add(V(0, -0.11, 0).applyQuaternion(qT)), qT, [R.chest[0], R.chest[1] * 1.15, R.chest[2]]);
  const qH = J.qRoot.clone().multiply(J.qHead);
  ell(U.ell.head, J.head, qH, [B.headR * 0.86, B.headR * 1.08, B.headR * 0.98]);
  const fwd = J.headFwd, hu = J.headUp, side = new THREE.Vector3().crossVectors(hu, fwd).normalize();
  U.nose.position.copy(J.head).addScaledVector(fwd, B.headR * 0.95).addScaledVector(hu, -B.headR * 0.12); U.nose.scale.set(0.012, 0.018, 0.014).multiplyScalar(B.H / 1.75);
  U.nose.quaternion.copy(qH);
  for (const [m, sg] of [[U.eyeL, 1], [U.eyeR, -1]]) { m.position.copy(J.head).addScaledVector(fwd, B.headR * 0.82).addScaledVector(hu, B.headR * 0.18).addScaledVector(side, sg * B.headR * 0.34); m.scale.setScalar(B.headR * 0.11); }
  for (const s of ["L", "R"]) {
    const h = U.ell["hand" + s], wr = J["wrist" + s], hd = J["hand" + s];
    place(h, wr, hd); h.scale.set(R.hand * 0.95, wr.distanceTo(hd) * 1.25, R.hand * 0.55); h.position.copy(wr).lerp(hd, 0.45);
    const f = U.ell["foot" + s], an = J["ankle" + s], ft = J["foot" + s];
    place(f, an, ft); f.scale.set(R.foot * 1.15, an.distanceTo(ft) * 0.62, R.foot * 0.8); f.position.copy(an).lerp(ft, 0.42);
  }
  if (U.bustL) for (const [m, sg] of [[U.bustL, 1], [U.bustR, -1]]) {
    m.position.copy(J.chest.clone().add(V(sg * 0.065 * B.k, -0.115, 0.085 * B.k).applyQuaternion(qT))); m.quaternion.copy(qT); m.scale.set(0.06 * B.k, 0.055 * B.k, 0.055 * B.k);
  }
  g.userData.joints = J;
  return J;
}
// для рига превиза и «поза → слова»: суставы как у rigPose (P.joints), без собственной геометрии
export function rigP(o, opts) {
  const { J, B } = solve(o.pose || fromLegacy(o), opts || o.__seat || {});
  const pick = {};
  for (const k of ["pelvis", "chest", "neck", "head", "face", "shoulderL", "shoulderR", "elbowL", "elbowR", "wristL", "wristR",
    "hipL", "hipR", "kneeL", "kneeR", "ankleL", "ankleR", "footL", "footR"]) pick[k] = { x: J[k].x, y: J[k].y, z: J[k].z };
  return { bones: [], balls: [], whole: 0, joints: pick, anchors: { head: pick.head, chest: pick.chest, handL: pick.wristL, handR: pick.wristR }, height: B.H };
}

if (typeof window !== "undefined") window.GSPose = { PRESETS, LIMITS, JOINT_TITLES, PARAM_TITLES, body, defaultPose, presetPose, fromLegacy, normPose, mirror, solve, ik, mesh, update, rigP };
