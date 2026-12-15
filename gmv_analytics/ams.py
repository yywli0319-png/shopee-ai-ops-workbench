"""Read C-store affiliate sales, public rates and the shop's ten leading items."""
import fcntl
import json
import re
import time
from datetime import date, datetime, timedelta

import ads_detail as ui
import daily
import product_days

ROOT = daily.OUT.parent / 'C店AMS监控'
BASE = ui.HOST + '/portal/web-seller-affiliate/'
CHANNELS = {'Total Affiliate Sales': 'total', 'Shopee Live': 'live', 'Shopee Video': 'video', 'Social Media': 'social'}


def open_page(browser, path, ready):
    url = BASE + path
    browser.js('location.assign(' + json.dumps(url) + '),true')
    ui.wait(lambda: browser.js('location.href===' + json.dumps(url) + ' && ' + ui.IDENTITY + ' && !!(' + ready + ')'), 30)


def sales(browser):
    open_page(browser, 'homepage', "document.querySelector('.item-content')")
    def read():
        cards = browser.js("""[...document.querySelectorAll('.item-content')].map(e=>[
          e.parentElement.innerText.split('\\n')[0], e.querySelector('.item-value,.item-value-regular')?.textContent,
          e.querySelector('.item-ratio')?.textContent, e.querySelector('.item-ratio')?.className])""")
        result = {}
        for title, amount, change, cls in cards:
            if title not in CHANNELS or not amount or not re.fullmatch(r'[\d.]+(?:,\d+)?', amount.strip()):
                continue
            ratio = None
            if change and re.fullmatch(r'[\d.,]+%', change.strip()):
                absolute = float(change.strip('%').replace('.', '').replace(',', '.'))
                if 'up' in (cls or '') or 'down' in (cls or '') or absolute == 0:
                    ratio = -absolute if 'down' in (cls or '') else absolute
            result[CHANNELS[title]] = dict(sales=round(float(amount.replace('.', '').replace(',', '.')), 2), change=ratio)
        if len(result) != 4:
            return None
        match = re.search(r'(?:By Day|Yesterday)\s+(\d{2}-\d{2}-\d{4})\s+\(GMT', browser.js("document.body.innerText.split('Total Affiliate Sales')[0].slice(-350)"))
        if match:
            return dict(day=datetime.strptime(match[1], '%d-%m-%Y').date().isoformat(), channels=result)
    return ui.wait(read, 25)


def commissions(browser):
    open_page(browser, 'open_campaign', "document.body.innerText.includes('Product with Commission')")
    def totals():
        page = browser.js("document.body.innerText.split('Quick Filter')[0].slice(-600)")
        match = re.search(r'Product with Commission\s*\(([\d.,]+)\).*?Product Without Commission\s*\(([\d.,]+)\)', page, re.S | re.I)
        return tuple(int(re.sub(r'\D','',s)) for s in match.groups()) if match else None
    ui.wait(lambda: browser.js("!!document.querySelector('table tbody tr td:nth-child(2) a') || document.body.innerText.includes('No Data')"))
    expected, without = ui.wait(totals)
    found = {}
    for _ in range(100):
        rows = browser.js("""[...document.querySelectorAll('table tbody tr')].filter(r=>r.cells[1]?.innerText.includes('Product id:')).map(r=>{
          const t=r.cells[1].innerText.split(/Product id:\\s*/i);
          return [t[1].trim(),t[0].trim(),r.cells[2].innerText.trim(),r.cells[3].innerText.trim(),r.cells[4].innerText.trim()]})""")
        for pid, name, status, rate, period in rows:
            if not pid.isdigit() or not re.fullmatch(r'\d+(?:[,.]\d+)?%', rate):
                raise ValueError('公开佣金字段不完整')
            found[pid] = dict(name=name, status=status, rate=float(rate[:-1].replace(',', '.')), period=period)
        expected, without = totals() or (expected, without)
        if len(found) == expected and (expected or browser.js("document.body.innerText.includes('Total 0')")) and totals() == (expected, without):
            return found, without
        browser.js("window.scrollTo(0,document.documentElement.scrollHeight),window.dispatchEvent(new Event('scroll')),true")
        time.sleep(.45)
    raise ValueError(f'公开佣金仅载入 {len(found)}/{expected}')


def ranking(day):
    products = product_days.load_day((daily.OUT/'商品表现原表'/f'{day}.xlsx').read_bytes(), day)
    ordered = sorted(((pid, r) for pid, r in products.items() if r['gmv'] is not None), key=lambda item: (-item[1]['gmv'], int(item[0])))
    return [dict(pid=pid, name=r['name'], shopSales=r['gmv']) for pid, r in ordered[:10]]


# Read only the result of choosing an actual calendar day in the product UI.
# The browser supplies an exact IDR amount while the KPI card abbreviates it.
OBSERVER = """(()=>{const original=XMLHttpRequest.prototype.send;
 XMLHttpRequest.prototype.send=function(body){try{
 const q=JSON.parse(body), v=q.variables;
 if(q.operationName==='QueryAmsCampaignPerformanceDetailByProductQuery' &&
 v.itemId===PID && Number(v.startTime)===START && Number(v.endTime)===START+86399 &&
 v.orderType==='QUERY_BY_CONFIRMED_ORDER' && v.channel==='AllChannel' && v.commissionType==='OPEN_CAMPAIGN'){
 this.addEventListener('load',()=>{try{
 const rows=JSON.parse(this.responseText)?.data?.QueryAMSCampaignPerformanceDetailByProduct?.list;
 if(!Array.isArray(rows))return;
 const r=rows.find(x=>String(x.itemId)===PID);
 if(r && [r.gmv,r.estCommission,r.orders,r.itemSold].every(x=>x!=null && x!=='' && Number.isFinite(Number(x)))){
 document.documentElement.dataset.amsMetric=JSON.stringify({sales:Number(r.gmv)/100000,orders:Number(r.orders),items:Number(r.itemSold),commission:Number(r.estCommission)/100000});
 }else if(!rows.length){document.documentElement.dataset.amsMetric=JSON.stringify({unreported:true})}
 }catch{}});}
 }catch{} return original.call(this,body)};})()"""


def performance(browser, pid, day):
    path = f'open_campaign/product_analytics/{pid}?item_id={pid}'
    open_page(browser, path, "document.body.innerText.includes('Key Metrics') && document.querySelector('[placeholder=\"Search by item id\"]')?.value===" + json.dumps(pid))
    ui.wait(lambda: browser.js("document.body.innerText.includes('Confirmed Orders') && /\\d{2}-\\d{2}-\\d{4}/.test(document.querySelector('.self-panel-value')?.innerText||'')"))
    # The initial date is revised after the asynchronous store settings load.
    ui.wait(lambda: browser.js("document.body.innerText.includes('Last update time:') && /[0-9]/.test(document.body.innerText.split('Key Metrics').pop().split('Channel Breakdown')[0])"))
    time.sleep(2)
    start = int(datetime.combine(day, datetime.min.time(), daily.ZONE).timestamp())
    script = OBSERVER.replace('PID', json.dumps(pid)).replace('START', str(start))
    browser.js("(()=>{const s=document.createElement('script');s.textContent="+json.dumps(script)+";document.head.append(s);s.remove();return true})()")
    for _ in range(3):
        browser.js("""document.querySelector('[placeholder="Select Date"]').click(),true""")
        try:
            ui.wait(lambda: browser.js("""[...document.querySelectorAll('li[role=menuitem]')].some(e=>e.offsetWidth && e.textContent.trim()==='By Day')"""),3)
            break
        except RuntimeError:
            continue
    by_day = """(()=>{const e=[...document.querySelectorAll('li[role=menuitem]')].find(e=>e.offsetWidth && e.textContent.trim()==='By Day');if(!e)return false;e.click();return true})()"""
    ui.wait(lambda:browser.js(by_day))
    header = ".eds-react-date-picker__header"
    target = day.strftime('%b%Y')
    for _ in range(4):
        month = ui.wait(lambda:browser.js("document.querySelector("+json.dumps(header)+")?.textContent.trim()"))
        if month == target:
            break
        current = datetime.strptime(month, '%b%Y').date()
        direction = 'right' if day.replace(day=1)>current else 'left'
        browser.js("document.querySelector("+json.dumps(header+' .icon-arrow-'+direction+'[aria-label="arrow-down-bold"]')+").click(),true")
    else:
        raise ValueError('日期超出可选月份')
    cell = """(()=>{const e=[...document.querySelectorAll('.eds-react-date-picker__table-cell')].find(x=>x.textContent===DAY&&!/out-of-range|disable/.test(x.className));if(!e)return false;e.click();return true})()"""
    if not browser.js(cell.replace('DAY', json.dumps(str(day.day)))):
        raise ValueError('平台未开放该日')
    stamp = day.strftime('%d-%m-%Y')
    ui.wait(lambda:browser.js("document.querySelector('.self-panel-value')?.innerText.trim()==="+json.dumps(stamp)))
    return ui.wait(lambda: browser.js("JSON.parse(document.documentElement.dataset.amsMetric||'null')"), 15)


def read_product(browser, pid, day):
    for attempt in range(2):
        try:
            return performance(browser, pid, day)
        except (ValueError, RuntimeError):
            if attempt:
                raise


def changes(previous, current, stamp):
    events = []
    for pid in sorted(previous.keys() | current.keys()):
        old, new = previous.get(pid), current.get(pid)
        if old is None or new is None or (old['rate'], old['status'], old['period']) != (new['rate'], new['status'], new['period']):
            events.append(dict(pid=pid, at=stamp, name=(new or old)['name'], old=old, new=new))
    return events


def save(path, data):
    daily.atomic(path, json.dumps(data, ensure_ascii=False, allow_nan=False).encode())


def collect(day):
    ROOT.mkdir(parents=True, exist_ok=True)
    dest = ROOT/'监控.json'
    with (ROOT/'.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        previous = json.loads(dest.read_bytes()) if dest.exists() else {}
        stamp = datetime.now(daily.ZONE).isoformat(timespec='seconds')
        browser = None
        try:
            top = ranking(day)
            browser = object.__new__(ui.Browser)
            browser.ids = ui.jxa('JSON.stringify(openStorePage('+json.dumps(BASE+'homepage')+').ids)')
            overview = sales(browser)
            rates, without = commissions(browser)
            metric_day = date.fromisoformat(overview['day'])
            history = dict(previous.get('salesHistory', {}))
            history[overview['day']] = overview['channels']
            events = list(previous.get('events', []))
            if 'rates' in previous:
                events.extend(changes(previous['rates'], rates, stamp))
            # Keep dated observations even when the same AMS date appears on two rank days.
            observed_path = ROOT/'单品逐日'/f'{metric_day}.json'
            observed = json.loads(observed_path.read_bytes()) if observed_path.exists() else {}
            prior_path = ROOT/'单品逐日'/f'{metric_day-timedelta(days=1)}.json'
            prior = json.loads(prior_path.read_bytes()) if prior_path.exists() else {}
            for row in top:
                try:
                    row['ams'] = read_product(browser, row['pid'], metric_day)
                    observed[row['pid']] = row['ams']
                except (ValueError, RuntimeError) as exc:
                    row['error'] = str(exc)
                if 'error' in row and row['pid'] in observed:
                    row['ams'] = observed[row['pid']]
                    del row['error']
                if row['pid'] not in prior:
                    try:
                        prior[row['pid']] = read_product(browser, row['pid'], metric_day-timedelta(days=1))
                    except (RuntimeError, ValueError):
                        pass  # The comparison stays blank when the platform has no verified observation.
                row['previousSales'] = prior.get(row['pid'], {}).get('sales')
                before = row['previousSales']
                after = row.get('ams', {}).get('sales')
                row['salesChange'] = (after/before-1)*100 if before and after is not None else None
            save(prior_path, prior)
            save(observed_path, observed)
            data = dict(at=stamp, rankDay=day.isoformat(), metricDay=overview['day'], salesHistory=history,
                        rates=rates, without=without, events=events, top=top)
            save(ROOT/'每日快照'/f'{day}.json', data)
            save(dest, data)
            failures = sum('error' in row for row in top)
            save(ROOT/'采集状态.json', dict(at=stamp, error=f'{failures} 个单品待补采' if failures else None))
            print(f"AMS 站内前 {len(top)} 款，公开佣金 {len(rates)} 款，业绩日期 {metric_day}，待补采 {failures}", flush=True)
            if failures:
                raise RuntimeError(f'{failures} 个单品待补采')
        except Exception as exc:
            save(ROOT/'采集状态.json', dict(at=stamp, error=str(exc)))
            raise
        finally:
            if browser is not None and getattr(browser,'ids',None):
                browser.close()


if __name__ == '__main__':
    collect(datetime.now(daily.ZONE).date()-timedelta(days=1))
