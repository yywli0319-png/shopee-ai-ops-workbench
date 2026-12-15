"""Midnight product vouchers for Indonesia C store. Shopee remains the source of truth."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
import json
import re
import base64
from catalog import PID
from pathlib import Path
import time

from seller import Seller, J, HOST, until
from workflow import exclusive

WIB = timezone(timedelta(hours=7))
LIST = '/portal/marketing/vouchers/list'
NEW = '/portal/marketing/vouchers/new'
PRODUCTS = '/portal/product/list/live/all'
PRESETS = {
    '90000000014': ('祛痘凝胶', 800000000001, 'G', 25000),
    '90000000009': ('焕亮面霜', 800000000002, 'M', 29000),
}
FORM = Path(__file__).with_name('voucher_form.js')


def positive(n):
    if type(n) is not int or n < 1:
        raise ValueError('金额和使用次数须为正整数')
    return n


def selections(body):
    first, last = (date.fromisoformat(body[k]) for k in ('start', 'end'))
    span = (last - first).days + 1
    if span < 1:
        raise ValueError('末场日期不能早于首场日期')
    rows = body['products']
    if not isinstance(rows, list) or not rows or len(set(r['pid'] for r in rows)) != len(rows):
        raise ValueError('请选择商品，每个 PID 只选一次')
    for k in ('fromTime','toTime'):
        if not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', body.get(k,'')):
            raise ValueError('请输入雅加达起止时间 HH:MM')
    for row in rows:
        if not PID.fullmatch(str(row['pid'])):
            raise ValueError('无效商品 PID')
        if row.get('mode')=='fixed':
            if type(row['minimum']) is not int or row['minimum']<0:
                raise ValueError('满减门槛须为非负整数')
            positive(row['discount'])
        elif row.get('mode')=='target':
            positive(row['target'])
        else:
            raise ValueError('请选择固定满减或单件目标价')
        positive(row['quantity'])
    return [first + timedelta(days=i) for i in range(span)], rows


def read_page(seller, path, params, body=None):
    # Replay the list request made by this tab, preserving its current shop context.
    seller.wait('performance.getEntriesByType("resource").some(e=>new URL(e.name).pathname==='+J(path)+')',
                '未找到卖家中心列表请求')
    seller.js("""
      const url = new URL(performance.getEntriesByType('resource').find(e=>new URL(e.name).pathname==="""+J(path)+""").name);
      for (const [k,v] of Object.entries("""+J(params)+""")) url.searchParams.set(k,v);
      window.__voucherRead = null;
      fetch(url,"""+J({} if body is None else {'method':'POST','headers':{'Content-Type':'application/json'},'body':json.dumps(body)})+""").then(r=>r.json()).then(r=>window.__voucherRead=r).catch(e=>window.__voucherRead={message:String(e)});
    """)
    response = until(lambda: seller.js('return window.__voucherRead'), '获取 Shopee 数据超时')
    if response.get('code') != 0 or not isinstance(response.get('data'), dict):
        raise ValueError('Shopee 列表读取失败：'+str(response.get('message','未知错误')))
    return response['data']


def current_products(seller, selected):
    seller.goto(PRODUCTS)
    products = {}
    params = {'page_size':48}
    while True:
        data = read_page(seller, '/api/v3/opt/mpsku/list/v2/search_product_list', params)
        before = len(products)
        products.update((str(p['id']),p) for p in data['products'])
        info = data['page_info']
        if all(r['pid'] in products for r in selected) or len(products)>=int(info['total']):
            break
        if not info.get('cursor') or len(products)==before:
            raise ValueError('在架商品分页不完整')
        params['cursor'] = info['cursor']
    result = {}
    for row in selected:
        pid = row['pid']
        p = products.get(pid)
        if not p:
            raise ValueError('未找到在架商品 '+pid)
        name = PRESETS[pid][0] if pid in PRESETS else p['name']
        model = next((m for m in p.get('model_list', []) if m['name'].replace(' ','').lower()=='1pcs'),None)
        price = None
        if model:
            prices = model['price_detail']
            amount = Decimal(str(prices.get('promotion_price') or 0))
            if amount<=0:
                amount = Decimal(str(prices['origin_price']))
            if amount!=int(amount):
                raise ValueError('参考售价含非整盾金额')
            price = int(amount)
        if row['mode']=='target':
            if price is None or price<=row['target']:
                raise ValueError(name+'：目标价模式需要可核实的 1pcs 售价且高于券后价')
            minimum, discount = price, price-row['target']
        else:
            minimum, discount = row['minimum'], row['discount']
        result[pid] = dict(pid=pid, title=p['name'], label=name, price=price,
                           minimum=minimum, discount=discount, quantity=row['quantity'])
    return result


def online(seller):
    seller.goto(LIST)
    result = {}
    offset = 0
    while True:
        page = read_page(seller, '/api/marketing/v3/voucher/list/', {'limit':50, 'offset':offset})
        items = page['voucher_list']
        before = len(result)
        result.update((v['voucher_id'],v) for v in items)
        offset += len(items)
        if len(result) >= int(page['total_count']):
            return list(result.values())
        if not items or len(result)==before:
            raise ValueError('优惠券分页不完整，请重新核对')


def classify(row, vouchers):
    start, end = row['startEpoch'], row['endEpoch']
    for v in vouchers:
        rule = v.get('rule') or {}
        ids = [str(i['itemid']) for i in rule.get('items') or []]
        same_code = v['voucher_code']==row['code']
        same_slot = row['pid'] in ids and v['start_time']==start and v['end_time']==end
        if not same_code and not same_slot:
            continue
        matches = (same_slot and ids==[row['pid']] and rule.get('usecase')==2 and
                   Decimal(v['value'])==row['discount'] and Decimal(v['min_price'])==row['minimum'] and
                   v.get('discount')==0 and v['usage_limit']==row['quantity'] and
                   rule.get('usage_limit_per_user')==1 and rule.get('display_voucher_early') is False and
                   rule.get('reward_type')==0 and v.get('fe_status')==1)
        if not matches:
            return '配置冲突', v['voucher_code']
        # A second voucher for this product and hour needs human reconciliation.
        if sum(1 for x in vouchers if x['start_time']==start and x['end_time']==end and
               any(str(i['itemid'])==row['pid'] for i in (x.get('rule') or {}).get('items') or [])) > 1:
            return '同场有多张券', v['voucher_code']
        return '已核验', v['voucher_code']
    if start <= datetime.now(WIB).timestamp():
        return '时段已开始或结束', ''
    return '待创建', ''


def set_time(seller, field, day, clock):
    hour, minute = map(int,clock.split(':'))
    root = 'document.getElementById('+J(field)+')'
    seller.js('const r='+root+";if(!r.classList.contains('eds-react-popover-open'))r.querySelector('input').click()")
    seller.wait(root+".querySelectorAll('.time-box').length===84 && "+root+".querySelector('button').offsetWidth>0", '等待日期选择器')
    for _ in range(120):
        if seller.js('return midnightVoucher.day('+root+','+J(day)+')'):
            break
        # Target seasons may cross a month boundary. Both calendars open on an existing value.
        seller.js('const r='+root+";const current=r.querySelector('.date-box').innerText.replace(/\\s/g,' ');"
                  "const m=current.match(/([A-Za-z]+)\\s*(\\d{4})/);if(!m)throw Error('无法读取月份');"
                  "const ahead=Date.parse('1 '+m[1]+' '+m[2]+' GMT') < Date.parse("+J(day[:7]+'-01T00:00:00Z')+");"
                  "const arrow=r.querySelector(ahead?'.icon-arrow-right':'.icon-arrow-left');"
                  "if(!arrow)throw Error('无法切换月份');arrow.parentElement.click()")
    else:
        raise ValueError('目标月份不可选')
    for index in (hour,24+minute):
        seller.js(root+f".querySelectorAll('.time-box')[{index}].click()")
    seller.js(root+".querySelector('button').click()")
    expected = date.fromisoformat(day).strftime('%d-%m-%Y') + ' '+clock
    seller.wait(root+'.querySelector("input").value==='+J(expected), '印尼使用时段核对失败', 5)


def prepare(seller, row):
    seller.js('location.href='+J(HOST+NEW+'?usecase=2'))
    seller.ready(NEW)
    seller.wait("!!document.getElementById('endDate')", '等待商品券表单')
    seller.js(FORM.read_text()+';midnightVoucher.fields('+J(row)+')')
    set_time(seller, 'endDate', row['endDate'], row['toTime'])
    set_time(seller, 'startDate', row['date'], row['fromTime'])
    seller.js("midnightVoucher.button('Add Products').click()")
    seller.wait("!!document.querySelector('.eds-react-modal tr input[type=checkbox]')", '等待商品选择器')
    if not seller.js('return midnightVoucher.pickProduct('+J(row['pid'])+')'):
        seller.js('midnightVoucher.search('+J(row['title'])+')')
        seller.wait('midnightVoucher.pickProduct('+J(row['pid'])+')', '商品选择器未找到指定 PID')
    seller.wait("document.body.innerText.includes('1 product(s) selected') && "
                "[...document.querySelectorAll('tr')].some(r=>r.offsetWidth&&r.innerText.includes("+J(row['title'])+"))",
                '未确认已选商品')
    seller.js('midnightVoucher.verify('+J(row)+')')


def run(body):
    days, selected = selections(body)
    with exclusive():
        seller = Seller(export_tab=True)  # Owns a separate tab and checks sample_store_id on each action.
        try:
            products = current_products(seller, selected)
            rows = []
            for day in days:
                for p in products.values():
                    begin = datetime.fromisoformat(day.isoformat()+'T'+body['fromTime']).replace(tzinfo=WIB)
                    finish = datetime.fromisoformat(day.isoformat()+'T'+body['toTime']).replace(tzinfo=WIB)
                    if finish<=begin:
                        finish+=timedelta(days=1)
                    if finish-begin<timedelta(hours=1):
                        raise ValueError('Shopee 商品券使用时段至少 1 小时')
                    key = f"{p['pid']}/{begin.isoformat()}/{finish.isoformat()}"
                    suffix = base64.b32encode(sha256(key.encode()).digest()).decode()[:5]
                    if p['pid'] in PRESETS and day.year==2026 and body['fromTime']=='00:00' and body['toTime']=='01:00':
                        suffix = PRESETS[p['pid']][2]+day.strftime('%m%d')
                    rows.append(dict(p,date=day.isoformat(),endDate=finish.date().isoformat(),
                                     fromTime=body['fromTime'],toTime=body['toTime'],
                                     startEpoch=int(begin.timestamp()),endEpoch=int(finish.timestamp()),
                                     code='CYEE'+suffix,name=f"商品券 {p['pid']} {day:%m%d} {begin:%H%M}"))
            token = sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()
            publish = body['action']=='voucher-create'
            if publish and body.get('preview') != token:
                raise ValueError('商品售价或参数已变化，请重新核对预览')
            existing = online(seller)
            for row in rows:
                row['status'], row['onlineCode'] = classify(row, existing)
            if publish and all(r['status'] in ('待创建','已核验') for r in rows):
                for row in rows:
                    if row['status'] != '待创建':
                        continue
                    try:
                        fresh = online(seller)
                        row['status'], row['onlineCode'] = classify(row, fresh)
                        if row['status']=='已核验':
                            continue
                        if row['status']!='待创建':
                            break
                        prepare(seller, row)
                        if row['startEpoch'] <= datetime.now(WIB).timestamp():
                            raise ValueError('场次已开始，请重新核对')
                        seller.js('midnightVoucher.verify('+J(row)+");midnightVoucher.button('Confirm').click()")
                        seller.wait("document.body.innerText.includes('successfully created') || "
                                    "location.pathname.endsWith('/list')", '提交结果待核对，请重新预览', 18)
                        for _ in range(3):
                            state, code = classify(row, online(seller))
                            if state=='已核验':
                                break
                            time.sleep(1)
                        if state!='已核验':
                            raise ValueError('平台记录尚未匹配，请重新预览')
                        row.update(status='已创建并核验', onlineCode=code)
                    except Exception as exc:
                        row['status']='需核对：'+str(exc)
                        break
            return {'rows':rows, 'preview':token}
        finally:
            seller.close()
