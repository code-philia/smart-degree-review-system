// Model endpoints and credentials are server-owned, never accepted from HTTP.
const EXTERNAL_BASE = 'https://api.siliconflow.cn/v1';
const EXTERNAL_MODEL = 'deepseek-ai/DeepSeek-V4.1-Flash';
const EXTERNAL_VERSION = '20261017';
const LEGACY_EXTERNAL_MODEL = 'deepseek-v4.1-flash-1017';
function problem(status, message) { return Object.assign(new Error(message), { status }); }
function externalConfigured(env) {
  return env.SILICONFLOW_ENABLED === '1' && Boolean(env.SILICONFLOW_API_KEY?.trim())
    && (env.SILICONFLOW_BASE_URL || EXTERNAL_BASE).replace(/\/$/, '') === EXTERNAL_BASE
    && (env.SILICONFLOW_MODEL || EXTERNAL_MODEL) === EXTERNAL_MODEL;
}
function resolveModelSelection(input, { env = process.env, requireAvailable = true } = {}) {
  const provider = input == null ? 'campus' : typeof input === 'string' ? input : input?.provider;
  if (!['campus', 'external'].includes(provider)) throw problem(400, '不支持所选检测模型');
  const model = provider === 'external' ? EXTERNAL_MODEL : (env.SJTU_API_MODEL || 'deepseek-chat');
  const version = provider === 'external' ? EXTERNAL_VERSION : (env.SJTU_API_MODEL_VERSION || 'campus-current');
  if (input && typeof input === 'object' && (typeof input.model !== 'string' || typeof input.model_version !== 'string')) {
    throw problem(400, '检测模型记录不完整');
  }
  // Both published API names refer to1017; normalize runtime routing without
  // rewriting historical report results or accepting arbitrary model versions.
  if (provider === 'external' && typeof input === 'object' && input
    && (![EXTERNAL_MODEL, LEGACY_EXTERNAL_MODEL].includes(input.model) || input.model_version !== version)) {
    throw problem(409, '该报告使用的校外模型暂不可用');
  }
  if (provider === 'external' && requireAvailable && !externalConfigured(env)) {
    throw Object.assign(problem(503, '校外模型暂不可用，请选择校内模型'), { code: 'MODEL_PROVIDER_UNAVAILABLE' });
  }
  return { provider, model: provider === 'external' ? model : typeof input === 'object' && input ? input.model : model,
    model_version: typeof input === 'object' && input ? input.model_version : version };
}
// Temporary external selection has been withdrawn for new uploads. Historical
// reports still use resolveModelSelection to retain their original identity.
function resolveUploadModelSelection(input) {
  const profile = resolveModelSelection(input, { requireAvailable: false });
  if (profile.provider !== 'campus') {
    throw problem(410, '校外模型选择已下线，请刷新页面，使用校内模型重新上传检测');
  }
  return profile;
}
function listModelOptions() {
  return [{ provider: 'campus', label: '校内', available: true }];
}
function listReportModelOptions({ env = process.env } = {}) {
  return [...listModelOptions(), { provider: 'external', label: '校外', available: externalConfigured(env) }];
}
function modelEnvironment(selection, { env = process.env } = {}) {
  const profile = resolveModelSelection(selection, { env });
  if (profile.provider === 'campus' && ((env.SJTU_API_MODEL || 'deepseek-chat') !== profile.model
    || (env.SJTU_API_MODEL_VERSION || 'campus-current') !== profile.model_version)) {
    throw problem(409, '该报告使用的校内模型配置已变更，请重新上传检测');
  }
  return { PAPER_LINT_MODEL_PROVIDER: profile.provider, PAPER_LINT_MODEL_ID: profile.model,
    PAPER_LINT_MODEL_VERSION: profile.model_version,
    ...(profile.provider === 'external' ? { SILICONFLOW_ENABLED: '1', SILICONFLOW_API_KEY: env.SILICONFLOW_API_KEY,
      SILICONFLOW_BASE_URL: EXTERNAL_BASE, SILICONFLOW_MODEL: EXTERNAL_MODEL } : {}) };
}
function jobModelSelection(row) {
  return resolveModelSelection(row?.model_selection_json ? JSON.parse(row.model_selection_json) : null, { requireAvailable: false });
}
module.exports = { resolveModelSelection, resolveUploadModelSelection, listModelOptions, listReportModelOptions, modelEnvironment, jobModelSelection };
