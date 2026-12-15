"""Reusable workflow. Persist intent before submitting anything to Mass Update."""
import argparse
import csv
import io
import contextlib
from concurrent.futures import ThreadPoolExecutor
import fcntl
import json
import mimetypes
import re
import shutil
import time
import uuid
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageChops, ImageStat

from catalog import (LIBRARY, CONTENT, COLUMNS, HANDLE, OUTPUT, PID, STORE, MediaBook, atomic, cloud_index,
                     digest, fetch, folder_label, gallery, listing_files, hashes, matched, save_json)
from seller import DL, Seller
from media_names import info as media_info


def recent_template():
    matches = list(CONTENT.rglob(f'*mass_update_media_info_{STORE}_*.xlsx'))
    return max(matches, key=lambda p:p.stat().st_mtime) if matches else None


def job_files():
    return sorted(OUTPUT.glob('*/任务.json'), reverse=True)


def load_job(path):
    return json.loads(path.read_text())


@contextlib.contextmanager
def exclusive():
    OUTPUT.mkdir(parents=True,exist_ok=True)
    with (OUTPUT/'.工作台.lock').open('a') as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('已有操作正在执行，请等当前任务结束')
        yield


def snapshot(mapping, fingerprints=None):
    if not isinstance(mapping,dict) or not mapping:
        raise ValueError('请选择 PID 和图库')
    result = {}
    for pid,group in mapping.items():
        if not PID.fullmatch(pid):
            raise ValueError('无效 PID：'+pid)
        files = listing_files(group)
        for p in files:
            if not 1024 <= p.stat().st_size <= 2*1024*1024:
                raise ValueError(f'{group}/{p.name} 超出 Shopee 的 1 KB 至 2 MB 范围')
            with Image.open(p) as image:
                if image.format not in ('JPEG','PNG'):
                    raise ValueError('请使用 JPG 或 PNG')
                image.verify()
        values = hashes(files)
        live_main=isinstance(group,dict) and group.get('main_pid')
        expected=fingerprints.get(pid) if fingerprints is not None else None
        if fingerprints is not None and (expected[:1] if live_main and expected else expected) != values:
            raise ValueError('图库已变动，请刷新预览并重新选择')
        if len(set(values)) != len(values):
            raise ValueError(f'{group} 中有重复内容的图片')
        result[pid] = {'group':files[0].parent.name if isinstance(group,str) else group['group'],'names':[p.name for p in files],'hashes':values}
        if isinstance(group,dict):
            result[pid].update(source_groups=[p.parent.name for p in files],main=group.get('main') or live_main)
            if live_main:
                if live_main in mapping:
                    raise ValueError('请先完成主商品换图，再为套组沿用其轮播')
                result[pid].update(main_pid=live_main,expected_urls=expected[1:] if expected else None)

    return result


def frozen(path,pid,choice):
    base=path/'原图'/pid
    if 'source_groups' in choice:
        return [base/str(i)/name for i,name in enumerate(choice['names'])]
    return [base/name for name in choice['names']]


def same_cloud(index,group,name,sha,source=None):
    # Legacy exports add .jpeg and sometimes strip punctuation. Trust actual image bytes.
    normalized = re.sub(r'[- ]','',name)
    candidates = []
    for (folder,remote),urls in index.items():
        if folder == group and remote.lower() in {normalized.lower(),*(normalized.lower()+s for s in ('.jpeg','.jpg','.png'))}:
            candidates.extend(urls)
    for url in dict.fromkeys(candidates):
        data=fetch(url)
        if digest(data)==sha:
            return url
        # A few CDN images are recompressed. Require our content-versioned name,
        # identical dimensions, and a close pixel match across the complete image.
        if source is not None and 'v'+sha[:16] in name:
            with Image.open(source) as original,Image.open(io.BytesIO(data)) as remote:
                if original.size!=remote.size:
                    continue
                a=original.convert('RGBA')
                b=remote.convert('RGBA')
                delta=ImageStat.Stat(ImageChops.difference(a,b))
                if max(delta.mean[:3])<=2.5 and max(delta.rms[:3])<=9 and delta.extrema[3]==(0,0):
                    return url
    return None


def archive_cloud_export(path,export,refs):
    index=cloud_index(export)
    listed={(group,url.rsplit('/',1)[-1]) for (group,_),urls in index.items() for url in urls}
    if not set(refs)<=listed:
        raise RuntimeError('官方导出未覆盖本批次全部图片')
    atomic(LIBRARY/('印尼C店_商品图链接_'+path.name+'.xlsx'),export.read_bytes())
    (path/'云端导出状态.json').unlink(missing_ok=True)


def sync_cloud(seller,path,choices,report,library_only=False):
    exports = list(LIBRARY.glob('印尼C店*链接*.xlsx')) + list(OUTPUT.glob('*/云端图库_*.xlsx'))
    archive = cloud_index(max(exports,key=lambda f:f.stat().st_mtime)) if exports else {}
    replacements = {}
    uploaded = False
    sync_started = time.time()
    uploaded_refs = []
    grouped={}
    ordered={}
    local_groups={}
    for pid,choice in choices.items():
        ordered[pid]=[]
        sources=choice.get('source_groups',[choice['group']]*len(choice['names']))
        for i,(p,src,sha) in enumerate(zip(frozen(path,pid,choice),sources,choice['hashes'])):
            if choice.get('main_pid') and i:
                ordered[pid].append(choice['inherited_urls'][i-1])
                continue
            group=folder_label(src)
            key=(p.name,sha)
            local_groups[group]=src
            grouped.setdefault(group,{})[key]=p
            ordered[pid].append((group,key))
    resolved={}
    prior_assets={}
    for record in job_files():
        manifest=record.parent/'云端图片核对.csv'
        if not manifest.exists():
            continue
        with manifest.open(encoding='utf-8-sig') as stream:
            for row in csv.DictReader(stream):
                key=(folder_label(row['本地图库']),row['SHA-256'])
                prior_assets.setdefault(key,set()).add(row['Shopee 图片网址'].rsplit('/',1)[-1])
    for group,assets in grouped.items():
        files=list(assets.values())
        index = seller.cloud_folder(group)
        # Prefer the URL in the official export when it identifies the very same live asset.
        for key,urls in index.items():
            ids={u.rsplit('/',1)[-1] for u in urls}
            prior=[u for u in archive.get(key,[]) if u.rsplit('/',1)[-1] in ids]
            index[key]=list(dict.fromkeys(prior+urls))
        slots, missing = [], []
        def resolve(pair):
            p,sha=pair
            stem=re.sub(r'[^a-zA-Z0-9一-鿿]', '', p.stem)[:24] or 'image'
            legacy=f'{stem}v{sha[:16]}{p.suffix.lower()}'
            label=media_info(local_groups[group],p.name)[2]
            for (cloud_group,remote),urls in index.items():
                if cloud_group==group and any(u.rsplit('/',1)[-1] in prior_assets.get((group,sha),()) for u in urls):
                    url=same_cloud(index,group,remote,sha,p)
                    if url:
                        return url,remote,sha
            for version in range(1,1000):
                suffix='' if version==1 else f'_版本{version:02d}'
                base=label+suffix
                unique=base+p.suffix.lower()
                variants={base.lower()+ext for ext in ('.jpeg','.jpg','.png')}
                variants.update(unique.lower()+ext for ext in ('.jpeg','.jpg','.png',''))
                keys=[key for key in index if key[0]==group and key[1].lower() in variants]
                for _,remote in keys:
                    url=same_cloud(index,group,remote,sha,p)
                    if url:
                        return url,unique,sha
                if not keys:
                    url=same_cloud(index,group,legacy,sha,p) or same_cloud(index,group,p.name,sha)
                    return url,unique,sha
            raise ValueError('同名版本过多，请调整素材名称')
        with ThreadPoolExecutor(max_workers=4) as pool:
            slots=list(pool.map(resolve,zip(files,[sha for name,sha in assets])))
        missing=[(p,unique,mimetypes.guess_type(p.name)[0]) for p,(url,unique,_) in zip(files,slots) if not url]
        if missing:
            report(f'同步「{group}」的 {len(missing)} 张新图片')
            for offset in range(0,len(missing),60):
                seller.upload_images(group,missing[offset:offset+60])
            uploaded=True
            index=seller.cloud_folder(group)
        for attempt in range(4):
            with ThreadPoolExecutor(max_workers=5) as pool:
                urls=list(pool.map(lambda pair:pair[0][0] or same_cloud(index,group,pair[0][1],pair[0][2],pair[1]),zip(slots,files)))
            if all(urls):
                break
            if attempt<3:
                time.sleep(2+attempt)
                index=seller.cloud_folder(group)
        if not all(urls):
            missing_names=[p.name for p,url in zip(files,urls) if not url]
            raise RuntimeError(f'云端文件夹「{group}」尚未核验：'+', '.join(missing_names))
        resolved.update({(group,key):url for key,url in zip(assets,urls)})
        uploaded_refs.extend((group,url.rsplit('/',1)[-1]) for url in urls)
    replacements={pid:[key if isinstance(key,str) else resolved[key] for key in keys] for pid,keys in ordered.items()}
    stream=io.StringIO(newline='')
    writer=csv.writer(stream)
    writer.writerow(['商品 PID','本地图库','图片位置','文件名','Shopee 图片网址','SHA-256','画面内容','选图名称'])
    for pid,urls in replacements.items():
        choice=choices[pid]
        for index,(name,sha,url) in enumerate(zip(choice['names'],choice['hashes'],urls)):
            role='素材' if library_only else ('封面' if index==0 else f'轮播 {index}')
            src=choice['source_groups'][index] if 'source_groups' in choice else choice['group']
            purpose,topic,label=media_info(src,name) if not (choice.get('main_pid') and index) else (role,'沿用主商品',src+'_'+role)
            writer.writerow(['' if library_only else pid,src,purpose if library_only else role,name,url,sha,topic,label])
    atomic(path/'云端图片核对.csv',stream.getvalue().encode('utf-8-sig'))
    if uploaded or library_only:
        try:
            export=seller.export_cloud(path)
            if not export:
                raise RuntimeError('媒体空间未返回整店导出')
            if isinstance(export,Path):
                archive_cloud_export(path,export,uploaded_refs)
        except RuntimeError as exc:
            # A delayed official download does not invalidate individually verified live assets.
            native=list((DL/'Shopee-Main-Store-Profile').glob('Shopee*Images*.xlsx'))
            recovered=False
            for candidate in sorted(native,key=lambda f:f.stat().st_mtime,reverse=True):
                if candidate.stat().st_mtime < sync_started-1:
                    break
                try:
                    rows=cloud_index(candidate)
                except (ValueError,OSError):
                    continue
                assets={(group,url.rsplit('/',1)[-1]) for (group,_),urls in rows.items() for url in urls}
                if set(uploaded_refs)<=assets:
                    atomic(path/('云端图库_'+candidate.name),candidate.read_bytes())
                    archive_cloud_export(path,candidate,uploaded_refs)
                    recovered=True
                    break
            if not recovered:
                save_json(path/'云端导出状态.json',{'说明':'已保存逐张核对的链接，整店官方导出未取得','原因':str(exc)})
    return replacements


def save_status(path,job,status,**values):
    job.update(values,status=status,updated=datetime.now().isoformat(timespec='seconds'))
    save_json(path/'任务.json',job)


def proven_hashes(pid):
    for p in job_files():
        j=load_job(p)
        if pid in j.get('verified',[]) and pid in j['choices']:
            return j['choices'][pid]['hashes']
    return None


def inherit_live_details(path,choices,book):
    for pid,c in choices.items():
        main=c.get('main_pid')
        if not main:
            continue
        if main not in book.items:
            raise ValueError('最新媒体表找不到主商品 '+main)
        urls=[book.items[main][col] for col in COLUMNS[1:] if book.items[main].get(col)]
        if not urls:
            raise ValueError('主商品没有可沿用的轮播图片：'+main)
        for expected in (c.get('expected_urls'),c.get('inherited_urls')):
            if expected is not None and urls!=expected:
                raise ValueError('主商品轮播已变动，请同步目录后重新建立套组批次')
        if 'inherited_urls' in c:
            continue
        names=c['names'][:1]
        values=c['hashes'][:1]
        for index,url in enumerate(urls,1):
            name=f'主商品{main}_轮播{index}.jpg'
            dest=path/'原图'/pid/str(index)/name
            dest.parent.mkdir(parents=True,exist_ok=True)
            data=fetch(url)
            with Image.open(io.BytesIO(data)) as im:
                im.verify()
            atomic(dest,data)
            names.append(name)
            values.append(digest(data))
        c.update(names=names,hashes=values,source_groups=[c['group']]+[f'主商品 {main}']*len(urls),inherited_urls=urls)


def requires_change(pid,book,path,choice):
    previous = proven_hashes(pid)
    if previous is not None and previous != choice['hashes']:
        return True
    return not matched(book.items[pid],frozen(path,pid,choice))


def execute(mapping=None, fingerprints=None, resume=None, check=False, report=print, seller_factory=Seller):
    with exclusive():
        if resume:
            if not re.fullmatch(r'\d{8}_\d{6}_[0-9a-f]{8}',resume):
                raise ValueError('无效批次')
            path=OUTPUT/resume
            job=load_job(path/'任务.json')
            if job['status'] in ('已核验','已是目标图片','仅检查','平台处理失败'):
                return job
        else:
            choices=snapshot(mapping,fingerprints)
            if not check:
                for record in job_files():
                    old=load_job(record)
                    if old.get('intent') and old['status'] not in ('已核验','平台处理失败') and set(choices)&set(old['choices']):
                        raise ValueError('所选商品有待核验批次，请先恢复 '+old['id'])
            name=datetime.now().strftime('%Y%m%d_%H%M%S_')+uuid.uuid4().hex[:8]
            path=OUTPUT/name
            path.mkdir()
            job={'id':name,'choices':choices,'check':check,'intent':None,'status':'准备中'}
            for pid,choice in choices.items():
                files=listing_files(mapping[pid])
                for p,target in zip(files,frozen(path,pid,choice)):
                    target.parent.mkdir(parents=True,exist_ok=True)
                    shutil.copyfile(p,target)
            save_status(path,job,'准备中')
        def progress(text):
            save_status(path,job,text)
            report(text)
        seller=None
        try:
            for pid,choice in job['choices'].items():
                if hashes(frozen(path,pid,choice))!=choice['hashes']:
                    raise ValueError('本批次的原图校验失败，请重新建立任务')
            progress('核对 C 店，导出最新媒体表')
            seller=seller_factory()
            live=seller.export_products(path,'当前')
            book=MediaBook(live)
            choices=job['choices']
            if not choices.keys()<=book.items.keys():
                raise ValueError('当前 C 店媒体表缺少 PID：'+', '.join(choices.keys()-book.items.keys()))
            if not job.get('intent'):
                inherit_live_details(path,choices,book)
                changes={pid:c for pid,c in choices.items() if requires_change(pid,book,path,c)}
                job['changed']=list(changes)
                if job['check'] or not changes:
                    state='仅检查' if job['check'] and changes else '已是目标图片'
                    save_status(path,job,state,verified=[pid for pid in choices if pid not in changes],current=live.name)
                    return job
                replacements=sync_cloud(seller,path,changes,progress)
                # Media sync can take time. Rebase on a fresh template; preserve current variations.
                latest= seller.export_products(path,'提交前')
                book=MediaBook(latest)
                inherit_live_details(path,changes,book)
                changes={pid:c for pid,c in changes.items() if requires_change(pid,book,path,c)}
                if not changes:
                    save_status(path,job,'已是目标图片',verified=list(choices),current=latest.name,changed=[])
                    return job
                file=path/f'C店换图_{job["id"]}.xlsx'
                book.build(file,{pid:replacements[pid] for pid in changes})
                def dispatch():
                    save_status(path,job,'正在提交',intent=file.name,before=latest.name,changed=list(changes))
                seller.upload_book(file,dispatch)
            progress('查询 Shopee 处理记录')
            try:
                receipt=seller.receipt(job['intent'])
            except RuntimeError:
                if not resume:
                    raise
                # A historical record may expire. Read back every image before resolving the task.
                if not all(matched(book.items[pid],frozen(path,pid,c)) for pid,c in choices.items()):
                    raise
                save_status(path,job,'已核验',receipt='未取得历史回执，已从最新商品表逐张核验',verified=list(choices),current=live.name)
                return job
            job['receipt']=receipt
            failed=bool(re.search(r'fail|失败|错误',receipt,re.I))
            progress('重新导出并核对线上图片')
            final=seller.export_products(path,'更新后')
            observed=MediaBook(final)
            verified=[pid for pid,c in choices.items() if pid in observed.items and matched(observed.items[pid],frozen(path,pid,c))]
            original=MediaBook(path/job['before'])
            other_fields=lambda r:{k:v for k,v in r.items() if k not in list(COLUMNS)}
            warnings=[pid for pid in job['changed'] if pid in observed.items and other_fields(original.items[pid])!=other_fields(observed.items[pid])]
            job.update(verified=verified,current=final.name,other_field_changes=warnings)
            if len(verified)!=len(choices):
                if failed:
                    save_status(path,job,'平台处理失败')
                    return job
                raise RuntimeError('平台回导图片尚未全部匹配，请恢复此批次继续核验')
            save_status(path,job,'已核验')
            return job
        except Exception as e:
            save_status(path,job,'待恢复',error=str(e))
            raise
        finally:
            if seller:
                seller.close()


def refresh(seller_factory=Seller):
    with exclusive():
        dest=OUTPUT/'商品目录'
        dest.mkdir(exist_ok=True)
        seller=seller_factory()
        try:
            file=seller.export_products(dest,'目录')
            return len(MediaBook(file).items)
        finally:
            seller.close()


def main():
    parser=argparse.ArgumentParser(description='印尼 C 店商品图工作台')
    modes=parser.add_mutually_exclusive_group(required=True)
    for action in ('check','apply'):
        modes.add_argument('--'+action, metavar='PID=图库',nargs='*')
    modes.add_argument('--resume',metavar='批次号')
    modes.add_argument('--refresh',action='store_true')
    parser.add_argument('--bundle',action='append',default=[],metavar='PID=主图分类=主图文件名=主商品图库')
    args=parser.parse_args()
    if args.bundle and args.check is None and args.apply is None:
        parser.error('--bundle 请与 --apply 或 --check 一起使用')
    if args.refresh:
        print('已同步商品数',refresh())
        return
    pairs=[v.split('=',1) for v in (args.check or args.apply or [])]
    if any(len(p)!=2 for p in pairs) or len(dict(pairs))!=len(pairs):
        parser.error('每个 PID 仅指定一个图库，请使用 PID=图库')
    mapping=dict(pairs)
    for arg in args.bundle:
        fields=arg.split('=',3)
        if len(fields)!=4 or fields[0] in mapping:
            parser.error('套组格式为 PID=主图分类=主图文件名=主商品图库，且 PID 不可重复')
        pid,group,cover,main=fields
        mapping[pid]=dict(group=group,cover=cover,main_pid=main[1:]) if main.startswith('@') else dict(group=group,cover=cover,main=main)
    result=execute(mapping,resume=args.resume,check=args.check is not None)
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__':
    main()

