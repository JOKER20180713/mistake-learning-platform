import React,{useState,useEffect,useRef} from 'react';
import {createPortal} from 'react-dom';
import {SourcePreview} from './legacy/ReviewParts';
function Original({files,content,onRegions,editable}){
 const [fileId,setFileId]=useState('');const [draw,setDraw]=useState(false);const [target,setTarget]=useState(null);const container=useRef();const start=useRef();
 const file=files.find(f=>f.id===fileId)||files.find(f=>content.regions?.some(r=>r.file_id===f.id))||files[0];
 useEffect(()=>{setFileId('');},[content.number]);
 useEffect(()=>{const holder=container.current?.querySelector('.source-image-wrap');setTarget(holder||null);},[file?.id]);
 const region=content.regions?.find(r=>r.file_id===file?.id);
 const coordinate=e=>{const rect=e.currentTarget.getBoundingClientRect();return [Math.max(0,Math.min(1,(e.clientX-rect.left)/rect.width)),Math.max(0,Math.min(1,(e.clientY-rect.top)/rect.height))];};
 const end=e=>{if(!draw||!start.current)return;const b=coordinate(e),a=start.current;start.current=null;setDraw(false);const box=[Math.min(a[0],b[0]),Math.min(a[1],b[1]),Math.max(a[0],b[0]),Math.max(a[1],b[1])];if(box[2]-box[0]<.01||box[3]-box[1]<.01)return;onRegions([...(content.regions||[]).filter(r=>r.file_id!==file.id),{file_id:file.id,box}]);};
 return <div className="original-area" ref={container}><div className="image-selector"><label><span>原图</span><select value={file?.id||''} onChange={e=>setFileId(e.target.value)}>{files.map((f,i)=><option key={f.id} value={f.id}>{f.role==='work'?'作答图':'答案图'} {i+1}</option>)}</select></label>{editable?<button type="button" className="button secondary" aria-pressed={draw} onClick={()=>setDraw(!draw)}>{draw?'拖动框选区域':'框选当前题'}</button>:null}</div>
 {file?<SourcePreview key={file.id} item={{tmp_qid:content.number,parsed_content:{page_image_url:file.url,page:files.indexOf(file)+1}}} batch={{source_filename:'整张作答图片'}}/>:<p>暂无原图</p>}
 {target?createPortal(<div className={'region-layer'+(draw?' drawing':'')} onPointerDown={e=>{if(draw){start.current=coordinate(e);e.currentTarget.setPointerCapture(e.pointerId);}}} onPointerUp={end}>{region?<div className="region-box" style={{left:region.box[0]*100+'%',top:region.box[1]*100+'%',width:(region.box[2]-region.box[0])*100+'%',height:(region.box[3]-region.box[1])*100+'%'}}><span>第 {content.number} 题</span></div>:null}</div>,target):null}
 </div>;
}

export default Original;
