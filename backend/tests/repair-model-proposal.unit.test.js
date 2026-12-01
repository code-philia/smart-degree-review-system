import { describe, expect, it, afterEach } from 'vitest';
import { createRequire } from 'node:module';
const require = createRequire(import.meta.url);
const { buildMessages, proposeRepair, validateModelAnswer } = require('../src/normative/repairModelProposalService');

const saved = { ...process.env };
afterEach(() => {
  for (const key of ['SJTU_API_KEY', 'SJTU_API_BASE_URL', 'SJTU_API_MODEL', 'SJTU_API_MODEL_VERSION', 'SILICONFLOW_API_KEY', 'SILICONFLOW_ENABLED']) {
    if (saved[key] === undefined) delete process.env[key]; else process.env[key] = saved[key];
  }
});

const request = {
  source: { kind: 'legacy_archive', job_id: 'job', document_id: 'doc', document_sha256: 'a'.repeat(64), detector_version: 'v1' },
  rule: { rule_id: 'sjtu_rule_15', text: '出现未被引用的图。', version: 'v1' },
  finding: { finding_id: 'finding', message: '图 2.3 未被全文引用' },
  context_sha256: 'b'.repeat(64),
  evidence: [{ evidence_id: 'e1', source_kind: 'pdf_text', text: '图 2.3 实验流程', page_number: 12, source_ref: 'test' }],
};

describe('repair model proposal', () => {
  it('uses the report external profile without inheriting the campus endpoint or enabling thinking', async () => {
    process.env.SJTU_API_KEY = 'campus-test-key'; process.env.SJTU_API_BASE_URL = 'https://models.sjtu.edu.cn/api/v1';
    process.env.SJTU_API_MODEL = 'deepseek-chat'; process.env.SILICONFLOW_API_KEY = 'external-test-key'; process.env.SILICONFLOW_ENABLED = '1';
    const response = await proposeRepair(request, {
      modelSelection: { provider: 'external', model: 'deepseek-ai/DeepSeek-V4.1-Flash', model_version: '20261017' },
      fetchImpl: async (url, options) => {
        expect(url).toBe('https://api.siliconflow.cn/v1/chat/completions');
        expect(options.headers.Authorization).toBe('Bearer external-test-key');
        expect(JSON.parse(options.body).enable_thinking).toBe(false);
        expect(JSON.parse(options.body).chat_template_kwargs).toBeUndefined();
        return new Response(JSON.stringify({ choices: [{ message: { content: JSON.stringify({
          status: 'suggested', actions: [{ instruction: '在正文加入引用。', evidence_ids: ['e1'] }],
        }) } }], usage: { prompt_tokens: 20, completion_tokens: 10 } }));
      },
    });
    expect(response.provenance.model).toBe('deepseek-ai/DeepSeek-V4.1-Flash');
  });
  it('retains a reference usage audit when nearby pages fill the evidence slots', () => {
    const audit = {evidence_id:'reference-usage-audit',source_kind:'retrieval',
      text:'本地全文引注核查：'+JSON.stringify({reference_number:157,status:'verified_uncited',entry_text:'[157] BRYANT R E. Data-Intensive Supercomputing.',scope_pages:[1,2,3]}),
      source_ref:'paper_lint_report:pdf_context:report-1#reference_usage'};
    const input = {...request,rule:{rule_id:'sjtu_rule_24'},evidence:[
      ...Array.from({length:9},(_,index)=>({evidence_id:`page-${index}`,source_kind:'pdf_text',
        text:'邻近文献条目'.repeat(900),source_ref:`paper_lint_report:pdf_context:report-1#page=${index}&relation=before`})),audit]};
    const payload=JSON.parse(buildMessages(input)[1].content);
    expect(payload.evidence.find(item=>item.evidence_id==='reference-usage-audit')?.text).toBe(audit.text);
    expect(payload.evidence.length).toBeLessThanOrEqual(8);
    expect(payload.evidence.reduce((total,item)=>total+item.text.length,0)).toBeLessThanOrEqual(12000);
  });

  it('preserves a model explanation of missing context instead of treating it as invalid steps', () => {
    const response = validateModelAnswer({status:'insufficient_context',actions:[],
      missing_context:['需要确认正文是否存在对文献[157]的引用。']},request);
    expect(response.status).toBe('insufficient_context');
    expect(response.actions).toEqual([{instruction:'需要确认正文是否存在对文献[157]的引用。',evidence_ids:[]}]);
    expect(response.missing_context).toEqual(['需要确认正文是否存在对文献[157]的引用。']);
  });

  it('keeps a complete long audit with anchors when the entire input fits the budget', () => {
    const audit={evidence_id:'reference-usage-audit',source_kind:'retrieval',source_ref:'reference_usage',
      text:'本地全文引注核查：'+JSON.stringify({status:'verified_uncited',entry_text:'文献条目'.repeat(750),scope_pages:[1,2,3],entry_truncated:false})};
    const input={...request,rule:{rule_id:'sjtu_rule_24'},evidence:[audit,...Array.from({length:7},(_,i)=>({evidence_id:`anchor-${i}`,source_kind:'retrieval',source_ref:'finding_anchor',text:'短锚点'}))]};
    const payload=JSON.parse(buildMessages(input)[1].content);
    expect(payload.evidence[0].text).toBe(audit.text);
    expect(payload.evidence).toHaveLength(8);
  });

  it('still rejects a claimed successful repair with no actual instructions', () => {
    expect(()=>validateModelAnswer({status:'suggested',actions:[],missing_context:['文字']},request))
      .toThrow(/无效操作步骤/);
  });
  it('returns a structured response from a valid single-model result', async () => {
    process.env.SJTU_API_KEY = 'test-key'; process.env.SJTU_API_BASE_URL = 'https://example.test/v1';
    process.env.SJTU_API_MODEL = 'test-model'; process.env.SJTU_API_MODEL_VERSION = 'test-version';
    const fetchImpl = async () => new Response(JSON.stringify({
      choices: [{ message: { content: JSON.stringify({
        status: 'suggested', actions: [{ instruction: '在正文加入引用。', evidence_ids: ['e1'] }],
      }) } }], usage: { prompt_tokens: 20, completion_tokens: 10 },
    }), { status: 200 });
    const response = await proposeRepair(request, { fetchImpl });
    expect(response.status).toBe('suggested');
    expect(response.schema_version).toBe('repair-response-v2');
    expect(response.usage).toEqual({ input_tokens: 20, output_tokens: 10, attempts: 1 });
    expect(response.provenance.context_sha256).toBe(request.context_sha256);
  });

  it('rejects evidence ids not supplied to the model', () => {
    expect(() => validateModelAnswer({
      status: 'suggested', actions: [{ instruction: '建议。', evidence_ids: ['missing'] }],
    }, request)).toThrow(/不存在的证据/);
  });

  it('instructs the model to make evidence-bound minimal repairs', () => {
    expect(buildMessages(request)[0].content).toContain('证据可靠');
    expect(buildMessages(request)[0].content).toContain('最小修复');
  });
});

it('does not accept citations to evidence omitted by the bounded model input', () => {
  const extended={...request,evidence:Array.from({length:9},(_,i)=>({evidence_id:`e${i}`,source_kind:'pdf_text',text:'context'}))};
  expect(()=>validateModelAnswer({status:'suggested',actions:[{instruction:'建议',evidence_ids:['e8']}]},extended)).toThrow(/不存在的证据/);
});
