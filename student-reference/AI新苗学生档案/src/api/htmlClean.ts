// src/utils/htmlClean.ts

/** 仅解一次实体（&lt;table&gt; → <table>），避免原 JSON 已被转义时表格当成文本 */
export function htmlUnescapeOnce(s: string): string {
  const ta = document.createElement('textarea');
  ta.innerHTML = String(s ?? '');
  return ta.value;
}

/** 仅在数学环境内转义 < >，避免破坏外侧 HTML（表格等） */
export function escapeAnglesInMath(s: string): string {
  if (!s) return s;
  const re = /(\$\$[\s\S]*?\$\$|\\\[[\s\S]*?\\\]|\\\([\s\S]*?\\\)|\$(?!\$)[\s\S]*?\$(?!\$))/g;
  return String(s).replace(re, block =>
    block.replace(/</g, '&lt;').replace(/>/g, '&gt;')
  );
}

/** 仅在数学环境外处理换行：两个以上换行→段落，单个换行→<br> */
export function nl2brOutsideMath(s: string): string {
  if (!s) return s;
  const re = /(\$\$[\s\S]*?\$\$|\\\[[\s\S]*?\\\]|\\\([\s\S]*?\\\)|\$(?!\$)[\s\S]*?\$(?!\$))/g;
  let i = 0, out = '', m: RegExpExecArray | null;
  while ((m = re.exec(s))) {
    let outside = s.slice(i, m.index);
    outside = outside
      .replace(/\r\n/g, '\n')
      .replace(/\n{2,}/g, '</p><p>')
      .replace(/\n/g, '<br>');
    out += outside + m[0];
    i = m.lastIndex;
  }
  let tail = s.slice(i)
    .replace(/\r\n/g, '\n')
    .replace(/\n{2,}/g, '</p><p>')
    .replace(/\n/g, '<br>');
  out += tail;

  if (!/^<p>/.test(out)) out = '<p>' + out;
  if (!/<\/p>$/.test(out)) out = out + '</p>';
  return out;
}

/** 若行内数学后面紧跟 <table>，插入零宽空格，避免被 MathJax 误吞 */
export function protectTableAfterInlineMath(html: string): string {
  return String(html).replace(/(\$(?:[^$\\]|\\.)*\$)(?=\s*<table\b)/gi, '$1\u200b');
}
