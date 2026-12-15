async function operate({kind, mode, row, expected}) {
  const original = new URL(location.href);
  const scoped = () => location.pathname === original.pathname &&
    ['id','session_id','campaign_id'].every(k=>new URL(location.href).searchParams.get(k)===original.searchParams.get(k));
  const all = (s, root=document) => Array.from(root.querySelectorAll(s));
  const visible = e => e && e.getClientRects().length && getComputedStyle(e).visibility !== 'hidden';
  const txt = e => (e?.innerText || e?.textContent || '').trim();
  const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
  function guard() {
    if (!scoped() || location.origin !== 'https://seller.shopee.co.id' ||
        txt(document.querySelector('.account-info .subaccount-name')) !== 'sample_store_id') throw Error('店铺或场次已切换');
  }
  function one(nodes, name) {
    if (nodes.length !== 1) throw Error(name+'匹配到 '+nodes.length+' 项');
    return nodes[0];
  }
  async function wait(fn, message, ms=8000) {
    const end=Date.now()+ms;
    do {guard();const v=fn();if(v)return v;await sleep(200);} while(Date.now()<end);
    throw Error(message);
  }
  function click(e) {
    guard();
    if (!visible(e) || e.disabled || e.getAttribute('aria-disabled')==='true') throw Error('目标控件不可用');
    if(e.click)e.click();else e.dispatchEvent(new MouseEvent('click',{bubbles:true}));
  }
  function buttons(label, root=document) {
    return all('button,[role=button]',root).filter(e=>visible(e)&&txt(e)===label&&!e.disabled);
  }
  function byText(label,root=document) {
    return all('*',root).filter(e=>!e.childElementCount&&visible(e)&&txt(e)===label);
  }
  async function press(label,root=document) {
    click(one(await wait(()=>buttons(label,root).length&&buttons(label,root),'未找到 '+label),label));
  }
  function setValue(e,value) {
    guard();if(!visible(e)||e.disabled||e.readOnly)throw Error('输入框不可编辑');
    e.focus();Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(e,String(value));
    for(const type of ['input','change'])e.dispatchEvent(new Event(type,{bubbles:true}));
    e.blur();
  }
  const number = s=>Number(String(s).replace(/[^\d]/g,''));
  const decimal = s=>Number(String(s).trim().replace('%','').replace(',','.'));
  const verified = {status:'已核验'};
  const reloadResult = {status:'已提交，待回读',verify:true};
  const plan = (value,done=false)=>({...value,status:done?'已是目标状态':'待执行'});
  const sid=location.pathname.split('/').pop();
  function compare(snapshot) {
    if(JSON.stringify(snapshot)!==JSON.stringify(expected))throw Error('当前值与预览不一致');
  }
  // Read the list response from the current authenticated detail page, including subsequent pages.
  async function api(name, params, body) {
    const sample = await wait(()=>performance.getEntriesByType('resource').find(e=>new URL(e.name).pathname.endsWith('/'+name+'/')),'未载入 '+name);
    guard();const u=new URL(sample.name);
    if(u.origin!==location.origin)throw Error('账号数据来源不符');
    for(const [k,v] of Object.entries(params))u.searchParams.set(k,String(v));
    const response=await fetch(u,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{});
    const data=await response.json();
    if(!response.ok || data.error || data.code || !data.data)throw Error(data.error_msg||data.message||'后台数据读取失败');
    return data.data;
  }
  async function activeRows(find, nextSelector) {
    for(let page=0;page<200;page++){
      const found=find();if(found)return found;
      const next=all(nextSelector).find(e=>visible(e)&&!e.disabled&&!e.classList.contains('disabled')&&!e.classList.contains('eds-button--disabled')&&e.getAttribute('aria-disabled')!=='true');
      if(!next)return null;
      const before=document.querySelector('tbody')?.innerText||document.body.innerText;
      click(next);await wait(()=>(document.querySelector('tbody')?.innerText||document.body.innerText)!==before,'分页未更新',4000);
    }
    throw Error('列表分页未完成');
  }

  if(mode==='choices'){
    if(kind==='live_exit'){
      await wait(()=>document.querySelector('tr[data-row-key]')||/No Data|No Promotion Found/i.test(document.body.innerText),'直播活动列表未就绪');
      const options=[];
      await activeRows(()=>{
        for(const r of all('tr[data-row-key]')){
          if(r.innerText.includes('Ongoing')&&r.innerText.includes('Exclusive Streamer Promotion'))
            options.push({value:r.dataset.rowKey,label:txt(r.cells[3])});
        }
        return null;
      },'.eds-react-pagination-pager__button-next');
      return options;
    }
    if(kind==='ams'||kind==='roas'){
      const selector=kind==='ams'?'table tbody tr':'[data-testid^="ads-list-campaign-roi-edit-popover-"]';
      await wait(()=>document.querySelector(selector),'列表未载入');
      return all(selector).map(e=>{
        if(kind==='ams'){const id=txt(e.cells?.[1]).match(/Product id:\s*(\d+)/i)?.[1];return id&&{value:id,label:txt(e.cells[1]).split('\n')[0]};}
        const id=e.dataset.testid.split('-').pop();return {value:id,label:txt(e.closest('tr')?.querySelector('a'))||id};
      }).filter(Boolean);
    }
    const sample=await wait(()=>performance.getEntriesByType('resource').find(e=>new URL(e.name).pathname==='/api/mkt/cmt/get_landing_page_campaign_list'),'活动列表未载入');
    async function campaignRead(path,body){
      guard();const u=new URL(sample.name);u.pathname='/api/mkt/cmt/'+path;
      const data=await (await fetch(u,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})).json();
      if(data.code!==0)throw Error(data.msg||'活动场次读取失败');return data.data||{};
    }
    const campaigns=new Map(), sessions=new Map();
    for(let offset=0;;offset+=10){
      const data=await campaignRead('get_landing_page_campaign_list',{campaign_scene:['CAMPAIGN_SCENE_BIG_CAMPAIGN'],view_flag:kind==='campaign_exit'?2:1,pagination:{offset,limit:10,sort_type:9},sc_page:offset?2:0});
      for(const c of data.list||[])if(c.id!=='0'&&c.url?.includes('/cmt-product/campaign/'))campaigns.set(c.id,c);
      if(offset+10>=data.pagination?.total_cnt||!data.list?.length)break;
    }
    const now=Date.now()/1000;
    for(const c of campaigns.values()){
      const d=await campaignRead('commonscene/get_session_list',{campaign_id:c.id,view_type:0,session_type:0,mechanic_label_ids:[]});
      for(const g of [d.general,...(d.list||[])].filter(Boolean)){
        for(const session of g[kind==='cofund'?'voucher_session':'product_session']||[]){
          if(kind==='cofund'&&!/co[ -]?fund/i.test(session.session_name+' '+session.description))continue;
          if(kind==='campaign_exit'?session.session_end_time<now:(session.nomination_end_time<now||session.nomination_start_time>now))continue;
          const value=(kind==='cofund'?session.campaign_id:c.id)+'/'+session.session_id;
          sessions.set(value,{value,label:session.session_name});
        }
      }
    }
    return [...sessions.values()];
  }

  async function prices() {
    const flash=kind==='flash'||kind==='flash_exit';
    let entries=[],products=[],models=[];
    for(let offset=0;offset<10000;offset+=50){
      const data=flash ? await api('get_shop_flash_sale_item',{flash_sale_id:sid,offset,limit:50}) :
        await api('get_discount_items_aggregated',{}, {promotion_id:Number(sid),offset,limit:50});
      const batch=flash?data.items:data.discount_item_list;
      entries.push(...batch);products.push(...data.item_info);models.push(...(data.model_info||[]));
      const n=data.item_info.length;
      if(flash ? offset+n>=data.total_count || n<50 : n<50)break;
      if(!batch.length)throw Error('商品清单分页不完整');
    }
    const product=products.find(p=>String(p.itemid??p.item_id)===row.pid);
    if(kind==='flash_exit'){
      const ids=[...new Set(products.map(p=>String(p.itemid)))].sort();
      return {product,ids,snapshot:plan({name:product?.name||row.pid,present:!!product,ids},!product)};
    }
    const e=entries.find(r=>String(r.item_id)===row.pid&&String(r.model_id)===row.vid);
    if(!e)return {snapshot:{status:'本场无此变体',pid:row.pid,vid:row.vid}};
    const price=flash?e.input_promotion_price:e.promotion_price/100000;
    const on=Boolean(e.status);
    const snapshot=plan({name:product?.name||row.pid,price,enabled:on,stock:flash?e.stock:e.promotion_stock,
                         limit:flash?e.purchase_limit:e.user_item_limit},price===row.price&&(!flash||row.switch==='keep'||on===(row.switch==='on')));
    const sameName = new Set(products.filter(p=>p.name===product?.name).map(p=>String(p.itemid??p.item_id)));
    if(sameName.size!==1)throw Error('同场存在同名商品，无法唯一定位');
    const variation=models.find(m=>String(m.item_id)===row.pid)?.models?.find(m=>String(m.model_id)===row.vid)?.name||'';
    return {snapshot,product,variation};
  }
  if(['discount','flash','flash_exit'].includes(kind)){
    const {snapshot,product,variation,ids}=await prices();
    if(mode==='preview')return snapshot;
    if(mode==='verify'){
      const ok=kind==='flash_exit' ? !snapshot.present && JSON.stringify(ids)===JSON.stringify(expected.ids.filter(id=>id!==row.pid)) :
        snapshot.price===row.price && snapshot.stock===expected.stock && snapshot.limit===expected.limit &&
        snapshot.enabled===(kind==='flash'&&row.switch!=='keep'?row.switch==='on':expected.enabled);
      return {status:ok?'已核验':'回读不一致',actual:snapshot};
    }
    compare(snapshot);
    if(!product)throw Error('目标商品未列报');
    if(kind==='discount'){
      await press('Edit Discount Promotion');
      const pick=()=>all('.discount-item-component').filter(p=>txt(p.querySelector('.info .name .ellipsis-content'))===snapshot.name.trim())
        .flatMap(p=>all('.discount-edit-item-model-component',p)).filter(m=>txt(m.querySelector('.item-variation .ellipsis-content'))===variation.trim());
      await wait(()=>document.querySelector('.discount-edit-item-model-component'),'折扣编辑页未就绪');
      const matches=await activeRows(()=>pick().length&&pick(),'.eds-pager__button-next,.eds-pagination__button-next');
      const field=one(matches||[],'商品与规格').querySelector('.currency-input input');
      if(number(field.value)!==snapshot.price)throw Error('原折扣价已变化');
      setValue(field,row.price);
      if(number(field.value)!==row.price)throw Error('折扣价未录入');
    } else {
      const edit=all('button').filter(e=>visible(e)&&txt(e).startsWith("Edit Shop"));
      if(edit.length)click(one(edit,'编辑闪购'));
      await wait(()=>document.querySelector('.table-card.edit-mode'),'闪购当前不可编辑');
      if(kind==='flash_exit'){
        const card=one(all('.table-card.edit-mode').filter(p=>txt(p.querySelector('.name .ellipsis-content'))===product.name.trim()),'目标闪购商品');
        click(card.querySelector('button.action-del'));
        await press('Delete');
        await wait(()=>!card.isConnected,'商品仍在编辑清单内');
      }else{
        const model=one(all('.inner-row[data-model-id="'+row.vid+'"]'),'目标变体');
        const input=model.querySelector('.currency-input input'),sw=model.querySelector('.eds-switch');
        if(number(input.value)!==snapshot.price||sw.classList.contains('eds-switch--open')!==snapshot.enabled)throw Error('页面价格或开关与预览不符');
        if(row.price!==snapshot.price)setValue(input,row.price);
        if(row.switch!=='keep'&&snapshot.enabled!==(row.switch==='on'))click(sw);
        if(number(input.value)!==row.price)throw Error('价格未保留');
      }
    }
    await press('Confirm');await sleep(850);
    return reloadResult;
  }

  if(kind==='ams'||kind==='roas'){
    let current,edit,cell;
    if(kind==='ams'){
      const find=()=>all('table tbody tr').find(r=>txt(r.cells[1]).match(/Product id:\s*(\d+)/i)?.[1]===row.id);
      await wait(()=>all('table tbody tr').some(r=>/Product id:/i.test(txt(r.cells[1]))),'公开佣金列表未载入');
      let r=find(),count=0;
      for(let i=0;!r&&i<60;i++){
        const n=all('table tbody tr').length;
        window.scrollTo(0,document.documentElement.scrollHeight);window.dispatchEvent(new Event('scroll'));await sleep(400);
        r=find();count=n===all('table tbody tr').length?count+1:0;if(count>=4)break;
      }
      if(!r||txt(r.cells[2])!=='Ongoing')throw Error('未找到此 PID 的进行中公开佣金');
      cell=r.cells[3];current=decimal(txt(cell));edit=cell.querySelector('use.edit_transparent')?.parentElement;
    }else{
      const sel='[data-testid="ads-list-campaign-roi-edit-popover-'+row.id+'"]';
      await wait(()=>document.querySelector('[data-testid^="ads-list-campaign-roi-edit-popover-"]'),'广告计划未载入');
      cell=await activeRows(()=>document.querySelector(sel),'.eds-pager__button-next,.eds-pagination__button-next,.eds-react-pagination-pager__button-next');
      if(!cell)throw Error('未找到此广告计划的目标 ROAS');
      current=decimal(txt(cell.querySelector('.roi-value')||cell));edit=cell.querySelector('.roi-edit-popover-container');
    }
    if(!Number.isFinite(current)||current<=0)throw Error('当前值无法核实');
    const snapshot=plan({current},current===row.value);
    if(mode==='preview')return snapshot;
    if(mode==='verify')return {status:current===row.value?'已核验':'回读不一致',actual:current};
    compare(snapshot);
    if(kind==='roas'&&edit)edit.dispatchEvent(new MouseEvent('mouseenter',{bubbles:true}));
    click(kind==='roas'?edit?.querySelector('i')||edit:edit);
    if(kind==='ams'){
      await wait(()=>buttons('Save').length,'佣金编辑框未打开');
      const customize=one(byText('Customize').filter(e=>!e.closest('table')),'自定义佣金');
      click(customize);
      const field=await wait(()=>all('input[placeholder="Input"]').find(e=>visible(e)&&!e.disabled&&e.closest('[class*=CommissionEditModal]')),'未找到商家佣金输入框');
      if(!document.body.innerText.includes('Your comm'))throw Error('无法确认商家出资栏');
      setValue(field,row.value);
      if(decimal(field.value)!==row.value||decimal(txt(cell))!==current)throw Error('佣金与预览不符');
      await press('Save');
    }else{
      const label=await wait(()=>all('label').find(e=>visible(e)&&/Set a value/i.test(txt(e))&&e.querySelector('input[type=text]')),'ROAS 输入框未打开');
      click(label);const field=label.querySelector('input[type=text]');setValue(field,row.value);
      if(decimal(field.value)!==row.value||!label.querySelector('input[type=radio]')?.checked)throw Error('目标 ROAS 未选中');
      await press('Confirm');
    }
    await sleep(650);return reloadResult;
  }

  if(kind==='live_exit'){
    const read=()=>{
      const m=document.body.innerText.match(/(\d+)\/\d+ product\(s\) in total/i);
      if(!m)return null;
      const rows=all('tr').filter(r=>/Product ID:\s*\d+/.test(txt(r))&&!r.querySelector('tr'));
      const ids=rows.map(r=>txt(r).match(/Product ID:\s*(\d+)/)[1]).sort();
      return ids.length===Number(m[1]) ? {ids,r:rows.find(r=>txt(r).match(/Product ID:\s*(\d+)/)[1]===row.pid)} : null;
    };
    await wait(()=>buttons('Edit').length||/Expired|Ended/.test(txt(document.querySelector('main'))),'直播详情未就绪');
    const id=Number(original.searchParams.get('id'));
    const online=[];
    for(let offset=0;;offset+=20){
      const data=await api('exclusive/get_items',{}, {promotion_id:id,offset,limit:20});
      for(const item of data.items||[]){
        if(String(item.shop_id)!=='1000000001')throw Error('直播商品店铺不符');
        online.push(String(item.item_id));
      }
      if(online.length===data.total_item_count)break;
      if(!data.items?.length||online.length>data.total_item_count)throw Error('直播商品分页不完整');
    }
    const ids=online.sort(),r=ids.includes(row.pid);
    if(mode==='apply')await wait(()=>JSON.stringify(read()?.ids)===JSON.stringify(ids),'直播页面与活动清单不一致');
    const snapshot=plan({ids,present:!!r},!r);
    if(mode==='preview')return snapshot;
    if(mode==='verify')return {status:JSON.stringify(ids)===JSON.stringify(expected.ids.filter(id=>id!==row.pid))?'已核验':'回读不一致',ids};
    compare(snapshot);await press('Edit');
    const target=await wait(()=>read()?.r,'未找到目标 PID');await press('Delete',target);
    const dlg=await wait(()=>all('[role=dialog],.eds-react-modal').find(e=>visible(e)&&txt(e).includes('delete this product')),'未出现商品移除确认');
    await press('Delete',dlg);
    await wait(()=>JSON.stringify(read()?.ids)===JSON.stringify(ids.filter(id=>id!==row.pid)),'其他商品清单发生变化');
    await press('Confirm');await sleep(700);return reloadResult;
  }

  if(kind==='campaign_exit'){
    const tab=await wait(()=>all('[role=tab]').find(e=>/^Nominated\s*\(\d+\)/i.test(txt(e))),'已提报列表未就绪');
    if(tab.getAttribute('aria-selected')!=='true')click(tab);
    const total=Number(txt(tab).match(/\((\d+)\)/)[1]);
    const get=()=>all('tr[data-row-key]').find(r=>Array.from(r.cells).some(c=>txt(c)===row.pid));
    if(total)await wait(()=>all('tr[data-row-key]').some(r=>Array.from(r.cells).some(c=>/^\d{6,16}$/.test(txt(c)))),'已报名商品未载入');
    const r=total?await activeRows(get,'.eds-react-pagination-pager__button-next'):null;
    const direct=r&&byText('Withdraw',r).length===1;
    const snapshot=plan({present:!!r,method:r?(direct?'直接撤回':'缺货退出申请'):'未报名'},!r);
    if(r&&!direct&&row.exitMode!=='stock')snapshot.status='需申请退出';
    if(mode==='preview')return snapshot;
    if(mode==='verify')return {status:!r?'已核验':'仍在场次中'};
    compare(snapshot);
    if(direct){
      click(one(byText('Withdraw',r),'撤回'));const dlg=await wait(()=>all('[role=dialog],.eds-react-modal').find(e=>visible(e)&&txt(e).includes('Withdraw Alert')),'未出现撤回确认');
      await press('Confirm',dlg);await sleep(600);return reloadResult;
    }
    if(row.exitMode!=='stock')throw Error('本次只允许直接撤回');
    await press('Other Operation');click(one(await wait(()=>byText('Opt-out products').length&&byText('Opt-out products'),'场次不支持退出申请'),'退出入口'));
    await wait(()=>document.body.innerText.includes('Opt-out Selected'),'退出申请页未就绪');
    const p=await activeRows(get,'.eds-react-pagination-pager__button-next');
    if(!p)throw Error('退出页未找到目标商品');
    const boxes=all('tr[data-row-key] input[type=checkbox]',p.nextElementSibling||p);
    if(!boxes.length||boxes.some(b=>b.disabled)||document.querySelector('input[type=checkbox]:checked'))throw Error('可退出规格或勾选状态不明确');
    for(const b of boxes){guard();b.click();}
    const selected=new Set([p,...boxes.map(b=>b.closest('tr'))]);
    if(all('input[type=checkbox]:checked').some(b=>!selected.has(b.closest('tr'))))throw Error('出现额外勾选项');
    await press('Opt-out Selected('+boxes.length+')');
    const picker=await wait(()=>byText('Select Reason').length&&byText('Select Reason'),'未找到退出原因选择框');click(one(picker,'原因'));
    const reason=await wait(()=>byText('Out of stock').length&&byText('Out of stock'),'未找到缺货原因');click(one(reason,'缺货原因'));
    await press('Confirm');
    await wait(()=>document.body.innerText.includes('Opt-out Request Raised'),'未收到退出申请回执');
    const detail=document.body.innerText.split('Opt-out Request Raised').pop().trim().slice(0,320);
    const failed=detail.match(/(\d+) variations? failed/i);
    return {status:failed&&Number(failed[1])>0?'部分退出申请失败':'已申请，待审核',detail};
  }

  if(kind==='nominate'){
    await wait(()=>document.body.innerText.includes('Session Nominate'),'场次未载入');
    const closed=/Nomination period has ended|Nomination Ended on/i.test(document.body.innerText);
    if(mode==='export'){
      if(closed)throw Error('该场报名已结束');
      await press('Submit by Excel');
      const download=await wait(()=>all('button').find(e=>visible(e)&&/Download Eligible Products/i.test(txt(e))),'无法下载可报商品清单');
      click(download);await press('Download');return true;
    }
    const lookup=async()=>{
      const tab=await wait(()=>all('[role=tab]').find(t=>/^Nominated\s*\(\d+\)/.test(txt(t))),'未找到已报名清单');
      if(tab.getAttribute('aria-selected')!=='true')click(tab);
      const count=Number(txt(tab).match(/\((\d+)\)/)[1]);
      if(!count)return [];
      await wait(()=>document.querySelector('tr[data-row-key]'),'已提报商品尚未载入');
      const found=[];
      await activeRows(()=>{
        for(const prod of row.products){
          const r=all('tr[data-row-key]').find(t=>Array.from(t.cells).some(c=>txt(c)===prod.pid));
          const m=r?.nextElementSibling?.querySelector('tr[data-row-key^="'+prod.vid+'_"]');
          if(m)found.push({pid:prod.pid,vid:prod.vid,price:txt(m.cells[1]),platform:txt(m.cells[5])});
        }
        return null;
      },'.eds-react-pagination-pager__button-next');
      return found;
    };
    const found=await lookup();
    if(mode==='verify'){
      const approved=found.filter(r=>/approved/i.test(r.platform)&&row.products.some(p=>p.vid===r.vid&&p.price===number(r.price)));
      return {status:approved.length===row.products.length?'已获批':found.length?'部分列报，详见回执':'待核对审核',rows:found};
    }
    const snapshot={count:row.products.length,status:closed?'报名已结束':found.length?'含已报名规格，请移除后重新核对':'待执行',existing:found};
    if(mode==='preview')return snapshot;
    compare(snapshot);if(snapshot.status!=='待执行')throw Error(snapshot.status);
    await press('Submit by Excel');
    const input=await wait(()=>{
      const dialogs=all('[role=dialog],.eds-react-modal').filter(visible);
      const fields=dialogs.flatMap(d=>all('input[type=file]',d));
      if(fields.length)return one([...new Set(fields)],'提报文件控件');
      const global=all('input[type=file]');return global.length===1&&global[0];
    },'找不到本场提报文件控件');
    const dt=new DataTransfer();
    dt.items.add(new File([Uint8Array.from(atob(row.file),c=>c.charCodeAt(0))],sid+'.xlsx',{type:'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'}));
    guard();input.files=dt.files;input.dispatchEvent(new Event('change',{bubbles:true}));
    const receipt=await wait(()=>all('[role=dialog],.eds-react-modal,.eds-react-toast').filter(visible).map(txt).find(t=>/nominate successfully|nominated successfully|nominate failed|failed to nominate|download failed list|view nomination details/i.test(t)),'未取得平台上传回执',27000);
    return {status:/fail/i.test(receipt)?'平台有退回，请核对明细':'已提交，待核对审核',detail:receipt.slice(-700),verify:true};
  }

  if(kind==='cofund'){
    await wait(()=>/Nominate Voucher|Nominated Voucher/i.test(document.body.innerText),'本店无此券场次');
    await wait(()=>buttons('Nominate').length||/SVC-\d+|system error|Nomination period has ended|Nominated Voucher List/i.test(document.body.innerText),'券场次明细未载入');
    const already=/SVC-\d+/.test(document.body.innerText);
    const existing=()=>[...new Set(all('tr').filter(r=>/SVC-\d+/.test(txt(r))).map(txt))];
    if(mode==='verify'){
      const rows=existing();
      const approved=row.rates.every(rate=>rows.some(r=>new RegExp('(?:^|[^0-9.])'+String(rate).replace('.','\\.')+'\\s*%').test(r)&&/Approved/i.test(r)));
      return {status:approved?'已获批':already?'已提名，请核对券明细':'未找到提名回执',detail:rows.join('\n').slice(0,700)};
    }
    const budget=all('input').filter(i=>visible(i)&&['number','text'].includes(i.type)&&!i.disabled);
    const rates=row.rates.map(v=>byText(v+'% Off'));
    const minimum=budget.length===1 && budget[0].placeholder.match(/>=\s*([\d.,]+)/);
    if(minimum&&row.budget<number(minimum[1]))return {status:'低于本场最低预算',minimum:number(minimum[1])};
    const snapshot={budget:row.budget,rates:row.rates,status:already?'已有券提名':budget.length===1&&rates.every(x=>x.length===1)?'待执行':'本场不可报名'};
    if(mode==='preview')return snapshot;
    compare(snapshot);if(snapshot.status!=='待执行')throw Error(snapshot.status);
    setValue(budget[0],row.budget);
    function option(label){
      let e=label;
      for(let i=0;e&&i<7;i++,e=e.parentElement){
        const boxes=all('input[type=checkbox]',e);
        if(boxes.length===1)return boxes[0];
        const prev=e.previousElementSibling;
        if(prev?.querySelector('input[type=checkbox]'))return prev.querySelector('input[type=checkbox]');
      }
      throw Error('无法定位目标券档');
    }
    const boxes=rates.map(group=>option(group[0]));
    if(new Set(boxes).size!==boxes.length)throw Error('券档与复选框无法一一匹配');
    for(const b of boxes)if(!b.checked){guard();b.click();}
    if(all('input[type=checkbox]:checked').some(b=>!boxes.includes(b))||boxes.some(b=>!b.checked)||number(budget[0].value)!==row.budget||
       !document.body.innerText.includes('Buyers can use this voucher for all products'))throw Error('预算、券档或适用商品与预览不符');
    await press('Nominate');
    const note=await wait(()=>all('[role=dialog],.eds-react-modal,.eds-react-toast,.eds-react-message').filter(visible).map(txt).find(t=>/success|failed|confirm/i.test(t)),'请核对平台提名回执');
    if(/confirm/i.test(note)&&!/success/i.test(note)){
      const dlg=one(all('[role=dialog],.eds-react-modal').filter(e=>visible(e)&&txt(e)===note),'报名确认');
      await press('Confirm',dlg);await sleep(800);
    }else if(/failed/i.test(note))throw Error(note);
    return reloadResult;
  }
  throw Error('未知营销操作');
}
