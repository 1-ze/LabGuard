"use strict";
(() => {
  const data=window.LabGuardPilot, D=window.LabGuardData, el=id=>document.getElementById(id), offline=location.protocol==="file:";
  const node=(tag,text,cls)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n;};
  function link(label,url){const safe=D.sourceURL(url),n=node(safe?"a":"span",label);if(safe){n.href=safe;n.target="_blank";n.rel="noopener noreferrer";}return n;}
  if (!data) { el("reference-search-status").textContent="资源清单未载入，请保留完整网站文件夹。"; return; }
  if(offline)document.querySelectorAll("[data-workbench]").forEach(a=>{a.href="http://127.0.0.1:8020/";a.target="_blank";a.rel="noopener";a.addEventListener("click",event=>{event.stopImmediatePropagation();window.LabGuardUI.toast("本独立入口需先双击‘启动资源与检索.cmd’。原网站启动入口未修改。");},true);});
  document.querySelectorAll(".team-grid .waiting").forEach(n=>{if(n.textContent==="等待实际提交")n.textContent="正式资料待验收";});
  el("pilot-photo-count").textContent=data.visuals.length;
  el("pilot-doc-count").textContent=data.source_status.filter(s=>s.status==="downloaded").length;
  el("pilot-clause-count").textContent=data.clauses.length;
  for(const text of data.gaps)el("pilot-gaps").append(node("li",text));
  for(const item of data.visuals){
    const card=node("article",undefined,"pilot-photo"),image=node("img");
    image.src=offline?"pilot-images/"+item.id+".png":item.image_url;image.loading="lazy";image.alt=item.id+" 辅助素材："+item.group;
    card.append(image,node("h3",item.id+" · "+item.group),node("p",item.visual_review.observation));
    card.append(node("p",item.visual_review.limitations,"muted"),node("p","作者："+item.author,"muted"));
    const sources=node("p",undefined,"pilot-source-links");sources.append(link("原始文件页面",item.source_page),document.createTextNode(" · "),link(item.license,item.license_url));card.append(sources,node("p","改动："+item.changes,"muted"));el("pilot-gallery").append(card);
  }
  function clauseCard(c){
    const card=node("article",undefined,"reference-result");card.append(node("h3",c.id+" · "+c.title),node("blockquote",c.excerpt),node("p",c.summary));
    card.append(node("p","适用条件："+c.condition,"reference-condition"),node("p",c.publisher+" / "+c.document_date+" / "+c.locator,"muted"));
    card.append(link("核对原始网页 ↗",c.source_url));const details=node("details"),summary=node("summary","来源核验信息");details.append(summary,node("p","来源快照SHA-256："+c.source_sha256,"source-hash"),node("p","摘录与本地来源已核对；目标场景适用性和现行版本仍待审核。","muted"));card.append(details);return card;
  }
  for(const clause of data.clauses)el("pilot-clause-list").append(clauseCard(clause));
  let busy=false;
  function invalidateSearch(){if(busy)return;el("reference-results").replaceChildren();el("reference-search-status").textContent="查询条件已改变，请重新检索；不会沿用旧范围的结果。";}
  el("reference-query").addEventListener("input",invalidateSearch);el("reference-scope").addEventListener("change",invalidateSearch);
  function controls(){for(const id of ["reference-query","reference-scope","reference-search-button"])el(id).disabled=offline||busy;document.querySelectorAll("[data-reference-query]").forEach(b=>b.disabled=offline||busy);}
  el("reference-search-status").textContent=offline?"离线版可查看本批资源和摘录。真实检索接口需先双击‘启动完整网站.cmd’，再进入本页面。":"请选择资料范围后检索。每条结果都保留适用条件，不自动跨学院采用。";
  el("reference-search-form").addEventListener("submit",async event=>{
    event.preventDefault();if(offline||busy)return;const q=el("reference-query").value.trim(),scope=el("reference-scope").value;if(!q)return;
    busy=true;controls();el("reference-results").replaceChildren();el("reference-search-status").textContent="正在检索本地参考语料…";
    const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),12000);
    try{
      const response=await fetch("/knowledge/search?"+new URLSearchParams({q,scope,limit:"3"}),{signal:controller.signal,cache:"no-store"});
      if(!response.ok)throw new Error(response.status===404?"当前服务未加载新接口，请重新启动完整网站。":"本地参考检索暂不可用，请查看项目记录。");
      const result=await response.json();el("reference-search-status").textContent=result.reason;
      for(const clause of result.results)el("reference-results").append(clauseCard(clause));
      if(!result.results.length)el("reference-results").append(node("p","未返回参考摘录。缺失依据不等于场景安全，也不生成替代规定。","empty-state"));
    }catch(error){el("reference-search-status").textContent=error.name==="AbortError"?"检索超时，请确认完整网站服务仍在本机运行。":error.message;}
    finally{clearTimeout(timer);busy=false;controls();}
  });
  document.querySelectorAll("[data-reference-query]").forEach(button=>button.addEventListener("click",()=>{el("reference-query").value=button.dataset.referenceQuery;el("reference-scope").value=button.dataset.referenceScope;el("reference-search-form").requestSubmit();}));
  controls();
})();
