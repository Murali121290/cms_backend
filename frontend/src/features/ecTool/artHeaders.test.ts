import { describe, expect, it } from 'vitest'
import { readArtHeader } from './artHeaders'

const be32 = (n: number) => [(n >>> 24) & 255, (n >>> 16) & 255, (n >>> 8) & 255, n & 255]
const le16 = (n: number) => [n & 255, (n >> 8) & 255]
const le32 = (n: number) => [n & 255, (n >> 8) & 255, (n >> 16) & 255, (n >>> 24) & 255]
const file = (bytes: number[] | string, name: string) =>
  new File([typeof bytes === 'string' ? bytes : new Uint8Array(bytes)], name)

describe('readArtHeader', () => {
  it('reads a PNG: size, colour type and pHYs DPI', async () => {
    const ihdr = [...be32(13), ...'IHDR'.split('').map((c) => c.charCodeAt(0)), ...be32(2100), ...be32(1400), 8, 2, 0, 0, 0, 0, 0, 0, 0]
    const phys = [...be32(9), ...'pHYs'.split('').map((c) => c.charCodeAt(0)), ...be32(11811), ...be32(11811), 1, 0, 0, 0, 0]
    const idat = [...be32(0), ...'IDAT'.split('').map((c) => c.charCodeAt(0)), 0, 0, 0, 0]
    const h = await readArtHeader(file([0x89, 0x50, 0x4e, 0x47, 13, 10, 26, 10, ...ihdr, ...phys, ...idat], 'f.png'))
    expect(h).toMatchObject({ w: 2100, h: 1400, dpi: 300, mode: 'RGB', bits: 8 })
  })

  it('reads a TIFF: CMYK at 300 dpi', async () => {
    const tags: [number, number, number, number][] = [
      [256, 3, 1, 2400], [257, 3, 1, 1800], [258, 3, 4, 0], [262, 3, 1, 5], [282, 5, 1, 0], [283, 5, 1, 0], [296, 3, 1, 2],
    ]
    const ifdLen = 2 + tags.length * 12 + 4
    const rational = 8 + ifdLen // where the 300/1 rational is stored
    const ifd = [...le16(tags.length)]
    for (const [id, type, cnt, v] of tags) ifd.push(...le16(id), ...le16(type), ...le32(cnt), ...(type === 5 ? le32(rational) : type === 3 ? [...le16(v), 0, 0] : le32(v)))
    ifd.push(...le32(0))
    const h = await readArtHeader(file([0x49, 0x49, 42, 0, ...le32(8), ...ifd, ...le32(300), ...le32(1)], 'f.tif'))
    expect(h).toMatchObject({ w: 2400, h: 1800, dpi: 300, mode: 'CMYK', dpiGuess: false })
  })

  it('reads a JPEG: greyscale, no JFIF density → 72 assumed', async () => {
    // SOF0: length 11, precision 8, height 768 (0x0300), width 1024 (0x0400), 1 component
    const sof = [0xff, 0xc0, 0, 11, 8, 0x03, 0x00, 0x04, 0x00, 1, 1, 0x11, 0]
    const h = await readArtHeader(file([0xff, 0xd8, ...sof], 'f.jpg'))
    expect(h).toMatchObject({ w: 1024, h: 768, mode: 'Gray', dpi: 72, dpiGuess: true })
  })

  it('reads an EPS: BoundingBox and two spot plates', async () => {
    const eps = '%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 504 360\n%%DocumentProcessColors: Black\n%%DocumentCustomColors: (PANTONE 300 C)\n'
    const h = await readArtHeader(file(eps, 'f.eps'))
    expect(h).toMatchObject({ vec: 1, wpt: 504, hpt: 360, mode: 'Spot', plates: ['Black', 'PANTONE 300 C'] })
  })

  it('returns null for an unreadable file', async () => {
    expect(await readArtHeader(file([1, 2, 3, 4], 'f.tif'))).toBeNull()
  })
})
