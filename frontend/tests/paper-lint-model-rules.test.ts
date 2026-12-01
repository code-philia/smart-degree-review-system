import { expect, it } from 'vitest';
import { modelAwareRules } from '../src/utils/paperLintModelRules';
import type { PaperLintRule } from '../src/api/paperLint';
const rules = [
  { rule_id: 'bilingual_keywords_correspondence_check', title: '关键词', available: false },
  { rule_id: 'sjtu_rule_18', title: '公式', available: true },
] as PaperLintRule[];
it('allows external report reruns to add semantic checks without campus credentials', () => {
  const options = [{ provider: 'external' as const, label: '校外', available: true }];
  expect(modelAwareRules(rules, 'external', options)[0].available).toBe(true);
  expect(modelAwareRules(rules, 'campus', options)[0].available).toBe(false);
  expect(modelAwareRules(rules, 'external', [{ ...options[0], available: false }])[0].available).toBe(false);
  expect(rules[0].available).toBe(false);
});
