export const REPAIR_FAILURE_FEEDBACK_PREFIX = 'repair-generation:';
// Published rule IDs cannot use this reserved storage namespace.
export const repairFailureFeedbackRuleId = ruleId => REPAIR_FAILURE_FEEDBACK_PREFIX + ruleId;
