/**
 * Shared image sizing policy for every question-block renderer.
 *
 * Priority: recorded CSS size -> type-aware natural-size fallback -> browser intrinsic size.
 * Formula assets retain their natural size. Ordinary images use 2/3 of their
 * natural size only when the JSON has no recorded CSS display dimensions.
 * Page-level components must only constrain images with max-width: 100%; they must
 * never invent a width of their own.
 */
export function canonicalImagePlaceholder(value) {
  return String(value ?? "")
    .trim()
    .replace(/^\[\[opt(?:ion)?\s*:\s*([A-Z])\s*:/i, (_all, label) => `[[opt${String(label).toUpperCase()}:`)
    .replace(/^\[\[opt(?:ion)?\s*([A-Z])\s*:/i, (_all, label) => `[[opt${String(label).toUpperCase()}:`);
}

function positiveNumber(...values) {
  for (const value of values) {
    const number = Number(value || 0);
    if (Number.isFinite(number) && number > 0) return Math.round(number);
  }
  return 0;
}

function normalizedPath(value) {
  let result = String(value || "").trim().replace(/\\/g, "/");
  try { result = decodeURIComponent(result); } catch { /* keep the original path */ }
  result = result.split("#", 1)[0].split("?", 1)[0].replace(/\/+/, "/").toLowerCase();
  return result;
}

function metadataPaths(item) {
  return [item?.path, item?.local_path, item?.src, item?.url]
    .map(normalizedPath)
    .filter(Boolean);
}

export function findQuestionImageMetadata(imagesIndex, { placeholder = "", paths = [] } = {}) {
  const entries = Array.isArray(imagesIndex) ? imagesIndex : [];
  const canonicalPlaceholderValue = canonicalImagePlaceholder(placeholder);
  if (canonicalPlaceholderValue) {
    const byPlaceholder = entries.find((item) => canonicalImagePlaceholder(item?.placeholder) === canonicalPlaceholderValue);
    if (byPlaceholder) return byPlaceholder;
  }

  const candidates = (Array.isArray(paths) ? paths : [paths]).map(normalizedPath).filter(Boolean);
  if (!candidates.length) return undefined;
  return entries.find((item) => metadataPaths(item).some((itemPath) => candidates.some((candidate) => {
    if (candidate === itemPath || candidate.endsWith(`/${itemPath}`) || itemPath.endsWith(`/${candidate}`)) return true;
    const itemName = itemPath.slice(itemPath.lastIndexOf("/") + 1);
    const candidateName = candidate.slice(candidate.lastIndexOf("/") + 1);
    return itemName.length > 4 && itemName === candidateName;
  })));
}

function hasFormulaMarker(value) {
  let text = String(value || '').trim().replace(/\\/g, '/').toLowerCase();
  try { text = decodeURIComponent(text); } catch { /* keep the original value */ }
  return /(?:^|[\/:_-])formula(?:[\/:_.-]|$)/.test(text);
}

export function questionImageType(metadata, paths = []) {
  const type = String(metadata?.type || '').trim().toLowerCase();
  if (type === 'formula') return 'formula';
  const candidates = [
    metadata?.placeholder,
    metadata?.part,
    ...metadataPaths(metadata),
    ...(Array.isArray(paths) ? paths : [paths]),
  ];
  if (candidates.some(hasFormulaMarker)) return 'formula';
  return 'image';
}

function isFormulaImage(metadata) {
  return questionImageType(metadata) === 'formula';
}

/**
 * Resolve the layout size without touching the image bitmap itself.
 *
 * The source page's recorded CSS width remains the first choice, matching the
 * working Word renderer.  There is one narrow safety guard for formula assets:
 * historical records occasionally contain a CSS box several times larger than
 * the formula's own natural width (for example 93px recorded for a 22px-wide
 * radical).  Promoting that stale CSS width is what produced the giant formula
 * images in PDF.  In that specific case we fall back to the natural width.
 *
 * Height is deliberately *not* forced by the PDF CSS.  It is retained here for
 * diagnostics only; Chrome always derives rendered height from the decoded
 * image aspect ratio (height:auto).  This preserves formula completeness and
 * prevents bad historical css.h values from flattening formulas to 1-2px.
 */
export function questionImageDisplaySize(metadata) {
  const cssWidth = positiveNumber(metadata?.pixel?.css?.w, metadata?.pixel?.css?.width, metadata?.css_width);
  const cssHeight = positiveNumber(metadata?.pixel?.css?.h, metadata?.pixel?.css?.height, metadata?.css_height);
  const naturalWidth = positiveNumber(metadata?.pixel?.natural?.w, metadata?.pixel?.natural?.width, metadata?.natural_width, metadata?.width, metadata?.pixel?.width);
  const naturalHeight = positiveNumber(metadata?.pixel?.natural?.h, metadata?.pixel?.natural?.height, metadata?.natural_height, metadata?.height, metadata?.pixel?.height);
  const imageType = questionImageType(metadata);
  const hasRecordedDisplaySize = cssWidth > 0 || cssHeight > 0;
  let renderWidth = cssWidth;
  if (!renderWidth && cssHeight && naturalWidth && naturalHeight) {
    renderWidth = Math.max(1, Math.round(naturalWidth * cssHeight / naturalHeight));
  }
  if (!renderWidth && naturalWidth) {
    renderWidth = imageType === 'image' && !hasRecordedDisplaySize
      ? Math.max(1, Math.round(naturalWidth * 2 / 3))
      : naturalWidth;
  }

  // Keep CSS-first behavior, but reject only obviously stale *oversized*
  // formula widths.  Do not add a lower-bound heuristic: high-DPI formula
  // bitmaps legitimately have CSS widths much smaller than naturalWidth.
  if (isFormulaImage(metadata) && cssWidth && naturalWidth && cssWidth > naturalWidth * 2) {
    renderWidth = naturalWidth;
  }

  let renderHeight = cssHeight;
  if (!renderHeight && cssWidth && naturalWidth && naturalHeight) {
    renderHeight = Math.max(1, Math.round(naturalHeight * cssWidth / naturalWidth));
  }
  if (!renderHeight && naturalHeight) {
    renderHeight = imageType === 'image' && !hasRecordedDisplaySize
      ? Math.max(1, Math.round(naturalHeight * 2 / 3))
      : naturalHeight;
  }

  return {
    cssWidth,
    cssHeight,
    naturalWidth,
    naturalHeight,
    imageType,
    hasRecordedDisplaySize,
    renderWidth,
    // Diagnostic/fallback value only. The browser stylesheet keeps height:auto.
    renderHeight,
  };
}

/**
 * Apply the same natural-size fallback after the browser has decoded images
 * whose JSON metadata did not contain enough pixel information.
 */
export function applyQuestionImageFallbackSizes(root) {
  if (!root?.querySelectorAll) return;
  for (const image of root.querySelectorAll('img')) {
    const apply = () => {
      if (image.dataset.qbRenderW || image.naturalWidth <= 0) return;
      const imageType = questionImageType(
        { type: image.dataset.imageType },
        [image.currentSrc, image.src],
      );
      image.dataset.imageType = imageType;
      const cssWidth = positiveNumber(image.dataset.cssW);
      const cssHeight = positiveNumber(image.dataset.cssH);
      const hasRecordedDisplaySize = cssWidth > 0 || cssHeight > 0;
      let width = cssWidth;
      if (!width && cssHeight && image.naturalHeight > 0) {
        width = Math.max(1, Math.round(image.naturalWidth * cssHeight / image.naturalHeight));
      }
      if (!width) {
        width = imageType === 'image' && !hasRecordedDisplaySize
          ? Math.max(1, Math.round(image.naturalWidth * 2 / 3))
          : image.naturalWidth;
      }
      image.dataset.qbRenderW = String(width);
      image.style.setProperty('--qb-image-width', `${width}px`);
    };
    if (image.complete) apply();
    else image.addEventListener('load', apply, { once: true });
  }
}

export function questionImageSizingAttributes(metadata, escapeAttribute = (value) => String(value ?? "")) {
  const size = questionImageDisplaySize(metadata);
  const attributes = [];
  if (size.cssWidth) attributes.push(`data-css-w="${escapeAttribute(size.cssWidth)}"`);
  if (size.cssHeight) attributes.push(`data-css-h="${escapeAttribute(size.cssHeight)}"`);
  if (size.naturalWidth) attributes.push(`data-natural-w="${escapeAttribute(size.naturalWidth)}"`);
  if (size.naturalHeight) attributes.push(`data-natural-h="${escapeAttribute(size.naturalHeight)}"`);
  if (size.renderWidth) attributes.push(`data-qb-render-w="${escapeAttribute(size.renderWidth)}"`);
  if (size.renderHeight) attributes.push(`data-qb-render-h="${escapeAttribute(size.renderHeight)}"`);
  if (size.renderWidth) attributes.push(`style="--qb-image-width:${escapeAttribute(size.renderWidth)}px;--qb-image-height:${escapeAttribute(size.renderHeight || 0)}px;"`);
  return attributes.join(" ");
}

export function mergeQuestionImageSizingIntoTag(tag, metadata, escapeAttribute = (value) => String(value ?? "")) {
  if (!metadata || !/<img\b/i.test(tag)) return tag;
  const size = questionImageDisplaySize(metadata);
  if (!size.renderWidth) return tag;

  let result = String(tag)
    .replace(/\sdata-(?:css|natural)-(?:w|h)\s*=\s*(["']).*?\1/gi, "")
    .replace(/\sdata-qb-render-(?:w|h)\s*=\s*(["']).*?\1/gi, "");
  const styleProperties = `--qb-image-width:${escapeAttribute(size.renderWidth)}px;--qb-image-height:${escapeAttribute(size.renderHeight || 0)}px;`;
  if (/\sstyle\s*=/i.test(result)) {
    result = result.replace(/(\sstyle\s*=\s*)(["'])(.*?)\2/i, (_all, prefix, quote, style) => `${prefix}${quote}${style};${styleProperties}${quote}`);
  } else {
    result = result.replace(/<img\b/i, `<img style="${styleProperties}"`);
  }
  const dataAttributes = questionImageSizingAttributes(metadata, escapeAttribute).replace(/\sstyle="[^"]*"/i, "");
  return result.replace(/<img\b/i, `<img ${dataAttributes}`);
}
