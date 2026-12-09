import {
  canonicalImagePlaceholder,
  findQuestionImageMetadata,
  mergeQuestionImageSizingIntoTag,
  questionImageType,
  questionImageSizingAttributes,
} from './image-policy.js'

function htmlUnescapeOnce(value) {
  if (typeof document !== 'undefined') {
    const textarea = document.createElement('textarea')
    textarea.innerHTML = String(value ?? '')
    return textarea.value
  }
  return String(value ?? '').replace(/&(#x[0-9a-f]+|#\d+|amp|lt|gt|quot|apos|nbsp);/gi, (all, entity) => {
    const key = String(entity).toLowerCase()
    if (key.startsWith('#x')) return String.fromCodePoint(Number.parseInt(key.slice(2), 16))
    if (key.startsWith('#')) return String.fromCodePoint(Number.parseInt(key.slice(1), 10))
    return { amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: '\u00a0' }[key] ?? all
  })
}

function removeCollectedPageChrome(html) {
  if (!html || !/<[a-z][\s\S]*>/i.test(html) || typeof DOMParser === 'undefined') return html
  const doc = new DOMParser().parseFromString(`<div>${html}</div>`, 'text/html')
  const root = doc.body.firstElementChild
  if (!root) return html
  root.querySelectorAll([
    'script', 'style', 'link', 'meta', 'iframe', 'noscript', 'header', 'footer', 'nav', 'aside',
    'form', 'button', 'input', 'select', 'textarea', '.art-overview', '.breadcrumb', '.pagination',
    '.pager', '.toolbar', '.sidebar', '.advert', '.ad',
  ].join(',')).forEach((element) => element.remove())
  root.querySelectorAll('[class], [id]').forEach((element) => {
    const marker = `${element.className || ''} ${element.id || ''}`
    if (/(?:^|\b)(?:header|footer|nav|crumb|bread|page|pager|pagination|sidebar|toolbar|advert|download|collect|share|login)(?:\b|$)/i.test(marker)) {
      element.remove()
    }
  })
  return root.innerHTML.trim()
}

const mathPattern = /(\$\$[\s\S]*?\$\$|\\\[[\s\S]*?\\\]|\\\([\s\S]*?\\\)|\$(?!\$)[\s\S]*?\$(?!\$))/g

function normalizeEscapedWhitespace(html) {
  // JSON answers contain TeX commands such as \right and \ne. Only decode
  // legacy escaped line breaks in prose, never inside a math expression.
  return String(html || '').split(mathPattern)
    .map((part, index) => index % 2 ? part : part.replace(/\\r\\n|\\[nr](?![A-Za-z])/g, '\n'))
    .join('').replace(/^[\s\u00a0]+/, '')
}

function dedupeTeXSlashesOnlyInMath(value) {
  return String(value ?? '').replace(mathPattern, (block) => {
    // A normally escaped TeX command means this is already decoded JSON.
    // Its double slashes are row breaks (e.g. cases/matrices), not escaping.
    if (/(^|[^\\])\\[A-Za-z]/.test(block)) return block
    return block
      .replace(/\\{3,}([A-Za-z,])/g, (_all, character) => `\\\\ \\${character}`)
      .replace(/\\{2}([A-Za-z,])/g, '\\$1')
  })
}

function escapeAnglesInMathDollarRuns(value) {
  const source = String(value ?? '')
  let output = ''
  let index = 0
  let inline = false
  let display = false
  const escaped = (at) => {
    let cursor = at - 1
    let count = 0
    while (cursor >= 0 && source[cursor] === '\\') { count += 1; cursor -= 1 }
    return count % 2 === 1
  }
  while (index < source.length) {
    const character = source[index]
    if (character === '\\' && index + 1 < source.length) {
      output += source[index] + source[index + 1]
      index += 2
      continue
    }
    if (character === '$' && !escaped(index)) {
      let cursor = index
      while (cursor < source.length && source[cursor] === '$' && !escaped(cursor)) cursor += 1
      let count = cursor - index
      while (count > 0) {
        if (display && count >= 2) { output += '$$'; count -= 2; display = false }
        else if (inline && count === 1) { output += '$'; count -= 1; inline = false }
        else if (!display && !inline && count >= 2) { output += '$$'; count -= 2; display = true }
        else if (!display && !inline) { output += '$'; count -= 1; inline = true }
        else { output += '$'; count -= 1 }
      }
      index = cursor
      continue
    }
    if (inline || display) {
      if (character === '<') { output += '&lt;'; index += 1; continue }
      if (character === '>') { output += '&gt;'; index += 1; continue }
    }
    output += character
    index += 1
  }
  return output
}

function escapeAttribute(value) {
  return String(value ?? '').replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
}

function stripImgLoadAttrs(attributes) {
  return String(attributes || '')
    .replace(/\sloading\s*=\s*(["']).*?\1/gi, '')
    .replace(/\sdecoding\s*=\s*(["']).*?\1/gi, '')
    .replace(/\sfetchpriority\s*=\s*(["']).*?\1/gi, '')
}

export function normalizeQuestionOptionHtml(value, depth = 0) {
  if (value == null) return ''
  if (typeof value !== 'object') return String(value)
  if (depth >= 5) return ''
  for (const key of ['html_tex', 'html', 'text', 'content', 'value']) {
    if (!Object.prototype.hasOwnProperty.call(value, key)) continue
    const resolved = normalizeQuestionOptionHtml(value[key], depth + 1)
    if (resolved) return resolved
  }
  return ''
}

/**
 * Remove the source paper's leading question number from a stem when another
 * question block is responsible for displaying the number. Keep this opt-in:
 * raw-paper and PDF views may intentionally render the source number.
 */
export function stripLeadingQuestionNumber(value) {
  const source = String(value ?? '')
  const wrappers = source.match(/^(?:(?:\s|\u00a0|&nbsp;|&#160;|&#x0*a0;|<br\s*\/?>))*(?:<(?:p|div|span|font|b|strong|i|em)\b[^>]*>(?:(?:\s|\u00a0|&nbsp;|&#160;|&#x0*a0;|<br\s*\/?>))*)*/i)?.[0] || ''
  const leadingNumber = /^(?:[1-9]\d{0,2}\s*(?:[.\uff0e](?!\s*\d)|、|:|：)|第\s*[1-9]\d{0,2}\s*题(?:\s*[.\uff0e、:：]|(?=\s|<|&nbsp;|&#160;|&#x0*a0;)))(?:(?:\s|\u00a0|&nbsp;|&#160;|&#x0*a0;|<br\s*\/?>))*/i
  const body = source.slice(wrappers.length)
  return `${wrappers}${body.replace(leadingNumber, '')}`
}

function stripTdOnly(value) {
  return normalizeQuestionOptionHtml(value).trim().replace(/^<td[^>]*>/i, '').replace(/<\/td>$/i, '')
}

function basename(value) {
  let normalized = String(value || '').replace(/\\/g, '/').split(/[?#]/, 1)[0]
  try { normalized = decodeURIComponent(normalized) } catch {}
  return normalized.slice(normalized.lastIndexOf('/') + 1).toLowerCase()
}

const INLINE_SUB_QUESTION_RE = /[（(]\s*([1-9]\d?)\s*[）)]/g
const INLINE_CHOICE_CUE_RE = /下列|选择|正确的|错误的|不正确的|符合题意|选出|可选|分别是|依次是/
const INLINE_BLANK_RE = /<bk\b|_{2,}|＿{2,}|-{5,}|[（(]\s*[）)]/i
const INLINE_OPTION_MARK_RE = /(?:^|[>\s；;])(?:A|Ａ)[\s]*[.．、:：)）]/i

function embeddedOptionClasses(options) {
  const hasImage = options.some((option) => /<img\b|\[\[[^\]]*image[^\]]*\]\]/i.test(option))
  const hasLong = options.some((option) => option.replace(/<[^>]+>/g, '').replace(/\s+/g, '').length > 24)
  return [
    'embedded-question-options',
    'question-options',
    hasImage ? 'question-options--image' : '',
    hasLong ? 'question-options--long' : '',
  ].filter(Boolean).join(' ')
}

/**
 * Some compound experiment questions keep the whole stem in one HTML field,
 * while the image choices for an earlier sub-question remain on the parent
 * record.  Rendering parent options after the stem places those choices after
 * the final sub-question.  Move the option block immediately before the next
 * numbered sub-question when the target segment is unambiguous.
 */
function relocateParentOptionsIntoCompoundStem(stem, options) {
  const source = String(stem || '')
  if (!Array.isArray(options) || options.length < 2) return { stem: source, options }

  const markers = Array.from(source.matchAll(INLINE_SUB_QUESTION_RE)).map((match) => {
    const markerIndex = Number(match.index || 0)
    const prefix = source.slice(0, markerIndex)
    const wrapper = prefix.match(/(?:<br\s*\/?>)?\s*<span\b[^>]*class\s*=\s*(["'])[^"']*\bphysics-sub-no\b[^"']*\1[^>]*>\s*$/i)
    return {
      index: wrapper ? markerIndex - wrapper[0].length : markerIndex,
      number: Number(match[1] || 0),
    }
  })
  if (markers.length < 2 || markers[0].number !== 1) return { stem: source, options }

  const candidates = []
  for (let index = 0; index < markers.length - 1; index += 1) {
    const marker = markers[index]
    const next = markers[index + 1]
    if (next.number !== marker.number + 1) continue
    const segment = source.slice(marker.index, next.index)
    if (!INLINE_CHOICE_CUE_RE.test(segment) || !INLINE_BLANK_RE.test(segment)) continue
    if (/name\s*=\s*(["'])optionsTable\1/i.test(segment) || INLINE_OPTION_MARK_RE.test(segment)) continue
    candidates.push({ insertAt: next.index })
  }
  if (!candidates.length) return { stem: source, options }

  const target = candidates[candidates.length - 1]
  const block = `<div class="${embeddedOptionClasses(options)}">${options
    .map((option) => `<div class="embedded-question-option question-option">${option}</div>`)
    .join('')}</div>`
  return {
    stem: `${source.slice(0, target.insertAt)}${block}${source.slice(target.insertAt)}`,
    options: [],
  }
}

/**
 * Single source of truth for question stem/option rendering.
 * QuestionPreview.vue and every PDF exporter must call this function.
 */
export function renderQuestionPreviewContent(input = {}) {
  const imagesIndex = Array.isArray(input.imagesIndex) ? input.imagesIndex : []
  const imagesMap = { ...(input.imagesMapFull || {}), ...(input.imagesMap || {}) }
  const resolveAssetUrl = typeof input.resolveAssetUrl === 'function' ? input.resolveAssetUrl : (source) => String(source || '')
  const eagerImages = input.eagerImages === true
  const versionFormulaAsset = typeof input.versionFormulaAsset === 'function'
    ? input.versionFormulaAsset
    : (source) => source

  const imageMetadata = (placeholder = '', paths = []) => findQuestionImageMetadata(imagesIndex, { placeholder, paths })
  const isFormulaAsset = (placeholder = '', relative = '', source = '') => {
    const metadata = imageMetadata(placeholder, [relative, source])
    return questionImageType(metadata, [placeholder, relative, source]) === 'formula'
  }
  const loadingAttributes = (formula) => eagerImages
    ? 'loading="eager" decoding="async" fetchpriority="high"'
    : (formula ? 'loading="eager" decoding="async" fetchpriority="high"' : 'loading="lazy" decoding="async" fetchpriority="low"')
  const buildImageAttributes = (placeholder, source, formula) => {
    const metadata = imageMetadata(placeholder, [source])
    const imageType = formula ? 'formula' : questionImageType(metadata, [placeholder, source])
    const attributes = [
      `data-image-placeholder="${escapeAttribute(placeholder)}"`,
      `data-image-type="${escapeAttribute(imageType)}"`,
    ]
    if (metadata?.part) attributes.push(`data-image-part="${escapeAttribute(metadata.part)}"`)
    const sizing = questionImageSizingAttributes(metadata, escapeAttribute)
    if (sizing) attributes.push(sizing)
    return attributes.join(' ')
  }
  const replacePlaceholderImages = (raw) => String(raw || '').replace(/\[\[[^\]]+\]\]/g, (placeholder) => {
    const canonical = canonicalImagePlaceholder(placeholder)
    const relative = imagesMap[placeholder] ?? imagesMap[canonical]
    if (!relative) return placeholder
    const resolved = resolveAssetUrl(String(relative || ''))
    const formula = isFormulaAsset(canonical, relative, resolved)
    const source = versionFormulaAsset(resolved, formula)
    return `<img src="${escapeAttribute(source)}" alt="" ${buildImageAttributes(canonical, source, formula)} ${loadingAttributes(formula)}>`
  })
  const normalizeExistingImages = (raw) => String(raw || '').replace(/<img\b[^>]*>/gi, (tag) => {
    const sourceMatch = tag.match(/\bsrc\s*=\s*(["'])(.*?)\1/i)
    const originalSource = htmlUnescapeOnce(sourceMatch?.[2] || '').trim()
    const svgName = tag.match(/\bdata-svg-name\s*=\s*(["'])(.*?)\1/i)?.[2] || ''
    const mappedPlaceholder = Object.entries(imagesMap).find(([, value]) => String(value || '') === originalSource)?.[0] || ''
    let metadata = imageMetadata(mappedPlaceholder, svgName ? [svgName, originalSource] : [originalSource])
    const originalName = basename(originalSource)
    if (!metadata && originalName) metadata = imageMetadata('', [originalName])
    const materialized = /^data:image\//i.test(originalSource)
    const mappedSource = materialized ? '' : ((metadata?.placeholder ? imagesMap[metadata.placeholder] : '')
      || Object.values(imagesMap).find((value) => originalName && basename(value) === originalName)
      || '')
    const resolved = resolveAssetUrl(mappedSource || originalSource)
    // A server-side exporter may materialize the SVG as a data URI before
    // this shared renderer runs. In that case the original `/formula/` path
    // is preserved in data-svg-name and must participate in type detection.
    const formula = isFormulaAsset(mappedPlaceholder, svgName || originalSource, resolved)
    const source = versionFormulaAsset(resolved, formula)
    let result = sourceMatch ? tag.replace(sourceMatch[0], `src="${escapeAttribute(source)}"`) : tag
    result = stripImgLoadAttrs(result)
    result = mergeQuestionImageSizingIntoTag(result, metadata || imageMetadata('', [originalSource, resolved]), escapeAttribute)
    result = result.replace(/\sdata-image-type\s*=\s*(["']).*?\1/gi, '')
    result = result.replace(/<img\b/i, `<img data-image-type="${formula ? 'formula' : 'image'}"`)
    return result.replace(/>$/, ` ${loadingAttributes(formula)}>`)
  })
  const pipeline = (raw) => {
    let result = htmlUnescapeOnce(raw)
    result = normalizeEscapedWhitespace(result)
    result = escapeAnglesInMathDollarRuns(result)
    result = removeCollectedPageChrome(result)
    result = normalizeEscapedWhitespace(result)
    result = replacePlaceholderImages(result)
    result = normalizeExistingImages(result)
    result = dedupeTeXSlashesOnlyInMath(result)
    result = escapeAnglesInMathDollarRuns(result)
    result = result.replace(/(\$(?:[^$\\]|\\.)*\$)(?=\s*<table\b)/gi, '$1\u200b')
    return result
  }

  const rawOptions = (Array.isArray(input.options) ? input.options : []).map(stripTdOnly)
  const relocated = relocateParentOptionsIntoCompoundStem(String(input.stem ?? ''), rawOptions)
  const stemHtml = pipeline(relocated.stem)
  const optionsHtml = relocated.options
    .map((option) => pipeline(option).replace(/<img\b/gi, '<wbr><img'))
  const allOptionHtml = optionsHtml.length ? optionsHtml : rawOptions.map((option) => pipeline(option))
  return {
    stemHtml,
    optionsHtml,
    hasImageOptions: allOptionHtml.some((html) => /<img\b/i.test(html) || /\[\[[^\]]*image[^\]]*\]\]/i.test(html)),
    hasLongOptions: allOptionHtml.some((html) => html.replace(/<[^>]+>/g, '').replace(/\s+/g, '').length > 24),
  }
}
