"""Daily Shopee product performance, one parent item per PID."""
import io
import json
import re
from datetime import date, timedelta
from xml.etree import ElementTree
from zipfile import ZipFile

import openpyxl

FIELDS = {'impr':'Product Impression','click':'Product Clicks','visit':'Product Visitors (Visit)',
          'cart':'Product Visitors (Add to Cart)','orders':'Placed Order','gmv':'Sales (Placed Order) (IDR)'}
RATES = {'ctr':('click','impr'), 'atc':('cart','visit'), 'cvr':('orders','click')}


def counts(value):
    if value in (None, '', '-'):
        return None
    if isinstance(value,(int,float)) and value>=0 and int(value)==value:
        return int(value)
    if re.fullmatch(r'\d+|\d{1,3}(?:\.\d{3})+',str(value)):
        return int(str(value).replace('.',''))
    raise ValueError(f'无法解析商品指标 {value!r}')


def load_day(data, day):
    book=openpyxl.load_workbook(io.BytesIO(data),read_only=True,data_only=True)
    try:
        products={}
        main=book['Top Performing Products']
        future=set()
        if 'Newly Listed Products' in book:
            rows=iter(book['Newly Listed Products'].values)
            headers=next(rows)
            for row in rows:
                created=str(row[headers.index('Created Date')])
                if created.isdigit() and created>day.strftime('%Y%m%d'):
                    future.add(str(row[headers.index('Item ID')]))
        for sheet in [main]+[s for s in book if s.title!=main.title]:
            rows=iter(sheet.values)
            headers=next(rows,())
            if not set(FIELDS.values()).issubset(headers):
                if sheet==main: raise ValueError('商品表现主表字段不完整')
                continue
            for row in rows:
                r=dict(zip(headers,row))
                pid=str(r['Item ID'])
                if not pid.isdigit() or r.get('Variation ID') not in (None,'','-') or pid in future:
                    continue
                if pid in products:
                    if sheet==main: raise ValueError('商品主表出现重复 PID '+pid)
                    continue
                products[pid]=dict(name=r['Product'],status=r.get('Current Item Status'),
                                   **{k:counts(r[v]) for k,v in FIELDS.items()})
        if not products: raise ValueError('商品表现报表中没有可核验的链接')
        return products
    finally:
        book.close()


def roster(day,folder):
    # Official active-listing template has incompatible Excel pane metadata;
    # read its two native XML tables and verify the shop and live-listing filter.
    files=sorted(p for p in folder.glob('C店商品文档母表_1000000001_????????.xlsx')
                 if p.stem[-8:]<=day.strftime('%Y%m%d'))
    for path in reversed(files):
        with ZipFile(path) as z:
            shared=[''.join(s.itertext()) for s in ElementTree.fromstring(z.read('xl/sharedStrings.xml'))]
            rows=ElementTree.fromstring(z.read('xl/worksheets/sheet1.xml')).findall('.//{*}sheetData/{*}row')
        items={}
        for row in rows:
            fields={}
            for cell in row.findall('{*}c'):
                v=cell.findtext('{*}v')
                if v is not None: fields[re.sub(r'\d+$','',cell.get('r'))]=shared[int(v)] if cell.get('t')=='s' else v
            if row.get('r')=='2':
                if fields.get('D')!='1000000001' or json.loads(fields.get('E') or '{}').get('search_condition',{}).get('product_status')!=[1]:
                    break
            if fields.get('A','').isdigit() and int(row.get('r'))>6:
                items[fields['A']]=fields.get('B') or fields['A']
        if items:return path.stem[-8:],items
    return None,{}


def ratio(a,b):
    return a/b if a is not None and b else None


def chinese_variants(folder):
    files=sorted(folder.glob('C店商品SKU全称清单_????????.xlsx'))
    names={}
    if files:
        book=openpyxl.load_workbook(files[-1],read_only=True,data_only=True)
        try:
            rows=iter(book['在架商品变体'].values)
            headers=next(rows)
            for row in rows:
                fields=dict(zip(headers,row))
                if str(fields['店铺 ID'])=='1000000001' and fields['虾皮表里的名称']:
                    labels=names.setdefault(str(fields['商品 ID']),[])
                    if fields['虾皮表里的名称'] not in labels:
                        labels.append(fields['虾皮表里的名称'])
        finally:
            book.close()
    return names


def diagnose(pid, current, previous, name):
    observed=[day[pid] for day in previous if pid in day]
    # Only compare whole seven-day windows for this link. An unreported PID is
    # not proof of zero traffic, especially for newly launched listings.
    avg={}
    for k in FIELDS:
        values=[r[k] for r in observed if r[k] is not None]
        avg[k]=sum(values)/7 if len(values)==7 else None
    yesterday = previous[0].get(pid, {})
    data=current or {k:None for k in FIELDS}
    rates={k:ratio(data[a],data[b]) for k,(a,b) in RATES.items()}
    ref={k:ratio(avg[a],avg[b]) for k,(a,b) in RATES.items()}
    delta=data['orders']-avg['orders'] if data['orders'] is not None and avg['orders'] is not None else None
    impacts={}
    if None not in (delta,data['impr'],data['click'],avg['impr'],ref['ctr'],ref['cvr']):
        impacts['曝光']=(data['impr']-avg['impr'])*ref['ctr']*ref['cvr']
        impacts['点击']=(data['click']-data['impr']*ref['ctr'])*ref['cvr']
        impacts['成交']=data['orders']-data['click']*ref['cvr']
    cart_down=rates['atc'] is not None and ref['atc'] is not None and rates['atc']<ref['atc']
    stage='当天下单未下降'
    if not current: stage='当日未列报'
    elif len(observed)<7: stage='历史不足'
    elif delta is None: stage='下单数据缺失'
    elif delta < -1e-8:
        stage=min(impacts,key=impacts.get) if impacts else '下单减少，归因条件不足'
        if stage=='成交' and cart_down: stage='成交（加购率同步下降）'
    return dict(pid=pid,name=name,status=data.get('status'),days=len(observed),actual={k:data[k] for k in FIELDS},
                yesterday={key:yesterday.get(key) for key in ('impr','click','cart','orders')},
                avg=avg,rates=rates,reference=ref,delta=delta,stage=stage,impacts=impacts,cartDown=cart_down)


def sync(out,targets,today,refresh,fetch,atomic):
    history=sorted(p.stem for p in (out/'历史').glob('????-??-??.json'))
    reports={date.fromisoformat(s) for s in history}
    variants=chinese_variants(out.parent/'商品内容')
    dest=out/'链接诊断'
    requested=set(targets)|{day for day in reports if not (dest/f'{day}.json').exists()}
    requested|={day for day in reports if any(0 <= (day-t).days <= 7 for t in targets)}
    cache={}
    for day in sorted({d-timedelta(days=i) for d in requested for i in range(8)}):
        raw=out/'商品表现原表'/f'{day}.xlsx'
        update=not raw.exists() or (refresh and day in targets)
        data=fetch(day,today,'product') if update else raw.read_bytes()
        cache[day]=load_day(data,day)
        if update: atomic(raw,data)
    for day in sorted(requested):
        current=cache[day]
        before=[cache[day-timedelta(days=i)] for i in range(1,8)]
        stamp,listed=roster(day,out.parents[1]/'01_母表')
        names={p:v['name'] for src in reversed(before) for p,v in src.items()}
        names.update(listed);names.update({p:v['name'] for p,v in current.items()})
        rows=[diagnose(pid,current.get(pid),before,name) for pid,name in names.items()]
        for row in rows:
            row['variants']=variants.get(row['pid'],[])
        rows.sort(key=lambda r:(r['delta'] is None,r['delta'] or 0,-(r['actual']['orders'] or 0),r['pid']))
        result=dict(date=day.isoformat(),start=(day-timedelta(days=7)).isoformat(),end=(day-timedelta(days=1)).isoformat(),
                    reported=len(current),rosterDate=stamp,listed=len(listed),missingListed=sorted(set(listed)-current.keys()),rows=rows)
        atomic(dest/f'{day}.json',json.dumps(result,ensure_ascii=False,allow_nan=False).encode())
        print(day,'商品表现',len(current),'个 PID，在架快照未列报',len(result['missingListed']))
