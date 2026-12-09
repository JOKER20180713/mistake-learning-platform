import test from 'node:test'
import assert from 'node:assert/strict'

import {
  renderQuestionPreviewContent,
  stripLeadingQuestionNumber,
} from './question-preview-renderer.js'

test('preserves JSON answer TeX commands while decoding legacy prose line breaks', () => {
  const math = String.raw`$\left(\frac{1}{2}, 1\right), x\ne 0, \nabla f$`
  const rendered = renderQuestionPreviewContent({ stem: String.raw`【解析】\n第一步：` + math + String.raw`\r\n【易错点】` })
  assert.equal(rendered.stemHtml, '【解析】\n第一步：' + math + '\n【易错点】')
  const bracketMath = String.raw`\[\left\{x\right\}\] 和 \(x\ne y\)`
  assert.equal(renderQuestionPreviewContent({ stem: bracketMath }).stemHtml, bracketMath)
})

test('keeps JSON answer inequalities as text rather than HTML tags', () => {
  assert.equal(renderQuestionPreviewContent({ stem: '$a<b<c$' }).stemHtml, '$a&lt;b&lt;c$')
})

test('preserves cases row breaks before variables in JSON worked solutions', () => {
  const cases = String.raw`$\begin{cases}-3=-k,\\m+1=3k,\\n-1=-2k.\end{cases}$`
  assert.equal(renderQuestionPreviewContent({ stem: cases }).stemHtml, cases)
  const oldEscapedFraction = String.raw`$\\frac{1}{2}$`
  assert.equal(renderQuestionPreviewContent({ stem: oldEscapedFraction }).stemHtml, String.raw`$\frac{1}{2}$`)
})

test('strips source question numbers when a shared block supplies new numbering', () => {
  assert.equal(stripLeadingQuestionNumber('  18 . 设集合 A = {}'), '  设集合 A = {}')
  assert.equal(stripLeadingQuestionNumber('&nbsp;189、已知集合'), '&nbsp;已知集合')
  assert.equal(stripLeadingQuestionNumber('<p>21．已知全集 U</p>'), '<p>已知全集 U</p>')
  assert.equal(stripLeadingQuestionNumber('<p><span class="no">104. 已知集合</span></p>'), '<p><span class="no">已知集合</span></p>')
  assert.equal(stripLeadingQuestionNumber('第 7 题：求函数值域'), '求函数值域')
})

test('keeps mathematical and sub-question prefixes intact', () => {
  assert.equal(stripLeadingQuestionNumber('0.5 是一个小数'), '0.5 是一个小数')
  assert.equal(stripLeadingQuestionNumber('1. 5 是一个小数'), '1. 5 是一个小数')
  assert.equal(stripLeadingQuestionNumber('1．5 是一个小数'), '1．5 是一个小数')
  assert.equal(stripLeadingQuestionNumber('2024. 全国甲卷'), '2024. 全国甲卷')
  assert.equal(stripLeadingQuestionNumber('第12题的结论不成立'), '第12题的结论不成立')
  assert.equal(stripLeadingQuestionNumber('(1)求集合 A'), '(1)求集合 A')
  assert.equal(stripLeadingQuestionNumber('<img src="formula.png">8. 已知'), '<img src="formula.png">8. 已知')
  assert.equal(stripLeadingQuestionNumber('<math><mn>8</mn></math> 已知'), '<math><mn>8</mn></math> 已知')
})

test('moves parent image options before the next compound sub-question', () => {
  const rendered = renderQuestionPreviewContent({
    stem: '(1)下列操作正确的是________。(2)填写计算结果。<p>[[stem:image_01]]</p>(3)分析实验误差。',
    options: [
      '<td>A．[[optA:image_01]]</td>',
      '<td>B．[[optB:image_01]]</td>',
      '<td>C．[[optC:image_01]]</td>',
    ],
    imagesMap: {
      '[[stem:image_01]]': 'question_images/image/stem.png',
      '[[optA:image_01]]': 'options_images/image/a.png',
      '[[optB:image_01]]': 'options_images/image/b.png',
      '[[optC:image_01]]': 'options_images/image/c.png',
    },
    resolveAssetUrl: (source) => `/assets/${source}`,
  })

  assert.equal(rendered.optionsHtml.length, 0)
  assert.equal((rendered.stemHtml.match(/class="embedded-question-option question-option"/g) || []).length, 3)
  assert.ok(rendered.stemHtml.indexOf('embedded-question-options') < rendered.stemHtml.indexOf('(2)'))
  assert.ok(rendered.stemHtml.includes('/assets/options_images/image/a.png'))
  assert.ok(rendered.stemHtml.includes('/assets/options_images/image/b.png'))
  assert.ok(rendered.stemHtml.includes('/assets/options_images/image/c.png'))
  assert.ok(rendered.stemHtml.indexOf('(2)') < rendered.stemHtml.indexOf('(3)'))
})

test('places options before a physics sub-question number wrapper', () => {
  const rendered = renderQuestionPreviewContent({
    stem: '<span class="physics-sub-no">(1)</span>下列操作正确的是________。<br><span class="physics-sub-no">(2)</span>填写结果。',
    options: ['A．甲', 'B．乙'],
  })

  assert.equal(rendered.optionsHtml.length, 0)
  const optionIndex = rendered.stemHtml.indexOf('embedded-question-options')
  const secondWrapperIndex = rendered.stemHtml.indexOf('<br><span class="physics-sub-no">(2)</span>')
  assert.ok(optionIndex > 0)
  assert.ok(secondWrapperIndex > optionIndex)
  assert.ok(!rendered.stemHtml.includes('<span class="physics-sub-no"><div'))
})

test('keeps ordinary choice-question options in the regular option block', () => {
  const rendered = renderQuestionPreviewContent({
    stem: '下列说法正确的是（　）',
    options: ['A．甲', 'B．乙', 'C．丙', 'D．丁'],
  })

  assert.equal(rendered.optionsHtml.length, 4)
  assert.ok(!rendered.stemHtml.includes('embedded-question-options'))
})

test('does not relocate options that belong to the final sub-question', () => {
  const rendered = renderQuestionPreviewContent({
    stem: '(1)填写结果。(2)下列说法正确的是________。',
    options: ['A．甲', 'B．乙'],
  })

  assert.equal(rendered.optionsHtml.length, 2)
  assert.ok(!rendered.stemHtml.includes('embedded-question-options'))
})
