// Для tests/test_posekit.py: пресеты манекена → суставы в мире сцены (x — восток, y — север, z — вверх; лицом на север)
import * as PK from "../../genstudio/ui/previz/posekit.js";
import * as THREE from "../../genstudio/ui/vendor/three/three.module.js";
const out = { presets: {}, ik: null, limits: PK.LIMITS };
const W = (v) => [-v.x, v.z, v.y];              // локально x — левая сторона, z — вперёд → мир при азимуте 0
for (const k of Object.keys(PK.PRESETS)) for (const sex of ["male", "female"]) {
  const opts = k === "sit_chair" ? { seatY: 0.46 } : {};
  const { J, B } = PK.solve(PK.presetPose(k, { sex }), opts);
  const joints = {};
  for (const [n, v] of Object.entries(J)) if (v && v.isVector3 && !["headUp", "headFwd"].includes(n)) joints[n] = W(v);
  out.presets[`${k}/${sex}`] = { joints, height: B.H, minY: Math.min(...Object.values(J).filter((v) => v && v.isVector3 && v.y !== undefined && !["headUp", "headFwd"].includes(Object.keys(J).find((x) => J[x] === v))).map((v) => v.y)) };
}
// IK: правая кисть к точке перед грудью, левая стопа на ступеньку
let p = PK.presetPose("stand");
const J0 = PK.solve(p).J;
const T = new THREE.Vector3(J0.chest.x - 0.15, J0.chest.y + 0.05, 0.42);
const p2 = PK.ik(p, "armR", T);
const T2 = new THREE.Vector3(J0.ankleL.x, 0.35, 0.3);
const p3 = PK.ik(p, "legL", T2);
out.ik = { arm: PK.solve(p2).J.wristR.distanceTo(T), leg: PK.solve(p3).J.ankleL.distanceTo(T2), pose: p2.armR, legPose: p3.legL };
// зеркало и пределы
const m = PK.mirror(PK.presetPose("hand_up"));
out.mirror = { armL: m.armL, armR: m.armR };
out.clamped = PK.normPose({ armL: { pitch: 999, side: -999, elbow: 500 }, legR: { knee: -40 } });
// связность: соседние суставы на постоянном расстоянии (кости не «отрываются») во всех пресетах
const bones = [["shoulderL", "elbowL"], ["elbowL", "wristL"], ["hipR", "kneeR"], ["kneeR", "ankleR"], ["chest", "neck"]];
out.bones = {};
for (const k of Object.keys(PK.PRESETS)) { const { J } = PK.solve(PK.presetPose(k)); out.bones[k] = bones.map(([a, b]) => +J[a].distanceTo(J[b]).toFixed(4)); }
console.log(JSON.stringify(out));
