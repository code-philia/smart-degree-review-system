import { createRequire } from 'node:module';
import fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { expect, it } from 'vitest';
const require = createRequire(import.meta.url);
const service = require('../src/normative/reviewPilotPaperLintService');
const { documentRejectionResult } = require('../src/normative/paperDocumentAdmission');

it.each([
  { missing_sections: ['摘要'], incomplete_sections: [], reason: '核心章节缺失：摘要。', expected: '缺失' },
  { missing_sections: [], incomplete_sections: ['英文摘要'], reason: '英文摘要不完整：未识别到本摘要的关键词收尾。', expected: '不完整' },
])('shows a structural failure with an appropriate correction: $expected', assessment => {
  const result = documentRejectionResult({ ...assessment, status: 'rejected', reason_code: 'paper_structure_incomplete' }, ['required_section_completeness_check']);
  const finding = result.rule_runs[0].findings[0];
  expect(finding.message).toContain(assessment.expected);
  expect(finding.suggestion).toContain('摘要');
  expect(finding.suggestion).not.toContain('推荐表');
  expect(result.summary).toMatchObject({ error_finding_count: 1, rule_count: 0 });
  expect(result.document_validation.skipped_rule_ids).toEqual(['required_section_completeness_check']);
});

it('does not prescribe thesis-only keywords to a research article', () => {
  const result = documentRejectionResult({ status: 'rejected', reason_code: 'paper_structure_incomplete',
    profile: 'research-article', missing_sections: ['摘要'], incomplete_sections: [], reason: '摘要缺失。' }, []);
  expect(result.rule_runs[0].findings[0].suggestion).not.toContain('关键词');
});

it.each([
  { missing_sections: ['摘要'], incomplete_sections: [], reason: '缺少中文摘要。', label: '缺少中文摘要' },
  { missing_sections: ['英文摘要'], incomplete_sections: [], reason: '缺少英文摘要（Abstract）。', label: '缺少英文摘要（Abstract）' },
  { missing_sections: [], incomplete_sections: ['摘要'], reason: '中文摘要不完整：未识别到本摘要的非空关键词收尾。', label: '中文摘要不完整' },
  { missing_sections: [], incomplete_sections: ['英文摘要'], reason: '英文摘要（Abstract）不完整：未识别到本摘要的非空关键词收尾。', label: '英文摘要（Abstract）不完整' },
])('keeps the specific cause in the report and progress summary: $label', assessment => {
  const result = documentRejectionResult({ ...assessment, profile: 'chinese-thesis',
    status: 'rejected', reason_code: 'paper_structure_incomplete' }, ['required_section_completeness_check', 'keyword_count_check']);
  const run = result.rule_runs[0];
  expect(run.message).toContain(assessment.label);
  expect(run.findings[0].message).toContain(assessment.label);
  expect(run.message).toContain('所有学位论文规则均未检测');
  expect(run.findings[0].suggestion).toContain(assessment.label.replace(/^缺少/, '').replace(/不完整$/, ''));
  expect(result.rule_runs).toHaveLength(1);
  expect(result.summary).toMatchObject({ error_finding_count: 1, completed_rule_count: 0, rule_count: 0 });
});

it('keeps a malformed rejection payload from bypassing the severe blocked report', () => {
  const result = documentRejectionResult({ status: 'rejected', reason_code: 'paper_structure_incomplete',
    missing_sections: {}, incomplete_sections: null, reason: '结构校验失败。' }, ['sjtu_rule_18']);
  expect(result.summary).toMatchObject({ error_finding_count: 1, rule_count: 0 });
  expect(result.rule_runs[0].findings[0].suggestion).toContain('核心章节');
});

it('shows one severe language-gate card with a supported-language correction and skipped rules', () => {
  const selected = ['sjtu_rule_18', 'abstract_numeric_consistency_check'];
  const result = documentRejectionResult({ status: 'rejected', stage: 'language',
    reason_code: 'unsupported_thesis_language', reason: '该论文不是中文或英文的学位论文' }, selected);
  expect(result.rule_runs).toEqual([expect.objectContaining({
    rule_id: 'document_type_check', severity: 'error',
    findings: [expect.objectContaining({ severity: 'error', message: '该学位论文不是中文或英文的学位论文' })],
  })]);
  expect(result.summary).toMatchObject({ rule_count: 0, completed_rule_count: 0, error_finding_count: 1 });
  expect(result.document_validation.skipped_rule_ids).toEqual(selected);
});

it('uses degree thesis wording in a new generic document admission card', () => {
  const reason = '未能确认论文正文及学术结构；文件可能为非论文、仅有封面或文字不可读取的扫描件。';
  const result = documentRejectionResult({ status: 'rejected', reason_code: 'paper_identity_unconfirmed', reason }, []);
  const [run] = result.rule_runs;
  const summary = '无法确认上传的 PDF 是学位论文，不能被 Paper Model 解析编译。所有学位论文规则均未检测。';
  expect(result.ruleset.name).toBe('学位论文编译校验');
  expect(run.message).toBe(summary);
  expect(run.findings).toEqual([expect.objectContaining({
    message: summary + ' 未能确认学位论文正文及学术结构；文件可能为非学位论文、仅有封面或文字不可读取的扫描件。',
    suggestion: '请上传学位论文正文 PDF；推荐表、申请材料、说明文档等不能作为学位论文检测。',
  })]);
  expect(result.document_validation.reason).toBe(reason);
});

it.each([
  ['research_article_not_thesis', '系统只支持学位论文，不支持会议期刊论文检测，也不支持学位论文草稿检测。'],
  ['thesis_proposal_not_thesis', '系统只支持学位论文，不支持开题报告检测。'],
])('reports %s as a severe document admission failure', (reason_code, message) => {
  const selected = ['sjtu_rule_18', 'abstract_numeric_consistency_check'];
  const result = documentRejectionResult({ status: 'rejected', stage: 'identity', compiled: false,
    reason_code, reason: '内部分类原因。' }, selected);
  expect(result.rule_runs).toEqual([expect.objectContaining({
    rule_id: 'document_type_check', severity: 'error',
    message,
    findings: [expect.objectContaining({ finding_id: 'document_not_paper', severity: 'error',
      message,
      suggestion: '请上传正文为中文或英文的学位论文 PDF。' })],
  })]);
  expect(result.document_validation.skipped_rule_ids).toEqual(selected);
  expect(result.summary).toMatchObject({ rule_count: 0, completed_rule_count: 0, error_finding_count: 1 });
});

it.skipIf(process.platform === 'win32').each(['rejected', 'broken', 'crashed', 'stale', 'identity-only', 'truncated-proof', 'incomplete-proof', 'structure', 'language', 'article', 'compiled-article', 'proposal', 'invalid-proposal', 'no-text', 'invalid-no-text'])('blocks all detectors and records one severe document finding when admission is %s', async mode => {
  const directory = await fs.mkdtemp(path.join(os.tmpdir(), 'paper-admission-test-'));
  const worker = path.join(directory, 'worker');
  const calls = path.join(directory, 'calls');
  await fs.writeFile(worker, `#!${process.execPath}
const fs=require('fs'),crypto=require('crypto');
const args=process.argv.slice(2);
fs.appendFileSync(${JSON.stringify(calls)},JSON.stringify(args)+'\\n');
if(args[0].endsWith('check_paper_document.py')) {
 if(${JSON.stringify(mode)}==='compiled-article') {
  const required=['摘要','引言','主体','结论','参考文献'];
  console.log(JSON.stringify({version:'paper-admission/2.0',status:'accepted',reason_code:'paper_structure_confirmed',
   reason:'已识别研究论文结构。',compiled:true,stage:'complete',
   structure:{status:'accepted',profile:'research-article',required_sections:required,
    observed_sections:Object.fromEntries(required.map(name=>[name,true])),missing_sections:[],incomplete_sections:[]},
   sha256:crypto.createHash('sha256').update(fs.readFileSync(args[1])).digest('hex')}));process.exit(0);
 }
 if(${JSON.stringify(mode)}==='article') {
  console.log(JSON.stringify({version:'paper-admission/2.0',status:'rejected',stage:'identity',compiled:false,
   reason_code:'research_article_not_thesis',reason:'上传的 PDF 是独立的研究论文，不是学位论文。',
   sha256:crypto.createHash('sha256').update(fs.readFileSync(args[1])).digest('hex')}));process.exit(0);
 }
 if(['proposal','invalid-proposal'].includes(${JSON.stringify(mode)})) {
  console.log(JSON.stringify({version:'paper-admission/2.0',status:'rejected',stage:'identity',
   compiled:${JSON.stringify(mode)}==='invalid-proposal',reason_code:'thesis_proposal_not_thesis',reason:'明确的开题报告。',
   sha256:crypto.createHash('sha256').update(fs.readFileSync(args[1])).digest('hex')}));process.exit(0);
 }
 if(['no-text','invalid-no-text'].includes(${JSON.stringify(mode)})) {
  console.log(JSON.stringify({version:'paper-admission/2.0',status:'rejected',stage:'identity',compiled:false,
   reason_code:'pdf_no_extractable_text',reason:'PDF 没有可提取的文本。',
   signals:{text_units:${JSON.stringify(mode)}==='no-text'?0:5},
   sha256:crypto.createHash('sha256').update(fs.readFileSync(args[1])).digest('hex')}));process.exit(0);
 }
 if(${JSON.stringify(mode)}==='language') {
  console.log(JSON.stringify({version:'paper-admission/2.0',status:'rejected',stage:'language',compiled:false,
   reason_code:'unsupported_thesis_language',reason:'该论文不是中文或英文的学位论文',
   language_assessment:{status:'unsupported',examined_pages:100,decisive_pages:95},
   sha256:crypto.createHash('sha256').update(fs.readFileSync(args[1])).digest('hex')}));process.exit(0);
 }
 if(${JSON.stringify(mode)}==='crashed') process.exit(2);
 if(${JSON.stringify(mode)}==='broken') { console.log('{}'); process.exit(0); }
 if(${JSON.stringify(mode)}==='truncated-proof') {
  console.log(JSON.stringify({version:'paper-admission/2.0',status:'accepted',reason_code:'paper_structure_confirmed',reason:'paper',compiled:true,stage:'complete',
   sha256:crypto.createHash('sha256').update(fs.readFileSync(args[1])).digest('hex'),
   structure:{status:'accepted',profile:'chinese-thesis',required_sections:['摘要'],observed_sections:{摘要:true},missing_sections:[]}}));process.exit(0);
 }
 if(${JSON.stringify(mode)}==='incomplete-proof') {
  const required=['摘要','英文摘要','关键词','目录','引言','主体','结论','参考文献'];
  console.log(JSON.stringify({version:'paper-admission/2.0',status:'accepted',reason_code:'paper_structure_confirmed',reason:'paper',compiled:true,stage:'complete',
   sha256:crypto.createHash('sha256').update(fs.readFileSync(args[1])).digest('hex'),
   structure:{status:'accepted',profile:'chinese-thesis',required_sections:required,observed_sections:Object.fromEntries(required.map(name=>[name,true])),missing_sections:[],incomplete_sections:['英文摘要']}}));process.exit(0);
 }
 console.log(JSON.stringify({version:'paper-admission/2.0',status:${JSON.stringify(mode)}==='identity-only'?'accepted':'rejected',
 reason_code:${JSON.stringify(mode)}==='structure'?'paper_structure_incomplete':${JSON.stringify(mode)}==='identity-only'?'paper_structure_confirmed':'non_paper_identity',
 reason:${JSON.stringify(mode)}==='structure'?'缺少必需章节：结论。':'推荐表不是论文。',
 sha256:${JSON.stringify(mode)}==='stale'?'0'.repeat(64):crypto.createHash('sha256').update(fs.readFileSync(args[1])).digest('hex')}));
} else if(args[0]==='-c') process.exit(0);
else { console.error('DETECTOR MUST NOT RUN');process.exit(9); }
`, { mode: 0o700 });
  const keys = ['PAPER_MODEL_PYTHON', 'FIVE_RULE_PYTHON', 'SJTU_API_KEY', 'SJTU_API_BASE_URL', 'SJTU_API_MODEL'];
  const previous = Object.fromEntries(keys.map(key => [key, process.env[key]]));
  Object.assign(process.env, { PAPER_MODEL_PYTHON: worker, FIVE_RULE_PYTHON: worker,
    SJTU_API_KEY: 'no-network', SJTU_API_BASE_URL: 'https://invalid.test', SJTU_API_MODEL: 'test' });
  try {
    const selectedRuleIds = ['sjtu_rule_18', 'abstract_numeric_consistency_check'];
    const snapshots = [];
    const checked = await service.runPaperLint({ pdfBuffer: Buffer.from('%PDF-test'), selectedRuleIds,
      externalProcessingConsent: true, onProgress: async progress => snapshots.push(progress) });
    expect(checked.result.document_validation.status).toBe('rejected');
    expect(checked.result.rule_runs).toHaveLength(1);
    expect(checked.result.rule_runs[0]).toMatchObject({ rule_id: 'document_type_check', severity: 'error',
      outcome: 'issues_found', execution_status: 'completed', findings: [expect.objectContaining({ severity: 'error' })] });
    expect(checked.result.summary).toMatchObject({ finding_count: 1, error_finding_count: 1, rule_count: 0, completed_rule_count: 0 });
    if (mode === 'structure') {
      expect(checked.result.rule_runs[0].findings[0].message).toContain('缺少必需章节：结论。');
      expect(checked.result.rule_runs[0].findings[0].message).toContain('Paper Model 编译失败');
    }
    if (mode === 'language') {
      expect(checked.result.rule_runs[0].findings[0].message).toBe('该学位论文不是中文或英文的学位论文');
      expect(checked.result.document_validation.skipped_rule_ids).toEqual(selectedRuleIds);
      expect(snapshots.at(-1).completed_rule_ids).toEqual([]);
    }
    if (mode === 'article') {
      expect(checked.result.document_validation.reason_code).toBe('research_article_not_thesis');
      expect(checked.result.rule_runs[0].message).toBe('系统只支持学位论文，不支持会议期刊论文检测，也不支持学位论文草稿检测。');
      expect(snapshots.at(-1).completed_rule_ids).toEqual([]);
    }
    if (mode === 'proposal') {
      expect(checked.result.document_validation).toMatchObject({ reason_code: 'thesis_proposal_not_thesis',
        compiled: false, skipped_rule_ids: selectedRuleIds });
      expect(checked.result.rule_runs[0].message).toBe('系统只支持学位论文，不支持开题报告检测。');
      expect(snapshots.at(-1).completed_rule_ids).toEqual([]);
    }
    if (mode === 'no-text') {
      expect(checked.result.document_validation.reason_code).toBe('pdf_no_extractable_text');
      expect(checked.result.rule_runs[0].findings[0].message)
        .toBe('PDF 没有可提取的文本，请从源文件重新导出可选中、可搜索文字的 PDF 后再上传。');
      expect(snapshots.at(-1).completed_rule_ids).toEqual([]);
    }
    if (['compiled-article', 'invalid-proposal', 'invalid-no-text'].includes(mode)) {
      expect(checked.result.document_validation.reason_code).toBe('validation_unavailable');
    }
    if (mode === 'rejected') expect(checked.result.document_validation.reason_code).toBe('non_paper_identity');
    expect(snapshots.at(-1).rule_runs.map(run => run.rule_id)).toEqual(['document_type_check']);
    const invoked = (await fs.readFile(calls, 'utf8')).trim().split('\n').map(row => JSON.parse(row));
    expect(invoked.filter(args => args[0] !== '-c')).toEqual([[expect.stringContaining('check_paper_document.py'), expect.any(String)]]);
  } finally {
    for (const [key, value] of Object.entries(previous)) { if (value === undefined) delete process.env[key]; else process.env[key] = value; }
    await fs.rm(directory, { recursive: true, force: true });
  }
});


it('shows the exact re-export instruction once for a PDF with no extractable text', () => {
  const selected = ['required_section_completeness_check', 'abstract_numeric_consistency_check'];
  const result = documentRejectionResult({ status: 'rejected', stage: 'identity', compiled: false,
    reason_code: 'pdf_no_extractable_text', reason: 'PDF 没有可提取的文本。', signals: { text_units: 0 } }, selected);
  const message = 'PDF 没有可提取的文本，请从源文件重新导出可选中、可搜索文字的 PDF 后再上传。';
  expect(result.rule_runs).toEqual([expect.objectContaining({
    rule_id: 'document_type_check', severity: 'error', message,
    findings: [expect.objectContaining({ finding_id: 'pdf_no_extractable_text', message, suggestion: '' })],
  })]);
  expect(result.summary).toMatchObject({ rule_count: 0, completed_rule_count: 0, error_finding_count: 1 });
  expect(result.document_validation.skipped_rule_ids).toEqual(selected);
});
