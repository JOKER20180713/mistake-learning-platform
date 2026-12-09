import {createRequire} from 'node:module';
import {resolve} from 'node:path';
import {existsSync} from 'node:fs';

const local=resolve('node_modules');
const modules=local;
const require=createRequire(resolve(modules,'../package.json'));
const {build}=require('esbuild');
await build({entryPoints:['frontend/learning.jsx'],bundle:true,minify:true,outfile:'web/learning.js',nodePaths:[modules],
 alias:{'@question-block-shared':resolve('frontend/shared')},define:{'process.env.NODE_ENV':'"production"'},loader:{'.js':'jsx'},legalComments:'eof'});
console.log('Built learning.js and learning.css using existing React review components.');
