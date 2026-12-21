import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import api from '../api';
import { fetchSupervisionRules } from '../api/supervision';
import { formatChinaDateTime } from '../utils/dateTime';
import { options } from '../components/paperLint/DispositionFeedback';

const labels: Record<string, string> = Object.fromEntries([
  ...options.map(([k, v]) => [k, v]),
  ['unanswered', '未填写'],
]);
const levels: Record<string, string> = { error: '严重', warning: '警告', info: '提示' };
type Count = { rule_id: string; status: string; count: number };
type Row = {
  report_id: string;
  rule_id: string;
  finding_id: string;
  page_number: number | null;
  severity: string;
  choice: string | null;
  reason: string | null;
  created_at: string;
  updated_at: string | null;
};
type Data = { summary: Count[]; items: Row[]; page: number };

function ratio(n: number, d: number) {
  return d ? ((100 * n) / d).toFixed(1) + '% (' + n + '/' + d + ')' : '暂无数据';
}

function FindingHistory({ row }: { row: Row }) {
  const [open, setOpen] = useState(false);
  const [detail, setDetail] = useState<{
    message?: string;
    events: { choice: string; reason?: string; created_at: string }[];
  }>();
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!open) return;
    const c = new AbortController();
    setFailed(false);
    setDetail(undefined);
    api
      .get('/supervision/dispositions/' + encodeURIComponent(row.report_id) + '/history', {
        params: { rule: row.rule_id, finding: row.finding_id },
        signal: c.signal,
      })
      .then((r) => {
        if (!c.signal.aborted) setDetail(r.data);
      })
      .catch(() => {
        if (!c.signal.aborted) setFailed(true);
      });
    return () => c.abort();
  }, [open, row]);
  return (
    <>
      <button className="text-blue-700" aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? '收起' : '问题及改选记录'}
      </button>
      {open && (
        <div className="w-64 whitespace-pre-wrap break-words py-2 text-xs">
          {failed ? (
            '加载失败，请重新打开'
          ) : detail ? (
            <>
              <p className="font-medium">{detail.message}</p>
              {detail.events.length === 0
                ? '暂无记录'
                : detail.events.map((event, i) => (
                    <p key={i} className="mt-2">
                      {formatChinaDateTime(event.created_at)} · {labels[event.choice]} {event.reason}
                    </p>
                  ))}
            </>
          ) : (
            '正在加载…'
          )}
        </div>
      )}
    </>
  );
}

export function DispositionOverview({ refreshKey }: { refreshKey: unknown }) {
  const [open, setOpen] = useState(false);
  const [rules, setRules] = useState<Record<string, string>>({});
  const [params, setParams] = useState({ page: 1, date: '', rule: '', status: '', severity: '', reason: '' });
  const [data, setData] = useState<Data>();
  const [failed, setFailed] = useState(false);
  const [search, setSearch] = useState('');
  useEffect(() => {
    if (!open) return;
    const c = new AbortController();
    fetchSupervisionRules(c.signal)
      .then((rows) => {
        if (!c.signal.aborted) setRules(Object.fromEntries(rows.map((r) => [r.rule_id, r.title])));
      })
      .catch(() => {});
    return () => c.abort();
  }, [open]);
  useEffect(() => {
    if (!open) return;
    const c = new AbortController();
    setFailed(false);
    setData(undefined);
    api
      .get<Data>('/supervision/dispositions', { params, signal: c.signal })
      .then((r) => {
        if (!c.signal.aborted) setData(r.data);
      })
      .catch(() => {
        if (!c.signal.aborted) setFailed(true);
      });
    return () => c.abort();
  }, [open, params, refreshKey]);
  const counts: Record<string, number> = Object.fromEntries(Object.keys(labels).map((k) => [k, 0]));
  for (const v of data?.summary || []) counts[v.status] += v.count;
  const total = Object.values(counts).reduce((a, b) => a + b, 0);
  const answered = total - counts.unanswered;
  const decided = answered - counts.undecided;
  const stats = [
    ['反馈填写率', ratio(answered, total)],
    ['问题认可率', ratio(decided - counts.disputed, decided)],
    ['实际修改率', ratio(counts.modified, decided)],
    ['修改意向率', ratio(counts.modified + counts.planned, decided)],
    ['误报反馈率', ratio(counts.disputed, decided)],
  ];
  function exportTotals() {
    const csv = [
      ['规则', '处理情况', '数量'],
      ...(data?.summary || []).map((row) => [rules[row.rule_id] || row.rule_id, labels[row.status], String(row.count)]),
    ]
      .map((row) => row.map((value) => '"' + value.replace(/^[=+@-]/, "'$&").replaceAll('"', '""') + '"').join(','))
      .join('\r\n');
    const link = document.createElement('a');
    link.href = URL.createObjectURL(new Blob(['\uFEFF', csv], { type: 'text/csv;charset=utf-8' }));
    link.download = '问题处理汇总.csv';
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  }
  function filter(k: string, value: string) {
    setParams((p) => ({ ...p, page: 1, [k]: value }));
  }
  return (
    <section className="sup-panel mb-5">
      <div className="sup-panel-heading">
        <div>
          <h2 className="font-bold">检测问题处理情况</h2>
          <p>按问题统计作者的最新选择，未填写与暂无法判断不纳入已决定样本。</p>
        </div>
        <button className="font-semibold text-blue-700" aria-expanded={open} onClick={() => setOpen(!open)}>
          {open ? '收起' : '查看统计'}
        </button>
      </div>
      {open && (
        <div className="space-y-4 p-5 text-sm">
          <div className="flex flex-wrap gap-2">
            <input
              aria-label="报告生成日期"
              type="date"
              className="rounded-lg border p-2"
              value={params.date}
              onChange={(e) => filter('date', e.target.value)}
            />
            {(
              [
                ['rule', '全部规则', rules],
                ['severity', '全部级别', levels],
                ['status', '全部状态', labels],
              ] as const
            ).map(([k, title, map]) => (
              <select
                key={k}
                className="max-w-full rounded-lg border p-2"
                aria-label={title}
                value={params[k]}
                onChange={(e) => filter(k, e.target.value)}
              >
                <option value="">{title}</option>
                {Object.entries(map).map(([key, v]) => (
                  <option value={key} key={key}>
                    {v}
                  </option>
                ))}
              </select>
            ))}
            <form
              className="flex gap-2"
              onSubmit={(e) => {
                e.preventDefault();
                filter('reason', search.trim());
              }}
            >
              <input
                aria-label="反馈原因关键词"
                className="rounded-lg border p-2"
                maxLength={80}
                placeholder="反馈原因关键词"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
              <button>查询</button>
            </form>
            <button disabled={!total} className="ml-auto text-blue-700 disabled:opacity-50" onClick={exportTotals}>
              导出脱敏汇总
            </button>
          </div>
          {failed ? (
            <p role="alert">
              读取失败，<button onClick={() => setParams({ ...params })}>请重试</button>
            </p>
          ) : !data ? (
            <p>加载中…</p>
          ) : (
            <>
              <div className="flex flex-wrap gap-x-5 gap-y-2 text-slate-600">
                <b>
                  共 {total} 条 · 已决定 {decided} 条
                </b>
                {Object.entries(counts).map(([k, v]) => (
                  <span key={k}>
                    {labels[k]} {v}
                  </span>
                ))}
              </div>
              <div className="grid grid-cols-2 gap-3 rounded-xl bg-slate-50 p-4 lg:grid-cols-5">
                {stats.map(([label, value]) => (
                  <div key={label}>
                    {label}
                    <strong className="mt-1 block tabular-nums">{value}</strong>
                  </div>
                ))}
              </div>
              <div className="sup-table-scroll">
                <table className="sup-table">
                  <thead>
                    <tr>
                      {['报告时间', '规则及位置', '级别', '处理情况', '原因', '更新时间', '详情'].map((v) => (
                        <th key={v}>{v}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {data.items.map((row) => (
                      <tr key={JSON.stringify([row.report_id, row.rule_id, row.finding_id])}>
                        <td>{formatChinaDateTime(row.created_at)}</td>
                        <td>
                          {rules[row.rule_id] || row.rule_id}
                          {row.page_number ? ' · 第 ' + row.page_number + ' 页' : ''}
                          <div>
                            <FindingHistory row={row} />
                          </div>
                        </td>
                        <td>{levels[row.severity]}</td>
                        <td>{labels[row.choice || 'unanswered']}</td>
                        <td className="max-w-64 whitespace-pre-wrap break-all">{row.reason || '—'}</td>
                        <td>{row.updated_at ? formatChinaDateTime(row.updated_at) : '—'}</td>
                        <td>
                          <Link className="text-blue-700" to={'/admin/reports/' + encodeURIComponent(row.report_id)}>
                            查看报告
                          </Link>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <div className="flex justify-end gap-4">
                <button disabled={params.page === 1} onClick={() => setParams({ ...params, page: params.page - 1 })}>
                  上一页
                </button>
                {params.page}
                <button
                  disabled={params.page * 25 >= total}
                  onClick={() => setParams({ ...params, page: params.page + 1 })}
                >
                  下一页
                </button>
              </div>
            </>
          )}
        </div>
      )}
    </section>
  );
}
