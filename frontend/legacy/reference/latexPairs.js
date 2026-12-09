export function normalizeLineEndings(input) {
  // JSON.parse already turns JSON newline escapes into real control characters.
  // Never replace the literal text "\\r"/"\\n": those prefixes belong to valid
  // TeX commands such as \\right, \\rho, \\neq and \\nu.
  return String(input ?? "").replace(/\r\n?/g, "\n").replace(/^[\s\u00a0]+/, "");
}

export function fixDollarPairsStrict(input) {
  if (!input) return "";
  const source = String(input);
  let index = 0;
  while (index < source.length) {
    const character = source[index];
    if (character === "\\" && index + 1 < source.length) {
      index += 2;
      continue;
    }
    if (character === "$") {
      if (source[index + 1] === "$") {
        let cursor = index + 2;
        for (; cursor < source.length; cursor += 1) {
          if (source[cursor] === "\\" && cursor + 1 < source.length) { cursor += 1; continue; }
          if (source[cursor] === "$" && source[cursor + 1] === "$") { cursor += 1; break; }
        }
        index = cursor < source.length ? cursor + 1 : index + 2;
        continue;
      }
      let cursor = index + 1;
      for (; cursor < source.length; cursor += 1) {
        if (source[cursor] === "\\" && cursor + 1 < source.length) { cursor += 1; continue; }
        if (source[cursor] === "$" && source[cursor + 1] !== "$") break;
      }
      index = cursor < source.length ? cursor + 1 : index + 1;
      continue;
    }
    index += 1;
  }
  return source;
}

export function dedupeTeXSlashesOnlyInMath(input) {
  if (!input) return "";
  const mathPattern = /(\$\$[\s\S]*?\$\$|\\\[[\s\S]*?\\\]|\\\([\s\S]*?\\\)|\$(?!\$)[\s\S]*?\$(?!\$))/g;
  return String(input).replace(mathPattern, (block) => block
    .replace(/\\{3,}([A-Za-z,])/g, (_match, command) => `\\\\ \\${command}`)
    .replace(/\\{2}([A-Za-z,])/g, "\\$1"));
}
