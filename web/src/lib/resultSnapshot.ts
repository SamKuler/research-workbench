import { api } from './api';
import type { Result } from './types';
import type { ResultSnapshot } from './documentToSlides';

export async function loadResultSnapshot(id: string, revision: number | null): Promise<ResultSnapshot> {
  const result = await api<Result>(`/results/${encodeURIComponent(id)}${revision === null ? '' : `?revision=${revision}`}`);
  return snapshotResult(result, revision);
}

export async function snapshotResult(result: Result, revision: number | null): Promise<ResultSnapshot> {
  const id = result.id;
  const response = await fetch(`/api/results/${encodeURIComponent(id)}/chart.svg?revision=${result.revision}`, { credentials: 'same-origin' });
  if (!response.ok) throw new Error('读取结果图表失败，请重试。');
  const url = URL.createObjectURL(await response.blob());
  try {
    const image = new Image();
    image.src = url;
    await image.decode();
    const canvas = document.createElement('canvas');
    canvas.width = image.naturalWidth;
    canvas.height = image.naturalHeight;
    const context = canvas.getContext('2d');
    if (!context) throw new Error('无法生成结果图表快照。');
    context.drawImage(image, 0, 0);
    return {
      src: canvas.toDataURL('image/png'), width: canvas.width, height: canvas.height,
      reference: { result_id: id, revision, rendered_revision: result.revision, title: result.title, run_id: result.run_id },
    };
  } finally {
    URL.revokeObjectURL(url);
  }
}
