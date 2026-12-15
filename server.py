"""Local interface for the C-store workflow."""
from importlib.util import module_from_spec, spec_from_file_location
import io
import csv
import json
import mimetypes
import re
import subprocess
import threading
import time
import live_roster
import copy_duplicates
from pathlib import Path
from hashlib import sha256
from tempfile import NamedTemporaryFile
import webbrowser
from datetime import date, timedelta
from functools import lru_cache
from openpyxl import load_workbook
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlsplit

import listing
import vouchers
import marketing
import promo_ops
import copywriter
from copy_format import OFFICIAL, TITLE_REPLACEMENTS
from PIL import Image
from catalog import CONTENT, STORE, HERE, LIBRARY, OUTPUT, PROJECT, MediaBook, gallery, media_files, hashes, trusted_url, fetch
from media_names import info as media_info, settings as media_settings
from cloud import import_file, run as upload_cloud
from workflow import execute, job_files, load_job, recent_template, refresh

PORT = 18764
OPERATIONS = PROJECT / 'workspace_data/outputs/C店GMV目标'
_ads_spec = spec_from_file_location('workbench_ads', HERE/'gmv_analytics/ads.py')
ads_data = module_from_spec(_ads_spec)
_ads_spec.loader.exec_module(ads_data)
_video_spec = spec_from_file_location('workbench_videos', HERE.parent/'每日视频发布/video_control.py')
videos = module_from_spec(_video_spec)
_video_spec.loader.exec_module(videos)
_receiver_spec=spec_from_file_location('video_feedback_receiver',videos.BASE/'feedback_receiver.py')
video_receiver=module_from_spec(_receiver_spec)
_receiver_spec.loader.exec_module(video_receiver)
PRICING_BOOK = PROJECT / 'workspace_data/outputs/价格与活动/商品定价测算/sample_sku_floor_pricing.xlsx'
ORIGIN = f'http://127.0.0.1:{PORT}'
lock = threading.Lock()
activity = {'busy':False,'note':'','error':''}


@lru_cache(maxsize=45)
def shop_day_summary(path, modified_ns):
    # Refresh the cached summary when the scheduled export replaces the workbook.
    book = load_workbook(path, read_only=True, data_only=True)
    try:
        header, summary = book['Placed Order'].iter_rows(max_row=2, values_only=True)
        fields = dict(zip(header, summary))
        stamp = date.fromisoformat(path.stem).strftime('%d-%m-%Y')
        if fields.get('Date') != stamp + '-' + stamp:
            raise ValueError('全店日报的汇总日期不符')
        def whole_number(key):
            value = fields.get(key)
            if isinstance(value, (int, float)) and value >= 0 and int(value)==value:
                return int(value)
            if isinstance(value, str) and re.fullmatch(r'\d+|\d{1,3}(?:\.\d{3})+', value.strip()):
                return int(value.strip().replace('.', ''))
            return None
        buyers = {k:whole_number(label) for k,label in [('total','# of buyers'),('new','# of new buyers'),('existing','# of existing buyers')]}
        return {'buyers': buyers, 'placedGmv': whole_number('Sales (IDR)')}
    finally:
        book.close()


def buyer_history(end):
    result = []
    for offset in range(7):
        day = end - timedelta(days=offset)
        path = OPERATIONS / '每日原表' / (day.isoformat()+'.xlsx')
        if path.is_file() and not path.is_symlink():
            result.append(dict(date=day.isoformat(), **shop_day_summary(path,path.stat().st_mtime_ns)['buyers']))
    return result


@lru_cache(maxsize=32)
def media_covers(path, modified_ns):
    return {pid: row['E'] for pid, row in MediaBook(path).items.items()
            if trusted_url(row.get('E', ''))}


def operation_covers():
    paths = sorted(CONTENT.rglob(f'*mass_update_media_info_{STORE}_*.xlsx'),
                   key=lambda path: path.stat().st_mtime_ns)
    covers = {}
    for path in paths:
        covers.update(media_covers(path, path.stat().st_mtime_ns))
    return covers


# Short Chinese display names for the advertised link, including multi-variant links.
AD_PRODUCT_NAMES={
    '90000000003':'柔顺修护发膜（旧款）', '90000000004':'柔顺修护发膜（旧款）',
    '90000000005':'柔顺修护发膜（新款）', '90000000007':'复合果酸精华', '90000000008':'复合果酸精华',
    '90000000001':'草本头皮护理精华', '90000000002':'草本头皮护理精华',
    '90000000012':'护发修护双件套', '90000000011':'精华＋面霜护肤双件套',
    '90000000009':'焕亮保湿面霜', '90000000013':'二合一精华防晒霜',
    '90000000014':'祛痘凝胶', '90000000015':'洁面＋精华＋面霜三件套',
}

def ad_report(day):
    report=ads_data.report(day)
    covers=operation_covers()
    funnel=OPERATIONS/'链接诊断'/(day.isoformat()+'.json')
    variants={r['pid']:r.get('variants') or [] for r in json.loads(funnel.read_bytes())['rows']} if funnel.is_file() else {}
    for row in report['products']:
        pid=row['pid']
        labels=variants.get(pid,[])
        row['zhName']=AD_PRODUCT_NAMES.get(pid) or ' / '.join(labels) or '中文名待补'
        source=covers.get(pid)
        row['cover']='/operations-cover?pid='+pid+'&v='+cover_key(source) if source else None
    return report


def cover_key(source):
    return sha256(source.encode()).hexdigest()


def operation_thumbnail(source):
    folder = OPERATIONS / '商品缩略图'
    folder.mkdir(exist_ok=True)
    dest = folder / (cover_key(source) + '.jpg')
    if not dest.is_file():
        with Image.open(io.BytesIO(fetch(source))) as original:
            original.thumbnail((240, 240))
            with NamedTemporaryFile(dir=folder, delete=False) as temp:
                try:
                    original.convert('RGB').save(temp, 'JPEG', quality=86)
                    temp.flush()
                    Path(temp.name).replace(dest)
                finally:
                    Path(temp.name).unlink(missing_ok=True)
    return dest.read_bytes()


def inventory():
    file=recent_template()
    book=MediaBook(file) if file else None
    products=[] if book is None else [dict(pid=pid,title=r.get('C',''),cover='/cover?pid='+pid+'&v='+quote(r['E'].rsplit('/',1)[-1]) if trusted_url(r.get('E','')) else '') for pid,r in book.items.items()]
    for product in products:
        row=book.items[product['pid']]
        product['details']=[dict(col=col,url=row[col]) for col in 'FGHIJKLM' if row.get(col) and trusted_url(row[col])]
    links={}
    for record in job_files():
        job=load_job(record)
        evidence=record.parent/'云端图片核对.csv'
        if job.get('type')!='cloud' or not evidence.is_file():
            continue
        originals={(c['group'],n):sha for c in job['choices'].values() for n,sha in zip(c['names'],c.get('original_hashes',c['hashes']))}
        with evidence.open(encoding='utf-8-sig') as stream:
            for r in csv.DictReader(stream):
                key=(r['本地图库'],r['文件名'])
                if key in originals and trusted_url(r['Shopee 图片网址']):
                    links.setdefault((*key,originals[key]),r['Shopee 图片网址'])
    groups=[]
    for d in sorted(LIBRARY.iterdir()):
        if not d.is_dir() or d.is_symlink() or d.name.startswith('.'):
            continue
        try:
            files,extra=gallery(d.name)
            groups.append(dict(name=d.name,images=[p.name for p in files],hashes=hashes(files),extra=extra))
        except ValueError as e:
            groups.append(dict(name=d.name,images=[],hashes=[],error=str(e),extra=[]))
        all_files=media_files(d.name)
        groups[-1]['media']=[p.name for p in all_files]
        groups[-1]['replacedBy']=media_settings(d.name).get('现用图库')
        groups[-1]['labels']={p.name:media_info(d.name,p.name)[2] for p in all_files}
        groups[-1]['mediaHashes']=dict(zip(groups[-1]['media'],hashes(all_files)))
        groups[-1]['urls']={n:links[(d.name,n,h)] for n,h in groups[-1]['mediaHashes'].items() if (d.name,n,h) in links}
    return {'products':products,'groups':groups,'source':file.name if file else ''}


def history():
    result=[]
    for p in job_files()[:40]:
        j=load_job(p)
        artifacts=[dict(name=f.name,url='/result?job='+j['id']+'&file='+quote(f.name)) for f in sorted(f for f in p.parent.iterdir() if f.suffix=='.xlsx' or f.name in ('云端图片核对.csv','云端导出状态.json'))]
        result.append({**j,'files':artifacts})
    return result


roster_attempt = float('-inf')
roster_message = ''


def background(body):
    global roster_attempt, roster_message
    roster_job = body['action'] in ('roster-sync', 'roster-auto')
    with lock:
        if body['action'] == 'roster-auto':
            current = live_roster.latest()
            if activity['busy'] or (current.get('date') == live_roster.today() and copy_duplicates.basic_today()) or time.monotonic() - roster_attempt < 300:
                return

        if activity['busy']:
            raise ValueError('请等待当前操作结束')
        if roster_job:
            roster_attempt = time.monotonic()
            roster_message = '正在从 Shopee 同步在架母表…'
        activity.update(busy=True,action=body['action'],note='连接站斧卖家中心…',error='')
    def note(text):
        with lock:
            activity['note']=text
    def work():
        global roster_message
        try:
            if roster_job:
                if body['action']=='roster-auto' and live_roster.latest().get('date')==live_roster.today():
                    counts=live_roster.latest()
                else:
                    counts=live_roster.sync()
                try:
                    copy_duplicates.sync_basic()
                except Exception as exc:
                    with lock:
                        roster_message='在架母表已就绪，文案比对资料同步失败：'+str(exc)
                    note(roster_message)
                    return
                with lock:
                    roster_message = ''
                note(f"已同步在架母表，{counts['products']} 个链接、{counts['rows']} 行销售规格")
            elif body['action']=='refresh':
                count=refresh()
                note(f'已从 C 店同步 {count} 个商品')
            elif body['action'] in ('cloud','cloud-resume'):
                result=upload_cloud(body.get('groups'),body.get('resume'),note)
                note(result['status'])
            else:
                result=execute(body.get('mapping'),body.get('fingerprints'),body.get('resume'),
                               body['action']=='check',note)
                note(result['status'])
        except Exception as e:
            with lock:
                activity['error']=str(e)
                if roster_job:
                    roster_message = '在架母表同步失败：'+str(e)
        finally:
            with lock:
                activity['busy']=False
    threading.Thread(target=work,daemon=False).start()


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def reply(self,body,kind='application/json; charset=utf-8',status=200,filename=None):
        if not isinstance(body,bytes):
            body=json.dumps(body,ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type',kind)
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('X-Frame-Options','DENY')
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' https://*.shopee.co.id https://*.susercontent.com; frame-ancestors 'none'; base-uri 'none'")
        self.send_header('Content-Length',str(len(body)))
        if filename:
            self.send_header('Content-Disposition',"attachment; filename*=UTF-8''"+quote(filename))
        self.end_headers()
        self.wfile.write(body)

    def checked(self):
        if self.headers.get('Host')!='127.0.0.1:'+str(PORT):
            raise ValueError('请通过工作台启动地址访问')

    def do_GET(self):
        try:
            self.checked()
            url=urlsplit(self.path)
            q=parse_qs(url.query)
            if url.path=='/api/videos/company':
                self.reply(video_receiver.history(q.get('run',[None])[0]))
            elif url.path=='/videos/windows.zip':
                package=videos.BASE/'Shopee视频发布_Windows.zip'
                self.reply(package.read_bytes(),'application/zip',filename=package.name)
            elif url.path=='/api/videos/files':
                day=date.fromisoformat(q['day'][0])
                self.reply([dict(name=p.name,size=p.stat().st_size) for p in videos.files_for(day)])
            elif url.path=='/api/videos/state':
                self.reply(videos.state(q.get('run',[None])[0]))
            elif url.path=='/api/inventory':
                self.reply(inventory())
            elif url.path in ('/api/roster','/roster-file'):
                current = live_roster.latest()
                if url.path == '/roster-file':
                    if not current:
                        raise ValueError('尚无在架母表')
                    self.reply((live_roster.FOLDER/current['name']).read_bytes(), listing.MIME, filename=current['name'])
                else:
                    with lock:
                        self.reply(dict(current=current, message=roster_message, busy=activity['busy']))
            elif url.path=='/api/operations/dates':
                dates = sorted((f.stem for f in (OPERATIONS/'历史').glob('*.json')
                                if re.fullmatch(r'\d{4}-\d{2}-\d{2}', f.stem)), reverse=True)
                self.reply(dates)
            elif url.path=='/api/operations/ads':
                self.reply(ad_report(date.fromisoformat(q['date'][0])))
            elif url.path=='/api/operations/ad-file':
                day=date.fromisoformat(q['date'][0])
                kind=q['kind'][0]
                if kind not in ('overall','shop','group'):raise ValueError('未知广告报表')
                path=ads_data.RAW/f'{day}_{kind}.csv'
                if path.is_symlink() or not path.is_file():raise ValueError('报表未归档')
                self.reply(path.read_bytes(),'text/csv; charset=utf-8',filename=path.name)
            elif url.path=='/api/operations/buyers':
                self.reply(buyer_history(date.fromisoformat(q['date'][0])))
            elif url.path in ('/api/operations/products','/api/operations/product-export'):
                day=date.fromisoformat(q['date'][0]).isoformat()
                download=url.path.endswith('product-export')
                f=(OPERATIONS/'商品表现原表'/(day+'.xlsx') if download else OPERATIONS/'链接诊断'/(day+'.json'))
                if not f.is_file() or f.is_symlink():
                    self.reply({'error':'该日期的商品表现尚未归档'},status=404)
                elif download:
                    self.reply(f.read_bytes(), listing.MIME, filename='商品表现_'+f.name)
                else:
                    report = json.loads(f.read_bytes())
                    shop_file = OPERATIONS / '每日原表' / (day+'.xlsx')
                    report['shopPlacedGmv'] = None
                    if shop_file.is_file() and not shop_file.is_symlink():
                        report['shopPlacedGmv'] = shop_day_summary(shop_file, shop_file.stat().st_mtime_ns)['placedGmv']
                    covers = operation_covers()
                    for row in report['rows']:
                        source = covers.get(row['pid'])
                        if source and trusted_url(source):
                            row['cover'] = '/operations-cover?pid='+row['pid']+'&v='+cover_key(source)
                    self.reply(report)
            elif url.path == '/operations-cover':
                source = operation_covers().get(q.get('pid', [''])[0])
                if not source or not trusted_url(source):
                    self.reply({'error':'无商品首图'}, status=404)
                else:
                    self.reply(operation_thumbnail(source), 'image/jpeg')
            elif url.path in ('/api/operations/day', '/api/operations/xlsx', '/api/operations/csv'):
                day = q.get('date', [''])[0]
                if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', day):
                    raise ValueError('请选择有效日期')
                kind = url.path.rsplit('/', 1)[-1]
                folder, ext = {'day':('历史','json'), 'xlsx':('每日原表','xlsx'), 'csv':('每日对比','csv')}[kind]
                f = OPERATIONS / folder / (day+'.'+ext)
                if not f.is_file() or f.is_symlink():
                    self.reply({'error':'该日期尚未归档'},status=404)
                elif kind=='day':
                    self.reply(f.read_bytes())
                else:
                    self.reply(f.read_bytes(),mimetypes.guess_type(f.name)[0] or 'application/octet-stream',filename=f.name)
            elif url.path=='/api/marketing/ams':
                folder = OPERATIONS.parent/'C店AMS监控'
                path = folder/'监控.json'
                report = json.loads(path.read_bytes()) if path.is_file() else {}
                status_path = folder/'采集状态.json'
                report['status'] = json.loads(status_path.read_bytes()) if status_path.is_file() else {}
                if report.get('top'):
                    covers = operation_covers()
                    names_path = OPERATIONS/'链接诊断'/(report['rankDay']+'.json')
                    names = {r['pid']:r.get('variants') or [] for r in json.loads(names_path.read_bytes())['rows']} if names_path.is_file() else {}
                    ams_names = {'90000000007':'主复合果酸精华','90000000008':'副复合果酸精华',
                                 '90000000016':'舒缓护肤五件套','90000000017':'提亮素颜霜'}
                    for row in report['top']:
                        pid = row['pid']
                        row['zhName'] = ams_names.get(pid) or AD_PRODUCT_NAMES.get(pid) or ' / '.join(names.get(pid,[])) or row['name']
                        source = covers.get(pid)
                        if source and trusted_url(source):
                            row['cover'] = '/operations-cover?pid='+pid+'&v='+cover_key(source)
                self.reply(report)
            elif url.path=='/api/promo/history':
                self.reply(promo_ops.history())
            elif url.path=='/api/promo/job':
                self.reply(promo_ops.get(q['id'][0]))
            elif url.path=='/api/promo/catalog':
                self.reply(promo_ops.catalog())
            elif url.path=='/api/marketing':
                self.reply(marketing.latest())
            elif url.path=='/api/voucher-products':
                latest = live_roster.latest()
                catalog = {}
                if latest:
                    file = live_roster.FOLDER/latest['name']
                    catalog = copy_duplicates.read_snapshot(file,file.stat().st_mtime_ns,'sales_info')
                self.reply([dict(pid=pid,title=title,label=AD_PRODUCT_NAMES.get(pid,'')) for pid,(title,_) in catalog.items()])
            elif url.path=='/api/listings':
                self.reply({'jobs':listing.history(),'prices':listing.pricing_catalog()})
            elif url.path=='/listing-file':
                folder=listing.job_path(q['job'][0])
                f=folder/('Cstore_'+folder.name+'.xlsx')
                if f.is_symlink() or not f.is_file():raise ValueError('批次文件不存在')
                self.reply(f.read_bytes(),listing.MIME,filename=f.name)
            elif url.path=='/api/copy':
                self.reply(dict(products=list(copywriter.products().values()),drafts=copywriter.history(),source=copywriter.MASTER.name,excludedWording=OFFICIAL.pattern,titleReplacements=TITLE_REPLACEMENTS))
            elif url.path=='/api/jobs':
                with lock:
                    status=dict(activity)
                self.reply({'activity':status,'jobs':history()})
            elif url.path=='/cover':
                file=recent_template()
                if not file:
                    raise ValueError('请先同步商品目录')
                source=MediaBook(file).items[q['pid'][0]].get('E','')
                with Image.open(io.BytesIO(fetch(source))) as image:
                    image.thumbnail((460,460))
                    buf=io.BytesIO()
                    image.convert('RGB').save(buf,'JPEG',quality=88)
                self.reply(buf.getvalue(),'image/jpeg')
            elif url.path=='/image':
                files=media_files(q['group'][0])
                file=next(p for p in files if p.name==q['file'][0])
                with Image.open(file) as image:
                    image.thumbnail((460,460))
                    buf=io.BytesIO()
                    image.convert('RGB').save(buf,'JPEG',quality=86)
                self.reply(buf.getvalue(),'image/jpeg')
            elif url.path=='/result':
                job=q['job'][0]
                name=q['file'][0]
                if not re.fullmatch(r'\d{8}_\d{6}_[0-9a-f]{8}',job) or '/' in name or not (name.endswith('.xlsx') or name in ('云端图片核对.csv','云端导出状态.json')):
                    raise ValueError('无效的归档文件')
                f=OUTPUT/job/name
                if f.is_symlink() or not f.is_file():
                    raise ValueError('归档文件不存在')
                self.reply(f.read_bytes(),mimetypes.guess_type(name)[0] or 'application/octet-stream',filename=name)
            elif url.path in ('/','/videos','/videos.js','/videos.css','/style.css','/ui.js','/copy.js','/listing.js','/ads.js','/operations.js','/vouchers.js','/marketing.js','/ams.js','/promo_ops.js','/promo_ops.css'):
                f=HERE/({'/':'index.html','/videos':'videos.html'}.get(url.path,url.path[1:]))
                self.reply(f.read_bytes(),mimetypes.guess_type(f.name)[0]+'; charset=utf-8')
            else:
                self.reply({},status=404)
        except Exception as e:
            self.reply({'error':str(e)},status=400)

    def do_POST(self):
        try:
            self.checked()
            if self.headers.get('Origin')!=ORIGIN or self.headers.get('X-Workbench')!='c-store' or urlsplit(self.path).path not in ('/api/action','/api/import'):
                raise ValueError('请求来源无效')
            length=int(self.headers.get('Content-Length','0'))
            url=urlsplit(self.path)
            if url.path=='/api/import':
                if not 1024<=length<=32*1024*1024:
                    raise ValueError('支持 1 KB 至 32 MB 的原图')
                q=parse_qs(url.query)
                dest=import_file(q['group'][0],q['name'][0],self.rfile.read(length))
                self.reply({'name':dest.name})
                return
            if not 0<length<150000:
                raise ValueError('无效请求')
            body=json.loads(self.rfile.read(length))
            if body['action'] in ('promo-preview','promo-apply'):
                self.reply(promo_ops.start(body))
                return
            if body['action']=='promo-choices':
                if body.get('shop')!=STORE:raise ValueError('仅接入印尼 C 店')
                self.reply(promo_ops.choices(body['kind']))
                return
            if body['action']=='video-schedule':
                videos.toggle(body['enabled'])
                self.reply({'ok':True})
                return
            if body['action']=='video-start':
                self.reply({'id':videos.start(date.fromisoformat(body['day']),body['shop'],body['files'])})
                return
            if body['action']=='video-stop':
                videos.stop(body['id'])
                self.reply({'ok':True})
                return
            if body['action']=='marketing-check':
                self.reply(marketing.scan())
                return
            if body['action'] in ('voucher-preview','voucher-create'):
                self.reply(vouchers.run(body))
                return
            if body['action']=='listing-prices':
                self.reply(listing.set_prices(body['job'],body['prices']))
                return
            if body['action']=='listing-prepare':
                self.reply(listing.prepare(body,inventory()))
                return
            if body['action'] in ('listing-submit','listing-check'):
                self.reply(listing.submit(body['job'],body['action']=='listing-check'))
                return
            if body['action']=='listing-publish':
                self.reply(listing.publish(body['job'],body['attributes']))
                return
            if body['action']=='copy-generate':
                self.reply(copywriter.generate(body['items'],body.get('pid',''),body.get('selling',''),body.get('usage',''),body.get('mode','auto'),previous=body.get('previous')))
                return
            if body['action']=='copy-check':
                index=copy_duplicates.corpus(body.get('pid',''),draft_id=body.get('id',''))
                self.reply(index.check(body['title'],body['description']))
                return
            if body['action']=='copy-save':
                self.reply(copywriter.save(body))
                return
            if body['action']=='pricing':
                if not PRICING_BOOK.is_file():
                    raise ValueError('找不到 C 店自营 SKU 定价表')
                subprocess.run(['open',str(PRICING_BOOK)],check=True)
            elif body['action'] in ('library','archive'):
                subprocess.run(['open',str(LIBRARY if body['action']=='library' else OUTPUT)],check=True)
            elif body['action'] in ('roster-sync','roster-auto','refresh','resume','apply','check','cloud','cloud-resume'):
                if body['action'] in ('resume','cloud-resume') and not body.get('resume'):
                    raise ValueError('请选择批次')
                if body['action'] in ('apply','check') and not body.get('fingerprints'):
                    raise ValueError('请先选择商品及图库')
                background(body)
            else:
                raise ValueError('未知操作')
            self.reply({'ok':True})
        except Exception as e:
            self.reply({'error':str(e)},status=400)


if __name__=='__main__':
    OUTPUT.mkdir(parents=True,exist_ok=True)
    try:
        server=ThreadingHTTPServer(('127.0.0.1',PORT),Handler)
    except OSError:
        import urllib.request
        with urllib.request.urlopen(ORIGIN+'/api/jobs',timeout=3) as r:
            if 'activity' not in json.load(r):
                raise
        webbrowser.open(ORIGIN)
    else:
        import sys
        if '--no-open' not in sys.argv:
            webbrowser.open(ORIGIN)
        print('C 店商品图工作台  '+ORIGIN,flush=True)
        video_receiver.start()
        videos.start_clock()
        server.serve_forever()

