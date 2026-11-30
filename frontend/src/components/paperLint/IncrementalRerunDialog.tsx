import axios from 'axios';
import { preserveText } from "../../i18n/jsx-runtime";
import { useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { RotateCw, LoaderCircle } from 'lucide-react';
import { rerunPaperLintReport, type PaperLintRule, type PaperLintRunResponse } from '../../api/paperLint';
import { Button } from '../shadcn/button';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from '../shadcn/dialog';
import { DailyQuotaHint } from './DailyQuotaHint';
import { usePaperLintDailyQuota } from '../../hooks/usePaperLintDailyQuota';
import { REVIEW_ROUTES } from '../../nav/reviewRoutes';
import { useAuthSession } from '../../auth/AuthSessionProvider';
import { usePaperLintActivity } from '../../hooks/usePaperLintActivity';
import { isRetiredPaperLintRule } from '../../../../shared/paper-lint-rule-policy.mjs';

type Props = { report: PaperLintRunResponse; rules: PaperLintRule[]; initiallyOpen?: boolean };
export function IncrementalRerunDialog({ report, rules, initiallyOpen = false }: Props) {
  rules = rules.filter(rule => !isRetiredPaperLintRule(rule.rule_id));
  const selectedRuleIds = report.selected_rule_ids.filter(id => !isRetiredPaperLintRule(id));
  const navigate = useNavigate();
  const { user } = useAuthSession();
  const currentOwner = useRef(user?.id); currentOwner.current = user?.id;
  const [open, setOpen] = useState(initiallyOpen);
  const [extraIds, setExtraIds] = useState<string[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const activity = usePaperLintActivity(open ? user?.id : undefined);
  const busyMessage = '您已有一篇论文正在上传、排队或检测，请等待当前任务结束后再提交。';
  const dailyQuota = usePaperLintDailyQuota(open ? `rerun:${report.id}` : null, submitting);
  const [error, setError] = useState<string | null>(null);
  const requestId = useRef<string | null>(null);
  const accountBusy = Boolean(activity.activity?.busy && !(requestId.current && activity.activity.active_job?.request_id === requestId.current));
  const [recoverableRequestId, setRecoverableRequestId] = useState<string | null>(null);
  const names = new Map(rules.map(rule => [rule.rule_id, rule.title]));
  const successful = new Set(report.result.rule_runs.filter(run => run.execution_status === 'completed' && run.outcome !== 'inconclusive').map(run => run.rule_id));
  const retryIds = selectedRuleIds.filter(id => !successful.has(id));
  const available = rules.filter(rule => rule.available && !selectedRuleIds.includes(rule.rule_id));
  const count = retryIds.length + extraIds.length;
  async function submit() {
    if (!count || submitting) return;
    setSubmitting(true); setError(null);
    requestId.current ||= typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
      ? crypto.randomUUID() : `rerun-${Date.now()}-${Math.random().toString(36).slice(2)}`;
    try {
      const owner = user?.id;
      const current = await activity.refresh();
      if (owner !== currentOwner.current) return;
      if (!current) throw new Error('连接异常，正在确认任务状态');
      const recoveringOwnJob = current.busy && current.active_job?.request_id === requestId.current;
      if (current.busy && !recoveringOwnJob) throw new Error(busyMessage);
      const job = recoveringOwnJob ? current.active_job! : await rerunPaperLintReport(report.id, extraIds, requestId.current);
      if (!job.user_id) throw new Error('任务已提交，请从论文上传页恢复查看');
      localStorage.setItem(`paper-lint-active-job:${job.user_id}`, JSON.stringify({
        jobId: job.job_id, requestId: requestId.current, filename: job.source_filename || report.source_filename,
        selectedRuleIds: job.selected_rule_ids || [...selectedRuleIds, ...extraIds],
      }));
      navigate(REVIEW_ROUTES.upload);
    } catch (cause) {
      const message = (cause as {response?: {data?: {message?: string}}})?.response?.data?.message;
      setRecoverableRequestId(axios.isAxiosError(cause) && (!cause.response || cause.response.status >= 500) ? requestId.current : null);
      setError(message || (cause instanceof Error ? cause.message : '增量补跑提交失败，请重试'));
      void dailyQuota.refresh();
      void activity.refresh();
    }
    finally { setSubmitting(false); }
  }
  return <Dialog open={open} onOpenChange={next => { if (!submitting) setOpen(next); }}>
    <DialogTrigger asChild><Button variant="outline" size="sm"><RotateCw className="size-4" />增量补跑</Button></DialogTrigger>
    <DialogContent data-i18n-rerun="" className="top-[50dvh] left-[50vw] max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-xl">
      <DialogHeader><DialogTitle>基于历史报告增量补跑</DialogTitle><DialogDescription>
        复用原上传论文和已完成结果，只补跑新增、失败或未能判定的规则。生成新报告，原报告保持不变。
      </DialogDescription></DialogHeader>
      <p className="break-all rounded-xl bg-slate-50 px-4 py-3 text-sm text-slate-700">{preserveText(report.source_filename)}</p>
      <div className="max-h-80 space-y-2 overflow-y-auto">
        {selectedRuleIds.map(id => <div key={id} className="flex items-center justify-between gap-3 rounded-lg border border-slate-100 px-3 py-2 text-sm">
          <span>{names.get(id) || id}</span><span className={`shrink-0 text-xs font-medium ${successful.has(id) ? 'text-emerald-700' : 'text-amber-700'}`}>
            {successful.has(id) ? '复用已完成结果' : '本次补跑'}
          </span>
        </div>)}
        {available.map(rule => <label key={rule.rule_id} className="flex cursor-pointer items-start gap-3 rounded-lg border border-slate-200 px-3 py-3 text-sm hover:bg-slate-50">
          <input type="checkbox" className="mt-0.5 size-4 shrink-0 accent-brand-600" checked={extraIds.includes(rule.rule_id)} disabled={submitting}
            onChange={event => { setExtraIds(ids => event.target.checked ? [...ids, rule.rule_id] : ids.filter(id => id !== rule.rule_id)); requestId.current = null; }} />
          <span>{rule.title}<span className="ml-2 text-xs text-slate-400">新增规则</span></span>
        </label>)}
      </div>
      {!count ? <p className="text-xs leading-6 text-slate-500">已有规则均已完成，请勾选新增规则后补跑。</p> : null}
      {accountBusy && !error ? <p role="status" className="rounded-lg border border-brand-100 bg-brand-50 p-3 text-sm text-brand-700">{busyMessage}</p> : null}
      {error ? <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{error}</p> : null}
      <div className="flex flex-wrap items-center justify-end gap-x-4 gap-y-3">
      <DailyQuotaHint quota={dailyQuota.quota} unavailable={dailyQuota.error} onRetry={() => void dailyQuota.refresh()} />
      <Button disabled={!count || submitting || accountBusy || (dailyQuota.quota?.limited && dailyQuota.quota.remaining === 0 && !(recoverableRequestId && recoverableRequestId === requestId.current))} onClick={() => void submit()}>
        {submitting ? <LoaderCircle className="size-4 animate-spin" /> : <RotateCw className="size-4" />}
        {submitting ? '正在加入队列…' : `开始增量检测（${count} 项）`}
      </Button>
      </div>
    </DialogContent>
  </Dialog>;
}
