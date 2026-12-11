"""Text-model adapter for the group-buy director planning domain.

The model only proposes a structure.  Duration, dialogue coverage, costs and
the plan hash are validated or replaced by ``group_buy_director_service``.
"""

from __future__ import annotations

import copy
import json

from services.text_model_client import config as text_model_config


_SYSTEM_PROMPT = """你是本地生活团购短视频的技术导演。商家已经确认了一条独立画面轨和一条独立口播轨。你只能选择 Seedance 2.0 的技术切点，不能重新安排、改写或绑定画面与口播。

输出一个 JSON 对象，根字段必须是 execution_plan。execution_plan 必须包含：
- rationale：一句话解释为什么选择这些技术切点和分段；
- total_duration_seconds：必须等于 confirmed_script.target_duration；
- segment_count：1 至 3 的整数；
- segments：按顺序排列，每项只填写 index、start_seconds、end_seconds、duration_seconds、transition、reference_strategy；
- required_asset_roles：必须原样沿用 confirmed_script 的素材需求与 visual_beats.reference_roles。

硬规则：
1. 每个生成片段 4 至 15 秒，各段时长之和等于总时长。
2. 切点不能落在任何 dialogue_segments 的 start/end 区间内部；允许切在静音空档、口播段边界或自然画面节点。
3. 不要返回 dialogue、visual_intent、dialogue_segment_ids 或 visual_beat_ids；系统会按时间重叠从确认双轨确定性汇总，模型无权填写。
4. reference_strategy 固定填 locked_assets，不得声称会传入上一段的真实尾帧。
5. 不新增未确认的价格、服务时长、疗效、人物或门店事实。
6. 只返回 JSON，不解释规则。
"""


def generate_group_buy_director_plan(payload, *, chat_json_fn):
    """Ask the configured text model for one untrusted plan proposal."""

    source = copy.deepcopy(payload or {})
    user_payload = {
        "instruction": str(source.get("instruction") or "").strip()[:500],
        "confirmed_script": source.get("script_draft") or {},
        "confirmed_store_and_offer": source.get("locked_context") or {},
        "constraints": source.get("constraints") or {},
        "safe_fallback_reference": source.get("deterministic_plan") or {},
    }
    response = chat_json_fn(
        [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {
                "role": "user",
                "content": json.dumps(
                    user_payload,
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
            },
        ],
        max_tokens=1800,
        temperature=0.2,
        thinking_type="disabled",
        total_timeout_seconds=20,
        max_attempts=1,
    )
    content = response[0] if isinstance(response, tuple) else response
    if isinstance(content, dict):
        result = content
    else:
        raw = str(content or "").strip()
        if raw.startswith("```"):
            lines = raw.splitlines()
            raw = "\n".join(lines[1:-1]).strip() if len(lines) > 2 else ""
        try:
            result = json.loads(raw)
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ValueError(
                "director model response must be valid JSON"
            ) from exc
    if not isinstance(result, dict):
        raise ValueError("director model response must be a mapping")
    return result


def build_group_buy_director_planner(*, chat_json_fn):
    """Return no planner when the model is unconfigured, enabling fallback."""

    if not text_model_config().get("api_key"):
        return None

    def planner(payload):
        return generate_group_buy_director_plan(
            payload,
            chat_json_fn=chat_json_fn,
        )

    return planner
