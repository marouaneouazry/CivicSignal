import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { PHOTO_LIMIT, preparePhoto } from './report-photo';

describe('Citizen report photo preparation', () => {
  const decode = vi.fn<() => Promise<void>>();
  let width: number;

  beforeEach(() => {
    vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:fixture');
    vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => undefined);
    width = 4000;
    decode.mockReset().mockResolvedValue(undefined);
    vi.stubGlobal('Image', class {
      readonly naturalWidth = width;
      readonly naturalHeight = 3000;
      decode = decode;
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('keeps an already compliant smartphone photo byte-for-byte', async () => {
    const file = new File([new Uint8Array(PHOTO_LIMIT)], 'fixture.jpg', { type: 'image/jpeg' });
    expect(await preparePhoto(file)).toBe(file);
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:fixture');
  });

  it('resizes a larger photograph proportionally and encodes it below the existing limit', async () => {
    const drawImage = vi.fn();
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(
      { drawImage } as unknown as CanvasRenderingContext2D,
    );
    const encode = vi.spyOn(HTMLCanvasElement.prototype, 'toBlob').mockImplementation((done, mime) =>
      done(new Blob(['compressed fixture'], { type: mime })),
    );
    const file = new File([new Uint8Array(PHOTO_LIMIT + 1)], 'fixture.jpeg', { type: 'image/jpeg' });
    const prepared = await preparePhoto(file);
    expect(prepared.name).toBe('fixture.jpg');
    expect(prepared.type).toBe('image/jpeg');
    expect(prepared.size).toBeLessThanOrEqual(PHOTO_LIMIT);
    expect(drawImage).toHaveBeenCalledWith(expect.any(Image), 0, 0, 3200, 2400);
    expect(encode).toHaveBeenCalledWith(expect.any(Function), 'image/jpeg', 0.9);
  });

  it('compresses photos with too many decoded pixels even when the file is small', async () => {
    width = 9000;
    const drawImage = vi.fn();
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(
      { drawImage } as unknown as CanvasRenderingContext2D,
    );
    vi.spyOn(HTMLCanvasElement.prototype, 'toBlob').mockImplementation(done =>
      done(new Blob(['compressed'], { type: 'image/webp' })),
    );
    const result = await preparePhoto(new File(['fixture'], 'oversized.png', { type: 'image/png' }));
    expect(result.type).toBe('image/webp');
    expect(drawImage).toHaveBeenCalledWith(expect.any(Image), 0, 0, 3200, 1067);
  });

  it('rejects unreadable photos and unsupported file types', async () => {
    decode.mockRejectedValue(new Error('decode error'));
    await expect(preparePhoto(new File(['broken'], 'broken.png', { type: 'image/png' }))).rejects.toThrow('ne peut pas être lue');
    await expect(preparePhoto(new File(['fixture'], 'fixture.svg', { type: 'image/svg+xml' }))).rejects.toThrow('JPG');
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:fixture');
  });
});
