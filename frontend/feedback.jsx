import React,{useEffect,useState} from 'react';
import Original from './review-original';
import QuestionPreview from './legacy/reference/QuestionPreview';
const escape=v=>String(v||'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function Reason({value}){return <QuestionPreview stem={escape(escape(value)).replace(/\n/g,'<br/>')}/>;}

const labels={queued:'等待批改',grading:'AI 正在批改照片',rendering:'正在排版 PDF',ready:'PDF 已生成',failed:'批改未完成',pdf_failed:'PDF 排版未完成'};
const results={correct:'正确',incorrect:'错误',partial:'部分正确',unanswered:'未完成',pending_review:'待确认'};
const active=new Set(['queued','grading','rendering']);
const empty={number:'',regions:[]};
function date(s){return new Date(s.replace(' ','T')+'Z').toLocaleString('zh-CN');}

export default function Feedback({doc,api}){
 const [reports,setReports]=useState([]),[loading,setLoading]=useState(true),[busy,setBusy]=useState(false),[error,setError]=useState(''),[refresh,setRefresh]=useState(0);
 const latest=reports[0],waiting=active.has(latest?.state);
 useEffect(()=>{
  let disposed=false,timer;
  setLoading(true);
  async function poll(){
   try{const r=await api('/uploads/'+doc.id+'/feedback');if(disposed)return;setReports(r.reports);setLoading(false);
    if(active.has(r.reports[0]?.state))timer=setTimeout(poll,2000);
   }catch(e){if(!disposed){setError('批改记录加载失败，可能是网络或服务暂不可用。请点击刷新状态重试。');setLoading(false);}}
  }
  poll();return()=>{disposed=true;clearTimeout(timer);};
 },[doc.id,refresh]);
 async function start(){
  setBusy(true);setError('');
  try{await api('/uploads/'+doc.id+'/feedback','POST',{});setRefresh(n=>n+1);}
  catch(e){setError(e.message);setRefresh(n=>n+1);}finally{setBusy(false);}
 }
 return <section className="feedback-page"><div className="material-top"><div><h2>{doc.title}</h2><p>照片批改 → 速查表与错题详解 → PDF</p></div>
 <button className="button primary" onClick={start} disabled={loading||busy||waiting||(!latest&&!!error)}>{busy?'正在提交…':waiting?'正在生成…':latest?.state==='pdf_failed'?'重试 PDF 排版':latest?.state==='failed'?'重试批改':latest?.state==='ready'?'重新批改并生成新版':'生成批改 PDF'}</button></div>
 {error?<div role="alert" className="banner error">{error}<button onClick={()=>{setError('');setRefresh(n=>n+1);}}>刷新状态</button></div>:null}
 <div className="workspace-comparison"><Original files={doc.files} content={empty} editable={false}/><section className="workspace-result feedback-result">
 {loading?<p role="status">正在加载批改记录…</p>:!latest&&!error?<div className="empty-state"><h3>照片已保存</h3><p>点击“生成批改 PDF”，AI 会直接读取原图，生成速查表和需要订正的题目详解。</p></div>:!latest?null:<>
 <div className="feedback-status" role="status"><span className="eyebrow">批改反馈</span><h2>{labels[latest.state]||'处理中'}</h2><p>{date(latest.created_at)}</p>
 {waiting?<p>可以离开页面，回来后查看结果。原图会保留供核对。</p>:null}
 {latest.state==='pdf_failed'?<p>AI 批改记录已保存。重试只重新排版，不重复调用 AI。</p>:null}
 {latest.error?<p className="banner error">{latest.error}</p>:null}
 {latest.pdf_url?<a className="button primary download-feedback" href={latest.pdf_url}>下载批改 PDF</a>:null}</div>
 {latest.content&&['ready','pdf_failed','rendering'].includes(latest.state)?<><h3>批改结果预览</h3><p>详细解法和排版公式请查看 PDF。以下为 AI 结论，疑点保留待确认。</p><div className="feedback-table-wrap"><table className="feedback-table"><thead><tr><th>题号</th><th>核对结果</th><th>具体说明</th></tr></thead><tbody>{latest.content.questions.map((q,i)=><tr key={i}><th scope="row">{q.number}</th><td>{results[q.result]}</td><td><Reason value={q.reason}/></td></tr>)}</tbody></table></div></>:null}
 </>}
 {reports.length>1?<details className="feedback-history"><summary>历史报告（{reports.length-1}）</summary>{reports.slice(1).map(r=><p key={r.id}>{date(r.created_at)} · {labels[r.state]} {r.pdf_url?<a href={r.pdf_url}>下载该版 PDF</a>:null}</p>)}</details>:null}
 </section></div></section>;
}
