'use strict';

const $ = id => document.getElementById(id);
const make = (tag, text, cls) => {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  if (cls) el.className = cls;
  return el;
};
const finite = value => typeof value === 'number' && Number.isFinite(value);
const format = (value, unit = '', digits = 1) => finite(value) && value>=0 ? `${value.toFixed(digits)}${unit}` : '—';
const text = (value, fallback = '—') => typeof value === 'string' && value.trim() ? value : fallback;
const stale = node => node.stale === true || (finite(node.ts) && Date.now()/1000-node.ts > 90);
const health = node => stale(node) ? 'stale' : ['reachable','degraded'].includes(node.status) ? node.status : 'unknown';
const healthText = {reachable:'Reachable', degraded:'Needs attention', unknown:'Unconfirmed', stale:'Stale data'};
const healthClass = {reachable:'good', degraded:'warn', unknown:'muted', stale:'warn'};
const statusText = {REACHABLE:'Reachable', UNREACHABLE:'Unreachable', NOT_CONFIGURED:'Not configured', NOT_TESTED:'Not tested', UNKNOWN:'Unconfirmed', OK:'Healthy', DEGRADED:'Needs attention', RUNNING:'Running', ACTIVE:'Active', FAILED:'Failed', STOPPED:'Stopped', RESTARTING:'Restarting', SCHEDULED:'Scheduled', EXECUTING:'Executing'};
const statusClass = {REACHABLE:'good', OK:'good', RUNNING:'good', ACTIVE:'good', UNREACHABLE:'error', FAILED:'error', DEGRADED:'warn', RESTARTING:'warn', STOPPED:'warn'};
let nodes = [], selected = '', history = [], hours = 1, paused = false, busy = false;
let statusController = null, historyController = null, historyGeneration = 0, lastHistory = 0, lastHistoryId = '', disconnected = false, hasSnapshot = false, statusEpoch = 0, refreshPending = false;
const nodeButtons = new Map();
const svgNS = 'http://www.w3.org/2000/svg';

function svg(tag, attrs, value) {
  const e = document.createElementNS(svgNS, tag);
  for (const [k,v] of Object.entries(attrs)) e.setAttribute(k, String(v));
  if (value !== undefined) e.textContent = value;
  return e;
}
function showNotice(message) {
  $('notice').textContent = message || '';
  $('notice').hidden = !message;
}
function connection(message, cls = '') {
  $('connection').textContent = message;
  $('connection').className = 'connection' + (cls ? ' ' + cls : '');
}
async function request(path, controller) {
  const timeout = setTimeout(() => controller.abort(), 9000);
  try {
    const response = await fetch(path, {signal:controller.signal, cache:'no-store', credentials:'same-origin'});
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const length = Number(response.headers.get('Content-Length'));
    if (length > 32*1024*1024) throw new Error('Response is too large');
    return await response.json();
  } finally { clearTimeout(timeout); }
}
function nodeList() {
  const query = $('search').value.trim().toLowerCase();
  const visible = nodes.filter(n => `${text(n.name,'')} ${text(n.ip,'')}`.toLowerCase().includes(query));
  const ids = new Set(visible.map(n => n.id));
  for (const [id,button] of nodeButtons) {
    if (!ids.has(id)) { button.remove(); nodeButtons.delete(id); }
  }
  const placeholder = $('nodes').querySelector('p');
  if (placeholder) placeholder.remove();
  for (const n of visible) {
    let b = nodeButtons.get(n.id);
    if (!b) {
      b = make('button', undefined, 'node');
      b.type = 'button';
      b.dataset.node = n.id;
      b.append(make('span', undefined, 'node-dot'), make('span'));
      b.children[1].append(make('span', '', 'node-name'), make('span', '', 'node-address'));
      b.addEventListener('click', () => selectNode(n.id));
      nodeButtons.set(n.id,b);
      $('nodes').append(b);
    }
    const state = health(n);
    b.setAttribute('aria-pressed', String(n.id === selected));
    b.setAttribute('aria-label', `${text(n.name,n.id)}: ${healthText[state]}`);
    b.children[0].className = `node-dot ${healthClass[state]}`;
    b.children[1].children[0].textContent = text(n.name,n.id);
    b.children[1].children[1].textContent = `${text(n.ip)} · ${healthText[state]}`;
    b.title = `${text(n.name,n.id)} · ${text(n.ip)} · ${healthText[state]}`;
    const index = visible.indexOf(n);
    if ($('nodes').children[index] !== b) $('nodes').insertBefore(b,$('nodes').children[index]||null);
  }
  if (!visible.length) $('nodes').append(make('p',nodes.length ? 'No matching servers.' : hasSnapshot ? 'No servers configured.' : disconnected ? 'API unavailable.' : 'Waiting for data…','muted'));
}
function pair(label,value,cls) {
  const box = make('div');
  box.append(make('dt',label),make('dd',value,cls));
  return box;
}
function resource(label, value) {
  const box = make('div',undefined,'resource');
  box.append(make('div',label,'resource-label'),make('strong',finite(value)&&value>=0&&value<=100?format(value,'%'):'—'));
  if (finite(value) && value >= 0 && value <= 100) {
    const p = make('progress'); p.max=100; p.value=value; p.setAttribute('aria-label',label);
    if (value>=90) p.className='warn';
    box.append(p);
  } else box.append(make('div',undefined,'resource-missing'));
  return box;
}
function uptime(seconds) {
  if (!finite(seconds) || seconds<0) return '—';
  const days=Math.floor(seconds/86400), h=Math.floor(seconds/3600)%24, m=Math.floor(seconds/60)%60;
  return days ? `${days}d ${h}h` : `${h}h ${m}m`;
}
function render() {
  const fresh = nodes.filter(n=>!stale(n));
  const count = n=>hasSnapshot?String(n):'—';
  $('node-count').textContent = count(nodes.length);
  $('total').textContent = count(nodes.length);
  $('reachable').textContent = count(fresh.filter(n=>n.status==='reachable').length);
  $('degraded').textContent = count(fresh.filter(n=>n.status==='degraded').length);
  $('unknown').textContent = count(nodes.filter(n=>['unknown','stale'].includes(health(n))).length);
  $('agents').textContent = hasSnapshot?`${fresh.filter(n=>n.agent===true).length}/${nodes.length}`:'—';
  nodeList();
  const n = nodes.find(x=>x.id===selected);
  $('details').hidden = !n;
  $('empty').hidden = !!n;
  if (!n) {
    $('empty').querySelector('h1').textContent = hasSnapshot?'No servers available':'Waiting for the monitoring API';
    $('empty').querySelector('p').textContent = disconnected ? 'The monitoring API could not be reached. Use Refresh to retry.' : hasSnapshot?'Configure a server in the monitoring service to begin.':'Connect to the monitoring API to load your server inventory.';
    if(!disconnected)showNotice(paused?'Updates paused.':'');
    return;
  }
  const m = n.metrics && typeof n.metrics==='object' ? n.metrics : {};
  const state = health(n);
  $('name').textContent = text(n.name,n.id);
  $('address').textContent = `${text(n.ip)}${finite(n.port) ? ` · TCP ${n.port}` : ' · No TCP probe configured'}`;
  $('health').textContent = healthText[state];
  $('health').className = `status-pill ${healthClass[state]}`;
  $('sample').textContent = finite(n.ts) ? `Sample ${new Date(n.ts*1000).toLocaleTimeString()}` : 'No sample received';
  if (n.monitor_version) $('version').textContent = `Core ${text(n.monitor_version)}`;
  if (disconnected) showNotice('API unavailable. Values below are the last received snapshot, not live readings.');
  else if (paused) showNotice('Updates paused. Values are from the last displayed snapshot.');
  else if (state==='stale') showNotice('The latest sample is older than 90 seconds. Values below are last observed.');
  else if (n.probe_error) showNotice(`Agent collection did not complete (${text(n.probe_error)}). Missing measurements are not replaced with zeros.`);
  else showNotice('');
  const checks = [['Host',n.host_status],['Services',n.service_status],['TCP port',n.port_status || (!n.port?'NOT_CONFIGURED':undefined)],['Protocol check',n.vpn_status || 'NOT_TESTED']];
  $('checks').replaceChildren(...checks.map(([label,value])=>pair(label,statusText[value]||text(value),statusClass[value]||'muted')));
  $('agent-version').textContent = n.agent ? `Agent ${text(m.agent_version,'legacy')}` : 'Agent not reporting';
  $('resources').replaceChildren(resource('CPU usage',m.cpu),resource('Memory usage',m.ram),resource('Root disk usage',m.disk));
  const socketCount = m.connections && typeof m.connections==='object' && m.connections_available!==false ? Object.values(m.connections).filter(v=>finite(v)&&v>=0).reduce((a,b)=>a+b,0) : null;
  $('facts').replaceChildren(pair('Ping / ICMP',format(n.ping,' ms')),pair('TCP connect',format(n.tcp,' ms')),pair('RX · Mbps',format(n.rx_mbps,'',2)),pair('TX · Mbps',format(n.tx_mbps,'',2)),pair('Uptime',uptime(m.uptime)),pair('Load average · 1m',format(m.load,'',2)),pair('TCP sockets',socketCount===null?'—':String(socketCount)),pair('Network interface',text(m.interface)));
  const serviceRows = Object.entries(m.services && typeof m.services==='object' ? m.services : {}).map(([name,value])=>{
    const d=m.service_details?.[name];
    return {name,status:text(d?.status,text(value)),result:text(d?.result,text(value))};
  });
  const severity = v=>['FAILED','failed/failed'].includes(v)?0:['RESTARTING','STOPPED','inactive/dead'].includes(v)?1:2;
  serviceRows.sort((a,b)=>severity(a.status)-severity(b.status)||a.name.localeCompare(b.name));
  $('service-count').textContent = n.agent && m.services_available!==false ? `${serviceRows.length} monitored` : 'Unavailable';
  const tbody=$('services');
  if (serviceRows.length) tbody.replaceChildren(...serviceRows.map(s=>{
    const row=make('tr'); row.append(make('td',s.name),make('td',statusText[s.status]||s.status,statusClass[s.status]||''),make('td',s.result,'muted')); return row;
  }));
  else {
    const row=make('tr'); const cell=make('td',n.agent&&m.services_available!==false?'No matching services. Configure the agent service list if needed.':'Service inventory is unavailable.','muted'); cell.colSpan=3;row.append(cell);tbody.replaceChildren(row);
  }
  const issues = Array.isArray(n.issues) ? n.issues.slice(0,100).map(i=>typeof i==='string'?i:typeof i?.message==='string'?i.message:null).filter(Boolean) : [];
  if(!issues.length&&finite(n.issue_count)&&n.issue_count>0)issues.push(`${n.issue_count} issue(s) reported. The core did not provide details.`);
  $('issues').hidden = !issues.length;
  $('issues').replaceChildren(...issues.map(i=>make('p',i)));
}
function drawChart(id, keys, unit, fixedMax) {
  const e=$(id); if (!e || e.closest('[hidden]')) return;
  const width=Math.max(270,Math.round(e.getBoundingClientRect().width)), height=166;
  e.setAttribute('viewBox',`0 0 ${width} ${height}`);
  e.replaceChildren();
  const start=Date.now()/1000-hours*3600, end=start+hours*3600;
  const points=history.filter(n=>finite(n.ts)&&n.ts>=start&&n.ts<=end+10).sort((a,b)=>a.ts-b.ts);
  const value=(n,key)=>unit==='%'?n.metrics?.[key]:n[key];
  const observed=points.flatMap(n=>keys.map(k=>value(n,k))).filter(v=>finite(v)&&v>=0&&v<=1e12);
  const max=fixedMax||Math.max(1,Math.ceil(observed.reduce((a,b)=>Math.max(a,b),0)/4)*4);
  const left=unit==='%'?38:44,right=width-12,top=12,bottom=height-28;
  for(let i=0;i<5;i++) {
    const y=top+(bottom-top)*i/4, v=max*(1-i/4);
    e.append(svg('line',{x1:left,x2:right,y1:y,y2:y,class:'chart-grid'}),svg('text',{x:left-6,y:y+4,'text-anchor':'end',class:'chart-label'},unit==='%'?`${Math.round(v)}%`:v.toLocaleString(undefined,{maximumFractionDigits:2})));
  }
  for(let i=0;i<3;i++) {
    const t=start+hours*3600*i/2;
    e.append(svg('text',{x:left+(right-left)*i/2,y:height-9,'text-anchor':i===0?'start':i===2?'end':'middle',class:'chart-label'},new Date(t*1000).toLocaleTimeString(undefined,{hour:'2-digit',minute:'2-digit'})));
  }
  if (!observed.length) {
    e.append(svg('text',{x:(left+right)/2,y:(top+bottom)/2,'text-anchor':'middle',class:'chart-empty'},'No measurements in this range'));
    return;
  }
  keys.forEach((key,i)=>{
    let path='', prev=null, segmentLength=0, last=null;
    const css=i?' secondary':'';
    const finish=()=>{if(segmentLength===1&&last)e.append(svg('circle',{cx:last.x,cy:last.y,r:2.5,class:`chart-point${css}`}));segmentLength=0;last=null;};
    for (const n of points) {
      const v=value(n,key);
      if(!finite(v)||v<0||v>1e12){finish();prev=null;continue;}
      if(prev!==null&&(n.ts-prev>90||n.ts<=prev)){finish();prev=null;}
      const x=left+(right-left)*Math.max(0,Math.min(1,(n.ts-start)/(end-start))), y=bottom-(bottom-top)*Math.min(1,v/max);
      path+=(prev===null?'M':'L')+x.toFixed(2)+' '+y.toFixed(2)+' ';
      prev=n.ts; segmentLength++;last={x,y};
    }
    finish();
    if(path)e.append(svg('path',{d:path,class:`chart-line${css}`}));
  });
}
function draw() { drawChart('resource-chart',['cpu','ram'],'%',100);drawChart('network-chart',['rx_mbps','tx_mbps'],'Mbps',null); }
async function loadHistory(force=false) {
  if(!selected || paused) return;
  const id=selected, range=hours;
  if(!force && lastHistoryId===`${id}/${range}` && Date.now()-lastHistory<30000) { draw();return; }
  historyController?.abort();
  const ctl=new AbortController(); historyController=ctl;const generation=++historyGeneration;
  $('history-status').textContent='Loading history…';
  try {
    const data=await request(`/api/history/${encodeURIComponent(id)}?hours=${range}`,ctl);
    if (!Array.isArray(data)) throw new Error('Invalid history response');
    if (generation!==historyGeneration || id!==selected || range!==hours || paused) return;
    history=data.filter(n=>n&&typeof n==='object'&&finite(n.ts)).slice(-6000);
    const count=history.filter(n=>n.ts>=Date.now()/1000-range*3600).length;
    lastHistory=Date.now();lastHistoryId=`${id}/${range}`;
    $('history-status').textContent=count?`${count} samples · past ${range}h`:'No stored samples in this range';
    draw();
  } catch (e) {
    if(generation!==historyGeneration || paused) return;
    $('history-status').textContent=history.length?'History refresh failed · showing previous samples':'History unavailable';draw();
  } finally { if(historyController===ctl)historyController=null; }
}
function selectNode(id) {
  if(selected===id)return;
  selected=id;history=[];lastHistoryId='';historyController?.abort();historyGeneration++;
  render();draw();
  $('history-status').textContent=paused?'Resume updates to load history':'Loading history…';
  loadHistory(true);
}
async function refresh(force=false) {
  if(busy||paused)return;
  busy=true;$('refresh').disabled=true;
  const ctl=new AbortController();statusController=ctl;const epoch=statusEpoch;
  try {
    const data=await request('/api/status',ctl);
    if(!Array.isArray(data)||data.length>256)throw new Error('Invalid status response');
    if(paused || epoch!==statusEpoch)return;
    const unique=new Set();
    nodes=data.filter(n=>n&&typeof n==='object'&&typeof n.id==='string'&&/^[A-Za-z0-9][A-Za-z0-9_-]{0,47}$/.test(n.id)&&!unique.has(n.id)&&unique.add(n.id));
    disconnected=false;hasSnapshot=true;
    const next=nodes.some(n=>n.id===selected)?selected:(nodes[0]?.id||'');
    if(next!==selected){selected=next;history=[];lastHistoryId='';historyGeneration++;historyController?.abort();}
    connection(`Updated ${new Date().toLocaleTimeString(undefined,{hour:'2-digit',minute:'2-digit',second:'2-digit'})}`,'good');
    render();draw();
    await loadHistory(force);
  } catch(e) {
    if(paused || epoch!==statusEpoch)return;
    disconnected=true;connection('API unavailable','error');
    render();showNotice(nodes.length?'API unavailable. Showing last received snapshot.':'Could not reach the local monitoring API. Check the service and SSH tunnel.');
  } finally { busy=false;$('refresh').disabled=paused; if(statusController===ctl)statusController=null; if(refreshPending&&!paused){refreshPending=false;queueMicrotask(()=>refresh(true));} }
}
$('search').addEventListener('input',nodeList);
$('refresh').addEventListener('click',()=>refresh(true));
$('pause').addEventListener('click',()=>{
  paused=!paused;$('pause').setAttribute('aria-pressed',String(paused));$('pause').textContent=paused?'Resume':'Pause';$('refresh').disabled=paused;
  if(paused){statusEpoch++;refreshPending=false;statusController?.abort();historyController?.abort();historyGeneration++;connection('Paused','warn');$('history-status').textContent='Updates paused';render();showNotice('Updates paused. Values are from the last displayed snapshot.');}
  else{connection('Resuming…');if(!busy)refresh(true);else refreshPending=true;}
});
for(const b of document.querySelectorAll('[data-hours]')) b.addEventListener('click',()=>{
  const next=Number(b.dataset.hours);if(next===hours)return;hours=next;
  for(const other of document.querySelectorAll('[data-hours]'))other.setAttribute('aria-pressed',String(other===b));
  historyGeneration++;historyController?.abort();history=[];lastHistoryId='';draw();
  $('history-status').textContent=paused?'Resume updates to load history':'Loading history…';loadHistory(true);
});
let resizePending=false;
if('ResizeObserver' in window)new ResizeObserver(()=>{if(!resizePending){resizePending=true;requestAnimationFrame(()=>{resizePending=false;draw();});}}).observe($('details'));
refresh(true);
setInterval(()=>{if(!paused&&!document.hidden)refresh();},8000);
document.addEventListener('visibilitychange',()=>{if(!document.hidden&&!paused)refresh();});
