"""Prepare and submit a new Indonesian C-store listing through Shopee Mass Upload."""
import json
import re
import subprocess
import tempfile
import time
from datetime import datetime
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

from lxml import etree as ET
from openpyxl.utils import column_index_from_string, get_column_letter
from catalog import HERE, OUTPUT, STORE, atomic, columns, digest, save_json, trusted_url
from copy_format import clean_title, check_brand_language
from seller import Seller, J, until
from workflow import exclusive

ROOT = OUTPUT / '新品上架'
ROUTE = '/portal/product-mass/import/'
NODE = Path.home()/'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node'
MIME = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'


def read_json(p):
    return json.loads(p.read_text())


def job_path(key):
    if not re.fullmatch(r'[0-9]{8}_[0-9]{6}_[a-f0-9]{8}',key):
        raise ValueError('批次号无效')
    return ROOT/key


def xml_sheet(z, name):
    sheet=next(s for s in ET.fromstring(z.read('xl/workbook.xml')).findall('.//{*}sheet') if s.get('name')==name)
    rid=sheet.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id')
    rel=next(r for r in ET.fromstring(z.read('xl/_rels/workbook.xml.rels')) if r.get('Id')==rid)
    target=rel.get('Target')
    path=target.lstrip('/') if target.startswith('/') else 'xl/'+target
    return path,ET.fromstring(z.read(path))


def row_values(z, sheet):
    strings=[]
    if 'xl/sharedStrings.xml' in z.namelist():
        strings=[''.join(s.xpath('.//*[local-name()="t"]/text()')) for s in ET.fromstring(z.read('xl/sharedStrings.xml'))]
    rows={}
    for r in sheet.findall('.//{*}sheetData/{*}row'):
        fields={}
        for c in r.findall('{*}c'):
            v=c.findtext('{*}v')
            if c.get('t')=='s': v=strings[int(v)]
            if c.get('t')=='inlineStr': v=''.join(c.xpath('.//*[local-name()="t"]/text()'))
            if v is not None: fields[columns(c)]=v
        rows[int(r.get('r'))]=fields
    return rows


def number(value,minval,maxval,field):
    if not re.fullmatch(r'[0-9]+',str(value or '')) or not minval<=int(value)<=maxval:
        raise ValueError(field+'超出模板范围')
    return int(value)


def prepare(body, inventory, source=None):
    title=clean_title(body['title'])
    desc=body['description'].strip()
    check_brand_language(title,desc)
    if not 5<=len(title)<=150 or not 20<=len(desc)<=3000:
        raise ValueError('请调整标题或描述长度，详情最多 3000 字符')
    g=next((g for g in inventory['groups'] if g['name']==body['group']),None)
    if not g or g.get('replacedBy') or not g['images']:
        raise ValueError('请选择现用商品图库')
    urls=[g['urls'].get(n,'') for n in g['images']]
    if body.get('mainGroup'):
        main=next((item for item in inventory['groups'] if item['name']==body['mainGroup']),None)
        if not main or main.get('replacedBy') or not main['images']:raise ValueError('请选择现用的主商品图库')
        urls=urls[:1]+[main['urls'].get(n,'') for n in main['images'][1:]]
    if len(urls)>9:raise ValueError('商品图超过九张')
    if not all(trusted_url(url) for url in urls): raise ValueError('请先在云端上传并核验整套图片')
    variants=body['variants']
    multiple = 3 if (body.get('product') or g['name']) == '素颜霜' else 2
    if sorted(v['name'].strip().lower() for v in variants) != ['1pcs', f'{multiple}pcs']:
        raise ValueError(f'此商品需要 1pcs 和 {multiple}pcs 两个规格')
    category=number(body['category'],1,99999999,'类目 ID')
    pending=all(v.get('price') in (None,'') for v in variants)
    rows=[]
    for v in variants:
        name=v['name'].strip()
        sku=v['sku'].strip()
        if not sku or len(sku)>99 or not name or len(name)>20: raise ValueError('请填写有效的变体名和 SKU')
        row={'ps_category':category,'ps_product_name':title,'ps_product_description':desc,
             'ps_stock':number(v['stock'],1,10**7,'库存'),
             'ps_sku_short':sku,'ps_weight':number(v['weight'],1,10**8,'商品重量'),
             'channel_id.8003':'On','ps_item_cover_image':urls[0]}
        if not pending:row['ps_price']=number(v.get('price'),99,10**9,'售价')
        row.update({f'ps_item_image_{i}':url for i,url in enumerate(urls[1:],1)})
        if len(variants)>1:
            row.update(et_title_variation_integration_no='1',et_title_variation_1='Jumlah',
                       et_title_option_for_variation_1=name,et_title_image_per_variation=urls[0])
        rows.append(row)
    if any(len({v[k].strip().casefold() for v in variants})!=len(variants) for k in ('sku','name')):
        raise ValueError('规格名称和 SKU 需要各自唯一')
    key=datetime.now().strftime('%Y%m%d_%H%M%S_')+uuid4().hex[:8]
    folder=job_path(key)
    folder.mkdir(parents=True)
    if source is None:
        with exclusive():
            seller=Seller()
            try:
                seller.goto(ROUTE+'download')
                seller.wait("""[...document.querySelectorAll('label')].some(e=>/Basic Template|基础模板|基本模板/i.test(e.innerText)&&e.querySelector('input')?.checked)""",'请选择基础模板')
                start=time.time()
                seller.button(['Download','下载'])
                source=seller.save_download(folder,re.compile(r'Shopee_mass_upload_.*basic_template(?: \(\d+\))?\.xlsx',re.I),start,'原始')
            finally: seller.close()
    template=folder/'模板.xlsx'
    atomic(template,Path(source).read_bytes())
    filename='Cstore_'+key+'.xlsx'
    build(template,folder/filename,rows,pending)
    state=dict(id=key,file=filename,sku=[v['sku'] for v in variants],title=title,group=g['name'],
               variants=variants,category=category,images=len(urls),mainGroup=body.get('mainGroup',''),product=body.get('product',''),status='待定价' if pending else '待回传',attributes=body.get('attributes',{}),receipt='',sha256=digest((folder/filename).read_bytes()))
    if pending:save_json(folder/'待定价行.json',rows)
    save_json(folder/'任务.json',state)
    return state


def set_prices(key,prices):
    folder=job_path(key)
    with exclusive():
        state=read_json(folder/'任务.json')
        if state['status']!='待定价':raise ValueError('请选择待定价批次')
        if set(prices)!=set(state['sku']):raise ValueError('请填写两个 SKU 的上架价')
        rows=read_json(folder/'待定价行.json')
        for row,v in zip(rows,state['variants']):
            v['price']=number(prices[v['sku']],99,10**9,'上架价')
            row['ps_price']=v['price']
        file=folder/state['file']
        build(folder/'模板.xlsx',file,rows)
        state.update(status='待回传',sha256=digest(file.read_bytes()))
        save_json(folder/'任务.json',state)
        return state


def build(template,dest,rows,pending=False):
    with ZipFile(template) as source:
        path,sheet=xml_sheet(source,'Template')
        original=row_values(source,sheet)
        if original[2].get('A')!='basic' or original[2].get('D')!=STORE or max(original)!=6:
            raise ValueError('需要 C 店刚导出的空白基础模板')
        headers={v.split('|')[0]:col for col,v in original[1].items()}
        required={k for k,c in headers.items() if original[4].get(c)=='Mandatory'}
        if pending:required.discard('ps_price')
        matrix=[]
        for record in rows:
            if not required<=record.keys() or not record.keys()<=headers.keys():
                raise ValueError('模板字段发生变动，请检查必填列和配送渠道')
            cells=[None]*max(column_index_from_string(c) for c in headers.values())
            for k,v in record.items(): cells[column_index_from_string(headers[k])-1]=v
            matrix.append(cells)
        # Author the data rows independently; preserve Shopee's protected native template.
        with tempfile.TemporaryDirectory(dir=dest.parent) as temp:
            stage=Path(temp)/'rows.xlsx'
            subprocess.run([str(NODE),str(HERE/'listing_rows.mjs'),str(stage)],input=json.dumps(matrix),text=True,check=True,capture_output=True)
            with ZipFile(stage) as authored:
                _,data=xml_sheet(authored,'Data')
                encoded=row_values(authored,data)
            table=sheet.find('{*}sheetData')
            q=lambda name:'{'+sheet.nsmap[None]+'}'+name
            for idx,values in enumerate(matrix,7):
                row=ET.SubElement(table,q('row'),r=str(idx))
                for ci,expected in enumerate(values,1):
                    if expected is None: continue
                    col=get_column_letter(ci)
                    v=encoded[idx][col]
                    if v!=str(expected):raise ValueError('工作表写后核验失败：'+col+str(idx))
                    cell=ET.SubElement(row,q('c'),r=col+str(idx))
                    if isinstance(expected,int):ET.SubElement(cell,q('v')).text=v
                    else:
                        cell.set('t','inlineStr')
                        ET.SubElement(ET.SubElement(cell,q('is')),q('t')).text=v
            sheet.find('{*}dimension').set('ref','A1:'+get_column_letter(len(matrix[0]))+str(6+len(rows)))
            out=Path(temp)/'filled.xlsx'
            with ZipFile(out,'w') as z:
                for entry in source.infolist():z.writestr(entry,ET.tostring(sheet,encoding='UTF-8') if entry.filename==path else source.read(entry))
            with ZipFile(out) as z:
                saved=row_values(z,xml_sheet(z,'Template')[1])
                for idx,record in enumerate(rows,7):
                    if saved[idx]!={headers[k]:str(v) for k,v in record.items()}: raise ValueError('最终上传表校验失败')
            out.replace(dest)


def history():
    return [read_json(p) for p in sorted(ROOT.glob('*/任务.json'),reverse=True)]


def submit(key,check_only=False):
    folder=job_path(key)
    with exclusive():
        state=read_json(folder/'任务.json')
        if state['status']=='待定价':raise ValueError('双规格价格尚未填写')
        if state['status'] in ('已上架','已替换草稿'):return state
        file=folder/state['file']
        if digest(file.read_bytes())!=state['sha256']:raise ValueError('上传表已被修改，请重新生成')
        def update(status,receipt=''):
            state.update(status=status,receipt=receipt)
            save_json(folder/'任务.json',state)
        seller=Seller()
        try:
            if state.get('draft') or state['status'] in ('已点击发布，待核对','平台确认已发布'):
                return live_product(seller,state) or state
            seller.goto(ROUTE+'upload')
            selector='input[type=file]'
            seller.wait('!!document.querySelector('+J(selector)+')','没有找到新品上传框')
            if not check_only and state['status']=='待回传':
                for old in history():
                    if old['id']!=key and set(old['sku'])&set(state['sku']) and old['status'] not in ('待回传','待定价','上传失败','已替换草稿'):
                        raise ValueError('同一 SKU 已有回传批次，请先核对 '+old['id'])
                seller.select_files(selector,[(file,file.name,MIME)],'location.pathname==='+J(ROUTE+'upload'),lambda:update('已尝试回传，待核对'))
            def receipt():
                return seller.js("const rows=[...document.querySelectorAll('tr,.eds-table__row')];const r=rows.find(e=>e.innerText.includes("+J(file.name)+"));return r?.innerText||''")
            def terminal():
                latest=receipt()
                return latest if re.search(r'fail|gagal|失败|success|completed|berhasil|sukses|成功|完成',latest,re.I) else ''
            try:r=until(terminal,'未出现回执',40 if not check_only else 6)
            except RuntimeError:
                r=receipt()
            if r:
                if re.search(r'fail|gagal|失败',r,re.I):status='上传失败'
                elif re.search(r'success|completed|berhasil|sukses|成功|完成',r,re.I):status='平台已处理'
                else:status='已回传，待核对'
                update(status,r)
            return state
        finally:seller.close()


def pricing_catalog():
    """Read editable C-store prices first and fall back to the dated daily price calculation."""
    from openpyxl import load_workbook
    from catalog import PROJECT
    folder=PROJECT/'workspace_data/outputs/价格与活动/商品定价测算'
    prices={}
    references={}
    for file in sorted(OUTPUT.glob('*/同品规格定价核对.json')):
        references.update({v['sku']:v for v in read_json(file)})
    for pattern,sheet in [('C店自营SKU定价表*.xlsx','C店定价'),('C店自营SKU底线定价表*.xlsx','定价测算')]:
        files=sorted(folder.glob(pattern),key=lambda p:p.stat().st_mtime)
        if not files: continue
        book=load_workbook(files[-1],read_only=True,data_only=True)
        try:
            ws=book[sheet]
            rows=ws.values
            header=next((r for r in rows if r[:2] in (('SKU','商品名称'),('原 SKU','中文名称'))),None)
            if not header:continue
            price_col=next(i for i,h in enumerate(header) if str(h).startswith(('定价（','日常价_')))
            for row in rows:
                if len(row)<4:continue
                sku,name=row[:2]
                price=row[price_col]
                if not isinstance(name,str) or not isinstance(sku,str) or not re.fullmatch(r'[A-Za-z0-9_-]+',sku):continue
                record=prices.setdefault(name,dict(sku=sku,base=None))
                if sku in references:
                    record.update(separatePricing=True,group=references[sku]['group'],listingPrice=references[sku].get('listingPrice'))
                if isinstance(price,(int,float)) and price>0:record['base']=price
        finally: book.close()
    return prices


def route_record(key,route):
    if not re.fullmatch(r'/portal/product/unpublished/\d+',route): raise ValueError('无效草稿页面')
    folder=job_path(key);state=read_json(folder/'任务.json')
    state.update(draft=route,status='已导入草稿')
    save_json(folder/'任务.json',state)
    return state


def live_product(seller,state,wait=12):
    seller.goto('/portal/product/list/live/all')
    title=state['title']
    box="[...document.querySelectorAll('input')].find(i=>i.offsetWidth&&/SKU.*(?:Item ID|商品|Produk)/i.test(i.placeholder))"
    try:
        seller.wait('!!'+box,'未找到在售搜索框',8)
        seller.js("const i="+box+";i.value="+J(state['sku'][0])+";i.dispatchEvent(new Event('input',{bubbles:true}));const b=[...document.querySelectorAll('button')].find(b=>/^(Apply|申请|应用|Terapkan)$/.test(b.textContent.trim()));if(b)b.click()")
    except RuntimeError:pass
    seller.js("const grid=document.querySelector('.view-model-item.active .grid-view');if(grid)document.querySelector('.list-view')?.click()")
    def lookup():
        return seller.js("""const title="""+J(title)+""";const e=[...document.querySelectorAll('[title],a,span,div')].find(e=>e.textContent.trim()===title && e.children.length<2);
        if(!e)return null;
        for(let p=e;p&&p!==document.body;p=p.parentElement){
          const t=p.innerText||'',ids=t.match(/(?:Item ID|Product ID|商品编号|ID Produk)\s*[:：]\s*(\d+)/gi)||[];
          if(ids.length===1 && """+J(state['sku'])+""".every(s=>t.includes(s)))return {pid:ids[0].match(/\d+$/)[0],text:t.slice(0,1500)}
        }return null""")
    try:result=until(lookup,'待商品出现在在售列表',wait)
    except RuntimeError:return None
    state.update(status='已上架',pid=result['pid'],verification=result['text'])
    save_json(job_path(state['id'])/'任务.json',state)
    return state


def find_draft(seller,state):
    seller.goto('/portal/product/list/unpublished/draft')
    result=seller.js("return [...document.querySelectorAll('a[href]')].filter(a=>a.pathname.match(/product\\/unpublished\\/\\d+/)&&a.innerText.trim()==="+J(state['title'])+").map(a=>a.pathname)[0]||''")
    if result:return route_record(state['id'],result)
    # The seller centre's Edit button opens a separate tab. Read the URL of the
    # matching form only after verifying the visible title and account there.
    locate="""const e=[...document.querySelectorAll('a,span,div')].find(e=>e.textContent.trim()==="""+J(state['title'])+""" && e.children.length===0);
    for(let p=e;p&&p!==document.body;p=p.parentElement){
      const buttons=[...p.querySelectorAll('button')].filter(b=>/^(Edit|编辑|Ubah)$/.test(b.innerText.trim()));
      if(buttons.length===1){buttons[0].click();return true}
    }return false"""
    until(lambda:seller.js(locate),'草稿列表未找到完全相同的商品标题',15)
    from seller import IDENTITY
    check=IDENTITY+' && [...document.querySelectorAll("input")].some(i=>i.value==='+J(state['title'])+')'
    script="""const a=Application('System Events').applicationProcesses.whose({name:'zhanfubrowser'})();
    for(const p of a){const b=Application(p.unixId());for(const w of b.windows()){for(const t of w.tabs()){
      const u=t.url();if(/^https:\/\/seller\.shopee\.co\.id\/portal\/product\/unpublished\/\d+/.test(u)&&String(t.execute({javascript:"""+J(check)+"""}))==='true'){console.log(u.split('?')[0]);throw 'located'}
    }}}"""
    def locate_tab():
        res=subprocess.run(['osascript','-l','JavaScript','-'],input=script,text=True,capture_output=True,timeout=20)
        m=re.search(r'https://seller\.shopee\.co\.id(/portal/product/unpublished/\d+)',res.stderr)
        return m.group(1) if m else None
    return route_record(state['id'],until(locate_tab,'未找到匹配的 C 店草稿编辑页',25))


BPOM_INPUT = ("[...document.querySelectorAll('.item-title-text')].find(e=>"
              "/\\bBPOM\\b/i.test(e.textContent))?.closest('.edit-row')?.querySelector('input')")


def fill_bpom(seller,code):
    if not re.fullmatch(r'[A-Z]{2}[0-9]{11}',code):
        raise ValueError('请核对 BPOM 登记号格式')
    if not seller.js('return !!('+BPOM_INPUT+')'):
        seller.js("const b=[...document.querySelectorAll('button')].find(b=>b.offsetWidth&&b.textContent.trim()==='Show more');b?.click()")
    seller.wait('!!('+BPOM_INPUT+')','未加载 BPOM 登记号字段')
    count = "Number(document.body.innerText.match(/Filling\\s+(\\d+)\\s*\\//i)?.[1] || 0)"
    before=seller.js("const i="+BPOM_INPUT+";return {empty:!i.value,count:"+count+"}")
    seller.js("const i="+BPOM_INPUT+";i.focus();i.value="+J(code)+";i.dispatchEvent(new InputEvent('input',{bubbles:true,inputType:'insertText',data:"+J(code)+"}))")
    seller.wait("("+BPOM_INPUT+")?.getAttribute('modelvalue')==="+J(code),'BPOM 编码未写入属性表单')
    if before['empty'] and before['count']:
        seller.wait(count+'>'+str(before['count']),'Shopee 尚未计入 BPOM 属性')
    seller.js("const i="+BPOM_INPUT+";i.dispatchEvent(new Event('change',{bubbles:true}));i.blur()")



def publish(key,attrs):
    from seller import until
    folder=job_path(key);state=read_json(folder/'任务.json')
    if state['status']=='已上架':return state
    if state['status'] not in ('平台已处理','已导入草稿','需要修正属性','已点击发布，待核对','平台确认已发布'):raise ValueError('请先核对 Shopee 的成功回传记录')
    if not attrs.get('brand'):raise ValueError('请填写品牌')
    with exclusive():
        state=read_json(folder/'任务.json')
        if state['status']=='已上架':return state
        seller=Seller()
        try:
            if live_product(seller,state,3):return state
            if state['status'] in ('已点击发布，待核对','平台确认已发布'):
                raise ValueError('上次已点击发布，请核对在售或审核状态，避免重复提交')
            if not state.get('draft'):state=find_draft(seller,state)
            seller.goto(state['draft'])
            seller.wait("[...document.querySelectorAll('input')].some(i=>i.value==="+J(state['title'])+")",'草稿标题不一致')
            seller.wait(J(state['sku'])+".every(v=>[...document.querySelectorAll('textarea,input')].some(e=>e.value===v))",'草稿变体 SKU 与回传表不一致')
            field="n=>[...document.querySelectorAll('.item-title-text')].find(e=>e.textContent.trim()===n)?.closest('.edit-label')?.parentElement"
            seller.js("window.__listingField="+field)
            # Remove category predictions so that unknown facts are not published.
            cleared=seller.js("const b=[...document.querySelectorAll('button')].find(b=>b.offsetWidth&&b.innerText.trim()==='One-click clearing');if(b)b.click();return !!b")
            if cleared: seller.wait("![...document.querySelectorAll('button')].some(b=>b.offsetWidth&&b.innerText.trim()==='One-click clearing')",'未能清空猜测属性')
            def select(label,value,search=False):
                f="window.__listingField("+J(label)+")"
                if seller.js("return "+f+"?.querySelector('.eds-selector__inner')?.innerText.trim().toLowerCase()==="+J(value.lower())):return
                seller.js(f+".querySelector('.eds-selector').click()")
                if search:
                    sel="[...document.querySelectorAll('.eds-popper input')].find(e=>e.offsetWidth)"
                    seller.wait("!!"+sel,'品牌搜索框未就绪')
                    seller.js("const i="+sel+";i.value="+J(value)+";i.dispatchEvent(new Event('input',{bubbles:true}))")
                opt="[...document.querySelectorAll('.eds-option,.eds-dropdown-item,li')].find(e=>e.offsetWidth&&e.innerText.trim().toLowerCase()==="+J(value.lower())+")"
                seller.wait("!!"+opt,label+' 没有匹配选项 '+value)
                seller.js(opt+".click()")
                seller.wait(f+".innerText.toLowerCase().includes("+J(value.lower())+")",label+' 回读不符')
            select('Brand',attrs['brand'],True)
            # Brand changes reload the category attributes asynchronously.
            time.sleep(1.5)
            if attrs.get('shelf'):
                seller.wait("!!window.__listingField('Shelf Life')?.querySelector('.eds-selector')", '品牌选择后保质期字段未加载',15)
            has_shelf=seller.js("return !!window.__listingField('Shelf Life')")
            if has_shelf and attrs.get('shelf'):select('Shelf Life',attrs['shelf'])
            elif has_shelf and seller.js("return !!window.__listingField('Shelf Life').querySelector('.mandatory,.required')"):
                raise ValueError('请填写包装标注的保质期')
            if attrs.get('origin') and seller.js("return !!window.__listingField('Product Origin')"):select('Product Origin',attrs['origin'])
            if attrs.get('bpom'):
                fill_bpom(seller,attrs['bpom'])
            if has_shelf and attrs.get('shelf'):
                seller.wait("window.__listingField('Shelf Life')?.querySelector('.eds-selector__inner')?.innerText.trim().toLowerCase()==="+J(attrs['shelf'].lower()),'提交前保质期回读不一致')
            seller.js("const btn=[...document.querySelectorAll('button')].find(e=>e.offsetWidth&&!e.disabled&&e.innerText.trim()==='Publish');if(!btn)throw Error('发布按钮不可用');return true")
            state.update(status='已点击发布，待核对',attributes=attrs)
            save_json(folder/'任务.json',state)
            seller.button(['Publish'])
            time.sleep(2)
            if str(seller.raw('location.pathname'))==state['draft']:
                msg=seller.js("return [...document.querySelectorAll('.eds-form-item__error,.product-edit-form-item-error,.eds-toast,.eds-modal__body')].filter(e=>e.offsetHeight&&e.innerText.trim()).map(e=>e.innerText).join(' ').slice(0,500)")
                if msg:
                    state['publishMessage']=msg
                    if 'successfully published' in msg.lower():state['status']='平台确认已发布'
                    elif re.search(r'mandatory required|please check and update',msg,re.I) or seller.js("return [...document.querySelectorAll('.eds-form-item__error,.product-edit-form-item-error')].some(e=>e.offsetHeight&&e.innerText.trim())"):
                        state['status']='需要修正属性'
                    save_json(folder/'任务.json',state)
            return live_product(seller,state,15) or state
        finally:seller.close()


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description='印尼 C 店新品上架')
    commands=parser.add_subparsers(dest='action',required=True)
    commands.add_parser('list')
    commands.add_parser('prepare').add_argument('json_file',type=Path)
    for name in ('submit','check','publish'):
        cmd=commands.add_parser(name)
        cmd.add_argument('job')
        if name=='publish':
            cmd.add_argument('--brand',default='AcmeBeauty')
            cmd.add_argument('--shelf',help='如 24 Months')
            cmd.add_argument('--origin')
            cmd.add_argument('--bpom')
    args=parser.parse_args()
    if args.action=='list':result=history()
    elif args.action=='prepare':
        from server import inventory
        result=prepare(read_json(args.json_file),inventory())
    elif args.action=='publish':result=publish(args.job,{k:getattr(args,k) for k in ('brand','shelf','origin','bpom')})
    else:result=submit(args.job,args.action=='check')
    print(json.dumps(result,ensure_ascii=False,indent=2))
