"""Independent media-space jobs. Each input is assigned an explicit local and cloud category."""
import argparse
import csv
from collections import defaultdict
from datetime import datetime
import io
import os
from pathlib import Path
import re
import tempfile
import uuid

from PIL import Image
from catalog import LIBRARY, OUTPUT, SUFFIXES, digest, folder_label
from seller import Seller
from workflow import archive_cloud_export, exclusive, hashes, frozen, load_job, save_status, sync_cloud

LIMIT = 2 * 1024 * 1024


def component(name):
    if not isinstance(name,str) or not name.strip() or name != name.strip() or name.startswith('.') or Path(name).name != name or any(ord(c)<32 for c in name):
        raise ValueError('请输入单层分类名或文件名')
    return name


def source_file(group, name):
    folder=LIBRARY/component(group)
    path=folder/component(name)
    if folder.is_symlink() or path.is_symlink() or path.suffix.lower() not in SUFFIXES:
        raise ValueError('请选择图库中的 JPG、JPEG 或 PNG 文件')
    return path


def import_file(group,name,data):
    dest=source_file(group,name)
    if not 1024<=len(data)<=32*1024*1024:
        raise ValueError('支持 1 KB 至 32 MB 的原图')
    with Image.open(io.BytesIO(data)) as im:
        expected='PNG' if dest.suffix.lower()=='.png' else 'JPEG'
        if im.format!=expected:
            raise ValueError('图片内容与扩展名不一致：'+name)
        im.verify()
    dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=dest.parent) as tmp:
        tmp.write(data)
        tmp.flush()
        try:
            os.link(tmp.name,dest)
        except FileExistsError:
            if dest.is_symlink() or dest.read_bytes()!=data:
                raise ValueError(f'分类「{group}」已有不同内容的 {name}，请使用新名称')
    return dest


def upload_copy(source,target):
    data=source.read_bytes()
    if len(data)>LIMIT:
        with Image.open(io.BytesIO(data)) as im:
            if im.format=='PNG':
                out=io.BytesIO()
                im.save(out,'PNG',optimize=True)
                if out.tell()>LIMIT:
                    out=io.BytesIO()
                    im.convert('RGBA').quantize(colors=256).save(out,'PNG',optimize=True)
            else:
                out=io.BytesIO()
                for quality in (94,88,80,70):
                    out=io.BytesIO()
                    im.convert('RGB').save(out,'JPEG',quality=quality,optimize=True)
                    if out.tell()<=LIMIT:
                        break
            data=out.getvalue()
    if not 1024<=len(data)<=LIMIT:
        raise ValueError(f'{source.name} 超出平台大小限制，请缩小图片后再试')
    target.write_bytes(data)
    return digest(data)


def run(groups=None,resume=None,report=print,seller_factory=Seller):
    with exclusive():
        if resume:
            if not re.fullmatch(r'\d{8}_\d{6}_[0-9a-f]{8}',resume):
                raise ValueError('无效批次号')
            path=OUTPUT/resume
            job=load_job(path/'任务.json')
            if job.get('type')!='cloud':
                raise ValueError('请选择云端上传批次')
            if job['status'] in ('云端已核验','待补整店导出'):
                if (path/'云端导出状态.json').exists() or not list(path.glob('云端图库_*.xlsx')):
                    with (path/'云端图片核对.csv').open(encoding='utf-8-sig') as stream:
                        refs=[(folder_label(r['本地图库']),r['Shopee 图片网址'].rsplit('/',1)[-1]) for r in csv.DictReader(stream)]
                    exports=sorted(path.glob('云端图库_*.xlsx'),reverse=True)
                    recovered=False
                    for export in exports:
                        try:
                            archive_cloud_export(path,export,refs)
                            recovered=True
                            break
                        except (ValueError, RuntimeError):
                            continue
                    if not recovered:
                        seller=seller_factory()
                        try:
                            export=seller.export_cloud(path)
                            if not export:
                                raise RuntimeError('媒体空间未返回整店导出')
                            archive_cloud_export(path,export,refs)
                        finally:
                            seller.close()
                if job['status']!='云端已核验':
                    save_status(path,job,'云端已核验',error='')
                return job
        else:
            if not isinstance(groups,dict) or not groups:
                raise ValueError('请选择要上传的分类和图片')
            job_id=datetime.now().strftime('%Y%m%d_%H%M%S_')+uuid.uuid4().hex[:8]
            path=OUTPUT/job_id
            choices={}
            for idx,(group,names) in enumerate(groups.items()):
                if not isinstance(names,list) or not names or len(names)!=len(set(names)):
                    raise ValueError('每个分类至少选择一张，文件名不可重复')
                key=str(idx)
                choice=dict(group=group,names=names,hashes=[],original_hashes=[])
                for name,target in zip(names,frozen(path,key,choice)):
                    src=source_file(group,name)
                    target.parent.mkdir(parents=True,exist_ok=True)
                    choice['original_hashes'].append(digest(src.read_bytes()))
                    choice['hashes'].append(upload_copy(src,target))
                choices[key]=choice
            job=dict(id=job_id,type='cloud',choices=choices)
        def progress(note):
            save_status(path,job,note)
            report(note)
        seller=None
        try:
            progress('核对 C 店媒体空间')
            for key,c in job['choices'].items():
                if hashes(frozen(path,key,c))!=c['hashes']:
                    raise ValueError('批次图片内容发生变化')
            seller=seller_factory()
            sync_cloud(seller,path,job['choices'],progress,library_only=True)
            state='待补整店导出' if (path/'云端导出状态.json').exists() else '云端已核验'
            save_status(path,job,state,verified=list(job['choices']),error='')
            return job
        except Exception as exc:
            save_status(path,job,'待恢复',error=str(exc))
            raise
        finally:
            if seller:
                seller.close()


def main():
    parser=argparse.ArgumentParser(description='从本地按分类上传到印尼 C 店媒体空间')
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--分类',dest='sources',action='append',metavar='分类名=文件或目录')
    mode.add_argument('--恢复',dest='resume',metavar='批次号')
    mode.add_argument('--整理名称',dest='rename',metavar='批次号')
    args=parser.parse_args()
    if args.rename:
        from cloud_labels import organize
        organize(args.rename)
        return
    groups=defaultdict(list)
    for value in args.sources or []:
        group,sep,source=value.partition('=')
        if not sep:
            parser.error('请用 分类名=文件或目录')
        src=Path(source).expanduser()
        files=sorted(src.iterdir()) if src.is_dir() else [src]
        selected=[p for p in files if p.is_file() and not p.name.startswith('.') and p.suffix.lower() in SUFFIXES]
        if not selected or any(p.is_dir() and not p.name.startswith('.') for p in files):
            raise ValueError('请选择直接存放图片的分类目录或单张图片：'+source)
        for p in selected:
            dest=import_file(group,p.name,p.read_bytes())
            if dest.name not in groups[group]:
                groups[group].append(dest.name)
    result=run(groups,resume=args.resume)
    print(result['status'],OUTPUT/result['id'],flush=True)


if __name__=='__main__':
    main()
