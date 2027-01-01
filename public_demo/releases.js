'use strict';

// Only these release fields can reach the report or comparison view.
function releaseReport(records, live, name) {
  const releases = records.map(r => {
    const entry = {id:String(r.id), status:String(r.status).toUpperCase(),
      createdAt:(live ? r.createdAt : r.created_at) || null};
    if (!live) {
      const elapsed = Date.parse(r.finished_at) - Date.parse(r.created_at);
      Object.assign(entry, {kind:r.kind, revision:r.revision || null, active:!!r.active,
        durationMs:Number.isFinite(elapsed) && elapsed >= 0 ? elapsed : null});
    }
    return entry;
  });
  const success = releases.filter(r => ['SUCCESS','SUCCEEDED'].includes(r.status)).length;
  const failed = releases.filter(r => ['FAILED','CRASHED','ERROR'].includes(r.status)).length;
  return {mode:live?'railway':'demo', name, counts:{total:releases.length, success, failed,
    other:releases.length-success-failed}, releases};
}

if (typeof module !== 'undefined') module.exports = releaseReport;
if (typeof document !== 'undefined') {
  const panel = document.querySelector('#release-insights');
  const live = document.body.classList.contains('live-console');
  const find = selector => panel.querySelector(selector);
  const select = find('select'), download = find('button');
  let report = null, scope = null, selected = null;
  const label = r => live ? r.id.slice(0,8) : '#'+r.id;
  const date = value => Number.isFinite(Date.parse(value)) ? new Date(value).toLocaleString() : '—';
  function compare() {
    const a = report.releases.find(r => r.id === selected);
    const b = report.releases.find(r => r.id === select.value);
    const table = find('table');
    table.replaceChildren();
    table.hidden = !(a && b);
    if (table.hidden) return;
    const fields = [['Status',r=>r.status],['Created',r=>date(r.createdAt)]];
    if (!live) fields.push(['Type',r=>r.kind],['Revision',r=>r.revision || '—'],
      ['Elapsed',r=>r.durationMs == null ? '—' : (r.durationMs/1000).toFixed(1)+' s'],
      ['Active',r=>r.active?'Yes':'No']);
    for (const [title,format] of [['Release',r=>r.id],...fields]) {
      const tr = table.insertRow();
      const values = [title,format(a),format(b)];
      if (title !== 'Release' && values[1] !== values[2]) tr.className='changed';
      values.forEach((v,i)=>{
        const th = i === 0 || title === 'Release';
        const cell = document.createElement(th?'th':'td');
        if (th) cell.scope = i === 0 ? 'row' : 'col';
        cell.textContent = v;
        tr.append(cell);
      });
    }
  }
  function clear() {
    scope = selected = report = null;
    select.replaceChildren();
    find('table').replaceChildren();
    find('summary').textContent = 'Compare releases';
    find('details').open = false;
    find('.release-counts').textContent = '';
    download.disabled = true;
    panel.hidden = true;
  }
  function update(key,name,records,id) {
    if (key !== scope) clear();
    if (!records.length) return clear();
    scope = key;
    report = releaseReport(records,live,name);
    const {releases,counts} = report;
    selected = String(id);
    const index = releases.findIndex(r=>r.id===selected);
    const previous = select.value;
    const choices = releases.filter(r=>r.id!==selected);
    const fallback = releases[index+1] || releases[index-1];
    panel.hidden = false;
    download.disabled = false;
    find('.release-counts').textContent = counts.total+' shown · '+counts.success+' succeeded · '+counts.failed+' failed'+(counts.other?' · '+counts.other+' other':'');
    find('details').hidden = !choices.length || index < 0;
    if (find('details').hidden) return;
    find('summary').textContent = 'Compare '+label(releases[index])+' with another release';
    const options = choices.map(r=>new Option(label(r)+' · '+r.status+' · '+date(r.createdAt),r.id));
    select.replaceChildren(...options);
    select.value = choices.some(r=>r.id===previous) ? previous : fallback.id;
    compare();
  }
  select.onchange = compare;
  download.onclick = () => {
    if (!report) return;
    const data = JSON.stringify({...report,exportedAt:new Date().toISOString()},null,2);
    const url = URL.createObjectURL(new Blob([data],{type:'application/json'}));
    const link = document.createElement('a');
    link.href = url;
    link.download = 'minicloud-'+report.mode+'-'+Date.now()+'.json';
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(()=>URL.revokeObjectURL(url),30000);
  };
  window.ReleaseInsights = {update,clear};
}
