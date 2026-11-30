import type { ReactNode } from 'react';
import { preserveText } from './jsx-runtime';

const quoted = /“([^”]+)”|‘([^’]+)’|"([^"\n]+)"|'([^'\n]+)'|「([^」]+)」|『([^』]+)』/gu;
const punctuationOnly = /^[\p{P}\p{S}\s]+$/u;

/** Preserve the original characters; distinguish the glyphs used in punctuation examples. */
export function PunctuationText({ text }: { text: string }) {
  if (text.trim() && punctuationOnly.test(text)) {
    return preserveText(<span className="report-punctuation">{text}</span>);
  }
  const parts: ReactNode[] = [];
  let start = 0;
  for (const match of text.matchAll(quoted)) {
    const inner = match.slice(1).find(value => value !== undefined)!;
    if (!inner.trim() || !punctuationOnly.test(inner)) continue;
    parts.push(text.slice(start, match.index));
    parts.push(<span key={match.index} className="report-punctuation">{match[0]}</span>);
    start = match.index! + match[0].length;
  }
  parts.push(text.slice(start));
  return preserveText(parts);
}
