// src/utils/latexPairs.ts

/**
 * 不再强制把 $$...$$ 变为行内。
 * 严格模式下：显示型/行内由原始数据决定，这里不做任何改写。
 */
export function forceInlineMath(input: string): string {
  return String(input ?? '');
}

/**
 * 严格美元分隔符“识别器”（仅用于校准分段，不做任何改写）：
 * - 只识别成对的 $...$ 与 $$...$$；
 * - 转义 \$ 不作为分隔符；
 * - 未闭合/错配的 $/$$ 原样保留；
 * - 返回与输入完全相同的字符串（零改动）。
 */
export function fixDollarPairsStrict(input: string): string {
  if (!input) return '';

  const s = String(input);
  const n = s.length;
  let i = 0;

  while (i < n) {
    const ch = s[i];

    // 跳过转义
    if (ch === '\\' && i + 1 < n) {
      i += 2;
      continue;
    }

    if (ch === '$') {
      // $$...$$
      if (i + 1 < n && s[i + 1] === '$') {
        let j = i + 2;
        for (; j < n; j++) {
          if (s[j] === '\\' && j + 1 < n) { j++; continue; }
          if (s[j] === '$' && j + 1 < n && s[j + 1] === '$') { j++; break; }
        }
        i = (j < n ? j + 1 : i + 2);
        continue;
      } else {
        // $...$
        let j = i + 1;
        for (; j < n; j++) {
          if (s[j] === '\\' && j + 1 < n) { j++; continue; }
          if (s[j] === '$' && !(j + 1 < n && s[j + 1] === '$')) { break; }
        }
        i = (j < n ? j + 1 : i + 1);
        continue;
      }
    }

    i++;
  }

  return s;
}

/**
 * 只在“数学段($...$ / $$...$$ / \(..\) / \[..])内部”处理反斜杠：
 *  1) 连续 ≥3 个反斜杠 + 命令起始（字母或 ,）→ “\\ + 空格 + \命令”
 *     例：\\\\\frac → \\ \frac，\\\\\\le → \\ \le，\\\\\, → \\ \,
 *     （纯换行：后面不是 [A-Za-z,] 的不处理）
 *  2) 误双写命令还原：\\frac → \frac，\\le → \le，\\neg → \neg，\\, → \,
 *     （真正换行的 \\ 保留）
 *
 * 依赖上游严格分段逻辑（如 fixDollarPairsStrict），仅命中已配对数学块。
 */
export function dedupeTeXSlashesOnlyInMath(input: string): string {
  if (!input) return '';
  const mathRE =
    /(\$\$[\s\S]*?\$\$|\\\[[\s\S]*?\\\]|\\\([\s\S]*?\\\)|\$(?!\$)[\s\S]*?\$(?!\$))/g;

  return String(input).replace(mathRE, (block) => {
    // ① 连续 ≥3 反斜杠 + [A-Za-z,] ：拆成 “\\ + 空格 + \命令”
    block = block.replace(/\\{3,}([A-Za-z,])/g, (_m, c: string) => '\\\\ \\' + c);

    // ② 误双写命令：\\X -> \X  （仅当 X ∈ [A-Za-z,]）
    block = block.replace(/\\{2}([A-Za-z,])/g, '\\$1');

    return block;
  });
}
