import test from 'node:test';
import assert from 'node:assert/strict';
import { resultNativeChart } from './resultNativeChart.ts';

const fixture = (chart_type = 'line', series = [{ name: 'Control', points: [{ x: 0, y: -2.5 }, { x: 2, y: 0 }, { x: 4, y: 8.125 }] }]) => ({
  id: 'synthetic-result', run_id: 'synthetic-run', revision: 3, kind: 'chart', title: 'Synthetic measurements',
  payload: { chart_type, x_label: 'Time (s)', y_label: 'Response (mV)', series },
});

test('maps line and bar values, zeroes, series names and axis labels without rounding', () => {
  for (const type of ['line', 'bar']) {
    const result = fixture(type);
    const { chart } = resultNativeChart(result, 3);
    assert.equal(chart.chartType, type);
    assert.deepEqual(chart.data, { labels: ['0', '2', '4'], legends: ['Control'], series: [[-2.5, 0, 8.125]], title: result.title, xLabel: 'Time (s)', yLabel: 'Response (mV)' });
    assert.deepEqual(chart.result_reference, { result_id: result.id, run_id: result.run_id, revision: 3, rendered_revision: 3, title: result.title });
    assert.deepEqual(JSON.parse(JSON.stringify(chart)), chart);
  }
});

test('maps a numeric scatter series to separate X and Y rows and retains live binding', () => {
  const { chart } = resultNativeChart(fixture('scatter', [{ name: 'Observed', points: [{ x: -7, y: 3 }, { x: 0.125, y: 0 }, { x: 19, y: 8 }] }]), null);
  assert.deepEqual(chart.data.series, [[-7, 0.125, 19], [3, 0, 8]]);
  assert.deepEqual(chart.data.legends, ['Time (s)', 'Observed']);
  assert.equal(chart.result_reference.revision, null);
});

test('retains aligned categorical series including meaningful zeroes', () => {
  const { chart } = resultNativeChart(fixture('bar', ['A', 'B'].map((name, i) => ({ name, points: [{ x: 'First', y: i }, { x: 'Second', y: i + 1 }] }))), null);
  assert.deepEqual(chart.data.labels, ['First', 'Second']);
  assert.deepEqual(chart.data.series, [[0, 1], [1, 2]]);
});

test('rejects missing values, irregular axes and mismatched series rather than inventing values', () => {
  const points = xs => xs.map(x => ({ x, y: 2 }));
  const cases = [
    fixture('line', [{ name: 'A', points: [{ x: 0, y: 1 }, { x: 1, y: null }] }]),
    fixture('line', [{ name: 'A', points: points([0, 1, 7]) }]),
    fixture('bar', [{ name: 'A', points: points([0, 1]) }, { name: 'B', points: points([1]) }]),
    fixture('line', [{ name: 'A', points: points([1, 0]) }]),
    fixture('line', [{ name: 'A', points: points(['A', 'A']) }]),
    fixture('line', [{ name: 'A', points: points([0, '1']) }]),
    fixture('scatter', [{ name: 'A', points: points([0, 1]) }, { name: 'B', points: points([0, 1]) }]),
    fixture('scatter', [{ name: 'A', points: points(['A', 'B']) }]),
    fixture('line', [{ name: 'A', points: points(Array.from({ length: 31 }, (_, i) => i)) }]),
    fixture('bar', Array.from({ length: 7 }, (_, i) => ({ name: String(i), points: points([0, 1]) }))),
  ];
  for (const result of cases) { const mapped = resultNativeChart(result, null); assert.equal(mapped.chart, undefined); assert.ok(mapped.reason); }
});
