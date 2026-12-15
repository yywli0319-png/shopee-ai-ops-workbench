"""Replay the real two-listing MVP in an isolated output directory, with no Seller Centre writes."""
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import workflow as flow
from catalog import CONTENT, LIBRARY, MediaBook, cloud_index

CHOICES={'90000000018':'草本丰盈洗发露','90000000005':'柔顺修护发膜 - 新'}
MVP=CONTENT/'20261120_C店两款商品换图'


class Platform:
    def __init__(self):
        self.before=next(MVP.glob('mass_update_media*.xlsx'))
        self.after=next(MVP.glob('更新后_mass_update_media*.xlsx'))
        self.current=self.before
        self.sent=[]
        self.offline=False

    def export_products(self,path,label):
        target=path/(label+'_'+self.current.name)
        shutil.copyfile(self.current,target)
        return target

    def upload_book(self,path,on_dispatch):
        if set(MediaBook(path).items)!=set(CHOICES):
            raise AssertionError('Unexpected PID')
        on_dispatch()
        self.sent.append(path.name)
        self.current=self.after
        self.offline=True
        raise ConnectionError('模拟平台收到文件后连接中断')

    def receipt(self,name):
        assert name in self.sent
        return name+' 2 Done'

    def close(self):
        pass


class RecoveryTests(unittest.TestCase):
    def test_recovery_and_repeat(self):
        p=Platform()
        links=cloud_index(next(LIBRARY.glob('印尼C店_商品图链接_20261120.xlsx')))
        wanted={pid:[links[(flow.folder_label(g),f'{i}.jpg.jpeg')][0] for i in range(1,10)] for pid,g in CHOICES.items()}
        before=MediaBook(p.before)
        def compare(fields,files):
            return fields['E']!=before.items[fields['A']]['E']
        with tempfile.TemporaryDirectory() as tmp, patch.object(flow,'OUTPUT',Path(tmp)), patch.object(flow,'matched',side_effect=compare), patch.object(flow,'sync_cloud',return_value=wanted):
            invoke=lambda **kw:flow.execute(seller_factory=lambda:p,report=lambda _:None,**kw)
            with self.assertRaises(ConnectionError):
                invoke(mapping=CHOICES)
            pending=flow.load_job(flow.job_files()[0])
            self.assertEqual(pending['status'],'待恢复')
            with self.assertRaisesRegex(ValueError,'待核验批次'):
                invoke(mapping=CHOICES)
            upload=MediaBook(Path(tmp)/pending['id']/pending['intent'])
            for pid,urls in wanted.items():
                self.assertEqual([upload.items[pid][k] for k in flow.COLUMNS],urls)
                for col,value in upload.items[pid].items():
                    if col not in list(flow.COLUMNS):
                        self.assertEqual(value,before.items[pid][col])
            self.assertEqual(invoke(resume=pending['id'])['status'],'已核验')
            self.assertEqual(invoke(mapping=CHOICES)['status'],'已是目标图片')
            self.assertEqual(len(p.sent),1)

    def test_new_image_sync_and_reuse(self):
        from hashlib import sha256
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            file=root/'原图'/'90000000018'/'1.jpg'
            file.parent.mkdir(parents=True)
            file.write_bytes(b'new-image')
            sha=sha256(file.read_bytes()).hexdigest()
            choice={'90000000018':{'group':'新品','hashes':[sha],'names':['1.jpg']}}
            old_url='https://a.susercontent.com/old'
            new_url='https://a.susercontent.com/new'
            cloud={('新品','1.jpg.jpeg'):[old_url]}
            seller=Mock()
            seller.cloud_folder.side_effect=lambda _:dict(cloud)
            def upload(group,files):
                self.assertEqual(group,'新品')
                self.assertEqual(len(files),1)
                src,name,mime=files[0]
                self.assertEqual(src.read_bytes(),b'new-image')
                self.assertEqual(name,'新品_主图.jpg')
                cloud[(group,name+'.jpeg')]=[new_url]
            seller.upload_images.side_effect=upload
            with patch.object(flow,'OUTPUT',root),patch.object(flow,'LIBRARY',root),patch.object(flow,'fetch',side_effect=lambda u:b'new-image' if u==new_url else b'old-image'):
                for _ in range(2):
                    self.assertEqual(flow.sync_cloud(seller,root,choice,lambda _:None),{'90000000018':[new_url]})
            seller.upload_images.assert_called_once()
            seller.export_cloud.assert_called_once()

    def test_short_gallery_preserves_variation_images(self):
        source=MediaBook(next(MVP.glob('mass_update_media*.xlsx')))
        pid='90000000005'
        with tempfile.TemporaryDirectory() as tmp:
            target=Path(tmp)/'short.xlsx'
            source.build(target,{pid:[source.items[pid]['E']]})
            row=MediaBook(target).items[pid]
            self.assertFalse(any(col in row for col in 'FGHIJKLM'))
            for col in 'RTVX':
                self.assertEqual(row[col],source.items[pid][col])

    def test_sparse_gallery(self):
        with tempfile.TemporaryDirectory() as tmp,patch('catalog.LIBRARY',Path(tmp)):
            g=Path(tmp)/'测试'
            g.mkdir()
            (g/'2.jpg').touch()
            with self.assertRaisesRegex(ValueError,'连续编号'):
                flow.gallery('测试')

    def test_same_name_new_content(self):
        from hashlib import sha256
        new=sha256(b'new').hexdigest()
        with patch.object(flow,'fetch',return_value=b'old'):
            self.assertIsNone(flow.same_cloud({('商品','1.jpg.jpeg'):['url']},'商品','1.jpg',new))

if __name__=='__main__':
    unittest.main()

