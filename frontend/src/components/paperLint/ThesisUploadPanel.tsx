import { CreditBalance, CreditEstimate, CreditPrice, CreditAbout, CreditInsufficientNotice, creditAllowsRules, isCreditInsufficient } from './PaperLintCredit';
import { preserveText } from "../../i18n/jsx-runtime";
import { ArrowRight, Check, ChevronDown, FileText, FlaskConical, LoaderCircle, ShieldCheck, Square, Upload, X } from 'lucide-react';
import { useEffect, useId, useRef, useState, type CSSProperties } from 'react';
import { DetectionPageHeader } from './DetectionPageHeader';
import type { PaperLintRule } from '../../api/paperLint';
import { Button } from '../ui';
import type { PaperLintCredit } from '../../api/paperLint';
import {DetectionWaitNotice} from './DetectionWaitNotice';
import type {PaperLintEta} from '../../api/paperLint';
import { REFERENCE_RULE_ID, type ReferenceKeyAccess } from '../../hooks/useReferenceKeyAccess';
import { ReferenceKeyNotice } from './ReferenceKeyNotice';
import { isRetiredPaperLintRule } from '../../../../shared/paper-lint-rule-policy.mjs';
import { ModelSelector } from './ModelSelector';
import type { PaperLintModelProvider, PaperLintModelOption } from '../../api/paperLint';

type Props = {
  modelProvider?: PaperLintModelProvider;
  modelOptions?: PaperLintModelOption[];
  modelLocked?: boolean;
  onModelChange?: (provider: PaperLintModelProvider) => void;
  accountBlocked?: boolean;
  referenceAccess?: ReferenceKeyAccess;
  onConfigureReferenceKey?: () => void;
  onRefreshReferenceAccess?: () => void;
  credit?: PaperLintCredit | null;
  quotaRetryAllowed?: boolean;
  creditUnavailable?: boolean;
  onRefreshCredit?: () => void;
  eta?:PaperLintEta|null;
  rules: PaperLintRule[];
  selectedRuleIds: string[];
  onSelectionChange: (ids: string[]) => void;
  file: File | null;
  onChooseFile: (file: File | null) => void;
  catalogLoading: boolean;
  catalogReady: boolean;
  catalogError: string | null;
  onReloadCatalog: () => void;
  running: boolean;
  stopping: boolean;
  stopped: boolean;
  canStop: boolean;
  onStop: () => void;
  onStart: () => void;
  error: string | null;
  uploadPercent: number | null;
  jobStatus: 'pending' | 'running' | null;
  jobProgress: { completed: number; total: number } | null;
  activeFilename: string | null;
  queuePosition?: number | null;
};

const NUMERIC_RULE = 'abstract_numeric_consistency_check';
const GROUPS = ['格式规范', '内容规范', '论文逻辑审查'] as const;
const CONTENT_ORDER = ['typo_detection_check', 'bilingual_abstract_consistency_check',
  'bilingual_keywords_correspondence_check', 'chinese_english_symbol_mix_check', 'reference_verification_check', 'sjtu_rule_32'];
function ruleGroup(id: string) {
  if (id === NUMERIC_RULE) return '论文逻辑审查';
  if (['typo_detection_check', 'bilingual_abstract_consistency_check', 'reference_verification_check', 'sjtu_rule_32',
    'chinese_english_symbol_mix_check', 'bilingual_keywords_correspondence_check'].includes(id)) return '内容规范';
  return '格式规范';
}

function DetectionProgress({
  uploadPercent,
  jobStatus,
  jobProgress,
  activeFilename,
  queuePosition,
  eta,
}: Pick<Props, 'uploadPercent' | 'jobStatus' | 'jobProgress' | 'activeFilename' | 'queuePosition'|'eta'>) {
  const uploading = uploadPercent !== null;
  const phase = uploading ? 0 : jobStatus === 'running' ? 2 : 1;
  const stages = ['正在上传', '排队等待', '开始检测', '检测完成'];
  const rulePercent = jobStatus === 'running' && jobProgress && jobProgress.total > 0
    ? Math.round(Math.max(0, Math.min(1, jobProgress.completed / jobProgress.total)) * 100)
    : null;
  const percent = uploading ? Math.max(0, Math.min(100, uploadPercent)) : rulePercent;
  const text = uploading ? `正在上传，${percent}%`
    : rulePercent !== null ? `规则完成进度，${jobProgress!.completed} / ${jobProgress!.total} 项，${rulePercent}%`
    : stages[phase];
  const circumference = 2 * Math.PI * 42;
  return (
    <section aria-label="检测任务状态" className="overflow-hidden rounded-2xl border border-[#d7e3f5] bg-white p-6 shadow-[0_10px_30px_-22px_rgba(27,53,89,.18)] sm:px-6 sm:py-8">
      <div className="flex flex-col items-center gap-4 sm:flex-row sm:items-center sm:gap-5">
        <div
          role="progressbar"
          aria-label="检测进度"
          aria-valuetext={text}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={percent ?? undefined}
          className="relative size-20 shrink-0"
        >
          <svg
            viewBox="0 0 100 100"
            className={`size-full -rotate-90 ${percent === null ? 'animate-spin [animation-duration:2s] motion-reduce:animate-none' : ''}`}
            aria-hidden="true"
          >
            <circle
              cx="50"
              cy="50"
              r="42"
              fill="none"
              stroke="currentColor"
              strokeWidth="5"
              className="text-brand-100"
            />
            <circle
              cx="50"
              cy="50"
              r="42"
              fill="none"
              stroke="currentColor"
              strokeWidth="5"
              strokeLinecap="round"
              strokeDasharray={percent === null ? `${circumference * 0.24} ${circumference * 0.76}` : circumference}
              strokeDashoffset={percent === null ? 0 : circumference * (1 - percent / 100)}
              className="text-brand-600 transition-[stroke-dashoffset] duration-300 motion-reduce:transition-none"
            />
          </svg>
          <span className="absolute inset-0 flex items-center justify-center text-lg font-semibold tabular-nums text-brand-700">
            {percent === null ? <FileText className="size-6" /> : `${percent}%`}
          </span>
        </div>
        <div className="min-w-0 w-full flex-1">
          <DetectionWaitNotice eta={eta}/>
          {activeFilename ? (
            <p data-i18n-original-attributes="title" className="mt-3 truncate text-sm leading-6 text-slate-600" title={activeFilename}>
              {preserveText(activeFilename)}
            </p>
          ) : null}
          <p className="mt-2 text-xs leading-6 text-slate-500">
            {phase === 0
              ? '正在传输论文文件，上传后将提交后台处理。'
              : phase === 1
                ? queuePosition && queuePosition > 1
                  ? `已加入检测队列，前方还有 ${queuePosition - 1} 个任务，轮到后将自动开始。`
                  : '已加入检测队列，轮到后将自动开始，无需重复提交。'
                : jobProgress?.total
                  ? jobProgress.completed >= jobProgress.total
                    ? `已完成 ${jobProgress.completed} / ${jobProgress.total} 项规则，正在保存报告。`
                    : `后台检测已开始，已完成 ${jobProgress.completed} / ${jobProgress.total} 项规则。`
                  : '后台检测已开始，正在解析论文并执行所选规则。'}
          </p>
        </div>
      </div>
      <ol className="mt-6 grid grid-cols-2 gap-3 border-t border-slate-100 pt-4 sm:grid-cols-4" aria-label="检测阶段">
        {stages.map((label, index) => (
          <li
            key={label}
            aria-current={index === phase ? 'step' : undefined}
            className={`flex items-center justify-center gap-2 text-xs ${index === phase ? 'font-semibold text-brand-700' : index < phase ? 'text-emerald-700' : 'text-slate-400'}`}
          >
            <span
              className={`flex size-5 shrink-0 items-center justify-center rounded-full border ${index === phase ? 'border-brand-200 bg-brand-50 text-brand-700' : index < phase ? 'border-emerald-200 bg-emerald-50 text-emerald-700' : 'border-slate-200 bg-white'}`}
            >
              {index < phase ? <Check className="size-3" /> : index + 1}
            </span>
            {label}
          </li>
        ))}
      </ol>
    </section>
  );
}

export function ThesisUploadPanel(props: Props) {
  const {
    rules: inputRules,
    selectedRuleIds: inputSelectedRuleIds,
    onSelectionChange,
    file,
    onChooseFile,
    catalogLoading,
    catalogReady,
    catalogError,
    onReloadCatalog,
    running,
    stopping,
    stopped,
    canStop,
    onStop,
    onStart,
    error,
  } = props;
  const rules = inputRules.filter(rule => !isRetiredPaperLintRule(rule.rule_id));
  const selectedRuleIds = inputSelectedRuleIds.filter(id => !isRetiredPaperLintRule(id));
  const [expanded, setExpanded] = useState(false);
  const [dragging, setDragging] = useState(false);
  const progressRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!running) return;
    setExpanded(false);
    const frame = requestAnimationFrame(() => {
      progressRef.current?.scrollIntoView?.({
        block: 'nearest',
        behavior: window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth',
      });
    });
    return () => cancelAnimationFrame(frame);
  }, [running]);
  const ruleRegion = useId();
  const creditNoticeId = useId();
  const referenceNoticeId = useId();
  const busy = running || stopping;
  const uploadDisabled = busy || props.accountBlocked;
  const referenceBlocked = !busy && selectedRuleIds.includes(REFERENCE_RULE_ID) && !props.referenceAccess?.ready;
  const creditBlocked = !busy && !props.quotaRetryAllowed && isCreditInsufficient(props.credit, selectedRuleIds, props.creditUnavailable);
  const available = rules.filter((rule) => rule.available);
  const selected = new Set(selectedRuleIds);
  const unavailableSelection = selectedRuleIds.some((id) => !available.some((rule) => rule.rule_id === id));
  const allSelected = available.length > 0 && available.every((rule) => selected.has(rule.rule_id));
  const selectedSummary = allSelected
    ? available.length === rules.length
      ? '已选择全部检测规则'
      : '已选择全部可用检测规则'
    : `已选择 ${selectedRuleIds.length} 项检测规则`;
  const noSelection = catalogReady && !catalogLoading && !selectedRuleIds.length;
  const filename = file?.name || (busy ? props.activeFilename : null);
  const groupTracks = GROUPS.map(group => Math.max(1, rules.filter(rule => ruleGroup(rule.rule_id) === group).length) + 1);
  const groupRowCount = Math.max(groupTracks[0], groupTracks[1] + groupTracks[2]);

  return (
    <div className="mx-auto w-full max-w-6xl space-y-5">
      <div className="credit-page-heading"><DetectionPageHeader title="论文上传" description="上传 PDF 论文，选择检测规则并生成报告。" showEyebrow={false} /><CreditBalance credit={props.credit ?? null} unavailable={props.creditUnavailable} onRetry={props.onRefreshCredit} /></div>

      <section
        aria-label="论文上传与检测设置"
        className="overflow-hidden rounded-[20px] border border-slate-200 bg-white shadow-[0_10px_30px_-22px_rgba(27,53,89,.22)]"
      >
        <div className="p-[18px] sm:p-6">
          <div className="mb-3.5 flex items-center gap-2.5">
            <span className="inline-flex size-6.5 shrink-0 items-center justify-center rounded-lg border border-brand-100 bg-brand-50 text-[11px] font-semibold tabular-nums text-brand-600">01</span>
            <h2 className="text-sm font-semibold text-slate-900">上传论文</h2>
          </div>
          <label
            data-appearance-upload-dropzone=""
            className={`flex min-h-48 flex-col items-center justify-center rounded-[14px] border border-dashed px-4 py-5 text-center transition sm:min-h-54 sm:px-5 sm:py-6 ${busy ? 'cursor-not-allowed border-slate-200 bg-slate-50/70' : dragging ? 'cursor-pointer border-brand-500 bg-brand-50' : 'cursor-pointer border-[#c9d7ef] bg-linear-to-br from-[#fafcff] to-[#f4f7fc] hover:border-brand-400 hover:from-brand-50 hover:to-brand-50/60 focus-within:border-brand-500 focus-within:ring-2 focus-within:ring-brand-100'}`}
            aria-disabled={uploadDisabled}
            onDragEnter={(event) => {
              event.preventDefault();
              if (!uploadDisabled) setDragging(true);
            }}
            onDragOver={(event) => event.preventDefault()}
            onDragLeave={() => setDragging(false)}
            onDrop={(event) => {
              event.preventDefault();
              setDragging(false);
              if (!uploadDisabled) onChooseFile(event.dataTransfer.files?.[0] || null);
            }}
          >
            <input
              className="sr-only"
              type="file"
              accept=".pdf,application/pdf"
              aria-label="上传待审查 PDF"
              disabled={uploadDisabled}
              onChange={(event) => {
                onChooseFile(event.currentTarget.files?.[0] || null);
                event.currentTarget.value = '';
              }}
            />
            <span className="flex size-12 items-center justify-center rounded-[14px] border border-brand-100 bg-white text-brand-600 shadow-sm">
              {filename ? <FileText className="size-7" /> : <Upload className="size-7" />}
            </span>
            {filename ? (
              <>
                <span className="mt-3 max-w-full break-all text-base font-semibold text-slate-900">{preserveText(filename)}</span>
                <span className="mt-2 text-xs text-slate-500">
                  {file
                    ? file.size >= 1024 * 1024
                      ? `${(file.size / (1024 * 1024)).toFixed(1)} MB`
                      : `${Math.ceil(file.size / 1024)} KB`
                    : '已恢复后台任务'}
                </span>
              </>
            ) : (
              <>
                <span className="mt-3 text-base font-semibold text-slate-800">点击或将文件拖拽至此处上传</span>
                <span className="mt-2 max-w-xl text-xs leading-6 text-slate-500 sm:text-sm">
                  支持 pdf 格式（扫描版 pdf 除外），文件大小不超过 50MB；支持中英文检测
                </span>
              </>
            )}
          </label>
          {props.accountBlocked ? <div role="status" className="mt-4 flex gap-3 rounded-xl border border-brand-100 bg-brand-50/60 px-4 py-3 text-brand-700">
            <LoaderCircle className="mt-0.5 size-5 shrink-0 animate-spin motion-reduce:animate-none" aria-hidden="true" />
            <div><p className="font-semibold">当前账号已有一篇论文正在上传</p><p className="mt-1 text-sm leading-6">上传完成后，将自动显示检测进度。请勿重复提交。</p></div>
          </div> : null}
          {file ? (
            <div className="mt-2 flex justify-end">
              <Button size="sm" variant="ghost" disabled={busy} onClick={() => onChooseFile(null)}>
                <X className="size-3.5" />
                移除文件
              </Button>
            </div>
          ) : null}
        </div>

        <ModelSelector value={props.modelProvider || 'campus'} options={props.modelOptions || [{ provider: 'campus', label: '校内', available: true }]}
          disabled={busy || props.accountBlocked || props.modelLocked} onChange={provider => props.onModelChange?.(provider)} />
        <section aria-label="检测规则选择" className="border-t border-slate-100 p-[18px] sm:px-6">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2.5">
              <span className="inline-flex size-6.5 shrink-0 items-center justify-center rounded-lg border border-brand-100 bg-brand-50 text-[11px] font-semibold tabular-nums text-brand-600">03</span>
              <div>
                <h2 className="text-sm font-semibold text-slate-900">检测规则</h2>
                <p className="mt-1 text-xs text-slate-500" aria-live="polite">
                  {catalogLoading ? '正在读取检测规则…' : catalogReady ? selectedSummary : '检测规则暂未加载'}
                </p>
              </div>
              {catalogReady && !catalogLoading ? (
                <span className="ml-1 rounded-full bg-slate-100 px-2 py-0.5 text-xs tabular-nums text-slate-600">
                  {selectedRuleIds.length} / {available.length}
                </span>
              ) : null}
            </div>
            <Button
              size="sm"
              variant="ghost"
              aria-expanded={expanded}
              aria-controls={ruleRegion}
              disabled={!catalogReady}
              onClick={() => setExpanded(!expanded)}
            >
              {expanded ? '收起选择' : '展开选择'}
              <ChevronDown className={`size-4 transition-transform duration-200 ${expanded ? 'rotate-180' : ''}`} />
            </Button>
          </div>
          {catalogError ? (
            <div role="alert" className="mt-3 rounded-xl bg-red-50 p-3 text-sm text-red-700">
              {catalogError}
              <Button size="sm" variant="ghost" className="ml-2" onClick={onReloadCatalog}>
                重新加载
              </Button>
            </div>
          ) : null}
          {expanded ? (
            <div
              id={ruleRegion}
              className="mt-5 animate-in fade-in slide-in-from-top-1 duration-200 motion-reduce:animate-none"
            >
              <div className="mb-3 flex flex-wrap justify-end gap-2">
                <Button
                  aria-label="全选全部检测规则"
                  size="sm"
                  variant="secondary"
                  className="min-w-20 shadow-xs"
                  disabled={busy}
                  onClick={() => onSelectionChange(available.map((rule) => rule.rule_id))}
                >
                  全选
                </Button>
                <Button
                  aria-label="清空全部检测规则"
                  size="sm"
                  variant="secondary"
                  className="min-w-20 shadow-xs"
                  disabled={busy}
                  onClick={() => onSelectionChange([])}
                >
                  清空
                </Button>
              </div>
              <div className="credit-rule-grid"
                style={{ '--rule-grid-rows': groupRowCount, '--rule-format-rows': groupTracks[0], '--rule-content-rows': groupTracks[1], '--rule-logic-rows': groupTracks[2] } as CSSProperties}>
                {GROUPS.map((group) => {
                  const groupRules = rules.filter((rule) => ruleGroup(rule.rule_id) === group);
                  if (group === '内容规范') groupRules.sort((a, b) => CONTENT_ORDER.indexOf(a.rule_id) - CONTENT_ORDER.indexOf(b.rule_id));
                  const ids = groupRules.filter((rule) => rule.available).map((rule) => rule.rule_id);
                  return (
                    <section
                      key={group}
                      aria-label={`${group}检测规则`}
                      className="credit-rule-group"
                    >
                      <div className="credit-group-heading flex items-center justify-between gap-2">
                        <div className="flex min-w-0 items-center gap-1">
                          <h3 className="whitespace-nowrap text-sm font-semibold leading-5 text-slate-800">{group}</h3>
                          {group === '论文逻辑审查' ? <span className="inline-flex h-5 shrink-0 items-center gap-1 whitespace-nowrap rounded-md bg-violet-50 px-1.5 text-[10px] font-medium leading-none text-violet-700"><FlaskConical aria-hidden="true" className="size-3" />实验型功能</span> : null}
                        </div>
                        <div className="flex shrink-0 items-center rounded-lg bg-white/80 p-0.5 ring-1 ring-slate-200/70">
                          <button
                            type="button"
                            className="rounded-md px-1 py-1.5 text-[11px] font-medium leading-4 text-slate-600 transition-colors hover:bg-slate-100 hover:text-brand-700 focus-visible:outline-2 focus-visible:outline-brand-500 disabled:opacity-40"
                            aria-label={`全选${group}`}
                            disabled={busy || !ids.length}
                            onClick={() => onSelectionChange([...new Set([...selectedRuleIds, ...ids])])}
                          >
                            全选
                          </button>
                          <button
                            type="button"
                            className="rounded-md px-1 py-1.5 text-[11px] font-medium leading-4 text-slate-600 transition-colors hover:bg-slate-100 hover:text-brand-700 focus-visible:outline-2 focus-visible:outline-brand-500 disabled:opacity-40"
                            aria-label={`清空${group}`}
                            disabled={busy || !ids.length}
                            onClick={() => onSelectionChange(selectedRuleIds.filter((id) => !ids.includes(id)))}
                          >
                            清空
                          </button>
                        </div>
                      </div>
                      <div className="credit-group-rows">
                        {groupRules.length ? (
                          groupRules.map((rule) => (
                            <label
                              key={rule.rule_id}
                              className={`credit-rule-option flex items-start gap-2.5 transition ${!rule.available ? 'cursor-not-allowed opacity-60' : busy ? '' : 'cursor-pointer hover:bg-white'} ${selected.has(rule.rule_id) ? 'bg-white' : ''}`}
                            >
                              <input
                                type="checkbox"
                                className="mt-0.5 size-4 shrink-0 accent-brand-600"
                                checked={selected.has(rule.rule_id)}
                                disabled={busy || !rule.available}
                                onChange={() =>
                                  onSelectionChange(
                                    selected.has(rule.rule_id)
                                      ? selectedRuleIds.filter((id) => id !== rule.rule_id)
                                      : [...selectedRuleIds, rule.rule_id],
                                  )
                                }
                              />
                              <span className="credit-rule-copy min-w-0">
                                <span className="credit-rule-heading"><span className="credit-rule-name">{rule.rule_id === NUMERIC_RULE ? '论点论据一致性检测' : rule.title}</span>
                                  {rule.rule_id === NUMERIC_RULE ? <span className="inline-flex h-5 items-center gap-1 rounded-md bg-violet-50 px-1.5 text-[10px] font-medium leading-none text-violet-700"><FlaskConical aria-hidden="true" className="size-3" />实验性</span> : null}
                                  <CreditPrice ruleId={rule.rule_id} />
                                </span>
                                <span className="credit-rule-description">
                                  {rule.description}
                                </span>
                                {!rule.available ? (
                                  <span className="mt-1 block text-[11px] leading-5 text-amber-700">
                                    {rule.availability_reason || '该规则暂不可用'}
                                  </span>
                                ) : null}
                              </span>
                            </label>
                          ))
                        ) : (
                          <p className="px-2.5 py-3 text-xs text-slate-400">暂无已开放规则</p>
                        )}
                      </div>
                    </section>
                  );
                })}
              </div>
            </div>
          ) : null}
          {noSelection ? (
            <p role="alert" className="mt-3 text-xs text-amber-700">
              {available.length ? '请至少选择一项检测规则' : '当前暂无可用检测规则，请稍后重试或联系管理员，联系邮箱：j82279240@gmail.com'}
            </p>
          ) : null}
          {unavailableSelection && !busy ? (
            <p role="alert" className="mt-3 text-xs text-amber-700">
              部分已选规则暂不可用，请展开重新选择。
            </p>
          ) : null}
        </section>

        <div data-i18n-upload-footer="" className="border-t border-slate-100 bg-[#fbfcfe] px-[18px] py-4 sm:px-6">
          {referenceBlocked ? <ReferenceKeyNotice id={referenceNoticeId} access={props.referenceAccess}
            onConfigure={() => props.onConfigureReferenceKey?.()} onRetry={props.onRefreshReferenceAccess}
            onDeselect={() => onSelectionChange(selectedRuleIds.filter(id => id !== REFERENCE_RULE_ID))} /> : null}
          {creditBlocked ? <CreditInsufficientNotice id={creditNoticeId}/> : null}
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="flex items-center gap-1.5 text-xs text-slate-500">
              <ShieldCheck className="size-4 text-brand-500" />
              请确认论文版本及本次检测范围
            </p>
            <div data-i18n-upload-actions="" className="flex w-full flex-wrap items-center justify-end gap-x-2 gap-y-2 sm:w-auto sm:gap-x-4">
              <CreditEstimate selectedRuleIds={selectedRuleIds} />
              {busy ? (
                <Button
                  variant="ghost"
                  disabled={!canStop || stopping}
                  title={!canStop ? '上传完成后可停止检测' : undefined}
                  onClick={onStop}
                >
                  {stopping ? <LoaderCircle className="size-4 animate-spin" /> : <Square className="size-3.5" />}
                  {stopping ? '正在停止…' : '停止检测'}
                </Button>
              ) : null}
              <Button
                className="min-w-32 rounded-xl px-6"
                aria-describedby={[creditBlocked && creditNoticeId, referenceBlocked && referenceNoticeId].filter(Boolean).join(' ') || undefined}
                disabled={
                  !file ||
                  !catalogReady ||
                  catalogLoading ||
                  noSelection ||
                  unavailableSelection ||
                  referenceBlocked ||
                  (!creditAllowsRules(props.credit, selectedRuleIds, props.creditUnavailable) && !props.quotaRetryAllowed) ||
                  busy
                  || props.accountBlocked
                }
                onClick={onStart}
              >
                {busy ? <LoaderCircle className="size-4 animate-spin" /> : <ArrowRight className="size-4" />}
                {busy ? '检测进行中' : '开始检测'}
              </Button>
            </div>
          </div>
        </div>
      </section>
      {error ? (
        <div
          role="alert"
          className="rounded-2xl border border-red-100 bg-red-50 px-5 py-4 text-sm leading-6 text-red-700"
        >
          {error}
        </div>
      ) : null}
      {stopped && !running ? (
        <p role="status" className="px-1 text-sm text-slate-600">
          已停止检测，可以重新开始。
        </p>
      ) : null}
      <aside data-appearance-review-note="" aria-label="检测说明" className="rounded-2xl border border-[#e0e8f5] bg-[#edf3fc] px-4 py-3.5 text-sm leading-7 text-[#52647e] sm:px-[22px] sm:py-4">
        <h2 className="mb-1 text-sm font-semibold leading-6 text-brand-800">检测说明</h2>
        <CreditAbout unlimited={props.credit?.unlimited===true} />
      </aside>
      {running ? <div ref={progressRef}><DetectionProgress {...props}/></div> : null}
    </div>
  );
}
