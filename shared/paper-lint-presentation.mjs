import { isRetiredPaperLintRule } from './paper-lint-rule-policy.mjs';
const numericRule = 'abstract_numeric_consistency_check';
const referenceRules = new Set(['sjtu_rule_31', 'sjtu_rule_32', 'sjtu_rule_33']);
const array = value => Array.isArray(value) ? value : [];

export const documentCheckTitle = '学位论文编译校验';

/** Use only for the document admission card. Keep explicitly named paper types. */
export function documentCheckText(text) {
  return typeof text === 'string'
    ? text.replace(/((?:会议期刊|会议|期刊|学术|研究)论文)|(?:学位)*论文/g, (_, paperType) => paperType || '学位论文')
    : text;
}

function referenceResourceBlocked(diagnostic) {
  return array(diagnostic.reasons).some(reason =>
    /reference_lookup_unavailable|QUOTA_EXHAUSTED|API_KEY.*configured|HTTP_[45]\d\d|TimeoutError/i.test(String(reason)));
}

const referenceNoticeId = (diagnostic, index) =>
  `reference-info-${diagnostic.node_id || 'entry'}-${diagnostic.check_id}-${index}`;

export function referenceInfoFindings(run) {
  const unknown = array(run.compiler_diagnostics).filter(d => d.status === 'UNKNOWN');
  const blockedIds = new Set(unknown.flatMap((d, index) => referenceResourceBlocked(d) ? [referenceNoticeId(d, index)] : []));
  const verification = run.params?.reference_verification;
  const allUnresolvedBlocked = Number(verification?.unresolved) > 0
    && Number(verification?.unavailable) >= Number(verification?.unresolved);
  const findings = array(run.findings).filter(f =>
    (!f.prompt_only || ['supported_suspicion', 'insufficient_evidence'].includes(f.reference_review))
    && !(f.reference_review === 'insufficient_evidence' && (blockedIds.has(f.finding_id) || allUnresolvedBlocked)));
  const keys = new Set(findings.map(f => f.finding_id));
  const notices = unknown.flatMap((d, index) => referenceResourceBlocked(d) ? [] : [{
    finding_id: referenceNoticeId(d, index),
    rule_id: 'sjtu_rule_32', severity: 'info', prompt_only: true, reference_review: 'insufficient_evidence',
    message: '引用核验证据不足，请人工核查。',
    suggestion: '请核对参考文献的题名、作者、年份和 DOI；未检索到充分证据不表示文献不存在。',
    location: d.location || null, evidence: array(d.evidence), basis_details: d.basis_details,
  }]).filter(f => !keys.has(f.finding_id));
  return [...findings, ...notices].map(f => ({ ...f, severity: 'info', reference_review: f.reference_review || 'supported_suspicion' }));
}

export function referenceResourcesUnavailable(run) {
  return run.rule_id === 'sjtu_rule_32' && (run.params?.reference_resources_unavailable === true
    || Number(run.params?.reference_verification?.unavailable) > 0 || /检索资源暂不可用/.test(run.message || '')
    || array(run.compiler_diagnostics).some(referenceResourceBlocked));
}

export function referenceResourceMessage(run) {
  if (!referenceResourcesUnavailable(run)) return null;
  const message = String(run.message || '').trim();
  if (message && !/^(?:未触发告警|未发现疑似不存在的引用|未检测出问题)[。.!！\s]*$/.test(message)) return message;
  const reasons = array(run.compiler_diagnostics).flatMap(d => array(d.reasons)).join(' ');
  const cause = /QUOTA_EXHAUSTED/i.test(reasons) ? '检索额度已耗尽'
    : /API_KEY.*configured/i.test(reasons) ? '检索密钥未配置' : '检索服务暂不可用';
  return `检索资源暂不可用：${cause}，部分参考文献未完成核验，请稍后重试。`;
}

function hasSemanticCoverageNotice(run) {
  return run.execution_status === 'completed' && Boolean(run.params?.incomplete_coverage);
}

/** Report verified coverage, including older reports with an execution error. */
export function semanticCoverageMessage(run) {
  const typo = run.rule_id === 'typo_detection_check';
  const abstract = run.rule_id === 'bilingual_abstract_consistency_check';
  const partial = hasSemanticCoverageNotice(run);
  if (!typo && !abstract) return null;
  const legacyPartial = abstract && run.execution_status === 'completed' && run.params?.validation_incomplete === true;
  if (!partial && !legacyPartial && run.execution_status !== 'error') return null;
  const message = run.message || '';
  if (!partial && !legacyPartial && !/API 调用暂时繁忙|当前规则暂时无法完成|API 响应超时|尚未核实|^正文错别字检测尚未完成。/.test(message)) return null;
  if (abstract) return '中英文摘要有尚未核实的内容。报告仅列出已核实的结果。';
  const { chunk_count: total, completed_chunk_count: done } = run.params || {};
  if (Number.isInteger(total) && Number.isInteger(done) && done >= 0 && done < total) {
    return `正文共 ${total} 个分块，已核查 ${done} 个。其余分块尚未核实。`;
  }
  return '正文错别字检测尚未完成。报告仅列出已核实的结果。';
}

export function isGenericExecutionWarning(run) {
  if (run.rule_id === 'reference_verification_check' && run.execution_status === 'completed'
      && run.params?.reference_verification) return false;
  if (run.rule_id === 'bilingual_abstract_consistency_check'
      && run.execution_status === 'completed' && run.params?.validation_incomplete === true) return false;
  if (run.rule_id === numericRule) return false;
  const unavailable = referenceResourcesUnavailable(run);
  if (run.rule_id === 'sjtu_rule_32' && run.execution_status === 'completed' && !unavailable) return false;
  if (referenceRules.has(run.rule_id) && run.execution_status === 'completed'
      && run.publication_status === 'NO_ALERT' && !unavailable) return false;
  return run.execution_status === 'unsupported' || run.execution_status === 'error'
    || run.outcome === 'inconclusive' || unavailable;
}

/** Stable feedback-only identities for UI warnings; never added to saved findings. */
export function executionWarningFeedbackTargets(run) {
  const used = new Set(array(run.findings).map(finding => finding.finding_id));
  const targets = [];
  const add = (kind, suffix, preconditionIndex) => {
    const base = `execution-warning:${run.rule_id}:${suffix}`;
    let findingId = base;
    let duplicate = 2;
    while (used.has(findingId)) findingId = `${base}:${duplicate++}`;
    used.add(findingId);
    targets.push({ findingId, kind, ...(preconditionIndex === undefined ? {} : { preconditionIndex }) });
  };
  if (run.rule_id === numericRule) {
    const params = run.params || {};
    array(params.preconditions).forEach((condition, index) => {
      if (condition.passed === false && condition.status !== 'skipped') {
        add('precondition', `precondition:${encodeURIComponent(String(condition.id || 'unknown'))}`, index);
      }
    });
    if (run.execution_status === 'error' || params.failure || array(params.validation_errors).length) add('failure', 'failure');
    if (hasSemanticCoverageNotice(run)) add('coverage', 'coverage');
  } else if (isGenericExecutionWarning(run)) {
    add('generic', 'generic');
  }
  return targets;
}

export function chapterPrerequisiteSuggestion(run) {
  const reason = String(run.message || '');
  if ((referenceRules.has(run.rule_id) || ['sjtu_rule_22', 'sjtu_rule_24'].includes(run.rule_id))
      && /^未可靠识别编号参考文献表[。.!！]?$/.test(reason.trim()) && !referenceResourcesUnavailable(run)) {
    return '请按国标要求对参考文献列表进行编号，确认内容完整且可读取后重新检测。';
  }
  // The rule's target can mention both abstracts even when only one is absent.
  const prerequisite = reason.split(/[，,。；;]/, 1)[0];
  const names = ['摘要', '英文摘要', '关键词', '目录', '引言', '主体', '结论', '参考文献'];
  let sections = array(run.params?.core_structure_sections).filter(name => names.includes(name));
  const label = name => name === '英文摘要' ? '英文摘要（Abstract）'
    : name === '摘要' ? /中文摘要|中英文摘要/.test(prerequisite) ? '中文摘要' : /英文摘要/.test(prerequisite) ? '英文摘要（Abstract）' : '摘要' : name;
  if (!sections.length) {
    // Older saved reports predate structured prerequisite metadata. Only infer
    // an absent/incomplete chapter, never a search-service or API failure.
    if (/API|密钥|额度|限流|超时|网络|服务.*(?:不可用|失败)/i.test(reason)) return null;
    sections = names.filter(name => {
      const pattern = (name === '摘要' ? '(?:中文|英文|中英文)?摘要' : name)
        + (name.endsWith('摘要') ? '(?:[（(]Abstract[）)])?' : '');
      return new RegExp(`(?:缺少|缺失|未(?:能|可靠)?识别到?|无法识别)[^，。；]{0,8}${pattern}|${pattern}[^，。；]{0,8}不完整`, 'i').test(prerequisite);
    });
    if (sections.includes('摘要') && sections.includes('英文摘要') && !/中文摘要|中英文摘要/.test(prerequisite)) {
      sections = sections.filter(name => name !== '摘要');
    }
  }
  const labels = [...new Set(sections.map(label))];
  if (!labels.length) return null;
  return `请${/不完整/.test(prerequisite) ? '补全' : '补齐'}或核对${labels.join('、')}，确认内容完整且可读取后重新检测。`;
}

function numericWarningCount(run) {
  const params = run.params || {};
  return array(params.preconditions).filter(condition => condition.passed === false && condition.status !== 'skipped').length
    + Number(Boolean(run.execution_status === 'error' || params.failure || array(params.validation_errors).length))
    + Number(hasSemanticCoverageNotice(run));
}

function visibleFindings(run) {
  const findings = array(run.findings);
  if (run.rule_id === 'sjtu_rule_32') return referenceInfoFindings(run);
  if (run.rule_id !== numericRule) return findings;
  const params = run.params || {};
  if (array(params.preconditions).some(condition => condition.passed === false)) return [];
  if (!Array.isArray(params.numeric_results)) return findings;
  return params.numeric_results.filter(row => ['inconsistent', 'inconclusive'].includes(row.status)
    && !array(params.validation_errors).some(error => error.declaration_id === row.declaration_id)
    && !/^结果校验未通过|.*核验执行失败/.test(String(row.reason || '')))
    .map(row => ({ severity: row.status === 'inconsistent' ? 'warning' : 'info' }));
}

/** Display counts are derived from runs, never added to an already transformed summary. */
export function displayedReportSummary(result) {
  const runs = array(result.rule_runs), base = result.summary || {};
  const severity = { error: 0, warning: 0, info: 0 }, issues = new Set();
  let warningCount = 0, findingCount = 0;
  for (const run of runs) {
    const findings = visibleFindings(run);
    findingCount += findings.length;
    if (findings.length) issues.add(run.rule_id);
    for (const finding of findings) {
      const level = finding.severity || run.severity;
      if (level in severity) severity[level]++;
    }
    const count = run.rule_id === numericRule ? numericWarningCount(run) : Number(isGenericExecutionWarning(run));
    warningCount += count;
    if (count) issues.add(run.rule_id);
  }
  return { ...base,
    rule_count: base.rule_count ?? runs.length,
    completed_rule_count: base.completed_rule_count ?? runs.filter(run => run.execution_status === 'completed').length,
    unsupported_rule_count: base.unsupported_rule_count ?? runs.filter(run => run.execution_status === 'unsupported').length,
    error_rule_count: base.error_rule_count ?? runs.filter(run => run.execution_status === 'error').length,
    derived_rule_count: base.derived_rule_count ?? runs.filter(run => run.evidence_mode === 'derived').length,
    finding_count: findingCount + warningCount,
    execution_warning_count: warningCount, error_finding_count: severity.error,
    warning_finding_count: severity.warning, info_finding_count: severity.info, issue_rule_count: issues.size,
  };
}

/** Project the stored result for display without editing the canonical record. */
export function visiblePaperLintResult(result) {
  if (!result) return result;
  const originalRuns = array(result.rule_runs);
  const runs = originalRuns.filter(run => !isRetiredPaperLintRule(run.rule_id)).map(run => {
    const message = semanticCoverageMessage(run);
    return message && message !== run.message ? { ...run, message } : run;
  });
  const metadataIds = [
    ...array(result.finding_reviews).map(item => item.rule_id),
    ...array(result.completed_rule_ids), ...array(result.total_rule_ids),
    ...array(result.document_validation?.skipped_rule_ids),
    ...Object.entries(result.incremental || {}).flatMap(([key, value]) => key.endsWith('_rule_ids') ? array(value) : []),
  ];
  if (runs.length === originalRuns.length && !metadataIds.some(isRetiredPaperLintRule)) {
    return runs.some((run, i) => run !== originalRuns[i]) ? { ...result, rule_runs: runs } : result;
  }
  const next = { ...result, rule_runs: runs };
  const summary = { ...result.summary,
    rule_count: runs.length,
    completed_rule_count: runs.filter(run => run.execution_status === 'completed').length,
    unsupported_rule_count: runs.filter(run => run.execution_status === 'unsupported').length,
    error_rule_count: runs.filter(run => run.execution_status === 'error').length,
    derived_rule_count: runs.filter(run => run.evidence_mode === 'derived').length,
  };
  // Metadata-only cleanup must not turn document admission into a completed thesis check.
  if (runs.length !== originalRuns.length) next.summary = displayedReportSummary({ ...next, summary });
  if (Array.isArray(result.finding_reviews)) next.finding_reviews = result.finding_reviews.filter(item => !isRetiredPaperLintRule(item.rule_id));
  for (const field of ['completed_rule_ids', 'total_rule_ids']) {
    if (Array.isArray(result[field])) next[field] = result[field].filter(id => !isRetiredPaperLintRule(id));
  }
  if (result.document_validation?.skipped_rule_ids) next.document_validation = { ...result.document_validation,
    skipped_rule_ids: result.document_validation.skipped_rule_ids.filter(id => !isRetiredPaperLintRule(id)) };
  if (result.incremental) next.incremental = Object.fromEntries(Object.entries(result.incremental).map(([key, value]) =>
    [key, key.endsWith('_rule_ids') && Array.isArray(value) ? value.filter(id => !isRetiredPaperLintRule(id)) : value]));
  return next;
}

/** Shared numeric presentation derivation; canonical result data is never changed. */
export function numericDisplayFindings(run) {
  const params = run.params || {};
  const conditions = Array.isArray(params.preconditions) ? params.preconditions : [];
  if (conditions.some(c => c.passed === false)) return [];
  const rows = Array.isArray(params.numeric_results) ? params.numeric_results : null;
  if (!rows) return run.findings || [];
  const errors = Array.isArray(params.validation_errors) ? params.validation_errors : [];
  return rows.filter(row => ['inconsistent', 'inconclusive'].includes(row.status)
    && !errors.some(error => error.declaration_id === row.declaration_id)
    && !/^结果校验未通过|.*核验执行失败/.test(String(row.reason || '')))
    .map(row => {
      const old = run.findings?.find(f => f.finding_id === `${numericRule}_${row.declaration_id}`);
      const evidence = Array.isArray(row.evidence)
        ? row.evidence.filter(item => Boolean(item && typeof item === 'object'))
        : [];
      const evidenceLabels = new Map(
        evidence
          .map(item => String(item.candidate_id || item.id || ''))
          .filter(Boolean)
          .map((id, index) => [id, `实验结果证据${index + 1}`]),
      );
      let fallbackEvidenceIndex = evidenceLabels.size + 1;
      const readableReason = String(row.reason || '')
        .replace(/\b[dD]\d+\s*:\s*[A-Za-z]\d+\b/g, id => {
        const existing = evidenceLabels.get(id.replace(/\s/g, ''));
        if (existing) return existing;
        const label = `实验结果证据${fallbackEvidenceIndex++}`;
        evidenceLabels.set(id.replace(/\s/g, ''), label);
        return label;
        })
        // Page navigation is rendered separately and uses the verified anchor
        // locations; do not expose model-supplied page claims in the explanation.
        .replace(/第\s*\d+(?:\s*[、,]\s*\d+)*\s*页/g, '')
        .replace(/页码\s*[:：]?\s*\d+(?:\s*[、,]\s*\d+)*/g, '')
        .replace(/[ \t]{2,}/g, ' ')
        .replace(/\s+([，。；：、])/g, '$1')
        .trim();
      const abstractAnchors = Array.isArray(row.abstract_anchors)
        ? row.abstract_anchors.map(anchor => ({ ...anchor, label: '摘要数值论点' }))
        : [];
      const evidenceAnchors = Array.isArray(row.evidence_anchors)
        ? row.evidence_anchors.map((anchor, index) => ({
            ...anchor,
            label: evidenceLabels.get(String(anchor.anchor_id || '')) || `实验结果证据${index + 1}`,
          }))
        : [];
      const anchors = [...abstractAnchors, ...evidenceAnchors];
      return { ...old, finding_id: `${numericRule}_${row.declaration_id}`, rule_id: numericRule,
        severity: row.status === 'inconsistent' ? 'warning' : 'info',
        message: `${row.status === 'inconsistent' ? '论点与论据不一致' : '论据不明确'}：${readableReason}`,
        suggestion: row.suggestion || '', anchors: anchors.length ? anchors : old?.anchors,
        location: anchors[0]?.location || old?.location };
    });
}
