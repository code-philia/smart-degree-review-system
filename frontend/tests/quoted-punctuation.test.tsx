import { afterEach, beforeEach, expect, it } from 'vitest';
import { cleanup, render } from '@testing-library/react';
import { ReportProse } from '../src/i18n/ReportProse';
import { RepairAction } from '../src/components/paperLint/FindingsPane';
import { setLocale } from '../src/i18n/locale';

beforeEach(() => setLocale('zh'));
afterEach(cleanup);

it('limits the punctuation font to quote interiors and preserves the original characters', () => {
  const text = '“PGA 开发门槛,高层次综合从算法”中误用了英文逗号“,”，应使用中文逗号“，”。';
  const { container } = render(<ReportProse text={text} />);
  expect(container.textContent).toBe(text);
  expect([...container.querySelectorAll('.quoted-punctuation')].map(node => node.textContent))
    .toEqual(['PGA 开发门槛,高层次综合从算法', ',', '，']);
  expect([...container.querySelectorAll('.quoted-punctuation')].some(node => /[“”]/u.test(node.textContent!))).toBe(false);
});

it('leaves punctuation outside quotation marks unstyled', () => {
  const text = '中文逗号，英文逗号,；句号。冒号：';
  const { container } = render(<ReportProse text={text} />);
  expect(container.textContent).toBe(text);
  expect(container.querySelector('.quoted-punctuation')).toBeNull();
});

it('keeps quoted words without punctuation as continuous report text', () => {
  const text = '将“检测规则”改为“论文格式”，保留其他内容。';
  const { container } = render(<ReportProse text={text} />);
  expect(container.textContent).toBe(text);
  expect(container.querySelector('.quoted-punctuation')).toBeNull();
});

it.each([['“', '”'], ['‘', '’'], ['"', '"'], ["'", "'"], ['「', '」'], ['『', '』']])(
  'keeps %s and %s themselves outside the font override', (open, close) => {
    const text = `前文，${open}，${close}后文，`;
    const { container } = render(<ReportProse text={text} />);
    expect(container.textContent).toBe(text);
    expect(container.querySelector('.quoted-punctuation')?.textContent).toBe('，');
    expect(container.querySelectorAll('.quoted-punctuation')).toHaveLength(1);
  },
);

it('uses saved repair instructions without changing the prose comma outside the quotes', () => {
  const instruction = '在第26页“为降低FPGA 开发门槛,高层次综合从算法或行为描述”处，将英文逗号“,”修改为中文逗号“，”。';
  const { container } = render(<RepairAction instruction={instruction} />);
  expect(container.textContent).toBe(instruction);
  expect([...container.querySelectorAll('.quoted-punctuation')].map(node => node.textContent))
    .toEqual(['为降低FPGA 开发门槛,高层次综合从算法或行为描述', ',', '，']);
});

it('does not style an unmatched opening quotation mark', () => {
  const text = '原文“引号没有结束，保持原样。';
  const { container } = render(<ReportProse text={text} />);
  expect(container.textContent).toBe(text);
  expect(container.querySelector('.quoted-punctuation')).toBeNull();
});
