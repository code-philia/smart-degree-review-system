// Retirement affects public selection and presentation, not archived evidence.
export const retiredPaperLintRuleIds = Object.freeze(['sjtu_rule_32', 'reference_verification_check']);
export function isRetiredPaperLintRule(ruleId) {
  return retiredPaperLintRuleIds.includes(ruleId);
}
