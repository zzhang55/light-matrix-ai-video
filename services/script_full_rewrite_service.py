"""Discuss and preview a whole-script rewrite without mutating CreationRun.

This service sits beside the selected-passage rewrite service.  It accepts the
merchant's current draft, so repeated revisions build on what is visible in
the editor instead of silently returning to the original AI script.
"""

from __future__ import annotations

import json
import re

from services.text_model_client import LLMCallError, chat_json


class ScriptFullRewriteError(ValueError):
    """Safe, user-facing failure from whole-script collaboration."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = int(status)


def _text(value, limit=0):
    result = str(value or "").strip()
    return result[:limit].rstrip() if limit and len(result) > limit else result


def _extract_json_object(raw):
    source = _text(raw)
    fenced = re.search(r"```(?:json)?\s*(.*?)```", source, re.S | re.I)
    candidates = [fenced.group(1).strip(), source] if fenced else [source]
    decoder = json.JSONDecoder()
    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
        for match in re.finditer(r"\{", candidate):
            try:
                parsed, _ = decoder.raw_decode(candidate[match.start():])
                if isinstance(parsed, dict):
                    return parsed
            except json.JSONDecodeError:
                continue
    raise ScriptFullRewriteError("AI 返回的整版建议无法读取，请再试一次", 502)


def _normalize_segments(raw_segments):
    if not isinstance(raw_segments, list) or not 2 <= len(raw_segments) <= 6:
        raise ScriptFullRewriteError("当前脚本段落不完整，请刷新后再试")
    result = []
    seen = set()
    for item in raw_segments:
        if not isinstance(item, dict):
            raise ScriptFullRewriteError("当前脚本段落无法读取，请刷新后再试")
        segment_id = _text(item.get("segment_id") or item.get("segmentId"), 80)
        exact_text = _text(item.get("exact_text") or item.get("exactText"))
        if not segment_id or segment_id in seen or not exact_text:
            raise ScriptFullRewriteError("当前脚本段落不完整，请刷新后再试")
        if len(exact_text) > 160:
            raise ScriptFullRewriteError("当前单段台词过长，请先手动精简")
        seen.add(segment_id)
        result.append({"segment_id": segment_id, "exact_text": exact_text})
    return result


def _normalize_history(raw_history):
    if not isinstance(raw_history, list):
        return []
    result = []
    for item in raw_history[-8:]:
        if not isinstance(item, dict):
            continue
        role = _text(item.get("role")).lower()
        content = _text(item.get("content"), 240)
        if role in {"user", "assistant"} and content:
            result.append({"role": role, "content": content})
    return result


def _spoken_character_count(segments):
    joined = "".join(item["exact_text"] for item in segments)
    return len(re.sub(r"[\s，。！？、；：,.!?;:'\"“”‘’（）()\[\]《》—…-]", "", joined))


def _measured_fact_tokens(value):
    source = str(value or "")
    pattern = re.compile(
        r"(?:\d+(?:\.\d+)?|[零〇一二两三四五六七八九十百千万]+)\s*"
        r"(?:元|块|分钟|小时|年|次|折|斤|公里)"
    )
    return {re.sub(r"\s+", "", item) for item in pattern.findall(source)}


def _validate_proposal(proposal_segments, visual_brief, current_segments, locked_context, duration):
    expected_ids = [item["segment_id"] for item in current_segments]
    actual_ids = [item["segment_id"] for item in proposal_segments]
    if actual_ids != expected_ids:
        raise ScriptFullRewriteError("AI 改动了脚本结构，这版没有应用，请再试一次", 502)

    character_count = _spoken_character_count(proposal_segments)
    maximum = 65 if int(duration or 15) <= 15 else 120
    if character_count < 20:
        raise ScriptFullRewriteError("AI 返回的整版台词过短，请换个方向再试", 502)
    if character_count > maximum:
        raise ScriptFullRewriteError(
            f"AI 返回的整版台词有 {character_count} 个字，超过 {maximum} 字上限",
            502,
        )
    if not 4 <= len(visual_brief) <= 600:
        raise ScriptFullRewriteError("AI 返回的画面想法不完整，请再试一次", 502)

    full_proposal = "".join(item["exact_text"] for item in proposal_segments)
    full_proposal += "\n" + visual_brief
    source_facts = json.dumps(
        {
            "current_segments": current_segments,
            "locked_context": locked_context if isinstance(locked_context, dict) else {},
        },
        ensure_ascii=False,
    )
    allowed_tokens = _measured_fact_tokens(source_facts)
    proposed_tokens = _measured_fact_tokens(full_proposal)
    unsupported = sorted(proposed_tokens - allowed_tokens)
    if unsupported:
        raise ScriptFullRewriteError(
            f"AI 加入了未确认的数字信息（{'、'.join(unsupported[:3])}），这版没有应用",
            502,
        )


def collaborate_script_rewrite(
    *,
    action,
    instruction,
    current_segments,
    visual_brief,
    history=None,
    locked_context=None,
    target_duration=15,
    chat_json_fn=chat_json,
):
    """Return discussion guidance or one whole-script preview proposal."""

    normalized_action = _text(action).lower()
    if normalized_action not in {"discuss", "rewrite"}:
        raise ScriptFullRewriteError("整体修改操作无效")
    request = _text(instruction)
    if len(request) < 2:
        raise ScriptFullRewriteError("请先说说整条脚本想往什么方向改")
    if len(request) > 300:
        raise ScriptFullRewriteError("整体修改要求不能超过 300 个字")
    segments = _normalize_segments(current_segments)
    current_visual = _text(visual_brief)
    if not 4 <= len(current_visual) <= 600:
        raise ScriptFullRewriteError("当前画面想法不完整，请先补充后再试")
    conversation = _normalize_history(history)
    context = locked_context if isinstance(locked_context, dict) else {}
    duration = 15 if int(target_duration or 15) <= 15 else 30
    copy_length_rule = (
        "建议 38 至 60 个中文字符，绝不能超过 65 个字"
        if duration == 15 else
        "建议 75 至 100 个中文字符，绝不能超过 120 个字"
    )

    current_draft = {
        "segments": segments,
        "visual_brief": current_visual,
    }
    shared_rules = f"""
当前商家可见草稿：
{json.dumps(current_draft, ensure_ascii=False)}

已锁定门店与套餐上下文：
{json.dumps(context, ensure_ascii=False)}

本轮页面内对话：
{json.dumps(conversation, ensure_ascii=False)}

商家刚刚说：
{request}

共同边界：
1. 只讨论或修改当前这条约 {duration} 秒的本地生活短视频脚本。
2. 当前草稿是唯一修改起点，不回退到更早原稿。
3. 不新增价格、时长、优惠、地址、资质、排名、疗效、人物、服务或门店设施事实；事实中的数字必须保持原写法。
4. 不作医疗承诺，不制造过度焦虑。
5. 画面不要字幕、价格卡、贴纸、角标、片尾文字或任何屏幕文字。
""".strip()

    if normalized_action == "discuss":
        prompt = f"""
你正在和商家讨论如何把一条平淡的短视频脚本改得更有效。现在只分析和讨论，不写新台词，不覆盖草稿。只返回严格 JSON。

{shared_rules}

返回：
{{"reply":"用商家听得懂的话说明当前最值得改的地方，并回应他的方向，80至160字","directions":[{{"label":"8字以内方向名","instruction":"一条可直接用于整版修改的具体要求"}}]}}

规则：
1. directions 返回 2 至 3 条，彼此要有明显区别，并真正针对当前脚本。
2. reply 可以提出最多一个关键问题；信息足够时直接给判断，不反复追问。
3. 不输出改写后的句子，不返回 segments 或 visual_brief。
""".strip()
        max_tokens = 420
        temperature = 0.5
    else:
        prompt = f"""
按照商家已经表达的整体方向，重写当前整条脚本并同步调整画面想法。先给预览，不直接保存。只返回严格 JSON。

{shared_rules}

返回：
{{"reply":"一句简短说明","change_summary":"不超过80字，说明钩子、正文、结尾和画面分别怎么变了","segments":[{{"segment_id":"必须照抄原ID","exact_text":"完整新台词"}}],"visual_brief":"完整的新画面想法"}}

规则：
1. segments 数量、顺序和 segment_id 必须与当前草稿完全一致，只改 exact_text。
2. 第一段必须是前3秒强钩子；中间段讲清价值；最后一段做自然、低压力的到店邀请。
3. 全部 exact_text 合计{copy_length_rule}。
4. 保留当前脚本中仍然正确的事实和核心卖点，不要为了“更有创意”改掉事实。
5. visual_brief 要与新口播统一，并明确写出无字幕、无屏幕文字；没有参考图证据的门头、外立面或房间不得新增。
""".strip()
        max_tokens = 760
        temperature = 0.45

    try:
        content, _ = chat_json_fn(
            [
                {
                    "role": "system",
                    "content": (
                        "你是本地生活短视频脚本共创编辑。"
                        "尊重商家的模糊感受，给出具体方向，同时严格保护已确认事实。"
                    ),
                },
                {"role": "user", "content": prompt},
            ],
            max_tokens=max_tokens,
            temperature=temperature,
            timeout_seconds=20,
            max_attempts=2,
            retry_categories={
                "network_error",
                "rate_limited",
                "provider_unavailable",
            },
            total_timeout_seconds=24,
            queue_timeout_seconds=6,
        )
    except LLMCallError as exc:
        raise ScriptFullRewriteError(str(exc), 503) from exc

    parsed = _extract_json_object(content)
    reply = _text(parsed.get("reply"), 240)
    if not reply:
        raise ScriptFullRewriteError("AI 没有给出可用回复，请再试一次", 502)

    if normalized_action == "discuss":
        directions = []
        for item in parsed.get("directions") or []:
            if not isinstance(item, dict):
                continue
            label = _text(item.get("label"), 16)
            direction = _text(item.get("instruction"), 160)
            if label and direction:
                directions.append({"label": label, "instruction": direction})
        if not 2 <= len(directions) <= 3:
            raise ScriptFullRewriteError("AI 没有给出清楚的修改方向，请再试一次", 502)
        return {
            "action": "discuss",
            "reply": reply,
            "directions": directions,
            "proposal": None,
        }

    proposal_segments = _normalize_segments(parsed.get("segments"))
    proposed_visual = _text(parsed.get("visual_brief"))
    _validate_proposal(
        proposal_segments,
        proposed_visual,
        segments,
        context,
        duration,
    )
    return {
        "action": "rewrite",
        "reply": reply,
        "directions": [],
        "proposal": {
            "change_summary": _text(parsed.get("change_summary"), 160)
            or "已按当前方向调整整版口播和画面想法。",
            "segments": proposal_segments,
            "visual_brief": proposed_visual,
            "spoken_character_count": _spoken_character_count(proposal_segments),
        },
    }
