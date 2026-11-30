import { describe, expect, it } from 'vitest';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { appendExtractedContext, parseExtractorOutput } = require('../src/normative/repairEvidenceService');

function request() {
  return {
    rule: { rule_id: 'sjtu_rule_15' },
    finding: { finding_id: 'finding-1', message: '图 2.3 未被全文引用' },
    evidence: [{ evidence_id: 'legacy-evidence-1', source_kind: 'pdf_text', text: '图 2.3', page_number: 31, source_ref: 'finding' }],
    context_sha256: 'old',
  };
}

describe('adaptive PDF repair context', () => {
  it('keeps the reference scan and complete entry alongside local PDF context', () => {
    const original = { ...request(), rule: {rule_id:'sjtu_rule_24'} };
    const result = appendExtractedContext(original, {
      segments: [{page_number:156,relation:'target',text:'[157] BRYANT R E. Data-Intensive Supercomputing.'}],
      reference_usage: {reference_number:157,status:'verified_uncited',citation_found:false,
        scope_pages:[1,2,3],scope_line_count:90,entry_page:156,
        entry_text:'[157] BRYANT R E. Data-Intensive Supercomputing.',bibliography_entries:157},
    }, {page_number:156}, 'paper_lint_report:pdf_context:report-1');
    const proof = result.evidence.find(item=>item.evidence_id==='reference-usage-audit');
    expect(proof).toMatchObject({source_kind:'retrieval',page_number:156});
    expect(JSON.parse(proof.text.slice(proof.text.indexOf('{')))).toMatchObject({
      reference_number:157,status:'verified_uncited',citation_found:false,scope_pages:[1,2,3],
      entry_text:'[157] BRYANT R E. Data-Intensive Supercomputing.',
    });
    expect(result.evidence.some(item=>item.text.includes('[157] BRYANT'))).toBe(true);
    expect(result.context_sha256).not.toBe(original.context_sha256);
    expect(original.evidence).toHaveLength(1);
  });
  it('accepts a JSON payload preceded by MuPDF parser diagnostics', () => {
    const result = parseExtractorOutput('MuPDF error: syntax error: unknown keyword: qq\n\n{"page_number":93,"text":"图 3.11","segments":[]}');
    expect(result).toMatchObject({ page_number: 93, text: '图 3.11' });
  });

  it('preserves each extracted page as separately traceable evidence', () => {
    const result = appendExtractedContext(request(), {
      segments: [
        { page_number: 30, relation: 'before', text: '第 30 页相关正文。' },
        { page_number: 31, relation: 'target', text: '第 31 页图题。' },
        { page_number: 32, relation: 'after', text: '第 32 页后续正文。' },
      ],
    }, { page_number: 31 }, 'legacy_archive:pdf_context:paper.pdf');

    expect(result.evidence).toEqual([
      expect.objectContaining({ evidence_id: 'legacy-evidence-1' }),
      expect.objectContaining({ evidence_id: 'pdf-context-2', page_number: 30, source_ref: 'legacy_archive:pdf_context:paper.pdf#page=30&relation=before' }),
      expect.objectContaining({ evidence_id: 'pdf-context-3', page_number: 31, source_ref: 'legacy_archive:pdf_context:paper.pdf#page=31&relation=target' }),
      expect.objectContaining({ evidence_id: 'pdf-context-4', page_number: 32, source_ref: 'legacy_archive:pdf_context:paper.pdf#page=32&relation=after' }),
    ]);
    expect(result.context_sha256).not.toBe('old');
  });
});
