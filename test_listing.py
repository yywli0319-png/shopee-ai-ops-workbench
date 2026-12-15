import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import listing


class ListingTests(unittest.TestCase):
    def test_sku_duplicates_block_preparation(self):
        image='https://down-id.img.susercontent.com/file/id-test'
        variants=[dict(sku='sku-1',name=n,price=480000,stock=10000,weight=200) for n in ('1pcs','2pcs')]
        body=dict(title='AcmeBeauty Facial Wash',description='Selamat datang di AcmeBeauty! Sabun cuci muka.',
                  group='洁面',category=100891,variants=variants)
        inv={'groups':[dict(name='洁面',images=['1.jpg'],urls={'1.jpg':image})]}
        with self.assertRaisesRegex(ValueError,'唯一'):
            listing.prepare(body,inv)

    def test_published_job_never_uploads_again(self):
        key='20260101_000000_aaaaaaaa'
        with tempfile.TemporaryDirectory() as directory, patch.object(listing,'ROOT',Path(directory)), patch.object(listing,'exclusive'), patch.object(listing,'Seller') as seller:
            folder=listing.job_path(key)
            folder.mkdir()
            (folder/'任务.json').write_text(json.dumps({'status':'已上架','pid':'123'}))
            self.assertEqual(listing.submit(key)['pid'],'123')
            self.assertEqual(listing.publish(key,{})['pid'],'123')
            seller.assert_not_called()
