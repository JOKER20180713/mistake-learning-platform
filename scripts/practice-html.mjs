import {buildPracticeBookPrintHtml} from '../frontend/shared/practice-book-pdf.mjs';
let input='';for await(const part of process.stdin)input+=part;
process.stdout.write(buildPracticeBookPrintHtml(JSON.parse(input)));
