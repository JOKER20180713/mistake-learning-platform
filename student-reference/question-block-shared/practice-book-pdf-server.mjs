// Server adapter for the same practice-book PDF pipeline used by the student
// PdfExporter.  The document builder, image sizing, MathJax readiness check,
// and broken-image validation all live in practice-book-pdf.mjs; this file
// only supplies the headless-browser adapter required for ZIP downloads.
import { fileURLToPath, pathToFileURL } from 'node:url'
import { resolve } from 'node:path'
import { readFile } from 'node:fs/promises'
import { buildPracticeBookPrintHtml } from './practice-book-pdf.mjs'

const playwrightUrl = pathToFileURL(resolve(import.meta.dirname, '..', 'AI新苗学生档案', 'node_modules', 'playwright-core', 'index.mjs')).href
const { chromium } = await import(playwrightUrl)

let source = ''
for await (const chunk of process.stdin) source += chunk
const input = JSON.parse(source || '{}')
const chrome = String(input.chrome || '')
const documents = Array.isArray(input.documents) ? input.documents : []
// Playwright's regular launch creates an isolated temporary profile for each
// browser process.  Do not pass --user-data-dir manually: Chrome/Playwright
// rejects that flag for launch() and persistent profiles can fail to spawn on
// locked-down Windows environments.
const launchOptions = {
  executablePath: chrome,
  headless: true,
  args: [
    '--no-sandbox',
    '--disable-dev-shm-usage',
    '--disable-background-networking',
    '--no-first-run',
    '--no-default-browser-check',
    '--disable-component-update',
    '--disable-sync',
    '--disable-breakpad',
    '--disable-crash-reporter',
    '--allow-file-access-from-files',
    '--disable-features=OptimizationGuideModelDownloading,OptimizationHintsFetching',
  ],
}
let browser
let lastLaunchError
const launchVariants = [
  launchOptions,
  { ...launchOptions, args: [...launchOptions.args, '--disable-gpu', '--disable-software-rasterizer', '--no-zygote'] },
]
for (const variant of launchVariants) {
  if (browser) break
  for (let attempt = 0; attempt < 3 && !browser; attempt += 1) {
    try {
      browser = await chromium.launch(variant)
    } catch (error) {
      lastLaunchError = error
      if (attempt < 2) await new Promise((resolve) => setTimeout(resolve, 750 * (attempt + 1)))
    }
  }
}
if (!browser) throw lastLaunchError

async function materializeMathJaxUrl(value) {
  const source = String(value || '')
  if (!source.toLowerCase().startsWith('file:')) return source
  try {
    const script = await readFile(fileURLToPath(source))
    return `data:text/javascript;base64,${script.toString('base64')}`
  } catch {
    return source
  }
}

try {
  const results = []
  for (const document of documents) {
    // Keep SVG assets as SVG. This is the same path used by the student
    // browser exporter and avoids a teacher-only 2x PNG conversion step.
    document.mathjax_url = await materializeMathJaxUrl(document.mathjax_url)
    const page = await browser.newPage()
    try {
      await page.setContent(buildPracticeBookPrintHtml(document), { waitUntil: 'domcontentloaded' })
      await page.evaluate(() => window.__practiceBookReady)
      await page.emulateMedia({ media: 'print' })
      const pdf = await page.pdf({ format: 'A4', printBackground: true, preferCSSPageSize: true })
      results.push(Buffer.from(pdf).toString('base64'))
    } finally {
      await page.close()
    }
  }
  process.stdout.write(JSON.stringify(results))
} finally {
  await browser.close()
}
