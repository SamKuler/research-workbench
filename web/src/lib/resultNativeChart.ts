import type { Result } from './types';
import type { ChartPayload } from './resultTypes';
import type { PPTChartElement } from '../../../slide-editor/src/types/slides';

export type NativeResultChart = Pick<PPTChartElement, 'chartType' | 'data' | 'result_reference'>;
export type NativeChartMapping = { chart: NativeResultChart; reason?: never } | { chart?: never; reason: string };

export function resultNativeChart(result: Result, revision: number | null): NativeChartMapping {
  if (result.kind !== 'chart') return { reason: '此类结果使用快照插入。' };
  const payload = result.payload as ChartPayload;
  const { series, chart_type: chartType } = payload;
  if (!series.length || series.some(item => !item.points.length)) return { reason: '空数据图表使用快照插入。' };
  if (series.some(item => item.points.some(point => point.y === null || !Number.isFinite(point.y))))
    return { reason: '图表含缺失值，使用快照保留数据间断。' };
  if (series.some(item => item.points.length > 30) || series.length > 6)
    return { reason: '数据超出图表编辑器的 30 行、6 列范围，使用快照保留完整结果。' };
  const xs = series[0].points.map(point => point.x);
  if (chartType === 'scatter') {
    if (series.length !== 1 || xs.some(x => typeof x !== 'number' || !Number.isFinite(x)))
      return { reason: '多系列或分类坐标散点图使用快照保留坐标。' };
  } else {
    if (series.some(item => item.points.length !== xs.length || item.points.some((point, index) => point.x !== xs[index])) || new Set(xs.map(String)).size !== xs.length)
      return { reason: '各系列坐标未对齐或存在重复坐标，使用快照保留数据位置。' };
    if (xs.some(x => typeof x === 'number') && xs.some(x => typeof x === 'string'))
      return { reason: '混合类型坐标使用快照保留坐标含义。' };
    if (typeof xs[0] === 'number') {
      const values = xs as number[];
      const step = values.length > 1 ? values[1] - values[0] : 1;
      if (step <= 0 || values.some((value, index) => !Number.isFinite(value) || Math.abs(value - values[0] - index * step) > Math.max(1, Math.abs(step * index)) * 1e-10))
        return { reason: '非递增或不等距数值坐标使用快照保留真实间距。' };
    }
  }
  return { chart: {
    chartType,
    data: {
      labels: xs.map(String),
      legends: chartType === 'scatter' ? [payload.x_label || 'X', series[0].name] : series.map(item => item.name),
      series: chartType === 'scatter'
        ? [xs as number[], series[0].points.map(point => point.y as number)]
        : series.map(item => item.points.map(point => point.y as number)),
      title: result.title, xLabel: payload.x_label, yLabel: payload.y_label,
    },
    result_reference: { result_id: result.id, revision, rendered_revision: result.revision, title: result.title, run_id: result.run_id },
  } };
}
