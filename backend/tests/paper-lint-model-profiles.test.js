import { expect, it } from 'vitest';
import { createRequire } from 'node:module';
const require = createRequire(import.meta.url);
const { resolveModelSelection, modelEnvironment, listModelOptions, listReportModelOptions } = require('../src/normative/paperLintModelProfiles');
const env = { SJTU_API_KEY: 'campus-test-key', SJTU_API_BASE_URL: 'https://models.sjtu.edu.cn/api/v1', SJTU_API_MODEL: 'deepseek-chat',
  SILICONFLOW_API_KEY: 'external-test-key', SILICONFLOW_ENABLED: '1' };

it('keeps concurrent per-child selections isolated without changing the campus environment', () => {
  const external = resolveModelSelection('external', { env });
  const campus = resolveModelSelection(undefined, { env });
  expect(modelEnvironment(external, { env })).toMatchObject({ PAPER_LINT_MODEL_PROVIDER: 'external', PAPER_LINT_MODEL_ID: 'deepseek-ai/DeepSeek-V4.1-Flash' });
  expect(modelEnvironment(campus, { env }).PAPER_LINT_MODEL_PROVIDER).toBe('campus');
  expect(env.SJTU_API_KEY).toBe('campus-test-key');
  expect(JSON.stringify(listModelOptions({ env }))).not.toMatch(/test-key|modelarts-maas|华为云/);
});

it('rejects non-mainland endpoints, unknown selections and incompatible pinned models', () => {
  expect(() => resolveModelSelection('external', { env: { ...env, SILICONFLOW_BASE_URL: 'https://api-ap-southeast-1.modelarts-maas.com/openai/v1' } })).toThrow();
  expect(() => resolveModelSelection('arbitrary')).toThrow();
  expect(() => resolveModelSelection({ provider: 'external', model: 'deepseek-v4.1-flash', model_version: 'old' }, { env })).toThrow();
  expect(() => resolveModelSelection('external', { env: { ...env, SILICONFLOW_ENABLED: '' } })).toThrow();
});

it('does not silently change a pinned campus version when its environment override is removed', () => {
  expect(() => modelEnvironment({ provider: 'campus', model: 'deepseek-chat', model_version: 'v1' }, { env })).toThrow();
});

it('normalizes known previous1017external reports to SiliconFlow without accepting unknown versions', () => {
  expect(resolveModelSelection({provider:'external',model:'deepseek-v4.1-flash-1017',model_version:'20261017'},{env})).toEqual({provider:'external',model:'deepseek-ai/DeepSeek-V4.1-Flash',model_version:'20261017'});
  expect(() => resolveModelSelection({provider:'external',model:'deepseek-v4.1-flash-1017',model_version:'unknown'},{env})).toThrow();
});


it('advertises only campus for new uploads even with configured external credentials', () => {
  expect(listModelOptions({env})).toEqual([{provider:'campus',label:'校内',available:true}]);
});

it('retains separate external readiness for historical report operations', () => {
  expect(listReportModelOptions({env})).toEqual([
    {provider:'campus',label:'校内',available:true}, {provider:'external',label:'校外',available:true},
  ]);
  expect(listReportModelOptions({env:{}})[1].available).toBe(false);
});
