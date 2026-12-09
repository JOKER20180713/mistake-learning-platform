// src/utils/reviewRender.ts
/* 题面渲染清洗工具：移植自 review_ui.py 的前端逻辑 */

export type OptItem = { label?: string; html_tex?: string; html?: string; html_src?: string };
export type ReviewRecord = {
  stem_html_tex?: string;
  stem_html?: string;
  options?: OptItem[];
  latex_map?: Record<string, string>; // 可选：如果后端先替过，可不传
  images_map?: Record<string, string>; // 非公式占位图 { [[ph]]: 'assets/xxx.png' }
};

function tokenVariants(t: string) {
  const s = String(t || "").trim();
  const m2 = s.match(/^\[\[(.*)\]\]$/);
  const m1 = s.match(/^\[(.*)\]$/);
  const core = m2 ? m2[1] : m1 ? m1[1] : s;
  const one = m2 ? `[${core}]` : m1 ? s : `[${s}]`;
  return [s, one, `[[${core}]]`, core];
}

export function htmlUnescapeOnce(s?: string) {
  const ta = document.createElement("textarea");
  ta.innerHTML = String(s ?? "");
  return ta.value;
}

// 仅对“数学环境内”的 < > 做转义，避免误伤 <table>
export function escapeAnglesInMath(s?: string) {
  if (!s) return s;
  const re = /(\$\$[\s\S]*?\$\$|\\\[[\s\S]*?\\\]|\\\([\s\S]*?\\\)|\$(?!\$)[\s\S]*?\$(?!\$))/g;
  return String(s).replace(re, (block) => block.replace(/</g, "&lt;").replace(/>/g, "&gt;"));
}

// 把 $$..$$ 强制为行内 $..$
export function forceInlineMath(s?: string) {
  if (!s) return s;
  return String(s).replace(/\$\$([\s\S]*?)\$\$/g, (_m, inner) => `$${inner}$`);
}

// 去掉选项正文开头的 “A. / A、 / （A） …”
export function stripLeadingOptionLabel(html: string, label: string) {
  const lab = String(label || "").trim();
  if (!lab) return html;
  const esc = lab.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const s = String(html || "");
  const m = s.match(/^\s*((?:<[^>]+>\s*)*)/);
  const leadingTags = m ? m[1] : "";
  const restStart = m ? m[0].length : 0;
  let rest = s.slice(restStart);
  rest = rest.replace(/[\u200b-\u200d\ufeff]/g, "");
  const WS = "(?:\\s|&nbsp;)*";
  const punct = "[\\.．、:：\\)]|）";
  const core =
    "(?:[（(]" + WS + ")?" + esc + WS + "(?:" + punct + ")?" + WS + "(?:" + esc + WS + "(?:" + punct + ")?" + WS + ")?";
  const re = new RegExp("^" + WS + core, "i");
  rest = rest.replace(re, "");
  return leadingTags + rest;
}

// 将占位 ph → latex 做文本层替换（用于 *_html_tex 生成）
export function applyLatexToText(html: string, lmap: Record<string, string>) {
  if (!html) return html;
  let out = String(html);
  const ent = Object.entries(lmap || {});
  ent.sort((a, b) => String(a[0]).length - String(b[0]).length).reverse();
  for (const [ph, latex] of ent) {
    if (!ph || latex == null) continue;
    for (const v of tokenVariants(ph)) out = out.split(v).join(String(latex));
  }
  return out;
}

// 统一相对路径 → 兄弟目录 ../assets/...
export function resolveAssetSrc(src?: string) {
  if (!src) return src;
  let s = String(src).replace(/\\/g, "/");
  if (/^(file:|https?:|[A-Za-z]:[\\/]|\/\/)/i.test(s)) return s;
  if (s.startsWith("../assets/")) return s;
  if (s.startsWith("./assets/")) return s.replace(/^\.\//, "../");
  if (s.startsWith("assets/")) return "../" + s;
  return s;
}

// 将“非公式占位图”插入 HTML，并修正路径
export function applyNonFormulaImages(html: string, rec: ReviewRecord) {
  if (!html) return html;
  let out = String(html);
  const imgMap = rec.images_map || {};
  // 这里不判断 latex_map，非公式占位默认生成 <img>
  for (const [ph, raw] of Object.entries(imgMap)) {
    const src = resolveAssetSrc(String(raw || ""));
    for (const v of tokenVariants(ph)) {
      out = out.split(v).join(
        `<img src="${src}" style="max-width:100%;height:auto;vertical-align:middle" loading="lazy">`
      );
    }
  }
  return out;
}

// 行内数学后紧跟 <table> 的边界修复（插入零宽空格）
function protectTableAfterInlineMath(h: string) {
  return h.replace(/(\$(?:[^$\\]|\\.)*\$)(?=\s*<table\b)/gi, "$1\u200b");
}

export function buildRenderedHtml(rec: ReviewRecord) {
  // 题干
  let stem = htmlUnescapeOnce(rec.stem_html_tex || rec.stem_html || "");
  stem = applyNonFormulaImages(stem, rec);
  stem = escapeAnglesInMath(stem);
  stem = forceInlineMath(stem);
  stem = protectTableAfterInlineMath(stem);

  // 选项
  let opts = "";
  if (Array.isArray(rec.options) && rec.options.length) {
    opts = '<ol class="olist">';
    rec.options.forEach((o) => {
      const lab = (o.label || "").trim();
      let body = htmlUnescapeOnce(o.html_tex || o.html || o.html_src || "");
      body = applyNonFormulaImages(body, rec);
      body = escapeAnglesInMath(body);
      body = forceInlineMath(body);
      body = stripLeadingOptionLabel(body, lab);
      body = protectTableAfterInlineMath(body);
      const pre = lab ? lab + "．" : "";
      opts += `<li>${pre}${body}</li>`;
    });
    opts += "</ol>";
  }
  return stem + opts;
}
