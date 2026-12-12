import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import type { PaperLintRuleRun } from '../src/api/paperLint';
import { FindingsPane } from '../src/components/paperLint/FindingsPane';
import { flattenPaperLintFindings, genericExecutionWarnings, paperLintPresentation } from '../src/components/paperLint/model';
import { fixture } from './fixtures/reportExport';

const id = 'bilingual_abstract_consistency_check';
it.each([false, true])('shows a review status without a separate coverage notice (valid finding=%s)', async valid => {
  const run: PaperLintRuleRun = {
    rule_id: id, rule_run_id: 'abstract-partial', severity: 'warning', execution_status: 'completed',
    outcome: valid ? 'issues_found' : 'inconclusive',
    message: '摘要对照已完成，部分候选的证据暂未核实。已保留核实通过的结果；可稍后重新检测。',
    params: { validation_incomplete: true, validation_diagnostics: [{ reason: 'invalid source evidence' }] },
    findings: valid ? [{ finding_id: 'verified', rule_id: id, message: '英文摘要遗漏了独立研究结论。' }] : [],
  };
  const warnings = genericExecutionWarnings([run]);
  expect(warnings).toEqual([]);
  const result = paperLintPresentation({ ...fixture.result, rule_runs: [run] });
  expect(result.summary.execution_warning_count).toBe(0);
  expect(result.summary.finding_count).toBe(valid ? 1 : 0);
  render(<FindingsPane rules={[{ rule_id: id, title: '中英文摘要内容一致性' }]} selectedRuleIds={[id]}
    ruleRuns={result.rule_runs} findings={flattenPaperLintFindings(result)} executionWarnings={warnings}
    activeFindingKey={null} activeAnchorId={null} onFindingClick={vi.fn()} onAnchorClick={vi.fn()} />);
  expect(screen.queryByText(/中英文摘要有尚未核实的内容|部分候选的证据暂未核实/)).not.toBeInTheDocument();
  expect(screen.queryByRole('status')).not.toBeInTheDocument();
  expect(screen.queryByText(/invalid source evidence/)).not.toBeInTheDocument();
  expect(screen.queryByText('本规则未检测出问题')).not.toBeInTheDocument();
  if (valid) expect(screen.getByText('英文摘要遗漏了独立研究结论。')).toBeInTheDocument();
  const filter = screen.getByRole('combobox');
  fireEvent.keyDown(filter, { key: 'ArrowDown' });
  const option = within(await screen.findByRole('listbox')).getByRole('option', { name: /^中英文摘要内容一致性，.*未完成检测$/ });
  expect(within(option).getByTitle('未完成检测')).toBeVisible();
  act(() => { option.focus(); fireEvent.keyDown(option, { key: 'Enter' }); });
  expect(within(filter).getByTitle('未完成检测')).toBeVisible();
  expect(genericExecutionWarnings([{ ...run, execution_status: 'error' }])).toHaveLength(1);
});
