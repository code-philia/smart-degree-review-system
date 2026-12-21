import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import api from '../src/api';
import { DispositionGate } from '../src/components/paperLint/DispositionFeedback';
import { DispositionOverview } from '../src/supervision/DispositionOverview';

vi.mock('../src/api/supervision', () => ({ fetchSupervisionRules: async () => [] }));
afterEach(() => vi.restoreAllMocks());
const data = {
  report_id: 'r1',
  filename: 'demo.pdf',
  created_at: '2026-01-01',
  items: [
    { finding_id: 'a', rule_id: 'r', message: 'first issue', choice: 'modified', revision: 1 },
    { finding_id: 'b', rule_id: 'r', message: 'second issue', choice: null, revision: 0 },
  ],
};
function gate() {
  const onContinue = vi.fn(),
    onCancel = vi.fn();
  render(<DispositionGate reportId="r1" rules={[]} onCancel={onCancel} onContinue={onContinue} />);
  return { onContinue, onCancel };
}
it('keeps previous answers, requires an explicit choice and permits undecided after a successful retry', async () => {
  vi.spyOn(api, 'get').mockResolvedValue({ data });
  const save = vi
    .spyOn(api, 'put')
    .mockRejectedValueOnce(new Error('offline'))
    .mockResolvedValue({ data: { choice: 'undecided', revision: 1 } });
  const { onContinue } = gate();
  await screen.findByText('second issue');
  await waitFor(() => expect(screen.queryByText('first issue')).toBeNull());
  const next = screen.getByRole('button', { name: '继续检测' });
  expect(next).toBeDisabled();
  expect(screen.getAllByRole('radio')).toHaveLength(5);
  expect(screen.queryByRole('radio', { checked: true })).toBeNull();
  fireEvent.click(screen.getByRole('radio', { name: '暂无法判断' }));
  const retry = await screen.findByRole('button', { name: '重试' });
  expect(next).toBeDisabled();
  fireEvent.click(retry);
  await waitFor(() => expect(next).toBeEnabled());
  expect(save).toHaveBeenCalledWith('/normative/paper-lint/reports/r1/dispositions', {
    rule_id: 'r',
    finding_id: 'b',
    revision: 0,
    choice: 'undecided',
    reason: '',
  });
  fireEvent.click(next);
  expect(onContinue).toHaveBeenCalledTimes(1);
});
it('allows cancellation without submitting, and a conflicting write needs a reload', async () => {
  vi.spyOn(api, 'get').mockResolvedValue({ data });
  vi.spyOn(api, 'put').mockRejectedValue({ isAxiosError: true, response: { status: 409 } });
  const { onContinue, onCancel } = gate();
  await screen.findByText('second issue');
  fireEvent.click(screen.getAllByRole('radio', { name: '认为误报' }).at(-1)!);
  await screen.findByText(/其他页面已更新/);
  expect(screen.getByRole('button', { name: '继续检测' })).toBeDisabled();
  fireEvent.click(screen.getByRole('button', { name: '取消' }));
  expect(onCancel).toHaveBeenCalledOnce();
  expect(onContinue).not.toHaveBeenCalled();
});
it('computes separate response, revision, intent and dispute rates using decided findings', async () => {
  const summary = Object.entries({
    modified: 30,
    planned: 20,
    retained: 10,
    disputed: 15,
    undecided: 10,
    unanswered: 15,
  }).map(([status, count]) => ({ rule_id: 'r', status, count }));
  vi.spyOn(api, 'get').mockResolvedValue({ data: { summary, items: [], page: 1 } });
  render(
    <MemoryRouter>
      <DispositionOverview refreshKey={1} />
    </MemoryRouter>,
  );
  fireEvent.click(screen.getByText('查看统计'));
  await screen.findByText('85.0% (85/100)');
  for (const text of ['80.0% (60/75)', '40.0% (30/75)', '66.7% (50/75)', '20.0% (15/75)'])
    expect(screen.getByText(text)).toBeInTheDocument();
});
