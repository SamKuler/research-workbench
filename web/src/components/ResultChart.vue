<script setup lang="ts">
import { onMounted, onBeforeUnmount, ref, watch } from 'vue';
import { init, use, type EChartsType } from 'echarts/core';
import { LineChart, BarChart, ScatterChart } from 'echarts/charts';
import { GridComponent, TooltipComponent, LegendComponent, DataZoomComponent, AriaComponent } from 'echarts/components';
import { CanvasRenderer } from 'echarts/renderers';
import type { ChartPayload } from '../lib/resultTypes';
use([LineChart, BarChart, ScatterChart, GridComponent, TooltipComponent, LegendComponent, DataZoomComponent, AriaComponent, CanvasRenderer]);
const props = defineProps<{ payload: ChartPayload; title: string; compact?: boolean }>();
const container = ref<HTMLElement>();
let chart: EChartsType | undefined;
let observer: ResizeObserver | undefined;
function draw() {
  if (!chart) return;
  const categorical = props.payload.series.some(series => series.points.some(point => typeof point.x === 'string'));
  const categories = categorical ? [...new Set(props.payload.series.flatMap(series => series.points.map(point => String(point.x))))] : [];
  chart.setOption({
    animation: false,
    aria: { enabled: true },
    color: ['#176b87', '#a64b21', '#387542', '#7c579e', '#9b6b0b', '#366d98'],
    grid: { left: 16, right: 20, top: 55, bottom: props.compact ? 40 : 72, containLabel: true },
    legend: { type: 'scroll', top: 0 },
    tooltip: { trigger: props.payload.chart_type === 'scatter' ? 'item' : 'axis', renderMode: 'richText', confine: true },
    xAxis: { type: categorical ? 'category' : 'value', ...(categorical ? { data: categories } : {}), name: props.payload.x_label, nameLocation: 'middle', nameGap: 28, axisLabel: { hideOverlap: true } },
    yAxis: { type: 'value', name: props.payload.y_label, scale: props.payload.chart_type !== 'bar' },
    dataZoom: props.compact ? [] : [{ type: 'slider', height: 16, bottom: 5 }, { type: 'inside' }],
    series: props.payload.series.map(series => ({
      name: series.name, type: props.payload.chart_type, connectNulls: false,
      showSymbol: series.points.length < 50,
      data: series.points.map(point => [categorical ? String(point.x) : point.x, point.y]),
    })),
  }, true);
}
onMounted(() => {
  if (!container.value) return;
  chart = init(container.value, undefined, { renderer: 'canvas' });
  observer = new ResizeObserver(() => chart?.resize());
  observer.observe(container.value);
  draw();
});
watch(() => [props.payload, props.compact], draw, { deep: true });
onBeforeUnmount(() => { observer?.disconnect(); chart?.dispose(); });
</script>
<template>
  <div ref="container" class="general-result-chart" :class="{ compact }" role="img" :aria-label="`${title}，${payload.series.length} 组数据；可下载 JSON 查看完整数据`" />
</template>
<style scoped>
.general-result-chart { width: 100%; min-width: 0; height: 320px; margin-block: var(--space-4); }
.general-result-chart.compact { height: 220px; }
@media (max-width: 580px) { .general-result-chart { height: 280px; } }
</style>
