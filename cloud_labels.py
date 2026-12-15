"""Apply human-readable file labels to an existing verified media batch without changing its URLs."""
import csv
import io
from pathlib import Path
import re
import time

from catalog import OUTPUT, atomic, cloud_index, folder_label
from media_names import info
from seller import Seller,J
from workflow import archive_cloud_export, exclusive


def asset_id(url):
    return re.sub(r'\.webp$','',url.rsplit('/',1)[-1].split('@resize_')[0])


def rename(s,group,identifier,base):
    # Select by media ID and the current folder. Identical display names may exist.
    lookup="""const target="""+J(identifier)+""";const names=[...document.querySelectorAll('.grid-list .name-editor')];
    const node=names.find(n=>{let card=n;while(card&&!card.querySelector('.grid-box'))card=card.parentElement;const src=card?.querySelector('img.mms-image')?.src||'';return src.split('/').pop().split('@resize_')[0].replace(/\\.webp$/,'')===target});
    """
    if not s.js("return document.querySelector('.path .last .folder-name')?.textContent.trim()==="+J(group)):
        raise ValueError('云端目录发生变化')
    current=s.js(lookup+"return node?.querySelector('.text-ellipsis')?.textContent.trim()")
    if not current:
        s.cloud_folder(group)
        # Return to the first page and search only inside this folder.
        s.js("const first=document.querySelector('.eds-pager__pager li,.eds-pager__page');if(first&&first.textContent.trim()==='1')first.click()")
        time.sleep(.6)
        for _ in range(110):
            current=s.js(lookup+"return node?.querySelector('.text-ellipsis')?.textContent.trim()")
            if current:break
            if not s.js("const b=document.querySelector('.eds-pager__button-next');if(!b||b.disabled||b.className.includes('--disabled'))return false;b.click();return true"):break
            time.sleep(.7)
    if not current:raise ValueError('找不到已核验图片 '+identifier)
    final=base+Path(current).suffix
    if current==final:return final
    s.js(lookup+"node.querySelector('.edit-icon').click()")
    s.wait("!![...document.querySelectorAll('.eds-modal input')].find(i=>i.offsetWidth)",'未打开重命名窗口')
    s.js("const i=[...document.querySelectorAll('.eds-modal input')].find(i=>i.offsetWidth);if(i.value!=="+J(Path(current).stem)+")throw Error('文件名已改变');i.value="+J(base)+";i.dispatchEvent(new Event('input',{bubbles:true}));i.closest('.eds-modal').querySelector('button.eds-button--primary').click()")
    s.wait("(()=>{"+lookup+"return node?.querySelector('.text-ellipsis')?.textContent.trim()==="+J(final)+"})()",'改名结果待核验')
    return final


def organize(batch):
    if not re.fullmatch(r'\d{8}_\d{6}_[0-9a-f]{8}',batch):raise ValueError('无效批次号')
    path=OUTPUT/batch
    with exclusive():
        file=path/'云端图片核对.csv'
        with file.open(encoding='utf-8-sig') as f: rows=list(csv.DictReader(f))
        s=Seller()
        try:
            for group in dict.fromkeys(r['本地图库'] for r in rows):
                folder=folder_label(group)
                s.cloud_folder(folder)
                for r in (r for r in rows if r['本地图库']==group):
                    role,topic,label=info(group,r['文件名'])
                    r.update({'图片位置':role,'画面内容':topic,'选图名称':label})
                    r['云端文件名']=rename(s,folder,asset_id(r['Shopee 图片网址']),label)
                print('云端名称已核验',group,flush=True)
            stream=io.StringIO(newline='')
            writer=csv.DictWriter(stream,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
            atomic(file,stream.getvalue().encode('utf-8-sig'))
            export=s.export_cloud(path)
            if not export:raise RuntimeError('未取得官方导出')
            index=cloud_index(export)
            for r in rows:
                urls=index.get((folder_label(r['本地图库']),r['云端文件名']),[])
                if asset_id(r['Shopee 图片网址']) not in {asset_id(u) for u in urls}:
                    raise RuntimeError('官方导出尚未反映最新名称：'+r['云端文件名'])
            archive_cloud_export(path,export,[(folder_label(r['本地图库']),asset_id(r['Shopee 图片网址'])) for r in rows])
        finally:s.close()
