"use strict";
(()=>{
  const data=window.LabGuardAB,core=window.LabGuardABCore,$=id=>document.getElementById(id);
  if(!data||!core){$("draft-status").textContent="资料文件缺失，请保留完整文件夹。";return;}
  if(location.protocol==="file:")document.querySelectorAll("[data-report-link]").forEach(a=>{a.href="http://127.0.0.1:8020/static/"+a.getAttribute("href");a.title="需先启动原有独立资源网站（8020端口）";});
  const node=(tag,text,cls)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n;};
  const safeLink=(label,url)=>{let good=false;try{const u=new URL(url);good=["http:","https:"].includes(u.protocol)&&!u.username&&!u.password;}catch{}const n=node(good?"a":"span",label);if(good){n.href=url;n.target="_blank";n.rel="noopener noreferrer";}return n;};
  const status=text=>$("draft-status").textContent=text;
  const key="labguard-ab-draft-"+data.batch;let draft=core.empty(data.batch),selected=data.selected_for_B[0],storageOK=true;
  try{const saved=localStorage.getItem(key);if(saved)draft=core.validate(JSON.parse(saved),data);}catch{storageOK=false;status("浏览器草稿不可读取或版本不匹配，未覆盖旧内容。当前新草稿请及时导出。");}
  function persist(){if(!storageOK){status("当前草稿只在内存中，请导出JSON保留。");return;}try{localStorage.setItem(key,JSON.stringify(draft));status("草稿已保存到当前浏览器；尚未共同审核，也未写入业务库。");}catch{storageOK=false;status("浏览器保存失败，请导出JSON保留。");}}
  const counts=[[data.summary.submitted_images,"收到原图"],[data.summary.auxiliary_images,"仅辅助用途"],[data.summary.held_images,"暂缓使用"],[data.summary.verified_reference_excerpts,"已核对参考摘录"]];
  counts.forEach(([v,label])=>{const n=node("div");n.append(node("strong",v),node("span",label));$("counts").append(n);});
  document.querySelectorAll("[data-tab]").forEach(b=>b.addEventListener("click",()=>{document.querySelectorAll("[data-tab]").forEach(n=>n.setAttribute("aria-selected",String(n===b)));document.querySelectorAll(".panel").forEach(n=>n.hidden=n.id!==b.dataset.tab);}));
  const material=()=>data.materials.find(m=>m.id===selected);
  function loadForm(){const m=material(),role=$("reviewer").value,r=draft.records.find(r=>r.id===selected&&r.reviewer===role);$("editing-id").textContent=m.id+" · "+role+" 的草稿";for(const field of core.FIELDS){$(field).value=r?.[field]??"";$(field).disabled=m.status!=="auxiliary_only";}}
  function detail(){
    const m=material(),box=$("material-detail");box.replaceChildren();box.append(node("h3",m.id+" · "+m.group));
    if(m.image_url){const img=node("img");img.src=m.image_url;img.alt=m.id+" 辅助原图副本，无检测框";box.append(img);}else box.append(node("p","本轮未制作或展示该图片副本。","hold"));
    const notes=node("details"),summary=node("summary","展开 Codex 初审观察（独立标注时可保持关闭）");notes.append(summary,node("p","可见线索："+m.observation),node("p","限制："+m.limitation));box.append(notes);
    const p=node("p",undefined,"credits");p.append(node("span","作者："+m.author+"。许可："+m.license+"。"),safeLink("核对原始来源",m.source_page));if(m.license_url)p.append(document.createTextNode(" · "),safeLink("许可文本",m.license_url));box.append(p,node("p","同源组："+m.source_group+"；数据集划分：未分配；正式样本：否。","muted"));
    if(m.changes)box.append(node("p",m.changes,"muted"));loadForm();
  }
  function list(){const filter=$("filter").value,rows=data.materials.filter(m=>filter==="held"?m.status==="held":filter==="ten"?data.selected_for_B.includes(m.id):m.status==="auxiliary_only");if(!rows.some(m=>m.id===selected))selected=rows[0].id;$("material-list").replaceChildren();for(const m of rows){const b=node("button");b.type="button";b.append(node("strong",m.id),node("small",m.group));b.setAttribute("aria-selected",String(m.id===selected));b.addEventListener("click",()=>{selected=m.id;list();});$("material-list").append(b);}detail();}
  $("filter").addEventListener("change",list);$("reviewer").addEventListener("change",loadForm);
  $("review-form").addEventListener("submit",e=>e.preventDefault());
  $("review-form").addEventListener("input",e=>{
    if(!core.FIELDS.includes(e.target.id)||material().status!=="auxiliary_only")return;
    const m=material(),reviewer=$("reviewer").value,row={id:m.id,reviewer,source_group:m.source_group,image_sha256:m.normalized_sha256,updated_at:new Date().toISOString()};for(const field of core.FIELDS)row[field]=$(field).value;
    const records=draft.records.filter(r=>!(r.id===m.id&&r.reviewer===reviewer));if(core.FIELDS.some(f=>row[f]))records.push(row);
    try{draft=core.validate({...core.empty(data.batch),records},data);persist();}catch(error){status(error.message);}
  });
  function download(filename,text,type){const url=URL.createObjectURL(new Blob([text],{type})),a=node("a");a.href=url;a.download=filename;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);}
  $("export-draft").addEventListener("click",()=>{download("LabGuard_人工复核草稿_20261021.json",JSON.stringify(core.validate(draft,data),null,2),"application/json");status("已发起草稿下载。是否保存成功请检查浏览器下载列表；这不是共同审核结果。");});
  $("import-draft").addEventListener("change",async()=>{const file=$("import-draft").files?.[0];if(!file)return;try{if(file.size>128*1024)throw new Error("草稿文件超过128KiB，未导入。");const incoming=core.validate(JSON.parse(await file.text()),data);draft=core.merge(draft,incoming,data);persist();loadForm();}catch(error){status(error.message);}finally{$("import-draft").value="";}});
  function csv(headers,rows){const cell=v=>'"'+String(v??"").replaceAll('"','""')+'"';return "\ufeff"+[headers,...rows].map(r=>r.map(cell).join(",")).join("\r\n");}
  $("download-materials").addEventListener("click",()=>{const headers=["图片编号","文件名","素材组","详情页链接","作者或发布者","许可或授权状态","场景","可见内容及不确定点","同源编号","是否裁剪或转换"];const rows=data.materials.filter(m=>m.status==="auxiliary_only").map(m=>[m.id,m.image_url,m.group,m.source_page,m.author,m.license+"；仅辅助；待审核","非目标场地；辅助素材",m.observation+m.limitation,m.source_group,m.changes]);download("A_辅助素材_待审核.csv",csv(headers,rows),"text/csv;charset=utf-8");});
  $("download-rules").addEventListener("click",()=>{const headers=["条款编号","主题","原文短摘录","文件名称","发布单位","发布日期或版本","官网链接及页码或条号","适用场景","待确认问题"];const rows=data.rules.filter(r=>r.status==="verified_reference_only").map(r=>[r.id,r.topic,r.excerpt,r.title,r.publisher,r.date,r.source_url+"；"+r.locator,r.scope+"；现行性与适用性待确认",r.limitation]);download("B_核对摘录_待审核.csv",csv(headers,rows),"text/csv;charset=utf-8");});
  for(const r of data.rules){const item=node("article",undefined,"rule");item.append(node("h3",r.id+" · "+r.topic),node("p",r.status==="missing_basis"?"缺口记录，不是规范条款":"原文已核对；未启用为自动规则","status"));if(r.excerpt)item.append(node("blockquote",r.excerpt));item.append(node("p","适用范围："+r.scope),node("p","限制："+r.limitation),node("p",r.date+" / "+r.locator,"muted"),safeLink("核对官网 PDF",r.source_url));if(r.source_sha256){const details=node("details");details.append(node("summary","查看原提交内容及来源校验值"),node("p",r.submitted_excerpt),node("p","PDF SHA-256："+r.source_sha256,"hash"));item.append(details);}$("rule-list").append(item);}
  list();if(storageOK)status("当前浏览器有 "+draft.records.length+" 条人工草稿；没有模型输出或审核完成状态。");
})();
