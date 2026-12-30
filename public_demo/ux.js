/* Shared public-console interactions. No credentials or data persisted. */
(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const node = (tag,cls,text) => { const e=document.createElement(tag); if(cls)e.className=cls;if(text!==undefined)e.textContent=text;return e; };
  const isLive=document.body.classList.contains('live-console');
  let theme='dark';
  try{theme=localStorage.getItem('minicloud-theme')==='light'?'light':'dark';}catch{}
  function setTheme(next){theme=next;document.documentElement.dataset.theme=next;const b=$('theme-toggle');if(b){b.textContent=next==='dark'?'☀':'◐';b.setAttribute('aria-label',next==='dark'?'Switch to light theme':'Switch to dark theme');b.title=b.getAttribute('aria-label');}try{localStorage.setItem('minicloud-theme',next);}catch{}}
  function toggleTheme(){setTheme(theme==='dark'?'light':'dark');}
  setTheme(theme);
  $('theme-toggle')?.addEventListener('click',toggleTheme);
  // Palette actions invoke existing controls; never trigger a deployment mutation.
  const dialog=$('command-dialog'), search=$('command-input'), results=$('command-results');
  let active=0, visible=[];
  const commands=()=>[
    {name:isLive?'Projects':'Overview',key:'O',action:()=>$(isLive?'home':'nav-overview')?.click(),available:()=>!isLive||!$('workspace-view').hidden||!$('service-view').hidden},
    {name:isLive?'New service':'New project',key:'N',action:()=>$(isLive?'new-service':'new-project')?.click(),available:()=>!$(isLive?'new-service':'new-project')?.hidden},
    {name:isLive?'Open demo':'Real deployments',key:'↗',action:()=>location.assign(isLive?'/':'/live/'),available:()=>true},
    {name:'Switch theme',key:'T',action:toggleTheme,available:()=>true},
    {name:'Refresh current view',key:'R',action:()=>{const id=isLive?(!$('service-view').hidden?'refresh-service':'refresh-project'):'refresh';$(id)?.click();},available:()=>isLive?!$('connect-view').hidden?false:true:!$('overview-view').hidden},
    {name:'GitHub source',key:'↗',action:()=>window.open('https://github.com/gupta-shivam-rajkumar-2710/MiniCloud','_blank','noopener,noreferrer'),available:()=>true}
  ];
  function activate(pos){const action=visible[pos];if(!action)return;dialog.close();action.action();}
  function drawCommands(){const q=search.value.trim().toLowerCase();visible=commands().filter(c=>c.available()&&c.name.toLowerCase().includes(q));active=Math.min(active,Math.max(0,visible.length-1));results.replaceChildren();if(!visible.length){results.append(node('p','palette-empty','No matching actions.'));return;}visible.forEach((c,i)=>{const b=node('button','command-item'+(i===active?' current':''));b.type='button';b.append(node('span','',c.name));b.onpointermove=()=>{active=i;highlight();};b.onclick=()=>activate(i);results.append(b);});}
  function highlight(){Array.from(results.children).forEach((b,i)=>b.classList.toggle('current',i===active));}
  function openPalette(){if(!dialog||dialog.open||document.querySelector('dialog[open]'))return;search.value='';active=0;drawCommands();dialog.showModal();search.focus();}
  $('command-open')?.addEventListener('click',openPalette);
  $('command-close')?.addEventListener('click',()=>dialog.close());
  search?.addEventListener('input',()=>{active=0;drawCommands();});
  search?.addEventListener('keydown',e=>{if(e.key==='ArrowDown'||e.key==='ArrowUp'){e.preventDefault();if(visible.length)active=(active+(e.key==='ArrowDown'?1:-1)+visible.length)%visible.length;highlight();}else if(e.key==='Enter'){e.preventDefault();activate(active);}});
  document.addEventListener('keydown',e=>{if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==='k'){e.preventDefault();openPalette();}});
  // Show the selected release's known status; don't infer progress for unknown provider states.
  function pipeline(root,state,kind='demo'){
    if(!root)return;const s=String(state||'').toUpperCase();
    const labels=kind==='demo'?['Queued','Build','Health check','Active']:['Queued','Build','Deploy','Ready'];
    const map={QUEUED:0,WAITING:0,INITIALIZING:0,BUILDING:1,STARTING:2,DEPLOYING:2,SUCCEEDED:3,SUCCESS:3};
    const step=map[s],fail=['FAILED','CRASHED','ERROR'].includes(s);
    root.dataset.state=fail?'failed':step===3?'ready':step!==undefined?'pending':'idle';
    const badge=root.querySelector('.pipeline-state');badge.textContent=s?({SUCCEEDED:'READY',SUCCESS:'READY'}[s]||s):'NO RELEASE';
    const track=root.querySelector('.pipeline-track');track.replaceChildren();
    labels.forEach((label,i)=>{const stage=node('div','pipeline-step');let cls='idle';
      if(step!==undefined)cls=i<step||step===3?'done':i===step?'current':'idle';
      else if(fail&&kind==='demo')cls=i<2?'done':i===2?'failed':'idle';
      stage.classList.add(cls);
      stage.append(node('span','pipeline-orb',cls==='done'?'✓':cls==='failed'?'×':String(i+1)),node('span','pipeline-label',label));
      track.append(stage);
    });
  }
  // Client-only log search/copy, without persistence or network calls.
  let rawLog='';
  function renderLog(){const pre=$('logs');if(!pre)return;const q=$('log-search')?.value.trim().toLowerCase()||'';const text=q?rawLog.split('\n').filter(l=>l.toLowerCase().includes(q)).join('\n'):rawLog;if(pre.textContent!==text)pre.textContent=text||'No matching log lines.';}
  function setLogs(text){rawLog=String(text??'');renderLog();}
  $('log-search')?.addEventListener('input',renderLog);
  $('log-copy')?.addEventListener('click',async()=>{const b=$('log-copy');try{await navigator.clipboard.writeText($('logs').textContent);b.textContent='Copied';}catch{b.textContent='Copy failed';}setTimeout(()=>{b.textContent='Copy';},1200);});
  function resetLogs(){rawLog='';if($('log-search'))$('log-search').value='';}
  window.MiniUX={pipeline,setLogs,resetLogs};
})();
