import axios from 'axios';
import { getLocale } from '../i18n/locale';

function isHtmlResponse(data: unknown): data is string {
  return typeof data === 'string' && /^\s*(?:<!doctype\s+html\b|<(?:html|head|title|body)\b)/i.test(data);
}

export function unexpectedApiResponseMessage(data: unknown, status?: number): string {
  const isEnglish = getLocale() === 'en';
  if (isHtmlResponse(data) && (status === 403 || /访问禁止|检测到可疑访问|\baccess denied\b|\bforbidden\b/i.test(data))) {
    const eventId = data.match(/(?:事件编号|\bevent\s*(?:id|number)\b)\s*[:：]?\s*(\d{8,32})(?!\d)/i)?.[1];
    if (eventId) {
      return isEnglish
        ? 'The website blocked this request. Contact the administrator with event ID ' + eventId + '.'
        : '请求被网站拦截，请联系管理员并提供事件编号 ' + eventId + '。';
    }
    return isEnglish
      ? 'The website blocked this request. Contact the administrator.'
      : '请求被网站拦截，请联系管理员。';
  }
  return isEnglish
    ? 'The check service returned an unexpected response. Please try again later.'
    : '检测服务返回了异常响应，请稍后重试。';
}

const apiClient = axios.create({
  baseURL: '/api',
  timeout: 5000,
  withCredentials: true,
  headers: { 'Content-Type': 'application/json' },
});

apiClient.interceptors.response.use(
  (response) => response,
  (error: unknown) => {
    if (axios.isAxiosError(error)) {
      const data: unknown = error.response?.data;
      if (isHtmlResponse(data)) {
        error.message = unexpectedApiResponseMessage(data, error.response?.status);
      } else if (typeof data === 'object' && data !== null && 'message' in data && typeof data.message === 'string') {
        const message = data.message.trim();
        if (message) {
          error.message = message;
        }
      }
    }
    return Promise.reject(error);
  },
);

export default apiClient;
