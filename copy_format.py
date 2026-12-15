"""Build long-form Indonesian listings from the facts of the selected items."""
from itertools import combinations
import re
import unicodedata

from copy_profiles import PROFILES, SUN_BENEFITS

WELCOME = 'Selamat datang di AcmeBeauty!'
MIN_TITLE, MAX_TITLE = 120, 150
OFFICIAL = re.compile(r'\bofficial(?:ly)?\b|\bresmi\b|\bflagship\s+store\b|\bauthori[sz]ed\s+(?:store|seller|dealer)\b|官方|旗舰店',re.I)


def check_brand_language(*values):
    if any(OFFICIAL.search(v) for v in values):
        raise ValueError('请去掉官方身份字样，欢迎语统一使用 Selamat datang di AcmeBeauty!')


# The browser uses the same substitutions when a draft is edited or restored.
TITLE_REPLACEMENTS = [
    (r'\bPA\s*\+{4}(?!\+)', 'PA Empat Plus'),
    (r'\bPA\s*\+{3}(?!\+)', 'PA Tiga Plus'),
    (r'\bPA\s*\+{2}(?!\+)', 'PA Dua Plus'),
    (r'\bPA\s*\+(?!\+)', 'PA Plus'),
    (r'(?<=[0-9])\+(?!\w)', ' Plus '),
    (r'(?<=[0-9])[.,](?=[0-9]+\s*(?:%|mL\b|g\b|kg\b|L\b))', ' koma '),
    (r'(?<=[0-9])\s*%', ' persen '),
    (r'&', ' dan '),
]
TITLE_PATTERNS = [(re.compile(pattern,re.I),word) for pattern,word in TITLE_REPLACEMENTS]


def clean_title(value):
    value=unicodedata.normalize('NFKC',value)
    for pattern,word in TITLE_PATTERNS:
        value=pattern.sub(word,value)
    return re.sub(r'[\W_]+',' ',value).strip()


def pieces(text):
    return [v.strip() for v in text.split('|') if v.strip()]


def profile(p):
    return PROFILES.get(p['cn'], ('','','','')) if p['key']!='custom' else ('','','','')


# Buyer-facing purposes for combinations with established component profiles.
BUNDLE_FOCUS = {
    frozenset(('P005','P008')): ('Perawatan Kulit Berminyak dan Rentan Berjerawat',
        'Facial wash membersihkan minyak berlebih, sedangkan spot gel digunakan pada area tertentu yang memerlukan perawatan.'),
    frozenset(('P016','P017')): ('Perawatan Rambut dari Keramas hingga Masker',
        'Sampo membersihkan rambut dan kulit kepala. Masker membantu menghaluskan batang rambut yang terasa kasar atau mudah kusut.'),
    frozenset(('P016','P018')): ('Perawatan Batang dan Akar Rambut',
        'Masker digunakan pada batang rambut, sedangkan serum jahe ditujukan untuk area belahan dan akar rambut.'),
    frozenset(('P001','P011')): ('Perawatan Tekstur dan Tampilan Kulit Kusam',
        'Serum eksfoliasi membantu merawat tekstur kulit. Krim wajah membantu menjaga kelembapan dan merawat kulit yang tampak kusam.'),
}


def bundle_focus(parts):
    return BUNDLE_FOCUS.get(frozenset(p['key'] for p,_,_ in parts), ('',''))


def titles(parts,selling,index=None):
    count=sum(q for _,_,q in parts)
    names=[clean_title(' '.join(filter(None,(p['name'],s,f'{q} pcs' if q>1 and len(parts)>1 else '')))) for p,s,q in parts]
    prefix='AcmeBeauty '+(f'Paket {count} pcs ' if count>1 else '')
    base=prefix+' dan '.join(names)
    if len(base)>MAX_TITLE and len(parts)>1 and len({p['name'] for p,_,_ in parts})==len(parts):
        names=[clean_title(p['name']) for p,_,_ in parts]
        base=prefix+' dan '.join(names)
    if len(base)>MAX_TITLE and len(parts)>1:
        for keep in range(len(parts)-1,0,-1):
            shorter=prefix+' dan '.join(names[:keep])+f' dan {len(parts)-keep} Jenis Produk Lain'
            if len(shorter)<=MAX_TITLE:
                base=shorter
                break
    # Unqualified title claims describe the lead item.
    lead=parts[0][0]
    phrases=pieces(profile(lead)[0]) if lead['key']!='custom' else re.split(r'[.!?]\s*',lead['body'])
    terms=[phrase.strip(' .,') for phrase in phrases if phrase.strip(' .,')]
    if index is not None and index.titles:
        for phrase in pieces(profile(lead)[2]):
            if phrase.startswith(('Kulit ', 'Rambut ', 'Area ')):
                terms.append('Untuk '+phrase.rstrip('.'))
    if lead['cn']=='焕亮保湿面霜':
        terms.extend(['Hidrasi Wajah dengan Asam Hialuronat','Pelembap untuk Kulit yang Terasa Kering',
                      'Ceramide untuk Merawat Lapisan Pelindung Kulit'])
    if count>1:
        terms.append('Isi '+str(count)+' Kemasan dalam Satu Paket')
        if len(parts)==1 and parts[0][1]:
            terms.append('Isi per Kemasan '+parts[0][1])
    focus,_=bundle_focus(parts)
    if focus:
        terms.insert(0,focus)
    selling=clean_title(selling)
    if selling:
        terms.insert(0,selling)
    terms=[clean_title(t) for t in terms]
    terms=list(dict.fromkeys(t for t in terms if t.casefold() not in base.casefold()))[:12]
    candidates=[]
    for n in range(min(4,len(terms))+1):
        for combo in combinations(terms,n):
            value=' '.join([base,*combo])
            if len(value)<=MAX_TITLE:
                candidates.append((value,combo))
    if not candidates:
        # An indivisible custom name can itself exceed the target; keep its identity.
        return [base,base.removeprefix('AcmeBeauty ')+' dari AcmeBeauty']
    def score(pair):
        t,combo=pair
        return (min(len(t)-MIN_TITLE,0),int(bool(selling and selling in combo)), int(bool(focus and focus in combo)), -abs(136-len(t)),-len(combo))
    if index is not None and index.titles:
        alternatives = [(pair,index.titles_near(pair[0])) for pair in candidates]
        eligible = [(pair,match) for pair,match in alternatives if not match[0]]
        if eligible:
            def rank(entry):
                pair,match=entry
                value,combo=pair
                # Prefer complementary phrases over naming the same ingredient twice.
                words=[word for phrase in combo for word in phrase.casefold().split()
                       if word not in {'dengan','untuk','yang','dan','di','pada','kulit','wajah','rambut'}]
                repeated=len(words)-len(set(words))
                return (len(value)>=MIN_TITLE, bool(selling and selling in combo),
                        bool(focus and focus in combo), -repeated, -round(match[1],2), score(pair))
            ordered = [pair for pair,_ in sorted(eligible,key=rank,reverse=True)]
            first = ordered[0]
            others = [p for p in ordered[1:] if set(p[1])-set(first[1]) and len(p[0])>=MIN_TITLE]
            if others:
                return [first[0],others[0][0]]
            suitable=[p[0] for p in ordered if len(p[0])>=MIN_TITLE]
            return suitable[:2] or [p[0] for p in ordered[:2]]
    first=max(candidates,key=score)
    others=[c for c in candidates if c!=first and len(c[0])>=MIN_TITLE]
    if others:
        second=max(others,key=lambda c:(len(set(c[1])-set(first[1]))>0,score(c)))
        return [first[0],second[0]]
    alternate=' '.join([base.removeprefix('AcmeBeauty '),'AcmeBeauty',*first[1]])
    return [first[0],alternate]


def lines(values, numbered=False):
    return '\n'.join((str(i)+'. ' if numbered else '• ')+v for i,v in enumerate(values,1))


def description(parts,selling,usage):
    multi=len(parts)>1
    count=sum(q for _,_,q in parts)
    bundle=count>1
    intros=[]; specs=[]; packs=[]; benefits=[]; ingredients=[]; targets=[]; instructions=[]
    sun=False
    for p,size,qty in parts:
        name=p['name']
        is_sun=p['cn']=='二合一精华防晒霜' and p['key']!='custom'
        sun|=is_sun
        if is_sun:
            name='2-in-1 Essence Sunscreen'
        full='ACMEBEAUTY '+name
        aspects,actives,audience,steps=profile(p)
        intros.append((full+'\n' if multi else '')+(p['body'] if not is_sun else
            'ACMEBEAUTY 2-in-1 Essence Sunscreen adalah tabir surya bertekstur essence dengan SPF50+ PA+++ yang membantu melindungi kulit dari sinar matahari sekaligus menjaga kelembapan dan lapisan pelindung kulit. Teksturnya ringan, mudah diratakan, dan tidak lengket.'))
        detail=['Nama Produk: '+full]
        if size:
            detail.append('Netto: '+size+' per kemasan' if qty>1 else 'Netto: '+size)
        if is_sun:
            detail.append('Perlindungan: SPF50+ PA+++')
        if p.get('bpom'):
            detail.append('Nomor BPOM: '+p['bpom'])
        specs.append('\n'.join(detail))
        packs.append(f'{qty} '+('tube ' if is_sun else '× ')+name+(' '+size if size else ''))
        lead=name+' — ' if multi else ''
        if is_sun:
            facts=SUN_BENEFITS
        elif p['key']=='custom':
            facts=[]
        else:
            # Turn only benefit phrases into bullets, leaving audience and ingredient
            # names for their own sections.
            facts=[t for t in pieces(aspects) if re.match(r'Membantu |Membersihkan |Merawat |Menjaga |Sensasi |Tekstur |Kabut |Bisa |Kemasan |Aplikasi |Perawatan ',t)]
            if not facts:
                facts=[p['keyword']]
        benefits.extend(lead+v for v in facts)
        ingredients.extend(lead+v for v in pieces(actives))
        targets.extend(lead+v for v in pieces(audience))
        if steps:
            instructions.append((name+'\n' if multi else '')+lines(pieces(steps),True))
    if selling:
        benefits.append(selling)
    if usage:
        if bundle:
            instructions.append('Petunjuk tambahan untuk paket ini\n'+usage)
        else:
            instructions=[usage]
    notes=['Ikuti petunjuk pemakaian dan penyimpanan pada kemasan masing-masing produk.' if multi else 'Ikuti petunjuk pemakaian dan penyimpanan pada kemasan produk.']
    if any(p['key']!='custom' for p,_,_ in parts):
        notes.extend(['Hindari kontak langsung dengan mata. Jika terkena mata, bilas dengan air bersih.',
                      'Hentikan penggunaan jika muncul iritasi atau rasa tidak nyaman.'])
    if sun:
        notes=['Sebelum pemakaian pertama, uji pada area kecil, misalnya di belakang telinga.',*notes,
               'Simpan tabir surya di tempat kering pada suhu ruang, jauh dari sinar matahari langsung.',
               'Batasi waktu di bawah terik matahari. Lengkapi perlindungan dengan topi, payung, atau pakaian pelindung.']
    overview='\n\n'.join(intros+specs)+ '\n\nIsi Paket: '+' + '.join(packs)
    if bundle:
        main,size,_=parts[0]
        if multi:
            companions=', '.join(p['name']+(' '+s if s else '') for p,s,_ in parts[1:])
            intro=(f"Paket ini berisi {count} kemasan. Produk utamanya adalah {main['name']}"
                   +(' '+size if size else '')+'. Paket ini juga mencakup '+companions+'.')
        else:
            intro=f"Paket ini berisi {count} kemasan {main['name']}"
            intro+=f', masing-masing berisi {size}.' if size else '.'
        _,purpose=bundle_focus(parts)
        if purpose:
            intro+=' '+purpose
        sections=[WELCOME,'DESKRIPSI PAKET\n\n'+intro,'ISI PAKET\n\n'+lines(packs),
                  'DESKRIPSI PRODUK\n\n'+'\n\n'.join(text+'\n'+spec for text,spec in zip(intros,specs))]
    else:
        sections=[WELCOME,'DESKRIPSI PRODUK\n\n'+overview]
    for heading,content in [('MANFAAT UTAMA',lines(benefits,True)),('KANDUNGAN UTAMA', '\n\n'.join(ingredients)),
                            ('COCOK UNTUK',lines(targets)),('LANGKAH PENGGUNAAN (PENTING)','\n\n'.join(instructions)),
                            ('CATATAN PENGGUNAAN',lines(notes))]:
        if content:
            sections.append(heading+'\n\n'+content)
    return '\n\n'.join(sections)
