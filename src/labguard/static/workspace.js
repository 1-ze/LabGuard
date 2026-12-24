"use strict";

const $ = (id) => document.getElementById(id);
const regionNames = { operation_area: "实验操作区", safety_passage: "安全通道" };
const regionColors = { operation_area: "#32cfad", safety_passage: "#ffc968" };
const riskNames = { R1: "实验服穿着", R2: "可见烟雾", R3: "通道遮挡", R4: "操作区手机" };
const riskIds = Object.keys(riskNames);
const statusNames = { pending: "等待分析", running: "正在分析", completed: "分析完成", failed: "分析失败" };
const decisions = { confirmed: "确认风险", excluded: "排除风险", uncertain: "待继续核查" };
const aiErrors = {
  invalid_api_url: "DeepSeek 接口地址配置无效，请检查服务配置。",
  invalid_api_key: "DeepSeek API 密钥格式无效，请检查服务配置。",
  upstream_auth_failed: "DeepSeek 未通过身份校验，请检查本机服务的 API 密钥。",
  upstream_insufficient_balance: "DeepSeek 调用余额不足，请检查账户。",
  upstream_rate_limited: "DeepSeek 请求过于频繁，请稍后重试。",
  upstream_http_error: "DeepSeek 暂时无法处理请求，请稍后重试。",
  upstream_timeout: "DeepSeek 请求超时，请稍后重试。",
  upstream_unreachable: "无法连接 DeepSeek，请检查网络后重试。",
  invalid_ai_response: "DeepSeek 返回的建议未通过格式或证据编号校验，请重试。"
};

const aiValidationErrors = {
  truncated_content: "模型回复被截断，未收到完整建议。",
  invalid_json: "模型回复无法解析为 JSON。",
  invalid_schema: "模型回复的字段不符合要求。",
  invalid_evidence_ids: "模型回复引用了无效或重复的证据编号。",
  invalid_reference_ids: "模型回复引用了无效或重复的条款编号。",
  empty_content: "模型返回了空建议。"
};
const observationStates = {
  candidate: "风险候选", positive: "风险候选", uncertain: "待核查",
  clear: "对照线索", negative: "对照线索", context: "场景线索", normal: "对照线索",
  suspected: "疑似风险", human_review: "待核查", confirmed: "已确认"
};
const errors = {
  invalid_image: "图片损坏或无法读取，请重新选择 JPEG 或 PNG。",
  empty_image: "图片为空，请重新选择。",
  invalid_media_id: "素材编号无效，请重新上传。",
  empty_video: "视频为空，请重新选择。",
  image_too_large: "图片超过上传大小上限，请缩小后重新上传。",
  video_too_large: "视频超过上传大小上限，请裁剪或压缩后重新上传。",
  video_too_long: "视频超过时长上限，请裁剪后重新上传。",
  video_duration_limit: "视频超过时长上限，请裁剪后重新上传。",
  video_dimension_limit: "视频尺寸超出限制，请缩小后重新上传。",
  video_resolution_limit: "视频尺寸超出限制，请缩小后重新上传。",
  invalid_video: "视频损坏或无法读取，请重新导出 MP4。",
  unsupported_video_codec: "视频编码不受支持，请导出为 H.264 MP4。",
  video_decode_failed: "视频解码失败，请重新导出 H.264 MP4 或更换文件。",
  invalid_mp4: "文件不是可读取的 MP4，请重新导出。",
  video_stream_missing: "文件没有可用的视频画面，请重新导出。",
  video_duration_unknown: "无法确认视频时长，请重新导出 MP4。",
  video_rotation_unsupported: "请将旋转写入实际画面后重新导出。",
  video_no_timestamped_frames: "未找到带有时间戳的可读视频帧，请重新导出。",
  video_frame_dimensions_changed: "片段内的画面尺寸有变化，请统一分辨率后重新导出。",
  video_decode_incomplete: "视频未能完整解码，请重新导出。",
  video_frame_limit: "视频帧数超限，请降低帧率或裁短视频。",
  video_decoder_unavailable: "本机缺少视频解码依赖，请重新运行初始化脚本。",
  analysis_already_queued_or_finished: "任务已进入队列或已经完成，请刷新任务。",
  uploaded_media_required: "这条旧任务缺少关联素材，请重新上传。",
  media_integrity_mismatch: "已保存的素材发生变化，请重新上传源文件。",
  video_probe_failed: "无法读取视频属性，请重新导出 MP4。",
  video_runtime_unavailable: "本机视频解码环境不可用，请运行初始化脚本后重试。",
  unsupported_media_type: "只支持 JPEG、PNG 图片和 MP4 短视频。",
  content_type_mismatch: "文件扩展名与真实格式不一致，请重新导出源文件。",
  image_pixel_limit: "图片像素数超限，请缩小尺寸。",
  image_dimension_limit: "图片单边尺寸超限，请缩小尺寸。",
  animated_image_not_supported: "暂不支持动画图片，请使用单张图片。",
  media_not_found: "找不到已上传素材，请重新上传。",
  media_type_mismatch: "素材类型与任务不一致，请重新上传。",
  media_file_missing: "素材已缺失，请重新上传。",
  media_storage_error: "素材登记失败，请重试。",
  media_storage_unavailable: "本地素材目录不可写，请检查磁盘或权限。",
  scene_aspect_ratio_mismatch: "素材与参考图比例不同，请在当前素材上重新划区。",
  scene_calibration_required: "该场景缺少完整标定，请先在当前素材上重新划区。",
  scene_calibration_invalid: "固定场景标定已失效，请更新标定。",
  scene_revision_conflict: "场景标定已更新，请重新选择场景并对照参考图。",
  scene_view_confirmation_required: "请对照参考图，确认机位、视角和画面范围一致。",
  object_runtime_not_configured: "本地模型尚未配置，请运行初始化脚本后重试。",
  object_runtime_unavailable: "本地推理环境不可用，请运行初始化脚本后重试。",
  object_inference_failed: "本地模型推理失败，请检查模型和运行环境后重试。",
  object_inference_timeout: "本地模型推理超时，请重试或使用更短的视频。",
  analysis_interrupted: "分析被服务中断，请重试任务。",
  local_analysis_failed: "本地分析未能完成，请重试或缩短视频。反复失败时可查看服务日志。",
  task_interrupted: "分析被服务中断，请重试任务。",
  task_not_found: "找不到该任务，请核对编号。",
  "analysis task not found": "找不到该任务，请核对编号。",
  "scene not found": "找不到该场景，请刷新场景列表。",
  review_revision_conflict: "该任务的复核记录已在其他页面保存，请刷新后核对最新意见。",
  ai_review_in_progress: "此任务已有一次 DeepSeek 请求在进行，请稍后刷新任务。",
  task_not_completed: "本地分析完成后才能请求 DeepSeek 建议。",
  review_conflict: "该任务的复核记录已在其他页面保存，请刷新后核对最新意见。"
};
const ruleLabels = {
  sampling_hz: "采样率（帧/秒）", sample_hz: "采样率（帧/秒）",
  min_duration_seconds: "最小持续时间（秒）", max_gap_seconds: "允许缺帧间隔（秒）",
  label: "规则名称", version: "规则版本", rules_version: "规则版本",
  sample_interval_seconds: "采样间隔（秒）", missing_frame_policy: "缺帧处理",
  score_threshold: "目标置信阈值", min_samples: "最少观察帧数"
};
const state = {
  page: "new", capabilities: null, media: null, mediaType: null,
  scenes: [], scene: null, sceneLoading: false, regions: {}, draft: [],
  editorReady: false, busy: false, taskRequest: 0, sceneRequest: 0, pollTimer: null,
  task: null, riskFilter: null, selectedEvent: null, frameIndex: 0,
  review: null, reviewSaving: false, reviewDirty: false, aiReviews: new Map()
};

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function note(text, error = false) {
  const el = $("notice");
  el.textContent = text;
  el.hidden = !text;
  el.classList.toggle("error", error);
}

function messageFor(code) {
  return errors[code] || (code ? "操作未完成，请重试。错误码 " + code : "操作未完成，请重试。");
}

function detailMessage(detail) {
  if (Array.isArray(detail)) {
    if (detail.some((item) => item.loc?.includes("polygon"))) {
      return "区域边线应首尾闭合、顶点各不相同，且边线不可交叉。请调整区域后再提交。";
    }
    return "表单未通过验证，请检查任务、区域和复核字段。";
  }
  return messageFor(typeof detail === "object" && detail ? detail.code : detail);
}

async function request(path, options = {}) {
  let response;
  try {
    response = await fetch(path, { cache: "no-store", ...options });
  } catch {
    throw new Error("无法连接本机服务，请检查 LabGuard 是否正在运行。");
  }
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const error = new Error(detailMessage(data?.detail || data?.error) || "请求失败。");
    error.status = response.status;
    throw error;
  }
  if (data === null) throw new Error("本机服务返回的数据无法读取。");
  return data;
}

function jsonRequest(method, body) {
  return { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
}

function taskPath(id, suffix = "") {
  return "/analysis/tasks/" + encodeURIComponent(id) + suffix;
}

function taskHash(id) {
  return "#task/" + encodeURIComponent(id);
}

function dateText(value) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.valueOf()) ? value : date.toLocaleString("zh-CN", { hour12: false });
}

function seconds(value) {
  return typeof value === "number" && Number.isFinite(value) ? value.toFixed(2) + " 秒" : "";
}

function megabytes(value) {
  return Math.round(value / (1024 * 1024)) + " MB";
}

function mediaTypeName(value) {
  return value === "image" ? "图片" : value === "video" ? "短视频" : value || "—";
}

function mediaChoice(file) {
  const extension = file.name.toLowerCase().split(".").at(-1);
  const mime = { jpg: "image/jpeg", jpeg: "image/jpeg", png: "image/png", mp4: "video/mp4" }[extension];
  if (!mime) throw new Error(errors.unsupported_media_type);
  return { mime, type: mime === "video/mp4" ? "video" : "image" };
}

function svgShape(tag, attributes) {
  const shape = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(attributes)) shape.setAttribute(name, String(value));
  return shape;
}

function regionShape(points, color, closed = true) {
  return svgShape(closed ? "polygon" : "polyline", {
    points: points.map(([x, y]) => `${x * 1000},${y * 1000}`).join(" "),
    fill: closed ? color : "none", "fill-opacity": ".23", stroke: color,
    "stroke-width": "2.5", "vector-effect": "non-scaling-stroke"
  });
}

function boxShape(bbox, color, dashed = false) {
  if (!Array.isArray(bbox) || bbox.length !== 4) return null;
  const [left, top, right, bottom] = bbox;
  return svgShape("rect", {
    x: left * 1000, y: top * 1000, width: (right - left) * 1000, height: (bottom - top) * 1000,
    fill: "none", stroke: color, "stroke-width": dashed ? "3" : "2.4",
    "vector-effect": "non-scaling-stroke", "stroke-dasharray": dashed ? "6 4" : "none"
  });
}

function canEdit() {
  return Boolean(state.media && state.editorReady && !$("scene-select").value && !state.busy);
}

function sameAspect() {
  if (!state.media || !state.scene) return false;
  const actual = state.media.width / state.media.height;
  const reference = state.scene.reference_width / state.scene.reference_height;
  return Math.abs(actual - reference) <= .001 * Math.max(actual, reference);
}

function usableScene() {
  return Boolean(state.scene?.calibration_status === "valid" && $("scene-reference").complete &&
    $("scene-reference").naturalWidth && sameAspect());
}

function completedRegions() {
  return Object.entries(state.regions).map(([roi_type, polygon]) => ({ roi_type, polygon }));
}

function activeRegions() {
  if (!$("scene-select").value) return completedRegions();
  return state.scene?.rois || [];
}

function syncEditor() {
  const fixed = Boolean($("scene-select").value);
  const editable = canEdit();
  const type = $("roi-type").value;
  const regions = activeRegions();
  $("region-controls").hidden = fixed;
  $("scene-check").hidden = !fixed;
  $("scene-save").hidden = fixed;
  $("coordinate-entry").hidden = !editable;
  $("drawing").classList.toggle("editable", editable);
  $("upload-button").disabled = state.busy;
  $("media-file").disabled = state.busy;
  $("scene-select").disabled = state.busy;
  $("roi-type").disabled = !editable;
  $("finish-region").disabled = !editable || state.draft.length < 3;
  $("undo-point").disabled = !editable || !state.draft.length;
  $("clear-region").disabled = !editable || (!state.regions[type] && !state.draft.length);
  $("save-scene").disabled = !editable || completedRegions().length !== 2 || Boolean(state.draft.length);
  $("confirm-scene").disabled = !usableScene() || state.busy;
  $("run-button").disabled = state.busy || !state.editorReady || Boolean(state.draft.length) ||
    (fixed && (state.sceneLoading || !usableScene() || !$("confirm-scene").checked));
  $("regions-status").textContent = regions.length
    ? regions.map(({ roi_type, polygon }) => `${regionNames[roi_type]} · ${polygon.length} 顶点`).join("　")
       + (state.draft.length ? `　绘制中 ${state.draft.length} 顶点` : "")
    : (state.draft.length ? `绘制中 ${state.draft.length} 顶点` : "尚未标定区域。");
  const missing = Object.keys(regionNames).filter((key) => !regions.some((roi) => roi.roi_type === key));
  $("run-hint").textContent = !state.media ? "绘制两类区域可覆盖全部区域相关风险。"
    : missing.length ? `缺少${missing.map((key) => regionNames[key]).join("和")}时，会跳过相关风险规则。`
      : "当前任务将保存这两类区域及对应证据。";
}

function drawEditor() {
  const drawing = $("drawing");
  drawing.replaceChildren();
  for (const { roi_type, polygon } of activeRegions()) {
    drawing.append(regionShape(polygon, regionColors[roi_type]));
  }
  if (state.draft.length && !$("scene-select").value) {
    const color = regionColors[$("roi-type").value];
    drawing.append(regionShape(state.draft, color, false));
    for (const [x, y] of state.draft) {
      drawing.append(svgShape("circle", { cx: x * 1000, cy: y * 1000, r: 4, fill: color, stroke: "#17272a", "stroke-width": 1 }));
    }
  }
  syncEditor();
}

function addPoint(x, y) {
  if (!canEdit()) return;
  if (state.draft.length >= 100) {
    note("单个区域最多 100 个顶点，请先闭合或删减顶点。", true);
    return;
  }
  state.draft.push([Math.round(x * 1e6) / 1e6, Math.round(y * 1e6) / 1e6]);
  drawEditor();
}

function validPolygon(points) {
  const n = points.length;
  if (n < 3 || new Set(points.map((point) => point.join(","))).size !== n) return false;
  const area = points.reduce((sum, [x, y], i) => {
    const [nextX, nextY] = points[(i + 1) % n];
    return sum + x * nextY - y * nextX;
  }, 0);
  if (Math.abs(area) <= 2e-9) return false;
  const orient = ([ax, ay], [bx, by], [cx, cy]) => (bx - ax) * (cy - ay) - (by - ay) * (cx - ax);
  const on = ([ax, ay], [bx, by], [cx, cy]) => cx >= Math.min(ax, bx) && cx <= Math.max(ax, bx)
    && cy >= Math.min(ay, by) && cy <= Math.max(ay, by);
  for (let index = 0; index < n; index++) {
    const a = points[index], b = points[(index + 1) % n];
    for (let other = index + 2; other < n; other++) {
      if (index === 0 && other === n - 1) continue;
      const c = points[other], d = points[(other + 1) % n];
      const abC = orient(a, b, c), abD = orient(a, b, d), cdA = orient(c, d, a), cdB = orient(c, d, b);
      if ((abC * abD < 0 && cdA * cdB < 0) || Math.abs(abC) < 1e-12 && on(a, b, c)
        || Math.abs(abD) < 1e-12 && on(a, b, d) || Math.abs(cdA) < 1e-12 && on(c, d, a)
        || Math.abs(cdB) < 1e-12 && on(c, d, b)) return false;
    }
  }
  return true;
}

async function busy(operation) {
  if (state.busy) return;
  state.busy = true;
  syncEditor();
  try {
    note("");
    await operation();
  } catch (error) {
    note(error.message, true);
  } finally {
    state.busy = false;
    syncEditor();
  }
}

async function loadScenes() {
  state.scenes = (await request("/scenes")).filter((scene) => scene.status === "active");
  for (const [id, placeholder] of [["scene-select", "在本次素材上划区"], ["scene-target", "新建固定场景"]]) {
    const select = $(id);
    const selected = select.value;
    select.replaceChildren(new Option(placeholder, ""));
    for (const scene of state.scenes) {
      select.append(new Option(
        scene.scene_name + (scene.calibration_status === "valid" ? "" : "（需标定）"), scene.scene_id
      ));
    }
    select.value = state.scenes.some((scene) => scene.scene_id === selected) ? selected : "";
  }
}

function showSceneInfo() {
  const status = $("scene-status");
  status.hidden = !$("scene-select").value;
  if (state.sceneLoading) status.textContent = "正在读取场景标定…";
  else if (!state.scene) status.textContent = "无法读取场景标定。请重新选择，或在本次素材上划区。";
  else if (state.scene.calibration_status !== "valid") status.textContent = "场景尚无有效标定。请切回本次划区后更新场景。";
  else if (state.media && !sameAspect()) status.textContent = errors.scene_aspect_ratio_mismatch;
  else if (!$("scene-reference").naturalWidth) status.textContent = "等待参考图，请选择本次划区或重新加载场景。";
  else status.textContent = `${state.scene.scene_name} · 标定版本 ${state.scene.calibration_revision}`;
}

async function chooseScene() {
  const id = $("scene-select").value;
  const generation = ++state.sceneRequest;
  state.scene = null;
  state.sceneLoading = Boolean(id);
  state.draft = [];
  $("scene-reference-wrap").hidden = true;
  $("scene-reference").removeAttribute("src");
  $("confirm-scene").checked = false;
  showSceneInfo();
  drawEditor();
  if (!id) return;
  try {
    const scene = await request("/scenes/" + encodeURIComponent(id) + "/calibration");
    if (generation !== state.sceneRequest) return;
    state.scene = scene;
    if (scene.reference_media_id) {
      $("scene-reference").src = "/media/images/" + encodeURIComponent(scene.reference_media_id) + "/content";
      $("scene-reference-wrap").hidden = false;
    }
  } catch (error) {
    if (generation === state.sceneRequest) note(error.message, true);
  } finally {
    if (generation === state.sceneRequest) {
      state.sceneLoading = false;
      showSceneInfo();
      drawEditor();
    }
  }
}

$("scene-reference").addEventListener("load", () => { showSceneInfo(); syncEditor(); });
$("scene-reference").addEventListener("error", () => { showSceneInfo(); syncEditor(); });
$("scene-select").addEventListener("change", chooseScene);
$("confirm-scene").addEventListener("change", syncEditor);
$("roi-type").addEventListener("change", () => {
  if (state.draft.length) note("已清除上一个区域的未闭合顶点。");
  state.draft = [];
  drawEditor();
});
$("drawing").addEventListener("click", (event) => {
  const rect = event.currentTarget.getBoundingClientRect();
  if (rect.width && rect.height) addPoint(
    Math.max(0, Math.min(1, (event.clientX - rect.left) / rect.width)),
    Math.max(0, Math.min(1, (event.clientY - rect.top) / rect.height))
  );
});
$("point-form").addEventListener("submit", (event) => {
  event.preventDefault();
  addPoint($("point-x").valueAsNumber / 100, $("point-y").valueAsNumber / 100);
  event.currentTarget.reset();
  $("point-x").focus();
});
$("undo-point").addEventListener("click", () => { state.draft.pop(); drawEditor(); });
$("clear-region").addEventListener("click", () => {
  delete state.regions[$("roi-type").value];
  state.draft = [];
  drawEditor();
});
$("finish-region").addEventListener("click", () => {
  if (!validPolygon(state.draft)) {
    note("顶点必须互不相同，且区域边线不可相交。请撤销顶点后再闭合。", true);
    return;
  }
  state.regions[$("roi-type").value] = state.draft;
  state.draft = [];
  note("");
  drawEditor();
});

$("scene-target").addEventListener("change", () => {
  $("scene-name-wrap").hidden = Boolean($("scene-target").value);
  $("scene-save-hint").textContent = $("scene-target").value
    ? "更新后，新任务可复用当前标定，历史任务继续显示原版本。"
    : "绘制两类区域后，可以保存并在同机位复用。";
});
$("scene-form").addEventListener("submit", (event) => {
  event.preventDefault();
  busy(async () => {
    const target = $("scene-target").value;
    const name = $("scene-name").value.trim();
    const author = $("calibrator").value.trim();
    if (!author || (!target && !name)) throw new Error("请填写标定人和所需的场景名称。");
    const payload = {
      media_id: state.media.calibration_media_id || state.media.media_id,
      created_by: author, rois: completedRegions()
    };
    const scene = target ? await request("/scenes/" + encodeURIComponent(target) + "/calibration", jsonRequest("PUT", {
      ...payload, expected_revision: state.scenes.find((item) => item.scene_id === target)?.calibration_revision
    })) : await request("/scenes/calibrations", jsonRequest("POST", { ...payload, scene_name: name }));
    await loadScenes();
    note(`已保存 ${scene.scene_name} 的标定版本 ${scene.calibration_revision}。`);
  });
});

$("upload-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const file = $("media-file").files[0];
  if (!file) return;
  busy(async () => {
    const { type, mime } = mediaChoice(file);
    const config = state.capabilities;
    const limit = type === "video" ? config?.max_video_upload_bytes : config?.max_upload_bytes;
    if (limit && file.size > limit) throw new Error(messageFor(type + "_too_large"));
    note(type === "video" ? "正在上传短视频并准备标定首帧…" : "正在上传图片…");
    const media = await request(type === "video" ? "/media/videos" : "/media/images", {
      method: "POST", headers: { "Content-Type": mime }, body: file
    });
    state.editorReady = false;
    state.media = media;
    state.mediaType = type;
    state.regions = {};
    state.draft = [];
    $("confirm-scene").checked = false;
    $("editor-overlay").hidden = true;
    $("draft-placeholder").hidden = false;
    $("draft-placeholder").textContent = "正在读取预览…";
    $("editor-image").src = media.preview_url;
    $("media-status").hidden = false;
    $("media-status").textContent = [file.name, `${media.width} × ${media.height}`, seconds(media.duration_seconds)].filter(Boolean).join(" · ");
    showSceneInfo();
    drawEditor();
  });
});

$("editor-image").addEventListener("load", () => {
  state.editorReady = true;
  $("editor-overlay").hidden = false;
  $("draft-placeholder").hidden = true;
  note("");
  drawEditor();
});
$("editor-image").addEventListener("error", () => {
  state.editorReady = false;
  $("editor-overlay").hidden = true;
  $("draft-placeholder").hidden = false;
  $("draft-placeholder").textContent = "无法读取预览，请重新上传。";
  note("无法读取本地素材预览，请重新上传。", true);
  drawEditor();
});

function taskId() {
  const bytes = new Uint8Array(8);
  crypto.getRandomValues(bytes);
  return "LG-" + [...bytes].map((value) => value.toString(16).padStart(2, "0")).join("");
}

$("run-button").addEventListener("click", () => busy(async () => {
  const task_id = taskId();
  const fixed = Boolean($("scene-select").value);
  const body = { task_id, media_id: state.media.media_id, media_type: state.mediaType };
  if (fixed) {
    Object.assign(body, {
      mode: "fixed_scene", scene_id: state.scene.scene_id,
      scene_revision: state.scene.calibration_revision, scene_view_confirmed: true
    });
  } else {
    Object.assign(body, { mode: "temporary_upload", temporary_rois: completedRegions() });
  }
  await request("/analysis/tasks", jsonRequest("POST", body));
  location.hash = taskHash(task_id);
}));

async function loadHistory() {
  const status = $("history-status");
  status.textContent = "正在读取历史任务…";
  $("refresh-history").disabled = true;
  try {
    const tasks = await request("/analysis/tasks");
    const list = $("history-list");
    list.replaceChildren();
    for (const task of tasks) {
      const row = element("div", undefined, "history-row");
      const link = element("a", task.task_id);
      link.href = taskHash(task.task_id);
      row.append(link, element("span", mediaTypeName(task.media_type)),
        element("time", dateText(task.created_at)), element("span", statusNames[task.status] || task.status));
      list.append(row);
    }
    status.textContent = tasks.length ? "共 " + tasks.length + " 条最近任务" : "暂无分析记录。";
  } catch (error) {
    status.textContent = error.message;
  } finally {
    $("refresh-history").disabled = false;
  }
}

$("refresh-history").addEventListener("click", loadHistory);
$("lookup-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const id = $("lookup-id").value.trim();
  if (id) location.hash = taskHash(id);
});

function frameTime(frame) {
  return frame.time_seconds ?? frame.timestamp_seconds;
}

function drawEvidence() {
  const frames = state.task.frames || [];
  const frame = frames[state.frameIndex];
  const overlay = $("evidence-overlay");
  const picture = $("evidence-picture");
  const select = $("frame-select");
  const slider = $("frame-slider");
  overlay.replaceChildren();
  picture.hidden = !frame;
  $("evidence-empty").hidden = Boolean(frame);
  $("frame-controls").hidden = frames.length < 2;
  $("frame-observations").replaceChildren();
  if (!frame) {
    $("frame-info").textContent = "";
    return;
  }
  if ($("evidence-image").getAttribute("src") !== frame.preview_url) $("evidence-image").src = frame.preview_url;
  $("evidence-image").alt = state.task.media_type === "video" ? `采样帧 ${seconds(frameTime(frame))}` : "分析图片";
  select.value = String(state.frameIndex);
  slider.value = select.value;
  slider.setAttribute("aria-valuetext", seconds(frameTime(frame)) || "单帧");
  $("frame-prev").disabled = state.frameIndex === 0;
  $("frame-next").disabled = state.frameIndex === frames.length - 1;
  const detected = frame.detections || [];
  const observations = (frame.observations || []).filter((item) => !state.riskFilter || item.risk_id === state.riskFilter);
  const time = state.task.media_type === "video" ? seconds(frameTime(frame)) : "单张图片";
  $("frame-info").textContent = [
    time, frame.frame_id, frame.width && frame.height ? `${frame.width} × ${frame.height}` : "",
    `人员 ${detected.filter((box) => box.label === "person").length} · 手机 ${detected.filter((box) => box.label === "phone").length}`
  ].filter(Boolean).join("　");
  for (const observation of observations) {
    const label = riskNames[observation.risk_id] || observation.risk_id;
    const info = [observationStates[observation.state], observation.reason].filter(Boolean).join(" · ");
    $("frame-observations").append(element("div", label + " · " + info, "observation"));
  }
  if (!$("show-overlays").checked) return;
  for (const roi of state.task.roi_snapshot || []) {
    if (regionColors[roi.roi_type]) overlay.append(regionShape(roi.polygon, regionColors[roi.roi_type]));
  }
  const boxColors = { person: "#7ebaff", phone: "#f4a4f5" };
  for (const detectedBox of detected) {
    const shape = boxShape(detectedBox.bbox, boxColors[detectedBox.label] || "#d5df89");
    if (shape) overlay.append(shape);
  }
  const activeEvent = (state.task.events || []).find(({ event_id }) => event_id === state.selectedEvent);
  if (activeEvent?.representative_frame_id === frame.frame_id) {
    const shape = boxShape(activeEvent.bbox, "#ff886b", true);
    if (shape) overlay.append(shape);
  }
}

function setFrame(index) {
  if (!state.task || !Number.isInteger(index) || index < 0 || index >= (state.task.frames || []).length) return;
  state.frameIndex = index;
  drawEvidence();
}

function evidenceFrameIndex(clue) {
  return (state.task.frames || []).findIndex(({ frame_id }) => frame_id === clue.representative_frame_id);
}

function selectEventEvidence(clue, scroll = false) {
  state.selectedEvent = clue.event_id;
  if (state.riskFilter && state.riskFilter !== clue.risk_id) filterRisk(clue.risk_id);
  for (const entry of $("event-list").children) entry.classList.toggle("selected", entry.dataset.eventId === clue.event_id);
  const index = evidenceFrameIndex(clue);
  if (index < 0) return;
  setFrame(index);
  const title = $("evidence-title");
  if (scroll || window.innerWidth < 800) title.scrollIntoView({ block: "start" });
  if (scroll) title.focus({ preventScroll: true });
}

$("evidence-image").addEventListener("error", () => {
  $("evidence-picture").hidden = true;
  $("evidence-empty").hidden = false;
  $("evidence-empty").textContent = "当前证据文件无法读取。可以刷新任务或选择其他采样帧。";
});
$("evidence-image").addEventListener("load", () => {
  if (!state.task?.frames?.[state.frameIndex]) return;
  $("evidence-picture").hidden = false;
  $("evidence-empty").hidden = true;
});
$("frame-select").addEventListener("change", () => setFrame(Number($("frame-select").value)));
$("frame-slider").addEventListener("input", () => setFrame($("frame-slider").valueAsNumber));
$("frame-prev").addEventListener("click", () => setFrame(state.frameIndex - 1));
$("frame-next").addEventListener("click", () => setFrame(state.frameIndex + 1));
$("show-overlays").addEventListener("change", () => { if (state.task) drawEvidence(); });

function eventTime(event) {
  const start = seconds(event.start_seconds);
  const end = seconds(event.end_seconds);
  if (!start) return "单帧证据";
  return end && end !== start ? start + " 至 " + end : start;
}

function renderRiskTiles() {
  const tiles = $("risk-summary");
  tiles.replaceChildren();
  const events = state.task.events || [];
  for (const riskId of riskIds) {
    const matching = events.filter((item) => item.risk_id === riskId);
    const skipped = state.task.skipped_risks?.[riskId];
    const text = skipped?.length ? "缺少" + skipped.map((key) => regionNames[key] || key).join("、")
      : matching.length ? matching.length + " 条待复核线索" : "当前无候选线索";
    const tile = element("button", undefined, "risk-tile");
    tile.type = "button";
    tile.append(element("strong", riskId + " " + riskNames[riskId]), element("span", text));
    tile.setAttribute("aria-pressed", state.riskFilter === riskId ? "true" : "false");
    tile.addEventListener("click", () => filterRisk(state.riskFilter === riskId ? null : riskId));
    tiles.append(tile);
  }
}

function filterRisk(id) {
  state.riskFilter = id;
  renderRiskTiles();
  renderEvents();
  drawEvidence();
}

function setReviewDirty() {
  state.reviewDirty = true;
  $("review-status").textContent = "存在尚未保存的修改。";
}

function reviewEventEntry(clue, wrap) {
  const choices = new Option("尚未复核", "");
  const select = element("select");
  select.id = "decision-" + clue.event_id;
  select.append(choices);
  for (const [value, label] of Object.entries(decisions)) select.append(new Option(label, value));
  const decisionLabel = element("label", "人工结论");
  decisionLabel.htmlFor = select.id;
  const notes = element("textarea");
  notes.id = "note-" + clue.event_id;
  notes.rows = 2;
  notes.maxLength = 1000;
  const noteLabel = element("label", "该条线索的依据");
  noteLabel.htmlFor = notes.id;
  const saved = state.review.decisions[clue.event_id];
  select.value = saved?.decision || "";
  notes.value = saved?.notes || "";
  notes.disabled = !select.value;
  const change = () => {
    if (select.value) state.review.decisions[clue.event_id] = { decision: select.value, notes: notes.value };
    else delete state.review.decisions[clue.event_id];
    setReviewDirty();
  };
  select.addEventListener("change", () => {
    notes.disabled = !select.value;
    if (!select.value) notes.value = "";
    change();
  });
  notes.addEventListener("input", change);
  wrap.append(decisionLabel, select, noteLabel, notes);
}

function renderEvents() {
  const eventList = $("event-list");
  const risk = state.riskFilter;
  const current = state.task.events || [];
  const events = risk ? current.filter((clue) => clue.risk_id === risk) : current;
  $("all-risks").hidden = !risk;
  eventList.replaceChildren();
  if (!events.length) {
    $("events-info").textContent = risk && state.task.skipped_risks?.[risk]?.length
      ? "当前任务缺少该规则所需区域，可新建任务补标后分析。"
      : "当前没有候选线索。可查看采样帧并记录人工检查意见。";
    return;
  }
  $("events-info").textContent = "选择线索跳到代表帧。逐条填写结论，并在下方保存复核。";
  for (const clue of events) {
    const card = element("article", undefined, "event-entry");
    card.classList.toggle("selected", state.selectedEvent === clue.event_id);
    card.dataset.eventId = clue.event_id;
    const button = element("button", clue.risk_id + " " + (riskNames[clue.risk_id] || "风险线索"), "event-link");
    button.type = "button";
    button.addEventListener("click", () => selectEventEvidence(clue));
    card.append(button, element("small", [
      eventTime(clue), observationStates[clue.decision] || "待核查", clue.event_id
    ].filter(Boolean).join(" · ")));
    if (clue.reason) card.append(element("p", clue.reason));
    if (clue.evidence_ids?.length > 1) {
      card.append(element("p", `关联 ${clue.evidence_ids.length} 帧 · 代表帧 ${clue.representative_frame_id}`));
    }
    if (clue.rule_refs?.length) card.append(element("p", "参考 " + clue.rule_refs.join("、")));
    if (state.review) reviewEventEntry(clue, card);
    eventList.append(card);
  }
}
$("all-risks").addEventListener("click", () => filterRisk(null));
$("jump-to-review").addEventListener("click", () => {
  $("review-title").scrollIntoView({ block: "start" });
  if (!$("reviewer").disabled) $("reviewer").focus({ preventScroll: true });
});

function aiStatusText(entry) {
  if (entry?.pending === "POST") return "正在获取 DeepSeek 建议…";
  if (entry?.error) return entry.error;
  const record = entry?.record;
  if (!record) return "正在读取 DeepSeek 复核状态…";
  if (!record.configured || record.status === "not_configured") {
    const configuration = record.status === "not_configured" && aiErrors[record.error_code];
    return (configuration || "DeepSeek 尚未配置。") + " 仍可完成人工复核和报告导出。";
  }
  if (record.status === "failed") {
    const detail = record.error_code === "invalid_ai_response" && aiValidationErrors[record.validation_code];
    const reason = (detail || aiErrors[record.error_code] || "DeepSeek 请求失败，请稍后重试。")
      + (record.validation_retry ? " 已自动重试一次。" : "");
    return record.summary ? reason + " 下方显示上一次成功保存的建议。" : reason;
  }
  if (record.status === "succeeded") return record.validation_retry ? "自动重试后，建议已保存。" : "建议已保存。";
  return "尚未请求 DeepSeek 建议。";
}

function referenceSource(source) {
  if (!source) return null;
  try {
    const url = new URL(source);
    if (!["https:", "http:"].includes(url.protocol) || url.username || url.password) return null;
    const link = element("a", "打开来源原文");
    link.href = url.href;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    return link;
  } catch {
    return null;
  }
}

function renderAiReferences(record) {
  const ids = record.reference_ids || [];
  const details = new Map((record.reference_details || []).map((detail) => [detail.id, detail]));
  const container = $("ai-references");
  container.replaceChildren();
  $("ai-reference-group").hidden = !ids.length;
  const fallback = [];
  for (const id of ids) {
    const reference = details.get(id);
    if (!reference) {
      fallback.push(id);
      continue;
    }
    const card = element("article", undefined, "ai-reference");
    card.append(element("h4", [id, reference.document_title].filter(Boolean).join(" · ")));
    if (reference.locator) card.append(element("p", reference.locator, "minor"));
    if (reference.excerpt) card.append(element("blockquote", reference.excerpt));
    if (reference.condition) card.append(element("p", reference.condition, "minor"));
    const source = referenceSource(reference.source_url);
    if (source) card.append(source);
    container.append(card);
  }
  if (fallback.length) container.append(element("p", fallback.join("、")));
}

function renderAiReview() {
  const entry = state.aiReviews.get(state.task.task_id);
  const record = entry?.record;
  const status = $("ai-status");
  status.textContent = aiStatusText(entry);
  status.classList.toggle("error", Boolean(entry?.error || record?.error_code));
  const button = $("request-ai-review");
  button.disabled = Boolean(entry?.pending || !record || !record.configured);
  button.textContent = record?.status === "failed" ? "重试获取建议"
    : record?.summary ? "重新获取建议" : "获取复核建议";
  $("ai-result").hidden = !record?.summary;
  if (!record?.summary) return;

  const model = record.advice_model || record.model;
  const timestamp = record.advice_updated_at || record.updated_at;
  $("ai-meta").textContent = [model, timestamp && dateText(timestamp)].filter(Boolean).join(" · ");
  $("ai-summary").textContent = record.summary;

  const related = $("ai-evidence");
  related.replaceChildren();
  for (const id of record.evidence_ids || []) {
    const clue = (state.task.events || []).find(({ event_id }) => event_id === id);
    if (!clue || evidenceFrameIndex(clue) < 0) {
      related.append(element("span", id));
      continue;
    }
    const button = element("button", id + " " + (riskNames[clue.risk_id] || "证据"), "secondary");
    button.type = "button";
    button.addEventListener("click", () => selectEventEvidence(clue, true));
    related.append(button);
  }
  $("ai-evidence-group").hidden = !related.children.length;
  renderAiReferences(record);
  for (const [groupId, listId, items] of [
    ["ai-uncertainty-group", "ai-uncertainties", record.uncertainties || []],
    ["ai-check-group", "ai-checks", record.suggested_checks || []]
  ]) {
    $(groupId).hidden = !items.length;
    $(listId).replaceChildren(...items.map((text) => element("li", text)));
  }
}

async function loadAiReview(id, method = "GET") {
  const entry = state.aiReviews.get(id) || { record: null, pending: null, error: "" };
  if (entry.pending) return;
  state.aiReviews.set(id, entry);
  entry.pending = method;
  entry.error = "";
  const refreshIfCurrent = () => {
    if (currentRoute().id === id && state.task?.task_id === id && state.task.status === "completed") renderAiReview();
  };
  refreshIfCurrent();
  try {
    const options = method === "POST" ? jsonRequest("POST", {}) : {};
    entry.record = await request(taskPath(id, "/ai-review"), options);
  } catch (error) {
    entry.error = method === "POST" ? error.message : "无法读取 DeepSeek 复核状态，请刷新任务。";
  } finally {
    entry.pending = null;
    refreshIfCurrent();
  }
}

$("request-ai-review").addEventListener("click", () => {
  const task = state.task;
  if (task?.status === "completed" && currentRoute().id === task.task_id &&
      state.aiReviews.get(task.task_id)?.record?.configured) loadAiReview(task.task_id, "POST");
});

function fieldValue(value) {
  if (Array.isArray(value)) return value.map(fieldValue).join("、");
  if (value && typeof value === "object") {
    return Object.entries(value).map(([key, item]) => (ruleLabels[key] || riskNames[key] || key) + " " + fieldValue(item)).join("　");
  }
  if (typeof value === "boolean") return value ? "是" : "否";
  return value === null ? "未记录" : String(value);
}

function renderRules() {
  const sampleModel = state.task.frames?.find((frame) => frame.model)?.model;
  const rules = state.task.rules || {};
  const entries = [];
  if (state.task.rule_version) entries.push(["规则版本", state.task.rule_version]);
  if (state.task.sample_hz) entries.push(["采样率", state.task.sample_hz + " 帧/秒"]);
  if (sampleModel) {
    entries.push(["目标检测模型", typeof sampleModel === "string" ? sampleModel :
      [sampleModel.model, sampleModel.provider, sampleModel.model_sha256].filter(Boolean).join(" · ")]);
  }
  for (const [key, value] of Object.entries(rules)) entries.push([ruleLabels[key] || riskNames[key] || key, fieldValue(value)]);
  $("rule-list").replaceChildren(...entries.flatMap(([key, value]) => [element("dt", key), element("dd", value)]));
  $("rules-panel").hidden = !entries.length;
}

async function loadReview(task, generation) {
  $("reviewer").disabled = true;
  $("review-notes").disabled = true;
  $("source-note").disabled = true;
  $("save-review").disabled = true;
  $("review-status").textContent = "正在读取复核记录…";
  try {
    const review = await request(taskPath(task.task_id, "/review"));
    if (generation !== state.taskRequest) return;
    state.review = review;
    state.review.decisions ||= {};
    state.reviewDirty = false;
    $("reviewer").value = review.reviewer || "";
    $("review-notes").value = review.notes || "";
    $("source-note").value = review.source_note || "";
    $("reviewer").disabled = false;
    $("review-notes").disabled = false;
    $("source-note").disabled = false;
    $("save-review").disabled = false;
    $("review-status").textContent = review.updated_at ? "上次保存 " + dateText(review.updated_at) : "";
    renderEvents();
  } catch (error) {
    if (generation === state.taskRequest) $("review-status").textContent = error.message;
  }
}

for (const id of ["reviewer", "review-notes", "source-note"]) $(id).addEventListener("input", setReviewDirty);
$("review-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!state.task || !state.review || state.reviewSaving) return;
  const reviewer = $("reviewer").value.trim();
  if (!reviewer) {
    $("review-status").textContent = "请填写复核人。";
    return;
  }
  state.reviewSaving = true;
  $("save-review").disabled = true;
  const id = state.task.task_id;
  const body = {
    reviewer, notes: $("review-notes").value, source_note: $("source-note").value,
    decisions: state.review.decisions, revision: state.review.revision
  };
  const submitted = JSON.stringify(body);
  $("review-status").textContent = "正在保存复核…";
  try {
    const review = await request(taskPath(id, "/review"), jsonRequest("PUT", body));
    if (state.task?.task_id !== id) return;
    const current = {
      reviewer: $("reviewer").value.trim(), notes: $("review-notes").value, source_note: $("source-note").value,
      decisions: state.review.decisions, revision: state.review.revision
    };
    state.review.revision = review.revision;
    state.review.updated_at = review.updated_at;
    state.reviewDirty = JSON.stringify(current) !== submitted;
    $("review-status").textContent = state.reviewDirty
      ? "已保存提交版本。此后修改尚未保存。"
      : "已保存 · " + dateText(review.updated_at);
  } catch (error) {
    if (state.task?.task_id === id) $("review-status").textContent = error.message;
  } finally {
    state.reviewSaving = false;
    if (state.task?.task_id === id) $("save-review").disabled = false;
  }

});


function renderTask(task) {
  $("task-meta").textContent = [
    task.task_id, mediaTypeName(task.media_type), task.scene_id && `场景 ${task.scene_id}`,
    task.scene_revision && `标定版本 ${task.scene_revision}`,
    task.created_at && dateText(task.created_at)
  ].filter(Boolean).join(" · ");
  $("task-state").textContent = statusNames[task.status] || task.status;
  const progress = $("progress-meter");
  const total = task.progress_total || 0;
  const completed = task.progress_completed || 0;
  progress.hidden = !["pending", "running"].includes(task.status);
  progress.max = total || 1;
  if (total) progress.value = completed;
  else progress.removeAttribute("value");
  $("progress-info").textContent = task.status === "failed" ? messageFor(task.error_code)
    : total ? `${completed} / ${total} 帧` : task.status === "pending" ? "将于本机启动分析" : "";
  $("retry-task").hidden = task.status !== "failed" && !(task.status === "pending" && !task.analysis_available);
  $("task-data").hidden = task.status !== "completed";
  if (task.status !== "completed") return;
  const frames = task.frames || [];
  $("frame-select").replaceChildren(...frames.map((frame, index) => new Option(
    [seconds(frameTime(frame)), frame.frame_id || String(index + 1)].filter(Boolean).join(" · "), String(index)
  )));
  $("frame-slider").max = String(Math.max(0, frames.length - 1));
  $("frame-slider").setAttribute("aria-valuetext", seconds(frameTime(frames[state.frameIndex] || {})) || "单帧");
  $("export-html").href = taskPath(task.task_id, "/report.html");
  $("view-report").href = taskPath(task.task_id, "/report.html?inline=true");
  $("export-pdf").href = taskPath(task.task_id, "/report.pdf");
  $("export-json").href = taskPath(task.task_id, "/report.json");
  renderRiskTiles();
  drawEvidence();
  renderEvents();
  renderRules();
  renderAiReview();
}

async function loadTask(id, manual = false) {
  clearTimeout(state.pollTimer);
  const generation = ++state.taskRequest;
  if (manual) $("refresh-task").disabled = true;
  try {
    const task = await request(taskPath(id));
    if (generation !== state.taskRequest) return;
    const changed = state.task?.task_id !== task.task_id;
    if (changed) {
      state.riskFilter = null;
      state.selectedEvent = null;
      state.frameIndex = 0;
      state.review = null;
      state.reviewDirty = false;
      $("evidence-empty").textContent = "尚无可回看的证据。";
    }
    state.task = task;
    renderTask(task);
    if (task.status === "completed") loadAiReview(task.task_id);
    if (task.status === "completed" && (!state.review || (manual && !state.reviewDirty && !state.reviewSaving))) {
      await loadReview(task, generation);
    }
    if ((task.status === "running" || (task.status === "pending" && task.analysis_available)) && generation === state.taskRequest) {
      state.pollTimer = setTimeout(() => loadTask(id), 1200);
    }
  } catch (error) {
    if (generation !== state.taskRequest) return;
    $("task-state").textContent = "无法读取任务";
    $("progress-info").textContent = error.message;
    $("progress-meter").hidden = true;
    $("retry-task").hidden = true;
    if (!state.task || state.task.task_id !== id) $("task-data").hidden = true;
    if (error.status !== 404 && state.task?.task_id === id && ["pending", "running"].includes(state.task.status)) {
      state.pollTimer = setTimeout(() => loadTask(id), 3500);
    }
  } finally {
    if (generation === state.taskRequest) $("refresh-task").disabled = false;
  }
}

$("refresh-task").addEventListener("click", () => {
  const id = currentRoute().id;
  if (id) loadTask(id, true);
});
$("retry-task").addEventListener("click", async () => {
  const id = state.task?.task_id;
  if (!id) return;
  $("retry-task").disabled = true;
  try {
    await request(taskPath(id, "/run"), { method: "POST" });
    if (currentRoute().id === id) await loadTask(id);
  } catch (error) {
    if (currentRoute().id === id) note(error.message, true);
  } finally {
    $("retry-task").disabled = false;
  }
});

function currentRoute() {
  const fragment = location.hash.slice(1);
  if (fragment.startsWith("task/")) {
    try {
      const id = decodeURIComponent(fragment.slice(5));
      if (id && id.length <= 100) return { page: "task", id };
    } catch {
      return { page: "history" };
    }
    return { page: "history" };
  }
  return { page: ["new", "history", "examples"].includes(fragment) ? fragment : "new" };
}

function renderRoute() {
  const next = currentRoute();
  state.page = next.page;
  for (const page of ["new", "history", "examples", "task"]) $("view-" + page).hidden = page !== next.page;
  for (const link of document.querySelectorAll("nav a[data-view]")) {
    if (link.dataset.view === (next.page === "task" ? "history" : next.page)) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  note("");
  clearTimeout(state.pollTimer);
  ++state.taskRequest;
  if (next.page === "history") loadHistory();
  if (next.page === "task") {
    $("task-meta").textContent = next.id;
    $("task-state").textContent = "正在载入任务…";
    $("progress-info").textContent = "";
    $("progress-meter").hidden = true;
    $("retry-task").hidden = true;
    $("task-data").hidden = true;
    loadTask(next.id);
  }
  window.scrollTo(0, 0);
}

window.addEventListener("hashchange", renderRoute);
window.addEventListener("beforeunload", (event) => {
  if (!state.reviewDirty) return;
  event.preventDefault();
  event.returnValue = true;
});

async function initialize() {
  renderRoute();
  await Promise.all([
    request("/capabilities").then((data) => {
      state.capabilities = data;
      const imageLimit = data.max_upload_bytes ? "，上限 " + megabytes(data.max_upload_bytes) : "";
      const videoLimit = megabytes(data.max_video_upload_bytes || (100 * 1024 * 1024));
      const duration = data.max_video_duration_seconds || 60;
      $("media-limits").textContent = `JPEG / PNG 图片${imageLimit}。MP4 短视频上限 ${duration} 秒、${videoLimit}。`;
    }).catch((error) => { if (state.page === "new") note(error.message, true); }),
    loadScenes().catch((error) => { if (state.page === "new") note(error.message, true); })
  ]);
  syncEditor();
}
initialize();


