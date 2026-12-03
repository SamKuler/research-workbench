import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import pptxgen from 'pptxgenjs';
import { resultNativeChart } from '../../web/src/lib/resultNativeChart.ts';

const inspect = `
import sys,json
from io import BytesIO
from zipfile import ZipFile
from xml.etree import ElementTree as E
ns={'c':'http://schemas.openxmlformats.org/drawingml/2006/chart','s':'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
output=[]
with ZipFile(BytesIO(sys.stdin.buffer.read())) as archive:
 charts=sorted(x for x in archive.namelist() if x.startswith('ppt/charts/chart') and x.endswith('.xml'))
 books=sorted(x for x in archive.namelist() if x.startswith('ppt/embeddings/') and x.endswith('.xlsx'))
 for chart,book in zip(charts,books):
  root=E.fromstring(archive.read(chart))
  cached=[]
  for series in root.findall('.//c:ser',ns):
   values=series.findall('c:val/c:numRef/c:numCache/c:pt/c:v',ns) or series.findall('c:yVal/c:numRef/c:numCache/c:pt/c:v',ns)
   cached.append([float(v.text) for v in values])
  with ZipFile(BytesIO(archive.read(book))) as workbook:
   root=E.fromstring(workbook.read('xl/worksheets/sheet1.xml'))
   strings=[item.text for item in E.fromstring(workbook.read('xl/sharedStrings.xml')).findall('.//s:t',ns)]
   cells={}
   for cell in root.findall('.//s:c',ns):
    value=cell.find('s:v',ns)
    cells[cell.attrib['r']]=strings[int(value.text)] if cell.attrib.get('t')=='s' else None if value is None or value.text is None else float(value.text)
  output.append({'values':cached,'cells':cells})
 print(json.dumps({'chartCount':len(charts),'workbookCount':len(books),'charts':output}))
`;

test('native line, bar and scatter PPTX preserve exact values in chart caches and editable workbooks', async () => {
  const pptx = new pptxgen();
  const expected = [-2.5, 0, 8.125];
  for (const type of ['line', 'bar', 'scatter']) {
    const result = {
      id: `synthetic-${type}`, run_id: 'synthetic-run', kind: 'chart', revision: 1, title: `Synthetic ${type}`,
      payload: { chart_type: type, x_label: 'Time', y_label: 'Response', series: [{ name: 'Control', points: [0, 2, 4].map((x, index) => ({ x, y: expected[index] })) }] },
    };
    const { chart } = resultNativeChart(result, null);
    pptx.addSlide().addChart(pptx.ChartType[type], chart.data.series.map((values, index) => ({ name: chart.data.legends[index], labels: chart.data.labels, values })), { x: 1, y: 1, w: 8, h: 4 });
  }
  const content = await pptx.write({ outputType: 'nodebuffer' });
  const result = spawnSync('python3', ['-c', inspect], { input: content, maxBuffer: 1024 * 1024 });
  assert.equal(result.status, 0, result.stderr.toString());
  const exported = JSON.parse(result.stdout.toString());
  assert.equal(exported.chartCount, 3);
  assert.equal(exported.workbookCount, 3);
  for (const chart of exported.charts) {
    assert.deepEqual(chart.values, [expected]);
    assert.equal(chart.cells.B1, 'Control');
    assert.deepEqual([chart.cells.B2, chart.cells.B3, chart.cells.B4], expected);
  }
  assert.deepEqual([exported.charts[2].cells.A2, exported.charts[2].cells.A3, exported.charts[2].cells.A4], [0, 2, 4]);
});
