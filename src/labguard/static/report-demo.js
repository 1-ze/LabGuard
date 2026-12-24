"use strict";
(() => {
  const C = window.LabGuardDemoCore, UI = window.LabGuardUI, el = id => document.getElementById(id), NS = "http://www.w3.org/2000/svg";
  const names = {operation_area: "实验操作区", safety_passage: "安全通道"}, colors = {operation_area: "#386a95", safety_passage: "#b58a45"};
  let state = C.fresh(), drawing = false, busy = false, customURL = null;
  const wrap = el("lab-scene").parentElement, base = el("lab-scene");
  base.classList.add("builtin-scene"); el("roi-layer").style.display = "none";
  const image = document.createElement("img"); image.alt = "本次演示自有图片，仅本地预览"; image.className = "custom-scene"; wrap.append(image);
  const placeholder = document.createElement("p"); placeholder.className = "demo-placeholder"; placeholder.textContent = "先载入内置示例，或选择有权使用的自有图片"; wrap.append(placeholder);
  const overlay = document.createElementNS(NS, "svg"); overlay.setAttribute("viewBox", "0 0 1000 1000"); overlay.setAttribute("preserveAspectRatio", "none"); overlay.classList.add("roi-overlay"); overlay.setAttribute("role", "img"); overlay.setAttribute("aria-label", "演示区域画布：重画时点击至少三个顶点，再用闭合区域按钮保存"); overlay.tabIndex = 0; wrap.append(overlay);
  function svg(tag, attrs) { const n=document.createElementNS(NS,tag); for (const [k,v] of Object.entries(attrs)) n.setAttribute(k,v); return n; }
  function releaseCustom() { if (customURL) { URL.revokeObjectURL(customURL); customURL=null; } image.removeAttribute("src"); }
  function selectCase(id) { if (busy) return; releaseCustom(); state=C.fresh(id); drawing=false; el("show-roi").checked=true; render(); }
  function restore() { if (busy) return; releaseCustom(); state=C.loadBuiltin(state); drawing=false; el("show-roi").checked=true; render(); UI.toast("已恢复内置图片和默认区域。请重新核对，再继续演示。"); }
  function drawRegions() {
    overlay.replaceChildren();
    for (const [type, points] of Object.entries(state.regions)) {
      overlay.append(svg("polygon", {points: points.map(p=>p.map(n=>n*1000).join(",")).join(" "), fill:colors[type]+"16", stroke:colors[type], "stroke-width":2, "vector-effect":"non-scaling-stroke", "stroke-dasharray":"7 5"}));
    }
    if (state.draft.length) {
      overlay.append(svg("polyline", {points: state.draft.map(p=>p.map(n=>n*1000).join(",")).join(" "), fill:"none", stroke:colors[el("demo-roi-type").value], "stroke-width":3, "vector-effect":"non-scaling-stroke"}));
      for (const [x,y] of state.draft) overlay.append(svg("circle", {cx:x*1000,cy:y*1000,r:5,fill:colors[el("demo-roi-type").value]}));
    }
    overlay.style.visibility = el("show-roi").checked ? "visible" : "hidden";
    overlay.classList.toggle("drawing", drawing && state.step===1);
  }
  function updateBase() {
    const c=C.CASES[state.caseId], [x,y,w,h]=c.box;
    for (const [k,v] of Object.entries({x,y,width:w,height:h})) el("focus-box").setAttribute(k,v);
    const tx=Math.min(x,682); el("focus-title-bg").setAttribute("x",tx); el("focus-title-bg").setAttribute("y",y-28);
    el("focus-label").setAttribute("x",tx+10); el("focus-label").setAttribute("y",y-8); el("focus-label").textContent=state.caseId+" 人工讲解标记";
    for (const [id,risk] of [["person-coat","R1"],["smoke-object","R2"],["box-object","R3"],["person-phone","R4"]]) el(id).style.opacity=risk===state.caseId ? "1" : ".2";
    el("focus-mark").style.display=state.source==="builtin" && !state.dirty ? "" : "none";
    base.style.display=state.source==="builtin" ? "block" : "none";
    image.style.display=state.source==="custom" ? "block" : "none";
    placeholder.hidden=state.source!=="none";
    wrap.style.aspectRatio=state.source==="custom" ? `${image.naturalWidth} / ${image.naturalHeight}` : "900 / 560";
    overlay.style.display=state.source==="none" ? "none" : "block";
    document.querySelector(".scene-toolbar>span").textContent=state.source==="custom" ? "自有图片 / 本地预览 / 未执行分析" : "教学实验室 / 人工绘制示意图";
  }
  function reportScene() {
    const clone=wrap.cloneNode(true); clone.classList.add("report-picture");
    clone.querySelectorAll(".demo-placeholder").forEach(n=>n.remove());
    const ids=new Map(); clone.querySelectorAll("[id]").forEach(n=>{ const old=n.id, next="printed-"+old; ids.set(old,next); n.id=next; });
    clone.querySelectorAll("*").forEach(n=>{
      for (const attr of [...n.attributes]) {
        let value=attr.value;
        for (const [old,next] of ids) value=value.split(`url(#${old})`).join(`url(#${next})`);
        if (["aria-labelledby","aria-describedby"].includes(attr.name)) value=value.split(/\s+/).map(id=>ids.get(id)||id).join(" ");
        if (value!==attr.value) n.setAttribute(attr.name,value);
      }
      n.removeAttribute("tabindex");
    });
    const clonedOverlay=clone.querySelector(".roi-overlay"); clonedOverlay.style.visibility="visible"; clonedOverlay.classList.remove("drawing"); clonedOverlay.setAttribute("aria-label","本次人工标定区域，仅作报告展示");
    el("report-scene").replaceChildren(clone);
  }
  function renderReport() {
    const data=C.reportContent(state);
    el("report-title").textContent=data.title; el("report-label").textContent=data.label;
    el("report-source").textContent=`来源：${state.sourceName} · 仅供本次演示，不作为业务任务或正式数据。`;
    for (const key of ["observation","evidence","boundary","conclusion","rule","model"]) el("report-"+key).textContent=data[key];
    el("report-regions").textContent=Object.entries(state.regions).map(([k,v])=>`${names[k]}：${v.length}个顶点`).join("；")+"。人工区域仅用于演示。";
    el("review-result").textContent=data.review;
    document.querySelectorAll("[data-review]").forEach(b=>b.setAttribute("aria-pressed",String(b.dataset.review===state.review)));
    reportScene();
  }
  function render() {
    document.querySelectorAll("[data-case]").forEach(b=>{ b.setAttribute("aria-pressed",String(b.dataset.case===state.caseId)); b.disabled=busy; });
    document.querySelectorAll("[data-step]").forEach(b=>{ const n=Number(b.dataset.step); b.disabled=busy || !C.canVisit(state,n); if (n===state.step) b.setAttribute("aria-current","step"); else b.removeAttribute("aria-current"); });
    el("step-input").hidden=state.step!==0; el("step-regions").hidden=state.step!==1; el("step-evidence").hidden=state.step!==2;
    el("demo-helper").hidden=state.step===2; el("demo-report").hidden=state.step!==3;
    el("lab-scene").closest(".demo-grid").hidden=state.step===3;
    el("load-example").disabled=busy; el("demo-reset").disabled=busy; el("demo-image-file").disabled=busy;
    document.querySelector('label[for="demo-image-file"]').setAttribute("aria-disabled",String(busy));
    const sourceText=state.source==="none" ? "尚未载入图片。请选择内置示例或自有图片。" : state.source==="builtin" && !state.dirty ? "内置示意场景与默认区域：可展示预写示例报告，非模型输出。" : "已更换图片或编辑区域：仅展示报告模板，不套用内置案例结论。";
    el("demo-source-state").textContent=busy ? "正在读取本地图片…" : sourceText;
    el("demo-source-state").classList.toggle("template-state",state.source!=="none" && C.reportMode(state)==="template" && state.dirty);
    el("demo-region-confirmed").checked=state.confirmed; el("demo-region-confirmed").disabled=!C.regionsReady(state) || drawing || busy;
    el("step-regions").querySelector("p").textContent=state.source==="custom" ? "自有图片没有默认区域。请分别绘制操作区与安全通道；最后只展示无风险结论的报告模板。" : "默认区域为讲解用人工设置。可直接核对；也可重画，但修改后只能查看报告模板。";
    el("demo-roi-info").textContent=(Object.entries(state.regions).map(([k,v])=>`${names[k]}：${v.length}个顶点`).join("；") || "尚未绘制区域")+`。当前未闭合顶点：${state.draft.length}。`+(drawing ? "点击图片添加顶点，至少三个后闭合。" : state.source==="custom" ? "请为两类区域分别点击开始重画。" : "默认区域可直接核对；需要重画时点击开始重画。");
    for (const id of ["demo-draw","demo-roi-type","demo-clear"]) el(id).disabled=busy || state.source==="none";
    el("demo-undo").disabled=busy || !state.draft.length; el("demo-close").disabled=busy || state.draft.length<3;
    el("demo-draw").textContent=drawing ? "正在重画当前类型" : "开始重画";
    el("demo-prev").disabled=busy || state.step===0; el("demo-next").disabled=busy || state.step===3 || !C.canVisit(state,state.step+1);
    el("demo-next").textContent=["下一步：核对区域","下一步：阅读证据","下一步：查看报告","已到报告页"][state.step];
    el("demo-step-count").textContent=`第 ${state.step+1} / 4 步`;
    el("print-report").hidden=state.step!==3; el("export-demo").hidden=state.step!==3;
    const content=C.reportContent(state), sample=content.mode==="sample";
    el("case-kicker").textContent=sample ? state.caseId+" / 人工示意证据链" : "自选画面 / 证据字段模板";
    el("case-title").textContent=sample ? C.CASES[state.caseId].title : "本图未执行模型分析";
    el("case-observation").textContent=content.observation; el("case-evidence").textContent=content.evidence; el("case-boundary").textContent=content.boundary;
    updateBase(); drawRegions(); if (state.step===3) renderReport();
  }
  function visit(step) { try { state=C.visit(state,step); drawing=false; render(); document.querySelector(".demo-stepper").scrollIntoView({block:"start"}); } catch(error) { UI.toast(error.message,true); } }
  document.querySelectorAll("[data-step]").forEach(b=>b.addEventListener("click",()=>visit(Number(b.dataset.step))));
  document.querySelectorAll("[data-case]").forEach(b=>b.addEventListener("click",()=>selectCase(b.dataset.case)));
  el("load-example").addEventListener("click",restore); el("demo-reset").addEventListener("click",restore);
  el("demo-prev").addEventListener("click",()=>visit(state.step-1)); el("demo-next").addEventListener("click",()=>visit(state.step+1));
  el("show-roi").addEventListener("change",drawRegions);
  el("demo-region-confirmed").addEventListener("change",()=>{ state={...state,confirmed:el("demo-region-confirmed").checked,evidenceVisited:false,review:""}; render(); });
  el("demo-draw").addEventListener("click",()=>{ if (busy) return; state=C.edited({...state,draft:[]}); drawing=true; el("show-roi").checked=true; render(); UI.toast("进入重画模式。此后只显示报告模板；恢复默认示例才能重新展示预写案例。"); });
  overlay.addEventListener("click",event=>{
    if (!drawing || state.step!==1 || busy) return;
    if (state.draft.length>=100) return UI.toast("一个区域最多100个顶点。",true);
    const rect=overlay.getBoundingClientRect();
    state=C.edited({...state,draft:[...state.draft,[Math.max(0,Math.min(1,(event.clientX-rect.left)/rect.width)),Math.max(0,Math.min(1,(event.clientY-rect.top)/rect.height))]]}); render();
  });
  el("demo-undo").addEventListener("click",()=>{ state=C.edited({...state,draft:state.draft.slice(0,-1)}); render(); });
  el("demo-close").addEventListener("click",()=>{
    if (!C.validPolygon(state.draft)) return UI.toast("请绘制至少三个不同顶点、非零面积且不自交的区域。",true);
    state=C.edited({...state,regions:{...state.regions,[el("demo-roi-type").value]:state.draft.map(p=>[...p])},draft:[]}); drawing=false; render();
  });
  el("demo-clear").addEventListener("click",()=>{ const regions={...state.regions}; delete regions[el("demo-roi-type").value]; state=C.edited({...state,regions,draft:[]}); drawing=false; render(); });
  el("demo-roi-type").addEventListener("change",()=>{ if (state.draft.length) { state={...state,draft:[]}; UI.toast("已取消当前未闭合顶点，切换到另一类区域。请点击开始重画。"); } drawing=false; render(); });
  el("demo-image-file").addEventListener("change",async event=>{
    const input=event.target,file=input.files[0]; if (!file || busy) return;
    busy=true; render(); let url;
    try {
      if (!["image/jpeg","image/png"].includes(file.type) || file.size>10*1024*1024) throw new Error("仅支持单张不超过10 MiB的JPEG / PNG图片。");
      url=URL.createObjectURL(file); const candidate=new Image();
      await new Promise((resolve,reject)=>{ candidate.onload=resolve; candidate.onerror=()=>reject(new Error("图片无法读取，请更换文件。")); candidate.src=url; });
      if (candidate.naturalWidth>8192 || candidate.naturalHeight>8192 || candidate.naturalWidth*candidate.naturalHeight>16000000) throw new Error("图片过大：最多1600万像素，单边最多8192。");
      releaseCustom(); customURL=url; image.src=url; await image.decode(); url=null;
      state=C.loadCustom(state,file.name); drawing=false; UI.toast("图片只在本页预览。请绘制两类区域；不会生成本图风险结论。");
    } catch(error) { if (url) URL.revokeObjectURL(url); UI.toast(error.message,true); }
    finally { busy=false; input.value=""; render(); }
  });
  document.querySelectorAll("[data-review]").forEach(b=>b.addEventListener("click",()=>{ state={...state,review:b.dataset.review}; renderReport(); }));
  el("export-demo").addEventListener("click",()=>{
    const r=C.reportContent(state);
    UI.download("LabGuard_演示报告说明_非模型输出.txt",[r.label,r.title,"来源："+state.sourceName,r.observation,r.evidence,r.boundary,r.conclusion,r.rule,r.model,r.review,"仅供展示，不作为真实安全结论。"].join("\n\n"),"text/plain;charset=utf-8");
  });
  el("print-report").addEventListener("click",()=>{
    if (state.step!==3 || !C.canVisit(state,3)) return;
    renderReport();
    requestAnimationFrame(()=>{
      if (state.step!==3 || !C.canVisit(state,3)) return;
      document.body.classList.add("printing-report");
      try { window.print(); } catch (_) { document.body.classList.remove("printing-report"); UI.toast("浏览器未能打开打印。请用本机Chrome或Edge重试。",true); }
    });
  });
  window.addEventListener("afterprint",()=>document.body.classList.remove("printing-report"));
  window.addEventListener("hashchange",()=>document.body.classList.remove("printing-report"));
  window.addEventListener("pagehide",event=>{ if (!event.persisted) releaseCustom(); });
  window.LabGuardDemo={selectCase}; render();
})();
