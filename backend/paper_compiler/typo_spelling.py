"""Suggest manuscript-internal contrasts for the typo detector to reread."""
from collections import Counter
import re

from .citations import NUMERIC

# Commonly confused characters are symmetric. Neither member is a correction
# without an independently attested word in this manuscript and its context.
_CONFUSABLES = ('部布', '明名', '型形', '辨辩', '未末', '已己', '析祈', '序绪')
_PEERS = {char: tuple(other for other in group if other != char)
          for group in _CONFUSABLES for char in group}
_HAN_PAIR = re.compile(r'(?=([\u3400-\u9fff]{2}))')
_CLAIMED_CORRECTION_WORD = re.compile(
    r'应(?:该)?(?:改为|写为|写作|为|是)\s*[“「『"]([\u3400-\u9fff]{2,24})[”」』"]'
    r'\s*的\s*[“「『"]([\u3400-\u9fff])[”」』"]')
_CLAIMED_RESULT_WORD = re.compile(
    r'(?:^|[，,；;])\s*(?:(?:从而|即可|可以)\s*)?构成\s*[“「『"]([\u3400-\u9fff]{2,24})[”」』"]')
_QUOTE = r'[“「『"]([^”」』"\n]{1,48})[”」』"]'
_CLAIMED_RESULT_PHRASE = re.compile(
    r'(?:此处|这里)\s*应(?:该)?(?:改为|写为|写作|为|是)\s*' + _QUOTE +
    r'(?=\s*(?:[，,。；;]|$))')
_CLAIMED_PHRASE_PAIR = re.compile(
    _QUOTE + r'(?:并非|不是|不属于|不)(?:正确|规范|标准)(?:的)?(?:表达|用字|词语|写法)?[，,；;]\s*' +
    r'(?:此处|这里)\s*应(?:该)?(?:改为|写为|写作|为|是)\s*' + _QUOTE)
_DISMISSED_TERM = re.compile(
    r'[“「『"]([\u3400-\u9fff]{2,24})[”」』"]\s*(?:并非|非|(?:并)?不(?:是|属于))'
    r'\s*(?:(?:固定|规范|标准|正式|公认|常见|专业)的?\s*)?(?:术语|专业用语|学名)')
_AUTHOR_NAME_CHANGE = re.compile(r'人名|姓名|作者名|姓氏')


def typo_reason_matches_replacement(reason: str, context: str, offset: int, corrected: str) -> bool:
    """Verify explicit claims that a replacement produces a specified word."""
    replacement = context[:offset] + corrected + context[offset + 1:]
    for original, result in _CLAIMED_PHRASE_PAIR.findall(reason):
        positions = [offset - index for index in range(len(original))
                     if offset >= index and context.startswith(original, offset - index)]
        if positions and not any(replacement[s:s + len(original)] == result for s in positions):
            return False
    claims = _CLAIMED_CORRECTION_WORD.findall(reason)
    claims.extend((word, corrected) for word in _CLAIMED_RESULT_WORD.findall(reason))
    claims.extend((phrase, corrected) for phrase in _CLAIMED_RESULT_PHRASE.findall(reason) if len(phrase) > 1)
    for word, claimed_char in claims:
        if claimed_char != corrected or not any(
            char == corrected and offset >= index and replacement.startswith(word, offset - index)
            for index, char in enumerate(word)
        ):
            return False
    return True


def cited_author_evidence(context, offset, corrected, bibliography):
    """Return exact numeric citation/author pairs for the marked character."""
    existing, revised = [], []
    if not bibliography:
        return existing, revised
    for marker in NUMERIC.finditer(context, offset + 1, min(len(context), offset + 60)):
        name_end = marker.start()
        before_marker = re.search(r'\s*(?:等\s*)?$', context[:name_end])
        name_end = before_marker.start()
        if not offset < name_end <= offset + 12:
            break
        for part in re.split(r'[,，;；]', marker[1]):
            numbers = re.split(r'\s*[-–—]\s*', part.strip())
            if len(numbers) == 1:
                labels = numbers
            elif 0 < int(numbers[-1]) - int(numbers[0]) <= 100:
                labels = map(str, range(int(numbers[0]), int(numbers[-1]) + 1))
            else:
                continue
            for label in labels:
                for author in bibliography.get(label, ()):
                    start = name_end - len(author)
                    if not 0 <= start <= offset:
                        continue
                    printed = context[start:name_end]
                    index = offset - start
                    if printed == author:
                        existing.append((label, author))
                    elif printed[:index] + corrected + printed[index + 1:] == author:
                        revised.append((label, author))
        break
    return existing, revised


def requires_author_evidence(reason):
    return bool(_AUTHOR_NAME_CHANGE.search(reason))


def disputed_term_evidence(reason, context, offset, corrected, manuscript, titles=()):
    """Check a claim that a manuscript's recurring term is invalid."""
    for term in _DISMISSED_TERM.findall(reason):
        for index in range(len(term)):
            start = offset - index
            if start < 0 or not context.startswith(term, start):
                continue
            revised = term[:index] + corrected + term[index + 1:]
            named_objects = {(kind, label) for kind, label, title in titles if term in title}
            occurrences = [position.start() for position in re.finditer(re.escape(term), manuscript)]
            # Ignore duplicated extracts of the same sentence and replay overlap.
            uses = list(dict.fromkeys(
                manuscript[max(0, position - 10):position + len(term) + 10].strip()
                for position in occurrences))
            if len(uses) > 1:
                return uses[:2], len(named_objects) > 1 or revised not in manuscript
    return (), False


def manuscript_contrasts(chunks):
    counts = Counter(match[1] for chunk in chunks
                     for match in _HAN_PAIR.finditer(chunk['model_text']))
    contrasts = {}
    for word, count in counts.items():
        if count > 2:
            continue
        alternatives = []
        for index, char in enumerate(word):
            for peer in _PEERS.get(char, ()):
                other = word[:index] + peer + word[index + 1:]
                if counts[other] >= max(5, 4 * count):
                    alternatives.append(other)
        if len(alternatives) == 1:
            contrasts[word] = alternatives[0]
    return contrasts


def discovery_hint(text, contrasts):
    if not contrasts:
        return ''
    observed = dict.fromkeys(m[1] for m in _HAN_PAIR.finditer(text) if m[1] in contrasts)
    if not observed:
        return ''
    pairs = '；'.join(f'本段出现「{word}」，正文其他位置多次使用「{contrasts[word]}」'
                     for word in list(observed)[:8])
    return ('同一篇正文的用字对照（仅供复读）：' + pairs
            + '。请逐处检查原句的词界和含义。不同词义、专名、跨词相邻字均合法；频次差异本身不能证明错误。'
              '确认有错时，original 和 corrected 优先给出完整词形，context 须逐字复制该处原文。\n\n')
