"""Local product photos and Shopee's native media workbook."""
import hashlib
import io
import json
import os
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import ZipFile

from lxml import etree as ET
from openpyxl import load_workbook
from PIL import Image, ImageChops, ImageStat

HERE = Path(__file__).resolve().parent
PROJECT = Path(os.getenv('WORKBENCH_ROOT', str(HERE)))
LIBRARY = Path(os.getenv('SHOPEE_MEDIA_LIBRARY', str(PROJECT / 'workspace_data/media_library')))
CONTENT = PROJECT / 'workspace_data/outputs/content'
OUTPUT = CONTENT / 'workbench'
STORE = os.getenv('SHOPEE_STORE_ID', '1000000001')
HANDLE = os.getenv('SHOPEE_STORE_HANDLE', 'sample_store_id')
COLUMNS = 'EFGHIJKLM'
PID = re.compile(r'[1-9]\d{5,15}')
SUFFIXES = {'.jpg', '.jpeg', '.png'}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def atomic(path, data):
    temp = path.with_suffix(path.suffix + '.part')
    temp.write_bytes(data)
    os.replace(temp, path)


def save_json(path, obj):
    atomic(path, json.dumps(obj, ensure_ascii=False, indent=2).encode())


def gallery(name):
    if not isinstance(name, str) or name in ('', '.', '..') or Path(name).name != name:
        raise ValueError('图库名称无效')
    folder = LIBRARY / name
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError('图库已移动或不存在')
    indexed, extra = {}, []
    for path in sorted(folder.iterdir()):
        if path.name.startswith('.') or not path.is_file() or path.suffix.lower() not in SUFFIXES:
            continue
        if path.is_symlink():
            raise ValueError('图库中存在外部文件链接')
        slot=re.fullmatch(r'(?:组\s*)?([1-9])',path.stem)
        if not slot:
            extra.append(path.name)
            continue
        index = int(slot[1])
        if index in indexed:
            raise ValueError(f'{name} 的 {index} 号图重复')
        indexed[index] = path
    if not indexed or sorted(indexed) != list(range(1, len(indexed) + 1)):
        raise ValueError(f'{name} 需要从 1 开始连续编号，最多 9 张')
    return [indexed[i] for i in sorted(indexed)], extra


def media_files(group):
    if not isinstance(group,str) or not group or group.startswith('.') or Path(group).name!=group:
        raise ValueError('无效的图库分类')
    folder=LIBRARY/group
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError('图库不存在')
    return sorted(p for p in folder.iterdir() if not p.name.startswith('.') and p.is_file() and not p.is_symlink() and p.suffix.lower() in SUFFIXES)


def listing_files(spec):
    from media_names import settings
    if isinstance(spec,str):
        return gallery(settings(spec).get('现用图库',spec))[0]
    if not isinstance(spec,dict):
        raise ValueError('请选择图库')
    cover=next((p for p in media_files(spec['group']) if p.name==spec['cover']),None)
    if cover is None:
        raise ValueError('请选择套组主图')
    if spec.get('main_pid'):
        if not PID.fullmatch(spec['main_pid']):
            raise ValueError('主商品 PID 无效')
        return [cover]
    main=spec['main']
    details=gallery(settings(main).get('现用图库',main))[0][1:]
    return [cover,*details]


def hashes(paths):
    return [digest(p.read_bytes()) for p in paths]


def folder_label(name):
    value = name.replace(' - 新', '新版').replace(' - 旧', '旧版')
    label = re.sub(r'[^A-Za-z0-9\u4e00-\u9fff]', '', value)
    if not label or label != value or len(label) > 30:
        return (label[:21] or '商品') + digest(name.encode())[:8]
    return label


def columns(cell):
    return re.sub(r'\d+$', '', cell.get('r'))


class MediaBook:
    def __init__(self, path):
        with ZipFile(path) as z:
            self.strings = ET.fromstring(z.read('xl/sharedStrings.xml'))
            self.sheet = ET.fromstring(z.read('xl/worksheets/sheet1.xml'))
        self.path = path
        strings = [''.join(s.itertext()) for s in self.strings]
        self.rows = self.sheet.findall('.//{*}sheetData/{*}row')
        self.items = {}
        self.headers = {}
        for row in self.rows:
            fields = {}
            for cell in row.findall('{*}c'):
                v = cell.findtext('{*}v')
                if v is not None:
                    fields[columns(cell)] = strings[int(v)] if cell.get('t') == 's' else v
                elif cell.get('t') == 'inlineStr':
                    fields[columns(cell)] = ''.join(cell.itertext())
            pos = int(row.get('r'))
            if pos <= 6:
                self.headers[pos] = fields
            elif fields.get('A'):
                pid = fields['A']
                if not PID.fullmatch(pid) or pid in self.items:
                    raise ValueError('媒体模板中商品编号重复或无效')
                self.items[pid] = fields
        tech = self.headers[1]
        expected = ['ps_item_cover_image'] + [f'ps_item_image.{i}' for i in range(1, 9)]
        if (self.headers[2].get('A'), self.headers[2].get('D')) != ('media_info', STORE) or [tech.get(c) for c in COLUMNS] != expected:
            raise ValueError('店铺或媒体模板结构不匹配')

    def build(self, destination, replacements):
        """Retain native metadata, styles and variation cells. Include just selected PIDs."""
        from copy import deepcopy
        sheet = deepcopy(self.sheet)
        strings = deepcopy(self.strings)
        ns = sheet.nsmap[None]
        indexes = {''.join(s.itertext()): i for i, s in enumerate(strings)}
        expected = {}
        for row in sheet.findall('.//{*}sheetData/{*}row'):
            old = int(row.get('r'))
            if old <= 6:
                continue
            cell_a = row.find(f'{{*}}c[@r="A{old}"]')
            v = cell_a.findtext('{*}v') if cell_a is not None else None
            pid = ''.join(self.strings[int(v)].itertext()) if v and cell_a.get('t') == 's' else v
            if pid not in replacements:
                row.getparent().remove(row)
                continue
            urls = replacements[pid]
            if not 1 <= len(urls) <= 9 or len(set(urls)) != len(urls):
                raise ValueError('图片数量或顺序有误')
            new = 7 + len(expected)
            row.set('r', str(new))
            expected[pid] = dict(self.items[pid])
            cells = {columns(c): c for c in row.findall('{*}c')}
            for col, cell in cells.items():
                cell.set('r', f'{col}{new}')
            for index, col in enumerate(COLUMNS):
                url = urls[index] if index < len(urls) else None
                cell = cells.get(col)
                if cell is None and url:
                    cell = ET.Element(f'{{{ns}}}c', r=f'{col}{new}')
                    following = next((c for c in row if (len(columns(c)),columns(c)) > (1,col)), None)
                    if following is None:
                        row.append(cell)
                    else:
                        following.addprevious(cell)
                if cell is None:
                    continue
                for child in list(cell):
                    cell.remove(child)
                if url:
                    if url not in indexes:
                        indexes[url] = len(strings)
                        ET.SubElement(ET.SubElement(strings, f'{{{ns}}}si'), f'{{{ns}}}t').text = url
                    cell.set('t', 's')
                    ET.SubElement(cell, f'{{{ns}}}v').text = str(indexes[url])
                    expected[pid][col] = url
                else:
                    cell.attrib.pop('t', None)
                    expected[pid].pop(col, None)
        if set(expected) != set(replacements) or not expected:
            raise ValueError('提交的 PID 未完整匹配到模板')
        dim = sheet.find('{*}dimension')
        if dim is not None:
            dim.set('ref', re.sub(r'\d+$', str(6 + len(expected)), dim.get('ref')))
        strings.set('count', str(len(sheet.xpath('.//*[local-name()="c" and @t="s"]'))))
        strings.set('uniqueCount', str(len(strings)))
        updated = {'xl/worksheets/sheet1.xml': sheet, 'xl/sharedStrings.xml': strings}
        with ZipFile(self.path) as src, ZipFile(destination, 'w') as out:
            for entry in src.infolist():
                node = updated.get(entry.filename)
                out.writestr(entry, ET.tostring(node, encoding='utf-8', xml_declaration=True) if node is not None else src.read(entry.filename))
        saved = MediaBook(destination)
        if saved.items != expected or saved.headers != self.headers:
            raise ValueError('提交表回读核对失败')


def cloud_index(path):
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        rows = iter(wb.active.values)
        header = next(rows)
        if not (header[:3] == ('Nama File', 'Nama Folder', 'Link File') or
                tuple(str(v).lower() for v in header[:3]) in [('file name','folder name','file link'),('file name','folder name','file url')]):
            raise ValueError(f'媒体空间清单列名无法识别：{header[:3]}')
        index = {}
        for name, group, url, *_ in rows:
            if name and group and url:
                index.setdefault((group, name), []).append(url)
        return index
    finally:
        wb.close()


def trusted_url(url):
    parts = urlsplit(url)
    host = parts.hostname or ''
    return parts.scheme == 'https' and (host.endswith('.susercontent.com') or host == 'cf.shopee.co.id') and not parts.username and not parts.password


@lru_cache(maxsize=48)
def fetch(url):
    if not trusted_url(url):
        raise ValueError('非 Shopee 图片地址')
    r = subprocess.run(['curl','--fail','--silent','--show-error','--max-time','24','--retry','1',
                        '--max-filesize','10000000',url], capture_output=True)
    if r.returncode:
        raise RuntimeError('读取 Shopee 图片失败，请检查网络后重试')
    return r.stdout


def thumbnail(data):
    with Image.open(io.BytesIO(data)) as im:
        return im.convert('RGB').resize((160,160), Image.Resampling.LANCZOS)


def distance(a,b):
    return sum(ImageStat.Stat(ImageChops.difference(a,b)).mean) / 3


def matched(fields, files):
    urls = [fields.get(c) for c in COLUMNS]
    if urls[:len(files)].count(None) or any(urls[len(files):]):
        return False
    refs = [thumbnail(p.read_bytes()) for p in files]
    def slot(pair):
        i,url = pair
        online = thumbnail(fetch(url))
        scores = [distance(online, ref) for ref in refs]
        return scores[i] < 3 and scores[i] == min(scores)
    with ThreadPoolExecutor(max_workers=5) as pool:
        return all(pool.map(slot, enumerate(urls[:len(files)])))

