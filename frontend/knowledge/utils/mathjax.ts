// src/utils/mathjax.ts

/**
 * 在指定容器内触发 MathJax 渲染（优先 v3，兼容 v2）
 * 不传 el 时，等价于全局重排。
 */
export async function renderMathJaxIn(el?: Element | null) {
  const w = window as any
  try {
    // MathJax v3
    if (w.MathJax?.typesetPromise) {
      return await w.MathJax.typesetPromise(el ? [el] : undefined)
    }
    // MathJax v2
    if (w.MathJax?.Hub?.Queue) {
      if (el) {
        w.MathJax.Hub.Queue(['Typeset', w.MathJax.Hub, el])
      } else {
        w.MathJax.Hub.Queue(['Typeset', w.MathJax.Hub])
      }
    }
  } catch {
    // no-op
  }
}

/** 兼容旧用法：全局重排 */
export function renderMathJax() {
  return renderMathJaxIn()
}
