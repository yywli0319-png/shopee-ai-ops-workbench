(()=>{
  let data, revision=0, expanded=null, interval=3, pane='hours', selectedPlan=null, selectedHour=null, review=false;
  const groups={funnel:['impr','click','ctr','cart','atc','orders','cvr'],volume:['impr','click','orders','spend','gmv','roas'],efficiency:['ctr','atc','cvr','cpc','cpa','roas']};
  const labels={impr:'曝光',click:'点击',orders:'转化订单数',cart:'加购数',atc:'加购率',spend:'花费',gmv:'广告 GMV',roas:'ROAS',ctr:'点击率',cvr:'转化率',cpc:'点击成本',cpa:'转化成本'};
  const fmt=(n,d=0)=>n==null?'—':n.toLocaleString('en-US',{maximumFractionDigits:d});
  const divide=(a,b)=>a!=null&&b? a/b:null;
  function value(row,k){
    if(!row)return null;
    const parts={roas:['gmv','spend'],ctr:['click','impr'],atc:['cart','click'],cvr:['orders','click'],cpc:['spend','click'],cpa:['spend','orders']};
    return parts[k]?divide(row[parts[k][0]],row[parts[k][1]]):row[k];
  }
  const rate=k=>k==='ctr'||k==='cvr'||k==='atc';
  function display(k,n){
    if(n==null)return '—';
    return rate(k)?fmt(100*n,2)+'%':fmt(n,k==='roas'?2:0);
  }
  function baselineDisplay(k,n){
    return ['impr','click','cart','orders'].includes(k)?fmt(n,1):display(k,n);
  }
  function metric(row,k){
    const td=el('td'),current=value(row,k),base=$('ad-base').value,prior=value(row[base],k);
    td.dataset.label=labels[k];
    td.append(el('strong',display(k,current)));
    let text='—',css='',title=base==='week'?'前 7 日完整列报 '+row.baselineDays+' / 7 天':'无可比昨日值';
    if(current!=null&&prior!=null&&row.reportedCount===row.planCount){
      const diff=current-prior,arrow=diff>0?'↑ ':diff<0?'↓ ':'→ ';
      css=diff>0?'ad-up':diff<0?'ad-down':'';
      if(!diff)text='→ 持平';
      else if(rate(k))text=arrow+fmt(Math.abs(diff)*100,2)+' pp';
      else if(k==='roas')text=arrow+fmt(Math.abs(diff),2);
      else text=prior?arrow+fmt(Math.abs(diff/prior)*100,1)+'%':arrow+'新增';
      title=(base==='week'?'前 7 日均值 ':'昨日 ')+display(k,prior)+'，当日 '+display(k,current)+(rate(k)?'（差值单位为百分点）':'');
    }
    const marker=el('small',text,css);marker.title=title;td.append(marker);return td;
  }
  function table(headings,rows){
    const t=el('table'),head=el('thead'),line=el('tr'),body=el('tbody');
    for(const h of headings)line.append(el('th',h));
    head.append(line);
    for(const values of rows){const tr=el('tr');for(const v of values)tr.append(el('td',v));body.append(tr);}
    t.append(head,body);return t;
  }
  const actionNames={'Change Budget':'调整预算','Stop Ad':'结束投放','Resume Ad':'恢复投放','Rapid Boost':'快速放量','Change Schedule':'调整投放排期','Pause Ad':'暂停投放','Change Products for Shop GMV Max':'调整全店计划商品','Change Target ROAS':'调整目标 ROAS','Campaign Creation':'创建计划'};
  const hh=h=>String(h).padStart(2,'0');
  const span=(start,end)=>hh(start)+':00–'+hh(end-1)+':59';
  const productName=pid=>data.products.find(r=>r.pid===pid)?.zhName||pid||'全店计划';
  function eventTable(events){
    if(!events.length)return el('small','当日无已归档调整');
    const box=el('div',undefined,'ad-effect-cards');
    for(const event of events){
      const f=event.effect||{},before=f.before||event.before,after=f.after||event.after;
      const card=el('article',undefined,'ad-effect'),hdr=el('div',undefined,'ad-effect-head');
      hdr.append(el('strong',event.time.slice(11,16)+' · '+(actionNames[event.action]||event.action)),el('b',f.status||'待确认'));
      card.append(hdr,el('small',event.detail),el('div',(f.goal&&f.goal!=='观察'?'目标 · '+f.goal+' ｜ ':'')+(f.reason||'')));
      card.append(el('small',f.start!=null?span(f.start,f.split)+' → '+span(f.split+1,f.end)+' WIB':event.window));
      const rows=[['spend','花费（Rp）'],['orders','转化订单数'],['gmv','广告 GMV（Rp）'],['cpa','每单成本（Rp）'],['roas','ROAS']].map(([k,title])=>
        [title,display(k,value(before,k)),display(k,value(after,k)),baselineDisplay(k,value(f.referenceBefore,k)),baselineDisplay(k,value(f.referenceAfter,k))]);
      card.append(table(['指标','调整前','调整后','历史同段·前','历史同段·后'],rows));
      const notes=['可比历史 '+(f.days||0)+' / 7 天'];
      if(f.roasExcess!=null)notes.push('ROAS 变化较常态 '+(f.roasExcess>=0?'+':'')+fmt(f.roasExcess,2));
      if(f.gmvLift!=null)notes.push('GMV 增幅 '+fmt(f.gmvLift*100,1)+'% · 同期通常 '+fmt(f.usualLift*100,1)+'%');
      if(f.before?.orders!=null&&f.after?.orders!=null)notes.push('转化订单 '+f.before.orders+' → '+f.after.orders);
      if(f.target!=null)notes.push('当时目标 ROAS '+fmt(f.target,2));
      card.append(el('small',notes.join(' ｜ ')));box.append(card);
    }
    return box;
  }
  function jump(pid,cid,h,view){
    if(!pid){const shop=$('ad-shop-events');shop.open=true;shop.scrollIntoView({block:'center'});return;}
    $('ad-filter').value='';$('ad-scope').value='all';
    expanded=pid;selectedPlan=cid;selectedHour=h;pane=view;products();
    const trigger=$('ad-toggle-'+pid);trigger?.focus({preventScroll:true});trigger?.scrollIntoView({block:'start'});
  }
  function priorities(){
    const box=$('ad-priorities');clear(box);
    $('ad-alert-tab').setAttribute('aria-pressed',String(!review));$('ad-review-tab').setAttribute('aria-pressed',String(review));
    const items=review?data.events:data.alerts;
    $('ad-alert-tab').title='同段下降至少 30%，经过样本量、绝对缺口与历史波动筛选。7 个可比日列为异常，3–6 天列为观察。';
    $('ad-alert-tab').textContent='异常 '+data.alerts.filter(x=>x.state==='alert').length+' · 观察 '+data.alerts.filter(x=>x.state==='watch').length;
    $('ad-review-tab').textContent='调整复盘 · '+data.events.length;
    if(!items.length){
      const enough=data.hourly.filter(p=>p.comparisonDays>=3).length;
      box.append(el('small',review?'当日无已归档调整':enough?'可比时段内暂无触发项':'同段基准积累中'));return;
    }
    const more=el('details');more.append(el('summary','其余 '+Math.max(0,items.length-4)+' 项'));
    items.forEach((item,i)=>{
      const f=item.effect||{},info=review?
        [item.time.slice(11,16),actionNames[item.action]||item.action,f.status||'待确认',f.reason]:
        [span(item.start,item.end),labels[item.metric]+'下降 '+fmt(100*item.drop,0)+'%',
         item.state==='alert'?'异常':'观察中',display(item.metric,item.base)+' → '+display(item.metric,item.actual)+
          ' · 同段估算缺口 '+fmt(item.gap,item.units==='gmv'?0:1)+({click:' 次点击',impr:' 次曝光',orders:' 单',cart:' 次加购',gmv:' Rp GMV'})[item.units]+' · 基准 '+item.days+' 天'];
      const b=button('',()=>jump(item.pid,item.cid,review?Number(item.time.slice(11,13)):item.start,review?'events':'hours'),'ad-finding');
      const product=data.products.find(r=>r.pid===item.pid),identity=el('span',undefined,'ad-finding-id');
      if(product?.cover)identity.append(img(product.cover,''));
      const label=el('span');label.append(el('strong',productName(item.pid)));
      if(product)label.append(el('small',item.pid));
      identity.append(label);
      b.append(el('span',info[0]),identity,el('span',info[1]),el('b',info[2]),el('small',info[3]));
      (i<4?box:more).append(b);
    });if(items.length>4)box.append(more);
  }
  function selectBox(label,options,current,change){
    const s=el('select');s.setAttribute('aria-label',label);
    for(const [v,name] of options)s.add(new Option(name,v));
    s.value=String(current);s.onchange=()=>change(s.value);return s;
  }
  function detailPanel(row){
    const box=el('div',undefined,'ad-detail'),bar=el('div',undefined,'ad-detail-bar'),content=el('div');
    const plans=data.hourly.filter(p=>p.pid===row.pid),events=data.events.filter(e=>e.pid===row.pid);
    box.append(bar,content);
    function paint(){
      clear(bar);clear(content);
      for(const [id,label] of [['hours','分时效率'],['events','调整前后 · '+events.length]]){
        const b=button(label,()=>{pane=id;paint();bar.querySelector('[aria-pressed="true"]').focus()});
        b.setAttribute('aria-pressed',String(pane===id));bar.append(b);
      }
      if(pane==='events'){content.append(eventTable([...events].sort((a,b)=>Number(Number(b.time.slice(11,13))===selectedHour)-Number(Number(a.time.slice(11,13))===selectedHour))));return;}
      if(!plans.length){content.append(el('small','该日暂无已核验分时数据'));return;}
      const plan=plans.find(p=>p.cid===selectedPlan)||plans[0];
      if(plans.length>1)bar.append(selectBox('分时计划',plans.map(p=>[p.cid,'计划 '+p.cid]),plan.cid,v=>{selectedPlan=v;paint()}));
      const line=el('div',undefined,'ad-timeline'),slots=plan.slots||[];
      const times=events.filter(e=>e.cid===plan.cid);
      const hour=selectedHour??slots.find(s=>s.state==='alert'||s.state==='watch')?.start??0;
      content.append(line);
      plan.hours.forEach((point,i)=>{
        const slot=slots.find(s=>s.start<=i&&i<s.end),ops=times.filter(e=>Number(e.time.slice(11,13))===i);
        const b=button(hh(i),()=>{selectedHour=i;paint()},'ad-hour '+(slot?.state||'low'));
        b.title=span(i,i+1)+' WIB · '+({alert:'异常',watch:'观察中',low:'样本不足',normal:'常态'}[slot?.state]||'待核验')+
          (ops.length?' · '+ops.map(e=>actionNames[e.action]||e.action).join('、'):'');
        b.setAttribute('aria-label',b.title);b.setAttribute('aria-pressed',String(i===hour));
        if(ops.length)b.append(el('i','◆'));line.append(b);
      });
      const legend=el('div',undefined,'ad-legend');for(const [cls,label] of [['alert','异常'],['watch','观察'],['normal','常态'],['low','样本不足'],['operation','◆ 策略调整']])legend.append(el('small',label,cls));
      content.append(legend);
      const slot=slots.find(s=>s.start<=hour&&hour<s.end),point=plan.hours[hour];
      const fieldBar=el('div',undefined,'ad-effect-head');fieldBar.append(el('strong',span(hour,hour+1)+' WIB'),el('small','同段基准 '+plan.comparisonDays+' / 7 天'));content.append(fieldBar);
      const grid=el('dl',undefined,'ad-funnel');
      for(const k of ['impr','click','ctr','cart','atc','orders','cvr','spend','gmv','roas']){
        const item=el('div');if(value(point,k)==null)item.title='该小时缺少可核验数据或分母为零';item.append(el('dt',labels[k]),el('dd',display(k,value(point,k))),el('small','同段 '+baselineDisplay(k,value(plan.hourBaseline?.[hour],k))));grid.append(item);
      }content.append(grid);
      if(slot?.signals.length){
        const why=el('div',undefined,'ad-cause');why.append(el('strong',span(slot.start,slot.end)+' · 时段诊断'));
        for(const issue of slot.signals)why.append(el('div',labels[issue.metric]+' '+display(issue.metric,issue.base)+' → '+display(issue.metric,issue.actual)+'，下降 '+fmt(100*issue.drop,1)+'%'));
        const follow={impr:'核对同段投放状态、预算和目标 ROAS',ctr:'检查同段曝光来源和商品首图表现',atc:'核对点击来源、售价与可购买规格',cvr:'核对加购后下单、优惠与库存',roas:'优先对照每单成本及归因订单回传'};
        why.append(el('small',follow[slot.signals[0].metric]));content.append(why);
      }
      const changes=times.filter(e=>Number(e.time.slice(11,13))===hour);
      if(changes.length)content.append(eventTable(changes));
      const raw=el('details');raw.append(el('summary','时段明细'));
      raw.append(selectBox('分时粒度',[[1,'逐小时'],[3,'每 3 小时'],[6,'每 6 小时']],interval,v=>{interval=Number(v);paint();content.querySelector('details:last-child').open=true}));
      const rows=[];
      for(let i=0;i<plan.hours.length;i+=interval){
        const chunk=plan.hours.slice(i,i+interval),agg={};
        for(const k of ['spend','gmv','orders','click','cart','impr'])agg[k]=chunk.every(h=>h[k]!=null)?chunk.reduce((n,h)=>n+h[k],0):null;
        rows.push([span(i,i+chunk.length),...['impr','click','cart','orders','spend','gmv','roas'].map(k=>display(k,value(agg,k)))]);
      }raw.append(table(['WIB','曝光','点击','加购','转化单','花费','GMV','ROAS'],rows));content.append(raw);
    }
    paint();return box;
  }
  function products(){
    const body=$('ad-products'),head=$('ad-head'),fields=groups[$('ad-metrics').value];
    clear(body);clear(head);head.append(el('th','商品 / ID'));for(const k of fields)head.append(el('th',labels[k]));
    const term=$('ad-filter').value.trim().toLowerCase(),sort=$('ad-sort').value,scope=$('ad-scope').value;
    const rows=data.products.filter(r=>(r.zhName+' '+r.name+' '+r.pid).toLowerCase().includes(term)&&
      (scope==='all'||(scope==='zero'?r.spend>0&&r.orders===0:r.priorRoas!=null&&value(r,'roas')!=null&&value(r,'roas')<r.priorRoas)));
    rows.sort((a,b)=>(value(b,sort)??-1)-(value(a,sort)??-1)||a.pid.localeCompare(b.pid));
    for(const r of rows){
      const tr=el('tr',undefined,'ad-product'),td=el('td'),open=r.pid===expanded;
      const toggle=button('',()=>{
        expanded=open?null:r.pid;selectedPlan=null;selectedHour=null;pane='hours';products();$('ad-toggle-'+r.pid)?.focus();
      },'ad-identity');
      toggle.id='ad-toggle-'+r.pid;toggle.setAttribute('aria-expanded',String(open));toggle.title=r.name;
      if(r.cover)toggle.append(img(r.cover,r.zhName+'商品图'));
      const text=el('span');text.append(el('b',r.zhName),el('small',r.pid));
      if(r.reportedCount>0&&r.reportedCount<r.planCount)text.append(el('small','部分计划已列报'));
      toggle.append(text,el('span',open?'▾':'▸','ad-chevron'));td.append(toggle);tr.append(td);
      if(r.reportedCount){for(const k of fields)tr.append(metric(r,k));}
      else{const missing=el('td','当日未列报','ad-empty');missing.colSpan=fields.length;tr.append(missing);}
      body.append(tr);
      if(open){
        const more=el('tr',undefined,'ad-expanded'),cell=el('td');cell.colSpan=fields.length+1;cell.append(detailPanel(r));more.append(cell);body.append(more);
      }
    }
    if(!rows.length){const tr=el('tr'),td=el('td','无匹配商品');td.colSpan=fields.length+1;tr.append(td);body.append(tr);}
  }
  function paint(){
    const kpis=$('ad-summary'),links=$('ad-files');clear(kpis);clear(links);
    const t=data.overview||data.totals;
    for(const [name,val] of [['广告总花费','Rp '+fmt(t.spend)],['广告归因 GMV','Rp '+fmt(t.gmv)],[data.overview?'广告订单（全店）':'计划归因转化合计',fmt(t.orders)],['ROAS',fmt(value(t,'roas'),2)],['平均成交成本','Rp '+fmt(value(t,'cpa'))]]){
      const div=el('div');div.append(el('dt',name),el('dd',val));kpis.append(div);
    }
    for(const k of data.files){
      const a=el('a',({overall:'广告总表',shop:'全店计划明细',group:'广告组明细'})[k]);a.href='/api/operations/ad-file?date='+data.date+'&kind='+k;links.append(a);
    }
    const shop=$('ad-shop-events'),events=data.events.filter(e=>e.pid==null);
    shop.hidden=!events.length;shop.querySelector('div').replaceChildren(eventTable(events));
    $('ad-live').textContent='在投 '+data.products.length+' 个链接 · 分时 '+data.hourly.length+' / '+data.hourTarget+' 个当日投放计划 · '+data.checked.slice(5,16).replace('T',' ')+' WIB 核对';
    priorities();products();
  }
  window.loadAdsDay=async day=>{
    const token=++revision;$('ad-content').hidden=true;clear($('ad-files'));$('ad-status').textContent='正在读取广告报表…';
    try{
      const result=await request('/api/operations/ads?date='+encodeURIComponent(day));
      if(token!==revision)return;
      if(data?.date!==result.date){selectedHour=null;selectedPlan=null;}
      data=result;paint();$('ad-content').hidden=false;$('ad-status').textContent=data.files.length===3?'':'商品拆分报表待补齐';
    }catch(e){if(token===revision)$('ad-status').textContent=e.message;}
  };
  $('ad-alert-tab').onclick=()=>{review=false;priorities()};
  $('ad-review-tab').onclick=()=>{review=true;priorities()};
  for(const id of ['ad-filter','ad-sort','ad-scope','ad-base','ad-metrics'])$(id).addEventListener('input',()=>{if(data)products()});
})();
