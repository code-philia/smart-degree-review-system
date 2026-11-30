import { expect, it } from 'vitest';
import { createRequire } from 'node:module';
const require=createRequire(import.meta.url);
const registry=require('../rules/registry');
const service=require('../src/normative/reviewPilotPaperLintService');
it('keeps both reference-verification generations offline while preserving their definitions',async()=>{
  const ids=registry.getEnabledMvpRuleIds();
  expect(ids).not.toContain('reference_verification_check');expect(ids).not.toContain('sjtu_rule_32');
  expect(registry.getRuleDefinition('reference_verification_check')).not.toBeNull();
  const catalog=await service.getPaperLintCatalog({refresh:true});
  expect(catalog.rules.find(r=>r.rule_id==='reference_verification_check')).toBeUndefined();
  expect(()=>service.validateSelectedRuleIds(catalog,['reference_verification_check'])).toThrow(/已下线/);
  expect(()=>service.validateSelectedRuleIds(catalog,['sjtu_rule_32'])).toThrow(/已下线/);
});
it('hides both generations in responses while leaving the archived input intact',async()=>{
  const {visiblePaperLintResult}=await import('../../shared/paper-lint-presentation.mjs');
  const current={rule_id:'reference_verification_check',execution_status:'completed',findings:[{message:'new',severity:'info'}]};
  const source={rule_runs:[{rule_id:'sjtu_rule_32',findings:[{message:'old'}]},current]};const raw=JSON.stringify(source);
  expect(visiblePaperLintResult(source).rule_runs).toEqual([]);expect(JSON.stringify(source)).toBe(raw);
});
