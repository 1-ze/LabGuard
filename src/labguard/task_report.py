"""Shared report content for offline HTML and paginated PDF."""

from __future__ import annotations

import base64
import os
import re
from functools import lru_cache
from html import escape
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw

RISK_NAMES = {"R1": "实验服", "R2": "可见烟雾", "R3": "通道遮挡", "R4": "操作区手机"}
ROI_NAMES = {"operation_area": "操作区", "safety_passage": "通道区"}
DECISION_NAMES = {"confirmed": "确认线索", "excluded": "排除线索", "uncertain": "待核查"}
RISK_LIMIT = "模型输出和区域规则只提供核查线索。单帧无法证明持续行为。空结果无法用于确认安全。"
MAX_ILLUSTRATIONS = 12


def text(value) -> str:
    return re.sub(r"[\x00-\x08\x0B\x0C\x0E-\x1F]", "", str(value))


def markup(value, *, source_link=False) -> str:
    value = text(value)
    label, separator, last_line = value.rpartition("\n")
    if source_link and separator and re.fullmatch(r"https?://[^\s<>]+", last_line):
        body = escape(label).replace("\n", "<br/>")
        return f'{body}<br/><a href="{escape(last_line, quote=True)}">查看来源</a>'
    return escape(value).replace("\n", "<br/>")


def seconds(value) -> str:
    return f"{value:.3f} 秒" if isinstance(value, (int, float)) else "未记录"


def event_code(event: dict) -> str:
    return event.get("risk_code") or event.get("risk_id") or event.get("risk") or ""


def event_frames(event: dict) -> list[str]:
    return event.get("evidence_ids") or []


def event_summary(event: dict) -> str:
    code = event_code(event)
    start = seconds(event.get("start_seconds", event.get("start_time_seconds")))
    end = seconds(event.get("end_seconds", event.get("end_time_seconds")))
    representative = event.get("representative_frame_id")
    summary = event.get("summary") or event.get("reason") or ""
    if event.get("start_seconds") is None:
        interval = "图片单帧"
    else:
        interval = start if start == end else f"{start} 至 {end}"
    caption = f"{code} {RISK_NAMES.get(code, '')} · {interval}"
    if representative:
        caption += f" · 代表帧 {representative}"
    elif event_frames(event):
        caption += f" · 证据帧 {event_frames(event)[0]}"
    return f"{caption}\n{summary}".strip()


def report_sections(snapshot: dict) -> list[tuple[str, list[str]]]:
    task, review = snapshot["task"], snapshot["review"]
    media = task.get("media") or {}
    frames = task["frames"]
    model = (frames[0].get("model") or {}) if frames else {}
    roi_names = [ROI_NAMES.get(roi["roi_type"], roi["roi_type"]) for roi in task["roi_snapshot"]]
    scene = task.get("scene_id") or "本任务临时标定或无区域模式"
    revision = task.get("scene_revision")
    skipped = [
        f"{risk} 缺少{'、'.join(ROI_NAMES.get(roi, roi) for roi in missing)}"
        for risk, missing in (task.get("skipped_risks") or {}).items()
    ]
    info = [
        f"任务编号　{task['task_id']}",
        f"素材　{'视频' if task['media_type'] == 'video' else '图片'}，共 {len(frames)} 个证据时间点",
        f"素材 SHA-256　{media.get('sha256') or '未记录'}",
        f"区域　{'、'.join(roi_names) or '未标定'}",
        f"场景　{scene}" + (f" · 修订 {revision}" if revision is not None else ""),
        f"素材来源　{task.get('source_note') or '本地上传，未填写来源备注'}",
        f"模型　{model.get('model') or '见 JSON 帧记录'}",
    ]
    if model.get("model_sha256"):
        info.append(f"模型 SHA-256　{model['model_sha256']}")
    if skipped:
        info.append(f"未执行的区域规则　{'，'.join(skipped)}")
    info.append(RISK_LIMIT)

    opinions = [
        f"复核人　{review['reviewer'] or '待人工复核'}",
        f"复核修订　{review['revision']}　{review['updated_at'] or ''}",
    ]
    if review["notes"]:
        opinions.append(review["notes"])
    if review.get("source_note"):
        opinions.append(f"补充来源与授权备注　{review['source_note']}")
    ai = snapshot["ai_review"]
    ai_lines = []
    if ai["summary"]:
        ai_lines.extend([
            f"建议模型　{ai['advice_model']}",
            f"建议保存时间　{ai['advice_updated_at']}",
            ai["summary"],
            f"证据编号　{'、'.join(ai['evidence_ids']) or '无'}",
            f"参考编号　{'、'.join(ai['reference_ids']) or '无'}",
        ])
        if ai.get("submitted_evidence_ids") is not None:
            ai_lines.append(f"请求选取 {len(ai['submitted_evidence_ids'])} 条线索，另有 "
                            f"{ai['omitted_event_count']} 条留在本地任务。")
        ai_lines.extend(
            f"{ref['id']}　{ref['document_title']}　{ref['locator']}"
            for ref in ai.get("reference_details", [])
        )
        ai_lines.extend(f"不确定项　{item}" for item in ai["uncertainties"])
        ai_lines.extend(f"建议核查　{item}" for item in ai["suggested_checks"])
    if ai["status"] == "failed":
        ai_lines.append("最新辅助核查调用失败。" + ("本文保留上次有效建议。" if ai["summary"] else ""))
    elif not ai_lines:
        opinions.append("辅助说明　本任务没有已生成的 AI 建议。")

    clues = []
    for event in task["events"]:
        event_id = event["event_id"]
        decision = review["decisions"].get(event_id, {})
        verdict = DECISION_NAMES.get(decision.get("decision"), "待人工复核")
        notes = decision.get("notes")
        clues.append(f"{event_id} · {verdict}\n{event_summary(event)}" +
                     (f"\n人工意见　{notes}" if notes else ""))

    ref_data = snapshot["references"]
    references = [ref_data["phone_rule"]]
    for ref in ref_data["results"]:
        references.append(
            f"{ref['id']} · {ref['document_title']}\n{ref['excerpt']}\n"
            f"{ref['locator']}\n{ref['condition']}\n{ref['source_url']}"
        )

    sections = [
        ("任务与来源", info),
        ("人工复核", opinions),
        ("风险线索", clues or ["本次分析未生成风险线索。"]),
        ("规范参考", references),
    ]
    if ai_lines:
        sections.append(("AI 辅助核查", ai_lines))
    return sections


def thumbnails(task: dict, get_image):
    frames = {frame["frame_id"]: frame for frame in task["frames"]}
    ordered = []
    if frames:
        ordered.append(next(iter(frames)))
    ranked_events = sorted(task["events"], key=lambda event: -event.get("observation_count", 0))
    for event in ranked_events:
        frame_ids = event_frames(event)
        frame_id = event.get("representative_frame_id") or (frame_ids[0] if frame_ids else None)
        if frame_id in frames and frame_id not in ordered:
            ordered.append(frame_id)
    if len(frames) > 1:
        ordered.append(next(reversed(frames)))
    ordered = list(dict.fromkeys(ordered))
    selected = ordered[:MAX_ILLUSTRATIONS - 1] + ordered[-1:] if len(ordered) > MAX_ILLUSTRATIONS else ordered
    for frame_id in sorted(selected, key=lambda key: frames[key].get("frame_index", 0)):
        frame = frames[frame_id]
        with Image.open(BytesIO(get_image(frame))) as source:
            image = source.convert("RGB")
        image.thumbnail((1100, 720), Image.Resampling.LANCZOS)
        width, height = image.size
        pen = ImageDraw.Draw(image)
        line = max(2, round(width / 350))
        for roi in task["roi_snapshot"]:
            points = [(x * width, y * height) for x, y in roi["polygon"]]
            color = "#34e0a1" if roi["roi_type"] == "operation_area" else "#6fc5ff"
            if points:
                pen.line(points + points[:1], fill=color, width=line)
        for box in frame.get("detections", []):
            x1, y1, x2, y2 = box["bbox"]
            bounds = (x1 * width, y1 * height, x2 * width, y2 * height)
            color = "#ffe381" if box["label"] == "phone" else "#f4f9fb"
            pen.rectangle(bounds, outline=color, width=line)
            position = (bounds[0] + 3, max(0, bounds[1] - 12))
            label = f"{box['label']} {box['score']:.2f}"
            pen.text(position, label, fill=color, stroke_width=2, stroke_fill="#152132")
        for observation in frame.get("observations", []):
            if observation["state"] == "clear":
                continue
            x1, y1, x2, y2 = observation["bbox"]
            bounds = (x1 * width, y1 * height, x2 * width, y2 * height)
            color = "#ffbd82"
            pen.rectangle(bounds, outline=color, width=line)
            pen.text((bounds[0] + 3, bounds[1] + 3), observation["risk_id"],
                     fill=color, stroke_width=2, stroke_fill="#152132")
        output = BytesIO()
        image.save(output, format="JPEG", quality=86, optimize=True)
        timestamp = frame.get("time_seconds", frame.get("timestamp_seconds"))
        yield f"{frame_id} · {seconds(timestamp)}", output.getvalue(), width, height


EVIDENCE_NOTE = (
    "绿色为操作区，蓝色为通道区，浅色框为目标检测，橙色框为风险候选。报告最多收录 12 张图，包含首末帧。"
    "可按任务编号恢复全部时间点，JSON 保留每帧索引、模型输出和规则参数。"
)


def render_task_html(snapshot: dict, get_image) -> str:
    sections = [
        "<section><h2>" + markup(heading) + "</h2>" +
        "".join(f"<p>{markup(line, source_link=heading == '规范参考')}</p>" for line in lines)
        + "</section>"
        for heading, lines in report_sections(snapshot)
    ]
    figures = "".join(
        f'<figure><img src="data:image/jpeg;base64,{base64.b64encode(raw).decode("ascii")}"'
        f' alt="{escape(caption, quote=True)}"><figcaption>{markup(caption)}</figcaption></figure>'
        for caption, raw, _, _ in thumbnails(snapshot["task"], get_image)
    )
    sections.insert(3, f"<section><h2>代表帧</h2><p>{EVIDENCE_NOTE}</p>{figures}</section>")
    return """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'">
<title>LabGuard 本地核查报告</title><style>
body{margin:2rem auto;padding:0 1rem;max-width:820px;color:#152b39;font:16px/1.65 "Microsoft YaHei",sans-serif;overflow-wrap:anywhere}
h1{font-size:1.75rem;margin-bottom:1rem}h2{border-bottom:1px solid #b5c7d3;font-size:1.15rem;break-after:avoid}
section{margin:1.7rem 0}p{margin:.45rem 0}figure{background:#eef3f7;margin:1rem 0;padding:.65rem;break-inside:avoid}
img{display:block;max-width:100%;max-height:120mm;margin:auto}figcaption{text-align:center;margin:.4rem}
@page{size:A4;margin:16mm}@media print{body{max-width:none;margin:0;padding:0;font-size:10.5pt}}
</style></head><body><header><h1>LabGuard 本地核查报告</h1></header>""" + "".join(sections) + "</body></html>"


@lru_cache(maxsize=1)
def pdf_font() -> str:
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.pdfbase.ttfonts import TTFont

    windows = Path(os.environ.get("WINDIR", "C:/Windows"))
    for candidate in ("msyh.ttc", "simhei.ttf"):
        path = windows / "Fonts" / candidate
        if path.is_file():
            pdfmetrics.registerFont(TTFont("LabGuardChinese", str(path)))
            return "LabGuardChinese"
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    return "STSong-Light"


def render_task_pdf(snapshot: dict, get_image) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Image as PdfImage
    from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Table

    output = BytesIO()
    font = pdf_font()
    ink, dark_blue = colors.HexColor("#152b39"), colors.HexColor("#155577")
    body = ParagraphStyle("body", fontName=font, fontSize=10, leading=16,
                          textColor=ink, spaceAfter=6, wordWrap="CJK")
    title = ParagraphStyle("title", parent=body, fontSize=22, leading=30, spaceAfter=15)
    heading = ParagraphStyle("heading", parent=body, fontSize=14, leading=21,
                             spaceBefore=11, spaceAfter=7, textColor=dark_blue, keepWithNext=True)
    caption = ParagraphStyle("caption", parent=body, alignment=TA_CENTER, textColor=dark_blue)
    doc = SimpleDocTemplate(output, pagesize=A4, leftMargin=46, rightMargin=46,
                            topMargin=42, bottomMargin=44, title="LabGuard 本地核查报告")
    story = [Paragraph("LabGuard 本地核查报告", title)]
    sections = report_sections(snapshot)
    sections.insert(3, ("代表帧", [EVIDENCE_NOTE]))
    for label, lines in sections:
        story.append(Paragraph(markup(label), heading))
        story.extend(Paragraph(markup(line, source_link=label == "规范参考"), body) for line in lines)
        if label == "代表帧":
            illustrations = list(thumbnails(snapshot["task"], get_image))
            columns = 2 if len(illustrations) >= 4 else 1
            column_width = (doc.width - 14) / columns
            pictures = []
            for frame_label, image, width, height in illustrations:
                scale = min((column_width - 14) / width, 235 / height)
                picture = PdfImage(BytesIO(image), width * scale, height * scale)
                pictures.append([picture, Paragraph(markup(frame_label), caption)])
            if columns == 1:
                story.extend(KeepTogether(picture) for picture in pictures)
            else:
                rows = [pictures[index:index + 2] for index in range(0, len(pictures), 2)]
                if len(rows[-1]) == 1:
                    rows[-1].append("")
                story.append(Table(
                    rows, colWidths=[column_width] * 2,
                    style=[("VALIGN", (0, 0), (-1, -1), "TOP")],
                ))

    def footer(canvas, document):
        canvas.setStrokeColor(colors.HexColor("#d2dfe5"))
        canvas.line(46, 34, A4[0] - 46, 34)
        canvas.setFont(font, 9)
        canvas.setFillColor(dark_blue)
        canvas.drawString(46, 20, "LabGuard / 本地核查")
        canvas.drawRightString(A4[0] - 46, 20, f"第 {document.page} 页")

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return output.getvalue()
