"""Archive the complete Live and sold out sales template from the Indonesia C store."""
import json
import re
import shutil
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree
from zipfile import ZipFile
from zoneinfo import ZoneInfo

from catalog import OUTPUT, PROJECT, STORE, atomic, digest
from seller import Seller
from workflow import exclusive

FOLDER = PROJECT / '01_母表'
ARCHIVE = OUTPUT / '在架母表同步'
PREFIX = 'C店商品文档母表_' + STORE + '_'


def today():
    return datetime.now(ZoneInfo('Asia/Jakarta')).strftime('%Y%m%d')


@lru_cache(maxsize=12)
def summary(path, mtime_ns):
    with ZipFile(path) as book:
        if book.testzip():
            raise ValueError('导出文件损坏')
        strings = [''.join(node.itertext()) for node in ElementTree.fromstring(book.read('xl/sharedStrings.xml'))]
        sheet = ElementTree.fromstring(book.read('xl/worksheets/sheet1.xml'))
    pids = set()
    variants = 0
    verified = False
    for row in sheet.findall('.//{*}sheetData/{*}row'):
        number = int(row.get('r'))
        fields = {}
        for cell in row.findall('{*}c'):
            value = cell.findtext('{*}v')
            if value is not None:
                column = re.sub(r'\d+', '', cell.get('r'))
                fields[column] = strings[int(value)] if cell.get('t') == 's' else value
        if number == 2:
            condition = json.loads(fields.get('E') or '{}').get('search_condition')
            verified = fields.get('A') == 'sales_info' and fields.get('D') == STORE and condition == {'product_status': [1]}
        elif number > 6 and any(fields.values()):
            pid = fields.get('A', '')
            if not pid.isdigit() or not fields.get('B'):
                raise ValueError('销售模板中的商品 ID 或标题不完整')
            pids.add(pid)
            variants += 1
    if not verified:
        raise ValueError('模板店铺、类型或全店在架筛选不匹配')
    if not pids:
        raise ValueError('本次模板没有商品行，请核对卖家中心在架数量')
    return {'products': len(pids), 'rows': variants}


def latest():
    files = sorted(FOLDER.glob(PREFIX+'[0-9]'*8+'.xlsx'), reverse=True)
    if not files:
        return {}
    path = files[0]
    return dict(date=path.stem[-8:], name=path.name, **summary(path, path.stat().st_mtime_ns))


def sync():
    with exclusive():
        day = today()
        target = FOLDER / (PREFIX+day+'.xlsx')
        previous = target.read_bytes() if target.exists() else None
        ARCHIVE.mkdir(exist_ok=True, parents=True)
        with TemporaryDirectory(dir=ARCHIVE) as staging:
            seller = Seller(export_tab=True)
            try:
                source = seller.export_live_sales(Path(staging))
            finally:
                seller.close()
            counts = summary(source, source.stat().st_mtime_ns)
            if today() != day:
                raise ValueError('同步期间印尼日期已切换，请重新同步')
            if (target.read_bytes() if target.exists() else None) != previous or any(
                    (FOLDER / (prefix+target.name)).exists() for prefix in ('~$', '.~')):
                raise ValueError('母表正在编辑或已变更，请关闭工作簿后重新同步')
            data = source.read_bytes()
            if data != previous:
                if previous is not None:
                    backup = ARCHIVE / (target.stem+'_'+digest(previous)[:16]+'.xlsx')
                    if not backup.exists():
                        shutil.copy2(target, backup)
                atomic(target, data)
            return counts
