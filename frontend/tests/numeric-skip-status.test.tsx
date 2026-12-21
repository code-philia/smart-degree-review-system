import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import type { PaperLintRule, PaperLintRuleRun } from '../src/api/paperLint';
import { FindingsPane } from '../src/components/paperLint/FindingsPane';
import { numericExecutionWarnings, partialNumericCoverage } from '../src/components/paperLint/model';
import { buildExportReport } from '../src/utils/reportExport/model';
import { fixture } from './fixtures/reportExport';

const rule = { rule_id: 'abstract_numeric_consistency_check', title: '论点论据一致性检测' } as PaperLintRule;
const results = Array.from({ length: 5 }, (_, i) => ({ declaration_id: 'd' + i, status: 'consistent' }));
const run: PaperLintRuleRun = {
  rule_id: rule.rule_id, rule_run_id: 'partial', severity: 'warning',
  execution_status: 'completed', outcome: 'inconclusive', findings: [],
  params: {
    numeric_results: results,
    coverage: { expected: 6, returned_valid: 5, complete: false },
    // A rejected extraction candidate is not an additional declared claim.
    skipped_candidates: [{ index: 3 }, { declaration_id: 'd5' }],
    validation_errors: [],
  },
};

it('shows the completed check and its actual coverage without an incomplete badge', async () => {
  render(<FindingsPane rules={[rule]} selectedRuleIds={[rule.rule_id]} ruleRuns={[run]} findings={[]}
    executionWarnings={numericExecutionWarnings(run)} activeFindingKey={null} activeAnchorId={null}
    onFindingClick={vi.fn()} onAnchorClick={vi.fn()} />);
  const filter = screen.getByRole('combobox');
  expect(filter).not.toHaveTextContent('未完成检测');
  fireEvent.keyDown(filter, { key: 'ArrowDown' });
  const option = within(await screen.findByRole('listbox')).getByRole('option', { name: /论点论据一致性检测，问题总数 0 处/ });
  act(() => { option.focus(); fireEvent.keyDown(option, { key: 'Enter' }); });
  expect(screen.getByText('检测完成')).toBeVisible();
  expect(screen.getByText('共识别 6 条数值声明，已核验的 5 条均与正文一致，另有 1 条未核实。')).toBeVisible();
  expect(numericExecutionWarnings(run)).toHaveLength(0);
});

it('keeps the stored outcome while exporting the completed check without claiming a full pass', () => {
  const report = { ...fixture, selected_rule_ids: [rule.rule_id], result: {
    ...fixture.result, rule_runs: [run],
    summary: { ...fixture.result.summary, finding_count: 0, issue_rule_count: 0, warning_finding_count: 0 },
  } };
  const exported = buildExportReport(report, [rule], null);
  expect(exported.rules[0]).toMatchObject({ status: '检测完成', outcome: 'inconclusive' });
  expect(exported.conclusion).toBe('检测完成，已核验的数值声明均与正文一致。');
  expect(exported.findings).toHaveLength(0);
});

it('preserves exceptions, actual disagreements, unrelated rules and zero coverage', () => {
  for (const params of [{ failure: { error_type: 'URLError' } }, { validation_errors: [{ declaration_id: 'd1' }] },
    { incomplete_coverage: { stage: 'structure_locator' } }, { preconditions: [{ id: 'abstract_numeric', passed: false }] }]) {
    const failed = { ...run, params: { ...run.params, ...params } };
    expect(partialNumericCoverage(failed)).toBeNull();
    expect(numericExecutionWarnings(failed)).not.toHaveLength(0);
  }
  expect(partialNumericCoverage({ ...run, execution_status: 'error' })).toBeNull();
  expect(partialNumericCoverage({ ...run, rule_id: 'typo_detection_check' })).toBeNull();
  expect(partialNumericCoverage({ ...run, outcome: 'issues_found' })).toBeNull();
  expect(partialNumericCoverage({ ...run, params: { ...run.params, numeric_results: [],
    coverage: { expected: 6, returned_valid: 0, complete: false } } })).toBeNull();
  expect(partialNumericCoverage({ ...run, params: { ...run.params,
    numeric_results: [{ status: 'inconsistent' }, ...results.slice(1)] } })).toBeNull();
});
