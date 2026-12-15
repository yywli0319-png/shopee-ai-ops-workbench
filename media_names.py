"""Human-facing display names; original paths remain stable for listing templates."""
import json
from pathlib import Path
import re

from catalog import LIBRARY, folder_label


def settings(group):
    if Path(group).name!=group or group.startswith('.'):
        raise ValueError('无效分类')
    path=LIBRARY/group/'选图说明.json'
    if path.is_file() and not path.is_symlink():
        return json.loads(path.read_text())
    return {}


def info(group,name):
    config=settings(group)
    item=config.get('图片',{}).get(name,{})
    stem=Path(name).stem
    match=re.fullmatch(r'(?:组\s*)?([1-9])',stem)
    if match:
        index=int(match[1])
        default='主图' if index==1 else f'轮播{index-1:02d}'
    elif '套组' in group:
        default='套组主图'
    else:
        default='素材'
    role=item.get('用途',default)
    topic=item.get('画面', '' if match else stem)
    prefix=config.get('显示名称',folder_label(group))
    clean=lambda v:re.sub(r'[^\w\u4e00-\u9fff]','',v)
    parts=[clean(v) for v in (prefix,role,topic) if v]
    return role,topic,'_'.join(parts)[:85]
