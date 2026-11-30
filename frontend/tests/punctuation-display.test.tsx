import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { ReportProse } from '../src/i18n/ReportProse';
import { setLocale } from '../src/i18n/locale';
import { FindingsPane, RepairAction } from '../src/components/paperLint/FindingsPane';

const message = '“PGA 开发门槛,高层次综合从算法”中误用了英文逗号“,”，应使用中文逗号“，”。';
const instruction = '在第26页“为降低FPGA 开发门槛,高层次综合从算法或行为描述”处，将英文逗号“,”修改为中文逗号“，”。';
beforeEach(() => setLocale('zh'));
afterEach(cleanup);

it('distinguishes quoted punctuation while preserving every original character and source excerpt', () => {
  const { container } = render(<ReportProse text={message} distinguishPunctuation />);
  expect(container.textContent).toBe(message);
  expect([...container.querySelectorAll('.report-punctuation')].map(node => node.textContent)).toEqual([',', '，']);
  expect(container.querySelector('.report-punctuation-latin')?.textContent?.codePointAt(0)).toBe(0x2c);
  expect(container.querySelector('.report-punctuation-cjk')?.textContent?.codePointAt(0)).toBe(0xff0c);
});

it('leaves unrelated report text unchanged', () => {
  const { container } = render(<ReportProse text={message} />);
  expect(container.textContent).toBe(message);
  expect(container.querySelector('.report-punctuation')).toBeNull();
});

it.each([instruction, '将“,”改为“，”。'])('shows distinct punctuation in saved and structured repair instructions: %s', value => {
  const { container } = render(<RepairAction instruction={value} distinguishPunctuation />);
  expect(container.querySelector('.report-punctuation')).not.toBeNull();
  expect([...container.querySelectorAll('.report-punctuation')].some(node => node.textContent?.includes('，'))).toBe(true);
  if (value === instruction) expect(container.textContent).toBe(value);
});

it('applies the punctuation display to a saved finding and its saved repair without regenerating either', () => {
  const ruleId = 'chinese_english_symbol_mix_check';
  const finding = { finding_id: 'symbol-1', rule_id: ruleId, message, suggestion: '将此处英文逗号“,”改为中文逗号“，”。' };
  const ruleRun = { rule_run_id: 'symbols', rule_id: ruleId, severity: 'warning', execution_status: 'completed', outcome: 'issues_found', findings: [finding] };
  const generate = vi.fn();
  const { container } = render(<FindingsPane findings={[{ key: 'symbol-1', index: 0, finding, ruleRun }] as any}
    rules={[{ rule_id: ruleId, title: '中英文标点符号是否混用' }] as any} activeFindingKey="symbol-1" activeAnchorId={null}
    onFindingClick={vi.fn()} onAnchorClick={vi.fn()} onGenerateRepairSuggestion={generate}
    repairSuggestionByFindingKey={{ 'symbol-1': { status: 'suggested', actions: [{ instruction }] } as any }} />);
  expect(screen.getByRole('article').textContent).toContain(message);
  expect(screen.getByRole('article').textContent).toContain(instruction);
  expect(container.querySelectorAll('.report-punctuation')).toHaveLength(4);
  expect(generate).not.toHaveBeenCalled();
});
