import type { AxiosResponse } from 'axios';
import apiClient, { unexpectedApiResponseMessage } from './index';
import { getLocale } from '../i18n/locale';
import { isRetiredPaperLintRule } from '../../../shared/paper-lint-rule-policy.mjs';

export type PaperLintCredit = {
  user_id:string; currency:string; policy_version:string; granted_cny:string; spent_cny:string;
  reserved_cny:string; unlimited?:boolean; available_cny:string|null; remaining_percent:number|null; estimated_cny:Record<string,string>; server_time:string;
};
export async function fetchPaperLintCredit():Promise<PaperLintCredit>{
  return (await apiClient.get('/normative/paper-lint/credit')).data;
}

export type PaperLintDailyQuota = {
  limited: boolean; limit: number; used: number; reserved: number; remaining: number | null;
  period?: 'lifetime'; starts_at?: string; day: string | null; resets_at: string | null; server_time: string; timezone: string;
};
export async function fetchPaperLintDailyQuota(): Promise<PaperLintDailyQuota> {
  const response = await apiClient.get('/normative/paper-lint/quota');
  return response.data;
}

export type PaperLintSeverity = 'error' | 'warning' | 'info';
export type PaperLintModelProvider = 'campus' | 'external';
export type PaperLintModelSelection = { provider: PaperLintModelProvider; model: string; model_version: string };
export type PaperLintModelOption = { provider: PaperLintModelProvider; label: string; available: boolean };
export type PaperLintExecutionStatus = 'completed' | 'unsupported' | 'error';
export type PaperLintOutcome = 'passed' | 'issues_found' | 'inconclusive' | 'not_applicable';

export type PaperLintRule = {
  rule_id: string;
  title: string;
  description: string;
  default_severity: PaperLintSeverity;
  default_enabled: boolean;
  execution_mode: 'deterministic' | 'semantic';
  uses_external_model: boolean;
  available: boolean;
  availability_reason?: string | null;
  enabled_in_mvp?: boolean;
  repair_supported?: boolean;
  source?: 'sjtu-local' | 'sjtu-six-pdf' | 'sjtu-paper-compiler';
};

export type PaperLintCatalogResponse = {
  model_options?: PaperLintModelOption[];
  report_model_options?: PaperLintModelOption[];
  engine: 'review-pilot' | 'sjtu-local';
  mode: 'pdf_lint';
  semantic_model: 'deepseek-v4-flash';
  rules: PaperLintRule[];
};

export type PdfRect = {
  x1: number;
  y1: number;
  x2: number;
  y2: number;
  width: number;
  height: number;
  page_number: number;
};

export type PdfBBoxLocation = {
  type: 'pdf_bbox';
  page_number: number;
  bounding_rect: PdfRect;
  rects: PdfRect[];
  character_rects?: PdfRect[];
  text_excerpt?: string | null;
};

export type PdfPageLocation = {
  type: 'pdf_page';
  page_number: number;
  text_excerpt?: string | null;
};

export type PaperLintLocation = PdfBBoxLocation | PdfPageLocation;

export type ReferenceVerificationCategory = 'verified' | 'suspected' | 'mismatch' | 'upgrade' | 'incomplete' | 'unverified';
export type ReferenceVerificationEntry = {
  category: ReferenceVerificationCategory;
  reason_code: string;
  entry: {
    id?: string; text?: string; title?: string; authors?: string[]; year?: number | null;
    doi?: string | null; arxiv_id?: string | null; location?: PaperLintLocation | null;
  };
  matched?: { title?: string; authors?: string[]; year?: number | null; doi?: string | null; arxiv_id?: string | null; url?: string | null; provider?: string } | null;
  comparisons?: Array<{ field: string; cited: unknown; matched: unknown; status: string }>;
  sources?: Array<{ provider: string; url?: string | null; status: string }>;
  coverage?: { complete?: boolean; providers_attempted?: string[]; providers_succeeded?: string[]; providers_unavailable?: string[]; extraction?: string; advisory?: boolean };
};

export type ReferenceVerificationSummary = {
  counts?: Partial<Record<ReferenceVerificationCategory, number>>;
  entries: ReferenceVerificationEntry[];
  native_only?: boolean;
  coverage_complete?: boolean;
};

export type PaperLintFindingAnchor = {
  anchor_id: string;
  role: string;
  label?: string | null;
  description?: string | null;
  location: PaperLintLocation;
};

export type PaperLintBasis = { id: string; kind?: string; text?: string; pdf_pages?: number[] };
export type PaperLintEvidence = { id: string; kind?: string; provider?: string | null; url?: string | null; quote?: string };
export type CompilerDiagnostic = { node_id?: string | null; check_id: string; status: 'UNKNOWN' | 'ERROR'; message?: string | null; kind?: 'serpapi_not_found' | null; reasons: string[]; evidence: PaperLintEvidence[]; basis_details?: PaperLintBasis[] };

export type PaperLintFinding = {
  finding_id: string;
  rule_id: string;
  message: string;
  message_en?: string;
  suggestion?: string | null;
  suggestion_en?: string | null;
  reference_check?: ReferenceVerificationEntry;
  location?: PaperLintLocation | null;
  anchors?: PaperLintFindingAnchor[];
  evidence?: PaperLintEvidence[];
  basis_details?: PaperLintBasis[];
  source_kind?: string;
  node_id?: string;
  check_id?: string;
  prompt_only?: boolean;
  reference_review?: 'supported_suspicion' | 'insufficient_evidence';
};

export type PaperLintRuntimeSnapshot = { freeze: boolean; generation: number; active_version: string | null };

export type PaperLintRuleRun = {
  rule_run_id: string;
  rule_id: string;
  severity: PaperLintSeverity;
  params?: Record<string, unknown> | null;
  execution_status: PaperLintExecutionStatus;
  evidence_mode?: 'native' | 'derived' | 'unsupported' | null;
  outcome: PaperLintOutcome;
  publication_status?: 'ALERT' | 'NO_ALERT';
  message?: string | null;
  findings: PaperLintFinding[];
  compiler_diagnostics?: CompilerDiagnostic[];
  compiler_counts?: Record<string, number>;
  coverage?: { incomplete_scopes: string[] };
  package_sha256?: string;
  runtime_snapshot?: PaperLintRuntimeSnapshot | null;
  runtime_version?: string | null;
  pipeline_version?: string | null;
};

export type PaperLintSummary = {
  rule_count: number;
  completed_rule_count?: number;
  unsupported_rule_count: number;
  error_rule_count: number;
  issue_rule_count: number;
  finding_count: number;
  error_finding_count: number;
  warning_finding_count: number;
  info_finding_count: number;
  execution_warning_count?: number;
  derived_rule_count: number;
};

export type PaperLintResult = {
  model_selection?: PaperLintModelSelection;
  finding_reviews?: Array<{
    rule_id: string;
    finding_id: string;
    disposition: 'false_positive';
    reviewed_at: string;
    reason: string;
    original_finding: PaperLintFinding;
  }>;
  runtime?: PaperLintRuntimeSnapshot | null;
  type: 'paper_lint';
  paper_title: string;
  ruleset: {
    id: string;
    name: string;
    version_number: number;
    version_label: string;
  };
  rule_runs: PaperLintRuleRun[];
  summary: PaperLintSummary;
};

export type PaperLintRunResponse = {
  collect_dispositions?: boolean;
  id: string;
  source_filename: string;
  selected_rule_ids: string[];
  result: PaperLintResult;
  summary: PaperLintReportSummary;
  created_at: string;
};

export type PaperLintEta = {status:'available'|'estimating';remaining_seconds?:number;min_seconds?:number;max_seconds?:number;sample_count:number};
export type PaperLintJobResponse = {
  model_selection?: PaperLintModelSelection;
  eta?: PaperLintEta|null;
  job_id: string;
  user_id?: string;
  source_filename?: string;
  selected_rule_ids?: string[];
  queue_position?: number;
  status: 'pending' | 'running' | 'completed' | 'failed' | 'cancelled';
  report_id: string | null;
  error_message: string | null;
  created_at: string;
  updated_at: string;
  progress?: { completed_rule_ids?: string[]; total_rule_ids?: string[]; rule_runs?: PaperLintRuleRun[] } | null;
};

const paperLintJobStatuses = new Set(['pending', 'running', 'completed', 'failed', 'cancelled']);

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

export function isPaperLintJobResponse(value: unknown): value is PaperLintJobResponse {
  return isRecord(value)
    && typeof value.job_id === 'string' && value.job_id.trim().length > 0
    && typeof value.status === 'string' && paperLintJobStatuses.has(value.status);
}

function isPaperLintRunResponse(value: unknown): value is PaperLintRunResponse {
  return isRecord(value)
    && typeof value.id === 'string' && value.id.trim().length > 0
    && isRecord(value.result) && value.result.type === 'paper_lint' && Array.isArray(value.result.rule_runs);
}

function readPaperLintJobResponse({ data, status }: AxiosResponse<unknown>): PaperLintJobResponse {
  if (isPaperLintJobResponse(data)) return data;
  throw new Error(unexpectedApiResponseMessage(data, status));
}

export type PaperLintActivity = {
  pending_report_id?: string;
  user_id: string; limited: boolean; busy: boolean; uploading: boolean; source_filename?: string | null;
  active_job: (PaperLintJobResponse & { request_id?: string | null }) | null;
};
export async function fetchPaperLintActivity(): Promise<PaperLintActivity> {
  return (await apiClient.get<PaperLintActivity>('/normative/paper-lint/activity')).data;
}
export type PaperLintReportSummary = {
  finding_count: number;
  error_finding_count: number;
  warning_finding_count: number;
  info_finding_count: number;
  execution_warning_count?: number;
  rule_count: number;
  unsupported_rule_count: number;
  error_rule_count: number;
  ruleset_label: string | null;
};

export type PaperLintReportListItem = {
  disposition_progress?: { total: number; answered: number; undecided: number };
  id: string;
  source_filename: string;
  selected_rule_ids: string[];
  summary: PaperLintReportSummary;
  created_at: string;
};

export type PaperLintBuiltInCaseSummary = {
  id: string;
  title: string;
  description: string;
  pdf_filename: string;
  claim_page: number;
  evidence_page: number;
  finding_count: number;
  rule: PaperLintRule;
};

export type PaperLintBuiltInCase = Omit<PaperLintBuiltInCaseSummary, 'finding_count'> & {
  result: PaperLintResult;
};

export async function fetchReviewPilotPaperLintRules(): Promise<PaperLintCatalogResponse> {
  const response = await apiClient.get<PaperLintCatalogResponse>('/normative/paper-lint/rules', {
    timeout: 60_000,
  });
  return { ...response.data, rules: response.data.rules.filter(rule => !isRetiredPaperLintRule(rule.rule_id)).map(rule => rule.rule_id === 'abstract_numeric_consistency_check'
    ? {
        ...rule,
        title: '论点论据一致性检测',
        description: '检查摘要中的含有数值的论点是否与正文论据一致。',
      }
    : rule) };
}

export async function runReviewPilotPaperLint(
  file: File,
  selectedRuleIds: string[],
  externalProcessingConsent = false,
  requestId?: string,
  onUploadProgress?: (percent: number) => void,
  modelProvider: PaperLintModelProvider = 'campus',
): Promise<PaperLintRunResponse | PaperLintJobResponse> {
  const notificationLocale = getLocale();
  let body: Blob = file;
  if (file.size >= 1024 * 1024 && typeof CompressionStream !== 'undefined') {
    try {
      const compressed = await new Response(file.stream().pipeThrough(new CompressionStream('gzip'))).blob();
      if (compressed.size < file.size) body = compressed;
    } catch {
      // Compression is optional. The original File can still be uploaded directly.
    }
  }
  const response = await apiClient.post<unknown>(
    '/normative/paper-lint/run',
    body,
    {
      params: { filename: file.name },
      headers: {
        'Content-Type': 'application/pdf',
        ...(body !== file ? { 'Content-Encoding': 'gzip' } : {}),
        'X-Paper-Lint-Rule-Ids': selectedRuleIds.join(','),
        'X-Paper-Lint-Model-Provider': modelProvider,
        'X-Paper-Lint-Notification-Locale': notificationLocale,
        ...(requestId ? { 'X-Paper-Lint-Request-Id': requestId } : {}),
        ...(externalProcessingConsent ? { 'X-Paper-Lint-External-Processing-Consent': 'confirmed' } : {}),
      },
      timeout: 310_000,
      onUploadProgress: (event) => onUploadProgress?.(Math.min(100, Math.round(event.loaded * 100 / (event.total || body.size)))),
    },
  );
  if (isPaperLintJobResponse(response.data) || isPaperLintRunResponse(response.data)) return response.data;
  throw new Error(unexpectedApiResponseMessage(response.data, response.status));
}

export async function fetchPaperLintJob(jobId: string): Promise<PaperLintJobResponse> {
  const response = await apiClient.get<unknown>(`/normative/paper-lint/jobs/${jobId}`);
  return readPaperLintJobResponse(response);
}

export async function cancelPaperLintJob(jobId: string): Promise<PaperLintJobResponse> {
  const response = await apiClient.post<unknown>(`/normative/paper-lint/jobs/${jobId}/cancel`);
  return readPaperLintJobResponse(response);
}

export async function deletePaperLintReport(reportId: string): Promise<void> {
  await apiClient.delete(`/normative/paper-lint/reports/${reportId}`);
}

export async function deletePaperLintReports(reportIds: string[]): Promise<string[]> {
  const response = await apiClient.delete<{ deleted_ids: string[] }>('/normative/paper-lint/reports', {
    data: { report_ids: reportIds },
  });
  return response.data.deleted_ids;
}
export async function fetchPaperLintReports(): Promise<PaperLintReportListItem[]> {
  const response = await apiClient.get<{ records: PaperLintReportListItem[] }>('/normative/paper-lint/reports');
  return response.data.records;
}

export async function fetchPaperLintReport(reportId: string): Promise<PaperLintRunResponse> {
  const response = await apiClient.get<PaperLintRunResponse>(`/normative/paper-lint/reports/${reportId}`, { timeout: 60_000 });
  return response.data;
}

export type PaperLintDocumentMetrics = {
  page_count: number;
  word_count: number | null;
  text_available: boolean;
  counting_method: 'cjk_characters_and_words';
};

export async function fetchPaperLintDocumentMetrics(reportId: string): Promise<PaperLintDocumentMetrics> {
  const response = await apiClient.get<PaperLintDocumentMetrics>(
    `/normative/paper-lint/reports/${encodeURIComponent(reportId)}/document-metrics`,
    { timeout: 35_000 },
  );
  return response.data;
}

export async function fetchPaperLintReportPdf(reportId: string): Promise<Blob> {
  const response = await apiClient.get<Blob>(`/normative/paper-lint/reports/${reportId}/pdf`, { responseType: 'blob', timeout: 60_000 });
  return response.data;
}

export async function fetchPaperLintBuiltInCases(): Promise<{ cases: PaperLintBuiltInCaseSummary[] }> {
  const response = await apiClient.get<{ cases: PaperLintBuiltInCaseSummary[] }>('/normative/paper-lint/examples');
  return response.data;
}

export async function fetchPaperLintBuiltInCase(caseId: string): Promise<PaperLintBuiltInCase> {
  const response = await apiClient.get<PaperLintBuiltInCase>(`/normative/paper-lint/examples/${caseId}`);
  return response.data;
}

export async function fetchPaperLintBuiltInCasePdf(caseId: string): Promise<Blob> {
  const response = await apiClient.get<Blob>(`/normative/paper-lint/examples/${caseId}/pdf`, {
    responseType: 'blob',
  });
  return response.data;
}


export async function rerunPaperLintReport(reportId: string, selectedRuleIds: string[], requestId: string): Promise<PaperLintJobResponse> {
  const response = await apiClient.post<unknown>(
    `/normative/paper-lint/reports/${encodeURIComponent(reportId)}/rerun`,
    { selected_rule_ids: selectedRuleIds },
    { headers: { 'X-Paper-Lint-Request-Id': requestId, 'X-Paper-Lint-Notification-Locale': getLocale() }, timeout: 60_000 },
  );
  return readPaperLintJobResponse(response);
}
