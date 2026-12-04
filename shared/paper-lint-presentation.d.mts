import type { PaperLintResult, PaperLintRuleRun, PaperLintSummary } from '../frontend/src/api/paperLint';
export const documentCheckTitle: string;
export function documentCheckText(text: string): string;
export function documentCheckText(text?: string | null): string | null | undefined;
export function referenceInfoFindings(run: PaperLintRuleRun): import('../frontend/src/api/paperLint').PaperLintFinding[];
export function referenceResourcesUnavailable(run: PaperLintRuleRun): boolean;
export function isGenericExecutionWarning(run: PaperLintRuleRun): boolean;
export function semanticCoverageMessage(run: PaperLintRuleRun): string | null;
export function chapterPrerequisiteSuggestion(run: PaperLintRuleRun): string | null;
export function displayedReportSummary(result: Pick<PaperLintResult, 'rule_runs' | 'summary'>): PaperLintSummary;
export function visiblePaperLintResult<T>(result: T): T;

export type ExecutionWarningFeedbackTarget = { findingId: string; kind: 'precondition' | 'failure' | 'coverage' | 'generic'; preconditionIndex?: number };
export function executionWarningFeedbackTargets(run: PaperLintRuleRun): ExecutionWarningFeedbackTarget[];

export function numericDisplayFindings(run: PaperLintRuleRun): import('../frontend/src/api/paperLint').PaperLintFinding[];
