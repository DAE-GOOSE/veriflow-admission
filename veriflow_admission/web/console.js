const $ = s => document.querySelector(s);
const paths={
 activity:'M2 12h5l3-9 4 18 3-9h5', db:'M3 6a9 3 0 1 0 18 0 9 3 0 1 0-18 0v12a9 3 0 0 0 18 0V6M3 12a9 3 0 0 0 18 0',
 shield:'M12 2 3 6v6q1 7 9 10 8-3 9-10V6z M8 12l3 3 5-6',check:'M21 12a9 9 0 1 1-9-9q3 0 5 1M8 11l4 4 10-11',
 server:'M3 3h18v7H3zM3 14h18v7H3zM7 6v1m0 10v1',grid:'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
 refresh:'M20 11a8 8 0 0 0-14-4L3 10m0-6v6h6M4 13a8 8 0 0 0 14 4l3-3m0 6v-6h-6',
 down:'M12 3v11m-5-5 5 5 5-5M4 15v5h16v-5',plus:'M12 4v16M4 12h16',search:'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0M15 15l6 6',
 copy:'M8 8h13v13H8zM16 5V3H3v13h2', ban:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M6 6l12 12',
 layers:'M12 3 2 8l10 5 10-5zM2 12l10 5 10-5M2 16l10 5 10-5'
};
const icon=(key,w=18)=>'<svg width="'+w+'" height="'+w+'" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round"><path d="'+paths[key]+'"/></svg>';
document.querySelectorAll('[data-icon]').forEach(el=>el.innerHTML=icon(el.dataset.icon));
const str=x=>typeof x==='object'?JSON.stringify(x):String(x);
const esc=x=>str(x).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
const pretty=x=>JSON.stringify(x,null,2);
const block=x=>'<pre>'+esc(pretty(x))+'</pre>';
const labels={committed:'已提交', rejected:'已拒绝',retry:'已重试'};
const pill=s=>'<span class="pill '+s+'">'+labels[s]+'</span>';
const stamp=t=>new Date(t).toLocaleTimeString('zh-CN',{hour12:false});
const reasons={'stale version':'版本已过期，请重新读取状态','request id conflict':'请求 ID 已用于其他内容','empty patch or forbidden field':'补丁为空或包含不可写字段','wrong field type':'字段类型错误','wrong action':'动作不匹配','no change':'状态无变化','unexpected or missing fields':'字段缺失或多余'};
let data,page='feed',selected,base,shown,timer,cursors=[null],generation=0,detailSeq=0;
const say=t=>{clearTimeout(timer);$('#toast').textContent=t;$('#toast').hidden=false;timer=setTimeout(()=>$('#toast').hidden=true,3600)};
const onError=e=>say(e.message);
async function api(path,body){
 const r=await fetch('/api/'+path,{method:body?'POST':'GET',headers:{'X-VeriFlow':'1','Content-Type':'application/json'},body:body||undefined});
 const value=await r.json();
 if(!r.ok && !value.status) throw Error(value.error||'请求失败');
 return value;
}
async function load(){
 const ticket=++generation, cursor=cursors.at(-1);
 try{
  const v=await api('overview'+(cursor?'?before='+cursor:''));
  if(ticket!==generation)return;
  data=v;
  $('#live').textContent='网关在线';$('#live').className='ok';
  $('#mode').textContent=data.demo?'演示环境':'本地环境';
  const c=data.counts;
  $('#stats').innerHTML=[['activity','请求总数',Object.values(c).reduce((a,b)=>a+b,0)],['check','已提交',c.committed||0],['ban','已拒绝',c.rejected||0],['layers','当前版本','v'+v.snapshot.version]].map(([i,k,n])=>'<div class="metric"><i>'+icon(i,23)+'</i><div><span>'+k+'</span><strong>'+n+'</strong></div></div>').join('');
  render();
 }catch(e){$('#live').className='';$('#live').textContent='连接失败';onError(e)}
}
function render(){
 if(!data)return;
 document.querySelectorAll('nav button').forEach(b=>{
  b.classList.toggle('active',b.dataset.page===page);
  if(b.dataset.page===page)$('#heading').textContent=$('#crumb').textContent=b.textContent;
 });
 $('#feed').hidden=page!=='feed'; $('#other').hidden=page==='feed';
 const s=data.snapshot, other=$('#other');
 if(page==='feed') return list();
 if(page==='state')other.innerHTML='<h2>当前快照 · v'+s.version+'</h2><p>只有通过验证并成功提交的请求才能更新此快照。</p>'+block(s);
 if(page==='policy')other.innerHTML='<h2>生效中的准入策略</h2><p>fields 为可写字段，derived 由内核计算。error 阻止提交，warn 记录警告。</p>'+block(data.policy);
 if(page==='chain'){
  other.innerHTML='<h2>重放凭证链</h2><p>从初始状态重算每次提交，并核对下方链头。默认使用当前快照，也可粘贴独立保存的预期链头。</p><label>预期链头<textarea id="head" rows="2" spellcheck="false"></textarea></label><button class="primary" id="verify">开始验证</button><pre id="result">等待验证</pre>';
  $('#head').value=s.head;
  $('#verify').onclick=async()=>{try{let v=await api('verify',JSON.stringify({head:$('#head').value.trim()}));$('#result').textContent='验证通过 · '+v.verified+' 条凭证'}catch(e){if($('#result'))$('#result').textContent='验证失败 · '+e.message}};
 }
}
function list(){
 const q=$('#search').value.trim().toLowerCase(), f=$('#filter').value;
 const rows=data.items.filter(a=>(!f||f===a.status)&&JSON.stringify(a.body).toLowerCase().includes(q));
 if(!rows.some(a=>a.seq===selected))selected=rows[0]?.seq;
 $('#rows').innerHTML=rows.map(a=>{
  const fields=Object.keys(a.body?.intent?.patch||{}).join(', ')||'—';
  return '<tr tabindex="0" data-id="'+a.seq+'" class="'+(a.seq===selected?'selected':'')+'"><td>'+esc(a.body?.request_id??'—')+'</td><td>'+esc(fields)+'</td><td>'+pill(a.status)+'</td><td>v'+a.version+'</td><td>'+stamp(a.at)+'</td></tr>'
 }).join('')||'<tr><td colspan="5">没有匹配的请求</td></tr>';
 $('#total').textContent='第 '+cursors.length+' 页 · 显示 '+rows.length+' 条';
 $('#prev').disabled=cursors.length===1;$('#next').disabled=!data.more;
 detail(rows.find(a=>a.seq===selected)).catch(onError);
}
const row=(k,v)=>'<div class="row"><span>'+k+'</span><span>'+esc(v)+'</span></div>';
async function detail(a){
 const box=$('#detail'), n=++detailSeq;
 shown=a;$('#copy').disabled=!a;
 if(!a){box.textContent='选择请求以查看详情';return}
 const b=a.body;
 box.innerHTML='<div class="line"><strong>'+esc(b?.request_id??'—')+'</strong>'+pill(a.status)+'</div>'+
 row('意图',b?.intent?.action??'—')+row('请求时间',new Date(a.at).toLocaleString('zh-CN',{hour12:false}))+row('准入耗时',a.micros+' μs')+row('基准版本','v'+str(b?.version??'—'));
 if(a.status==='rejected'){
  box.innerHTML+='<div class="steps"><h3>拒绝原因</h3><div class="step fail"><i>'+icon('ban')+'</i>'+esc(reasons[a.reason]||a.reason)+'</div>'+row('状态保持','v'+a.version)+'</div><h3>候选请求</h3>'+block(b);return
 }
 const r=await api('receipts/'+a.version);
 if(n!==detailSeq)return;
 shown={...a,receipt:r};
 const changed=Object.fromEntries(Object.keys(r.state).filter(k=>r.state[k]!==r.before.state[k]).map(k=>[k,[r.before.state[k],r.state[k]]]));
 const steps=a.status==='retry'?['匹配历史请求','返回原始凭证']:['候选格式与版本通过','重算派生字段 · '+r.recomputed.length+' 项','规则检查 · '+r.warnings.length+' 个警告','原子提交至 v'+r.version];
 box.innerHTML+='<div class="steps"><h3>验证过程</h3>'+steps.map(x=>'<div class="step"><i>'+icon('check')+'</i>'+x+'</div>').join('')+'</div>'+
 (r.warnings.length?'<h3>规则警告</h3>'+block(r.warnings):'')+(r.contract?'<h3>宿主意图契约</h3>'+block(r.contract):'')+'<h3>候选变更</h3>'+block(r.intent.patch)+
 '<details><summary>状态变化 · 旧值 → 新值</summary>'+block(changed)+'</details><button class="wide" id="receipt">查看执行凭证</button><div id="proof" hidden>'+block(r)+'</div>';
 $('#receipt').onclick=()=>{$('#proof').hidden=!$('#proof').hidden;$('#receipt').textContent=$('#proof').hidden?'查看执行凭证':'收起执行凭证'};
}
$('#rows').onclick=e=>{let r=e.target.closest('[data-id]');if(r){selected=Number(r.dataset.id);list();if(innerWidth<=870) $('.inspect').scrollIntoView()}};
$('#rows').onkeydown=e=>{if(e.key==='Enter')e.target.click()};
$('#filter').onchange=$('#search').oninput=list;
$('#prev').onclick=()=>{cursors.pop();load()};$('#next').onclick=()=>{cursors.push(data.items.at(-1).seq);load()};
document.querySelectorAll('nav button').forEach(b=>b.onclick=()=>{page=b.dataset.page;load()});
$('#copy').onclick=()=>navigator.clipboard.writeText(pretty(shown)).then(()=>say('已复制请求详情')).catch(onError);
$('#refresh').onclick=load;
$('#export').onclick=async()=>{try{
 const v=await api('export',JSON.stringify({head:data.snapshot.head}));
 const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([pretty(v)],{type:'application/json'}));a.download='veriflow-v'+data.snapshot.version+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),3000);
}catch(e){onError(e)}};
$('#new').onclick=()=>{
 if(!data)return;
 base=data.snapshot.version;
 $('#rid').value='req-'+crypto.randomUUID().slice(0,8);$('#base').textContent='基准版本 v'+base+(data.policy.intent?' · 请使用宿主授权的请求 ID':' · 请求将写入当前环境');
 const key=Object.keys(data.policy.fields)[0];
 $('#raw').value=pretty({action:data.policy.action,patch:data.demo?{content:'文档更新 · '+(base+1)}:{[key]:data.snapshot.state[key]}});
 $('#error').textContent='';$('dialog').showModal();
};
$('#cancel').onclick=()=>$('dialog').close();
$('#bad').onclick=()=>$('#raw').value=pretty({action:data.policy.action,patch:{'invalid-field':'不可写字段'}});
$('#editor').onsubmit=async e=>{
 e.preventDefault();$('#send').disabled=true;
 try{
 const raw=$('#raw').value;JSON.parse(raw);
 const body='{"request_id":'+JSON.stringify($('#rid').value)+',"version":'+base+',"intent":'+raw+'}';
 const r=await api('submit',body);
 selected=r.seq;page='feed';cursors=[null];$('#filter').value=$('#search').value='';$('dialog').close();
 await load();say(labels[r.status]+(r.reason?' · '+(reasons[r.reason]||r.reason):''));
 }catch(err){$('#error').textContent=err.message}finally{$('#send').disabled=false}
};
load();
setInterval(()=>{if(page==='feed'&&!document.hidden&&!$('dialog').open&&!$('#proof:not([hidden])')&&!$('details[open]')&&!document.activeElement.closest('table'))load()},8000);
