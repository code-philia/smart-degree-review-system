"""Suggest manuscript-internal contrasts for the typo detector to reread."""
from collections import Counter
import re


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


def typo_reason_matches_replacement(reason: str, context: str, offset: int, corrected: str) -> bool:
    """Verify explicit claims that a replacement produces a specified word."""
    claims = _CLAIMED_CORRECTION_WORD.findall(reason)
    claims.extend((word, corrected) for word in _CLAIMED_RESULT_WORD.findall(reason))
    for word, claimed_char in claims:
        replacement = context[:offset] + corrected + context[offset + 1:]
        if claimed_char != corrected or not any(
            char == corrected and offset >= index and replacement.startswith(word, offset - index)
            for index, char in enumerate(word)
        ):
            return False
    return True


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
