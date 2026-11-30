import type { ReactNode } from 'react';
import { preserveText } from './jsx-runtime';

const quotations = /“[^”]*”|‘[^’]*’|"[^"\n]*"|'[^'\n]*'|「[^」]*」|『[^』]*』/gu;

export function QuotedPunctuation({ text }: { text: string }) {
  const parts: ReactNode[] = [];
  let start = 0;
  for (const match of text.matchAll(quotations)) {
    if (!/[\p{P}\p{S}]/u.test(match[0].slice(1, -1))) continue;
    parts.push(text.slice(start, match.index), match[0][0]);
    parts.push(<span key={match.index} className="quoted-punctuation">{match[0].slice(1, -1)}</span>);
    parts.push(match[0].slice(-1));
    start = match.index! + match[0].length;
  }
  if (!parts.length) return preserveText(text);
  parts.push(text.slice(start));
  return preserveText(parts);
}
