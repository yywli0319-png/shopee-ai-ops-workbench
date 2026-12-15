import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import copy_duplicates as dup
from copywriter import generate, save


class DuplicateTest(unittest.TestCase):
    def test_keyword_changes_and_shared_description(self):
        source='AcmeBeauty Krim Wajah 377 untuk Kulit Kusam'
        desc='Krim wajah ini membantu menjaga kelembapan. Gunakan sesuai petunjuk kemasan.'
        index=dup.CopyIndex([('在架 PID 123456',source,desc)],{})
        with self.assertRaisesRegex(ValueError,'标题'):
            index.require('KUSAM kulit 377 wajah krim AcmeBeauty Promo!', 'Info baru')
        with self.assertRaisesRegex(ValueError,'描述'):
            index.require('AcmeBeauty Krim Ceramide',' '.join(reversed(desc.split())))
        self.assertFalse(any(m['blocked'] for m in index.check(source+' dengan Ceramide',
                                              desc+' Ratakan setelah membersihkan wajah.')['matches']))

    def test_generator_uses_distinct_keywords(self):
        args=[dict(key='P001')]
        a=generate(args,index=dup.CopyIndex([],{}))
        b=generate(args,index=dup.CopyIndex([('在架 PID 123456',a['title'],a['description'])],{}))
        self.assertTrue(dup.keywords(b['title'])-dup.keywords(a['title']))
        self.assertNotEqual(a['description'],b['description'])
        self.assertFalse(any(m['blocked'] for m in b['duplicateCheck']['matches']))

    def test_history_saving_and_editing(self):
        with TemporaryDirectory() as tmp, patch.object(dup,'FOLDER',Path('/nonexistent')), patch.object(dup,'latest_basic',return_value=None):
            root=Path(tmp)
            d=generate([dict(key='P001')],index=dup.CopyIndex([],{}))
            stored=save(d,root)
            with self.assertRaisesRegex(ValueError,'草稿'):
                save(d,root)
            edited=save(dict(stored,title=stored['title']+' Niacinamide'),root)
            self.assertEqual(stored['family'],edited['family'])
            self.assertEqual(len(list(root.glob('*.json'))),2)
            # Legacy records with an associated PID still exclude only their own listing.
            for p in root.glob('*.json'):
                data=json.loads(p.read_text());data.pop('family',None);data['pid']='123456'
                p.write_text(json.dumps(data))
            self.assertFalse(dup.corpus('123456',root).titles)
            self.assertTrue(dup.corpus('654321',root).titles)
