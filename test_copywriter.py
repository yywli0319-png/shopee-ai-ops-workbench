import unittest
from tempfile import TemporaryDirectory

from copy_format import clean_title

from copywriter import generate, products, save


class CopywriterTest(unittest.TestCase):
    def test_store_wording_in_catalog_titles_and_descriptions(self):
        for product in products().values():
            for size in product['sizes'] or ['']:
                with self.subTest(product=product['key'], size=size):
                    draft = generate([dict(key=product['key'], size=size)])
                    self.assertTrue(draft['description'].startswith('Selamat datang di AcmeBeauty!\n\n'))
                    self.assertEqual(len(set(draft['titles'])), 2)
                    for title in draft['titles']:
                        self.assertEqual(title, clean_title(title))
                        self.assertLessEqual(120, len(title))
                        self.assertLessEqual(len(title), 150)
                    self.assertNotRegex(' '.join(draft['titles']) + draft['description'],
                                        r'(?i)official|\bresmi\b|flagship store|官方')

    def test_bundle_composition_primary_and_draft_round_trip(self):
        cleanser=dict(key='P005',qty=2)
        gel=dict(key='P008',qty=1,size='15 mL')
        for components in ([cleanser,gel],[gel,cleanser]):
            draft=generate(components,usage='Ikuti petunjuk pada label.',mode='bundle')
            name=products()[components[0]['key']]['name']
            self.assertTrue(all(t.startswith('AcmeBeauty Paket 3 pcs '+name) for t in draft['titles']))
            desc=draft['description']
            for phrase in ('ISI PAKET','2 × Facial Wash Asam Salisilat 100 mL',
                           '1 × Acne Spot Gel Asam Salisilat 15 mL','Produk utamanya adalah '+name,
                           'LANGKAH PENGGUNAAN','Petunjuk tambahan untuk paket ini'):
                self.assertIn(phrase,desc)
            with TemporaryDirectory() as folder:
                saved=save(draft,folder)
                self.assertEqual(saved['items'],draft['items'])
                self.assertEqual(saved['mode'],'bundle')

    def test_multipack_and_incomplete_bundle(self):
        draft=generate([dict(key='P016',qty=2)],mode='bundle')
        self.assertTrue(all(t.count('2 pcs')==1 for t in draft['titles']))
        self.assertIn('masing-masing berisi 150 mL',draft['description'])
        self.assertIn('2 × Masker Rambut Silky Scented 150 mL',draft['description'])
        with self.assertRaises(ValueError):
            generate([dict(key='P016')],mode='bundle')

    def test_title_cleanup_after_manual_edit(self):
        draft = generate([dict(key='P003')])
        with TemporaryDirectory() as folder:
            edited = dict(draft, title='AcmeBeauty，Gel,  Serum | 1.5% ＆ SPF50+ PA+++')
            result = save(edited, folder)
            self.assertEqual(result['title'], 'AcmeBeauty Gel Serum 1 koma 5 persen dan SPF50 Plus PA Tiga Plus')
            self.assertEqual(result['description'], draft['description'])
            with self.assertRaises(ValueError):
                save(dict(draft, title='【✨】'), folder)

    def test_sunscreen_has_product_specific_details(self):
        draft = generate([dict(key='P003')])
        for term in ('NA18000000001', 'SPF50+ PA+++', '50 mL', '5X Ceramides',
                     'MANFAAT UTAMA', 'KANDUNGAN UTAMA', 'COCOK UNTUK',
                     'LANGKAH PENGGUNAAN', 'CATATAN PENGGUNAAN'):
            self.assertIn(term, draft['description'])
        bundle = generate([dict(key='P005'), dict(key='P008', qty=2, size='15 mL')])
        self.assertIn('2 × Acne Spot Gel', bundle['description'])
        self.assertNotIn('SPF50+', bundle['description'])

    def test_store_identity_terms_in_inputs_and_saved_edits(self):
        items = [dict(key='P003')]
        for term in ('Official Store', 'TOKO RESMI', 'Flagship Store', '官方旗舰店'):
            with self.subTest(term=term):
                with self.assertRaises(ValueError):
                    generate(items, selling=term)
                edited = dict(generate(items), description='Selamat datang di AcmeBeauty ' + term)
                with self.assertRaises(ValueError):
                    save(edited)
