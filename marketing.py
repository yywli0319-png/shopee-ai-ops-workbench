"""Read the C store's promotion schedules in Jakarta time."""
import json
import time
from datetime import datetime, timedelta, timezone

from catalog import PROJECT, save_json
from seller import Seller
from vouchers import online as read_vouchers, read_page
from workflow import exclusive

REPORT = PROJECT / 'workspace_data/outputs/价格与活动/营销监控/最近巡检.json'
DAY = 86400
WIB = timezone(timedelta(hours=7))
DISCOUNT = '/api/marketing/v3/public/discount/list/'
FLASH = '/api/marketing/v4/shop_flash_sale/get_shop_flash_sale_list/'


def stamp(epoch):
    return datetime.fromtimestamp(epoch, WIB).strftime('%Y-%m-%d %H:%M')


def records(seller, path, status):
    discount = path == DISCOUNT
    field = 'discounts' if discount else 'flash_sale_list'
    offset = 0
    seen = set()
    while True:
        paging = dict(offset=offset, limit=10)
        if discount:
            data = read_page(seller, path, {}, dict(paging, time_status=status, discount_type=0))
        else:
            data = read_page(seller, path, dict(paging, type=status))
        rows, total = data[field], data['total_count']
        if not isinstance(rows, list) or type(total) is not int or total < 0 or (not rows and offset < total):
            raise ValueError('活动列表分页不完整')
        for row in rows:
            if discount:
                info, = [v for v in row.values() if isinstance(v, dict) and 'discount_id' in v]
                ident = (row['discount_type'], info['discount_id'])
                row = dict(info, category=row['discount_type'])
            else:
                ident = row['flash_sale_id']
            if ident in seen:
                raise ValueError('活动分页有重复，请重新巡检')
            seen.add(ident)
            yield row
        offset += len(rows)
        if offset >= total:
            return


def discounts(seller, now):
    seller.goto('/portal/marketing/list/discount')
    campaigns = list(records(seller, DISCOUNT, 0))
    rows = []
    for c in sorted(campaigns, key=lambda v: v['end_time']):
        end = c['end_time']
        if end < now - DAY or c['time_status'] not in (1, 2, 3):
            continue
        state = '已排期' if c['start_time'] > now else '进行中'
        issue = False
        if end <= now + 7 * DAY:
            successors = [s for s in campaigns if s['discount_id'] != c['discount_id']
                          and s['name'] == c['name'] and s['category'] == c['category']
                          and s['time_status'] in (1, 2) and s['end_time'] > end
                          and s['start_time'] <= end + 60]
            issue = not successors
            if successors:
                state = '已有同名接续，请核对商品'
            elif end <= now:
                state = '已结束，核对是否续建'
            elif end <= now + DAY:
                state = '24 小时内截止，优先续建'
            else:
                state = '7 天内截止，安排续建'
        rows.append(dict(id=str(c['discount_id']), name=c['name'],
                         category={1:'商品折扣', 2:'加购优惠', 3:'组合优惠'}.get(c['category'],'其他优惠'),
                         end=stamp(end), status=state, alert=issue))
    return rows


def flash(seller, now):
    seller.goto('/portal/marketing/shop-flash-sale/list')
    sessions = {}
    # Read upcoming first so an event becoming ongoing during the scan is retained.
    for status in (1, 2):
        for row in records(seller, FLASH, status):
            sessions[row['flash_sale_id']] = row
    horizon = now + DAY
    cursor = now
    rows = []

    def gap(start, end):
        return dict(start=stamp(start), end=stamp(end), count=None, alert=True,
                    status='未排期，需补建场次')

    for c in sorted(sessions.values(), key=lambda v: v['start_time']):
        start, end = c['start_time'], c['end_time']
        if start >= horizon or end <= now:
            continue
        if end <= start:
            raise ValueError('闪购时段起止时间异常')
        if start > cursor:
            rows.append(gap(cursor, start))
        cursor = max(cursor, end)
        count = c.get('enabled_item_count')
        state = '已开启' if start <= now else '已排期并开启'
        issue = True
        if c.get('status') in (0, 2):
            state = '开关关闭，需启用'
        elif c.get('status') != 1:
            state = '开关状态待核实'
        elif type(count) is not int or count < 0:
            state = '启用商品数待核实'
        elif count == 0:
            state = '零商品启用，需添加或启用商品'
        else:
            issue = False
        rows.append(dict(id=str(c['flash_sale_id']), start=stamp(start), end=stamp(end),
                         count=count, status=state, alert=issue))
    if cursor < horizon:
        rows.append(gap(cursor, horizon))
    return rows


VOUCHER_TYPES = {3: '新客券', 9: '关注券', 4: '回购券', 7: '短视频券', 6: '直播券'}


def voucher_coverage(label, items, now):
    current, upcoming, depleted, uncertain = [], [], [], []
    for v in items:
        start, end = v['start_time'], v['end_time']
        if end <= now or v['fe_status'] == 3:
            continue
        counts = [v.get(k) for k in ('usage_limit', 'current_usage', 'claim_quantity', 'distributed_count')]
        if (end <= start or v['fe_status'] != (1 if start > now else 2)
                or any(type(n) is not int or n < 0 for n in counts)):
            uncertain.append(v['name'])
        elif counts[0] <= counts[1] or counts[2] <= counts[3]:
            if start <= now:
                depleted.append(v['name'])
        elif start > now:
            upcoming.append(v)
        else:
            current.append(v)

    upcoming.sort(key=lambda v: v['start_time'])
    end = max((v['end_time'] for v in current), default=None)
    for v in upcoming:
        if end is None or v['start_time'] > end + 1:
            break
        end = max(end, v['end_time'])
    issue = True
    if end is None:
        status = '当前无券，需补建'
        if depleted:
            status = '名额已用完，需补券'
    elif end <= now + DAY:
        status = '24 小时内断档，优先续建'
    elif end <= now + 7 * DAY:
        status = '7 天内断档，安排续建'
    else:
        status, issue = '有券覆盖', False
    if uncertain:
        status = '请核实券状态或名额：' + '、'.join(uncertain)
        issue = True
    return dict(category=label, current='、'.join(v['name'] for v in current) or '—',
                end=stamp(end) if end is not None else '—',
                next=stamp(upcoming[0]['start_time']) if upcoming else '—',
                status=status, alert=issue)


def standing_vouchers(seller, now):
    grouped = {k: [] for k in VOUCHER_TYPES}
    for voucher in read_vouchers(seller):
        kind = voucher['rule']['usecase']
        if kind in grouped:
            grouped[kind].append(voucher)
    return [voucher_coverage(label, grouped[k], now) for k, label in VOUCHER_TYPES.items()]


def latest():
    return json.loads(REPORT.read_bytes()) if REPORT.exists() else {}


def scan():
    with exclusive():
        now = int(time.time())
        result = dict(checked=stamp(now), epoch=now)
        seller = None
        try:
            seller = Seller(export_tab=True)
            for key, read in [('discounts', discounts), ('flash', flash), ('vouchers', standing_vouchers)]:
                try:
                    result[key] = dict(rows=read(seller, now))
                except Exception as exc:
                    result[key] = dict(error=str(exc))
        except Exception as exc:
            result.update({key: dict(error=str(exc)) for key in ('discounts', 'flash', 'vouchers')})
        finally:
            if seller:
                seller.close()
        REPORT.parent.mkdir(parents=True, exist_ok=True)
        save_json(REPORT, result)
        return result
