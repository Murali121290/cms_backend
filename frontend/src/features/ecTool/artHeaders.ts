// Read an art file's header in the browser (first 256 KB only): the file is never uploaded.
// Sent to /api/v2/ec-tool/art-match (art_files.py) as plain numbers.

export interface ArtHeader {
  w?: number
  h?: number
  dpi?: number
  dpiGuess?: boolean
  bits?: number
  mode: 'Bitmap' | 'Gray' | 'RGB' | 'CMYK' | 'Indexed' | 'Spot' | 'Other' | 'Unknown'
  vec?: 1
  wpt?: number
  hpt?: number
  plates?: string[]
}
export interface ArtFileMeta {
  name: string
  h: ArtHeader | null
  assign_ch?: number
  assign?: string
  part?: string
  skip?: boolean
}

export const ART_EXT = /\.(tiff?|jpe?g|png|eps|ai|pdf|psd)$/i
const HEAD = 262144

function png(buf: Uint8Array, dv: DataView): ArtHeader {
  const ct = buf[25]
  const bits = buf[24]
  const mode: ArtHeader['mode'] = ct === 0 || ct === 4 ? (bits === 1 ? 'Bitmap' : 'Gray') : ct === 3 ? 'Indexed' : 'RGB'
  let dpi = 0
  for (let i = 8; i < buf.length - 20; ) {
    const len = dv.getUint32(i)
    const t = String.fromCharCode(buf[i + 4], buf[i + 5], buf[i + 6], buf[i + 7])
    if (t === 'pHYs' && buf[i + 16] === 1) dpi = Math.round(dv.getUint32(i + 8) * 0.0254)
    if (t === 'IDAT') break
    i += 12 + len
  }
  return { w: dv.getUint32(16), h: dv.getUint32(20), dpi: dpi || 72, dpiGuess: !dpi, mode, bits }
}

function jpeg(buf: Uint8Array, dv: DataView): ArtHeader | null {
  let i = 2
  let dpi = 0
  while (i < buf.length - 9) {
    if (buf[i] !== 0xff) {
      i++
      continue
    }
    const m = buf[i + 1]
    const len = dv.getUint16(i + 2)
    if (m === 0xe0 && buf[i + 4] === 0x4a && buf[i + 11] === 1) dpi = dv.getUint16(i + 12) // JFIF, dots per inch
    if (m === 0xe0 && buf[i + 4] === 0x4a && buf[i + 11] === 2) dpi = Math.round(dv.getUint16(i + 12) * 2.54) // per cm
    if (m >= 0xc0 && m <= 0xcf && ![0xc4, 0xc8, 0xcc].includes(m)) {
      const n = buf[i + 9]
      return { h: dv.getUint16(i + 5), w: dv.getUint16(i + 7), bits: buf[i + 4], mode: n === 1 ? 'Gray' : n === 4 ? 'CMYK' : 'RGB', dpi: dpi || 72, dpiGuess: !dpi }
    }
    i += 2 + len
  }
  return null
}

function tiff(buf: Uint8Array, dv: DataView): ArtHeader {
  const le = buf[0] === 0x49
  const u16 = (o: number) => dv.getUint16(o, le)
  const u32 = (o: number) => dv.getUint32(o, le)
  const ifd = u32(4)
  const n = u16(ifd)
  const tag: Record<number, { v: number; cnt: number }> = {}
  for (let k = 0; k < n; k++) {
    const e = ifd + 2 + k * 12
    if (e + 12 > buf.length) break
    const id = u16(e)
    const type = u16(e + 2)
    const cnt = u32(e + 4)
    let v = type === 3 ? u16(e + 8) : u32(e + 8)
    if (type === 5 && v + 8 <= buf.length) v = u32(v) / (u32(v + 4) || 1)
    tag[id] = { v, cnt }
  }
  const ph = tag[262]?.v
  const bits = (tag[258]?.cnt ?? 1) > 1 ? 8 : tag[258]?.v || 1
  let dpi = tag[282]?.v || 0
  if ((tag[296]?.v || 2) === 3) dpi *= 2.54
  const mode: ArtHeader['mode'] = ph === 5 ? 'CMYK' : ph === 2 ? 'RGB' : ph === 3 ? 'Indexed' : ph != null && ph <= 1 ? (bits === 1 ? 'Bitmap' : 'Gray') : 'Other'
  return { w: tag[256]?.v, h: tag[257]?.v, dpi: Math.round(dpi) || 72, dpiGuess: !dpi, bits, mode }
}

function postscript(txt: string): ArtHeader {
  const bb =
    txt.match(/%%HiResBoundingBox:\s*([\d.-]+)\s+([\d.-]+)\s+([\d.-]+)\s+([\d.-]+)/) ||
    txt.match(/%%BoundingBox:\s*([\d.-]+)\s+([\d.-]+)\s+([\d.-]+)\s+([\d.-]+)/) ||
    txt.match(/\/MediaBox\s*\[\s*([\d.-]+)\s+([\d.-]+)\s+([\d.-]+)\s+([\d.-]+)/)
  const proc = (txt.match(/%%DocumentProcessColors:\s*(.*)/)?.[1] ?? '').trim().split(/\s+/).filter(Boolean)
  const spot = [...txt.matchAll(/%%(?:DocumentCustomColors|CMYKCustomColor|PlateColor):\s*\(?([^)\r\n]+)/g)].map((m) => m[1].trim())
  const plates = [...new Set([...proc, ...spot])]
  const mode: ArtHeader['mode'] = spot.length ? 'Spot' : plates.length === 1 && /black|gray|grey/i.test(plates[0]) ? 'Gray' : plates.length ? 'CMYK' : 'Unknown'
  return { vec: 1, wpt: bb ? +bb[3] - +bb[1] : 0, hpt: bb ? +bb[4] - +bb[2] : 0, plates, mode }
}

/** Psd: 'Photoshop' header — size, colour mode, depth (resolution sits in the image resources; 72 assumed if absent). */
function psd(dv: DataView): ArtHeader {
  const modes: Record<number, ArtHeader['mode']> = { 0: 'Bitmap', 1: 'Gray', 2: 'Indexed', 3: 'RGB', 4: 'CMYK' }
  const h = dv.getUint32(14)
  const w = dv.getUint32(18)
  const bits = dv.getUint16(22)
  const mode = modes[dv.getUint16(24)] ?? 'Other'
  let dpi = 0
  const cm = dv.getUint32(26)
  const resStart = 30 + cm
  const resLen = dv.getUint32(resStart)
  for (let i = resStart + 4; i < resStart + 4 + resLen && i + 12 < dv.byteLength; ) {
    const id = dv.getUint16(i + 4)
    const nameLen = dv.getUint8(i + 6)
    const pad = (nameLen + 1) % 2 === 0 ? nameLen + 1 : nameLen + 2
    const p = i + 6 + pad
    const size = dv.getUint32(p)
    if (id === 0x03ed && p + 8 <= dv.byteLength) dpi = Math.round(dv.getUint32(p + 4) / 65536)
    i = p + 4 + size + (size % 2)
  }
  return { w, h, bits, mode, dpi: dpi || 72, dpiGuess: !dpi }
}

export async function readArtHeader(file: Blob & { name: string }): Promise<ArtHeader | null> {
  const buf = new Uint8Array(await file.slice(0, HEAD).arrayBuffer())
  const dv = new DataView(buf.buffer)
  const ext = (file.name.split('.').pop() || '').toLowerCase()
  try {
    if (buf[0] === 0x89 && buf[1] === 0x50 && buf[2] === 0x4e) return png(buf, dv)
    if (buf[0] === 0xff && buf[1] === 0xd8) return jpeg(buf, dv)
    if ((buf[0] === 0x49 && buf[1] === 0x49 && buf[2] === 42) || (buf[0] === 0x4d && buf[1] === 0x4d && buf[3] === 42)) return tiff(buf, dv)
    if (buf[0] === 0x38 && buf[1] === 0x42 && buf[2] === 0x50 && buf[3] === 0x53) return psd(dv)
    const txt = new TextDecoder('latin1').decode(buf)
    if (/^%!PS|^%PDF/.test(txt) || (buf[0] === 0xc5 && buf[1] === 0xd0) || ['eps', 'ai', 'pdf'].includes(ext)) return postscript(txt)
  } catch {
    /* corrupt or truncated header */
  }
  return null
}

/** Headers for a list of files (art extensions only; others are sent with h: null so the server can list them as left out). */
export async function readArtFiles(files: (File & { webkitRelativePath?: string })[]): Promise<ArtFileMeta[]> {
  const out: ArtFileMeta[] = []
  for (const f of files) {
    const name = f.webkitRelativePath || f.name
    out.push({ name, h: ART_EXT.test(f.name) ? await readArtHeader(f) : null })
  }
  return out
}
