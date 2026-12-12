import { afterAll, beforeAll, expect, it } from 'vitest';
import { createRequire } from 'node:module';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const require = createRequire(import.meta.url);
const { buildPaperLintReportRepairRequest, sha256 } = require('../src/normative/legacyRepairAdapter');
const { buildMessages, validateModelAnswer } = require('../src/normative/repairModelProposalService');
const { appendExtractedContext, extractPdfContext } = require('../src/normative/repairEvidenceService');
const { buildPaperLintReportRepairRequestWithPdfContext } = require('../src/normative/paperLintRepairSuggestionService');
const { createPaperLintReport } = require('../src/normative/paperLintReportRepository');
const { createTestDatabaseHarness } = require('../src/database/test_harness');

const python = process.env.REPAIR_EVIDENCE_PYTHON || process.env.SIX_RULE_PYTHON
  || (process.platform === 'win32' ? 'python' : 'python3');
const harness = createTestDatabaseHarness({ label: 'typo-repair-suggestions' });
const ruleId = 'typo_detection_check';
const evidenceId = 'typo-source-span';
const previousPage = '上一页的结仑属于另一章节。';
const otherLine = '该模型的结仑与估计值一致。';
const before = '本次试验结仑显示样品稳定，结仑仍需核对。';
const after = '本次试验结论显示样品稳定，结仑仍需核对。';
let directory, pdfPath, pdfSha, geometry, report, findings;
const previousEnv = {};

beforeAll(async () => {
  directory = fs.mkdtempSync(path.join(os.tmpdir(), 'typo-repair-'));
  for (const [key, value] of Object.entries({
    REPAIR_EVIDENCE_PYTHON: python,
    PAPER_LINT_REPORTS_DIR: path.join(directory, 'reports'),
  })) {
    previousEnv[key] = process.env[key];
    process.env[key] = value;
  }
  pdfPath = path.join(directory, 'test.pdf');
  const result = execFileSync(python, ['-c', [
    'import json, pymupdf, sys',
    'doc = pymupdf.open()',
    'p = doc.new_page()',
    `p.insert_text((45, 150), ${JSON.stringify(previousPage)}, fontname="china-s")`,
    'p = doc.new_page()',
    `p.insert_text((45, 150), ${JSON.stringify(otherLine)}, fontname="china-s")`,
    `p.insert_text((45, 250), ${JSON.stringify(before)}, fontname="china-s")`,
    'doc.set_page_labels([{"startpage": 0, "prefix": "Thesis-", "style": "D", "firstpagenum": 40}])',
    'def rect(bbox):',
    '    return {**dict(zip(("x1", "y1", "x2", "y2"), bbox)), "page_number": 2}',
    'unique, repeated = [line for block in p.get_text("rawdict")["blocks"] for line in block["lines"]]',
    'chars = [char for span in repeated["spans"] for char in span["chars"]]',
    'matches = [rect(char["bbox"]) for char in chars if char["c"] == "\\u4ed1"]',
    'assert len(matches) == 2',
    'doc.save(sys.argv[1])',
    'print(json.dumps(dict(line=rect(repeated["bbox"]), unique=rect(unique["bbox"]), matches=matches, wrong=rect(chars[0]["bbox"]))))',
  ].join('\n'), pdfPath], { encoding: 'utf8' });
  geometry = JSON.parse(result);
  const pdfBuffer = fs.readFileSync(pdfPath);
  pdfSha = sha256(pdfBuffer);
  const location = {
    page_number: 2, type: 'pdf_bbox', text_excerpt: '仑',
    bounding_rect: geometry.line, character_rects: [geometry.matches[0]],
  };
  const finding = (id, loc) => ({
    finding_id: id, rule_id: ruleId, message: '疑似错别字：仑',
    suggestion: '论', location: loc, anchors: [],
  });
  findings = [
    finding('exact', location),
    finding('other-occurrence', { ...location, character_rects: [geometry.matches[1]] }),
    finding('wrong-glyph', { ...location, character_rects: [geometry.wrong] }),
    finding('ambiguous-line', { ...location, character_rects: undefined }),
    finding('unique-line', { ...location, bounding_rect: geometry.unique, character_rects: undefined }),
  ];
  const db = await harness.setup();
  await db.run("INSERT INTO auth_users (id, username, password_hash, role, scope) VALUES ('owner', 'owner', 'hash', 'STUDENT', 'COLLEGE')");
  report = await createPaperLintReport({
    userId: 'owner', sourceFilename: 'test.pdf', pdfBuffer, selectedRuleIds: [ruleId], reportId: 'typo-report',
    result: { document_validation: { sha256: pdfSha }, rule_runs: [{ rule_id: ruleId, findings }] },
  });
});

afterAll(async () => {
  await harness.cleanup();
  for (const [key, value] of Object.entries(previousEnv)) {
    if (value === undefined) delete process.env[key];
    else process.env[key] = value;
  }
  if (directory) fs.rmSync(directory, { recursive: true, force: true });
});

function build(findingId = 'exact') {
  return buildPaperLintReportRepairRequestWithPdfContext({ reportId: 'typo-report', userId: 'owner', ruleId, findingId });
}

function editFor(request) {
  return JSON.parse(buildMessages(request)[1].content).typo_edit;
}

function proposal(update = {}) {
  return { status: 'suggested', actions: [{ before, after, evidence_ids: [evidenceId], ...update }] };
}

it('generates an exact one-glyph edit for the saved physical page and occurrence', async () => {
  const repair = await build();
  expect(editFor(repair)).toEqual({ page: 2, original: '仑', replacement: '论', before, after });
  expect(JSON.parse(buildMessages(repair)[1].content).evidence[0].evidence_id).toBe(evidenceId);
  expect(validateModelAnswer(proposal({
    instruction: '第 1 页另有一个同样的词。', page_number: 1,
  }), repair)).toEqual({
    status: 'suggested',
    actions: [{
      instruction: `在 PDF 第 2 页标注处，将“仑”修改为“论”。原文为“${before}”，修改后为“${after}”。`,
      evidence_ids: [evidenceId],
    }],
  });
  const second = await build('other-occurrence');
  expect(editFor(second).after).toBe('本次试验结仑显示样品稳定，结论仍需核对。');
  expect(validateModelAnswer(proposal(), second).status).toBe('insufficient_context');
});

it('rejects a saved-style no-op and replacements anchored to other locations', async () => {
  const repair = await build();
  const neighboringPage = repair.evidence.find(item => item.source_ref.includes('relation=before'));
  const oldStyle = {
    status: 'suggested',
    actions: [{
      instruction: '将第1页的“结仑\\n”改为“结仑\\n”。',
      evidence_ids: [neighboringPage.evidence_id],
    }],
  };
  const invalid = [
    oldStyle,
    proposal({ after: before }),
    proposal({ after: after.replace('结论', '结\\n论') }),
    proposal({ before: previousPage, after: previousPage.replace('仑', '论') }),
    proposal({ before: otherLine, after: otherLine.replace('仑', '论') }),
    proposal({ evidence_ids: [neighboringPage.evidence_id] }),
    { status: 'suggested', actions: [...proposal().actions, ...proposal().actions] },
  ];
  for (const answer of invalid) {
    const result = validateModelAnswer(answer, repair);
    expect(result.status).toBe('insufficient_context');
    expect(result.actions[0].instruction).toContain('PDF 第 2 页');
    expect(result.actions[0].instruction).not.toContain('\\n');
  }
  const conflict = validateModelAnswer({ status: 'evidence_conflict', actions: [] }, repair);
  expect(conflict.status).toBe('evidence_conflict');
  expect(conflict.actions[0].instruction).toContain(before);
});

it('requires verified glyph geometry even when surrounding page text contains the target character', async () => {
  for (const id of ['wrong-glyph', 'ambiguous-line']) {
    const repair = await build(id);
    expect(repair.evidence.some(item => item.text.includes(before))).toBe(true);
    expect(editFor(repair)).toBeNull();
    expect(validateModelAnswer(proposal(), repair).status).toBe('insufficient_context');
  }
  const legacy = await build('unique-line');
  expect(editFor(legacy).before).toBe(otherLine);
  expect(validateModelAnswer(proposal({
    before: otherLine, after: otherLine.replace('仑', '论'),
  }), legacy).status).toBe('suggested');
});

it('includes the saved replacement and its exact offset in the generation context identity', async () => {
  const ruleRun = report.result.rule_runs[0];
  const finding = findings[0];
  const buildBase = current => buildPaperLintReportRepairRequest({ report, ruleRun, finding: current, documentSha256: pdfSha });
  const original = buildBase(finding);
  const replacement = buildBase({ ...finding, suggestion: '伦' });
  expect(replacement.context_sha256).not.toBe(original.context_sha256);
  const context = await extractPdfContext(pdfPath, finding.location, original);
  const append = extracted => appendExtractedContext(original, extracted, finding.location, 'test:pdf_context:test');
  const corrupted = append({ ...context, page_number: 1 });
  expect(editFor(corrupted)).toBeNull();
  const trusted = append(context);
  const proof = trusted.evidence.find(item => item.evidence_id === evidenceId);
  const cluttered = { ...trusted, evidence: [
    ...Array.from({ length: 8 }, (_, index) => ({
      evidence_id: `unrelated-${index}`, source_kind: 'pdf_text', page_number: 1,
      text: previousPage.repeat(1000), source_ref: 'test:pdf_context:unrelated',
    })),
    proof,
  ] };
  expect(editFor(cluttered).before).toBe(before);
});
