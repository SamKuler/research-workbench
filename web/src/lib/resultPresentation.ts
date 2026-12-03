import type { ChartPayload, TableCell } from './resultTypes';

/** Preserve the supplied scalar, including zero and full numeric precision. */
export const displayResultValue = (value: TableCell | undefined): string => value == null ? '—' : String(value);

/** Validate JSON, then indent original tokens so numeric lexemes remain unchanged. */
export function formatJsonText(source: string): string | null {
  try { JSON.parse(source); } catch { return null; }
  const tokens = source.match(/"(?:[^"\\]|\\.)*"|[^\s{}\[\],:]+|[{}\[\],:]/g) || [];
  let depth = 0;
  let output = '';
  const newline = () => '\n' + '  '.repeat(depth);
  for (let i = 0; i < tokens.length; i++) {
    const token = tokens[i];
    if (token === '{' || token === '[') {
      output += token;
      depth++;
      if (tokens[i + 1] !== (token === '{' ? '}' : ']')) output += newline();
    } else if (token === '}' || token === ']') {
      depth--;
      if (tokens[i - 1] !== (token === '}' ? '{' : '[')) output += newline();
      output += token;
    } else if (token === ',') output += ',' + newline();
    else if (token === ':') output += ': ';
    else output += token;
  }
  return output;
}

export function chartPresentation(payload: ChartPayload) {
  const categorical = payload.series.some(series => series.points.some(point => typeof point.x === 'string'));
  const categories = categorical ? [...new Set(payload.series.flatMap(series => series.points.map(point => String(point.x))))] : [];
  const pointCount = Math.max(0, ...payload.series.map(series => series.points.length));
  return { categorical, categories, dense: pointCount > 40 };
}
