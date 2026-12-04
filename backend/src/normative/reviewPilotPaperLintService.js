const { spawn } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { LOCAL_RULES, getLocalRuleAvailability, isLocalRuleId, runLocalFiveRules, summarizeRuleRuns } = require('./localFiveRulePaperLintService');

const { getSixRules, isSixRuleId, runSixRules, SIX_RULE_TIMEOUT_MS } = require('./sixRulePaperLintService');

const { getCompilerRules, isCompilerRuleId, runCompilerRules } = require('./paperCompilerService');
const { RULE_ID: REFERENCE_RULE_ID, referenceVerificationRule, runReferenceVerification } = require('./referenceVerificationService');
const { requireReferenceRuleAccess } = require('../auth/referencePersonalAccess');
const { runPaperLintRuleGroups, settleRuleTasks } = require('./paperLintRuleRunner');
const { createRuleProgressStream, createRunTimeout } = require('./paperLintRuleProgress');
const { listRuleDefinitions } = require('../../rules/registry');
const { isRetiredPaperLintRule } = require('../../../shared/paper-lint-rule-policy.mjs');
const { assessPaperDocument, documentRejectionResult } = require('./paperDocumentAdmission');
const { CORE_RULE_ID, coreStructureRun, mergeCoreRuns, attachCoreStructure, unavailableRuleRuns, dedupeCorePrerequisites } = require('./paperStructureChecks');

const RETIRED_RULE_IDS = new Set([
  'claim_evidence_inconsistency_check',
  'strong_claim_without_evidence_check',
]);
const MAX_PDF_BYTES = 50 * 1024 * 1024;
const MAX_ENGINE_OUTPUT_BYTES = 30 * 1024 * 1024;
const ENGINE_TIMEOUT_MS = 5 * 60 * 1000;
const RUN_TIMEOUT_MESSAGE = '规则审查运行超时，请减少规则后重试';
const MAX_CONCURRENT_RUNS = Math.max(1, Number(process.env.REVIEW_PILOT_MAX_CONCURRENT_RUNS) || 2);
const bridgeScript = path.resolve(__dirname, '../../scripts/run_review_pilot_deterministic_lint.py');
const bilingualScript = path.resolve(__dirname, '../../scripts/run_bilingual_semantic_lint.py');
const BILINGUAL_RULE_IDS = new Set(['bilingual_abstract_consistency_check', 'bilingual_keywords_correspondence_check', 'typo_detection_check', 'abstract_numeric_consistency_check']);
// These rules make multiple sequential model calls. Give the parent and the
// semantic subprocess the same bounded allowance for the complete review.
const LONG_SEMANTIC_RULE_IDS = new Set(['bilingual_abstract_consistency_check', 'typo_detection_check', 'abstract_numeric_consistency_check']);
const { resolveModelSelection, modelEnvironment } = require('./paperLintModelProfiles');
const { NUMERIC_RULE_ID } = require('./paperLintNumericRepeat');

let catalogPromise = null;
let catalogExpiresAt = 0;
let activeRunCount = 0;
const runQueue = [];

function enabledLegacyCatalogRules() {
  return listRuleDefinitions({ family: 'legacy_bridge', enabledInMvp: true }).map((rule) => ({
    ...rule,
    default_severity: 'warning',
    repair_supported: rule.repair_surfaces.includes('paper_lint'),
    available: BILINGUAL_RULE_IDS.has(rule.rule_id)
      ? Boolean(process.env.SJTU_API_KEY && process.env.SJTU_API_BASE_URL && process.env.SJTU_API_MODEL)
      : Boolean(process.env.REVIEW_PILOT_DEEPSEEK_API_KEY) && fs.existsSync(path.join(resolveEngineBackendDir(), 'novref', 'domain', 'paper_lint')),
  }));
}

function createHttpError(status, message) {
  const error = new Error(message);
  error.status = status;
  return error;
}

function resolveEngineBackendDir() {
  if (process.env.REVIEW_PILOT_BACKEND_DIR) {
    return path.resolve(process.env.REVIEW_PILOT_BACKEND_DIR);
  }
  return path.resolve(__dirname, '../../../../projects/review-pilot/backend');
}

function resolveEnginePython(backendDir) {
  if (process.env.REVIEW_PILOT_PYTHON) {
    return path.resolve(process.env.REVIEW_PILOT_PYTHON);
  }
  const venvPython = path.join(backendDir, '.venv', 'bin', 'python');
  return fs.existsSync(venvPython) ? venvPython : 'python3';
}

function assertEngineAvailable(backendDir) {
  if (!fs.existsSync(path.join(backendDir, 'novref', 'domain', 'paper_lint'))) {
    throw createHttpError(503, 'review-pilot 规则引擎尚未安装或路径未配置');
  }
}

function childEnvironment(creditContext, modelSelection) {
  const env = { ...process.env };
  for (const key of ['PAPER_LINT_MODEL_PROVIDER', 'PAPER_LINT_MODEL_ID', 'PAPER_LINT_MODEL_VERSION']) delete env[key];
  if (modelSelection) Object.assign(env, modelEnvironment(modelSelection));
  // Billing identity is per job, never inherited by free/translation workers.
  delete env.PAPER_LINT_CREDIT_CONTEXT;
  if (creditContext) env.PAPER_LINT_CREDIT_CONTEXT = JSON.stringify(creditContext);
  for (const key of [
    'ALL_PROXY',
    'all_proxy',
    'HTTP_PROXY',
    'http_proxy',
    'HTTPS_PROXY',
    'https_proxy',
  ]) {
    if (typeof env[key] === 'string' && /^socks/i.test(env[key])) {
      delete env[key];
    }
  }
  return env;
}

function parseLastEngineError(stderr) {
  const lines = stderr.trim().split('\n').filter(Boolean);
  for (let index = lines.length - 1; index >= 0; index -= 1) {
    try {
      const parsed = JSON.parse(lines[index]);
      if (typeof parsed.error === 'string' && parsed.error.trim()) return parsed.error;
    } catch {
      // Continue past structured logs emitted by the imported engine.
    }
  }
  return null;
}

function parseLastEnginePayload(stdout) {
  const lines = stdout.trim().split('\n').filter(Boolean);
  for (let index = lines.length - 1; index >= 0; index -= 1) {
    try {
      return JSON.parse(lines[index]);
    } catch {
      // Continue past structured initialization logs emitted by review-pilot.
    }
  }
  throw new Error('missing engine payload');
}

function resolvePaperModelPython() {
  return process.env.PAPER_MODEL_PYTHON
    || process.env.FIVE_RULE_PYTHON
    || process.env.SIX_RULE_PYTHON
    || 'python3';
}

function runJsonScript(script, args, {
  python,
  cwd,
  timeoutMs = ENGINE_TIMEOUT_MS,
  signal,
  progressStream,
  creditContext,
  modelSelection,
  unavailableMessage = '规则脚本无法启动',
} = {}) {
  if (signal?.aborted) return Promise.reject(createHttpError(504, RUN_TIMEOUT_MESSAGE));
  return new Promise((resolve, reject) => {
    const child = spawn(python, [script, ...args], {
      cwd,
      env: childEnvironment(creditContext, modelSelection),
      shell: false,
      stdio: ['ignore', 'pipe', 'pipe'],
    });
    const stdout = [];
    let stdoutBytes = 0;
    let stderr = '';
    let timedOut = false;
    let outputTooLarge = false;
    const onAbort = () => {
      child.kill('SIGTERM');
      setTimeout(() => child.kill('SIGKILL'), 2000).unref();
    };
    signal?.addEventListener('abort', onAbort, { once: true });
    const clearRun = () => {
      clearTimeout(timer);
      signal?.removeEventListener('abort', onAbort);
    };
    const timer = setTimeout(() => {
      timedOut = true;
      child.kill('SIGTERM');
      setTimeout(() => child.kill('SIGKILL'), 2000).unref();
    }, timeoutMs);
    child.stdout.on('data', (chunk) => {
      if (outputTooLarge) return;
      stdoutBytes += chunk.length;
      if (stdoutBytes > MAX_ENGINE_OUTPUT_BYTES) {
        outputTooLarge = true;
        child.kill('SIGTERM');
      } else {
        stdout.push(chunk);
        progressStream?.write(chunk);
      }
    });
    child.stderr.on('data', (chunk) => {
      if (Buffer.byteLength(stderr, 'utf8') < 128 * 1024) stderr += chunk.toString('utf8');
    });
    child.once('error', () => {
      clearRun();
      reject(signal?.aborted ? createHttpError(504, RUN_TIMEOUT_MESSAGE) : createHttpError(503, unavailableMessage));
    });
    child.once('close', async (code) => {
      clearRun();
      try { await progressStream?.finish(); } catch (error) { return reject(error); }
      if (timedOut || signal?.aborted) return reject(createHttpError(504, RUN_TIMEOUT_MESSAGE));
      if (outputTooLarge) return reject(createHttpError(502, '规则审查结果过大，无法返回'));
      if (code !== 0) return reject(createHttpError(502, parseLastEngineError(stderr) || unavailableMessage));
      try {
        const result = parseLastEnginePayload(Buffer.concat(stdout).toString('utf8'));
        if (!Array.isArray(result?.rule_runs) && progressStream) throw new Error('missing final result');
        resolve(result);
      } catch {
        reject(createHttpError(502, '规则脚本返回了无法解析的结果'));
      }
    });
  });
}

function runBridge(args, timeoutMs = ENGINE_TIMEOUT_MS, signal) {
  const backendDir = resolveEngineBackendDir();
  assertEngineAvailable(backendDir);
  return runJsonScript(
    bridgeScript,
    ['--backend-dir', backendDir, ...args],
    {
      python: resolveEnginePython(backendDir),
      cwd: backendDir,
      timeoutMs,
      signal,
      unavailableMessage: 'review-pilot 规则引擎运行失败',
    },
  );
}

function runBilingualSemanticRules(pdfPath, ruleIds, timeoutMs = ENGINE_TIMEOUT_MS, signal, runId, onRuleComplete,
  { allowIncompleteStructure = false, onWorkProgress, typoWorkers, creditContext, modelSelection } = {}) {
  return runJsonScript(
    bilingualScript,
    ['--pdf', pdfPath, '--progress-jsonl', ...ruleIds.flatMap((ruleId) => ['--rule', ruleId]),
      ...(runId ? ['--run-id', runId] : []), ...(allowIncompleteStructure ? ['--allow-incomplete-structure'] : []),
      ...(typoWorkers === undefined ? [] : ['--typo-workers', String(typoWorkers)])],
    {
      python: resolvePaperModelPython(),
      cwd: path.resolve(__dirname, '../..'),
      timeoutMs,
      signal,
      creditContext,
      modelSelection,
      progressStream: createRuleProgressStream(ruleIds, onRuleComplete, { taskId: runId, onWorkProgress }),
      unavailableMessage: '仓库 Paper Model 双语语义规则运行失败',
    },
  );
}

function withRunSlot(callback, signal) {
  return new Promise((resolve, reject) => {
    let queued = false;
    const onAbort = () => {
      if (!queued) return;
      queued = false;
      const index = runQueue.indexOf(start);
      if (index >= 0) runQueue.splice(index, 1);
      reject(createHttpError(504, RUN_TIMEOUT_MESSAGE));
    };
    const start = async () => {
      queued = false;
      signal?.removeEventListener('abort', onAbort);
      if (signal?.aborted) return reject(createHttpError(504, RUN_TIMEOUT_MESSAGE));
      activeRunCount += 1;
      try {
        resolve(await callback());
      } catch (error) {
        reject(error);
      } finally {
        activeRunCount -= 1;
        runQueue.shift()?.();
      }
    };
    if (signal?.aborted) reject(createHttpError(504, RUN_TIMEOUT_MESSAGE));
    else if (activeRunCount < MAX_CONCURRENT_RUNS) start();
    else {
      queued = true;
      runQueue.push(start);
      signal?.addEventListener('abort', onAbort, { once: true });
    }
  });
}

async function getPaperLintCatalog({ refresh = false, mvpOnly = false } = {}) {
  if (mvpOnly) {
    const available = await getLocalRuleAvailability({ refresh });
    return { engine: 'sjtu-local', mode: 'pdf_lint', semantic_model: 'deepseek-v4-flash',
      rules: LOCAL_RULES.filter(rule => rule.enabled_in_mvp).map(rule => ({ ...rule, available })) };
  }
  if (refresh || !catalogPromise || Date.now() >= catalogExpiresAt) {
    catalogExpiresAt = Infinity;
    catalogPromise = (async () => {
      try {
        const localAvailable = await getLocalRuleAvailability({ refresh });
        const localRules = LOCAL_RULES.map((rule) => ({ ...rule, available: localAvailable }));
        return {
          engine: 'sjtu-local',
          mode: 'pdf_lint',
          semantic_model: process.env.SJTU_API_MODEL || 'deepseek-v4-flash',
          rules: [...localRules, ...getSixRules(), ...getCompilerRules(), ...enabledLegacyCatalogRules(), {...referenceVerificationRule,available:localAvailable}]
            .filter((rule) => !RETIRED_RULE_IDS.has(rule.rule_id) && !isRetiredPaperLintRule(rule.rule_id)),
        };
      } catch {
        // A temporary bridge failure must not hide the existing rule catalog indefinitely.
        catalogExpiresAt = 0;
        const localAvailable = await getLocalRuleAvailability({ refresh });
        return {
          engine: 'sjtu-local', mode: 'pdf_lint', semantic_model: 'deepseek-v4-flash',
          rules: LOCAL_RULES.map((rule) => ({ ...rule, available: localAvailable })).concat(getSixRules(), getCompilerRules(), enabledLegacyCatalogRules(), {...referenceVerificationRule,available:localAvailable})
            .filter(rule => !isRetiredPaperLintRule(rule.rule_id)),
        };
      }
    })();
  }
  return catalogPromise;
}

function validatePdf(pdfBuffer, maxPdfBytes = MAX_PDF_BYTES) {
  if (!Number.isSafeInteger(maxPdfBytes) || maxPdfBytes < MAX_PDF_BYTES || maxPdfBytes > 256 * 1024 * 1024) {
    throw createHttpError(400, '后台 PDF 大小上限必须在 50 至 256 MiB 之间');
  }
  if (!Buffer.isBuffer(pdfBuffer) || pdfBuffer.length === 0) {
    throw createHttpError(400, '请选择要审查的 PDF 文件');
  }
  if (pdfBuffer.length > maxPdfBytes) throw createHttpError(413, maxPdfBytes === MAX_PDF_BYTES
    ? 'PDF 文件大小不能超过 50 MB' : 'PDF 文件大小超过后台批测上限');
  if (pdfBuffer.subarray(0, 5).toString('ascii') !== '%PDF-') {
    throw createHttpError(400, '上传内容不是有效的 PDF 文件');
  }
}

function validateSelectedRuleIds(catalog, selectedRuleIds) {
  const knownIds = new Set(catalog.rules.map((rule) => rule.rule_id));
  const normalized = Array.from(
    new Set((selectedRuleIds || []).map((ruleId) => String(ruleId).trim()).filter(Boolean)),
  );
  if (normalized.length === 0) throw createHttpError(400, '请至少选择一条审查规则');
  if (normalized.some(isRetiredPaperLintRule)) throw createHttpError(400, '该审查规则已下线，请刷新报告后重试。');
  const retired = normalized.find((ruleId) => RETIRED_RULE_IDS.has(ruleId));
  if (retired) throw createHttpError(400, `该审查规则已下线：${retired}`);
  const unknown = normalized.find((ruleId) => !knownIds.has(ruleId));
  if (unknown) throw createHttpError(400, `未知的审查规则：${unknown}`);
  const unavailable = catalog.rules.find(
    (rule) => normalized.includes(rule.rule_id) && rule.available === false,
  );
  if (unavailable) {
    throw createHttpError(503, `${unavailable.title || unavailable.rule_id}暂不可用，请联系管理员配置检测服务，联系邮箱：j82279240@gmail.com`);
  }
  return normalized;
}

function validateExternalProcessingConsent(catalog, selectedRuleIds, externalProcessingConsent) {
  const externalRule = catalog.rules.find(
    (rule) => selectedRuleIds.includes(rule.rule_id) && rule.uses_external_model === true,
  );
  if (externalRule && !externalProcessingConsent) {
    throw createHttpError(400, '运行 DeepSeek 语义规则前，请先确认论文相关文本允许发送至外部 API');
  }
}

async function normalizeSelectedRuleIds(selectedRuleIds, externalProcessingConsent, modelSelection) {
  const mvpOnly = Array.isArray(selectedRuleIds) && selectedRuleIds.every(id =>
    LOCAL_RULES.some(rule => rule.rule_id === String(id).trim() && rule.enabled_in_mvp));
  let catalog = await getPaperLintCatalog({ mvpOnly });
  if (modelSelection?.provider === 'external') {
    resolveModelSelection(modelSelection);
    catalog = { ...catalog, rules: catalog.rules.map(rule => BILINGUAL_RULE_IDS.has(rule.rule_id) ? { ...rule, available: true } : rule) };
  }
  const normalized = validateSelectedRuleIds(catalog, selectedRuleIds);
  validateExternalProcessingConsent(catalog, normalized, externalProcessingConsent);
  return normalized;
}

function mergePaperLintResults(existingResult, localResult, selectedRuleIds) {
  if (localResult.document_validation?.status === 'rejected') return localResult;
  const runsById = new Map();
  for (const run of [...existingResult.rule_runs, ...localResult.rule_runs]) {
    const previous = runsById.get(run.rule_id);
    runsById.set(run.rule_id, run.rule_id === CORE_RULE_ID && previous
      && (previous.params?.automatic_core_check || run.params?.automatic_core_check) ? mergeCoreRuns(previous, run) : run);
  }
  const visible = dedupeCorePrerequisites([...runsById.values()], selectedRuleIds);
  runsById.clear();
  for (const run of visible) runsById.set(run.rule_id, run);
  const ids = [...selectedRuleIds];
  if (runsById.get(CORE_RULE_ID)?.params?.automatic_core_check && !ids.includes(CORE_RULE_ID)) ids.push(CORE_RULE_ID);
  const ruleRuns = ids.map((ruleId) => {
    const run = runsById.get(ruleId);
    if (!run) throw createHttpError(502, `规则 ${ruleId} 没有返回检测结果`);
    const findings = require('./localFiveRulePaperLintService').dedupeFindings(run.findings);
    return { ...run, findings, outcome: findings.length ? 'issues_found'
      : (run.outcome === 'issues_found' ? 'passed' : run.outcome) };
  });
  const compilerVersions = [...new Set(ruleRuns.filter(run => isCompilerRuleId(run.rule_id))
    .map(run => run.runtime_version || run.pipeline_version).filter(Boolean))];
  return {
    ...existingResult,
    runtime: ruleRuns.find(run => run.runtime_snapshot)?.runtime_snapshot || existingResult.runtime || null,
    ruleset: { id: 'smart-degree-combined-pdf-lint', name: '基础规则检测',
      version_number: 1, version_label: '当前本地版本' + (compilerVersions.length ? ` · 引用规则 ${compilerVersions.join('、')}` : '') },
    rule_runs: ruleRuns,
    summary: summarizeRuleRuns(ruleRuns),
  };
}

async function runPaperLint({ pdfBuffer, selectedRuleIds, externalProcessingConsent = false, background = false, onProgress, signal, runId, maxPdfBytes = MAX_PDF_BYTES, trustedBatchProgress = false, creditContext, userId, modelSelection, repeatedNumericRun }) {
  validatePdf(pdfBuffer, maxPdfBytes);
  await requireReferenceRuleAccess(userId, selectedRuleIds);
  // The deadline covers catalog loading, queueing, and both engines so a timed-out
  // browser request cannot later persist a seemingly successful report.
  const includesSixRules = Array.isArray(selectedRuleIds) &&
    selectedRuleIds.some(ruleId => (isSixRuleId(String(ruleId).trim()) || isCompilerRuleId(String(ruleId).trim()) || String(ruleId).trim()===REFERENCE_RULE_ID));
  const includesLongLlmRule = Array.isArray(selectedRuleIds) && selectedRuleIds.some(ruleId => LONG_SEMANTIC_RULE_IDS.has(String(ruleId).trim()));
  const maximumTimeout = background || includesSixRules || includesLongLlmRule ? SIX_RULE_TIMEOUT_MS : ENGINE_TIMEOUT_MS;
  const requestedTimeout = Number(process.env.PAPER_LINT_RUN_TIMEOUT_MS);
  const timeoutMs = Number.isFinite(requestedTimeout) && requestedTimeout > 0
    ? Math.min(requestedTimeout, maximumTimeout) : maximumTimeout;
  const controller = new AbortController();
  const onCancel = () => controller.abort();
  if (signal?.aborted) onCancel();
  else signal?.addEventListener('abort', onCancel, { once: true });
  // Ordinary queued jobs retain their hard deadline. Only the durable,
  // server-created operator marker enables progress renewal; HTTP JSON cannot.
  const renewableTypo = background && trustedBatchProgress === true && Boolean(runId)
    && Array.isArray(selectedRuleIds) && selectedRuleIds.includes('typo_detection_check')
    && !(Number.isFinite(requestedTimeout) && requestedTimeout > 0);
  const maximumRunMs = renewableTypo ? 2 * 60 * 60 * 1000 : timeoutMs;
  const runTimeout = createRunTimeout({ timeoutMs, maximumMs: maximumRunMs,
    signal: controller.signal, onTimeout: () => controller.abort() });
  try {
    const selectedModel = resolveModelSelection(modelSelection);
    const normalizedRuleIds = await normalizeSelectedRuleIds(selectedRuleIds, externalProcessingConsent, selectedModel);
    if (controller.signal.aborted) throw createHttpError(504, RUN_TIMEOUT_MESSAGE);
    return await withRunSlot(async () => {
      const tempDir = await fs.promises.mkdtemp(path.join(os.tmpdir(), 'smart-degree-paper-lint-'));
      const pdfPath = path.join(tempDir, 'input.pdf');
      try {
        if (controller.signal.aborted) throw createHttpError(504, RUN_TIMEOUT_MESSAGE);
        await fs.promises.writeFile(pdfPath, pdfBuffer, { flag: 'wx', mode: 0o600 });
        const admission = await assessPaperDocument(pdfPath, pdfBuffer, {
          python: resolvePaperModelPython(), signal: controller.signal,
        });
        if (controller.signal.aborted) throw createHttpError(504, RUN_TIMEOUT_MESSAGE);
        if (admission.status !== 'accepted') {
          const result = documentRejectionResult(admission, normalizedRuleIds);
          await onProgress?.({ completed_rule_ids: [], total_rule_ids: normalizedRuleIds,
            rule_runs: result.rule_runs, document_validation: result.document_validation });
          return { result, selectedRuleIds: normalizedRuleIds };
        }
        // A missing core section is recorded as a partial Paper Model.  It must
        // not turn into a blanket failure: run rules whose evidence does not
        // require that section and make the dependency explicit for the rest.
        const partialStructure = admission.stage === 'partial';
        const unavailableRuns = unavailableRuleRuns(admission, normalizedRuleIds);
        const automaticCore = normalizedRuleIds.includes(CORE_RULE_ID) ? null : coreStructureRun(admission, unavailableRuns);
        const effectiveRuleIds = [...normalizedRuleIds, ...(automaticCore ? [CORE_RULE_ID] : [])];
        const unavailableRuleIds = unavailableRuns.map(run => run.rule_id);
        const runnableRuleIds = normalizedRuleIds.filter((ruleId) => !unavailableRuleIds.includes(ruleId));
        const reuseNumeric = repeatedNumericRun?.rule_id === NUMERIC_RULE_ID && runnableRuleIds.includes(NUMERIC_RULE_ID);
        const bilingualRuleIds = runnableRuleIds.filter((ruleId) => BILINGUAL_RULE_IDS.has(ruleId)
          && (!reuseNumeric || ruleId !== NUMERIC_RULE_ID));
        const otherRuleIds = runnableRuleIds.filter((ruleId) => !BILINGUAL_RULE_IDS.has(ruleId));
        const completedRuleIds = [];
        const completedRuns = [];
        const parts = [];
        const tasks = [];
        let progressWrites = Promise.resolve();
        const reportProgress = (ruleIds, result) => {
          const fresh = (result?.rule_runs || []).filter(run => ruleIds.includes(run.rule_id) && !completedRuleIds.includes(run.rule_id))
            .map(run => run.rule_id === CORE_RULE_ID && normalizedRuleIds.includes(CORE_RULE_ID)
              ? mergeCoreRuns(run, coreStructureRun(admission)) : run);
          if (!fresh.length) return progressWrites;
          completedRuleIds.push(...fresh.map(run => run.rule_id));
          completedRuns.push(...fresh);
          const snapshot = { completed_rule_ids: [...completedRuleIds], total_rule_ids: effectiveRuleIds, rule_runs: [...completedRuns], document_validation: admission };
          progressWrites = progressWrites.then(() => onProgress?.(snapshot));
          return progressWrites;
        };
        if (automaticCore) {
          const part = { type: 'paper_lint', paper_title: '上传论文', rule_runs: [automaticCore],
            ruleset: { id: 'mandatory-core-structure', name: '核心章节后台检查', version_number: 1 }, summary: summarizeRuleRuns([automaticCore]) };
          parts.push(part);
          await reportProgress([CORE_RULE_ID], part);
        }
        if (unavailableRuleIds.length) {
          const ruleRuns = unavailableRuns;
          const part = { type: 'paper_lint', paper_title: '上传论文',
            ruleset: { id: 'partial-paper-model', name: '部分 Paper Model', version_number: 1, version_label: '结构不完整降级执行' },
            rule_runs: ruleRuns, summary: summarizeRuleRuns(ruleRuns) };
          parts.push(part);
          await reportProgress(unavailableRuleIds, part);
        }
        if (reuseNumeric) {
          const ruleRuns = [repeatedNumericRun];
          const part = { type: 'paper_lint', paper_title: '上传论文', rule_runs: ruleRuns,
            ruleset: { id: 'repo-paper-model-bilingual', name: '仓库 Paper Model 双语语义规则',
              version_number: 1, version_label: 'repo paper_compiler' },
            summary: summarizeRuleRuns(ruleRuns) };
          parts.push(part);
          await reportProgress([NUMERIC_RULE_ID], part);
        }
        if (bilingualRuleIds.length) {
          const bilingualTimeout = renewableTypo ? maximumRunMs : bilingualRuleIds.some(id => LONG_SEMANTIC_RULE_IDS.has(id))
            ? SIX_RULE_TIMEOUT_MS
            : ENGINE_TIMEOUT_MS;
          tasks.push(runBilingualSemanticRules(pdfPath, bilingualRuleIds, bilingualTimeout, controller.signal, runId,
            run => reportProgress([run.rule_id], { rule_runs: [run] }), { allowIncompleteStructure: partialStructure, creditContext, modelSelection: selectedModel,
              ...(background && trustedBatchProgress === true && runId && bilingualRuleIds.includes('typo_detection_check')
                ? { typoWorkers: 2 } : {}),
              ...(renewableTypo ? { onWorkProgress: () => runTimeout.progress() } : {}) })
            .then(async (part) => { parts.push(part); await reportProgress(bilingualRuleIds, part); })
            .catch(async (error) => {
              if (controller.signal.aborted) throw error;
              const runs = completedRuns.filter(run => bilingualRuleIds.includes(run.rule_id));
              const missing = bilingualRuleIds.filter(id => !runs.some(run => run.rule_id === id));
              const ruleRuns = [...runs, ...missing.map(rule_id => ({
                rule_id, rule_run_id: `failed_${rule_id}`, severity: 'warning',
                execution_status: 'error', evidence_mode: 'unsupported', outcome: 'inconclusive',
                findings: [], params: { technical_failure: String(error?.message || '语义规则执行失败').slice(0, 500) },
                message: '当前系统使用人数较多，API 调用暂时繁忙，请稍后重试；可在历史报告中增量补跑。',
              }))];
              const part = { type: 'paper_lint', paper_title: '上传论文',
                ruleset: { id: 'repo-paper-model-bilingual', name: '仓库 Paper Model 双语语义规则', version_number: 1, version_label: 'repo paper_compiler' },
                rule_runs: ruleRuns, summary: summarizeRuleRuns(ruleRuns) };
              parts.push(part);
              await reportProgress(bilingualRuleIds, part);
            }));
        }
        if (otherRuleIds.length) {
          tasks.push(runPaperLintRuleGroups({
            pdfPath,
            selectedRuleIds: otherRuleIds,
            signal: controller.signal,
            onGroupComplete: async ({ ruleIds, result }) => reportProgress(ruleIds, result),
            runners: {
              reference_database: (file, _ruleIds, options) => runReferenceVerification(file, {...options,userId}),
              local_pdf: (file, ruleIds, options) => runLocalFiveRules(file, ruleIds,
                { ...options, allowIncompleteStructure: partialStructure }),
              six_pdf: (file, ruleIds, options) => runSixRules(file, ruleIds, options),
              compiler: (file, ruleIds, options) => runCompilerRules(file, ruleIds,
                { ...options, allowIncompleteStructure: partialStructure }),
              legacy_bridge: (_file, ruleIds, { signal }) => runBridge([
                '--pdf', pdfPath, ...ruleIds.flatMap((ruleId) => ['--rule', ruleId]),
              ], ENGINE_TIMEOUT_MS, signal),
            },
          }).then((groupResults) => parts.push(...groupResults)));
        }
        await settleRuleTasks(tasks);
        if (controller.signal.aborted) throw createHttpError(504, RUN_TIMEOUT_MESSAGE);
        const result = parts.length > 1
          ? mergePaperLintResults(parts[0], { rule_runs: parts.slice(1).flatMap((part) => part.rule_runs) }, effectiveRuleIds)
          : parts[0] || { type: 'paper_lint', paper_title: '上传论文', rule_runs: [], summary: summarizeRuleRuns([]) };
        // Preserve the admission proof in successful reports too.  In partial
        // mode the UI needs this to explain why a reference-dependent rule was
        // unavailable, rather than presenting it as a silent detector failure.
        return { result: attachCoreStructure(result, admission, normalizedRuleIds), selectedRuleIds: normalizedRuleIds };
      } finally {
        await fs.promises.rm(tempDir, { recursive: true, force: true });
      }
    }, controller.signal);
  } catch (error) {
    if (signal?.aborted) {
      const cancelled = createHttpError(499, '检查已停止');
      cancelled.code = 'PAPER_LINT_CANCELLED';
      throw cancelled;
    }
    if (!controller.signal.aborted) throw error;
    const timeout = createHttpError(504, RUN_TIMEOUT_MESSAGE);
    timeout.code = 'PAPER_LINT_TIMEOUT';
    timeout.details = { kind: 'run_timeout', timeout_ms: timeoutMs };
    if (typeof error.code === 'string' && error.code.startsWith('DETECTOR_')) {
      timeout.details.detector = error.details;
    }
    throw timeout;
  } finally {
    runTimeout.clear();
    signal?.removeEventListener('abort', onCancel);
  }
}

module.exports = {
  MAX_PDF_BYTES,
  getPaperLintCatalog,
  mergePaperLintResults,
  runPaperLint,
  resolveEngineBackendDir,
  validateExternalProcessingConsent,
  validateSelectedRuleIds,
  validatePdf,
  normalizeSelectedRuleIds,
};
