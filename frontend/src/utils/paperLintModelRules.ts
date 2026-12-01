import type { PaperLintModelOption, PaperLintModelProvider, PaperLintRule } from '../api/paperLint';
const MODEL_RULES = new Set(['bilingual_abstract_consistency_check', 'bilingual_keywords_correspondence_check',
  'typo_detection_check', 'abstract_numeric_consistency_check']);
export function modelAwareRules(rules: PaperLintRule[], provider: PaperLintModelProvider, options: PaperLintModelOption[] = []): PaperLintRule[] {
  if (provider !== 'external' || !options.some(option => option.provider === provider && option.available)) return rules;
  return rules.map(rule => MODEL_RULES.has(rule.rule_id) ? { ...rule, available: true, availability_reason: null } : rule);
}
