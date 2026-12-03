import test from 'node:test';
import assert from 'node:assert/strict';
import { displayResultValue, formatJsonText, chartPresentation } from './resultPresentation.ts';

test('JSON layout preserves numeric lexemes, escaping, strings, and empty containers', () => {
  const source = '{"id":900719925474099312345,"scale":1.200e+99,"negative":-0,"text":"{keep} \\\"quote\\\" \\n  spacing","empty":[{},[]],"nested":{"ready":true,"value":null}}';
  const formatted = formatJsonText(source);
  const tokens = value => value.match(/"(?:[^"\\]|\\.)*"|[^\s{}\[\],:]+|[{}\[\],:]/g);
  assert.deepEqual(tokens(formatted), tokens(source));
  assert.deepEqual(JSON.parse(formatted), JSON.parse(source));
  assert.ok(formatted.split('\n').length > 8);
  assert.equal(formatJsonText('plain text'), null);
  assert.equal(formatJsonText('{"value":1,}'), null);
  assert.equal(formatJsonText('"a plain JSON string"'), '"a plain JSON string"');
});

test('scalar display distinguishes missing data, zero, booleans, and complete numbers', () => {
  assert.equal(displayResultValue(null), '—');
  assert.equal(displayResultValue(0), '0');
  assert.equal(displayResultValue(0.123456789123), '0.123456789123');
  assert.equal(displayResultValue(false), 'false');
  assert.equal(displayResultValue(''), '');
});

test('chart axes use data types, and zoom density follows each series without changing missing points', () => {
  const numeric = { chart_type: 'line', series: [{ name: 'Synthetic series', points: [{ x: 0, y: 0 }, { x: 100, y: null }, { x: 101, y: 3 }] }] };
  const before = structuredClone(numeric);
  assert.deepEqual(chartPresentation(numeric), { categorical: false, categories: [], dense: false });
  assert.deepEqual(numeric, before);
  const category = { ...numeric, series: [{ name: 'Group', points: [{ x: 'Long synthetic category', y: 0 }, { x: 'Second', y: null }] }] };
  assert.deepEqual(chartPresentation(category), { categorical: true, categories: ['Long synthetic category', 'Second'], dense: false });
  assert.equal(chartPresentation({ ...numeric, series: [{ name: 'Dense', points: Array.from({ length: 60 }, (_, x) => ({ x, y: x })) }] }).dense, true);
});
