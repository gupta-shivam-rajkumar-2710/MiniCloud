'use strict';
// Isolated, in-memory demonstration model. No network, Git, Docker or server calls.
function createDemoEngine(now = () => Date.now()) {
  let projects = [], releases = [], nextProject = 1, nextRelease = 1;
  const iso = t => new Date(t).toISOString();
  const busy = r => ['queued','building','starting'].includes(r.status);
  const clone = v => JSON.parse(JSON.stringify(v));
  const findProject = id => { const p=projects.find(p=>p.id===id); if(!p) throw Error('Project not found'); return p; };
  const findRelease = id => { const r=releases.find(r=>r.id===id); if(!r) throw Error('Release not found'); return r; };
  function publicRelease(r,p) {
    const {due,fail,...data}=r;
    return {...data,active:p.active_deployment_id===r.id,url:p.active_deployment_id===r.id&&r.runtime_state==='running'?'/preview.html':null};
  }
  function projectView(p,detail=false) {
    const result={...p,active_deployment:p.active_deployment_id?publicRelease(findRelease(p.active_deployment_id),p):null};
    if(detail)result.deployments=releases.filter(r=>r.project_id===p.id).reverse().map(r=>publicRelease(r,p));
    return result;
  }
  function create(body) {
    if(projects.length>=12)throw Error('Demo limit: 12 projects. Reset the demo to start again.');
    if(!/^[a-zA-Z0-9][a-zA-Z0-9 _-]{1,79}$/.test(body.name))throw Error('Use 2–80 letters, numbers, spaces, underscores or hyphens.');
    const slug=body.name.toLowerCase().replace(/[^a-z0-9]+/g,'-').replace(/-$/,'');
    if(projects.some(p=>p.slug===slug))throw Error('A project with this name already exists.');
    if(body.source==='github'&&!/^https:\/\/github\.com\/[\w.-]+\/[\w.-]+$/.test(body.repo_url||''))throw Error('Use a public GitHub repository URL.');
    const p={id:nextProject++,name:body.name,slug,source:body.source,repo_url:body.source==='github'?body.repo_url:null,branch:body.branch||'main',app_port:body.app_port||8080,health_path:body.health_path||'/health',created_at:iso(now()),active_deployment_id:null};
    projects.push(p); return p;
  }
  function queue(p,original=null,fail=false) {
    if(releases.length>=100)throw Error('Demo limit: 100 releases. Reset the demo to continue.');
    if(releases.some(r=>r.project_id===p.id&&busy(r)))throw Error('A deployment is already in progress.');
    if(original&&(original.project_id!==p.id||original.status!=='succeeded'||p.active_deployment_id===original.id))throw Error('Choose an inactive successful release.');
    const id=nextRelease++,t=now();
    const r={id,project_id:p.id,kind:original?'rollback':'build',rollback_from:original?.id||null,status:'queued',revision:original?.revision||'demo-'+id.toString(16).padStart(7,'0'),image:original?.image||'demo/release:'+id,runtime_state:null,log:'[simulation] Release queued.\n',runtime_log:'',created_at:iso(t),started_at:null,finished_at:null,error:null,due:t,fail};
    releases.push(r);return r;
  }
  function advance(t=now()) {
    for(const r of releases) {
      const p=findProject(r.project_id),age=t-r.due;
      if(r.status==='queued'&&age>=350){r.status='building';r.started_at=iso(t);r.log+=r.kind==='rollback'?'[simulation] Reusing retained image '+r.image+'\n':'[simulation] Cloning source metadata; no repository accessed.\n[simulation] Building image '+r.image+'\n';}
      if(r.status==='building'&&age>=1400){r.status='starting';r.log+='[simulation] Starting candidate, CPU limit 0.5, memory 256 MiB.\n[simulation] Probing '+p.health_path+'\n';}
      if(r.status==='starting'&&age>=2800){
        r.finished_at=iso(t);
        if(r.fail){r.status='failed';r.runtime_state='failed';r.error='Simulated HTTP health check failure';r.log+='[simulation] HTTP 503. Candidate removed; previous release unchanged.\n';}
        else{if(p.active_deployment_id)findRelease(p.active_deployment_id).runtime_state='retired';p.active_deployment_id=r.id;r.status='succeeded';r.runtime_state='running';r.log+='[simulation] HTTP 200. Release activated successfully.\n';r.runtime_log='[simulation] Application listening on port '+p.app_port+'\n[simulation] GET '+p.health_path+' 200 OK';}
      }
    }
  }
  function reset(){projects=[];releases=[];nextProject=1;nextRelease=1;const a=create({name:'hello-cloud',source:'demo'});queue(a).due=now()-6000;advance();const b=create({name:'api-sandbox',source:'demo'});queue(b).due=now()-6000;advance();}
  async function api(path,method='GET',body={}) {
    advance();
    if(path==='/overview')return {projects:projects.length,deployments:releases.length,running:projects.filter(p=>p.active_deployment_id).length,in_progress:releases.filter(busy).length,failed:releases.filter(r=>r.status==='failed').length};
    if(path==='/projects')return method==='POST'?clone(projectView(create(body))):clone(projects.map(p=>projectView(p)));
    const parts=path.split('/');
    if(parts[1]==='projects'){const p=findProject(Number(parts[2]));if(method==='GET')return clone(projectView(p,true));if(parts[3]==='deploy')return clone(publicRelease(queue(p,null,!!body.fail),p));if(parts[3]==='rollback')return clone(publicRelease(queue(p,findRelease(Number(parts[4]))),p));}
    if(parts[1]==='deployments'){const r=findRelease(Number(parts[2]));return clone(publicRelease(r,findProject(r.project_id)));}
    throw Error('Demo route not found');
  }
  reset();return {api,reset};
}
if(typeof module!=='undefined')module.exports={createDemoEngine};
