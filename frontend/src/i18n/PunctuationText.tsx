import type { ReactNode } from 'react';
import { preserveText } from './jsx-runtime';

const quoted = /“([^”]+)”|‘([^’]+)’|"([^"\n]+)"|'([^'\n]+)'|「([^」]+)」|『([^』]+)』/gu;
const punctuationOnly = /^[\p{P}\p{S}\s]+$/u;

function symbols(text: string, key: number) {
  return [...text].map((char, index) => /\s/u.test(char) ? char : (
    <span key={`${key}-${index}`} className={`report-punctuation report-punctuation-${char.codePointAt(0)! < 128 ? 'latin' : 'cjk'}`}>{char}</span>
  ));
}

/** Preserve the original characters; distinguish the glyphs used in punctuation examples. */
export function PunctuationText({ text }: { text: string }) {
  const parts: ReactNode[] = [];
  let start = 0;
  for (const match of text.matchAll(quoted)) {
    const inner = match.slice(1).find(value => value !== undefined)!;
    if (!inner.trim() || !punctuationOnly.test(inner)) continue;
    parts.push(text.slice(start, match.index));
    parts.push(match[0][0], ...symbols(inner, match.index!), match[0].at(-1));
    start = match.index! + match[0].length;
  }
  if (!parts.length && text.trim() && punctuationOnly.test(text)) return preserveText(symbols(text, 0));
  parts.push(text.slice(start));
  return preserveText(parts);
}
