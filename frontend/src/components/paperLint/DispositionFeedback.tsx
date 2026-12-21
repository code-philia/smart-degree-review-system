import { useEffect, useId, useState } from 'react';
import axios from 'axios';
import api from '../../api';
import type { PaperLintRule } from '../../api/paperLint';
import { getLocale } from '../../i18n/locale';
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '../shadcn/dialog';

const tr = (zh: string, en: string) => (getLocale() === 'en' ? en : zh);
export const options = [
  ['modified', '已修改', 'Revised'],
  ['planned', '计划修改', 'Plan to revise'],
  ['retained', '认可但保留原文', 'Valid, keeping original'],
  ['disputed', '认为误报', 'False positive'],
  ['undecided', '暂无法判断', 'Not sure yet'],
] as const;
type Choice = (typeof options)[number][0];
type Answer = { choice: Choice | null; reason: string | null; revision: number };
type Item = Answer & { rule_id: string; finding_id: string; message: string; page_number: number | null };
type Review = { report_id: string; filename: string; created_at: string; items: Item[] };
const path = (id: string) => '/normative/paper-lint/reports/' + encodeURIComponent(id) + '/dispositions';
const key = (rule: string, finding: string) => JSON.stringify([rule, finding]);

export function useDispositions(id?: string) {
  const [review, setReview] = useState<Review>();
  const [error, setError] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [saving, setSaving] = useState<Set<string>>(new Set());
  const [errors, setErrors] = useState<Record<string, string>>({});
  const reload = () => setAttempt((v) => v + 1);
  useEffect(() => {
    if (!id) return;
    setReview(undefined);
    setError(false);
    setErrors({});
    setSaving(new Set());
    const controller = new AbortController();
    api
      .get<Review>(path(id), { signal: controller.signal })
      .then(({ data }) => {
        if (data.report_id !== id || !Array.isArray(data.items)) throw Error();
        if (!controller.signal.aborted) setReview(data);
      })
      .catch(() => {
        if (!controller.signal.aborted) setError(true);
      });
    return () => controller.abort();
  }, [id, attempt]);
  const current = id && review?.report_id === id ? review : undefined;
  const byId = new Map(current?.items.map((item) => [key(item.rule_id, item.finding_id), item]));
  async function save(item: Item, choice: Choice, reason = '') {
    if (!id) return;
    const k = key(item.rule_id, item.finding_id);
    if (saving.has(k)) return;
    setSaving((s) => new Set(s).add(k));
    setErrors((v) => ({ ...v, [k]: '' }));
    try {
      const { data } = await api.put<Answer>(path(id), {
        rule_id: item.rule_id,
        finding_id: item.finding_id,
        revision: item.revision,
        choice,
        reason,
      });
      setReview((old) =>
        old?.report_id === id
          ? {
              ...old,
              items: old.items.map((row) => (key(row.rule_id, row.finding_id) === k ? { ...row, ...data } : row)),
            }
          : old,
      );
    } catch (e) {
      const conflict = axios.isAxiosError(e) && e.response?.status === 409;
      setErrors((v) => ({
        ...v,
        [k]: conflict
          ? tr('其他页面已更新，请重新加载', 'Updated elsewhere. Reload to continue.')
          : tr('未保存，请重试', 'Not saved. Try again.'),
      }));
    } finally {
      setSaving((s) => {
        const next = new Set(s);
        next.delete(k);
        return next;
      });
    }
  }
  return {
    review: current,
    error,
    reload,
    save,
    saving,
    errors,
    lookup: (rule: string, finding: string) => byId.get(key(rule, finding)),
    pending: current?.items.filter((i) => !i.choice).length || 0,
  };
}
type State = ReturnType<typeof useDispositions>;

export function DispositionInput({ item, state }: { item: Item; state: State }) {
  const name = useId();
  const [note, setNote] = useState(item.reason || '');
  const [retry, setRetry] = useState<{ choice: Choice; reason: string }>();
  const k = key(item.rule_id, item.finding_id);
  const busy = state.saving.has(k);
  const error = state.errors[k];
  const send = (choice: Choice, reason = '') => {
    setRetry({ choice, reason });
    void state.save(item, choice, reason);
  };
  return (
    <fieldset
      disabled={busy}
      onClick={(e) => e.stopPropagation()}
      onKeyDown={(e) => e.stopPropagation()}
      className="mt-3 min-w-0 text-sm text-slate-800"
    >
      <legend className="font-semibold">
        {tr('你会如何处理这条检测结果？', 'How will you address this finding?')}{' '}
        <span className="text-xs text-brand-700">{tr('必选', 'Required')}</span>
      </legend>
      <div className="mt-2 flex flex-wrap gap-2">
        {options.map(([id, zh, en]) => (
          <label
            key={id}
            className={`inline-flex cursor-pointer items-center gap-1.5 rounded-lg border px-2.5 py-2 text-xs font-medium ${item.choice === id ? 'border-brand-500 bg-brand-50 text-brand-800' : 'border-slate-200 bg-white hover:border-brand-400'}`}
          >
            <input
              type="radio"
              name={name}
              value={id}
              checked={item.choice === id}
              onChange={() => {
                setNote('');
                send(id);
              }}
              className="accent-blue-700"
            />
            {tr(zh, en)}
          </label>
        ))}
      </div>
      {(item.choice === 'retained' || item.choice === 'disputed') && (
        <div className="mt-2 flex items-center gap-2">
          <input
            aria-label={tr('原因（选填）', 'Reason (optional)')}
            maxLength={300}
            className="min-w-0 flex-1 rounded-lg border bg-white px-3 py-2 text-sm"
            value={note}
            placeholder={tr('原因（选填，请勿填写个人信息）', 'Optional reason, no personal details')}
            onChange={(e) => setNote(e.target.value)}
          />
          <button
            type="button"
            className="text-xs font-semibold text-brand-700 disabled:opacity-50"
            disabled={note.trim() === (item.reason || '')}
            onClick={() => send(item.choice!, note)}
          >
            {tr('保存原因', 'Save reason')}
          </button>
        </div>
      )}
      <div role="status" className="mt-1 text-xs text-slate-500">
        {busy ? (
          tr('正在保存…', 'Saving…')
        ) : error ? (
          <span className="text-red-700">
            {error}{' '}
            {retry && (
              <button type="button" className="underline" onClick={() => send(retry.choice, retry.reason)}>
                {tr('重试', 'Retry')}
              </button>
            )}{' '}
            <button type="button" className="underline" onClick={state.reload}>
              {tr('重新加载', 'Reload')}
            </button>
          </span>
        ) : (item.choice === 'retained' || item.choice === 'disputed') && note.trim() !== (item.reason || '') ? (
          tr('选项已保存，原因尚未保存', 'Response saved. Save your note separately.')
        ) : item.choice ? (
          tr('已保存，可修改', 'Saved. You can change this later.')
        ) : null}
      </div>
    </fieldset>
  );
}

export function DispositionGate({
  reportId,
  rules,
  onCancel,
  onContinue,
}: {
  reportId: string;
  rules: PaperLintRule[];
  onCancel: () => void;
  onContinue: () => void;
}) {
  const state = useDispositions(reportId);
  const { review, pending } = state;
  const [all, setAll] = useState(false);
  // Keep newly answered cards in place while the author works through the list.
  const [initial, setInitial] = useState<Set<string>>();
  useEffect(() => {
    if (!review) setInitial(undefined);
    else if (!initial)
      setInitial(new Set(review.items.filter((i) => !i.choice).map((i) => key(i.rule_id, i.finding_id))));
  }, [review, initial]);
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open) onCancel();
      }}
    >
      <DialogContent className="flex max-h-[88dvh] flex-col gap-4 overflow-hidden sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{tr('上次检测的问题处理情况', 'Feedback on your previous review')}</DialogTitle>
          <DialogDescription>
            {tr(
              '请逐项选择后再提交新论文。尚未确定时可选“暂无法判断”，之后可在历史报告修改。',
              'Choose a response for each finding before submitting. You can select “Not sure yet” and update it later.',
            )}
          </DialogDescription>
        </DialogHeader>
        {review ? (
          <>
            <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
              <a
                className="min-w-0 break-all font-semibold text-brand-700 underline"
                href={'/reports/pdf/' + encodeURIComponent(reportId)}
                target="_blank"
                rel="noopener noreferrer"
              >
                {review.filename} ↗
              </a>
              <span>
                {new Date(review.created_at).toLocaleDateString()} · {tr('已反馈', 'Answered')}{' '}
                {review.items.length - pending}/{review.items.length}
              </span>
              {initial && initial.size < review.items.length && (
                <button type="button" onClick={() => setAll(!all)} className="text-brand-700">
                  {all ? tr('仅看本次待填', 'Show pending list') : tr('查看全部', 'Show all')}
                </button>
              )}
            </div>
            <div className="min-h-0 divide-y overflow-y-auto overscroll-contain pr-2">
              {review.items.map((item, i) => {
                const k = key(item.rule_id, item.finding_id);
                if (!all && initial && !initial.has(k) && !state.errors[k]) return null;
                return (
                  <div className="py-4" key={k}>
                    <h3 className="font-bold text-slate-900">
                      {i + 1}.{' '}
                      {rules.find((r) => r.rule_id === item.rule_id)?.title ||
                        (item.rule_id === 'required_section_completeness_check'
                          ? tr('核心章节完整性', 'Core sections')
                          : item.rule_id)}{' '}
                      {item.page_number ? ' · PDF ' + item.page_number : ''}
                    </h3>
                    <p className="mt-1 whitespace-pre-wrap break-words text-sm text-slate-600">{item.message}</p>
                    <DispositionInput state={state} item={item} />
                  </div>
                );
              })}
            </div>
          </>
        ) : state.error ? (
          <p role="alert">
            {tr('上次报告读取失败。', 'Unable to load your report.')}{' '}
            <button type="button" onClick={state.reload} className="underline">
              {tr('重试', 'Retry')}
            </button>
          </p>
        ) : (
          <p role="status">{tr('正在读取报告…', 'Loading…')}</p>
        )}
        <div className="flex justify-end gap-3 border-t pt-4 text-sm">
          <button type="button" className="rounded-lg border px-4 py-2" onClick={onCancel}>
            {tr('取消', 'Cancel')}
          </button>
          <button
            type="button"
            className="rounded-lg bg-brand-700 px-5 py-2 font-bold text-white disabled:opacity-40"
            disabled={!review || pending > 0 || state.saving.size > 0 || Object.values(state.errors).some(Boolean)}
            onClick={onContinue}
          >
            {tr('继续检测', 'Continue review')}
          </button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
