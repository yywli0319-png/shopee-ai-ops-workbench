import io
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image

import catalog
import cloud
import workflow


class MediaTests(unittest.TestCase):
    def picture(self,color):
        out=io.BytesIO()
        Image.new('RGB',(600,600),color).save(out,'JPEG')
        return out.getvalue()

    def test_import_and_composed_local_slots(self):
        with tempfile.TemporaryDirectory() as t,patch.object(cloud,'LIBRARY',Path(t)),patch.object(catalog,'LIBRARY',Path(t)):
            a,b=self.picture('green'),self.picture('red')
            for name,data in [('组 1.jpg',a),('组 2.jpg',b)]:
                cloud.import_file('洁面',name,data)
            for _ in range(2):
                cloud.import_file('套组','主图.jpg',a)
            with self.assertRaises(ValueError):
                cloud.import_file('套组','主图.jpg',b)
            spec=dict(group='套组',cover='主图.jpg',main='洁面')
            self.assertEqual([p.name for p in catalog.listing_files(spec)],['主图.jpg','组 2.jpg'])
            self.assertEqual(workflow.snapshot({'1234567':spec})['1234567']['source_groups'],['套组','洁面'])
            with self.assertRaises(ValueError):
                cloud.import_file('../','img.jpg',a)

    def test_live_inheritance_and_drift(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(workflow,'fetch',return_value=self.picture('orange')):
            path=Path(tmp)
            c=dict(group='套组',main_pid='1234567',names=['cover.jpg'],hashes=['hash'],source_groups=['套组'])
            book=SimpleNamespace(items={'1234567':dict(E='old-cover',F='a',G='b')})
            workflow.inherit_live_details(path,{'2234567':c},book)
            self.assertEqual(c['inherited_urls'],['a','b'])
            self.assertEqual(len(c['names']),3)
            self.assertTrue(workflow.frozen(path,'2234567',c)[1].is_file())
            book.items['1234567']['G']='updated'
            with self.assertRaisesRegex(ValueError,'已变动'):
                workflow.inherit_live_details(path,{'2234567':c},book)
