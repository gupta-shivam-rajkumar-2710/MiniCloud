/* Client-side 3D infrastructure map. No network requests or credentials. */
(() => {
  'use strict';
  const root=document.querySelector('[data-topology]');
  if(!root)return;
  const canvas=root.querySelector('canvas'), ctx=canvas.getContext('2d');
  const list=root.querySelector('.node-select'), info=root.querySelector('.node-info'), open=root.querySelector('.node-open'), motion=root.querySelector('.motion-toggle'), reset=root.querySelector('.view-reset');
  const prefersReduced=matchMedia('(prefers-reduced-motion: reduce)');
  let nodes=[],selected='',yaw=.16,pitch=-.18,spin=!prefersReduced.matches,visible=true,frame=0,last=0,time=0,drag=null,hit=[],w=0,h=0;
  let callback=()=>{};
  const TAU=Math.PI*2, clamp=(n,a,b)=>Math.max(a,Math.min(b,n));
  const mix=(a,b,t)=>a.map((v,i)=>v+(b[i]-v)*t);
  function colors(){
    const light=document.documentElement.dataset.theme==='light';
    return light?{grid:'#9db7c433',ring:'#168c9566',core:'#087c8d',text:'#163b52',muted:'#557889',running:'#087d72',unknown:'#527eaa',idle:'#a46c15',bg:'#e8f4fa',glow:'#16a4ad'}:{grid:'#5d91b125',ring:'#4fd9ff48',core:'#6cecff',text:'#d9f4ff',muted:'#87a3b9',running:'#64f3d2',unknown:'#8cadff',idle:'#ffcd7a',bg:'#08151f',glow:'#2bd8ff'};
  }
  function project(p){
    const [x,y,z]=p,cy=Math.cos(yaw),sy=Math.sin(yaw),cx=Math.cos(pitch),sx=Math.sin(pitch);
    const X=x*cy-z*sy,Z=x*sy+z*cy,Y=y*cx-Z*sx,D=y*sx+Z*cx;
    const distance=700, perspective=distance/(distance-D),scale=Math.min(w/570,h/310);
    return {x:w*.5+X*scale*perspective,y:h*.49+Y*scale*perspective,z:D,k:scale*perspective};
  }
  function line(points,color,width=1,dash=[]){
    if(!points.length)return;ctx.beginPath();points.forEach((p,i)=>{const a=project(p);if(i)ctx.lineTo(a.x,a.y);else ctx.moveTo(a.x,a.y);});ctx.strokeStyle=color;ctx.lineWidth=width;ctx.setLineDash(dash);ctx.stroke();ctx.setLineDash([]);
  }
  function ring(radius,y,rx=1,rz=1,offset=0){return Array.from({length:81},(_,i)=>{const a=i/80*TAU+offset;return [Math.cos(a)*radius*rx,y,Math.sin(a)*radius*rz]});}
  function orb(p,r,color,glow=0){const a=project(p);ctx.beginPath();ctx.arc(a.x,a.y,r*a.k,0,TAU);ctx.fillStyle=color;ctx.shadowColor=color;ctx.shadowBlur=glow;ctx.fill();ctx.shadowBlur=0;}
  function cube(p,color,isSelected){
    const side=25,vertices=[];
    for(const x of [-1,1])for(const y of [-1,1])for(const z of [-1,1])vertices.push([p[0]+x*side,p[1]+y*side,p[2]+z*side]);
    const faces=[[0,1,3,2],[4,6,7,5],[0,4,5,1],[2,3,7,6],[0,2,6,4],[1,5,7,3]];
    const polys=faces.map(f=>({f,depth:f.reduce((a,i)=>a+project(vertices[i]).z,0)/4})).sort((a,b)=>a.depth-b.depth);
    for(const {f} of polys){ctx.beginPath();f.forEach((i,j)=>{const a=project(vertices[i]);j?ctx.lineTo(a.x,a.y):ctx.moveTo(a.x,a.y);});ctx.closePath();ctx.fillStyle=color+(isSelected?'38':'19');ctx.fill();ctx.strokeStyle=color+(isSelected?'ff':'a0');ctx.lineWidth=isSelected?1.6:1;ctx.stroke();}
    orb(p,4,color,9);
  }
  function draw(){
    if(!ctx||!w||!h)return;
    const c=colors();ctx.clearRect(0,0,w,h);hit=[];
    const gridY=91;
    for(let x=-300;x<=300;x+=30)line([[x,gridY,-260],[x,gridY,260]],c.grid);
    for(let z=-260;z<=260;z+=30)line([[-300,gridY,z],[300,gridY,z]],c.grid);
    // Orbits form a spatial reference, not a representation of network traffic.
    line(ring(196,18,1,1),c.ring,1,[3,5]);line(ring(232,18,1,1),c.grid,1);line(ring(66,4),c.ring,1);
    const positions=nodes.slice(0,12).map((n,i)=>{const a=(i/Math.min(nodes.length,12))*TAU+.12;return {n,p:[Math.cos(a)*198,Math.sin(i*2.1)*16,Math.sin(a)*198]};});
    for(const [index,{n,p}] of positions.entries()){
      const color=c[n.state]||c.unknown;line([[0,0,0],p],color+'58',n.id===selected?1.7:1,[4,5]);
      if(n.state==='running'||n.id===selected){const t=(time*.00035+(index*.23))%1;orb(mix([0,0,0],p,t),2.5,color,9);}
      line([p,[p[0],gridY,p[2]]],c.grid,1,[2,5]);
    }
    // A real perspective-projected mesh sphere with meridians and parallels.
    const R=56;for(let lat=-60;lat<=60;lat+=30){const t=lat*Math.PI/180;line(ring(R*Math.cos(t),R*Math.sin(t)),c.core+'5a');}
    for(let lon=0;lon<180;lon+=30){const a=lon*Math.PI/180;const points=Array.from({length:65},(_,i)=>{const t=i/64*TAU;return [R*Math.cos(t)*Math.cos(a),R*Math.sin(t),R*Math.cos(t)*Math.sin(a)];});line(points,c.core+'70',1);}
    orb([0,0,0],5,c.core,15);
    // Draw the selected service's geometric block and readable screen-space label.
    const sorted=positions.sort((a,b)=>project(a.p).z-project(b.p).z);
    for(const {n,p} of sorted){
      const a=project(p),color=c[n.state]||c.unknown,isSelected=n.id===selected;cube(p,color,isSelected);
      const name=n.name.length>20?n.name.slice(0,18)+'…':n.name;
      ctx.font=(isSelected?'600 ':'500 ')+'11px system-ui,sans-serif';
      const width=ctx.measureText(name).width+20,x=clamp(a.x-width/2,4,Math.max(4,w-width-4)),y=clamp(a.y+36*a.k,4,h-25);
      ctx.fillStyle=c.bg;ctx.strokeStyle=isSelected?color:color+'66';ctx.lineWidth=1;ctx.beginPath();ctx.roundRect(x,y,width,21,5);ctx.fill();ctx.stroke();ctx.fillStyle=c.text;ctx.textAlign='center';ctx.textBaseline='middle';ctx.fillText(name,x+width/2,y+10.5);
      hit.push({id:n.id,x:a.x,y:a.y,r:Math.max(20,32*a.k),label:{x,y,width}});
    }
    const core=project([0,-76,0]);ctx.font='600 10px ui-monospace,monospace';ctx.textAlign='center';ctx.fillStyle=c.core;ctx.fillText('MINICLOUD',core.x,core.y);
  }
  function resize(){const {width,height}=canvas.getBoundingClientRect();if(width<1||height<1)return;const dpr=Math.min(window.devicePixelRatio||1,1.75);w=width;h=height;canvas.width=Math.round(width*dpr);canvas.height=Math.round(height*dpr);ctx.setTransform(dpr,0,0,dpr,0,0);draw();}
  function tick(t){frame=0;if(!ctx||document.hidden||!visible||!spin){last=0;return;}if(last&&t-last<30){frame=requestAnimationFrame(tick);return;}const dt=last?Math.min(t-last,70):0;last=t;if(!drag){yaw+=dt*.00019;time+=dt;}draw();frame=requestAnimationFrame(tick);}
  function updateAnimation(){if(frame)cancelAnimationFrame(frame);frame=0;last=0;if(spin&&visible&&!document.hidden&&ctx)frame=requestAnimationFrame(tick);else draw();}
  function setSpin(on){spin=on;motion.dataset.paused=String(!on);motion.textContent=on?'Ⅱ Pause':'▶ Animate';motion.setAttribute('aria-pressed',String(on));updateAnimation();}
  function choose(id){if(!nodes.some(n=>n.id===id))return;selected=id;list.value=id;const n=nodes.find(n=>n.id===id);info.textContent=n.label;info.dataset.state=n.state;open.disabled=false;draw();}
  function setNodes(data,onOpen){
    nodes=data.map(n=>({...n,id:String(n.id)}));callback=onOpen;const old=selected;list.replaceChildren();
    for(const n of nodes){const option=document.createElement('option');option.value=n.id;option.textContent=n.name;list.append(option);}
    if(!nodes.length){const option=document.createElement('option');option.textContent='No projects yet';option.value='';list.append(option);selected='';info.textContent='No nodes';open.disabled=true;list.disabled=true;}else{list.disabled=false;choose(nodes.some(n=>n.id===old)?old:nodes[0].id);}
    root.querySelector('.node-count').textContent=nodes.length+' '+(nodes.length===1?'node':'nodes');root.querySelector('.map-limit').hidden=nodes.length<=12;draw();
  }
  list.addEventListener('change',()=>choose(list.value));
  open.addEventListener('click',()=>{if(selected)callback(selected);});
  motion.addEventListener('click',()=>setSpin(!spin));reset.addEventListener('click',()=>{yaw=.16;pitch=-.18;draw();});
  if(ctx){
    new ResizeObserver(resize).observe(canvas);
    new IntersectionObserver(entries=>{visible=entries[0].isIntersecting;updateAnimation();},{threshold:.01}).observe(root);
    document.addEventListener('visibilitychange',updateAnimation);
    canvas.addEventListener('pointerdown',e=>{if(e.button!==0)return;drag={x:e.clientX,y:e.clientY,moved:false};canvas.setPointerCapture(e.pointerId);canvas.classList.add('dragging');});
    canvas.addEventListener('pointermove',e=>{if(!drag)return;const dx=e.clientX-drag.x,dy=e.clientY-drag.y;if(Math.abs(dx)+Math.abs(dy)>3)drag.moved=true;if(drag.moved){yaw+=dx*.008;pitch=clamp(pitch+dy*.006,-.95,.65);drag.x=e.clientX;drag.y=e.clientY;draw();}});
    canvas.addEventListener('pointerup',e=>{if(!drag)return;const d=drag;drag=null;canvas.classList.remove('dragging');if(d.moved)return;const r=canvas.getBoundingClientRect(),x=e.clientX-r.left,y=e.clientY-r.top;const target=[...hit].reverse().find(o=>Math.hypot(x-o.x,y-o.y)<o.r||(x>=o.label.x&&x<=o.label.x+o.label.width&&y>=o.label.y&&y<=o.label.y+21));if(target)choose(target.id);});
    canvas.addEventListener('pointercancel',()=>{drag=null;canvas.classList.remove('dragging');});
    canvas.addEventListener('keydown',e=>{if(!['ArrowLeft','ArrowRight','ArrowUp','ArrowDown'].includes(e.key))return;e.preventDefault();if(e.key==='ArrowLeft')yaw-=.18;if(e.key==='ArrowRight')yaw+=.18;if(e.key==='ArrowUp')pitch=clamp(pitch-.12,-.95,.65);if(e.key==='ArrowDown')pitch=clamp(pitch+.12,-.95,.65);draw();});
    prefersReduced.addEventListener('change',e=>setSpin(!e.matches));new MutationObserver(draw).observe(document.documentElement,{attributes:true,attributeFilter:['data-theme']});
  }else{canvas.hidden=true;root.querySelector('.map-fallback').hidden=false;motion.disabled=true;reset.disabled=true;}
  setSpin(spin);window.MiniTopology={setNodes,clear:()=>setNodes([],()=>{})};
})();
