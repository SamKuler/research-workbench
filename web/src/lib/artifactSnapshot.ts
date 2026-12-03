import type { ImageSnapshot } from './documentToSlides';

export async function loadArtifactSnapshot(path: string): Promise<ImageSnapshot> {
  const response = await fetch(path, { credentials: 'same-origin', redirect: 'error' });
  if (!response.ok) throw new Error('读取文档图片失败，请重试。');
  const blob = await response.blob();
  if (!['image/png', 'image/jpeg'].includes(blob.type)) throw new Error('文档图片需为 PNG 或 JPEG 格式。');
  const url = URL.createObjectURL(blob);
  try {
    const image = new Image();
    image.src = url;
    await image.decode();
    const src = await new Promise<string>((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result as string);
      reader.onerror = () => reject(new Error('无法读取文档图片。'));
      reader.readAsDataURL(blob);
    });
    return { src, width: image.naturalWidth, height: image.naturalHeight };
  } finally {
    URL.revokeObjectURL(url);
  }
}
