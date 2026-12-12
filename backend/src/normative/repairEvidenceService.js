const fs = require('fs/promises');
const path = require('path');
const { execFile } = require('child_process');
const { promisify } = require('util');
const { appendEvidence, TYPO_REPAIR_RULE_IDS, TYPO_SOURCE_EVIDENCE_ID, getTypoOriginal, getTypoPage } = require('./legacyRepairAdapter');
const { buildArchiveRepairRequest, getArchiveFinding } = require('./repairSuggestionService');

const execFileAsync = promisify(execFile);
const SCRIPT = path.resolve(__dirname, '../../scripts/repair_pdf_evidence.py');
const DEFAULT_ARCHIVE_ROOT = '/opt/sjtu-archive-479';

function problem(status, message) {
  const error = new Error(message);
  error.status = status;
  return error;
}

async function resolveArchivePdfPath(relativePath, archiveRoot = process.env.ARCHIVE_SCAN_ROOT || DEFAULT_ARCHIVE_ROOT) {
  const root = await fs.realpath(archiveRoot);
  const candidate = await fs.realpath(path.resolve(root, relativePath));
  if (!candidate.startsWith(root + path.sep) || !candidate.toLowerCase().endsWith('.pdf')) {
    throw problem(404, '归档论文不存在');
  }
  const stat = await fs.stat(candidate);
  if (!stat.isFile()) throw problem(404, '归档论文不存在');
  return candidate;
}

function parseExtractorOutput(stdout) {
  const raw = String(stdout || '').trim();
  // Some malformed-but-readable PDFs make MuPDF write parser diagnostics to
  // stdout before this script emits its JSON payload. Keep accepting that
  // payload, while still rejecting anything that is not a JSON object.
  const jsonStart = raw.startsWith('{') ? 0 : raw.indexOf('\n{');
  const output = JSON.parse(jsonStart > 0 ? raw.slice(jsonStart + 1) : raw);
  if (!output || typeof output.text !== 'string') throw new Error('invalid output');
  return output;
}

function typoExtractorArgs(request) {
  if (!TYPO_REPAIR_RULE_IDS.has(request?.rule?.rule_id)) return [];
  const { finding } = request;
  const original = getTypoOriginal(finding);
  const page = getTypoPage(finding);
  if (!original || !page) return [];
  const glyphs = finding.location.character_rects;
  if (glyphs == null || (Array.isArray(glyphs) && !glyphs.length)) {
    // Older detections only have a line rectangle. The extractor requires a
    // unique occurrence inside it before treating that glyph as evidence.
    return ['--typo-original', original];
  }
  if (!Array.isArray(glyphs) || glyphs.length !== 1) return [];
  const glyph = glyphs[0];
  const coords = ['x1', 'y1', 'x2', 'y2'].map(key => glyph?.[key]);
  if (Number(glyph?.page_number) !== page || !coords.every(Number.isFinite)
      || coords[0] >= coords[2] || coords[1] >= coords[3]) return [];
  return ['--typo-original', original, '--typo-glyph', ...coords.map(String)];
}

async function extractPdfContext(pdfPath, location, request) {
  const page = Number(location?.page_number || location?.bounding_rect?.page_number);
  if (!Number.isSafeInteger(page) || page < 1) throw problem(422, '告警缺少有效 PDF 页码');
  const box = location?.bounding_rect || {};
  const reference = request?.rule?.rule_id === 'sjtu_rule_24'
    ? /[\[［]([1-9]\d*)[\]］]/.exec(request.finding?.message || location?.text_excerpt || '') : null;
  const python = process.env.REPAIR_EVIDENCE_PYTHON || process.env.SIX_RULE_PYTHON ||
    process.env.FIVE_RULE_PYTHON || process.env.REVIEW_PILOT_PYTHON || 'python3';
  let stdout;
  try {
    ({ stdout } = await execFileAsync(python, [SCRIPT, '--pdf', pdfPath, '--page', String(page),
      ...(reference ? ['--reference-number', reference[1]] : []),
      ...typoExtractorArgs(request),
      ...(['x1', 'y1', 'x2', 'y2'].every((key) => Number.isFinite(box[key]))
        ? ['--x1', String(box.x1), '--y1', String(box.y1), '--x2', String(box.x2), '--y2', String(box.y2)]
        : [])], {
      timeout: 30000, maxBuffer: 1024 * 1024, encoding: 'utf8', env: { ...process.env, PYTHONIOENCODING: 'utf-8' },
    }));
  } catch (error) {
    const unavailable = error.code === 'ENOENT' || /No module named ['"]?pymupdf/.test(error.stderr || '');
    throw problem(unavailable ? 503 : 502, unavailable
      ? 'PDF 上下文提取器不可用：请配置 REPAIR_EVIDENCE_PYTHON 并安装 PyMuPDF'
      : 'PDF 上下文提取失败，请检查 PDF 或服务器日志');
  }
  try {
    const output = parseExtractorOutput(stdout);
    const segments = Array.isArray(output.segments)
      ? output.segments.filter((segment) => segment && typeof segment.text === 'string' && segment.text.trim())
      : [];
    return {
      ...output,
      segments: segments.length ? segments : [{ page_number: output.page_number, relation: 'target', text: output.text }],
    };
  } catch {
    throw problem(502, 'PDF 上下文提取器返回了无法解析的结果');
  }
}

function appendExtractedContext(request, extracted, location, sourceRefPrefix) {
  const enriched = extracted.segments.reduce((next, segment) => appendEvidence(next, {
    evidence_id: `pdf-context-${next.evidence.length + 1}`,
    source_kind: 'pdf_text',
    text: segment.text,
    page_number: segment.page_number,
    location,
    source_ref: `${sourceRefPrefix}#page=${segment.page_number}&relation=${segment.relation || 'target'}`,
  }), request);
  if (TYPO_REPAIR_RULE_IDS.has(request.rule.rule_id)) {
    const page = getTypoPage(request.finding);
    const span = extracted.typo_source_span;
    const original = getTypoOriginal(request.finding);
    if (!page || extracted.page_number !== page || !span || !original || span.original !== original
        || typeof span.prefix !== 'string' || typeof span.suffix !== 'string') return enriched;
    return appendEvidence(enriched, {
      evidence_id: TYPO_SOURCE_EVIDENCE_ID,
      source_kind: 'pdf_text',
      text: span.prefix + original + span.suffix,
      page_number: page,
      location,
      source_ref: `${sourceRefPrefix}#page=${page}&relation=source_span`,
      typo_span: { start: span.prefix.length, end: span.prefix.length + original.length },
    });
  }
  if (request.rule.rule_id !== 'sjtu_rule_24' || !extracted.reference_usage) return enriched;
  return appendEvidence(enriched, {
    evidence_id: 'reference-usage-audit', source_kind: 'retrieval',
    text: '本地全文引注核查（同一PDF、与检测规则相同的解析器；仅证明所列PDF文本范围内的引用情况）：\n'
      + JSON.stringify(extracted.reference_usage),
    page_number: extracted.reference_usage.entry_page || location?.page_number,
    source_ref: `${sourceRefPrefix}#reference_usage`,
  });
}

async function buildArchiveRepairRequestWithPdfContext({ jobId, documentId, ruleId, findingId }) {
  const request = await buildArchiveRepairRequest({ jobId, documentId, ruleId, findingId });
  const { document, finding } = await getArchiveFinding(jobId, documentId, ruleId, findingId);
  const typo = TYPO_REPAIR_RULE_IDS.has(ruleId);
  if (typo && !getTypoPage(request.finding)) return request;
  const pdfPath = await resolveArchivePdfPath(document.relative_path);
  const extracted = await extractPdfContext(pdfPath, finding.location, request);
  if (!typo && !extracted.text.trim()) throw problem(422, 'PDF 目标位置未提取到可用文本上下文');
  return appendExtractedContext(
    request,
    extracted,
    finding.location,
    `legacy_archive:pdf_context:${document.relative_path}`,
  );
}

module.exports = {
  buildArchiveRepairRequestWithPdfContext,
  appendExtractedContext,
  extractPdfContext,
  parseExtractorOutput,
  resolveArchivePdfPath,
};
