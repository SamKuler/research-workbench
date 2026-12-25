<script setup lang="ts">
import { computed, onMounted, onBeforeUnmount, ref, watch } from 'vue';
import { Maximize2, Minimize2, RotateCcw, ZoomIn } from 'lucide-vue-next';
import { init, use, type EChartsType } from 'echarts/core';
import { LineChart, BarChart, ScatterChart } from 'echarts/charts';
import { GridComponent, TooltipComponent, LegendComponent, DataZoomComponent, AriaComponent } from 'echarts/components';
import { CanvasRenderer } from 'echarts/renderers';
import type { ChartPayload } from '../lib/resultTypes';
import { chartPresentation, displayResultValue } from '../lib/resultPresentation';
use([LineChart, BarChart, ScatterChart, GridComponent, TooltipComponent, LegendComponent, DataZoomComponent, AriaComponent, CanvasRenderer]);
const props = defineProps<{ payload: ChartPayload; title: string; embedded?: boolean }>();
const container = ref<HTMLElement>();
const plot = ref<HTMLElement>();
const canFullscreen = document.fullscreenEnabled;
const fullscreen = ref(false);
const fullscreenError = ref('');
async function toggleFullscreen() {
  fullscreenError.value = '';
  try {
    if (fullscreen.value) await document.exitFullscreen();
    else await plot.value?.requestFullscreen();
  } catch {
    fullscreenError.value = '当前窗口无法切换全屏，请检查浏览器设置。';
  }
}
function syncFullscreen() {
  fullscreen.value = document.fullscreenElement === plot.value;
}
const palette = ['#176b87', '#a64b21', '#387542', '#7c579e', '#9b6b0b', '#366d98'];
const presentation = computed(() => chartPresentation(props.payload));
const zoomOverride = ref<boolean>();
const zoomEnabled = computed(() => zoomOverride.value ?? presentation.value.dense);
const hiddenSeries = ref(new Set<string>());
const labelLines = computed(() => presentation.value.categorical ? Math.max(1, ...presentation.value.categories.map(label => Math.ceil(Array.from(label).length / 12))) : 1);
const chartHeight = computed(() => (props.embedded ? 260 : 320) + (labelLines.value - 1) * 14);
let chart: EChartsType | undefined;
let observer: ResizeObserver | undefined;
function draw(reset = false) {
  if (!chart) return;
  const { categorical, categories } = presentation.value;
  const zoom = zoomEnabled.value && !reset
    ? (chart.getOption()?.dataZoom as { start: number; end: number }[] | undefined)?.[0]
    : undefined;
  chart.setOption({
    animation: false,
    aria: { enabled: true },
    color: palette,
    grid: { left: 8, right: 16, top: 12, bottom: zoomEnabled.value ? 45 : 12, containLabel: true },
    legend: { show: false, selected: Object.fromEntries(props.payload.series.map(series => [series.name, !hiddenSeries.value.has(series.name)])) },
    tooltip: { trigger: props.payload.chart_type === 'scatter' ? 'item' : 'axis', renderMode: 'richText', confine: true },
    xAxis: { type: categorical ? 'category' : 'value', ...(categorical ? { data: categories } : {}), axisLabel: { hideOverlap: true, ...(categorical ? { width: 88, overflow: 'break', interval: categories.length <= 8 ? 0 : 'auto', hideOverlap: categories.length > 8 } : {}) }, axisLine: { lineStyle: { color: '#aab2ba' } } },
    yAxis: { type: 'value', scale: props.payload.chart_type !== 'bar', splitLine: { lineStyle: { color: '#e2e5e9' } } },
    dataZoom: zoomEnabled.value ? [{ type: 'slider', height: 20, bottom: 0, filterMode: 'none', start: zoom?.start ?? 0, end: zoom?.end ?? 100 }, { type: 'inside', filterMode: 'none' }] : [],
    series: props.payload.series.map(series => ({
      name: series.name, type: props.payload.chart_type, connectNulls: false,
      showSymbol: series.points.length < 50,
      data: series.points.map(point => [categorical ? String(point.x) : point.x, point.y]),
    })),
  }, true);
}
function resetView() {
  hiddenSeries.value = new Set();
  draw(true);
}
function toggleSeries(name: string) {
  const hidden = new Set(hiddenSeries.value);
  if (hidden.has(name)) hidden.delete(name); else hidden.add(name);
  hiddenSeries.value = hidden;
  chart?.dispatchAction({ type: 'legendToggleSelect', name });
}
onMounted(() => {
  if (!container.value) return;
  chart = init(container.value, undefined, { renderer: 'canvas' });
  observer = new ResizeObserver(() => chart?.resize());
  observer.observe(container.value);
  draw();
});
watch(() => props.payload, () => {
  const currentNames = new Set(props.payload.series.map(series => series.name));
  hiddenSeries.value = new Set([...hiddenSeries.value].filter(name => currentNames.has(name)));
  draw();
}, { deep: true });
watch(zoomEnabled, () => draw());
onBeforeUnmount(() => { observer?.disconnect(); chart?.dispose(); });
</script>
<template>
  <figure ref="plot" class="result-plot" @fullscreenchange="syncFullscreen">
    <h2 v-if="fullscreen">{{ title }}</h2>
    <div class="plot-header">
      <div class="chart-legend" role="group" aria-label="图例，点击切换数据系列">
        <button v-for="(series, index) in payload.series" :key="series.name" type="button"
          :aria-pressed="!hiddenSeries.has(series.name)" @click="toggleSeries(series.name)">
          <span class="legend-swatch" :style="{ backgroundColor: palette[index % palette.length] }" />{{ series.name }}
        </button>
      </div>
      <div class="chart-tools">
        <button type="button" :aria-pressed="zoomEnabled" @click="zoomOverride = !zoomEnabled">
          <ZoomIn :size="15" />{{ zoomEnabled ? '关闭缩放' : '开启缩放' }}
        </button>
        <button v-if="zoomEnabled || hiddenSeries.size" type="button" class="icon-button"
          aria-label="重置图表视图" title="重置图表视图" @click="resetView"><RotateCcw :size="16" /></button>
        <button v-if="canFullscreen" type="button" class="icon-button" :aria-label="fullscreen ? '退出全屏' : '全屏查看图表'"
          :title="fullscreen ? '退出全屏' : '全屏查看图表'" @click="toggleFullscreen">
          <Minimize2 v-if="fullscreen" :size="16" /><Maximize2 v-else :size="16" />
        </button>
      </div>
    </div>
    <p v-if="fullscreenError" role="alert" class="error">{{ fullscreenError }}</p>
    <div v-if="payload.y_label" class="axis-title">{{ payload.y_label }}</div>
    <div class="chart-scroll"><div ref="container" class="general-result-chart" :style="{ height: fullscreen ? `max(${chartHeight}px, 70dvh)` : `${chartHeight}px`, minWidth: presentation.categorical ? `${Math.min(presentation.categories.length, 8) * 100}px` : undefined }" role="img" :aria-label="`${title}，${payload.series.length} 组数据，完整数值见下方图表数据`" /></div>
    <figcaption v-if="payload.x_label" class="axis-title x-title">{{ payload.x_label }}</figcaption>
    <details class="chart-data"><summary>图表数据</summary><div class="chart-data-scroll" tabindex="0" aria-label="图表原始数据，可滚动"><table><thead><tr><th>系列</th><th>{{ payload.x_label || 'X' }}</th><th class="numeric">{{ payload.y_label || 'Y' }}</th></tr></thead><tbody><template v-for="(series, index) in payload.series" :key="index"><tr v-for="(point, pointIndex) in series.points" :key="pointIndex"><td>{{ series.name }}</td><td>{{ point.x }}</td><td class="numeric" :aria-label="point.y === null ? '空值' : undefined">{{ displayResultValue(point.y) }}</td></tr></template></tbody></table></div></details>
  </figure>
</template>
<style scoped>
.result-plot { min-width: 0; margin: 0; }
.chart-scroll { max-width: 100%; overflow-x: auto; }
.general-result-chart { width: 100%; min-width: 0; }
.result-plot:fullscreen { background: var(--surface); overflow: auto; padding: var(--panel-padding); }
.result-plot h2 { overflow-wrap: anywhere; }
.plot-header, .chart-legend, .chart-tools { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; }
.plot-header { justify-content: space-between; margin-bottom: 10px; gap: 8px 16px; }
.chart-tools { margin-left: auto; }
.chart-tools button, .chart-legend button { font-size: 13px; color: var(--muted); }
.chart-tools button:not(.icon-button) { padding: 5px 9px; min-height: 34px; }
.chart-tools button[aria-pressed="true"] { color: var(--accent); border-color: #b6d5df; background: var(--accent-soft); }
.chart-legend button { min-height: 34px; padding: 5px 8px; max-width: 100%; white-space: normal; overflow-wrap: anywhere; border-color: transparent; font-weight: 400; }
.chart-legend button[aria-pressed="false"] { text-decoration: line-through; }
.chart-legend button[aria-pressed="false"] .legend-swatch { opacity: .35; }
.legend-swatch { width: 18px; height: 3px; border-radius: 2px; flex-shrink: 0; }
@media (max-width: 850px) {
  .chart-tools button:not(.icon-button), .chart-legend button { min-height: 44px; }
}
.axis-title { color: var(--muted); font-size: 12px; overflow-wrap: anywhere; }
.x-title { text-align: center; margin-top: var(--space-2); }
.chart-data { margin-top: var(--space-3); font-size: 12px; }
.chart-data summary { cursor: pointer; color: var(--muted); padding-block: var(--space-2); }
.chart-data-scroll { max-height: 360px; overflow: auto; overscroll-behavior: contain; }
.chart-data table { border-collapse: separate; border-spacing: 0; width: 100%; }
.chart-data th, .chart-data td { padding: var(--space-2); border-bottom: 1px solid var(--border); text-align: left; overflow-wrap: anywhere; }
.chart-data th { position: sticky; top: 0; z-index: 2; background: var(--canvas); background-clip: padding-box; box-shadow: 0 -2px 0 var(--canvas); font-weight: 500; }
.chart-data .numeric { text-align: right; font-variant-numeric: tabular-nums; }
.chart-legend button:hover, .chart-tools button:hover { background: var(--canvas); }
</style>
