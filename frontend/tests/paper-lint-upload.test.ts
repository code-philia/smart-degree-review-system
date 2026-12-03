import { File } from 'node:buffer';
import type { AxiosAdapter } from 'axios';
import { expect, it, vi } from 'vitest';
import apiClient from '../src/api';
import { runReviewPilotPaperLint } from '../src/api/paperLint';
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
    return { data: { job_id: 'gzip-job' }, status: 202, statusText: 'Accepted', headers: {}, config };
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
    return { data: { job_id: 'original-job' }, status: 202, statusText: 'Accepted', headers: {}, config };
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
