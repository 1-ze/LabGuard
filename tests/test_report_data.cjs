"use strict";
const assert = require("node:assert/strict");
const D = require("../src/labguard/static/report-data.js");
let checks = 0;
function test(name, action) { action(); checks++; process.stdout.write("PASS " + name + "\n"); }
function csvRow(kind, values = {}) { return Object.fromEntries(D.HEADERS[kind].map(h => [h, values[h] || "待补充"])); }
function encode(row, headers) { return headers.map(h => '"' + row[h].replaceAll('"', '""') + '"').join(","); }
const a = csvRow("materials", {"图片编号": "A001", "文件名": "A001.png", "详情页链接": "https://example.org/data", "许可或授权状态": "待审核"});
const b = csvRow("rules", {"条款编号": "B001", "原文短摘录": "测试用摘录，不是正式规范", "官网链接及页码或条号": "https://example.org/rules 第2页"});
test("empty state has no invented records", () => assert.deepEqual(D.emptyProject().materials, []));
test("plain CSV and BOM", () => assert.deepEqual(D.parseCSV("\uFEFF编号,主题\r\nA001,示例\r\n"), [["编号", "主题"], ["A001", "示例"]]));
test("quoted commas, multiline, escaped quotes", () => assert.deepEqual(D.parseCSV('a,b\n"x,y","line1\nline2 ""quoted"""'), [["a", "b"], ["x,y", 'line1\nline2 "quoted"']]));
test("unclosed quote rejects", () => assert.throws(() => D.parseCSV('a,b\n"broken,b'), /未闭合/));
test("unquoted quote rejects", () => assert.throws(() => D.parseCSV('a,b\na"b,c'), /引号位置/));
test("bad text after quote rejects", () => assert.throws(() => D.parseCSV('a,b\n"x"bad,c'), /多余/));
test("bad encoding rejects", () => assert.throws(() => D.parseCSV('a,\uFFFD'), /编码/));
test("header-only template cannot count as data", () => assert.throws(() => D.csvRecords(D.HEADERS.materials.join(","), "materials"), /空文件/));
test("materials import", () => assert.deepEqual(D.csvRecords(D.HEADERS.materials.join(",") + "\n" + encode(a, D.HEADERS.materials), "materials"), [a]));
test("rules import", () => assert.deepEqual(D.csvRecords(D.HEADERS.rules.join(",") + "\n" + encode(b, D.HEADERS.rules), "rules"), [b]));
test("missing columns reject", () => assert.throws(() => D.csvRecords("图片编号,文件名\nA1,x.png", "materials"), /缺少列/));
test("wrong row width rejects", () => assert.throws(() => D.csvRecords(D.HEADERS.materials.join(",") + "\nA1,x", "materials"), /列数/));
test("duplicate identifiers cannot inflate counts", () => assert.throws(() => D.mergeRows([a], [a], "materials"), /重复/));
test("duplicates case insensitive", () => assert.throws(() => D.validateRows([a, {...a, "图片编号": "a001"}], "materials"), /重复/));
test("missing source rejects", () => assert.throws(() => D.validateRows([{...a, "详情页链接": ""}], "materials"), /缺少来源/));
test("missing rule excerpt rejects", () => assert.throws(() => D.validateRows([{...b, "原文短摘录": ""}], "rules"), /缺少原文/));
test("unsafe source is never clickable", () => { assert.equal(D.sourceURL("javascript:alert(1)"), null); assert.equal(D.sourceURL("data:text/html,x"), null); assert.equal(D.sourceURL("https://u:p@example.org"), null); });
test("normal web source allowed", () => assert.equal(D.sourceURL("https://example.org/a"), "https://example.org/a"));
test("invalid backup schema rejects", () => assert.throws(() => D.validateProject({schema_version: 2, kind: "labguard_handoff"}), /不支持|不是受支持/));
test("backup round trip preserves pending data only", () => {
  const p = {...D.emptyProject(), materials: [a], rules: [b], notes: "测试草稿"};
  assert.deepEqual(D.validateProject(JSON.parse(JSON.stringify(p))), p);
  assert.equal("events" in D.validateProject({...p, events: [{decision: "safe"}]}), false);
});
test("html-like text stays plain data", () => assert.equal(D.validateRows([{...a, "场景": '<img src=x onerror="alert(1)">'}], "materials")[0]["场景"], '<img src=x onerror="alert(1)">'));
test("size guard", () => assert.throws(() => D.parseCSV("x".repeat(D.MAX_FILE_BYTES + 1)), /过大/));
test("row limit", () => assert.throws(() => D.validateRows(Array(2501).fill(a), "materials"), /最多/));
test("field limit", () => assert.throws(() => D.validateRows([{...a, "场景": "x".repeat(4001)}], "materials"), /不超过/));
process.stdout.write(`${checks} checks passed\n`);
