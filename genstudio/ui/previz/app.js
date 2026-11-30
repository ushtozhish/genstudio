// Порт «Превиз Omni» (tools/port_previz.py) — не править руками, правки — заплатками в порте.
(function(){
const RAD=Math.PI/180, DEG=180/Math.PI, ASPECT=16/9, KEY='previz-omni-abai-v1';
const $=s=>document.querySelector(s);
const norm=a=>((a+180)%360+360)%360-180;
const wrap360=a=>((a%360)+360)%360;
const clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
const smooth=u=>u*u*(3-2*u);
const fmt=(n,d=1)=>{const v=(Math.round(n*Math.pow(10,d))/Math.pow(10,d)).toFixed(d);return /^-0(\.0*)?$/.test(v)?v.slice(1):v.replace('-','−');};
const fmtEn=(n,d=1)=>fmt(n,d).replace('−','-');
const esc=s=>String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const hfov=f=>2*Math.atan(18/f)*DEG;
const vfov=f=>2*Math.atan(Math.tan(hfov(f)/2*RAD)/ASPECT)*DEG;

/* ---------- camera moves (names as in the Higgsfield camera guide) ---------- */
const MOVES={
  static:{name:'Static',ru:'Статика',unit:'',def:0,clause:()=>`Locked-off camera; composition fixed while the action unfolds.`},
  pan:{name:'Pan',ru:'Панорама',unit:'°',def:30,clause:a=>`Pan ${a>=0?'right':'left'} about ${Math.abs(a)}° at an even pace from a fixed position; keep the horizon level and settle on the end framing.`},
  tilt:{name:'Tilt',ru:'Тилт',unit:'°',def:15,clause:a=>`Tilt smoothly ${a>=0?'upward':'downward'} about ${Math.abs(a)}° from a fixed position; same camera height; stop on the end framing.`},
  pedestal:{name:'Pedestal / boom',ru:'Подъём / опускание',unit:'м',def:1.5,clause:a=>`${a>=0?'Raise':'Lower'} the camera vertically about ${fmtEn(Math.abs(a))} m at an even pace; lens level; finish on a ${a>=0?'higher':'lower'} view.`},
  dolly:{name:'Dolly in / out',ru:'Наезд / отъезд',unit:'м',def:1.5,clause:a=>`Dolly slowly ${a>=0?'forward':'backward'} about ${fmtEn(Math.abs(a))} m; focal length and camera height fixed; subject near centre.`},
  truck:{name:'Truck',ru:'Боковой проезд',unit:'м',def:2,clause:a=>`Truck ${a>=0?'right':'left'} about ${fmtEn(Math.abs(a))} m, parallel to the action, with foreground parallax.`},
  tracking:{name:'Tracking',ru:'Сопровождение',unit:'',def:0,clause:()=>`Track with the moving subject at a matching pace; steady distance, consistent framing.`},
  arc:{name:'Arc',ru:'Облёт по дуге',unit:'°',def:60,clause:a=>`Arc ${a>=0?'left':'right'} about ${Math.abs(a)}° around the subject at a steady distance; the subject stays still and centred.`},
  zoom:{name:'Zoom',ru:'Зум',unit:'мм',def:70,clause:(a,c)=>`${a>c.f?'Increase':'Decrease'} focal length smoothly from a fixed position (${c.f} to ${a} mm); finish on a ${a>c.f?'tighter':'wider'} frame of the subject.`},
  dollyzoom:{name:'Dolly zoom',ru:'Наезд с зумом (вертиго)',unit:'м',def:2,clause:()=>`Move the camera backwards while zooming in; keep the subject the same size in frame.`},
  handheld:{name:'Handheld',ru:'С рук',unit:'×',def:1,clause:()=>`Restrained handheld drift; subject clearly framed.`},
  roll:{name:'Roll',ru:'Вращение (roll)',unit:'°',def:15,clause:a=>`Slow ${a>=0?'clockwise':'counter-clockwise'} camera roll from a level frame, ending about ${Math.abs(a)}° off level.`},
  whip:{name:'Whip pan',ru:'Резкая панорама',unit:'°',def:90,clause:a=>`Whip pan ${a>=0?'right':'left'} with brief motion blur; settle on a sharp, readable final frame.`},
  pov:{name:'POV',ru:'Глазами персонажа (от первого лица)',unit:'',def:0,clause:(a,c)=>{const o=obj(c.pov),n=o?o.tag:'the character';return `First-person point-of-view shot through the eyes of ${n}: the camera IS ${n}'s eyes, at its eye height, moving exactly as ${n} moves, with the natural bounce of its gait; ${n} itself is never visible in frame.`;}},
  drone:{name:'Drone pull-back',ru:'Отлёт дроном',unit:'м',def:12,clause:()=>`Pull back and rise steadily, like a drone, then stop and hold on a high-angle extreme wide shot.`}
};
const POSES=[['Стоит',0,1],['Наклон вперёд',25,1],['Отклонился назад',-20,1],['Присел',0,0.62],['Сидит',-8,0.55],['Лежит на спине',-90,1],['Лежит лицом вниз',90,1]];
const END_POSES=[['stay','остаётся стоять',0,1],['back','падает на спину',-90,1],['front','падает лицом вниз',90,1],['sit','садится',-8,0.55],['knees','на колени',10,0.62]];

/* ---------- preset scene ---------- */
function preset(){return normalize({
  sun:{az:180,el:9},
  objects:[
    {id:'samrow',tag:'samovar stalls',label:'Ряд самоваров',kind:'box',x:-1.9,y:0.6,az:90,w:6.0,d:0.9,h:1.0,color:'#7a5a3e'},
    {id:'sam1',tag:'copper samovar',label:'Самовар 1',kind:'cyl',x:-1.75,y:-0.6,az:90,w:0.32,d:0.32,h:0.55,dz:1.0,color:'#b87333'},
    {id:'sam2',tag:'copper samovar',label:'Самовар 2',kind:'cyl',x:-1.75,y:1.6,az:90,w:0.32,d:0.32,h:0.55,dz:1.0,color:'#b87333'},
    {id:'saddles',tag:'hanging saddles',label:'Сёдла на жерди',kind:'box',x:-2.1,y:3.0,az:90,w:1.6,d:0.2,h:1.9,color:'#5a4632'},
    {id:'hstall',tag:"horse trader's stall",label:'Прилавок барышника',kind:'box',x:1.9,y:-2.5,az:270,w:2.2,d:0.9,h:0.9,color:'#6a4a36'},
    {id:'horse',tag:'horse',label:'Конь',kind:'horse',x:3.4,y:-1.2,az:180,w:0.6,d:2.2,h:1.6,color:'#3a2e26'},
    {id:'trader',tag:'old horse trader',label:'Барышник',kind:'person',x:1.25,y:-2.3,az:270,w:0.55,d:0.35,h:1.7,color:'#c9b48e'},
    {id:'abai',tag:'@Abai',label:'Абай',kind:'person',x:-0.5,y:3.0,az:180,w:0.62,d:0.42,h:1.78,color:'#24304a',
      keys:[{t:0,x:-0.5,y:3.0,az:180,lean:0,hf:1,dz:0},{t:2.3,x:-0.35,y:-1.9,az:180,lean:0,hf:1,dz:0},
            {t:3.3,x:-0.35,y:-1.9,az:180,lean:0,hf:1,dz:0},{t:3.9,x:-0.35,y:-1.9,az:95,lean:0,hf:1,dz:0},
            {t:6.7,x:-0.35,y:-1.9,az:95,lean:0,hf:1,dz:0},{t:7.9,x:-0.35,y:-1.9,az:180,lean:0,hf:1,dz:0}]}
  ],
  cams:[
    {id:'c1',name:'Шот 1 · общий, сопровождение',x:2.6,y:-4.6,z:1.5,mode:'target',target:'abai',thAuto:true,th:1.5,yaw:0,pitch:0,f:28,roll:0,move:'tracking',amt:0,t0:0,dur:3.3,
      act:'@Abai walks slowly along a row of copper samovars and hanging saddles, his breath visible in the cold air.',
      fin:"he stops beside the horse trader's stall and stands still"},
    {id:'c2',name:'Шот 2 · средний, кивок',x:0.3,y:-5.2,z:1.45,mode:'target',target:'abai',thAuto:true,th:1.5,yaw:0,pitch:0,f:24,roll:0,move:'dolly',amt:0.6,t0:3.3,dur:3.4,
      act:'The old horse trader in a sheepskin coat and fur hat looks up; @Abai turns to him and they exchange one slow, quiet nod.',
      fin:'both stand still while steam drifts between them'},
    {id:'c3',name:'Шот 3 · крупный, взгляд в степь',x:0.25,y:-3.3,z:1.62,mode:'target',target:'abai',thAuto:true,th:1.6,yaw:0,pitch:0,f:75,roll:0,move:'static',amt:0,t0:6.7,dur:3.3,
      act:'@Abai slowly turns his head toward the open steppe.',
      fin:'he holds a calm, focused gaze on the horizon'}
  ],
  omni:{
    char:'@Abai',
    anchors:'a heavyset stocky build, a round full face, a tight black topknot, a short black goatee, a hip-length dark navy quilted jacket reaching mid-thigh (never a long robe), a red cloth belt, wide dark trousers wrapped at the calves, soft black cloth shoes, a straw hat on his back, a katana with a plain dark scabbard and red-wrapped hilt at his left hip, a copper teapot in a leather pouch at the back of his right hip. He is bareheaded and never wears a fur hat or sheepskin coat — those belong only to the merchants around him',
    setting:'An 18th-century Kazakh steppe market at early morning, late autumn. Frozen bare brown earth with thin hoarfrost crystals on the ground, stalls and felt awnings; no snow. Merchants in sheepskin coats and fur hats, steam from copper samovars, the open steppe beyond the market. Natural, muted earthy color, subtle film grain.',
    audio:'crunch of frost underfoot, murmur of the market, a horse snorting, the hiss of samovars',
    extra:'No snow.',
    crop:true
  },
  line:{a:'abai',b:'trader'},
  sel:{type:'cam',id:'c1'},
  active:'c1',
  T:1.0,
  montage:true
});}
function normalize(d){
  d.sun=d.sun||{az:0,el:8};
  d.objects=(d.objects||[]).map(o=>Object.assign({lean:0,hf:1,dz:0},o,{keys:(o.keys||[]).slice().sort((a,b)=>a.t-b.t)}));
  let t=0;
  d.cams=(d.cams||[]).map(c=>{const n=Object.assign({roll:0,move:'static',amt:0,thAuto:true,th:1.5,yaw:0,pitch:0,f:35,z:1.6,mode:'free',target:'',dur:3},c); if(n.t0===undefined) n.t0=t; t=n.t0+n.dur; if(!MOVES[n.move]) n.move='static'; return n;});
  d.line=d.line||{a:'',b:''};
  d.omni=Object.assign({char:'@Abai',anchors:'',setting:'',audio:'',extra:'No snow.',crop:true},d.omni||{});
  d.cams.forEach(c=>{if(c.act==null)c.act='';if(c.fin==null)c.fin='';if(c.ax==null)c.ax=0;if(!c.dof)c.dof='deep';if(c.focus==null)c.focus='';if(c.rackTo==null)c.rackTo='';if(c.rackAt==null)c.rackAt=1;if(c.pov==null)c.pov='';});
  d.lines=Array.isArray(d.lines)?d.lines:[];
  if(typeof d.T!=='number') d.T=0;
  if(!d.active&&d.cams[0]) d.active=d.cams[0].id;
  return d;
}

let S=null;
try{S=JSON.parse(localStorage.getItem(KEY));}catch(e){}
if(!S||!Array.isArray(S.objects)||!Array.isArray(S.cams)) S=preset(); else S=normalize(S);
let saveTimer=0;
function save(){clearTimeout(saveTimer);saveTimer=setTimeout(()=>{try{localStorage.setItem(KEY,JSON.stringify(S));}catch(e){}},250);window.__gsChanged&&window.__gsChanged();}
const obj=id=>S.objects.find(o=>o.id===id);
const camBy=id=>S.cams.find(c=>c.id===id);
const activeCam=()=>camBy(S.active)||S.cams[0];
let uid=Math.floor(Math.random()*1e5);
const newId=p=>p+(uid++).toString(36);
const selected=()=>S.sel?(S.sel.type==='obj'?obj(S.sel.id):camBy(S.sel.id)):null;
function totalT(){let m=1;S.cams.forEach(c=>m=Math.max(m,c.t0+c.dur));S.objects.forEach(o=>o.keys.forEach(k=>m=Math.max(m,k.t)));return Math.ceil(m*2)/2;}

/* ---------- objects over time ---------- */
const ANIM=['x','y','az','lean','hf','dz'];
const pickK=k=>({x:k.x,y:k.y,az:k.az,lean:k.lean,hf:k.hf,dz:k.dz});
function evalObj(o,t){
  const r=Object.assign({},o,{x:o.x,y:o.y,az:o.az,lean:o.lean||0,hf:o.hf==null?1:o.hf,dz:o.dz||0});
  const K=o.keys; if(!K||!K.length) return r;
  if(t<=K[0].t) return Object.assign(r,pickK(K[0]));
  if(t>=K[K.length-1].t) return Object.assign(r,pickK(K[K.length-1]));
  let a=K[0],b=K[1];
  for(let i=0;i<K.length-1;i++){if(t>=K[i].t&&t<=K[i+1].t){a=K[i];b=K[i+1];break;}}
  const e=smooth((t-a.t)/((b.t-a.t)||1));
  ANIM.forEach(k=>{r[k]=k==='az'?wrap360(a.az+norm(b.az-a.az)*e):a[k]+(b[k]-a[k])*e;});
  return r;
}
const sceneAt=t=>S.objects.map(o=>evalObj(o,t));
const objAt=(id,t)=>{const o=obj(id);return o?evalObj(o,t):null;};
const dir=az=>({x:Math.sin(az*RAD),y:Math.cos(az*RAD)});
function eyePoint(o){
  if(o.kind==='person'){const L=0.92*o.h*o.hf, d=dir(o.az), s=Math.sin(o.lean*RAD);return {x:o.x+d.x*L*s,y:o.y+d.y*L*s,z:o.dz+L*Math.cos(o.lean*RAD)};}
  return {x:o.x,y:o.y,z:o.dz+o.h*(/^(horse|dog)$/.test(o.kind)?0.85:0.6)};
}
function corners(o){
  const f=dir(o.az), r={x:Math.cos(o.az*RAD),y:-Math.sin(o.az*RAD)}, out=[];
  const lean=o.kind==='person'?o.lean*RAD:0, hf=o.kind==='person'?o.hf:1, H=o.h*hf;
  [-1,1].forEach(a=>[-1,1].forEach(b=>[0,H].forEach(z=>{
    const rr=a*o.w/2, ff0=b*o.d/2;
    const up=z*Math.cos(lean)-ff0*Math.sin(lean), ff=z*Math.sin(lean)+ff0*Math.cos(lean);
    out.push([o.x+r.x*rr+f.x*ff,o.y+r.y*rr+f.y*ff,o.dz+Math.max(0,up)]);})));
  return out;
}
function poseWords(o){
  if(o.kind!=='person') return ['',''];
  const l=o.lean,h=o.hf;
  if(l<=-60) return ['lying on his back','лежит на спине'];
  if(l>=60) return ['lying face down','лежит лицом вниз'];
  if(h<0.72) return l<-4?['sitting','сидит']:['crouching','присел'];
  if(l>12) return ['leaning forward','наклон вперёд'];
  if(l<-12) return ['leaning back, off balance','отклонился назад'];
  return ['standing','стоит'];
}

/* ---------- camera over time ---------- */
const CK=['x','y','z','f','roll','yaw','pitch','ax','th'];
function camBase(c,t){
  const K=c.keys; if(!K||!K.length) return c;
  const r=t-c.t0, o=Object.assign({},c);
  let a=K[0], b=K[K.length-1];
  if(r<=a.r){CK.forEach(k=>{if(a[k]!=null)o[k]=a[k];});return o;}
  if(r>=b.r){CK.forEach(k=>{if(b[k]!=null)o[k]=b[k];});return o;}
  for(let i=0;i<K.length-1;i++){if(r>=K[i].r&&r<=K[i+1].r){a=K[i];b=K[i+1];break;}}
  const u=smooth((r-a.r)/Math.max(1e-6,b.r-a.r));
  CK.forEach(k=>{if(a[k]==null||b[k]==null)return; let d=b[k]-a[k]; if(k==='yaw'){d=((d%360)+540)%360-180;} o[k]=a[k]+d*u; if(k==='yaw')o[k]=wrap360(o[k]);});
  return o;
}
let AUTOKEY=false; try{AUTOKEY=localStorage.getItem('previz-omni-autokey')==='1';}catch(e){}
function camKeyAt(c,t,create){
  c.keys=c.keys||[]; const r=+(t-c.t0).toFixed(2);
  let k=c.keys.find(k=>Math.abs(k.r-r)<0.04);
  if(!k&&create){const B=camBase(c,t); k={r}; CK.forEach(n=>{k[n]=B[n]==null?0:+(+B[n]).toFixed(3);}); c.keys.push(k); c.keys.sort((a,b)=>a.r-b.r);}
  return k;
}
function setCam(c,k,v){
  if(!CK.includes(k)){c[k]=v;return;}
  const inShot=S.T>=c.t0-0.001&&S.T<=c.t0+c.dur+0.001;
  if(AUTOKEY&&inShot){camKeyAt(c,S.T,true)[k]=v;return;}
  if(c.keys&&c.keys.length){
    const cur=camBase(c,S.T)[k]; let d=v-cur; if(k==='yaw')d=((d%360)+540)%360-180;
    c.keys.forEach(K=>{if(K[k]!=null)K[k]=k==='yaw'?wrap360(K[k]+d):K[k]+d;}); c[k]=k==='yaw'?wrap360((+c[k]||0)+d):(+c[k]||0)+d; return;
  }
  c[k]=v;
}
function aimPoint(c,t){const o=objAt(c.target,t); if(!o) return null; const e=eyePoint(o); return {x:e.x,y:e.y,z:c.thAuto?e.z:c.th};}
function lookAngles(s,p){const dx=p.x-s.x,dy=p.y-s.y,dz=p.z-s.z;return {yaw:wrap360(Math.atan2(dx,dy)*DEG),pitch:Math.atan2(dz,Math.hypot(dx,dy))*DEG};}
function camState(c,t){
  if(window.__GS_STILLS) t=c.t0;
  c=camBase(c,t);
  const u=c.dur>0?clamp((t-c.t0)/c.dur,0,1):0, e=smooth(u);
  const ew=u<0.35?0:u>0.65?1:smooth((u-0.35)/0.3);
  const s={x:c.x,y:c.y,z:c.z,f:c.f,roll:c.roll||0};
  const tgt=c.mode==='target'&&obj(c.target);
  const off=P=>{if(!P||!c.ax)return P;const dx=P.x-s.x,dy=P.y-s.y,l=Math.hypot(dx,dy)||1;return {x:P.x+dy/l*c.ax,y:P.y-dx/l*c.ax,z:P.z};};
  const T0=off(tgt?aimPoint(c,c.t0):null), Tt=off(tgt?aimPoint(c,t):null);
  const base=tgt?lookAngles(s,T0):{yaw:c.yaw,pitch:c.pitch};
  let yaw=base.yaw,pitch=base.pitch, aim=tgt?Tt:null;
  const fh={x:Math.sin(base.yaw*RAD),y:Math.cos(base.yaw*RAD)}, rt={x:Math.cos(base.yaw*RAD),y:-Math.sin(base.yaw*RAD)};
  const a=+c.amt||0;
  switch(c.move){
    case 'pan': yaw+=a*e; aim=null; break;
    case 'tilt': pitch+=a*e; aim=null; break;
    case 'whip': yaw+=a*ew; aim=null; break;
    case 'pedestal': s.z+=a*e; break;
    case 'dolly': s.x+=fh.x*a*e; s.y+=fh.y*a*e; break;
    case 'truck': s.x+=rt.x*a*e; s.y+=rt.y*a*e; break;
    case 'tracking': if(tgt){s.x+=Tt.x-T0.x; s.y+=Tt.y-T0.y;} else {s.x+=fh.x*2*e; s.y+=fh.y*2*e;} break;
    case 'arc': {const C=tgt?Tt:{x:c.x+fh.x*3,y:c.y+fh.y*3,z:c.z};
      const vx=s.x-C.x,vy=s.y-C.y,r=Math.hypot(vx,vy),az=Math.atan2(vx,vy)*DEG+a*e;
      s.x=C.x+Math.sin(az*RAD)*r; s.y=C.y+Math.cos(az*RAD)*r; aim=C; break;}
    case 'zoom': s.f=c.f+((a||c.f)-c.f)*e; break;
    case 'dollyzoom': {const d0=tgt?Math.hypot(T0.x-c.x,T0.y-c.y):4; s.x-=fh.x*a*e; s.y-=fh.y*a*e; s.f=c.f*(d0+a*e)/Math.max(0.3,d0); break;}
    case 'roll': s.roll+=a*e; break;
    case 'pov': {const o=sceneAt(t).find(q=>q.id===c.pov); if(!o) break;
      const ep=eyePoint(o), hd=dir(o.az), fw=o.kind==='person'?0.1:o.d*0.5;
      s.x=ep.x+hd.x*fw; s.y=ep.y+hd.y*fw; s.z=ep.z;
      const o2=sceneAt(Math.max(0,t-0.1)).find(q=>q.id===c.pov), sp=o2?Math.hypot(o.x-o2.x,o.y-o2.y)/0.1:0, k=Math.min(1,sp/2.5);
      s.z+=0.03*k*Math.sin(t*14); s.roll+=1.5*k*Math.sin(t*7);
      if(c.mode==='target'&&tgt&&c.target!==c.pov){aim=Tt;}
      else {yaw=o.az+0.8*k*Math.sin(t*7); pitch=(c.mode==='free'?(+c.pitch||-6):-6)+1.5*k*Math.sin(t*14); aim=null;}
      break;}
    case 'drone': s.x-=fh.x*a*e; s.y-=fh.y*a*e; s.z+=a*0.6*e; if(!tgt) pitch-=25*e; break;
  }
  if(aim){const l=lookAngles(s,aim);yaw=l.yaw;pitch=l.pitch;}
  if(c.move==='handheld'){const k=a||1;s.x+=0.025*k*Math.sin(t*1.7);s.z+=0.02*k*Math.sin(t*2.3+1);yaw+=0.8*k*Math.sin(t*1.3)+0.3*k*Math.sin(t*3.1);pitch+=0.5*k*Math.sin(t*1.9+1);s.roll+=0.7*k*Math.sin(t*1.1);}
  s.yaw=wrap360(yaw); s.pitch=clamp(pitch,-89,89); s.u=u;
  return s;
}

/* ---------- three.js ---------- */
const view=$('#view'), labels=$('#labels');
let has3D=typeof THREE!=='undefined', renderer,scene,tcam,objGroup,sunL,sunDisc;
const meshCache={};
if(has3D){
  try{
    renderer=new THREE.WebGLRenderer({antialias:true,preserveDrawingBuffer:true}); renderer.outputColorSpace=THREE.LinearSRGBColorSpace;
    renderer.shadowMap.enabled=true; renderer.shadowMap.type=THREE.PCFSoftShadowMap;
    view.insertBefore(renderer.domElement,view.firstChild);
    scene=new THREE.Scene();
    scene.background=new THREE.Color('#a7b6c2'); scene.fog=new THREE.Fog('#a7b6c2',30,120);
    scene.add(new THREE.HemisphereLight('#cdd9e2','#545a5f',0.6*Math.PI));
    sunL=new THREE.DirectionalLight('#ffe0b2',1.5*Math.PI); sunL.castShadow=true; sunL.shadow.mapSize.set(2048,2048);
    const sc=sunL.shadow.camera; sc.left=-22;sc.right=22;sc.top=22;sc.bottom=-22;sc.near=1;sc.far=160; sunL.shadow.bias=-0.0006;
    scene.add(sunL); scene.add(sunL.target);
    const ground=new THREE.Mesh(new THREE.PlaneGeometry(300,300),new THREE.MeshStandardMaterial({color:'#d2bd7e',roughness:1})); // dry steppe grass: clearly different from the road and the sky
    ground.rotation.x=-Math.PI/2; ground.receiveShadow=true; scene.add(ground);
    const grid=new THREE.GridHelper(40,40,'#6f7d88','#93a1ab'); grid.material.transparent=true; grid.material.opacity=.35; grid.position.y=0.003; scene.add(grid); window.__GRID=grid;
    sunDisc=new THREE.Mesh(new THREE.SphereGeometry(5,24,16),new THREE.MeshBasicMaterial({color:'#fff3da',fog:false})); scene.add(sunDisc);
    objGroup=new THREE.Group(); scene.add(objGroup);
    tcam=new THREE.PerspectiveCamera(40,ASPECT,0.05,500);
  }catch(e){has3D=false;}
}
if(!has3D){
  const d=document.createElement('div'); d.className='viewfail';
  d.textContent='3D-вид не запустился в этом браузере. План, анимация на плане, расчёты и строка для промпта работают.';
  view.appendChild(d);
}
function M(color,extra){return new THREE.MeshStandardMaterial(Object.assign({color,roughness:.85},extra||{}));}
function add(g,mesh,x,y,z){mesh.position.set(x||0,y||0,z||0);mesh.castShadow=true;mesh.receiveShadow=true;g.add(mesh);return mesh;}
function buildMesh(o){
  if(o.kind==='person'&&window.GSPose){const g=new THREE.Group(), b=window.GSPose.mesh(o); g.add(b); g.userData.body=b; b.userData.rig={gs:true}; return g;}
  const g=new THREE.Group(), b=new THREE.Group(), mat=M(o.color); g.add(b); g.userData.body=b;
  if(buildRig(o,b)) return g;
  if(o.kind==='box'&&o.w>6*o.d&&o.h<=3){ // a road: brown dirt with two wheel ruts, so it reads as a road, not as a stripe
    const tc=document.createElement('canvas'); tc.width=512; tc.height=256; const q=tc.getContext('2d');
    // a steppe two-track: pale dusty road, two dark wheel ruts, a strip of dry grass between them — unmistakably a road, not bare earth
    q.fillStyle='#b3a690'; q.fillRect(0,0,512,256); for(let i=0;i<2500;i++){q.fillStyle=Math.random()<.5?'rgba(90,75,60,.16)':'rgba(220,210,190,.18)'; q.fillRect(Math.random()*512,Math.random()*256,2+Math.random()*4,1+Math.random()*2);}
    [0.3,0.7].forEach(v=>{q.fillStyle='#5b4632'; q.fillRect(0,256*v-16,512,32); q.fillStyle='rgba(40,30,20,.5)'; q.fillRect(0,256*v-6,512,12);});
    q.fillStyle='#c9b47a'; q.fillRect(0,256*0.5-14,512,28); for(let i=0;i<400;i++){q.fillStyle='rgba(150,130,80,.5)'; q.fillRect(Math.random()*512,256*0.5-14+Math.random()*28,1,3+Math.random()*4);}
    const tex=new THREE.CanvasTexture(tc); tex.wrapS=THREE.RepeatWrapping; tex.repeat.set(Math.max(1,o.w/4),1);
    const top=new THREE.MeshStandardMaterial({map:tex,roughness:1}), side=M('#6e5236');
    add(b,new THREE.Mesh(new THREE.BoxGeometry(o.w,o.h,o.d),[side,side,top,side,side,side]),0,o.h/2,0);
  }else if(o.kind==='box'){
    add(b,new THREE.Mesh(new THREE.BoxGeometry(o.w,o.h,o.d),mat),0,o.h/2,0);
    add(b,new THREE.Mesh(new THREE.BoxGeometry(o.w*0.96,Math.min(0.1,o.h*0.15),0.02),M('#dfe6ea',{roughness:.6})),0,o.h*0.9,o.d/2+0.011);
  }else if(o.kind==='cyl'){
    add(b,new THREE.Mesh(new THREE.CylinderGeometry(o.w/2,o.w/2,o.h,20),mat),0,o.h/2,0);
  }else if(/^(horse|dog)$/.test(o.kind)){
    const bodyH=o.h*0.42, legH=o.h*0.45;
    add(b,new THREE.Mesh(new THREE.BoxGeometry(o.w,bodyH,o.d*0.72),mat),0,legH+bodyH/2,-o.d*0.04);
    [[-1,1],[1,1],[-1,-1],[1,-1]].forEach(([p,q])=>add(b,new THREE.Mesh(new THREE.CylinderGeometry(.05,.05,legH,8),mat),p*o.w*0.32,legH/2,q*o.d*0.28));
    const neck=add(b,new THREE.Mesh(new THREE.BoxGeometry(o.w*0.45,o.h*0.42,o.w*0.45),mat),0,o.h*0.86,o.d*0.34); neck.rotation.x=0.55;
    add(b,new THREE.Mesh(new THREE.BoxGeometry(o.w*0.42,o.w*0.42,o.d*0.24),mat),0,o.h*1.0,o.d*0.46);
  }else{
    const bodyH=o.h*0.8, r=o.h*0.068;
    add(b,new THREE.Mesh(new THREE.CylinderGeometry(o.w*0.36,o.w*0.46,bodyH,16),mat),0,bodyH/2,0);
    add(b,new THREE.Mesh(new THREE.BoxGeometry(o.w,0.1,o.d*0.8),mat),0,bodyH*0.95,0);
    add(b,new THREE.Mesh(new THREE.SphereGeometry(r,16,12),M('#c9a98a')),0,bodyH+r*1.15,0);
    const nose=add(b,new THREE.Mesh(new THREE.ConeGeometry(r*0.35,r*0.9,8),M('#e6ecef')),0,bodyH+r*1.15,r*1.1); nose.rotation.x=Math.PI/2;
  }
  return g;
}
function syncMeshes(objs){
  if(!has3D) return;
  const seen={};
  objs.forEach(o=>{
    const sig=[o.kind,o.w,o.d,o.h,o.color,o.pose?o.pose.sex+':'+o.pose.build:''].join('|');
    let c=meshCache[o.id];
    if(!c||c.sig!==sig){ if(c){objGroup.remove(c.g);c.g.traverse(m=>{if(m.geometry)m.geometry.dispose();if(m.material)m.material.dispose();});}
      c=meshCache[o.id]={sig,g:buildMesh(o)}; objGroup.add(c.g); }
    c.g.position.set(o.x,o.dz,-o.y); c.g.rotation.y=Math.PI-o.az*RAD;
    const b=c.g.userData.body;
    if(b.userData.rig) poseRig(b,o); else if(o.kind==='person'){b.rotation.x=o.lean*RAD; b.scale.y=o.hf;} else {b.rotation.x=0;b.scale.y=1;}
    seen[o.id]=1;
  });
  Object.keys(meshCache).forEach(id=>{if(!seen[id]){objGroup.remove(meshCache[id].g);delete meshCache[id];}});
}
function setupCam(cs){
  if(!tcam) return;
  tcam.fov=vfov(cs.f); tcam.aspect=ASPECT;
  tcam.position.set(cs.x,cs.z,-cs.y); tcam.up.set(0,1,0);
  const fx=Math.sin(cs.yaw*RAD)*Math.cos(cs.pitch*RAD), fy=Math.cos(cs.yaw*RAD)*Math.cos(cs.pitch*RAD), fz=Math.sin(cs.pitch*RAD);
  tcam.lookAt(cs.x+fx,cs.z+fz,-(cs.y+fy));
  tcam.rotateZ(-cs.roll*RAD);
  tcam.updateProjectionMatrix(); tcam.updateMatrixWorld();
}
function sunVec(){const a=S.sun.az*RAD,e=S.sun.el*RAD;return {x:Math.sin(a)*Math.cos(e),y:Math.cos(a)*Math.cos(e),z:Math.sin(e)};}
function sizeView(){ if(!has3D) return; const w=view.clientWidth||600; renderer.setPixelRatio(Math.min(window.devicePixelRatio||1,2)); renderer.setSize(w,Math.round(w/ASPECT),false); }
function viewCam(){
  if(S.montage){const c=S.cams.find(c=>S.T>=c.t0&&S.T<c.t0+c.dur)||S.cams.filter(c=>c.t0<=S.T).pop()||S.cams[0];return c;}
  return activeCam();
}
function render3D(){
  const c=viewCam(); if(!c) return;
  if(window.__GS_STILLS&&!S.montage&&Math.abs(S.T-(c.t0+0.001))>1e-6) S.T=c.t0+0.001;
  const cs=camState(c,S.T);
  $('#hud').textContent=`${c.name} · ${MOVES[c.move].name} · ${fmt(S.T,2)} с${c.dof==='shallow'?' · малая ГРИП':''}${obj(c.rackTo)&&S.T>=c.t0+(+c.rackAt||1)?' · фокус → '+obj(c.rackTo).tag:''}`;
  if(!has3D) return;
  const objs=sceneAt(S.T); syncMeshes(objs);
  Object.keys(meshCache).forEach(id=>{meshCache[id].g.visible=!(c.move==='pov'&&c.pov===id);});
  setupCam(cs);
  const s=sunVec(), d=new THREE.Vector3(s.x,s.z,-s.y);
  sunL.target.position.set(cs.x*0.5,0,-cs.y*0.5);
  sunL.position.copy(sunL.target.position).addScaledVector(d,70);
  sunDisc.position.copy(tcam.position).addScaledVector(d,190);
  renderer.render(scene,tcam);
  labels.innerHTML='';
  const W=view.clientWidth,H=view.clientHeight;
  objs.forEach(o=>{
    const top=o.kind==='person'?eyePoint(o):{x:o.x,y:o.y,z:o.dz+o.h};
    const p=new THREE.Vector3(top.x,top.z+0.2,-top.y), cs2=p.clone().applyMatrix4(tcam.matrixWorldInverse);
    if(cs2.z>-0.1) return; p.project(tcam);
    if(Math.abs(p.x)>1.02||Math.abs(p.y)>1.05) return;
    const el=document.createElement('div'); el.className='lbl'; el.textContent=o.tag;
    el.style.left=((p.x+1)/2*W)+'px'; el.style.top=((1-p.y)/2*H)+'px'; labels.appendChild(el);
  });
}

/* ---------- analysis ---------- */
const SIZE={ECU:['Extreme close-up','Деталь (ECU)'],CU:['Close-up','Крупный (CU)'],MCU:['Medium close-up','Средне-крупный (MCU)'],MS:['Medium shot','Средний (MS)'],COW:['Cowboy shot','Ковбойский'],MLS:['Medium long shot','Средне-общий (MLS)'],FS:['Full shot','В полный рост (FS)'],WS:['Wide shot','Общий (WS)'],EWS:['Extreme wide shot','Дальний общий (EWS)']};
function sizeKey(r){return r<0.15?'ECU':r<0.28?'CU':r<0.42?'MCU':r<0.6?'MS':r<0.75?'COW':r<0.92?'MLS':r<1.4?'FS':r<4.5?'WS':'EWS';}
function project(cs,x,y,z){
  const fw={x:Math.sin(cs.yaw*RAD)*Math.cos(cs.pitch*RAD),y:Math.cos(cs.yaw*RAD)*Math.cos(cs.pitch*RAD),z:Math.sin(cs.pitch*RAD)};
  let rt={x:fw.y,y:-fw.x,z:0}; const rl=Math.hypot(rt.x,rt.y)||1; rt.x/=rl;rt.y/=rl;
  const up={x:rt.y*fw.z-rt.z*fw.y,y:rt.z*fw.x-rt.x*fw.z,z:rt.x*fw.y-rt.y*fw.x};
  const v={x:x-cs.x,y:y-cs.y,z:z-cs.z};
  const depth=v.x*fw.x+v.y*fw.y+v.z*fw.z;
  let sx=v.x*rt.x+v.y*rt.y+v.z*rt.z, sy=v.x*up.x+v.y*up.y+v.z*up.z;
  const r=cs.roll*RAD, rx=sx*Math.cos(r)-sy*Math.sin(r), ry=sx*Math.sin(r)+sy*Math.cos(r);
  const th=Math.tan(hfov(cs.f)/2*RAD), tv=Math.tan(vfov(cs.f)/2*RAD);
  return {depth,x:depth>0?rx/(depth*th):(rx>0?9:-9),y:depth>0?ry/(depth*tv):0};
}
function analyze(c,t){
  const cs=camState(c,t), objs=sceneAt(t).filter(o=>!(c.move==='pov'&&c.pov===o.id));
  const items=objs.map(o=>{
    let minx=9,maxx=-9,miny=9,maxy=-9,any=false;
    corners(o).forEach(p=>{const q=project(cs,p[0],p[1],p[2]); if(q.depth>0.05){any=true;minx=Math.min(minx,q.x);maxx=Math.max(maxx,q.x);miny=Math.min(miny,q.y);maxy=Math.max(maxy,q.y);}});
    const vis=any&&maxx>-1&&minx<1&&maxy>-1&&miny<1;
    const ep=eyePoint(o), ctr=project(cs,(o.x+ep.x)/2,(o.y+ep.y)/2,(o.dz+ep.z)/2);
    return {o,vis,cx:ctr.depth>0?ctr.x:(minx+maxx)/2,depth:ctr.depth,minx,maxx};
  });
  let subj=null;
  if(c.mode==='target'&&obj(c.target)) subj=items.find(i=>i.o.id===c.target);
  if(!subj){const vis=items.filter(i=>i.vis), pref=vis.filter(i=>i.o.kind==='person'||/^(horse|dog)$/.test(i.o.kind)), pool=pref.length?pref:vis; pool.sort((a,b)=>Math.abs(a.cx)-Math.abs(b.cx)); subj=pool[0]||null;}
  const res={c,cs,items,subj,t,hf:hfov(cs.f),vf:vfov(cs.f)};
  if(subj){
    const s=subj.o, ep=eyePoint(s);
    const dh=Math.hypot(cs.x-ep.x,cs.y-ep.y), d3=Math.hypot(dh,cs.z-ep.z);
    res.sizeK=sizeKey(2*d3*Math.tan(res.vf/2*RAD)/Math.max(0.2,s.h*(s.kind==='person'?s.hf:1)));
    res.dist=Math.hypot(cs.x-s.x,cs.y-s.y); res.d3=d3;
    res.rel=norm(Math.atan2(cs.x-s.x,cs.y-s.y)*DEG-s.az);
    res.elev=Math.atan2(cs.z-ep.z,dh)*DEG;
    res.subjSun=norm(S.sun.az-s.az);
  }
  res.sunRel=norm(S.sun.az-cs.yaw);
  const A=objs.find(o=>o.id===S.line.a),B=objs.find(o=>o.id===S.line.b);
  if(A&&B&&A.id!==B.id){
    const cr=(B.x-A.x)*(cs.y-A.y)-(B.y-A.y)*(cs.x-A.x), pd=Math.abs(cr)/(Math.hypot(B.x-A.x,B.y-A.y)||1);
    res.side=pd<0.6?'0':cr>0?'+':'−';
    const ia=items.find(i=>i.o.id===A.id), ib=items.find(i=>i.o.id===B.id);
    if(ia.vis&&ib.vis) res.lineOrder=ia.cx<ib.cx?[A,B]:[B,A];
  }
  return res;
}
function angleTerms(r){
  const a=Math.abs(r.rel), side=r.rel>=0?'right':'left', sideRu=r.rel>=0?'справа':'слева', t=r.subj.o.tag, p=r.subj.o.kind==='person';
  if(a<=15) return [p?`frontal view of ${t}, facing camera`:`facing ${t} straight on`,'фронтально'];
  if(a<=60) return [`three-quarter front view of ${t}, from ${t}'s ${side}`,`три четверти ${sideRu}`];
  if(a<=110) return [p?`side view, ${t} in profile, camera at ${t}'s ${side}`:`side view of ${t}, from its ${side} end`,`профиль ${sideRu}`];
  if(a<=155) return [p?`rear three-quarter view over ${t}'s ${side} shoulder`:`rear three-quarter view of ${t} from the ${side}`,`со спины через ${r.rel>=0?'правое':'левое'} плечо`];
  return [`from directly behind ${t}`,'строго сзади'];
}
function elevTerms(r){
  const e=r.elev, low=r.cs.z<0.45; let en,ru;
  if(e>70){en='overhead, looking straight down';ru='сверху (overhead)';}
  else if(e>30){en='steep high angle, looking down';ru='крутой верхний';}
  else if(e>10){en='high angle, looking down';ru='верхний (high angle)';}
  else if(e>-8){en='eye level';ru='на уровне глаз';}
  else if(e>-30){en='low angle, looking up';ru='нижний (low angle)';}
  else {en='very low angle, looking steeply up';ru='очень низкий';}
  if(low){en+=', camera near the ground';ru+=', камера у земли';}
  const rl=Math.abs(r.cs.roll);
  if(rl>=4){en+=`, Dutch angle with the horizon tilted about ${Math.round(rl)}°${rl>=10?' (clearly diagonal)':''}`;ru+=`, завал ${Math.round(rl)}°`;}
  return [en,ru];
}
function lightTerms(r){
  const d=r.sunRel, a=Math.abs(d), low=S.sun.el<15;
  if(a<=35) return [`Shooting toward the ${low?'low ':''}sun: backlight, silhouettes and rim light, ${low?'long shadows toward camera':'short shadows'}.`,'контровой: камера смотрит на солнце'];
  if(a>=145) return [`Sun behind camera: frontal light, ${low?'long ':''}shadows fall away from camera.`,'фронтальный: солнце за камерой'];
  const s=d>0?'right':'left', o=d>0?'left':'right';
  return [`Sun from screen ${s}: side light${low?', low sun, long shadows':''}, shadows fall toward screen ${o}.`,`боковой: солнце ${d>0?'справа':'слева'} в кадре`];
}
function frameList(r){
  const ds=r.subj?r.subj.depth:5;
  return r.items.filter(i=>i.vis).sort((a,b)=>a.cx-b.cx).map(i=>{
    const depth=i.depth<ds-1.2?'foreground':i.depth>ds+1.2?'background':'midground';
    const pos=i.cx<-0.33?'screen left':i.cx>0.33?'screen right':'centre';
    const edge=i.minx<-1&&i.maxx>1?', fills the frame':i.minx<-1?', cut by the left edge':i.maxx>1?', cut by the right edge':'';
    return {i,depth,pos,edge};
  });
}
function blocking(c){
  const t0=c.t0,t1=c.t0+c.dur, cs=camState(c,t0), fw={x:Math.sin(cs.yaw*RAD),y:Math.cos(cs.yaw*RAD)}, rt={x:fw.y,y:-fw.x};
  const en=[],ru=[];
  S.objects.forEach(o=>{
    if(!o.keys.length) return;
    const a=evalObj(o,t0), b=evalObj(o,t1);
    const dx=b.x-a.x, dy=b.y-a.y, dist=Math.hypot(dx,dy), turn=norm(b.az-a.az), pa=poseWords(a), pb=poseWords(b), dzc=b.dz-a.dz;
    if(dist<0.2&&Math.abs(turn)<20&&pa[0]===pb[0]&&Math.abs(dzc)<0.2) return;
    const inK=o.keys.filter(k=>k.t>t0-1e-3&&k.t<t1+1e-3);
    const from=inK.length?Math.max(0,inK[0].t-t0):0, to=inK.length?Math.min(c.dur,inK[inK.length-1].t-t0):c.dur;
    const lat=dx*rt.x+dy*rt.y, dep=dx*fw.x+dy*fw.y, w=[],wr=[];
    if(dep>0.3){w.push('away from camera');wr.push('от камеры');} else if(dep<-0.3){w.push('toward camera');wr.push('к камере');}
    if(lat>0.3){w.push('toward screen right');wr.push('вправо по кадру');} else if(lat<-0.3){w.push('toward screen left');wr.push('влево по кадру');}
    const pe=[],pr=[];
    if(dist>=0.2){pe.push(`moves about ${fmtEn(dist)} m${w.length?' '+w.join(' and '):''}`); pr.push(`смещается на ${fmt(dist)} м${wr.length?' '+wr.join(' и '):''}`);}
    if(Math.abs(turn)>=20){pe.push(`turns about ${Math.round(Math.abs(turn))}° to ${turn>0?'his right':'his left'}`); pr.push(`поворачивается на ${Math.round(Math.abs(turn))}°`);}
    if(dzc>=0.2){pe.push(`ends raised about ${fmtEn(b.dz)} m above the ground`); pr.push(`оказывается на ${fmt(b.dz)} м над землёй`);}
    if(pa[0]!==pb[0]&&pb[0]){pe.push(`ends ${pb[0]}`); pr.push(`в конце ${pb[1]}`);}
    en.push(`${o.tag} ${pe.join(', ')} (${fmtEn(from)}–${fmtEn(to)} s into the shot).`);
    ru.push(`${o.tag}: ${pr.join(', ')} (${fmt(from)}–${fmt(to)} с от начала шота)`);
  });
  return {en,ru};
}
function promptLine(c){
  const r=analyze(c,c.t0);
  if(!r.subj) return 'No object in frame at the start of the shot: turn the camera toward the action.';
  const [ang]=angleTerms(r),[el]=elevTerms(r),[li]=lightTerms(r), fl=frameList(r);
  const list=fl.map(f=>`${f.i.o.tag} (${f.pos}, ${f.depth}${f.edge})`).join(', ');
  let out=`${SIZE[r.sizeK][0]}, ${el}; ${ang}. Camera about ${fmtEn(r.dist)} m from ${r.subj.o.tag}, lens ${fmtEn(r.cs.z)} m above the ground, ${c.f} mm. Camera: ${MOVES[c.move].clause(+c.amt||0,c)}`;
  if(c.move!=='static'&&c.move!=='handheld'){
    const r1=analyze(c,c.t0+c.dur);
    if(r1.subj) out+=` Ends on: ${SIZE[r1.sizeK][0]}, ${elevTerms(r1)[0]}; ${angleTerms(r1)[0]}.`;
  }
  out+=` ${li} In frame at the start, left to right: ${list}.`;
  const b=blocking(c); if(b.en.length) out+=` Blocking: ${b.en.join(' ')}`;
  return out;
}

/* ---------- top view ---------- */
const tv=$('#top'), ctx=tv.getContext('2d');
let V={cx:-0.5,cy:0.5,s:34}, TW=0, TH=0;
const w2s=(x,y)=>[TW/2+(x-V.cx)*V.s,TH/2-(y-V.cy)*V.s];
const s2w=(px,py)=>[(px-TW/2)/V.s+V.cx,-(py-TH/2)/V.s+V.cy];
function hexA(h,a){const n=parseInt((h||'#888888').slice(1),16);return `rgba(${n>>16&255},${n>>8&255},${n&255},${a})`;}
function normLen(o){return (o.kind==='person'||o.kind==='cyl'?o.w/2:o.d/2)+0.6;}
function objHandle(o){const d=dir(o.az),L=normLen(o);return [o.x+d.x*L,o.y+d.y*L];}
function camHandle(cs){const d=dir(cs.yaw);return [cs.x+d.x*1.4,cs.y+d.y*1.4];}
function resizeTop(){const r=tv.getBoundingClientRect(), dpr=Math.min(window.devicePixelRatio||1,2); TW=r.width;TH=r.height; tv.width=Math.round(TW*dpr); tv.height=Math.round(TH*dpr); ctx.setTransform(dpr,0,0,dpr,0,0); drawTop();}
function fitAll(){
  const xs=[],ys=[]; S.objects.forEach(o=>{xs.push(o.x);ys.push(o.y);}); S.cams.forEach(c=>{xs.push(c.x);ys.push(c.y);});
  if(!xs.length||!TW) return;
  const minx=Math.min(...xs)-2,maxx=Math.max(...xs)+2,miny=Math.min(...ys)-2,maxy=Math.max(...ys)+2;
  V.cx=(minx+maxx)/2; V.cy=(miny+maxy)/2; V.s=Math.max(8,Math.min(120,Math.min(TW/(maxx-minx),TH/(maxy-miny)))); drawTop();
}
function drawTop(){
  if(!TW) return;
  const objs=sceneAt(S.T);
  ctx.clearRect(0,0,TW,TH); ctx.fillStyle='#151c23'; ctx.fillRect(0,0,TW,TH);
  const [x0,y1]=s2w(0,0),[x1,y0]=s2w(TW,TH);
  ctx.lineWidth=1;
  for(let x=Math.floor(x0);x<=x1;x++){const [px]=w2s(x,0);ctx.strokeStyle=x===0?'rgba(127,166,196,.45)':x%5===0?'rgba(230,236,239,.14)':'rgba(230,236,239,.05)';ctx.beginPath();ctx.moveTo(px+.5,0);ctx.lineTo(px+.5,TH);ctx.stroke();}
  for(let y=Math.floor(y0);y<=y1;y++){const [,py]=w2s(0,y);ctx.strokeStyle=y===0?'rgba(127,166,196,.45)':y%5===0?'rgba(230,236,239,.14)':'rgba(230,236,239,.05)';ctx.beginPath();ctx.moveTo(0,py+.5);ctx.lineTo(TW,py+.5);ctx.stroke();}
  ctx.font='10px "IBM Plex Mono",monospace'; ctx.fillStyle='rgba(138,148,156,.8)';
  for(let x=Math.ceil(x0/5)*5;x<=x1;x+=5){const [px]=w2s(x,0);ctx.fillText(fmt(x,0),px+3,TH-6);}
  for(let y=Math.ceil(y0/5)*5;y<=y1;y+=5){const [,py]=w2s(0,y);ctx.fillText(fmt(y,0),4,py-3);}

  const sd=dir(S.sun.az), cxp=TW/2, cyp=TH/2, R=Math.min(TW,TH)/2-22, sx=cxp+sd.x*R, sy=cyp-sd.y*R;
  ctx.strokeStyle='rgba(255,226,170,.35)'; ctx.setLineDash([3,5]); ctx.beginPath(); ctx.moveTo(cxp,cyp); ctx.lineTo(sx,sy); ctx.stroke(); ctx.setLineDash([]);
  ctx.fillStyle='#ffd99a'; ctx.beginPath(); ctx.arc(sx,sy,8,0,7); ctx.fill();
  ctx.font='11px "IBM Plex Mono",monospace'; ctx.textAlign=sd.x>0.3?'right':sd.x<-0.3?'left':'center';
  ctx.fillText(`солнце ${fmt(S.sun.az,0)}° / ${fmt(S.sun.el,0)}°`,sx-sd.x*14,sy+sd.y*16+(sd.y>0?10:-4)); ctx.textAlign='left';

  const A=objs.find(o=>o.id===S.line.a),B=objs.find(o=>o.id===S.line.b);
  if(A&&B&&A.id!==B.id){
    const dx=B.x-A.x,dy=B.y-A.y,L=Math.hypot(dx,dy)||1,ux=dx/L,uy=dy/L;
    const p1=w2s(A.x-ux*30,A.y-uy*30),p2=w2s(B.x+ux*30,B.y+uy*30);
    ctx.strokeStyle='rgba(217,180,92,.55)'; ctx.setLineDash([7,6]); ctx.beginPath(); ctx.moveTo(...p1); ctx.lineTo(...p2); ctx.stroke(); ctx.setLineDash([]);
    const nx=-uy,ny=ux,mx=(A.x+B.x)/2,my=(A.y+B.y)/2;
    ctx.fillStyle='rgba(217,180,92,.85)'; ctx.font='600 13px "IBM Plex Mono",monospace';
    const lp=w2s(mx+nx*1.1,my+ny*1.1), lm=w2s(mx-nx*1.1,my-ny*1.1);
    ctx.fillText('+',lp[0]-4,lp[1]+4); ctx.fillText('−',lm[0]-4,lm[1]+4);
  }

  S.objects.forEach(o=>{
    if(o.keys.length<2) return;
    const sel=S.sel&&S.sel.type==='obj'&&S.sel.id===o.id;
    ctx.strokeStyle=sel?'rgba(217,180,92,.8)':'rgba(217,180,92,.3)'; ctx.setLineDash([3,4]); ctx.beginPath();
    o.keys.forEach((k,i)=>{const p=w2s(k.x,k.y); i?ctx.lineTo(...p):ctx.moveTo(...p);}); ctx.stroke(); ctx.setLineDash([]);
    o.keys.forEach(k=>{const p=w2s(k.x,k.y); ctx.fillStyle=sel?'#d9b45c':'rgba(217,180,92,.45)'; ctx.fillRect(p[0]-3,p[1]-3,6,6);});
  });

  const vc=viewCam();
  S.cams.forEach(c=>{
    const cs=camState(c,c===vc?S.T:c.t0), h=hfov(cs.f)/2, [px,py]=w2s(cs.x,cs.y), L=9*V.s;
    const a1=(cs.yaw-h)*RAD,a2=(cs.yaw+h)*RAD, on=c===vc;
    ctx.fillStyle=on?'rgba(208,138,85,.16)':'rgba(127,166,196,.06)';
    ctx.strokeStyle=on?'rgba(208,138,85,.6)':'rgba(127,166,196,.28)';
    ctx.beginPath(); ctx.moveTo(px,py); ctx.lineTo(px+Math.sin(a1)*L,py-Math.cos(a1)*L); ctx.lineTo(px+Math.sin(a2)*L,py-Math.cos(a2)*L); ctx.closePath(); ctx.fill(); ctx.stroke();
    if(c.move!=='static'){
      ctx.strokeStyle=on?'rgba(208,138,85,.85)':'rgba(127,166,196,.5)'; ctx.setLineDash([2,3]); ctx.beginPath();
      for(let i=0;i<=24;i++){const s2=camState(c,c.t0+c.dur*i/24),p=w2s(s2.x,s2.y); i?ctx.lineTo(...p):ctx.moveTo(...p);} ctx.stroke(); ctx.setLineDash([]);
    }
  });

  [...objs].sort((a,b)=>b.w*b.d-a.w*a.d).forEach(o=>{
    const [px,py]=w2s(o.x,o.y), sel=S.sel&&S.sel.type==='obj'&&S.sel.id===o.id;
    ctx.save(); ctx.translate(px,py); ctx.rotate(o.az*RAD);
    ctx.fillStyle=hexA(o.color,.85); ctx.strokeStyle=sel?'#d08a55':'rgba(230,236,239,.5)'; ctx.lineWidth=sel?2:1;
    if(o.kind==='person'){
      const reach=o.h*o.hf*Math.sin(o.lean*RAD)*V.s, rad=Math.max(4,o.w/2*V.s);
      if(Math.abs(reach)>rad){ctx.lineCap='round';ctx.lineWidth=rad*1.6;ctx.strokeStyle=hexA(o.color,.85);ctx.beginPath();ctx.moveTo(0,0);ctx.lineTo(0,-reach);ctx.stroke();ctx.lineCap='butt';
        ctx.lineWidth=sel?2:1;ctx.strokeStyle=sel?'#d08a55':'rgba(230,236,239,.6)';ctx.beginPath();ctx.arc(0,-reach,rad*0.55,0,7);ctx.stroke();}
      else{ctx.beginPath();ctx.arc(0,0,rad,0,7);ctx.fill();ctx.stroke();}
    }
    else if(o.kind==='cyl'){ctx.beginPath();ctx.arc(0,0,Math.max(4,o.w/2*V.s),0,7);ctx.fill();ctx.stroke();}
    else{ctx.fillRect(-o.w/2*V.s,-o.d/2*V.s,o.w*V.s,o.d*V.s);ctx.strokeRect(-o.w/2*V.s,-o.d/2*V.s,o.w*V.s,o.d*V.s);
      ctx.strokeStyle='rgba(230,236,239,.95)';ctx.lineWidth=2.5;ctx.beginPath();ctx.moveTo(-o.w/2*V.s,-o.d/2*V.s);ctx.lineTo(o.w/2*V.s,-o.d/2*V.s);ctx.stroke();}
    const L=normLen(o)*V.s;
    ctx.strokeStyle=sel?'#d08a55':'rgba(230,236,239,.75)'; ctx.lineWidth=1.5;
    ctx.beginPath(); ctx.moveTo(0,0); ctx.lineTo(0,-L); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(-4,-L+7); ctx.lineTo(0,-L); ctx.lineTo(4,-L+7); ctx.stroke();
    ctx.fillStyle=sel?'#d08a55':'rgba(230,236,239,.85)'; ctx.beginPath(); ctx.arc(0,-L,sel?5.5:3.5,0,7); ctx.fill();
    ctx.restore();
    ctx.font=(sel?'600 ':'')+'11px "IBM Plex Sans",sans-serif'; ctx.fillStyle=sel?'#f3d2b8':'rgba(230,236,239,.9)'; ctx.textAlign='center';
    ctx.fillText(o.label+(o.kind==='person'&&poseWords(o)[1]!=='стоит'?' · '+poseWords(o)[1]:''),px,py+(o.kind==='person'||o.kind==='cyl'?o.w/2:Math.max(o.w,o.d)/2)*V.s+13); ctx.textAlign='left';
  });

  S.cams.forEach((c,idx)=>{
    const cs=camState(c,c===vc?S.T:c.t0),[px,py]=w2s(cs.x,cs.y), on=c===vc, sel=S.sel&&S.sel.type==='cam'&&S.sel.id===c.id;
    ctx.save(); ctx.translate(px,py); ctx.rotate(cs.yaw*RAD);
    ctx.fillStyle=on?'#d08a55':'#7fa6c4'; ctx.strokeStyle=sel?'#fff':'rgba(0,0,0,.5)'; ctx.lineWidth=sel?2:1;
    ctx.beginPath(); ctx.rect(-8,-6,16,14); ctx.fill(); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(-6,-6); ctx.lineTo(6,-6); ctx.lineTo(9,-12); ctx.lineTo(-9,-12); ctx.closePath(); ctx.fill(); ctx.stroke();
    ctx.restore();
    ctx.fillStyle='#12181e'; ctx.font='600 10px "IBM Plex Mono",monospace'; ctx.textAlign='center'; ctx.fillText(String(idx+1),px,py+4);
    ctx.fillStyle=on?'#f3d2b8':'rgba(127,166,196,.9)'; ctx.font='10px "IBM Plex Mono",monospace'; ctx.fillText(`h ${fmt(cs.z,1)} м`,px,py+22); ctx.textAlign='left';
    if(c.mode==='free'){const [hx,hy]=w2s(...camHandle(camState(c,c.t0)));ctx.fillStyle=on?'#d08a55':'#7fa6c4';ctx.beginPath();ctx.arc(hx,hy,sel?5.5:4,0,7);ctx.fill();}
  });

  const bar=V.s>=20?1:5; ctx.fillStyle='rgba(230,236,239,.8)'; ctx.fillRect(14,TH-30,bar*V.s,3);
  ctx.font='10px "IBM Plex Mono",monospace'; ctx.fillText(bar+' м',14,TH-36);
  ctx.fillStyle='rgba(138,148,156,.9)'; ctx.fillText(`t = ${fmt(S.T,2)} с`,TW-80,16);
}

/* ---------- editing with auto-keys ---------- */
function upsertKey(o,t){
  const cur=evalObj(o,t);
  let k=o.keys.find(k=>Math.abs(k.t-t)<0.04);
  if(!k){k=Object.assign({t:+t.toFixed(2)},pickK(cur));o.keys.push(k);o.keys.sort((a,b)=>a.t-b.t);}
  return k;
}
function setObj(o,k,v){ if(o.keys.length&&ANIM.includes(k)){upsertKey(o,S.T)[k]=v;} else o[k]=v; }

let drag=null;
function hit(px,py){
  {const sh=sunHandle(); if(Math.hypot(sh[0]-px,sh[1]-py)<=13) return {kind:'sun'};}
  const [wx,wy]=s2w(px,py), near=(x,y,r)=>{const [a,b]=w2s(x,y);return Math.hypot(a-px,b-py)<=r;};
  const objs=sceneAt(S.T), vc=viewCam(), sel=selected();
  if(sel&&S.sel.type==='obj'){const e=objs.find(o=>o.id===sel.id); if(e&&near(...objHandle(e),10)) return {kind:'rotObj',t:sel};}
  for(const c of S.cams){ if(c.mode==='free'&&near(...camHandle(camState(c,c.t0)),8)) return {kind:'rotCam',t:c}; }
  for(const c of S.cams){ const cs=camState(c,c===vc?S.T:c.t0); if(near(cs.x,cs.y,12)){const B=camBase(c,S.T); return {kind:'move',t:c,type:'cam',ox:wx-B.x,oy:wy-B.y};} }
  for(const e of objs){ if(near(...objHandle(e),7)) return {kind:'rotObj',t:obj(e.id)}; }
  const sorted=[...objs].sort((a,b)=>a.w*a.d-b.w*b.d);
  for(const o of sorted){
    const dx=wx-o.x,dy=wy-o.y,s=Math.sin(o.az*RAD),c=Math.cos(o.az*RAD), f=dx*s+dy*c, r=dx*c-dy*s, pad=Math.max(0.08,6/V.s);
    const hitIt=(o.kind==='person'||o.kind==='cyl')?Math.hypot(dx,dy)<=o.w/2+pad:(Math.abs(r)<=o.w/2+pad&&Math.abs(f)<=o.d/2+pad);
    if(hitIt) return {kind:'move',t:obj(o.id),type:'obj',ox:dx,oy:dy};
  }
  return null;
}
tv.addEventListener('pointerdown',e=>{
  const r=tv.getBoundingClientRect(), px=e.clientX-r.left, py=e.clientY-r.top;
  tv.setPointerCapture(e.pointerId);
  if(e.button===1||e.button===2){e.preventDefault(); drag={kind:'pan',sx:px,sy:py,cx:V.cx,cy:V.cy}; tv.style.cursor='grabbing'; return;}
  const h=hit(px,py);
  if(h&&h.kind==='sun'){drag=h;}
  else if(h){
    const type=h.kind==='rotCam'?'cam':h.kind==='rotObj'?'obj':h.type;
    if(!S.sel||S.sel.id!==h.t.id){S.sel={type,id:h.t.id}; if(type==='cam'){S.active=h.t.id;buildCamCtl();} buildInspector();}
    drag=Object.assign({},h);
  } else drag={kind:'pan',sx:px,sy:py,cx:V.cx,cy:V.cy};
  update();
});
tv.addEventListener('pointermove',e=>{
  const r=tv.getBoundingClientRect(), px=e.clientX-r.left, py=e.clientY-r.top;
  if(!drag){tv.style.cursor=hit(px,py)?'grab':'crosshair';return;}
  const [wx,wy]=s2w(px,py), snap=v=>Math.round(v*20)/20;
  if(drag.kind==='pan'){V.cx=drag.cx-(px-drag.sx)/V.s;V.cy=drag.cy+(py-drag.sy)/V.s;drawTop();return;}
  if(drag.kind==='sun'){S.sun.az=Math.round(wrap360(Math.atan2(px-TW/2,-(py-TH/2))*DEG));syncSun();update();return;}
  const t=drag.t;
  if(drag.kind==='move'){
    if(drag.type==='obj'){setObj(t,'x',snap(wx-drag.ox));setObj(t,'y',snap(wy-drag.oy));}
    else {setCam(t,'x',snap(wx-drag.ox));setCam(t,'y',snap(wy-drag.oy));}
  }
  if(drag.kind==='rotObj'){const e2=evalObj(t,S.T);setObj(t,'az',Math.round(wrap360(Math.atan2(wx-e2.x,wy-e2.y)*DEG)));}
  if(drag.kind==='rotCam'){const B=camBase(t,S.T); setCam(t,'yaw',Math.round(wrap360(Math.atan2(wx-B.x,wy-B.y)*DEG)));}
  update(); syncPanels();
});
const endDrag=()=>{if(drag&&drag.kind!=='pan'&&S.sel&&S.sel.type==='obj')buildInspector();drag=null;save();};
tv.addEventListener('pointerup',endDrag); tv.addEventListener('pointercancel',endDrag);
tv.addEventListener('wheel',e=>{
  e.preventDefault(); const r=tv.getBoundingClientRect(), px=e.clientX-r.left, py=e.clientY-r.top;
  const [wx,wy]=s2w(px,py); V.s=Math.max(6,Math.min(160,V.s*(e.deltaY<0?1.12:1/1.12)));
  const [nx,ny]=s2w(px,py); V.cx+=wx-nx; V.cy+=wy-ny; drawTop();
},{passive:false});
document.addEventListener('keydown',e=>{
  if(/INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName)) return;
  if(e.key===' '){e.preventDefault();togglePlay();return;}
  const t=selected(); if(!t) return;
  const isObj=S.sel.type==='obj', cur=isObj?evalObj(t,S.T):t, step=0.1; let used=true;
  const mv=(k,v)=>isObj?setObj(t,k,+v.toFixed(2)):(t[k]=+v.toFixed(2));
  if(e.key==='ArrowLeft') mv('x',cur.x-step);
  else if(e.key==='ArrowRight') mv('x',cur.x+step);
  else if(e.key==='ArrowUp') mv('y',cur.y+step);
  else if(e.key==='ArrowDown') mv('y',cur.y-step);
  else if(/^[qй]$/i.test(e.key)){ if(isObj) setObj(t,'az',wrap360(cur.az-5)); else {t.mode='free';t.yaw=wrap360(camState(t,t.t0).yaw-5);} }
  else if(/^[eу]$/i.test(e.key)){ if(isObj) setObj(t,'az',wrap360(cur.az+5)); else {t.mode='free';t.yaw=wrap360(camState(t,t.t0).yaw+5);} }
  else used=false;
  if(used){e.preventDefault(); update(); isObj?buildInspector():buildCamCtl(); save();}
});

/* ---------- widgets ---------- */
const num=(label,k,v,step)=>`<label class="f"><span>${label}</span><input id="f_${k}" data-k="${k}" type="number" step="${step||0.1}" value="${v}"></label>`;
const txt=(label,k,v)=>`<label class="f"><span>${label}</span><input id="f_${k}" data-k="${k}" type="text" value="${esc(v)}"></label>`;
const rng=(label,k,v,min,max,step,unit,dis)=>`<div class="rng"><span class="lab"><span>${label}</span><span>${unit||''}</span></span><input type="range" id="r_${k}" data-k="${k}" min="${min}" max="${max}" step="${step}" value="${v}" ${dis?'disabled':''} aria-label="${label}"><input type="number" id="n_${k}" data-k="${k}" min="${min}" max="${max}" step="${step}" value="${+(+v).toFixed(2)}" ${dis?'disabled':''} aria-label="${label}, число"></div>`;
function pairSync(root,el){root.querySelectorAll(`[data-k="${el.dataset.k}"]`).forEach(x=>{if(x!==el&&x.type!=='checkbox')x.value=el.value;});}

/* ---------- camera rig panel ---------- */
const camctl=$('#camctl');
function buildCamCtl(){
  const c=activeCam(); if(!c){camctl.innerHTML='';return;}
  const opts=S.objects.map(o=>`<option value="${o.id}"${c.target===o.id?' selected':''}>${esc(o.tag)}</option>`).join('');
  const mv=Object.entries(MOVES).map(([k,m])=>`<option value="${k}"${c.move===k?' selected':''}>${m.name} — ${m.ru}</option>`).join('');
  const M_=MOVES[c.move], free=c.mode==='free', cv=camBase(c,S.T);
  const amtRange=c.move==='zoom'?[12,200,1]:c.move==='handheld'?[0.2,3,0.1]:M_.unit==='°'?[-180,180,1]:[-30,30,0.1];
  camctl.innerHTML=`
   <div class="sec">
     <h3>Камера ${S.cams.indexOf(c)+1}</h3>
     ${txt('Название кадра','name',c.name)}
     <label class="f"><span>Пресет движения</span><select data-k="move" id="cm_move">${mv}</select></label>
     ${c.move==='pov'?`<label class="f"><span>Чьими глазами</span><select data-k="pov" id="cm_pov">${S.objects.map(o=>`<option value="${o.id}"${c.pov===o.id?' selected':''}>${esc(o.tag)}</option>`).join('')}</select></label><p class="hint">Камера сидит в глазах объекта и едет вместе с ним по его ключам; сам объект в кадре скрыт. Положение и высота ниже не действуют. «Куда смотрит»: цель — смотрит на неё; свободная или цель = он сам — смотрит по ходу движения.</p>`:''}
     ${M_.unit?rng(c.move==='zoom'?'Конечное фокусное':c.move==='handheld'?'Сила тряски':'Величина','amt',c.amt,amtRange[0],amtRange[1],amtRange[2],M_.unit):''}
     <div class="clause" id="cm_clause">${esc(M_.clause(+c.amt||0,c))}</div>
   </div>
   <div class="sec">
     <h3>Положение и оптика</h3>
     <div class="row2">${num('X, м','x',+(+cv.x).toFixed(2))}${num('Y, м','y',+(+cv.y).toFixed(2))}</div>
     ${rng('Высота камеры над землёй','z',+(+cv.z).toFixed(2),0.05,25,0.05,'м')}
     ${rng('Объектив','f',Math.round(cv.f),12,200,1,'мм')}
     ${rng('Завал камеры (Dutch angle)','roll',Math.round(cv.roll||0),-45,45,1,'°')}
   </div>
   <div class="sec">
     <h3>Куда смотрит</h3>
     <label class="f"><span>Режим</span><select data-k="mode" id="cm_mode"><option value="target"${!free?' selected':''}>Наведена на объект</option><option value="free"${free?' selected':''}>Свободная: азимут и наклон</option></select></label>
     ${free?`${rng('Азимут','yaw',Math.round(cv.yaw),0,359,1,'°')}${rng('Наклон вверх / вниз','pitch',Math.round(cv.pitch),-89,89,1,'°')}`:
     `<label class="f"><span>Цель</span><select data-k="target" id="cm_target">${opts}</select></label>
      <label class="chk"><input type="checkbox" data-k="thAuto" id="cm_thAuto"${c.thAuto?' checked':''}> Наводить на глаза цели (следит за позой)</label>
      ${rng('Высота точки наведения','th',+(+cv.th).toFixed(2),0,6,0.05,'м',c.thAuto)}
      ${rng('Сдвиг точки наведения вбок: + вправо, герой уходит влево в кадре','ax',+(+(cv.ax||0)).toFixed(2),-3,3,0.05,'м')}`}
   </div>
   <div class="sec">
     <h3>Время шота</h3>
     <div class="row2">${num('Начало шота, с','t0',c.t0,0.1)}${num('Длительность, с','dur',c.dur,0.1)}</div>
   </div>
   <div class="sec">
     <h3>Фокус</h3>
     <label class="f"><span>Глубина резкости</span><select data-k="dof" id="cm_dof"><option value="deep"${c.dof!=='shallow'?' selected':''}>Глубокая: всё резко</option><option value="shallow"${c.dof==='shallow'?' selected':''}>Малая: фон размыт</option></select></label>
     <label class="f"><span>Фокус на</span><select data-k="focus" id="cm_focus"><option value="">цель камеры</option>${S.objects.map(o=>`<option value="${o.id}"${c.focus===o.id?' selected':''}>${esc(o.tag)}</option>`).join('')}</select></label>
     <label class="f"><span>Перевод фокуса на</span><select data-k="rackTo" id="cm_rack"><option value="">без перевода</option>${S.objects.map(o=>`<option value="${o.id}"${c.rackTo===o.id?' selected':''}>${esc(o.tag)}</option>`).join('')}</select></label>
     ${num('Перевод фокуса на секунде шота','rackAt',c.rackAt==null?1:c.rackAt,0.1)}
   </div>
   <div class="sec">
     <h3>Кадр · что в кадре (для промпта)</h3>
     <label class="f"><span>Что происходит в шоте (англ., одно простое действие)</span><textarea id="cm_act" data-k="act" rows="3">${esc(c.act||'')}</textarea></label>
     <label class="f"><span>Финальное состояние к концу шота (англ.)</span><textarea id="cm_fin" data-k="fin" rows="2">${esc(c.fin||'')}</textarea></label>
     <p class="hint">Финал попадает в промт как «By X s …; X–Y s held still» — за секунду до склейки.</p>
     <div class="btnrow"><button id="cm_dup">Дублировать</button><button id="cm_del" class="danger"${S.cams.length<=1?' disabled':''}>Удалить</button></div>
     <button id="cm_seq">Поставить все шоты подряд</button>
     <p class="hint">Камера на плане рисуется в положении на текущий момент, пунктир — путь движения, подпись «h» — высота над землёй. Знак величины задаёт направление: + вправо, вверх, вперёд.</p>
   </div>`;
  $('#cm_dup').onclick=()=>{const n=JSON.parse(JSON.stringify(c));n.id=newId('c');n.name+=' (копия)';n.t0=+(c.t0+c.dur).toFixed(2);S.cams.push(n);S.active=n.id;S.sel={type:'cam',id:n.id};refreshAll();};
  $('#cm_del').onclick=()=>{if(S.cams.length<=1)return;S.cams=S.cams.filter(x=>x!==c);S.active=S.cams[0].id;S.sel={type:'cam',id:S.active};refreshAll();};
  $('#cm_seq').onclick=()=>{let t=0;S.cams.forEach(x=>{x.t0=+t.toFixed(2);t+=x.dur;});refreshAll();};
}
camctl.addEventListener('input',e=>{
  const el=e.target, k=el.dataset.k, c=activeCam(); if(!k||!c) return;
  let v=el.type==='checkbox'?el.checked:el.value;
  if(el.type==='number'||el.type==='range'){v=parseFloat(v); if(isNaN(v)) return; pairSync(camctl,el);}
  if(k==='mode'&&v==='free'){const cs=camState(c,c.t0);c.yaw=Math.round(cs.yaw);c.pitch=Math.round(cs.pitch);}
  if(k==='mode'&&v==='target'&&!obj(c.target)) c.target=(S.objects[0]||{}).id||'';
  if(k==='move') c.amt=MOVES[v].def;
  if(k==='move'&&v==='pov'&&!obj(c.pov)){const o=S.objects.find(o=>o.id!==c.target&&(o.kind==='person'||/^(horse|dog)$/.test(o.kind)))||S.objects[0]; c.pov=o?o.id:'';}
  if(k==='dur') v=Math.max(0.2,v);
  if(k==='t0') v=Math.max(0,v);
  setCam(c,k,v);
  if(['mode','move','thAuto','pov'].includes(k)) buildCamCtl();
  const cl=$('#cm_clause'); if(cl) cl.textContent=MOVES[c.move].clause(+c.amt||0,c);
  update(); save();
});

/* ---------- object inspector ---------- */
const insp=$('#insp');
function buildInspector(){
  const t=selected();
  if(!t||S.sel.type!=='obj'){insp.innerHTML=`<h3>Объект</h3><p class="empty">${t?'Камера настраивается под видоискателем.':'Щёлкните объект на плане.'}</p>`;return;}
  const e=evalObj(t,S.T), person=t.kind==='person';
  const kinds=[['person','Персонаж'],['box','Прилавок / объект'],['cyl','Цилиндр'],['horse','Конь'],['dog','Собака / зверь'],['bush','Куст / растение']];
  const others=S.objects.filter(o=>o!==t&&(o.kind==='person'||/^(horse|dog)$/.test(o.kind)));
  insp.innerHTML=`<h3>Объект · ${esc(t.tag)}</h3>
    ${txt('Название','label',t.label)}
    ${txt('Тег (во Flow: @Имя персонажа или предмета)','tag',t.tag)}
    <label class="f"><span>Тип</span><select id="f_kind" data-k="kind">${kinds.map(k=>`<option value="${k[0]}"${t.kind===k[0]?' selected':''}>${k[1]}</option>`).join('')}</select></label>
    <p class="hint">${t.keys.length?`Ключей: ${t.keys.length}. Значения ниже — на ${fmt(S.T,2)} с, правка создаёт или меняет ключ в этот момент.`:'Ключей нет: правка меняет положение на всё время.'}</p>
    <div class="row3">${num('X, м','x',+e.x.toFixed(2))}${num('Y, м','y',+e.y.toFixed(2))}${num('Нормаль, °','az',Math.round(e.az),1)}</div>
    ${num('Над землёй, м','dz',+e.dz.toFixed(2),0.05)}
    ${person&&!window.GSPose?`<div class="f"><span>Поза</span><div class="btnrow">${POSES.map((p,i)=>`<button class="small" data-pose="${i}">${p[0]}</button>`).join('')}</div></div>
      ${rng('Наклон корпуса: + вперёд, − назад','lean',e.lean,-90,90,1,'°')}
      ${rng('Рост в позе (1 — стоит)','hf',e.hf,0.3,1,0.01,'×')}`:''}
    ${t.kind==='dog'?rng('Голова вниз (нюхает)','lean',Math.max(0,e.lean),0,80,1,'°'):''}
    <div class="row3">${num('Ширина','w',t.w,0.05)}${num('Глубина','d',t.d,0.05)}${num('Высота','h',t.h,0.05)}</div>
    <label class="f"><span>Цвет на превизе</span><input id="f_color" data-k="color" type="color" value="${t.color}"></label>
    <div class="btnrow"><button id="dup">Дублировать</button><button id="del" class="danger">Удалить</button></div>
    <div class="gs-anim"><h3 style="margin-top:6px">Ключи анимации</h3>
    <div class="keys">${t.keys.map((k,i)=>`<div class="key"><span>${fmt(k.t,2)} с · (${fmt(k.x,2)}; ${fmt(k.y,2)}) · ${Math.round(k.az)}°${person?' · '+poseWords(Object.assign({},t,k))[1]:''}${k.dz>0.05?' · h '+fmt(k.dz,2):''}</span><button class="small" data-go="${i}">Перейти</button><button class="small danger" data-delk="${i}" aria-label="Удалить ключ">×</button></div>`).join('')||'<p class="empty">Нет ключей.</p>'}</div>
    <div class="btnrow"><button id="addKey">Ключ на ${fmt(S.T,2)} с</button>${t.keys.length?'<button id="clrKeys" class="danger">Удалить все ключи</button>':''}</div>
    ${person||/^(horse|dog)$/.test(t.kind)?`<h3 style="margin-top:6px">Толчок / отлёт</h3>
    <p class="hint">С текущего момента: куда, на сколько и за сколько отлетает, в какой позе оказывается.</p>
    <label class="f"><span>Направление</span><select id="pu_dir"><option value="away">назад, против своей нормали</option><option value="fwd">вперёд по своей нормали</option>${others.map(o=>`<option value="from:${o.id}">от ${esc(o.tag)}</option>`).join('')}<option value="az">по азимуту</option></select></label>
    <div class="row3">${num('Азимут, °','pu_az',90,1)}${num('Дистанция, м','pu_dist',1.6,0.1)}${num('За, с','pu_dur',0.8,0.1)}</div>
    <div class="row2"><label class="f"><span>В конце</span><select id="pu_end">${END_POSES.map(p=>`<option value="${p[0]}">${p[1]}</option>`).join('')}</select></label>${num('Над землёй в конце, м','pu_dz',0,0.05)}</div>
    <button id="pu_go" class="primary">Добавить отлёт с ${fmt(S.T,2)} с</button>`:''}</div>`;
  $('#dup').onclick=()=>{const c=JSON.parse(JSON.stringify(t));c.id=newId('o');c.x=+(c.x+0.6).toFixed(2);c.keys.forEach(k=>k.x=+(k.x+0.6).toFixed(2));c.label+=' 2';S.objects.push(c);S.sel={type:'obj',id:c.id};refreshAll();};
  $('#del').onclick=()=>{S.objects=S.objects.filter(o=>o!==t);S.cams.forEach(c=>{if(c.target===t.id){const cs=camState(c,c.t0);c.mode='free';c.yaw=cs.yaw;c.pitch=cs.pitch;}});S.sel=null;refreshAll();};
  $('#addKey').onclick=()=>{upsertKey(t,S.T);buildInspector();update();save();};
  const ck=$('#clrKeys'); if(ck) ck.onclick=()=>{const cur=evalObj(t,S.T);Object.assign(t,pickK(cur));t.keys=[];buildInspector();update();save();};
  insp.querySelectorAll('[data-go]').forEach(b=>b.onclick=()=>{setT(t.keys[+b.dataset.go].t);buildInspector();});
  insp.querySelectorAll('[data-delk]').forEach(b=>b.onclick=()=>{t.keys.splice(+b.dataset.delk,1);buildInspector();update();save();});
  insp.querySelectorAll('[data-pose]').forEach(b=>b.onclick=()=>{const p=POSES[+b.dataset.pose];setObj(t,'lean',p[1]);setObj(t,'hf',p[2]);buildInspector();update();save();});
  const go=$('#pu_go'); if(go) go.onclick=()=>addPush(t);
}
function addPush(o){
  const t0=S.T, cur=evalObj(o,t0), mode=$('#pu_dir').value;
  const dist=parseFloat($('#f_pu_dist').value)||1.5, dur=Math.max(0.2,parseFloat($('#f_pu_dur').value)||0.8);
  const end=END_POSES.find(p=>p[0]===$('#pu_end').value), dzEnd=parseFloat($('#f_pu_dz').value)||0;
  let v;
  if(mode==='away'){const d=dir(cur.az);v={x:-d.x,y:-d.y};}
  else if(mode==='fwd'){v=dir(cur.az);}
  else if(mode==='az'){v=dir(parseFloat($('#f_pu_az').value)||0);}
  else {const src=objAt(mode.slice(5),t0); const dx=cur.x-src.x,dy=cur.y-src.y,l=Math.hypot(dx,dy)||1; v={x:dx/l,y:dy/l};}
  const behind=(v.x*Math.sin(cur.az*RAD)+v.y*Math.cos(cur.az*RAD))<0;
  let endLean=end[2]; if(end[0]==='back'||end[0]==='front') endLean=behind?-90:90; if(end[0]==='stay') endLean=0;
  const k0=upsertKey(o,t0);
  o.keys=o.keys.filter(k=>k===k0||k.t<=t0+1e-3||k.t>t0+dur+1e-3);
  const mid={t:+(t0+dur*0.45).toFixed(2),x:+(cur.x+v.x*dist*0.55).toFixed(2),y:+(cur.y+v.y*dist*0.55).toFixed(2),az:cur.az,lean:end[0]==='stay'?(behind?-12:12):(behind?-18:18),hf:end[0]==='stay'?1:0.92,dz:cur.dz};
  const fin={t:+(t0+dur).toFixed(2),x:+(cur.x+v.x*dist).toFixed(2),y:+(cur.y+v.y*dist).toFixed(2),az:cur.az,lean:endLean,hf:end[3],dz:dzEnd};
  o.keys.push(mid,fin); o.keys.sort((a,b)=>a.t-b.t);
  buildInspector(); update(); save();
}
insp.addEventListener('input',e=>{
  const el=e.target, k=el.dataset.k, t=selected(); if(!k||!t||S.sel.type!=='obj') return;
  let v=el.value;
  if(el.type==='number'||el.type==='range'){v=parseFloat(v); if(isNaN(v)) return; if(k==='az') v=wrap360(v); if(['w','d','h'].includes(k)) v=Math.max(0.02,v); pairSync(insp,el);}
  if(ANIM.includes(k)) setObj(t,k,v); else t[k]=v;
  if(k==='kind') buildInspector();
  if(k==='tag'||k==='label') buildLineSelects();
  update(); save();
});

/* ---------- side panels ---------- */
function buildLineSelects(){
  const o=S.objects.map(x=>`<option value="${x.id}">${esc(x.tag)}</option>`).join('');
  $('#lineA').innerHTML=o; $('#lineB').innerHTML=o; $('#lineA').value=S.line.a; $('#lineB').value=S.line.b;
}
$('#lineA').onchange=e=>{S.line.a=e.target.value;update();save();};
$('#lineB').onchange=e=>{S.line.b=e.target.value;update();save();};
function syncSun(){$('#sunAz').value=S.sun.az;$('#sunEl').value=S.sun.el;$('#sunAzR').value=S.sun.az;}
$('#sunAz').oninput=e=>{const v=parseFloat(e.target.value);if(isNaN(v))return;S.sun.az=wrap360(v);$('#sunAzR').value=S.sun.az;update();save();};
$('#sunAzR').oninput=e=>{S.sun.az=+e.target.value;$('#sunAz').value=S.sun.az;update();save();};
$('#sunEl').oninput=e=>{const v=parseFloat(e.target.value);if(isNaN(v))return;S.sun.el=clamp(v,0,90);update();save();};
$('#addPerson').onclick=()=>{const o=normalize({objects:[{id:newId('o'),tag:'@char_new',label:'Новый персонаж',kind:'person',x:+V.cx.toFixed(1),y:+V.cy.toFixed(1),az:180,w:0.55,d:0.35,h:1.75,color:'#8a949c'}]}).objects[0];S.objects.push(o);S.sel={type:'obj',id:o.id};refreshAll();};
$('#addBox').onclick=()=>{const o=normalize({objects:[{id:newId('o'),tag:'@prop_new',label:'Новый объект',kind:'box',x:+V.cx.toFixed(1),y:+V.cy.toFixed(1),az:180,w:1.5,d:0.8,h:1.0,color:'#6f6152'}]}).objects[0];S.objects.push(o);S.sel={type:'obj',id:o.id};refreshAll();};
$('#addCam').onclick=()=>{
  const tgt=S.sel&&S.sel.type==='obj'?S.sel.id:(S.objects[0]||{}).id, t=objAt(tgt,S.T), end=S.cams.reduce((m,c)=>Math.max(m,c.t0+c.dur),0);
  const c=normalize({cams:[{id:newId('c'),name:'Шот '+(S.cams.length+1),x:t?+t.x.toFixed(1):0,y:t?+(t.y-4).toFixed(1):-5,z:1.6,mode:t?'target':'free',target:tgt||'',thAuto:true,f:35,t0:+end.toFixed(2),dur:3}]}).cams[0];
  S.cams.push(c);S.active=c.id;S.sel={type:'cam',id:c.id};refreshAll();};
let resetArmed=false;
$('#reset').onclick=e=>{
  if(!resetArmed){resetArmed=true;e.target.textContent='Точно сбросить?';setTimeout(()=>{resetArmed=false;e.target.textContent='Сбросить сцену';},3000);return;}
  resetArmed=false; e.target.textContent='Сбросить сцену'; S=preset(); clearMeshes(); refreshAll(); fitAll();
};
$('#fit').onclick=fitAll;

/* ---------- transport ---------- */
let playing=false,lastTs=0;
function setT(t){S.T=clamp(t,0,totalT());
  if(S.montage){const c=viewCam(); if(c&&c.id!==S.active){S.active=c.id; if(!S.sel||S.sel.type==='cam')S.sel={type:'cam',id:c.id}; buildCamCtl();}}
  update(); if(!playing) syncPanels();}
function togglePlay(){playing=!playing;$('#play').textContent=playing?'❚❚':'▶';$('#play').classList.toggle('on',playing);
  if(playing){if(S.T>=totalT()-0.01)S.T=0;lastTs=performance.now();requestAnimationFrame(tick);} else {save(); if(S.sel&&S.sel.type==='obj')buildInspector(); update();}}
function tick(ts){
  if(!playing) return;
  const dt=Math.min(0.1,(ts-lastTs)/1000); lastTs=ts;
  const t=S.T+dt*parseFloat($('#speed').value);
  if(t>=totalT()){setT(totalT());togglePlay();return;}
  setT(t); requestAnimationFrame(tick);
}
$('#play').onclick=togglePlay;
$('#time').addEventListener('input',e=>setT(parseFloat(e.target.value)));
$('#time').addEventListener('change',()=>{if(S.sel&&S.sel.type==='obj')buildInspector();});
$('#montage').onchange=e=>{S.montage=e.target.checked;setT(S.T);save();};
$('#lanes').addEventListener('pointerdown',e=>{
  const seg=e.target.closest('.seg'); const r=$('#lanes').getBoundingClientRect(), t=(e.clientX-r.left)/r.width*totalT();
  if(seg){const c=camBy(seg.dataset.id); S.active=c.id; S.sel={type:'cam',id:c.id}; buildCamCtl(); buildInspector();}
  setT(t); if(S.sel&&S.sel.type==='obj') buildInspector();
});
function drawLanes(){
  const T=totalT(), vc=viewCam(), sel=S.sel&&S.sel.type==='obj'?obj(S.sel.id):null;
  let h=S.cams.map((c,i)=>`<div class="seg${c===vc?' on':''}" data-id="${c.id}" style="left:${c.t0/T*100}%;width:${c.dur/T*100}%" title="${esc(c.name)}">${i+1} · ${MOVES[c.move].name}</div>`).join('');
  S.cams.forEach(c=>(c.keys||[]).forEach(k=>{h+=`<div class="ck${c===vc?'':' other'}" style="left:${(c.t0+k.r)/T*100}%" title="ключ камеры ${esc(c.name)} · ${fmt(c.t0+k.r,2)} с"></div>`;}));
  S.objects.forEach(o=>o.keys.forEach(k=>{h+=`<div class="kt${o===sel?'':' other'}" style="left:${k.t/T*100}%"></div>`;}));
  (S.lines||[]).forEach(l=>{const w=obj(l.who);h+=`<div class="ln" style="left:${l.t/T*100}%;width:${lineDur(l)/T*100}%" title="${esc(l.text||'')}">${esc((w?w.label:'?')+': '+(l.text||'…'))}</div>`;});
  h+=`<div class="ph-line" style="left:${S.T/T*100}%"></div>`;
  $('#lanes').innerHTML=h;
  $('#time').max=T; $('#time').value=S.T; $('#tlabel').textContent=`${fmt(S.T,2)} / ${fmt(T,1)} с`;
  $('#montage').checked=!!S.montage;
}

/* ---------- readout ---------- */
function updateReadout(){
  const c=viewCam(); if(!c) return;
  const r=analyze(c,S.T);
  $('#camTitle').textContent=c.name;
  $('#camMeta').textContent=`${fmt(r.cs.f,0)} мм · ${fmt(r.hf,0)}° по горизонтали · 16:9 · ${MOVES[c.move].name}`;
  const ro=$('#readout');
  if(!playing) renderOmni();
  if(!r.subj){ro.innerHTML='<div class="verdict">В кадре нет объектов<small>Разверните камеру к действию</small></div>';return;}
  const [,angRu]=angleTerms(r),[,elRu]=elevTerms(r),[,liRu]=lightTerms(r), fl=frameList(r);
  const depthRu={foreground:'передний план',midground:'средний',background:'фон'}, posRu={'screen left':'слева','screen right':'справа','centre':'по центру'};
  const chips=fl.map(f=>`<span class="chip ${f.depth==='foreground'?'fg':f.depth==='background'?'bg':''}">${esc(f.i.o.tag)} · ${posRu[f.pos]} · ${depthRu[f.depth]}</span>`).join('')||'<span class="chip out">пусто</span>';
  const outs=S.objects.filter(o=>!fl.some(f=>f.i.o.id===o.id)).map(o=>`<span class="chip out">${esc(o.tag)}</span>`).join('');
  const subjSunRu=Math.abs(r.subjSun)<=70?'солнце на лицевой стороне':Math.abs(r.subjSun)>=110?'лицевая сторона в тени, контур от солнца':'солнце сбоку от объекта';
  let lineTxt='не задана';
  if(r.side){lineTxt=r.side==='0'?'камера на самой линии: нейтральный шот, после него можно сменить сторону':`камера на стороне ${r.side}`; if(r.lineOrder) lineTxt+=` · слева ${r.lineOrder[0].tag}, справа ${r.lineOrder[1].tag}`;}
  const b=blocking(c);
  ro.innerHTML=`<div class="verdict">${SIZE[r.sizeK][1]} · ${elRu} · ${angRu}<small>${esc(r.subj.o.tag)} · угол к нормали ${r.rel>=0?'+':''}${fmt(r.rel,0)}° · на ${fmt(S.T,2)} с</small></div>
    <div class="kv"><b>Дистанция до объекта</b><span>${fmt(r.dist,2)} м по земле · ${fmt(r.d3,2)} м до глаз</span></div>
    <div class="kv"><b>Камера сейчас</b><span>(${fmt(r.cs.x,2)}; ${fmt(r.cs.y,2)}) · h ${fmt(r.cs.z,2)} м</span></div>
    <div class="kv"><b>Направление</b><span>азимут ${fmt(r.cs.yaw,0)}° · наклон ${fmt(r.cs.pitch,1)}° · завал ${fmt(r.cs.roll,0)}°</span></div>
    <div class="kv"><b>Угол места к объекту</b><span>${r.elev>=0?'+':''}${fmt(r.elev,1)}°</span></div>
    <div class="kv"><b>Свет</b><span>${liRu}; ${subjSunRu}</span></div>
    <div class="kv"><b>Линия 180°</b><span>${esc(lineTxt)}</span></div>
    <div class="kv wide"><b>В кадре слева направо</b><div class="chips">${chips}</div>${outs?`<b style="margin-top:6px">Вне кадра</b><div class="chips">${outs}</div>`:''}</div>
    ${b.ru.length?`<div class="kv wide"><b>Действие в этом шоте</b><span>${b.ru.map(esc).join('<br>')}</span></div>`:''}`;
}
function updateShots(){
  let prev=null;
  const rows=S.cams.map((c,i)=>{
    const r=analyze(c,c.t0), r1=analyze(c,c.t0+c.dur); let pill='<span class="pill na">—</span>';
    if(r.side==='0'){pill='<span class="pill na">на линии</span>';prev=null;}
    else if(r.side){const jump=prev&&prev!==r.side; pill=`<span class="pill ${jump?'jump':'ok'}">${r.side}${jump?' · перескок':''}</span>`; prev=r.side;}
    const sz=r.subj?(r1.subj&&r1.sizeK!==r.sizeK?`${r.sizeK}→${r1.sizeK}`:r.sizeK):'—';
    const ang=r.subj?`${r.rel>=0?'+':''}${fmt(r.rel,0)}° ${esc(r.subj.o.tag)}`:'—';
    return `<tr data-id="${c.id}" class="${c===viewCam()?'on':''}"><td>${i+1}. ${esc(c.name)}</td><td>${fmt(c.t0,1)}–${fmt(c.t0+c.dur,1)}</td><td>${MOVES[c.move].name}</td><td>${sz}</td><td>${ang}</td><td>${pill}</td></tr>`;
  }).join('');
  $('#shots').innerHTML=`<thead><tr><th>Шот</th><th>Время, с</th><th>Движение</th><th>План</th><th>Угол к нормали</th><th>Сторона</th></tr></thead><tbody>${rows}</tbody>`;
}
$('#shots').addEventListener('click',e=>{const tr=e.target.closest('tr[data-id]'); if(!tr) return; const c=camBy(tr.dataset.id); S.active=c.id; S.sel={type:'cam',id:c.id}; buildCamCtl(); buildInspector(); setT(c.t0);});

function mapText(){
  const L=[];
  L.push('КАРТА СЦЕНЫ (метры и секунды; X — вправо, Y — вдоль прохода к солнцу; азимут по часовой от +Y; нормаль — куда смотрит лицевая сторона)');
  L.push(`Солнце: азимут ${fmt(S.sun.az,0)}°, высота ${fmt(S.sun.el,0)}°`);
  S.objects.forEach(o=>{
    const e=evalObj(o,0);
    L.push(`${o.tag} — ${o.label}: (${fmt(e.x,2)}; ${fmt(e.y,2)}), нормаль ${fmt(e.az,0)}°, ${fmt(o.w,2)}×${fmt(o.d,2)}×${fmt(o.h,2)} м${o.kind==='person'?', '+poseWords(e)[1]:''}${e.dz>0.05?', над землёй '+fmt(e.dz,2)+' м':''}`);
    if(o.keys.length) L.push('   ключи: '+o.keys.map(k=>`${fmt(k.t,2)} с (${fmt(k.x,2)}; ${fmt(k.y,2)}) ${Math.round(k.az)}°${o.kind==='person'?' '+poseWords(Object.assign({},o,k))[1]:''}${k.dz>0.05?' h '+fmt(k.dz,2):''}`).join(' → '));
  });
  const A=obj(S.line.a),B=obj(S.line.b); if(A&&B) L.push(`Линия действия: ${A.tag} — ${B.tag}`);
  L.push('Камеры:');
  S.cams.forEach((c,i)=>{const r=analyze(c,c.t0);
    const aim=c.mode==='target'&&obj(c.target)?`наведена на ${obj(c.target).tag} (${c.thAuto?'на глаза':'h '+fmt(c.th,2)})`:`азимут ${fmt(c.yaw,0)}°, наклон ${fmt(c.pitch,1)}°`;
    const v=r.subj?` → ${SIZE[r.sizeK][1]}, ${elevTerms(r)[1]}, ${angleTerms(r)[1]} (${r.rel>=0?'+':''}${fmt(r.rel,0)}°)`+(r.side?(r.side==='0'?', на линии 180°':`, сторона ${r.side}`):''):'';
    L.push(`${i+1}. ${c.name} [${fmt(c.t0,1)}–${fmt(c.t0+c.dur,1)} с]: (${fmt(c.x,2)}; ${fmt(c.y,2)}; h ${fmt(c.z,2)}), ${c.f} мм${c.roll?', завал '+c.roll+'°':''}, ${aim}, движение ${MOVES[c.move].name}${MOVES[c.move].unit?' '+c.amt+' '+MOVES[c.move].unit:''}${v}`);
    blocking(c).ru.forEach(s=>L.push('   действие: '+s));
  });
  return L.join('\n');
}

function envAll(){const O=S.omni||{}, f=k=>String(O[k]||'').trim().replace(/\.$/,''); return {place:f('envPlace'),time:f('envTime'),weather:f('envWeather'),sky:f('envSky'),air:f('envAir')};}
function envGlobal(){const E=envAll(), p=[E.place,E.time,E.weather,E.sky,E.air].filter(Boolean); return p.length?`Atmosphere of the whole scene (it applies to every shot): ${p.join('; ')}.`:'';}
function envShot(c){const E=envAll(); if(!(E.time||E.weather||E.sky||E.air)) return ''; const cs=camState(c,c.t0), skyIn=cs.pitch+vfov(cs.f)/2>1, ext=!/interior|indoors|inside/i.test(E.place);
  const p=[]; if(E.time) p.push(E.time); if(E.weather) p.push(E.weather); if(ext&&skyIn&&E.sky) p.push('sky: '+E.sky); if(E.air) p.push(E.air);
  return p.length?` Same atmosphere: ${p.join('; ')}.`:'';}
function fileBase(cc){cc=cc||((typeof CLIPS!=='undefined'&&CLIPS)?CLIPS.find(x=>x.id===CUR):null); if(!cc) return 'Сцена'; const t=String(cc.title||'').split(':')[0].replace(/[\\/:*?"<>|]+/g,' ').replace(/\s+/g,' ').trim(); return (t?t+' ':'')+'блок '+cc.order;}
function planName(cc){return fileBase(cc)+' план';}
function planTag(){return '@'+planName();}
function planFile(){return planTag()+'.png';}
function previzTag(){return '@'+fileBase()+' превиз';}
function schemaTag(){return '@'+fileBase()+' схема';}
function schemaFile(){return schemaTag()+'.png';}

function refsTxt(){ // location / prop images of this block from the asset list
  const A=((typeof META!=='undefined'&&META&&META.assets)||[]).filter(a=>Array.isArray(a.clips)&&(a.clips.includes(CUR)||a.clips.includes('all')));
  const norm=s=>String(s||'').toLowerCase().replace(/[^a-zа-я0-9]/g,''), used=new Set(S.objects.map(o=>o.tag));
  const out=[];
  A.filter(a=>a.type==='location').forEach(a=>out.push(`Location reference: the place — road, ground, grass and horizon — looks exactly like ${a.tag}.`));
  A.filter(a=>a.type==='prop'&&!used.has(a.tag)).forEach(a=>{const o=S.objects.find(o=>norm(o.tag)===norm(a.tag)||norm(o.label)===norm(a.tag)); out.push(o?`The ${o.tag} is ${a.tag}, exactly as in its reference.`:`Prop reference: ${a.tag}.`);});
  return out.join(' ');
}


function geoTxt(c){ // geography of the shot, computed from the 3D scene, in screen words
  const cs=camState(c,c.t0), out=[], hidden=o=>c.move==='pov'&&c.pov===o.id, scr=x=>x<-0.33?'screen left':x>0.33?'screen right':'the centre';
  const inF=o=>{const e=evalObj(o,c.t0), q=project(cs,e.x,e.y,0.5); return q.depth>0&&Math.abs(q.x)<=1&&Math.abs(q.y)<=1;}, actors=S.objects.filter(o=>/^(person|dog|horse)$/.test(o.kind)&&!hidden(o));
  const subj=(c.mode==='target'&&obj(c.target))||actors.find(o=>o.kind==='person'&&inF(o))||actors.find(inF);
  S.objects.forEach(o=>{ if(hidden(o)) return; const e=evalObj(o,c.t0);
    if(o.kind==='box'&&o.w>6*o.d){ // long thing: road, fence, river
      const ax=Math.cos(e.az*RAD), ay=-Math.sin(e.az*RAD), pts=[];
      for(let s=-o.w/2;s<=o.w/2;s+=0.25){const q=project(cs,e.x+ax*s,e.y+ay*s,0); if(q.depth>0.3&&Math.abs(q.x)<=1.15&&q.y<=1.1&&q.y>=-1.6) pts.push(q);}
      if(pts.length<2||Math.min(...pts.map(q=>q.depth))>25) return;
      const xs=pts.map(q=>q.x), spread=Math.max(...xs)-Math.min(...xs), far=pts.reduce((a,b)=>b.depth>a.depth?b:a), near=pts.reduce((a,b)=>b.depth<a.depth?b:a);
      let d= spread>1.1&&far.depth/near.depth<4 ? `the ${o.tag} runs across the frame from left to right` : Math.abs(far.x-near.x)>0.6 ? `the ${o.tag} runs diagonally from the near ${scr(near.x)} toward the horizon at ${scr(far.x)}` : `the ${o.tag} recedes straight into the distance toward the horizon at ${scr(far.x)}`;
      const nrm={x:-ay,y:ax}, camOn=Math.abs(nrm.x*(cs.x-e.x)+nrm.y*(cs.y-e.y))<=o.d/2; if(camOn) d+=`; the camera is on the ${o.tag}`;
      if(subj&&subj.id!==o.id){const n={x:-ay,y:ax}, side=P=>Math.sign(n.x*(P.x-e.x)+n.y*(P.y-e.y)), sp=evalObj(subj,c.t0);
        if(camOn){const qs=project(cs,sp.x,sp.y,0.5); d+=`, ${subj.tag} is beside it at ${scr(qs.x)}`;}
        else if(side(cs)!==side(sp)&&Math.abs(n.x*(sp.x-e.x)+n.y*(sp.y-e.y))>o.d/2) d+=`, in front of ${subj.tag}, between the camera and ${subj.tag} (${subj.tag} is on its far side)`;
        else if(Math.abs(n.x*(sp.x-e.x)+n.y*(sp.y-e.y))<=o.d/2) d+=`; ${subj.tag} is on the ${o.tag}`;
        else d+=`, behind ${subj.tag} (camera and ${subj.tag} are on the same side of it)`;}
      out.push(d); return; }
    if(o.keys&&o.keys.length){ const e1=evalObj(o,c.t0+c.dur), dist=Math.hypot(e1.x-e.x,e1.y-e.y); if(dist<0.5) return;
      const q0=project(cs,e.x,e.y,0.3), q1=project(cs,e1.x,e1.y,0.3), dx=(q1.depth>0?q1.x:(q1.x>0?2:-2))-(q0.depth>0?q0.x:(q0.x>0?2:-2));
      const lat=Math.abs(dx)>0.25?(dx>0?'from screen left toward screen right':'from screen right toward screen left'):'', dep=q1.depth<q0.depth-0.5?'toward the camera':q1.depth>q0.depth+0.5?'away from the camera':'';
      if(lat||dep) out.push(`${o.tag} moves ${[lat,dep].filter(Boolean).join(' and ')}`);}
  });
  return out.length?` Geography: ${out.join('; ')}.`:'';
}
function keyClause(c){
  const a=camState(c,c.t0), b=camState(c,c.t0+c.dur), fw={x:Math.sin(a.yaw*RAD),y:Math.cos(a.yaw*RAD)}, rt={x:fw.y,y:-fw.x};
  const dx=b.x-a.x, dy=b.y-a.y, fwd=dx*fw.x+dy*fw.y, side=dx*rt.x+dy*rt.y, up=b.z-a.z;
  let dyaw=((b.yaw-a.yaw)%360+540)%360-180; const dp=b.pitch-a.pitch, df=b.f-a.f, dr=(b.roll||0)-(a.roll||0);
  const P=[];
  const tg=c.mode==='target'&&obj(c.target);
  if(tg){const o0=evalObj(tg,c.t0), o1=evalObj(tg,c.t0+c.dur), a0=Math.atan2(a.x-o0.x,a.y-o0.y)*DEG, a1=Math.atan2(b.x-o1.x,b.y-o1.y)*DEG; let arc=((a1-a0)%360+540)%360-180;
    const r0=Math.hypot(a.x-o0.x,a.y-o0.y), r1=Math.hypot(b.x-o1.x,b.y-o1.y);
    if(Math.abs(arc)>=15&&Math.abs(r1-r0)<Math.max(0.6,r0*0.3)){P.push(`arcs ${arc>0?'left':'right'} about ${Math.round(Math.abs(arc))}° around ${tg.tag} at a steady distance`); if(Math.abs(up)>=0.2)P.push(`${up>0?'rising':'lowering'} about ${fmtEn(Math.abs(up))} m`);}
    else{ if(Math.abs(fwd)>=0.2)P.push(`${fwd>0?'dollies in':'dollies out'} about ${fmtEn(Math.abs(fwd))} m`); if(Math.abs(side)>=0.2)P.push(`trucks ${side>0?'right':'left'} about ${fmtEn(Math.abs(side))} m`); if(Math.abs(up)>=0.2)P.push(`${up>0?'rises':'lowers'} about ${fmtEn(Math.abs(up))} m`); if(Math.abs(dyaw)>=8)P.push(`turning to keep ${tg.tag} framed`);}
  } else {
    if(Math.abs(fwd)>=0.2)P.push(`${fwd>0?'dollies forward':'pulls back'} about ${fmtEn(Math.abs(fwd))} m`); if(Math.abs(side)>=0.2)P.push(`trucks ${side>0?'right':'left'} about ${fmtEn(Math.abs(side))} m`); if(Math.abs(up)>=0.2)P.push(`${up>0?'rises':'lowers'} about ${fmtEn(Math.abs(up))} m`);
    if(Math.abs(dyaw)>=5)P.push(`pans ${dyaw>0?'right':'left'} about ${Math.round(Math.abs(dyaw))}°`); if(Math.abs(dp)>=5)P.push(`tilts ${dp>0?'up':'down'} about ${Math.round(Math.abs(dp))}°`);
  }
  if(Math.abs(df)>=3)P.push(`focal length ${df>0?'pushes in':'widens'} from ${Math.round(a.f)} to ${Math.round(b.f)} mm`);
  if(Math.abs(dr)>=3)P.push(`rolls to about ${Math.round(Math.abs(b.roll||0))}° off level`);
  if(!P.length) return 'Locked-off camera; composition fixed while the action unfolds.';
  return `One continuous smooth camera move: the camera ${P.join(', ')}; then settles on the end framing.`;
}
/* ---------- Omni prompt ---------- */
const NUMW=['zero','one','two','three','four','five','six','seven','eight','nine','ten'];
const tEn=v=>{const r=Math.round(v*10)/10;return Number.isInteger(r)?String(r):r.toFixed(1);};
const lc=s=>s?s.charAt(0).toLowerCase()+s.slice(1):s;
const endDot=s=>{s=(s||'').trim();return !s?'':/[.!?…"»]$/.test(s)?s:s+'.';};
const lineDur=l=>Math.max(0.8,((l.text||'').trim().split(/\s+/).filter(Boolean).length)*0.42+0.4);
function omniLight(r){
  const d=r.sunRel, a=Math.abs(d), low=S.sun.el<15;
  if(a<=35) return {txt:`The ${low?'low ':''}sun is in front of the camera, behind the subject: rim light only.`,back:true};
  if(a>=145) return {txt:`The ${low?'low ':''}sun is behind the camera, lighting faces from the front${low?', long shadows fall away from camera':''}.`,back:false};
  return {txt:`The ${low?'low ':''}sun comes from screen ${d>0?'right':'left'}: side light${low?', long shadows':''}.`,back:false};
}
function focusTxt(c,r,T0){
  const ft=obj(c.focus)||(c.mode==='target'?obj(c.target):null)||(r.subj?r.subj.o:null);
  const tag=ft?ft.tag:'the subject';
  let s=c.dof==='shallow'?` Shallow depth of field: focus on ${tag}, the background softly blurred.`:'';
  const rt=obj(c.rackTo);
  if(rt){const at=c.t0-T0+clamp(+c.rackAt||1,0,c.dur); s+=` At ${tEn(at)}s rack focus smoothly from ${tag} to ${rt.tag}.`;}
  return s;
}
function omniPrompt(){
  const O=S.omni, cams=[...S.cams].sort((a,b)=>a.t0-b.t0), K=cams.length, warn=[];
  if(!K) return {text:'',warn:[['bad','Нет ни одной камеры.']]};
  const T0=cams[0].t0, total=+(cams[K-1].t0+cams[K-1].dur-T0).toFixed(2);
  if(Math.abs(T0)>0.05) warn.push(['','Первый шот начинается не с 0 с — в промте время отсчитано от его начала.']);
  for(let i=1;i<K;i++){const gap=cams[i].t0-(cams[i-1].t0+cams[i-1].dur); if(Math.abs(gap)>0.05) warn.push(['bad',`Между шотами ${i} и ${i+1} ${gap>0?'дыра':'перекрытие'} ${fmt(Math.abs(gap),2)} с. Нажмите «Поставить все шоты подряд».`]);}
  if(total>10.05) warn.push(['bad',`Клип ${fmt(total,1)} с: Omni делает максимум 10 с. Разбейте на два клипа.`]);
  else if(![4,6,8,10].some(v=>Math.abs(v-total)<0.05)) warn.push(['',`Клип ${fmt(total,1)} с. Во Flow есть 4, 6, 8 и 10 с — подгоните длительности шотов.`]);
  cams.forEach((c,i)=>{if(c.dur<2&&c.fin) warn.push(['',`Шот ${i+1} короче 2 с: на финальное состояние почти нет времени.`]); if(!c.act) warn.push(['',`У шота ${i+1} не описано действие.`]);});
  const lines=(S.lines||[]).filter(l=>(l.text||'').trim()).slice().sort((a,b)=>a.t-b.t);
  lines.forEach(l=>{const c=cams.find(c=>l.t>=c.t0-1e-3&&l.t<c.t0+c.dur); if(!c){warn.push(['bad',`Реплика на ${fmt(l.t,1)} с вне шотов.`]);return;} if(l.t+lineDur(l)>c.t0+c.dur+0.05) warn.push(['',`Реплика «${(l.text||'').slice(0,24)}…» не успевает закончиться до склейки (≈${fmt(lineDur(l),1)} с).`]); if(!obj(l.who)) warn.push(['bad','У реплики не выбран говорящий.']);});
  const kw=NUMW[K]||String(K), tag=O.char||'the main character';
  const L=[];
  L.push(`A ${tEn(total)}-second cinematic sequence with exactly ${kw} shot${K>1?'s':''}${K>1?' and hard cuts only at the marked times. Each segment is one continuous shot with no additional cuts':', single continuous shot, no scene cuts'}. One simple action per shot. Every action is fully completed before the cut and its final state is held still until the cut. Consider micro-detail, body weight, balance and timing to create entirely natural, realistic human movement at real-time speed — no slow motion, no sped-up or jerky motion, no sudden poses.`);
  L.push('');
  L.push(`Main character: ${tag}. In every shot keep his face, beard, hair, build and outfit exactly as in his ${tag} avatar and body references${O.anchors&&!O.short?': '+O.anchors.trim().replace(/\.$/,''):''}. Use the matching view from his body reference for each camera angle. Do not redesign, slim down or idealize him.`);
  L.push('');
  if(O.setting) L.push(`Setting: ${endDot(O.setting)}`);
  {const eg=envGlobal(); if(eg) L.push(eg);}
  {const A=(typeof META!=='undefined'&&META&&META.assets)||[], here=A.filter(a=>a.status==='готово'&&typeof assetForClip==='function'&&assetForClip(a)&&a.tag!==O.char), first=a=>a.prompt?a.prompt.split(/\.\s/)[0].replace(/^(A|An)\s/,'a ').trim():'';
   const ch=here.filter(a=>a.type==='character'&&/^@/.test(a.tag)), loc=here.filter(a=>a.type==='location'), pr=here.filter(a=>a.type==='prop');
   if(ch.length) L.push('Other characters: '+ch.map(a=>`${a.tag} — ${O.short?'':(first(a)||'as in its reference')+'; '}exactly as in its ${a.tag} reference in every shot, same look, size and colours`).join('. ')+'.');}
  {const rf=refsTxt(); if(rf) L.push(rf);}
  let anyBack=false;
  const segs=cams.map((c,i)=>{
    const a=c.t0-T0, b=a+c.dur, r=analyze(c,c.t0);
    let s=`[${tEn(a)}-${tEn(b)}s] ${i?'Cut to ':''}`;
    if(!r.subj) return s+'(camera sees nothing — turn it toward the action).';
    const [ang]=angleTerms(r),[el]=elevTerms(r), li=omniLight(r); if(li.back) anyBack=true;
    const sz=SIZE[r.sizeK][0];
    if(c.move==='pov'){const po=obj(c.pov), eh=po?eyePoint(evalObj(po,c.t0)).z:1.6; const pc=camState(c,c.t0+c.dur*0.5), up=pc.pitch>8?` Extreme low angle: the camera looks UP at what is above it (tilted about ${Math.round(pc.pitch)}° up).`:pc.pitch<-15?' The camera looks down.':''; s+=`POV shot, ${lensTxt(c)}, camera at about ${fmtEn(eh)} m above the ground.${up} Camera: ${MOVES.pov.clause(0,c)} ${po?`No part of ${po.tag} is visible — no body, legs, tail or shadow of ${po.tag}; ${po.tag} is behind the camera.`:''}`;}
    else s+=`${i?lc(sz):sz}, ${el}; ${ang}. Camera about ${fmtEn(r.dist)} m from ${r.subj.o.tag}, ${lensTxt(c)}. Camera: ${(c.keys&&c.keys.length>=2)?(c.move==='static'?keyClause(c):MOVES[c.move].clause(+c.amt||0,c)+' '+keyClause(c)):MOVES[c.move].clause(+c.amt||0,c)}`;
    if((c.move!=='static'||(c.keys&&c.keys.length>=2))&&c.move!=='handheld'&&c.move!=='pov'){const r1=analyze(c,c.t0+c.dur); if(r1.subj&&r1.sizeK!==r.sizeK) s+=` Ends on a ${lc(SIZE[r1.sizeK][0])}.`;}
    s+=focusTxt(c,r,T0);
    s+=` ${li.txt}`;
    const seen={}; const fl=frameList(r).filter(f=>f.depth!=='background'||f.i.o.kind==='person'||/^(horse|dog)$/.test(f.i.o.kind)).filter(f=>{const k=f.i.o.tag+'|'+f.pos;if(seen[k])return false;seen[k]=1;return true;});
    if(fl.length) s+=` In frame, left to right: ${fl.map(f=>`${f.i.o.tag} (${f.pos}${f.depth==='midground'?'':', '+f.depth})`).join(', ')}.`;
    s+=geoTxt(c);
    if(c.act) s+=` ${endDot(c.act)}`;
    lines.filter(l=>l.t>=c.t0-1e-3&&l.t<c.t0+c.dur).forEach(l=>{const w=obj(l.who); s+=` At ${tEn(l.t-T0)}s ${w?w.tag:'someone'} says${l.how?' '+l.how.trim():''}: "${l.text.trim()}"`;});
    if(c.fin){
      const a0=camState(c,c.t0), a1=camState(c,c.t0+c.dur-0.05), moving=(c.move==='pov'||c.move==='tracking')&&Math.hypot(a1.x-a0.x,a1.y-a0.y)>0.4;
      if(moving) s+=` The camera keeps moving smoothly until the cut, inside the same continuous shot (no cut before ${tEn(b)}s); at the very end of the shot ${c.fin.trim().replace(/\.$/,'')}.`;
      else if(c.dur>=2){const h=b-1; s+=` By ${tEn(h)}s ${c.fin.trim().replace(/\.$/,'')}. ${tEn(h)}-${tEn(b)}s: final state, held still.`;}
      else s+=` Final state: ${endDot(c.fin)}`;
    }
    return s;
  });
  L.push(`Continuity: all ${K>1?'shots happen':'action happens'} in the same place at the same moment, with the same sun direction, weather and color; ${tag} keeps his position, costume and props from shot to shot; each shot continues directly from the previous one. ${anyBack?'':'His face is always lit, never a backlit silhouette.'}`.trim());
  if(O.planRef) L.push(`Top-down plan: the attached image ${planTag()} is a map seen from above, one panel per shot with the same timecodes as below. It shows where the camera stands and what it sees (yellow wedge), where each figure is, which way it faces (black arrow), where it looks (red dashed line), its path in the shot (orange dashed arrow), how the road lies, the sun and the compass, distances in metres between the camera and each figure and between the figures (blue dashed lines), the width the frame covers at the main subject, and metre rulers on the panel edges. Keep these distances and sizes in the result. The last panel, SCENE MAP, shows the whole scene at once: the CENTRE point — ${(centreObj()||{}).tag||'the middle of the scene'}, the centre of the whole composition and action, (0; 0; 0) (red cross in a circle, the same spot in every panel), the compass direction the road runs and how far it lies from the centre, rings at equal distances around it, how far and in which compass direction each figure and each numbered camera stands from the centre, and the compass direction each one faces (N is up). Every panel labels which compass direction each figure faces, each camera looks and the road runs. All panels share one coordinate system in metres with its origin (0; 0; 0) at the CENTRE = the main character: X grows to the east (+) and is negative to the west (−), Y is the height above the ground, Z grows to the north (+) and is negative to the south (−); the same numbers mean the same spot on the ground in every panel. Each yellow camera wedge is labelled SCREEN LEFT and SCREEN RIGHT: what lies on the SCREEN LEFT side of the wedge appears on the left of the frame, and what lies on the SCREEN RIGHT side appears on the right. The map is seen from above with north up; when a camera looks south, east is on its screen LEFT — never mirror the frame. Use it only to understand the geography; never show the map, arrows or labels.`);
  if(O.layoutRef){const kinds={person:'simple mannequin',dog:'dog-shaped figure',horse:'horse-shaped figure',bush:'branchy shape',box:'block',cyl:'cylinder'}; const lab=S.objects.map(o=>`the ${kinds[o.kind]||'shape'} labelled «${o.tag}» is ${/^@/.test(o.tag)?o.tag:'the '+o.tag}`).join('; ');
    L.push(`Layout reference: the attached image ${schemaTag()} is a rough grey 3D previz storyboard — a composition sketch, NOT the look. Panel N shows the first frame of shot N, with the same timecodes as below. From it take ONLY the camera position, angle and framing; where the road and other objects lie in the frame; where each figure is and which way it faces; and the direction of movement shown by the yellow arrows. In the sketch ${lab}. Never reproduce mannequins, untextured shapes, flat colours, labels, arrows, panel borders or any text — everything is photorealistic, as in the character references.`);}
  if(anyBack) warn.push(['','В одном из шотов камера смотрит на солнце: лицо уйдёт в силуэт. Это нормально только если так задумано.']);
  L.push('');
  segs.forEach(s=>L.push(s));
  L.push('');
  if(O.crop) L.push('Keep the main action inside the central horizontal band of the frame for a later 21:9 crop.');
  const talk=lines.length?'Only the written lines are spoken, each in the speaker\'s own voice from his character reference, lips in sync; no other dialogue, no voice-over.':'No dialogue.';
  L.push(`Audio: only natural sounds of the scene${O.audio?' — '+O.audio.trim().replace(/\.$/,''):''}. Absolutely no music, no musical score, no instruments. ${talk} ${O.extra?endDot(O.extra)+' ':''}${anyBack?'':'No backlit silhouettes. '}No on-screen text. ${cams.some(c=>/into the (lens|camera)/i.test(c.act||''))?'Characters look into the camera only in the shot where it is written.':'Characters do not look into the camera.'} Exactly ${kw} shot${K>1?'s':''}.`);
  return {text:L.join('\n'),warn};
}
function renderOmni(){
  const p=omniPrompt();
  $('#prompt').value=p.text;
  $('#omniWarn').innerHTML=p.warn.map(w=>`<p class="warn ${w[0]}">${esc(w[1])}</p>`).join('');
}
function syncOmni(){
  const O=S.omni;
  document.querySelectorAll('[data-o]').forEach(el=>{if(el===document.activeElement)return; if(el.type==='checkbox') el.checked=!!O[el.dataset.o]; else el.value=O[el.dataset.o]||'';});
}
document.querySelectorAll('[data-o]').forEach(el=>el.addEventListener('input',()=>{S.omni[el.dataset.o]=el.type==='checkbox'?el.checked:el.value;update();save();}));
function clearMeshes(){Object.keys(meshCache).forEach(id=>{if(has3D)objGroup.remove(meshCache[id].g);delete meshCache[id];});}

/* ---------- dialogue lines ---------- */
function buildLines(){
  const people=S.objects.filter(o=>o.kind==='person');
  const box=$('#linesList');
  if(!S.lines.length){box.innerHTML='<p class="empty">Реплик нет — в промт уйдёт «No dialogue».</p>';return;}
  box.innerHTML=S.lines.map((l,i)=>`<div class="line">
    <div class="row2">${`<label class="f"><span>Секунда</span><input id="l_t_${i}" data-l="${i}" data-f="t" type="number" step="0.1" value="${+(+l.t).toFixed(2)}"></label>`}
    <label class="f"><span>Кто говорит</span><select id="l_who_${i}" data-l="${i}" data-f="who">${people.map(p=>`<option value="${p.id}"${l.who===p.id?' selected':''}>${esc(p.tag)}</option>`).join('')}</select></label></div>
    <label class="f"><span>Реплика (как прозвучит)</span><textarea id="l_text_${i}" data-l="${i}" data-f="text" rows="2">${esc(l.text||'')}</textarea></label>
    <label class="f"><span>Как говорит (англ., необязательно)</span><input id="l_how_${i}" data-l="${i}" data-f="how" type="text" value="${esc(l.how||'')}" placeholder="quietly, without turning his head"></label>
    <div class="btnrow"><span class="hint">≈ ${fmt(lineDur(l),1)} с звучания</span><button class="small" data-lgo="${i}">Перейти</button><button class="small danger" data-ldel="${i}">Удалить</button></div>
  </div>`).join('');
}
$('#linesList').addEventListener('input',e=>{const el=e.target,i=el.dataset.l,f=el.dataset.f; if(i==null||!S.lines[i])return; S.lines[i][f]=f==='t'?Math.max(0,parseFloat(el.value)||0):el.value; update(); save();});
$('#linesList').addEventListener('click',e=>{const b=e.target; if(b.dataset.ldel!=null){S.lines.splice(+b.dataset.ldel,1);buildLines();update();save();} if(b.dataset.lgo!=null){setT(S.lines[+b.dataset.lgo].t);}});
$('#addLine').onclick=()=>{const sel=S.sel&&S.sel.type==='obj'&&obj(S.sel.id)&&obj(S.sel.id).kind==='person'?S.sel.id:(S.objects.find(o=>o.kind==='person')||{}).id; S.lines.push({id:newId('l'),t:+S.T.toFixed(1),who:sel||'',text:'',how:''}); S.lines.sort((a,b)=>a.t-b.t); buildLines(); update(); save();};

/* ---------- project: script blocks + assets (shared db with Claude) ---------- */
let DB=null, CLIPS=[], META=null, CUR=null, loadedStamp='', lastOpen='', sceneKeyLoaded='';
const say=t=>{$('#applyMsg').textContent=t;};
const stamp=s=>{if(typeof s==='number'){try{s=new Date(s).toISOString();}catch(e){}} return String(s||'').slice(0,16).replace('T',' ');};
function sceneKey(s){const c=JSON.parse(JSON.stringify(s)); delete c.T; delete c.sel; delete c.active; delete c.montage; return JSON.stringify(c);}
function isDirty(){return !!CUR&&sceneKey(S)!==sceneKeyLoaded;}
function markDirty(){$('#dirty').hidden=!isDirty();}
setInterval(markDirty,800);
function renderClips(){
  const box=$('#clips');
  if(!CLIPS.length){box.innerHTML='<p class="empty">Блоков пока нет — нажмите «+ Блок» и напишите текст блока (до 10 с).</p>';$('#blockEditor').hidden=true;return;}
  box.innerHTML=CLIPS.map(c=>`<button class="clip${c.id===CUR?' on':''}" data-clip="${esc(c.id)}"><b>${esc(String(c.order||''))}. ${esc(c.title||c.id)}</b><small>${esc(c.summary||'')}</small><small class="mono">${c.from==='claude'?'Claude':'вы'} · ${esc(stamp(c.updatedAt))}</small></button>`).join('');
  $('#projTitle').textContent=(META&&META.title?META.title+' · ':'')+'сценарий';
  renderEditor();
}
function renderEditor(){
  const c=CLIPS.find(x=>x.id===CUR), ed=$('#blockEditor');
  if(!c){ed.hidden=true;return;}
  ed.hidden=false;
  if(document.activeElement!==$('#blockTitle')) $('#blockTitle').value=c.title||'';
  if(document.activeElement!==$('#blockText')&&!textTimer) $('#blockText').value=c.text||'';
  $('#blockState').textContent=`Блок ${c.order}. Изменён ${stamp(c.textAt||c.updatedAt)} `;
}
let textTimer=0;
function queueText(){
  clearTimeout(textTimer); $('#blockState').textContent='Сохраняю…';
  textTimer=setTimeout(async()=>{
    textTimer=0; if(!DB||!CUR) return;
    const now=new Date().toISOString();
    try{await DB.doc('clips/'+CUR).update({title:$('#blockTitle').value,text:$('#blockText').value,textAt:now});$('#blockState').textContent=`Текст сохранён ${stamp(now)}.`;}
    catch(e){$('#blockState').textContent='Не удалось сохранить текст: '+((e&&e.message)||'нет доступа');}
  },900);
}
$('#blockText').addEventListener('input',queueText);
$('#blockTitle').addEventListener('input',queueText);
function assetForClip(a){
  if(!CUR) return false;
  if(Array.isArray(a.clips)&&(a.clips.includes(CUR)||a.clips.includes('all'))) return true;
  const tags=new Set(S.objects.map(o=>o.tag)); if(S.omni&&S.omni.char) tags.add(S.omni.char);
  return tags.has(a.tag);
}
function renderAssets(){
  const A=(META&&Array.isArray(META.assets))?META.assets:[];
  const missing=A.filter(a=>a.status!=='готово'&&assetForClip(a));
  const need=A.filter(a=>a.status!=='готово').length, btn=$('#assetsBtn');
  btn.classList.toggle('alarm',missing.length>0);
  $('#assetCount').textContent=missing.length?`не хватает ${missing.length} для этого блока`:(A.length?`нужно ${need} из ${A.length}`:'—');
  btn.title=missing.length?'Для текущего блока не готовы: '+missing.map(a=>a.tag).join(', '):'';
  const TYPE={character:'персонаж',prop:'предмет',location:'локация',voice:'голос'};
  const order=A.map((a,i)=>i).sort((i,j)=>(assetForClip(A[j])-assetForClip(A[i])));
  $('#assets').innerHTML=A.length?order.map(i=>{const a=A[i], here=assetForClip(a), miss=here&&a.status!=='готово';
    return `<div class="asset${miss?' miss':''}">
     <span class="pill ${a.status==='готово'?'ok':miss?'jump':'need'}">${esc(miss?'нет для блока':(a.status||'нужно'))}</span>
     <div><b class="mono">${esc(a.tag||'')}</b> · ${esc(TYPE[a.type]||a.type||'')}${here?' · <span class="hint">нужен в этом блоке</span>':''}<br><span class="hint">${esc(a.note||'')}</span>
     ${a.prompt?`<details${miss?' open':''}><summary class="hint">промт для генерации</summary><textarea id="ap_${i}" readonly rows="4">${esc(a.prompt)}</textarea><button class="small" data-acopy="${i}">Копировать</button></details>`:''}</div>
     <button class="small" data-atoggle="${i}">${a.status==='готово'?'Вернуть в «нужно»':'Готово'}</button></div>`;}).join('')
   :'<p class="empty">Список ассетов появится вместе со сценарием.</p>';
}
$('#assets').addEventListener('click',async e=>{
  const b=e.target;
  if(b.dataset.acopy!=null){copyText($('#ap_'+b.dataset.acopy).value,b,$('#ap_'+b.dataset.acopy));return;}
  if(b.dataset.atoggle!=null&&DB&&META){
    const A=META.assets.map(x=>Object.assign({},x)), a=A[+b.dataset.atoggle]; a.status=a.status==='готово'?'нужно':'готово';
    try{await DB.doc('project/meta').update({assets:A});}catch(err){say('Не удалось отметить ассет.');}
  }
});
$('#clips').addEventListener('click',e=>{const b=e.target.closest('[data-clip]'); if(!b) return; if(b.dataset.clip!==CUR&&isDirty()&&!confirmLeave()) return; loadClip(b.dataset.clip,'');});
let leaveArmed=0;
function confirmLeave(){ if(Date.now()-leaveArmed<4000){leaveArmed=0;return true;} leaveArmed=Date.now(); say('В этом блоке несохранённые изменения сцены. Нажмите блок ещё раз, чтобы уйти без сохранения, или «Сохранить сцену».'); return false; }
function loadClip(id,msg){
  const c=CLIPS.find(x=>x.id===id); if(!c){say('Блок не найден.');return;}
  try{
    const sc=JSON.parse(c.scene||'{}'); if(!Array.isArray(sc.objects)||!Array.isArray(sc.cams)) throw 0;
    S=normalize(sc); if(!camBy(S.active)) S.active=(S.cams[0]||{}).id;
    CUR=id; try{localStorage.setItem(KEY+'-cur',id);}catch(e){} loadedStamp=c.updatedAt||''; clearMeshes(); refreshAll(); fitAll(); sceneKeyLoaded=sceneKey(S); markDirty(); renderClips(); snapBase(); renderAssets();
    $('#clipBanner').hidden=true;
    say(msg||`Блок ${c.order}. ${c.title||''}`);
  }catch(e){say('Сцена этого блока повреждена — откройте «JSON сцены» во вкладке «Сцена» и исправьте или соберите заново.');}
}
$('#saveClip').onclick=async()=>{
  if(!DB) return;
  const now=new Date().toISOString();
  try{
    if(!CUR){const n=(CLIPS.reduce((m,c)=>Math.max(m,+c.order||0),0))+1; CUR='clip'+n; await DB.doc('clips/'+CUR).set({order:n,title:'Новый блок',summary:'',text:'',scene:JSON.stringify(S),prompt:omniPrompt().text,from:'page',updatedAt:now});}
    else await DB.doc('clips/'+CUR).update({scene:JSON.stringify(S),prompt:omniPrompt().text,from:'page',updatedAt:now});
    loadedStamp=now; sceneKeyLoaded=sceneKey(S); markDirty(); say(`Сцена сохранена ${stamp(now)}.`);
  }catch(e){say('Не удалось сохранить: '+((e&&e.message)||'нет доступа к записи')+'. Скопируйте JSON сцены во вкладке «Сцена» и пришлите в чат.');}
};
$('#newClip').onclick=async()=>{
  if(!DB) return;
  const n=(CLIPS.reduce((m,c)=>Math.max(m,+c.order||0),0))+1, id='clip'+n, now=new Date().toISOString();
  const base=JSON.parse(JSON.stringify(S)); base.cams=base.cams.slice(0,1).map(c=>Object.assign(c,{t0:0,dur:4,act:'',fin:''})); base.lines=[]; base.objects.forEach(o=>{if(o.keys&&o.keys.length){const k=o.keys[o.keys.length-1];Object.assign(o,{x:k.x,y:k.y,az:k.az,lean:k.lean,hf:k.hf,dz:k.dz});o.keys=[];}});
  try{await DB.doc('clips/'+id).set({order:n,title:'Новый блок '+n,summary:'',text:'',scene:JSON.stringify(base),prompt:'',from:'page',updatedAt:now}); CUR=id; S=normalize(base); loadedStamp=now; clearMeshes(); refreshAll(); sceneKeyLoaded=sceneKey(S); renderClips(); say(`Создан блок ${n} в той же локации. Опишите его текст слева.`);}
  catch(e){say('Не удалось создать блок.');}
};
function onClipsChanged(){
  const cur=CLIPS.find(c=>c.id===CUR), ban=$('#clipBanner');
  if(cur&&cur.updatedAt&&cur.updatedAt>loadedStamp&&cur.from==='claude'){
    if(!isDirty()){loadClip(CUR,`Claude обновил блок ${cur.order} (${stamp(cur.updatedAt)}).`);return;}
    ban.hidden=false; ban.innerHTML=`Claude обновил этот блок (${esc(stamp(cur.updatedAt))}), а у вас здесь несохранённые изменения. <button class="small" id="reloadClip">Взять версию Claude</button>`;
    $('#reloadClip').onclick=()=>loadClip(CUR,'Загружена версия Claude.');
  }
}
(async()=>{
  try{ DB=(window.claude&&window.claude.use)?await window.claude.use('db'):null; }catch(e){DB=null;}
  if(!DB){$('#clips').innerHTML='<p class="empty">Блоки сценария видны, когда вы вошли в claude.ai. Сейчас работает одна сцена в этом браузере.</p>';return;}
  $('#saveClip').hidden=false; $('#newClip').hidden=false;
  let metaSeen=false;
  const savedCur=(()=>{try{return localStorage.getItem(KEY+'-cur');}catch(e){return null;}})();
  function pickInitial(){
    if(CUR||!CLIPS.length||!metaSeen) return;
    const id=(savedCur&&CLIPS.some(c=>c.id===savedCur))?savedCur:(META&&META.activeClip&&CLIPS.some(c=>c.id===META.activeClip))?META.activeClip:CLIPS[0].id;
    loadClip(id,'');
  }
  DB.collection('clips').onSnapshot(qs=>{
    CLIPS=qs.docs.map(d=>Object.assign({id:d.id},d.data())).sort((a,b)=>(+a.order||0)-(+b.order||0));
    pickInitial(); renderClips(); onClipsChanged();
  },()=>say('Не удалось прочитать блоки.'));
  DB.doc('project/meta').onSnapshot(s=>{
    META=s.exists?s.data():null;
    if(!metaSeen){metaSeen=true; lastOpen=(META&&META.activeStamp)||'';}
    else if(META&&META.activeClip&&(META.activeStamp||'')!==lastOpen&&CLIPS.some(c=>c.id===META.activeClip)){
      lastOpen=META.activeStamp||''; if(META.activeClip!==CUR) loadClip(META.activeClip,'Claude открыл этот блок.');
    }
    pickInitial(); renderAssets(); renderClips();
  },()=>{metaSeen=true; pickInitial();});
})();

/* ---------- change summary for the chat ---------- */
let base0=null, text0='';
function snapBase(){base0=JSON.parse(JSON.stringify(S)); const c=CLIPS.find(x=>x.id===CUR); text0=c?(c.text||''):'';}
function diffSummary(){
  if(!base0) return [];
  const out=[], A=base0, B=S, r=v=>+(+v).toFixed(2);
  if(r(A.sun.az)!==r(B.sun.az)||r(A.sun.el)!==r(B.sun.el)) out.push(`солнце ${r(A.sun.az)}°/${r(A.sun.el)}° → ${r(B.sun.az)}°/${r(B.sun.el)}°`);
  const F={x:'X',y:'Y',z:'высота',f:'объектив',roll:'завал',move:'движение',amt:'величина движения',t0:'начало',dur:'длительность',target:'цель',ax:'сдвиг наведения',th:'высота наведения',dof:'ГРИП',focus:'фокус',rackTo:'перевод фокуса',rackAt:'секунда перевода',pov:'чьими глазами',keys:'ключи камеры',act:'действие',fin:'финал',name:'название'};
  B.cams.forEach((c,i)=>{const o=A.cams.find(x=>x.id===c.id); if(!o){out.push(`добавлена камера ${i+1} «${c.name}»`);return;}
    const ch=Object.keys(F).filter(k=>JSON.stringify(o[k])!==JSON.stringify(c[k])).map(k=>k==='keys'?`ключи камеры (${(o.keys||[]).length} → ${(c.keys||[]).length})`:['act','fin','name'].includes(k)?F[k]:`${F[k]} ${typeof o[k]==='number'?r(o[k]):o[k]||'—'} → ${typeof c[k]==='number'?r(c[k]):c[k]||'—'}`);
    if(ch.length) out.push(`камера ${i+1} «${c.name}»: ${ch.join(', ')}`);});
  A.cams.forEach(o=>{if(!B.cams.some(c=>c.id===o.id)) out.push(`удалена камера «${o.name}»`);});
  B.objects.forEach(o=>{const p=A.objects.find(x=>x.id===o.id); if(!p){out.push(`добавлен объект ${o.tag}`);return;}
    const ch=[]; if(r(p.x)!==r(o.x)||r(p.y)!==r(o.y)) ch.push('позиция'); if(r(p.az)!==r(o.az)) ch.push('поворот');
    if(JSON.stringify(p.keys)!==JSON.stringify(o.keys)) ch.push(`ключи анимации (${p.keys.length} → ${o.keys.length})`);
    if(p.tag!==o.tag) ch.push(`тег ${p.tag} → ${o.tag}`); if(r(p.w)!==r(o.w)||r(p.d)!==r(o.d)||r(p.h)!==r(o.h)) ch.push('размер');
    if(ch.length) out.push(`${o.tag}: ${ch.join(', ')}`);});
  A.objects.forEach(p=>{if(!B.objects.some(o=>o.id===p.id)) out.push(`удалён объект ${p.tag}`);});
  if(JSON.stringify(A.lines||[])!==JSON.stringify(B.lines||[])) out.push(`реплики: ${(A.lines||[]).length} → ${(B.lines||[]).length}${(B.lines||[]).map(l=>` «${(l.text||'').slice(0,40)}»`).join(',')}`);
  if(JSON.stringify(A.omni)!==JSON.stringify(B.omni)) out.push('поля Omni (персонаж/мир/звук)');
  const c=CLIPS.find(x=>x.id===CUR); if(c&&$('#blockText').value!==text0) out.push('текст блока');
  return out;
}
function changeMessage(){
  const c=CLIPS.find(x=>x.id===CUR), d=diffSummary();
  return `Превиз · блок ${c?c.order:'?'} «${c?c.title:''}» сохранён. Изменения: ${d.length?d.join('; '):'без изменений сцены'}.`;
}
let CM=null, cmState='off';
function updateCm(){ const el=$('#cmState'); if(!el) return; el.textContent=cmState==='available'?'● связь с Claude':'○ Claude — через копирование'; el.classList.toggle('ok',cmState==='available'); }
async function checkCm(){ if(!CM){cmState='off';updateCm();return;} try{cmState=await CM.canSendToClaude();}catch(e){cmState='off';} updateCm(); }
CM=null; checkCm();
(function(){
  const saveBtn=$('#saveClip'), orig=saveBtn.onclick;
  saveBtn.onclick=async e=>{ // just saves the scene — nothing is sent to Claude
    const msg=changeMessage(), changes=diffSummary();
    await orig.call(saveBtn,e);
    if(DB&&CUR){try{await DB.collection('log').add({clip:CUR,message:msg,changes,sent:false,at:new Date().toISOString()});}catch(err){}}
    snapBase(); say('Сцена сохранена.');
  };
})();
async function sendClaude(msg,anchorEl){
  const c=CLIPS.find(x=>x.id===CUR); let sent=false, thread=c&&c.thread||'';
  if(CM&&cmState==='available'){
    try{
      if(thread){try{await CM.sendToClaude({threadId:thread,text:msg});sent=true;}catch(err){if(!err||err.code!=='not_found')throw err;thread='';}}
      if(!sent){const anchor=await CM.anchorFor(anchorEl);const r=await CM.sendToClaude({anchor,text:msg});thread=r.threadId;sent=true;}
    }catch(err){sent=false;}
  }
  if(sent&&thread&&c&&c.thread!==thread){try{await DB.doc('clips/'+CUR).update({thread});}catch(e){}}
  if(!sent){let ok=false; try{await navigator.clipboard.writeText(msg);ok=true;}catch(e){} const box=$('#chatMsg'); box.hidden=false; $('#chatMsgText').value=msg; $('#chatMsgHint').textContent=ok?'Скопировано. Вставьте в чат Claude и отправьте.':'Скопируйте текст в чат Claude.';}
  return sent;
}
$('#chatMsgClose').onclick=()=>{$('#chatMsg').hidden=true;};
$('#chatMsgCopy').onclick=e=>copyText($('#chatMsgText').value,e.target,$('#chatMsgText'));


/* ---------- simple articulated rigs: person (mannequin), dog, bush ----------
   Pure forward kinematics in the object's local frame: x sideways, y up, z forward (+z = facing).
   rigPose returns bones {a,b,r,c} (cylinders between points) and balls {p,r,c}; colors: body, skin, dark, nose. */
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
function rigMotion(raw,t){ // walk/trot amount k and gait phase from the object's own key motion
  const spd=(t0,t1)=>{const a=evalObj(raw,t0), c=evalObj(raw,t1); return Math.hypot(c.x-a.x,c.y-a.y)/Math.max(1e-3,t1-t0);};
  const v=spd(Math.max(0,t-0.06),Math.max(0.06,t)), stride=raw.kind==='dog'?1.1*raw.d:0.8*raw.h, vmax=raw.kind==='dog'?1.4:1.1;
  let dist=0, prev=evalObj(raw,0); for(let u=0.05;u<=t+1e-6;u+=0.05){const c=evalObj(raw,u); dist+=Math.hypot(c.x-prev.x,c.y-prev.y); prev=c;}
  return {k:Math.min(1,v/vmax), ph:2*Math.PI*dist/stride};
}
function gsSeat(o){const so=o.pose&&o.pose.sit&&obj(o.pose.sit); return so?{seatY:(so.dz||0)+so.h-(o.dz||0)}:{};}
function poseRig(b,o){
  if(b.userData.rig&&b.userData.rig.gs){window.GSPose.update(b,o,gsSeat(o));return;}
  const R=b.userData.rig; if(!R) return; b.scale.y=1;
  if(R.static){b.rotation.x=0; return;}
  const raw=obj(o.id)||o, m=raw.keys&&raw.keys.length?rigMotion(raw,S.T):{k:0,ph:0};
  const oo=Object.assign({},o,{__acts:rigActs(o,S.T)}); const P=rigPose(oo,S.T,m.k,m.ph); b.rotation.x=P.whole?P.whole*Math.PI/180:0; applyRig(b,P);
}

function rigIK(S,T,a,b,pole){ // two-bone IK: shoulder S to target T, bend toward pole
  let d=rv(T.x-S.x,T.y-S.y,T.z-S.z), L=Math.hypot(d.x,d.y,d.z)||1e-4; const u=rv(d.x/L,d.y/L,d.z/L);
  L=Math.min(Math.max(L,Math.abs(a-b)+1e-3),a+b-1e-3);
  const ca=(a*a+L*L-b*b)/(2*a*L), sa=Math.sqrt(Math.max(0,1-ca*ca));
  const pd=pole.x*u.x+pole.y*u.y+pole.z*u.z, n=rnorm(rv(pole.x-u.x*pd,pole.y-u.y*pd,pole.z-u.z*pd));
  const el=rv(S.x+u.x*a*ca+n.x*a*sa, S.y+u.y*a*ca+n.y*a*sa, S.z+u.z*a*ca+n.z*a*sa);
  return {el, wr:rv(S.x+u.x*L,S.y+u.y*L,S.z+u.z*L)};
}
function actW(a,t){ // ease in/out weight of an action at time t
  const r=0.35, t1=a.t0+a.dur; if(t<a.t0-r) return 0;
  if(t<a.t0) return 0; const up=Math.min(1,(t-a.t0)/r); if(t<=t1) return up*up*(3-2*up);
  if(a.hold) return 1; const dn=1-Math.min(1,(t-t1)/r); return dn*dn*(3-2*dn);
}
function rigToLocal(o,W){const az=o.az*Math.PI/180, dx=W.x-o.x, dy=W.y-o.y; return rv(-dx*Math.cos(az)+dy*Math.sin(az), W.z-(o.dz||0), dx*Math.sin(az)+dy*Math.cos(az));}
function rigToWorld(o,l){const az=o.az*Math.PI/180; return {x:o.x-Math.cos(az)*l.x+Math.sin(az)*l.z, y:o.y+Math.sin(az)*l.x+Math.cos(az)*l.z, z:(o.dz||0)+l.y};}
function rigTargetWorld(id,part,t){
  if(id==='cam'){const c=viewCam(); if(!c) return null; const cs=camState(c,t); return {x:cs.x,y:cs.y,z:cs.z};}
  const raw=obj(id); if(!raw) return null; const e=evalObj(raw,t);
  if(e.kind==='person'||e.kind==='dog'){const m=raw.keys&&raw.keys.length?rigMotion(raw,t):{k:0,ph:0}; const P=rigPose(e,t,m.k,m.ph); const a=P.anchors&&(P.anchors[part]||P.anchors.head); if(a) return rigToWorld(e,a);}
  const ep=eyePoint(e); return {x:ep.x,y:ep.y,z:ep.z};
}
function rigActs(o,t){ // active actions of this object with weights and local targets
  return (o.acts||[]).map(a=>{const w=actW(a,t); if(w<=0) return null; const W=rigTargetWorld(a.target,a.type==='pet'?'back':'head',t); if(!W) return null;
    let T=rigToLocal(o,W); if(a.type==='pet'&&obj(a.target)&&obj(a.target).kind==='dog'){const H=rigTargetWorld(a.target,'head',t); if(H) T=rigToLocal(o,{x:H.x,y:H.y,z:H.z+0.1});}
    return {type:a.type,hand:a.hand||'auto',w,T};}).filter(Boolean);
}
/* ---------- cine lens sets: name, sensor format, focal set, look (for prompts) ---------- */
const LENSES={
  '':{name:'Без серии (только мм)',fmt:'FF'},
  sig:{name:'ARRI Signature Prime',fmt:'FF',t:'T1.8',f:[12,15,18,21,25,29,35,40,47,58,75,95,125,150,200,280],look:'clean, natural skin tones, smooth gentle bokeh, low distortion'},
  sup:{name:'ZEISS Supreme Prime',fmt:'FF',t:'T1.5',f:[15,18,21,25,29,35,50,65,85,100,135,150,200],look:'crisp modern image with a gentle focus fall-off and smooth bokeh'},
  s7:{name:'Cooke S7/i',fmt:'FF',t:'T2.0',f:[16,18,21,25,27,32,40,50,65,75,100,135,180],look:"warm 'Cooke look', soft focus roll-off, flattering on faces"},
  sumi:{name:'Leitz Summilux-C',fmt:'S35',t:'T1.4',f:[16,18,21,25,29,35,40,50,65,75,100,135],look:'very clean and sharp, even field, creamy bokeh'},
  mp:{name:'ARRI/ZEISS Master Prime',fmt:'S35',t:'T1.3',f:[12,14,16,18,21,25,27,32,35,40,50,65,75,100,135,150],look:'clean, high-contrast modern image, almost no flare or distortion'},
  up:{name:'ARRI/ZEISS Ultra Prime',fmt:'S35',t:'T1.9',f:[10,12,14,16,20,24,28,32,40,50,65,85,100,135,180],look:'neutral, sharp, classic feature-film look'},
  s4:{name:'Cooke S4/i',fmt:'S35',t:'T2.0',f:[12,14,16,18,21,25,27,32,35,40,50,65,75,100,135,150,180,300],look:"warm 'Cooke look', soft focus roll-off, gentle contrast"},
  pan:{name:'Cooke Panchro/i Classic',fmt:'S35',t:'T2.2',f:[18,21,25,27,32,40,50,65,75,100,135,152],look:'vintage warmth, lower contrast, soft glowing highlights, swirly bokeh'},
  k35:{name:'Canon K35',fmt:'S35',t:'T1.3–1.5',f:[18,24,35,55,85],look:'vintage 1970s look: warm, low contrast, soft halation and warm flares'},
  ss:{name:'ZEISS Super Speed',fmt:'S35',t:'T1.3',f:[18,25,35,50,85],look:'vintage 1980s look: soft edges, gentle flares, organic texture'},
  cana:{name:'Cooke Anamorphic/i',fmt:'ANA',t:'T2.3',f:[25,32,40,50,75,100,135,180,300],look:'oval bokeh, horizontal streak flares, gentle barrel bending at the edges, warm Cooke tones'},
  mana:{name:'ARRI Master Anamorphic',fmt:'ANA',t:'T1.9',f:[28,35,40,50,60,75,100,135,180],look:'clean anamorphic image, oval bokeh, subtle horizontal flares, very low distortion'},
  pvc:{name:'Panavision C-Series',fmt:'ANA',t:'T2.3',f:[35,40,50,60,75,100,150,180],look:'classic vintage anamorphic look, oval bokeh, blue horizontal streak flares, barrel distortion, soft edges'},
  orion:{name:'Atlas Orion',fmt:'ANA',t:'T2',f:[21,25,32,40,50,65,80,100],look:'vintage character, oval bokeh, blue horizontal streak flares'},
  opt:{name:'Angénieux Optimo 24–290',fmt:'S35',t:'T2.8',zoom:[24,290],look:'cinema zoom, clean and neutral, gentle warmth'},
  prem:{name:'Fujinon Premista 28–100',fmt:'FF',t:'T2.9',zoom:[28,100],look:'full-frame cinema zoom, clean, smooth bokeh'}
};
const FMT={FF:{k:1,txt:'full-frame sensor'},S35:{k:36/24.9,txt:'Super 35 sensor'},ANA:{k:36/44,txt:'2x anamorphic on Super 35'}};
const lensOf=c=>LENSES[(c&&c.lens)||'']||LENSES[''];
const lensCrop=c=>FMT[lensOf(c).fmt].k;
function lensTxt(c,f){f=f==null?c.f:f; const L=lensOf(c); if(!c.lens) return `${f} mm lens`;
  const k=lensCrop(c), eq=Math.round(f*k), what=L.zoom?`zoom lens at ${f} mm`:L.fmt==='ANA'?`${f} mm 2x anamorphic lens`:`${f} mm prime lens`;
  const fmtTxt=L.fmt==='FF'?'full-frame sensor':L.fmt==='S35'?`Super 35 sensor, framing like about ${eq} mm full frame`:`Super 35 anamorphic, framing like about ${eq} mm full frame`;
  return `${L.name} ${what} (${fmtTxt}) — ${L.look}`;}
const lensShort=c=>c.lens?`${lensOf(c).name} ${c.f} mm`:`${c.f} mm`;
/* the previz math works in full-frame millimetres: convert the chosen lens to its full-frame equivalent */
{const _cs=camState; camState=function(c,t){const r=_cs(c,t); const k=lensCrop(c); if(k!==1&&r) r.f=r.f*k; return r;};}
function lensUI(c){
  const host=document.querySelector('#camctl [data-k="f"]'); if(!host) return; const row=host.closest('.rng'); if(!row||document.getElementById('lensBox')) return;
  const L=lensOf(c), opts=Object.entries(LENSES).map(([id,v])=>`<option value="${id}"${(c.lens||'')===id?' selected':''}>${esc(v.name)}${v.fmt&&id?' · '+(v.fmt==='ANA'?'анаморф 2x':v.fmt==='S35'?'Super 35':'полный кадр'):''}</option>`).join('');
  const fs=L.f?`<label class="f"><span>Фокусное расстояние серии</span><select id="lensF">${L.f.map(v=>`<option value="${v}"${v===c.f?' selected':''}>${v} мм${v===c.f?'':''}</option>`).join('')}${L.f.includes(c.f)?'':`<option value="${c.f}" selected>${c.f} мм (вне серии)</option>`}</select></label>`:'';
  const box=document.createElement('div'); box.id='lensBox'; box.className='lensbox';
  box.innerHTML=`<label class="f"><span>Линейка объективов</span><select id="lensSel">${opts}</select></label>${fs}<p class="hint" id="lensHint">${c.lens?`${esc(L.name)} · ${L.t||''} · ${FMT[L.fmt].txt}; в превизе кадр как у ~${Math.round(c.f*lensCrop(c))} мм на полном кадре.<br>${esc(L.look)}`:'Выберите серию — её название, фокусное и характер картинки попадут в промт.'}</p>`;
  row.parentNode.insertBefore(box,row);
  box.querySelector('#lensSel').onchange=e=>{c.lens=e.target.value||undefined; const N=lensOf(c);
    if(N.f){const best=N.f.reduce((a,b)=>Math.abs(b-c.f)<Math.abs(a-c.f)?b:a,N.f[0]); if(best!==c.f) setCam(c,'f',best);} else if(N.zoom){setCam(c,'f',clamp(c.f,N.zoom[0],N.zoom[1]));}
    buildCamCtl(); update(); save();};
  const sf=box.querySelector('#lensF'); if(sf) sf.onchange=e=>{setCam(c,'f',+e.target.value); buildCamCtl(); update(); save();};
}
{const _b=buildCamCtl; buildCamCtl=function(){_b(); const c=S.cams.find(x=>x.id===S.active); if(c) lensUI(c);};}
/* ---------- frame-exact H.264 MP4 (WebCodecs): a keyframe every second and at every cut, full index, moov first — seekable in any player ---------- */
const MP4ENC=(()=>{
  const CODEC='avc1.42E01F'; // H.264 Baseline 3.1: no B-frames, 1280×720@24 fits, plays everywhere
  async function supported(W,H,fps){ try{ if(!window.VideoEncoder||!window.VideoFrame) return false; const s=await VideoEncoder.isConfigSupported({codec:CODEC,width:W,height:H,bitrate:8e6,framerate:fps,avc:{format:'avc'}}); return !!s.supported; }catch(e){ return false; } }
  const u32=v=>[(v>>>24)&255,(v>>>16)&255,(v>>>8)&255,v&255], u16=v=>[(v>>>8)&255,v&255], str=s=>Array.from(s).map(c=>c.charCodeAt(0));
  function box(type,...parts){ let len=8; const flat=[]; parts.forEach(p=>{ if(p instanceof Uint8Array){flat.push(p); len+=p.length;} else {const a=Uint8Array.from(p); flat.push(a); len+=a.length;} });
    const out=new Uint8Array(len); out.set(u32(len),0); out.set(str(type),4); let o=8; flat.forEach(a=>{out.set(a,o); o+=a.length;}); return out; }
  const full=(type,ver,flags,...parts)=>box(type,[ver,(flags>>16)&255,(flags>>8)&255,flags&255],...parts);
  const MATRIX=[...u32(0x10000),...u32(0),...u32(0),...u32(0),...u32(0x10000),...u32(0),...u32(0),...u32(0),...u32(0x40000000)];
  function mux(samples,avcC,W,H,fps){
    const TS=fps*1000, DELTA=1000, N=samples.length, durMs=Math.round(N*1000/fps);
    const ftyp=box('ftyp',str('isom'),u32(512),str('isom'),str('iso2'),str('avc1'),str('mp41'));
    const avc1=box('avc1',[0,0,0,0,0,0],u16(1),u16(0),u16(0),u32(0),u32(0),u32(0),u16(W),u16(H),u32(0x480000),u32(0x480000),u32(0),u16(1),
      [11,...str('Previz Omni'),...new Array(20).fill(0)],u16(0x18),u16(0xffff),box('avcC',avcC));
    const keys=samples.map((s,i)=>s.key?i+1:0).filter(Boolean);
    const stbl=offset=>box('stbl',full('stsd',0,0,u32(1),avc1),full('stts',0,0,u32(1),u32(N),u32(DELTA)),full('stss',0,0,u32(keys.length),...keys.map(u32)),
      full('stsc',0,0,u32(1),u32(1),u32(N),u32(1)),full('stsz',0,0,u32(0),u32(N),...samples.map(s=>u32(s.data.length))),full('stco',0,0,u32(1),u32(offset)));
    const moov=offset=>box('moov',
      full('mvhd',0,0,u32(0),u32(0),u32(1000),u32(durMs),u32(0x10000),u16(0x100),u16(0),u32(0),u32(0),MATRIX,new Array(24).fill(0),u32(2)),
      box('trak',full('tkhd',0,3,u32(0),u32(0),u32(1),u32(0),u32(durMs),u32(0),u32(0),u16(0),u16(0),u16(0),u16(0),MATRIX,u32(W*65536),u32(H*65536)),
        box('mdia',full('mdhd',0,0,u32(0),u32(0),u32(TS),u32(N*DELTA),u16(0x55c4),u16(0)),
          full('hdlr',0,0,u32(0),str('vide'),u32(0),u32(0),u32(0),[...str('VideoHandler'),0]),
          box('minf',full('vmhd',0,1,u16(0),u16(0),u16(0),u16(0)),box('dinf',full('dref',0,0,u32(1),full('url ',0,1))),stbl(offset)))));
    const size=samples.reduce((a,s)=>a+s.data.length,0), m0=moov(0), off=ftyp.length+m0.length+8, m=moov(off);
    const out=new Uint8Array(ftyp.length+m.length+8+size); let o=0; out.set(ftyp,o); o+=ftyp.length; out.set(m,o); o+=m.length; out.set(u32(8+size),o); out.set(str('mdat'),o+4); o+=8;
    samples.forEach(s=>{out.set(s.data,o); o+=s.data.length;}); return out;
  }
  // draw(i) must paint frame i onto `canvas`; keyAt(i) → true for frames that must be keyframes (cuts)
  async function encode(canvas,W,H,fps,N,draw,keyAt,onTick){
    const samples=[]; let avcC=null, err=null;
    const enc=new VideoEncoder({output:(chunk,meta)=>{ if(meta&&meta.decoderConfig&&meta.decoderConfig.description&&!avcC) avcC=new Uint8Array(meta.decoderConfig.description); const d=new Uint8Array(chunk.byteLength); chunk.copyTo(d); samples.push({data:d,key:chunk.type==='key',ts:chunk.timestamp}); }, error:e=>{err=e;}});
    enc.configure({codec:CODEC,width:W,height:H,bitrate:8e6,framerate:fps,latencyMode:'quality',avc:{format:'avc'}});
    for(let i=0;i<N;i++){ if(err) throw err; await draw(i);
      const f=new VideoFrame(canvas,{timestamp:Math.round(i*1e6/fps),duration:Math.round(1e6/fps)}); enc.encode(f,{keyFrame:i===0||i%fps===0||(keyAt&&keyAt(i))}); f.close();
      while(enc.encodeQueueSize>3) await new Promise(r=>setTimeout(r,5)); if(onTick&&i%6===0) onTick(i,N); }
    await enc.flush(); enc.close(); if(err) throw err; if(!avcC) throw new Error('no avcC');
    samples.sort((a,b)=>a.ts-b.ts); return mux(samples,avcC,W,H,fps);
  }
  return {supported,encode,mux};
})();
/* ---------- cockpit UI: tabs, assets drawer, sun handle ---------- */
function showTab(n){
  document.querySelectorAll('.tabs [data-tab]').forEach(b=>b.classList.toggle('on',b.dataset.tab===n));
  document.querySelectorAll('.tab').forEach(t=>t.hidden=t.dataset.tab!==n);
  try{localStorage.setItem(KEY+'-tab',n);}catch(e){}
}
document.querySelector('.tabs').addEventListener('click',e=>{const b=e.target.closest('[data-tab]'); if(b) showTab(b.dataset.tab);});
try{const t=localStorage.getItem(KEY+'-tab'); if(t&&document.querySelector(`.tab[data-tab="${t}"]`)) showTab(t);}catch(e){}
tv.addEventListener('pointerdown',()=>setTimeout(()=>{if(!drag||drag.kind==='pan'||drag.kind==='sun')return; if(S.sel) showTab(S.sel.type==='cam'?'cam':'obj');},0));
function setAssets(open){$('#assetsBox').hidden=!open; $('#assetsBtn').setAttribute('aria-expanded',String(open));}
$('#assetsBtn').onclick=()=>setAssets($('#assetsBox').hidden);
$('#assetsClose').onclick=()=>setAssets(false);
function sunHandle(){const sd=dir(S.sun.az),R=Math.min(TW,TH)/2-22;return [TW/2+sd.x*R,TH/2-sd.y*R];}

/* monitor tabs: 3D camera view / top-down plan; on the plan tab the camera view floats in a movable mini window */
const pip=document.createElement('div'); pip.className='pip'; pip.hidden=true;
pip.innerHTML='<div class="piphead" title="Тяните, чтобы переместить"><b>⠿ Камера</b><button class="small" aria-label="Вернуться на вкладку Камера">⤢</button></div><div class="pipbody"></div>';
document.body.appendChild(pip);
const pipBody=pip.querySelector('.pipbody'), viewEl=$('#view'), monEl=document.querySelector('.monitor');
function pipClamp(){const r=pip.getBoundingClientRect(); let x=Math.min(Math.max(0,r.left),innerWidth-60), y=Math.min(Math.max(0,r.top),innerHeight-40); pip.style.left=x+'px'; pip.style.top=y+'px';}
try{const p=JSON.parse(localStorage.getItem(KEY+'-pip')||'null'); if(p){pip.style.left=p.x+'px';pip.style.top=p.y+'px'; if(p.w) pip.style.width=p.w+'px';}}catch(e){}

function pipSave(){try{const r=pip.getBoundingClientRect(); localStorage.setItem(KEY+'-pip',JSON.stringify({x:r.left,y:r.top,w:r.width}));}catch(e){}}
(()=>{let d=null; const h=pip.querySelector('.piphead');
  h.addEventListener('pointerdown',e=>{if(e.target.closest('button'))return; const r=pip.getBoundingClientRect(); d={dx:e.clientX-r.left,dy:e.clientY-r.top}; h.setPointerCapture(e.pointerId); e.preventDefault();});
  h.addEventListener('pointermove',e=>{if(!d)return; pip.style.left=(e.clientX-d.dx)+'px'; pip.style.top=(e.clientY-d.dy)+'px'; pipClamp();});
  h.addEventListener('pointerup',()=>{if(d){d=null;pipSave();}});
  pip.querySelector('.piphead button').onclick=()=>showMon('cam');
})();
new ResizeObserver(()=>{if(!pip.hidden){sizeView();update();pipSave();}}).observe(pip);
function showMon(n){
  if(n==='plan'){pipBody.appendChild(viewEl); pip.hidden=false; if(!pip.style.left){const r=monEl.getBoundingClientRect(); pip.style.left=Math.max(10,r.right-pip.offsetWidth-8)+'px'; pip.style.top=(r.top+44)+'px';} pipClamp();}
  else{monEl.insertBefore(viewEl,monEl.firstChild); pip.hidden=true;}
  viewEl.hidden=false;
  document.querySelectorAll('.montabs [data-mon]').forEach(b=>b.classList.toggle('on',b.dataset.mon===n));
  document.querySelectorAll('.monitor .planbox').forEach(el=>el.hidden=n!=='plan');
  document.querySelectorAll('.montools').forEach(el=>el.hidden=el.dataset.for!==n);
  try{localStorage.setItem(KEY+'-mon',n);}catch(e){}
  requestAnimationFrame(()=>{sizeView();resizeTop();update();});
}
document.querySelector('.montabs').addEventListener('click',e=>{const b=e.target.closest('[data-mon]'); if(b) showMon(b.dataset.mon);});
try{const m=localStorage.getItem(KEY+'-mon'); if(m==='plan') showMon('plan');}catch(e){}

/* ---------- undo / redo: scene snapshots on every change (a drag = one step) ---------- */
const H={past:[],future:[],last:null,clip:null,busy:false,timer:0};
const histKey=()=>{const c=Object.assign({},S); delete c.T; delete c.sel; delete c.active; return JSON.stringify(c);};
function histReset(){H.past=[];H.future=[];H.last=histKey();H.clip=(typeof CUR!=='undefined')?CUR:null;histUI();}
function histCommit(){
  if(H.busy) return;
  const clip=(typeof CUR!=='undefined')?CUR:null;
  if(clip!==H.clip){histReset();return;}
  const k=histKey(); if(k===H.last) return;
  H.past.push(H.last); if(H.past.length>200) H.past.shift();
  H.future=[]; H.last=k; histUI();
}
const _saveOrig=save;
save=function(){_saveOrig(); clearTimeout(H.timer); H.timer=setTimeout(histCommit,350);};
function histApply(k){
  H.busy=true;
  const keep={T:S.T,sel:S.sel,active:S.active};
  S=normalize(Object.assign(JSON.parse(k),keep));
  if(!camBy(S.active)) S.active=(S.cams[0]||{}).id;
  if(S.sel&&!(S.sel.type==='cam'?camBy(S.sel.id):obj(S.sel.id))) S.sel=null;
  clearMeshes(); refreshAll(); H.last=histKey();
  clearTimeout(H.timer); setTimeout(()=>{H.busy=false;},400); histUI();
}
function undo(){ histCommit(); if(!H.past.length) return; H.future.push(H.last); histApply(H.past.pop()); say('Отменено. Осталось шагов назад: '+H.past.length); }
function redo(){ if(!H.future.length) return; H.past.push(H.last); histApply(H.future.pop()); say('Возвращено.'); }
function histUI(){const u=$('#undoBtn'),r=$('#redoBtn'); if(u)u.disabled=!H.past.length; if(r)r.disabled=!H.future.length;}
document.addEventListener('keydown',e=>{
  if(!(e.ctrlKey||e.metaKey)) return;
  if(/INPUT|TEXTAREA/.test(document.activeElement.tagName)&&!/range|checkbox/.test(document.activeElement.type||'')) return; // текст — своя отмена браузера
  const k=e.key.toLowerCase();
  if((k==='z'||k==='я')&&!e.shiftKey){e.preventDefault();undo();}
  else if(((k==='z'||k==='я')&&e.shiftKey)||k==='y'||k==='н'){e.preventDefault();redo();}
},true);
$('#undoBtn').onclick=undo; $('#redoBtn').onclick=redo;
setTimeout(histReset,0);

/* ---------- camera navigation in the monitor (mouse + Shift/Ctrl/Alt) and camera keys ---------- */
const NAVHELP=`<b>ЛКМ</b> — облёт вокруг точки интереса<br><b>СКМ</b> — сдвиг камеры влево/вправо и вверх/вниз<br><b>ПКМ</b> или <b>колесо</b> — наезд / отъезд<br><b>Shift + ЛКМ</b> — двигать точку интереса (куда смотрит)<br><b>Ctrl + ЛКМ</b> влево-вправо или <b>Ctrl + колесо</b> — объектив (зум)<br><b>Alt + ЛКМ</b> — завал горизонта<br><b>Shift + ПКМ</b> — только высота камеры<br>Включите <b>● Автоключ</b>, встаньте бегунком на нужную секунду и двигайте камеру — ключ ставится сам.`;
$('#navHelp').innerHTML=NAVHELP;
$('#navHelpBtn').onclick=e=>{e.stopPropagation();$('#navHelp').hidden=!$('#navHelp').hidden;};
const ak=$('#autoKey'); ak.checked=AUTOKEY;
ak.onchange=()=>{AUTOKEY=ak.checked; try{localStorage.setItem('previz-omni-autokey',AUTOKEY?'1':'0');}catch(e){} say(AUTOKEY?'Автоключ включён: движение камеры ставит ключ на текущей секунде.':'Автоключ выключен: правка сдвигает камеру целиком (все её ключи).'); markKeyed();};
function navCam(){const c=viewCam(); if(c&&S.active!==c.id){S.active=c.id; S.sel={type:'cam',id:c.id}; buildCamCtl();} return c;}
function markKeyed(){const c=viewCam(); viewEl.classList.toggle('keyed',!!(c&&AUTOKEY&&S.T>=c.t0&&S.T<=c.t0+c.dur));}
const v3=(a,b)=>({x:a.x-b.x,y:a.y-b.y,z:a.z-b.z});
let nav=null;
viewEl.addEventListener('contextmenu',e=>e.preventDefault());
tv.addEventListener('contextmenu',e=>e.preventDefault());
viewEl.addEventListener('pointerdown',e=>{
  if(e.target.closest('button,.navhelp')) return;
  const c=navCam(); if(!c) return;
  e.preventDefault(); viewEl.setPointerCapture(e.pointerId);
  let mode=null;
  if(e.button===0) mode=e.shiftKey?'poi':e.ctrlKey||e.metaKey?'lens':e.altKey?'roll':'orbit';
  else if(e.button===1) mode='truck';
  else if(e.button===2) mode=e.shiftKey?'height':'dolly';
  if(c.move==='pov'&&!['lens','roll'].includes(mode)){say('Это POV-камера: она сидит в глазах объекта. Двигайте сам объект или меняйте объектив (Ctrl) и завал (Alt).'); return;}
  const B=camBase(c,S.T), cs=camState(c,S.T);
  const fw={x:Math.sin(cs.yaw*RAD)*Math.cos(cs.pitch*RAD),y:Math.cos(cs.yaw*RAD)*Math.cos(cs.pitch*RAD),z:Math.sin(cs.pitch*RAD)};
  let D=5; if(c.mode==='target'){const ap=aimPoint(B,S.T); if(ap) D=Math.max(0.5,Math.hypot(ap.x-cs.x,ap.y-cs.y,ap.z-cs.z));}
  const P={x:cs.x+fw.x*D,y:cs.y+fw.y*D,z:cs.z+fw.z*D};
  if(mode==='poi'&&c.mode==='target'&&c.thAuto){const ap=aimPoint(B,S.T); c.thAuto=false; setCam(c,'th',ap?+ap.z.toFixed(2):1.5); buildCamCtl();}
  nav={mode,c,sx:e.clientX,sy:e.clientY,B:Object.assign({},camBase(c,S.T)),cs,fw,P,D};
  viewEl.classList.add('navving');
});
function navApplyPos(c,n,np){ // np = desired camera position as seen at S.T; keep the preset offset
  const off=v3(n.cs,n.B);
  setCam(c,'x',+(np.x-off.x).toFixed(3)); setCam(c,'y',+(np.y-off.y).toFixed(3)); setCam(c,'z',+Math.max(0.05,np.z-off.z).toFixed(3));
  if(c.mode==='free'){const l=lookAngles(np,n.P); setCam(c,'yaw',+l.yaw.toFixed(2)); setCam(c,'pitch',+l.pitch.toFixed(2));}
}
viewEl.addEventListener('pointermove',e=>{
  if(!nav) return;
  const n=nav,c=n.c,dx=e.clientX-n.sx,dy=e.clientY-n.sy,k=Math.max(0.004,n.D*0.0025);
  const cs=n.cs, rt={x:Math.cos(cs.yaw*RAD),y:-Math.sin(cs.yaw*RAD)};
  if(n.mode==='orbit'){
    const v=v3(cs,n.P), r=Math.hypot(v.x,v.y,v.z)||1, az=Math.atan2(v.x,v.y)*DEG-dx*0.4, el=clamp(Math.asin(v.z/r)*DEG+dy*0.3,-80,85);
    navApplyPos(c,n,{x:n.P.x+Math.sin(az*RAD)*Math.cos(el*RAD)*r,y:n.P.y+Math.cos(az*RAD)*Math.cos(el*RAD)*r,z:n.P.z+Math.sin(el*RAD)*r});
    if(c.mode==='free'){} }
  else if(n.mode==='truck'){
    const np={x:cs.x-rt.x*dx*k,y:cs.y-rt.y*dx*k,z:cs.z+dy*k};
    const off=v3(n.cs,n.B); setCam(c,'x',+(np.x-off.x).toFixed(3)); setCam(c,'y',+(np.y-off.y).toFixed(3)); setCam(c,'z',+Math.max(0.05,np.z-off.z).toFixed(3));
  }
  else if(n.mode==='height'){const off=v3(n.cs,n.B); setCam(c,'z',+Math.max(0.05,cs.z-dy*k-off.z).toFixed(3));}
  else if(n.mode==='dolly'){
    let s=-dy*k*2+dx*k*2; if(c.mode==='target') s=Math.min(s,n.D-0.3);
    const off=v3(n.cs,n.B), np={x:cs.x+n.fw.x*s,y:cs.y+n.fw.y*s,z:cs.z+n.fw.z*s};
    setCam(c,'x',+(np.x-off.x).toFixed(3)); setCam(c,'y',+(np.y-off.y).toFixed(3)); setCam(c,'z',+Math.max(0.05,np.z-off.z).toFixed(3));
  }
  else if(n.mode==='poi'){
    if(c.mode==='target'){setCam(c,'ax',+clamp((+n.B.ax||0)+dx*k,-3,3).toFixed(3)); setCam(c,'th',+clamp((+n.B.th||0)-dy*k,0,6).toFixed(3));}
    else {setCam(c,'yaw',+wrap360(n.B.yaw+dx*0.2).toFixed(2)); setCam(c,'pitch',+clamp(n.B.pitch-dy*0.2,-89,89).toFixed(2));}
  }
  else if(n.mode==='lens'){setCam(c,'f',Math.round(clamp(n.B.f*Math.exp(dx*0.005),12,200)));}
  else if(n.mode==='roll'){setCam(c,'roll',Math.round(clamp((+n.B.roll||0)+dx*0.2,-45,45)));}
  update(); syncPanels();
});
const navEnd=()=>{if(!nav)return; nav=null; viewEl.classList.remove('navving'); buildCamCtl(); update(); save();};
viewEl.addEventListener('pointerup',navEnd); viewEl.addEventListener('pointercancel',navEnd);
viewEl.addEventListener('wheel',e=>{
  if(e.target.closest('.navhelp')) return;
  const c=navCam(); if(!c) return; e.preventDefault();
  const step=e.deltaY<0?1:-1;
  if(e.ctrlKey||e.metaKey){setCam(c,'f',Math.round(clamp(camBase(c,S.T).f*(step>0?1.06:1/1.06),12,200)));}
  else { if(c.move==='pov') return;
    const B=camBase(c,S.T), cs=camState(c,S.T), fw={x:Math.sin(cs.yaw*RAD)*Math.cos(cs.pitch*RAD),y:Math.cos(cs.yaw*RAD)*Math.cos(cs.pitch*RAD),z:Math.sin(cs.pitch*RAD)};
    let D=5; if(c.mode==='target'){const ap=aimPoint(B,S.T); if(ap) D=Math.hypot(ap.x-cs.x,ap.y-cs.y,ap.z-cs.z);}
    let s=step*Math.max(0.05,D*0.08); if(c.mode==='target'&&s>0) s=Math.min(s,D-0.3); if(s<=0&&step>0) return;
    setCam(c,'x',+(B.x+fw.x*s).toFixed(3)); setCam(c,'y',+(B.y+fw.y*s).toFixed(3)); setCam(c,'z',+Math.max(0.05,B.z+fw.z*s).toFixed(3));
  }
  update(); syncPanels(); clearTimeout(viewEl._wt); viewEl._wt=setTimeout(()=>{buildCamCtl();save();},300);
},{passive:false});
// key buttons
function camKeysAbs(c){return (c.keys||[]).map(k=>c.t0+k.r);}
$('#keyAdd').onclick=()=>{const c=navCam(); if(!c) return; if(S.T<c.t0-0.001||S.T>c.t0+c.dur+0.001){say('Бегунок вне этого шота — ключ камеры ставится только внутри шота.');return;} camKeyAt(c,S.T,true); update(); save(); say(`Ключ камеры на ${fmt(S.T,2)} с. Ключей: ${c.keys.length}.`);};
$('#keyDel').onclick=()=>{const c=navCam(); if(!c||!c.keys) return; const r=S.T-c.t0, n=c.keys.length; c.keys=c.keys.filter(k=>Math.abs(k.r-r)>=0.04); if(c.keys.length===n){say('На этой секунде ключа камеры нет.');return;} buildCamCtl(); update(); save(); say('Ключ удалён.');};
$('#keyClear').onclick=()=>{const c=navCam(); if(!c||!(c.keys||[]).length) return; const B=camBase(c,S.T); CK.forEach(k=>{if(B[k]!=null)c[k]=B[k];}); c.keys=[]; buildCamCtl(); update(); save(); say('Ключи камеры сброшены; камера осталась в текущем положении.');};
$('#keyPrev').onclick=()=>{const c=navCam(); if(!c) return; const t=camKeysAbs(c).filter(t=>t<S.T-0.01).pop(); if(t!=null) setT(t);};
$('#keyNext').onclick=()=>{const c=navCam(); if(!c) return; const t=camKeysAbs(c).find(t=>t>S.T+0.01); if(t!=null) setT(t);};
const _upd=update; update=function(){_upd(); markKeyed();};

/* ---------- always-visible controls hint above the monitor ---------- */
const HINTS={
  cam:[['ЛКМ','облёт'],['СКМ','сдвиг ↔ ↕'],['ПКМ / колесо','наезд'],['Shift+ЛКМ','куда смотрит'],['Ctrl+ЛКМ / Ctrl+колесо','объектив'],['Alt+ЛКМ','завал'],['Shift+ПКМ','высота']],
  plan:[['ЛКМ по объекту/камере','двигать'],['кружок на стрелке','повернуть'],['СКМ / ПКМ','двигать вид'],['колесо','масштаб'],['☀ на краю','тянуть солнце'],['стрелки / Q E','шаг 10 см / поворот 5°'],['пробел','играть']]
};
let hintMin=false; try{hintMin=localStorage.getItem('previz-omni-hintmin')==='1';}catch(e){}
function renderHints(){
  const n=document.querySelector('.montabs .on')?.dataset.mon||'cam', el=$('#navStrip');
  el.classList.toggle('min',hintMin);
  el.innerHTML=`<span class="nslbl">${n==='plan'?'План:':'Камера:'}</span>`+HINTS[n].map(([k,v])=>`<span class="k"><b>${k}</b>${v}</span>`).join('')+`<button class="small hide" id="hintToggle">${hintMin?'Показать подсказки':'Скрыть'}</button>`;
  $('#hintToggle').onclick=()=>{hintMin=!hintMin; try{localStorage.setItem('previz-omni-hintmin',hintMin?'1':'0');}catch(e){} renderHints(); requestAnimationFrame(()=>{sizeView();resizeTop();update();});};
}
document.querySelector('.montabs').addEventListener('click',()=>setTimeout(renderHints,0));
renderHints();

/* ---------- timecode (sec:frame), fps, draggable playhead ---------- */
let FPS=24; try{FPS=+localStorage.getItem('previz-omni-fps')||24;}catch(e){}
$('#fps').value=String(FPS);
const pad2=n=>String(n).padStart(2,'0');
const snapF=t=>Math.round(t*FPS)/FPS;
function tcFmt(t){const f=Math.round(t*FPS), s=Math.floor(f/FPS), fr=f-s*FPS; return `${pad2(s)}:${pad2(fr)}`;}
function tcParse(v){
  v=String(v).trim().replace(',','.'); if(!v) return null;
  if(/^\d+f$/i.test(v)) return (+v.slice(0,-1))/FPS;
  if(v.includes(':')){const p=v.split(':').map(Number); if(p.some(isNaN)) return null; const fr=p.pop(), s=p.pop()||0, m=p.pop()||0; return m*60+s+fr/FPS;}
  const n=parseFloat(v); return isNaN(n)?null:n;
}
function syncTC(){const el=$('#tc'); if(document.activeElement!==el) el.value=tcFmt(S.T); $('#tcTotal').textContent=`/ ${tcFmt(totalT())} · кадр ${Math.round(S.T*FPS)}`;}
$('#tc').addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault(); const t=tcParse(e.target.value); if(t!=null){setT(snapF(t)); if(S.sel&&S.sel.type==='obj')buildInspector();} e.target.blur();} if(e.key==='Escape'){e.target.blur();}});
$('#tc').addEventListener('blur',()=>syncTC());
$('#tc').addEventListener('focus',e=>e.target.select());
$('#fps').onchange=e=>{FPS=+e.target.value; try{localStorage.setItem('previz-omni-fps',String(FPS));}catch(er){} syncTC();};
// , and . step one frame
document.addEventListener('keydown',e=>{if(/INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName))return; if(e.key===','||e.key==='б'){e.preventDefault();setT(snapF(Math.max(0,S.T-1/FPS)));} else if(e.key==='.'||e.key==='ю'){e.preventDefault();setT(snapF(Math.min(totalT(),S.T+1/FPS)));}});
{const _u2=update; update=function(){_u2(); syncTC();};}
syncTC();

/* ---------- timeline: ruler (scrub) · shots · labelled key tracks (drag / delete keys) ---------- */
(()=>{const old=$('#lanes'), L=old.cloneNode(false); old.replaceWith(L);})();
let KSEL=null; // {kind:'cam'|'obj', id, i}
function keyList(kind,id){if(kind==='cam'){const c=camBy(id);return c?(c.keys||[]):[];} const o=obj(id);return o?o.keys:[];}
function keyTime(kind,id,k){return kind==='cam'?camBy(id).t0+k.r:k.t;}
drawLanes=function(){
  const T=totalT(), vc=viewCam(), L=$('#lanes'), pct=t=>(clamp(t,0,T)/T*100).toFixed(3)+'%';
  let ticks=''; for(let s=0;s<=Math.floor(T);s++) ticks+=`<span class="tick" style="left:${pct(s)}">${s}</span>`;
  const key=(kind,id,k,i,lab)=>{const on=KSEL&&KSEL.kind===kind&&KSEL.id===id&&KSEL.i===i, t=keyTime(kind,id,k);
    return `<div class="tl-key ${kind}${on?' on':''}" data-kind="${kind}" data-id="${id}" data-i="${i}" style="left:${pct(t)}" title="${esc(lab)} · ключ на ${tcFmt(t)}\nТянуть — сдвиг по времени · двойной клик или Delete — удалить"></div>`;};
  let rows=`<div class="tl-row ruler"><div class="tl-lab">Время</div><div class="tl-track scrub">${ticks}</div></div>`;
  rows+=`<div class="tl-row"><div class="tl-lab">Шоты</div><div class="tl-track">${S.cams.map((c,i)=>`<div class="seg${c===vc?' on':''}" data-id="${c.id}" style="left:${pct(c.t0)};width:${(c.dur/T*100).toFixed(3)}%" title="${esc(c.name)} · ${fmt(c.dur,2)} с"><span class="sl">${i+1} · ${MOVES[c.move].name} · ${fmt(c.dur,1)} с</span><i class="edge" data-edge="${i}" title="Тяните: сдвинуть склейку (длина соседних шотов)"></i></div>`).join('')}</div></div>`;
  S.cams.forEach((c,ci)=>{if(!(c.keys||[]).length)return; const lab=`🎥 Камера ${ci+1}`;
    rows+=`<div class="tl-row"><div class="tl-lab cam" title="${esc(c.name)} — ключи положения и оптики камеры">${lab}</div><div class="tl-track"><div class="shotspan" style="left:${pct(c.t0)};width:${(c.dur/T*100).toFixed(3)}%"></div>${c.keys.map((k,i)=>key('cam',c.id,k,i,`${lab} «${c.name}»`)).join('')}</div></div>`;});
  S.objects.forEach(o=>{if(!o.keys.length&&!(o.acts||[]).length)return; const lab=`${o.kind==='person'||/^(horse|dog)$/.test(o.kind)?'🚶':'📦'} ${o.tag}`;
    const ACT_L={look:'👁 смотрит',reach:'✋ тянется',pet:'✋ гладит'}, trW=Math.max(200,($('#lanes').clientWidth||800)-132), lanesEnd=[];
    const ac=(o.acts||[]).map((a,i)=>({a,i})).sort((p,q)=>p.a.t0-q.a.t0).map(({a,i})=>{const tg=a.target==='cam'?'камеру':(obj(a.target)||{}).tag||'?', txt=`${ACT_L[a.type]||a.type} ${tg}`;
      const labT=(txt.length*6.6+16)/trW*T, end=a.t0+Math.max(a.dur,labT); let sub=lanesEnd.findIndex(e=>e<=a.t0-0.05); if(sub<0){sub=lanesEnd.length; lanesEnd.push(0);} lanesEnd[sub]=end;
      return `<div class="tl-act ${a.type}" data-id="${o.id}" data-ai="${i}" style="left:${pct(a.t0)};width:${(a.dur/T*100).toFixed(3)}%;top:${18+sub*19}px" title="${ACT_L[a.type]||a.type} → ${esc(tg)} · ${tcFmt(a.t0)}–${tcFmt(a.t0+a.dur)}${a.hold?' и держит':''}\nТянуть — сдвиг, за правый край — длина · правка в инспекторе объекта"><span>${esc(txt)}</span></div>`;}).join('');
    rows+=`<div class="tl-row${ac?' tall':''}"${ac?` style="min-height:${20+lanesEnd.length*19}px"`:''}><div class="tl-lab obj" title="${esc(o.label||o.tag)} — ключи движения и действия">${esc(lab)}</div><div class="tl-track">${o.keys.map((k,i)=>key('obj',o.id,k,i,`${o.tag}`)).join('')}${ac}</div></div>`;});
  if((S.lines||[]).length) rows+=`<div class="tl-row"><div class="tl-lab">💬 Реплики</div><div class="tl-track">${S.lines.map((l,li)=>{const w=obj(l.who);return `<div class="ln" data-li="${li}" style="left:${pct(l.t)};width:${(lineDur(l)/T*100).toFixed(3)}%" title="${esc(l.text||'')}">${esc((w?w.label:'?')+': '+(l.text||'…'))}</div>`;}).join('')}</div></div>`;
  L.innerHTML=`<div class="tl">${rows}<div class="tl-ph" style="--f:${(S.T/T).toFixed(4)}"></div></div>`;
  $('#time').max=T; $('#time').value=S.T; $('#montage').checked=!!S.montage;
};
(()=>{const L=$('#lanes'); let drag=null;
  const tAt=e=>{const tr=L.querySelector('.tl-track'); const r=tr.getBoundingClientRect(); return snapF(clamp((e.clientX-r.left)/r.width*totalT(),0,totalT()));};
  L.addEventListener('pointerdown',e=>{
    if(e.button!==0) return;
    const k=e.target.closest('.tl-key');
    L.setPointerCapture(e.pointerId);
    if(k){const kind=k.dataset.kind,id=k.dataset.id,i=+k.dataset.i, ref=keyList(kind,id)[i], now=performance.now();
      if(L._last&&L._last.ref===ref&&now-L._last.t<400){L._last=null; delKey(kind,id,i); return;} L._last={ref,t:now};
      KSEL={kind,id,i};
      if(kind==='cam'){S.active=id;S.sel={type:'cam',id};buildCamCtl();} else {S.sel={type:'obj',id};buildInspector();}
      drag={mode:'key',kind,id,ref:keyList(kind,id)[i],moved:false,x0:e.clientX};
      setT(keyTime(kind,id,drag.ref)); return;}
    const lnEl=e.target.closest('.ln[data-li]');
    if(lnEl){const l=S.lines[+lnEl.dataset.li]; if(l){KSEL=null; drag={mode:'line',l,off:tAt(e)-l.t}; setT(l.t); return;}}
    const ab=e.target.closest('.tl-act');
    if(ab){const o=obj(ab.dataset.id), a=o.acts[+ab.dataset.ai], r=ab.getBoundingClientRect(); S.sel={type:'obj',id:o.id}; buildInspector(); KSEL=null;
      drag={mode:r.right-e.clientX<8?'actr':'act',a,off:tAt(e)-a.t0,T0:totalT()}; return;}
    const ed=e.target.closest('.edge');
    if(ed){const i=+ed.dataset.edge, cams=[...S.cams].sort((a,b)=>a.t0-b.t0), c=S.cams[i], next=cams.find(x=>x!==c&&Math.abs(x.t0-(c.t0+c.dur))<0.02);
      S.active=c.id; S.sel={type:'cam',id:c.id}; buildCamCtl(); drag={mode:'cut',c,next,T0:totalT()}; KSEL=null; return;}
    const seg=e.target.closest('.seg');
    if(seg){const c=camBy(seg.dataset.id); S.active=c.id; S.sel={type:'cam',id:c.id}; buildCamCtl(); buildInspector();}
    KSEL=null; drag={mode:'scrub'}; setT(tAt(e));
  });
  L.addEventListener('pointermove',e=>{
    if(!drag) return;
    if(drag.mode==='scrub'){setT(tAt(e));return;}
    if(drag.mode==='line'){drag.l.t=+Math.max(0,Math.min(totalT()-0.3,tAt(e)-drag.off)).toFixed(4); setT(drag.l.t); update(); return;}
    if(drag.mode==='act'){drag.a.t0=+Math.max(0,tAt(e)-drag.off).toFixed(4); update(); return;}
    if(drag.mode==='actr'){drag.a.dur=+Math.max(0.3,tAt(e)-drag.a.t0).toFixed(4); update(); return;}
    if(drag.mode==='cut'){
      const tr=L.querySelector('.tl-track'), r=tr.getBoundingClientRect(), c=drag.c, nx=drag.next, MIN=0.3;
      let t=snapF((e.clientX-r.left)/r.width*drag.T0);
      const lo=c.t0+MIN, hi=nx?nx.t0+nx.dur-MIN:60; t=clamp(t,lo,hi);
      const old=c.t0+c.dur, d=t-old; if(Math.abs(d)<1e-6) return;
      c.dur=+(t-c.t0).toFixed(4);
      if(nx){nx.t0=+t.toFixed(4); nx.dur=+(nx.dur-d).toFixed(4); (nx.keys||[]).forEach(k=>{k.r=+clamp(k.r-d,0,nx.dur).toFixed(4);});}
      (c.keys||[]).forEach(k=>{k.r=Math.min(k.r,c.dur);});
      update(); say(nx?`Склейка на ${tcFmt(t)}: шот ${S.cams.indexOf(c)+1} — ${fmt(c.dur,2)} с, шот ${S.cams.indexOf(nx)+1} — ${fmt(nx.dur,2)} с.`:`Шот ${S.cams.indexOf(c)+1} — ${fmt(c.dur,2)} с, клип ${fmt(c.t0+c.dur,2)} с.`);
      return;}
    if(Math.abs(e.clientX-drag.x0)<3&&!drag.moved) return;
    drag.moved=true; const t=tAt(e);
    if(drag.kind==='cam'){const c=camBy(drag.id); drag.ref.r=+clamp(t-c.t0,0,c.dur).toFixed(4); c.keys.sort((a,b)=>a.r-b.r);}
    else {const o=obj(drag.id); drag.ref.t=+t.toFixed(4); o.keys.sort((a,b)=>a.t-b.t);}
    KSEL.i=keyList(drag.kind,drag.id).indexOf(drag.ref);
    setT(keyTime(drag.kind,drag.id,drag.ref));
  });
  const end=()=>{if(!drag)return; const d=drag; drag=null; if(d.mode==='cut'){buildCamCtl(); update(); save(); return;} if(d.mode==='act'||d.mode==='actr'){buildInspector(); update(); save(); return;} if(d.mode==='line'){if(typeof buildLines==='function') buildLines(); update(); save(); say(`Реплика перенесена на ${tcFmt(d.l.t)}.`); return;} if(d.mode==='key'&&d.moved){say(`Ключ перенесён на ${tcFmt(keyTime(d.kind,d.id,d.ref))}.`);} if(S.sel&&S.sel.type==='obj')buildInspector(); else buildCamCtl(); update(); save();};
  L.addEventListener('pointerup',end); L.addEventListener('pointercancel',end);
  L.addEventListener('contextmenu',e=>{e.preventDefault(); const k=e.target.closest('.tl-key');
    if(k){KSEL={kind:k.dataset.kind,id:k.dataset.id,i:+k.dataset.i}; drawLanes();}
    keyMenu(e.clientX,e.clientY,!!k);});
})();
function delKey(kind,id,i){
  const ks=keyList(kind,id); if(!ks[i]) return;
  if(kind==='obj'&&ks.length===1){const o=obj(id), e=evalObj(o,S.T); ['x','y','az','lean','hf','dz'].forEach(k=>{if(e[k]!=null)o[k]=e[k];});}
  if(kind==='cam'&&ks.length===1){const c=camBy(id), B=camBase(c,S.T); CK.forEach(k=>{if(B[k]!=null)c[k]=B[k];});}
  ks.splice(i,1); KSEL=null; if(kind==='obj')buildInspector(); else buildCamCtl(); update(); save(); say('Ключ удалён.');
}
document.addEventListener('keydown',e=>{if(!KSEL||/INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName))return; if(e.key==='Delete'||e.key==='Backspace'){e.preventDefault(); delKey(KSEL.kind,KSEL.id,KSEL.i);} if(e.key==='Escape'){KSEL=null;drawLanes();}});
drawLanes();

/* ---------- copy / paste keys ---------- */
let KCLIP=null; // {kind, id, data}
const OBJK=['x','y','az','lean','hf','dz'];
function copyKey(){
  if(!KSEL){say('Сначала щёлкните ключ на таймлайне.');return false;}
  const k=keyList(KSEL.kind,KSEL.id)[KSEL.i]; if(!k) return false;
  const data={}; (KSEL.kind==='cam'?CK:OBJK).forEach(n=>{if(k[n]!=null)data[n]=k[n];});
  KCLIP={kind:KSEL.kind,id:KSEL.id,data};
  const who=KSEL.kind==='cam'?`камеры ${S.cams.indexOf(camBy(KSEL.id))+1}`:obj(KSEL.id).tag;
  say(`Скопирован ключ ${who}. Встаньте бегунком на нужный кадр и нажмите Ctrl+V.`); return true;
}
function pasteKey(){
  if(!KCLIP){say('Буфер ключей пуст: выделите ключ и нажмите Ctrl+C.');return;}
  const t=snapF(S.T);
  if(KCLIP.kind==='cam'){
    let c=(KSEL&&KSEL.kind==='cam'&&camBy(KSEL.id))||(S.sel&&S.sel.type==='cam'&&camBy(S.sel.id))||camBy(KCLIP.id)||activeCam();
    if(!c) return;
    if(t<c.t0-0.001||t>c.t0+c.dur+0.001){const inShot=S.cams.find(x=>t>=x.t0&&t<=x.t0+x.dur); if(inShot) c=inShot; else {say('Бегунок вне шотов.');return;}}
    const k=camKeyAt(c,t,true); Object.assign(k,KCLIP.data);
    KSEL={kind:'cam',id:c.id,i:c.keys.indexOf(k)}; S.active=c.id; S.sel={type:'cam',id:c.id}; buildCamCtl();
    say(`Ключ вставлен в камеру ${S.cams.indexOf(c)+1} на ${tcFmt(t)}.`);
  } else {
    const o=(KSEL&&KSEL.kind==='obj'&&obj(KSEL.id))||(S.sel&&S.sel.type==='obj'&&obj(S.sel.id))||obj(KCLIP.id); if(!o) return;
    const k=upsertKey(o,t); Object.assign(k,KCLIP.data);
    KSEL={kind:'obj',id:o.id,i:o.keys.indexOf(k)}; S.sel={type:'obj',id:o.id}; buildInspector();
    say(`Ключ вставлен в ${o.tag} на ${tcFmt(t)}.`);
  }
  update(); save();
}
document.addEventListener('keydown',e=>{
  if(!(e.ctrlKey||e.metaKey)||/INPUT|SELECT|TEXTAREA/.test(document.activeElement.tagName)) return;
  if(String(window.getSelection())) return;
  const k=e.key.toLowerCase();
  if((k==='c'||k==='с')&&KSEL){e.preventDefault();copyKey();}
  else if((k==='v'||k==='м')&&KCLIP){e.preventDefault();pasteKey();}
  else if((k==='x'||k==='ч')&&KSEL){e.preventDefault(); if(copyKey()) delKey(KSEL.kind,KSEL.id,KSEL.i);}
});
// small context menu on the timeline
const kmenu=document.createElement('div'); kmenu.className='kmenu'; kmenu.hidden=true; document.body.appendChild(kmenu);
function keyMenu(x,y,onKey){
  const items=[];
  if(onKey){items.push(['Копировать ключ','Ctrl+C',()=>copyKey()]); items.push(['Вырезать','Ctrl+X',()=>{if(copyKey())delKey(KSEL.kind,KSEL.id,KSEL.i);}]);}
  items.push([`Вставить на ${tcFmt(S.T)}`,'Ctrl+V',()=>pasteKey(),!KCLIP]);
  if(onKey) items.push(['Удалить ключ','Delete',()=>delKey(KSEL.kind,KSEL.id,KSEL.i)]);
  kmenu.innerHTML=items.map((it,i)=>`<button data-i="${i}"${it[3]?' disabled':''}><span>${it[0]}</span><kbd>${it[1]}</kbd></button>`).join('');
  kmenu.querySelectorAll('button').forEach(b=>b.onclick=()=>{kmenu.hidden=true; items[+b.dataset.i][2]();});
  kmenu.hidden=false; const r=kmenu.getBoundingClientRect();
  kmenu.style.left=Math.min(x,innerWidth-r.width-6)+'px'; kmenu.style.top=Math.min(y,innerHeight-r.height-6)+'px';
}
document.addEventListener('pointerdown',e=>{if(!kmenu.hidden&&!e.target.closest('.kmenu')) kmenu.hidden=true;},true);
document.addEventListener('keydown',e=>{if(e.key==='Escape') kmenu.hidden=true;});

/* ---------- dictation into the block text (in-page recognizer, honest diagnostics, system fallback) ---------- */
(()=>{
  const btn=$('#dictBtn'), st=$('#dictState'), ta=$('#blockText');
  const mac=/Mac|iPhone|iPad/i.test(navigator.platform||navigator.userAgent), key=mac?'дважды Fn (или Control)':'Win + H';
  const show=(t,warn)=>{st.hidden=!t; st.innerHTML=t||''; st.classList.toggle('dictwarn',!!warn);};
  const sysTip=()=>`Запасной путь: щёлкните в текст блока и нажмите <b>${key}</b> — системная диктовка.`;
  const WHY={'not-allowed':'браузер запретил этому окну микрофон','service-not-allowed':'браузер запретил распознавание речи в этом окне','audio-capture':'микрофон не найден или занят другой программой','network':'нет связи с сервисом распознавания','no-speech':'не было слышно речи','aborted':'запись прервана','language-not-supported':'русский не поддерживается этим браузером'};
  async function micState(){try{const s=await navigator.permissions.query({name:'microphone'}); return s.state;}catch(e){return 'unknown';}}
  const SR=window.SpeechRecognition||window.webkitSpeechRecognition;
  let rec=null, on=false, got=false, started=false;
  function stop(){on=false; btn.classList.remove('rec'); btn.textContent='🎤 Диктовать'; try{rec&&rec.stop();}catch(e){}}
  btn.onclick=async()=>{
    if(on||rec&&!started){stop(); rec=null; show(''); return;}
    if(!SR){show('Этот браузер не умеет распознавать речь в странице. '+sysTip(),true); return;}
    let base=ta.value, at=(document.activeElement===ta&&ta.selectionStart!=null)?ta.selectionStart:ta.value.length, fin='';
    rec=new SR(); rec.lang='ru-RU'; rec.continuous=true; rec.interimResults=true; got=false; started=false;
    btn.textContent='…'; show('Включаю микрофон…');
    rec.onstart=()=>{started=true; on=true; btn.classList.add('rec'); btn.textContent='Стоп'; show('Слушаю… говорите. «Стоп» — закончить.');};
    rec.onresult=ev=>{got=true; let inter=''; for(let i=ev.resultIndex;i<ev.results.length;i++){const r=ev.results[i]; if(r.isFinal) fin+=r[0].transcript; else inter+=r[0].transcript;}
      const sep=at>0&&!/\s$/.test(base.slice(0,at))?' ':''; ta.value=base.slice(0,at)+sep+(fin+inter).trim()+base.slice(at); queueText(); show('Слушаю… '+(inter?'«'+inter+'»':''));};
    rec.onerror=async ev=>{const was=on; stop(); if(ev.error==='no-speech'&&was){show('Не слышно речи — нажмите «Диктовать» ещё раз.');return;}
      const m=await micState(); show(`Диктовка не запустилась: ${WHY[ev.error]||ev.error} <span class="mono">(${ev.error}; микрофон: ${m})</span>. ${sysTip()}`,true);};
    rec.onend=()=>{if(on){try{base=ta.value;at=ta.value.length;fin='';rec.start();return;}catch(e){}} if(!started) btn.textContent='🎤 Диктовать'; stop();};
    try{rec.start();}catch(e){stop(); show('Диктовка не запустилась: '+(e&&e.message||e)+'. '+sysTip(),true);}
    const me=rec; setTimeout(async()=>{if(rec===me&&!started){try{me.abort();}catch(e){} rec=null; btn.textContent='🎤 Диктовать'; const m=await micState(); show(`Браузер не включил распознавание за 4 секунды <span class="mono">(микрофон: ${m})</span>. ${sysTip()}`,true);}},4000);
  };
})();

/* ---------- send the block text to Claude for a screenplay pass ---------- */
let myTextBefore=null;
$('#polishBtn').onclick=async()=>{
  const c=CLIPS.find(x=>x.id===CUR); if(!c||!DB){say('Нет связи с базой.');return;}
  const text=$('#blockText').value.trim(); if(!text){say('Текст блока пустой.');return;}
  clearTimeout(textTimer); textTimer=0;
  const now=new Date().toISOString();
  try{await DB.doc('clips/'+CUR).update({title:$('#blockTitle').value,text:$('#blockText').value,textAt:now});}catch(e){}
  myTextBefore={clip:CUR,text:$('#blockText').value};
  $('#blockText').blur();
  const msg=`Сценарий · блок ${c.order} «${$('#blockTitle').value}»: поправь только текст блока по сценарным нормам, прямо в блоке; сцену пока не трогай. Текст сейчас:\n${text.slice(0,3200)}`;
  const sent=await sendClaude(msg,$('#polishBtn'));
  if(sent){$('#blockState').textContent='Отправлено Claude на правку. Поправленный текст появится здесь сам.'; say('Текст блока ушёл Claude на правку.');}
};
$('#previzBtn').onclick=async()=>{
  const c=CLIPS.find(x=>x.id===CUR); if(!c||!DB){say('Нет связи с базой.');return;}
  const text=$('#blockText').value.trim(); if(!text){say('Текст блока пустой.');return;}
  clearTimeout(textTimer); textTimer=0;
  try{await DB.doc('clips/'+CUR).update({title:$('#blockTitle').value,text:$('#blockText').value,textAt:new Date().toISOString()});}catch(e){}
  $('#blockText').blur();
  const msg=`Превиз · блок ${c.order} «${$('#blockTitle').value}»: собери по тексту блока сцену — объекты и персонажей, их движение ключами, камеры по планам с действием для промта — и предложи ассеты. Текст:\n${text.slice(0,3200)}`;
  const sent=await sendClaude(msg,$('#previzBtn'));
  if(sent){$('#blockState').textContent='Отправлено Claude в превиз. Сцена обновится сама.'; say('Блок ушёл Claude на сборку превиза.');}
};
$('#revertText').onclick=async()=>{
  if(!myTextBefore||myTextBefore.clip!==CUR) return;
  $('#blockText').value=myTextBefore.text; queueText(); $('#revertText').hidden=true; say('Вернул ваш вариант текста.');
};
{const _re=renderEditor; renderEditor=function(){_re(); const c=CLIPS.find(x=>x.id===CUR);
  $('#revertText').hidden=!(myTextBefore&&c&&myTextBefore.clip===CUR&&c.from==='claude'&&c.text!==myTextBefore.text);};}

/* ---------- sun: elevation slider ---------- */
$('#sunElR').oninput=e=>{S.sun.el=+e.target.value;$('#sunEl').value=S.sun.el;update();save();};
$('#sunEl').addEventListener('input',()=>{$('#sunElR').value=$('#sunEl').value;});
{const _ss=syncSun; syncSun=function(){_ss(); $('#sunElR').value=S.sun.el;};}
syncSun();

/* ---------- left pane: «Блоки» / «Редактор блока» tabs + block picker ---------- */
function showLTab(n){
  document.querySelectorAll('.ltabs [data-ltab]').forEach(b=>b.classList.toggle('on',b.dataset.ltab===n));
  document.querySelectorAll('.lpane').forEach(p=>p.hidden=p.dataset.lpane!==n);
  try{localStorage.setItem(KEY+'-ltab',n);}catch(e){}
}
document.querySelector('.ltabs').addEventListener('click',e=>{const b=e.target.closest('[data-ltab]'); if(b) showLTab(b.dataset.ltab);});
try{const t=localStorage.getItem(KEY+'-ltab'); if(t==='blocks') showLTab('blocks');}catch(e){}
function gotoClip(id){ if(!id||id===CUR) return; if(isDirty()&&!confirmLeave()){fillPick();return;} loadClip(id,''); }
// a click in the list opens the block in the editor tab
$('#clips').addEventListener('dblclick',e=>{const b=e.target.closest('[data-clip]'); if(b) setTimeout(()=>{if(CUR===b.dataset.clip) showLTab('edit');},0);});
$('#newClip').addEventListener('click',()=>setTimeout(()=>showLTab('edit'),300));
function fillPick(){
  const sel=$('#blkPick'); if(!sel) return;
  sel.innerHTML=CLIPS.length?CLIPS.map(c=>`<option value="${esc(c.id)}"${c.id===CUR?' selected':''}>${esc(String(c.order||''))}. ${esc(c.title||c.id)}</option>`).join(''):'<option>нет блоков</option>';
  const i=CLIPS.findIndex(c=>c.id===CUR); $('#blkPrev').disabled=i<=0; $('#blkNext').disabled=i<0||i>=CLIPS.length-1;
}
$('#blkPick').onchange=e=>gotoClip(e.target.value);
$('#blkPrev').onclick=()=>{const i=CLIPS.findIndex(c=>c.id===CUR); if(i>0) gotoClip(CLIPS[i-1].id);};
$('#blkNext').onclick=()=>{const i=CLIPS.findIndex(c=>c.id===CUR); if(i>=0&&i<CLIPS.length-1) gotoClip(CLIPS[i+1].id);};
{const _rc=renderClips; renderClips=function(){_rc(); fillPick();};}
fillPick();

/* ---------- Claude's answer shown right in the block editor ---------- */
function noteSeenKey(id){return KEY+'-note-'+id;}
{const _re2=renderEditor; renderEditor=function(){_re2(); const c=CLIPS.find(x=>x.id===CUR), box=$('#claudeNote'); if(!box) return;
  let seen=''; try{seen=localStorage.getItem(noteSeenKey(CUR))||'';}catch(e){}
  if(c&&c.note&&(c.noteAt||'')!==seen){box.hidden=false; $('#claudeNoteText').textContent=c.note; $('#claudeNoteAt').textContent=stamp(c.noteAt);} else box.hidden=true;};}
$('#claudeNoteClose').onclick=()=>{const c=CLIPS.find(x=>x.id===CUR); if(c){try{localStorage.setItem(noteSeenKey(CUR),c.noteAt||'');}catch(e){}} $('#claudeNote').hidden=true;};

/* ---------- object actions (look / reach / pet) in the inspector ---------- */
const ACT_TYPES={person:[['look','Смотрит на'],['reach','Тянется рукой к'],['pet','Гладит']],dog:[['look','Смотрит на']]};
function actsUI(){
  const t=selected(); if(!t||!S.sel||S.sel.type!=='obj'||!ACT_TYPES[t.kind]) return;
  t.acts=t.acts||[];
  const tg=a=>`<option value="cam"${a.target==='cam'?' selected':''}>камеру (в объектив)</option>`+S.objects.filter(o=>o!==t).map(o=>`<option value="${o.id}"${a.target===o.id?' selected':''}>${esc(o.tag)}</option>`).join('');
  const rows=t.acts.map((a,i)=>`<div class="actrow" data-ai="${i}">
    <select data-ak="type">${ACT_TYPES[t.kind].map(([v,l])=>`<option value="${v}"${a.type===v?' selected':''}>${l}</option>`).join('')}</select>
    <select data-ak="target">${tg(a)}</select>
    ${a.type!=='look'?`<select data-ak="hand"><option value="auto"${!a.hand||a.hand==='auto'?' selected':''}>ближней рукой</option><option value="R"${a.hand==='R'?' selected':''}>правой</option><option value="L"${a.hand==='L'?' selected':''}>левой</option></select>`:''}
    <label class="f inl"><span>с</span><input data-ak="t0" type="number" step="0.1" value="${+a.t0.toFixed(2)}"></label>
    <label class="f inl"><span>длит.</span><input data-ak="dur" type="number" step="0.1" value="${+a.dur.toFixed(2)}"></label>
    <label class="chk"><input data-ak="hold" type="checkbox"${a.hold?' checked':''}> держать после</label>
    <button class="small danger" data-adel title="Удалить действие">✕</button></div>`).join('');
  const sec=document.createElement('div'); sec.className='sec acts';
  sec.innerHTML=`<h3>Действия</h3>${rows||'<p class="hint">Действий нет. Модель двигается по ключам сама: идёт, бежит, сидит. Действия добавляют жесты: посмотреть, потянуться рукой, погладить.</p>'}
    <button id="actAdd" class="small">+ Действие с ${tcFmt(S.T)}</button><p class="hint">На таймлайне действия — полоски под ключами; их можно двигать и тянуть за край.</p>`;
  insp.appendChild(sec);
  sec.querySelector('#actAdd').onclick=()=>{const other=S.objects.find(o=>o!==t&&(o.kind==='person'||o.kind==='dog'))||S.objects.find(o=>o!==t);
    t.acts.push({type:'look',target:other?other.id:'cam',t0:+S.T.toFixed(2),dur:1.5,hold:false}); buildInspector(); update(); save();};
  sec.addEventListener('change',e=>{const row=e.target.closest('.actrow'); if(!row) return; const a=t.acts[+row.dataset.ai], k=e.target.dataset.ak; if(!k) return;
    let v=e.target.type==='checkbox'?e.target.checked:e.target.value; if(k==='t0'||k==='dur'){v=parseFloat(v); if(isNaN(v)) return; v=k==='dur'?Math.max(0.3,v):Math.max(0,v);}
    a[k]=v; if(k==='type') buildInspector(); update(); save();});
  sec.addEventListener('click',e=>{const b=e.target.closest('[data-adel]'); if(!b) return; t.acts.splice(+b.closest('.actrow').dataset.ai,1); buildInspector(); update(); save();});
}
{const _bi=buildInspector; buildInspector=function(){_bi(); actsUI();};}

/* ---------- previz video export (for Omni Video-to-Video Edit) ---------- */
function handSide(o,x,c){ // which hand the rig uses for reach/pet, and where it shows on screen
  const t=Math.max(x.t0,c.t0)+0.3, e=evalObj(o,t), W=rigTargetWorld(x.target,x.type==='pet'?'head':'head',t);
  const left=x.hand==='L'||(x.hand!=='R'&&(!W||rigToLocal(e,W).x>=0));
  const cs=camState(c,c.t0+c.dur*0.5), hp=rigToWorld(e,{x:(left?1:-1)*0.3,y:0.8,z:0.15}), q=project(cs,hp.x,hp.y,hp.z), ep=project(cs,e.x,e.y,0.8);
  const scr=q.depth>0&&ep.depth>0?(q.x>ep.x?'on screen right':'on screen left'):'';
  return {hand:left?'left':'right', other:left?'right':'left', scr:scr||'as in the previz'};
}
function editPrompt(){
  const T=totalT(), O=S.omni||{}, kindTxt={person:'jointed mannequin',dog:'dog-shaped figure',horse:'horse-shaped figure',bush:'branching shape',box:'block',cyl:'cylinder'};
  const RA=((META&&META.assets)||[]).filter(a=>assetForClip(a)), nrm=s=>String(s||'').toLowerCase().replace(/[^a-zа-я0-9]/g,''), LOC=RA.find(a=>a.type==='location');
  const asTag=o=>{const a=RA.find(a=>a.type==='prop'&&(nrm(a.tag)===nrm(o.tag)||nrm(a.tag)===nrm(o.label))); return a?a.tag:null;};
  const map=S.objects.map(o=>{ if(o.kind==='box'&&o.h>3) return `the dark slab on the horizon becomes the ${o.tag}`; if(o.kind==='box'&&o.w>6*o.d) return `the long brown strip becomes the ${o.tag}`;
    const at=asTag(o); return `the ${kindTxt[o.kind]||'grey shape'} becomes ${/^@/.test(o.tag)?o.tag:at?`${at} (the ${o.tag})`:'a '+o.tag}`;}).concat(['the flat pale ground becomes the open steppe','the pale disc is the low sun']).join('; ');
  const cuts=S.cams.slice().sort((a,b)=>a.t0-b.t0).map(c=>tEn(c.t0+c.dur)).slice(0,-1);
  return [
    `Turn this grey 3D previz animation into a photorealistic live-action video. Keep EXACTLY the same camera positions, camera moves, lenses, framing, cuts${cuts.length?` (hard cuts at ${cuts.join(', ')} s)`:''}, the positions, poses, movements and timing of every figure. Change only the look, never the staging.`,
    `In the previz: ${map}.`,
    (()=>{const A=(META&&META.assets)||[], extra=A.filter(a=>a.status==='готово'&&a.type==='character'&&assetForClip(a)&&/^@/.test(a.tag)).map(a=>a.tag), tags=[...new Set(S.objects.map(o=>o.tag).filter(t=>/^@/.test(t)).concat(extra))];
      const desc=t=>{ if(O.short) return 'exactly as in the reference; its Character information is added below'; if(t===O.char&&O.anchors) return O.anchors.trim().replace(/\.$/,''); const a=A.find(a=>a.tag===t); if(a&&a.prompt) return a.prompt.split(/\.\s/)[0].replace(/^(A|An)\s/,'a ').trim(); return ''; };
      const allR=A.filter(a=>a.status==='готово'&&a.type!=='location'&&assetForClip(a)&&/^@/.test(a.tag)), ty={character:'character',location:'location',prop:'prop'};
      return tags.length?`Ingredients references: ${allR.map(a=>`${a.tag} (${ty[a.type]||a.type})`).join(', ')}.\nCharacters — keep them identical in every shot:\n`+tags.map(t=>`- ${t}: ${desc(t)||'as in the reference'}. Never redesign, slim down or idealize.`).join('\n'):'';})(),
    O.setting?`World: ${O.setting.trim()}`:'',
    envGlobal(),
    refsTxt().replace(/Location reference:[^.]*\.\s*/,''),
    (()=>{const cs=S.cams.slice().sort((a,b)=>a.t0-b.t0), T0=cs.length?cs[0].t0:0;
      const L=cs.map((c,i)=>{const r=analyze(c,c.t0), a=c.t0-T0, b=a+c.dur;
        const fl=r.subj?[...new Set(frameList(r).map(f=>`${asTag(f.i.o)||f.i.o.tag} (${f.pos})`))]:[];
        let s=`[${tEn(a)}-${tEn(b)}s] Shot ${i+1}: `;
        if(O.planRef) s+=planCheck(c,i)+' ';
        if(c.move==='pov'){const po=obj(c.pov), pc=camState(c,c.t0+c.dur*0.5), eh=po?eyePoint(evalObj(po,c.t0)).z:pc.z; {const pt=po?po.tag:'the character'; s+=`Lens: ${lensTxt(c).replace(/ lens$/,'')}. Subjective shot: the camera IS ${pt}'s eyes, ${fmtEn(eh)} m above the ground${pc.pitch>8?`, tilted about ${Math.round(pc.pitch)}° UP — a worm's-eye view from below, the sky fills the upper part of the frame`:''}. ${pt} is not in this shot at all; the frame shows only what ${pt} sees in front of it, with a clean lower edge.`;}
          S.objects.filter(o=>o.kind==='person'&&(o.acts||[]).some(x=>x.type==='look'&&(x.target===c.pov||x.target==='cam')&&x.t0<c.t0+c.dur)).forEach(o=>{ if(fl.some(t=>t.startsWith(o.tag+' '))) s+=` ${o.tag} faces the camera and looks DOWN into the lens the whole shot, because the lens is ${obj(c.pov)?obj(c.pov).tag:'the dog'}: his eyes never leave it and never turn to anyone else; he is not addressing a viewer.`;});}
        else if(r.subj){const [ang]=angleTerms(r); s+=`${ang}. Lens: ${lensTxt(c).replace(/ lens$/,'')}.`; if(/front/.test(ang)&&r.subj.o.kind==='person') s+=` We see ${r.subj.o.tag}'s face.`;}
        if(fl.length) s+=` In frame, left to right: ${fl.join(', ')}.`;
        s+=geoTxt(c);
        if(c.act) s+=` ${String(c.act).trim().replace(/\.?$/,'.')}`;
        (S.lines||[]).filter(l=>l.text&&l.t>=c.t0-1e-3&&l.t<c.t0+c.dur).forEach(l=>{const w=obj(l.who); s+=` At ${tEn(l.t-T0)}s ${w?w.tag:'someone'} says${l.how?' '+l.how.trim():''}${c.move==='pov'&&obj(c.pov)?` softly to ${obj(c.pov).tag}, looking down into the lens`:''}, in Russian: "${l.text.trim()}" — only ${w?w.tag:'he'} speaks; lips move only while speaking.`;});
        if(c.move==='pov') S.objects.filter(o=>(o.acts||[]).some(x=>(x.type==='pet'||x.type==='reach')&&x.target===c.pov&&x.t0<c.t0+c.dur&&x.t0+x.dur+(x.hold?99:0)>c.t0)).forEach(o=>{ const x=o.acts.find(x=>(x.type==='pet'||x.type==='reach')&&x.target===c.pov), hs=handSide(o,x,c); const sw=/katana|sword/i.test((O.anchors||'')+((META&&META.assets||[]).find(z=>z.tag===o.tag)||{}).prompt)&&/left hip/i.test((O.anchors||'')+((META&&META.assets||[]).find(z=>z.tag===o.tag)||{}).prompt)?(hs.hand==='left'?' — the same side as his sword hilt':' — the side opposite his sword'):''; const so=hs.scr==='on screen right'?'on screen left':'on screen right'; s+=` ${o.tag} pets the dog with the arm ${hs.scr.toUpperCase()}${sw?' — the side where his sword hilt is':''}: only that arm moves — the hand ${hs.scr} lifts off his knee, the arm stretches forward and down toward the lens, and the palm, facing down, lands ON THE LENS ITSELF: fingers and palm come very close, out of focus, and cover the upper part of the frame as he strokes, as if stroking the dog's head — the touch is on the camera, not below the frame, and no dog head, fur or ears appear at the bottom edge. The hand ${so} stays resting on his knee the whole shot and never lifts. It is clearly his own arm, attached to his body, the sleeve of his own coat. He has only two arms — no other hand or arm in the frame. Never a raised palm held up toward the lens, never a wave.`;});
        else S.objects.filter(o=>o.kind==='person'&&(o.acts||[]).some(x=>(x.type==='pet'||x.type==='reach')&&x.t0<c.t0+c.dur&&x.t0+x.dur>c.t0)).forEach(o=>{ const x=o.acts.find(x=>(x.type==='pet'||x.type==='reach')&&x.t0<c.t0+c.dur&&x.t0+x.dur>c.t0), hs=handSide(o,x,c); const tg=obj(x.target); s+=` ${o.tag} ${x.type==='pet'?'pets':'reaches toward'} ${tg?tg.tag:'it'} with his ${hs.hand} hand (${hs.scr}).`;});
        return s;});
      return L.length?'Shot by shot (as in the previz):\n'+L.join('\n')+'\nEach object and reference appears only in the shots where it is listed above. The direction of the road and where everyone sits or stands are taken from the previz in every shot.':'';})(),
    O.planRef?`Top-down plan: the attached image ${planTag()} is a map seen from above, one panel per shot with the same timecodes. It shows where the camera stands and what it sees (yellow wedge), where each figure is, which way it faces (black arrow), where it looks (red dashed line), its path in the shot (orange dashed arrow), how the road lies, the sun and the compass, distances in metres between the camera and each figure and between the figures (blue dashed lines), the width the frame covers at the main subject, and metre rulers on the panel edges. Keep these distances and sizes in the result. The last panel, SCENE MAP, shows the whole scene at once: the CENTRE point — ${(centreObj()||{}).tag||'the middle of the scene'}, the centre of the whole composition and action, (0; 0; 0) (red cross in a circle, the same spot in every panel), the compass direction the road runs and how far it lies from the centre, rings at equal distances around it, how far and in which compass direction each figure and each numbered camera stands from the centre, and the compass direction each one faces (N is up). Every panel labels which compass direction each figure faces, each camera looks and the road runs. All panels share one coordinate system in metres with its origin (0; 0; 0) at the CENTRE = the main character: X grows to the east (+) and is negative to the west (−), Y is the height above the ground, Z grows to the north (+) and is negative to the south (−); the same numbers mean the same spot on the ground in every panel. Each yellow camera wedge is labelled SCREEN LEFT and SCREEN RIGHT: what lies on the SCREEN LEFT side of the wedge appears on the left of the frame, and what lies on the SCREEN RIGHT side appears on the right. The map is seen from above with north up; when a camera looks south, east is on its screen LEFT — never mirror the frame. Use it only to understand the geography together with the previz video; never show the map, arrows or labels.`:'',
    O.layoutRef?`Shot sheet: the attached image ${schemaTag()} shows the first frame of every shot of this previz video, one panel per shot with the same timecodes, with labels on the figures. Match each shot's camera height, angle, framing and the position of the road and figures to its panel. Never show the sheet, labels or arrows.`:'',
    'No mannequins, no untextured shapes, no previz overlays in the result. Natural real-time motion.',
    `Audio: only natural sounds of the scene${O.audio?' — '+O.audio.trim().replace(/\.$/,''):''}. Absolutely no music, no musical score, no instruments. No on-screen text.`,
    `Length ${fmt(T,1)} s, 16:9.`
  ].filter(Boolean).join('\n\n');
}
function syncEditPrompt(){const el=$('#editPrompt'); if(el&&document.activeElement!==el) el.value=editPrompt();}
$('#copyEditPrompt').onclick=e=>copyText($('#editPrompt').value,e.target,$('#editPrompt'));
{const _u3=update; update=function(){_u3(); if(!playing) syncEditPrompt();};}
syncEditPrompt();
let DL=null; (async()=>{try{DL=(window.claude&&window.claude.use)?await window.claude.use('downloads'):null;}catch(e){DL=null;}})();
let recording=false;
$('#recVideo').onclick=()=>exportVideoOnly();

/* ---------- layout sketch for Omni: first frame of every shot, labelled, with movement arrows ---------- */
$('#recVideo2').onclick=()=>$('#recVideo').click();
function drawArrow(g,pts,col){
  if(pts.length<2) return; g.save(); g.strokeStyle=col; g.fillStyle=col; g.lineWidth=5; g.lineCap='round'; g.lineJoin='round'; g.setLineDash([14,8]);
  g.beginPath(); pts.forEach((p,i)=>i?g.lineTo(p[0],p[1]):g.moveTo(p[0],p[1])); g.stroke(); g.setLineDash([]);
  const [x2,y2]=pts[pts.length-1], [x1,y1]=pts[Math.max(0,pts.length-3)], a=Math.atan2(y2-y1,x2-x1);
  g.beginPath(); g.moveTo(x2,y2); g.lineTo(x2-24*Math.cos(a-0.45),y2-24*Math.sin(a-0.45)); g.lineTo(x2-24*Math.cos(a+0.45),y2-24*Math.sin(a+0.45)); g.closePath(); g.fill(); g.restore();
}
function tag(g,text,x,y,bg){ g.save(); g.font='bold 22px system-ui,sans-serif'; const w=g.measureText(text).width+16;
  x=Math.max(4,Math.min(x-w/2,g.canvas.width-w-4)); y=Math.max(4,Math.min(y,g.canvas.height-34));
  g.fillStyle=bg||'rgba(255,255,255,.92)'; g.fillRect(x,y,w,30); g.strokeStyle='#111'; g.lineWidth=2; g.strokeRect(x,y,w,30); g.fillStyle='#111'; g.fillText(text,x+8,y+22); g.restore(); }
function projPx(P,W,H){const v=new THREE.Vector3(P.x,P.z,-P.y), c=v.clone().applyMatrix4(tcam.matrixWorldInverse); if(c.z>-0.05) return null; v.project(tcam); return [(v.x+1)/2*W,(1-v.y)/2*H, Math.abs(v.x)<=1.05&&Math.abs(v.y)<=1.05];}
function layoutSheet(){
  if(!has3D) return null; if(playing) togglePlay();
  const PW=960, PH=540, cams=S.cams.slice().sort((a,b)=>a.t0-b.t0), n=cams.length, cols=n<=2?n:n<=4?2:3, rows=Math.ceil(n/cols), HDR=44;
  const sheet=document.createElement('canvas'); sheet.width=cols*PW+(cols+1)*12; sheet.height=rows*(PH+HDR)+(rows+1)*12+56; const g=sheet.getContext('2d');
  g.fillStyle='#fff'; g.fillRect(0,0,sheet.width,sheet.height); g.fillStyle='#111'; g.font='bold 30px system-ui,sans-serif';
  g.fillText('LAYOUT SKETCH (grey previz) — composition, positions and movement only, not the final look',14,40);
  const keep={T:S.T,montage:S.montage,active:S.active}; S.montage=true; renderer.setPixelRatio(1); renderer.setSize(PW,PH,false);
  const panel=document.createElement('canvas'); panel.width=PW; panel.height=PH; const pg=panel.getContext('2d');
  try{
    cams.forEach((c,i)=>{
      const tm=c.t0+Math.min(0.05,c.dur/4); S.T=tm; S.active=c.id; render3D();
      pg.clearRect(0,0,PW,PH); pg.drawImage(renderer.domElement,0,0,PW,PH);
      const objs=sceneAt(tm).filter(o=>!(c.move==='pov'&&c.pov===o.id));
      // movement arrows over the whole shot (in this first frame's camera)
      objs.forEach(o=>{const raw=obj(o.id); if(!raw||!raw.keys||!raw.keys.length) return;
        const pts=[]; for(let k=0;k<=16;k++){const e=evalObj(raw,c.t0+c.dur*k/16), p=projPx({x:e.x,y:e.y,z:(e.dz||0)+Math.min(0.5,e.h*0.5)},PW,PH); if(p) pts.push([p[0],p[1]]);}
        const d=pts.length>1?Math.hypot(pts[pts.length-1][0]-pts[0][0],pts[pts.length-1][1]-pts[0][1]):0; if(d>25) drawArrow(pg,pts,'#ffd400');});
      // labels
      objs.forEach(o=>{let P; if(o.kind==='box'&&o.w>6*o.d){ // long thing like a road: first visible point along its axis
          const ax=Math.cos(o.az*RAD), ay=-Math.sin(o.az*RAD); let best=null; for(let s=-o.w/2;s<=o.w/2;s+=0.5){const p=projPx({x:o.x+ax*s,y:o.y+ay*s,z:(o.dz||0)+o.h},PW,PH); if(p&&p[2]&&p[1]<PH-40&&p[1]>40){ if(!best||Math.abs(p[0]-PW*0.25)<Math.abs(best[0]-PW*0.25)) best=p; }} if(!best) return; tag(pg,o.tag,best[0],best[1]-15,'rgba(255,236,200,.95)'); return;}
        const top=o.kind==='person'?eyePoint(o):{x:o.x,y:o.y,z:(o.dz||0)+o.h}; let p=projPx({x:top.x,y:top.y,z:top.z+0.25},PW,PH); if(!p||!p[2]||p[1]<50) p=projPx({x:o.x,y:o.y,z:(o.dz||0)+o.h*0.5},PW,PH); if(!p||!p[2]) return; if(p[1]<50) p[1]=90;
        tag(pg,o.tag,p[0],p[1]-40,/^@/.test(o.tag)?'rgba(255,255,255,.95)':'rgba(220,240,220,.95)');});
      if(c.move==='pov'){const po=obj(c.pov); tag(pg,`POV: eyes of ${po?po.tag:'?'}`,PW/2,PH-44,'rgba(255,212,0,.95)');}
      const cx=12+(i%cols)*(PW+12), cy=56+12+Math.floor(i/cols)*(PH+HDR+12);
      g.fillStyle='#111'; g.fillRect(cx,cy,PW,HDR); g.fillStyle='#fff'; g.font='bold 26px system-ui,sans-serif';
      g.fillText(`SHOT ${i+1} · ${tEn(c.t0)}–${tEn(c.t0+c.dur)} s · ${MOVES[c.move].name}`,cx+12,cy+31);
      g.drawImage(panel,cx,cy+HDR);
    });
  } finally { S.T=keep.T; S.montage=keep.montage; S.active=keep.active; sizeView(); update(); }
  return sheet;
}
$('#layoutBtn').onclick=async()=>{
  const sheet=layoutSheet(); if(!sheet){say('3D-вид не запустился — схему сделать не получится.');return;}
  const blob=await new Promise(r=>sheet.toBlob(r,'image/png')); const cc=CLIPS.find(x=>x.id===CUR), name=schemaFile();
  if(!S.omni.layoutRef){S.omni.layoutRef=true; syncOmni(); update(); save();}
  if(DL){try{await DL.save({filename:name,data:blob}); say(`Схема сохранена: ${name}. В промт добавлена строка про схему (вкладка Omni — галочка).`); return;}catch(e){if(e&&e.code==='declined'){say('Сохранение отменено.');return;}}}
  const a=document.createElement('a'); a.href=URL.createObjectURL(blob); a.download=name; document.body.appendChild(a); a.click(); a.remove(); say(`Схема готова: ${name}.`);
};

/* ---------- per-shot frames: previz frame -> Nano Banana Pro still -> Omni start frame ---------- */
function crc32(b){let c,t=crc32.t; if(!t){t=crc32.t=new Uint32Array(256); for(let n=0;n<256;n++){c=n; for(let k=0;k<8;k++) c=c&1?0xEDB88320^(c>>>1):c>>>1; t[n]=c>>>0;}} c=0xFFFFFFFF; for(let i=0;i<b.length;i++) c=t[(c^b[i])&255]^(c>>>8); return (c^0xFFFFFFFF)>>>0;}
function zipStore(files){ // [{name, data:Uint8Array}] -> Blob (no compression)
  const enc=new TextEncoder(), parts=[], cen=[]; let off=0;
  files.forEach(f=>{const nm=enc.encode(f.name), crc=crc32(f.data), sz=f.data.length;
    const h=new DataView(new ArrayBuffer(30)); h.setUint32(0,0x04034b50,true); h.setUint16(4,20,true); h.setUint16(6,0x0800,true); h.setUint32(14,crc,true); h.setUint32(18,sz,true); h.setUint32(22,sz,true); h.setUint16(26,nm.length,true);
    parts.push(new Uint8Array(h.buffer),nm,f.data);
    const c=new DataView(new ArrayBuffer(46)); c.setUint32(0,0x02014b50,true); c.setUint16(4,20,true); c.setUint16(6,20,true); c.setUint16(8,0x0800,true); c.setUint32(16,crc,true); c.setUint32(20,sz,true); c.setUint32(24,sz,true); c.setUint16(28,nm.length,true); c.setUint32(42,off,true);
    cen.push(new Uint8Array(c.buffer),nm); off+=30+nm.length+sz;});
  const csz=cen.reduce((a,x)=>a+x.length,0), e=new DataView(new ArrayBuffer(22)); e.setUint32(0,0x06054b50,true); e.setUint16(8,files.length,true); e.setUint16(10,files.length,true); e.setUint32(12,csz,true); e.setUint32(16,off,true);
  return new Blob([...parts,...cen,new Uint8Array(e.buffer)],{type:'application/zip'});
}
function framesPrompt(){
  const O=S.omni||{}, A=((typeof META!=='undefined'&&META&&META.assets)||[]).filter(a=>a.status==='готово'&&assetForClip(a)), cams=S.cams.slice().sort((a,b)=>a.t0-b.t0), T0=cams.length?cams[0].t0:0;
  const nrm=s=>String(s||'').toLowerCase().replace(/[^a-zа-я0-9]/g,''), asTag=o=>{const a=A.find(a=>a.type==='prop'&&(nrm(a.tag)===nrm(o.tag)||nrm(a.tag)===nrm(o.label))); return a?a.tag:null;};
  const kindTxt={person:'grey jointed mannequin',dog:'dog-shaped figure',horse:'horse-shaped figure',bush:'branching shape',box:'block',cyl:'cylinder'};
  const desc=t=>{ if(O.short) return 'exactly as in the reference; its Character information is added below'; if(t===O.char&&O.anchors) return O.anchors.trim().replace(/\.$/,''); const a=A.find(a=>a.tag===t); return a&&a.prompt?a.prompt.split(/\.\s/)[0].replace(/^(A|An)\s/,'a ').trim():''; };
  const out=[];
  cams.forEach((c,i)=>{const r=analyze(c,c.t0), fl=r.subj?frameList(r):[], tags=[...new Set(fl.map(f=>asTag(f.i.o)||f.i.o.tag))], refs=tags.filter(t=>/^@/.test(t));
    const map=[...new Set(fl.map(f=>{const o=f.i.o; if(o.kind==='box'&&o.h>3) return `the dark slab on the horizon is the ${o.tag}`; if(o.kind==='box'&&o.w>6*o.d) return `the long brown strip is the ${o.tag}`; const at=asTag(o); return `the ${kindTxt[o.kind]||'grey shape'} is ${/^@/.test(o.tag)?o.tag:at?at:'the '+o.tag}`;}))].join('; ');
    const po=c.move==='pov'?obj(c.pov):null, pc=camState(c,c.t0), li=omniLight(r);
    const nb=[`Repaint the attached grey 3D previz frame «shot-${i+1}» as a photorealistic live-action film still, 16:9.`,
      `Use the previz frame as an exact layout guide: keep the same camera position, height and angle, the same lens and framing (${lensTxt(c)}), the same horizon line, the same direction of the road, and the same position, size, pose and facing of every figure. Nothing moves, nothing is added, nothing is removed.`,
      map?`In the previz frame: ${map}.`:'',
      fl.length?`In frame, left to right: ${fl.map(f=>`${asTag(f.i.o)||f.i.o.tag} (${f.pos})`).filter((v,k,a)=>a.indexOf(v)===k).join(', ')}.`:'',
      geoTxt(c).trim(),
      po?`This is the point of view of ${po.tag}: no part of ${po.tag} is anywhere in the frame.${pc.pitch>8?` The camera looks up, tilted about ${Math.round(pc.pitch)}°.`:''}`:'',
      refs.filter(t=>A.some(a=>a.tag===t&&a.type!=='location')).map(t=>`${t}: ${desc(t)||'as in the reference'}, exactly as in the ${t} reference.`).join(' '),
      O.setting?`World: ${O.setting.trim()}`:'', envGlobal(), li.txt,
      'Nothing of the previz look remains: no grey mannequins, no flat colours, no untextured shapes, no labels, no text.'].filter(Boolean).join(' ');
    const mv=(c.keys&&c.keys.length>=2)?(c.move==='static'?keyClause(c):MOVES[c.move].clause(+c.amt||0,c)+' '+keyClause(c)):MOVES[c.move].clause(+c.amt||0,c);
    const om=[`Single continuous shot, no scene cuts. Start exactly from the start frame and keep its composition, place, light and faces.`,
      `Camera: ${mv}`, po?`Point of view of ${po.tag}: no part of ${po.tag} is ever visible.`:'',
      c.act?String(c.act).trim().replace(/\.?$/,'.'):'',
      `The action lasts about ${fmt(c.dur,1)} s at natural real-time speed; after that, hold calmly to the end.`,
      `Audio: only natural sounds of the scene${O.audio?' — '+O.audio.trim().replace(/\.$/,''):''}. Absolutely no music, no musical score, no instruments. No on-screen text.`].filter(Boolean).join(' ');
    out.push(`=== SHOT ${i+1} · ${tEn(c.t0-T0)}–${tEn(c.t0-T0+c.dur)} s ===\n1) Nano Banana Pro — image «shot-${i+1}.png»${refs.length?' + '+refs.filter(t=>A.some(a=>a.tag===t&&a.type!=='location')).join(', '):''}:\n${nb}\n\n2) Omni Flash · Frames — start frame = «${fileBase()} кадр ${i+1}.png» (from ChatGPT)${refs.length?', Ingredients '+refs.filter(t=>A.some(a=>a.tag===t&&a.type!=='location')).join(', '):''}, 4 s (trim to ${fmt(c.dur,1)} s in Scenebuilder):\n${om}`);});
  return out.join('\n\n');
}

/* ChatGPT (manual, no API): 1) character / prop reference sheets, 2) one batch message for the start frames of all shots */
function gptAssets(){const A=((typeof META!=='undefined'&&META&&META.assets)||[]).filter(a=>assetForClip(a)&&/^@/.test(a.tag)&&(a.type==='character'||a.type==='prop'));
  const inScene=t=>S.objects.some(o=>o.tag===t)||A.some(a=>a.tag===t&&a.type==='character'); return A.filter(a=>inScene(a.tag)||a.type==='prop');}
function gptCharsPrompt(){
  const O=S.omni||{}, A=gptAssets(); if(!A.length) return 'В этом блоке нет ассетов-персонажей или предметов с тегом @.';
  const clean=s=>String(s||'').split(/(?<=\.)\s+/).filter(x=>!/background|studio|seamless|three-quarter (angle|view)|^Shown|no other objects|^No text|^Full body/i.test(x)).join(' ').replace(/^an?\s/i,'').trim();
  const one=a=>{const d=clean((a.tag===O.char&&O.anchors?O.anchors.trim():'')||a.prompt), ch=a.type==='character', an=/\b(dog|horse|cat|camel|wolf)\b/i.test(d);
    return [`===== ${a.tag} — save the result as «${a.tag}.png» =====`,
      ch?`Create a photorealistic CHARACTER REFERENCE SHEET of ${a.tag} for a live-action film. One landscape image (3:2), plain light-grey studio background, soft even daylight, no text, no labels, no frames.`
        :`Create a photorealistic PROP REFERENCE SHEET of ${a.tag} for a live-action film. One landscape image (3:2), plain light-grey studio background, soft even daylight, no text, no labels.`,
      ch?`Everything on this ONE image (it is the only picture of this character in the video tool): on the left third, one large sharp head-and-shoulders close-up of the face, front three-quarter view, filling the whole height; on the right two thirds, the SAME ${an?'animal':'person'} four times side by side, full body, same scale${an?'':', same outfit and props'}, neutral pose: front view, three-quarter view, side view (profile), back view. The face must stay crisp and detailed.`
        :`Show the SAME object three times side by side: front, side and top-down view, true to scale.`,
      `Description${ch&&!an?' of the man':''}: ${d.replace(/\s+/g,' ')}`, ch?`If I attach existing pictures of ${an?'it':'him'} (face, full body or an older reference sheet), combine them into this one sheet and match them exactly — they override the description.`:'',
      'Realistic proportions and textures, nothing stylized, nothing idealized. Keep every detail of the description; do not add anything that is not described.'].filter(Boolean).join('\n');};
  return ['ChatGPT · ПЕРСОНАЖИ И ПРЕДМЕТЫ — по одному сообщению на ассет, в новом чате. Сохраняйте картинку под именем из заголовка.', '', ...A.map(one)].join('\n\n');
}
function gptFramesPrompt(){
  const O=S.omni||{}, cams=S.cams.slice().sort((a,b)=>a.t0-b.t0), T0=cams.length?cams[0].t0:0, B=fileBase(), A=gptAssets();
  const kindTxt={person:'grey jointed mannequin',dog:'dog-shaped figure',horse:'horse-shaped figure',bush:'branching shape',box:'block',cyl:'cylinder'};
  const nrm=s=>String(s||'').toLowerCase().replace(/[^a-zа-я0-9]/g,''), asTag=o=>{const a=A.find(a=>a.type==='prop'&&(nrm(a.tag)===nrm(o.tag)||nrm(a.tag)===nrm(o.label))); return a?a.tag:null;};
  const files=[...cams.map((c,i)=>`«${B} шот ${i+1}.png» — the grey 3D previz frame of shot ${i+1}`), `«${planFile()}» — top-down plan of the whole scene, one panel per shot`, ...A.map(a=>`«${a.tag}.png» — reference sheet of ${a.tag}`)];
  const head=[`I am attaching ${files.length} images:`, ...files.map(f=>'- '+f), '',
    `TASK: for every shot make ONE photorealistic live-action film still — the very first frame of that shot — by repainting its grey previz frame. Landscape 16:9 (if 16:9 is not available, landscape 3:2). Make them one at a time, in order: make Shot 1 now, then wait until I write "next" and make the next shot.`,
    `RULES FOR EVERY FRAME: the previz frame is an exact layout guide, not the look. Keep the same camera position, height and angle, the same lens and framing, the same horizon line, the same direction of the road, and the same position, size, pose and facing of every figure. Nothing moves, nothing is added, nothing is removed. The top-down plan shows where everyone is and which compass direction they face — check each frame against its panel. Characters and props look EXACTLY like their reference sheets (face, build, outfit, colours, props). Nothing of the previz look remains: no grey mannequins, no flat colours, no untextured shapes, no labels, arrows or text.`,
    O.setting?`WORLD (all shots): ${O.setting.trim()}`:'', envGlobal()].filter(Boolean);
  const shots=cams.map((c,i)=>{const r=analyze(c,c.t0), fl=r.subj?frameList(r):[], po=c.move==='pov'?obj(c.pov):null, pc=camState(c,c.t0);
    const map=[...new Set(fl.map(f=>{const o=f.i.o; if(o.kind==='box'&&o.h>3) return `the dark slab on the horizon is the ${o.tag}`; if(o.kind==='box'&&o.w>6*o.d) return `the long brown strip is the ${o.tag}`; const at=asTag(o); return `the ${kindTxt[o.kind]||'grey shape'} is ${/^@/.test(o.tag)?o.tag:at?at:'the '+o.tag}`;}))].join('; ');
    return [`=== SHOT ${i+1} · ${tEn(c.t0-T0)}–${tEn(c.t0-T0+c.dur)} s · previz frame «${B} шот ${i+1}.png» · plan panel ${i+1} · save as «${B} кадр ${i+1}.png» ===`,
      `Lens: ${lensTxt(c).replace(/ lens$/,'')}.`, planCheck(c,i),
      map?`In the previz frame: ${map}.`:'',
      fl.length?`In frame, left to right: ${fl.map(f=>`${asTag(f.i.o)||f.i.o.tag} (${f.pos})`).filter((v,k,a)=>a.indexOf(v)===k).join(', ')}.`:'',
      geoTxt(c).trim(),
      po?`Subjective shot through the eyes of ${po.tag}, ${fmtEn(eyePoint(evalObj(po,c.t0)).z)} m above the ground${pc.pitch>8?`, tilted about ${Math.round(pc.pitch)}° up`:''}: ${po.tag} itself is not in the frame at all — no head, ears, muzzle or paws.`:'',
      c.act?`The moment: the very start of this action — ${String(c.act).trim().replace(/\.?$/,'.')}`:''].filter(Boolean).join(' ').replace(/^(=== [^\n]*===) /,'$1\n');});
  return [...head,'',...shots,'','After the last shot write: "All shots done."'].join('\n');
}
function syncAnnot(){const a=$('#annotPrompt'); if(a&&document.activeElement!==a) a.value=annotPrompt(); const j=$('#agentJson'); if(j&&document.activeElement!==j) j.value=agentJSONMessage();}
function syncGpt(){syncAnnot(); const a=$('#gptChars'), b=$('#gptFrames'); if(a&&document.activeElement!==a) a.value=gptCharsPrompt(); if(b&&document.activeElement!==b) b.value=gptFramesPrompt();}
if($('#copyAgentJson')) $('#copyAgentJson').onclick=e=>copyText($('#agentJson').value,e.target,$('#agentJson'));
if($('#copyAnnot')) $('#copyAnnot').onclick=e=>copyText($('#annotPrompt').value,e.target,$('#annotPrompt'));
if($('#copyGptChars')) $('#copyGptChars').onclick=e=>copyText($('#gptChars').value,e.target,$('#gptChars'));
if($('#copyGptFrames')) $('#copyGptFrames').onclick=e=>copyText($('#gptFrames').value,e.target,$('#gptFrames'));
{const _u5=update; update=function(){_u5(); if(!playing) syncGpt();};}
function syncFramesPrompt(){const el=$('#framesPrompt'); if(el&&document.activeElement!==el) el.value=framesPrompt();}
$('#copyFramesPrompt').onclick=e=>copyText($('#framesPrompt').value,e.target,$('#framesPrompt'));
{const _u4=update; update=function(){_u4(); if(!playing) syncFramesPrompt();};}
syncFramesPrompt();
async function shotFrames(){
  if(!has3D) return []; if(playing) togglePlay();
  const W=1280,H=720, cams=S.cams.slice().sort((a,b)=>a.t0-b.t0), files=[], keep={T:S.T,montage:S.montage,active:S.active};
  S.montage=true; renderer.setPixelRatio(1); renderer.setSize(W,H,false);
  try{ for(let i=0;i<cams.length;i++){const c=cams[i]; S.T=c.t0+Math.min(0.05,c.dur/4); S.active=c.id; render3D();
      const b=await new Promise(r=>renderer.domElement.toBlob(r,'image/png')); files.push({name:`shot-${i+1}.png`,data:new Uint8Array(await b.arrayBuffer())});}
  } finally { S.T=keep.T; S.montage=keep.montage; S.active=keep.active; sizeView(); update(); }
  return files;
}
async function saveBlob(blob,name,okMsg){
  if(DL){try{await DL.save({filename:name,data:blob}); say(okMsg); return;}catch(e){if(e&&e.code==='declined'){say('Сохранение отменено.');return;}}}
  const a=document.createElement('a'); a.href=URL.createObjectURL(blob); a.download=name; document.body.appendChild(a); a.click(); a.remove(); say(okMsg);
}
const blokName=()=>{const cc=CLIPS.find(x=>x.id===CUR); return cc?'blok'+cc.order:'scene';};
$('#framesBtn').onclick=async()=>{
  const files=await shotFrames(); if(!files.length){say('3D-вид не запустился — кадры сделать не получится.');return;}
  files.push({name:'prompts.txt',data:new TextEncoder().encode(framesPrompt())});
  await saveBlob(zipStore(files),`kadry-${blokName()}.zip`,`Кадры шотов сохранены (${files.length-1} PNG + промты).`);
};

/* short-prompt toggle button (mirrors the Omni tab checkbox) */
function syncShortBtn(){const b=$('#shortBtn'); if(!b) return; const on=!!(S.omni&&S.omni.short); b.textContent=on?'✓ Короткий промт':'Короткий промт'; b.classList.toggle('on',on); b.setAttribute('aria-pressed',on);}
$('#shortBtn').onclick=()=>{S.omni.short=!S.omni.short; const c=$('#om_short'); if(c) c.checked=S.omni.short; update(); save(); syncShortBtn(); say(S.omni.short?'Короткий промт: описания персонажей подтянет ассистент Flow.':'Полный промт: описания персонажей в тексте.');};
{const _u5=update; update=function(){_u5(); syncShortBtn();};}
syncShortBtn();

/* ---------- top-down plan sheet for Omni (where everyone is, faces and looks; camera wedge) ---------- */
function compassTxt(a){a=((a%360)+360)%360; return `${['N','NNE','NE','ENE','E','ESE','SE','SSE','S','SSW','SW','WSW','W','WNW','NW','NNW'][Math.round(a/22.5)%16]} ${Math.round(a)%360}°`;}
function centreObj(){const O=S.omni||{}; return S.objects.find(o=>o.tag===O.char)||S.objects.find(o=>o.kind==='person')||null;}
function centreTxt(){const C=sceneCentre(); if(C.tag) return C.tag; if(C.from){const f=v=>(Math.round(Math.abs(v)*10)/10).toString(); return `the point ${f(C.dx)} m ${C.dx>=0?'east':'west'} and ${f(C.dz)} m ${C.dz>=0?'north':'south'} of ${C.from} (at the start of the block)`;} return 'the middle of the scene';}
function sceneCentre(){const cs=S.cams.slice().sort((a,b)=>a.t0-b.t0), T0=cs.length?cs[0].t0:0, cc=(S.omni&&S.omni.centre)||{}, h=(cc.obj&&S.objects.find(o=>o.id===cc.obj))||centreObj();
  if(h){const e=evalObj(h,T0), dx=+cc.dx||0, dz=+cc.dz||0; return {x:e.x+dx,y:e.y+dz,tag:(dx||dz)?null:h.tag,from:h.tag,dx,dz};}
  const f=[]; S.objects.filter(o=>o.kind!=='box'&&o.kind!=='cyl').forEach(o=>f.push(evalObj(o,T0))); if(!f.length) return {x:0,y:0}; const xs=f.map(e=>e.x), ys=f.map(e=>e.y); return {x:(Math.min(...xs)+Math.max(...xs))/2, y:(Math.min(...ys)+Math.max(...ys))/2};}
function roadTxt(o,e,withDist){const ax=Math.cos(e.az*RAD), ay=-Math.sin(e.az*RAD), b=((Math.atan2(ax,ay)/RAD)%180+180)%180, p1=compassTxt(b+180).split(' ')[0], p2=compassTxt(b).split(' ')[0];
  let s=`${o.tag} · runs ${p1}–${p2}`; if(withDist){const C=sceneCentre(), nx=-ay, ny=ax, d=nx*(C.x-e.x)+ny*(C.y-e.y), D=e.d/2; if(Math.abs(d)<=D) s+=` · ${C.tag||'the centre'} is on it`; else {const px=C.x-nx*d, py=C.y-ny*d, br=Math.atan2(px-C.x,py-C.y)/RAD; s+=` · its near edge ${(Math.round((Math.abs(d)-D)*10)/10).toString().replace('.',',')} m ${compassTxt(br).split(' ')[0]} of ${C.tag||'the centre'}`;}} return s;}
function mapGeom(cams,T0,C){const PW=1000, PH=720, Tend=cams.length?Math.max(...cams.map(c=>c.t0+c.dur)):T0+1, pts=[];
  S.objects.filter(o=>o.kind!=='box'&&o.kind!=='cyl').forEach(o=>{for(let k=0;k<=10;k++){const e=evalObj(o,T0+(Tend-T0)*k/10); pts.push([e.x,e.y]);}});
  cams.forEach(c=>{const s=camState(c,c.t0); pts.push([s.x,s.y]);}); pts.push([C.x,C.y]);
  const bx0=Math.min(...pts.map(p=>p[0])), bx1=Math.max(...pts.map(p=>p[0])), by0=Math.min(...pts.map(p=>p[1])), by1=Math.max(...pts.map(p=>p[1])), bcx=(bx0+bx1)/2, bcy=(by0+by1)/2;
  const sc=Math.min((PW-120)/Math.max(2,(bx1-bx0)*1.35),(PH-140)/Math.max(2,(by1-by0)*1.35)), ax=bcx-PW/2/sc, ay=bcy+PH/2/sc;
  return {Tend,bx0,bx1,by0,by1,bcx,bcy,sc,ax,ay,O:{x:C.x,y:C.y}};}
// one line per shot: where things are on the plan's metre grid, which way they face, where the road is relative to the subject
function planCheck(c,i){
  const cams=S.cams.slice().sort((a,b)=>a.t0-b.t0), T0=cams.length?cams[0].t0:0, C=sceneCentre(), O=mapGeom(cams,T0,C).O, t=c.t0+Math.min(0.05,c.dur/4), cs=camState(c,t);
  const g=(x,y)=>`(${(Math.round((x-O.x)*10)/10).toString().replace('.',',')}; ${(Math.round((y-O.y)*10)/10).toString().replace('.',',')})`, dirw=a=>compassTxt(a).split(' ')[0];
  const pov=c.move==='pov'?obj(c.pov):null, inF=new Set(frameList(analyze(c,t)).map(f=>f.i.o.id));
  const P=[`camera${pov?' (subjective, nothing of the viewer in frame)':''} at ${g(cs.x,cs.y)} looking ${dirw(cs.yaw)}`];
  S.objects.filter(o=>/^(person|dog|horse)$/.test(o.kind)&&inF.has(o.id)&&!(pov&&pov.id===o.id)).forEach(o=>{const e=evalObj(o,t), b=Math.atan2(cs.x-e.x,cs.y-e.y)/RAD, d=((b-e.az)%360+540)%360-180;
    const ps=o.kind==='person'?'his':'its', rel=Math.abs(d)<=45?'facing the camera':Math.abs(d)>=135?`with ${ps} back to the camera`:`turned so the camera sees ${ps} ${d>0?'right':'left'} side`;
    P.push(`${o.tag} at ${g(e.x,e.y)}, body facing ${dirw(e.az)} — ${rel}`);});
  const road=S.objects.find(o=>o.kind==='box'&&o.w>6*o.d&&o.h<=3), subj=S.objects.find(o=>o.kind==='person'&&inF.has(o.id))||S.objects.find(o=>/^(dog|horse)$/.test(o.kind)&&inF.has(o.id)&&!(pov&&pov.id===o.id));
  if(road){const e=evalObj(road,t), ax=Math.cos(e.az*RAD), ay=-Math.sin(e.az*RAD), nx=-ay, ny=ax, D=e.d/2, sd=p=>nx*(p.x-e.x)+ny*(p.y-e.y), b=((Math.atan2(ax,ay)/RAD)%180+180)%180;
    let r=`the ${road.tag} runs ${dirw(b+180)}–${dirw(b)}`; const fw=dir(cs.yaw), along=Math.abs(fw.x*ax+fw.y*ay)>0.8, a0=sd(cs), toRoad=-Math.sign(a0)*(fw.x*nx+fw.y*ny);
    if(subj){const sp=evalObj(subj,t), z=sd(sp), pr=subj.kind==='person'?'him':'it';
      if(Math.abs(a0)<=D&&along) r+=`; the camera stands on it and looks along it, so it recedes straight ahead toward the horizon; ${subj.tag} is ${Math.abs(z)<=D?'on it':'beside it'}`;
      else if(Math.abs(z)<=D) r+=`; ${subj.tag} is on it`;
      else if(Math.abs(a0)<=D) r+=`; the camera stands on it and ${subj.tag} is just beyond its far edge, so the ${road.tag} fills the near part of the frame and is NOT behind ${pr}`;
      else if(Math.sign(a0)!==Math.sign(z)) r+=`; it lies between the camera and ${subj.tag}: in front of ${pr}, in the near part of the frame, NOT behind ${pr}`;
      else if(toRoad<0) r+=`; it is behind the camera, out of frame`;
      else r+=`; it lies behind ${subj.tag}, on the far side from the camera`;}
    P.push(r);}
  return `Plan check — panel ${i+1} of the top-down plan: ${P.join('; ')}.`;
}
function shotNotes(c){ // the same instructions as written on the annotated previz video, for one shot
  const po=c.move==='pov'?obj(c.pov):null, t=c.t0+Math.min(0.05,c.dur/4), out=[];
  if(po) out.push(`POV: we ARE ${po.tag} — the camera is its eyes, nothing of ${po.tag} is in the frame`);
  if(c.act) out.push('What happens: '+String(c.act).trim());
  const inF=new Set(frameList(analyze(c,t)).map(f=>f.i.o.id)), roads=S.objects.filter(o=>o.kind==='box'&&o.w>6*o.d);
  S.objects.filter(o=>(o.kind==='person'||o.kind==='dog')&&inF.has(o.id)&&!(po&&po.id===o.id)).forEach(o=>{ if(!roads.length) return; const e=evalObj(o,t);
    const on=roads.some(r=>{const az=(r.az||0)*RAD, dx=e.x-r.x, dy=e.y-r.y, u=dx*Math.cos(az)-dy*Math.sin(az), v=dx*Math.sin(az)+dy*Math.cos(az); return Math.abs(u)<=r.w/2&&Math.abs(v)<=r.d/2;});
    if(!on) out.push(`${o.tag} is on the grass BESIDE the ${roads[0].tag} — not on it`);});
  S.objects.filter(o=>o.kind==='person'&&!(po&&po.id===o.id)).forEach(o=>{
    (o.acts||[]).filter(x=>x.type==='look'&&x.t0<c.t0+c.dur&&(x.hold||x.t0+x.dur>c.t0)).forEach(x=>{const tg=obj(x.target), into=po&&(x.target===po.id||x.target==='cam'); out.push(`${o.tag} looks at ${tg?tg.tag:'the camera'}${into?' = INTO THE LENS':''}`);});
    (o.acts||[]).filter(x=>(x.type==='pet'||x.type==='reach')&&x.t0<c.t0+c.dur&&(x.hold||x.t0+x.dur>c.t0)).forEach(x=>{const tg=obj(x.target), hs=handSide(o,x,c), left=hs.hand==='left', scr=/right/.test(hs.scr)?'SCREEN RIGHT':/left/.test(hs.scr)?'SCREEN LEFT':'', sw=(o.tag===(S.omni||{}).char&&left)?', sword side':'';
      out.push(po&&tg&&tg.id===po.id?`${o.tag}'s ${left?'LEFT':'RIGHT'} hand${scr?` (${scr}${sw})`:''} strokes the LENS — the other hand stays on his knee`:`${o.tag}'s ${left?'LEFT':'RIGHT'} hand${scr?` (${scr})`:''} ${x.type==='pet'?'pets':'reaches to'} ${tg?tg.tag:''} — the other hand stays still`);});});
  (S.lines||[]).filter(l=>l.text&&l.t>=c.t0-1e-3&&l.t<c.t0+c.dur).forEach(l=>{const w=obj(l.who); out.push(`at ${tEn(l.t)} s ${w?w.tag:'?'} says, in Russian: «${l.text.trim()}»`);});
  return out;
}
function planSheet(){
  const PW=1000, PH=720, GW=380, PWW=PW+2*GW, cams=S.cams.slice().sort((a,b)=>a.t0-b.t0), n=cams.length;
  const NOTES=(()=>{const mc=document.createElement('canvas').getContext('2d'); mc.font='20px system-ui,sans-serif'; return cams.map(c=>shotNotes(c).flatMap(l=>wrapTxt(mc,'• '+l,PWW-30)));})(), HDR=46+Math.max(0,...NOTES.map(a=>a.length))*26+(NOTES.some(a=>a.length)?8:0);
  const NS=n+1, cols=NS<=2?NS:NS<=4?2:3, rows=Math.ceil(NS/cols), TOP=150;
  const sheet=document.createElement('canvas'); sheet.width=cols*PWW+(cols+1)*14; sheet.height=rows*(PH+HDR)+(rows+1)*14+TOP; const g=sheet.getContext('2d');
  g.fillStyle='#fff'; g.fillRect(0,0,sheet.width,sheet.height); g.fillStyle='#111'; g.font='bold 32px system-ui,sans-serif';
  g.fillText('TOP-DOWN PLAN (seen from above) — geography only, not the look',16,40);
  g.font='22px system-ui,sans-serif';
  g.fillText('Yellow wedge = what the camera sees, sides labelled SCREEN LEFT / SCREEN RIGHT  ·  black arrow = where the body faces  ·  red arrow = where the eyes look  ·  orange dashed arrow = path during the shot',16,76);
  g.fillText('Brown band = the dirt road  ·  ☀ = direction of the sun  ·  compass: N up, E right, S down, W left  ·  blue dashed = distance in metres  ·  (X; Y; Z) in metres from CENTRE (0; 0; 0): X east +, west −; Y height above the ground; Z north +, south − (the same numbers on every panel)',16,106);
  g.fillText('Red ⊕ = CENTRE (0; 0; 0) = '+centreTxt()+' — the centre of the whole composition and action (the same spot in every panel)  ·  "faces N 0°" = compass direction the body or camera faces  ·  last panel SCENE MAP = whole scene with distances from the centre',16,136);
  const T0=cams.length?cams[0].t0:0, sizeR={person:0.38,dog:0.3,horse:0.6,bush:0.28}, colr={person:'#1d2a4a',dog:'#b0703a',horse:'#6a4a2a',bush:'#6b7a2a'};
  const arrow=(q,x1,y1,x2,y2,col,w,dash)=>{q.save(); q.strokeStyle=col; q.fillStyle=col; q.lineWidth=w; q.lineCap='round'; if(dash) q.setLineDash(dash); q.beginPath(); q.moveTo(x1,y1); q.lineTo(x2,y2); q.stroke(); q.setLineDash([]); const an=Math.atan2(y2-y1,x2-x1), h=w*4.5; q.beginPath(); q.moveTo(x2,y2); q.lineTo(x2-h*Math.cos(an-0.45),y2-h*Math.sin(an-0.45)); q.lineTo(x2-h*Math.cos(an+0.45),y2-h*Math.sin(an+0.45)); q.closePath(); q.fill(); q.restore();};
  const C=sceneCentre(), cmp=compassTxt, fm1=v=>(Math.round(v*10)/10).toString().replace('.',','), bearing=(x,y)=>Math.atan2(x-C.x,y-C.y)/RAD;
  const sg=v=>{const r=Math.round(v*10)/10; return (r>0?'+':r<0?'−':'')+Math.abs(r).toString().replace('.',',');}, xy=(x,y,h)=>`(${sg(x-C.x)}; ${(Math.round((h||0)*10)/10).toString().replace('.',',')}; ${sg(y-C.y)})`;
  const roadEdges=(o,e)=>{const ax=Math.cos(e.az*RAD), ay=-Math.sin(e.az*RAD), nx=-ay, ny=ax, L=e.w/2, D=e.d/2; return [1,-1].map(sd=>{const a=[e.x-ax*L+nx*D*sd,e.y-ay*L+ny*D*sd], b=[e.x+ax*L+nx*D*sd,e.y+ay*L+ny*D*sd];
      const ew=Math.abs(ax)>0.97, ns=Math.abs(ay)>0.97, side=cmp(Math.atan2(nx*sd,ny*sd)/RAD).split(' ')[0];
      return {a,b,txt:`${side} road edge (roadside) · ${ew?'Z = '+sg(a[1]-C.y):ns?'X = '+sg(a[0]-C.x):xy(a[0],a[1])+' → '+xy(b[0],b[1])} — the road ends here`};});};
  const centreMark=(q,P)=>{const p=P(C.x,C.y); q.save(); q.strokeStyle='#d01818'; q.lineWidth=3; q.fillStyle='#fff'; q.beginPath(); q.arc(p[0],p[1],11,0,7); q.fill(); q.stroke(); q.beginPath(); q.moveTo(p[0]-18,p[1]); q.lineTo(p[0]+18,p[1]); q.moveTo(p[0],p[1]-18); q.lineTo(p[0],p[1]+18); q.stroke(); q.restore(); return p;};
  const placeLabels=(q,labels)=>{ // labels never cover the diagram: they stand in side columns, joined to their object by a thin line
    const W=document.createElement('canvas'); W.width=PWW; W.height=PH; const w=W.getContext('2d');
    w.fillStyle='#f7f5ef'; w.fillRect(0,0,PWW,PH); w.drawImage(q.canvas,GW,0); w.strokeStyle='#bbb'; w.lineWidth=2; w.strokeRect(GW,0,PW,PH);
    const items=labels.map(L=>{w.font=(L.bold?'bold ':'')+'18px system-ui,sans-serif'; const lines=wrapTxt(w,L.text,GW-30); return {L,lines,h:lines.length*22+10,side:L.x<PW/2?0:1,ay:Math.max(4,Math.min(PH-4,L.y))};});
    [0,1].forEach(side=>{const col=items.filter(it=>it.side===side).sort((a,b)=>a.ay-b.ay); let y=4;
      col.forEach(it=>{it.y=Math.max(y,it.ay-it.h/2); y=it.y+it.h+6;});
      let bottom=PH-4; for(let k=col.length-1;k>=0;k--){const it=col[k]; if(it.y+it.h>bottom) it.y=bottom-it.h; bottom=it.y-6;}
      col.forEach(it=>{const bx=side?GW+PW+10:10, bw=GW-20, cyy=it.y+it.h/2, ax=GW+Math.max(0,Math.min(PW,it.L.x)), ay=it.ay;
        w.save(); w.strokeStyle='rgba(30,30,30,.55)'; w.lineWidth=1.6; w.beginPath(); w.moveTo(ax,ay); w.lineTo(side?GW+PW-2:GW+2,cyy); w.lineTo(side?bx:bx+bw,cyy); w.stroke();
        w.fillStyle='#111'; w.beginPath(); w.arc(ax,ay,4,0,7); w.fill(); w.restore();
        w.fillStyle=it.L.bg||'#fff'; w.fillRect(bx,it.y,bw,it.h); w.strokeStyle='#111'; w.lineWidth=1.5; w.strokeRect(bx,it.y,bw,it.h);
        w.fillStyle='#111'; w.font=(it.L.bold?'bold ':'')+'18px system-ui,sans-serif'; it.lines.forEach((l,k)=>w.fillText(l,bx+10,it.y+24+k*22));});});
    return W;
  };
  const MAPG=mapGeom(cams,T0,C), O=MAPG.O;
  // ONE coordinate system for all panels: metres from the CENTRE (0; 0; 0), X east +, Y up, Z north +
  const rulers=(q,sc,ax,ay,boxes,sizeLabels)=>{const fm=v=>{const r=Math.round(v*10)/10; return (r>0?'+':r<0?'−':'')+Math.abs(r).toString().replace('.',',');}, W=PW/sc, H=PH/sc, span=Math.max(W,H), tk=span>40?5:span>16?2:span>7?1:0.5;
    {const zx=(O.x-ax)*sc, zy=(ay-O.y)*sc; q.save(); q.strokeStyle='rgba(208,24,24,.55)'; q.lineWidth=2; q.setLineDash([10,6]); q.beginPath(); if(zx>52&&zx<PW){q.moveTo(zx,0); q.lineTo(zx,PH-34);} if(zy>0&&zy<PH-34){q.moveTo(52,zy); q.lineTo(PW,zy);} q.stroke(); q.setLineDash([]);
      q.font='bold 16px system-ui,sans-serif'; q.fillStyle='#b01010'; if(zx>60&&zx<PW-150) q.fillText('X = 0',zx+6,PH-44); if(zy>24&&zy<PH-50) q.fillText('Z = 0',92,zy-6); q.restore();}
    q.save(); q.fillStyle='rgba(255,255,255,.88)'; q.fillRect(0,PH-34,PW,34); q.fillRect(0,0,52,PH-34);
    q.strokeStyle='#111'; q.fillStyle='#111'; q.lineWidth=2; q.font='15px system-ui,sans-serif';
    q.beginPath(); q.moveTo(52,PH-34); q.lineTo(PW,PH-34); q.moveTo(52,0); q.lineTo(52,PH-34); q.stroke();
    const xL=ax-O.x, xR=ax+PW/sc-O.x, yB=ay-PH/sc-O.y, yT=ay-O.y;
    for(let v=Math.ceil(xL/tk)*tk; v<=xR+1e-6; v+=tk){const xx=(O.x+v-ax)*sc; if(xx<60||xx>PW-30) continue; q.beginPath(); q.moveTo(xx,PH-34); q.lineTo(xx,PH-24); q.stroke(); q.textAlign='center'; q.fillText(fm(v),xx,PH-8);}
    for(let v=Math.ceil(yB/tk)*tk; v<=yT+1e-6; v+=tk){const yy=(ay-(O.y+v))*sc; if(yy<20||yy>PH-40) continue; q.beginPath(); q.moveTo(52,yy); q.lineTo(42,yy); q.stroke(); q.textAlign='right'; q.fillText(fm(v),39,yy+5);}
    q.textAlign='left'; q.font='bold 17px system-ui,sans-serif'; q.fillStyle='#b01010'; q.fillText('X, m (E +)',PW-110,PH-40); q.fillText('Z, m (N +)',56,18); q.fillStyle='#111';
    if(sizeLabels){const fa=v=>(Math.round(v*10)/10).toString().replace('.',','), tw=`↔ panel width ${fa(W)} m`, th=`↕ panel height ${fa(H)} m`; q.fillStyle='#fff'; q.fillRect(60,PH-60,q.measureText(tw).width+12,24); q.fillStyle='#111'; q.fillText(tw,66,PH-42);
      q.save(); q.translate(72,PH-74); q.rotate(-Math.PI/2); q.fillStyle='#fff'; q.fillRect(-4,-18,q.measureText(th).width+12,24); q.fillStyle='#111'; q.fillText(th,2,0); q.restore();}
    q.restore(); boxes.push([0,PH-62,PW,62],[0,0,86,PH]);};
  const compass=(q,circles)=>{const ox=PW-78, oy=86, R=48; q.save(); q.fillStyle='rgba(255,255,255,.9)'; q.beginPath(); q.arc(ox,oy,R+20,0,7); q.fill(); q.strokeStyle='#111'; q.lineWidth=2; q.stroke();
    q.fillStyle='#c01818'; q.beginPath(); q.moveTo(ox,oy-R); q.lineTo(ox-9,oy); q.lineTo(ox+9,oy); q.closePath(); q.fill(); q.fillStyle='#111'; q.beginPath(); q.moveTo(ox,oy+R); q.lineTo(ox-9,oy); q.lineTo(ox+9,oy); q.closePath(); q.fill();
    q.font='bold 20px system-ui,sans-serif'; q.textAlign='center'; q.textBaseline='middle'; q.fillText('N',ox,oy-R-8); q.fillText('S',ox,oy+R+8); q.fillText('E',ox+R+8,oy); q.fillText('W',ox-R-8,oy); q.restore(); circles.push([ox,oy,R+22]);};
  cams.forEach((c,i)=>{
    const t=c.t0+Math.min(0.05,c.dur/4), cs=camState(c,t), pov=c.move==='pov'?obj(c.pov):null;
    const figs=S.objects.filter(o=>o.kind!=='box'&&o.kind!=='cyl'), at=o=>evalObj(o,t);
    const inF=new Set(frameList(analyze(c,t)).map(f=>f.i.o.id));
    let pts=[[cs.x,cs.y]]; figs.forEach(o=>{ if(!(inF.has(o.id)||(pov&&o.id===pov.id))) return; const e=at(o); pts.push([e.x,e.y]); const r=obj(o.id); if(r&&r.keys&&r.keys.length) for(let k=0;k<=8;k++){const pe=evalObj(r,c.t0+c.dur*k/8); pts.push([pe.x,pe.y]);}});
    const x0=Math.min(...pts.map(p=>p[0])), x1=Math.max(...pts.map(p=>p[0])), y0=Math.min(...pts.map(p=>p[1])), y1=Math.max(...pts.map(p=>p[1]));
    const span=Math.max(x1-x0,(y1-y0)*PW/PH,3)*2.1, cx=(x0+x1)/2, cy=(y0+y1)/2, sc=PW/span, P=(x,y)=>[PW/2+(x-cx)*sc, PH/2-(y-cy)*sc];
    const panel=document.createElement('canvas'); panel.width=PW; panel.height=PH; const q=panel.getContext('2d');
    q.fillStyle='#ece7da'; q.fillRect(0,0,PW,PH);
    const st=span>40?5:span>12?2:1; q.strokeStyle='rgba(0,0,0,.06)'; q.lineWidth=1;
    for(let gx=Math.floor((cx-span)/st)*st;gx<cx+span;gx+=st){const xx=P(gx,0)[0]; q.beginPath(); q.moveTo(xx,0); q.lineTo(xx,PH); q.stroke();}
    for(let gy=Math.floor((cy-span)/st)*st;gy<cy+span;gy+=st){const yy=P(0,gy)[1]; q.beginPath(); q.moveTo(0,yy); q.lineTo(PW,yy); q.stroke();}
    const boxes=[], circles=[], labels=[]; // label placement
    // road(s)
    S.objects.filter(o=>o.kind==='box'&&o.w>6*o.d&&o.h<=3).forEach(o=>{const e=at(o), ax=Math.cos(e.az*RAD), ay=-Math.sin(e.az*RAD), nx=-ay, ny=ax, L=e.w/2, D=e.d/2;
      const cn=[[L,D],[L,-D],[-L,-D],[-L,D]].map(([a,b])=>P(e.x+ax*a+nx*b,e.y+ay*a+ny*b)); q.fillStyle='#a8825a'; q.beginPath(); cn.forEach((p,k)=>k?q.lineTo(p[0],p[1]):q.moveTo(p[0],p[1])); q.closePath(); q.fill();
      q.strokeStyle='rgba(255,255,255,.35)'; q.lineWidth=2; q.setLineDash([18,14]); const a1=P(e.x-ax*L,e.y-ay*L), a2=P(e.x+ax*L,e.y+ay*L); q.beginPath(); q.moveTo(a1[0],a1[1]); q.lineTo(a2[0],a2[1]); q.stroke(); q.setLineDash([]);
      let best=null; for(let s=-L;s<=L;s+=0.2){const m=P(e.x+ax*s,e.y+ay*s); if(m[0]<120||m[0]>PW-120||m[1]<60||m[1]>PH-60) continue; const dm=Math.min(9e9,...pts.map(pp=>{const z=P(pp[0],pp[1]); return Math.hypot(z[0]-m[0],z[1]-m[1]);})); if(!best||dm>best[2]) best=[m[0],m[1],dm];}
      if(best) labels.push({text:roadTxt(o,e),x:best[0],y:best[1],bg:'#f3e3c8',fixed:true});
      roadEdges(o,e).forEach((E,k)=>{const pa=P(E.a[0],E.a[1]), pb=P(E.b[0],E.b[1]); q.save(); q.strokeStyle='#5a3208'; q.lineWidth=4; q.beginPath(); q.moveTo(pa[0],pa[1]); q.lineTo(pb[0],pb[1]); q.stroke(); q.restore();
        let lp=null; for(const f of [0.5,0.35,0.65,0.2,0.8]){const m=P(E.a[0]+(E.b[0]-E.a[0])*f,E.a[1]+(E.b[1]-E.a[1])*f); if(m[0]>60&&m[0]<PW-20&&m[1]>10&&m[1]<PH-40){lp=m; break;}} if(lp) labels.push({text:E.txt,x:lp[0],y:lp[1],bg:'#f0d6b0'});});});
    // camera wedge
    const cp=P(cs.x,cs.y), hf=hfov(cs.f)/2, Lw=span*1.2; q.fillStyle='rgba(255,205,0,.30)'; q.strokeStyle='#c99a00'; q.lineWidth=3; q.beginPath(); q.moveTo(cp[0],cp[1]);
    [-hf,hf].forEach(d=>{const v=dir(cs.yaw+d), p=P(cs.x+v.x*Lw,cs.y+v.y*Lw); q.lineTo(p[0],p[1]);}); q.closePath(); q.fill(); q.stroke();
    {const v=dir(cs.yaw), ax=[cp[0]+v.x*60,cp[1]-v.y*60]; arrow(q,cp[0],cp[1],ax[0],ax[1],'#8a6a00',4);}
    [[-hf,'◀ SCREEN LEFT'],[hf,'SCREEN RIGHT ▶']].forEach(([d,t])=>{const v=dir(cs.yaw+d*0.8); let best=null; for(const k of [0.5,0.4,0.3,0.6,0.22,0.15,0.75]){const p=P(cs.x+v.x*span*k,cs.y+v.y*span*k); if(p[0]>110&&p[0]<PW-110&&p[1]>40&&p[1]<PH-80){best=p;break;}} if(best) labels.push({text:t,x:best[0],y:best[1],bg:'#d9f0ff',small:true,bold:true,fixed:true});});
    // figures: paths, bodies, facing, gaze
    figs.forEach(o=>{ if(pov&&pov.id===o.id) return; const e=at(o), p=P(e.x,e.y), r=Math.max(12,(sizeR[o.kind]||0.3)*sc), raw=obj(o.id);
      if(p[0]<-r||p[0]>PW+r||p[1]<-r||p[1]>PH+r) return;
      if(raw&&raw.keys&&raw.keys.length){const path=[]; for(let k=0;k<=20;k++){const pe=evalObj(raw,c.t0+c.dur*k/20); path.push(P(pe.x,pe.y));} if(Math.hypot(path[20][0]-path[0][0],path[20][1]-path[0][1])>24){q.save(); q.strokeStyle='#e07800'; q.lineWidth=5; q.setLineDash([14,9]); q.beginPath(); path.forEach((pp,k)=>k?q.lineTo(pp[0],pp[1]):q.moveTo(pp[0],pp[1])); q.stroke(); q.restore(); const z=path[20], y=path[17]; arrow(q,y[0],y[1],z[0],z[1],'#e07800',5); boxes.push([Math.min(z[0],y[0])-10,Math.min(z[1],y[1])-10,Math.abs(z[0]-y[0])+20,Math.abs(z[1]-y[1])+20]);}}
      q.fillStyle=colr[o.kind]||'#555'; q.strokeStyle='#fff'; q.lineWidth=3; q.beginPath(); q.arc(p[0],p[1],r,0,7); q.fill(); q.stroke(); circles.push([p[0],p[1],r]);
      if(o.kind!=='bush'){const v=dir(e.az), L=r+70, a2=[p[0]+v.x*L,p[1]-v.y*L]; arrow(q,p[0],p[1],a2[0],a2[1],'#fff',9); arrow(q,p[0],p[1],a2[0],a2[1],'#111',5); boxes.push([Math.min(p[0],a2[0])-12,Math.min(p[1],a2[1])-12,Math.abs(a2[0]-p[0])+24,Math.abs(a2[1]-p[1])+24]);}
      const lk=(o.acts||[]).find(x=>x.type==='look'&&x.t0<=c.t0+c.dur&&(x.hold||x.t0+x.dur>=c.t0));
      if(lk){let T=null, lab=''; if(lk.target==='cam'||(pov&&lk.target===pov.id)){T=[cs.x,cs.y]; lab='looks into the lens';} else {const te=objAt(lk.target,t); if(te){T=[te.x,te.y]; lab='looks at '+((obj(lk.target)||{}).tag||'');}}
        if(T){const tp=P(T[0],T[1]), dd=Math.hypot(tp[0]-p[0],tp[1]-p[1]), k=Math.max(0,(dd-14)/dd), ex=[p[0]+(tp[0]-p[0])*k,p[1]+(tp[1]-p[1])*k]; arrow(q,p[0],p[1],ex[0],ex[1],'#d01818',4,[10,7]); labels.push({text:lab,x:(p[0]+ex[0])/2,y:(p[1]+ex[1])/2,bg:'#ffd9d9'});}}
      labels.push({text:o.kind==='bush'?`${o.tag} ${xy(e.x,e.y)}`:`${o.tag} ${xy(e.x,e.y)} · faces ${cmp(e.az)}`,x:p[0],y:p[1],r,bg:'#fff',bold:true});});
    // distances: camera → each figure in frame, and between figures in frame
    {const fm=v=>(Math.round(v*10)/10).toString().replace('.',','), act=figs.filter(o=>!(pov&&pov.id===o.id)&&(inF.has(o.id)||o.kind==='person'||o.kind==='dog')).map(o=>({o,e:at(o)})).filter(z=>{const p=P(z.e.x,z.e.y); return p[0]>0&&p[0]<PW&&p[1]>0&&p[1]<PH;});
     const dline=(a,b,col,txt)=>{const pa=P(a[0],a[1]), pb=P(b[0],b[1]); q.save(); q.strokeStyle=col; q.lineWidth=2; q.setLineDash([4,5]); q.beginPath(); q.moveTo(pa[0],pa[1]); q.lineTo(pb[0],pb[1]); q.stroke(); q.setLineDash([]);
       [pa,pb].forEach(pp=>{q.beginPath(); q.arc(pp[0],pp[1],3,0,7); q.fillStyle=col; q.fill();}); q.restore(); labels.push({text:txt,x:(pa[0]+pb[0])/2,y:(pa[1]+pb[1])/2,bg:'#e6f0ff'});};
     act.forEach(z=>{const d=Math.hypot(z.e.x-cs.x,z.e.y-cs.y); if(d>0.2) dline([cs.x,cs.y],[z.e.x,z.e.y],'#2a5bd7',`camera → ${z.o.tag}: ${fm(d)} m`);});
     for(let a=0;a<act.length;a++) for(let b=a+1;b<act.length;b++){const A=act[a],Bz=act[b], d=Math.hypot(A.e.x-Bz.e.x,A.e.y-Bz.e.y); if(d>0.2&&d<25) dline([A.e.x,A.e.y],[Bz.e.x,Bz.e.y],'#2a5bd7',`${A.o.tag} ↔ ${Bz.o.tag}: ${fm(d)} m`);}
     // width covered by the frame at the main subject's distance
     const r0=analyze(c,t), sj=r0.subj?r0.subj.o:null, se=sj?at(sj):null;
     if(se){const fwd=dir(cs.yaw), dd=(se.x-cs.x)*fwd.x+(se.y-cs.y)*fwd.y; if(dd>0.3){const hw=dd*Math.tan(hfov(cs.f)/2*RAD), side={x:fwd.y,y:-fwd.x}, m=[cs.x+fwd.x*dd,cs.y+fwd.y*dd], a=P(m[0]-side.x*hw,m[1]-side.y*hw), b=P(m[0]+side.x*hw,m[1]+side.y*hw);
       q.save(); q.strokeStyle='#8a6a00'; q.lineWidth=4; q.beginPath(); q.moveTo(a[0],a[1]); q.lineTo(b[0],b[1]); q.stroke(); [a,b].forEach(pp=>{q.beginPath(); q.arc(pp[0],pp[1],5,0,7); q.fillStyle='#8a6a00'; q.fill();}); q.restore();
       labels.push({text:`frame width at ${sj.tag}: ${fm(2*hw)} m`,x:(a[0]+b[0])/2,y:(a[1]+b[1])/2,bg:'#fff2b8',bold:true});}}}
    // camera body
    q.fillStyle='#111'; q.beginPath(); q.arc(cp[0],cp[1],12,0,7); q.fill(); circles.push([cp[0],cp[1],14]);
    labels.push({text:(pov?`CAMERA = eyes of ${pov.tag} ${xy(cs.x,cs.y,cs.z)} · ${lensShort(c)}`:`CAMERA ${xy(cs.x,cs.y,cs.z)} · ${lensShort(c)}`)+` · looks ${cmp(cs.yaw)}`,x:cp[0],y:cp[1],r:14,bg:'#ffd400',bold:true});
    // far slabs (hills) as edge labels
    S.objects.filter(o=>o.kind==='box'&&o.h>3).forEach(o=>{const e=at(o), a=Math.atan2(e.y-cs.y,e.x-cs.x), ex=PW/2+Math.cos(a)*(PW/2-130), ey=PH/2-Math.sin(a)*(PH/2-40); const ar=['→','↗','↑','↖','←','↙','↓','↘'][Math.round(((a*180/Math.PI)%360+360)%360/45)%8]; labels.push({text:`${o.tag} (far) ${ar}`,x:ex,y:ey,bg:'#ddd',fixed:true});});
    // sun on the edge
    {const sd=dir(S.sun.az), R=Math.min(PW,PH)/2-110, sx=PW/2+sd.x*R*PW/PH, sy=PH/2-sd.y*R, X=Math.max(130,Math.min(PW-150,sx)), Y=Math.max(150,Math.min(PH-130,sy));
     q.fillStyle='#ffb000'; q.beginPath(); q.arc(X,Y,22,0,7); q.fill(); q.strokeStyle='#ffb000'; q.lineWidth=4; for(let k=0;k<8;k++){const an=k*Math.PI/4; q.beginPath(); q.moveTo(X+Math.cos(an)*28,Y+Math.sin(an)*28); q.lineTo(X+Math.cos(an)*38,Y+Math.sin(an)*38); q.stroke();}
     circles.push([X,Y,40]); const sideW=['N','NE','E','SE','S','SW','W','NW'][Math.round(((S.sun.az%360)+360)%360/45)%8]; labels.push({text:`SUN from ${sideW}, ${S.sun.el<15?'low':'high'} (${Math.round(S.sun.el)}°)`,x:X,y:Y,r:40,bg:'#ffe9a8',bold:true});}
    // compass
    {const ox=PW-78, oy=86, R=48; q.save(); q.fillStyle='rgba(255,255,255,.9)'; q.beginPath(); q.arc(ox,oy,R+20,0,7); q.fill(); q.strokeStyle='#111'; q.lineWidth=2; q.stroke();
     q.fillStyle='#c01818'; q.beginPath(); q.moveTo(ox,oy-R); q.lineTo(ox-9,oy); q.lineTo(ox+9,oy); q.closePath(); q.fill(); q.fillStyle='#111'; q.beginPath(); q.moveTo(ox,oy+R); q.lineTo(ox-9,oy); q.lineTo(ox+9,oy); q.closePath(); q.fill();
     q.font='bold 20px system-ui,sans-serif'; q.textAlign='center'; q.textBaseline='middle'; q.fillText('N',ox,oy-R-8); q.fillText('S',ox,oy+R+8); q.fillText('E',ox+R+8,oy); q.fillText('W',ox-R-8,oy); q.restore(); circles.push([ox,oy,R+24]);}
    rulers(q,sc,cx-PW/2/sc,cy+PH/2/sc,boxes,true);
    {const cpn=centreMark(q,P); if(cpn[0]>0&&cpn[0]<PW&&cpn[1]>0&&cpn[1]<PH){circles.push([cpn[0],cpn[1],20]); labels.push({text:C.tag?`CENTRE (0; 0; 0) = ${C.tag} — centre of the composition`:'CENTRE (0; 0; 0)',x:cpn[0],y:cpn[1],r:20,bg:'#ffe0e0',small:true,bold:true});}
      else {const an=Math.atan2(-(cpn[1]-PH/2),cpn[0]-PW/2), ex=PW/2+Math.cos(an)*(PW/2-160), ey=PH/2-Math.sin(an)*(PH/2-70), d=Math.hypot(C.x-cs.x,C.y-cs.y); arrow(q,ex-Math.cos(an)*30,ey+Math.sin(an)*30,ex+Math.cos(an)*30,ey-Math.sin(an)*30,'#d01818',5); labels.push({text:`CENTRE ${fm1(d)} m ${cmp(bearing(cs.x,cs.y)+180).split(' ')[0]} of camera`,x:ex,y:ey,r:34,bg:'#ffe0e0',small:true,bold:true});}}
    const WIDE=placeLabels(q,labels,boxes,circles);
    const ox=14+(i%cols)*(PWW+14), oy=TOP+Math.floor(i/cols)*(PH+HDR+14);
    g.fillStyle='#111'; g.fillRect(ox,oy,PWW,HDR); g.fillStyle='#fff'; g.font='bold 26px system-ui,sans-serif';
    g.fillText(`SHOT ${i+1} · ${tEn(c.t0-T0)}–${tEn(c.t0-T0+c.dur)} s · ${MOVES[c.move].name}${pov?' (point of view of '+pov.tag+')':''}`,ox+14,oy+32); g.font='20px system-ui,sans-serif'; NOTES[i].forEach((l,k)=>{g.fillStyle=/^• POV/.test(l)?'#ffd400':'#fff'; g.fillText(l,ox+14,oy+62+k*26);}); g.drawImage(WIDE,ox,oy+HDR);
  });
  { // SCENE MAP: the whole scene around the centre point
    const {Tend,bx0,bx1,by0,by1,bcx,bcy,sc}=MAPG, figs=S.objects.filter(o=>o.kind!=='box'&&o.kind!=='cyl'), R=Math.max(...[[bx0,by0],[bx1,by0],[bx0,by1],[bx1,by1]].map(p=>Math.hypot(p[0]-C.x,p[1]-C.y)))*1.6, P=(x,y)=>[PW/2+(x-bcx)*sc, PH/2-(y-bcy)*sc];
    const panel=document.createElement('canvas'); panel.width=PW; panel.height=PH; const q=panel.getContext('2d'); q.fillStyle='#ece7da'; q.fillRect(0,0,PW,PH);
    const boxes=[], circles=[], labels=[], at=o=>evalObj(o,T0);
    S.objects.filter(o=>o.kind==='box'&&o.w>6*o.d&&o.h<=3).forEach(o=>{const e=at(o), ax=Math.cos(e.az*RAD), ay=-Math.sin(e.az*RAD), nx=-ay, ny=ax, L=e.w/2, D=e.d/2;
      const cn=[[L,D],[L,-D],[-L,-D],[-L,D]].map(([a,b])=>P(e.x+ax*a+nx*b,e.y+ay*a+ny*b)); q.fillStyle='#a8825a'; q.beginPath(); cn.forEach((p,k)=>k?q.lineTo(p[0],p[1]):q.moveTo(p[0],p[1])); q.closePath(); q.fill();
      let best=null; for(let s=-L;s<=L;s+=0.25){const m=P(e.x+ax*s,e.y+ay*s); if(m[0]>140&&m[0]<PW-140&&m[1]>60&&m[1]<PH-60&&Math.hypot(m[0]-PW/2,m[1]-PH/2)>140){best=m;break;}} if(best) labels.push({text:roadTxt(o,e,true),x:best[0],y:best[1],bg:'#f3e3c8',fixed:true});
      roadEdges(o,e).forEach(E=>{const pa=P(E.a[0],E.a[1]), pb=P(E.b[0],E.b[1]); q.save(); q.strokeStyle='#5a3208'; q.lineWidth=4; q.beginPath(); q.moveTo(pa[0],pa[1]); q.lineTo(pb[0],pb[1]); q.stroke(); q.restore();
        let lp=null; for(const f of [0.8,0.2,0.65,0.35]){const m=P(E.a[0]+(E.b[0]-E.a[0])*f,E.a[1]+(E.b[1]-E.a[1])*f); if(m[0]>60&&m[0]<PW-20&&m[1]>10&&m[1]<PH-40){lp=m; break;}} if(lp) labels.push({text:E.txt,x:lp[0],y:lp[1],bg:'#f0d6b0'});});});
    const st=R>24?5:R>10?2:1; q.save(); q.strokeStyle='rgba(208,24,24,.45)'; q.lineWidth=2; q.setLineDash([6,6]); q.font='16px system-ui,sans-serif'; q.fillStyle='#a01010'; q.textAlign='left';
    for(let rr=st; rr<R; rr+=st){const p=P(C.x,C.y); q.beginPath(); q.arc(p[0],p[1],rr*sc,0,7); q.stroke(); const lp=P(C.x+rr*0.7071,C.y+rr*0.7071); q.fillText(`${rr} m`,lp[0]+4,lp[1]-4);} q.restore();
    figs.forEach(o=>{const raw=obj(o.id); if(raw&&raw.keys&&raw.keys.length){const path=[]; for(let k=0;k<=30;k++){const pe=evalObj(raw,T0+(Tend-T0)*k/30); path.push(P(pe.x,pe.y));} q.save(); q.strokeStyle='#e07800'; q.lineWidth=4; q.setLineDash([12,8]); q.beginPath(); path.forEach((pp,k)=>k?q.lineTo(pp[0],pp[1]):q.moveTo(pp[0],pp[1])); q.stroke(); q.restore(); arrow(q,path[27][0],path[27][1],path[30][0],path[30][1],'#e07800',4);}});
    const cpn=centreMark(q,P); circles.push([cpn[0],cpn[1],20]); labels.push({text:C.tag?`CENTRE (0; 0; 0) = ${C.tag} — centre of the whole composition and action`:'CENTRE (0; 0; 0)',x:cpn[0],y:cpn[1],r:20,bg:'#ffe0e0',bold:true,small:true});
    figs.forEach(o=>{const e=at(o), p=P(e.x,e.y), r=Math.max(12,(sizeR[o.kind]||0.3)*sc), d=Math.hypot(e.x-C.x,e.y-C.y);
      q.save(); q.strokeStyle='#d01818'; q.lineWidth=2; q.setLineDash([3,5]); q.beginPath(); q.moveTo(cpn[0],cpn[1]); q.lineTo(p[0],p[1]); q.stroke(); q.restore();
      q.fillStyle=colr[o.kind]||'#555'; q.strokeStyle='#fff'; q.lineWidth=3; q.beginPath(); q.arc(p[0],p[1],r,0,7); q.fill(); q.stroke(); circles.push([p[0],p[1],r]);
      if(o.kind!=='bush'){const v=dir(e.az), L=r+60, a2=[p[0]+v.x*L,p[1]-v.y*L]; arrow(q,p[0],p[1],a2[0],a2[1],'#fff',9); arrow(q,p[0],p[1],a2[0],a2[1],'#111',5); boxes.push([Math.min(p[0],a2[0])-12,Math.min(p[1],a2[1])-12,Math.abs(a2[0]-p[0])+24,Math.abs(a2[1]-p[1])+24]);}
      labels.push({text:`${o.tag} ${xy(e.x,e.y)}: ${d<0.15?'at the centre':fm1(d)+' m '+cmp(bearing(e.x,e.y)).split(' ')[0]+' of centre'}${o.kind==='bush'?'':' · faces '+cmp(e.az)}`,x:p[0],y:p[1],r,bg:'#fff',bold:true,small:true});});
    cams.forEach((c,k)=>{const s=camState(c,c.t0), p=P(s.x,s.y), d=Math.hypot(s.x-C.x,s.y-C.y), v=dir(s.yaw), pv=c.move==='pov'?obj(c.pov):null;
      arrow(q,p[0],p[1],p[0]+v.x*46,p[1]-v.y*46,'#8a6a00',4); q.fillStyle='#111'; q.beginPath(); q.arc(p[0],p[1],13,0,7); q.fill(); q.fillStyle='#ffd400'; q.font='bold 16px system-ui,sans-serif'; q.textAlign='center'; q.textBaseline='middle'; q.fillText(String(k+1),p[0],p[1]+1); q.textAlign='left'; q.textBaseline='alphabetic'; circles.push([p[0],p[1],15]);
      labels.push({text:`cam ${k+1}${pv?' (eyes of '+pv.tag+')':''} ${xy(s.x,s.y,s.z)}: ${fm1(d)} m ${cmp(bearing(s.x,s.y)).split(' ')[0]} · looks ${cmp(s.yaw)}`,x:p[0],y:p[1],r:15,bg:'#ffd400',small:true});});
    compass(q,circles);
    {const sd=dir(S.sun.az), Rr=Math.min(PW,PH)/2-80, X=Math.max(70,Math.min(PW-200,PW/2+sd.x*Rr*1.3)), Y=Math.max(150,Math.min(PH-90,PH/2-sd.y*Rr)); q.fillStyle='#ffb000'; q.beginPath(); q.arc(X,Y,20,0,7); q.fill(); circles.push([X,Y,30]); labels.push({text:`SUN ${cmp(S.sun.az)}`,x:X,y:Y,r:24,bg:'#fff2b8',small:true});}
    rulers(q,sc,MAPG.ax,MAPG.ay,boxes,true);
    {q.save(); q.font='bold 17px system-ui,sans-serif'; const tx=`Rings every ${st} m around CENTRE · X / Y count from CENTRE (0; 0; 0)`; const w=q.measureText(tx).width+14; q.fillStyle='rgba(255,255,255,.92)'; q.fillRect(90,8,w,26); q.fillStyle='#111'; q.fillText(tx,97,27); q.restore(); boxes.push([90,8,w,26]);}
    const WIDE=placeLabels(q,labels,boxes,circles);
    const ox=14+(n%cols)*(PWW+14), oy=TOP+Math.floor(n/cols)*(PH+HDR+14);
    g.fillStyle='#7a0f0f'; g.fillRect(ox,oy,PWW,HDR); g.fillStyle='#fff'; g.font='bold 26px system-ui,sans-serif'; g.fillText('SCENE MAP · whole scene · centre point, distances and compass directions',ox+14,oy+32); g.font='20px system-ui,sans-serif'; ['• Coordinates (X; Y; Z) in metres: (0; 0; 0) = CENTRE = '+(C.tag||'the main character')+', the centre of the whole composition and action','• X: east +, west −  ·  Y: height above the ground  ·  Z: north +, south −  ·  the same axes on every panel','• each shot panel shows the same ground, zoomed to that shot'].forEach((l,k)=>g.fillText(l,ox+14,oy+62+k*26)); g.drawImage(WIDE,ox,oy+HDR);
  }
  return sheet;
}
/* compact plan FOR THE MODEL: 1920×1080, big labels that survive downscaling (≥26 px), geometry only */
function modelPlan(){
  const cams=S.cams.slice().sort((a,b)=>a.t0-b.t0), n=cams.length, NS=n+1, cols=NS<=4?2:3, rows=Math.ceil(NS/cols), WW=1920, HH=1080, gap=8;
  const PWm=Math.floor((WW-gap*(cols+1))/cols), PHm=Math.floor((HH-gap*(rows+1))/rows), HD=38, T0=cams.length?cams[0].t0:0, C=sceneCentre(), cmp=a=>compassTxt(a).split(' ')[0];
  const sg=v=>{const r=Math.round(v*10)/10; return (r>0?'+':r<0?'−':'')+Math.abs(r).toString().replace('.',',');}, xy=(x,y,h)=>`(${sg(x-C.x)}; ${(Math.round((h||0)*10)/10).toString().replace('.',',')}; ${sg(y-C.y)})`;
  const cv=document.createElement('canvas'); cv.width=WW; cv.height=HH; const g=cv.getContext('2d'); g.fillStyle='#fff'; g.fillRect(0,0,WW,HH);
  const colr={person:'#1d2a4a',dog:'#b0703a',horse:'#6a4a2a',bush:'#6b7a2a'}, rad={person:0.38,dog:0.3,horse:0.6,bush:0.28}, roads=S.objects.filter(o=>o.kind==='box'&&o.w>6*o.d&&o.h<=3);
  const arrow=(q,x1,y1,x2,y2,col,w,dash)=>{q.save(); q.strokeStyle=col; q.fillStyle=col; q.lineWidth=w; if(dash) q.setLineDash(dash); q.beginPath(); q.moveTo(x1,y1); q.lineTo(x2,y2); q.stroke(); q.setLineDash([]); const an=Math.atan2(y2-y1,x2-x1), h=w*4; q.beginPath(); q.moveTo(x2,y2); q.lineTo(x2-h*Math.cos(an-0.45),y2-h*Math.sin(an-0.45)); q.lineTo(x2-h*Math.cos(an+0.45),y2-h*Math.sin(an+0.45)); q.closePath(); q.fill(); q.restore();};
  const panel=(k,title,titleBg,bounds,drawFn)=>{ // map on the left, a column of big labels on the right — labels never cover the map
    const ox=gap+(k%cols)*(PWm+gap), oy=gap+Math.floor(k/cols)*(PHm+gap), CW=300, W=PWm-CW, H=PHm-HD;
    g.fillStyle=titleBg; g.fillRect(ox,oy,PWm,HD); g.fillStyle='#fff'; g.font='bold 26px system-ui,sans-serif'; g.fillText(title,ox+10,oy+29);
    g.fillStyle='#f7f5ef'; g.fillRect(ox+W,oy+HD,CW,H);
    const [x0,x1,y0,y1]=bounds, span=Math.max(x1-x0,(y1-y0)*W/H,3)*1.35, cx=(x0+x1)/2, cy=(y0+y1)/2, sc=W/span, P=(x,y)=>[ox+W/2+(x-cx)*sc, oy+HD+H/2-(y-cy)*sc];
    g.save(); g.beginPath(); g.rect(ox,oy+HD,W,H); g.clip(); g.fillStyle='#ece7da'; g.fillRect(ox,oy+HD,W,H);
    // coordinate grid in metres from the CENTRE (0; 0; 0): same axes on every panel
    const wx0=cx-W/2/sc, wx1=cx+W/2/sc, wy0=cy-H/2/sc, wy1=cy+H/2/sc, spanM=Math.max(wx1-wx0,wy1-wy0), st=spanM>40?10:spanM>20?5:spanM>8?2:1;
    g.strokeStyle='rgba(0,0,0,.13)'; g.lineWidth=1;
    for(let v=Math.ceil((wx0-C.x)/st)*st; v<=wx1-C.x; v+=st){const X=P(C.x+v,0)[0]; g.beginPath(); g.moveTo(X,oy+HD); g.lineTo(X,oy+HD+H); g.stroke();}
    for(let v=Math.ceil((wy0-C.y)/st)*st; v<=wy1-C.y; v+=st){const Y=P(0,C.y+v)[1]; g.beginPath(); g.moveTo(ox,Y); g.lineTo(ox+W,Y); g.stroke();}
    const labels=[]; drawFn(P,sc,labels);
    // axes through the centre + metre numbers on the left and bottom edges
    {const o0=P(C.x,C.y); g.strokeStyle='rgba(208,24,24,.75)'; g.lineWidth=2.5; g.setLineDash([12,7]); g.beginPath(); g.moveTo(o0[0],oy+HD); g.lineTo(o0[0],oy+HD+H); g.moveTo(ox,o0[1]); g.lineTo(ox+W,o0[1]); g.stroke(); g.setLineDash([]);
     g.font='bold 20px system-ui,sans-serif'; g.textBaseline='middle';
     for(let v=Math.ceil((wx0-C.x)/st)*st; v<=wx1-C.x; v+=st){const X=P(C.x+v,0)[0]; if(X<ox+40||X>ox+W-30) continue; const tx=sg(v)||'0', tw=g.measureText(tx).width+8; g.fillStyle='rgba(255,255,255,.9)'; g.fillRect(X-tw/2,oy+HD+H-26,tw,24); g.fillStyle=v===0?'#b01010':'#111'; g.textAlign='center'; g.fillText(tx,X,oy+HD+H-14);}
     for(let v=Math.ceil((wy0-C.y)/st)*st; v<=wy1-C.y; v+=st){const Y=P(0,C.y+v)[1]; if(Y<oy+HD+70||Y>oy+HD+H-40) continue; const tx=sg(v)||'0', tw=g.measureText(tx).width+8; g.fillStyle='rgba(255,255,255,.9)'; g.fillRect(ox+2,Y-12,tw,24); g.fillStyle=v===0?'#b01010':'#111'; g.textAlign='left'; g.fillText(tx,ox+6,Y);}
     g.textAlign='left'; g.textBaseline='alphabetic'; g.fillStyle='#b01010'; g.font='bold 20px system-ui,sans-serif'; g.fillText('X, m →',ox+W-150,oy+HD+H-34); g.fillStyle='rgba(255,255,255,.9)'; g.fillRect(ox+2,oy+HD+4,70,24); g.fillStyle='#b01010'; g.fillText('Z, m ↑',ox+6,oy+HD+23);
     // the CENTRE is always shown: on the map, or as an arrow on the edge pointing to it
     const inside=o0[0]>ox+8&&o0[0]<ox+W-8&&o0[1]>oy+HD+8&&o0[1]<oy+HD+H-8;
     if(inside){centre(P); labels.push({t:"CENTRE (0; 0; 0)",x:o0[0],y:o0[1],bg:"#ffd9d9"});}
     else {const mx=ox+W/2, my=oy+HD+H/2, an=Math.atan2(o0[1]-my,o0[0]-mx), k=Math.min((W/2-30)/Math.abs(Math.cos(an)||1e-6),(H/2-30)/Math.abs(Math.sin(an)||1e-6)), ex=mx+Math.cos(an)*k, ey=my+Math.sin(an)*k;
       arrow(g,ex-Math.cos(an)*40,ey-Math.sin(an)*40,ex,ey,'#d01818',6); labels.push({t:`CENTRE (0; 0; 0) = ${C.tag||'centre'} → ${(Math.round(Math.hypot((o0[0]-mx)/sc,(o0[1]-my)/sc)*10)/10).toString().replace('.',',')} m`,x:ex,y:ey,bg:'#ffd9d9'});}}
    for(let j=labels.length-1;j>=0;j--){const L=labels[j]; const inside=(L.pts||[[L.x,L.y]]).filter(p=>p[0]>ox+6&&p[0]<ox+W-6&&p[1]>oy+HD+6&&p[1]<oy+HD+H-6); if(!inside.length){labels.splice(j,1); continue;} if(L.pts){const q=inside.reduce((m,p)=>Math.abs(p[0]-(ox+W-50))<Math.abs(m[0]-(ox+W-50))?p:m); L.x=q[0]; L.y=q[1];}}
    {const ax=ox+W-30, ay=oy+HD+44; g.fillStyle='rgba(255,255,255,.85)'; g.fillRect(ax-20,ay-36,40,100); arrow(g,ax,ay+30,ax,ay-22,'#c01818',5); g.fillStyle='#111'; g.font='bold 24px system-ui,sans-serif'; g.textAlign='center'; g.fillText('N',ax,ay+56); g.textAlign='left';}
    g.restore();
    g.font='bold 24px system-ui,sans-serif';
    const items=labels.map(L=>{const lines=wrapTxt(g,L.t,CW-24); return {L,lines,h:lines.length*28+8,ay:Math.max(oy+HD+4,Math.min(oy+HD+H-4,L.y))};}).sort((a,b)=>a.ay-b.ay);
    let y=oy+HD+4; items.forEach(it=>{it.y=Math.max(y,it.ay-it.h/2); y=it.y+it.h+5;});
    let bottom=oy+HD+H-4; for(let k2=items.length-1;k2>=0;k2--){const it=items[k2]; if(it.y+it.h>bottom) it.y=bottom-it.h; bottom=it.y-5;}
    items.forEach(it=>{const bx=ox+W+8, cyy=it.y+it.h/2, ax=Math.max(ox,Math.min(ox+W,it.L.x));
      g.strokeStyle='rgba(0,0,0,.6)'; g.lineWidth=2; g.beginPath(); g.moveTo(ax,it.L.y); g.lineTo(ox+W,cyy); g.lineTo(bx,cyy); g.stroke(); g.fillStyle='#111'; g.beginPath(); g.arc(ax,it.L.y,5,0,7); g.fill();
      g.fillStyle=it.L.bg; g.fillRect(bx,it.y,CW-14,it.h); g.strokeStyle='#111'; g.lineWidth=1.5; g.strokeRect(bx,it.y,CW-14,it.h); g.fillStyle='#111'; it.lines.forEach((l,j)=>g.fillText(l,bx+8,it.y+27+j*28));});
    g.strokeStyle='#111'; g.lineWidth=2; g.strokeRect(ox,oy,PWm,PHm); g.beginPath(); g.moveTo(ox+W,oy+HD); g.lineTo(ox+W,oy+PHm); g.stroke();
  };
  const drawRoads=(P,sc,labels,t)=>roads.forEach(o=>{const e=evalObj(o,t), ax=Math.cos(e.az*RAD), ay=-Math.sin(e.az*RAD), nx=-ay, ny=ax, L=e.w/2, D=e.d/2;
    const cn=[[L,D],[L,-D],[-L,-D],[-L,D]].map(([a,b])=>P(e.x+ax*a+nx*b,e.y+ay*a+ny*b)); g.fillStyle='#a8825a'; g.beginPath(); cn.forEach((p,k)=>k?g.lineTo(p[0],p[1]):g.moveTo(p[0],p[1])); g.closePath(); g.fill();
    [1,-1].forEach(sd=>{const a=P(e.x-ax*L+nx*D*sd,e.y-ay*L+ny*D*sd), b=P(e.x+ax*L+nx*D*sd,e.y+ay*L+ny*D*sd); g.strokeStyle='#4a2804'; g.lineWidth=5; g.beginPath(); g.moveTo(a[0],a[1]); g.lineTo(b[0],b[1]); g.stroke();
      const ew=Math.abs(ax)>0.97, ns=Math.abs(ay)>0.97, ex=e.x+nx*D*sd, ey=e.y+ny*D*sd, m=P(ex,ey); const pts=[]; for(let j=0;j<=60;j++){const f=j/60; pts.push([a[0]+(b[0]-a[0])*f,a[1]+(b[1]-a[1])*f]);} labels.push({t:`ROAD EDGE ${ew?'Z '+sg(ey-C.y):ns?'X '+sg(ex-C.x):''}`,x:(a[0]+b[0])/2,y:(a[1]+b[1])/2,bg:'#f0d6b0',pts});});});
  const drawFig=(P,sc,labels,o,e,withLabel)=>{const p=P(e.x,e.y), r=Math.max(10,(rad[o.kind]||0.3)*sc); g.fillStyle=colr[o.kind]||'#555'; g.strokeStyle='#fff'; g.lineWidth=3; g.beginPath(); g.arc(p[0],p[1],r,0,7); g.fill(); g.stroke();
    if(o.kind!=='bush'){const v=dir(e.az); arrow(g,p[0],p[1],p[0]+v.x*(r+46),p[1]-v.y*(r+46),'#111',5);}
    if(withLabel) labels.push({t:`${o.tag} ${xy(e.x,e.y)}${o.kind==='bush'?'':' faces '+cmp(e.az)}`,x:p[0],y:p[1],bg:/^@/.test(o.tag)?'#fff':'#e8f0d8'});};
  const centre=(P)=>{const p=P(C.x,C.y); g.strokeStyle='#d01818'; g.lineWidth=3; g.beginPath(); g.arc(p[0],p[1],9,0,7); g.moveTo(p[0]-15,p[1]); g.lineTo(p[0]+15,p[1]); g.moveTo(p[0],p[1]-15); g.lineTo(p[0],p[1]+15); g.stroke();};
  cams.forEach((c,i)=>{const t=c.t0+Math.min(0.05,c.dur/4), cs=camState(c,t), pov=c.move==='pov'?obj(c.pov):null, inF=new Set(frameList(analyze(c,t)).map(f=>f.i.o.id));
    const figs=S.objects.filter(o=>o.kind!=='box'&&o.kind!=='cyl'&&!(pov&&pov.id===o.id)&&inF.has(o.id)), pts=[[cs.x,cs.y]].concat(figs.map(o=>{const e=evalObj(o,t); return [e.x,e.y];}));
    const b=[Math.min(...pts.map(p=>p[0])),Math.max(...pts.map(p=>p[0])),Math.min(...pts.map(p=>p[1])),Math.max(...pts.map(p=>p[1]))];
    panel(i,`SHOT ${i+1} · ${tEn(c.t0-T0)}–${tEn(c.t0-T0+c.dur)} s${pov?' · POV (subjective camera)':''}`,'#111',b,(P,sc,labels)=>{
      drawRoads(P,sc,labels,t);
      const cp=P(cs.x,cs.y), hf=hfov(cs.f)/2, L=60; g.fillStyle='rgba(255,205,0,.35)'; g.strokeStyle='#c99a00'; g.lineWidth=3; g.beginPath(); g.moveTo(cp[0],cp[1]); [-hf,hf].forEach(d=>{const v=dir(cs.yaw+d), p=P(cs.x+v.x*L,cs.y+v.y*L); g.lineTo(p[0],p[1]);}); g.closePath(); g.fill(); g.stroke();
      figs.forEach(o=>{const e=evalObj(o,t); drawFig(P,sc,labels,o,e,true);
        const lk=(o.acts||[]).find(x=>x.type==='look'&&x.t0<=c.t0+c.dur&&(x.hold||x.t0+x.dur>=c.t0)); if(lk){const into=lk.target==='cam'||(pov&&lk.target===pov.id), te=into?{x:cs.x,y:cs.y}:objAt(lk.target,t); if(te){const p=P(e.x,e.y), q=P(te.x,te.y); arrow(g,p[0],p[1],q[0],q[1],'#d01818',4,[10,7]);}}});
      g.fillStyle='#111'; g.beginPath(); g.arc(cp[0],cp[1],11,0,7); g.fill();
      labels.unshift({t:`CAMERA ${xy(cs.x,cs.y,cs.z)} looks ${cmp(cs.yaw)}`,x:cp[0],y:cp[1],bg:'#ffd400'});
      [[-hf,'◀ SCREEN LEFT'],[hf,'SCREEN RIGHT ▶']].forEach(([d,tx])=>{const v=dir(cs.yaw+d*0.75); for(const k of [6,4,9,3,12]){const p=P(cs.x+v.x*k,cs.y+v.y*k); labels.push({t:tx,x:p[0],y:p[1],bg:'#d9f0ff'}); break;}});
    });});
  // scene map
  {const T=T0, figs=S.objects.filter(o=>o.kind!=='box'&&o.kind!=='cyl'), pts=[[C.x,C.y]].concat(figs.map(o=>{const e=evalObj(o,T); return [e.x,e.y];}),cams.map(c=>{const s=camState(c,c.t0); return [s.x,s.y];}));
    const b=[Math.min(...pts.map(p=>p[0])),Math.max(...pts.map(p=>p[0])),Math.min(...pts.map(p=>p[1])),Math.max(...pts.map(p=>p[1]))];
    panel(n,`SCENE MAP · (0; 0; 0) = ${C.tag||'centre'}`,'#7a0f0f',b,(P,sc,labels)=>{drawRoads(P,sc,labels,T);
      figs.forEach(o=>drawFig(P,sc,labels,o,evalObj(o,T),true));
      cams.forEach((c,k)=>{const s=camState(c,c.t0), p=P(s.x,s.y), v=dir(s.yaw); arrow(g,p[0],p[1],p[0]+v.x*40,p[1]-v.y*40,'#8a6a00',4); g.fillStyle='#111'; g.beginPath(); g.arc(p[0],p[1],14,0,7); g.fill(); g.fillStyle='#ffd400'; g.font='bold 18px system-ui,sans-serif'; g.textAlign='center'; g.fillText(String(k+1),p[0],p[1]+6); g.textAlign='left';
        labels.push({t:`cam ${k+1} ${xy(s.x,s.y,s.z)}`,x:p[0],y:p[1],bg:'#ffd400'});});});}
  return cv;
}
const canvasPng=async cv=>new Uint8Array(await (await new Promise(r=>cv.toBlob(r,'image/png'))).arrayBuffer());
$('#planBtn').onclick=()=>exportPlanOnly();
/* one button: the whole storyboard package for Flow */
const _packOld=async()=>{
  if(playing) togglePlay(); say('Собираю раскадровку…');
  if(!S.omni.planRef){S.omni.planRef=true; syncOmni(); update(); save();}
  const B=fileBase(), files=[{name:`${planFile()}`,data:await canvasPng(planSheet())}];
  const ls=layoutSheet(); if(ls) files.push({name:schemaFile(),data:await canvasPng(ls)});
  (await shotFrames()).forEach(f=>files.push({name:f.name.replace(/^shot-(\d+)/,`${B} шот $1`),data:f.data}));
  const txt=[`РАСКАДРОВКА · ${B}`,'',
    'Во Flow загрузите «'+planFile()+'» как есть — в промтах он '+planTag()+'. Видео превиза — кнопка «⏺ Видео превиза».','',
    '===== OMNI EDIT (видео превиза) =====',editPrompt(),'',
    '===== OMNI (текст + Ingredients) =====',$('#prompt')?$('#prompt').value:'','',
    '===== ПО ШОТАМ: Nano Banana Pro → Omni Frames =====',framesPrompt()].join('\n');
  files.push({name:'prompts.txt',data:new TextEncoder().encode(txt)});
  await saveBlob(zipStore(files),`${B} раскадровка.zip`,`Раскадровка сохранена: raskadrovka-${B}.zip — план, схема, ${files.filter(f=>/^shot-/.test(f.name)).length} кадров, все промты.`);
};

/* block atmosphere box (Blocks tab, bottom): shows which block it belongs to */
function syncEnvHead(){const s=$('#envBlk'); if(!s) return; const c=(typeof CLIPS!=='undefined'?CLIPS:[]).find(x=>x.id===CUR); s.textContent=c?`блок ${c.order}. ${c.title||''}`:'';}
{const _u6=update; update=function(){_u6(); syncEnvHead();};}
syncEnvHead();

/* object picker on the Object tab: choose any object already in the scene */
function objPicker(){const host=$('#insp'); if(!host||!S.objects.length) return; if(host.querySelector('#objPick')) return;
  const cur=S.sel&&S.sel.type==='obj'?S.sel.id:'';
  const icon=k=>({person:'🧍',dog:'🐕',horse:'🐎',bush:'🌿',box:'📦',cyl:'🛢'}[k]||'•');
  const box=document.createElement('label'); box.className='f objpick';
  box.innerHTML=`<span>Объект сцены</span><select id="objPick"><option value="">— выберите объект —</option>${S.objects.map(o=>`<option value="${esc(o.id)}"${o.id===cur?' selected':''}>${icon(o.kind)} ${esc(o.label||o.tag||o.id)}${o.tag&&o.label&&o.tag!==o.label?' · '+esc(o.tag):''}</option>`).join('')}</select>`;
  host.prepend(box); const em=host.querySelector('.empty'); if(em&&/Щёлкните объект/.test(em.textContent)) em.textContent='Выберите объект в списке выше или щёлкните его на плане.';
  box.querySelector('select').onchange=e=>{const id=e.target.value; if(!id) return; S.sel={type:'obj',id}; KSEL=null; buildInspector(); update(); if(typeof showMon==='function'){} say(`Выбран объект: ${(obj(id)||{}).label||id}.`);};
}
{const _bi=buildInspector; buildInspector=function(){_bi(); objPicker();};}
objPicker();

/* ---------- export for render: a folder per block with video, plan, schema, shot frames and all prompts ---------- */
/* annotated previz: the instructions are written into the video itself (tags, moving hand, gaze, speech, a bar per shot) */
function handWorld(id,t){ // world position of the hand that does a reach/pet now, and which hand it is
  const raw=obj(id); if(!raw||raw.kind!=='person') return null; const e=evalObj(raw,t), A=rigActs(e,t).filter(a=>a.type==='pet'||a.type==='reach'); if(!A.length) return null;
  const a=A[0], left=a.hand==='L'||(a.hand!=='R'&&a.T.x>=0), m=raw.keys&&raw.keys.length?rigMotion(raw,t):{k:0,ph:0};
  const P=rigPose(Object.assign({},e,{__acts:rigActs(e,t)}),t,m.k,m.ph), h=P.anchors&&P.anchors[left?'handL':'handR'];
  return {W:h?rigToWorld(e,h):null, left, w:a.w, act:raw.acts.find(x=>(x.type==='pet'||x.type==='reach')&&actW(x,t)>0)};
}
function wrapTxt(g,txt,maxW){const out=[]; let line=''; String(txt).split(/\s+/).forEach(w=>{const tst=line?line+' '+w:w; if(g.measureText(tst).width>maxW&&line){out.push(line); line=w;} else line=tst;}); if(line) out.push(line); return out;}
function povNeutral(txt,po){ if(!po||!txt) return txt; const T=po.tag.replace(/[.*+?^${}()|[\]\\]/g,'\\$&'), kind=po.kind==='dog'?'dog':/^(horse|dog)$/.test(po.kind)?'horse':'animal';
  return String(txt)
    .replace(new RegExp(`(the )?eyes of ${T}|${T}'s eyes`,'g'),'the camera')
    .replace(new RegExp(`the ${kind}'s eye level`,'g'),'ground level')
    .replace(new RegExp(`the ${kind} (swerves|runs|turns|moves)`,'g'),'the camera $1')
    .replace(new RegExp(`(to|at|toward) (the ${kind}|${T})`,'g'),'$1 the lens')
    .replace(/\bpet it\b/g,'stroke the lens').replace(new RegExp(`pets? (the ${kind}|${T})`,'g'),'strokes the lens')
    .replace(new RegExp(`${T}|the ${kind}`,'g'),'the camera');}
function annotFrame(g,W,H,t){
  const cams=S.cams.slice().sort((a,b)=>a.t0-b.t0), i=Math.max(0,cams.findIndex(c=>t>=c.t0-1e-6&&t<c.t0+c.dur)), c=cams[i]||cams[0]; if(!c) return;
  const po=c.move==='pov'?obj(c.pov):null;
  // bar on top: shot number, POV note, what happens
  g.save(); g.font='bold 22px system-ui,sans-serif';
  const head=`SHOT ${i+1}`+(po?` · POV: subjective low camera, ${fmtEn(eyePoint(evalObj(po,c.t0)).z)} m above the ground`:'');
  g.font='21px system-ui,sans-serif'; const L=c.act?wrapTxt(g,povNeutral(String(c.act).trim(),po),W-32).slice(0,2):[]; const BH=40+L.length*26+6;
  g.fillStyle='rgba(0,0,0,.72)'; g.fillRect(0,0,W,BH); g.fillStyle='#ffd400'; g.font='bold 26px system-ui,sans-serif'; g.fillText(head,16,31);
  g.fillStyle='#fff'; g.font='21px system-ui,sans-serif'; L.forEach((l,k)=>g.fillText(l,16,60+k*26)); g.restore();
  const top=BH+6, objs=sceneAt(t).filter(o=>!(po&&po.id===o.id));
  const Q=[], RES=[[0,0,W,BH+4]]; // labels are laid out at the end so they never overlap; RES = reserved areas
  const put=(text,ax,ay,px,py,bg,prio)=>Q.push({text,ax,ay,px,py,bg,prio:prio||5});
  // name tags: the first point of the object that is really inside the frame
  const inF=p=>p&&p[2]&&p[1]>top+12&&p[1]<H-50&&p[0]>20&&p[0]<W-20;
  const occ=objs.filter(o=>o.kind==='person'||o.kind==='dog').map(o=>{const az=(o.az||0)*RAD, xs=[], ys=[]; [-1,1].forEach(a=>[-1,1].forEach(b=>[0,1].forEach(z=>{const u=a*o.w/2, v=b*o.d/2, p=projPx({x:o.x+u*Math.cos(az)+v*Math.sin(az),y:o.y-u*Math.sin(az)+v*Math.cos(az),z:(o.dz||0)+z*o.h},W,H); if(p){xs.push(p[0]); ys.push(p[1]);}}))); return xs.length?[Math.min(...xs)-20,Math.min(...ys)-50,Math.max(...xs)+20,Math.max(...ys)+20]:null;}).filter(Boolean);
  const hidden=(o,p)=>!/^@/.test(o.tag)&&o.kind!=='person'&&o.kind!=='dog'&&occ.some(b=>p[0]>b[0]&&p[0]<b[2]&&p[1]>b[1]&&p[1]<b[3]);
  const visPt=(o,pref)=>{const az=(o.az||0)*RAD, ca=Math.cos(az), sa=Math.sin(az), at=(u,v,z)=>projPx({x:o.x+u*ca+v*sa,y:o.y-u*sa+v*ca,z:(o.dz||0)+z},W,H);
    for(const P of pref){const p=projPx(P,W,H); if(inF(p)&&!hidden(o,p)) return p;}
    const long=o.kind==='box'&&o.w>6*o.d, zs=long?[o.h]:[o.h*0.9,o.h*0.6,o.h*0.3], us=[], vs=[];
    for(let k=0;k<=(long?40:6);k++) us.push(-o.w/2+o.w*k/(long?40:6)); for(let k=0;k<=4;k++) vs.push(-o.d/2+o.d*k/4);
    let best=null; zs.forEach(z=>us.forEach(u=>vs.forEach(v=>{const p=at(u,v,z); if(!inF(p)||hidden(o,p)) return; const sc=long?Math.abs(p[0]-W*0.3)+Math.abs(p[1]-H*0.8)*0.5:Math.abs(p[0]-W/2)*0.2+(p[1]-top); if(!best||sc<best.sc) best={p,sc};}))); return best&&best.p;};
  // road edges: the orange dashes are real 3D strips on the ground (figures hide them); here only their labels, standing ON the line
  S.objects.filter(o=>o.kind==='box'&&o.w>6*o.d&&o.h<=3).forEach(o=>{const e=evalObj(o,t), ax=Math.cos(e.az*RAD), ay=-Math.sin(e.az*RAD), nx=-ay, ny=ax, L=e.w/2, D=e.d/2;
    [1,-1].forEach(sd=>{const pts=[]; for(let j=0;j<=120;j++){const s2=-L+e.w*j/120, p=projPx({x:e.x+ax*s2+nx*D*sd,y:e.y+ay*s2+ny*D*sd,z:(e.dz||0)+e.h+0.01},W,H); if(inF(p)&&p[1]>top+40) pts.push(p);}
      if(!pts.length) return; pts.sort((a,b)=>b[1]-a[1]); Q.push({text:'ROAD EDGE',ax:pts[0][0],ay:pts[0][1],px:pts[0][0],py:pts[0][1],bg:'rgba(255,200,140,.97)',prio:4,along:pts});});});
  /* LABEL SYSTEM — one rule per kind of thing:
     surface (road)  → its name INSIDE the surface, on its centre line, no line;
     boundary (edge) → its name ON the line, orange frame (same colour as the line);
     figure          → ONE white card per figure: name + where it looks + where it is; a line to a dot on the head;
     far object      → grey tag on the object; small prop → tag with a line to it. */
  const roads=S.objects.filter(o=>o.kind==='box'&&o.w>6*o.d&&o.h<=3);
  roads.forEach(o=>{const e=evalObj(o,t), ax=Math.cos(e.az*RAD), ay=-Math.sin(e.az*RAD), nx=-ay, ny=ax, L=e.w/2, D=e.d/2, z=(e.dz||0)+e.h, pts=[];
    for(let j=0;j<=120;j++){const s2=-L+e.w*j/120, c0=projPx({x:e.x+ax*s2,y:e.y+ay*s2,z},W,H), a1=projPx({x:e.x+ax*s2+nx*D,y:e.y+ay*s2+ny*D,z},W,H), a2=projPx({x:e.x+ax*s2-nx*D,y:e.y+ay*s2-ny*D,z},W,H);
      if(!inF(c0)||!a1||!a2) continue; const room=Math.min(Math.hypot(c0[0]-a1[0],c0[1]-a1[1]),Math.hypot(c0[0]-a2[0],c0[1]-a2[1])); if(room>22) pts.push([c0[0],c0[1],room]);}
    pts.sort((p,q)=>q[2]-p[2]); if(pts.length) Q.push({text:o.tag.toUpperCase(),ax:pts[0][0],ay:pts[0][1],px:pts[0][0],py:pts[0][1],bg:'rgba(240,215,170,.93)',prio:5,along:pts,frame:'#7a4a10'});});
  objs.forEach(o=>{
    if(o.kind==='box'&&o.w>6*o.d) return;
    if(o.kind==='box'&&o.h>3){const p=visPt(o,[{x:o.x,y:o.y,z:(o.dz||0)+o.h}]); if(p) put(o.tag,p[0],p[1],p[0],Math.max(top,p[1]-36),'rgba(220,230,240,.95)',8); return;}
    const fig=o.kind==='person'||o.kind==='dog'||/^(horse|dog)$/.test(o.kind);
    const hp=o.kind==='person'?eyePoint(o):{x:o.x,y:o.y,z:(o.dz||0)+o.h}; const p=visPt(o,[{x:hp.x,y:hp.y,z:hp.z+0.15},{x:hp.x,y:hp.y,z:hp.z},{x:o.x,y:o.y,z:(o.dz||0)+o.h*0.5}]); if(!p) return;
    if(!fig){put(o.tag,p[0],p[1],p[0],Math.max(top,p[1]-40),'rgba(220,240,220,.95)',7); return;}
    const lines=[o.tag];
    const lk=(o.acts||[]).find(x=>x.type==='look'&&actW(x,t)>0); if(lk){const tg=obj(lk.target), into=po&&(lk.target===po.id||lk.target==='cam'); lines.push(into?'looks INTO THE LENS':`looks at ${tg?tg.tag:'the camera'}`);}
    if(roads.length){const on=roads.some(r=>{const az=(r.az||0)*RAD, dx=o.x-r.x, dy=o.y-r.y, u=dx*Math.cos(az)-dy*Math.sin(az), v=dx*Math.sin(az)+dy*Math.cos(az); return Math.abs(u)<=r.w/2&&Math.abs(v)<=r.d/2;}); lines.push(on?'ON the road':'BESIDE the road, not on it');}
    Q.push({text:lines[0],lines,ax:p[0],ay:p[1],px:p[0],py:Math.max(top,p[1]-60-lines.length*30),bg:'rgba(255,255,255,.96)',prio:1});});
  // the moving hand
  S.objects.filter(o=>o.kind==='person'&&!(po&&po.id===o.id)).forEach(o=>{const h=handWorld(o.id,t); if(!h||!h.act) return; const tg=obj(h.act.target);
    const hs0=handSide(o,h.act,c), scrS=/right/.test(hs0.scr)?'SCREEN RIGHT':/left/.test(hs0.scr)?'SCREEN LEFT':'', intoLens=po&&tg&&tg.id===po.id;
    const sw=(o.tag===(S.omni||{}).char)?', sword side':'';
    const txt=intoLens?`${o.tag}'s ${h.left?'LEFT':'RIGHT'} hand${scrS?` · ${scrS}${h.left?sw:''}`:''} · strokes the LENS`
      :`${o.tag}'s ${h.left?'LEFT':'RIGHT'} hand ${h.act.type==='pet'?'pets':'reaches to'} ${tg?tg.tag:''}`;
    const p=h.W?projPx(h.W,W,H):null;
    if(inF(p)){g.save(); g.strokeStyle='#29ff6a'; g.lineWidth=5; g.beginPath(); g.arc(p[0],p[1],34,0,Math.PI*2); g.stroke(); g.restore(); put(txt,p[0],p[1],p[0],Math.min(H-120,p[1]+46),'rgba(200,255,215,.96)',0);}
    else { const hs=handSide(o,h.act,c), right=/right/.test(hs.scr); g.save(); g.fillStyle='#29ff6a'; const ax=right?W-34:34, ay=H-200; g.beginPath(); g.moveTo(ax,ay-26); g.lineTo(ax+(right?22:-22),ay); g.lineTo(ax,ay+26); g.closePath(); g.fill(); g.restore();
      RES.push([right?W-60:0,ay-30,60,60]); put(txt,ax,ay,right?W*0.68:W*0.32,ay+44,'rgba(200,255,215,.96)',0); }});
  // speech
  if(false)(S.lines||[]).filter(l=>l.text&&t>=l.t&&t<l.t+lineDur(l)).forEach(l=>{const w=obj(l.who); g.save(); g.font='bold 24px system-ui,sans-serif';
    const s=`${w?w.tag:'?'} says, in Russian: «${l.text.trim()}»`, tw=g.measureText(s).width+28, x=(W-tw)/2, y=H-62;
    g.fillStyle='rgba(0,0,0,.75)'; g.fillRect(x,y,tw,42); g.fillStyle='#fff'; g.fillText(s,x+14,y+29); g.restore(); RES.push([x,y-4,tw,50]);});
  // figures stay visible: their screen area is reserved, labels go around them (a very large figure keeps at least its head and hands free)
  objs.filter(o=>o.kind==='person'||o.kind==='dog'||/^(horse|dog)$/.test(o.kind)).forEach(o=>{const az=(o.az||0)*RAD, xs=[], ys=[];
    [-1,1].forEach(a=>[-1,1].forEach(b=>[0,0.5,1].forEach(z=>{const u=a*o.w/2*1.3, v=b*o.d/2*1.3, p=projPx({x:o.x+u*Math.cos(az)+v*Math.sin(az),y:o.y-u*Math.sin(az)+v*Math.cos(az),z:(o.dz||0)+z*o.h*1.05},W,H); if(p){xs.push(p[0]); ys.push(p[1]);}})));
    if(!xs.length) return; const bx=[Math.min(...xs)-10,Math.min(...ys)-10,Math.max(...xs)-Math.min(...xs)+20,Math.max(...ys)-Math.min(...ys)+20];
    if(bx[2]*bx[3]<0.3*W*H) RES.push(bx);
    else if(o.kind==='person'){const e=projPx(eyePoint(o),W,H); if(e) RES.push([e[0]-110,e[1]-130,220,230]); const h=handWorld(o.id,t); if(h&&h.W){const hp=projPx(h.W,W,H); if(hp) RES.push([hp[0]-70,hp[1]-70,140,140]);}}});
  // lay out the labels: by priority, each in the first free spot near its preferred place; a leader line if it moved away
  g.save(); g.font='bold 24px system-ui,sans-serif'; const placed=RES.slice(), hit=(r)=>r[0]<4||r[1]<top||r[0]+r[2]>W-4||r[1]+r[3]>H-4||placed.some(b=>r[0]<b[0]+b[2]&&r[0]+r[2]>b[0]&&r[1]<b[1]+b[3]&&r[1]+r[3]>b[1]);
  const LINES=L=>L.lines||[L.text];
  Q.sort((a,b)=>a.prio-b.prio).forEach(L=>{const ls=LINES(L), w=Math.max(...ls.map((x,k)=>{g.font=(k===0&&L.lines?'bold ':'bold ')+'24px system-ui,sans-serif'; return g.measureText(x).width;}))+18, h=ls.length*30+6; let best=null;
    const paint=r=>{g.fillStyle=L.bg; g.fillRect(r[0],r[1],w,h); g.strokeStyle=L.frame||(L.along?'#ff7a00':'#111'); g.lineWidth=L.along?3:2; g.strokeRect(r[0],r[1],w,h); g.fillStyle='#111'; ls.forEach((x,k)=>{g.font=(L.lines&&k>0?'':'bold ')+'24px system-ui,sans-serif'; g.fillText(x,r[0]+9,r[1]+27+k*30);}); g.font='bold 24px system-ui,sans-serif';};
    if(L.along){ for(const p of L.along){const r=[p[0]-w/2,p[1]-h/2,w,h]; if(!hit(r)){best=r; break;}} if(!best) return; placed.push(best); paint(best); return; }
    const cand=[[0,0]]; for(const d of [40,80,120,160,200,250,300,360]) cand.push([0,-d],[0,d],[w*0.6+d,0],[-w*0.6-d,0],[w*0.6+d*0.5,-d],[-w*0.6-d*0.5,-d],[w*0.6+d*0.5,d],[-w*0.6-d*0.5,d]);
    for(const [dx,dy] of cand){let x=Math.max(4,Math.min(W-w-4,L.px-w/2+dx)), y=L.py+dy; const r=[x,y,w,h]; if(!hit(r)){best=r; break;}}
    if(!best) return; placed.push(best);
    const cx=best[0]+best[2]/2, cy=best[1]+best[3]/2, inside=L.ax>=best[0]&&L.ax<=best[0]+best[2]&&L.ay>=best[1]&&L.ay<=best[1]+best[3]; if(!inside){ /* a tag that stands apart is ALWAYS joined to its spot */const ex=Math.max(best[0],Math.min(best[0]+best[2],L.ax)), ey=Math.max(best[1],Math.min(best[1]+best[3],L.ay)); g.strokeStyle='#fff'; g.lineWidth=5; g.beginPath(); g.moveTo(L.ax,L.ay); g.lineTo(ex,ey); g.stroke(); g.strokeStyle='#111'; g.lineWidth=2.5; g.beginPath(); g.moveTo(L.ax,L.ay); g.lineTo(ex,ey); g.stroke(); g.fillStyle='#111'; g.beginPath(); g.arc(L.ax,L.ay,5,0,7); g.fill(); g.strokeStyle='#fff'; g.lineWidth=1.5; g.stroke();}
    paint(best);});
  g.restore();
}
function roadEdgeStrips(){ // orange dashes lying on both road edges, as real geometry: figures in front hide them
  const grp=new THREE.Group(), mat=new THREE.MeshBasicMaterial({color:'#ff7a00',side:THREE.DoubleSide,polygonOffset:true,polygonOffsetFactor:-2});
  S.objects.filter(o=>o.kind==='box'&&o.w>6*o.d&&o.h<=3).forEach(o=>{const e=evalObj(o,0), ax=Math.cos(e.az*RAD), ay=-Math.sin(e.az*RAD), nx=-ay, ny=ax, L=e.w/2, D=e.d/2, DASH=0.5, GAP=0.3, WD=0.08;
    [1,-1].forEach(sd=>{ for(let s0=-L; s0<L; s0+=DASH+GAP){const s1=Math.min(L,s0+DASH), mx=e.x+ax*(s0+s1)/2+nx*D*sd, my=e.y+ay*(s0+s1)/2+ny*D*sd;
      const m=new THREE.Mesh(new THREE.PlaneGeometry(s1-s0,WD),mat); m.rotation.x=-Math.PI/2; m.rotation.z=Math.atan2(ay,ax); m.position.set(mx,(e.dz||0)+e.h+0.012,-my); grp.add(m);}});});
  return grp;
}
async function recordPrevizBlob(onTick,annot){
  if(!has3D) return null;
  const EDGES=annot&&typeof THREE!=='undefined'&&scene?roadEdgeStrips():null; if(EDGES) scene.add(EDGES);
  try{ return await recordPrevizBlob0(onTick,annot); } finally { if(EDGES){scene.remove(EDGES); EDGES.traverse(m=>{if(m.geometry) m.geometry.dispose();});} }
}
async function recordPrevizBlob0(onTick,annot){
  if(await MP4ENC.supported(1280,720,24)){ // frame-exact H.264 MP4: every frame encoded once, keyframe every second and at every cut, full index — seeks cleanly everywhere
    if(playing) togglePlay(); recording=true; const cv=renderer.domElement, keep={T:S.T,montage:S.montage}; S.montage=true; renderer.setPixelRatio(1); renderer.setSize(1280,720,false);
    const AC=document.createElement('canvas'); AC.width=1280; AC.height=720; const ag=AC.getContext('2d'), FPS_=24, T=totalT(), N=Math.max(1,Math.round(T*FPS_)), cutF=new Set(S.cams.map(c=>Math.round(c.t0*FPS_)));
    try{ const bytes=await MP4ENC.encode(AC,1280,720,FPS_,N,async i=>{S.T=Math.min(T,i/FPS_); render3D(); ag.drawImage(cv,0,0,1280,720); if(annot) annotFrame(ag,1280,720,S.T); if(i%12===0) await new Promise(r=>setTimeout(r,0));},i=>cutF.has(i),(i,n)=>{if(onTick) onTick(i/FPS_,T);});
      return {blob:new Blob([bytes],{type:'video/mp4'}),ext:'mp4'}; }
    catch(e){ say('Кодировщик H.264 не сработал ('+((e&&e.message)||e)+'), записываю запасным способом.'); }
    finally{ S.montage=keep.montage; S.T=keep.T; sizeView(); update(); recording=false; }
  }
  const cv=renderer.domElement; if(!cv.captureStream||!window.MediaRecorder) return null;
  const types=['video/mp4;codecs=avc1.42E01F','video/mp4','video/webm;codecs=vp9','video/webm;codecs=vp8','video/webm'], mime=types.find(t=>MediaRecorder.isTypeSupported(t)); if(!mime) return null;
  const ext=mime.startsWith('video/mp4')?'mp4':'webm'; if(playing) togglePlay(); recording=true;
  const keep={T:S.T,montage:S.montage}; S.montage=true; renderer.setPixelRatio(1); renderer.setSize(1280,720,false);
  const AC=annot?document.createElement('canvas'):null, ag=AC?AC.getContext('2d'):null; if(AC){AC.width=1280; AC.height=720;}
  const FPS_=24, T=totalT(), N=Math.round(T*FPS_), stream=(AC||cv).captureStream(0), track=stream.getVideoTracks()[0], rec=new MediaRecorder(stream,{mimeType:mime,videoBitsPerSecond:10e6}), chunks=[];
  rec.ondataavailable=e=>{if(e.data&&e.data.size) chunks.push(e.data);}; const done=new Promise(r=>rec.onstop=r); rec.start(500); const t0=performance.now();
  try{ for(let i=0;i<=N;i++){S.T=Math.min(T,i/FPS_); render3D(); if(AC){ag.drawImage(cv,0,0,1280,720); annotFrame(ag,1280,720,S.T);} if(track.requestFrame) track.requestFrame(); if(onTick&&i%12===0) onTick(S.T,T); const w=t0+(i+1)*1000/FPS_-performance.now(); if(w>0) await new Promise(r=>setTimeout(r,w));} }
  finally{ rec.stop(); await done; track.stop(); S.montage=keep.montage; S.T=keep.T; sizeView(); update(); recording=false; }
  return {blob:new Blob(chunks,{type:mime.split(';')[0]}),ext};
}
const blobBytes=async b=>new Uint8Array(await b.arrayBuffer()), textBytes=s=>new TextEncoder().encode(s);
function annotPrompt(){ // prompt for the annotated previz video: characters + world; the staging and actions are written in the video
  const O=S.omni||{}, T=totalT(), A=(typeof META!=='undefined'&&META&&META.assets)||[];
  const chars=A.filter(a=>a.status==='готово'&&a.type==='character'&&assetForClip(a)&&/^@/.test(a.tag)), cuts=S.cams.slice().sort((a,b)=>a.t0-b.t0).map(c=>String(Math.round((c.t0+c.dur)*100)/100)).slice(0,-1);
  const desc=a=>(a.tag===O.char&&O.anchors?O.anchors.trim():(a.prompt||'').split(/\.\s/)[0]).replace(/^(A|An)\s/,'a ').replace(/\.$/,'');
  const named=[...new Set(S.objects.filter(o=>!/^@/.test(o.tag)).map(o=>o.tag))];
  const steps=`STEPS FOR THE AGENT — do them yourself, do not ask me to select files:\n1. Search this project's library by exact name and attach: ${previzTag()} — the video, as the SOURCE VIDEO of a Video-to-Video Edit (Omni Flash)${chars.length?`; ${chars.map(a=>a.tag+' — character').join('; ')}`:''}; ${planTag()} — image, reference (top-down plan). Nothing else.\n2. Before asking for approval, WRITE A REPORT IN THIS CHAT as a list, one line per asset — never skip it:\n   ATTACHED:\n   - <exact asset name> — <role: source video / character> — <number of images>\n   TOTAL REFERENCE IMAGES: <n> of 5\n   MODEL / MODE / LENGTH / RESOLUTION / COST: <…>\n   If an asset is not found or not attached, write NOT FOUND next to its name.\n3. Only after this report, ask me to approve the generation.\n4. After approval, generate with the PROMPT below, word for word.\n\nPROMPT:`;
  return [steps,
    `Video-to-video edit of the attached previz video ${previzTag()}: turn this grey 3D previz into a photorealistic live-action video. Use ${previzTag()} as the source video; attach only it, the characters below and the top-down plan ${planTag()}. The video itself is the complete instruction for the staging. Keep EXACTLY its camera positions, camera moves, lenses, framing and cuts${cuts.length?` (hard cuts at ${cuts.join(', ')} s)`:''}, and the position, facing, pose, movement and timing of every figure, frame by frame. What is on the left of a previz frame stays on the left, what is on the right stays on the right — never mirror, re-stage, swap or move anything.`,
    `The previz has instructions written on it. Read them and follow them, then remove them completely:\n- the dark bar at the top of each shot gives the shot number and what happens in it; "POV: subjective low camera" means a moving point-of-view camera at that height: the frame shows only what is in front of the lens, with a clean lower edge;\n- one white card per figure, joined by a line to a black dot on its head: first line its name (a name with @ is the attached reference of that character${chars.length?`: ${chars.map(a=>a.tag).join(', ')}`:''}), then where it looks ("looks INTO THE LENS" means into the camera) and where it is ("BESIDE the road, not on it" means on the grass next to the road, outside the road edges, never on the road);
- a name written INSIDE a surface names that surface (DIRT ROAD = the road surface); a name ON an orange dashed line names that line (ROAD EDGE = the edge of the road: the road surface is only between the two edges, outside them is grass); other tags name things of the world${named.length?` (${named.join(', ')})`:''};
- every tag that stands apart from what it describes is joined to it by a black line ending in a black dot: the tag describes exactly that spot (a ROAD EDGE tag sits right on its line);\n- a green ring or arrow marks the hand that moves, and its green tag says which hand (LEFT or RIGHT — of the character's own body), on which side of the screen it is and what it does; only that hand moves, exactly there, the other hand stays still; "strokes the LENS" means the palm touches the camera itself — nothing is under the hand;`,
    (()=>{const L=(S.lines||[]).filter(l=>l.text); if(!L.length) return ''; const T0=Math.min(...S.cams.map(c=>c.t0)); return 'Dialogue — spoken audio only:\n'+L.map(l=>{const w=obj(l.who); return `- at ${String(Math.round((l.t-T0)*10)/10)} s ${w?w.tag:'someone'} says${l.how?' '+l.how.trim():' softly'} in Russian ${l.text.trim().replace(/[«»"“”]/g,'')} (spoken audio only, no subtitles, no on-screen text); only ${w?w.tag:'he'} speaks, lips move only while speaking.`;}).join('\n');})(),
    `Geometry and orientation come from the top-down plan ${planTag()} (a map seen from above, north up, one panel per shot with the same timecodes; coordinates (X; Y; Z) in metres from the CENTRE (0; 0; 0) = ${centreTxt()}, the centre of the whole composition and action; X east +, west −, Y = height above the ground, Z north +, south −, the same axes on every panel): where the road runs and where its two edges (roadside, dark lines labelled ROAD EDGE with their Z or X) are, where the camera and every figure stand (their (X; Y; Z) is written in their labels, Y being the height — e.g. the camera height — so the distances follow from the coordinates), which compass direction each body faces (black arrow) and where each one looks (red dashed arrow). The yellow wedge is what the camera sees; its SCREEN LEFT / SCREEN RIGHT labels show on which side of the frame things appear — never mirror. Labels are short and large, in a column beside each map; each one is joined by a line to a black dot on the exact thing it describes: names with their (X; Y; Z), CAMERA with its (X; Y; Z) and compass direction, ROAD EDGE with its Z or X. Match every shot to its panel and to the video; never show the plan.`,
    `The result shows only the real scene: no bars, tags, rings, labels, subtitles, captions, arrows, maps or any written text anywhere in the frame; no grey mannequins, no untextured shapes.`,
    chars.length?`Characters — keep them identical in every shot:\n`+chars.map(a=>`- ${a.tag}: ${desc(a)||'exactly as in the reference'}. Never redesign, slim down or idealize.`).join('\n'):'',
    O.setting?`World: ${O.setting.trim()}`:'', envGlobal(),
    (()=>{const R=S.objects.filter(o=>o.kind==='box'&&o.w>6*o.d&&o.h<=3); return R.length?`The ${R[0].tag} looks exactly as in the previz: a pale dusty two-track road with two dark wheel ruts and a strip of dry grass between them, clearly different from the frosted grass around it. Where the previz shows this road, the result shows this road, in the same place in the frame (in the foreground when the previz has it in the foreground); everything outside the road edges is frosted dry grass.`:'';})(),
    `Audio: only natural sounds of the scene${O.audio?' — '+O.audio.trim().replace(/\.$/,''):''}. Absolutely no music, no musical score, no instruments. No on-screen text.`,
    `Length ${fmtEn(T)} s, 16:9.`].filter(Boolean).join('\n\n');
}
function promptsDoc(base){
  const O=S.omni||(S.omni={}), keepShort=O.short, keepPlan=O.planRef; O.planRef=true;
  O.short=true; const shortEdit=editPrompt(); O.short=false; const longEdit=editPrompt(); const main=omniPrompt().text, frames=framesPrompt();
  O.short=keepShort; O.planRef=keepPlan;
  const refs=((typeof META!=='undefined'&&META&&META.assets)||[]).filter(x=>x.status==='готово'&&x.type!=='location'&&assetForClip(x)&&/^@/.test(x.tag)).map(x=>x.tag).concat([planTag()]);
  return [`${base} — промты`, '',
   'ФАЙЛЫ ДЛЯ FLOW (имя файла = имя ассета в промте, переименовывать не нужно):',
   `- ${previzTag()}.mp4 — видео превиза с подписями для Omni Edit (${previzTag()})`, `- ${planFile()} — план сверху (${planTag()})`, `- ${schemaFile()} — схема: первые кадры шотов (${schemaTag()})`, '',
   'АССЕТЫ В ПРОМТАХ: '+refs.join(', '), '',
   `===== ПРОМТ ДЛЯ АГЕНТА FLOW (видео «${previzTag()}.mp4» + персонажи + план «${planFile()}») =====`, annotPrompt(), '',
   '===== ЗАПАСНОЙ ПУТЬ · ПО ШОТАМ: опорный кадр (ChatGPT / Nano Banana) → OMNI FRAMES =====', frames].join('\n');
}
async function blockFiles(withVideo,onTick){
  const B=fileBase(), F=[]; F.push({name:`${planFile()}`,data:await canvasPng(modelPlan())}); F.push({name:`${fileBase()} план подробный.png`,data:await canvasPng(planSheet())});
  const ls=layoutSheet(); if(ls) F.push({name:schemaFile(),data:await canvasPng(ls)});
  if(withVideo){const va=await recordPrevizBlob(onTick,true); if(va) F.push({name:`${previzTag()}.${va.ext}`,data:await blobBytes(va.blob)});}
  F.push({name:`${B} промты.txt`,data:textBytes(promptsDoc(B))});
  F.push({name:`${B} сцена.json`,data:textBytes(jsonCompact(sceneJSON()))}); F.push({name:`${B} для агента (JSON).txt`,data:textBytes(agentJSONMessage())});
  F.push({name:`ChatGPT 1 — персонажи.txt`,data:textBytes(gptCharsPrompt())}); F.push({name:`ChatGPT 2 — опорные кадры.txt`,data:textBytes(gptFramesPrompt())});
  return F;
}
/* working folder: the local helper «previz-files» (Claude desktop app) writes into a folder on the computer;
   a top-level page may use File System Access; otherwise one ZIP with the same folders */
const HOST='host:previz-files', FSA={h:null,root:null,mcp:null};
(async()=>{try{FSA.mcp=(window.claude&&window.claude.use)?await window.claude.use('mcp'):null;}catch(e){FSA.mcp=null;} if(FSA.mcp){try{const r=await FSA.mcp.callTool(HOST,'get_folder',{},{cache:false}); FSA.root=(r.payload&&r.payload.root)||null;}catch(e){} } syncDirLabel();})();
function hostErr(e){const c=e&&e.code; if(c==='server_not_connected'||c==='not_in_manifest'||c==='capability_disabled'||c==='not_granted') return 'Помощник «Превиз Omni — рабочая папка» не найден: откройте превиз в программе Claude и установите расширение (Настройки → Расширения). Пока экспорт — ZIP-архивом.'; if(c==='cancelled') return 'Запись отменена в окне подтверждения.'; return 'Помощник не ответил: '+((e&&e.message)||c||e);}
function idb(){return new Promise((res,rej)=>{const r=indexedDB.open('previz-omni',1); r.onupgradeneeded=()=>r.result.createObjectStore('kv'); r.onsuccess=()=>res(r.result); r.onerror=()=>rej(r.error);});}
async function idbGet(k){try{const d=await idb(); return await new Promise(r=>{const q=d.transaction('kv').objectStore('kv').get(k); q.onsuccess=()=>r(q.result); q.onerror=()=>r(null);});}catch(e){return null;}}
async function idbSet(k,v){try{const d=await idb(); await new Promise(r=>{const t=d.transaction('kv','readwrite'); t.objectStore('kv').put(v,k); t.oncomplete=r; t.onerror=r;});}catch(e){}}
async function pickDir(){
  if(FSA.mcp){try{say('Выберите рабочую папку в окне Windows…'); const r=await FSA.mcp.callTool(HOST,'pick_folder',{title:'Рабочая папка проекта «Превиз Omni»'}); const p=r.payload||{}; FSA.root=p.root||FSA.root; syncDirLabel(); say(FSA.root?`Рабочая папка: ${FSA.root}`:'Папка не выбрана.'); return;}catch(e){ if(!(e&&/not_connected|not_in_manifest|capability|not_granted/.test(e.code))){say(hostErr(e));return;} }}
  if(window.showDirectoryPicker&&window.top===window){try{FSA.h=await window.showDirectoryPicker({id:'previz-omni',mode:'readwrite'}); await idbSet('workdir',FSA.h); syncDirLabel(); return;}catch(e){if(e&&e.name==='AbortError') return;}}
  say(hostErr({code:'server_not_connected'}));
}
function syncDirLabel(){const s=$('#workDirName'); if(!s) return; s.textContent=FSA.root?`папка: ${FSA.root.split(/[\\/]/).pop()}`:FSA.h?`папка: ${FSA.h.name}`:'папка не выбрана — ZIP'; s.title=FSA.root||'';}
const b64=u8=>{let s=''; for(let i=0;i<u8.length;i+=0x8000) s+=String.fromCharCode.apply(null,u8.subarray(i,i+0x8000)); return btoa(s);};
async function hostWrite(folder,files,onp){
  const LIM=600000, batch=[]; let size=0;
  const flush=async()=>{ if(!batch.length) return; await FSA.mcp.callTool(HOST,'write_files',{files:batch.splice(0)},{cache:false}); size=0; };
  for(const f of files){ const u8=f.data instanceof Uint8Array?f.data:new Uint8Array(f.data), p=`${folder}/${f.name}`; onp&&onp(f.name);
    for(let off=0, first=true; off<u8.length||first; off+=LIM, first=false){ const part=b64(u8.subarray(off,off+LIM));
      if(size+part.length>LIM*1.4) await flush(); batch.push({path:p,base64:part,append:!first}); size+=part.length; if(u8.length>LIM) await flush(); }
  }
  await flush();
}
async function writeFolder(dir,folder,files){const sub=await dir.getDirectoryHandle(folder,{create:true}); for(const f of files){const fh=await sub.getFileHandle(f.name,{create:true}); const w=await fh.createWritable(); await w.write(f.data); await w.close();}}
const blockFolder=cc=>`Блок ${cc.order} ${String(cc.title||'').split(':')[0].replace(/[\\/:*?"<>|]+/g,' ').trim()}`.trim();
async function exportBlocks(ids,withVideo){
  if(playing) togglePlay(); if(isDirty()&&!confirm('В открытом блоке есть несохранённые изменения. Экспортировать как есть (без сохранения в базу)?')) return;
  const start=CUR, zipFiles=[]; let n=0, mode=FSA.mcp&&FSA.root?'host':FSA.h?'fsa':'zip';
  if(mode==='fsa'){try{const p=await FSA.h.requestPermission({mode:'readwrite'}); if(p!=='granted') mode='zip';}catch(e){mode='zip';}}
  for(const id of ids){
    if(id!==CUR){loadClip(id,''); await new Promise(r=>setTimeout(r,700));}
    const cc=CLIPS.find(x=>x.id===id), bf=blockFolder(cc); say(`Экспорт: ${bf}…`);
    const files=await blockFiles(withVideo,(t,T)=>say(`Экспорт: ${bf} · видео ${fmt(t,1)} / ${fmt(T,1)} с`));
    if(mode==='host'){try{await hostWrite(bf,files,nm=>say(`Запись: ${bf} / ${nm}`));}catch(e){say(hostErr(e)); mode='zip';}}
    if(mode==='fsa') await writeFolder(FSA.h,bf,files);
    if(mode==='zip') files.forEach(f=>zipFiles.push({name:`${bf}/${f.name}`,data:f.data}));
    n++;
  }
  if(start&&start!==CUR) loadClip(start,'');
  const nb=`${n} ${n===1?'блок':'блока(ов)'}`;
  if(mode==='host'){say(`Готово: ${nb} в «${FSA.root}», по подпапке на блок. Имена файлов совпадают с ассетами в промтах.`); try{await FSA.mcp.callTool(HOST,'open_folder',{path:ids.length===1?blockFolder(CLIPS.find(x=>x.id===ids[0])):''},{cache:false});}catch(e){} return;}
  if(mode==='fsa'){say(`Готово: ${nb} в папке «${FSA.h.name}».`);return;}
  const title=(document.getElementById('projTitle')||{}).textContent||'Превиз';
  await saveBlob(zipStore(zipFiles),ids.length>1?`${title} — все блоки.zip`:`${blockFolder(CLIPS.find(x=>x.id===ids[0]))}.zip`,`Экспорт сохранён архивом (${nb}); внутри папки по блокам. Чтобы писать сразу в рабочую папку — 📁.`);
}
async function exportOne(files,label){ // one file (plan or annotated video) into the current block folder; without a folder — a plain download
  let mode=FSA.mcp&&FSA.root?'host':FSA.h?'fsa':'dl'; const cc=CLIPS.find(x=>x.id===CUR), bf=blockFolder(cc);
  if(mode==='fsa'){try{const p=await FSA.h.requestPermission({mode:'readwrite'}); if(p!=='granted') mode='dl';}catch(e){mode='dl';}}
  if(mode==='host'){try{await hostWrite(bf,files,nm=>say(`Запись: ${bf} / ${nm}`)); say(`${label} сохранён в «${bf}»: ${files.map(f=>f.name).join(', ')}.`); return;}catch(e){say(hostErr(e)); mode='dl';}}
  if(mode==='fsa'){await writeFolder(FSA.h,bf,files); say(`${label} сохранён в «${FSA.h.name}/${bf}»: ${files.map(f=>f.name).join(', ')}.`); return;}
  for(const f of files) await saveBlob(new Blob([f.data]),f.name,`${label} сохранён: «${f.name}».`);
}
async function exportPlanOnly(){ if(playing) togglePlay(); if(!S.omni.planRef){S.omni.planRef=true; syncOmni(); update(); save();} await exportOne([{name:planFile(),data:await canvasPng(modelPlan())},{name:`${fileBase()} план подробный.png`,data:await canvasPng(planSheet())}],'План'); }
async function exportVideoOnly(){
  if(recording) return; if(!has3D){say('3D-вид не запустился — записать видео не получится.');return;}
  const bs=[$('#recVideo'),$('#recVideo2')].filter(Boolean); bs.forEach(b=>b.disabled=true); let v=null;
  try{ v=await recordPrevizBlob((t,T)=>say(`Видео с подписями: ${fmt(t,1)} / ${fmt(T,1)} с`),true); } finally { bs.forEach(b=>b.disabled=false); }
  if(!v){say('Этот браузер не умеет записывать видео со страницы.');return;}
  await exportOne([{name:`${previzTag()}.${v.ext}`,data:await blobBytes(v.blob)}],'Видео с подписями');
}
$('#exportBlock').onclick=()=>exportBlocks([CUR],$('#exportVideo').checked);
$('#exportAll').onclick=()=>exportBlocks(CLIPS.slice().sort((a,b)=>(+a.order||0)-(+b.order||0)).map(c=>c.id),$('#exportVideo').checked);
$('#workDirBtn').onclick=pickDir;
(async()=>{if(window.top===window){FSA.h=await idbGet('workdir'); syncDirLabel();}})();

/* ---------- centre of the composition: chosen by the user, fixed in space, shown in 3D ---------- */
function syncCentreUI(){const sel=$('#cenObj'); if(!sel) return; const cc=(S.omni&&S.omni.centre)||{}, cur=cc.obj||((centreObj()||{}).id||'');
  sel.innerHTML=S.objects.filter(o=>!(o.kind==='box'&&(o.w>6*o.d||o.h>3))).map(o=>`<option value="${o.id}"${o.id===cur?' selected':''}>${esc(o.tag||o.label||o.id)}</option>`).join('');
  if(document.activeElement!==$('#cenDX')) $('#cenDX').value=+cc.dx||0; if(document.activeElement!==$('#cenDZ')) $('#cenDZ').value=+cc.dz||0;}
['cenObj','cenDX','cenDZ'].forEach(id=>{const el=$('#'+id); if(el) el.addEventListener('change',()=>{S.omni=S.omni||{}; S.omni.centre={obj:$('#cenObj').value,dx:parseFloat($('#cenDX').value)||0,dz:parseFloat($('#cenDZ').value)||0}; update(); save();});});
{const _u9=update; update=function(){_u9(); if(!playing) syncCentreUI();};}
let CEN3D=null;
{const _r3=render3D; render3D=function(){ if(typeof THREE!=='undefined'&&scene){ if(!CEN3D){CEN3D=new THREE.Group(); const m=new THREE.MeshBasicMaterial({color:'#d01818',side:THREE.DoubleSide});
      const ring=new THREE.Mesh(new THREE.RingGeometry(0.28,0.36,32),m); ring.rotation.x=-Math.PI/2; CEN3D.add(ring);
      [0,Math.PI/2].forEach(a=>{const b=new THREE.Mesh(new THREE.PlaneGeometry(1.0,0.06),m); b.rotation.x=-Math.PI/2; b.rotation.z=a; CEN3D.add(b);}); scene.add(CEN3D);}
    const C=sceneCentre(); CEN3D.position.set(C.x,0.02,-C.y); CEN3D.visible=!recording; if(window.__GRID) window.__GRID.visible=!recording; }
  return _r3.apply(this,arguments);};}
syncCentreUI();

/* ---------- scene as data: the exact geometry in one JSON, for the Flow agent to write its own prompt ---------- */
function sceneJSON(){
  const C=sceneCentre(), r1=v=>Math.round(v*100)/100, P=(x,y,h)=>[r1(x-C.x),r1(h||0),r1(y-C.y)], comp=a=>{const d=((Math.round(a)%360)+360)%360; return {deg:d,compass:compassTxt(a).split(' ')[0]};};
  const cams=S.cams.slice().sort((a,b)=>a.t0-b.t0), T0=cams.length?cams[0].t0:0, A=(typeof META!=='undefined'&&META&&META.assets)||[];
  const role=o=>o.kind==='person'||o.kind==='dog'||/^(horse|dog)$/.test(o.kind)?'figure':o.kind==='box'&&o.w>6*o.d&&o.h<=3?'surface (road)':o.kind==='box'&&o.h>3?'backdrop (far)':'prop';
  const roads=S.objects.filter(o=>o.kind==='box'&&o.w>6*o.d&&o.h<=3), onRoad=e=>roads.some(r=>{const az=(r.az||0)*RAD, dx=e.x-r.x, dy=e.y-r.y, u=dx*Math.cos(az)-dy*Math.sin(az), v=dx*Math.sin(az)+dy*Math.cos(az); return Math.abs(u)<=r.w/2&&Math.abs(v)<=r.d/2;});
  const objects=S.objects.map(o=>{const e=evalObj(o,T0), out={tag:o.tag,role:role(o),size_m:{w:r1(o.w),d:r1(o.d),h:r1(o.h)},position_at_start:P(e.x,e.y,0)};
    if(role(o)==='surface (road)'){const ax=Math.cos(e.az*RAD), ay=-Math.sin(e.az*RAD), b=((Math.atan2(ax,ay)/RAD)%180+180)%180, nx=-ay, ny=ax, D=e.d/2;
      out.runs=`${compassTxt(b+180).split(' ')[0]}–${compassTxt(b).split(' ')[0]}`; out.width_m=r1(e.d); out.edges=[1,-1].map(sd=>({side:compassTxt(Math.atan2(nx*sd,ny*sd)/RAD).split(' ')[0],line:Math.abs(ax)>0.97?{Z:r1(e.y+ny*D*sd-C.y)}:Math.abs(ay)>0.97?{X:r1(e.x+nx*D*sd-C.x)}:{from:P(e.x-ax*e.w/2+nx*D*sd,e.y-ay*e.w/2+ny*D*sd),to:P(e.x+ax*e.w/2+nx*D*sd,e.y+ay*e.w/2+ny*D*sd)}}));
      out.look='pale dusty two-track road, two dark wheel ruts, a strip of dry grass between them; outside its edges: frosted dry grass'; }
    else if(role(o)==='figure'){out.faces_at_start=comp(e.az); out.on_road_at_start=onRoad(e);
      if(o.keys&&o.keys.length>1) out.path=o.keys.map(k=>({t:r1(k.t-T0),pos:P(k.x,k.y,0),faces:comp(k.az).compass}));}
    return out;});
  const shots=cams.map((c,i)=>{const t=c.t0+Math.min(0.05,c.dur/4), cs=camState(c,t), r=analyze(c,t), po=c.move==='pov'?obj(c.pov):null, fl=frameList(r);
    const sh={shot:i+1,start_s:r1(c.t0-T0),end_s:r1(c.t0-T0+c.dur),camera:{position:P(cs.x,cs.y,cs.z),looks:comp(cs.yaw),tilt_deg:Math.round(cs.pitch),lens_mm:c.f,move:MOVES[c.move].name},
      in_frame_left_to_right:fl.filter(f=>!(po&&f.i.o.id===po.id)).map(f=>{const o=f.i.o, e=evalObj(o,t), rel=((Math.atan2(cs.x-e.x,cs.y-e.y)/RAD-e.az)%360+540)%360-180, x={tag:o.tag,screen:f.pos,depth:f.depth};
        if(o.kind==='person'||o.kind==='dog'||/^(horse|dog)$/.test(o.kind)){x.faces=Math.abs(rel)<=45?'the camera':Math.abs(rel)>=135?'away from the camera':`its ${rel>0?'right':'left'} side to the camera`; x.on_road=onRoad(e);} return x;}),
      road_in_frame:(()=>{let g0=geoTxt(c).trim().replace(/^Geography:\s*/,''); fl.forEach(f=>{const o=f.i.o; if((o.kind==='person'||o.kind==='dog'||/^(horse|dog)$/.test(o.kind))&&onRoad(evalObj(o,t))) g0=g0.split(`${o.tag} is beside it`).join(`${o.tag} is on it`);}); return g0||'the road is not in the frame';})(), action:povNeutral(String(c.act||'').trim(),po)};
    if(po) sh.pov='subjective camera = the eyes of a figure that is NOT in the frame; never name or show that figure in this shot';
    const acts=[]; S.objects.filter(o=>o.kind==='person'&&!(po&&po.id===o.id)).forEach(o=>(o.acts||[]).filter(x=>x.t0<c.t0+c.dur&&(x.hold||x.t0+x.dur>c.t0)).forEach(x=>{const tg=obj(x.target), into=po&&(x.target===po.id||x.target==='cam');
      if(x.type==='look') acts.push({who:o.tag,does:'looks',at:into?'INTO THE LENS':(tg?tg.tag:'camera')});
      if(x.type==='pet'||x.type==='reach'){const hs=handSide(o,x,c); acts.push({who:o.tag,does:into?'strokes the lens':(x.type==='pet'?'pets ':'reaches to ')+(tg?tg.tag:''),hand:hs.hand.toUpperCase(),hand_on_screen:hs.scr});}}));
    if(acts.length) sh.acts=acts;
    const L=(S.lines||[]).filter(l=>l.text&&l.t>=c.t0-1e-3&&l.t<c.t0+c.dur).map(l=>({at_s:r1(l.t-T0),who:(obj(l.who)||{}).tag,says_in_russian:l.text.trim(),as:'spoken audio only, never subtitles'}));
    if(L.length) sh.dialogue=L; return sh;});
  return {block:fileBase(),length_s:r1(totalT()),fps:24,aspect:'16:9',
    coordinates:{unit:'metre',origin:`CENTRE (0;0;0) = ${centreTxt()} — fixed, never moves`,X:'east +, west −',Y:'height above the ground',Z:'north +, south −',format:'[X, Y, Z]'},
    files:{source_video:previzTag(),top_down_plan:planTag(),characters:A.filter(a=>a.status==='готово'&&a.type==='character'&&assetForClip(a)).map(a=>a.tag)},
    objects,shots,
    world:[(S.omni||{}).setting||'',envGlobal()].filter(Boolean).join(' '),
    must_keep:['camera positions, moves, lenses, framing and cuts of the source video','left/right of every frame exactly as in the source video — never mirror','where the road is in every frame, as given in road_in_frame','season, weather, light and colour palette of the world text','no subtitles, captions, labels or any text in the result','no music']};
}
function jsonCompact(J){ // readable, but short: small objects and number lists on one line
  return JSON.stringify(J,null,1).replace(/\[\s*([-\d.,\s]+?)\s*\]/g,(m,a)=>'['+a.replace(/\s+/g,' ').trim()+']').replace(/\{\s*("[^{}\[\]]{0,140}?)\s*\}/g,(m,a)=>'{'+a.replace(/\n\s*/g,' ')+'}');
}
function agentJSONMessage(){
  const J=sceneJSON();
  return [`I give you the exact geometry of my scene as data (JSON below). Do these steps yourself:`,
    `1. Search this project's library by exact name and attach: ${J.files.source_video} — the video, as the SOURCE VIDEO of a Video-to-Video Edit (Omni Flash)${J.files.characters.length?'; '+J.files.characters.map(t=>t+' — character').join('; '):''}; ${J.files.top_down_plan} — image, reference (top-down plan). Nothing else.`,
    `2. Write a report in this chat: ATTACHED: one line per asset with its role and number of images; TOTAL REFERENCE IMAGES: n of 5.`,
    `3. Using ONLY the JSON, write the best prompt for Omni Flash 1.1 that makes the result keep exactly this geometry. For every shot, translate the coordinates and facts into what the camera sees: what is on screen left / centre / right, what is in the foreground and background, where the road is in the frame, which way each figure faces, which hand moves. Follow must_keep. In a shot with "pov", never name or describe the figure whose eyes the camera is. Dialogue is spoken audio only.`,
    `4. Show me the prompt in full and wait for my approval. Do not generate before I approve.`,
    ``,`SCENE JSON:`,jsonCompact(J)].join('\n');
}

/* ---------- copy / export ---------- */
function copyText(text,btn,area){
  const ok=()=>{const o=btn.textContent;btn.textContent='Скопировано';setTimeout(()=>btn.textContent=o,1400);};
  const fallback=()=>{if(area){area.focus();area.select();} const o=btn.textContent;btn.textContent='Выделено, нажмите Ctrl+C';setTimeout(()=>btn.textContent=o,2200);};
  try{navigator.clipboard.writeText(text).then(ok,fallback);}catch(e){fallback();}
}
$('#copyPrompt').onclick=e=>copyText($('#prompt').value,e.target,$('#prompt'));
$('#copyMap').onclick=e=>copyText($('#mapText').textContent,e.target,null);
$('#copyJson').onclick=e=>copyText($('#json').value,e.target,$('#json'));
$('#loadJson').onclick=()=>{
  try{const d=JSON.parse($('#json').value); if(!Array.isArray(d.objects)||!Array.isArray(d.cams)||!d.sun) throw 0;
    S=normalize(d); if(!camBy(S.active)) S.active=(S.cams[0]||{}).id; clearMeshes(); refreshAll(); fitAll(); $('#jsonMsg').textContent='Сцена загружена.';}
  catch(e){$('#jsonMsg').textContent='Не получилось прочитать JSON: нужны поля sun, objects и cams.';}
};
let snapURL='';
$('#snap').onclick=()=>{
  if(!has3D) return;
  renderer.setPixelRatio(1); renderer.setSize(1920,1080,false);
  render3D(); snapURL=renderer.domElement.toDataURL('image/png');
  sizeView(); render3D();
  $('#snapImg').src=snapURL; $('#modal').hidden=false;
};
$('#closeModal').onclick=()=>{$('#modal').hidden=true;};
$('#modal').addEventListener('click',e=>{if(e.target.id==='modal')$('#modal').hidden=true;});
function dataURLtoBlob(u){const b=atob(u.split(',')[1]),a=new Uint8Array(b.length);for(let i=0;i<b.length;i++)a[i]=b.charCodeAt(i);return new Blob([a],{type:'image/png'});}
$('#copyImg').onclick=e=>{const btn=e.target;
  try{navigator.clipboard.write([new ClipboardItem({'image/png':dataURLtoBlob(snapURL)})]).then(()=>{btn.textContent='Скопировано';setTimeout(()=>btn.textContent='Копировать картинку',1400);},()=>{btn.textContent='Браузер не дал скопировать';});}
  catch(err){btn.textContent='Браузер не дал скопировать';}};

/* ---------- loop ---------- */
function syncPanels(){
  const c=activeCam();
  if(c) camctl.querySelectorAll('[data-k]').forEach(el=>{if(el===document.activeElement||el.type==='checkbox'||el.tagName==='SELECT')return;const v=camBase(c,S.T)[el.dataset.k];if(typeof v==='number')el.value=+v.toFixed(2);});
  const t=selected();
  if(t&&S.sel.type==='obj'){const e=evalObj(t,S.T);insp.querySelectorAll('[data-k]').forEach(el=>{if(el===document.activeElement||el.type==='color')return;const v=e[el.dataset.k];if(typeof v==='number')el.value=+v.toFixed(2);});}
}
let raf=0;
function update(){
  if(raf) return;
  raf=requestAnimationFrame(()=>{raf=0;
    drawTop(); drawLanes(); render3D(); updateReadout();
    if(!playing){updateShots(); $('#mapText').textContent=mapText(); if(document.activeElement!==$('#json')) $('#json').value=JSON.stringify(S,null,1);}
  });
}
function refreshAll(){buildLineSelects();syncSun();syncOmni();buildLines();buildCamCtl();buildInspector();update();save();}
new ResizeObserver(()=>{sizeView();resizeTop();update();}).observe(document.querySelector('.work'));
refreshAll();
requestAnimationFrame(()=>{resizeTop();sizeView();fitAll();update();});
// GenStudio: доступ к сцене для «Снять шот», позы → слова, рендера карт управления (host.js, shots.js)
window.__PV={get S(){return S;}, set S(v){S=v;}, get CLIPS(){return CLIPS;}, get CUR(){return CUR;}, get META(){return META;},
  get renderer(){return renderer;}, get scene(){return scene;}, get tcam(){return tcam;}, get has3D(){return has3D;}, get T(){return S.T;},
  camState, camBy, activeCam, sceneAt, evalObj, obj, rigPose, rigMotion, rigActs, rigToWorld, eyePoint, poseWords, vfov, hfov,
  lensOf, lensTxt, setupCam, syncMeshes, sizeView, render3D, update, refreshAll, loadClip, omniPrompt, envGlobal, MOVES,
  setT, ASPECT, save, say, dir, aimPoint, rigToLocal, selected, buildInspector, refreshAll, get meshCache(){return meshCache;}};
})();
