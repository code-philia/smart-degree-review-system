import { File } from 'node:buffer';
import { AxiosError, type AxiosAdapter } from 'axios';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import apiClient from '../src/api';
import { fetchPaperLintJob, rerunPaperLintReport, runReviewPilotPaperLint } from '../src/api/paperLint';
import { getLocale, setLocale } from '../src/i18n/locale';
it('sends a smaller gzip PDF body that decompresses to the original bytes', async () => {
  const original = '%PDF-1.7\n' + '论文测试数据。'.repeat(200000);
  const file = new File([original], 'large.pdf', { type: 'application/pdf' });
  const adapter = apiClient.defaults.adapter;
  apiClient.defaults.adapter = async config => {
    expect(config.headers.get('Content-Encoding')).toBe('gzip');
    const compressed: Blob = config.data;
    expect(compressed.size).toBeLessThan(file.size);
    const bytes = await new Promise<ArrayBuffer>((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result as ArrayBuffer);
      reader.onerror = () => reject(reader.error);
      reader.readAsArrayBuffer(compressed);
    });
    const restored = await new Response(new Response(bytes).body!.pipeThrough(new DecompressionStream('gzip'))).text();
    expect(restored).toBe(original);
    return { data: { job_id: 'gzip-job', status: 'pending' }, status: 202, statusText: 'Accepted', headers: {}, config };
  };
  try {
    await expect(runReviewPilotPaperLint(file, ['sjtu_rule_31'])).resolves.toMatchObject({ job_id: 'gzip-job' });
  } finally {
    apiClient.defaults.adapter = adapter;
  }
});

it('uploads the original PDF once with its request ID if Chrome cannot create the compressed blob', async () => {
  const file = new File([new Uint8Array(2 * 1024 * 1024)], 'original.pdf', { type: 'application/pdf' });
  const adapter = apiClient.defaults.adapter;
  const conversion = vi.spyOn(Response.prototype, 'blob').mockRejectedValueOnce(new TypeError('Failed to fetch'));
  const send = vi.fn<AxiosAdapter>(async (config) => {
    expect(config.data).toBe(file);
    expect(config.params.filename).toBe(file.name);
    expect(config.headers.get('Content-Type')).toBe('application/pdf');
    expect(config.headers.has('Content-Encoding')).toBe(false);
    expect(config.headers.get('X-Paper-Lint-Request-Id')).toBe('upload-1');
    return { data: { job_id: 'original-job', status: 'pending' }, status: 202, statusText: 'Accepted', headers: {}, config };
  });
  apiClient.defaults.adapter = send;
  try {
    await expect(runReviewPilotPaperLint(file, ['sjtu_rule_31'], false, 'upload-1')).resolves.toMatchObject({ job_id: 'original-job' });
    expect(send).toHaveBeenCalledTimes(1);
  } finally {
    conversion.mockRestore();
    apiClient.defaults.adapter = adapter;
  }
});

describe('paper lint API responses', () => {
  const accessDeniedPage = '<!DOCTYPE HTML><HTML><HEAD><TITLE>访问禁止</TITLE></HEAD><BODY>事件编号：202612081440028756</BODY></HTML>';
  const file = new File(['%PDF-1.7'], 'example.pdf', { type: 'application/pdf' });
  const originalAdapter = apiClient.defaults.adapter;
  const originalLocale = getLocale();

  beforeEach(() => setLocale('zh'));
  afterEach(() => {
    apiClient.defaults.adapter = originalAdapter;
    setLocale(originalLocale);
  });

  it('explains an HTML block page returned as a successful upload response', async () => {
    apiClient.defaults.adapter = async (config) => ({
      data: accessDeniedPage, status: 200, statusText: 'OK', headers: {}, config,
    });

    await expect(runReviewPilotPaperLint(file, ['sjtu_rule_31'])).rejects.toThrow(
      '请求被网站拦截，请联系管理员并提供事件编号 202612081440028756。',
    );
  });

  it('explains a forbidden HTML upload response', async () => {
    apiClient.defaults.adapter = async (config) => {
      throw new AxiosError('Request failed with status code 403', 'ERR_BAD_REQUEST', config, undefined, {
        data: accessDeniedPage, status: 403, statusText: 'Forbidden', headers: {}, config,
      });
    };

    await expect(runReviewPilotPaperLint(file, ['sjtu_rule_31'])).rejects.toMatchObject({
      message: '请求被网站拦截，请联系管理员并提供事件编号 202612081440028756。',
      response: { status: 403 },
    });
  });

  it.each([null, 'Service unavailable', { job_id: 123 }, { id: 'report-only' }])(
    'rejects malformed task submission data (%j)',
    async (data) => {
      apiClient.defaults.adapter = async (config) => ({
        data, status: 200, statusText: 'OK', headers: {}, config,
      });

      await expect(runReviewPilotPaperLint(file, ['sjtu_rule_31'])).rejects.toThrow(
        '检测服务返回了异常响应，请稍后重试。',
      );
    },
  );

  it('accepts a completed report returned inline', async () => {
    const report = { id: 'report-1', result: { type: 'paper_lint', rule_runs: [] } };
    apiClient.defaults.adapter = async (config) => ({
      data: report, status: 200, statusText: 'OK', headers: {}, config,
    });

    await expect(runReviewPilotPaperLint(file, ['sjtu_rule_31'])).resolves.toEqual(report);
  });

  it('checks both job status polling and incremental submission responses', async () => {
    apiClient.defaults.adapter = async (config) => ({
      data: accessDeniedPage, status: 200, statusText: 'OK', headers: {}, config,
    });

    const message = '请求被网站拦截，请联系管理员并提供事件编号 202612081440028756。';
    await expect(fetchPaperLintJob('job-id')).rejects.toThrow(message);
    await expect(rerunPaperLintReport('report-id', ['sjtu_rule_31'], 'request-id')).rejects.toThrow(message);
  });
});
