"""Compare C-store listing copy with official live snapshots and local drafts."""
from collections import Counter
from functools import lru_cache
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from catalog import OUTPUT, STORE, PID
from copy_format import clean_title
from listing import ET, row_values
from live_roster import FOLDER, PREFIX, today
from seller import Seller
from workflow import exclusive

SNAPSHOTS = OUTPUT / '在架文案'
DRAFTS = OUTPUT / '文案草稿'
STOP = set('dan di ke yang dari pada bagi untuk dengan serta dalam ini atau the of a and for with baru new original asli best seller promo murah terbaru'.split())


def latest_basic():
    files = sorted(SNAPSHOTS.glob(f'在架_mass_update_basic_info_{STORE}_'+'[0-9]'*14+'.xlsx'))
    return files[-1] if files else None


def basic_today():
    path = latest_basic()
    # Export filename timestamps follow the browser timezone, which can differ from Jakarta.
    from datetime import datetime
    from zoneinfo import ZoneInfo
    return bool(path and datetime.fromtimestamp(path.stat().st_mtime, ZoneInfo('Asia/Jakarta')).strftime('%Y%m%d') == today())


@lru_cache(maxsize=12)
def read_snapshot(path, stamp, template):
    with ZipFile(path) as z:
        rows = row_values(z, ET.fromstring(z.read('xl/worksheets/sheet1.xml')))
    meta = rows[2]
    if (meta.get('D') != STORE or meta.get('A') != template or
            json.loads(meta.get('E','{}')).get('search_condition') != {'product_status':[1]}):
        raise ValueError('文案比对资料的店铺或在架筛选不符')
    cols = {name: col for col, name in rows[1].items()}
    title = cols['et_title_product_name']
    desc = cols.get('et_title_product_description')
    if template == 'basic_info' and not desc:
        raise ValueError('在架基础资料中缺少描述列')
    result = {}
    for n, row in rows.items():
        pid = row.get('A', '')
        if n > 6 and PID.fullmatch(pid):
            result[pid] = (row[title], row.get(desc,''))
    if not result:
        raise ValueError('文案比对资料中没有可用商品')
    return result


def sync_basic():
    with exclusive():
        SNAPSHOTS.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=SNAPSHOTS) as tmp:
            seller = Seller(export_tab=True)
            try:
                file = seller.export_live_template(Path(tmp), 'basic_info')
            finally:
                seller.close()
            read_snapshot(file, file.stat().st_mtime_ns, 'basic_info')
            file.replace(SNAPSHOTS/file.name)


def corpus(pid='', root=None, draft_id=''):
    basic = latest_basic()
    sales = sorted(FOLDER.glob(PREFIX+'[0-9]'*8+'.xlsx'))
    records = []
    details = read_snapshot(basic,basic.stat().st_mtime_ns,'basic_info') if basic else {}
    # A newer sales roster reflects additions/removals before the next basic export.
    roster = details
    if sales and (not basic or sales[-1].stat().st_mtime_ns > basic.stat().st_mtime_ns):
        roster = read_snapshot(sales[-1],sales[-1].stat().st_mtime_ns,'sales_info')
    for key,(title,_) in roster.items():
        if key != pid:
            records.append(('在架 PID '+key, title, details.get(key,('',''))[1]))
    drafts = []
    for path in sorted((DRAFTS if root is None else Path(root)).glob('*.json')):
        d = json.loads(path.read_text())
        if d.get('shop', STORE) == STORE:
            drafts.append(d)
    family = next((d.get('family',d['id']) for d in drafts if d['id']==draft_id and d.get('pid','')==pid), None)
    for d in drafts:
        if (pid and d.get('pid')==pid) or (family and d.get('family',d['id'])==family):
            continue
        label = '草稿 '+d['id'] + (' · PID '+d['pid'] if d.get('pid') else '')
        records.append((label,d['title'],d['description']))
    return CopyIndex(records, dict(live=len(roster), descriptions=sum(bool(details.get(p,('',''))[1]) for p in roster),
                                   snapshot=basic.name if basic else '', drafts=len(drafts)))


@lru_cache(maxsize=2048)
def words(value):
    return clean_title(value).casefold().split()


def keywords(value):
    return frozenset(w for w in words(value) if w not in STOP)


class CopyIndex:
    def __init__(self, records, coverage):
        self.coverage = coverage
        self.titles = [(label,keywords(title)) for label,title,_ in records if title]
        self.descriptions = [(label,Counter(words(desc))) for label,_,desc in records if desc]

    def titles_near(self, title):
        current = keywords(title)
        results = []
        for source, other in self.titles:
            score = len(current & other) / max(1,len(current | other))
            # Reordering words, repeating them or just deleting a minor term supplies no new angle.
            blocked = current == other or (score >= .55 and not current-other)
            results.append((blocked,score,source))
        return max(results, default=(False,0,''))

    def check(self, title, desc):
        matches = []
        blocked,score,source = self.titles_near(title)
        if source and (blocked or score >= .70):
            matches.append(dict(field='标题', source=source, blocked=blocked, percent=round(score*100)))
        counts = Counter(words(desc))
        best = (False,0,'')
        for label, other in self.descriptions:
            score = 2*sum((counts & other).values()) / max(1,sum(counts.values())+sum(other.values()))
            best = max(best,(counts==other,score,label))
        blocked,score,source = best
        if source and (blocked or score >= .85):
            matches.append(dict(field='描述',source=source,blocked=blocked,percent=round(score*100)))
        return dict(matches=matches,coverage=self.coverage)

    def require(self,title,desc):
        result = self.check(title,desc)
        conflicts = [m['field']+'与'+m['source']+'重复' for m in result['matches'] if m['blocked']]
        if conflicts:
            raise ValueError('；'.join(conflicts)+'。请更换小关键词或调整介绍后重试。')
        return result
