"""Read displayed C-store campaign history and hourly chart points in Jakarta time."""
import json
import re
import subprocess
import time
from datetime import datetime, timedelta
from urllib.parse import urlencode
from ads import ROOT, ZONE, atomic, plan_row, table, pid_jxa

HOST='https://seller.shopee.co.id'
HOME=HOST+'/portal/marketing/pas/index'
IDENTITY="document.querySelector('.account-info .subaccount-name')?.textContent.trim()==='sample_store_id'"

def jxa(code):
    p=subprocess.run(['osascript','-l','JavaScript','-'],input=pid_jxa(code),text=True,capture_output=True,timeout=30)
    if p.returncode:raise RuntimeError(p.stderr.strip())
    return p.stdout.strip()

def query(day):
    start=int(datetime.combine(day,datetime.min.time(),ZONE).timestamp())
    return urlencode(dict(group='custom',**{'from':start,'to':start+86399}))

def wait(fn,seconds=14):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        v=fn()
        if v:return v
        time.sleep(.3)
    raise RuntimeError('广告页面未就绪')

class Browser:
    def __init__(self,day):
        ids=json.loads(jxa("JSON.stringify(openStorePage("+json.dumps(HOME+'?type=new_cpc_homepage&'+query(day))+").ids)"))
        self.ids=json.dumps(ids)
    def js(self,expr):
        js='JSON.stringify(('+expr+') ?? null)'
        return json.loads(jxa('storePage('+self.ids+').js('+json.dumps(js)+')'))
    def go(self,url,day):
        self.js('(location.href==='+json.dumps(url)+' ? location.reload() : location.assign('+json.dumps(url)+'),true)')
        time.sleep(.55)
        period=day.strftime('%d/%m')+' - '+day.strftime('%d/%m')
        wait(lambda:self.js(IDENTITY+' && document.body.innerText.includes('+json.dumps(period)+')'),24)
    def close(self):jxa('storePage('+self.ids+').close()')

def click_text(browser,label):
    return browser.js("(()=>{const e=[...document.querySelectorAll('*')].find(e=>e.offsetWidth&&!e.children.length&&e.textContent.trim()==="+json.dumps(label)+");if(e){e.click();return true}return false})()")

def history(b):
    wait(lambda: click_text(b,'Operation History'),8)
    wait(lambda:b.js("""(()=>{const e=[...document.querySelectorAll('.operation-modal .option-button')].find(e=>e.innerText==='Past 7 days');if(e){e.click();return true}return false})()"""))
    read="""[...document.querySelectorAll('.operation-modal .eds-table__row')].map(r=>[...r.querySelectorAll('td')].map(c=>c.innerText.trim())).filter(r=>r.length===5)"""
    time.sleep(.9)
    result=[]
    for _ in range(100):
        page=b.js(read)
        result.extend([dict(time=r[0],action=r[3],detail=r[4]) for r in page])
        if not b.js("(()=>{const e=document.querySelector('.operation-modal .eds-pager__button-next');if(!e||e.disabled)return false;e.click();return true})()"):return result
        wait(lambda:b.js(read)!=page)
    raise RuntimeError('操作记录分页未完成')

CHART=r"""(names=>{const c=document.querySelector('[data-testid=metric-chart] canvas');
 if(!c)return false;
 const items=[...document.querySelectorAll('[data-testid=line-metrics] .metric-item')];
 if(!items.length)return false;
 const title=e=>e.querySelector('.title')?.textContent.trim();
 const chosen=items.filter(e=>names.includes(title(e)));
 window.__workbenchChart=null;
 (async()=>{try{
 for(const e of items.filter(e=>e.classList.contains('selected')&&!chosen.includes(e)))e.click();
 for(const e of chosen)if(!e.classList.contains('selected'))e.click();
 await new Promise(r=>setTimeout(r,450));c.scrollIntoView({block:'center'});
 const rect=c.getBoundingClientRect(),points={};
 for(let i=0;i<=72;i++){c.dispatchEvent(new MouseEvent('mousemove',{bubbles:true,clientX:rect.x+rect.width*(.01+.98*i/72),clientY:rect.y+rect.height*.48}));
 await new Promise(r=>setTimeout(r,32));
 const t=c.closest('[_echarts_instance_]').innerText.split(/\n/).map(x=>x.trim());
 const h=t.find(x=>/^\d\d:00$/.test(x));if(!h)continue;
 const point={hour:h};
 for(const e of chosen){const k=title(e),idx=t.indexOf(k);if(idx<0)continue;
 const m=t[idx+1]?.match(/^(?:Rp\s*)?(\d{1,3}(?:\.\d{3})+|\d+)$/);
 if(m)point[k]=Number(m[1].replaceAll('.',''));}
 points[h]=point;
 }window.__workbenchChart=Object.values(points).sort((a,b)=>a.hour.localeCompare(b.hour));
 }catch(e){window.__workbenchChart=[]}})();return true})"""

# Listen only to the chart response from this task-owned tab. The actual date
# selection stays in Seller Centre and the archive contains business metrics only.
GRAPH_OBSERVER=r"""(()=>{
 const send=XMLHttpRequest.prototype.send,open=XMLHttpRequest.prototype.open;
 XMLHttpRequest.prototype.open=function(method,url,...rest){
   this.workbenchChart=new URL(url,location.href).pathname.endsWith('/report/get_time_graph/');
   return open.call(this,method,url,...rest);
 };
 XMLHttpRequest.prototype.send=function(body){
   if(this.workbenchChart){
     const query=JSON.parse(body);
     const match=__WORKBENCH_QUERY__;
     if(String(query.filter_params?.campaign_id)!==match.cid || query.start_time!==match.start || query.end_time!==match.end)
       return send.call(this,body);
     XMLHttpRequest.prototype.open=open;XMLHttpRequest.prototype.send=send;
     this.addEventListener('load',()=>{
       const response=typeof this.response==='string'?JSON.parse(this.response):this.response;
       const rows=response?.data?.report_by_time;
       if(!Array.isArray(rows)){
         document.documentElement.dataset.workbenchPoints=JSON.stringify({cid:String(query.filter_params.campaign_id),start:query.start_time,end:query.end_time,error:response?.code??this.status});
         return;
       }
       const points=rows.map(r=>{const m=r.metrics||{};return {ts:Number(r.key),impr:m.impression,click:m.click,
         cart:m.atc,orders:m.broad_order,
         spend:m.cost,gmv:m.broad_gmv,target:r.roi_target_setting?.value};});
       document.documentElement.dataset.workbenchPoints=JSON.stringify({cid:String(query.filter_params?.campaign_id),
         start:query.start_time,end:query.end_time,points});
     });
   }
   return send.call(this,body);
 };
})()"""

def graph_points(b,day,plan,row):
    # The adjacent date opens the calendar in the same calendar month.
    yesterday=datetime.now(ZONE).date()-timedelta(days=1)
    if day.replace(day=1)==yesterday.replace(day=1) and day!=yesterday:
        anchor=yesterday
    else:
        anchor=day+timedelta(days=1) if day.day==1 else day-timedelta(days=1)
    b.go(HOST+plan['path'].split('?')[0]+'?'+query(anchor),anchor)
    wait(lambda:b.js("Boolean(document.querySelector('[data-testid=metric-chart] canvas')&&document.querySelector('a[href$=\"/portal/product/"+plan['pid']+"\"]'))"),12)
    wait(lambda:b.js("performance.getEntriesByType('resource').some(e=>new URL(e.name).pathname.endsWith('/report/get_time_graph/'))"),8)
    start=int(datetime.combine(day,datetime.min.time(),ZONE).timestamp())
    observer=GRAPH_OBSERVER.replace('__WORKBENCH_QUERY__',json.dumps(dict(cid=plan['cid'],start=start,end=start+86399)))
    b.js("(()=>{const s=document.createElement('script');s.textContent="+json.dumps(observer)+";document.head.append(s);s.remove();document.querySelector('[data-testid=ads-date-range-popover] .eds-selector').click();return true})()")
    if day==yesterday:
        # The calendar opens on the current month even when the selected date
        # is in the preceding month. The platform shortcut handles that edge.
        wait(lambda:b.js("""(()=>{const e=[...document.querySelectorAll('.eds-popper .eds-date-shortcut-item__text')].find(x=>x.offsetWidth&&x.textContent.trim()==='Yesterday');if(!e)return false;e.click();return true})()"""),5)
    else:
        pick="(()=>{const e=[...document.querySelectorAll('.eds-popper .eds-date-table__cell.normal:not(.disabled)')].find(e=>e.offsetWidth&&e.innerText.trim()==='"+str(day.day)+"');if(!e)return false;e.click();return true})()"
        wait(lambda:b.js(pick),5)
        time.sleep(.45)
        b.js(pick)
    def result():
        data=b.js("JSON.parse(document.documentElement.dataset.workbenchPoints||'null')")
        return data if data and data['cid']==plan['cid'] and data['start']==start and data['end']==start+86399 else None
    data=wait(result,10)
    if 'error' in data:raise RuntimeError('后台小时图表返回 '+str(data['error']))
    points=sorted(data['points'],key=lambda h:h['ts'])
    if [h['ts'] for h in points]!=list(range(start,start+86400,3600)):raise ValueError('图表时段不完整')
    verified=[dict(hour=f'{i:02d}:00') for i in range(24)]
    for field,column in [('impr','Impression'),('click','Clicks'),('cart','Add to Cart'),('orders','Conversions'),('spend','Expense'),('gmv','GMV')]:
        if row.get(column) in (None,'','-') or any(not isinstance(h.get(field),(float,int)) for h in points):continue
        scale=100000 if field in ('spend','gmv') else 1
        vals=[h[field]/scale for h in points]
        if abs(sum(vals)-float(row[column]))>(1 if scale>1 else 0):continue
        for h,v in zip(verified,vals):h[field]=round(v,5) if scale>1 else int(v)
    # A missing hourly count can accompany explicit zeros in other buckets.
    # Keep the observed values when they reconcile and leave omitted buckets blank.
    for field,column in [('impr','Impression'),('click','Clicks'),('cart','Add to Cart'),('orders','Conversions')]:
        if row.get(column) in (None,'','-'):continue
        known=[h.get(field) for h in points]
        if None in known and any(isinstance(v,int) for v in known) and sum(v for v in known if isinstance(v,int))==float(row[column]):
            for h,v in zip(verified,known):
                if isinstance(v,int):h[field]=v
    for h,v in zip(verified,points):
        if isinstance(v.get('target'),(float,int)) and v['target']>0:h['targetRoas']=v['target']/100000
    return verified

def enrich_hours(b,day,plan,row):
    path=ROOT/'分时'/f"{day}_{plan['cid']}.json"
    existing=json.loads(path.read_bytes()) if path.is_file() else {}
    hours={p['hour']:dict(p) for p in existing.get('hours',[])}
    required={'impr','click','cart','orders','spend','gmv'}
    if len(hours)==24 and all(required<=h.keys() for h in hours.values()):return sorted(required)
    try:
        points=graph_points(b,day,plan,row)
        for h in points:hours.setdefault(h['hour'],{'hour':h['hour']}).update(h)
        if any(any(k in h for k in required) for h in hours.values()):
            save(path,dict(date=str(day),pid=plan['pid'],cid=plan['cid'],name=plan['name'],hours=[hours[k] for k in sorted(hours)]))
            return sorted(k for k in required if all(k in h for h in hours.values()))
    except (RuntimeError,ValueError) as e:
        print(day,plan['cid'],'原始时序未核验',str(e)[:90],flush=True)
        if '后台小时图表返回' in str(e):raise
        b.go(HOST+plan['path'].split('?')[0]+'?'+query(day),day)
        wait(lambda:b.js("Boolean(document.querySelector('a[href$=\"/portal/product/"+plan['pid']+"\"]'))"))
    labels={'Impressions':('impr','Impression'),'Clicks':('click','Clicks'),'Add to Cart':('cart','Add to Cart'),
            'Conversions':('orders','Conversions'),'Orders':('orders','Conversions'),
            'Expense':('spend','Expense'),'Sales':('gmv','GMV')}
    available=wait(lambda:b.js("[...document.querySelectorAll('[data-testid=line-metrics] .metric-item .title')].map(e=>e.textContent.trim())"))
    order_label='Conversions' if 'Conversions' in available else 'Orders'
    for batch in (['Impressions','Clicks','Add to Cart'],[order_label,'Expense','Sales']):
        needed=[k for k in batch if k in available and row.get(labels[k][1]) not in ('-','',None) and
                not (len(hours)==24 and all(labels[k][0] in h for h in hours.values()))]
        if not needed:continue
        for attempt in range(2):
            wait(lambda:b.js(CHART+'('+json.dumps(needed)+')'),6)
            points=wait(lambda:b.js('window.__workbenchChart'),14)
            if len(points)!=24:continue
            for k in needed[:]:
                field,column=labels[k]
                if not all(k in h for h in points):continue
                tolerance=12 if field in ('spend','gmv') else 0
                if abs(sum(h[k] for h in points)-float(row[column]))>tolerance:continue
                for h in points:hours.setdefault(h['hour'],{'hour':h['hour']})[field]=h[k]
                needed.remove(k)
            if not needed:break
    if len(hours)==24:
        save(path,dict(date=str(day),pid=plan['pid'],cid=plan['cid'],name=plan['name'],hours=[hours[k] for k in sorted(hours)]))
    return sorted(k for k in ('impr','click','cart','orders','spend','gmv') if len(hours)==24 and all(k in h for h in hours.values()))

def save(path,value):
    if 'events' in value:
        old=json.loads(path.read_bytes()) if path.is_file() else {}
        events={tuple(e[k] for k in ('time','action','detail')):e for e in old.get('events',[])+value['events']}
        value['events']=[events[k] for k in sorted(events,reverse=True)]
        covered=set(old.get('coveredDates',[]))
        for stamp in (old.get('checked'),value['checked']):
            if stamp:
                checked=datetime.fromisoformat(stamp).date()
                covered.update(str(checked-timedelta(days=i)) for i in range(1,7))
        value['coveredDates']=sorted(covered)
    atomic(path,json.dumps(value,ensure_ascii=False,allow_nan=False).encode())

def shop_totals(b,days):
    for day in days:
        b.go(HOME+'?type=new_cpc_homepage&'+query(day),day)
        metrics=wait(lambda:b.js("""(()=>{const rows=[...document.querySelectorAll('.metric-item')].map(e=>e.innerText.trim().split(/\\n/));const map=Object.fromEntries(rows);return map.Orders && map.Expense && map.Sales ? map : null})()"""))
        def number(label):
            value=re.fullmatch(r'(?:Rp)?([0-9.]+)',metrics[label].replace(' ',''))
            return int(value[1].replace('.','')) if value else None
        data=dict(orders=number('Orders'),spend=number('Expense'),gmv=number('Sales'))
        if all(v is not None for v in data.values()):
            save(ROOT/'全店汇总'/f'{day}.json',dict(date=str(day),**data))

def active_roster(b,day):
    b.go(HOME+'?type=new_cpc_homepage&'+query(day),day)
    wait(lambda:click_text(b,'Ad Group & Individual Ads'))
    wait(lambda:b.js("""(()=>{const radio=[...document.querySelectorAll('.eds-radio-button__label')].find(e=>e.offsetWidth&&e.innerText.trim()==='Ongoing');if(!radio)return false;radio.click();return true})()"""))
    time.sleep(.8)
    rows="""[...document.querySelectorAll('.campaign-name[href]')].map(e=>({name:e.innerText.trim(),path:e.getAttribute('href'),live:e.closest('tr').innerText.split('\\n').includes('Ongoing')}))"""
    ready="""(()=>{const node=[...document.querySelectorAll('.eds-radio-button__label')].find(e=>e.offsetWidth&&e.innerText.trim()==='Ongoing');return Boolean(node?.parentElement.querySelector('input')?.checked||node?.parentElement.className.includes('selected')||node?.parentElement.className.includes('checked'))})()"""
    wait(lambda:b.js(ready))
    found={}
    for _ in range(100):
        page=b.js(rows)
        if not page:
            wait(lambda:b.js(rows) or b.js("document.body.innerText.toLowerCase().includes('no data')"))
            page=b.js(rows)
        for row in page:
            # Multi-product plans have group-level hours and a separate group CSV.
            if '/pas/product/manual-mpd/' in row['path']:continue
            if not row['live'] or not re.search(r'/pas/product/[^/]+/\d+([?]|$)',row['path']):continue
            cid=row['path'].split('?')[0].rsplit('/',1)[1]
            found[cid]=dict(cid=cid,name=row['name'],path=row['path'])
        next_page=b.js("""(()=>{let n=document.querySelector('.campaign-name[href]');while(n&&!n.querySelector('.eds-pager__button-next'))n=n.parentElement;const e=n?.querySelector('.eds-pager__button-next');if(!e||e.disabled)return false;e.click();return true})()""")
        if not next_page:break
        wait(lambda:b.js(rows)!=page)
    else:raise RuntimeError('在投计划未完成分页')
    output=ROOT/'当前在投计划.json'
    known={r['cid']:r for r in json.loads(output.read_bytes())['rows']} if output.exists() else {}
    for cid,row in found.items():
        prior=known.get(cid)
        hist=ROOT/'操作记录'/f'{cid}.json'
        if not prior and hist.is_file():prior=json.loads(hist.read_bytes())
        if prior and prior.get('name')==row['name'] and prior.get('pid'):
            row['pid']=prior['pid']
        else:
            b.go(HOST+row['path'].split('?')[0]+'?'+query(day),day)
            href=wait(lambda:b.js("""document.querySelector('a[href*="/portal/product/"]')?.href"""))
            match=re.search(r'/portal/product/(\d+)(?:[/?#]|$)',href)
            if not match:raise RuntimeError('无法确认在投商品 ID')
            row['pid']=match[1]
    save(output,dict(checked=datetime.now(ZONE).isoformat(),rows=list(found.values())))
    return found

def collect(days):
    reports={day:table(day,'overall') for day in days}
    b=Browser(max(days))
    try:
        wait(lambda:b.js(IDENTITY))
        shop_totals(b,[d for d in days if d==max(days) or not (ROOT/'全店汇总'/f'{d}.json').is_file()])
        # Shop campaign history is attached to the shop tab, product history to each plan.
        try:
            click_text(b,'Shop GMV Max')
            events=history(b)
            save(ROOT/'操作记录'/'shop.json',dict(name='Shop GMV Max',pid=None,events=events,checked=datetime.now(ZONE).isoformat()))
        except RuntimeError as e:print('店铺计划历史',e,flush=True)
        active=active_roster(b,max(days))
        for cid,plan in active.items():
            name,path=plan['name'],plan['path']
            metrics={d:row for d,rows in reports.items() if (row:=plan_row(rows,plan['pid'],name)) is not None}
            sample=max(metrics,default=max(days))
            pid=plan['pid']
            for day,row in sorted((metrics or {sample:{}}).items(),reverse=True):
                histfile=ROOT/'操作记录'/f'{cid}.json'
                previous=ROOT/'分时'/f'{day}_{cid}.json'
                if day!=sample and previous.is_file():
                    hours=json.loads(previous.read_bytes())['hours']
                    if len(hours)==24 and all(all(h.get(k) is not None for k in ('impr','click','orders','spend','gmv')) for h in hours):continue
                try:
                    b.go(HOST+path.split('?')[0]+'?'+query(day),day)
                    wait(lambda:b.js("Boolean(document.querySelector('a[href$=\"/portal/product/"+pid+"\"]'))"),7)
                    if row:enrich_hours(b,day,plan,row)
                except (ValueError,RuntimeError) as e: print('分时读取',day,cid,str(e)[:100],flush=True)
                if day==sample:
                    try:
                        if not b.js(IDENTITY+" && location.pathname.endsWith('/"+cid+"') && Boolean(document.querySelector('a[href$=\"/portal/product/"+pid+"\"]'))"):raise RuntimeError('计划与商品 ID 未确认')
                        events=history(b)
                        save(histfile,dict(pid=pid,cid=cid,name=name,events=events,checked=datetime.now(ZONE).isoformat()))
                    except RuntimeError as e: print('历史读取',cid,e,flush=True)
            print('已检查',cid,flush=True)
    finally:b.close()

if __name__=='__main__':
    import sys
    from datetime import date
    collect([date.fromisoformat(s) for s in sys.argv[1:]])
