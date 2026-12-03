import type { Result } from './types';
import { metricNames } from './api';

export type ResultKind = 'classification' | 'metrics' | 'table' | 'chart' | 'text' | 'image' | 'file';
export type MetricDirection = 'maximize' | 'minimize' | 'none';
export interface MetricsPayload {
  values: Record<string, number | null>;
  units?: Record<string, string>;
  directions?: Record<string, MetricDirection>;
}
export type TableCell = number | string | boolean | null;
export interface TableColumn { key: string; label?: string; type: 'number' | 'string' | 'boolean' }
export interface TablePayload { columns: TableColumn[]; rows: Record<string, TableCell>[] }
export interface ChartPayload {
  chart_type: 'line' | 'bar' | 'scatter';
  x_label?: string;
  y_label?: string;
  series: { name: string; points: { x: number | string; y: number | null }[] }[];
}
export interface TextPayload { text: string; format?: 'plain' | 'markdown' }
export interface AttachmentPayload {
  artifact_id: string;
  caption?: string;
  artifact?: { id: string; name: string; mime: string; size: number; url: string; download_url?: string };
}
export type ResultPayload = MetricsPayload | TablePayload | ChartPayload | TextPayload | AttachmentPayload | Record<string, never>;
export const kindLabels: Record<ResultKind, string> = {
  classification: '评估汇总', metrics: '指标', table: '数据表', chart: '图表', text: '文本', image: '图片', file: '文件',
};
export const directionLabels: Record<MetricDirection, string> = { maximize: '越大越好', minimize: '越小越好', none: '未设方向' };
export const formatValue = (value: TableCell | undefined) => value == null ? '—' : typeof value === 'number' ? new Intl.NumberFormat('zh-CN', { maximumSignificantDigits: 6 }).format(value) : typeof value === 'boolean' ? (value ? 'true' : 'false') : value;


export interface ResultMetric {
  key: string;
  label: string;
  unit: string;
  value: number | null;
  display: string;
  direction: MetricDirection;
}
export function resultMetrics(result: Result): ResultMetric[] {
  if (result.kind === 'metrics') {
    const payload = result.payload as MetricsPayload;
    return Object.entries(payload.values || {}).map(([key, value]) => ({
      key, label: metricNames[key] || key, unit: payload.units?.[key] || '',
      value, display: formatValue(value), direction: payload.directions?.[key] || 'none',
    }));
  }
  const costKeys = ['cost_usd', 'cost_cny', 'total_cost_usd'];
  const metrics: ResultMetric[] = Object.entries(result.metrics)
    .filter(([key, value]) => !costKeys.includes(key) && value !== null)
    .map(([key, value]) => ({ key, label: metricNames[key] || key, unit: '', value, display: formatValue(value), direction: 'none' }));
  const cny = Number(result.source_config.cost_cny || 0);
  const reported = !!result.source_config.cost_reported || !!result.metrics.cost_usd || cny > 0;
  const costs: [string, string, string, number | null | undefined][] = [
    ['cost_usd', '美元原币', 'USD', result.metrics.cost_usd],
    ['cost_cny', '人民币原币', 'CNY', cny],
    ['total_cost_usd', '折合费用', 'USD', Object.hasOwn(result.metrics, 'total_cost_usd') ? result.metrics.total_cost_usd : result.metrics.cost_usd],
  ];
  for (const [key, label, unit, amount] of costs) {
    const pending = key === 'total_cost_usd' && cny > 0 && result.source_config.cny_usd_rate == null;
    const value = reported && !pending ? amount ?? null : null;
    metrics.push({ key, label, unit, value, display: pending ? '待折算' : value === null ? '未上报' : formatValue(value), direction: 'none' });
  }
  return metrics;
}
