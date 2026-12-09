import { pathToFileURL } from 'node:url'
import { resolve } from 'node:path'

const chunks = (items, size) => {
  const result = []
  for (let index = 0; index < items.length; index += size) result.push(items.slice(index, index + size))
  return result
}
const MAX_CONCURRENCY = 5

let source = ''
for await (const chunk of process.stdin) source += chunk
const input = JSON.parse(source || '{}')
const workspaceRoot = resolve(import.meta.dirname, '..', '..')
const playwrightUrl = pathToFileURL(resolve(
  workspaceRoot,
  'AI新苗学生档案',
  'node_modules',
  'playwright-core',
  'index.mjs',
)).href
const { chromium } = await import(playwrightUrl)
const browser = await chromium.launch({
  executablePath: input.chrome,
  headless: true,
  args: [
    '--no-sandbox',
    '--disable-dev-shm-usage',
    '--disable-background-networking',
    '--disable-breakpad',
    '--disable-crash-reporter',
    '--allow-file-access-from-files',
    '--disable-features=OptimizationGuideModelDownloading,OptimizationHintsFetching',
  ],
})

try {
  for (const group of chunks(input.jobs || [], MAX_CONCURRENCY)) {
    await Promise.all(group.map(async (job) => {
      const page = await browser.newPage()
      try {
        await page.goto(pathToFileURL(resolve(job.html_path)).href, {
          waitUntil: 'domcontentloaded',
          timeout: 30000,
        })
        await page.evaluate(() => window.__practiceBookReady)
        await page.emulateMedia({ media: 'print' })
        await page.pdf({
          path: resolve(job.pdf_path),
          format: 'A4',
          printBackground: true,
          preferCSSPageSize: true,
        })
      } finally {
        await page.close()
      }
    }))
  }
} finally {
  await browser.close()
}
