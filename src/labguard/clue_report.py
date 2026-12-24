"""Portable, escaped HTML reports and verified public-video frame provenance."""

import base64
import hashlib
import json
from html import escape
from pathlib import Path
from urllib.parse import urlsplit

from .media import prepare_image
from .object_inference import ObjectRecord

STATIC = Path(__file__).with_name("static")
RELATIONS = {
    "inside": "位于操作区（中心含边界）",
    "edge_overlap": "边缘重叠，待核查",
    "outside": "操作区外",
    "unassessed": "未判断区域",
}
DECISIONS = {
    "needs_check": "需现场核查",
    "dismissed": "排除线索",
    "clue_confirmed": "确认线索（非确认违规）",
}


def review_references():
    return json.loads((STATIC / "review-references.json").read_text(encoding="utf-8"))


def verified_frame_context(frame_id, image_sha256, *, static=STATIC):
    """A query-string label alone is insufficient to claim video provenance."""
    catalog = json.loads((static / "demo-video-data.json").read_text(encoding="utf-8"))
    for video in catalog["videos"]:
        for frame in video["frames"]:
            if frame["id"] != frame_id:
                continue
            name = frame["image_url"]
            if Path(name).name != name:
                raise ValueError("invalid_frame_filename")
            raw = (static / name).read_bytes()
            if hashlib.sha256(raw).hexdigest() != frame["image_sha256"]:
                raise ValueError("source_frame_integrity_mismatch")
            canonical = prepare_image(raw, "image/jpeg")
            if canonical.sha256 != image_sha256:
                raise ValueError("source_frame_image_mismatch")
            return {
                "kind": "public_video_frame",
                "video_id": video["id"],
                "frame_id": frame_id,
                "source_seconds_approx": frame["time_seconds_approx"],
                "clip_seconds_approx": frame["clip_seconds_approx"],
                "source_page": video["source_page"],
                "author": video["author"],
                "license": video["license"],
                "license_url": video["license_url"],
                "source_group": video["source_group"],
                "source_frame_sha256": frame["image_sha256"],
                "verified_normalized_image_sha256": canonical.sha256,
                "limit": "单个时间采样，不是跟踪、持续行为或违规判断；时间为近似值。",
            }
    raise ValueError("source_frame_not_found")


def link(url, title):
    if urlsplit(url).scheme not in {"http", "https"}:
        return escape(str(title))
    return f'<a href="{escape(url, quote=True)}" target="_blank" rel="noopener noreferrer">{escape(str(title))}</a>'


def render_report(record, image_bytes):
    d = ObjectRecord.model_validate(record["detection"])
    if (
        d.detection_id != record["detection_id"]
        or hashlib.sha256(image_bytes).hexdigest() != d.input_sha256
    ):
        raise ValueError("clue_report_image_mismatch")
    h = lambda value: escape(str(value), quote=True)
    svg = [
        f'<svg viewBox="0 0 {d.width} {d.height}" role="img" aria-label="保存时的图片与目标框">',
        f'<image href="data:image/png;base64,{base64.b64encode(image_bytes).decode()}" width="{d.width}" height="{d.height}"/>',
    ]
    polygon = record.get("operation_area")
    if polygon:
        points = " ".join(f"{x * d.width},{y * d.height}" for x, y in polygon)
        svg.append(
            f'<polygon points="{points}" fill="#008878" fill-opacity="0.18" stroke="#008878" stroke-width="3"/>'
        )
    rows = []
    relations = {r["object_id"]: r["relation"] for r in record["relations"]}
    for b in d.detections:
        x1, y1, x2, y2 = b.bbox
        color = "#a6530b" if b.label == "phone" else "#145f8a"
        svg.append(
            f'<rect x="{x1 * d.width}" y="{y1 * d.height}" width="{(x2 - x1) * d.width}" height="{(y2 - y1) * d.height}" fill="none" stroke="{color}" stroke-width="3"/>'
        )
        svg.append(
            f'<text x="{x1 * d.width}" y="{max(22, y1 * d.height - 5)}" font-size="{max(18, d.width / 60)}" fill="{color}" stroke="white" stroke-width="0.5" paint-order="stroke">{h(b.object_id)} {h(b.label)} {b.score:.3f}</text>'
        )
        rows.append(
            f"<tr><td>{h(b.object_id)}</td><td>{h(b.label)}</td><td>{b.score:.3f}</td><td>{h(RELATIONS[relations[b.object_id]])}</td></tr>"
        )
    svg.append("</svg>")
    context = record.get("source_context")
    origin = "用户上传图片，未附经过核验的视频来源。"
    if context:
        origin = (
            f"{h(context['video_id'])} / {h(context['frame_id'])} · 原视频约{context['source_seconds_approx']:.3f}秒，"
            f"选段约{context['clip_seconds_approx']:.3f}秒。作者：{h(context['author'])}；"
            f"{link(context['source_page'], '来源页面')} · {link(context['license_url'], context['license'])}。"
            f"{h(context['limit'])}"
        )
    refs = []
    for c in record["references"]["results"]:
        refs.append(
            f"<article><p>原文：{h(c['excerpt'])}</p><p>{h(c['document_title'])} · {h(c.get('publisher', ''))} · "
            f"{link(c['source_url'], c['locator'])}</p><p>适用条件与限制：{h(c['condition'])}</p></article>"
        )
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>LabGuard核查报告 {h(record["review_id"])}</title><style>
body{{font-family:"Microsoft YaHei",sans-serif;max-width:900px;margin:28px auto;padding:0 20px;color:#172d40;line-height:1.6;overflow-wrap:anywhere}}
h1{{font-size:23px}}h2{{font-size:18px}}svg{{width:100%;height:auto;max-height:125mm;display:block}}table{{border-collapse:collapse;width:100%}}td,th{{border:1px solid #bccbd4;padding:6px;text-align:left}}.notice{{background:#eef3f7;padding:12px}}.opinion{{white-space:pre-wrap}}article{{margin-bottom:16px}}article p{{margin:4px 0}}.meta{{font-size:12px;color:#435766}}
@page{{size:A4;margin:15mm}}@media print{{body{{max-width:none;margin:0;padding:0;font-size:10.5pt}}.controls{{display:none}}.sheet+.sheet{{break-before:page}}h2{{break-after:avoid}}svg,table{{break-inside:avoid}}}}
</style><div class="controls"><a href="/static/clue-review.html?review_id={h(record["review_id"])}">返回已保存核查（需本机服务）</a> <button onclick="window.print()">打印或另存为PDF</button><p>此报告包含图片与样式，下载后可独立打开，无需本机服务。</p></div>
<section class="sheet"><h1>人员与手机线索核查报告</h1><p>山东大学课程原型 · 具体实验室待定</p>
<p class="notice">人工结论：{h(DECISIONS[record["decision"]])}。{h(record["limits"])}</p>
<p>核查编号：{h(record["review_id"])}<br>保存时间（UTC）：{h(record["created_at"])}</p>
<p>{origin}</p><p>图片来源 作者与许可备注（用户填写）：{h(record.get("source_note") or "未填写")}</p>{"".join(svg)}<h2>目标与区域关系</h2>
<table><thead><tr><th>目标</th><th>类别</th><th>检测分数</th><th>保存时的几何关系</th></tr></thead><tbody>{"".join(rows) or '<tr><td colspan="4">未返回人员/手机框，不能据此判断安全。</td></tr>'}</tbody></table>
<p>分数不是准确率或违规概率。操作区由核查者绘制；没有操作区时不判断区域，不推断手机使用者。</p></section>
<section class="sheet"><h2>人工意见</h2><p>复核人：{h(record["reviewer"])}</p><p class="opinion">{h(record["opinion"])}</p>
<h2>规范参考与适用限制</h2><p>{h(record["phone_rule"])}</p>{"".join(refs)}
<h2>追溯信息</h2><p class="meta">初筛编号：{h(d.detection_id)}<br>图片编号：{h(d.media_id)}<br>图像SHA-256：{h(d.input_sha256)}<br>模型：{h(d.model.model)} · CPU · 阈值{d.model.score_threshold}<br>模型SHA-256：{h(d.model.model_sha256)}<br>模型执行：{d.inference_ms:.2f}ms；原风险任务未被本记录执行或完成。</p>
<p>仅供辅助核查。单图或单个视频时刻不证明持续行为、严重等级或违规。原始检测、区域、规范快照与人工意见分开保存。</p></section></html>"""
