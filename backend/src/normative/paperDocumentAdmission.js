const crypto = require('crypto');
const path = require('path');
const { runPaperLintProcess } = require('./paperLintProcess');
const { summarizeRuleRuns } = require('./localFiveRulePaperLintService');
const { sectionName } = require('./paperStructureChecks');
const { documentCheckText, documentCheckTitle } = require('../../../shared/paper-lint-presentation.mjs');

const DOCUMENT_CHECK_ID = 'document_type_check';
const VERSION = 'paper-admission/2.0';
const SCRIPT = path.resolve(__dirname, '../../scripts/check_paper_document.py');
const NO_EXTRACTABLE_TEXT = 'pdf_no_extractable_text';
const NO_EXTRACTABLE_TEXT_MESSAGE = 'PDF 没有可提取的文本，请从源文件重新导出可选中、可搜索文字的 PDF 后再上传。';
const THESIS_ONLY_MESSAGES = new Map([
  ['thesis_proposal_not_thesis', '系统只支持学位论文，不支持开题报告检测。'],
  ['research_article_not_thesis', '系统只支持学位论文，不支持会议期刊论文检测，也不支持学位论文草稿检测。'],
]);
const THESIS_PROFILES = new Set(['chinese-thesis', 'english-thesis']);
const REQUIRED_SECTIONS = ['摘要', '英文摘要', '关键词', '目录', '引言', '主体', '结论', '参考文献'];

function hasCompiledStructureProof(result) {
  const structure = result.structure;
  const required = REQUIRED_SECTIONS;
  if (result.compiled !== true || !THESIS_PROFILES.has(structure?.profile)
    || !Array.isArray(structure.required_sections)
    || structure.required_sections.length !== required.length
    || !required.every(name => structure.required_sections.includes(name))) return false;
  const missing = structure.missing_sections;
  const incomplete = structure.incomplete_sections;
  if (!Array.isArray(missing) || !Array.isArray(incomplete)
    || new Set(missing).size !== missing.length || new Set(incomplete).size !== incomplete.length
    || ![...missing, ...incomplete].every(name => required.includes(name))
    || incomplete.some(name => missing.includes(name))
    || !required.every(name => structure.observed_sections?.[name] === !missing.includes(name))) return false;
  const partial = missing.length + incomplete.length > 0;
  return result.stage === (partial ? 'partial' : 'complete')
    && result.reason_code === (partial ? 'paper_structure_incomplete' : 'paper_structure_confirmed')
    && structure.status === (partial ? 'rejected' : 'accepted');
}

function hasUnsupportedLanguageProof(result) {
  const evidence = result.language_assessment;
  const examined = evidence?.examined_pages;
  const decisive = evidence?.decisive_pages;
  return result.status === 'rejected' && result.stage === 'language' && result.compiled === false
    && evidence?.status === 'unsupported' && Number.isInteger(examined) && Number.isInteger(decisive)
    && decisive >= 4 && decisive <= examined && decisive * 5 >= examined * 4;
}

function unavailableReferenceRuleIds(assessment, selectedRuleIds) {
  if (assessment.stage !== 'partial' || !assessment.structure?.missing_sections?.includes('参考文献')) return [];
  const dependent = new Set(['sjtu_rule_24', 'sjtu_rule_31', 'sjtu_rule_32', 'sjtu_rule_33']);
  return selectedRuleIds.filter(id => dependent.has(id));
}

async function assessPaperDocument(pdfPath, pdfBuffer, { python, signal } = {}) {
  try {
    const { stdout } = await runPaperLintProcess(python, [SCRIPT, pdfPath], {
      signal, timeoutMs: 30000, maxBytes: 64 * 1024,
      env: { ...process.env, PYTHONIOENCODING: 'utf-8' },
    });
    const result = JSON.parse(stdout);
    const digest = crypto.createHash('sha256').update(pdfBuffer).digest('hex');
    if (!result || result.version !== VERSION || result.sha256 !== digest
      || !['accepted', 'rejected'].includes(result.status)
      || typeof result.reason !== 'string' || !result.reason.trim()
      || (result.status === 'accepted' && !hasCompiledStructureProof(result))
      || (THESIS_ONLY_MESSAGES.has(result.reason_code)
        && (result.status !== 'rejected' || result.stage !== 'identity' || result.compiled !== false))
      || (result.reason_code === NO_EXTRACTABLE_TEXT
        && (result.status !== 'rejected' || result.stage !== 'identity' || result.compiled !== false
          || result.signals?.text_units !== 0))
      || (result.reason_code === 'unsupported_thesis_language' && !hasUnsupportedLanguageProof(result))) {
      throw new Error('Invalid document admission proof');
    }
    return result;
  } catch (error) {
    if (signal?.aborted) throw error;
    // Fail closed: classifier crashes, timeouts and malformed output never admit a PDF.
    return { version: VERSION, status: 'rejected', reason_code: 'validation_unavailable',
      reason: '论文身份校验未完成，请稍后重试；本次未解析 Paper Model，也未执行任何论文规则。' };
  }
}

function documentRejectionResult(assessment, selectedRuleIds) {
  const noExtractableText = assessment.reason_code === NO_EXTRACTABLE_TEXT;
  const confirmed = assessment.reason_code === 'non_paper_identity';
  const unsupportedLanguage = assessment.reason_code === 'unsupported_thesis_language';
  const unsupportedDocumentMessage = THESIS_ONLY_MESSAGES.get(assessment.reason_code);
  const structureError = assessment.reason_code === 'paper_structure_incomplete';
  const compilationError = ['paper_model_compile_failed', 'validation_unavailable'].includes(assessment.reason_code);
  const affectedSections = [...new Set([assessment.missing_sections, assessment.incomplete_sections]
    .flatMap(sections => Array.isArray(sections) ? sections : [])
    .filter(section => typeof section === 'string' && section.trim()))]
    .map(section => sectionName(section, assessment.structure?.profile || assessment.profile));
  const message = noExtractableText ? NO_EXTRACTABLE_TEXT_MESSAGE : documentCheckText(unsupportedDocumentMessage || (unsupportedLanguage ? '该论文不是中文或英文的学位论文' : structureError
    ? `${assessment.reason} Paper Model 编译失败，所有论文规则均未检测。`
    : compilationError ? 'Paper Model 编译校验未完成，所有论文规则均未检测。'
    : confirmed
    ? '上传的 PDF 不是论文，不能被 Paper Model 解析编译。所有论文规则均未检测。'
    : '无法确认上传的 PDF 是论文，不能被 Paper Model 解析编译。所有论文规则均未检测。'));
  const suggestion = noExtractableText ? '' : documentCheckText(unsupportedLanguage || unsupportedDocumentMessage
    ? '请上传正文为中文或英文的学位论文 PDF。' : structureError
    ? `请核对并补齐${affectedSections.length ? affectedSections.join('、') : '缺失或不完整的核心章节'}，上传完整、文字可读取的论文 PDF 后重试。`
    : compilationError ? '请确认论文 PDF 完整且文字可读取，然后重试；若仍失败，请联系管理员核查编译过程，联系邮箱：j82279240@gmail.com'
    : '请上传论文正文 PDF；推荐表、申请材料、说明文档等不能作为论文检测。');
  const run = { rule_id: DOCUMENT_CHECK_ID, rule_run_id: 'document_admission', severity: 'error',
    execution_status: 'completed', evidence_mode: 'native', outcome: 'issues_found',
    message, findings: [{
      finding_id: noExtractableText ? NO_EXTRACTABLE_TEXT : unsupportedLanguage ? 'unsupported_thesis_language' : 'document_not_paper',
      rule_id: DOCUMENT_CHECK_ID,
      severity: 'error', message: noExtractableText || unsupportedLanguage || unsupportedDocumentMessage || structureError
        ? message : message + ' ' + documentCheckText(assessment.reason),
      suggestion }] };
  return { type: 'paper_lint', paper_title: '上传文档的 Paper Model 编译失败',
    ruleset: { id: 'paper-document-admission', name: documentCheckTitle, version_number: 2, version_label: VERSION },
    document_validation: { ...assessment, skipped_rule_ids: [...selectedRuleIds] },
    rule_runs: [run], summary: { ...summarizeRuleRuns([run]), rule_count: 0, completed_rule_count: 0,
      issue_rule_count: 0, derived_rule_count: 0 } };
}

module.exports = { assessPaperDocument, documentRejectionResult, DOCUMENT_CHECK_ID, unavailableReferenceRuleIds };
