(() => {
 const f=id=>$('new-'+id);
 let catalog={}, jobs=[], ready=false, running=false, gallery=[], products=[];
 const info=text=>{f('status').textContent=text};
 function control(label,value,type='text'){
   const wrap=el('label',label),input=el('input');input.type=type;input.value=value??'';
   wrap.append(input);return {wrap,input}
 }
 function productDefaults(){
   const name=f('product').value;
   const prior=jobs.find(j=>j.status==='已上架'&&(j.product===name||(!j.product&&j.group===name)));
   f('category').value=prior?.category??'';
   const group=catalog[name]?.group??prior?.group??name;
   f('gallery').value=gallery.some(g=>g.name===group)?group:'';
   f('main').value='';
   for(const n of [1,2]){
     const count=n===2&&name==='素颜霜'?3:n;
     $('name-'+n).value=count+'pcs';
     const rec=catalog[n===1?name:name+' '+count+'支装'];
     const old=prior?.variants.find(v=>v.name===count+'pcs');
     $('sku-'+n).value=rec?.sku??old?.sku??'';
     const base=rec?.base??(prior&&n===2&&name==='水杨酸祛痘洁面'?2*catalog[name]?.base:null);
     $('price-'+n).value=rec?.listingPrice??(rec?.separatePricing?'':(base?base*10:''));
     $('weight-'+n).value=old?.weight??'';
     $('stock-'+n).value=10000;
   }
 }
 function drawJobs(){
   const box=f('jobs');clear(box);
   for(const j of jobs.filter(j=>j.status!=='已替换草稿')){
     const row=el('article',undefined,'row');
     row.append(el('h3',j.title),el('p',j.status+' · '+j.group+' · '+j.images+' 张图'));
     row.append(el('p',j.variants.map(v=>v.name+'  '+(v.price?'Rp'+Number(v.price).toLocaleString('id-ID'):'待定价')+' / '+v.stock+' 件 / '+v.weight+' 克').join('　')));
     const link=el('a','下载本批次上架表');link.href='/listing-file?job='+encodeURIComponent(j.id);row.append(link);
     if(j.pid){
       const live=el('a','查看在售商品 '+j.pid);live.href='https://shopee.co.id/product/1000000001/'+j.pid;live.target='_blank';live.rel='noopener';row.append(document.createTextNode('　'),live)
     }else{
       const act=(label,action,attrs)=>button(label,()=>perform(action,{job:j.id,...(attrs?{attributes:attrs()}: {})}));
       if(j.status==='待回传')row.append(act('回传到 Shopee','listing-submit'));
       else if(j.status==='待定价'){
         const fieldset=el('fieldset'), inputs={};
         for(const v of j.variants){const field=control(v.name+' 上架价（Rp）','','number');inputs[v.sku]=field.input;fieldset.append(field.wrap)}
         fieldset.append(button('保存价格',()=>perform('listing-prices',{job:j.id,prices:Object.fromEntries(Object.entries(inputs).map(([sku,i])=>[sku,i.value]))})));
         row.append(fieldset)
       }else row.append(act('核对线上状态','listing-check'));
       if(['平台已处理','已导入草稿','需要修正属性'].includes(j.status)){
         const details=el('details');details.append(el('summary','补齐草稿属性并发布'));
         const previous=jobs.find(v=>v.status==='已上架'&&v.sku[0]===j.sku[0])?.attributes||{};
         const product=products.find(p=>p.cn===(j.product||j.group));
         const values={brand:'AcmeBeauty',shelf:'',origin:'',bpom:product?.bpom||'',...previous,...j.attributes};
         const fields={};
         for(const [k,label] of Object.entries({brand:'品牌',shelf:'包装标注保质期（月）',origin:'产地（英文）',bpom:'BPOM 注册号'})){
           const val=k==='shelf'?String(values[k]).replace(/\s*Months?$/i,''):values[k];
           const field=control(label,val,k==='shelf'?'number':'text');fields[k]=field.input;details.append(field.wrap);
         }
         details.append(act('发布这条商品','listing-publish',()=>{
           const attrs=Object.fromEntries(Object.entries(fields).map(([k,i])=>[k,i.value.trim()]));
           if(attrs.shelf)attrs.shelf+=' Month'+(attrs.shelf==='1'?'':'s');return attrs
         }));row.append(details)
       }
     }
     if(j.publishMessage||j.receipt){const receipt=el('details');receipt.append(el('summary','查看 Shopee 回执'),el('pre',[j.receipt,j.publishMessage].filter(Boolean).join('\n')));row.append(receipt)}
     box.append(row)
   }
 }
 async function perform(action,payload){
   if(running)return;
   running=true;f('prepare').disabled=true;info('正在处理，请稍候…');
   try{const result=await request('/api/action',{action,...payload});
     info(result.status);await load()
   }catch(e){info(e.message)}finally{running=false;f('prepare').disabled=false}
 }
 async function load(transfer){
   try{
     const result=await request('/api/listings');catalog=result.prices;jobs=result.jobs;
     if(!ready){
       const [inv,copy]=await Promise.all([request('/api/inventory'),request('/api/copy')]);
       products=copy.products;gallery=inv.groups.filter(g=>!g.replacedBy&&g.images.length);
       f('product').replaceChildren(new Option('选择定价商品或手动填写',''),...Object.keys(catalog).filter(n=>!(/ [2-9]支装$/.test(n))).map(n=>new Option(n,n)));
       for(const id of ['gallery','main'])f(id).replaceChildren(new Option(id==='main'?'使用上方整套图库':'选择封面所在图库',''),...gallery.map(g=>new Option(g.name,g.name)));
       for(const n of [1,2]){
         const row=el('fieldset');row.id='variant-'+n;row.append(el('legend','规格 '+n));
         for(const [id,label,value,type] of [['name','规格名称',n+'pcs','text'],['sku','SKU','','text'],['price','上架价（Rp）','','number'],['stock','可售库存',10000,'number'],['weight','发货重量（克）','','number']]){
           const {wrap,input}=control(label,value,type);input.id=id+'-'+n;if(id==='name')input.readOnly=true;row.append(wrap)
         }
         f('variants').append(row)
       }
       ready=true
     }
     if(transfer){
       f('product').value=Object.hasOwn(catalog,transfer.product)?transfer.product:'';productDefaults();
       f('title').value=transfer.title;
       f('desc').value=(transfer.single)?transfer.description.replace(/^Isi Paket:\s*1\s+(.+)$/m,(_,item)=>'PILIHAN ISI PAKET\n\n1pcs: 1 '+item+'\n'+$('name-2').value+': '+parseInt($('name-2').value,10)+' '+item):transfer.description;
     }
     drawJobs()
   }catch(e){info(e.message)}
 }
 f('product').onchange=()=>{productDefaults();f('title').value='';f('desc').value=''};

 f('copy').onclick=()=>{$('tab-copy').click()};
 f('prepare').onclick=()=>{const variants=[];
   for(let n=1;n<=2;n++)variants.push(Object.fromEntries(['sku','name','price','stock','weight'].map(k=>[k,$(k+'-'+n).value.trim()])));
   perform('listing-prepare',{variants,product:f('product').value,title:f('title').value,description:f('desc').value,category:f('category').value,group:f('gallery').value,mainGroup:f('main').value})
 };
 window.loadListing=load;
 if(location.hash==='#listing'){tab('listing');load()}
})();
