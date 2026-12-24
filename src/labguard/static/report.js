"use strict";
(() => {
  const D = window.LabGuardData, el = id => document.getElementById(id);
  const STORAGE = "labguard.handoff.v1", titles = {overview: "项目总览", progress: "阶段成果", demo: "流程演示", handoff: "资料接收", plan: "分工与计划", resources: "资源与检索"};
  let project = D.emptyProject(), recordKind = "materials", objectURLs = [], toastTimer;
  let storageAvailable = true;
  function toast(message, error = false) {
    el("toast").textContent = message; el("toast").classList.toggle("error", error); el("toast").hidden = false;
    clearTimeout(toastTimer); toastTimer = setTimeout(() => { el("toast").hidden = true; }, error ? 10000 : 6000);
  }
  function persist() {
    try {
      const raw = JSON.stringify(project);
      if (raw.length > D.MAX_FILE_BYTES) throw new Error("草稿已超出本地保存限额");
      localStorage.setItem(STORAGE, raw); storageAvailable = true;
      el("storage-state").textContent = "草稿已保存在当前浏览器（不含图片）。换电脑前请导出交接备份。";
    } catch (_) {
      storageAvailable = false;
      el("storage-state").textContent = "浏览器未能保存草稿，刷新可能丢失。请立即导出交接备份（不含图片）。";
    }
  }
  try {
    const raw = localStorage.getItem(STORAGE);
    if (raw) project = D.validateProject(JSON.parse(raw));
  } catch (_) {
    storageAvailable = false;
    el("storage-state").textContent = "本地草稿无法读取。未覆盖旧记录；请先检查已导出的备份。";
  }
  function node(tag, text, className) { const n = document.createElement(tag); if (text !== undefined) n.textContent = text; if (className) n.className = className; return n; }
  function counts() {
    el("material-count").replaceChildren(document.createTextNode(project.materials.length + " "), node("span", "条 / 待审核"));
    el("rule-count").replaceChildren(document.createTextNode(project.rules.length + " "), node("span", "条 / 待审核"));
  }
  function renderRecords() {
    const box = el("record-table"), records = project[recordKind]; box.replaceChildren();
    document.querySelectorAll("[data-record]").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.record === recordKind)));
    if (!records.length) { box.append(node("p", "尚未导入记录。请使用真实提交材料，不为汇报填造数据。", "empty-state")); return; }
    const headers = recordKind === "materials" ? ["图片编号", "文件名", "详情页链接", "许可或授权状态", "场景", "同源编号"] : ["条款编号", "主题", "原文短摘录", "发布单位", "官网链接及页码或条号", "适用场景"];
    const table = node("table"), head = node("thead"), tr = node("tr");
    for (const h of [...headers, "状态"]) { const th = node("th", h); th.scope = "col"; tr.append(th); }
    head.append(tr); table.append(head); const body = node("tbody");
    for (const record of records) {
      const row = node("tr");
      for (const h of headers) {
        const cell = node("td"), value = record[h] || "未填写";
        const url = h.includes("链接") ? D.sourceURL(value) : null;
        if (url) { const a = node("a", "查看来源 ↗"); a.href = url; a.target = "_blank"; a.rel = "noopener noreferrer"; a.title = value; cell.append(a); }
        else cell.textContent = value;
        row.append(cell);
      }
      row.append(node("td", "待 C 审核")); body.append(row);
    }
    table.append(body); box.append(table);
  }
  function showPage() {
    const name = location.hash.slice(1), page = titles[name] ? name : "overview";
    for (const id of Object.keys(titles)) el(id).hidden = id !== page;
    document.querySelectorAll("[data-page]").forEach(a => { const active = a.dataset.page === page; a.classList.toggle("active", active); if (active) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current"); });
    el("breadcrumb").textContent = "工作空间 / " + titles[page];
    document.title = "LabGuard · " + titles[page]; window.scrollTo(0, 0);
  }
  function download(name, content, type) {
    const url = URL.createObjectURL(new Blob([content], {type})), a = node("a"); a.href = url; a.download = name; document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 2000);
  }
  function template(kind) { download(kind === "materials" ? "A_来源字段模板.csv" : "B_条款字段模板.csv", "\uFEFF" + D.HEADERS[kind].join(",") + "\r\n", "text/csv;charset=utf-8"); }
  async function readText(file) { if (file.size > D.MAX_FILE_BYTES) throw new Error("文件超过2 MiB限制。请拆分材料。"); return file.text(); }
  async function importCSV(input, kind) {
    const file = input.files[0]; if (!file) return;
    try {
      if (!file.name.toLowerCase().endsWith(".csv")) throw new Error("请从WPS / Excel另存为 CSV UTF-8，不要直接修改扩展名。");
      const incoming = D.csvRecords(await readText(file), kind), merged = D.mergeRows(project[kind], incoming, kind);
      if (!storageAvailable && !window.confirm("当前草稿可能未被浏览器保存。继续导入后请立即导出备份。是否继续？")) return;
      project[kind] = merged; persist(); recordKind = kind; counts(); renderRecords(); toast(`已接收${incoming.length}条候选记录；全部待审核，尚未写入正式数据集。`);
    } catch (error) { toast(error.message, true); }
    finally { input.value = ""; }
  }
  function releaseImages() { objectURLs.forEach(URL.revokeObjectURL); objectURLs = []; }
  async function previewImages() {
    const files = [...el("image-files").files];
    try {
      if (files.length > 20) throw new Error("每次最多预览20张，请先选择首批材料。");
      const names = new Set();
      for (const file of files) {
        if (!["image/jpeg", "image/png"].includes(file.type) || file.size > 10 * 1024 * 1024) throw new Error("仅接收单张不超过10 MiB的JPEG / PNG预览。");
        if (names.has(file.name.toLowerCase())) throw new Error("图片文件名重复，请核对原编号，未更换现有预览。"); names.add(file.name.toLowerCase());
      }
      const pending = [], pendingURLs = [];
      try {
        for (const file of files) {
          const url = URL.createObjectURL(file); pendingURLs.push(url); const image = new Image();
          await new Promise((resolve, reject) => { image.onload = resolve; image.onerror = () => reject(new Error(`图片无法预览：${file.name}`)); image.src = url; });
          if (image.naturalWidth > 8192 || image.naturalHeight > 8192 || image.naturalWidth * image.naturalHeight > 16000000) throw new Error(`图片尺寸过大：${file.name}`);
          const f = node("figure"); image.alt = "本地待审核素材 " + file.name; f.append(image, node("figcaption", file.name)); pending.push(f);
        }
      } catch (error) { pendingURLs.forEach(URL.revokeObjectURL); throw error; }
      releaseImages(); objectURLs = pendingURLs; el("image-gallery").replaceChildren(...pending);
      el("image-count").replaceChildren(document.createTextNode(files.length + " "), node("span", "张 / 仅预览"));
      toast("图片仅在内存中预览；没有上传、登记或执行模型分析。刷新前请保留原文件。");
    } catch (error) { toast(error.message, true); }
    finally { el("image-files").value = ""; }
  }
  for (const a of document.querySelectorAll("[data-workbench]")) {
    if (["http:", "https:"].includes(location.protocol)) a.href = "/";
    else a.addEventListener("click", () => toast("工作台需本机服务：请先双击同文件夹中的‘启动完整网站’。离线演示本身无需联网。"));
  }
  el("runtime-label").textContent = location.protocol === "file:" ? "离线演示" : "本机服务";
  window.addEventListener("hashchange", showPage);
  document.querySelectorAll('label[for]').forEach(label => {
    if (el(label.htmlFor)?.type !== "file") return;
    label.tabIndex = 0; label.setAttribute("role", "button");
    label.addEventListener("keydown", event => {
      if (event.key === "Enter" || event.key === " ") { event.preventDefault(); el(label.htmlFor).click(); }
    });
  });
  document.querySelectorAll("[data-risk]").forEach(b => b.addEventListener("click", () => { window.LabGuardDemo.selectCase(b.dataset.risk); location.hash = "demo"; }));
  document.querySelectorAll("[data-record]").forEach(b => b.addEventListener("click", () => { recordKind = b.dataset.record; renderRecords(); }));
  el("presentation").addEventListener("click", () => { const on = document.body.classList.toggle("present"); el("presentation").textContent = on ? "退出演示视图" : "演示视图"; el("presentation").setAttribute("aria-pressed", String(on)); toast(on ? "演示视图已开启；可通过顶部按钮退出。" : "已恢复工作空间视图。"); });
  el("template-a").addEventListener("click", () => template("materials")); el("template-b").addEventListener("click", () => template("rules"));
  el("material-file").addEventListener("change", event => importCSV(event.target, "materials")); el("rule-file").addEventListener("change", event => importCSV(event.target, "rules"));
  el("image-files").addEventListener("change", previewImages);
  el("handoff-notes").value = project.notes;
  el("handoff-notes").addEventListener("input", () => { project.notes = el("handoff-notes").value; persist(); });
  el("export-handoff").addEventListener("click", () => { download("LabGuard_交接草稿_待审核.json", JSON.stringify(project, null, 2), "application/json;charset=utf-8"); toast("已导出待审核清单和备注，不包含原图、模型结果或正式验收结论。"); });
  el("restore-file").addEventListener("change", async event => {
    const input = event.target, file = input.files[0]; if (!file) return;
    try {
      let parsed; try { parsed = JSON.parse(await readText(file)); } catch (_) { throw new Error("备份不是有效JSON；当前草稿未改变。"); }
      const next = D.validateProject(parsed);
      if ((project.materials.length || project.rules.length || project.notes) && !window.confirm("恢复将替换当前浏览器中的清单与备注。请先导出当前草稿。确认替换？（不影响原图和业务数据库）")) return;
      project = next; el("handoff-notes").value = project.notes; persist(); counts(); renderRecords(); toast("交接草稿已恢复。原图需重新选择；所有记录仍为待审核。");
    } catch (error) { toast(error.message, true); }
    finally { input.value = ""; }
  });
  window.addEventListener("pagehide", event => { if (!event.persisted) releaseImages(); });
  window.LabGuardUI = {toast, download};
  counts(); renderRecords(); showPage();
})();
