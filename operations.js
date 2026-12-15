(() => {
  const date = $('ops-date'), status = $('ops-status');
  const names = {placedGmv:'下单 GMV（盾）', uv:'日去重访客', click:'全店商品点击', placed:'下单量', net:'有效订单', aov:'有效客单价（盾）'};
  const number = v => v == null ? '—' : v.toLocaleString('zh-CN', {maximumFractionDigits: Math.abs(v)<20 ? 1 : 0});
  let revision = 0;

  function metric(row, target) {
    if (!row) { target.textContent = '缺数据'; return; }
    const bounds = row.low === row.high ? number(row.low) : number(row.low)+' – '+number(row.high);
    const rate = Number.isFinite(row.actual) && row.low > 0
      ? (row.actual / row.low * 100).toFixed(1)+'%' : '—';
    target.append(el('strong', number(row.actual)), el('small','下限达成率 '+rate), el('small','目标 '+bounds));
    target.append(el('small', row.gap > 0 ? '距下限 '+number(row.gap) : row.status, row.gap > 0 ? 'ops-gap' : ''));
  }

  async function renderBuyers(token, query) {
    clear($('ops-buyers'));
    const note=$('ops-buyers-status');
    note.textContent='正在读取买家数据…';
    try {
      const days=await request('/api/operations/buyers'+query);
      if(token!==revision) return;
      note.textContent=days.length ? '' : '暂无已归档的买家数据';
      for(const day of days){
        const share=count=>Number.isFinite(count) && day.total>0 ? (100*count/day.total).toFixed(1)+'%' : '—';
        const tr=el('tr',undefined,day.date===date.value?'ops-total':'');
        tr.append(el('th',day.date));
        for(const cell of [number(day.total),number(day.new),share(day.new),number(day.existing),share(day.existing)]) tr.append(el('td',cell));
        $('ops-buyers').append(tr);
      }
    } catch(e) {if(token===revision) note.textContent='买家数据读取失败：'+e.message;}
  }
  let productReport=null;
  const average=v=>v==null?'—':v.toLocaleString('zh-CN',{maximumFractionDigits:1});
  const percent=v=>v==null?'—':(v*100).toFixed(1)+'%';
  const stages=[
    {key:'impr',label:'曝光',minChange:100},
    {key:'click',label:'点击',minChange:10},
    {key:'cart',label:'加购',minChange:3},
    {key:'orders',label:'下单',minChange:2}
  ];
  const alertFraction=0.20;

  function changeRate(value,baseline){
    return Number.isFinite(value) && baseline>0 ? (value-baseline)/baseline : null;
  }
  function changeText(value,baseline){
    const rate=changeRate(value,baseline);
    if(rate!==null)return (rate>0?'+':'')+(rate*100).toFixed(1)+'%';
    if(baseline===0 && Number.isFinite(value))return value===0?'持平':'新增';
    return '—';
  }
  function compareLine(label,value,baseline){
    const line=el('small',undefined,'pid-comparison');
    const change=el('span',changeText(value,baseline));
    line.append(el('span',label+' '+average(baseline)),change);
    if(Number.isFinite(value) && Number.isFinite(baseline) && value!==baseline){
      const up=value>baseline;
      const arrow=el('span',up?'↑':'↓',up?'pid-trend up':'pid-trend down');
      arrow.setAttribute('aria-hidden','true');
      change.append(arrow);
    }
    return line;
  }
  function focusProduct(pid){
    $('pid-filter').value=pid;
    $('pid-scope').value='all';
    drawProducts();
    const link=$('pid-rows').querySelector('.pid-info a');
    if(link){link.focus({preventScroll:true});link.scrollIntoView({block:'center'});}
  }
  let alertFilters=new Map();
  let ascending=false;
  function renderAlerts(rows){
    alertFilters=new Map();
    const groups={down:[],up:[]};
    let comparable=0;
    for(const row of rows){
      let anyBaseline=false;
      for(const stage of stages){
        const key=stage.key, value=row.actual[key], yesterday=row.yesterday?.[key], week=row.avg[key];
        const dailyRate=changeRate(value,yesterday), weeklyRate=changeRate(value,week);
        if(dailyRate===null || weeklyRate===null)continue;
        anyBaseline=true;
        if(dailyRate*weeklyRate<=0 || Math.min(Math.abs(dailyRate),Math.abs(weeklyRate))+1e-10<alertFraction)continue;
        if(Math.min(Math.abs(value-yesterday),Math.abs(value-week))+1e-10<stage.minChange)continue;
        const direction=dailyRate<0?'down':'up';
        groups[direction].push({row,stage,value,yesterday,week});
        if(!alertFilters.has(row.pid))alertFilters.set(row.pid,new Set());
        const matches=alertFilters.get(row.pid);
        matches.add(direction);matches.add(direction+'-'+key);
      }
      if(anyBaseline)comparable++;
    }
    $('pid-alert-coverage').textContent='可比商品 '+comparable+' / '+rows.length;
    const area=$('pid-alert-groups');clear(area);
    for(const [direction,label] of [['down','下降预警'],['up','异常增长']]){
      const hits=groups[direction], count=new Set(hits.map(hit=>hit.row.pid)).size;
      const section=el(hits.length?'details':'div',undefined,'pid-alert-group '+direction);
      section.append(el(hits.length?'summary':'span',label+' · '+count+' 个商品'));
      area.append(section);
      if(!hits.length)continue;
      section.open=direction==='down';
      const wrap=el('div',undefined,'ops-table'), table=el('table'), head=el('tr');
      for(const name of ['商品 / ID','环节','当日','较昨日','较 7 日均'])head.append(el('th',name));
      const thead=el('thead');thead.append(head);table.append(thead);
      const body=el('tbody');table.append(body);
      for(const {row,stage,value,yesterday,week} of hits){
        const tr=el('tr'), identity=el('th'), jump=button('',()=>focusProduct(row.pid),'pid-alert-link');
        if(row.cover){
          const photo=img(row.cover,'');photo.addEventListener('error',()=>photo.remove(),{once:true});jump.append(photo);
        }
        jump.append(el('span',row.pid));jump.title=row.name;identity.append(jump);
        tr.append(identity,el('td',stage.label),el('td',number(value)),el('td',changeText(value,yesterday)),el('td',changeText(value,week)));
        body.append(tr);
      }
      wrap.append(table);section.append(wrap);
    }
  }
  function optionGroup(select,label){
    const group=el('optgroup');group.label=label;select.append(group);return group;
  }
  const scope=$('pid-scope'), sort=$('pid-sort'), order=$('pid-order');
  for(const [direction,label] of [['down','下降预警'],['up','异常增长']]){
    const group=optionGroup(scope,label);
    group.append(new Option('全部'+label,direction));
    for(const stage of stages)group.append(new Option(stage.label+label,direction+'-'+stage.key));
  }
  scope.append(new Option('无预警','quiet'));
  for(const [period,label] of [['actual','当日数量'],['yesterday','较昨日涨跌幅'],['avg','较 7 日均涨跌幅']]){
    const group=optionGroup(sort,label);
    for(const stage of stages)group.append(new Option(stage.label+' · '+label,period+'-'+stage.key));
  }
  sort.append(new Option('下单较 7 日均差额','delta'));
  function sortValue(row){
    if(sort.value==='gmv')return row.actual.gmv;
    if(sort.value==='delta')return row.delta;
    const [period,key]=sort.value.split('-');
    return period==='actual'?row.actual[key]:changeRate(row.actual[key],row[period]?.[key]);
  }
  function compareRows(a,b){
    const x=sortValue(a), y=sortValue(b);
    if(Number.isFinite(x)!==Number.isFinite(y))return Number.isFinite(x)?-1:1;
    if(Number.isFinite(x) && x!==y)return ascending?x-y:y-x;
    return (b.actual.gmv??-1)-(a.actual.gmv??-1) || a.pid.localeCompare(b.pid);
  }
  for(const header of document.querySelectorAll('.pid-table thead [data-sort]')){
    const key=header.dataset.sort, choice=key==='gmv'?key:'actual-'+key;
    header.replaceChildren(button(header.textContent,()=>{
      ascending=sort.value===choice?!ascending:false;
      sort.value=choice;drawProducts();
    },'pid-col-sort'));
  }
  scope.onchange=drawProducts;
  sort.onchange=drawProducts;
  order.onclick=()=>{ascending=!ascending;drawProducts();};
  function drawProducts() {
    const tbody=$('pid-rows');
    clear(tbody);
    if(!productReport)return;
    const term=$('pid-filter').value.trim().toLocaleLowerCase();
    const rows=productReport.rows.filter(row=>{
      const hits=alertFilters.get(row.pid);
      const inScope=scope.value==='all' || (scope.value==='quiet'?!hits:hits?.has(scope.value));
      return inScope && [row.pid,row.name,...(row.variants||[])].join(' ').toLocaleLowerCase().includes(term);
    }).sort(compareRows);
    $('pid-matches').textContent=rows.length+' / '+productReport.rows.length+' 个商品';
    order.textContent=ascending?'升序 ↑':'降序 ↓';
    for(const h of document.querySelectorAll('.pid-table thead [data-sort]')){
      const active=sort.value===h.dataset.sort || sort.value==='actual-'+h.dataset.sort;
      if(active)h.setAttribute('aria-sort',ascending?'ascending':'descending');else h.removeAttribute('aria-sort');
    }
    for(const row of rows){
      const variants=row.variants||[];
      const tr=el('tr'), title=el('th'), link=el('a',row.pid);
      link.href='https://shopee.co.id/product/1000000001/'+row.pid;link.target='_blank';link.rel='noopener';
      const identity=el('div',undefined,'pid-identity'), info=el('div',undefined,'pid-info');
      const missing=el('span','暂无图','pid-photo missing');
      if(row.cover){
        const photo=img(row.cover, '商品 '+row.pid+' 首图');
        const zoom=button('',()=>preview(row.cover,row.name),'pid-photo');
        zoom.setAttribute('aria-label','放大商品 '+row.pid+' 首图');
        photo.addEventListener('error',()=>zoom.replaceWith(missing),{once:true});
        zoom.append(photo);identity.append(zoom);
      }else identity.append(missing);
      const removed=row.name?.includes('because of deletion');
      info.append(link,el('small',removed?'已删除商品':row.name));
      if(variants.length){
        const sku=el('details');sku.append(el('summary',variants[0]+(variants.length>1?' 等规格':'')));
        for(const v of variants.slice(1))sku.append(el('small',v));
        if(variants.length>1)info.append(sku);else info.append(el('small',variants[0]));
      }
      identity.append(info);title.append(identity);tr.append(title);
      const amount=row.actual.gmv, total=productReport.shopPlacedGmv;
      const share=Number.isFinite(amount) && total>0 ? (100*amount/total).toFixed(2)+'%' : '—';
      const contribution=el('td');contribution.dataset.label='GMV 占比';
      contribution.append(el('strong',share),el('small',amount==null?'—':'Rp '+number(amount)));
      tr.append(contribution);
      for(const {key,label} of stages){
        const td=el('td'), value=row.actual[key];td.dataset.label=key==='cart'?'加购买家':label;
        td.append(el('strong',number(value)),compareLine('昨日',value,row.yesterday?.[key]),compareLine('7 日均',value,row.avg[key]));
        tr.append(td);
      }
      const gap=row.delta==null?'—':(row.delta>0?'+':'')+average(row.delta)+' 单';
      const diagnosis=el('td',undefined,'pid-diagnosis');
      diagnosis.append(el('b',row.stage,row.delta<0?'ops-gap':''));
      diagnosis.append(el('small','较 7 日均 '+gap,row.delta<0?'ops-gap':''));
      if(row.days<7)diagnosis.append(el('small','基准 '+row.days+' / 7 天'));
      if(row.cartDown && !row.stage.includes('加购'))diagnosis.append(el('small','加购率下降'));
      const detail=el('tr',undefined,'pid-expanded'), content=el('td'), table=el('table'), head=el('tr');
      content.colSpan=7;detail.append(content);
      for(const label of ['指标','当日','近 7 天'])head.append(el('th',label));
      table.append(head);
      const measures=[['点击 / 曝光','ctr'],['加购买家 / 访客','atc'],['下单 / 点击','cvr']];
      function addMetric(label,value,baseline){
        const line=el('tr');line.append(el('th',label),el('td',value),el('td',baseline));table.append(line);
      }
      for(const [label,key] of measures)addMetric(label,percent(row.rates[key]),percent(row.reference[key]));
      addMetric('商品访客',number(row.actual.visit),average(row.avg.visit));
      addMetric('下单额（盾）',number(row.actual.gmv),average(row.avg.gmv));
      content.append(table);
      if(row.delta<0){
        for(const [label,value] of Object.entries(row.impacts))content.append(el('small',label+'影响 '+(value>0?'+':'')+average(value)+' 单'));
      }
      const toggle=button('指标明细',()=>{
        const open=!detail.isConnected;
        if(open)tr.after(detail);else detail.remove();
        toggle.setAttribute('aria-expanded',String(open));
      },'pid-more');
      toggle.setAttribute('aria-expanded','false');diagnosis.append(toggle);
      tr.append(diagnosis);tbody.append(tr);
    }
    if(!tbody.children.length){const cell=el('td',(term || scope.value!=='all')?'没有匹配的在架链接':'该日没有已确认的在架链接');cell.colSpan=7;cell.className='pid-empty';const tr=el('tr');tr.append(cell);tbody.append(tr);}
  }
  $('pid-filter').addEventListener('input',drawProducts);
  const stageFamilies = [
    ['果酸', ['90000000007','90000000008'], 500.00, '维稳'],
    ['头皮精华', ['90000000001','90000000002'], 200.00, '维稳'],
    ['发膜', ['90000000003','90000000004','90000000005','90000000006'], 250.00, '维稳'],
    ['焕亮面霜', ['90000000009','90000000010'], 50.00, '增量'],
    ['精华＋面霜套装', ['90000000011'], 80.00, '套装跟踪'],
    ['护发双件套装', ['90000000012'], 60.00, '套装跟踪']
  ];
  const usd = value => '$'+value.toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2});
  function showStageProducts(report) {
    const byId = new Map(report.rows.map(row=>[row.pid,row.actual.gmv]));
    const body = $('ops-stage-products');
    clear(body);
    for (const [name,ids,base,role] of stageFamilies) {
      const values = ids.map(id=>byId.get(id));
      const reported = values.filter(Number.isFinite);
      const amount = reported.length ? usd(reported.reduce((a,b)=>a+b,0)/18288.90) : '—';
      const tr=el('tr');
      for(const label of [name,amount+(reported.length && reported.length<ids.length?'（部分列报）':''),usd(base),role]) tr.append(el('td',label));
      body.append(tr);
    }
  }
  async function renderProducts(token,query) {
    productReport=null;
    $('pid-content').hidden=true;$('pid-download').hidden=true;
    $('pid-status').textContent='正在读取商品表现…';
    try {
      const report=await request('/api/operations/products'+query);
      if(token!==revision)return;
      showStageProducts(report);
      const sameDayRoster=report.rosterDate===report.date.replaceAll('-','');
      const unreportedLive=new Set(sameDayRoster ? report.missingListed : []);
      const rows=report.rows.filter(row=>row.status==='Normal' || (!row.status && unreportedLive.has(row.pid)));
      // A common shop denominator makes the unrounded amounts the exact sort key.
      rows.sort((a,b)=>(b.actual.gmv ?? -1)-(a.actual.gmv ?? -1) || a.pid.localeCompare(b.pid));
      productReport={...report,rows};
      $('pid-count').textContent=rows.length+' 个';
      $('pid-coverage').textContent=rows.filter(row=>!unreportedLive.has(row.pid)).length+' / '+rows.length;
      $('pid-period').textContent=report.start+' 至 '+report.end;
      $('pid-status').textContent='';
      $('pid-download').href='/api/operations/product-export'+query;$('pid-download').hidden=false;
      renderAlerts(rows);drawProducts();$('pid-content').hidden=false;
    } catch(e){if(token===revision)$('pid-status').textContent=e.message;}
  }
  async function renderDay() {
    const token = ++revision, query = '?date='+encodeURIComponent(date.value);
    if(location.hash==="#operations/ads") window.loadAdsDay(date.value);
    clear($('ops-stage-products'));
    $('ops-stage-volume').textContent='—';
    $('ops-stage-margin').textContent='待核算';
    renderBuyers(token,query);
    renderProducts(token,query);
    $('ops-detail').hidden = true;
    clear($('ops-kpis'));
    for (const id of ['ops-xlsx','ops-csv']) $(id).hidden = true;
    status.textContent = '正在读取日报…';
    try {
      const rows = await request('/api/operations/day'+query);
      if (token !== revision) return;
      const margin=rows.find(r=>r.metric==='placedGmv')?.profitReview;
      $('ops-stage-volume').textContent=Number.isFinite(margin?.avg7dGmvUsd)?usd(margin.avg7dGmvUsd):'待更新';
      if(margin && Number.isFinite(margin.lowPct) && Number.isFinite(margin.highPct)) {
        const range=margin.lowPct===margin.highPct?String(margin.lowPct):margin.lowPct+'–'+margin.highPct;
        $('ops-stage-margin').textContent=range+'%（'+margin.basis+'）';
      }
      for (const [key,label] of Object.entries(names)) {
        const card = el('article',undefined,'panel');
        card.append(el('span',label));
        metric(rows.find(r=>r.group==='全店' && r.metric===key), card);
        $('ops-kpis').append(card);
      }
      const channels = new Map();
      for (const r of rows.filter(r=>r.group!=='全店')) {
        const key = r.group+'/'+r.name;
        if (!channels.has(key)) channels.set(key, {});
        channels.get(key)[r.metric] = r;
      }
      clear($('ops-rows'));
      for (const group of channels.values()) {
        const first = Object.values(group)[0];
        const tr = el('tr',undefined,first.group===first.name?'ops-total':'ops-child');
        tr.append(el('th', first.name));
        for (const key of ['impr','click','placed','net']) {
          const td=el('td'); metric(group[key],td); tr.append(td);
        }
        $('ops-rows').append(tr);
      }
      for (const ext of ['xlsx','csv']) {
        const link=$('ops-'+ext); link.href='/api/operations/'+ext+query;link.hidden=false;
      }
      const yesterday = new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Jakarta'}).format(new Date(Date.now()-86400000));
      const newest = date.options[0].value;
      status.textContent = newest<yesterday ? '最新已归档 '+newest+'，尚未更新至 '+yesterday : '';
      $('ops-detail').hidden=false;
    } catch (e) { if(token===revision)status.textContent=e.message; }
  }
  async function enter() {
    const selected=date.value, formerLatest=date.options[0]?.value;
    const dates=await request('/api/operations/dates');
    date.replaceChildren(...dates.map(d=>new Option(d,d)));
    if (!dates.length) {status.textContent='尚无已归档日报';return;}
    if (selected!==formerLatest && dates.includes(selected)) date.value=selected;
    await renderDay();
  }
  const crumbMap = {
    '#home': ['运营工作台', '工作台首页'],
    '#operations': ['经营分析', '店铺总览'],
    '#operations/channels': ['经营分析', '渠道表现'],
    '#operations/links': ['经营分析', '商品链接'],
    '#operations/ads': ['经营分析', '广告分析'],
    '#operations/buyers': ['经营分析', '新老客'],
    '#marketing': ['营销操作', '营销总览'],
    '#marketing/discount': ['营销操作', '价格管理', '商品折扣改价'],
    '#marketing/flash': ['营销操作', '价格管理', '闪购改价与启停'],
    '#marketing/nominate': ['营销操作', '活动报名', '商品活动提报'],
    '#marketing/cofund': ['营销操作', '活动报名', '共同出资券报名'],
    '#marketing/vouchers': ['营销操作', '活动报名', '商品满减券'],
    '#marketing/flash_exit': ['营销操作', '活动退出', '退出店铺闪购'],
    '#marketing/campaign_exit': ['营销操作', '活动退出', '退出平台大促'],
    '#marketing/live_exit': ['营销操作', '活动退出', '退出达人专属直播'],
    '#marketing/ams_rate': ['营销操作', '佣金与广告', 'AMS 公开佣金'],
    '#marketing/roas': ['营销操作', '佣金与广告', '广告目标 ROAS'],
    '#marketing/checks': ['营销操作', '巡检与记录', '营销巡检'],
    '#marketing/ams': ['营销操作', '巡检与记录', 'AMS 监控'],
    '#marketing/history': ['营销操作', '巡检与记录', '营销操作记录'],
    '#products': ['商品管理', '商品换图'],
    '#products/edit': ['商品管理', '商品换图'],
    '#products/cloud': ['商品管理', '媒体上传'],
    '#products/copy': ['商品管理', '标题与描述'],
    '#products/listing': ['商品管理', '新品上架'],
    '#products/history': ['商品管理', '执行记录']
  };
  function setDrawer(open) {
    const sb = $('wb-sidebar'), bd = $('wb-backdrop'), btn = $('wb-menu-btn');
    if (!sb) return;
    sb.classList.toggle('open', open);
    if (bd) bd.hidden = !open;
    if (btn) btn.setAttribute('aria-expanded', String(open));
  }
  function syncChrome(key) {
    const crumb = $('wb-crumb');
    if (crumb) {
      const parts = crumbMap[key] || ['运营工作台', '工作台首页'];
      crumb.replaceChildren(...parts.slice(0, -1).map(t => el('span', t)), el('b', parts[parts.length - 1]));
    }
    for (const a of document.querySelectorAll('.wb-sidebar [data-route]')) {
      const active = a.dataset.route === key;
      if (active) a.setAttribute('aria-current', 'page');
      else a.removeAttribute('aria-current');
    }
    for (const d of document.querySelectorAll('.wb-sidebar details.wb-sub')) {
      d.open = !!d.querySelector('[aria-current="page"]');
    }
    setDrawer(false);
  }
  function activeProductTab() {
    for (const key of ['edit', 'cloud', 'copy', 'listing', 'history']) {
      if ($('tab-' + key)?.classList.contains('active')) return key;
    }
    return 'edit';
  }
  function route() {
    let [area,requested]=location.hash.slice(1).split('/');
    if(area==='operations' && requested==='vouchers'){area='marketing';requested='vouchers';}
    if(!['home','products','operations','marketing'].includes(area))area='home';
    const ops=area==='operations', entering=$('operations').hidden;
    const links=document.querySelectorAll('#operations .ops-nav a');
    const view=Array.from(links).some(link=>link.dataset.view===requested)?requested:'overview';
    for(const link of links){
      if(link.dataset.view===view)link.setAttribute('aria-current','page');
      else link.removeAttribute('aria-current');
    }
    for(const panel of document.querySelectorAll('#operations [data-panel]'))panel.hidden=panel.dataset.panel!==view;
    for(const name of ['home','products','operations','marketing']){
      $(name).hidden=area!==name;
    }
    if(area==='products'&&['edit','cloud','copy','listing','history'].includes(requested))$('tab-'+requested).click();
    if(area==='marketing')window.showPromo(requested||'');
    if(ops && (entering || !date.options.length)) refreshDates();
    else if(ops && view==="ads" && date.value) window.loadAdsDay(date.value);
    const key = area === 'operations' ? (view === 'overview' ? '#operations' : '#operations/' + view)
      : area === 'products' ? '#products/' + (['edit','cloud','copy','listing','history'].includes(requested) ? requested : activeProductTab())
      : area === 'marketing' ? (requested && crumbMap['#marketing/' + requested] ? '#marketing/' + requested : '#marketing')
      : '#home';
    syncChrome(key);
  }
  let refreshing=false;
  async function refreshDates(){
    if(refreshing)return;
    refreshing=true;
    try{await enter();}catch(e){status.textContent=e.message;}finally{refreshing=false;}
  }
  date.onchange=renderDay;
  for (const area of ['home','products','operations','marketing']) {
    $('area-'+area)?.addEventListener('click', event=>{
      if(event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      if(location.hash!=='#'+area) history.pushState(null,'','#'+area);
      route();
    });
  }
  for (const key of ['edit','cloud','copy','listing','history']) {
    $('tab-' + key)?.addEventListener('click', () => {
      if (!$('products').hidden) {
        if (location.hash !== '#products/' + key) history.replaceState(null, '', '#products/' + key);
        syncChrome('#products/' + key);
      }
    });
  }
  $('wb-menu-btn')?.addEventListener('click', () => setDrawer(!$('wb-sidebar').classList.contains('open')));
  $('wb-backdrop')?.addEventListener('click', () => setDrawer(false));
  window.addEventListener('hashchange',route);
  window.addEventListener('focus',()=>{if(!$('operations').hidden)refreshDates();});
  route();
})();
