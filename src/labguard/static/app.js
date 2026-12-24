"use strict";
const el = (id) => document.getElementById(id);
const labels = {operation_area: "实验操作区", safety_passage: "安全通道"};
const colors = {operation_area: "#167d83", safety_passage: "#c08330"};
const errors = {
  unsupported_media_type: "只支持 JPEG/PNG 图片，暂不支持视频或其他格式。",
  invalid_image: "图片内容损坏或无法读取，请换一张图片。",
  content_type_mismatch: "文件声明类型与真实图片格式不一致。",
  empty_image: "文件为空。", image_too_large: "文件超过上传大小限制。",
  normalized_image_too_large: "图片重新编码后超过存储大小限制。",
  image_pixel_limit: "图片像素过大，请缩小后上传。",
  image_dimension_limit: "图片单边超过8192像素，请缩小后上传。",
  animated_image_not_supported: "暂不支持动画图片，请使用单张图片。",
  media_not_found: "找不到已上传图片。", media_file_missing: "图片记录存在，但文件已缺失。",
  media_storage_error: "图片登记失败，未保存任务，请重试。",
  media_storage_unavailable: "本地图片目录不可写，请检查磁盘或权限。",
  scene_aspect_ratio_mismatch: "图片比例与固定场景不同，请重新标定区域。",
  scene_calibration_required: "该旧场景还没有完整参考图标定，请先重新标定。",
  scene_calibration_invalid: "场景标定已失效，请重新标定后再使用。",
  scene_revision_conflict: "场景已被更新，请重新加载最新版本，不会覆盖其他人的修改。",
  scene_view_confirmation_required: "请先对照参考图确认机位、视角及画面范围没有变化。",
  "active scene not found": "场景已停用或不存在。",
  "scene not found": "场景不存在。",
};
const state = {media: null, image: null, regions: {}, draft: [], busy: false, capabilities: null, scene: null, referenceReady: false};
const mode = () => el("roi-mode").value;
const bothRegions = () => Boolean(state.regions.operation_area && state.regions.safety_passage && !state.draft.length);
function sameAspect(scene) {
  if (!state.media || !scene) return false;
  const reference = scene.reference_width / scene.reference_height;
  const current = state.media.width / state.media.height;
  return Math.abs(reference - current) <= 0.001 * Math.max(reference, current);
}
function canReuse() {
  return state.scene && state.scene.status === "active" && state.scene.calibration_status === "valid" &&
    state.referenceReady && sameAspect(state.scene) && el("scene-view-confirmed").checked;
}
function modePanels() {
  el("scene-controls").hidden = mode() === "temporary";
  el("calibration-editor").hidden = mode() === "fixed_scene";
  el("new-scene-fields").hidden = mode() !== "temporary";
  el("create-calibration").hidden = mode() !== "temporary";
  el("update-calibration").hidden = mode() !== "recalibrate";
  el("scene-view-wrap").hidden = mode() !== "fixed_scene";
  el("calibration-hint").textContent = mode() === "recalibrate" ?
    "请在本次图片上重新绘制两类区域。保存将以本图作为新参考图，生成新标定版本；旧任务快照不改变。" :
    "本次区域可只保存为任务，也可将当前图片和两类区域保存为一个固定场景。";
}
function message(text, error = false) { el("message").textContent = text; el("message").classList.toggle("error", error); }
async function request(url, options = {}) {
  const response = await fetch(url, options);
  const data = await response.json();
  if (!response.ok) {
    const detail = typeof data.detail === "string" ? data.detail : "字段校验未通过，请检查区域或任务信息。";
    const error = new Error(errors[detail] || detail);
    error.code = detail;
    throw error;
  }
  return data;
}
function controls() {
  const available = Boolean(state.media) && !state.busy;
  const editable = available && mode() !== "fixed_scene";
  for (const id of ["undo-point", "finish-roi", "clear-roi", "roi-type"]) el(id).disabled = !editable;
  el("save-task").disabled = !available || mode() === "recalibrate" || (mode() === "fixed_scene" && !canReuse());
  el("create-calibration").disabled = !editable || !bothRegions();
  el("update-calibration").disabled = !editable || !bothRegions() || !state.scene;
  el("invalidate-scene").disabled = state.busy || !state.scene || state.scene.calibration_status === "invalid";
  for (const id of ["roi-mode", "scene-select", "refresh-scenes", "load-scene", "lookup-button", "task-id", "image-file", "calibrated-by", "scene-name", "camera-id", "invalidation-reason"]) el(id).disabled = state.busy;
  el("scene-view-confirmed").disabled = state.busy || !state.scene || !state.referenceReady || !sameAspect(state.scene) || state.scene.calibration_status !== "valid";
  el("upload-button").disabled = state.busy;
}
function describeRegions() {
  const entries = Object.entries(state.regions).map(([type, points]) => `${labels[type]}：${points.length} 个顶点`);
  el("roi-info").textContent = (entries.length ? entries.join("；") : "尚未保存区域") +
    `。当前未闭合顶点：${state.draft.length} 个。缺少区域的风险将跳过，不表示正常。`;
}
function draw() {
  if (!state.image) return;
  const canvas = el("roi-canvas"), ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  ctx.drawImage(state.image, 0, 0, canvas.width, canvas.height);
  function polygon(type, points, closed) {
    if (!points.length) return;
    ctx.beginPath(); points.forEach(([x, y], i) => i ? ctx.lineTo(x * canvas.width, y * canvas.height) : ctx.moveTo(x * canvas.width, y * canvas.height));
    if (closed) { ctx.closePath(); ctx.fillStyle = colors[type] + "26"; ctx.fill(); }
    ctx.strokeStyle = colors[type]; ctx.lineWidth = 3; ctx.stroke();
    for (const [x, y] of points) { ctx.beginPath(); ctx.arc(x * canvas.width, y * canvas.height, 4, 0, Math.PI * 2); ctx.fillStyle = colors[type]; ctx.fill(); }
  }
  for (const [type, points] of Object.entries(state.regions)) polygon(type, points, true);
  polygon(el("roi-type").value, state.draft, false);
  describeRegions();
  controls();
}

function clearScene() {
  state.scene = null; state.referenceReady = false;
  el("scene-view-confirmed").checked = false;
  el("scene-reference-wrap").hidden = true;
  el("scene-info").textContent = "选择场景后加载其参考图、版本和区域。";
}
function describeScene() {
  const scene = state.scene;
  if (!scene) return;
  const statuses = {valid: "标定有效", invalid: "标定已失效", legacy: "旧场景，需完整标定"};
  el("scene-info").textContent = `${scene.scene_name} · ${statuses[scene.calibration_status] || "未知状态"} · 场景修订号 ${scene.calibration_revision} · 参考尺寸 ${scene.reference_width} × ${scene.reference_height}` +
    (scene.calibration_note ? ` · 说明：${scene.calibration_note}` : "");
}
async function refreshScenes(selected = el("scene-select").value) {
  const scenes = await request("/scenes");
  el("scene-select").replaceChildren(new Option("请选择场景", ""));
  for (const scene of scenes.filter((scene) => scene.status === "active")) {
    const status = scene.calibration_status === "valid" ? "有效" : "需标定";
    el("scene-select").add(new Option(`${scene.scene_name}（${status}，v${scene.calibration_revision}）`, scene.scene_id));
  }
  el("scene-select").value = selected;
}
async function loadScene() {
  clearScene(); state.regions = {}; state.draft = [];
  const id = el("scene-select").value;
  if (!id) { draw(); throw new Error("请先选择一个固定场景。"); }
  const scene = await request("/scenes/" + encodeURIComponent(id) + "/calibration");
  state.scene = scene; describeScene();
  if (scene.reference_media_id) {
    try {
      const reference = await request("/media/images/" + encodeURIComponent(scene.reference_media_id));
      const image = new Image();
      await new Promise((resolve, reject) => { image.onload = resolve; image.onerror = () => reject(new Error("参考图缺失，不能复用场景。")); image.src = reference.preview_url; });
      el("scene-reference").src = reference.preview_url;
      el("scene-reference-wrap").hidden = false; state.referenceReady = true;
    } catch (error) {
      if (mode() === "fixed_scene") { draw(); throw error; }
    }
  }
  if (mode() === "fixed_scene") {
    if (scene.calibration_status !== "valid") { draw(); throw new Error(scene.calibration_status === "legacy" ? errors.scene_calibration_required : errors.scene_calibration_invalid); }
    if (!state.referenceReady) { draw(); throw new Error("场景没有可读取的参考图，请重新标定。"); }
    if (state.media) {
      if (!sameAspect(scene)) { draw(); throw new Error(errors.scene_aspect_ratio_mismatch); }
      for (const roi of scene.rois) state.regions[roi.roi_type] = roi.polygon;
    }
  }
  draw(); controls();
}
el("roi-mode").addEventListener("change", () => {
  clearScene(); state.regions = {}; state.draft = []; modePanels(); draw(); controls();
  message(mode() === "temporary" ? "临时区域只随任务保存，不会修改固定场景。" : "请选择并加载场景。切换模式后需重新加载或绘制未保存的区域。");
});
el("scene-select").addEventListener("change", () => { clearScene(); state.regions = {}; state.draft = []; draw(); controls(); });
el("scene-view-confirmed").addEventListener("change", controls);
el("load-scene").addEventListener("click", async () => {
  if (state.busy) return; state.busy = true; controls();
  try { await loadScene(); message(mode() === "recalibrate" ? "请在本次图片上重新绘制两类区域，再保存新版本。" : "已加载标定。请对照参考图确认本次机位，再保存任务。"); }
  catch (error) { message(error.message, true); }
  finally { state.busy = false; controls(); }
});
el("refresh-scenes").addEventListener("click", async () => {
  if (state.busy) return; state.busy = true; controls();
  try { await refreshScenes(); clearScene(); state.regions = {}; state.draft = []; draw(); message("场景列表已刷新，请重新加载标定。"); }
  catch (error) { message(error.message, true); }
  finally { state.busy = false; controls(); }
});
function calibrationPayload() {
  if (!state.media || !bothRegions()) throw new Error("请先上传图片，并完成操作区和安全通道两类区域。");
  const created_by = el("calibrated-by").value.trim();
  if (!created_by) throw new Error("请填写标定人。");
  return {media_id: state.media.media_id, created_by,
    rois: Object.entries(state.regions).map(([roi_type, polygon]) => ({roi_type, polygon}))};
}
async function saveCalibration(isUpdate) {
  if (state.busy) return;
  let payload;
  try {
    payload = calibrationPayload();
    if (isUpdate) {
      if (!state.scene || mode() !== "recalibrate") throw new Error("请先加载要重新标定的场景。");
      payload.expected_revision = state.scene.calibration_revision;
    } else {
      payload.scene_name = el("scene-name").value.trim(); payload.camera_id = el("camera-id").value.trim() || null;
      if (!payload.scene_name) throw new Error("请填写新场景名称。");
    }
  } catch (error) { return message(error.message, true); }
  state.busy = true; controls();
  try {
    const url = isUpdate ? "/scenes/" + encodeURIComponent(state.scene.scene_id) + "/calibration" : "/scenes/calibrations";
    const scene = await request(url, {method: isUpdate ? "PUT" : "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload)});
    await refreshScenes(scene.scene_id); el("roi-mode").value = "fixed_scene"; modePanels(); await loadScene();
    message(`场景标定已保存，场景修订号 ${scene.calibration_revision}。对照参考图确认后，可复用并保存任务。`);
  } catch (error) { clearScene(); message(error.message, true); }
  finally { state.busy = false; controls(); }
}
el("create-calibration").addEventListener("click", () => saveCalibration(false));
el("update-calibration").addEventListener("click", () => saveCalibration(true));
el("invalidate-scene").addEventListener("click", async () => {
  if (state.busy || !state.scene) return;
  const reason = el("invalidation-reason").value.trim();
  if (!reason) return message("请填写标定失效原因。", true);
  state.busy = true; controls();
  try {
    const scene = await request("/scenes/" + encodeURIComponent(state.scene.scene_id) + "/invalidate", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({expected_revision: state.scene.calibration_revision, reason})});
    state.scene = {...state.scene, ...scene}; state.regions = {}; state.draft = [];
    el("scene-view-confirmed").checked = false; describeScene(); draw(); await refreshScenes(scene.scene_id);
    message("场景标定已失效，不能再复用。请切换到重新标定；旧任务快照保持不变。");
  } catch (error) { clearScene(); message(error.message, true); }
  finally { state.busy = false; controls(); }
});
async function showMedia(media, regions = {}) {
  const image = new Image();
  await new Promise((resolve, reject) => { image.onload = resolve; image.onerror = () => reject(new Error("图片预览无法读取。")); image.src = media.preview_url; });
  state.media = media; state.image = image; state.regions = regions; state.draft = [];
  const canvas = el("roi-canvas");
  canvas.width = Math.min(image.naturalWidth, 1000);
  canvas.height = Math.max(1, Math.round(canvas.width * image.naturalHeight / image.naturalWidth));
  canvas.hidden = false; el("canvas-placeholder").hidden = true;
  el("media-info").textContent = `图片编号：${media.media_id} · ${media.width} × ${media.height} · 已去除元数据并保存为 PNG`;
  draw(); controls();
}
el("upload-form").addEventListener("submit", async (event) => {
  event.preventDefault(); if (state.busy) return;
  const file = el("image-file").files[0]; if (!file) return;
  if (!["image/jpeg", "image/png"].includes(file.type)) return message(errors.unsupported_media_type, true);
  if (state.capabilities && file.size > state.capabilities.max_upload_bytes) return message(errors.image_too_large, true);
  state.busy = true; controls();
  try {
    const media = await request("/media/images", {method: "POST", headers: {"Content-Type": file.type}, body: file});
    await showMedia(media);
    // A different image always revokes the previous manual camera confirmation.
    el("scene-view-confirmed").checked = false;
    el("task-result").hidden = true; el("task-id").value = "";
    if (mode() !== "temporary" && el("scene-select").value) await loadScene();
    message(mode() === "fixed_scene" ? "图片已上传并加载固定区域，请对照参考图确认机位；尚未执行分析。" : mode() === "recalibrate" ? "图片已上传，请在本图上重新绘制两类区域。" : "图片已上传。请绘制区域；尚未执行风险分析。");
  } catch (error) {
    if (["scene_revision_conflict", "scene_calibration_invalid", "scene_calibration_required", "scene_aspect_ratio_mismatch", "media_file_missing"].includes(error.code) && mode() === "fixed_scene") {
      clearScene(); state.regions = {}; state.draft = []; draw();
    }
    message(error.message, true);
  }
  finally { state.busy = false; controls(); }
});
el("roi-canvas").addEventListener("click", (event) => {
  if (!state.media || state.busy || mode() === "fixed_scene") return;
  if (state.draft.length >= 100) return message("一个区域最多100个顶点。", true);
  const rect = event.currentTarget.getBoundingClientRect();
  state.draft.push([Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width)), Math.max(0, Math.min(1, (event.clientY - rect.top) / rect.height))]);
  draw();
});
el("roi-type").addEventListener("change", () => { state.draft = []; draw(); });
el("undo-point").addEventListener("click", () => { state.draft.pop(); draw(); });
el("finish-roi").addEventListener("click", () => {
  if (state.draft.length < 3) return message("至少需要三个不同顶点。", true);
  const area = Math.abs(state.draft.reduce((sum, [x, y], i, points) => { const [x2, y2] = points[(i + 1) % points.length]; return sum + x * y2 - x2 * y; }, 0)) / 2;
  if (area <= 1e-9) return message("区域面积为零，请重新绘制。", true);
  state.regions[el("roi-type").value] = state.draft.map((point) => [...point]); state.draft = []; draw();
  message("区域已闭合。保存任务后才会写入数据库。请使用不交叉的简单多边形。");
});
el("clear-roi").addEventListener("click", () => { delete state.regions[el("roi-type").value]; state.draft = []; draw(); });
function displayTask(task) {
  el("task-result").hidden = false; el("task-id").value = task.task_id;
  el("task-summary").textContent = `任务 ${task.task_id} · 状态：${task.status === "pending" ? "待执行" : task.status} · 模型未接入，暂无风险结论。`;
  if (task.scene_revision !== null && task.scene_revision !== undefined) el("task-summary").textContent += ` 使用场景修订号 ${task.scene_revision}。`;
  const skipped = Object.keys(task.skipped_risks || {});
  if (skipped.length) el("task-summary").textContent += ` 缺少区域，跳过：${skipped.join("、")}。`;
  el("task-json").textContent = JSON.stringify(task, null, 2);
}
el("save-task").addEventListener("click", async () => {
  if (!state.media || state.busy) return;
  if (state.draft.length) return message("当前还有未闭合顶点，请先完成区域或撤销顶点。", true);
  const rois = Object.entries(state.regions).map(([roi_type, polygon]) => ({roi_type, polygon}));
  if (mode() === "recalibrate") return message("请先保存新的场景标定版本。", true);
  if (mode() === "fixed_scene" && !canReuse()) return message("请加载有效场景，并对照参考图确认机位。", true);
  const payload = {task_id: "task-" + crypto.randomUUID(), mode: rois.length ? "temporary_upload" : "no_roi", media_type: "image", media_id: state.media.media_id, temporary_rois: rois};
  if (mode() === "fixed_scene") {
    payload.mode = "fixed_scene"; payload.temporary_rois = []; payload.scene_id = state.scene.scene_id;
    payload.scene_revision = state.scene.calibration_revision; payload.scene_view_confirmed = true;
  }
  state.busy = true; controls();
  try {
    await request("/analysis/validate", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload)});
    displayTask(await request("/analysis/tasks/" + encodeURIComponent(payload.task_id)));
    message("任务已保存，尚未执行风险分析。记下任务编号可重新查询。");
  } catch (error) {
    if (["scene_revision_conflict", "scene_calibration_invalid", "scene_calibration_required", "scene_aspect_ratio_mismatch", "media_file_missing"].includes(error.code) && mode() === "fixed_scene") {
      clearScene(); state.regions = {}; state.draft = []; draw();
    }
    message(error.message, true);
  }
  finally { state.busy = false; controls(); }
});
el("lookup-form").addEventListener("submit", async (event) => {
  event.preventDefault(); if (state.busy) return;
  const id = el("task-id").value.trim(); if (!id) return;
  state.busy = true; controls();
  try {
    const task = await request("/analysis/tasks/" + encodeURIComponent(id));
    el("roi-mode").value = "temporary"; modePanels(); clearScene();
    if (task.media_id) {
      const regions = {};
      for (const roi of task.roi_snapshot || []) regions[roi.roi_type] = roi.polygon;
      await showMedia(await request("/media/images/" + encodeURIComponent(task.media_id)), regions);
    } else {
      state.media = null; state.image = null; state.regions = {}; state.draft = [];
      el("roi-canvas").hidden = true; el("canvas-placeholder").hidden = false;
      el("media-info").textContent = "旧任务没有经过上传校验的图片关联。";
      describeRegions();
    }
    displayTask(task); message(task.media_id ? "已恢复任务创建时的图片与区域快照；未执行分析。保存新任务默认为临时区域，复用固定场景请重新加载当前标定。" : "旧任务没有上传图片关联，仅展示记录。当前画布未恢复。");
  } catch (error) { message(error.message, true); }
  finally { state.busy = false; controls(); }
});
state.busy = true; modePanels(); controls();
Promise.all([
  request("/capabilities").then((data) => { state.capabilities = data; el("limits").textContent = `原始文件及规范化图片最多 ${Math.round(data.max_upload_bytes / 1024 / 1024)} MiB，最多 ${data.max_image_pixels.toLocaleString()} 像素，单边最多 ${data.max_image_side} 像素。`; }),
  refreshScenes(),
]).catch((error) => message(error.message, true)).finally(() => {state.busy = false; controls();});
