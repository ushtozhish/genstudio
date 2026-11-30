// Сгенерировано tools/port_previz.py из кода «Превиз Omni» — не править руками.
import * as THREE from "../vendor/three/three.module.js";
function M(color,extra){return new THREE.MeshStandardMaterial(Object.assign({color,roughness:.85},extra||{}));}
function rv(x,y,z){return {x,y,z};}
function radd(a,b,k){k=k==null?1:k;return {x:a.x+b.x*k,y:a.y+b.y*k,z:a.z+b.z*k};}
function rnorm(v){const l=Math.hypot(v.x,v.y,v.z)||1;return {x:v.x/l,y:v.y/l,z:v.z/l};}
function rigPose(o,t,k,ph){
  if(o.kind==='person'&&window.GSPose) return window.GSPose.rigP(o,gsSeat(o));
  const P={bones:[],balls:[],whole:0};
  const bone=(a,b,r,c)=>P.bones.push({a,b,r,c}), ball=(p,r,c)=>P.balls.push({p,r,c});
  if(o.kind==='person'){
    const s=o.h, w=o.w||0.55, hf=o.hf==null?1:o.hf, lean=o.lean||0;
    const L1=0.25*s, L2=0.25*s, AH=0.045*s, FL=0.1*s, TL=0.29*s, NL=0.05*s, HR=0.066*s, UA=0.17*s, FA=0.16*s;
    const hipW=Math.max(0.07*s,w*0.17), shW=Math.max(0.15*s,w*0.34);
    const mode=hf<=0.58?'lotus':hf<0.95?'crouch':'stand';
    if(Math.abs(lean)>=60) P.whole=lean;
    const bend=(Math.abs(lean)<60?lean:0)*Math.PI/180 + (mode==='crouch'?0.35:0);
    const up=rv(0,Math.cos(bend),Math.sin(bend));
    let hip, legs=[];
    if(mode==='lotus'){
      hip=rv(0,0.11*s,0);
      [1,-1].forEach(sd=>{const h=rv(sd*hipW,hip.y,0), kn=rv(sd*0.27*s,0.07*s,0.17*s), an=rv(sd*0.06*s,0.05*s,0.3*s), ft=rv(-sd*0.03*s,0.045*s,0.33*s); legs.push({h,kn,an,ft});});
    } else {
      const th=mode==='crouch'?[1.25,1.25]:[0.42*k*Math.sin(ph),-0.42*k*Math.sin(ph)];
      const bd=mode==='crouch'?[2.3,2.3]:[0.05+k*0.6*Math.max(0,Math.cos(ph)),0.05+k*0.6*Math.max(0,-Math.cos(ph))];
      const drop=[0,1].map(i=>L1*Math.cos(th[i])+L2*Math.cos(th[i]-bd[i]));
      hip=rv(0,AH+Math.max(drop[0],drop[1]),0);
      [1,-1].forEach((sd,i)=>{const h=rv(sd*hipW,hip.y,0), kn=radd(h,rv(0,-Math.cos(th[i]),Math.sin(th[i])),L1), an=radd(kn,rv(0,-Math.cos(th[i]-bd[i]),Math.sin(th[i]-bd[i])),L2), ft=radd(an,rv(0,-0.02*s/FL,1),FL); legs.push({h,kn,an,ft});});
    }
    const br=0.004*s*Math.sin(t*1.7);
    const chest=radd(radd(hip,up,TL),rv(0,br,0)), neck=radd(chest,up,NL);
    const A=o.__acts||[], look=A.find(a=>a.type==='look'&&a.w>0);
    let hd=up; if(look){const to=rnorm(rv(look.T.x-neck.x,look.T.y-neck.y,look.T.z-neck.z)); hd=rnorm(radd(up,to,0.35*look.w));}
    const head=radd(neck,hd,HR*0.95);
    let fwd=rv(0,-Math.sin(bend),Math.cos(bend)); if(look){const to=rnorm(rv(look.T.x-head.x,look.T.y-head.y,look.T.z-head.z)); fwd=rnorm(radd(rv(fwd.x*(1-look.w),fwd.y*(1-look.w),fwd.z*(1-look.w)),to,look.w));}
    P.anchors={head,chest}; P.joints={pelvis:hip,chest,neck,head,face:radd(head,fwd,HR)};
    ball(radd(hip,up,0.02*s),w*0.27,'body');           // pelvis
    ball(radd(hip,up,0.13*s),w*0.3,'body');            // belly
    bone(hip,chest,w*0.27,'body');                       // trunk
    bone(radd(chest,rv(1,0,0),-shW),radd(chest,rv(1,0,0),shW),0.05*s,'body'); // shoulders
    bone(chest,neck,0.035*s,'skin');
    ball(head,HR,'skin'); ball(radd(head,fwd,HR*0.97),0.022*s,'skin'); ball(radd(head,hd,HR*0.95),0.024*s,'dark'); // nose, topknot
    {const sv=rnorm(rv(fwd.y*hd.z-fwd.z*hd.y,fwd.z*hd.x-fwd.x*hd.z,fwd.x*hd.y-fwd.y*hd.x)); // face readable from front/back: dark hair on the back half, eyes
     ball(radd(radd(head,fwd,-HR*0.26),hd,HR*0.1),HR*0.93,'dark');
     [1,-1].forEach(e=>ball(radd(radd(radd(head,fwd,HR*0.8),hd,HR*0.2),sv,e*HR*0.38),0.017*s,'dark'));}
    legs.forEach((l,i)=>{const sx=i?'R':'L'; P.joints['hip'+sx]=l.h; P.joints['knee'+sx]=l.kn; P.joints['ankle'+sx]=l.an; P.joints['foot'+sx]=l.ft;});
    legs.forEach(l=>{bone(l.h,l.kn,0.06*s,'body'); bone(l.kn,l.an,0.045*s,'dark'); bone(l.an,l.ft,0.03*s,'dark'); ball(l.kn,0.045*s,'body');});
    [1,-1].forEach((sd,i)=>{
      const sh=radd(chest,rv(1,0,0),sd*shW); let el,wr;
      if(mode==='lotus'){wr=radd(legs[i].kn,rv(-sd*0.02*s,0.06*s,-0.01*s)); el=radd(radd(sh,rv((wr.x-sh.x)/2,(wr.y-sh.y)/2,(wr.z-sh.z)/2)),rv(sd*0.06*s,-0.01*s,-0.04*s));}
      else {const a=mode==='crouch'?0.6:-0.45*k*Math.sin(ph)*(i?-1:1), b=0.25+0.2*k+(mode==='crouch'?0.4:0);
        const dn=rv(0,-1,0); el=radd(sh,rv(sd*0.02,-Math.cos(a+bend*0.5),Math.sin(a+bend*0.5)),UA); wr=radd(el,rv(0,-Math.cos(a+b+bend*0.5),Math.sin(a+b+bend*0.5)),FA);}
      const act=A.find(a=>(a.type==='reach'||a.type==='pet')&&a.w>0&&(a.hand==='L'?1:a.hand==='R'?-1:(a.T.x>=0?1:-1))===sd);
      if(act){ let T=act.T; if(act.type==='pet') T=radd(T,rv(0,0.02*s*Math.abs(Math.sin(t*5)),0.05*s*Math.sin(t*5)));
        const W=act.w, goal=rv(wr.x+(T.x-wr.x)*W,wr.y+(T.y-wr.y)*W,wr.z+(T.z-wr.z)*W);
        const ik=rigIK(sh,goal,UA,FA,rnorm(rv(sd*0.6,-1,-0.4))); el=ik.el; wr=ik.wr; }
      bone(sh,el,0.045*s,'body'); bone(el,wr,0.038*s,'body'); ball(sh,0.05*s,'body'); ball(wr,0.035*s,'skin');
      if(P.anchors) P.anchors[sd>0?'handL':'handR']=wr;
      if(P.joints){const sx=sd>0?'L':'R'; P.joints['shoulder'+sx]=sh; P.joints['elbow'+sx]=el; P.joints['wrist'+sx]=wr;}
    });
  } else if(o.kind==='dog'){
    const s=o.h, L=o.d, W=o.w, lean=Math.max(0,Math.min(80,o.lean||0))*Math.PI/180, legH=0.56*s, bob=0.025*s*k*Math.abs(Math.sin(ph*2));
    const F=rv(0,legH+0.04*s+bob,0.3*L), R=rv(0,legH+0.01*s+bob,-0.3*L);
    bone(F,R,W*0.34,'body'); ball(F,W*0.4,'body'); ball(R,W*0.36,'body');
    const A=o.__acts||[], look=A.find(a=>a.type==='look'&&a.w>0);
    const nb=radd(F,rv(0,0.06*s,0.06*L)), a=0.75+lean*1.4; let nd=rv(0,Math.cos(a),Math.sin(a));
    if(look){const to=rnorm(rv(look.T.x-nb.x,look.T.y-nb.y,look.T.z-nb.z)); nd=rnorm(radd(nd,rnorm(radd(to,rv(0,0.8,0))),1.2*look.w));}
    const H=radd(nb,nd,0.28*s); P.anchors={head:radd(H,rv(0,0.09*s,-0.02*s)),back:radd(rv((F.x+R.x)/2,(F.y+R.y)/2,(F.z+R.z)/2),rv(0,W*0.35,0))};
    bone(nb,H,0.06*s,'body'); ball(H,0.1*s,'body');
    let sd=rnorm(rv(0,-0.3-0.9*(lean/1.4),1)); if(look){const to=rnorm(rv(look.T.x-H.x,look.T.y-H.y,look.T.z-H.z)); sd=rnorm(radd(sd,to,1.5*look.w));} const tip=radd(H,sd,0.17*s);
    bone(H,tip,0.045*s,'body'); ball(tip,0.025*s,'nose');
    [1,-1].forEach(x=>{const e0=radd(H,rv(x*0.055*s,0.06*s,-0.03*s)); bone(e0,radd(e0,rv(x*0.02*s,0.09*s,-0.01*s)),0.022*s,'dark');});
    [[1,F.z,0],[-1,F.z,Math.PI],[1,R.z,Math.PI],[-1,R.z,0]].forEach(([x,z,po],i)=>{
      const front=i<2, phs=ph+po, j=rv(x*W*0.36,legH+bob,z), oz=0.13*L*k*Math.sin(phs), lift=0.08*s*k*Math.max(0,Math.cos(phs));
      const paw=rv(x*W*0.36,0.025*s+lift,z+oz), mid=radd(rv((j.x+paw.x)/2,(j.y+paw.y)/2,(j.z+paw.z)/2),rv(0,0,front?0.03*s:-0.07*s));
      bone(j,mid,0.04*s,'body'); bone(mid,paw,0.03*s,'body'); ball(paw,0.032*s,'dark');
    });
    const wag=Math.sin(t*13)*0.75, T0=radd(R,rv(0,0.05*s,-0.05*L)), d1=rnorm(rv(Math.sin(wag)*0.6,0.75,-0.6)), T1=radd(T0,d1,0.17*s), T2=radd(T1,rnorm(radd(d1,rv(Math.sin(wag)*0.3,0.35,0.25))),0.15*s);
    bone(T0,T1,0.028*s,'body'); bone(T1,T2,0.02*s,'body');
  }
  return P;
}
function rigBush(o){ // static procedural twigs
  let seed=0; for(const ch of String(o.id||'b')) seed=(seed*31+ch.charCodeAt(0))>>>0;
  const rnd=()=>{seed=(seed*1664525+1013904223)>>>0; return seed/4294967296;};
  const B={bones:[],balls:[]}, R=(o.w||0.5)/2, H=o.h||0.45;
  const grow=(p,dir,len,r,depth)=>{
    const e=radd(p,dir,len); B.bones.push({a:p,b:e,r,c:'body'});
    if(depth<=0){ if(rnd()<0.85) B.balls.push({p:e,r:0.012+rnd()*0.012,c:'skin'}); return; }
    const n=2+(rnd()<0.4?1:0);
    for(let i=0;i<n;i++){const az=rnd()*Math.PI*2, sp=0.35+rnd()*0.45;
      const nd=rnorm(radd(dir,rv(Math.cos(az)*sp,0.05,Math.sin(az)*sp))); grow(radd(p,dir,len*(0.55+rnd()*0.4)),nd,len*(0.5+rnd()*0.25),r*0.6,depth-1);}
  };
  const stems=9+Math.floor(rnd()*5); // many thin twigs with dry leaves: reads as a bush even from 30 cm
  for(let i=0;i<stems;i++){const az=rnd()*Math.PI*2, out=0.25+rnd()*0.5;
    const d=rnorm(rv(Math.cos(az)*out*(R/H)*2.2,1,Math.sin(az)*out*(R/H)*2.2)); grow(rv(Math.cos(az)*0.03,0,Math.sin(az)*0.03),d,H*(0.45+rnd()*0.25),0.006,3);}
  return B;
}
/* three.js glue: one cylinder / sphere mesh per bone / ball, reused every frame */
function rigMats(o){
  const c=new THREE.Color(o.color||'#777'), dk=c.clone().multiplyScalar(0.55);
  return {body:M(o.color||'#777'), skin:o.kind==='bush'?M('#b39a5c'):M('#c9a98a'), dark:M('#'+dk.getHexString()), nose:M('#1d1a18')};
}
function buildRig(o,b){
  if(o.kind!=='person'&&o.kind!=='dog'&&o.kind!=='bush') return false;
  const mats=rigMats(o); b.userData.rig={kind:o.kind,mats,cyl:[],sph:[]};
  if(o.kind==='bush'){applyRig(b,rigBush(o)); b.userData.rig.static=true;}
  return true;
}
function applyRig(b,P){
  const R=b.userData.rig;
  while(R.cyl.length<P.bones.length){const m=new THREE.Mesh(new THREE.CylinderGeometry(1,1,1,10),R.mats.body); m.castShadow=true; m.receiveShadow=true; b.add(m); R.cyl.push(m);}
  while(R.sph.length<P.balls.length){const m=new THREE.Mesh(new THREE.SphereGeometry(1,14,10),R.mats.body); m.castShadow=true; m.receiveShadow=true; b.add(m); R.sph.push(m);}
  R.cyl.forEach((m,i)=>{const q=P.bones[i]; m.visible=!!q; if(!q) return;
    const d=new THREE.Vector3(q.b.x-q.a.x,q.b.y-q.a.y,q.b.z-q.a.z), len=Math.max(1e-4,d.length());
    m.material=R.mats[q.c]||R.mats.body; m.position.set((q.a.x+q.b.x)/2,(q.a.y+q.b.y)/2,(q.a.z+q.b.z)/2);
    m.quaternion.setFromUnitVectors(new THREE.Vector3(0,1,0),d.multiplyScalar(1/len)); m.scale.set(q.r,len,q.r);});
  R.sph.forEach((m,i)=>{const q=P.balls[i]; m.visible=!!q; if(!q) return; m.material=R.mats[q.c]||R.mats.body; m.position.set(q.p.x,q.p.y,q.p.z); m.scale.setScalar(q.r);});
}
function rigIK(S,T,a,b,pole){ // two-bone IK: shoulder S to target T, bend toward pole
  let d=rv(T.x-S.x,T.y-S.y,T.z-S.z), L=Math.hypot(d.x,d.y,d.z)||1e-4; const u=rv(d.x/L,d.y/L,d.z/L);
  L=Math.min(Math.max(L,Math.abs(a-b)+1e-3),a+b-1e-3);
  const ca=(a*a+L*L-b*b)/(2*a*L), sa=Math.sqrt(Math.max(0,1-ca*ca));
  const pd=pole.x*u.x+pole.y*u.y+pole.z*u.z, n=rnorm(rv(pole.x-u.x*pd,pole.y-u.y*pd,pole.z-u.z*pd));
  const el=rv(S.x+u.x*a*ca+n.x*a*sa, S.y+u.y*a*ca+n.y*a*sa, S.z+u.z*a*ca+n.z*a*sa);
  return {el, wr:rv(S.x+u.x*L,S.y+u.y*L,S.z+u.z*L)};
}
/** Фигура превиза в позе: o = {kind:'person'|'dog'|'bush', h, w, d, color, lean, hf, __acts}; локально x — левая
 *  сторона фигуры, y — вверх, z — вперёд (как у камеры GenStudio: объект смотрит на +Z). */
export function figure(o, t = 0, k = 0, ph = 0) {
  const b = new THREE.Group();
  if (!buildRig(o, b)) return null;
  if (!b.userData.rig.static) applyRig(b, rigPose(o, t, k, ph));
  const P = rigPose(o, t, k, ph); if (P.whole) b.rotation.x = P.whole * Math.PI / 180;
  b.userData.joints = P.joints || null; return b;
}
export { rigPose, rigIK, applyRig, buildRig };
