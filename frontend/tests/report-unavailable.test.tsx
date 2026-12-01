import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Link, MemoryRouter, Route, Routes } from 'react-router-dom';
import { AxiosError, AxiosHeaders } from 'axios';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import PaperLintReportPage from '../src/pages/PaperLintReportPage';
import { fetchPaperLintReport, fetchPaperLintDocumentMetrics, fetchReviewPilotPaperLintRules, type PaperLintRunResponse } from '../src/api/paperLint';
import { setLocale } from '../src/i18n/locale';

vi.mock('../src/auth/AuthSessionProvider', () => ({ useAuthSession: () => ({ status: 'authenticated', user: { id: 'student01' } }) }));
vi.mock('../src/api/paperLint', async () => ({ ...await vi.importActual('../src/api/paperLint'), fetchPaperLintReport: vi.fn(), fetchPaperLintDocumentMetrics: vi.fn(), fetchReviewPilotPaperLintRules: vi.fn() }));
vi.mock('../src/components/paperLint/Workspace', () => ({ PaperLintWorkspace: () => <div>PDF viewer</div> }));

const copy = '当前账号下找不到该报告，请从历史报告重新打开。';
const summary = { rule_count: 0, completed_rule_count: 0, unsupported_rule_count: 0, error_rule_count: 0, issue_rule_count: 0, finding_count: 0, error_finding_count: 0, warning_finding_count: 0, info_finding_count: 0, derived_rule_count: 0 };
const saved: PaperLintRunResponse = { id: 'available-report', source_filename: '仍然存在的论文.pdf', selected_rule_ids: [], created_at: '2026-12-01T02:00:00Z', summary: { ...summary, ruleset_label: '当前规则' }, result: { type: 'paper_lint', ruleset: { id: 'test', name: '规则', version_number: 1, version_label: '当前规则' }, summary, rule_runs: [] } };
function httpError(status: number, message = '未找到该审查报告') {
  return new AxiosError(message, 'ERR_BAD_REQUEST', undefined, undefined, { status, statusText: 'Error', data: { message }, headers: {}, config: { headers: new AxiosHeaders() } });
}
beforeEach(() => {
  vi.clearAllMocks(); setLocale('zh');
  vi.mocked(fetchPaperLintReport).mockRejectedValue(httpError(404));
  vi.mocked(fetchPaperLintDocumentMetrics).mockRejectedValue(httpError(404));
  vi.mocked(fetchReviewPilotPaperLintRules).mockResolvedValue({ engine: 'sjtu-local', mode: 'pdf_lint', semantic_model: 'test', rules: [] });
});
afterEach(() => act(() => setLocale('zh')));
function show() {
  return render(<MemoryRouter initialEntries={['/reports/pdf/missing-report']}>
    <Link to="/reports/pdf/available-report">切换可用报告</Link>
    <Routes>
      <Route path="/reports/pdf/:reportId" element={<PaperLintReportPage mode="thirty" />} />
      <Route path="/reports" element={<h1>历史报告列表</h1>} />
      <Route path="/paper-upload" element={<h1>上传论文入口</h1>} />
    </Routes>
  </MemoryRouter>);
}
it.each([['返回历史报告', '/reports', '历史报告列表'], ['上传论文', '/paper-upload', '上传论文入口']])('HTTP 404 provides the working %s recovery link', async (name, destination, heading) => {
  const user = userEvent.setup(); show();
  expect(await screen.findByText(copy)).toBeInTheDocument();
  expect(screen.getByRole('heading', { name: '报告暂不可用' })).toBeInTheDocument();
  const link = screen.getByRole('link', { name, exact: true });
  expect(link).toHaveAttribute('href', destination); await user.click(link);
  expect(await screen.findByRole('heading', { name: heading })).toBeInTheDocument();
});
it.each([401, 403, 500])('preserves HTTP %s errors even when their text resembles not found', async status => {
  vi.mocked(fetchPaperLintReport).mockRejectedValue(httpError(status)); show();
  expect(await screen.findByText('未找到该审查报告')).toBeInTheDocument();
  expect(screen.queryByText(copy)).not.toBeInTheDocument();
  expect(screen.queryByRole('link', { name: '返回历史报告' })).not.toBeInTheDocument();
});
it('preserves a network error without claiming that the report is missing', async () => {
  vi.mocked(fetchPaperLintReport).mockRejectedValue(new AxiosError('Network Error', 'ERR_NETWORK')); show();
  expect(await screen.findByText('Network Error')).toBeInTheDocument(); expect(screen.queryByText(copy)).not.toBeInTheDocument();
});
it('continues rendering a valid report normally', async () => {
  vi.mocked(fetchPaperLintReport).mockResolvedValue(saved); show();
  expect(await screen.findByRole('heading', { name: saved.source_filename })).toBeInTheDocument(); expect(screen.queryByText(copy)).not.toBeInTheDocument();
});
it('clears the not-found state when navigating to an existing report', async () => {
  vi.mocked(fetchPaperLintReport).mockImplementation(id => id === saved.id ? Promise.resolve(saved) : Promise.reject(httpError(404)));
  const user = userEvent.setup(); show(); await screen.findByText(copy);
  await user.click(screen.getByRole('link', { name: '切换可用报告' }));
  expect(await screen.findByRole('heading', { name: saved.source_filename })).toBeInTheDocument(); expect(screen.queryByText(copy)).not.toBeInTheDocument();
});
it('renders translated not-found copy for the English interface', async () => {
  setLocale('en'); show();
  expect(await screen.findByText('This report is unavailable for the current account. Open it again from your report history.')).toBeInTheDocument();
  expect(screen.queryByText(copy)).not.toBeInTheDocument();
});
