import { readFileSync } from 'node:fs'
import { buildPracticeBookPrintHtml } from '../../question-block-shared/practice-book-pdf.mjs'

const payload = JSON.parse(readFileSync(0, 'utf8') || '{}')
const documents = Array.isArray(payload.documents) ? payload.documents : []
process.stdout.write(JSON.stringify(documents.map((document) => buildPracticeBookPrintHtml(document))))
