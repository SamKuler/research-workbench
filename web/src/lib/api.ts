import type { Task } from './types';

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}
export async function api<T = any>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const headers = new Headers(options.headers);
  if (options.body && !(options.body instanceof FormData))
    headers.set('Content-Type', 'application/json');
  const response = await fetch(`/api${path}`, {
    ...options,
    headers,
    credentials: 'same-origin',
  });
  if (!response.ok) {
    const data = await response
      .json()
      .catch(() => ({ detail: '服务暂时不可用' }));
    options.signal?.throwIfAborted();
    const detail = Array.isArray(data.detail)
      ? data.detail.map((x: any) => x.msg).join('；')
      : typeof data.detail === 'string'
        ? data.detail
        : '请求失败';
    if (response.status === 401 && (path === '/auth/me' || !path.startsWith('/auth/')))
      window.dispatchEvent(new CustomEvent('session-expired'));
    throw new ApiError(response.status, detail);
  }
  if (response.status === 204) return undefined as T;
  return response.json();
}
export const post = <T = any>(path: string, body: unknown) =>
  api<T>(path, { method: 'POST', body: JSON.stringify(body) });
export const patch = <T = any>(path: string, body: unknown) =>
  api<T>(path, { method: 'PATCH', body: JSON.stringify(body) });
export const put = <T = any>(path: string, body: unknown) =>
  api<T>(path, { method: 'PUT', body: JSON.stringify(body) });
export const money = (value: number | null | undefined) =>
  value == null
    ? '未设定'
    : new Intl.NumberFormat('en-US', {
        style: 'currency',
        currency: 'USD',
        maximumFractionDigits: value > 0 && value < 1 ? 4 : 2,
      }).format(value);
export const date = (value: string | null | undefined) =>
  value
    ? new Date(value).toLocaleString('zh-CN', {
        month: 'short',
        day: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
      })
    : '未设定';
export const taskStatusNames: Record<Task['status'], string> = {
  todo: '待办',
  queued: '待认领',
  running: '进行中',
  done: '已完成',
  failed: '失败',
};
export const statusNames: Record<string, string> = {
  running: '运行中',
  completed: '已完成',
  failed: '失败',
  cancelled: '已取消',
  provisional: '阶段结果',
  final: '最终结果',
};
export const metricNames: Record<string, string> = {
  tpr: 'TPR',
  fpr: 'FPR ↓',
  f1: 'F1',
  balanced_accuracy: 'Balanced Acc',
  auroc: 'AUROC',
  mean_score: '原生均分',
  weighted_fitness: '加权 Fitness',
  cost_usd: '实际费用',
};
