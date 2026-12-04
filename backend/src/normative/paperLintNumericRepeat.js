const { createHash } = require('node:crypto');
const { realpathSync } = require('node:fs');
const path = require('node:path');

const NUMERIC_RULE_ID = 'abstract_numeric_consistency_check';
const installedRelease = realpathSync(path.resolve(__dirname, '../../..'))
  .split(path.sep).find((part, index, parts) => parts[index - 1] === 'releases' && /^[a-f0-9]{40}$/.test(part));
const active = new Map();

function numericRepeatScope(pdfBuffer, ruleIds, model, consent) {
  const release = installedRelease || process.env.APP_COMMIT;
  if (!/^[a-f0-9]{40}$/.test(release || '') || model.provider !== 'campus') return null;
  const sha256 = createHash('sha256').update(pdfBuffer).digest('hex');
  const key = createHash('sha256').update(JSON.stringify([
    release, sha256, [...ruleIds].sort(), Boolean(consent), model.model, model.model_version,
    process.env.SJTU_API_BASE_URL || '', process.env.PAPER_NUMERIC_VERIFIER_MODE || 'per_declaration',
  ])).digest('hex');
  return { key, sha256 };
}

function completedNumericDecision(result, scope) {
  const admission = result.document_validation;
  if (admission?.status !== 'accepted' || admission.sha256 !== scope.sha256) return undefined;
  const run = result.rule_runs?.find(item => item.rule_id === NUMERIC_RULE_ID);
  const params = run?.params;
  const coverage = params?.coverage;
  if (run?.execution_status !== 'completed' || !['passed', 'issues_found'].includes(run.outcome)
    || coverage?.complete !== true || !Number.isSafeInteger(coverage.expected) || coverage.expected < 1
    || coverage.returned_valid !== coverage.expected || params.incomplete_coverage || params.failure
    || params.validation_errors?.length || !Array.isArray(run.findings)) return undefined;
  return run;
}

async function acquireNumericRepeat(userId, scope, signal) {
  if (!scope) return undefined;
  const key = JSON.stringify([userId, scope.key]);
  while (!signal.aborted) {
    const previous = active.get(key);
    if (!previous) {
      let finish;
      active.set(key, new Promise(resolve => { finish = resolve; }));
      return () => { active.delete(key); finish(); };
    }
    let wake;
    const aborted = new Promise(resolve => { wake = resolve; });
    signal.addEventListener('abort', wake, { once: true });
    try {
      await Promise.race([previous, aborted]);
    } finally {
      signal.removeEventListener('abort', wake);
    }
  }
}

module.exports = { NUMERIC_RULE_ID, numericRepeatScope, completedNumericDecision, acquireNumericRepeat };
