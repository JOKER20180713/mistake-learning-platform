import React, {useState,useEffect} from "react";
import Icon from "./Icons";
import QuestionPreview from "./reference/QuestionPreview";

function questionValue(parsed, keys, fallback = "") {
  for (const key of keys) {
    if (parsed?.[key] !== undefined && parsed?.[key] !== null && parsed?.[key] !== "") return parsed[key];
  }
  return fallback;
}

function optionValue(option) {
  if (option && typeof option === "object") {
    return questionValue(option, ["html_tex", "html", "text", "content", "value"], "");
  }
  return option == null ? "" : String(option);
}

function sourceDetails(item, batch) {
  const parsed = item?.parsed_content || {};
  const page = Number(parsed.page_no || parsed.page || 1) || 1;
  const image = questionValue(parsed, [
    "page_image_url", "page_image", "source_page_image", "original_image_url", "original_image", "preview_image_url",
  ]);
  const directUrl = questionValue(parsed, ["pdf_url", "document_url", "original_url", "upload_url"], batch?.source_url || "");
  const sourcePath = batch?.source_path || parsed.source_path || parsed.source_json_path || "";
  const mime = String(batch?.source_mime || parsed.source_mime || "").toLowerCase();
  const filename = batch?.source_filename || parsed.paper_title || "原始资料";
  const isPdf = mime.includes("pdf") || /\.pdf(?:$|[?#])/i.test(directUrl) || /\.pdf$/i.test(filename);
  const sourceHtml = questionValue(parsed, ["source_html", "original_html", "ocr_html", "source_text"], "");
  return { page, image, directUrl, sourcePath, filename, isPdf, sourceHtml };
}

function SourcePreview({ item, batch }) {
  const source = sourceDetails(item, batch);
  const [zoom, setZoom] = useState(100);
  useEffect(() => setZoom(100), [item?.tmp_qid]);
  const pdfUrl = source.directUrl && source.isPdf
    ? `${source.directUrl}${source.directUrl.includes("#") ? "&" : "#"}page=${source.page}&zoom=page-width`
    : "";
  return <section className="comparison-pane source-pane">
    <header className="comparison-pane-head">
      <div><strong>原题 · {source.isPdf ? "PDF" : /\.docx?$/i.test(source.filename) ? "Word" : "原资料"}</strong><span>第 {source.page} 页{item?.parsed_content?.block_id ? ` · 区块 ${item.parsed_content.block_id}` : ""}</span></div>
      <div className="document-tools">
        <button type="button" onClick={() => setZoom((value) => Math.max(60, value - 10))} aria-label="缩小"><Icon name="minus" size={16} /></button>
        <span>{zoom}%</span>
        <button type="button" onClick={() => setZoom((value) => Math.min(180, value + 10))} aria-label="放大"><Icon name="plus" size={16} /></button>
        {source.directUrl ? <a href={source.directUrl} target="_blank" rel="noreferrer" aria-label="在新窗口打开原资料"><Icon name="external" size={16} /></a> : null}
      </div>
    </header>
    <div className="source-canvas">
      {source.image ? <div className="source-image-wrap" style={{ width: `${zoom}%` }}><img src={source.image} alt={`原资料第 ${source.page} 页`} /></div>
        : pdfUrl ? <iframe key={pdfUrl} title={`原 PDF 第 ${source.page} 页`} src={pdfUrl} />
          : source.sourceHtml ? <article className="source-text-paper" style={{ width: `${Math.max(76, zoom)}%` }}><QuestionPreview stem={source.sourceHtml} /></article>
            : <div className="source-unavailable"><Icon name="file" size={36} /><h4>原资料预览尚未生成</h4><p>已定位到第 {source.page} 页{item?.parsed_content?.block_id ? `、区块 ${item.parsed_content.block_id}` : ""}。当前记录只提供了来源路径。</p>{source.sourcePath ? <code>{source.sourcePath}</code> : null}{source.directUrl ? <a className="button secondary" href={source.directUrl} target="_blank" rel="noreferrer"><Icon name="external" size={16} />打开原资料</a> : null}</div>}
    </div>
  </section>;
}

function structuredMarkup(value) {
  if (value === null || value === undefined) return "";
  if (typeof value === "string" || typeof value === "number") return String(value);
  if (Array.isArray(value)) return value.map(structuredMarkup).filter(Boolean).join("<br/>");
  if (typeof value === "object") {
    return structuredMarkup(questionValue(value, ["html_tex", "html", "text", "content", "value", "answer", "label"], ""));
  }
  return "";
}

function editableLineBreaks(value) {
  return structuredMarkup(value)
    .replace(/&lt;\s*\/?\s*br\b[\s\S]*?&gt;/gi, "\n")
    .replace(/<\s*\/?\s*br\b[^>]*>/gi, "\n");
}

function renderedLineBreaks(value) {
  return String(value || "").replace(/\r\n?/g, "\n").replace(/\n/g, "<br/>");
}

function editableQuestionContent(record) {
  return {
    stem: editableLineBreaks(questionValue(record, ["stem_html", "stem_html_tex", "stem_text", "text"], "")),
    options: (Array.isArray(record?.options) ? record.options : []).map((option, index) => ({
      label: String(option?.label || String.fromCharCode(65 + index)),
      content: editableLineBreaks(optionValue(option)),
    })),
    answer: editableLineBreaks(questionValue(record, ["answer_html", "answer_text", "answer"], "")),
    analysis: editableLineBreaks(questionValue(record, ["analysis_html", "analysis", "explanation"], "")),
  };
}

function QuestionContentEditor({ editor, busy, onChange, onClose, onSave }) {
  if (!editor) return null;
  const fields = editor.fields || { stem: "", options: [], answer: "", analysis: "" };
  const updateField = (key) => (event) => onChange({ ...fields, [key]: event.target.value });
  const updateOption = (index, key, value) => onChange({
    ...fields,
    options: fields.options.map((option, optionIndex) => optionIndex === index ? { ...option, [key]: value } : option),
  });
  const addOption = () => onChange({
    ...fields,
    options: [...fields.options, { label: String.fromCharCode(65 + fields.options.length), content: "" }],
  });
  const removeOption = (index) => onChange({ ...fields, options: fields.options.filter((_, optionIndex) => optionIndex !== index) });
  return <section className="inline-json-editor question-content-editor" aria-labelledby="question-editor-title" onClick={(event) => event.stopPropagation()} onKeyDown={(event) => event.stopPropagation()}>
    <header><div><span>只修改题目可见内容</span><h3 id="question-editor-title">{editor.title}</h3></div><button type="button" aria-label="收起题目编辑器" disabled={busy} onClick={onClose}>×</button></header>
    <div className="question-content-fields">
      <label className="question-content-field"><span>题干</span><textarea autoFocus rows="6" value={fields.stem} onChange={updateField("stem")} /></label>
      <section className="question-options-editor">
        <header><div><b>选项</b><span>选项标签与内容会同步写回题目记录</span></div><button type="button" className="button secondary" disabled={busy} onClick={addOption}>＋ 增加选项</button></header>
        {fields.options.length ? fields.options.map((option, index) => <div className="question-option-editor" key={index}>
          <input aria-label={`选项 ${index + 1} 标签`} value={option.label} onChange={(event) => updateOption(index, "label", event.target.value)} />
          <textarea aria-label={`选项 ${option.label || index + 1} 内容`} rows="3" value={option.content} onChange={(event) => updateOption(index, "content", event.target.value)} />
          <button type="button" aria-label={`删除选项 ${option.label || index + 1}`} disabled={busy} onClick={() => removeOption(index)}>×</button>
        </div>) : <p className="question-options-empty">当前题目没有选项；非选择题可保持为空。</p>}
      </section>
      <label className="question-content-field"><span>答案</span><textarea rows="3" value={fields.answer} onChange={updateField("answer")} /></label>
      <label className="question-content-field"><span>解析</span><textarea rows="6" value={fields.analysis} onChange={updateField("analysis")} /></label>
    </div>
    {editor.error ? <div className="json-editor-error">{editor.error}</div> : null}
    <footer><span>临时题号、公式/图片索引、资源映射及其他 JSON 字段由系统保留并联动维护。</span><button type="button" className="button secondary" disabled={busy} onClick={onClose}>收起</button><button type="button" className="button primary" disabled={busy} onClick={onSave}><Icon name="save" />{busy ? "正在校验…" : "保存题目内容"}</button></footer>
  </section>;
}
export {SourcePreview,QuestionContentEditor,editableQuestionContent};
