export async function renderMathJaxIn(element) {
  try {
    if (window.MathJax?.typesetPromise) {
      if (window.MathJax.typesetClear && element) window.MathJax.typesetClear([element]);
      return await window.MathJax.typesetPromise(element ? [element] : undefined);
    }
    if (window.MathJax?.Hub?.Queue) {
      window.MathJax.Hub.Queue(["Typeset", window.MathJax.Hub, element].filter(Boolean));
    }
  } catch {
    // Keep the normalized source visible when MathJax cannot typeset one record.
  }
}
