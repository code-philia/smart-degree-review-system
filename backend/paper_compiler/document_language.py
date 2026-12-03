"""High-confidence language evidence from readable thesis body pages."""

from collections import Counter
import re
import unicodedata

from .structure import _contents_page


_MIN_READABLE_PAGES = 4
_QUOTATIONS = re.compile(r'“[^”]*”|「[^」]*」|『[^』]*』|«[^»]*»|"[^"\n]*"')
_KANA = re.compile(r'[\u3041-\u3096\u30a1-\u30fa]')
_OTHER_SCRIPTS = tuple(map(re.compile, (
    r'[\uac00-\ud7a3]',  # Hangul
    r'[\u0400-\u052f]',  # Cyrillic
    r'[\u0600-\u06ff\u0750-\u077f]',  # Arabic script
    r'[\u0370-\u03ff]',  # Greek
    r'[\u0e00-\u0e7f]',  # Thai
    r'[\u0590-\u05ff]',  # Hebrew
    r'[\u0900-\u097f]',  # Devanagari
)))
_BIBLIOGRAPHY = re.compile(
    r'^(?:参考文献|參考文獻|引用文献|references|bibliography|bibliographie|refer[eê]ncias|literaturverzeichnis)$',
    re.I,
)
_WORDS = re.compile(r'[^\W\d_]+')
_LATIN = re.compile(r'[A-Za-z\u00c0-\u024f\u1e00-\u1eff]')
_ENGLISH = set(('the and of to for which that with from into also however thus this these have has been '
                'we more were are is was by can such our their other between during according further both than').split())
# Use common function words, rather than names or research terminology, to
# distinguish sustained non-English prose written with the same Latin script.
_OTHER_LATIN = tuple(set(words.split()) for words in (
    'die der das den dem des und oder auch eine einer einem eines mit für von durch wird wurde werden sich ist sind auf im nicht sowie dass bei über zwischen nach beziehungsweise dieser diese dieses',
    'les des une avec pour est sont sur dans aux du par et que qui nous cette ces entre comme leur dont plus seront avait selon même être également afin donc ainsi toutes leurs notre avons peut',
    'los las una con para por del que cual este esta estos estas sobre entre puede desde como según todos durante son están además ambos dos sin dentro hasta hacia nuestros nuestro',
    'uma com para pelo pela dos das não são nos nas sobre entre pode desde como segundo durante além ambos sem dentro até nosso também isto foram sendo os que sua seus suas',
    'che una con per nel nella della delle dei degli sono anche questa questo sul inoltre però fra nelle alla dalle loro essere stato quindi negli durante nostro',
    'het van een die dat voor met deze door naar over wordt zijn ook niet bij tussen uit worden werden waren hebben onze volgens tijdens tevens waaronder meer wanneer hoewel hun',
    'bir ve ile için olan olarak bu daha değil sonra gibi veya her çok kadar üzerinden göre diğer yapılan olduğu üzerinde olup nedenle ancak birlikte',
    'yang dan dalam dengan untuk pada dari adalah sebagai ini itu juga serta dapat akan oleh tidak karena antara telah menjadi suatu terhadap tersebut sebuah lebih merupakan dengan baik lainnya sehingga',
    'và của các trong một những được có cho với này từ khi theo nên như nhưng không cũng việc nhiều giữa vào hoặc nếu tại bằng đó về qua vì quá',
    'oraz przez które jest są dla jako między tej tego tych przy może zostały według także jednak podczas niż dalszych ale gdy nie',
    'pro jsou která které její jejich také mezi jako nebo může podle během než tato tento je jen však že při případně',
))


def _unsupported_prose(text, letters):
    letter_count = len(letters)
    if len(_KANA.findall(letters)) >= max(45, letter_count * .17):
        return True
    if any(len(script.findall(letters)) >= letter_count * .65 for script in _OTHER_SCRIPTS):
        return True
    if len(_LATIN.findall(letters)) < letter_count * .80:
        return False
    words = _WORDS.findall(text.casefold())
    if len(words) < 65:
        return False
    occurrences = Counter(words)
    english_hits = sum(occurrences[word] for word in _ENGLISH)
    for lexicon in _OTHER_LATIN:
        known = occurrences.keys() & lexicon
        hits = sum(occurrences[word] for word in known)
        if len(known) >= 6 and hits >= len(words) * .14 and hits >= english_hits * 1.6 + 5:
            return True
    return False


def assess_body_language(pages, structure):
    if structure['profile'] not in {'chinese-thesis', 'english-thesis'}:
        return None
    abstract_end = max((section['page_number'] for section in structure['abstract_sections'].values()), default=0)
    votes = []
    for page in pages[abstract_end:]:
        height = page.get('height')
        if not height or _contents_page(page):
            continue
        lines = page.get('lines', [])
        if any(_BIBLIOGRAPHY.fullmatch(re.sub(r'\s+', '', line['text'])) for line in lines):
            break
        prose = '\n'.join(line['text'] for line in lines if line.get('bbox')
                          and height * .10 <= line['bbox'][1] < height * .92)
        # Quotations and illustrative passages do not establish a thesis language.
        prose = _QUOTATIONS.sub(' ', unicodedata.normalize('NFKC', prose))
        letters = ''.join(char for char in prose if char.isalpha())
        if len(letters) >= 160:
            votes.append(_unsupported_prose(prose, letters))

    decisive = sum(votes)
    if decisive >= _MIN_READABLE_PAGES and decisive * 5 >= len(votes) * 4:
        return {'status': 'unsupported', 'examined_pages': len(votes), 'decisive_pages': decisive}
    return None
