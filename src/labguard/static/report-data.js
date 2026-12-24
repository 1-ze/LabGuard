/* Pure parsing and validation; also exercised by Node without a browser. */
(function (root) {
  "use strict";
  const MAX_ROWS = 2500, MAX_TEXT = 4000, MAX_FILE_BYTES = 2 * 1024 * 1024;
  const HEADERS = {
    materials: ["图片编号", "文件名", "素材组", "详情页链接", "作者或发布者", "许可或授权状态", "场景", "可见内容及不确定点", "同源编号", "是否裁剪或转换"],
    rules: ["条款编号", "主题", "原文短摘录", "文件名称", "发布单位", "发布日期或版本", "官网链接及页码或条号", "适用场景", "待确认问题"]
  };
  function emptyProject() { return {schema_version: 1, kind: "labguard_handoff", materials: [], rules: [], notes: ""}; }
  function text(value, field) {
    if (typeof value !== "string" || value.length > MAX_TEXT) throw new Error(`${field}必须为不超过${MAX_TEXT}字的文本。`);
    return value.trim();
  }
  function sourceURL(value) {
    try { const u = new URL(value); return ["http:", "https:"].includes(u.protocol) && !u.username && !u.password ? u.href : null; }
    catch (_) { return null; }
  }
  function validateRows(rows, kind) {
    if (!Array.isArray(rows) || rows.length > MAX_ROWS) throw new Error(`每类最多接收${MAX_ROWS}条记录。`);
    const seen = new Set(), headers = HEADERS[kind];
    return rows.map((row, i) => {
      if (!row || typeof row !== "object" || Array.isArray(row)) throw new Error(`第${i + 1}条不是记录。`);
      const clean = {};
      for (const h of headers) clean[h] = text(row[h] ?? "", h);
      const id = clean[headers[0]];
      if (!id || id.length > 100 || /[\r\n\t]/.test(id)) throw new Error(`第${i + 1}条编号缺失或不合法。`);
      if (seen.has(id.toUpperCase())) throw new Error(`编号重复：${id}。请先在原表中核对，未覆盖任何记录。`);
      seen.add(id.toUpperCase());
      const source = clean[kind === "materials" ? "详情页链接" : "官网链接及页码或条号"];
      if (!source) throw new Error(`编号${id}缺少来源；可写“待补充”，不能留空冒充已核查。`);
      if (kind === "materials" && !clean["文件名"]) throw new Error(`编号${id}缺少文件名。`);
      if (kind === "rules" && !clean["原文短摘录"]) throw new Error(`编号${id}缺少原文短摘录。`);
      return clean;
    });
  }
  function validateProject(project) {
    if (!project || project.kind !== "labguard_handoff" || project.schema_version !== 1) throw new Error("不是受支持的 LabGuard 交接备份（版本1）。");
    return {schema_version: 1, kind: "labguard_handoff", materials: validateRows(project.materials, "materials"), rules: validateRows(project.rules, "rules"), notes: text(project.notes, "备注")};
  }
  function parseCSV(raw) {
    if (typeof raw !== "string" || raw.length > MAX_FILE_BYTES) throw new Error("CSV过大，最多2 MiB。");
    const s = raw.replace(/^\uFEFF/, "");
    if (s.includes("\uFFFD")) throw new Error("文本编码不正确，请另存为 CSV UTF-8 后重试。");
    const rows = []; let row = [], value = "", quoted = false, afterQuote = false;
    function cell() { row.push(value); value = ""; afterQuote = false; }
    function line() { cell(); if (row.some(v => v.trim())) rows.push(row); row = []; if (rows.length > MAX_ROWS + 1) throw new Error("记录数超过限制。"); }
    for (let i = 0; i < s.length; i++) {
      const c = s[i];
      if (quoted) {
        if (c === '"') { if (s[i + 1] === '"') { value += '"'; i++; } else { quoted = false; afterQuote = true; } }
        else value += c;
      } else if (c === ",") cell();
      else if (c === "\n" || c === "\r") { if (c === "\r" && s[i + 1] === "\n") i++; line(); }
      else if (c === '"') { if (value || afterQuote) throw new Error("CSV引号位置错误，请从原表重新导出。"); quoted = true; }
      else { if (afterQuote) throw new Error("CSV引号后有多余文本。"); value += c; }
    }
    if (quoted) throw new Error("CSV引号未闭合，未导入任何记录。");
    if (value || row.length || afterQuote) line();
    return rows;
  }
  function csvRecords(raw, kind) {
    if (!HEADERS[kind]) throw new Error("不支持的表格类型。");
    const rows = parseCSV(raw); if (rows.length < 2) throw new Error("只有列名或空文件，请填写真实材料后导入。");
    const headers = rows[0].map(v => v.trim());
    if (new Set(headers).size !== headers.length) throw new Error("列名重复，请核对来源表。");
    const missing = HEADERS[kind].filter(h => !headers.includes(h));
    if (missing.length) throw new Error(`缺少列：${missing.join("、")}。请下载字段模板核对。`);
    const records = rows.slice(1).map((cells, i) => {
      if (cells.length !== headers.length) throw new Error(`第${i + 2}行列数不一致，请从原表重新导出。`);
      return Object.fromEntries(headers.map((h, j) => [h, cells[j]]));
    });
    return validateRows(records, kind);
  }
  function mergeRows(current, incoming, kind) { return validateRows([...current, ...incoming], kind); }
  const api = {MAX_FILE_BYTES, HEADERS, emptyProject, sourceURL, validateRows, validateProject, parseCSV, csvRecords, mergeRows};
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.LabGuardData = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
