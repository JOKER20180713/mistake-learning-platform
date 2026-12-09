import React,{useState,useRef} from 'react';

export function validateUpload(data){
 const errors={};const title=String(data.get('title')||'').trim();
 if(!title)errors.title='请填写材料名称。';else if(title.length>120)errors.title='材料名称最多120字。';
 if(!data.get('class_id'))errors.class_id='请选择所属班级。';
 const work=data.getAll('work').filter(f=>f?.size),refs=data.getAll('reference').filter(f=>f?.size),all=[...work,...refs];
 if(!work.length)errors.work='请选择完整题目与作答图片。';
 for(const key of ['work','reference'])for(const file of data.getAll(key).filter(f=>f?.size)){
  if(!['image/jpeg','image/png'].includes(file.type))errors[key]='只支持JPG、PNG图片，请重新选择。';
  else if(file.size>10*1024*1024)errors[key]='单张图片不能超过10MiB，请压缩后重选。';
 }
 if(all.length>5)errors.work='作答图和参考答案合计最多5张，请减少图片。';
 if(all.reduce((n,f)=>n+f.size,0)>30*1024*1024)errors.work='图片合计不能超过30MiB，请分批上传。';
 return errors;
}

export default function UploadForm({student,role,busy,onUpload}){
 const [errors,setErrors]=useState({});const lock=useRef(false);
 function blur(e){const key=e.target.name;if(!key)return;const next=validateUpload(new FormData(e.currentTarget));setErrors(old=>({...old,[key]:next[key]}));}
 async function submit(e){e.preventDefault();if(lock.current||busy)return;const form=e.currentTarget,data=new FormData(form),next=validateUpload(data);setErrors(next);
  if(Object.keys(next).length){form.elements.namedItem(Object.keys(next)[0])?.focus();return;}
  data.set('title',String(data.get('title')).trim());data.set('student_id',student.id);lock.current=true;
  try{await onUpload(data);}finally{lock.current=false;}
 }
 const attrs=key=>({'aria-invalid':!!errors[key],'aria-describedby':errors[key]?'upload-error-'+key:undefined});
 const error=key=>errors[key]?<p className="field-error" id={'upload-error-'+key} role="alert">{errors[key]}</p>:null;
 return <form className="upload-panel" noValidate onSubmit={submit} onBlur={blur}>
  <h3>上传给：{student.name}</h3><p>{role==='teacher'?'教师代传；材料仍归该学生所有。':'材料归本人所有。'}</p>
  <fieldset disabled={busy}><legend>上传材料（标注“必填”的项目必须填写）</legend>
   <label>材料名称（必填）<input name="title" required maxLength={120} {...attrs('title')}/></label>{error('title')}
   <label>所属班级（必填）<select name="class_id" required {...attrs('class_id')}>{student.classes.map(c=><option key={c.id} value={c.id}>{c.name} · {c.subject}</option>)}</select></label>{error('class_id')}
   <label>完整题目与作答图片（必填）<input name="work" type="file" accept="image/jpeg,image/png" multiple required {...attrs('work')}/></label>{error('work')}
   <label>参考答案图片（可选）<input name="reference" type="file" accept="image/jpeg,image/png" multiple {...attrs('reference')}/></label>{error('reference')}
   <p>JPG/PNG，作答图与答案图合计最多5张；单张10MiB，合计30MiB。保留正确题、错误题和未作答题。</p>
   <button className="button primary" disabled={busy}>{busy?'正在上传…':'上传并生成批改 PDF'}</button>
  </fieldset>
 </form>;
}
