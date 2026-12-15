"""Archive platform advertising exports for one complete Jakarta day."""
from contextlib import contextmanager
from importlib.util import module_from_spec, spec_from_file_location
import argparse
import fcntl
import time
import csv
import io
import json
import os
from datetime import date, datetime, timedelta
from pathlib import Path
import subprocess
from tempfile import NamedTemporaryFile
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1] / 'workspace_data/outputs/C店广告分析'
RAW = ROOT / '平台原表'
_diagnosis_spec=spec_from_file_location('ad_diagnosis', HERE/'ad_diagnosis.py')
diagnosis=module_from_spec(_diagnosis_spec)
_diagnosis_spec.loader.exec_module(diagnosis)
ZONE = ZoneInfo('Asia/Jakarta')
KINDS = ('overall', 'shop', 'group')


def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        try:
            temp.write(data)
            temp.flush()
            os.replace(temp.name, path)
        finally:
            Path(temp.name).unlink(missing_ok=True)


def read_rows(text, day):
    rows = list(csv.reader(io.StringIO(text.lstrip('\ufeff'))))
    meta = {r[0]: r[1] for r in rows[:8] if len(r)==2}
    stamp = day.strftime('%d/%m/%Y')
    if meta.get('Shop ID')!='1000000001' or meta.get('User Name')!='sample_store_id' or meta.get('Date Period')!=stamp+' - '+stamp:
        raise ValueError(f'店铺或日期与目标不符 {day}: {list(meta)}')
    return rows


@contextmanager
def export_slot():
    # Serialize across all processes, dates and report types, including retries.
    ROOT.mkdir(parents=True, exist_ok=True)
    with (ROOT/'.导出间隔.lock').open('a+') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        stamp=ROOT/'.上次导出时间'
        last=float(stamp.read_text()) if stamp.exists() else time.time()
        wait=max(0,65-(time.time()-last))
        if wait:time.sleep(wait)
        atomic(stamp,str(time.time()).encode())
        try:
            yield
        finally:
            atomic(stamp,str(time.time()).encode())


def pid_jxa(code):
    # The same bundle ID can belong to multiple logged-in browser processes.
    bridge = (HERE.parent/'每日视频发布'/'zhanfu.js').read_text()
    return ("function pidEvent(pid, mode, win, tab, source){\n" + bridge +
            "\nreturn run([String(pid), mode, win, tab]);}\n" +
            (HERE/'seller_tab.js').read_text() + "\n" + code)


def export_one(day,kind,refresh=False):
    with export_slot():
        return subprocess.run(['osascript','-l','JavaScript','-',day.isoformat(),kind,'refresh' if refresh else 'reuse'],
                              input=pid_jxa((HERE/'ads_export.js').read_text()),
                              capture_output=True,text=True,timeout=180,check=True)


def collect(day, refresh=False, kinds=None):
    for kind in kinds or KINDS:
        path = RAW / f'{day}_{kind}.csv'
        if path.exists() and not refresh:
            read_rows(path.read_text(encoding='utf-8-sig'), day)
            continue
        p = export_one(day,kind,refresh)
        file = json.loads(p.stdout)[kind]
        read_rows(file['data'], day)
        atomic(path, file['data'].encode('utf-8-sig'))
        print(day,kind,file['name'],flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--date',type=date.fromisoformat)
    parser.add_argument('--refresh',action='store_true')
    args=parser.parse_args()
    today=datetime.now(ZONE).date()
    day=args.date or today-timedelta(days=1)
    if day>=today:parser.error('请选择已结束的印尼自然日')
    try:collect(day,args.refresh)
    except subprocess.CalledProcessError as exc:raise SystemExit(exc.stderr.strip())

FIELDS={'impr':'Impression','click':'Clicks','cart':'Add to Cart','orders':'Conversions','direct':'Direct Conversions','gmv':'GMV','spend':'Expense'}
def table(day, kind):
    path=RAW/f'{day}_{kind}.csv'
    if not path.is_file():return []
    rows=read_rows(path.read_text(encoding='utf-8-sig'), day)
    header=next(i for i,r in enumerate(rows) if 'Product ID' in r and 'Expense' in r)
    return [dict(zip(rows[header],r)) for r in rows[header+1:] if r and r[0].strip().isdigit()]

def amounts(row):
    return {k:float(row[v]) if row.get(v) not in (None,'','-') else None for k,v in FIELDS.items()}

def total(rows):
    return {k:sum(r[k] for r in rows) if all(r[k] is not None for r in rows) else None for k in FIELDS}

def plan_row(rows,pid,name):
    same_product=[row for row in rows if row.get('Product ID')==pid]
    matches=[row for row in same_product if row.get('Ad Name')==name]
    if not matches:
        matches=[row for row in same_product if row.get('Ad Name','').split()==name.split()]
    if len(matches)>1:
        matches=[row for row in matches if row.get('Status')=='Ongoing']
    return matches[0] if len(matches)==1 else None

def day_data(day,roster):
    overall=table(day,'overall')
    if not overall and not (RAW/f'{day}_overall.csv').exists():return None
    by_key={}
    for row in overall:
        key=(row['Product ID'],row['Ad Name'])
        by_key.setdefault(key,[]).append(row)
    products={}
    plans={}
    active_measured=set()
    for item in roster:
        pid,name,cid=item['pid'],item['name'],item['cid']
        product=products.setdefault(pid,dict(pid=pid,name=name,planCount=0,reportedCount=0,**total([])))
        product['planCount']+=1
        row=plan_row(overall,pid,name)
        if row is None:continue
        values=amounts(row)
        plans[cid]=values
        product['reportedCount']+=1
        for k,v in values.items():
            product[k]=product[k]+v if product[k] is not None and v is not None else None
        if any(values[k] for k in ('spend','gmv','impr','click','cart','orders')):active_measured.add(cid)
    shop=by_key.get(('-','Shop GMV Max'),[])
    if shop:plans['shop']=total([amounts(r) for r in shop])
    for product in products.values():
        if not product['reportedCount']:
            product.update(dict.fromkeys(FIELDS))
    return dict(products=products,plans=plans,measured=active_measured,totals=total([amounts(r) for r in overall]),
                files=[k for k in KINDS if (RAW/f'{day}_{k}.csv').is_file()])

def ratio(row):return row['gmv']/row['spend'] if row and row['spend'] else None

def report(day):
    roster_file=ROOT/'当前在投计划.json'
    if not roster_file.is_file():raise ValueError('待同步后台在投计划清单')
    roster=json.loads(roster_file.read_bytes())
    live={r['cid']:r for r in roster['rows']}
    now=day_data(day,roster['rows'])
    if now is None:raise ValueError('该日广告报表尚未归档')
    yesterday=day-timedelta(days=1)
    tomorrow=day+timedelta(days=1)
    pre=day_data(yesterday,roster['rows'])
    post=day_data(tomorrow,roster['rows'])
    previous=[pre]+[day_data(day-timedelta(days=n),roster['rows']) for n in range(2,8)]
    for pid,row in now['products'].items():
        samples=[d['products'][pid] for d in previous if d and d['products'][pid]['reportedCount']==row['planCount']]
        prior=pre['products'].get(pid) if pre else None
        row['priorRoas']=ratio(prior) if prior and prior['reportedCount']==row['planCount']==row['reportedCount'] else None
        row['yesterday']={k:prior[k] for k in FIELDS} if prior and prior['reportedCount']==row['planCount'] else None
        row['baselineDays']=len(samples)
        row['week']={k:sum(s[k] for s in samples)/7 if all(s[k] is not None for s in samples) else None for k in FIELDS} if len(samples)==7 else None
    hourly=[json.loads(p.read_bytes()) for p in sorted((ROOT/'分时').glob(f'{day}_*.json'))]
    hourly=[r for r in hourly if r['cid'] in now['measured'] and live[r['cid']]['pid']==r['pid']]
    hour_by_id={r['cid']:r['hours'] for r in hourly}
    covered_history=set()
    history_day=day.isoformat()
    events=[]
    for path in sorted((ROOT/'操作记录').glob('*.json')):
        history=json.loads(path.read_bytes())
        key=history.get('cid','shop')
        if key!='shop' and key not in live:continue
        checked=date.fromisoformat(history['checked'][:10])
        if history_day in history.get('coveredDates',[]) or checked-timedelta(days=6)<=day<checked or any(e['time'][:10]==history_day for e in history['events']):
            covered_history.add(key)
        same=[e for e in history['events'] if e['time'][:10]==str(day)]
        for e in same:
            row={**e,'cid':key,'pid':history['pid'],'name':history['name'],'window':None,'before':None,'after':None}
            hour=int(e['time'][11:13])
            values=hour_by_id.get(history.get('cid'))
            if values:
                others={int(other['time'][11:13]) for other in same if other is not e}
                width=min(3,hour,23-hour)
                while width and any(abs(h-hour)<=width for h in others):width-=1
                if width:
                    def segment(points):
                        return {k:sum(p[k] for p in points) if all(p.get(k) is not None for p in points) else None for k in ('gmv','spend')}
                    row.update(window=f'{hour-width:02d}–{hour-1:02d} 时 / {hour+1:02d}–{hour+width:02d} 时',
                               before=segment(values[hour-width:hour]),after=segment(values[hour+1:hour+width+1]))
            if row['window'] is None:
                row.update(window=f'{yesterday:%m-%d} / {tomorrow:%m-%d}'+(' · 同日多项调整' if len(same)>1 else ''),
                           before=pre['plans'].get(key) if pre else None,
                           after=post['plans'].get(key) if post else None)
            events.append(row)
    platform=ROOT/'全店汇总'/f'{day}.json'
    overview=json.loads(platform.read_bytes()) if platform.is_file() else None
    alerts=diagnosis.build(ROOT,day,hourly,events)
    return dict(alerts=alerts,hourTarget=len(now['measured']),historyCount=len(covered_history & now['measured']),
                checked=roster['checked'],date=str(day),overview=overview,totals=now['totals'],
                products=list(now['products'].values()),files=now['files'],
                events=sorted(events,key=lambda e:e['time'],reverse=True),hourly=hourly)

def scheduled(day):
    import ads_detail
    start=date(2026,11,21)
    candidate=start
    # Retry any missing raw file on the next scheduled run.
    while candidate<=day:
        if any(not (RAW/f'{candidate}_{k}.csv').is_file() for k in KINDS):
            collect(candidate)
        candidate+=timedelta(days=1)
    targets={day}
    roster_path=ROOT/'当前在投计划.json'
    if roster_path.is_file():
        roster=json.loads(roster_path.read_bytes())['rows']
        for age in range(1,8):
            prior=day-timedelta(days=age)
            if prior<start:continue
            archived=day_data(prior,roster)
            if not archived:continue
            for cid in archived['measured']:
                path=ROOT/'分时'/f'{prior}_{cid}.json'
                hours=json.loads(path.read_bytes())['hours'] if path.is_file() else []
                if not diagnosis.valid(hours) or not all(all(h.get(k) is not None for k in ('impr','click','orders','gmv','spend')) for h in hours):
                    targets.add(prior)
                    break
    ads_detail.collect(sorted(targets))
