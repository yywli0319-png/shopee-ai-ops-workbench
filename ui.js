const $=id=>document.getElementById(id);
const el=(tag,text,cls)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n};
const clear=n=>n.replaceChildren();
let inventory={groups:[],products:[]}, selected=new Map(), focus=null, busy=false, notice='', previouslyBusy=false;
const product=id=>inventory.products.find(p=>p.pid===id);
const group=name=>inventory.groups.find(g=>g.name===name);
const imgSrc=(g,n)=>'/image?group='+encodeURIComponent(g)+'&file='+encodeURIComponent(n);
function img(src,alt){const n=el('img');n.src=src;n.alt=alt;n.loading='lazy';return n}
function button(text,fn,cls){const n=el('button',text,cls);n.onclick=fn;return n}
async function request(path,body){
 const opts=body?{method:'POST',headers:{'Content-Type':'application/json','X-Workbench':'c-store'},body:JSON.stringify(body)}:{};
 const r=await fetch(path,opts), data=await r.json();if(!r.ok)throw Error(data.error||'请求失败');return data
}
function message(text,error=false){$('status').textContent=text;$('status').classList.toggle('warn',error)}
function error(e){notice=e.message;message(notice,true)}
function tab(id){for(const key of ['edit','cloud','copy','listing','history']){$(key).hidden=key!==id;$('tab-'+key).classList.toggle('active',key===id)}}
for(const key of ['edit','cloud','copy','listing','history'])$('tab-'+key).onclick=()=>{tab(key);if(key==='history')poll().catch(error);if(key==='copy')window.loadCopyTab?.();if(key==='listing')window.loadListing?.()};
function preview(src,title){$('large').src=src;$('large').alt=title;$('lightbox').showModal()}
$('dismiss').onclick=()=>$('lightbox').close();
function slots(spec){
 if(typeof spec==='string'){const g=group(spec);return g?.images.map(name=>[g.name,name])||[]}
 if(spec?.main_pid)return [[spec.group,spec.cover],...product(spec.main_pid).details.map(d=>[null,d.url])];
 return spec?[[spec.group,spec.cover],...group(spec.main).images.slice(1).map(n=>[spec.main,n])]:[]
}
function draw(){
 drawQueue();

 clear($('gallery'));clear($('selection'));clear($('previews'));
 $('source').textContent=inventory.source?'目录含 '+inventory.products.length+' 个商品 · 可同步最新数据':'首次使用请先同步商品目录';
 for(const g of inventory.groups){
  const tile=button('',()=>{if(!focus){preview(imgSrc(g.name,g.images[0]),g.name);return}selected.set(focus,g.name);draw()},'tile');
  tile.disabled=!g.images.length||busy||!!g.replacedBy;
  tile.classList.toggle('chosen',!!focus&&selected.get(focus)===g.name);
  if(g.images.length)tile.append(img(imgSrc(g.name,g.images[0]),g.name));
  tile.append(el('b',g.name),el('small',g.replacedBy?'旧版 · 现用 '+g.replacedBy:g.error||g.images.length+' 张编号图'));$('gallery').append(tile)
 }
 for(const [pid,name] of selected){
  const p=product(pid);if(!p)continue;
  const card=el('div',undefined,'product');card.tabIndex=0;card.setAttribute('role','button');card.onclick=()=>{focus=pid;draw()};card.onkeydown=e=>{if(e.target===card&&['Enter',' '].includes(e.key)){e.preventDefault();focus=pid;draw()}};card.classList.toggle('focus',pid===focus);
  if(p.cover)card.append(img(p.cover,'当前封面'));
  const info=el('div');info.append(el('strong',p.title),el('code',pid));card.append(info,button('×',e=>{e.stopPropagation();selected.delete(pid);focus=selected.keys().next().value;draw()}));$('selection').append(card);
  const row=el('article',undefined,'row');row.append(el('h3',p.title),el('p',pid+'　·　'+(typeof name==='object'?name.group+' 主图 ＋ '+(name.main_pid||name.main)+' 轮播':name||'点击此商品，再从本地图库选择一套图片')));
  const g=group(name);
  if(slots(name).length){
   const strip=el('div',undefined,'strip');
   if(p.cover){const old=button('',()=>preview(p.cover,'当前封面'));old.append(img(p.cover,'当前封面'),el('small','当前封面'));strip.append(old)}
   slots(name).forEach(([source,n],i)=>{const src=source?imgSrc(source,n):n,b=button('',()=>preview(src,n));b.append(img(src,n),el('small',i===0?'新封面':'轮播 '+i));strip.append(b)});
   row.append(strip);if(g?.extra.length)row.append(el('p','另外 '+g.extra.length+' 张非 1–9 编号图片不参与本次换图'))
  }
  $('previews').append(row)
 }
 if(!selected.size)$('previews').append(el('p','添加商品后，在这里核对当前封面与新图库。','empty'));
 const count=[...selected.values()].reduce((sum,n)=>sum+slots(n).length,0);
 $('total').textContent=selected.size+' 个商品';$('summary').textContent='已选 '+count+' 张图片';
 const ready=selected.size>0&&[...selected.values()].every(n=>slots(n).length);
 for(const id of ['run','check'])$(id).disabled=busy||!ready;
 $('refresh').disabled=busy;$('add').disabled=busy||!inventory.products.length
}
$('add').onclick=()=>{
 const ids=[...new Set($('pids').value.trim().split(/[\s,，、;；]+/).filter(Boolean))];
 if(!ids.length)return;
 const missing=ids.filter(id=>!product(id));
 if(missing.length){error(Error('当前目录中找不到 '+missing.join('、')+'。请核对 PID 或同步目录。'));return}
 for(const id of ids)if(!selected.has(id))selected.set(id,'');
 focus=ids[0];$('pids').value='';notice='';message('');draw()
};
let lastHistory='';
function showJobs(jobs){
 const signature=JSON.stringify([busy,jobs]);if(signature===lastHistory)return;lastHistory=signature;
 const expanded=new Set([...$('jobs').querySelectorAll('details[open]')].map(d=>d.dataset.job));
 clear($('jobs'));if(!jobs.length)$('jobs').append(el('p','还没有执行记录。','empty'));
 for(const j of jobs){
  const art=el('article',undefined,'job'),h=el('div');h.append(el('strong',j.status),el('time',j.updated||j.id));art.append(h);
  const rows=Object.entries(j.choices).map(([pid,c])=>(j.type==='cloud'?'':pid+' · ')+c.group+'（'+c.names.length+' 张）');art.append(el('p',rows.join('　/　')));
  if(j.verified?.length)art.append(el('p','已核验 '+j.verified.reduce((n,p)=>n+j.choices[p].names.length,0)+' 张'));
  if(j.status==='仅检查')art.append(el('p','待更新 PID：'+j.changed.join('、')));
  if(j.error&&j.status==='待恢复')art.append(el('p',j.error));
  if(j.files.some(f=>f.name==='云端导出状态.json'))art.append(el('p','整店媒体清单下载延迟，已保留本批次逐张核验的云端链接。'));
  if(j.other_field_changes?.length)art.append(el('p','核验时另有规格或其他字段发生变动：'+j.other_field_changes.join('、')));
  if(j.receipt||j.files.length){const det=el('details');det.dataset.job=j.id;det.open=expanded.has(j.id);det.append(el('summary','回执与文件'));if(j.receipt)det.append(el('p',j.receipt));for(const f of j.files){const a=el('a',f.name);a.href=f.url;det.append(a)}art.append(det)}
  if(!busy&&!['已核验','已是目标图片','仅检查','平台处理失败','云端已核验'].includes(j.status))art.append(button('恢复此批次',()=>action(j.type==='cloud'?'cloud-resume':'resume',{resume:j.id})));
  $('jobs').append(art)
 }
}
async function updateInventory(){inventory=await request('/api/inventory');fillSelectors();draw()}
async function poll(){
 const {activity,jobs}=await request('/api/jobs');busy=activity.busy;
 await showRoster();
 if(previouslyBusy&&!busy)await updateInventory();if(previouslyBusy!==busy)draw();previouslyBusy=busy;
 if(busy||activity.error||activity.note)message(activity.error||activity.note,!!activity.error);
 showJobs(jobs)
}
async function action(name,other={}){
 try{
  await request('/api/action',{action:name,...other});
  if(['refresh','check','apply','resume','cloud','cloud-resume'].includes(name)){busy=true;previouslyBusy=true;draw();if(name!=='refresh')tab('history');await poll()}
 }catch(e){error(e)}
}
for(const id of ['archive','library','pricing','refresh'])$(id).onclick=()=>action(id);
for(const [id,name] of [['check','check'],['run','apply']])$(id).onclick=()=>action(name,{mapping:Object.fromEntries(selected),fingerprints:Object.fromEntries([...selected].map(([p,n])=>[p,slots(n).map(([g,f])=>g?group(g).mediaHashes[f]:f)]))});
const queue=new Map();
let importing=false;
function options(select,values){const old=select.value;select.replaceChildren(...values.map(v=>new Option(v,v)));if(values.includes(old))select.value=old}
function drawLibrary(){const grid=$('pick-grid');clear(grid);const g=group($('old-group').value);if(!g)return;
 if(g.replacedBy)grid.append(el('p','旧版图库，现用 '+g.replacedBy));
 for(const n of g.media){const card=el('div'),src=imgSrc(g.name,n),label=g.labels[n]||n;const thumb=button('',()=>preview(src,label));
 thumb.append(img(src,label));card.append(thumb,el('small',label));
 if(g.urls[n])card.append(button('复制链接',async()=>{try{await navigator.clipboard.writeText(g.urls[n]);message('已复制 '+label)}catch(e){error(e)}},'link'));grid.append(card)}
}
$('old-group').onchange=drawLibrary;
function covers(){const g=group($('bundle-group').value),s=$('bundle-cover');s.replaceChildren(...(g?.media||[]).map(n=>new Option(g.labels[n]+' · '+n,n)))}
function fillSelectors(){
 const names=inventory.groups.filter(g=>g.media.length).map(g=>g.name);
 options($('old-group'),names);drawLibrary();options($('cloud-names'),names);options($('bundle-group'),names);
 const main=$('bundle-main'),old=main.value;
 main.replaceChildren(new Option('请选择主商品',''),...inventory.products.filter(p=>p.details.length).map(p=>new Option(p.pid+' · '+p.title,'@'+p.pid)),...inventory.groups.filter(g=>g.images.length>1&&!g.replacedBy).map(g=>new Option('本地 · '+g.name,g.name)));
 if([...main.options].some(o=>o.value===old))main.value=old;covers()
}
$('bundle-group').onchange=covers;
$('bundle-set').onclick=()=>{if(!focus){error(Error('请先添加并选中一个商品'));return}
 const spec={group:$('bundle-group').value,cover:$('bundle-cover').value,main:$('bundle-main').value};
 if(!spec.cover||!spec.main){error(Error('请选择主图和主商品图库'));return}
 if(spec.main.startsWith('@')){spec.main_pid=spec.main.slice(1);delete spec.main}
 selected.set(focus,spec);draw()
};
function enqueue(category,name,file){
 const items=queue.get(category)||new Map(); const previous=items.get(name);
 if(previous&&file&&previous!==file)throw Error(category+' 中已有同名图片，请移除该分类后重新选择');
 if(file||!items.has(name))items.set(name,file);queue.set(category,items)
}
function drawQueue(){
 clear($('cloud-queue'));let total=0;
 for(const [category,items] of queue){const row=el('p');total+=items.size;const detail=el('details');detail.append(el('summary','查看图片'));for(const [name] of items)detail.append(el('p',(group(category)?.labels[name]||name)+'　'+(group(category)?.labels[name]?'（'+name+'）':'')));row.append(el('strong',category+' · '+items.size+' 张　'),button('移除',()=>{if(!importing){queue.delete(category);drawQueue()}}),detail);$('cloud-queue').append(row)}
 $('cloud-total').textContent='待上传 '+total+' 张';$('cloud-run').disabled=busy||importing||!total;
 for(const id of ['cloud-files','cloud-folder','queue-group'])$(id).disabled=importing||busy
}
for(const id of ['cloud-files','cloud-folder'])$(id).onchange=e=>{try{
 for(const f of e.target.files){const parts=f.webkitRelativePath?.split('/');if(!/\.(jpe?g|png)$/i.test(f.name)||f.name.startsWith('.'))continue;
 const category=id==='cloud-folder'?parts.at(-2):$('cloud-group').value.trim();if(!category)throw Error('请先填写图片的目标分类');enqueue(category,f.name,f)}
 }catch(err){error(err)}finally{e.target.value='';drawQueue()}};
$('queue-group').onclick=()=>{const g=group($('old-group').value);if(g){for(const name of g.media)enqueue(g.name,name,null);drawQueue()}};
$('cloud-run').onclick=async()=>{importing=true;drawQueue();try{
 const groups=Object.create(null);
 for(const [category,items] of queue){groups[category]=[...items.keys()];for(const [name,file] of items){if(!file)continue;
 message('正在归档 '+category+' / '+name);
 const r=await fetch('/api/import?'+new URLSearchParams({group:category,name}),{method:'POST',headers:{'X-Workbench':'c-store'},body:file});if(!r.ok)throw Error((await r.json()).error)}}
 await request('/api/action',{action:'cloud',groups});queue.clear();busy=true;previouslyBusy=true;tab('history');await poll()
 }catch(err){error(err)}finally{importing=false;drawQueue()}};
(async()=>{await updateInventory();await poll();setInterval(()=>poll().catch(error),3000)})().catch(error);



async function showRoster(){
 const {current,message:state,busy:working}=await request('/api/roster');
 const d=current.date;
 const label=d?d.slice(0,4)+'-'+d.slice(4,6)+'-'+d.slice(6)+' · '+current.products+' 个链接 · '+current.rows+' 行销售规格':'尚无在架母表';
 $('roster-info').textContent='在架母表 '+label+(state?'　'+state:'');
 $('roster-file').hidden=!d;
 $('roster-sync').disabled=working;
}
async function syncRoster(manual){
 if(document.hidden&&!manual)return;
 try{
  await request('/api/action',{action:manual?'roster-sync':'roster-auto'});
  await showRoster();
 }catch(err){$('roster-info').textContent=err.message;}
}
$('roster-sync').onclick=()=>syncRoster(true);
syncRoster(false);
document.addEventListener('visibilitychange',()=>{if(!document.hidden)syncRoster(false)});
setInterval(()=>syncRoster(false),300000);
