import {
  canonicalImagePlaceholder,
  findQuestionImageMetadata,
  mergeQuestionImageSizingIntoTag,
  questionImageSizingAttributes,
} from "@question-block-shared/image-policy.js";

export function createQuestionBlockRenderer({
  getApiBase = () => "/api",
  getToken = () => "",
} = {}) {
  const esc = (value) => String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
  const safeArray = (value) => Array.isArray(value) ? value : [];

  function optionHtml(option) {
    if (typeof option === "string") return stripTdOnly(option);
    return stripTdOnly(option?.html || option?.content_html || option?.text || option?.content || option?.value || "");
  }

  function stripTdOnly(value) {
    return String(value ?? "").trim().replace(/^<td[^>]*>/i, "").replace(/<\/td>$/i, "");
  }

  function normalizeQuestionHtml(value, question = {}) {
    let out = htmlUnescapeOnce(String(value || ""));
    out = out.replace(/\\r\\n|\\n|\\r/g, "\n").replace(/^[\s\u00a0]+/, "");
    out = removeCollectedPageChrome(out);
    out = replaceQuestionPlaceholders(out, question);
    out = normalizeQuestionImgSrcs(out, question);
    out = dedupeTeXSlashesOnlyInMath(out);
    out = escapeAnglesInMathDollarRuns(out);
    out = protectTableAfterInlineMath(out);
    return out;
  }

  function htmlUnescapeOnce(value) {
    if (typeof document === "undefined") return String(value ?? "");
    const doc = document.implementation.createHTMLDocument("");
    const ta = doc.createElement("textarea");
    ta.innerHTML = String(value ?? "");
    return ta.value;
  }

  function replaceQuestionPlaceholders(value, question = {}) {
    const map = {
      ...(question.images_map_full || question.imagesMapFull || {}),
      ...(question.images_map || question.imagesMap || {}),
    };
    if (!map || !Object.keys(map).length) return value;
    return value.replace(/\[\[[^\]]+\]\]/g, (placeholder) => {
      const canonical = canonicalImagePlaceholder(placeholder);
      const rel = map[placeholder] ?? map[canonical];
      if (!rel) return placeholder;
      const rawSrc = normalizeAssetUrl(rel, question.assets_base || question.assetsBase || "", question.paper_id || question.paperId || "");
      const typeAttr = questionAssetImageType(rel, rawSrc);
      const src = versionFormulaSrc(rawSrc, typeAttr === "formula");
      const recordedSize = questionRecordedImageSize(question, canonical, rel, typeAttr);
      const loadingAttrs = typeAttr === "formula"
        ? ' loading="eager" decoding="async" fetchpriority="high"'
        : ' loading="lazy" decoding="async" fetchpriority="low"';
      return `<img${typeAttr ? ` data-image-type="${typeAttr}"` : ""} data-image-placeholder="${esc(canonical)}"${recordedSize}${loadingAttrs} src="${esc(src)}" alt="">`;
    });
  }

  function questionRecordedImageSize(question, placeholder, rel, imageType) {
    const entry = findQuestionImageMetadata(question.images_index || question.imagesIndex, {
      placeholder,
      paths: [rel],
    });
    const attributes = questionImageSizingAttributes(entry, esc);
    return attributes ? ` ${attributes}` : "";
  }

  function questionAssetImageType(...values) {
    const joined = values.map((value) => String(value || "").replace(/\\/g, "/")).join(" ");
    if (/(?:^|\/)formula(?:\/|_)|formula_/i.test(joined)) return "formula";
    if (/(?:^|\/)answer_images(?:\/|$)|(?:^|\/)answer_inline_images(?:\/|$)|_ans_/i.test(joined)) return "answer";
    if (/(?:^|\/)(?:question_images|options_images)(?:\/|$)|(?:^|\/)page_images\/image(?:\/|$)/i.test(joined)) return "question";
    return "";
  }

  function normalizeQuestionImgSrcs(value, question = {}) {
    if (!value || !/<img\b/i.test(value)) return value;
    const assetsBase = question.assets_base || question.assetsBase || "";
    const paperId = question.paper_id || question.paperId || "";
    return value.replace(/<img\b[^>]*>/gi, (tag) => {
      const readAttr = (source, name) => {
        const match = source.match(new RegExp(`\\s${name}\\s*=\\s*(["'])(.*?)\\1`, "i"));
        return match ? htmlUnescapeOnce(match[2]) : "";
      };
      const rawSrc = readAttr(tag, "src")
        || readAttr(tag, "data-src")
        || readAttr(tag, "data-original")
        || readAttr(tag, "data-lazy-src")
        || readAttr(tag, "data-actualsrc")
        || readAttr(tag, "data-original-src")
        || readAttr(tag, "data-origin-src")
        || readAttr(tag, "data-ks-lazyload")
        || readAttr(tag, "data-lazy");
      const normalizedSrc = rawSrc ? normalizeAssetUrl(rawSrc, assetsBase, paperId) : "";
      const imageType = readAttr(tag, "data-image-type") || questionAssetImageType(rawSrc, normalizedSrc);
      const nextSrcValue = versionFormulaSrc(normalizedSrc, imageType === "formula");
      let nextTag = tag
        .replace(/\ssrcset\s*=\s*(["'])(.*?)\1/gi, "")
        .replace(/\s(?:loading|decoding|fetchpriority)\s*=\s*(["'])(.*?)\1/gi, "");
      if (nextSrcValue) {
        if (/\ssrc\s*=/i.test(nextTag)) {
          nextTag = nextTag.replace(/(\s)src\s*=\s*(["'])(.*?)\2/i, (match, prefix, quote) => `${prefix}src=${quote}${esc(nextSrcValue)}${quote}`);
        } else {
          nextTag = nextTag.replace(/<img\b/i, `<img src="${esc(nextSrcValue)}"`);
        }
      }
      const loadingAttrs = imageType === "formula"
        ? 'loading="eager" decoding="async" fetchpriority="high"'
        : 'loading="lazy" decoding="async" fetchpriority="low"';
      nextTag = nextTag.replace(/<img\b/i, `<img ${loadingAttrs}`);
      if (!/\sdata-image-type\s*=/i.test(nextTag) && imageType) {
        nextTag = nextTag.replace(/<img\b/i, `<img data-image-type="${imageType}"`);
      }
      const metadata = findQuestionImageMetadata(question.images_index || question.imagesIndex, {
        paths: [rawSrc, normalizedSrc],
      });
      return mergeQuestionImageSizingIntoTag(nextTag, metadata, esc);
    });
  }

  function versionFormulaSrc(src, isFormula) {
    if (!isFormula || !src || String(src).startsWith("data:")) return src;
    try {
      const parsed = new URL(src, location.origin);
      parsed.searchParams.set("formula_asset_v", "2");
      return parsed.origin === location.origin ? `${parsed.pathname}${parsed.search}${parsed.hash}` : parsed.toString();
    } catch {
      return `${src}${String(src).includes("?") ? "&" : "?"}formula_asset_v=2`;
    }
  }

  function apiAssetUrl(path) {
    const value = String(path || "");
    const apiBase = String(getApiBase() || "/api").replace(/\/+$/, "");
    const token = String(getToken() || "");
    const withToken = (url) => {
      if (!token) return url;
      try {
        const parsed = new URL(url);
        parsed.searchParams.set("teacher_token", token);
        return parsed.toString();
      } catch {
        return `${url}${url.includes("?") ? "&" : "?"}teacher_token=${encodeURIComponent(token)}`;
      }
    };
    if (/^https?:\/\//i.test(apiBase)) {
      try {
        const parsed = new URL(apiBase);
        return withToken(`${parsed.origin}${value}`);
      } catch {
        return value;
      }
    }
    try {
      return withToken(new URL(value, location.origin).toString());
    } catch {
      return value;
    }
  }

  function normalizeAssetBase(base) {
    const value = String(base || "").replace(/\\/g, "/").trim();
    if (!value) return value;
    if (/^(?:https?:|data:)/i.test(value) || value.startsWith("file:///")) return value;
    if (value.startsWith("/api/")) return apiAssetUrl(value);
    if (value.startsWith("/")) {
      try {
        return new URL(value, location.origin).toString();
      } catch {
        return value;
      }
    }
    return value;
  }

  function normalizeAssetUrl(rel, assetsBase = "", paperId = "") {
    let value = String(rel || "").replace(/\\/g, "/").trim();
    if (!value || /^data:/i.test(value)) return value;
    if (/^\/api\/school\/question-bank\/nodes\//i.test(value)) return apiAssetUrl(value);
    if (/^https?:\/\/[^/]+\/api\/school\/question-bank\/nodes\//i.test(value)) return value;
    if (/^https?:/i.test(value)) {
      const assetRel = extractQuestionBankAssetPath(value);
      if (assetRel && paperId) return realPaperProxyUrl(paperId, assetRel);
      if (assetRel && assetsBase) value = assetRel;
      else return value;
    }
    if (/^file:/i.test(value)) {
      const assetRel = extractQuestionBankAssetPath(value);
      if (!assetRel || !assetsBase) return "";
      value = assetRel;
    }
    if (value.startsWith("/api/")) return apiAssetUrl(value);
    if (value.startsWith("/")) {
      try {
        return new URL(value, location.origin).toString();
      } catch {
        return value;
      }
    }
    let base = normalizeAssetBase(assetsBase);
    if (!base) return value;
    if (!base.endsWith("/")) base += "/";
    while (value.startsWith("../")) {
      base = base.replace(/\/[^/]+\/$/, "/");
      value = value.slice(3);
    }
    if (value.startsWith("./")) value = value.slice(2);
    if (/\/out\/$/i.test(base) && value.startsWith("assets/")) base = base.replace(/\/out\/$/i, "/");
    try {
      const next = new URL(value, base);
      const token = String(getToken() || "");
      if (token && next.pathname.startsWith("/api/")) next.searchParams.set("teacher_token", token);
      return next.toString();
    } catch {
      return base + value;
    }
  }

  function realPaperProxyUrl(paperId, assetRel) {
    const encodedPath = String(assetRel || "")
      .replace(/\\/g, "/")
      .split("/")
      .filter(Boolean)
      .map((part) => encodeURIComponent(part))
      .join("/");
    return apiAssetUrl(`/api/real-papers/${encodeURIComponent(String(paperId || ""))}/assets/${encodedPath}`);
  }

  function extractQuestionBankAssetPath(value) {
    const raw = htmlUnescapeOnce(String(value || ""))
      .replace(/^file:\/+\/?/i, "")
      .replace(/\\/g, "/")
      .split("?", 1)[0]
      .split("#", 1)[0];
    const match = raw.match(/(?:^|\/)((?:question_images|options_images|answer_images|answer_inline_images|explanation_images)\/[^"'<>\s?#]+|page_images\/(?:image|formula)\/[^"'<>\s?#]+)/i);
    return match ? match[1] : "";
  }

  function removeCollectedPageChrome(html) {
    if (!html || !/<[a-z][\s\S]*>/i.test(html)) return html;
    const doc = new DOMParser().parseFromString(`<div>${html}</div>`, "text/html");
    const root = doc.body.firstElementChild;
    if (!root) return html;
    root.querySelectorAll("script,style,link,meta,iframe,noscript,header,footer,nav,aside,form,button,input,select,textarea,.art-overview,.breadcrumb,.pagination,.pager,.toolbar,.sidebar,.advert,.ad").forEach((el) => el.remove());
    root.querySelectorAll("[class], [id]").forEach((el) => {
      const marker = `${el.className || ""} ${el.id || ""}`;
      if (/(?:^|\b)(?:header|footer|nav|crumb|bread|page|pager|pagination|sidebar|toolbar|advert|download|collect|share|login)(?:\b|$)/i.test(marker)) el.remove();
    });
    return root.innerHTML.trim();
  }

  function dedupeTeXSlashesOnlyInMath(input) {
    if (!input) return "";
    const mathRE = /(\$\$[\s\S]*?\$\$|\\\[[\s\S]*?\\\]|\\\([\s\S]*?\\\)|\$(?!\$)[\s\S]*?\$(?!\$))/g;
    return String(input).replace(mathRE, (block) => block
      .replace(/\\{3,}([A-Za-z,])/g, (_match, command) => `\\\\ \\${command}`)
      .replace(/\\{2}([A-Za-z,])/g, "\\$1"));
  }

  function escapeAnglesInMathDollarRuns(value) {
    if (!value) return value;
    const src = String(value);
    let out = "";
    let i = 0;
    let inInline = false;
    let inDisplay = false;
    const isEscaped = (index) => {
      let count = 0;
      for (let cursor = index - 1; cursor >= 0 && src[cursor] === "\\"; cursor -= 1) count += 1;
      return count % 2 === 1;
    };
    while (i < src.length) {
      const ch = src[i];
      if (ch === "\\" && i + 1 < src.length) { out += src[i] + src[i + 1]; i += 2; continue; }
      if (ch === "$" && !isEscaped(i)) {
        let j = i;
        while (j < src.length && src[j] === "$" && !isEscaped(j)) j += 1;
        let count = j - i;
        while (count > 0) {
          if (inDisplay) { if (count >= 2) { out += "$$"; count -= 2; inDisplay = false; } else { out += "$"; count -= 1; } }
          else if (inInline) { if (count >= 2) { out += "$$"; count -= 2; } else { out += "$"; count -= 1; inInline = false; } }
          else if (count >= 2) { out += "$$"; count -= 2; inDisplay = true; }
          else { out += "$"; count -= 1; inInline = true; }
        }
        i = j;
        continue;
      }
      if (inInline || inDisplay) {
        if (ch === "<") { out += "&lt;"; i += 1; continue; }
        if (ch === ">") { out += "&gt;"; i += 1; continue; }
      }
      out += ch;
      i += 1;
    }
    return out;
  }

  function protectTableAfterInlineMath(value) {
    return String(value || "").replace(/(\$(?:[^$\\]|\\.)*\$)(?=\s*<table\b)/gi, "$1\u200b");
  }

  function questionOptions(question = {}) {
    return safeArray(question.options_resolved || question.options || question.option_list || question.choices)
      .map((option) => normalizeQuestionHtml(optionHtml(option), question))
      .filter(Boolean);
  }

  function questionStem(question = {}) {
    return normalizeQuestionHtml(
      question.stem_html_tex
      || question.stem_resolved
      || question.stem_html
      || question.stem
      || question.content
      || question.question_content
      || "",
      question,
    );
  }

  function questionAnswerHtml(question = {}) {
    const answer = normalizeQuestionHtml(
      question.answer_html || question.answer || question.answer_text || "",
      question,
    );
    const analysis = normalizeQuestionHtml(
      question.analysis_html || question.analysis || question.explanation || "",
      question,
    );
    if (!answer && !analysis) return "";
    return [
      answer ? `<div class="qb-answer-value">${answer}</div>` : "",
      analysis ? `<div class="qb-analysis-value">${analysis}</div>` : "",
    ].join("");
  }

  function renderQuestionBody(question = {}, { compact = false } = {}) {
    const options = questionOptions(question);
    const longOptions = options.some((html) => html.replace(/<[^>]+>/g, "").replace(/\s+/g, "").length > 24);
    const imageOptions = options.some((html) => /<img\b/i.test(html));
    return `<div class="question-preview${compact ? " question-preview--compact" : ""}">
      <div class="question-stem mathjax">${questionStem(question) || "暂无题面数据"}</div>
      ${options.length ? `<div class="question-options ${longOptions ? "question-options--long" : ""} ${imageOptions ? "question-options--image" : ""}">
        ${options.map((html) => `<div class="question-option mathjax">${html}</div>`).join("")}
      </div>` : ""}
    </div>`;
  }

  function renderSubQuestions(question = {}) {
    const rows = safeArray(question.sub_questions || question.subQuestions);
    if (!rows.length) return "";
    const inheritedAssets = {
      assets_base: question.assets_base || question.assetsBase || "",
      images_map: question.images_map,
      images_map_full: question.images_map_full,
      images_index: question.images_index,
    };
    const seen = new Set();
    const visibleRows = rows
      .map((sub) => ({ ...inheritedAssets, ...sub }))
      .filter((sub) => {
        // 复合题会生成仅含 qid/qno/label 的定位占位项。它们供作答与错题记录使用，
        // 但没有独立题面，不能继承并重复渲染父题内容。
        const stem = questionStem(sub);
        const options = questionOptions(sub);
        if (!stem && !options.length) return false;
        const signature = `${stem.replace(/<[^>]+>/g, "").replace(/\s+/g, "")}|${options.join("|")}`;
        if (seen.has(signature)) return false;
        seen.add(signature);
        return true;
      });
    if (!visibleRows.length) return "";
    return `<div class="qb-sub-question-list">
      ${visibleRows.map((sub, index) => `<div class="qb-sub-question" data-qb-sub-question="${esc(sub?.qid || sub?.qno || index + 1)}">
        ${renderQuestionBody(sub, { compact: true })}
      </div>`).join("")}
    </div>`;
  }

  /**
   * 学生端与教师端统一题块结构：同一个题块容器、同一套题面/选项规范化、
   * 同一个答案区域以及完全一致的单题和全卷展开状态。
   */
  function renderQuestionBlockPreview(questions, { showAllAnswers = false } = {}) {
    return `<div class="question-bank-preview${showAllAnswers ? " is-all-expanded" : ""}" data-question-block-preview>
      ${safeArray(questions).map((question, index) => {
        const qid = String(question?.qid || question?.formal_qid || index + 1);
        const qno = question?.qno || question?.question_no || question?.no || question?.index || index + 1;
        const answerHtml = questionAnswerHtml(question);
        return `<article class="tk-quest-item${showAllAnswers ? " is-answer-open" : ""}" data-qb-question-card data-qb-qid="${esc(qid)}">
          <div class="qb-question-head">
            <span class="qb-question-no">${esc(qno)}.</span>
            ${answerHtml ? `<button type="button" class="qb-answer-toggle" data-qb-answer-toggle>${showAllAnswers ? "收起答案" : "展开答案"}</button>` : ""}
          </div>
          ${renderQuestionBody(question)}
          ${renderSubQuestions(question)}
          ${answerHtml ? `<div class="item answer">${answerHtml}</div>` : ""}
        </article>`;
      }).join("")}
    </div>`;
  }

  function bindQuestionBlockInteractions(root, { showAllAnswers = false } = {}) {
    if (!root) return;
    root.querySelectorAll("[data-qb-answer-toggle]").forEach((button) => {
      button.addEventListener("click", (event) => {
        event.preventDefault();
        event.stopPropagation();
        if (showAllAnswers) return;
        const block = button.closest(".tk-quest-item");
        if (!block) return;
        block.classList.toggle("is-answer-open");
        button.textContent = block.classList.contains("is-answer-open") ? "收起答案" : "展开答案";
      });
    });
    root.querySelectorAll(".tk-quest-item").forEach((block) => {
      block.addEventListener("click", (event) => {
        if (showAllAnswers || event.target.closest("button, a, input, select, textarea")) return;
        if (!block.querySelector(".item.answer, .item.analysis, .exam-answer, .exam-analysis")) return;
        block.classList.toggle("is-answer-open");
        const button = block.querySelector("[data-qb-answer-toggle]");
        if (button) button.textContent = block.classList.contains("is-answer-open") ? "收起答案" : "展开答案";
      });
    });
  }

  return {
    optionHtml,
    normalizeQuestionHtml,
    normalizeAssetUrl,
    renderQuestionBlockPreview,
    bindQuestionBlockInteractions,
  };
}
