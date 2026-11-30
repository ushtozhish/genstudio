// «Сцена»: three.js r187 из vendor/ (без интернета) → window.THREE, затем замена claude.ai (host.js) и код превиза (app.js).
import * as THREE_NS from "../vendor/three/three.module.js";
import "./posekit.js";   // window.GSPose — позируемый манекен
const THREE = { ...THREE_NS };
window.THREE = THREE;
function load(src) {
  return new Promise((res, rej) => { const s = document.createElement("script"); s.src = src; s.onload = res; s.onerror = () => rej(new Error(src)); document.body.append(s); });
}
await load("host.js");
await window.GSHost.ready;
await load("app.js");
window.GSHost.afterApp();
await load("shots.js");
await load("posedit.js");
