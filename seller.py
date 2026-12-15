"""Drive the signed-in C-store Seller Centre using visible page controls."""
import base64
import json
import re
import subprocess
import time
from pathlib import Path
from zipfile import is_zipfile

from catalog import HANDLE, STORE, atomic, fetch, trusted_url

HOST = 'https://seller.shopee.co.id'
MASS = '/portal/product-mass/mass-update/'
MEDIA = '/portal/decoration/mediaspace'
IDENTITY = "location.origin===" + json.dumps(HOST) + " && document.querySelector('.account-info .subaccount-name')?.textContent.trim()===" + json.dumps(HANDLE)
DL = Path.home() / 'Library/Application Support/zhanfubrowser_down/zhanfubrowser'
J = lambda value: json.dumps(value, ensure_ascii=False)


def osa(script):
    p = subprocess.run(['osascript','-'], input=script, capture_output=True, text=True, timeout=35)
    if p.returncode:
        raise RuntimeError(p.stderr.strip()[-350:])
    return p.stdout.strip()


def until(call, message, seconds=35):
    end = time.monotonic() + seconds
    while True:
        value = call()
        if value:
            return value
        if time.monotonic() > end:
            raise RuntimeError(message)
        time.sleep(.65)


class Seller:
    def __init__(self, export_tab=False):
        cores = Path.home() / 'Library/Application Support/zhanfubrowser/kernalv5/Core'
        apps = sorted(cores.glob('[0-9]*/zhanfubrowser.app'), key=lambda p:int(p.parent.name), reverse=True)
        running = subprocess.check_output(['ps','-axo','comm='],text=True).splitlines()
        for app in ([] if export_tab else apps):
            if not any(str(app)+'/Contents/MacOS/' in line for line in running):
                continue
            self.app = app
            windows = self.apple('return id of windows').split(', ')
            candidates = []
            for win in filter(str.isdigit, windows):
                self.win = int(win)
                tabs = self.apple(f'return id of tabs of window id {self.win}').split(', ')
                for tab in filter(str.isdigit,tabs):
                    self.tab = int(tab)
                    site = self.apple(f'return URL of {self.ref}')
                    if site.startswith(HOST+'/') and str(self.raw(IDENTITY)).lower()=='true':
                        candidates.append((self.win,self.tab,site))
            if candidates:
                preferred = next((v for v in candidates if v[2].startswith(HOST+MASS)),None)
                self.owned = False
                safe = next((v for v in candidates if '/portal/decoration/mediaspace' in v[2]),None)
                self.win,self.tab,self.original = preferred or safe or candidates[0]
                if not preferred and not safe:
                    self.tab = int(self.apple(f'tell window id {self.win} to return id of (make new tab with properties {{URL:"{HOST}{MASS}download"}})'))
                    self.owned = True
                self.apple(f'tell window id {self.win}\nrepeat with i from 1 to count tabs\nif id of tab i is {self.tab} then set active tab index to i\nend repeat\nend tell')
                if self.owned:
                    try:
                        self.ready(MASS+'download')
                    except Exception:
                        self.apple(f'close {self.ref}')
                        raise RuntimeError('请在站斧的 C 店先打开批量更新或媒体空间')
                return
        # Multiple signed-in profiles can share the same application bundle.
        process_list=subprocess.check_output(['ps','-axo','pid=,comm='],text=True)
        for line in process_list.splitlines():
            parts=line.strip().split(' ',1)
            if len(parts)!=2 or not any(str(app)+'/Contents/MacOS/zhanfubrowser'==parts[1].strip() for app in apps):
                continue
            self.process=int(parts[0])
            rows=self.jxa("return a.windows().flatMap(w=>w.tabs().filter(t=>t.url().startsWith("+J(HOST+'/')+")).filter(t=>t.execute({javascript:"+J('Boolean('+IDENTITY+')')+"})==='true'||t.execute({javascript:"+J('Boolean('+IDENTITY+')')+"})===true).map(t=>[w.id(),t.id(),t.url()]))")
            if rows:
                self.win,self.tab,self.original=next((r for r in rows if r[2].startswith(HOST+MEDIA)),rows[0])
                self.owned=False
                if export_tab or not self.original.startswith((HOST+MEDIA,HOST+MASS)):
                    route = MASS+'download' if export_tab else MEDIA
                    self.tab=self.jxa("const w=a.windows.byId("+J(self.win)+");const t=a.Tab({url:"+J(HOST+route)+"});w.tabs.push(t);return t.id()")
                    self.owned=True
                    try:
                        self.ready(route)
                    except Exception:
                        self.close()
                        raise
                return
        self.process=None
        raise RuntimeError('请在站斧打开印尼 C 店卖家中心，确认右上角显示 sample_store_id，并允许通过 Apple 事件执行 JavaScript。')

    def jxa(self,body):
        source='function run(){const a=Application('+str(self.process)+');return JSON.stringify((()=>{'+body+'})())}'
        proc=subprocess.run(['osascript','-l','JavaScript','-'],input=source,text=True,capture_output=True,timeout=40)
        if proc.returncode:
            raise RuntimeError(proc.stderr.strip()[-350:])
        return json.loads(proc.stdout) if proc.stdout.strip() else None

    @property
    def ref(self):
        return f'(first tab of window id {self.win} whose id is {self.tab})'

    def apple(self, body):
        return osa('using terms from application "Google Chrome"\ntell application '+J(str(self.app))+'\n'+body+'\nend tell\nend using terms from')

    def raw(self, js):
        if getattr(self,'process',None):
            return self.jxa("return a.windows.byId("+J(self.win)+").tabs.byId("+J(self.tab)+").execute({javascript:"+J(js)+"})")
        return self.apple(f'return execute {self.ref} javascript '+J(js))

    def js(self, body):
        code = "(()=>{if(!("+IDENTITY+"))return JSON.stringify({error:'当前账号不是印尼 C 店'});try{return JSON.stringify({v:(()=>{"+body+"})()})}catch(e){return JSON.stringify({error:String(e.message)})}})()"
        result = json.loads(self.raw(code))
        if result.get('error'):
            raise RuntimeError(result['error'])
        return result.get('v')

    def wait(self, expr, message, seconds=35):
        return until(lambda:self.js('return '+expr), message, seconds)

    def ready(self, route):
        until(lambda:str(self.raw('Boolean('+IDENTITY+' && location.pathname==='+J(route)+')')).lower()=='true',
              '页面未就绪或店铺账号不匹配')

    def goto(self, route):
        if self.js('return location.pathname') != route:
            self.js('location.href='+J(HOST+route))
        self.ready(route)

    def close(self):
        try:
            if self.owned:
                if getattr(self,'process',None):
                    self.jxa('a.windows.byId('+J(self.win)+').tabs.byId('+J(self.tab)+').close()')
                else:
                    self.apple(f'close {self.ref}')
            elif str(self.raw(IDENTITY)).lower()=='true':
                current=self.js('return location.href')
                if current!=self.original and current.startswith((HOST+MASS,HOST+MEDIA)):
                    self.js('location.href='+J(self.original))
        except RuntimeError:
            pass

    def button(self, words):
        return self.js("const b=[...document.querySelectorAll('button')].find(e=>e.offsetWidth&&!e.disabled&&"+J(words)+".includes(e.innerText.trim()));if(!b)throw Error('按钮未就绪');b.click();return true")

    def records(self):
        return self.js("return [...document.querySelectorAll('.eds-table__row')].map(e=>e.innerText)")

    def save_download(self, folder, pattern, since, label, timeout=90):
        # Only accept a save panel whose proposed name matches this export.
        def locate():
            candidates = list((DL/'Shopee-Main-Store-Profile').glob('*')) + list((DL/'Shopee-Local-Store-Profile').glob('*')) + list((Path.home()/'Downloads').glob('*')) + [p for p in (Path.home()/'Desktop').glob('*.xlsx') if pattern.fullmatch(p.name)]
            for p in candidates:
                if pattern.fullmatch(p.name) and max(p.stat().st_mtime,p.stat().st_ctime) >= since-1 and is_zipfile(p):
                    return p
            return None
        def poll():
            p = locate()
            if p:
                return p
            sheets = osa('''tell application "System Events"
set found to {}
repeat with p in (application processes whose name is "zhanfubrowser")
repeat with w in windows of p
try
set f to value of text field "保存为：" of splitter group 1 of sheet 1 of w
set end of found to ((unix id of p as text) & "|" & f)
end try
end repeat
end repeat
set AppleScript's text item delimiters to linefeed
return found as text
end tell''')
            for line in sheets.splitlines():
                proc, sep, name = line.partition('|')
                if sep and proc.isdigit() and (pattern.fullmatch(name) or pattern.fullmatch(name+'.xlsx')):
                    osa(f'''tell application "System Events"
repeat with w in windows of (first application process whose unix id is {proc})
try
tell splitter group 1 of sheet 1 of w
if value of text field "保存为：" is {J(name)} then click button "保存"
end tell
end try
end repeat
end tell''')
            return None
        p = until(poll, '等待下载超时，请检查站斧的保存窗口及下载位置', timeout)
        dest = folder / (label+'_'+p.name)
        atomic(dest,p.read_bytes())
        return dest

    def export_products(self, folder, label):
        self.goto(MASS+'download')
        self.wait("document.querySelector('input[value=media_info]')!=null", '找不到媒体信息模板')
        self.button(['Reset','重置'])
        self.js("document.querySelector('input[value=media_info]').closest('label').click()")
        self.wait("document.querySelector('input[value=media_info]').checked",'未选中媒体信息')
        return self.download_filtered_template(folder, label, 'media_info')

    def export_live_sales(self, folder):
        return self.export_live_template(folder, 'sales_info')

    def export_live_template(self, folder, template):
        if template not in ('sales_info', 'basic_info'):
            raise ValueError('不支持的在架模板')
        selector = J('input[value='+template+']')
        self.goto(MASS+'download')
        self.wait('document.querySelector('+selector+')!=null', '在架资料模板尚未加载')
        self.button(['Reset','重置','Atur Ulang'])
        self.js("document.querySelector("+selector+").closest('label').click()")
        labels = J(['Live and sold out','已上架和已售罄','在架及售罄','Aktif dan Habis'])
        selected = labels + ".includes(document.querySelector('.product-status-select')?.innerText.trim())"
        if not self.js('return '+selected):
            self.js("document.querySelector('.product-status-select .eds-selector').click()")
            option = "[...document.querySelectorAll('.eds-option')].find(e=>e.offsetWidth&&"+labels+".includes(e.innerText.trim()))"
            self.wait("!!"+option, '找不到在架及售罄筛选项')
            self.js(option+'.click()')
        self.wait(selected+" && document.querySelector("+selector+").checked", '在架销售资料筛选未生效')
        return self.download_filtered_template(folder, '在架', template)

    def download_filtered_template(self, folder, label, template):
        pattern = 'mass_update_'+template+'_'+STORE+r'_\d+\.xlsx'
        self.wait("document.querySelectorAll('.eds-table__row').length>0 || /No Data|没有数据|无数据/.test(document.body.innerText)",'导出记录未加载')
        old = set(re.findall(pattern,' '.join(self.records())))
        self.button(['Generate','产生','生成'])
        def newly_ready():
            for entry in self.records():
                m = re.search(pattern,entry)
                if m and m[0] not in old and re.search(r'Download|下载',entry):
                    return m[0]
            return None
        name = until(newly_ready,'Shopee 未生成新的 C 店导出模板',120)
        since = time.time()
        self.js("const row=[...document.querySelectorAll('.eds-table__row')].find(e=>e.innerText.includes("+J(name)+"));row.querySelector('button').click()")
        return self.save_download(folder, re.compile(re.escape(name)), since, label)

    def media_root(self):
        self.goto(MEDIA)
        if self.js("return !!document.querySelector('.path .last .folder-name')"):
            self.js('location.href='+J(HOST+MEDIA))
            until(lambda: self.raw("String(document.readyState==='complete' && !document.querySelector('.path .last .folder-name') && !!document.querySelector('.create-folder-btn'))")=='true','无法返回媒体空间根目录')

    def cloud_download_record(self, folder, since, timeout=20):
        # Chromium exposes the official export name and source link in the Downloads UI.
        if getattr(self,'process',None):
            tab=self.jxa("const w=a.windows.byId("+J(self.win)+");const t=a.Tab({url:'chrome://downloads/'});w.tabs.push(t);return t.id()")
        else:
            tab=int(self.apple(f'tell window id {self.win} to return id of (make new tab with properties {{URL:"chrome://downloads/"}})'))
        ref=f'(first tab of window id {self.win} whose id is {tab})'
        browser_tab="a.windows.byId("+J(self.win)+").tabs.byId("+J(tab)+")"
        query="""JSON.stringify([...document.querySelector('downloads-manager')?.shadowRoot?.querySelectorAll('downloads-item')||[]].map(n=>{const a=n.shadowRoot?.querySelector('#file-link');return [a?.textContent?.trim(),a?.href]}).filter(([n])=>n&&n.startsWith('Shopee')))"""
        def find_record():
            if getattr(self,'process',None):
                raw=self.jxa('return '+browser_tab+'.execute({javascript:'+J(query)+'})')
            else:
                raw=self.apple(f'return execute {ref} javascript '+J(query))
            for name,url in json.loads(raw or '[]'):
                m=re.fullmatch(r'Shopee[+ ]Images_.+_(\d{13})(?: ?\(\d+\))?\.xlsx',name,re.I)
                if m and int(m[1])/1000>=since-3 and trusted_url(url):
                    target=folder/('云端图库_'+name)
                    import io
                    data=fetch(url)
                    if is_zipfile(io.BytesIO(data)):
                        atomic(target,data)
                        return target
            return None
        try:
            return until(find_record,'下载记录中尚无本次 Shopee 官方导出',timeout)
        finally:
            if getattr(self,'process',None):
                self.jxa(browser_tab+'.close()')
            else:
                self.apple(f'close {ref}')

    def export_cloud(self, folder):
        self.media_root()
        self.wait("!!document.querySelector('.export-all-btn')?.offsetWidth", '媒体空间未就绪')
        self.wait("!!document.querySelector('.grid-list .name,.eds-table__body .name') || /No image, please|没有图片/.test(document.body.innerText)", '等待媒体空间文件列表')
        # An empty space can have a disabled Export All.
        if self.js("return document.querySelector('.export-all-btn').disabled || document.querySelector('.export-all-btn').className.includes('--disabled')"):
            return None
        since = time.time()
        self.js("document.querySelector('.export-all-btn').click()")
        # Some Zhanfu profiles keep native downloads in a pending Save panel.
        # Reopen only the read-only, same-origin export displayed by this folder's
        # Export All action. Keep the browser session and request URL in its tab.
        try:
            self.wait("performance.getEntriesByType('resource').some(e=>new URL(e.name).origin===location.origin&&new URL(e.name).pathname.endsWith('/media_dir_export/'))",'等待媒体空间导出',12)
            self.js("""const files=performance.getEntriesByType('resource').filter(e=>{const u=new URL(e.name);return u.origin===location.origin&&u.pathname.endsWith('/media_dir_export/')});
            if(document.querySelector('.path .last .folder-name')||!files.length)throw Error('请在媒体根目录导出');
            window.__cstoreOfficial=null;
            fetch(files[files.length-1].name).then(r=>r.json()).then(r=>{window.__cstoreOfficial=r.code===0?r.data?.fid:null}).catch(()=>{});return true""")
            url=self.wait("window.__cstoreOfficial",'Shopee 未返回官方表格',12)
            import io
            data=fetch(url)
            if is_zipfile(io.BytesIO(data)):
                dest=folder/('云端图库_C店官方导出_'+time.strftime('%Y%m%d_%H%M%S')+'.xlsx')
                atomic(dest,data)
                return dest
        except (RuntimeError, ValueError):
            pass
        try:
            return self.cloud_download_record(folder,since)
        except (ValueError, RuntimeError):
            pass
        return self.save_download(folder, re.compile(r'Shopee[+ ]Images_.+_\d+(?: ?\(\d+\))?\.xlsx',re.I), since, '云端图库',240)

    def open_folder(self,name):
        find = "(()=>{const label=[...document.querySelectorAll('.grid-list .name .text-ellipsis')].find(e=>e.textContent.trim()==="+J(name)+");if(!label)return false;let card=label;while(card&&!card.querySelector('.icon-folder'))card=card.parentElement;if(!card||card.classList.contains('grid-list'))throw Error('找到同名的非目录条目');const action=[...card.querySelectorAll('.action-item')].find(e=>/Open Folder|打开文件夹/.test(e.textContent));if(!action)throw Error('缺少打开目录操作');action.querySelector('i').click();return true})()"
        self.wait("!!document.querySelector('.create-folder-btn')?.offsetWidth",'媒体文件夹未加载')
        for _ in range(110):
            if self.js('return '+find):
                break
            next_page = self.js("const b=document.querySelector('.eds-pager__button-next');if(!b||!b.offsetWidth||b.disabled||b.className.includes('--disabled'))return false;b.click();return true")
            if not next_page:
                self.js("document.querySelector('.create-folder-btn').click()")
                self.wait("!![...document.querySelectorAll('.eds-modal input')].find(i=>i.offsetWidth)",'创建目录窗口未打开')
                self.js("const i=[...document.querySelectorAll('.eds-modal input')].find(e=>e.offsetWidth);i.value="+J(name)+";i.dispatchEvent(new Event('input',{bubbles:true}));i.closest('.eds-modal').querySelector('button.eds-button--primary').click()")
                break
            time.sleep(.8)
        self.wait("document.querySelector('.path .last .folder-name')?.textContent.trim()==="+J(name),'无法进入云端文件夹 '+name)
        time.sleep(.45)

    def cloud_folder(self, group):
        """Read displayed folder assets. Remove the thumbnail rendition; the caller verifies the original bytes."""
        self.media_root()
        self.wait("!!document.querySelector('.grid-list .name') || /No image, please|没有图片/.test(document.body.innerText)",'媒体目录未加载')
        self.open_folder('商品图')
        self.open_folder(group)
        self.wait("!!document.querySelector('.grid-list .name') || /No image, please|没有图片/.test(document.body.innerText)",'云端分组未加载')
        result={}
        seen=set()
        while True:
            rows=self.js("return [...document.querySelectorAll('.grid-list .name .text-ellipsis')].map(label=>{let n=label;while(n&&!n.querySelector('.grid-box'))n=n.parentElement;return [label.textContent.trim(),n?.querySelector('img.mms-image')?.src||'']})")
            marker=tuple(tuple(r) for r in rows)
            if marker in seen:
                raise RuntimeError('媒体空间翻页未完成')
            seen.add(marker)
            for name,url in rows:
                if url:
                    original=url.split('@resize_')[0]
                    original=re.sub(r'(/(?:id|sg)-[A-Za-z0-9-]+)\.webp$',r'\1',original)
                    result.setdefault((group,name),[]).append(original)
            advance=self.js("const b=document.querySelector('.eds-pager__button-next');if(!b||!b.offsetWidth||b.disabled||b.className.includes('--disabled'))return false;b.click();return true")
            if not advance:
                break
            time.sleep(.8)
        return result

    def select_files(self, selector, files, guard, on_dispatch=None):
        self.js('window.__cstoreFiles=new DataTransfer()')
        try:
            for path, name, mime in files:
                encoded = base64.b64encode(path.read_bytes()).decode()
                self.js("window.__cstoreBytes=''")
                for i in range(0,len(encoded),160000):
                    self.js('window.__cstoreBytes+='+J(encoded[i:i+160000])+';return true')
                size = self.js('const bytes=Uint8Array.from(atob(window.__cstoreBytes),c=>c.charCodeAt(0));window.__cstoreFiles.items.add(new File([bytes],'+J(name)+',{type:'+J(mime)+'}));return bytes.length')
                if size != path.stat().st_size:
                    raise ValueError('浏览器文件大小核对失败')
            if on_dispatch:
                self.wait("Boolean(("+guard+") && document.querySelector("+J(selector)+"))","批量更新上传页未就绪")
                on_dispatch()
            self.js("if(!("+guard+"))throw Error('上传页面已切换');const i=document.querySelector("+J(selector)+");if(!i)throw Error('没有文件输入框');i.files=window.__cstoreFiles.files;i.dispatchEvent(new Event('change',{bubbles:true}));return true")
        finally:
            self.js('delete window.__cstoreBytes;delete window.__cstoreFiles')

    def upload_images(self, group, files):
        self.media_root()
        self.wait("!!document.querySelector('.grid-list .name') || /No image, please|没有图片/.test(document.body.innerText)",'媒体目录未加载')
        self.open_folder('商品图')
        self.open_folder(group)
        self.js("document.querySelector('.uploader-main-btn').click()")
        self.wait("!!document.querySelector('.select-btn')?.offsetWidth",'上传图片窗口未打开')
        guard = "JSON.stringify([...document.querySelectorAll('.path .folder-name')].slice(-2).map(e=>e.textContent.trim()))===JSON.stringify("+J(['商品图',group])+")"
        self.select_files('input.input-holder[type=file]', files, guard)
        self.wait("document.body.innerText.includes("+J(f'Upload completed {len(files)}/{len(files)}')+") || document.body.innerText.includes("+J(f'上传完成 {len(files)}/{len(files)}')+")",'图片上传状态未确认，请恢复任务核查媒体空间',150)
        self.button(['Close','关闭'])

    def upload_book(self,file,on_dispatch):
        self.goto(MASS+'upload')
        self.wait("!!document.querySelector('input.eds-upload__input[type=file]')",'上传页未就绪')
        self.select_files('input.eds-upload__input[type=file]', [(file,file.name,'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')], 'location.pathname==='+J(MASS+'upload'),on_dispatch)

    def receipt(self,name,seconds=100):
        self.goto(MASS+'upload')
        def lookup():
            for r in self.records():
                if name in r:
                    if re.search(r'\bDone\b|已完成|完成',r) or re.search(r'fail|失败|错误',r,re.I):
                        return r
            return None
        return until(lookup, '未找到该批次的最终处理记录，保留任务等待恢复',seconds)

