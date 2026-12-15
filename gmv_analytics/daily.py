"""Export the C-store platform workbook and compare a complete Jakarta day."""
import argparse
import base64
import csv
import fcntl
import io
import json
import os
import subprocess
import tempfile
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import openpyxl
import product_days
import ads

HERE = Path(__file__).resolve().parent
OUT = HERE.parents[1] / 'workspace_data/outputs' / 'C店GMV目标'
BASE = HERE / 'sample_store_id.shopee-shop-stats.20260601-20260630.xlsx'
ZONE = ZoneInfo('Asia/Jakarta')
USD, FX, DAYS = 30000, 18288.90, 30
AOV = (62000, 59000, 56000)
CARD, AFF, VIDEO, LIVE = 'Product Card', 'Shopee Affiliate', 'Seller Video', 'Seller Live'
CHANNELS = {
    CARD: ('商品卡', {'Search':'搜索','Recommendation':'推荐','Shop':'店铺页','Shopping Cart':'购物车',
                   'My Purchase':'我的购买','Promotion':'活动入口','Chat':'聊天入口','Others':'其他商品卡入口'}),
    AFF: ('达人', {'Affiliate Video':'达人短视频','Affiliate Live':'达人直播'}),
    VIDEO: ('店铺自营短视频', {}), LIVE: ('店铺自播', {})
}
METRICS = {'placedGmv':'下单 GMV（含取消，盾）','aov':'有效客单价（盾）','uv':'日去重访客','impr':'曝光 / 观看',
           'click':'商品点击','placed':'下单','net':'有效订单','sales':'归因下单销售额（盾）'}

def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
            os.replace(f.name, path)
        finally:
            Path(f.name).unlink(missing_ok=True)

def number(v):
    if v in ('', '-', None): return None
    if isinstance(v,(int,float)): return v
    return float(v.replace('.','').replace(',','.'))

def parse(data, start, end):
    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        rows = list(wb['Placed Order'].values)
        header, month = rows[:2]
        if month[0] != f'{start:%d-%m-%Y}-{end:%d-%m-%Y}':
            raise ValueError('平台文件日期与目标日期不同')
        if start==end:
            expected={f'{start:%d-%m-%Y} {hour:02}:00' for hour in range(24)}
            if {r[0] for r in rows[4:] if r[0]} != expected:
                raise ValueError('平台文件未覆盖目标日的完整 24 小时')
        read = lambda key: number(month[header.index(key)])
        placed, cancelled = read('Orders'), read('Cancelled Orders')
        sales, cancelled_sales = read('Sales (IDR)'), read('Cancelled Sales')
        if None in (placed,cancelled,sales,cancelled_sales) or not 0 <= cancelled <= placed or not 0 <= cancelled_sales <= sales:
            raise ValueError('平台全店销售额或取消数据缺失或异常')
        net, gmv = placed-cancelled, sales-cancelled_sales
        shop = dict(placed=placed,net=net,gmv=gmv,placedGmv=sales,aov=gmv/net if net else None,uv=read('Visitors'),click=read('Product Clicks'))
        if start != end:
            daily = [r for r in rows[4:] if r[0]]
            if len(daily) != (end-start).days+1: raise ValueError('基准月日访客不完整')
            shop['uv'] = sum(number(r[header.index('Visitors')]) for r in daily)
        section, items, columns = '', {}, {}
        traffic = wb['Traffic Sources (placed order)']
        for row in traffic.values:
            name = row[0]
            if name and all(v is None for v in row[1:]):
                section,columns = name,{}
            elif name == 'Traffic Source':
                columns = {v:i for i,v in enumerate(row) if v}
            elif section in CHANNELS and columns and (name == section or name in CHANNELS[section][1]):
                metric = {CARD:'Product Impressions',AFF:'Content Views',VIDEO:'Video Views',LIVE:'Live Views'}[section]
                items[section,name] = {k:number(row[columns[field]]) for k,field in
                                        [('impr',metric),('click','Product Clicks'),('placed','Orders'),('sales','Sales (IDR)')]}
        if not items: raise ValueError('渠道数据表为空')
        # Shopee sometimes exports the shop before populating attribution. Only
        # suppress the empty snapshot when its own sales total contradicts the shop.
        summary = next(traffic.iter_rows(min_row=2,max_row=2,values_only=True))
        if (sales>0 and number(summary[2])==0 and (CARD,'Search') not in items
                and (CARD,'Recommendation') not in items
                and all(item['sales']==0 for item in items.values())):
            items = {}
        return shop,items
    finally:
        wb.close()

def comparison(day, data):
    base, channels = parse(BASE.read_bytes(),date(2026,6,1),date(2026,6,30))
    shop, actuals = parse(data, day, day)
    daily_goal = USD*FX/DAYS
    factors = [daily_goal/a/base['net'] for a in AOV]
    retention = base['net']/base['placed']
    records = []
    def add(group, name, metric, actual, targets, estimate=False):
        lo,mid,hi = targets
        status = '缺数据' if actual is None else ('低于目标' if actual < lo-1e-8 else '高于区间' if actual > hi+1e-8 else '区间内')
        records.append(dict(group=group,name=name,metric=metric,actual=actual,low=lo,mid=mid,high=hi,
                            gap=None if actual is None else max(0,lo-actual),status=status,estimate=estimate))
    net_gmv = shop.pop('gmv')
    for m,v in shop.items():
        gmv_reference = 1200 * FX if day >= date(2026,12,9) else daily_goal
        targets = [gmv_reference]*3 if m=='placedGmv' else sorted(AOV) if m=='aov' else [base[m]*k for k in factors]
        add('全店','全店',m,v,targets)
        if m=='placedGmv':
            records[-1]['netGmv'] = net_gmv
            review = OUT/'毛利复盘'/f'{day}.json'
            if review.is_file():
                margin = json.loads(review.read_bytes())
                if margin.get('date') == day.isoformat():
                    records[-1]['profitReview'] = margin
    for group,(label,children) in CHANNELS.items():
        for source,name in {group:label,**children}.items():
            hist = channels[group,source]
            values = actuals.get((group,source), {})
            for m in ['impr','click','placed','net']:
                estimated = m=='net'
                key = 'placed' if estimated else m
                actual = values.get(key)
                if estimated and actual is not None:
                    actual = actual*shop['net']/shop['placed'] if shop['placed'] else (0 if actual==0 else None)
                targets = [hist[key]*k*(retention if estimated else 1) for k in factors]
                add(label,name,m,actual,targets,estimated)
    return records

def export(day, today, report_type='shop'):
    start = datetime.combine(day,time.min,ZONE)
    stamp = day.strftime('%Y%m%d')
    filename = (f'parentskudetail.{stamp}_{stamp}.xlsx' if report_type=='product'
                else f'sample_store_id.shopee-shop-stats.{stamp}-{stamp}.xlsx')
    args = ['osascript','-l','JavaScript', '-',str(int(start.timestamp())),
            str(int((start+timedelta(days=1)).timestamp())), 'yesterday' if day==today-timedelta(days=1) else 'day',
            filename,report_type]
    with ads.export_slot():
        raw = subprocess.run(args, input=ads.pid_jxa((HERE/'export.js').read_text()).encode(),capture_output=True,timeout=125)
    if raw.returncode: raise RuntimeError(raw.stderr.decode().strip())
    return base64.b64decode(raw.stdout.strip(),validate=True)

def refresh(day,today,force):
    archive = OUT/'每日原表'/f'{day}.xlsx'
    download = force or not archive.exists()
    data = export(day,today) if download else archive.read_bytes()
    records = comparison(day,data)
    if download:
        atomic(archive,data)
    stream = io.StringIO()
    writer = csv.writer(stream)
    writer.writerow(['日期','层级','来源','指标','实际','下限','参考','上限','距下限缺口','状态','实际值口径'])
    for r in records:
        nums = [round(r[k],4) if r[k] is not None else '' for k in ['actual','low','mid','high','gap']]
        writer.writerow([day,r['group'],r['name'],METRICS[r['metric']],*nums,r['status'],'按当日全店保留率估算' if r['estimate'] else '平台数据或全店计算'])
    atomic(OUT/'每日对比'/f'{day}.csv',stream.getvalue().encode('utf-8-sig'))
    atomic(OUT/'历史'/f'{day}.json',json.dumps(records,ensure_ascii=False,allow_nan=False).encode())
    return records

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--date',type=date.fromisoformat)
    parser.add_argument('--refresh',action='store_true',help='重新从平台导出以更新取消状态')
    parser.add_argument('--scheduled',action='store_true',help='补齐已开始归档的日期并复核历史取消状态')
    args=parser.parse_args()
    today=datetime.now(ZONE).date()
    day=args.date or today-timedelta(days=1)
    if day >= today: parser.error('请选择已经结束的印尼自然日')
    if args.scheduled and args.date: parser.error('--scheduled 自动使用昨日日期')
    OUT.mkdir(parents=True,exist_ok=True)
    with (OUT/'.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        targets={day}
        if args.scheduled:
            archived={date.fromisoformat(p.stem) for p in (OUT/'历史').glob('*.json')}
            for prior in archived:
                if 0 < (day-prior).days <= 30:
                    rows=json.loads((OUT/'历史'/f'{prior}.json').read_text())
                    if all(r['actual'] is None for r in rows if r['group']!='全店'):
                        targets.add(prior)
            first=min(archived,default=day)
            for i in range((day-first).days):
                candidate=first+timedelta(days=i)
                if candidate not in archived: targets.add(candidate)
            for age in (7,30):
                prior=today-timedelta(days=age)
                if prior in archived: targets.add(prior)
        for target in sorted(targets):
            records=refresh(target,today,args.refresh or args.scheduled)
            print(target, '完成', len(records),'项对比；下单 GMV（含取消）',next(r['actual'] for r in records if r['metric']=='placedGmv'))
        history={p.stem:json.loads(p.read_text()) for p in sorted((OUT/'历史').glob('*.json'))}
        html=(HERE/'dashboard.html').read_text().replace('/*REPORT_DATA*/{}',json.dumps(history,ensure_ascii=False,allow_nan=False))
        atomic(OUT/'运营目标看板.html',html.encode())
        product_days.sync(OUT,targets,today,args.refresh or args.scheduled,export,atomic)
        if args.scheduled:
            import ams
            try:
                ams.collect(day)
            finally:
                ads.scheduled(day)

if __name__=='__main__': main()
