import { renderQuestionPreviewContent } from './question-preview-renderer.js'

// Keep browser export and the server-side ZIP adapter on the exact same
// MathJax release. An unpinned CDN URL can change student output while the
// server continues using the locally installed 3.2.1 bundle.
const DEFAULT_MATHJAX_URL = 'https://cdn.jsdelivr.net/npm/mathjax@3.2.1/es5/tex-chtml.js'
export const PRACTICE_BOOK_RENDERER_ID = 'student-practice-book-pdf-v1'

function escapeAttribute(value) {
  return String(value ?? '').replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
}
function escapeText(value) { return escapeAttribute(value).replace(/'/g, '&#39;') }

export function cleanPracticeBookStem(value) {
  return String(value ?? '')
    .replace(/^\s*第\s*\d+\s*题\s*[\.．、:：]?\s*/u, '')
    .replace(/^\s*[（(]\s*\d+\s*[)）]\s*[\.．、:：]?\s*/u, '')
    .replace(/^\s*\d+\s*[\.．、]\s*/u, '')
    .trim()
}

function normalizeAssetUrl(value, assetsBase = '', assetOrigin = '') {
  let source = String(value || '').trim().replace(/\\/g, '/')
  if (!source) return ''
  if (/^(?:https?:|data:|file:)/i.test(source) || source.startsWith('//')) return source
  if (!source.startsWith('/')) {
    const base = String(assetsBase || '').trim()
    if (base) source = `${base.replace(/\/+$/, '')}/${source.replace(/^\/+/, '')}`
  }
  const origin = String(assetOrigin || '').trim().replace(/\/+$/, '')
  return origin && source.startsWith('/') ? `${origin}${source}` : source
}

function sharedQuestionRender(question = {}, assetOrigin = '') {
  return renderQuestionPreviewContent({
    // Print-only normalization belongs to this shared component so student
    // export and the teacher ZIP receive the same raw question payload.
    stem: cleanPracticeBookStem(question?.stem),
    options: question?.options,
    imagesIndex: question?.images_index,
    imagesMapFull: question?.images_map_full,
    imagesMap: question?.images_map,
    eagerImages: true,
    resolveAssetUrl: (source) => normalizeAssetUrl(source, question?.assets_base, assetOrigin),
  })
}

export function normalizePracticeBookHtml(raw, question = {}, assetOrigin = '') {
  return renderQuestionPreviewContent({
    stem: raw,
    imagesIndex: question?.images_index,
    imagesMapFull: question?.images_map_full,
    imagesMap: question?.images_map,
    eagerImages: true,
    resolveAssetUrl: (source) => normalizeAssetUrl(source, question?.assets_base, assetOrigin),
  }).stemHtml
}

function questionBlock(question, index, assetOrigin) {
  const rendered = sharedQuestionRender(question, assetOrigin)
  const optionClasses = ['question-options', rendered.hasImageOptions ? 'question-options--image' : '', rendered.hasLongOptions ? 'question-options--long' : ''].filter(Boolean).join(' ')
  const optionsHtml = rendered.optionsHtml.length
    ? `<div class="${optionClasses}">${rendered.optionsHtml.map((option) => `<div class="question-option mathjax">${option}</div>`).join('')}</div>`
    : ''
  const labels = Array.isArray(question?.mistake_labels) ? question.mistake_labels.filter(Boolean) : []
  const mistakeInfo = question?.is_mistake
    ? `<span class="mistake-info"><span class="mistake-tag">错题</span>${labels.length ? `错题项：${labels.map(escapeText).join('、')}` : '整题标记'}</span>`
    : ''
  return `<section class="question"><div class="qhead"><span class="idx">${index}.</span>${mistakeInfo}</div><div class="question-preview"><div class="stem mathjax">${rendered.stemHtml}</div>${optionsHtml}</div></section>`
}

export function buildPracticeBookPrintHtml(input = {}) {
  const title = String(input.title || '练习题（导出）')
  const questions = Array.isArray(input.questions) ? input.questions : []
  const metaLines = Array.isArray(input.meta_lines) ? input.meta_lines.filter(Boolean) : []
  const exportedAt = String(input.exported_at || new Date().toLocaleString('zh-CN'))
  const meta = metaLines.length ? metaLines.join('　') : `导出时间：${exportedAt}`
  const mathJaxUrl = String(input.mathjax_url || DEFAULT_MATHJAX_URL)
  const body = questions.map((question, index) => questionBlock(question, index + 1, input.asset_origin || '')).join('\n')
  return `<!doctype html><html><head><meta charset="utf-8"><meta name="practice-book-renderer" content="${PRACTICE_BOOK_RENDERER_ID}"><title>${escapeText(title)}</title><style>
@page { size:A4; margin:18mm 15mm; }
* { box-sizing:border-box; max-width:100%; }
body { margin:0; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,system-ui,"PingFang SC","Hiragino Sans GB","Microsoft YaHei","Helvetica Neue",Arial,sans-serif; color:#000; font-size:12pt; line-height:1.6; }
.doc-title { font-size:16pt; font-weight:700; text-align:center; margin-bottom:8px; }
.doc-meta { font-size:10pt; color:#666; text-align:center; margin-bottom:16px; }
.question { break-inside:auto; page-break-inside:auto; margin-bottom:16px; }
.qhead { display:flex; align-items:center; gap:12px; margin-bottom:6px; break-after:avoid; page-break-after:avoid; }
.idx { font-weight:700; }
.mistake-info { display:inline-flex; align-items:center; gap:6px; color:#b42318; font-size:10pt; font-weight:600; }
.mistake-tag { padding:1px 7px; border:1px solid #f2b8b5; border-radius:10px; background:#fff1f0; }
.question-preview { width:100%; min-width:0; overflow-wrap:anywhere; word-break:break-word; }
.question-preview img { max-width:100% !important; max-height:none !important; width:auto; height:auto; object-fit:contain !important; break-inside:avoid; page-break-inside:avoid; }
.question-preview p:has(> img) { break-inside:avoid; page-break-inside:avoid; }
.question-preview img[src*="formula"], .question-preview img[data-image-type="formula"] { display:inline-block; max-width:100% !important; margin:0 2px; border:0; background:transparent; }
.question-preview img[data-qb-render-w] { width:var(--qb-image-width) !important; max-width:100% !important; height:auto !important; }
.stem > img:not([src*="formula"]):not([data-image-type="formula"]) { display:block; margin:10px auto 4px; }
.question-options { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); column-gap:34px; row-gap:10px; margin-top:10px; align-items:start; }
.question-options--long { grid-template-columns:repeat(2,minmax(0,1fr)); }
.question-options--image { grid-template-columns:repeat(2,minmax(0,1fr)); gap:18px 28px; }
.question-option { min-width:0; max-width:100%; line-height:1.8; break-inside:avoid; page-break-inside:avoid; overflow-wrap:anywhere; word-break:break-word; }
.question-option img { display:block; max-width:calc(100% - 4px) !important; max-height:none !important; width:auto; height:auto; object-fit:contain !important; margin-top:8px; }
.question-option img[src*="formula"], .question-option img[data-image-type="formula"] { display:inline-block; max-width:calc(100% - 16px) !important; margin-right:0; margin-left:0; }
.question img[data-image-part="answer"], .question img[data-image-part="analysis"], .question img[data-image-part^="answer_"] { width:100% !important; max-width:100% !important; display:block !important; }
mjx-container { max-width:100%; overflow-x:auto; overflow-y:hidden; }
mjx-container[display="true"] { display:block; margin:0; }
.question + .question { border-top:1px dashed #ddd; padding-top:12px; }
table { max-width:100%; border-collapse:collapse; margin:6px 0; display:block; overflow-x:auto; }
td, th { border:1px solid #555; padding:3px 5px; vertical-align:middle; }
</style><script>window.MathJax={tex:{inlineMath:[['$$','$$'],['$','$'],['\\\\(','\\\\)']],displayMath:[['\\\\[','\\\\]']],processEscapes:true},options:{processHtmlClass:'mathjax',ignoreHtmlClass:'tex2jax_ignore'},chtml:{scale:1}};</script><script id="practice-book-mathjax" defer src="${escapeAttribute(mathJaxUrl)}"></script></head><body data-practice-book-renderer="${PRACTICE_BOOK_RENDERER_ID}"><div class="doc-title">${escapeText(title)}</div><div class="doc-meta">${escapeText(meta)}</div><main id="print-root">${body}</main><script>
window.__practiceBookReady=(async()=>{
  const delay=(ms)=>new Promise((resolve)=>setTimeout(resolve,ms));
  const images=Array.from(document.images||[]);
  const imagesSettled=Promise.all(images.map((image)=>image.complete ? Promise.resolve() : new Promise((resolve)=>{image.addEventListener('load',resolve,{once:true});image.addEventListener('error',resolve,{once:true});})));
  await Promise.race([imagesSettled,delay(15000)]);
  for(const image of images){
    if(!image.dataset.qbRenderW&&image.naturalWidth>0){
      const type=String(image.dataset.imageType||'').toLowerCase();
      let source=String(image.currentSrc||image.src||'').toLowerCase();
      try{source=decodeURIComponent(source);}catch{}
      const formula=type==='formula'||/(?:^|[\\/:_-])formula(?:[\\/:_.-]|$)/.test(source);
      image.dataset.imageType=formula?'formula':'image';
      const cssWidth=Math.max(0,Math.round(Number(image.dataset.cssW||0)));
      const cssHeight=Math.max(0,Math.round(Number(image.dataset.cssH||0)));
      const hasRecordedDisplaySize=cssWidth>0||cssHeight>0;
      let width=cssWidth;
      if(!width&&cssHeight&&image.naturalHeight>0) width=Math.max(1,Math.round(image.naturalWidth*cssHeight/image.naturalHeight));
      if(!width) width=!formula&&!hasRecordedDisplaySize?Math.max(1,Math.round(image.naturalWidth*2/3)):image.naturalWidth;
      image.dataset.qbRenderW=String(width);
      image.style.setProperty('--qb-image-width',width+'px');
    }
  }
  const deadline=Date.now()+15000;
  while(!window.MathJax?.typesetPromise&&Date.now()<deadline) await delay(50);
  const root=document.getElementById('print-root');
  if(root&&window.MathJax?.typesetPromise) await window.MathJax.typesetPromise([root]);
  if(document.fonts?.ready) await document.fonts.ready;
  const broken=images.filter((image)=>!image.complete||image.naturalWidth<=0);
  if(broken.length){
    console.warn('习题本图片加载失败，已跳过：'+broken.slice(0,5).map((image)=>image.currentSrc||image.src).join('，'));
    for(const image of broken) image.remove();
  }
  return true;
})();
</script></body></html>`
}

export async function exportPracticeBookPdfInBrowser(input = {}) {
  const questions = Array.isArray(input.questions) ? input.questions : []
  if (!questions.length || typeof window === 'undefined') return false
  const printWindow = window.open('', '_blank')
  if (!printWindow) return false
  printWindow.document.open()
  printWindow.document.write(buildPracticeBookPrintHtml(input))
  printWindow.document.close()
  try { await printWindow.__practiceBookReady } catch (error) { printWindow.close(); throw error }
  printWindow.focus()
  printWindow.print()
  return true
}
