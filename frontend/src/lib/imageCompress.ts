/**
 * 前端上传文件大小预检与长截图 Canvas 等比压缩工具（工程规范 §2.2 / §7.2）。
 *
 * 压缩策略：
 * - CSV 文件仅校验 <= 20MB 上限，不做修改；
 * - 截图文件仅允许 PNG / JPEG / WebP，当图像长边 > 2048px 或体积较大时，
 *   通过离屏 Canvas 等比缩放至长边 <= 2048px 并输出高质量 JPEG/WebP，显著加速多模态上传与推理。
 */

export const MAX_CSV_SIZE_BYTES = 20 * 1024 * 1024 // 20MB
export const MAX_IMAGE_SIZE_BYTES = 10 * 1024 * 1024 // 10MB
export const MAX_IMAGE_DIMENSION = 2048

const ALLOWED_IMAGE_TYPES = new Set(['image/png', 'image/jpeg', 'image/webp'])

export function validateCsvFile(file: File): void {
  if (file.size === 0) {
    throw new Error('所选 CSV 文件内容为空')
  }
  if (file.size > MAX_CSV_SIZE_BYTES) {
    throw new Error('CSV 账单文件大小超过 20MB 上限，请按季度或年度分段导出上传')
  }
}

function loadHtmlImage(objectUrl: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const img = new Image()
    img.onload = () => resolve(img)
    img.onerror = () => reject(new Error('无法解码所选图片，请确认是有效的 PNG/JPEG/WebP 截图'))
    img.src = objectUrl
  })
}

export async function compressScreenshotImage(
  file: File,
  maxDimension: number = MAX_IMAGE_DIMENSION,
  quality = 0.86,
): Promise<File> {
  if (file.size === 0) {
    throw new Error('所选截图文件为空')
  }
  if (!ALLOWED_IMAGE_TYPES.has(file.type)) {
    throw new Error('仅支持上传 PNG、JPEG 或 WebP 格式的截图文件')
  }

  const objectUrl = URL.createObjectURL(file)
  try {
    const img = await loadHtmlImage(objectUrl)
    const origWidth = img.naturalWidth || img.width
    const origHeight = img.naturalHeight || img.height
    const longestSide = Math.max(origWidth, origHeight)

    // 尺寸已在 2048px 以内且体积 <= 2MB 时直接复用原图，避免无谓重编码损失清晰度
    if (longestSide <= maxDimension && file.size <= 2 * 1024 * 1024) {
      return file
    }

    const scale = longestSide > maxDimension ? maxDimension / longestSide : 1
    const targetWidth = Math.max(1, Math.round(origWidth * scale))
    const targetHeight = Math.max(1, Math.round(origHeight * scale))

    const canvas = document.createElement('canvas')
    canvas.width = targetWidth
    canvas.height = targetHeight

    const ctx = canvas.getContext('2d')
    if (!ctx) {
      if (file.size > MAX_IMAGE_SIZE_BYTES) {
        throw new Error('截图文件超过 10MB 上限')
      }
      return file
    }

    // 填充深色底防止透明 PNG 转 JPEG 时文字变黑不可读
    ctx.fillStyle = '#0f172a'
    ctx.fillRect(0, 0, targetWidth, targetHeight)
    ctx.drawImage(img, 0, 0, targetWidth, targetHeight)

    const outputMime = file.type === 'image/webp' ? 'image/webp' : 'image/jpeg'
    const outputExt = outputMime === 'image/webp' ? '.webp' : '.jpg'

    const blob = await new Promise<Blob | null>((resolve) => {
      canvas.toBlob((b) => resolve(b), outputMime, quality)
    })

    if (!blob) {
      if (file.size > MAX_IMAGE_SIZE_BYTES) {
        throw new Error('截图文件超过 10MB 上限')
      }
      return file
    }

    if (blob.size > MAX_IMAGE_SIZE_BYTES) {
      throw new Error('压缩后截图仍超过 10MB 上限，请裁剪长图后重试')
    }

    const baseName = file.name.replace(/\.[^.]+$/, '') || 'clipboard_screenshot'
    return new File([blob], `${baseName}${outputExt}`, {
      type: outputMime,
      lastModified: Date.now(),
    })
  } finally {
    URL.revokeObjectURL(objectUrl)
  }
}
