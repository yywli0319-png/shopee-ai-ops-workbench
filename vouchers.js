// Natural-language input is a draft. The same editable form and server-side checks apply.
(() => {
  const field = name => document.getElementById('voucher-'+name);
  const preset = [{pid:'90000000014',label:'祛痘凝胶',target:25000},
                  {pid:'90000000009',label:'焕亮面霜',target:29000}];
  let catalog = [], initialized = false, checked = null, working = false;
  const today = () => new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Jakarta'}).format(new Date());
  function shifted(day, count) {
    const d=new Date(day+'T12:00:00Z'); d.setUTCDate(d.getUTCDate()+count);
    return d.toISOString().slice(0,10);
  }
  const lastDay = day => new Date(Date.UTC(+day.slice(0,4),+day.slice(5,7),0,12)).toISOString().slice(0,10);
  const pad = n => String(n).padStart(2,'0');
  function chinese(s) {
    const a='零一二三四五六七八九';
    s=s.replaceAll('两','二');
    if(s.includes('十')) {const [l,r]=s.split('十');return (l?a.indexOf(l):1)*10+(r?a.indexOf(r):0);}
    return Number([...s].map(x=>a.indexOf(x)).join(''));
  }
  function draft(raw, options, base) {
    let s=raw.replace(/(?<!\d)\d{1,3}(?:,\d{3})+(?!\d)/g,n=>n.replaceAll(',','')).normalize('NFKC').replaceAll('：',':')
      .replace(/(\d)\.(\d{3})(?=\D|$)/g,'$1$2')
      .replace(/[零一二两三四五六七八九十]+(?=点|时|分|张|次|天|万|千|月|号|日)/g,chinese)
      .replace(/(?:Rp|印尼盾|卢比|盾)/gi,'').trim();
    if(/北京时间|新加坡时间|UTC(?!\+7)|GMT(?!\+7)|百分|[%折]|每人(?:限用|限领)?[2-9]|每周|周[一二三四五六日末]|工作日|无上限/.test(s))
      throw Error('这段描述包含未支持的规则。请改用雅加达时间、连续日期和固定金额，或手工填写。');
    if (/(?:总共|合计|一共|累计|总计|总量|总额度)[^，,。；;]{0,12}(?:张|次)/.test(s))
      throw Error('请把总额度换算成每款每场的使用次数，再解析。');
    s=s.replace(/每(?:位)?(?:买家|人)(?:每券|每张)?(?:限领|限用|限购)?\s*(?:1|一)\s*(?:张|次)/g,'');
    const y=+base.slice(0,4), m=+base.slice(5,7);
    function makeDate(year,month,day) {
      const iso=[year,pad(month),pad(day)].join('-'), t=new Date(iso+'T12:00:00Z');
      if(isNaN(t)||t.toISOString().slice(0,10)!==iso)throw Error('日期无效');
      return iso;
    }
    let dates=[];
    s=s.replace(/(\d{4})-(\d{1,2})-(\d{1,2})/g,(_,yy,mm,dd)=>yy+'年'+mm+'月'+dd+'日');
    const pattern=/(?:(\d{4})年)?(?:(\d{1,2})月)?(\d{1,2})[日号]|(?:(\d{1,2})月)(\d{1,2})(?!\d)|今天|今晚|明天|明晚|后天|本月月底|本月底|月底/g;
    for(const hit of s.matchAll(pattern)) {
      if(/月底/.test(hit[0])) dates.push(lastDay(dates.at(-1)||base));
      else if(/今天|今晚|明天|明晚|后天/.test(hit[0]))dates.push(shifted(base,/明/.test(hit[0])?1:/后/.test(hit[0])?2:0));
      else dates.push(makeDate(+(hit[1]||dates.at(-1)?.slice(0,4)||y),+(hit[2]||hit[4]||dates.at(-1)?.slice(5,7)||m),+(hit[3]||hit[5])));
    }
    if(!dates.length || dates.length>2)throw Error('请写明一个日期或连续的起止日期，例如“明天”或“11月27日至30日”。');
    const span=s.match(/(?:连续|共)\s*(\d+)\s*天/);
    const start=dates[0],end=span?shifted(start,+span[1]-1):dates.at(-1);
    if(end<start)throw Error('末场日期早于首场日期');
    const clocks=[...s.matchAll(/(凌晨|清晨|早上|上午|中午|下午|晚上|晚间)?\s*(\d{1,2})(?::(\d{2})|[点时](?:(半)|(\d{1,2})分?)?)/g)];
    if(clocks.length!==2)throw Error('请明确开始和结束时间，例如“20:30 到 22:00”。');
    function clock(hit,index) {
      const nextMorning=index && /次日|隔天|翌日/.test(s.slice(clocks[0].index,hit.index));
      const impliedEvening=/明晚|今晚/.test(s)?'晚上':'';
      let qualifier=hit[1] || (nextMorning?'':(index && clocks[0][1]) || impliedEvening);
      if(index && !hit[1] && /晚/.test(qualifier) && +hit[2]<6 && +clocks[0][2]>=6)qualifier='凌晨';
      let h=+hit[2],min=+(hit[3]||hit[5]||(hit[4]?30:0));
      if(/下午|晚上|晚间|中午/.test(qualifier)&&h>=1&&h<12)h+=12;
      if(qualifier==='凌晨'&&h===12)h=0;
      if(h===24&&!min&&index)h=0;
      if(h>23||min>59)throw Error('时间无效');
      return pad(h)+':'+pad(min);
    }
    const unique = [...new Map([...preset,...options].map(p=>[p.pid,p])).values()];
    let refs = [...s.matchAll(/(?<!\d)\d{7,16}(?!\d)/g)].map(h=>({pid:h[0],index:h.index,end:h.index+h[0].length}));
    for(const p of unique){
      const names=[p.label,p.title,...preset.filter(x=>x.pid===p.pid).map(x=>x.label)].filter(Boolean);
      if(p.pid==='90000000009')names.push('焕亮面霜','焕亮保湿面霜');
      for(const name of names) {
        const i=s.toLowerCase().indexOf(name.toLowerCase());
        if(i<0)continue;
        if(unique.some(other=>other.pid!==p.pid && (other.label===name || other.title===name)))throw Error('商品名对应多个链接，请改用 PID');
        if(!refs.some(r=>r.pid===p.pid))refs.push({pid:p.pid,index:i,end:i+name.length});
        break;
      }
    }
    refs.sort((a,b)=>a.index-b.index);
    if(!refs.length)throw Error('未识别到商品。请填写商品 PID 或目录中可唯一识别的名称。');
    const amount='([0-9]+(?:\\.[0-9]+)?[万千kK]?)';
    function money(v){return Number(v.replace(/[万千kK]/g,''))*(v.endsWith('万')?10000:/[千kK]$/.test(v)?1000:1);}
    const fixed=new RegExp('满\\s*'+amount+'\\s*(?:立减|减)\\s*'+amount,'g');
    const target=new RegExp('(?:券后(?:价)?|到手(?:价)?|目标价)\\s*(?:为|到)?\\s*'+amount,'g');
    const rules=[...[...s.matchAll(fixed)].map(h=>({index:h.index,mode:'fixed',minimum:money(h[1]),discount:money(h[2])})),
                 ...[...s.matchAll(target)].map(h=>({index:h.index,mode:'target',target:money(h[1])}))];
    const quantities=[...s.matchAll(/(\d+)\s*(?:张|次)/g)];
    if(quantities.length===0)throw Error('请写明每款每场用量，例如“每款每天25张”。');
    function selectRule(entries,ref,i,label){
      if(entries.length===1)return entries[0];
      let hits=entries.filter(x=>x.index>=ref.end&&x.index<(refs[i+1]?.index??Infinity));
      if(hits.length!==1 || entries.length!==refs.length)throw Error(label+'无法匹配到具体商品，请逐款填写。');
      return hits[0];
    }
    const products=refs.map((ref,i)=>{
      const rule=selectRule(rules,ref,i,'满减金额'), q=selectRule(quantities,ref,i,'券量');
      return {...rule,pid:ref.pid,quantity:Number(q[1])};
    });
    return {start,end,fromTime:clock(clocks[0],0),toTime:clock(clocks[1],1),products};
  }
  function invalidate(){
    checked=null; field('apply').disabled=true; field('results').hidden=true;
    field('message').textContent='';
  }
  function addRow(config={}){
    const area=el('div',undefined,'ops-controls'), inputs={};
    function input(key,label,value,type='text'){
      const tag=el('label',label+' '), node=el('input');
      node.type=type;node.value=value??'';node.dataset.key=key;
      if(type==='number'){node.min=key==='minimum'?'0':'1';node.step='1';}
      else {node.setAttribute('list','voucher-catalog');node.size=18;node.placeholder='选择或输入 PID';}
      tag.append(node);area.append(tag);inputs[key]=node;
    }
    input('pid','商品 PID',config.pid);
    const mode=el('select');mode.dataset.key='mode';mode.setAttribute('aria-label','金额设置方式');
    mode.add(new Option('固定满减','fixed'));mode.add(new Option('按 1pcs 券后价','target'));
    mode.value=config.mode||'fixed';area.append(mode);
    input('minimum','满 Rp',config.minimum,'number');input('discount','减 Rp',config.discount,'number');
    input('target','券后 Rp',config.target,'number');input('quantity','每场次数',config.quantity,'number');
    const show=()=>{for(const k of ['minimum','discount','target'])inputs[k].parentNode.hidden=(k==='target')!==(mode.value==='target');};
    show();mode.onchange=show;
    area.append(button('移除',()=>{area.remove();invalidate()}));field('items').append(area);
  }
  function populate(value){
    invalidate();for(const [key,prop] of [['start','start'],['end','end'],['from','fromTime'],['to','toTime']])field(key).value=value[prop];
    field('items').replaceChildren();value.products.forEach(addRow);
  }
  function config(){
    const products=[...field('items').children].map(row=>{
      const r={};for(const e of row.querySelectorAll('[data-key]'))r[e.dataset.key]=e.type==='number'?(e.value===''?null:Number(e.value)):e.value.trim();
      return r;
    });
    return {start:field('start').value,end:field('end').value,fromTime:field('from').value,toTime:field('to').value,products};
  }
  async function run(publish){
    if(working || (publish&&!checked))return;
    const data=config(), previous=checked;
    if(publish&&!confirm('将按预览创建待建商品券。每张券覆盖对应商品链接的全部规格。继续？'))return;
    working=true;
    const section=field('items').closest('section');
    for(const e of section.querySelectorAll('button,input,textarea,select'))e.disabled=true;
    field('message').textContent=publish?'正在逐张提交并回读 Shopee…':'正在核对 C 店在架商品、售价和已有券…';
    checked=null;
    try {
      const result=await request('/api/action',{...data,action:publish?'voucher-create':'voucher-preview',preview:previous});
      const body=field('rows');body.replaceChildren();
      for(const v of result.rows){
        const tr=el('tr'), price=v.price===null||v.price<v.minimum||v.discount>=v.price?'—':'Rp'+(v.price-v.discount).toLocaleString();
        for(const value of [v.date+' '+v.fromTime+' – '+(v.endDate!==v.date?'次日 ':'')+v.toTime,v.label+' / '+v.pid,
          v.minimum.toLocaleString()+' 减 '+v.discount.toLocaleString(),price,v.quantity,v.onlineCode||v.code,v.status])tr.append(el('td',value));
        body.append(tr);
      }
      field('results').hidden=false;
      const pending=result.rows.filter(v=>v.status==='待创建').length;
      if(!publish && pending && result.rows.every(v=>['待创建','已核验'].includes(v.status)))checked=result.preview;
      field('message').textContent='共 '+result.rows.length+' 张，已核验 '+result.rows.filter(v=>v.status.includes('核验')).length+' 张，待创建 '+pending+' 张。'+(publish&&pending?'请重新核对后继续。':'');
    }catch(e){field('message').textContent=e.message+'。可重新核对后台查看当前状态。';}
    finally{working=false;for(const e of section.querySelectorAll('button,input,textarea,select'))e.disabled=false;field('apply').disabled=!checked;}
  }
  window.initVoucherPanel=async()=>{
    if(initialized)return;
    initialized=true;
    const next=shifted(today(),1);field('start').value=next;field('end').value=next;addRow();
    field('add').onclick=()=>{invalidate();addRow();};
    field('nov').onclick=()=>{populate({start:'2026-11-27',end:'2026-11-30',fromTime:'00:00',toTime:'01:00',
      products:preset.map(p=>({...p,mode:'target',quantity:25}))});field('interpret').textContent='已载入原活动，可核对 8 张平台券。';};
    field('parse').onclick=()=>{try{populate(draft(field('language').value,catalog,today()));field('interpret').textContent='已填入表单，请核对商品、日期、时段、金额和券量。';}
      catch(e){invalidate();field('interpret').textContent=e.message;}};
    field('check').onclick=()=>run(false);field('apply').onclick=()=>run(true);
    field('items').closest('section').addEventListener('input',invalidate);
    try{catalog=await request('/api/voucher-products');for(const p of catalog)field('catalog').append(new Option((p.label||p.title)+' · '+p.pid,p.pid));}
    catch(e){field('interpret').textContent='商品目录未就绪，仍可输入 PID。';}
  };
})();
