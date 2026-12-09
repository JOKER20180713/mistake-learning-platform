import test from 'node:test'
import assert from 'node:assert/strict'

import {
  questionImageDisplaySize,
  questionImageType,
} from './image-policy.js'
import { renderQuestionPreviewContent } from './question-preview-renderer.js'

test('formula without recorded display size keeps its natural size', () => {
  assert.deepEqual(
    questionImageDisplaySize({
      type: 'formula',
      pixel: { natural: { w: 60, h: 16 } },
    }),
    {
      cssWidth: 0,
      cssHeight: 0,
      naturalWidth: 60,
      naturalHeight: 16,
      imageType: 'formula',
      hasRecordedDisplaySize: false,
      renderWidth: 60,
      renderHeight: 16,
    },
  )
})

test('ordinary image uses two thirds only without a recorded display size', () => {
  assert.equal(questionImageDisplaySize({
    type: 'image',
    pixel: { natural: { w: 1045, h: 710 } },
  }).renderWidth, 697)

  const recorded = questionImageDisplaySize({
    type: 'image',
    pixel: {
      css: { w: 181, h: 122 },
      natural: { w: 1045, h: 710 },
    },
  })
  assert.equal(recorded.renderWidth, 181)
  assert.equal(recorded.renderHeight, 122)
  assert.equal(recorded.hasRecordedDisplaySize, true)
})

test('asset path identifies formula when images_index metadata is missing', () => {
  assert.equal(questionImageType(undefined, ['/assets/options_images/formula/example.svg']), 'formula')
  assert.equal(questionImageType(undefined, ['/assets/question_images/image/example.png']), 'image')

  const rendered = renderQuestionPreviewContent({
    stem: '<img src="/assets/question_images/formula/example.svg"><img src="/assets/question_images/image/example.png">',
  }).stemHtml
  assert.match(rendered, /data-image-type="formula"[^>]*formula\/example\.svg|formula\/example\.svg[^>]*data-image-type="formula"/)
  assert.match(rendered, /data-image-type="image"[^>]*image\/example\.png|image\/example\.png[^>]*data-image-type="image"/)
})
