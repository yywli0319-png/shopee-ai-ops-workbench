(() => {
 const field=id=>document.getElementById('copy-'+id);
 let products=[],drafts=[],items=[],active=null,loading=false,working=false,dirty=false,revision=0;
 const status=text=>{field('status').textContent=text};
 const notifyError=e=>status(e.message);
 const showReference=()=>{field('reference').textContent=field('pid').value?'原商品标题：'+field('pid').selectedOptions[0].text.split(' · ').slice(1).join(' · '):''};
 let excludedWording,titleRules=[];
 let blocked=false, checkTimer, checkVersion=0;
 const sessionDrafts=new Map();
 function displayCheck(report){
   const c=report.coverage;
   blocked=report.matches.some(m=>m.blocked);
   const detail=report.matches.map(m=>m.field+(m.blocked?'重复':'相似')+' · '+m.source+'（'+m.percent+'%）');
   const date=c.snapshot.match(/_(\d{4})(\d{2})(\d{2})\d{6}\.xlsx$/);
   const stamp=date?' · '+date.slice(1,4).join('-'):'';
   field('check').textContent=['查重范围：在架标题 '+c.live+' 条、描述 '+c.descriptions+' 条、历史草稿 '+c.drafts+' 份'+stamp,
     ...(detail.length?detail:['未发现重复'])].join('　');
   controls()
 }
 function recheck(){
   const version=++checkVersion;
   clearTimeout(checkTimer);
   blocked=true;
   field('check').textContent='正在检查当前文案…';controls();
   checkTimer=setTimeout(async()=>{
     try{
       const result=await request('/api/action',{action:'copy-check',pid:active.pid,id:active.id||'',title:field('title').value,description:field('description').value});
       if(version===checkVersion)displayCheck(result)
     }catch(e){if(version===checkVersion)field('check').textContent='查重失败：'+e.message}
   },200)
 }
 function cleanTitle(value){
   let text=value.normalize('NFKC');
   for(const [pattern,word] of titleRules)text=text.replace(pattern,word);
   return text.replace(/[^\p{L}\p{N}]+/gu,' ').trim()
 }
 function finishTitle(){field('title').value=cleanTitle(field('title').value);controls()}

 const hasExcludedWording=()=>excludedWording && ['title','description'].some(id=>excludedWording.test(id==='title'?cleanTitle(field(id).value):field(id).value));
 const wordingHint='请移除文案里的官方身份字样，再复制或保存。';
 const countTitle=value=>Array.from(value).length;
 function updateCount(){
   const n=countTitle(cleanTitle(field('title').value));
   field('count').textContent=n?('当前 '+n+' 个字符 · 目标 120–150'+(n<120?' · 可补充已确认的卖点':n>150?' · 可精简':' · 长度合适')):'标题目标 120–150 个字符，使用空格分词';
 }
 const totalUnits=()=>items.reduce((sum,item)=>sum+item.qty,0);
 const isBundle=()=>field('mode').value==='bundle';
 function controls(){
   updateCount();
   for(const id of ['title','description','clipboard','save'])field(id).disabled=!active||working;
   if(active&&(field('selling').value.trim()!==(active.selling||'')||field('usage').value.trim()!==(active.usage||'')))field('save').disabled=true;
   if(blocked||!field('description').value.trim()||!cleanTitle(field('title').value)||hasExcludedWording()){field('save').disabled=true;field('clipboard').disabled=true}
   field('transfer').disabled=field('save').disabled;
   field('generate').disabled=!items.length||working||(isBundle()&&totalUnits()<2);
   field('generate').textContent=active?'换一组小关键词':isBundle()?'生成套组标题与描述':'生成印尼语文案';
   field('restore').disabled=!drafts.length||working;
 }
 function savedList(){
   field('saved').replaceChildren(...drafts.map(d=>new Option(d.saved.replace('T',' ')+' · '+d.title,d.id)));
   controls()
 }
 function productInput(){
   const p=products.find(p=>p.key===field('product').value),custom=!p;
   field('custom').hidden=!custom;field('size-label').hidden=custom;
   const options=(p?.sizes||[]).map(s=>new Option(s,s));
   if(options.length!==1)options.unshift(new Option(options.length?'请选择实际包装':'未注明',''));
   field('size').replaceChildren(...options)
 }
 function discardEdits(){return !dirty||window.confirm('放弃当前未保存的文案编辑？')}
 function resetOutput(){
   clearTimeout(checkTimer);checkVersion++;field('check').textContent='';blocked=false;active=null;dirty=false;revision++;field('title').value='';field('description').value='';
   field('candidates').replaceChildren();controls();status('')
 }
 function drawItems(){
   const bundle=isBundle();
   field('composition').hidden=!bundle;
   field('composition').textContent='套组共 '+totalUnits()+' 件'+(totalUnits()<2?' · 加入搭配商品，或将同款件数设为 2 件以上':'');
   field('add').textContent=bundle?(items.length?'加入搭配商品':'加入主商品'):'加入本次拟稿';
   field('items').replaceChildren(...items.map((item,i)=>{
     const p=products.find(p=>p.key===item.key);
     const li=document.createElement('li');
     const name=p?.cn||item.name;
     li.append((bundle?(i===0?'主商品 · ':'搭配商品 · '):'')+name+' · '+(item.size||'未注明规格')+'　');
     const qty=document.createElement('input');
     qty.type='number';qty.min='1';qty.max='999';qty.value=item.qty;qty.setAttribute('aria-label',name+'件数');
     qty.onchange=()=>{
       const value=qty.valueAsNumber;
       if(!Number.isInteger(value)||value<1||value>999){qty.value=item.qty;status('每款件数为 1 至 999');return}
       if(!discardEdits()){qty.value=item.qty;return}
       item.qty=value;if(totalUnits()>1)field('mode').value='bundle';
       resetOutput();drawItems()
     };
     li.append(qty,' 件 ');
     if(bundle&&i>0){
       const lead=document.createElement('button');lead.textContent='设为主商品';
       lead.onclick=()=>{if(discardEdits()){items.unshift(...items.splice(i,1));resetOutput();drawItems()}};
       li.append(lead,' ')
     }
     const remove=document.createElement('button');remove.textContent='移除';
     remove.onclick=()=>{if(discardEdits()){items.splice(i,1);resetOutput();drawItems()}};
     li.append(remove);return li
   }));controls()
 }
 function setOutput(d,restored=false){
   clearTimeout(checkTimer);checkVersion++;
   active=d;dirty=false;
   field('title').value=cleanTitle(d.title);field('description').value=d.description;
   field('candidates').replaceChildren(...d.titles.map(cleanTitle).map((title,i)=>{
     const b=document.createElement('button');b.textContent='标题 '+(i+1)+'（'+countTitle(title)+' 字符）　'+title;
     b.onclick=()=>{field('title').value=title;recheck();dirty=true;status(hasExcludedWording()?wordingHint:'可编辑标题与描述')};return b
   }));if(restored||!d.duplicateCheck)recheck();else displayCheck(d.duplicateCheck);
 }
 async function load(){
   if(loading)return;loading=true;
   try{
     const data=await request('/api/copy');
     if(!products.length){
       titleRules=data.titleReplacements.map(([p,w])=>[new RegExp(p,'gi'),w]);products=data.products;excludedWording=new RegExp(data.excludedWording,'i');
       field('product').replaceChildren(...products.map(p=>new Option(p.cn,p.key)),new Option('自定义产品','custom'));
       productInput()
     }
     const pid=field('pid').value;
     const listings=inventory.products.length?inventory.products:(await request('/api/inventory')).products;
     field('pid').replaceChildren(new Option('新品或通用草稿',''),...listings.map(p=>new Option(p.pid+' · '+p.title,p.pid)));
     field('pid').value=pid;showReference();
     field('source').textContent='资料来源：'+data.source;
     drafts=data.drafts;savedList()
   }catch(e){notifyError(e)}finally{loading=false}
 }
 window.loadCopyTab=load;
 field('mode').onchange=()=>{
   if(!isBundle()&&totalUnits()>1){field('mode').value='bundle';status('切换单品前，请将清单调整为 1 件');return}
   if(!discardEdits()){field('mode').value=isBundle()?'single':'bundle';return}
   resetOutput();drawItems()
 };
 field('product').onchange=productInput;
 field('pid').onchange=()=>{if(!discardEdits()){field('pid').value=active.pid;return}resetOutput();showReference()};
 field('add').onclick=()=>{
   const key=field('product').value,custom=key==='custom',size=field(custom?'custom-size':'size').value.trim();
   const item={key,size,qty:Number(field('qty').value)};
   if(!Number.isInteger(item.qty)||item.qty<1||item.qty>999){status('每款件数为 1 至 999');return}
   if(custom){item.name=field('name').value.trim();item.detail=field('feature').value.trim();if(!item.name||!item.detail){status('请填写印尼语品名和产品特点');return}}
   else if(!key||(!size&&products.find(p=>p.key===key)?.sizes.length)){status('请选择产品和实际包装规格');return}
   const same=items.find(i=>i.key===key&&i.name===item.name&&i.size===size);
   if(same){status('该规格已加入，可在清单中调整件数');return}
   if(!discardEdits())return;items.push(item);if(totalUnits()>1)field('mode').value='bundle';resetOutput();drawItems()
 };
 for(const id of ['selling','usage'])field(id).oninput=()=>{revision++;controls();status('点击生成可应用补充资料')};
 field('generate').onclick=async()=>{
   if(!discardEdits())return;
   const token=revision;working=true;controls();
   const key=JSON.stringify([field('pid').value,items]);
   const previous=sessionDrafts.get(key)||[];
   try{const d=await request('/api/action',{action:'copy-generate',mode:field('mode').value,items,pid:field('pid').value,selling:field('selling').value,usage:field('usage').value,previous});
     if(token===revision)sessionDrafts.set(key,[...previous,{titles:d.titles,description:d.description}].slice(-8));
     if(token===revision){setOutput(d);status('草稿已生成，可切换标题或编辑正文')}}
   catch(e){notifyError(e)}finally{working=false;controls()}
 };
 for(const id of ['title','description'])field(id).oninput=()=>{dirty=true;recheck();status(hasExcludedWording()?wordingHint:'有未保存的编辑')};
 field('title').onblur=finishTitle;
 field('save').onclick=async()=>{
   finishTitle();
   const token=revision;working=true;controls();
   try{const d=await request('/api/action',{...active,action:'copy-save',title:field('title').value,description:field('description').value});
     drafts.unshift(d);savedList();if(token===revision){active=d;displayCheck(d.duplicateCheck);dirty=false;status('已保存本地版本 · '+d.saved.replace('T',' '))}}
   catch(e){notifyError(e)}finally{working=false;controls()}
 };
 field('restore').onclick=()=>{
   const d=drafts.find(d=>d.id===field('saved').value);if(!d||!discardEdits())return;
   revision++;items=d.items.map(item=>({...item}));field('mode').value=totalUnits()>1?'bundle':'single';field('pid').value=d.pid;field('selling').value=d.selling||'';field('usage').value=d.usage||'';showReference();drawItems();setOutput(d,true);status(hasExcludedWording()?wordingHint:'已载入本地版本')
 };
 field('transfer').onclick=async()=>{
   finishTitle();const product=items.length===1?products.find(p=>p.key===items[0].key):null;
   tab('listing');await window.loadListing({title:field('title').value,description:field('description').value,product:product?.cn,single:!isBundle()});
 };
 field('clipboard').onclick=async()=>{finishTitle();try{await navigator.clipboard.writeText(field('title').value+'\n\n'+field('description').value);status('已复制标题和描述')}catch(e){notifyError(e)}};
 if(location.hash==='#copy'){tab('copy');load()}
})();
