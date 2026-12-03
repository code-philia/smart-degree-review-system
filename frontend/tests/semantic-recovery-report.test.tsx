import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import type { PaperLintRuleRun } from '../src/api/paperLint';
import { FindingsPane } from '../src/components/paperLint/FindingsPane';
import { genericExecutionWarnings, paperLintPresentation } from '../src/components/paperLint/model';
import { setLocale } from '../src/i18n/locale';
import { buildExportReport, reportBlocks } from '../src/utils/reportExport/model';
import { fixture } from './fixtures/reportExport';

afterEach(() => { cleanup(); setLocale('zh'); });
const cases = [
  ['typo_detection_check', '错别字分块检测未完成：当前系统使用人数较多，API 调用暂时繁忙，请稍后重试。',
    '正文共 96 个分块，已核查 65 个。其余分块尚未核实。', '65 of 96'],
  ['bilingual_abstract_consistency_check', '当前规则暂时无法完成，请稍后重试。',
    '中英文摘要有尚未核实的内容。报告仅列出已核实的结果。', 'could not be verified'],
];
it.each(cases)('shows honest coverage without asking the reader to retry %s', (ruleId, previous, current, english) => {
  const run: PaperLintRuleRun = { rule_id: ruleId, rule_run_id: 'test', execution_status: 'error',
    outcome: 'inconclusive', severity: 'warning', findings: [], message: previous,
    params: { chunk_count: 96, completed_chunk_count: 65 } };
  const report = { ...fixture, result: { ...fixture.result, rule_runs: [run] } };
  const result = paperLintPresentation(report.result);
  expect(result.rule_runs[0].execution_status).toBe('error');
  expect(result.rule_runs[0].message).toBe(current);
  const warnings = genericExecutionWarnings(result.rule_runs);
  expect(warnings[0].reason).toBe(current);
  expect(reportBlocks(buildExportReport(report, [])).map(block => block.text).join(' ')).not.toMatch(/请稍后重试/);
  setLocale('en');
  render(<FindingsPane rules={[]} findings={[]} selectedRuleIds={[ruleId]} ruleRuns={result.rule_runs}
    activeFindingKey={null} activeAnchorId={null} onFindingClick={vi.fn()} onAnchorClick={vi.fn()}
    executionWarnings={warnings} />);
  if (ruleId === 'bilingual_abstract_consistency_check') {
    expect(screen.queryByText(new RegExp(english))).not.toBeInTheDocument();
    expect(screen.getByText('This check failed')).toBeInTheDocument();
  } else {
    expect(screen.getByText(new RegExp(english))).toBeInTheDocument();
  }
  expect(screen.queryByText(/try again later/i)).not.toBeInTheDocument();
  expect(run.message).toBe(previous);
});
