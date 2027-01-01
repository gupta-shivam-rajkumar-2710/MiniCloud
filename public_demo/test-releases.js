'use strict';
const assert = require('node:assert/strict');
const report = require('./releases');
const {createDemoEngine:engine} = require('./engine');
(async()=>{
  let t = 10000;
  const demo = engine(()=>t);
  await demo.api('/projects/1/deploy','POST',{fail:true});
  t += 3100;
  const project = await demo.api('/projects/1');
  const result = report(project.deployments,false,project.name);
  assert.deepEqual(result.counts,{total:2,success:1,failed:1,other:0});
  assert.equal(result.releases[0].durationMs,3100);
  assert.equal(result.releases[1].active,true);
  assert.equal(result.releases[0].active,false);
  assert.equal(report([{id:5,status:'queued'}],false,'demo').releases[0].durationMs,null);
  const live = report(['SUCCESS','CRASHED','BUILDING','REMOVED'].map((status,i)=>({
    status,id:i,createdAt:'2026-01-01T00:00:00Z',token:'SECRET',log:'SECRET',metadata:{secret:'SECRET'}
  })),true,'service');
  assert.deepEqual(live.counts,{total:4,success:1,failed:1,other:2});
  assert.deepEqual(Object.keys(live.releases[0]),['id','status','createdAt']);
  assert(!JSON.stringify(live).includes('SECRET'));
  assert(!JSON.stringify(result).includes('[simulation]'));
  assert.equal(report([],true,'empty').counts.total,0);
  console.log('Release report tests passed');
})().catch(e=>{console.error(e);process.exitCode=1});

// Exercise selection, export and disconnect using a minimal DOM adapter.
const vm = require('node:vm');
const fs = require('node:fs');
const elements = {};
function element() {
  return {
    children:[], append(child){this.children.push(child)},
    replaceChildren(...items){this.children=items},
    insertRow(){const row=element();this.append(row);return row},
    querySelector(key){return elements[key] ||= element()},
    click(){this.clicked=true},remove(){}
  };
}
let output;
const root=element(), win={};
vm.runInNewContext(fs.readFileSync(require.resolve('./releases'),'utf8'),{
  window:win,document:{body:{...element(),classList:{contains:()=>true}},
    querySelector:()=>root,createElement:element},
  Option:class {constructor(text,value){this.text=text;this.value=value}},
  Blob,URL:{createObjectURL(blob){output=blob;return 'blob:test'}},setTimeout(){}
});
const view=win.ReleaseInsights;
const rows=['x','y','z'].map((id,i)=>({id,status:i?'SUCCESS':'FAILED',token:'SECRET'}));
view.update('svc','api',rows,'x');
assert.equal(elements.select.value,'y');
assert.equal(elements.table.children[1].className,'changed');
elements.select.value='z';
elements.select.onchange();
assert.equal(elements.table.children[0].children[2].textContent,'z');
view.update('svc','api',rows,'z');
assert.equal(elements.select.value,'y');
elements.button.onclick();
assert.equal(output.type,'application/json');
output.text().then(text=>{
  assert.equal(JSON.parse(text).releases.length,3);
  assert(!text.includes('SECRET'));
});
view.update('next','api2',rows.slice(0,1),'x');
assert(elements.details.hidden);
view.clear();
assert(root.hidden && elements.button.disabled && !elements.table.children.length);
console.log('Release comparison controls passed');
