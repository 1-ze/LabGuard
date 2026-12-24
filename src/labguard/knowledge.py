"""Source-backed lexical retrieval baseline; not generative RAG or a safety judge."""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path

TOPICS = {
    "passage": ("通道", "走道", "走廊", "出口", "堵塞", "遮挡", "纸箱", "堆放", "障碍物", "门口"),
    "coat": ("实验服", "工作服", "防护服", "白大褂", "长袖", "液氮", "着装", "穿戴", "危化品", "危险化学品"),
    "report": ("隐患", "事故", "报告", "上报", "安全员", "负责人"),
}
SCOPES = {"chemistry", "biology", "all"}
GENERIC = ("实验室", "请问", "有没有", "应该", "是否", "如何", "规定", "要求", "一下")


@lru_cache(maxsize=1)
def load_pilot() -> dict:
    path = Path(__file__).with_name("reference_pilot.json")
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("kind") != "read_only_reference_pilot" or data.get("schema_version") != 1:
        raise ValueError("unsupported reference corpus")
    return data


def tokens(value: str) -> Counter:
    text = value.lower()
    for phrase in GENERIC:
        text = text.replace(phrase, "")
    runs = re.findall(r"[\u4e00-\u9fff]+|[a-z0-9]+", text)
    result = Counter()
    for run in runs:
        if re.fullmatch(r"[a-z0-9]+", run) or len(run) == 1:
            result[run] += 1
        else:
            result.update(run[i : i + 2] for i in range(len(run) - 1))
    return result


def search_references(query: str, scope: str = "chemistry", limit: int = 3, *, corpus=None) -> dict:
    query = query.strip()
    if not query or len(query) > 200:
        raise ValueError("query must contain 1 to 200 characters")
    if scope not in SCOPES or not 1 <= limit <= 5:
        raise ValueError("invalid scope or limit")
    data = load_pilot() if corpus is None else corpus
    output = {"query": query, "scope": scope, "engine": "lexical_reference_v0", "corpus_version": "pilot-20261020-v0", "model_inference_available": False, "status": "not_found", "reason": "", "results": [], "warnings": data["warnings"]}
    # No approved phone-use rule was collected. Never infer a ban from other rules.
    if any(word in query.lower() for word in ("手机", "smartphone", "phone", "玩游戏")):
        output["reason"] = "未收录适用的手机使用条款；不能由吸烟、着装或其他学院规定推导禁令。"
        return output
    topics = {topic for topic, words in TOPICS.items() if any(w in query for w in words)}
    if not topics:
        output["reason"] = "本轮小语料没有对应主题依据；不生成无来源条款。"
        return output
    clauses = [c for c in data["clauses"] if c["topic"] in topics and (scope == "all" or c["scope"] == scope)]
    if not clauses:
        output["reason"] = "所选适用范围内没有对应参考条款；不跨学院自动套用。"
        return output
    documents = [tokens(" ".join([c["title"], c["excerpt"], c["summary"], *c["keywords"]])) for c in clauses]
    frequency = Counter(t for doc in documents for t in doc)
    idf = {term: math.log((len(documents) + 1) / (n + 1)) + 1 for term, n in frequency.items()}
    q = tokens(query)
    qnorm = math.sqrt(sum((q[t] * idf.get(t, 1)) ** 2 for t in q))
    matches = []
    for clause, doc in zip(clauses, documents):
        dnorm = math.sqrt(sum((value * idf[t]) ** 2 for t, value in doc.items()))
        score = sum(q[t] * doc[t] * idf[t] ** 2 for t in q if t in doc) / (qnorm * dnorm or 1)
        if score > 0:
            matches.append({**clause, "rank_score": round(score, 6), "rank_score_meaning": "词项相关性排序分数，不是风险或模型置信度"})
    matches.sort(key=lambda c: (-c["rank_score"], c["id"]))
    output["results"] = matches[:limit]
    if output["results"]:
        output["status"] = "reference_matches"
        output["reason"] = "找到了可追溯的参考摘录；相关性不代表适用性已审核或图片风险已确认。"
    else:
        output["reason"] = "没有足够词项重合的参考摘录，不返回凑数结果。"
    return output


def pilot_image_path(image_id: str) -> Path | None:
    data = load_pilot()
    if image_id not in {item["id"] for item in data["visuals"]} or not re.fullmatch(r"P\d{3}", image_id):
        return None
    root = Path(__file__).resolve().parents[2]
    directory = (root / "data/reference/pilot_20261020/images").resolve()
    path = (directory / (image_id + ".png")).resolve()
    if not directory.is_relative_to(root) or not path.is_relative_to(directory) or not path.is_file():
        return None
    return path
