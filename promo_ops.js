(() => {
  const groups = [
    ['价格管理',[['discount','商品折扣改价'],['flash','闪购改价与启停']]],
    ['活动报名',[['nominate','商品活动提报'],['cofund','共同出资券报名'],['vouchers','商品满减券']]],
    ['活动退出',[['flash_exit','退出店铺闪购'],['campaign_exit','退出平台大促'],['live_exit','退出达人专属直播']]],
    ['佣金与广告',[['ams_rate','AMS 公开佣金'],['roas','广告目标 ROAS']]],
  ];
  const names=Object.fromEntries(groups.flatMap(g=>g[1]));
  const store='1000000001';
  const cols={
    discount:['商品 PID','变体 ID','折扣价（Rp）'],flash:['商品 PID','变体 ID','闪购价（Rp）'],
    nominate:['商品 PID','变体 ID','活动价（Rp）','活动库存','每人限购'],
    cofund:['本场商家预算（Rp）','券档（%，空格分隔）'],
    flash_exit:['商品 PID'],campaign_exit:['商品 PID'],live_exit:['商品 PID'],
    ams_rate:['商品 PID','公开佣金（%）'],roas:['广告计划 ID','目标 ROAS']
  };
  const backend=k=>k==='ams_rate'?'ams':k;
  let section='',version=0,bulk=false,details=null,pollTimer,jobId='',catalogPromise;
  const route=k=>'#marketing/'+k;
  const groupBadges={'价格管理':'改价','活动报名':'提报','活动退出':'退出','佣金与广告':'投放'};
  function entry(url,name,cls){
    const a=el('a',undefined,cls);a.href=url;a.append(el('span',name));
    const arrow=el('span','›','hub-arrow');arrow.setAttribute('aria-hidden','true');a.append(arrow);
    return a;
  }
  function tileRow(items,colsCls){
    const box=el('div',undefined,'hub-tiles '+colsCls);
    for(const [url,name] of items)box.append(entry(url,name,'hub-tile'));
    return box;
  }
  function card(title,items){
    const article=el('article',undefined,'hub-card');
    const head=el('div',undefined,'hub-card-head');
    head.append(el('h3',title));
    if(groupBadges[title])head.append(el('span',groupBadges[title],'hub-chip'));
    article.append(head);
    const list=el('div',undefined,'hub-links');
    for(const [url,name] of items)list.append(entry(url,name,'hub-link'));
    article.append(list);
    return article;
  }
  function zone(title,actions){
    const section=el('section',undefined,'panel bento-card');
    const head=el('div',undefined,'hub-zone-head');
    head.append(el('h2',title));
    if(actions?.length){
      const right=el('div',undefined,'hub-head-actions');
      for(const act of actions){
        if(act.href){
          const a=el('a',act.label,'hub-more');a.href=act.href;right.append(a);
        }else if(act.tag){
          right.append(el('span',act.tag,'hub-tag'));
        }
      }
      head.append(right);
    }
    section.append(head);
    return section;
  }
  function marketingCardsBox(withMore){
    const sec=zone('营销操作',withMore?[{href:'#marketing',label:'全部入口 ›'}]:[]);
    const grid=el('div',undefined,'bento-2x2');
    for(const [title,items] of groups)grid.append(card(title,items.map(([k,n])=>[route(k),n])));
    sec.append(grid);
    return sec;
  }
  function monitorBox(){
    const sec=zone('巡检与记录');
    const list=el('div',undefined,'bento-list');
    for(const [url,name] of [[route('checks'),'营销巡检'],[route('ams'),'AMS 监控'],[route('history'),'营销操作记录']]){
      list.append(entry(url,name,'bento-list-item'));
    }
    sec.append(list);
    return sec;
  }
  function buildMenu(){
    // Homepage: Asymmetric 2-column Bento Command Console
    const left=el('div',undefined,'bento-col');
    const prod=zone('商品管理',[{href:'#products/history',label:'执行记录 ›'},{href:'#products',label:'进入板块 ›'}]);
    prod.append(tileRow([['#products/listing','新品上架'],['#products/edit','商品换图'],['#products/copy','标题与描述'],['#products/cloud','媒体上传']],'cols-4'));
    left.append(marketingCardsBox(true),prod);

    const right=el('div',undefined,'bento-col');
    const ops=zone('经营分析',[{href:'#operations',label:'进入板块 ›'}]);
    const lead=entry('#operations','店铺总览','hub-tile hub-tile-lead');
    ops.append(lead,tileRow([['#operations/channels','渠道表现'],['#operations/links','商品链接'],['#operations/ads','广告分析'],['#operations/buyers','新老客']],'cols-2'));

    const video=el('a',undefined,'bento-video');video.href='/videos';
    const vLeft=el('div',undefined,'bento-video-meta');
    vLeft.append(el('span','内容发布 · C 店 / Mall 店','bento-video-kicker'),el('strong','视频发布'));
    const vRight=el('span','进入发布 ›','bento-video-cta');
    video.append(vLeft,vRight);

    right.append(ops,monitorBox(),video);
    $('home-groups').append(left,right);

    // Marketing root hub: Balanced 2-column Bento
    const mLeft=el('div',undefined,'bento-col');
    mLeft.append(marketingCardsBox(false));
    const mRight=el('div',undefined,'bento-col');
    mRight.append(monitorBox());
    $('promo-menu').append(mLeft,mRight);
  }
  const msg=t=>{$('promo-message').textContent=t;};
  function option(list,value,label){list.append(new Option(label,value));}
  function catalog(){
    if(!catalogPromise)catalogPromise=request('/api/promo/catalog').then(data=>{
      details=data;
      for(const [pid,p] of new Map(data.products.map(p=>[p.pid,p])))option($('promo-products'),pid,p.name);
      for(const p of data.products)option($('promo-models'),p.vid,[p.sku,p.spec,p.pid].filter(Boolean).join(' · '));
      for(const s of new Set(data.products.map(p=>p.sku).filter(Boolean)))option($('promo-skus'),s,s);
      for(const a of data.ads)option($('promo-ads'),a.cid,a.name);
    }).catch(e=>{catalogPromise=null;msg(e.message)});
    return catalogPromise;
  }
  function fields(values=[]){
    const line=el('div',undefined,'promo-line');
    cols[section].forEach((title,i)=>{
      const label=el('label',title),input=document.createElement('input');
      if(title.includes('PID'))input.setAttribute('list','promo-products');
      if(title==='变体 ID')input.setAttribute('list','promo-models');
      if(title==='广告计划 ID')input.setAttribute('list','promo-ads');
      input.inputMode=title.includes('%')||title.includes('ROAS')?'decimal':'numeric';
      input.value=values[i]||'';label.append(input);line.append(label);
      if(title==='变体 ID')input.addEventListener('change',()=>{
        const v=details?.products.find(p=>p.vid===input.value);
        const pid=line.querySelector('input');if(v&&!pid.value)pid.value=v.pid;
      });
    });
    const remove=button('移除',()=>{line.remove();invalidate();});remove.type='button';line.append(remove);
    $('promo-rows').append(line);
  }
  function textRows(){return Array.from($('promo-rows').children,r=>Array.from(r.querySelectorAll('input'),i=>i.value.trim()).join('\t')).join('\n');}
  function invalidate(){version++;jobId='';clearTimeout(pollTimer);$('promo-review').hidden=true;msg('');}
  function reset(k){
    invalidate();section=k;bulk=false;$('promo-paste').hidden=true;$('promo-rows').hidden=false;
    $('promo-add').hidden=k==='cofund';$('promo-bulk').hidden=k==='cofund';$('promo-bulk').textContent='批量粘贴';
    $('promo-sku').value='';$('promo-sku-bar').hidden=!['discount','flash','nominate'].includes(k);
    $('promo-title').textContent=names[k];$('promo-scopes').value='';$('promo-targets').value='';
    $('scope-block').hidden=['ams_rate','roas'].includes(k);$('scope-load').disabled=false;
    $('promo-stock-switch').hidden=k!=='flash';$('promo-switch').value='keep';
    $('promo-exit-mode').hidden=k!=='campaign_exit';$('promo-exit-reason').value='withdraw';
    $('promo-hint').textContent=k==='nominate'?'按本场可报清单生成上传表。':k==='cofund'?'适用范围为全店商品，预算按每个所选场次计算。':'';
    $('scope-label').textContent=['nominate','cofund','campaign_exit'].includes(k)?'场次详情链接或 活动ID/场次ID（每行一场）':'场次 ID 或场次详情链接（每行一场）';
    $('promo-columns').textContent=cols[k].join('　/　')+'（每行一条）';
    clear($('promo-rows'));clear($('scope-picks'));$('scope-tools').hidden=true;fields();catalog();
  }
  function summary(target){
    if(target.products)return target.products.length+' 个变体';
    if(target.budget)return 'Rp '+target.budget.toLocaleString()+' · '+target.rates.join('% / ')+'%';
    return [target.pid||target.id,target.vid,target.price?'Rp '+target.price.toLocaleString():target.value,
            ({on:'开启',off:'关闭',keep:'保持开关'})[target.switch]].filter(v=>v!=null).join(' · ');
  }
  function renderJob(job,box,allowApply){
    clear(box);box.hidden=false;
    const head=el('div',undefined,'ops-heading');head.append(el('h3',job.name),el('span',job.state));box.append(head);
    if(job.error)box.append(el('p',job.error));
    const table=el('table'),thead=el('thead'),hdr=el('tr');
    for(const label of ['场次 / 目标','后台原值','状态'])hdr.append(el('th',label));thead.append(hdr);table.append(thead);
    const tbody=el('tbody');
    for(const item of job.items){
      const tr=el('tr'),who=el('td',summary(item.target));
      if(!['ams','roas'].includes(job.kind))who.append(el('small',item.path.match(/(?:\/|id=)(\d+)$/)?.[1]||''));
      if(item.target.products){
        const d=el('details');d.append(el('summary','变体明细'));
        for(const r of item.target.products)d.append(el('small',r.pid+' / '+r.vid+' · Rp '+r.price+' · 库存 '+r.stock+' · 限购 '+r.limit));who.append(d);
      }
      const before=item.before||{},old=before.current??(before.price!=null?'Rp '+before.price.toLocaleString()+' · '+(before.enabled?'开启':'关闭'):before.method||(before.minimum?'最低 Rp '+before.minimum.toLocaleString():'')||before.source||(before.present===true?'已报名':before.present===false?'未报名':'—'));
      const state=el('td',item.status);
      const rec=item.receipt;
      const actual=rec?.actual;
      const after=actual==null?'':typeof actual==='object'?(actual.price!=null?'后台回读 Rp '+actual.price+' · '+(actual.enabled?'开启':'关闭'):'已重新读取场次'):'后台回读 '+actual;
      if(item.message||rec?.detail||after)state.append(el('small',item.message||rec.detail||after));
      if(rec?.rows?.length){
        const d=el('details');d.append(el('summary','审核明细'));
        for(const r of rec.rows)d.append(el('small',r.vid+' · '+r.price+' · '+r.platform));state.append(d);
      }
      tr.append(who,el('td',String(old)),state);tbody.append(tr);
    }
    table.append(tbody);const wrap=el('div',undefined,'ops-table');wrap.append(table);box.append(wrap);
    const n=job.items.filter(i=>i.status==='待执行').length;
    if(allowApply&&job.state==='已核对'&&n){
      const run=button('确认执行 '+n+' 项',async()=>{
        run.disabled=true;
        try{await request('/api/action',{action:'promo-apply',shop:store,id:job.id});if(location.hash===route('history'))await history();else await watch(job.id);}
        catch(e){msg(e.message);run.disabled=false;}
      },'primary');box.append(run);
    }
  }
  async function watch(id){
    clearTimeout(pollTimer);
    const job=await request('/api/promo/job?id='+encodeURIComponent(id));
    if(jobId!==id||location.hash!==route(section))return;
    renderJob(job,$('promo-review'),true);
    if(['正在核对','执行中'].includes(job.state))pollTimer=setTimeout(()=>watch(id).catch(e=>msg(e.message)),1200);
  }
  async function history(){
    const v=version;const jobs=await request('/api/promo/history');if(v!==version)return;
    const box=$('promo-log');clear(box);
    if(!jobs.length)box.append(el('p','暂无营销操作记录'));
    for(const job of jobs){
      const d=el('details');d.append(el('summary',job.created.replace('T',' ').slice(0,19)+'　'+job.name+'　'+job.state));
      const body=el('div');renderJob(job,body,true);d.append(body);box.append(d);
    }
    if(jobs.some(j=>['执行中','正在核对'].includes(j.state)))pollTimer=setTimeout(()=>history().catch(e=>msg(e.message)),1800);
  }
  window.showPromo=k=>{
    version++;clearTimeout(pollTimer);msg('');
    const form=Object.hasOwn(cols,k),menu=!form&&!['history','checks','ams','vouchers'].includes(k);
    for(const [id,show] of [['promo-menu',menu],['promo-back',!menu],['promo-form',form],['marketing-checks',k==='checks'],['marketing-ams',k==='ams'],['marketing-vouchers-form',k==='vouchers'],['promo-history',k==='history']])$(id).hidden=!show;
    if(form){if(k!==section)reset(k);else if(jobId)watch(jobId).catch(e=>msg(e.message));}
    if(k==='checks')window.loadMarketing();if(k==='ams')window.loadAms();if(k==='vouchers')window.initVoucherPanel();
    if(k==='history')history().catch(e=>msg(e.message));
  };
  $('promo-sku-add').onclick=async()=>{
    await catalog();const key=$('promo-sku').value.trim(), matches=details?.products.filter(p=>p.sku===key&&p.vid);
    if(!matches?.length){msg('在 C 店商品目录中未找到该 SKU');return;}
    invalidate();
    const box=$('promo-rows'), lines=Array.from(box.children);
    const existing=new Set(lines.map(l=>l.querySelectorAll('input')[1]?.value));
    for(const l of lines)if(Array.from(l.querySelectorAll('input')).every(i=>!i.value))l.remove();
    for(const p of matches)if(!existing.has(p.vid))fields([p.pid,p.vid]);
    $('promo-sku').value='';
  };
  $('promo-price-fill').onclick=async()=>{
    await catalog();if(!details)return;
    invalidate();let filled=0,missing=0;
    for(const line of $('promo-rows').children){
      const [pid,vid,price]=line.querySelectorAll('input');
      if(price.value.trim())continue;
      const p=details.products.find(p=>p.pid===pid.value.trim()&&p.vid===vid.value.trim());
      if(p?.prices[section]){price.value=p.prices[section];filled++;}else missing++;
    }
    msg('母表已填 '+filled+' 个价格'+(missing?'，'+missing+' 个需手填':'')+' · '+details.master);
  };
  $('promo-add').onclick=()=>{fields();invalidate();};
  $('promo-bulk').onclick=()=>{
    invalidate();bulk=!bulk;
    if(bulk)$('promo-targets').value=textRows().trim();
    else{const lines=$('promo-targets').value.trim().split(/\n/);clear($('promo-rows'));for(const l of lines)fields(l.trim().split(/[\s,，]+/));}
    $('promo-sku-bar').hidden=bulk||!['discount','flash','nominate'].includes(section);
    $('promo-paste').hidden=!bulk;$('promo-rows').hidden=bulk;$('promo-add').hidden=bulk;$('promo-bulk').textContent=bulk?'逐行填写':'批量粘贴';
  };
  $('promo-input').addEventListener('input',invalidate);
  $('promo-scopes').oninput=()=>{
    const entered=new Set($('promo-scopes').value.split('\n').map(s=>s.trim()));
    for(const check of $('scope-picks').querySelectorAll('input'))check.checked=entered.has(check.value);
  };

  for(const id of ['scope-all','scope-none'])$(id).onclick=()=>{
    const checks=Array.from($('scope-picks').querySelectorAll('input'));
    for(const check of checks)check.checked=id==='scope-all';
    $('promo-scopes').value=checks.filter(c=>c.checked).map(c=>c.value).join('\n');
    invalidate();
  };
  $('scope-load').onclick=async()=>{
    const v=version;const btn=$('scope-load');btn.disabled=true;msg('正在读取 C 店场次…');
    try{
      const rows=await request('/api/action',{action:'promo-choices',kind:backend(section),shop:store});
      if(v!==version)return;
      const box=$('scope-picks');clear(box);$('scope-tools').hidden=!rows.length;msg(rows.length?'':'未找到可选场次，可填写后台场次详情链接');
      for(const r of rows){
        const label=el('label'),check=document.createElement('input');check.type='checkbox';check.value=r.value;
        check.checked=$('promo-scopes').value.split('\n').includes(r.value);
        check.onchange=()=>{const values=new Set($('promo-scopes').value.split('\n').filter(Boolean));if(check.checked)values.add(r.value);else values.delete(r.value);$('promo-scopes').value=[...values].join('\n');invalidate();};
        label.append(check,document.createTextNode(r.label+' · '+r.value));box.append(label);
      }
    }catch(e){if(v===version)msg(e.message);}finally{btn.disabled=false;}
  };
  $('promo-input').onsubmit=async event=>{
    event.preventDefault();invalidate();const v=version,btn=$('promo-preview');btn.disabled=true;
    try{
      const result=await request('/api/action',{action:'promo-preview',kind:backend(section),shop:store,targets:bulk?$('promo-targets').value:textRows(),scopes:$('promo-scopes').value,switch:$('promo-switch').value,exitMode:$('promo-exit-reason').value});
      if(v!==version)return;jobId=result.id;await watch(jobId);
    }catch(e){msg(e.message);}finally{btn.disabled=false;}
  };
  buildMenu();
})();
