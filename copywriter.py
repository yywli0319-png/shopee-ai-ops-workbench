"""Offline Indonesian listing drafts for the C-store workbench."""
import argparse
import fcntl
import copy_duplicates
from collections import Counter
from datetime import datetime
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import tempfile
from uuid import uuid4

from openpyxl import load_workbook
from catalog import OUTPUT, PROJECT, PID, STORE, MediaBook
from workflow import recent_template
from copy_format import clean_title, titles, description, check_brand_language, pieces, profile, WELCOME

MASTER = PROJECT / '01_母表/product_master_index.xlsx'
DRAFTS = OUTPUT / '文案草稿'
# Indonesian editorial wording matched by Chinese product name, not row position.
COPY = {
    '焕亮保湿面霜': ('Krim Pencerah Niacinamide', 'Melembapkan dan Merawat Kulit Kusam', 'Krim wajah dengan niacinamide membantu menjaga kelembapan serta merawat kulit yang tampak kusam.'),
    '二合一精华防晒霜': ('2-in-1 Essence Sunscreen SPF50+ PA+++', 'SPF50+ PA+++', 'Tabir surya bertekstur essence ini memadukan perlindungan UV dengan perawatan kelembapan kulit.'),
    '水杨酸净肤洁面': ('Facial Wash Asam Salisilat', 'Untuk Kulit Berminyak', 'Pembersih wajah dengan asam salisilat dan niacinamide ini membantu membersihkan minyak berlebih. Busanya mengangkat kotoran tanpa meninggalkan rasa kesat.'),
    '净痘修护凝胶': ('Acne Spot Gel Asam Salisilat', 'Gel Totol Jerawat', 'Gel totol dengan asam salisilat dan niacinamide ini ditujukan untuk perawatan lokal pada area yang berjerawat.'),
    '复合果酸焕肤精华': ('Peeling Serum AHA BHA PHA LHA', 'Eksfoliasi Wajah', 'Serum eksfoliasi dengan empat jenis asam dan niacinamide ini membantu mengangkat sel kulit mati agar tekstur kulit terasa lebih halus.'),
    '柔顺香氛修护发膜': ('Masker Rambut Silky Scented', 'Perawatan Rambut Kusut', 'Masker rambut beraroma lembut ini membantu menghaluskan helaian rambut yang terasa kasar atau mudah kusut.'),
}

SAMPLE_CATALOG = {
    'P001': dict(bpom='', key='P001', cn='焕亮保湿面霜', name=COPY['焕亮保湿面霜'][0], sizes=['30 g'], keyword=COPY['焕亮保湿面霜'][1], body=COPY['焕亮保湿面霜'][2]),
    'P003': dict(bpom='NA18000000001', key='P003', cn='二合一精华防晒霜', name=COPY['二合一精华防晒霜'][0], sizes=['50 mL'], keyword=COPY['二合一精华防晒霜'][1], body=COPY['二合一精华防晒霜'][2]),
    'P005': dict(bpom='', key='P005', cn='水杨酸净肤洁面', name=COPY['水杨酸净肤洁面'][0], sizes=['100 mL'], keyword=COPY['水杨酸净肤洁面'][1], body=COPY['水杨酸净肤洁面'][2]),
    'P008': dict(bpom='', key='P008', cn='净痘修护凝胶', name=COPY['净痘修护凝胶'][0], sizes=['15 mL', '30 mL'], keyword=COPY['净痘修护凝胶'][1], body=COPY['净痘修护凝胶'][2]),
    'P011': dict(bpom='', key='P011', cn='复合果酸焕肤精华', name=COPY['复合果酸焕肤精华'][0], sizes=['30 mL'], keyword=COPY['复合果酸焕肤精华'][1], body=COPY['复合果酸焕肤精华'][2]),
    'P016': dict(bpom='', key='P016', cn='柔顺香氛修护发膜', name=COPY['柔顺香氛修护发膜'][0], sizes=['150 mL'], keyword=COPY['柔顺香氛修护发膜'][1], body=COPY['柔顺香氛修护发膜'][2]),
}


@lru_cache(maxsize=1)
def catalog_at(stamp):
    if not MASTER.exists():
        return {k: dict(v) for k, v in SAMPLE_CATALOG.items()}
    book=load_workbook(MASTER, read_only=True, data_only=True)
    try:
        rows=iter(book['产品总表'].values)
        header=next(rows)
        products={}
        for values in rows:
            row=dict(zip(header,values))
            cn=row['中文品名']
            if cn not in COPY or str(row['品牌']).strip().lower()!='acmebeauty':
                continue
            name,keyword,body=COPY[cn]
            sizes=[]
            for number,unit in re.findall(r'(\d+(?:\.\d+)?)\s*(ml|g)\b',str(row['净含量/规格']),re.I|re.ASCII):
                size=number+' '+('mL' if unit.lower()=='ml' else 'g')
                if size not in sizes:
                    sizes.append(size)
            key=row['产品ID']
            code=str(row.get('BPOM编码') or '').strip()
            bpom=code if re.fullmatch(r'NA[0-9]{11}',code) and len(sizes)==1 else ''
            products[key]=dict(bpom=bpom,key=key,cn=cn,name=name,sizes=sizes,keyword=keyword,body=body)
        return products
    finally:
        book.close()


def products():
    stamp = MASTER.stat().st_mtime_ns if MASTER.exists() else 0
    return catalog_at(stamp)


def listing(pid):
    if not pid:
        return ''
    if not isinstance(pid,str) or not PID.fullmatch(pid):
        raise ValueError('商品 PID 格式不正确')
    template=recent_template()
    row=MediaBook(template).items.get(pid) if template else None
    if row is None:
        raise ValueError('当前 C 店商品目录里没有这个 PID')
    return row['C']


def generate(items, pid='', selling='', usage='', mode='auto', index=None, previous=None):
    reference=listing(pid)
    selling=selling.strip()
    usage=usage.strip()
    if not isinstance(items,list) or not items:
        raise ValueError('请至少添加一款产品')
    parts=[]
    seen=set()
    for item in items:
        key=item['key']
        product=products().get(key)
        if key=='custom':
            name=item.get('name','').strip()
            detail=item.get('detail','').strip()
            size=(item.get('size') or '').strip()
            if not clean_title(name) or not detail:
                raise ValueError('自定义产品需要填写印尼语品名和一条已确认的产品特点')
            product=dict(key=key,cn=name,name=name,keyword='',body=detail,sizes=[size])
        elif not product:
            raise ValueError('产品资料已变动，请重新选择')
        size=item.get('size',None)
        if size is None:
            if len(product['sizes'])>1:
                raise ValueError(product['cn']+' 请选实际包装规格')
            size=next(iter(product['sizes']),'')
        if size not in (product['sizes'] or ['']):
            raise ValueError(product['cn']+' 的规格与资料不匹配')
        if (product['name'],size) in seen:
            raise ValueError('相同规格请合并并调整件数')
        seen.add((product['name'],size))
        qty=item.get('qty',1)
        if type(qty) is not int or not 1<=qty<=999:
            raise ValueError('件数须为 1 至 999 的整数')
        parts.append((product,size,qty))
    total=sum(qty for _,_,qty in parts)
    actual_mode='bundle' if total>1 else 'single'
    if mode not in ('auto',actual_mode):
        raise ValueError('套组至少需要两件商品；单品仅可包含一件')
    check_brand_language(selling,usage,*(v for p,size,_ in parts for v in (p['name'],p['body'],size)))
    if index is None:
        index=copy_duplicates.corpus(pid)
    for prior in (previous or []):
        for name in prior.get('titles',[]):
            index.titles.append(('本次上一版',copy_duplicates.keywords(name)))
        if prior.get('description'):
            index.descriptions.append(('本次上一版',Counter(copy_duplicates.words(prior['description']))))
    names=titles(parts,selling,index)
    desc=description(parts,selling,usage)
    check=index.check(names[0],desc)
    if any(m['field']=='描述' and m['blocked'] for m in check['matches']):
        lead=parts[0][0]
        aspects,ingredients,audience,steps=profile(lead)
        alternatives=[]
        if selling:
            alternatives.append(selling)
        for fact in pieces(ingredients)+pieces(audience)+pieces(steps)+pieces(aspects):
            fact=fact.strip().rstrip('.')
            if fact:
                alternatives.append(f"{lead['name']} — {fact}.")
        if lead['key']=='custom':
            alternatives.extend([lead['body'],usage])
        if len(parts)>1 or parts[0][2]>1:
            alternatives.append('Isi paket ini: '+', '.join(f"{q} × {p['name']} {size}".strip() for p,size,q in parts)+'.')
        title_words=copy_duplicates.keywords(names[0])
        alternatives.sort(key=lambda fact:len(title_words & copy_duplicates.keywords(fact)),reverse=True)
        for intro in alternatives:
            if not intro: continue
            candidate=desc.replace(WELCOME+'\n\n',WELCOME+'\n\n'+intro+'\n\n',1)
            checked=index.check(names[0],candidate)
            if len(candidate)<=3000 and not any(m['field']=='描述' and m['blocked'] for m in checked['matches']):
                desc,check=candidate,checked
                break
    return dict(mode=actual_mode,pid=pid,reference=reference,items=[dict(key=p['key'],size=s,qty=q,**({'name':p['name'],'detail':p['body']} if p['key']=='custom' else {})) for p,s,q in parts],
                titles=names,title=names[0],description=desc,duplicateCheck=check,source=MASTER.name,selling=selling,usage=usage)


def save(body, root=None):
    root=DRAFTS if root is None else Path(root)
    root.mkdir(parents=True,exist_ok=True)
    with (root/'.保存.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        return save_locked(body,root)


def save_locked(body,root):
    pid=body.get('pid','')
    draft_id=body.get('id','')
    prior=None
    if re.fullmatch(r'[0-9]{8}_[0-9]{6}_[a-f0-9]{32}',draft_id or ''):
        path=root/(draft_id+'.json')
        if path.is_file():
            prior=json.loads(path.read_text())
            if prior.get('pid','')!=pid:
                prior=None
    index=copy_duplicates.corpus(pid,root,prior['id'] if prior else '')
    base=generate(body['items'],pid,body.get('selling',''),body.get('usage',''),body.get('mode','auto'),index)
    for key in ('title','description'):
        value=body.get(key)
        if key=='title' and isinstance(value,str):
            value=clean_title(value)
        if not isinstance(value,str) or not value.strip():
            raise ValueError('标题和描述都需要填写')
        check_brand_language(value)
        base[key]=value.strip()
    base['duplicateCheck']=index.require(base['title'],base['description'])
    now=datetime.now()
    key=now.strftime('%Y%m%d_%H%M%S_')+uuid4().hex
    base.update(id=key,family=prior.get('family',prior['id']) if prior else key,shop=STORE,saved=now.isoformat(timespec='seconds'))
    with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=root,delete=False) as f:
        try:
            json.dump(base,f,ensure_ascii=False,indent=2)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            os.unlink(f.name)
            raise
    os.replace(f.name,root/(key+'.json'))
    return base


def history():
    return [json.loads(p.read_text()) for p in sorted(DRAFTS.glob('*.json'),reverse=True)]


if __name__=='__main__':
    parser=argparse.ArgumentParser(description='印尼 C 店商品标题及描述拟稿')
    parser.add_argument('--list',action='store_true',help='查看产品编号及可选规格')
    parser.add_argument('--item',action='append',default=[],metavar='产品编号:件数:规格')
    parser.add_argument('--bundle',action='store_true',help='生成套组标题与详情；首个 --item 为主商品，总件数至少为两件')
    parser.add_argument('--pid',default='',help='关联现有 C 店商品')
    parser.add_argument('--selling',default='',help='经确认的印尼语卖点')
    parser.add_argument('--usage',default='',help='经确认的印尼语用法')
    parser.add_argument('--save',action='store_true',help='保存为本地草稿')
    args=parser.parse_args()
    if args.list:
        for p in products().values():
            print(p['key'],p['cn'],' / '.join(p['sizes']))
    else:
        try:
            items=[]
            for spec in args.item:
                fields=spec.split(':')
                if len(fields)>3:
                    raise ValueError('请使用 产品编号:件数:规格')
                items.append(dict(key=fields[0],qty=int(fields[1]) if len(fields)>1 else 1,size=fields[2] if len(fields)>2 else None))
            draft=generate(items,args.pid,args.selling,args.usage,'bundle' if args.bundle else 'auto')
            print('\n'.join(draft['titles'])+'\n\n'+draft['description'])
            if args.save:
                print(DRAFTS/(save(draft)['id']+'.json'))
        except (ValueError,KeyError) as e:
            parser.error(str(e))
