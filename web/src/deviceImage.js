import { encodeFile } from './shared.js'

const inputLimit = 6 * 1024 * 1024
const storedLimit = 2 * 1024 * 1024
const pngSignature = [137, 80, 78, 71, 13, 10, 26, 10]
const jpegFrames = new Set([0xc0, 0xc1, 0xc2])
const invalid = () => new Error('无法读取图片，请选择普通的 PNG 或 JPEG。')

function imageHeader(buffer) {
 const bytes = new Uint8Array(buffer)
 const view = new DataView(buffer)
 if (pngSignature.every((byte, i) => bytes[i] === byte)) {
  if (bytes.length < 33 || view.getUint32(8) !== 13 || view.getUint32(12) !== 0x49484452) throw invalid()
  return {type:'image/png', width:view.getUint32(16), height:view.getUint32(20)}
 }
 if (bytes[0] === 0xff && bytes[1] === 0xd8) {
  let at = 2
  while (at + 4 <= bytes.length && bytes[at++] === 0xff) {
   while (bytes[at] === 0xff) at++
   const marker = bytes[at++]
   if (marker === 0xd9 || marker === 0xda || at + 2 > bytes.length) break
   const length = view.getUint16(at)
   if (length < 2 || at + length > bytes.length) break
   if (jpegFrames.has(marker) && length >= 8)
    return {type:'image/jpeg', width:view.getUint16(at + 5), height:view.getUint16(at + 3)}
   at += length
  }
 }
 throw invalid()
}

async function decodeLocally(blob) {
 if (typeof createImageBitmap === 'function') {
  const bitmap = await createImageBitmap(blob)
  return { image:bitmap, width:bitmap.width, height:bitmap.height, close:()=>bitmap.close() }
 }
 const url = URL.createObjectURL(blob)
 try {
  const image = new Image()
  image.src = url
  await image.decode()
  return { image, width:image.naturalWidth, height:image.naturalHeight, close:()=>URL.revokeObjectURL(url) }
 } catch (error) {
  URL.revokeObjectURL(url)
  throw error
 }
}

function boundedInput(width, height) {
 return width > 0 && height > 0 && Math.max(width, height) <= 6000 && width * height <= 16_000_000
}

export async function normalizeDeviceImage(file) {
 if (!file?.size || file.size > inputLimit) throw new Error('请选择非空且不大于 6 MiB 的图片。')
 const buffer = await file.arrayBuffer()
 const {type, width, height} = imageHeader(buffer)
 if (!boundedInput(width, height)) throw new Error('原图最长边不能超过 6000 像素，且不能超过 1600 万像素。')
 // The browser decoder reads local bytes only. Re-encoding discards source metadata.
 let decoded
 try {
  decoded = await decodeLocally(new Blob([buffer], {type}))
 } catch {
  throw invalid()
 }
 try {
  const {image, width:w, height:h} = decoded
  if (!boundedInput(w, h)) throw invalid()
  const canvas = document.createElement('canvas')
  let scale = Math.min(1, 1600 / Math.max(w, h), Math.sqrt(2_000_000 / (w * h)))
  for (let attempt = 0; attempt < 6; attempt++, scale *= 0.75) {
   canvas.width = Math.max(1, Math.floor(w * scale))
   canvas.height = Math.max(1, Math.floor(h * scale))
   const context = canvas.getContext('2d')
   if (!context) throw invalid()
   context.drawImage(image, 0, 0, canvas.width, canvas.height)
   const normalized = await new Promise(resolve => canvas.toBlob(resolve, 'image/png'))
   if (normalized?.type === 'image/png' && normalized.size > 0 && normalized.size <= storedLimit)
    return await encodeFile(normalized)
  }
  throw new Error('图片无法缩小至 2 MiB，请更换较小的图片。')
 } finally {
  decoded.close()
 }
}
