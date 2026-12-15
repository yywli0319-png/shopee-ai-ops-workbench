"""Preview, execute and journal narrowly scoped C-store marketing changes."""
import base64
from datetime import datetime
from decimal import Decimal, InvalidOperation
import fcntl
import io
import json
import re
import threading
import time
import hashlib
from pathlib import Path
from uuid import uuid4
from urllib.parse import urlsplit, parse_qs
from zipfile import ZipFile

from openpyxl import load_workbook
from catalog import HERE, PROJECT, STORE, HANDLE, save_json
from marketing import records, DISCOUNT, FLASH
from promo_browser import ShopTab, J
from workflow import exclusive

ROOT = PROJECT / 'workspace_data/outputs/价格与活动/C店工作台操作'
M = '/portal/marketing/'
LISTS = dict(discount=M+'list/discount', flash=M+'shop-flash-sale/list',
             nominate=M+'cmt/campaign', cofund=M+'cmt/campaign',
             flash_exit=M+'shop-flash-sale/list', campaign_exit=M+'cmt/campaign',
             live_exit=M+'livestreaming-promotion/list', ams='/portal/web-seller-affiliate/open_campaign',
             roas=M+'pas/index')
NAMES = dict(discount='商品折扣改价', flash='闪购改价与启停', nominate='商品活动提报',
             cofund='共同出资券报名', flash_exit='退出店铺闪购', campaign_exit='退出平台大促',
             live_exit='退出达人专属直播', ams='AMS 公开佣金', roas='广告目标 ROAS')
CAMPAIGNS = {'nominate','cofund','campaign_exit'}
REMOVALS = {'flash_exit','campaign_exit','live_exit'}
LOCK = threading.Lock()
ACTIVE = set()


def parse_id(value):
    if not re.fullmatch(r'[1-9][0-9]{4,15}',value):
        raise ValueError('请填写完整的商品、规格、广告或活动 ID')
    return value


def positive(value, fractional=False):
    try:
        n = Decimal(value)
    except (ValueError, InvalidOperation):
        raise ValueError('请输入有效数字')
    if not n.is_finite() or n <= 0 or n > 999999999999 or (not fractional and n != n.to_integral_value()):
        raise ValueError('金额、库存和限购须为正整数，佣金和 ROAS 须为正数')
    return float(n) if fractional else int(n)


def scope_path(kind, raw):
    if kind in ('ams','roas'):
        return LISTS[kind]
    raw = raw.strip()
    if '://' in raw:
        url = urlsplit(raw)
        if url.scheme!='https' or url.netloc!='seller.shopee.co.id':
            raise ValueError('只接受印尼 Shopee 卖家中心链接')
        raw = url.path + ('?'+url.query if url.query else '')
    if kind in CAMPAIGNS:
        prefix = M+('cmt-cofund-voucher' if kind=='cofund' else 'cmt-product')+'/campaign/'
        m = re.fullmatch(r'(\d{5,16})/(\d{5,16})',raw) or re.fullmatch(re.escape(prefix)+r'(\d{5,16})/session/(\d{5,16})',raw.split('?')[0])
        if not m:raise ValueError('请粘贴本场详情链接，或填写 活动ID/场次ID')
        return prefix+m[1]+'/session/'+m[2]
    if kind=='live_exit':
        prefix=M+'livestreaming-promotion/exclusive-streamer-price/detail'
        if raw.startswith(prefix+'?'):raw=parse_qs(urlsplit(raw).query).get('id',[''])[0]
        return prefix+'?id='+parse_id(raw)
    prefix=M+('discount/' if kind=='discount' else 'shop-flash-sale/')
    if raw.startswith(prefix):raw=raw[len(prefix):].split('?')[0]
    return prefix+parse_id(raw)


def targets(kind, text, switch):
    rows=[]
    for line in text.strip().splitlines():
        a=re.split(r'[\s,，]+',line.strip())
        if not line.strip():continue
        if kind in REMOVALS and len(a)==1:r={'pid':parse_id(a[0])}
        elif kind in ('ams','roas') and len(a)==2:
            r={'id':parse_id(a[0]),'value':positive(a[1],True)}
            if kind=='ams' and r['value']>100:raise ValueError('佣金不能超过 100%')
        elif kind in ('discount','flash','nominate') and len(a)==(5 if kind=='nominate' else 3):
            r={'pid':parse_id(a[0]),'vid':parse_id(a[1]),'price':positive(a[2])}
            if kind=='flash':
                if switch not in ('keep','on','off'):raise ValueError('请选择闪购启用状态')
                r['switch']=switch
            if kind=='nominate':r.update(stock=positive(a[3]),limit=positive(a[4]))
        elif kind=='cofund' and len(a)>=2:
            rates=sorted(set(positive(v,True) for v in a[1:]))
            if len(rates)>3 or max(rates)>100:raise ValueError('券档应为 1 至 3 个有效百分比')
            r={'budget':positive(a[0]),'rates':rates}
        else:raise ValueError('第 '+str(len(rows)+1)+' 行列数与表单不符')
        rows.append(r)
    ids=[(r.get('pid'),r.get('vid'),r.get('id')) for r in rows]
    if not rows or len(ids)!=len(set(ids)):raise ValueError('请填写目标并去除重复行')
    return rows


class ListTab(ShopTab):
    def wait(self,expr,message,seconds=18):
        return super().wait('return '+expr,message,seconds)


def choices(kind):
    if kind not in LISTS:raise ValueError('未知操作')
    if kind in ('discount','flash','flash_exit'):
        disc=kind=='discount'
        with ListTab(LISTS[kind]) as b:
            items=records(b,DISCOUNT if disc else FLASH,0 if disc else 1)
            out=[]
            from marketing import stamp
            for v in items:
                if disc and (v['category']!=1 or v['time_status'] not in (1,2)):continue
                if not disc and v['start_time'] <= datetime.now().timestamp():continue
                out.append(dict(value=str(v['discount_id' if disc else 'flash_sale_id']),
                                label=v['name'] if disc else stamp(v['start_time'])+' WIB'))
            return out
    with ShopTab(LISTS[kind]) as b:
        return controls(b,'choices',kind,{},None)


def template(session):
    roots=[Path.home()/'Downloads',Path.home()/'Library/Application Support/zhanfubrowser_down/zhanfubrowser']
    files=[f for d in roots if d.exists() for f in d.rglob(session+'_'+STORE+'*eligible_Product_list*.xlsx') if not f.is_symlink()]
    if not files:raise ValueError('请在该场「Submit by Excel」下载 C 店 Eligible Product List，然后重新核对')
    return max(files,key=lambda f:f.stat().st_mtime)


def nomination_file(session, targets, f=None):
    f=f or template(session)
    data=io.BytesIO()
    with ZipFile(f) as src, ZipFile(data,'w') as dest:
        for name in src.namelist():
            value=src.read(name)
            if name.startswith('xl/worksheets/'):
                value=re.sub(rb'<(?:\w+:)?sheetViews\b.*?</(?:\w+:)?sheetViews>',b'',value,flags=re.S)
            dest.writestr(name,value)
    wb=load_workbook(data)
    sheet=wb['Sheet1']
    if [sheet.cell(1,i).value for i in range(11,16)]!=['Campaign Price','Recommended Campaign Price','Stock','Campaign Stock','Purchase Limit']:
        raise ValueError('平台提报模板列已经变化')
    selected={(r['pid'],r['vid']):r for r in targets}
    result=[]
    for values in sheet.iter_rows(min_row=4,max_col=15,values_only=True):
        row=list(values); r=selected.get((str(row[1]),str(row[3])))
        if not r:continue
        if int(row[12])<r['stock']:raise ValueError('可用库存不足：'+r['vid'])
        row[10],row[13],row[14]=r['price'],r['stock'],r['limit']
        result.append(row)
    if len(result)!=len(selected) or len({(r[1],r[3]) for r in result})!=len(selected):
        raise ValueError('该场可报清单无法唯一匹配全部 PID 和变体 ID')
    sheet.delete_rows(4,sheet.max_row)
    for row in result:sheet.append(row)
    out=io.BytesIO();wb.save(out);wb.close()
    return base64.b64encode(out.getvalue()).decode(),f.name


def controls(tab, mode, kind, row, expected):
    nonce='p'+uuid4().hex
    script=(HERE/'promo_controls.js').read_text()
    params=dict(mode=mode,kind=kind,row=row,expected=expected)
    code="const key="+J(nonce)+";window[key]=null;("+script.strip()+" )("+J(params)+").then(value=>window[key]={value},e=>window[key]={error:String(e.message)});return true"
    tab.js(code)
    # The form may navigate after Confirm. Only accept an explicit receipt or a fresh read.
    result=tab.wait('return window['+J(nonce)+']','页面已切换或回执超时，请核对平台明细',45)
    if 'error' in result:raise ValueError(result['error'])
    return result['value']


def record(job):
    save_json(ROOT/(job['id']+'.json'),job)


def get(jobid):
    if not re.fullmatch('[a-f0-9]{32}',jobid):raise ValueError('无效的任务编号')
    job=json.loads((ROOT/(jobid+'.json')).read_text())
    if job['state'] in ('正在核对','执行中') and jobid not in ACTIVE:
        job['state']='已中断，请核对后台'
    return job


def history():
    if not ROOT.exists():return []
    files=sorted(ROOT.glob('*.json'),key=lambda f:f.stat().st_mtime,reverse=True)
    return [get(f.stem) for f in files[:30]]


def process(job, apply):
    try:
        with exclusive():
            removed={}
            uncertain=set()
            for item in job['items']:
                if apply and item['status']!='待执行':continue
                try:
                    if item['path'] in uncertain:raise ValueError('同场较早操作的结果尚未核实')
                    with ShopTab(item['path']) as b:
                        row=dict(item['target'])
                        before=controls(b,'preview',job['kind'],row,None)
                        if job['kind']=='nominate' and before['status']=='待执行':
                            sid=item['path'].split('/')[-1]
                            folder=ROOT/job['id']
                            book=folder/(sid+'.xlsx')
                            if not apply:
                                folder.mkdir(exist_ok=True)
                                try:
                                    source=template(sid)
                                    from marketing import WIB
                                    if datetime.fromtimestamp(source.stat().st_mtime,WIB).date()!=datetime.now(WIB).date():
                                        raise ValueError('重新导出今日可报清单')
                                except ValueError:
                                    from seller import Seller
                                    since=time.time()
                                    controls(b,'export','nominate',row,None)
                                    pattern=re.compile(sid+'_'+STORE+r'.*eligible_Product_list.*\.xlsx',re.I)
                                    source=Seller.save_download(None,folder,pattern,since,'可报商品')
                                blob,item['template']=nomination_file(sid,row['products'],source)
                                data=base64.b64decode(blob)
                                book.write_bytes(data)
                                item['sha256']=hashlib.sha256(data).hexdigest()
                            else:
                                data=book.read_bytes()
                                if hashlib.sha256(data).hexdigest()!=item['sha256']:raise ValueError('本次提报文件已变化')
                                row['file']=base64.b64encode(data).decode()
                        if apply:
                            baseline=dict(item['before'])
                            if 'ids' in baseline:
                                baseline['ids']=[i for i in baseline['ids'] if i not in removed.get(item['path'],set())]
                            if before!=baseline:raise ValueError('平台状态已变化，请重新核对')
                            item['status']='提交中';record(job)
                            try:
                                receipt=controls(b,'apply',job['kind'],row,before)
                            except Exception as exc:
                                # A successful submission can navigate away before its toast is read.
                                # Reopen the same scope once; never send another submission.
                                receipt={'status':'待回读','verify':True,'detail':str(exc)}
                            item['receipt']=receipt
                            item['status']=receipt['status']
                            if receipt.get('verify'):
                                with ShopTab(item['path']) as fresh:
                                    after=controls(fresh,'verify',job['kind'],row,before)
                                if receipt.get('detail'):after['detail']=' · '.join(filter(None,[receipt['detail'],after.get('detail')]))
                                if '退回' in receipt['status']:after['status']='平台有退回，详见回执'
                                item['receipt']=after
                                item['status']=after['status']
                                if job['kind'] in ('live_exit','flash_exit') and after['status']=='已核验':
                                    removed.setdefault(item['path'],set()).add(row['pid'])
                                if after['status'] in ('回读不一致','仍在场次中'):uncertain.add(item['path'])
                        else:
                            item['before']=before
                            item['status']=before.get('status','待执行')
                except Exception as e:
                    item['status']='需核实平台回执' if apply and item['status']=='提交中' else '未执行'
                    item['message']=str(e)
                    if item['status']=='需核实平台回执':uncertain.add(item['path'])
                record(job)
        job['state']=('执行结束' if apply else '已核对')
    except Exception as e:
        job.update(state='未执行',error=str(e))
    finally:
        with LOCK:
            record(job);ACTIVE.discard(job['id'])


def start(body):
    if body.get('shop')!=STORE:raise ValueError('仅接入印尼 C 店 '+HANDLE)
    ROOT.mkdir(parents=True,exist_ok=True)
    apply=body['action']=='promo-apply'
    with LOCK:
        if apply:
            job=get(body['id'])
            if job['state']!='已核对':return job
            if not any(i['status']=='待执行' for i in job['items']):raise ValueError('没有可执行项目')
        else:
            kind=body['kind']
            if kind not in LISTS:raise ValueError('未知操作')
            rows=targets(kind,body['targets'],body.get('switch'))
            if kind=='campaign_exit':
                policy=body.get('exitMode','withdraw')
                if policy not in ('withdraw','stock'):raise ValueError('请选择退出方式')
                for r in rows:r['exitMode']=policy
            scopes=[''] if kind in ('ams','roas') else body['scopes'].splitlines()
            paths=list(dict.fromkeys(scope_path(kind,s.strip()) for s in scopes if s.strip() or kind in ('ams','roas')))
            if not paths:raise ValueError('请选择场次或填写场次链接')
            if kind=='nominate':rows=[{'products':rows}]
            job=dict(id=uuid4().hex,kind=kind,name=NAMES[kind],shop=STORE,created=datetime.now().astimezone().isoformat(timespec='seconds'),
                     items=[dict(path=p,target=r,status='待核对') for p in paths for r in rows])
        if ACTIVE:raise ValueError('已有营销任务运行中')
        job['state']='执行中' if apply else '正在核对'
        record(job);ACTIVE.add(job['id'])
        thread=threading.Thread(target=process,args=(job,apply))
        result={'id':job['id'],'state':job['state']}
        thread.start()
        return result


def master_prices():
    config=json.loads((PROJECT.parent/'00_协作/工作流清单.json').read_text())
    path=Path(config['price_master'])
    if path.resolve().parent!=(PROJECT/'01_母表').resolve():raise ValueError('印尼价格母表路径无效')
    values={}
    wb=load_workbook(path,read_only=True,data_only=True)
    try:
        for sheet in wb:
            sheet.reset_dimensions()
            for row in sheet.iter_rows(min_col=2,max_col=5,values_only=True):
                if not isinstance(row[0],str) or row[0].strip()=='SKU':continue
                for sku in row[0].splitlines():
                    rates=values.setdefault(sku.strip(),{})
                    for kind,cell in zip(('discount','flash','nominate'),row[1:]):
                        text=re.sub(r'^Rp\s*','',str(cell).strip(),flags=re.I)
                        # A malformed grouping or ambiguous duplicate must be entered explicitly.
                        match=re.fullmatch(r'[1-9]\d*|[1-9]\d{0,2}(?:,\d{3})+|[1-9]\d{0,2}(?:\.\d{3})+',text)
                        rates.setdefault(kind,set()).add(int(re.sub(r'[,\.]','',text)) if match else None)
    finally:
        wb.close()
    return {sku:{k:next(iter(v)) for k,v in by_kind.items() if len(v)==1 and None not in v}
            for sku,by_kind in values.items()},path.name


def catalog():
    from live_roster import FOLDER, latest
    from listing import ET, row_values
    roster=latest()
    products=[]
    if roster:
        with ZipFile(FOLDER/roster['name']) as book:
            values=row_values(book,ET.fromstring(book.read('xl/worksheets/sheet1.xml')))
        if values[2].get('D')!=STORE:raise ValueError('商品母表店铺不符')
        products=[dict(pid=r['A'],name=r['B'],vid=r.get('C',''),spec=r.get('D',''),sku=r.get('F',''))
                  for n,r in values.items() if n>5 and r.get('A','').isdigit()]
    path=PROJECT/'workspace_data/outputs/C店广告分析/当前在投计划.json'
    ads=json.loads(path.read_bytes())['rows'] if path.is_file() else []
    prices,master=master_prices()
    for p in products:p['prices']=prices.get(p['sku'],{})
    return dict(products=products,ads=ads,master=master)
