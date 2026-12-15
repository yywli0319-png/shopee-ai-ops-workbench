(() => {
  const get=id=>document.getElementById(id);
  const element=(tag,text)=>{const e=document.createElement(tag);e.textContent=text;return e;};
  const labels={c:'C 店',mall:'Mall 店',both:'两店',sample_store_id:'C 店','sample_mall_id':'Mall 店'};
  let snapshot=null, running=null, selectedRun='', busy=false, revision=0, stateVersion=0;
  async function api(url,body){
    const options=body?{method:'POST',headers:{'Content-Type':'application/json','X-Workbench':'c-store'},body:JSON.stringify(body)}:{};
    const response=await fetch(url,options), data=await response.json();
    if(!response.ok)throw Error(data.error||response.statusText);
    return data;
  }
  const boxes=()=>[...get('files').querySelectorAll('input')];
  function controls(){
    const files=boxes(), n=files.filter(b=>b.checked).length;
    get('count').textContent='已选 '+n+' / '+files.length+' 条';
    get('all').disabled=!files.length;get('all').checked=!!n&&n===files.length;get('all').indeterminate=n>0&&n<files.length;
    get('start').disabled=busy||!snapshot||!!running||!n;
    get('toggle').disabled=busy||!snapshot;get('stop').disabled=busy||running?.status!=='运行中';
  }
  async function list(){
    const version=++revision;get('files').textContent='正在读取网盘…';controls();
    try{
      const items=await api('/api/videos/files?day='+encodeURIComponent(get('day').value));
      if(version!==revision)return;
      get('files').replaceChildren();
      for(const item of items){
        const row=document.createElement('label'), box=document.createElement('input');
        box.type='checkbox';box.value=item.name;box.addEventListener('change',controls);
        row.append(box,element('span',item.name),element('small',(item.size/1048576).toFixed(1)+' MB'));get('files').append(row);
      }
      if(!items.length)get('files').textContent='这个日期暂无 MP4';
    }catch(e){if(version===revision)get('files').textContent=e.message;}
    controls();
  }
  async function refresh(){
    const version=++stateVersion;
    const data=await api('/api/videos/state'+(selectedRun?'?run='+encodeURIComponent(selectedRun):''));
    if(version!==stateVersion)return;
    snapshot=data;running=data.runs.find(r=>['运行中','正在停止'].includes(r.status));
    get('schedule-state').textContent=data.enabled?'已开启':'已关闭';
    get('toggle').textContent=data.enabled?'关闭 Mac 定时':'开启 Mac 定时';
    const runs=get('runs');runs.replaceChildren(new Option('最近一次任务',''));
    for(const r of data.runs)runs.add(new Option(r.started.slice(5,16).replace('T',' ')+' · '+r.day+' 素材 · '+labels[r.shop]+' · '+r.mode+' · '+r.status,r.id));
    runs.value=selectedRun;
    const job=data.runs.find(r=>r.id===data.logId);get('log').textContent=(job?job.status+' · '+job.day+' · '+labels[job.shop]+'\n':'')+(data.log||(job?'等待读取发布反馈':'暂无工作台运行记录'));
    get('receipts').replaceChildren();
    for(const r of data.receipts){
      const tr=document.createElement('tr');
      for(const value of [r.updated.slice(0,19).replace('T',' '),labels[r.shop]||r.shop,r.source,r.products||'仅视频',r.receipt?'已发布':r.status,r.receipt||'—'])tr.append(element('td',value));
      get('receipts').append(tr);
    }
    if(!get('day').value){get('day').value=data.today;list();}
    controls();
  }
  async function action(body){
    busy=true;controls();
    try{const result=await api('/api/action',body);if(result.id)selectedRun=result.id;
      get('message').textContent=body.action==='video-start'?'已开始发布。':body.action==='video-stop'?'已请求停止，已提交的批次将核对回执。':'已保存定时设置。';
      await refresh();
    }catch(e){get('message').textContent=e.message;}finally{busy=false;controls();}
  }
  get('day').onchange=list;get('reload').onclick=list;
  get('previous').onclick=()=>{if(get('day').value){get('day').stepDown();list();}};
  get('all').onchange=()=>{boxes().forEach(b=>b.checked=get('all').checked);controls();};
  get('toggle').onclick=()=>action({action:'video-schedule',enabled:!snapshot.enabled});
  get('start').onclick=()=>action({action:'video-start',shop:get('store').value,day:get('day').value,files:boxes().filter(b=>b.checked).map(b=>b.value)});
  get('stop').onclick=()=>action({action:'video-stop',id:running.id});
  get('runs').onchange=()=>{selectedRun=get('runs').value;refresh().catch(e=>get('message').textContent=e.message);};
  async function poll(){try{await refresh();}catch(e){snapshot=null;get('message').textContent=e.message;controls();}setTimeout(poll,3000);}
  let winVersion=0;
  async function company(){
    const version=++winVersion, select=get('win-runs'), key=select.value;
    try {
      const data=await api('/api/videos/company'+(key?'?run='+encodeURIComponent(key):''));
      if(version!==winVersion)return;
      select.replaceChildren(new Option('最近一次 Windows 任务',''));
      get('receiver').textContent='局域网反馈 · '+data.listener;
      for(const run of data.runs)select.add(new Option(run.started.replace('T',' '),run.id));
      select.value=key;
      const r=data.report;
      get('win-log').textContent=r?[r.started+' · '+r.day+' 素材 · '+(labels[r.shop]||r.shop)+' · '+r.status,
        ...r.receipts.map(x=>(labels[x.shop]||x.shop)+' · '+x.file+' · '+(x.id||x.status)+' · '+(x.products||'仅视频')),r.log].join('\n'):'尚未收到 Windows 发布反馈';
    } catch(e){if(version===winVersion)get('win-log').textContent=e.message;}
  }
  get('win-runs').onchange=company;get('win-refresh').onclick=company;
  const setDrawer=open=>{const sb=get('wb-sidebar'),bd=get('wb-backdrop'),btn=get('wb-menu-btn');if(!sb)return;sb.classList.toggle('open',open);if(bd)bd.hidden=!open;if(btn)btn.setAttribute('aria-expanded',String(open));};
  get('wb-menu-btn')?.addEventListener('click',()=>setDrawer(!get('wb-sidebar').classList.contains('open')));
  get('wb-backdrop')?.addEventListener('click',()=>setDrawer(false));
  company();setInterval(()=>{if(!document.hidden)company();},30000);
  poll();
})();
