import { ReportProse } from '../../i18n/ReportProse';
import { QuotedPunctuation } from '../../i18n/QuotedPunctuation';
import { preserveText } from "../../i18n/jsx-runtime";
import { RichMessage } from '../../i18n/jsx-runtime';
import { Bot, Check, CheckCircle2, CircleAlert, CircleHelp, ListFilter, LoaderCircle, MapPin } from 'lucide-react';
import { useMemo, useState, useSyncExternalStore } from 'react';
import { getLocale, getPresentationRevision, subscribe } from '../../i18n/locale';
import { equationNumberingAdvice } from '../../i18n/review-copy';
import type { PaperLintRule, PaperLintRuleRun, ReferenceVerificationEntry } from '../../api/paperLint';
import type { RepairSuggestion } from '../../api/repairSuggestions';
import type { FindingFeedback } from '../../api/feedback';
import { Button, StatusBadge } from '../ui';
import { documentCheckId, documentCheckTitle, isDocumentBlocked, comparePaperLintRuleIds, findingPageLabel, findingTitle, partialNumericCoverage, referenceReviewMessage, reportMessage, type PaperLintFindingItem } from './model';
import { FeedbackControls } from './FeedbackControls';
import { NumericFindingContent } from './NumericFindingContent';
import { ReferenceVerificationDetails, ReferenceVerificationOverview, referenceVerificationSummary } from './ReferenceVerificationDetails';
import { displayFindingPages, type PdfPageLabels } from './pageLabels';
import type { RuleExecutionWarning } from './model';
import { isRuleVisible, RuleFilter, type RuleFilterLevel, type RuleFilterOption, type RuleSeverityCounts } from './RuleFilter';
import { documentCheckText } from '../../../../shared/paper-lint-presentation.mjs';

import { DispositionInput, useDispositions } from './DispositionFeedback';

type Props = {
  dispositionReportId?: string;
  executionWarnings?: RuleExecutionWarning[];
  findings: PaperLintFindingItem[];
  running?: boolean;
  readOnly?: boolean;
  rules: PaperLintRule[];
  selectedRuleIds?: string[];
  ruleRuns?: PaperLintRuleRun[];
  activeFindingKey: string | null;
  activeAnchorId: string | null;
  onFindingClick: (key: string) => void;
  onAnchorClick: (key: string, anchorId: string) => void;
  onReferenceEntryClick?: (run: PaperLintRuleRun, check: ReferenceVerificationEntry, index: number) => void;
  pageLabels?: PdfPageLabels;
  repairSuggestionByFindingKey?: Record<string, RepairSuggestion | undefined>;
  repairSuggestionLoadingKey?: string | null;
  repairSuggestionLoadingByFindingKey?: Record<string, boolean>;
  repairSuggestionErrorByFindingKey?: Record<string, string | undefined>;
  onLoadRepairSuggestion?: (finding: PaperLintFindingItem) => void;
  onGenerateRepairSuggestion?: (finding: PaperLintFindingItem) => void;
  supportsRepairSuggestion?: (finding: PaperLintFindingItem) => boolean;
  forceNewRepairSuggestion?: boolean;
  findingFeedbackByKey?: Record<string, FindingFeedback | null | undefined>;
  suggestionFeedbackByFindingKey?: Record<string, FindingFeedback | null | undefined>;
  onFindingFeedback?: (finding: PaperLintFindingItem, value: 'positive' | 'negative') => void;
  onFindingFeedbackReason?: (finding: PaperLintFindingItem, reasonCode: string | null, reasonText: string | null) => void | Promise<void>;
  onFindingFeedbackCancel?: (finding: PaperLintFindingItem) => void;
  onSuggestionFeedback?: (finding: PaperLintFindingItem, value: 'positive' | 'negative') => void;
  onSuggestionFeedbackReason?: (finding: PaperLintFindingItem, reasonCode: string | null, reasonText: string | null) => void | Promise<void>;
  onSuggestionFeedbackCancel?: (finding: PaperLintFindingItem) => void;
};

const tones = { error: 'danger', warning: 'warning', info: 'info' } as const;
const severityLabels = { error: '严重', warning: '警告', info: '提示' };

function repairActionParts(instruction: string) {
  const text = instruction.trim();
  const match = text.match(/^(.*?)(?:将|把)\s*[“"「『]([^”"」』]+)[”"」』]\s*(?:修改为|改为|替换为)\s*[“"「『]([^”"」』]+)[”"」』](.*)$/s);
  if (match) return { prefix: `${match[1]}${match[1] ? ' ' : ''}`, before: match[2], after: match[3], suffix: match[4] };
  // Also accept the explicit format emitted by some repair-model responses.
  const labelled = text.match(/^(.*?)(?:修改前|原文)\s*[:：]\s*([\s\S]*?)\s*(?:修改后|建议修改后|改为)\s*[:：]\s*([\s\S]*)$/);
  if (labelled) return { prefix: labelled[1], before: labelled[2].trim(), after: labelled[3].trim(), suffix: '' };
  // Keep the complete model instruction; do not hide its context behind a UI truncation.
  return { text };
}

export function RepairAction({ instruction }: { instruction: string }) {
  useSyncExternalStore(subscribe, getPresentationRevision, getPresentationRevision);
  // The backend maps the complete instruction. Keep its protected quoted terms together.
  if (getLocale() === 'en') return <p className="whitespace-pre-wrap break-words"><ReportProse text={instruction} /></p>;
  const parts = repairActionParts(instruction);
  if (!('before' in parts)) return <p><QuotedPunctuation text={parts.text} /></p>;
  return (
    <p className="whitespace-pre-wrap break-words">
      <QuotedPunctuation text={parts.prefix} />
      <span className="mr-1 text-xs font-semibold text-emerald-700">建议修改为：</span>
      <span className="rounded bg-emerald-100 px-1 text-emerald-800" title="建议修改后的文字"><QuotedPunctuation text={parts.after} /></span>
      <QuotedPunctuation text={parts.suffix} />
    </p>
  );
}

export function FindingsPane({
  dispositionReportId,
  executionWarnings = [],
  findings,
  running = false,
  readOnly = false,
  rules,
  selectedRuleIds,
  ruleRuns,
  activeFindingKey,
  activeAnchorId,
  onFindingClick,
  onAnchorClick,
  onReferenceEntryClick,
  pageLabels = {},
  repairSuggestionByFindingKey = {},
  repairSuggestionLoadingKey = null,
  repairSuggestionLoadingByFindingKey = {},
  repairSuggestionErrorByFindingKey = {},
  onLoadRepairSuggestion,
  onGenerateRepairSuggestion,
  supportsRepairSuggestion = () => true,
  findingFeedbackByKey = {},
  suggestionFeedbackByFindingKey = {},
  onFindingFeedback,
  onFindingFeedbackReason,
  onFindingFeedbackCancel,
  onSuggestionFeedback,
  onSuggestionFeedbackReason,
  onSuggestionFeedbackCancel,
}: Props) {
  const [filter, setFilter] = useState<RuleFilterLevel>('all');
  const [ruleFilter, setRuleFilter] = useState('all');
  const dispositions = useDispositions(!readOnly && !running ? dispositionReportId : undefined);
  const [pendingReport, setPendingReport] = useState<string>();
  const pendingOnly = Boolean(dispositions.review && pendingReport === dispositions.review.report_id);
  const [handledKeys, setHandledKeys] = useState<string[]>([]);
  const issueTotal = findings.length + executionWarnings.length;
  const ruleNames = useMemo(() => new Map([...rules.map((rule) => [rule.rule_id, rule.title] as const), [documentCheckId, documentCheckTitle], ['required_section_completeness_check', '核心章节完整性']]), [rules]);
  const documentBlocked = isDocumentBlocked(ruleRuns || findings.map(item => item.ruleRun));
  const automaticIds = (ruleRuns || []).filter(run => run.params?.automatic_core_check === true).map(run => run.rule_id);
  const ruleIds = documentBlocked ? [documentCheckId] : Array.from(new Set([...(selectedRuleIds ?? [...rules.map(rule => rule.rule_id), ...findings.map(item => item.ruleRun.rule_id)]), ...automaticIds])).sort(comparePaperLintRuleIds);
  const runById = new Map([...findings.map(item => item.ruleRun), ...(ruleRuns || [])].map(run => [run.rule_id, run]));
  const counts = new Map<string, RuleSeverityCounts>();
  const severityTotals: RuleSeverityCounts = { error: 0, warning: 0, info: 0 };
  findings.forEach(item => {
    const entry = counts.get(item.ruleRun.rule_id) || { error: 0, warning: 0, info: 0 };
    entry[item.ruleRun.severity]++;
    severityTotals[item.ruleRun.severity]++;
    counts.set(item.ruleRun.rule_id, entry);
  });
  const ruleOptions: RuleFilterOption[] = ruleIds.map(id => {
    const run = runById.get(id);
    const preconditions = run?.params?.preconditions;
    const prerequisiteWarning = id === 'abstract_numeric_consistency_check' && Array.isArray(preconditions)
      && preconditions.some(condition => condition?.passed === false && condition.status !== 'skipped');
    const status = !run ? (running ? 'running' : ruleRuns ? 'needs_review' : 'completed')
      : run.execution_status === 'error' ? 'error'
      : prerequisiteWarning ? 'execution_warning'
      : partialNumericCoverage(run) ? 'completed'
      : id === 'sjtu_rule_32' && run.execution_status === 'completed' && !executionWarnings.some(warning => warning.ruleId === id) ? 'completed'
      : run.execution_status === 'unsupported' || run.outcome === 'inconclusive' || run.params?.validation_incomplete === true ? 'needs_review'
      : run.outcome === 'not_applicable' ? 'not_applicable' : 'completed';
    const ruleCounts = counts.get(id) || { error: 0, warning: 0, info: 0 };
    const executionWarningCount = executionWarnings.filter(warning => (warning.ruleId || 'abstract_numeric_consistency_check') === id).length;
    return { id, title: ruleNames.get(id) || id, count: ruleCounts.error + ruleCounts.warning + ruleCounts.info, counts: ruleCounts, status,
      hasExecutionWarning: executionWarningCount > 0, executionWarningCount };
  });
  // Keep the selected rule and status summary within the active result category.
  const chosenOption = ruleOptions.find(option => option.id === ruleFilter);
  const effectiveRuleFilter = ruleFilter !== 'all' && (!chosenOption || !isRuleVisible(chosenOption, filter)) ? 'all' : ruleFilter;
  const visibleRuleOptions = ruleOptions.filter(option => isRuleVisible(option, filter));
  const changeFilter = (next: RuleFilterLevel) => {
    setPendingReport(undefined);
    setFilter(next);
    if (chosenOption && !isRuleVisible(chosenOption, next)) setRuleFilter('all');
  };
  const selectedOption = ruleOptions.find(option => option.id === effectiveRuleFilter);
  const selectedRun = runById.get(effectiveRuleFilter);
  const numericCoverage = selectedRun && partialNumericCoverage(selectedRun);
  const referenceOverview = selectedRun?.rule_id === 'reference_verification_check'
    ? referenceVerificationSummary(selectedRun.params?.reference_verification) : null;
  const selectedTotal = selectedOption?.count ?? issueTotal;
  const pending = selectedOption ? selectedOption.status === 'running' : running && visibleRuleOptions.some(option => option.status === 'running');
  const incomplete = selectedOption ? ['error', 'needs_review', 'not_applicable', 'execution_warning'].includes(selectedOption.status)
    : visibleRuleOptions.some(option => option.status !== 'completed');
  const severityEmpty = !pending && !incomplete && filter !== 'all';
  const noResults = ruleRuns?.length === 0 && selectedRuleIds?.length === 0;
  const hideIncompleteEmptyState = !noResults && !pending && (selectedOption ? selectedOption.status === 'needs_review' : incomplete);
  const emptyTitle = noResults ? '暂无可展示的检测结果。' : pending ? '正在检测相关问题'
    : severityEmpty ? filter === 'execution' ? '当前筛选未发现检测异常提醒' : `当前筛选未发现${severityLabels[filter as keyof typeof severityLabels]}级别的问题`
    : selectedOption?.status === 'error' ? '本规则检测失败'
    : selectedOption?.status === 'execution_warning' ? '检测异常提醒'
    : selectedOption?.status === 'not_applicable' ? '本规则不适用'
    : numericCoverage ? '检测完成'
    : selectedRun?.rule_id === 'sjtu_rule_32' ? '未发现疑似不存在的引用'
    : selectedOption ? '本规则未检测出问题' : '未检测出问题';
  const emptyDescription = pending ? <RichMessage name="pending-description">检测完成后自动更新，您可以先查看其他已完成规则的结果。</RichMessage>
    : severityEmpty ? selectedTotal > 0 ? `${selectedOption ? '该规则' : '当前报告'}共发现 ${selectedTotal} ${!selectedOption && executionWarnings.length ? '项问题，分布在其他级别或检测异常提醒' : '处问题，分布在其他级别'}。` : '当前筛选下暂无该级别的问题。'
    : incomplete ? referenceReviewMessage(selectedRun) || reportMessage(selectedRun?.rule_id, selectedRun?.message) || '请在规则下拉框查看检测状态；证据不足或检测失败不代表没有问题。'
    : numericCoverage ? (getLocale() === 'en'
      ? `Of ${numericCoverage.total} numeric claims, ${numericCoverage.verified} matched the evidence and ${numericCoverage.skipped} remained unverified.`
      : `共识别 ${numericCoverage.total} 条数值声明，已核验的 ${numericCoverage.verified} 条均与正文一致，另有 ${numericCoverage.skipped} 条未核实。`)
    : selectedRun?.rule_id === 'sjtu_rule_32' ? '检测结果仅供参考。'
    : <><span className="block">基于当前规范性检测规则，证据不足的内容仍可能无法判定。</span><span className="block">检测结果仅供参考。</span></>;
  const EmptyIcon = pending ? LoaderCircle : severityEmpty ? ListFilter : selectedOption?.status === 'error' ? CircleAlert : incomplete || noResults ? CircleHelp : CheckCircle2;
  const filtered = findings.filter(
    (item) =>
      (!pendingOnly || dispositions.lookup(item.ruleRun.rule_id, item.finding.finding_id)?.choice === null) &&
      (filter === 'all' || item.ruleRun.severity === filter) &&
      (effectiveRuleFilter === 'all' || item.ruleRun.rule_id === effectiveRuleFilter),
  );
  const visibleWarnings = !pendingOnly && (filter === 'all' || filter === 'execution')
    ? executionWarnings.filter(warning => effectiveRuleFilter === 'all'
      || (warning.ruleId || 'abstract_numeric_consistency_check') === effectiveRuleFilter)
    : [];

  const priority = { error: 0, warning: 1, info: 3 };
  const ruleOrder = new Map(ruleIds.map((id, index) => [id, index]));
  const cards = [
    ...visibleWarnings.map((warning, index) => ({ kind: 'execution' as const, warning, index,
      priority: 2, ruleId: warning.ruleId || 'abstract_numeric_consistency_check', page: 0, position: index })),
    ...filtered.map(item => ({ kind: 'finding' as const, item, priority: priority[item.ruleRun.severity],
      ruleId: item.ruleRun.rule_id,
      page: item.finding.location?.page_number ?? item.finding.anchors?.[0]?.location.page_number ?? Number.MAX_SAFE_INTEGER,
      position: item.index })),
  ];
  if (filter === 'all') cards.sort((left, right) => left.priority - right.priority
    || (ruleOrder.get(left.ruleId) ?? Number.MAX_SAFE_INTEGER) - (ruleOrder.get(right.ruleId) ?? Number.MAX_SAFE_INTEGER)
    || left.page - right.page || left.position - right.position);

  return (
    <section className="@container/report flex min-h-0 flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white">
      <div className="border-b border-slate-200 p-4">
        <div className="flex items-center justify-between gap-3">
          <h2 className="text-sm font-bold text-slate-900">检测结果</h2>
          <span className="text-sm font-medium text-slate-700 tabular-nums">{issueTotal} 项问题</span>
        </div>
        {dispositions.review?.items.length ? <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-slate-600">
          <span>{getLocale() === 'en' ? 'Answered' : '已反馈'} {dispositions.review.items.length - dispositions.pending}/{dispositions.review.items.length}</span>
          {dispositions.pending > 0 && <span>{getLocale() === 'en' ? 'Complete before your next submission.' : '下次提交检测前请完成反馈'}</span>}
          <button type="button" className="font-semibold text-blue-700" aria-pressed={pendingOnly}
            onClick={() => { setFilter('all'); setRuleFilter('all'); setPendingReport(pendingOnly ? undefined : dispositionReportId); }}>
            {pendingOnly ? (getLocale() === 'en' ? 'Show all' : '查看全部') : (getLocale() === 'en' ? 'Unanswered only' : '只看未填写')}
          </button>
        </div> : null}
        {dispositions.error && <button type="button" onClick={dispositions.reload} className="text-sm text-red-700">{getLocale() === 'en' ? 'Could not load feedback. Retry' : '反馈加载失败，点击重试'}</button>}
        <div className="mt-2 flex flex-wrap gap-1">
          {(['all', 'error', 'warning', 'info'] as const).map((value) => (
            <button
              key={value}
              type="button"
              className={`inline-flex min-h-8 items-center gap-1 rounded-full border px-3 py-1.5 text-xs transition-colors ${filter === value ? 'border-slate-300 bg-white font-semibold text-slate-900 shadow-xs' : 'border-transparent text-slate-500 hover:bg-slate-50'}`}
              aria-pressed={filter === value}
              onClick={() => changeFilter(value)}
            >
              {value === 'all' ? '全部' : <>{severityLabels[value]} <span className="tabular-nums">{severityTotals[value]}</span></>}
            </button>
          ))}
          <Button size="sm" variant={filter === 'execution' ? 'secondary' : 'ghost'} aria-pressed={filter === 'execution'} onClick={() => changeFilter('execution')}><RichMessage name="verification-filter" count={executionWarnings.length}>检测异常提醒 {executionWarnings.length}</RichMessage></Button>
        </div>
        {ruleIds.length > 0 ? (
          <RuleFilter options={ruleOptions} value={effectiveRuleFilter} onValueChange={setRuleFilter} totalCount={issueTotal} severity={filter} />
        ) : null}
      </div>
      <div className="min-h-0 flex-1 space-y-2 overflow-y-auto overscroll-contain p-3">
        {filter !== 'execution' && referenceOverview ? <ReferenceVerificationOverview summary={referenceOverview}
          onSelectEntry={selectedRun && onReferenceEntryClick ? (check, index) => onReferenceEntryClick(selectedRun, check, index) : undefined}/> : null}
        {filter !== 'execution' && filtered.length > 0 && incomplete && selectedRun?.rule_id === 'sjtu_rule_32' ? <p role="status" className="rounded-xl bg-amber-50 p-3 text-xs leading-6 text-amber-800"><ReportProse text={referenceReviewMessage(selectedRun)} /></p> : null}
        {filter === 'execution' && visibleWarnings.length > 0 ? <p className="rounded-lg bg-slate-50 p-3 text-sm leading-6 text-slate-600">如需使用以下规则，请按建议内容调整；如无需使用，请忽略以下内容</p> : null}
        {pendingOnly && !cards.length && <p role="status" className="p-4 text-center text-sm text-slate-600">{getLocale() === 'en' ? 'No unanswered findings in this view.' : '当前范围内没有未填写的问题。'}</p>}
        {pendingOnly || cards.length > 0 || hideIncompleteEmptyState || (filter === 'all' && referenceOverview) ? null : (
          <div data-i18n-report-empty="" className="flex h-full min-h-60 flex-col items-center justify-center text-center">
            <EmptyIcon data-testid={!pending && !incomplete && !severityEmpty ? 'rule-empty-icon' : undefined} className={`size-8 ${pending ? 'animate-spin text-brand-600 motion-reduce:animate-none' : severityEmpty ? 'text-slate-400' : incomplete ? 'text-amber-600' : 'text-success-600'}`} />
            <p className="mt-3 text-sm font-bold text-slate-900">{emptyTitle}</p>
            <p className="mt-1 max-w-sm text-xs leading-6 text-slate-500">{typeof emptyDescription === 'string' ? <ReportProse text={emptyDescription} /> : emptyDescription}</p>
            {severityEmpty ? <Button className="mt-3" size="sm" variant="secondary" onClick={() => setFilter('all')}>查看全部级别</Button> : null}
          </div>
        )}
        {cards.map((card) => {
            if (card.kind === 'execution') {
              const { warning, index } = card;
              const feedbackTarget = warning.feedbackTarget;
              return (
                <article key={`execution-${feedbackTarget?.key ?? index}`} data-execution-warning-key={feedbackTarget?.key} className="rounded-lg border border-rose-200 p-3">
                  <h3 className="text-sm font-bold text-rose-700">{warning.title}</h3>
                  {warning.preconditionId ? (
                    <>
                      <p className="mt-2 text-sm leading-6 text-slate-700">
                        <RichMessage name="numeric-scope"><strong>检测说明：</strong>本规则目前仅支持核验摘要中与<strong>实验数据</strong>相关的论点论据</RichMessage>
                      </p>
                      <h4 className="mt-4 text-base font-bold leading-7 text-slate-900">
                        {warning.preconditionId === 'abstract_numeric'
                          ? <RichMessage name="numeric-missing"><>摘要中不存在可核验的<strong>含有数值的</strong>论点</></RichMessage>
                          : warning.issueTitle}
                      </h4>
                      <div className="mt-3 rounded-lg bg-slate-50 p-3 text-sm leading-6 text-slate-700">
                        <p><strong>符合要求的示例：</strong></p>
                        <p className="mt-1 whitespace-pre-line">{warning.example}</p>
                        <p className="mt-3"><strong>说明：</strong><ReportProse text={warning.explanation} /></p>
                      </div>
                      <p className="mt-3 rounded-lg bg-slate-50 p-3 text-sm leading-6 text-slate-700">
                        <strong>调整建议：</strong><ReportProse text={warning.suggestion} />
                      </p>
                      {warning.note ? <p className="mt-3 text-sm leading-6 text-slate-600"><ReportProse text={warning.note} /></p> : null}
                    </>
                  ) : (
                    <>
                      <p className="mt-2 text-sm leading-6 text-slate-700"><ReportProse text={reportMessage(warning.ruleId, warning.reason) || '本规则检测失败'} /></p>
                      {warning.suggestion && <p className="mt-3 rounded-lg bg-slate-50 p-3 text-sm leading-6"><strong>调整建议：</strong><ReportProse text={warning.suggestion} /></p>}
                    </>
                  )}
                  {feedbackTarget && onFindingFeedback ? <FeedbackControls
                    label="这个问题的判断是否准确？"
                    feedback={findingFeedbackByKey[feedbackTarget.key]}
                    reasons={[['false_positive', '误报'], ['location_inaccurate', '定位不准'], ['description_unclear', '说明不清'], ['other', '其他']]}
                    onValue={value => onFindingFeedback(feedbackTarget, value)}
                    onReason={onFindingFeedbackReason ? (code, text) => onFindingFeedbackReason(feedbackTarget, code, text) : undefined}
                    onCancel={() => onFindingFeedbackCancel?.(feedbackTarget)}
                  /> : null}
                </article>
              );
            }
            const item = card.item;
            const active = item.key === activeFindingKey;
            const page = displayFindingPages(item, pageLabels);
            const physicalPages = findingPageLabel(item);
            const repair = repairSuggestionByFindingKey[item.key];
            const repairError = repairSuggestionErrorByFindingKey[item.key];
            const generating = repairSuggestionLoadingByFindingKey[item.key] || repairSuggestionLoadingKey === item.key;
            const numeric = item.ruleRun.rule_id === 'abstract_numeric_consistency_check';
            const reference = item.ruleRun.rule_id === 'sjtu_rule_32';
            const referenceVerification = item.ruleRun.rule_id === 'reference_verification_check';
            const documentCheck = item.ruleRun.rule_id === documentCheckId;
            const displayedMessage = documentCheck ? documentCheckText(item.finding.message) : item.finding.message;
            const displayedSuggestion = documentCheck ? documentCheckText(item.finding.suggestion) : item.finding.suggestion;
            const showNumberingAdvice = active && item.ruleRun.rule_id === 'sjtu_rule_18'
              && item.finding.suggestion?.endsWith(equationNumberingAdvice);
            const sourceCorrection = item.finding.rule_id === 'typo_detection_check' || item.ruleRun.rule_id === 'typo_detection_check';
            const sourceLiterals = [
              item.finding.location?.text_excerpt,
              ...(item.finding.anchors || []).map(anchor => anchor.location?.text_excerpt),
              ...(item.finding.evidence || []).map(evidence => evidence.quote),
            ].filter((value): value is string => typeof value === 'string' && Boolean(value.trim()));
            const suggestionText = sourceCorrection ? preserveText(displayedSuggestion) : <ReportProse text={displayedSuggestion} sourceLiterals={sourceLiterals} />;
            const referenceExcerpt = reference ? item.finding.evidence?.filter(e => e.kind === 'source_span' && e.quote).at(-1)?.quote || item.finding.location?.text_excerpt : null;
            const repairEnabled = !documentBlocked && !numeric && !reference && !referenceVerification && supportsRepairSuggestion(item);
            const disposition = dispositions.lookup(item.ruleRun.rule_id,item.finding.finding_id);
            const findingFeedback = findingFeedbackByKey[item.key];
            const suggestionFeedback = suggestionFeedbackByFindingKey[item.key];
            const showRepairSuggestion = Boolean(onGenerateRepairSuggestion || repair || generating || repairError);
            return (
              <article
                key={`finding-${item.key}`}
                data-finding-key={item.key}
                className={`cursor-pointer rounded-lg border border-l-4 p-3 transition ${
                  active ? numeric ? 'border-brand-300 bg-white ring-1 ring-brand-100' : 'border-brand-500 bg-brand-50 ring-1 ring-brand-100' : 'border-slate-200 hover:bg-slate-50'
                }`}
                onClick={(event) => {
                  // Keep the card surface clickable without treating its independent controls as selection.
                  if (event.target instanceof Element && event.target.closest('button, a, input, select, textarea, summary, [role="button"], [role="link"], [contenteditable="true"]')) return;
                  onFindingClick(item.key);
                }}
              >
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <StatusBadge tone={tones[item.ruleRun.severity]}>
                      {severityLabels[item.ruleRun.severity]}
                    </StatusBadge>
                    <h3 className="mt-2 text-sm font-bold text-slate-900">
                      <button
                        type="button"
                        className="rounded-sm text-left focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand-500"
                        aria-current={active || undefined}
                        onClick={() => onFindingClick(item.key)}
                      >
                        {findingTitle(item, ruleNames.get(item.ruleRun.rule_id) || item.ruleRun.rule_id)}
                      </button>
                    </h3>
                  </div>
                  <div className="flex items-center gap-1">
                    {page ? (
                      <span className="inline-flex shrink-0 items-center gap-1 text-xs text-slate-500" title={`PDF 第 ${physicalPages} 页`}>
                        <MapPin className="size-3" />
                        {page}
                      </span>
                    ) : (
                      <span className="text-xs text-slate-400">暂无精确定位</span>
                    )}
                    {!readOnly && !disposition && (!dispositionReportId || dispositions.review) && <Button
                      size="sm"
                      variant={handledKeys.includes(item.key) ? 'secondary' : 'ghost'}
                      className="px-2"
                      aria-label={handledKeys.includes(item.key) ? '取消已处理标记' : '标记为已处理'}
                      title="本次页面的临时标记，刷新后不保留"
                      onClick={(event) => {
                        event.stopPropagation();
                        setHandledKeys((current) =>
                          current.includes(item.key)
                            ? current.filter((key) => key !== item.key)
                            : [...current, item.key],
                        );
                      }}
                    >
                      <Check className="size-3.5" />
                    </Button>}
                  </div>
                </div>
                {referenceVerification && item.finding.reference_check ? <ReferenceVerificationDetails check={item.finding.reference_check}/>
                  : numeric ? <NumericFindingContent item={item} sourceLiterals={sourceLiterals} pageLabels={pageLabels} onAnchorClick={onAnchorClick} />
                  : <p className="mt-2 break-words text-sm leading-6 text-slate-700"><ReportProse text={displayedMessage} sourceLiterals={sourceLiterals} /></p>}
                {referenceExcerpt ? <blockquote className="mt-3 rounded-lg bg-slate-50 p-3 text-xs leading-6 text-slate-700"><p className="font-semibold">参考文献原文</p><p className="mt-1 whitespace-pre-wrap break-words">{preserveText(referenceExcerpt)}</p></blockquote> : null}
                {reference ? <p className="mt-2 text-xs leading-6 text-blue-700"><ReportProse text={item.finding.suggestion || '请人工复核该条引用及其原始来源。'} sourceLiterals={sourceLiterals} /></p> : null}
                {disposition ? <DispositionInput item={disposition} state={dispositions}/> : onFindingFeedback && (!dispositionReportId || dispositions.review) ? <FeedbackControls
                  label="这个问题的判断是否准确？"
                  feedback={findingFeedback}
                  reasons={[['false_positive', '误报'], ['location_inaccurate', '定位不准'], ['description_unclear', '说明不清'], ['other', '其他']]}
                  onValue={(value) => onFindingFeedback(item, value)}
                  onReason={onFindingFeedbackReason ? (code, text) => onFindingFeedbackReason(item, code, text) : undefined}
                  onCancel={() => onFindingFeedbackCancel?.(item)}
                /> : null}
                {page && (!numeric || !item.finding.anchors?.length) ? (
                  <Button
                    size="sm"
                    variant="ghost"
                    className="mt-2"
                    aria-label={`跳到${page.startsWith('PDF ') ? ' ' : ''}${page}`}
                    onClick={(event) => {
                      event.stopPropagation();
                      onFindingClick(item.key);
                    }}
                  >
                    跳到{page.startsWith('PDF ') ? ' ' : ''}{page}
                  </Button>
                ) : null}
                {active && item.finding.source_kind === 'synthetic' ? <p className="mt-2 text-xs text-slate-600">该处来自变异内容，未标记为原始 PDF 中的文本。</p> : null}
                {!numeric && !reference && !referenceVerification && active && item.finding.suggestion
                  && (showNumberingAdvice || !repairEnabled || (!onLoadRepairSuggestion && !onGenerateRepairSuggestion)) ? (
                  <div className={`mt-3 rounded-lg bg-white p-3 text-slate-600 ${numeric ? 'text-sm leading-6' : 'text-xs leading-5'}`}>
                    <strong className="text-slate-800">修改建议：</strong>
                    {suggestionText}
                  </div>
                ) : null}
                {repairEnabled && (onLoadRepairSuggestion || onGenerateRepairSuggestion) && showRepairSuggestion ? (
                  <div className="mt-3 border-t border-slate-100 pt-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <p className="text-xs font-bold text-slate-800">修复建议</p>
                      {onGenerateRepairSuggestion ? (
                      <Button
                        size="sm"
                        variant="secondary"
                        disabled={generating || !onGenerateRepairSuggestion}
                        onClick={(event) => {
                          event.stopPropagation();
                          onGenerateRepairSuggestion?.(item);
                        }}
                      >
                        <Bot className="size-3.5" />
                        {generating ? '正在生成建议…' : repair ? '重新生成修复建议' : '获取修复建议'}
                      </Button>
                      ) : null}
                    </div>
                    {!repair && !repairError ? <p className="mt-2 text-xs text-slate-500">{generating ? '正在生成建议…' : '尚未生成建议。'}</p> : null}
                    {repairError ? (
                      <div className="mt-2 text-xs leading-5 text-slate-600" role="status">
                        <p>{repair ? '本次更新暂未完成，继续显示已保存的修复建议。' : (repairError || '修复建议暂未生成，可点击按钮重试。')}</p>
                        {!repair && item.finding.suggestion && !showNumberingAdvice ? (
                          <p className="mt-2 rounded-lg bg-slate-50 p-3"><strong>规则修改提示：</strong>{suggestionText}</p>
                        ) : null}
                        {!repair && onSuggestionFeedback ? <FeedbackControls
                          label="这条修复建议是否有帮助？" feedback={suggestionFeedback}
                          reasons={[
                            ['incorrect','内容不正确'],['not_directly_executable','无法直接执行'],
                            ['insufficient_basis','依据不足'],['unclear','表达不清'],['other','其他'],
                          ]}
                          onValue={value=>onSuggestionFeedback(item,value)}
                          onReason={onSuggestionFeedbackReason ? (code,text)=>onSuggestionFeedbackReason(item,code,text) : undefined}
                          onCancel={()=>onSuggestionFeedbackCancel?.(item)}
                        /> : null}
                      </div>
                    ) : null}
                    {repair ? (
                      <>
                      <div className="mt-3 space-y-3 rounded-lg bg-sky-50 p-3 text-xs leading-5 text-slate-700">
                        <div>
                          <div className="space-y-2">
                            {repair.actions.map((action, index) => (
                              <RepairAction key={`${action.instruction}-${index}`} instruction={action.instruction} />
                            ))}
                          </div>
                        </div>
                        <p className="text-[11px] text-slate-500">
                          {repair.status === 'suggested'
                            ? '可执行建议'
                            : repair.status === 'evidence_conflict'
                              ? '证据与告警存在冲突：暂不应仅依据该告警修改论文，请人工复核规则结果。'
                              : repair.missing_context?.length
                                ? '需要核对相关原文上下文后再决定修改方向'
                                : '需要补充明确的原文片段和定位后再确定修改。'}
                        </p>
                      </div>
                      {onSuggestionFeedback && repair.suggestion_id ? <FeedbackControls
                        label="这条修复建议是否有帮助？"
                        feedback={suggestionFeedback}
                        reasons={[['incorrect', '内容不正确'], ['not_directly_executable', '无法直接执行'], ['insufficient_basis', '依据不足'], ['unclear', '表达不清'], ['other', '其他']]}
                        onValue={(value) => onSuggestionFeedback(item, value)}
                        onReason={onSuggestionFeedbackReason ? (code, text) => onSuggestionFeedbackReason(item, code, text) : undefined}
                        onCancel={() => onSuggestionFeedbackCancel?.(item)}
                      /> : null}
                      </>
                    ) : null}
                  </div>
                ) : null}
                {!disposition && handledKeys.includes(item.key) ? (
                  <p className="mt-2 text-xs font-semibold text-success-600">已标记为本次已处理</p>
                ) : null}
                {active && !numeric && item.finding.anchors?.length ? (
                  <div className="mt-2 flex flex-wrap gap-1">
                    {item.finding.anchors.map((anchor, index) => (
                      <Button
                        key={anchor.anchor_id}
                        size="sm"
                        variant={activeAnchorId === anchor.anchor_id ? 'secondary' : 'ghost'}
                        aria-pressed={activeAnchorId === anchor.anchor_id}
                        onClick={(event) => {
                          event.stopPropagation();
                          onAnchorClick(item.key, anchor.anchor_id);
                        }}
                      >
                        <ReportProse text={anchor.label || `证据 ${index + 1}`} />
                      </Button>
                    ))}
                  </div>
                ) : null}
              </article>
            );
          })}
      </div>
    </section>
  );
}
