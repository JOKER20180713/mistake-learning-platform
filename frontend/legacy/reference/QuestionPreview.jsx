import React, { useEffect, useMemo, useRef } from "react";
import { dedupeTeXSlashesOnlyInMath, fixDollarPairsStrict, normalizeLineEndings } from "./latexPairs";
import { renderMathJaxIn } from "./mathjax";
import {
  canonicalImagePlaceholder,
  findQuestionImageMetadata,
  mergeQuestionImageSizingIntoTag,
  questionImageSizingAttributes,
} from "@question-block-shared/image-policy.js";

const LINE_BREAK_TOKEN = "\uE000QB_LINE_BREAK\uE001";

function protectLineBreakMarkup(value) {
  return String(value ?? "")
    .replace(/&lt;\s*\/?\s*br\b[\s\S]*?&gt;/gi, LINE_BREAK_TOKEN)
    .replace(/<\s*\/?\s*br\b[^>]*>/gi, LINE_BREAK_TOKEN);
}

function restoreLineBreakMarkup(value) {
  return String(value ?? "").replaceAll(LINE_BREAK_TOKEN, "<br/>");
}

function htmlUnescapeOnce(value) {
  const textarea = document.createElement("textarea");
  textarea.innerHTML = String(value ?? "");
  return textarea.value;
}

function removeCollectedPageChrome(html) {
  if (!html || !/<[a-z][\s\S]*>/i.test(html)) return html;
  const root = new DOMParser().parseFromString(`<div>${html}</div>`, "text/html").body.firstElementChild;
  if (!root) return html;
  root.querySelectorAll([
    "script", "style", "link", "meta", "iframe", "noscript", "header", "footer", "nav", "aside", "form", "button", "input", "select", "textarea",
    ".art-overview", ".breadcrumb", ".pagination", ".pager", ".toolbar", ".sidebar", ".advert", ".ad",
  ].join(",")).forEach((element) => element.remove());
  root.querySelectorAll("[class], [id]").forEach((element) => {
    const marker = `${element.className || ""} ${element.id || ""}`;
    if (/(?:^|\b)(?:header|footer|nav|crumb|bread|page|pager|pagination|sidebar|toolbar|advert|download|collect|share|login)(?:\b|$)/i.test(marker)) element.remove();
  });
  return root.innerHTML.trim();
}

function escapeAnglesInMathDollarRuns(value) {
  if (!value) return value;
  const source = String(value);
  let output = "";
  let index = 0;
  let inInline = false;
  let inDisplay = false;
  const isEscaped = (position) => {
    let cursor = position - 1;
    let count = 0;
    while (cursor >= 0 && source[cursor] === "\\") { count += 1; cursor -= 1; }
    return count % 2 === 1;
  };
  while (index < source.length) {
    const character = source[index];
    if (character === "\\" && index + 1 < source.length) {
      output += source[index] + source[index + 1];
      index += 2;
      continue;
    }
    if (character === "$" && !isEscaped(index)) {
      let cursor = index;
      while (cursor < source.length && source[cursor] === "$" && !isEscaped(cursor)) cursor += 1;
      let count = cursor - index;
      while (count > 0) {
        if (inDisplay) {
          if (count >= 2) { output += "$$"; count -= 2; inDisplay = false; } else { output += "$"; count -= 1; }
        } else if (inInline) {
          if (count >= 2) { output += "$$"; count -= 2; } else { output += "$"; count -= 1; inInline = false; }
        } else if (count >= 2) {
          output += "$$"; count -= 2; inDisplay = true;
        } else {
          output += "$"; count -= 1; inInline = true;
        }
      }
      index = cursor;
      continue;
    }
    if (inInline || inDisplay) {
      if (character === "<") { output += "&lt;"; index += 1; continue; }
      if (character === ">") { output += "&gt;"; index += 1; continue; }
    }
    output += character;
    index += 1;
  }
  return output;
}

function protectTableAfterInlineMath(html) {
  return html.replace(/(\$(?:[^$\\]|\\.)*\$)(?=\s*<table\b)/gi, "$1\u200b");
}

function placeholderLookupKeys(value) {
  const original = String(value ?? "").trim();
  const canonical = canonicalImagePlaceholder(original);
  const keys = new Set([original, canonical]);
  for (const key of [...keys]) {
    const match = key.match(/^\[\[\s*([^\]]+?)\s*\]\]$/);
    if (match) keys.add(match[1]);
  }
  return [...keys].filter(Boolean);
}

function escapeAttribute(value) {
  return String(value ?? "").replace(/&/g, "&amp;").replace(/"/g, "&quot;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

function buildPipeline({ imagesMap, imagesMapFull, imagesIndex, assetsBase, paperId, assetOrigin, eagerImages }) {
  const effectiveImagesMap = { ...(imagesMapFull || {}), ...(imagesMap || {}) };
  const imageIndexByPlaceholder = new Map();
  for (const item of imagesIndex || []) {
    const placeholder = String(item?.placeholder || "").trim();
    if (placeholder) {
      placeholderLookupKeys(placeholder).forEach((key) => imageIndexByPlaceholder.set(key, item));
    }
  }

  function proxyQuestionAsset(source) {
    if (/^https?:/i.test(source) && paperId) {
      try {
        const pathname = decodeURIComponent(new URL(source).pathname).replace(/\\/g, "/");
        const match = pathname.match(/\/(question_images|options_images)\/(.+)$/i);
        if (match) {
          const resourcePath = `${match[1]}/${match[2]}`.split("/").map((part) => encodeURIComponent(part)).join("/");
          const proxyPath = `/api/real-papers/${encodeURIComponent(paperId)}/assets/${resourcePath}`;
          return assetOrigin ? new URL(proxyPath, assetOrigin).toString() : proxyPath;
        }
      } catch {
        return source;
      }
    }
    return source;
  }

  function normalizeImgSrc(relative) {
    let source = String(relative || "").replace(/\\/g, "/");
    if (!source) return source;
    if (/^(?:https?:|data:)/i.test(source) || source.startsWith("/") || source.startsWith("file:///")) {
      const normalized = proxyQuestionAsset(source);
      return assetOrigin && normalized.startsWith("/") ? new URL(normalized, assetOrigin).toString() : normalized;
    }
    let base = String(assetsBase || "").replace(/\\/g, "/").trim();
    if (!base) return source;
    if (!base.endsWith("/")) base += "/";
    while (source.startsWith("../")) { base = base.replace(/\/[^/]+\/$/, "/"); source = source.slice(3); }
    if (source.startsWith("./")) source = source.slice(2);
    if (/\/out\/$/i.test(base) && source.startsWith("assets/")) base = base.replace(/\/out\/$/i, "/");
    try { return proxyQuestionAsset(new URL(source, base).toString()); } catch { return base + source; }
  }

  function buildImageAttributes(placeholder) {
    const metadata = findQuestionImageMetadata(imagesIndex, { placeholder });
    const attributes = [`data-image-placeholder="${escapeAttribute(placeholder)}"`];
    if (metadata?.type) attributes.push(`data-image-type="${escapeAttribute(metadata.type)}"`);
    if (metadata?.part) attributes.push(`data-image-part="${escapeAttribute(metadata.part)}"`);
    const sizing = questionImageSizingAttributes(metadata, escapeAttribute);
    if (sizing) attributes.push(sizing);
    return attributes.join(" ");
  }

  function isFormulaAsset(placeholder = "", relative = "", source = "") {
    const metadata = placeholder ? imageIndexByPlaceholder.get(placeholder) : undefined;
    const text = [metadata?.type, metadata?.part, metadata?.path, metadata?.src, relative, source].filter(Boolean).join(" ");
    return /(?:^|[\\/_-])formula(?:[\\/_-]|$)|_formula_/.test(text.toLowerCase());
  }

  const imageLoadingAttributes = (formula) => formula || eagerImages
    ? 'loading="eager" decoding="async" fetchpriority="high"'
    : 'loading="lazy" decoding="async" fetchpriority="low"';
  const versionFormulaSrc = (source, formula) => (!formula || !source || source.startsWith("data:") || /[?&]formula_asset_v=/.test(source)) ? source : `${source}${source.includes("?") ? "&" : "?"}formula_asset_v=2`;
  const stripImgLoadAttributes = (attributes) => String(attributes || "")
    .replace(/\sloading\s*=\s*(["']).*?\1/gi, "")
    .replace(/\sdecoding\s*=\s*(["']).*?\1/gi, "")
    .replace(/\sfetchpriority\s*=\s*(["']).*?\1/gi, "");

  function replaceImages(html) {
    if (!html || !Object.keys(effectiveImagesMap).length) return html;
    return html.replace(/\[\[[^\]]+\]\]/g, (placeholder) => {
      const canonicalPlaceholder = canonicalImagePlaceholder(placeholder);
      const relative = placeholderLookupKeys(placeholder)
        .map((key) => effectiveImagesMap[key])
        .find((value) => value !== undefined && value !== null && value !== "");
      if (!relative) return placeholder;
      const normalized = normalizeImgSrc(String(relative || ""));
      const formula = isFormulaAsset(canonicalPlaceholder, String(relative || ""), normalized);
      const source = versionFormulaSrc(normalized, formula);
      return `<img src="${escapeAttribute(source)}" alt="" ${buildImageAttributes(canonicalPlaceholder)} ${imageLoadingAttributes(formula)}>`;
    });
  }

  function normalizeExistingImgSrcs(html) {
    if (!html || !/<img\b/i.test(html)) return html;
    return html.replace(/<img\b([^>]*?)\bsrc\s*=\s*(["'])(.*?)\2([^>]*)>/gi, (_match, before, quote, source, after) => {
      const rawSource = htmlUnescapeOnce(String(source || "")).trim();
      const normalized = normalizeImgSrc(rawSource);
      const formula = isFormulaAsset("", rawSource, normalized);
      const metadata = findQuestionImageMetadata(imagesIndex, { paths: [rawSource, normalized] });
      const tag = `<img${stripImgLoadAttributes(before)}src=${quote}${escapeAttribute(versionFormulaSrc(normalized, formula))}${quote}${stripImgLoadAttributes(after)} ${imageLoadingAttributes(formula)}>`;
      return mergeQuestionImageSizingIntoTag(tag, metadata, escapeAttribute);
    });
  }

  return (html) => {
    let source = htmlUnescapeOnce(html);
    source = protectLineBreakMarkup(source);
    source = normalizeLineEndings(source);
    source = removeCollectedPageChrome(source);
    source = normalizeLineEndings(source);
    source = replaceImages(source);
    source = normalizeExistingImgSrcs(source);
    source = fixDollarPairsStrict(source);
    source = dedupeTeXSlashesOnlyInMath(source);
    source = escapeAnglesInMathDollarRuns(source);
    source = protectTableAfterInlineMath(source);
    return restoreLineBreakMarkup(source);
  };
}

function stripTdOnly(value) {
  return String(value ?? "").trim().replace(/^<td[^>]*>/i, "").replace(/<\/td>$/i, "");
}

function stripRepeatedOptionLabel(value, label) {
  const html = stripTdOnly(value);
  if (!label) return html;
  const escaped = String(label).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  return html.replace(new RegExp(`^\\s*${escaped}\\s*[.．、:：]\\s*`, "i"), "");
}

export default function QuestionPreview({ stem = "", options = [], optionLabels = [], compact = false, imagesIndex = [], imagesMapFull = {}, imagesMap = {}, assetsBase = "", paperId = "", assetOrigin = "", eagerImages = false }) {
  const rootRef = useRef(null);
  const pipeline = useMemo(() => buildPipeline({ imagesMap, imagesMapFull, imagesIndex, assetsBase, paperId, assetOrigin, eagerImages }), [imagesMap, imagesMapFull, imagesIndex, assetsBase, paperId, assetOrigin, eagerImages]);
  const safeStem = useMemo(() => pipeline(String(stem ?? "")), [pipeline, stem]);
  const normalizedOptions = useMemo(() => (Array.isArray(options) ? options : []).map((html, index) => pipeline(stripRepeatedOptionLabel(html, optionLabels[index])).replace(/<img\b/gi, "<wbr><img")), [options, optionLabels, pipeline]);
  const hasImageOptions = normalizedOptions.some((html) => /<img\b/i.test(html) || /\[\[[^\]]*image[^\]]*\]\]/i.test(html));
  const hasLongOptions = normalizedOptions.some((html) => html.replace(/<[^>]+>/g, "").replace(/\s+/g, "").length > 24);

  useEffect(() => { renderMathJaxIn(rootRef.current); }, [safeStem, normalizedOptions]);

  return <div className={`reference-question-preview${compact ? " reference-question-preview--compact" : ""}`} ref={rootRef}>
    <div className="mathjax reference-question-stem" dangerouslySetInnerHTML={{ __html: safeStem }} />
    {normalizedOptions.length ? <div className={`reference-question-options${hasImageOptions ? " reference-question-options--image" : ""}${hasLongOptions ? " reference-question-options--long" : ""}`}>
      {normalizedOptions.map((html, index) => optionLabels[index]
        ? <div key={index} className="reference-question-option reference-question-option--labeled">
          <span className="reference-question-option-label">{optionLabels[index]}.</span>
          <div className="reference-question-option-content mathjax" dangerouslySetInnerHTML={{ __html: html }} />
        </div>
        : <div key={index} className="reference-question-option mathjax" dangerouslySetInnerHTML={{ __html: html }} />)}
    </div> : null}
  </div>;
}
