"""Generate a preview replacement for one selected script passage.

The result is deliberately ephemeral.  Applying it and confirming the final
script remain separate user actions owned by the existing CreationRun flow.
"""

from __future__ import annotations

import json
import re

from services.text_model_client import LLMCallError, chat_json


class ScriptSegmentRewriteError(ValueError):
    """Safe, user-facing failure from a local script rewrite request."""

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
    raise ScriptSegmentRewriteError("AI 返回的修改建议无法读取，请再试一次", 502)


def rewrite_script_segment(
    *,
    selected_text,
    instruction,
    segment_text,
    content_kind="dialogue",
    locked_context=None,
    chat_json_fn=chat_json,
):
    """Return one replacement without mutating the selected script."""

    selected = _text(selected_text)
    request = _text(instruction)
    full_segment = _text(segment_text)
    kind = _text(content_kind).lower() or "dialogue"
    if kind not in {"dialogue", "visual"}:
        raise ScriptSegmentRewriteError("局部修改目标无效")
    if not selected:
        raise ScriptSegmentRewriteError("请先选中要让 AI 修改的文字")
    if len(selected) > 160:
        raise ScriptSegmentRewriteError("一次最多选中 160 个字")
    if len(request) < 2:
        raise ScriptSegmentRewriteError("请说明这段想怎么改")
    if len(request) > 200:
        raise ScriptSegmentRewriteError("修改要求不能超过 200 个字")
    if selected not in full_segment:
        raise ScriptSegmentRewriteError("选中的文字已经变化，请重新选中")

    target_label = "画面想法" if kind == "visual" else "门店短视频口播"
    kind_rules = (
        """
3. 只修改画面表达，不生成、改写或解释口播台词。
4. 可以增加光影、色彩、文化意象、原创神话氛围和拍摄风格，但不复刻具体影视或商业 IP 造型。
5. 不新增价格、时长、优惠、地址、资质、疗效、人物身份或门店设施事实。
6. replacement 不超过 200 个字，优先与原文长度接近。
""".strip()
        if kind == "visual"
        else """
3. 保持原意和说话作用，除非商家明确要求删减。
4. 不新增价格、时长、优惠、地址、资质、排名、疗效、人物或场景事实。
5. 不作疗效承诺，不制造过度焦虑。
6. replacement 不超过 160 个字，优先与原文长度接近。
""".strip()
    )
    prompt = f"""
只改写一段{target_label}中被选中的文字，只返回 JSON。

当前整段台词：
{full_segment}

被选中的文字：
{selected}

商家的修改要求：
{request}

已锁定的本次上下文：
{json.dumps(locked_context if isinstance(locked_context, dict) else {}, ensure_ascii=False)}

返回：
{{"replacement":"只放可直接替换选中文字的新版本"}}

规则：
1. 只返回 replacement，不要解释、不要 Markdown。
2. 不改写未选中文字，不返回整段台词。
{kind_rules}
""".strip()
    try:
        content, _ = chat_json_fn(
            [
                {
                    "role": "system",
                    "content": (
                        "你是本地生活短视频局部编辑。"
                        "只修改用户选中的目标，不编造门店事实。"
                    ),
                },
                {"role": "user", "content": prompt},
            ],
            max_tokens=260,
            temperature=0.35,
            timeout_seconds=16,
            max_attempts=2,
            retry_categories={
                "network_error",
                "rate_limited",
                "provider_unavailable",
            },
            total_timeout_seconds=18,
            queue_timeout_seconds=6,
        )
    except LLMCallError as exc:
        raise ScriptSegmentRewriteError(str(exc), 503) from exc

    replacement = _text(_extract_json_object(content).get("replacement"))
    if not replacement:
        raise ScriptSegmentRewriteError("AI 没有给出可用的修改，请换个说法再试", 502)
    maximum_replacement = 200 if kind == "visual" else 160
    if len(replacement) > maximum_replacement:
        raise ScriptSegmentRewriteError("AI 返回的修改过长，请要求它再精简一次", 502)
    return {
        "selected_text": selected,
        "replacement": replacement,
    }
