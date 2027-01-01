'use strict';
const $=id=>document.getElementById(id);
const el=(tag,cls,text)=>{const n=document.createElement(tag);if(cls)n.className=cls;if(text!==undefined)n.textContent=text;return n;};
const show=(id,on)=>{$(id).hidden=!on;};
let token='',workspace=null,service=null,detail=null,selected=null,mode='logs',generation=0,busy=false;
const pending=new Set(['QUEUED','INITIALIZING','BUILDING','DEPLOYING','WAITING']);
function notice(message,error=false){$('alert').textContent=message;$('alert').className='notice'+(error?' error':'');show('alert',true);}
function clearNotice(){show('alert',false);}
function status(s){return el('span','badge '+String(s).toLowerCase(),s||'UNKNOWN');}
function date(value){return value?new Date(value).toLocaleString():'—';}
function view(target){for(const id of ['connect-view','workspace-view','service-view'])show(id,id===target);show('new-service',target==='workspace-view');}
async function api(operation,fields={}){
  const t=token,gen=generation;
  if(!t)throw Error('Connect your own Railway project first.');
  const response=await fetch('/live-api',{method:'POST',headers:{'Content-Type':'application/json','X-MiniCloud-Project-Token':t},cache:'no-store',credentials:'omit',body:JSON.stringify({operation,...fields})});
  const result=await response.json().catch(()=>({error:'Gateway response unavailable.'}));
  if(gen!==generation||t!==token)throw Error('Connection changed.');
  if(!response.ok)throw Error(result.error||'Railway request failed.');
  return result.data;
}
async function run(fn,button){
  if(busy)return;
  const gen=generation;busy=true;if(button)button.disabled=true;
  try{clearNotice();await fn();}catch(e){if(gen===generation)notice(e.message,true);}finally{busy=false;if(button)button.disabled=false;}
}
function disconnect(){ReleaseInsights.clear();
  generation++;token='';MiniTopology.clear();workspace=null;service=null;detail=null;selected=null;
  $('project-token').value='';$('services').replaceChildren();$('releases').replaceChildren();MiniUX.resetLogs();MiniUX.setLogs('');$('service-search').value='';$('project-title').textContent='';$('project-meta').textContent='';$('service-title').textContent='';$('service-meta').textContent='';$('domain-title').textContent='';$('domain-meta').textContent='';$('open-domain').removeAttribute('href');$('railway-project').removeAttribute('href');
  for(const id of ['create-dialog','domain-dialog'])if($(id).open)$(id).close();
  show('disconnect',false);$('breadcrumb').textContent='Connect project';$('connection').replaceChildren(el('span','dot'),' Not connected');view('connect-view');clearNotice();
}
function renderWorkspace(){
  $('breadcrumb').textContent=workspace.project.name;$('project-title').textContent=workspace.project.name;$('project-meta').textContent='Environment: '+workspace.environment.name;
  $('railway-project').href='https://railway.com/project/'+encodeURIComponent(workspace.project.id);
  $('connection').replaceChildren(el('span','dot'),' Connected to Railway');show('disconnect',true);
  const root=$('services');root.replaceChildren();const q=$('service-search').value.trim().toLowerCase();const filtered=workspace.services.filter(s=>s.name.toLowerCase().includes(q));if(workspace.services.length&&!filtered.length)root.append(el('div','empty','No matching services.'));
  if(!workspace.services.length){const empty=el('div','empty');empty.append(el('h3','','No services yet'),el('p','','Deploy a GitHub repository.'));const b=el('button','button primary','＋ Deploy GitHub repository');b.onclick=()=>openCreate();empty.append(b);root.append(empty);}
  for(const s of filtered){const card=el('article','project service-card'),top=el('div','project-top'),label=el('div');label.append(el('h3','',s.name),el('small','','Service'));top.append(el('div','project-icon','▱'),label);const foot=el('div','project-footer');foot.append(el('small','',''));const b=el('button','button secondary','Manage →');b.onclick=()=>run(()=>openService(s),b);foot.append(b);card.append(top,foot);root.append(card);}
  view('workspace-view');MiniTopology.setNodes(workspace.services.map(s=>({id:s.id,name:s.name,state:'unknown',label:'Service · inspect for status'})),id=>{const s=workspace?.services.find(s=>s.id===id);if(s)run(()=>openService(s));});
}
async function loadWorkspace(){workspace=await api('connect');service=null;detail=null;selected=null;renderWorkspace();}
function openCreate(){$('create-form').reset();$('create-dialog').showModal();}
function normalizeRepo(raw){let s=raw.trim().replace(/^https:\/\/github\.com\//i,'').replace(/\/$/,'').replace(/\.git$/,'');if(!/^[A-Za-z0-9][A-Za-z0-9_-]{0,99}\/[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$/.test(s))throw Error('Enter a GitHub owner/repository or HTTPS repository URL.');return s;}
function renderDetail(){
  const {instance,deployments,domains}=detail;$('breadcrumb').textContent=service.name;$('service-title').textContent=service.name;$('service-meta').textContent='Latest release: '+(instance.latestDeployment?.status||'No deployment yet');
  const domain=domains.find(d=>/^[a-z0-9-]+(?:\.[a-z0-9-]+)+$/i.test(d.domain||''));
  if(domain){$('domain-title').textContent=domain.domain;$('domain-meta').textContent=domain.targetPort?'Target port: '+domain.targetPort:'Railway-managed port';$('open-domain').href='https://'+domain.domain;}else{$('domain-title').textContent='No domain yet';$('domain-meta').textContent='No public URL configured.';$('open-domain').removeAttribute('href');}
  show('open-domain',!!domain);show('create-domain',!domain);$('redeploy').disabled=!instance.latestDeployment||pending.has(instance.latestDeployment.status);
  const root=$('releases');root.replaceChildren();
  if(!deployments.length)root.append(el('div','release-empty','No deployments yet. Refresh to check.'));
  if(!deployments.some(d=>d.id===selected))selected=deployments[0]?.id||null;ReleaseInsights.update(service.id,service.name,deployments,selected);MiniUX.pipeline($('release-pipeline'),deployments.find(d=>d.id===selected)?.status,'live');
  for(const r of deployments){const row=el('div','release'+(r.id===selected?' selected':''));const b=el('button','release-main');b.append(el('b','',r.id.slice(0,8)+(r.id===instance.latestDeployment?.id?' · Latest':'')),status(r.status),el('small','',date(r.createdAt)));b.onclick=()=>run(async()=>{selected=r.id;renderDetail();await loadLogs();},b);row.append(b);
    if(r.id!==instance.latestDeployment?.id&&['SUCCESS','REMOVED'].includes(r.status)){const rb=el('button','button secondary rollback','Rollback');rb.onclick=()=>{if(confirm('Roll back to this deployment in your Railway project? This can consume your credits.'))run(async()=>{await api('rollback',{service_id:service.id,deployment_id:r.id,confirmed:true});notice('Rollback requested. Refresh for status.');await refreshDetail();},rb);};row.append(rb);}root.append(row);}
  view('service-view');
}
async function loadLogs(){if(!selected){MiniUX.setLogs('No deployment selected.');$('log-title').textContent='Select a deployment';return;}$('log-title').textContent=(mode==='build_logs'?'Build':'Runtime')+' logs · '+selected.slice(0,8);MiniUX.setLogs('Loading logs…');const result=await api(mode,{service_id:service.id,deployment_id:selected});MiniUX.setLogs(result.logs.map(l=>[l.timestamp,l.severity,l.message].filter(Boolean).join(' ')).join('\n')||'No logs yet.');}
async function refreshDetail(){detail=await api('detail',{service_id:service.id});renderDetail();try{await loadLogs();}catch(e){MiniUX.setLogs(e.message);}}
async function openService(s){MiniUX.resetLogs();MiniUX.setLogs('Loading logs…');service=s;selected=null;detail=null;$('service-title').textContent=s.name;await refreshDetail();}
$('connect-form').onsubmit=e=>{e.preventDefault();if(busy)return;token=$('project-token').value.trim();$('project-token').value='';generation++;run(async()=>{try{await loadWorkspace();notice('Project connected.');}catch(e){token='';throw e;}},$('connect-btn'));};
$('home').onclick=()=>{if(workspace&&!busy)run(loadWorkspace);};
$('disconnect').onclick=()=>{if(confirm('Disconnect and clear this tab’s token? Your Services will keep running.'))disconnect();};
$('refresh-project').onclick=()=>run(loadWorkspace,$('refresh-project'));$('back').onclick=()=>{if(!busy)run(loadWorkspace);};$('new-service').onclick=openCreate;$('cancel-create').onclick=()=>$('create-dialog').close();
$('create-form').onsubmit=e=>{e.preventDefault();run(async()=>{const repo=normalizeRepo($('repo').value);const name=$('service-name').value.trim();const result=await api('create',{name,repo,confirmed:$('ack').checked});$('create-dialog').close();await loadWorkspace();notice('Railway accepted service '+(result.service?.name||name)+'. Open it to check the deployment.');},$('submit-create'));};
$('refresh-service').onclick=()=>run(refreshDetail,$('refresh-service'));
$('redeploy').onclick=()=>{if(confirm('Redeploy the current commit in your own Railway project? This may use credits.'))run(async()=>{await api('redeploy',{service_id:service.id,confirmed:true});await refreshDetail();notice('Redeploy requested. Refresh for status.');},$('redeploy'));};
$('build-logs').onclick=()=>{if(busy)return;mode='build_logs';$('build-logs').classList.add('selected');$('runtime-logs').classList.remove('selected');run(loadLogs);};
$('runtime-logs').onclick=()=>{if(busy)return;mode='logs';$('runtime-logs').classList.add('selected');$('build-logs').classList.remove('selected');run(loadLogs);};
$('create-domain').onclick=()=>{$('domain-form').reset();$('domain-dialog').showModal();};
$('cancel-domain').onclick=()=>$('domain-dialog').close();
$('domain-form').onsubmit=e=>{e.preventDefault();run(async()=>{const p=$('port').value;await api('domain',{service_id:service.id,...(p?{port:Number(p)}:{}),confirmed:true});$('domain-dialog').close();await refreshDetail();notice('Railway domain ready.');},$('submit-domain'));};

$('service-search').oninput=()=>{if(workspace&&!$('workspace-view').hidden)renderWorkspace();};
