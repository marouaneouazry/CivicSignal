export const PHOTO_LIMIT = 5 * 1024 * 1024;
export const PHOTO_COUNT = 5;
const PIXEL_LIMIT = 25_000_000;
const FORMATS = ['image/jpeg', 'image/png', 'image/webp'];

export async function preparePhoto(file: File): Promise<File> {
  if (!FORMATS.includes(file.type) || file.size === 0) {
    throw new Error('Choisissez une image JPG, PNG ou WebP.');
  }
  if (file.type === 'image/webp') {
    const header = new Uint8Array(await file.slice(0, 21).arrayBuffer());
    if (new TextDecoder().decode(header.subarray(12, 16)) === 'VP8X' && (header[20] & 2)) {
      throw new Error('Choisissez une photo fixe.');
    }
  }

  const source = URL.createObjectURL(file);
  try {
    const image = new Image();
    image.src = source;
    await image.decode().catch(() => { throw new Error('Cette photo ne peut pas être lue.'); });
    const { naturalWidth: width, naturalHeight: height } = image;
    if (file.size <= PHOTO_LIMIT && width * height <= PIXEL_LIMIT) return file;

    const canvas = document.createElement('canvas');
    const context = canvas.getContext('2d');
    if (!context) throw new Error('La compression est indisponible sur cet appareil.');
    try {
      const mime = file.type === 'image/jpeg' ? 'image/jpeg' : 'image/webp';
      const longestSide = Math.max(width, height);
      for (const target of [3200, 2560, 2048, 1800]) {
        const scale = Math.min(1, target / longestSide);
        canvas.width = Math.max(1, Math.round(width * scale));
        canvas.height = Math.max(1, Math.round(height * scale));
        context.imageSmoothingQuality = 'high';
        context.drawImage(image, 0, 0, canvas.width, canvas.height);

        for (const quality of [0.9, 0.84, 0.78]) {
          const blob = await new Promise<Blob | null>(resolve => canvas.toBlob(resolve, mime, quality));
          if (blob && FORMATS.includes(blob.type) && blob.size > 0 && blob.size <= PHOTO_LIMIT) {
            const extension = blob.type === 'image/jpeg' ? 'jpg' : blob.type.slice('image/'.length);
            return new File([blob], file.name.replace(/\.[^.]+$/, '') + '.' + extension, { type: blob.type });
          }
          if (blob?.type === 'image/png') break;
        }
        if (scale === 1 && longestSide <= 1800) break;
      }
    } finally {
      canvas.width = canvas.height = 1;
    }
    throw new Error('La photo reste trop volumineuse après compression. Choisissez une autre image.');
  } finally {
    URL.revokeObjectURL(source);
  }
}
