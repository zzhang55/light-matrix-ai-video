"""Material-aware storyboard direction for one local-life Seedance task."""

from __future__ import annotations

import copy
import hashlib
import json
import math
import re

from services.text_model_client import LLMCallError, chat_json, last_call


STORYBOARD_PROMPT_ID = "local-life-storyboard-director"
STORYBOARD_PROMPT_VERSION = "1.9.0"
STORYBOARD_VERSION = "local-life-storyboard/v1"
STORYBOARD_SYSTEM_PROMPT = """
你是本地生活 15 秒竖屏视频的分镜导演。根据冻结脚本和已经绑定的真实素材，重新安排可执行镜头；不重写广告文案，不编写供应商 API 参数。只返回一个严格 JSON 对象，不要 Markdown 或解释。

最高优先级：
1. `locked_dialogue` 是唯一台词真源。把它按原顺序切成 `dialogue_phrases`；所有短语逐字拼接后必须完全等于 `locked_dialogue`。每个 segment_id 内的短语拼接也必须完全等于 `selected_script.dialogue_segments[].exact_text`。`selected_script.full_dialogue` 可能含展示换行，这些段间换行不是口播内容。
2. 每个短语只能进入一个镜头，不得增删、改写、重复台词，不得增加价格、时长、项目、福利、预约规则或 CTA。
3. 输出 4–7 个镜头，默认 5 镜；只有确实存在新的动作阶段或新的消费证据时才增加到 6–7 镜，绝不能只为拆台词而增加镜头。时间连续、无重叠、无留白并覆盖 0–15 秒。单镜不超过 4.2 秒；无台词镜头不超过 2.8 秒。每镜去掉标点后的口播字数必须小于等于“镜头秒数 × 5.5 + 1”；较长的同一 segment 必须拆成多个 `dialogue_phrases`，按原文顺序跨相邻镜头连续播放。
4. 每镜只安排一个主要动作，并填写 shot_size、angle、composition、movement、focus。优先按照 `selected_script.visual_route.director_event_blueprint` 组织五镜。具体服务项目只允许在一个镜头中成为主体；精油、艾灸、推拿、热敷等套餐组成由锁定口播完整表达，不需要逐项入画。`scene_mode=generated_life_context` 的镜头必须真正发生在办公桌边、居家座位、通勤座位或单肩包等通用日常生活局部，不能继续出现护理床、服务位、店员或调理后的放松姿态；这类镜头不绑定门店参考图，不生成可读品牌、公司、住宅身份或商家信息。`scene_mode=store_reference` 的门店镜头只使用已绑定的一处真实场景；非服务镜头优先拍迎接、引导、起身整理或离开，不要继续拍调理状态。生活场景与门店场景可以硬切；同一场景组内部保持人物外观、摄影轴线、曝光和主光方向连续。
5. `reference_requirement_ids` 只能引用 `asset_bindings` 中已经绑定的素材位；每个必选素材位至少使用一次。`generated_life_context` 镜头可以填空数组，表示这一镜完全按文字生成通用生活局部；不得为了满足素材使用而把门店参考图塞进生活场景。镜头中即使出现纯文字生成的虚构人物，也不得把场景或产品冒充人物素材位。
6. 严格服从 `asset_plan.person.strategy`：`generated_character` 只允许出现 `selected_script` 画面要求明确提到的虚构顾客或员工，人物由文字生成，因此每镜 `visible_person_requirement_ids` 必须为空数组；虚构只代表不绑定真实身份，画面必须描述为中国城市生活中的真人写实摄影风格，保持真实皮肤、毛发、衣料、光影和人体动作，禁止动漫、卡通、插画、3D 或 CG 造型；同一角色保持外貌连续，不同角色不得复制脸。`brand_person` 的已绑定人物只能扮演素材位声明的店员、店长或技师角色，镜内清晰人物必须写入 `visible_person_requirement_ids` 并同时引用对应已绑定人物素材位，镜内台词与绑定角色匹配；只有冻结脚本的画面要求明确写了匿名、不露脸顾客局部时，才允许一位与店员明显不同的成年顾客以背影、肩颈、手臂或身体局部入画，该顾客不得露脸、不得穿店员服装、不得对口型，且不写入 `visible_person_requirement_ids`。全片只允许这一位匿名顾客；顾客跨镜保持相同肤色、发型或遮挡方式、衣着或盖巾、服务位置和身体朝向，已进入服务姿态后不得换床位或座位。不得让店员参考人物扮演顾客，不得生成复制人、第二位顾客、额外路人或镜中人影。`no_people` 全程不得出现人物、路人、人体局部、人影或倒影。任何模式下声音跨切到环境镜头时都要写明原声连续。
7. 静态图片只证明其中可见内容，不证明动作已经发生。不要融合无关空间，不要求模型生成可读招牌、价格、字幕、团购卡、二维码、Logo、水印、界面或结尾卡；不添加 BGM，只保留锁定台词、自然环境声和克制动作声。
8. `selected_script.visual_route` 是创作方向，其中的 `service_visual_budget`、`non_service_event_pool` 和 `director_event_blueprint` 用来帮助你从源头设计画面，不是内容质检题目。不要为了证明口播中的每个套餐组成而增加服务镜头。`selected_script.visual_beats` 只是脚本阶段的粗粒度语义参考，其中的时间和台词归属不是最终分镜约束；必须按本规则重新切镜和分配短语，不能把长 segment 整段照搬进原粗节拍时间。
9. 唯一的服务点缀镜头必须优先可执行和物理稳定：店员服务镜头中恰好只有店员的两只手执行动作，顾客手臂保持收起或在构图外。若选择按摩、推拿或开穴，只表现一次接触或一次同向移动；精油瓶只做拿起、放下或取用中的一个动作；艾灸器具与皮肤保持固定安全距离，不接触皮肤，火点小且稳定，不出现夸张明火。不要在同一镜头叠加多个手部、器具或服务动作，也不要再增加第二个具体服务镜头。
10. 人物服务类脚本的每个镜头都必须继续呈现店员或同一位顾客，并完成一个可见动作变化；最后一镜必须落在“服务动作完成后人物状态发生变化”上。禁止用无人房间、空护理床、单独用品、热敷包静止、人物保持趴卧或泛泛的“干净场景”作为收尾。

输出结构：
{
  "duration_seconds": 15,
  "dialogue_phrases": [
    {"phrase_id":"p1","segment_id":"原台词段ID","exact_text":"逐字原文"}
  ],
  "shots": [
    {
      "shot_id":"shot_1",
      "start_seconds":0,
      "end_seconds":2.5,
      "purpose":"本镜作用",
      "visual":"画面中可见什么",
      "primary_action":"主体发生的一个动作变化",
      "scene_mode":"store_reference或generated_life_context",
      "camera":{"shot_size":"","angle":"","composition":"","movement":"","focus":""},
      "reference_requirement_ids":["已绑定素材位ID"],
      "visible_person_requirement_ids":[],
      "dialogue_phrase_ids":["p1"],
      "sound_continuity":"声音关系",
      "transition":"hard_cut"
    }
  ]
}
""".strip()

_ID_PATTERN = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
_PUNCTUATION_PATTERN = re.compile(
    r"[\s，。！？、；：,.!?;:'\"“”‘’（）()\[\]《》—…-]"
)
_STATIC_FILL_PATTERNS = (
    "固定展示",
    "静止展示",
    "静态展示",
    "停留展示",
    "镜头停稳",
    "无动作",
    "慢放展示",
    "保持静止",
    "维持静止",
    "保持稳定状态",
    "维持稳定状态",
    "整体画面稳定",
    "保持服务完成后的稳定状态",
    "保持趴卧",
    "保持放松",
    "保持不动",
    "停留在",
)
_FORBIDDEN_VISUAL_PATTERNS = (
    "字幕",
    "价格贴纸",
    "团购卡",
    "二维码",
    "水印",
    "logo",
    "界面",
    "结尾卡",
    "背景音乐",
    "bgm",
)
_PERSON_STRATEGIES = {"brand_person", "generated_character", "no_people"}
_CUSTOMER_PATTERN = re.compile(
    r"顾客|客人|体验者|消费者|用户|宝妈|妈妈|孕妇|产妇|上班族"
)
_VISIBLE_CUSTOMER_ACTION_PATTERN = re.compile(
    r"(顾客|客人|体验者|消费者|用户|宝妈|妈妈|孕妇|产妇|上班族)"
    r".{0,8}(走|推|躺|坐|伸|进入|进门|出门|看向|拿起|转身|抚摸|放松|展开)"
)
_CUSTOMER_OFFSCREEN_PATTERN = re.compile(
    r"(顾客|客人|体验者|消费者|用户|宝妈|妈妈|孕妇|产妇|上班族)"
    r".{0,6}(画外音|画外|镜头外|主观视角)"
)
_ANONYMOUS_CUSTOMER_PARTIAL_PATTERN = re.compile(
    r"匿名|不露脸|不露正脸|背对镜头|背影|肩颈|肩部|颈部|后脑|"
    r"背部|后背|腰背|肩背|皮肤|手臂|手部|身体局部|"
    r"人物局部|局部入画|局部特写|局部"
)
_CLEAR_CUSTOMER_IDENTITY_PATTERN = re.compile(
    r"露脸|正脸|面部|脸部|五官|对口型|看向镜头|全身|上半身|半身"
)
_STAFF_PATTERN = re.compile(
    r"老板|店员|员工|技师|产康师|护理师|理疗师|按摩师|顾问|"
    r"工作人员|服务人员|主播"
)
_STAFF_OFFSCREEN_PATTERN = re.compile(
    r"(老板|店员|员工|技师|产康师|护理师|理疗师|按摩师|顾问|"
    r"工作人员|服务人员|主播).{0,6}"
    r"(画外音|画外|镜头外|主观视角)"
)
_GENERIC_PERSON_PATTERN = re.compile(
    r"(?<!无)人物|成年人|女性|男性|女士|先生|年轻人|老人|儿童"
)
_HUMAN_PART_PATTERN = re.compile(
    r"人脸|面部|手部|双手|手臂|身体|背影|路人|人影|镜中人|人物倒影"
)


class StoryboardGenerationError(RuntimeError):
    """A storyboard failure that never falls back to rewritten dialogue."""

    def __init__(self, message, *, errors=None, diagnostic=None):
        super().__init__(message)
        self.errors = list(errors or [])
        self.diagnostic = dict(diagnostic or {})


def _text(value):
    return str(value or "").strip()


def _float(value, label):
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label}必须是数字") from exc
    if result < 0:
        raise ValueError(f"{label}不能小于0")
    return round(result, 3)


def _text_list(value, label):
    if not isinstance(value, list):
        raise ValueError(f"{label}必须是数组")
    result = []
    for raw in value:
        item = _text(raw)
        if not item:
            raise ValueError(f"{label}不能包含空值")
        if item not in result:
            result.append(item)
    return result


def _spoken_character_count(value):
    return len(_PUNCTUATION_PATTERN.sub("", str(value or "")))


def _locked_dialogue(script_json):
    segments = (
        script_json.get("dialogue_segments")
        if isinstance(script_json.get("dialogue_segments"), list)
        else []
    )
    segment_texts = [
        str(item.get("exact_text") or "")
        for item in segments
        if isinstance(item, dict)
    ]
    locked = "".join(segment_texts)
    if not locked:
        raise ValueError("选中脚本缺少锁定台词")
    stored = script_json.get("full_dialogue")
    if isinstance(stored, str) and stored:
        stored_with_separators = "\n".join(segment_texts)
        if stored not in {locked, stored_with_separators}:
            raise ValueError(
                "选中脚本的 full_dialogue 与锁定台词段不一致"
            )
    return locked


def storyboard_system_prompt():
    """Return the compact, service-owned director prompt."""
    return STORYBOARD_SYSTEM_PROMPT


def storyboard_prompt_metadata():
    source = storyboard_system_prompt()
    return {
        "id": STORYBOARD_PROMPT_ID,
        "name": "素材后分镜导演策略",
        "version": STORYBOARD_PROMPT_VERSION,
        "prompt_sha256": hashlib.sha256(
            source.encode("utf-8")
        ).hexdigest(),
    }


def _dialogue_segments(script_json):
    rows = (
        script_json.get("dialogue_segments")
        if isinstance(script_json.get("dialogue_segments"), list)
        else []
    )
    if not rows:
        raise ValueError("选中脚本缺少 dialogue_segments")
    result = []
    seen = set()
    for index, raw in enumerate(rows, 1):
        if not isinstance(raw, dict):
            raise ValueError("锁定台词段格式无效")
        segment_id = _text(raw.get("segment_id")) or f"dialogue_{index}"
        if not _ID_PATTERN.fullmatch(segment_id) or segment_id in seen:
            raise ValueError("锁定台词段 ID 无效或重复")
        exact_text = raw.get("exact_text")
        if not isinstance(exact_text, str) or not exact_text:
            raise ValueError("锁定台词段缺少原文")
        visibility = _text(raw.get("visibility")) or "voice_over"
        if visibility not in {"off_screen", "on_screen", "voice_over"}:
            raise ValueError("锁定台词段 visibility 无效")
        seen.add(segment_id)
        result.append({
            "segment_id": segment_id,
            "speaker_role": _text(raw.get("speaker_role")) or "画外音",
            "visibility": visibility,
            "exact_text": exact_text,
            "delivery": _text(raw.get("delivery")),
        })
    return result


def _shot_spoken_capacity(duration):
    """Return the validator's deterministic spoken-character budget."""

    return max(0, int(math.floor(float(duration) * 5.5 + 1 + 1e-9)))


def _spoken_prefix_length(value, spoken_budget):
    """Return an exact-text prefix containing at most ``spoken_budget`` chars.

    Punctuation immediately following the last spoken character stays with
    that phrase.  This lets a segment cross a visual cut without rewriting or
    dropping any of the merchant-confirmed text.
    """

    if not value or spoken_budget <= 0:
        return 0
    spoken = 0
    cutoff = 0
    for index, character in enumerate(value):
        is_spoken = _spoken_character_count(character) > 0
        if is_spoken and spoken >= spoken_budget:
            break
        if is_spoken:
            spoken += 1
        cutoff = index + 1
    while (
        cutoff < len(value)
        and _spoken_character_count(value[cutoff]) == 0
    ):
        cutoff += 1
    return cutoff


def _spoken_allocations(shots, total_spoken):
    """Spread locked voice-over text across the model-authored shot timings."""

    capacities = []
    minimums = []
    for raw in shots:
        if not isinstance(raw, dict):
            return None
        try:
            start = float(raw.get("start_seconds"))
            end = float(raw.get("end_seconds"))
        except (TypeError, ValueError):
            return None
        duration = end - start
        if duration <= 0:
            return None
        capacities.append(_shot_spoken_capacity(duration))
        minimums.append(1 if duration > 2.81 else 0)
    if total_spoken > sum(capacities) or total_spoken < sum(minimums):
        return None

    allocations = []
    remaining = total_spoken
    for index, capacity in enumerate(capacities):
        future_capacity = sum(capacities[index + 1:])
        future_minimum = sum(minimums[index + 1:])
        lower = max(minimums[index], remaining - future_capacity)
        upper = min(capacity, remaining - future_minimum)
        if lower > upper:
            return None
        remaining_capacity = sum(capacities[index:])
        proportional = (
            round(remaining * capacity / remaining_capacity)
            if remaining_capacity
            else 0
        )
        allocation = max(lower, min(upper, proportional))
        allocations.append(allocation)
        remaining -= allocation
    if remaining != 0:
        return None
    return allocations


def _guaranteed_shot_timing(shot_count, total_spoken):
    """Return timings that the preflight and runtime repair can both use.

    A balanced four-to-seven-shot board has a guaranteed capacity of 84
    spoken characters.  Very short scripts need a slightly different grid:
    keep four dialogue-bearing shots long enough to cover the full 15 seconds
    and make any additional evidence shots short.  Using this exact helper in
    both places prevents confirmation from accepting a timing shape that the
    deterministic runtime repair cannot reproduce.
    """

    if shot_count not in range(4, 8) or total_spoken < 4:
        return None
    dialogue_shot_count = min(shot_count, total_spoken)
    empty_shot_count = shot_count - dialogue_shot_count
    empty_duration = 1.0 if empty_shot_count else 0.0
    dialogue_duration = (
        15.0 - empty_shot_count * empty_duration
    ) / dialogue_shot_count
    if dialogue_duration <= 0 or dialogue_duration > 4.2 + 1e-9:
        return None

    durations = (
        [dialogue_duration] * dialogue_shot_count
        + [empty_duration] * empty_shot_count
    )
    timings = []
    cursor = 0.0
    for index, duration in enumerate(durations):
        start = round(cursor, 6)
        cursor += duration
        end = 15.0 if index == shot_count - 1 else round(cursor, 6)
        timings.append({
            "start_seconds": start,
            "end_seconds": end,
        })
    allocations = _spoken_allocations(timings, total_spoken)
    if allocations is None:
        return None
    return {
        "timings": timings,
        "allocations": allocations,
        "capacity": sum(
            _shot_spoken_capacity(
                item["end_seconds"] - item["start_seconds"]
            )
            for item in timings
        ),
    }


def _guaranteed_spoken_capacity():
    """Return the capacity shared by every supported balanced shot count."""

    capacities = []
    for shot_count in range(4, 8):
        duration = 15.0 / shot_count
        capacities.append(
            shot_count * _shot_spoken_capacity(duration)
        )
    return min(capacities)


def _rebalance_voice_over_dialogue(storyboard, script_json):
    """Repair timing allocation; never change locked words or visual order.

    The director model sometimes keeps a long coarse visual beat intact and
    puts its whole segment into one short shot.  Phrase boundaries are
    editorial timing, so they can be deterministically redistributed across
    adjacent shots.  On-screen speech may continue over a cutaway; those shots
    receive an explicit same-voice continuity marker so the validator does not
    mistake the cutaway subject for a new speaker.
    """

    if not isinstance(storyboard, dict):
        return None
    shots = storyboard.get("shots")
    if not isinstance(shots, list) or not 4 <= len(shots) <= 7:
        return None
    segments = _dialogue_segments(script_json)
    total_spoken = sum(
        _spoken_character_count(item["exact_text"])
        for item in segments
    )
    if total_spoken <= 0:
        return None
    timing = _guaranteed_shot_timing(len(shots), total_spoken)
    if timing is None:
        return None

    repaired = copy.deepcopy(storyboard)
    repaired_shots = repaired["shots"]
    for shot, shot_timing in zip(repaired_shots, timing["timings"]):
        shot["start_seconds"] = shot_timing["start_seconds"]
        shot["end_seconds"] = shot_timing["end_seconds"]
        shot["dialogue_phrase_ids"] = []

    phrases = []
    segment_index = 0
    segment_offset = 0
    phrase_index = 1
    segment_by_id = {item["segment_id"]: item for item in segments}
    for shot, allocation in zip(
        repaired_shots,
        timing["allocations"],
    ):
        remaining_for_shot = allocation
        while remaining_for_shot > 0 and segment_index < len(segments):
            segment = segments[segment_index]
            remaining_text = segment["exact_text"][segment_offset:]
            prefix_length = _spoken_prefix_length(
                remaining_text,
                remaining_for_shot,
            )
            if prefix_length <= 0:
                return None
            exact_text = remaining_text[:prefix_length]
            spoken = _spoken_character_count(exact_text)
            phrase_id = f"timing_phrase_{phrase_index}"
            phrase_index += 1
            phrases.append({
                "phrase_id": phrase_id,
                "segment_id": segment["segment_id"],
                "exact_text": exact_text,
            })
            shot["dialogue_phrase_ids"].append(phrase_id)
            segment_offset += prefix_length
            remaining_for_shot -= spoken
            if segment_offset >= len(segment["exact_text"]):
                segment_index += 1
                segment_offset = 0
            if spoken == 0 and segment_index >= len(segments):
                break
        if remaining_for_shot != 0:
            return None
        if any(
            segment_by_id[item["segment_id"]]["visibility"] == "on_screen"
            for item in phrases
            if item["phrase_id"] in shot["dialogue_phrase_ids"]
        ) and not _allows_spoken_audio_over_cut(
            shot.get("sound_continuity")
        ):
            existing = _text(shot.get("sound_continuity"))
            shot["sound_continuity"] = (
                f"{existing}；同一人物原声跨切声音连续"
                if existing else
                "同一人物原声跨切声音连续"
            )
    if segment_index != len(segments) or segment_offset != 0:
        return None
    repaired["dialogue_phrases"] = phrases
    return repaired


_LOCAL_FALLBACK_CAMERAS = (
    {
        "shot_size": "中近景",
        "angle": "侧后方平视",
        "composition": "主体位于画面中部，保留动作方向空间",
        "movement": "轻微跟随",
        "focus": "动作开始时的身体状态",
    },
    {
        "shot_size": "近景",
        "angle": "侧上方",
        "composition": "服务部位与操作手位于画面中心",
        "movement": "固定机位",
        "focus": "第一次接触或姿态变化",
    },
    {
        "shot_size": "特写",
        "angle": "俯侧视角",
        "composition": "沿动作轴保留前后移动空间",
        "movement": "短距离横移",
        "focus": "动作推进中的落点变化",
    },
    {
        "shot_size": "中近景",
        "angle": "侧前方",
        "composition": "主体与下一动作方向同时入画",
        "movement": "缓慢侧移",
        "focus": "操作方式或动作阶段的转换",
    },
    {
        "shot_size": "中景",
        "angle": "侧后方低机位",
        "composition": "人物结果动作完整留在画面内",
        "movement": "轻微拉开",
        "focus": "动作完成后的人物状态变化",
    },
)


def _confirmed_offer_components(script_json):
    """Return confirmed service names without price or duration decoration."""
    result = []
    for row in (
        script_json.get("fact_table")
        if isinstance(script_json.get("fact_table"), list)
        else []
    ):
        if (
            not isinstance(row, dict)
            or _text(row.get("source")) != "current_campaign_component"
        ):
            continue
        value = _text(row.get("value"))
        value = re.sub(r"^\s*\d+\s*分钟\s*", "", value)
        value = re.sub(r"\s*\d+(?:\.\d+)?\s*元\s*$", "", value)
        if value and value not in result:
            result.append(value)
    return result[:3]


def _selected_visual_route_id(script_json):
    route = (
        script_json.get("visual_route")
        if isinstance(script_json.get("visual_route"), dict)
        else {}
    )
    route_id = _text(route.get("visual_route_id"))
    if route_id:
        return route_id
    beat_ids = {
        _text(item.get("beat_id"))
        for item in script_json.get("visual_beats") or []
        if isinstance(item, dict)
    }
    if "customer_trigger" in beat_ids:
        return "customer_state_change"
    if "staff_contact" in beat_ids:
        return "staff_action_chain"
    if "component_primary" in beat_ids:
        return "offer_component_handoff"
    return ""


def _life_context_plan(script_json):
    hook = _text(script_json.get("creative_hook"))
    if not hook:
        hook = _text(
            (script_json.get("dialogue_segments") or [{}])[0].get(
                "exact_text"
            )
        )
    if any(term in hook for term in ("回家", "到家", "居家", "沙发", "睡前")):
        return {
            "opening": "居家沙发旁，匿名成年顾客只露肩颈和背影，放下手机后尝试转颈",
            "detail": "同一居家局部里，匿名顾客只露手部和肩部，把手机放到一侧并轻触肩侧",
            "return": "回到同一居家沙发旁，同一匿名顾客把手机放到一侧后自然抬头",
            "payoff": "同一匿名顾客从沙发起身前再次转颈并自然落肩",
        }
    if any(term in hook for term in ("通勤", "地铁", "开车", "堵车", "路上")):
        return {
            "opening": "通勤座位局部里，匿名成年顾客只露肩颈和手臂，结束低头动作后尝试转颈",
            "detail": "同一通勤局部里，匿名顾客只露手部和肩部，调整单肩包后轻触肩侧",
            "return": "回到同一通勤座位局部，同一匿名顾客调整肩包和坐姿后自然抬头",
            "payoff": "同一匿名顾客继续行程前再次转颈并自然落肩",
        }
    return {
        "opening": "办公桌边，匿名成年顾客只露肩颈、手部和背影，结束伏案动作后抬头尝试转颈",
        "detail": "同一办公桌局部里，匿名顾客双手离开键盘并抬手轻触肩侧",
        "return": "回到同一办公桌边，同一匿名顾客双手离开键盘后自然抬头",
        "payoff": "同一匿名顾客继续工作前再次转颈并自然落肩",
    }


def _service_stage_visual_action(service_name, phase):
    """Materialize one visibly different service event from confirmed facts."""
    service = _text(service_name) or "本次服务"
    if "艾灸" in service:
        return (
            f"店员在同一服务位切换到{service}，艾灸器具与服务部位的空间关系清楚可见",
            "店员将艾灸器具从画外移动到服务部位上方并完成落位，器具与皮肤保持安全距离",
        )
    if "精油" in service:
        if phase == "start":
            return (
                f"店员在同一服务位开始{service}，精油取用和肩颈首次接触清楚可见",
                "店员完成一次精油取用后，双手从悬空移动到接触肩颈",
            )
        return (
            f"同一顾客保持不露脸，{service}的操作落点沿肩颈发生明确变化",
            "店员双手从第一落点沿肩颈同向移动到第二落点",
        )
    if "热敷" in service:
        return (
            f"店员在同一服务位开始{service}，热敷用品从画外进入服务部位",
            "店员从一侧拿起热敷用品，移动到服务部位并完成一次覆盖",
        )
    if any(term in service for term in ("推拿", "按摩", "开穴", "经络")):
        action = (
            "店员双手从悬空移动到服务部位并完成第一次接触"
            if phase == "start" else
            "店员双手从第一落点沿同一方向移动到第二落点并自然减力"
        )
        return (
            f"同一顾客保持不露脸，店员正在完成{service}的一个清楚动作阶段",
            action,
        )
    return (
        f"店员在同一顾客、同一服务位开始{service}，操作方式与上一镜明显不同",
        f"店员从上一动作自然收手，改变操作方式后开始{service}",
    )


def _repair_static_storyboard_shots(storyboard):
    """Repair only static filler shots while preserving the director board."""
    if not isinstance(storyboard, dict):
        return None
    shots = storyboard.get("shots")
    if not isinstance(shots, list):
        return None
    repaired = copy.deepcopy(storyboard)
    changed = False
    for shot in repaired["shots"]:
        if not isinstance(shot, dict):
            continue
        visual = _text(shot.get("visual"))
        action = _text(shot.get("primary_action"))
        combined = f"{visual} {action}"
        if not any(term in combined for term in _STATIC_FILL_PATTERNS):
            continue
        changed = True
        for term in _STATIC_FILL_PATTERNS:
            visual = visual.replace(term, "处于当前服务位置")
        shot["visual"] = visual or "同一服务现场中的当前动作阶段"
        if "艾灸" in combined:
            shot["primary_action"] = (
                "艾灸器具从上一位置移动到服务部位上方并完成落位，"
                "器具与皮肤保持安全距离"
            )
        elif "精油" in combined:
            shot["primary_action"] = (
                "精油从画面一侧进入取用位置，双手从悬空移动到接触服务部位"
            )
        elif "热敷" in combined:
            shot["primary_action"] = (
                "热敷用品从画面一侧移动到服务部位并完成覆盖"
            )
        elif _CUSTOMER_PATTERN.search(combined):
            shot["primary_action"] = (
                "顾客从原姿态开始转动肩颈或坐起，并在动作完成后自然停止"
            )
        elif _STAFF_PATTERN.search(combined) or _HUMAN_PART_PATTERN.search(combined):
            shot["primary_action"] = (
                "店员双手从当前落点沿同一方向移动到下一落点并自然松开"
            )
        else:
            shot["primary_action"] = (
                "主体从原位置移动到下一明确落点，动作完成后自然停止"
            )
    return repaired if changed else None


def _fallback_source_indices(rough_beats):
    beat_ids = {
        _text(item.get("beat_id"))
        for item in rough_beats
        if isinstance(item, dict)
    }
    if "customer_trigger" in beat_ids:
        return [0, 0, 1, min(2, len(rough_beats) - 1), min(2, len(rough_beats) - 1)]
    if "staff_contact" in beat_ids:
        return [0, 0, min(1, len(rough_beats) - 1), -1, -1]
    if "component_primary" in beat_ids:
        return [0, 0, min(1, len(rough_beats) - 1), min(1, len(rough_beats) - 1), -1]
    if len(rough_beats) == 1:
        return [0, 0, 0, 0, 0]
    if len(rough_beats) == 2:
        return [0, 0, 1, 1, 1]
    return [0, 0, 1, 1, len(rough_beats) - 1]


def _fallback_primary_actions(
    rough_beats, components, route_id="", life_context=None,
):
    beat_ids = {
        _text(item.get("beat_id"))
        for item in rough_beats
        if isinstance(item, dict)
    }
    route_id = route_id or (
        "customer_state_change" if "customer_trigger" in beat_ids else
        "staff_action_chain" if "staff_contact" in beat_ids else
        "offer_component_handoff" if "component_primary" in beat_ids else
        ""
    )
    accent_name = (
        components[1]
        if route_id == "offer_component_handoff" and len(components) > 1
        else components[0]
        if components else "本次主要服务"
    )
    _, accent_action = _service_stage_visual_action(accent_name, "start")
    if route_id == "customer_state_change":
        life_context = life_context or {}
        return (
            "顾客结束当前生活动作后抬头，尝试转颈并在受限处停下",
            "顾客把手从当前物品移开，抬手轻触紧绷的肩侧",
            accent_action,
            "回到日常生活场景后，顾客放下手机、离开桌面或调整肩包并自然抬头",
            "顾客在继续原本生活动作前再次转颈并自然落肩，动作完成后立即收尾",
        )
    if route_id == "staff_action_chain":
        return (
            "店员从侧身等待转为面向进入画面的顾客，并完成一次迎接手势",
            "店员向一侧移动让出通道，再抬手引导顾客向门店内部移动",
            accent_action,
            "体验结束后顾客从原位起身并整理衣物，店员从一侧进入关系画面",
            "顾客向离开方向移动，店员侧身让出通道并抬手完成送别",
        )
    if route_id == "offer_component_handoff":
        return (
            "顾客从画面一侧进入真实门店场景，店员结束当前整理动作后转身迎接",
            "顾客跟随店员向门店内部移动，店员抬手示意前进方向",
            accent_action,
            "体验结束后顾客起身整理随身物品，店员在一侧等待",
            "顾客带着随身物品向画面外移动，店员转身完成送别",
        )
    stages = (
        "主体进入动作起点并发生第一次位置变化",
        "主体完成第一次接触或姿态变化",
        "主体沿既定方向推进到下一动作阶段",
        "主体改变操作方式并完成阶段转换",
        "主体完成最后动作并自然收尾",
    )
    return tuple(
        f"{stage}；{_text(rough_beats[index].get('primary_action'))}"
        if rough_beats and _text(rough_beats[index].get("primary_action"))
        else stage
        for stage, index in zip(stages, _fallback_source_indices(rough_beats))
    )


def _fallback_visuals_and_purposes(
    rough_beats, source_indices, components, route_id="", life_context=None,
):
    visuals = []
    purposes = []
    for source_index in source_indices:
        source = rough_beats[min(source_index, len(rough_beats) - 1)]
        visuals.append(
            _text(source.get("visual"))
            or "同一真实门店场景中的连续服务动作"
        )
        purposes.append(
            _text(source.get("purpose"))
            or "把粗分镜推进为一个可见的动作阶段"
        )
    accent_name = (
        components[1]
        if route_id == "offer_component_handoff" and len(components) > 1
        else components[0]
        if components else "本次主要服务"
    )
    accent_visual, _ = _service_stage_visual_action(accent_name, "start")
    if route_id == "staff_action_chain":
        visuals[:] = [
            "同一真实门店场景里，匿名成年顾客从画面一侧进入，店员转身迎接",
            "店员与顾客保持人物关系中景，店员侧身让出通道并抬手引导方向",
            accent_visual,
            "体验结束后同一顾客已经起身整理衣物，店员从一侧回到关系画面",
            "同一顾客向画面外移动，店员侧身让出通道并抬手送别",
        ]
        purposes[:] = [
            "用迎接建立到店关系",
            "用引导动作推进到店过程",
            f"用一次{accent_name}作为服务点缀",
            "跳到体验结束后的起身整理",
            "用店员送别和顾客离开完成关系叙事",
        ]
    elif route_id == "offer_component_handoff":
        visuals[:] = [
            "同一真实门店场景里，匿名成年顾客从画面一侧进入，店员结束整理后转身迎接",
            "同一顾客跟随店员向画面内部移动，店员抬手示意前进方向",
            accent_visual,
            "体验结束后同一顾客已经起身，整理随身物品，店员在一侧等待",
            "同一顾客带着随身物品向画面外移动，店员转身完成送别",
        ]
        purposes[:] = [
            "建立进入门店的体验起点",
            "用人物移动而不是调理动作推进",
            f"用一次{accent_name}作为体验点缀",
            "跳到体验结束后的整理动作",
            "用人物离开完成体验旅程",
        ]
    elif route_id == "customer_state_change":
        life_context = life_context or _life_context_plan({})
        visuals[:] = [
            life_context["opening"],
            life_context["detail"],
            accent_visual,
            life_context["return"],
            life_context["payoff"],
        ]
        purposes[:] = [
            "用真实日常处境而不是调理画面起题",
            "增加一个可识别的生活动作细节",
            f"用一次{accent_name}作为服务点缀",
            "从门店切回日常生活",
            "用生活动作完成前后状态对照",
        ]
    return visuals, purposes


def _deterministic_storyboard_fallback(
    script_json,
    asset_plan,
    asset_bindings,
    bound_assets,
    model_profile,
):
    """Compile a safe board locally when the one model response is malformed.

    This path never rewrites locked dialogue and never performs another model
    request. It only expands the already-confirmed rough beats into five
    executable camera stages and deterministically allocates the original
    voice-over across them.
    """
    rough_beats = [
        copy.deepcopy(item)
        for item in (
            script_json.get("visual_beats")
            if isinstance(script_json.get("visual_beats"), list)
            else []
        )
        if isinstance(item, dict)
    ]
    if not rough_beats:
        raise ValueError("锁定脚本缺少可用于本地整理的粗分镜")
    asset_context = _asset_context(
        asset_plan, asset_bindings, bound_assets, model_profile,
    )
    bound_ids = set(asset_context["binding_by_requirement"])
    person_ids = {
        requirement_id
        for requirement_id, rows in asset_context[
            "binding_by_requirement"
        ].items()
        if any(row["kind"] == "person" for row in rows)
    }
    non_person_ids = bound_ids - person_ids
    source_indices = _fallback_source_indices(rough_beats)
    source_indices = [
        index if index >= 0 else len(rough_beats) - 1
        for index in source_indices
    ]
    components = _confirmed_offer_components(script_json)
    route_id = _selected_visual_route_id(script_json)
    life_context = _life_context_plan(script_json)
    actions = _fallback_primary_actions(
        rough_beats, components, route_id, life_context,
    )
    visuals, purposes = _fallback_visuals_and_purposes(
        rough_beats, source_indices, components, route_id, life_context,
    )
    shots = []
    for index, source_index in enumerate(source_indices):
        source = rough_beats[min(source_index, len(rough_beats) - 1)]
        generated_life_context = (
            _text(source.get("scene_mode")) == "generated_life_context"
            or route_id == "customer_state_change" and index != 2
        )
        references = [] if generated_life_context else [
            item for item in source.get("asset_requirement_ids") or []
            if item in bound_ids
        ]
        if not references and not generated_life_context:
            references = sorted(non_person_ids or bound_ids)
        visible_people = [
            item for item in references if item in person_ids
        ]
        shots.append({
            "shot_id": f"local_fallback_shot_{index + 1}",
            "start_seconds": index * 3.0,
            "end_seconds": (index + 1) * 3.0,
            "purpose": purposes[index],
            "visual": visuals[index],
            "primary_action": actions[index],
            "scene_mode": (
                "generated_life_context"
                if generated_life_context else "store_reference"
            ),
            "camera": copy.deepcopy(_LOCAL_FALLBACK_CAMERAS[index]),
            "reference_requirement_ids": references,
            "visible_person_requirement_ids": visible_people,
            "dialogue_phrase_ids": [],
            "sound_continuity": "锁定原声跨切声音连续，画面人物闭口不对嘴",
            "transition": "hard_cut",
        })

    used_requirements = {
        item
        for shot in shots
        for item in shot["reference_requirement_ids"]
    }
    missing_requirements = sorted(
        asset_context["required_ids"] - used_requirements
    )
    if missing_requirements:
        target = shots[2]
        for requirement_id in missing_requirements:
            target["reference_requirement_ids"].append(requirement_id)
            if requirement_id in person_ids:
                target["visible_person_requirement_ids"].append(
                    requirement_id
                )

    draft = {
        "duration_seconds": 15,
        "dialogue_phrases": [],
        "shots": shots,
    }
    repaired = _rebalance_voice_over_dialogue(draft, script_json)
    if repaired is None:
        raise ValueError("锁定台词无法在本地安全分配到五个镜头")
    return validate_local_life_storyboard(
        repaired,
        script_json,
        asset_plan,
        asset_bindings,
        bound_assets,
        model_profile,
        allow_rebalanced_audio_cutaways=True,
    )


def _asset_context(asset_plan, asset_bindings, bound_assets, model_profile):
    requirements = (
        asset_plan.get("requirements")
        if isinstance(asset_plan, dict)
        and isinstance(asset_plan.get("requirements"), list)
        else []
    )
    if not requirements:
        raise ValueError("素材计划缺少 requirements")
    requirement_by_id = {}
    required_ids = set()
    for raw in requirements:
        if not isinstance(raw, dict):
            raise ValueError("素材需求格式无效")
        requirement_id = _text(raw.get("requirement_id"))
        if not requirement_id or requirement_id in requirement_by_id:
            raise ValueError("素材需求 ID 无效或重复")
        allowed = {
            _text(item)
            for item in (
                raw.get("allowed_asset_kinds")
                if isinstance(raw.get("allowed_asset_kinds"), list)
                else []
            )
            if _text(item)
        }
        if not allowed:
            raise ValueError("素材需求缺少允许类型")
        requirement_by_id[requirement_id] = raw
        if raw.get("required") is not False:
            required_ids.add(requirement_id)

    bindings = (
        asset_bindings.get("bindings")
        if isinstance(asset_bindings, dict)
        and isinstance(asset_bindings.get("bindings"), list)
        else []
    )
    assets_by_id = {
        int(item.get("id") or 0): item
        for item in (
            bound_assets if isinstance(bound_assets, list) else []
        )
        if isinstance(item, dict) and int(item.get("id") or 0) > 0
    }
    if not bindings:
        raise ValueError("素材绑定为空")
    try:
        maximum = max(1, int((model_profile or {}).get(
            "max_reference_images", 1,
        )))
    except (TypeError, ValueError) as exc:
        raise ValueError("模型参考图上限无效") from exc
    if len(bindings) > maximum:
        raise ValueError(
            f"已绑定 {len(bindings)} 张素材，当前模型最多支持 {maximum} 张"
        )

    binding_by_requirement = {}
    seen_assets = set()
    for expected_index, binding in enumerate(bindings, 1):
        if not isinstance(binding, dict):
            raise ValueError("素材绑定格式无效")
        if int(binding.get("reference_index") or expected_index) != expected_index:
            raise ValueError("参考图编号必须连续")
        requirement_id = _text(binding.get("requirement_id"))
        requirement = requirement_by_id.get(requirement_id)
        if not requirement:
            raise ValueError("素材绑定引用了未知素材位")
        asset_id = int(binding.get("asset_id") or 0)
        asset = assets_by_id.get(asset_id)
        if not asset or asset_id in seen_assets:
            raise ValueError("实际绑定素材缺失或重复")
        kind = _text(asset.get("kind"))
        allowed = set(requirement.get("allowed_asset_kinds") or [])
        if kind not in allowed or (
            _text(binding.get("kind")) and _text(binding.get("kind")) != kind
        ):
            raise ValueError("实际绑定素材类型与素材位不一致")
        seen_assets.add(asset_id)
        binding_by_requirement.setdefault(requirement_id, []).append({
            "reference_index": expected_index,
            "asset_id": asset_id,
            "kind": kind,
            "binding": binding,
            "asset": asset,
        })
    if required_ids - set(binding_by_requirement):
        raise ValueError("存在没有实际绑定的必选素材位")
    return {
        "requirement_by_id": requirement_by_id,
        "required_ids": required_ids,
        "binding_by_requirement": binding_by_requirement,
        "assets_by_id": assets_by_id,
    }


def preflight_local_life_script(script_json):
    """Check deterministic 15-second timing before a batch can start.

    This is intentionally model-free.  User-fixable copy problems must be
    reported while the merchant is still confirming information, while a
    director model's phrase-placement mistake is repaired internally later.
    """

    script_json = script_json if isinstance(script_json, dict) else {}
    duration = int(
        script_json.get("duration_seconds")
        or script_json.get("duration")
        or 0
    )
    if duration != 15:
        raise ValueError("当前成片要求固定为15秒，请重新生成执行稿")
    segments = _dialogue_segments(script_json)
    _locked_dialogue(script_json)
    total_spoken = sum(
        _spoken_character_count(item["exact_text"])
        for item in segments
    )
    timing_plans = [
        _guaranteed_shot_timing(shot_count, total_spoken)
        for shot_count in range(4, 8)
    ]
    total_capacity = _guaranteed_spoken_capacity()
    if total_spoken < 4:
        raise ValueError(
            f"15秒执行稿去标点后仅{total_spoken}字，"
            "无法覆盖最少4个连续镜头；请在确认生成前补充口播"
        )
    if any(item is None for item in timing_plans):
        raise ValueError(
            f"15秒执行稿去标点后共{total_spoken}字，"
            f"超过4至7镜自动分镜稳定承载的{total_capacity}字；"
            "请在确认生成前精简口播"
        )
    allocations = timing_plans[0]["allocations"]
    return {
        "ready": True,
        "duration_seconds": 15,
        "spoken_character_count": total_spoken,
        "spoken_capacity": total_capacity,
        "shot_spoken_allocations": allocations,
        "guaranteed_shot_count_range": [4, 7],
        "segment_count": len(segments),
    }


def preflight_local_life_execution(
    script_json,
    asset_plan,
    asset_bindings,
    bound_assets,
    model_profile,
):
    """Validate copy timing and frozen material bindings before step three."""

    result = preflight_local_life_script(script_json)
    asset_context = _asset_context(
        asset_plan if isinstance(asset_plan, dict) else {},
        asset_bindings if isinstance(asset_bindings, dict) else {},
        bound_assets if isinstance(bound_assets, list) else [],
        model_profile if isinstance(model_profile, dict) else {},
    )
    return {
        **result,
        "required_material_count": len(asset_context["required_ids"]),
        "bound_material_count": sum(
            len(rows)
            for rows in asset_context["binding_by_requirement"].values()
        ),
    }


def _role_corpus(requirement_id, asset_context):
    requirement = asset_context["requirement_by_id"][requirement_id]
    rows = asset_context["binding_by_requirement"].get(requirement_id) or []
    return " ".join([
        _text(requirement.get("label")),
        _text(requirement.get("purpose")),
        *[
            " ".join((
                _text(row["binding"].get("label")),
                _text(row["binding"].get("purpose")),
                _text(row["asset"].get("name")),
                _text(row["asset"].get("description")),
            ))
            for row in rows
        ],
    ])


def _customer_is_only_offscreen(text):
    if not _CUSTOMER_PATTERN.search(text):
        return True
    if _VISIBLE_CUSTOMER_ACTION_PATTERN.search(text):
        return False
    return any(term in text for term in ("画外", "镜头外", "主观视角"))


def is_anonymous_customer_partial(text):
    """Whether a shot shows a customer only as a non-identifiable fragment."""

    value = _text(text)
    if not _CUSTOMER_PATTERN.search(value):
        return False
    if not _ANONYMOUS_CUSTOMER_PARTIAL_PATTERN.search(value):
        return False
    identity_text = value
    for negative in (
        "不露脸",
        "不露正脸",
        "不出现正脸",
        "不展示正脸",
        "不展示面部",
        "不出现面部",
        "无正脸",
        "不看向镜头",
        "不对口型",
    ):
        identity_text = identity_text.replace(negative, "")
    return not _CLEAR_CUSTOMER_IDENTITY_PATTERN.search(identity_text)


def script_allows_anonymous_customer_partial(script_json):
    """Keep the exception opt-in to the frozen script's visual direction."""

    return any(
        is_anonymous_customer_partial(row)
        for row in _script_visual_rows(
            script_json if isinstance(script_json, dict) else {}
        )
    )


def _allows_spoken_audio_over_cut(sound_continuity):
    text = _text(sound_continuity)
    return any(term in text for term in (
        "声音连续",
        "口播延续",
        "原声延续",
        "画外延续",
        "同一声音",
        "继续播放",
        "继续说",
    ))


def _person_strategy(asset_plan, asset_context):
    """Resolve the strategy without weakening historical person bindings."""

    person = (
        asset_plan.get("person")
        if isinstance(asset_plan, dict)
        and isinstance(asset_plan.get("person"), dict)
        else {}
    )
    strategy = _text(person.get("strategy")).lower()
    if strategy in _PERSON_STRATEGIES:
        return strategy
    has_bound_person = any(
        row["kind"] == "person"
        for rows in asset_context["binding_by_requirement"].values()
        for row in rows
    )
    return "brand_person" if has_bound_person else "no_people"


def _script_visual_rows(script_json):
    """Return only authored visual requirements, never general ad copy."""

    rows = []

    def add(value):
        if isinstance(value, str) and value.strip():
            rows.append(value.strip())
        elif isinstance(value, list):
            for item in value:
                add(item)

    for beat in (
        script_json.get("visual_beats")
        if isinstance(script_json.get("visual_beats"), list)
        else []
    ):
        if isinstance(beat, dict):
            add(beat.get("visual"))
            add(beat.get("primary_action"))
    for item in (
        script_json.get("visual_adaptation_map")
        if isinstance(script_json.get("visual_adaptation_map"), list)
        else []
    ):
        if isinstance(item, dict):
            add(item.get("source"))
            add(item.get("execution"))
    add(script_json.get("source_visual_requirements"))
    visual_plan = (
        script_json.get("visual_reference_plan")
        if isinstance(script_json.get("visual_reference_plan"), dict)
        else {}
    )
    add(visual_plan.get("person_subjects"))
    asset_requirements = (
        script_json.get("asset_requirements")
        if isinstance(script_json.get("asset_requirements"), dict)
        else {}
    )
    add(asset_requirements.get("person"))
    return rows


def _explicit_generated_person_roles(script_json, segments):
    """Return fictional roles the frozen script explicitly puts on screen."""

    allowed = {"customer": False, "staff": False, "generic": False}
    for row in _script_visual_rows(script_json):
        if (
            _CUSTOMER_PATTERN.search(row)
            and not _CUSTOMER_OFFSCREEN_PATTERN.search(row)
        ):
            allowed["customer"] = True
        if (
            _STAFF_PATTERN.search(row)
            and not _STAFF_OFFSCREEN_PATTERN.search(row)
        ):
            allowed["staff"] = True
        if _GENERIC_PERSON_PATTERN.search(row):
            allowed["generic"] = True
    for segment in segments:
        if segment["visibility"] != "on_screen":
            continue
        role = segment["speaker_role"]
        if _CUSTOMER_PATTERN.search(role):
            allowed["customer"] = True
        elif _STAFF_PATTERN.search(role):
            allowed["staff"] = True
        else:
            allowed["generic"] = True
    return allowed


def visible_person_roles(text):
    """Classify concrete people described by one final storyboard shot."""

    customer = bool(_CUSTOMER_PATTERN.search(text)) and not (
        _customer_is_only_offscreen(text)
        or _CUSTOMER_OFFSCREEN_PATTERN.search(text)
    )
    staff = bool(_STAFF_PATTERN.search(text)) and not bool(
        _STAFF_OFFSCREEN_PATTERN.search(text)
    )
    generic = bool(_GENERIC_PERSON_PATTERN.search(text))
    human_part = bool(_HUMAN_PART_PATTERN.search(text))
    return {
        "customer": customer,
        "staff": staff,
        "generic": generic,
        "human_part": human_part,
    }


def _visual_beats_from_shots(shots):
    return [
        {
            "beat_id": shot["shot_id"],
            "start_seconds": shot["start_seconds"],
            "end_seconds": shot["end_seconds"],
            "purpose": shot["purpose"],
            "visual": shot["visual"],
            "primary_action": shot["primary_action"],
            "scene_mode": shot.get("scene_mode", "store_reference"),
            "camera": "；".join(
                shot["camera"][field]
                for field in (
                    "shot_size",
                    "angle",
                    "composition",
                    "movement",
                    "focus",
                )
            ),
            "dialogue_phrase_ids": list(shot["dialogue_phrase_ids"]),
            "asset_requirement_ids": list(
                shot["reference_requirement_ids"]
            ),
            "visible_person_requirement_ids": list(
                shot["visible_person_requirement_ids"]
            ),
            "sound_continuity": shot["sound_continuity"],
            "transition": shot["transition"],
        }
        for shot in shots
    ]


def validate_local_life_storyboard(
    storyboard,
    script_json,
    asset_plan,
    asset_bindings,
    bound_assets,
    model_profile,
    *,
    allow_rebalanced_audio_cutaways=False,
):
    """Validate and normalize a model-authored storyboard without editing copy."""
    if not isinstance(storyboard, dict):
        raise ValueError("分镜结果必须是 JSON 对象")
    if any(
        key in storyboard
        for key in ("negative_prompt", "negative_constraints", "forbidden")
    ):
        raise ValueError("分镜不得自写禁止项，避免与编译器发生冲突")
    script_json = script_json if isinstance(script_json, dict) else {}
    asset_plan = asset_plan if isinstance(asset_plan, dict) else {}
    asset_bindings = (
        asset_bindings if isinstance(asset_bindings, dict) else {}
    )
    locked_dialogue = _locked_dialogue(script_json)
    segments = _dialogue_segments(script_json)
    segment_by_id = {row["segment_id"]: row for row in segments}
    segment_order = {
        row["segment_id"]: index for index, row in enumerate(segments)
    }
    asset_context = _asset_context(
        asset_plan,
        asset_bindings,
        bound_assets,
        model_profile,
    )
    person_strategy = _person_strategy(asset_plan, asset_context)
    bound_person_requirement_ids = {
        requirement_id
        for requirement_id, rows in asset_context[
            "binding_by_requirement"
        ].items()
        if any(row["kind"] == "person" for row in rows)
    }
    if (
        person_strategy in {"generated_character", "no_people"}
        and bound_person_requirement_ids
    ):
        raise ValueError(
            f"{person_strategy} 不得绑定或引用人物参考图"
        )
    generated_person_roles = (
        _explicit_generated_person_roles(script_json, segments)
        if person_strategy == "generated_character"
        else {"customer": False, "staff": False, "generic": False}
    )
    allows_anonymous_customer_partial = (
        person_strategy == "brand_person"
        and script_allows_anonymous_customer_partial(script_json)
    )
    if int(storyboard.get("duration_seconds") or 0) != 15:
        raise ValueError("分镜必须固定为15秒")

    raw_phrases = storyboard.get("dialogue_phrases")
    if not isinstance(raw_phrases, list) or not raw_phrases:
        raise ValueError("分镜缺少 dialogue_phrases")
    phrases = []
    phrase_ids = set()
    last_segment_order = -1
    grouped_text = {row["segment_id"]: "" for row in segments}
    for index, raw in enumerate(raw_phrases, 1):
        if not isinstance(raw, dict):
            raise ValueError("台词短语格式无效")
        phrase_id = _text(raw.get("phrase_id")) or f"phrase_{index}"
        if not _ID_PATTERN.fullmatch(phrase_id) or phrase_id in phrase_ids:
            raise ValueError("台词短语 ID 无效或重复")
        segment_id = _text(raw.get("segment_id"))
        segment = segment_by_id.get(segment_id)
        if not segment:
            raise ValueError("台词短语引用了不存在的锁定台词段")
        current_order = segment_order[segment_id]
        if current_order < last_segment_order:
            raise ValueError("台词短语顺序与锁定台词段不一致")
        exact_text = raw.get("exact_text")
        if not isinstance(exact_text, str) or exact_text == "":
            raise ValueError("台词短语缺少逐字原文")
        phrase_ids.add(phrase_id)
        last_segment_order = current_order
        grouped_text[segment_id] += exact_text
        phrases.append({
            "phrase_id": phrase_id,
            "segment_id": segment_id,
            "exact_text": exact_text,
            "speaker_role": segment["speaker_role"],
            "visibility": segment["visibility"],
            "delivery": segment["delivery"],
        })
    if "".join(row["exact_text"] for row in phrases) != locked_dialogue:
        raise ValueError("台词短语拼接后与锁定台词不完全一致")
    for segment in segments:
        if grouped_text[segment["segment_id"]].strip("\r\n") != (
            segment["exact_text"]
        ):
            raise ValueError("台词短语改变了锁定台词段原文")

    raw_shots = storyboard.get("shots")
    if not isinstance(raw_shots, list) or not 4 <= len(raw_shots) <= 7:
        raise ValueError("分镜必须包含4至7个镜头")
    shots = []
    shot_ids = set()
    used_phrases = []
    used_requirements = set()
    cursor = 0.0
    previous_camera_signature = None
    camera_signatures = set()
    phrase_by_id = {row["phrase_id"]: row for row in phrases}
    bound_requirement_ids = set(asset_context["binding_by_requirement"])
    for index, raw in enumerate(raw_shots, 1):
        if not isinstance(raw, dict):
            raise ValueError("镜头格式无效")
        shot_id = _text(raw.get("shot_id")) or f"shot_{index}"
        if not _ID_PATTERN.fullmatch(shot_id) or shot_id in shot_ids:
            raise ValueError("镜头 ID 无效或重复")
        shot_ids.add(shot_id)
        start = _float(raw.get("start_seconds"), "镜头开始时间")
        end = _float(raw.get("end_seconds"), "镜头结束时间")
        if abs(start - cursor) > 0.05 or end <= start:
            raise ValueError("镜头时间必须连续、递增且无留白")
        if end > 15.01:
            raise ValueError("镜头不能超过15秒")
        duration = end - start
        if duration > 4.21:
            raise ValueError(f"{shot_id}超过4.2秒，节奏会过慢")

        purpose = _text(raw.get("purpose"))
        visual = _text(raw.get("visual"))
        primary_action = _text(raw.get("primary_action"))
        sound_continuity = _text(raw.get("sound_continuity"))
        transition = _text(raw.get("transition"))
        if not all((
            purpose,
            visual,
            primary_action,
            sound_continuity,
            transition,
        )):
            raise ValueError(f"{shot_id}缺少完整导演信息")
        lowered_visual = f"{visual} {primary_action}".lower()
        if any(term in lowered_visual for term in _STATIC_FILL_PATTERNS):
            raise ValueError(f"{shot_id}使用了静止展示补时长")
        if any(term in lowered_visual for term in _FORBIDDEN_VISUAL_PATTERNS):
            raise ValueError(f"{shot_id}要求了禁止生成的文字、界面或音乐")
        if (
            allows_anonymous_customer_partial
            and index == len(raw_shots)
            and not _CUSTOMER_PATTERN.search(lowered_visual)
            and not _STAFF_PATTERN.search(lowered_visual)
        ):
            raise ValueError(f"{shot_id}不能用无人物空镜结束服务过程")

        camera = raw.get("camera")
        if not isinstance(camera, dict):
            raise ValueError(f"{shot_id}缺少 camera 对象")
        camera_fields = {}
        for field in (
            "shot_size",
            "angle",
            "composition",
            "movement",
            "focus",
        ):
            camera_fields[field] = _text(camera.get(field))
            if not camera_fields[field]:
                raise ValueError(f"{shot_id}缺少镜头字段 {field}")
        camera_signature = (
            camera_fields["shot_size"],
            camera_fields["angle"],
            camera_fields["movement"],
        )
        if camera_signature == previous_camera_signature:
            raise ValueError(f"{shot_id}与前一镜的景别、角度和运镜完全相同")
        previous_camera_signature = camera_signature
        camera_signatures.add(camera_signature)

        scene_mode = _text(raw.get("scene_mode")) or "store_reference"
        if scene_mode not in {"store_reference", "generated_life_context"}:
            raise ValueError(f"{shot_id}.scene_mode 无效")
        references = _text_list(
            raw.get("reference_requirement_ids"),
            f"{shot_id}.reference_requirement_ids",
        )
        if any(item not in bound_requirement_ids for item in references):
            raise ValueError(f"{shot_id}引用了没有实际绑定的素材位")
        if scene_mode == "store_reference" and not references:
            raise ValueError(f"{shot_id}的门店镜头缺少实际绑定素材位")
        if scene_mode == "generated_life_context" and references:
            raise ValueError(f"{shot_id}的生活场景不应绑定门店素材位")
        visible_people = _text_list(
            raw.get("visible_person_requirement_ids"),
            f"{shot_id}.visible_person_requirement_ids",
        )
        shot_person_roles = visible_person_roles(lowered_visual)
        has_text_generated_person = any(shot_person_roles.values())
        if person_strategy == "generated_character":
            if visible_people:
                raise ValueError(
                    f"{shot_id}的虚构人物由纯文字生成，"
                    "visible_person_requirement_ids 必须为空"
                )
            if (
                shot_person_roles["customer"]
                and not generated_person_roles["customer"]
            ):
                raise ValueError(f"{shot_id}新增了脚本未要求的虚构顾客")
            if (
                shot_person_roles["staff"]
                and not generated_person_roles["staff"]
            ):
                raise ValueError(f"{shot_id}新增了脚本未要求的虚构员工")
            if (
                (shot_person_roles["generic"] or shot_person_roles["human_part"])
                and not any(generated_person_roles.values())
            ):
                raise ValueError(f"{shot_id}新增了脚本未要求的虚构人物")
            visible_role_text = lowered_visual
        elif person_strategy == "no_people":
            if visible_people or has_text_generated_person:
                raise ValueError(f"{shot_id}在 no_people 模式下出现了人物")
            visible_role_text = ""
        else:
            if any(item not in references for item in visible_people):
                raise ValueError(f"{shot_id}的可见人物没有进入参考素材")
            for requirement_id in visible_people:
                if any(
                    row["kind"] != "person"
                    for row in asset_context["binding_by_requirement"][
                        requirement_id
                    ]
                ):
                    raise ValueError(
                        f"{shot_id}把非人物素材位声明成了可见人物"
                    )
            visible_role_text = " ".join(
                _role_corpus(item, asset_context) for item in visible_people
            )
            anonymous_customer_partial = (
                allows_anonymous_customer_partial
                and is_anonymous_customer_partial(lowered_visual)
            )
            if (
                _VISIBLE_CUSTOMER_ACTION_PATTERN.search(lowered_visual)
                and not anonymous_customer_partial
                and not _CUSTOMER_PATTERN.search(visible_role_text)
            ):
                raise ValueError(
                    f"{shot_id}出现了没有绑定素材的可见顾客"
                )
            if (
                _CUSTOMER_PATTERN.search(lowered_visual)
                and not _customer_is_only_offscreen(lowered_visual)
                and not anonymous_customer_partial
                and not _CUSTOMER_PATTERN.search(visible_role_text)
            ):
                raise ValueError(
                    f"{shot_id}的顾客不是画外角色且没有人物素材"
                )
            if (
                _STAFF_PATTERN.search(lowered_visual)
                and not visible_people
            ):
                raise ValueError(
                    f"{shot_id}出现了没有人物素材的工作人员"
                )

        shot_phrase_ids = _text_list(
            raw.get("dialogue_phrase_ids"),
            f"{shot_id}.dialogue_phrase_ids",
        )
        if any(item not in phrase_by_id for item in shot_phrase_ids):
            raise ValueError(f"{shot_id}引用了不存在的台词短语")
        if len(used_phrases) + len(shot_phrase_ids) > len(phrases):
            raise ValueError("台词短语被重复使用")
        expected_phrase_ids = [
            row["phrase_id"]
            for row in phrases[
                len(used_phrases):
                len(used_phrases) + len(shot_phrase_ids)
            ]
        ]
        if shot_phrase_ids != expected_phrase_ids:
            raise ValueError("台词短语没有按锁定原文顺序进入镜头")
        shot_phrases = [phrase_by_id[item] for item in shot_phrase_ids]
        has_on_screen_phrase = any(
            phrase["visibility"] == "on_screen" for phrase in shot_phrases
        )
        spoken_audio_over_cut = (
            has_on_screen_phrase
            and _allows_spoken_audio_over_cut(sound_continuity)
        )
        has_visible_speaker = (
            has_text_generated_person
            if person_strategy == "generated_character"
            else bool(visible_people)
        )
        if (
            has_on_screen_phrase
            and not has_visible_speaker
            and not spoken_audio_over_cut
        ):
            raise ValueError(
                f"{shot_id}承接镜内人物原声但人物未出镜，"
                "必须明确声音跨切连续"
            )
        for phrase in shot_phrases:
            if phrase["visibility"] != "on_screen":
                continue
            # An on-camera answer may continue over a cutaway. In that case the
            # same locked voice remains audible; any visible person belongs to
            # the cutaway and must not be treated as a new speaker.
            if not has_visible_speaker or (
                allow_rebalanced_audio_cutaways
                and spoken_audio_over_cut
            ):
                continue
            speaker = phrase["speaker_role"]
            if person_strategy == "generated_character":
                if (
                    _CUSTOMER_PATTERN.search(speaker)
                    and not shot_person_roles["customer"]
                ):
                    raise ValueError(
                        f"{shot_id}的镜内顾客台词没有对应虚构顾客"
                    )
                if (
                    _STAFF_PATTERN.search(speaker)
                    and not shot_person_roles["staff"]
                ):
                    raise ValueError(
                        f"{shot_id}的镜内工作人员台词人物不匹配"
                    )
                continue
            if (
                _CUSTOMER_PATTERN.search(speaker)
                and not _CUSTOMER_PATTERN.search(visible_role_text)
            ):
                raise ValueError(f"{shot_id}的镜内顾客台词没有顾客人物素材")
            if (
                _STAFF_PATTERN.search(speaker)
                and not _STAFF_PATTERN.search(visible_role_text)
            ):
                raise ValueError(f"{shot_id}的镜内工作人员台词人物不匹配")
        spoken = "".join(row["exact_text"] for row in shot_phrases)
        spoken_count = _spoken_character_count(spoken)
        spoken_limit = duration * 5.5 + 1
        if spoken_count > spoken_limit:
            raise ValueError(
                f"{shot_id}装不下所分配的锁定台词：去标点后"
                f"{spoken_count}字，{duration:g}秒最多{spoken_limit:.1f}字；"
                "请把同一segment拆成多个dialogue_phrases跨相邻镜头"
            )
        if not shot_phrase_ids and duration > 2.81:
            raise ValueError(f"{shot_id}无台词证据镜头超过2.8秒")

        used_phrases.extend(shot_phrase_ids)
        used_requirements.update(references)
        shots.append({
            "shot_id": shot_id,
            "start_seconds": start,
            "end_seconds": end,
            "purpose": purpose,
            "visual": visual,
            "primary_action": primary_action,
            "scene_mode": scene_mode,
            "camera": camera_fields,
            "reference_requirement_ids": references,
            "visible_person_requirement_ids": visible_people,
            "dialogue_phrase_ids": shot_phrase_ids,
            "sound_continuity": sound_continuity,
            "transition": transition,
        })
        cursor = end
    if abs(cursor - 15.0) > 0.05:
        raise ValueError("分镜必须连续覆盖到15秒结尾")
    if used_phrases != [row["phrase_id"] for row in phrases]:
        raise ValueError("锁定台词短语存在遗漏或重复")
    if asset_context["required_ids"] - used_requirements:
        raise ValueError("存在没有进入任何镜头的必选素材位")
    if len(camera_signatures) < 3:
        raise ValueError("镜头语言变化不足，至少需要三种机位组合")

    normalized = {
        "storyboard_version": STORYBOARD_VERSION,
        "duration_seconds": 15,
        "locked_dialogue": locked_dialogue,
        "dialogue_phrases": phrases,
        "shots": shots,
        "visual_beats": _visual_beats_from_shots(shots),
    }
    persisted_strategy = storyboard.get("generation_strategy")
    if not isinstance(persisted_strategy, dict):
        # Historical storyboards used the field name `skill`.
        persisted_strategy = storyboard.get("skill")
    if isinstance(persisted_strategy, dict):
        normalized["generation_strategy"] = copy.deepcopy(
            persisted_strategy
        )
    if isinstance(storyboard.get("diagnostic"), dict):
        normalized["diagnostic"] = copy.deepcopy(
            storyboard["diagnostic"]
        )
    return normalized


def _safe_bound_assets(bound_assets):
    fields = (
        "id",
        "kind",
        "name",
        "description",
        "scene_role",
        "media_capability",
        "is_platform_asset",
        "volcengine_asset_id",
        "asset_origin",
        "reference_role",
        "contains_generated_person",
    )
    return [
        {field: copy.deepcopy(asset.get(field)) for field in fields}
        for asset in (bound_assets if isinstance(bound_assets, list) else [])
        if isinstance(asset, dict)
    ]


def _compact_selected_script(script_json):
    """Keep only frozen copy and visual execution fields for the director.

    The persisted script also carries fact tables, delivery projections and
    historical compatibility fields.  Sending those back to the director
    wastes context and can push a small storyboard request into a timeout.
    """

    source = script_json if isinstance(script_json, dict) else {}
    allowed_fields = (
        "schema_version",
        "generation_mode",
        "duration_seconds",
        "presenter_mode",
        "creative_hook",
        "dialogue_segments",
        "visual_route",
        "visual_beats",
        "source_visual_requirements",
        "visual_adaptation_map",
        "visual_reference_plan",
        "asset_requirements",
    )
    return {
        field: copy.deepcopy(source[field])
        for field in allowed_fields
        if field in source
    }


def _model_input(
    script_json,
    asset_plan,
    asset_bindings,
    bound_assets,
    model_profile,
):
    return {
        "selected_script": _compact_selected_script(script_json),
        "locked_dialogue": _locked_dialogue(script_json),
        "timing_contract": {
            "spoken_character_rule": (
                "每镜去标点字数 <= 镜头秒数 * 5.5 + 1"
            ),
            "long_segment_strategy": (
                "同一segment可逐字拆成多个dialogue_phrases，"
                "按原顺序跨相邻镜头"
            ),
            "rough_visual_beats_are_final_timing": False,
        },
        "asset_plan": copy.deepcopy(asset_plan),
        "asset_bindings": copy.deepcopy(asset_bindings),
        "bound_assets": _safe_bound_assets(bound_assets),
        "model_profile": {
            key: copy.deepcopy((model_profile or {}).get(key))
            for key in (
                "id",
                "model",
                "max_reference_images",
                "ratio",
                "resolution",
                "duration_options",
            )
        },
    }


def _parse_storyboard_model_output(raw):
    if isinstance(raw, dict):
        parsed = copy.deepcopy(raw)
    else:
        source = str(raw or "").strip()
        if source.startswith("```"):
            source = re.sub(r"\A```(?:json)?\s*", "", source)
            source = re.sub(r"\s*```\Z", "", source)
        try:
            parsed = json.loads(source)
        except json.JSONDecodeError as exc:
            raise ValueError("分镜模型没有返回可解析 JSON") from exc
    if (
        isinstance(parsed, dict)
        and isinstance(parsed.get("storyboard"), dict)
    ):
        parsed = parsed["storyboard"]
    if not isinstance(parsed, dict):
        raise ValueError("分镜模型返回的根节点不是对象")
    return parsed


def generate_local_life_storyboard(
    script_json,
    asset_plan,
    asset_bindings,
    bound_assets,
    model_profile,
):
    """Generate once, then locally repair or compile a safe 15-second board."""
    script_snapshot = copy.deepcopy(
        script_json if isinstance(script_json, dict) else {}
    )
    asset_plan_snapshot = copy.deepcopy(
        asset_plan if isinstance(asset_plan, dict) else {}
    )
    bindings_snapshot = copy.deepcopy(
        asset_bindings if isinstance(asset_bindings, dict) else {}
    )
    assets_snapshot = copy.deepcopy(
        bound_assets if isinstance(bound_assets, list) else []
    )
    profile_snapshot = copy.deepcopy(
        model_profile if isinstance(model_profile, dict) else {}
    )
    # Fail before spending a model call if the frozen input is not executable.
    _dialogue_segments(script_snapshot)
    _asset_context(
        asset_plan_snapshot,
        bindings_snapshot,
        assets_snapshot,
        profile_snapshot,
    )
    model_input = _model_input(
        script_snapshot,
        asset_plan_snapshot,
        bindings_snapshot,
        assets_snapshot,
        profile_snapshot,
    )
    system_message = storyboard_system_prompt()
    validation_errors = []
    call_diagnostic = {}
    # One merchant retry owns exactly one director-model request. Timing
    # corrections below are deterministic local repairs and never spend a
    # second text-model call.
    for attempt in (1,):
        user_message = (
            "请根据下面的冻结输入生成素材选择后的最终分镜。"
            "不要返回供应商 prompt，也不要解释。\n"
            + json.dumps(model_input, ensure_ascii=False)
        )
        try:
            raw, settings = chat_json(
                [
                    {"role": "system", "content": system_message},
                    {"role": "user", "content": user_message},
                ],
                max_tokens=3200,
                temperature=0.55 if attempt == 1 else 0.3,
                thinking_type="disabled",
                timeout_seconds=90,
                max_attempts=1,
                total_timeout_seconds=100,
                queue_timeout_seconds=10,
            )
            call_diagnostic = {
                **dict(last_call() or {}),
                "provider": settings.get("provider"),
                "model": settings.get("model"),
            }
        except LLMCallError as exc:
            diagnostic = {
                **dict(getattr(exc, "metadata", {}) or {}),
                "attempt_count": attempt,
                "repair_used": attempt > 1,
            }
            raise StoryboardGenerationError(
                f"分镜导演调用失败：{exc}",
                errors=[str(exc)],
                diagnostic=diagnostic,
            ) from exc
        timing_rebalanced = False
        localized_content_repaired = False
        repaired_validation_errors = []
        try:
            parsed = _parse_storyboard_model_output(raw)
        except (TypeError, ValueError) as exc:
            validation_errors = [str(exc)]
            parsed = None
        try:
            if parsed is None:
                raise ValueError(validation_errors[-1])
            normalized = validate_local_life_storyboard(
                parsed,
                script_snapshot,
                asset_plan_snapshot,
                bindings_snapshot,
                assets_snapshot,
                profile_snapshot,
            )
        except (TypeError, ValueError) as exc:
            initial_error = str(exc)
            validation_errors = [initial_error]
            timing_issue = any(term in initial_error for term in (
                "装不下所分配的锁定台词",
                "无台词证据镜头超过2.8秒",
                "承接镜内人物原声但人物未出镜",
            ))
            static_issue = "静止展示补时长" in initial_error
            repaired = (
                _rebalance_voice_over_dialogue(parsed, script_snapshot)
                if timing_issue else
                _repair_static_storyboard_shots(parsed)
                if static_issue else
                None
            )
            if repaired is not None:
                try:
                    normalized = validate_local_life_storyboard(
                        repaired,
                        script_snapshot,
                        asset_plan_snapshot,
                        bindings_snapshot,
                        assets_snapshot,
                        profile_snapshot,
                        allow_rebalanced_audio_cutaways=timing_issue,
                    )
                except (TypeError, ValueError) as repair_exc:
                    validation_errors.append(str(repair_exc))
                else:
                    timing_rebalanced = timing_issue
                    localized_content_repaired = static_issue
                    repaired_validation_errors = [initial_error]
            if not timing_rebalanced and not localized_content_repaired:
                try:
                    normalized = _deterministic_storyboard_fallback(
                        script_snapshot,
                        asset_plan_snapshot,
                        bindings_snapshot,
                        assets_snapshot,
                        profile_snapshot,
                    )
                except (TypeError, ValueError) as fallback_exc:
                    validation_errors.append(str(fallback_exc))
                    continue
                repaired_validation_errors = list(validation_errors)
        normalized["generation_strategy"] = storyboard_prompt_metadata()
        normalized["diagnostic"] = {
            "status": "ok",
            "attempt_count": attempt,
            "repair_used": bool(repaired_validation_errors),
            "timing_rebalanced": timing_rebalanced,
            "localized_content_repaired": localized_content_repaired,
            "fallback_used": bool(
                repaired_validation_errors
                and not timing_rebalanced
                and not localized_content_repaired
            ),
            "repaired_validation_errors": (
                repaired_validation_errors
            ),
            "provider": call_diagnostic.get("provider"),
            "model": call_diagnostic.get("model"),
            "request_id": call_diagnostic.get("request_id"),
            "provider_request_id": call_diagnostic.get(
                "provider_request_id"
            ),
            "elapsed_ms": call_diagnostic.get("elapsed_ms"),
        }
        return normalized
    final_error = (
        validation_errors[-1]
        if validation_errors else
        "模型没有返回可执行分镜"
    )
    raise StoryboardGenerationError(
        f"分镜导演本次没有生成可执行结果：{final_error}",
        errors=validation_errors,
        diagnostic={
            "status": "failed",
            "attempt_count": 1,
            "repair_used": False,
            "fallback_used": False,
            "localized_content_repaired": False,
            "validation_errors": validation_errors[-3:],
            "provider": call_diagnostic.get("provider"),
            "model": call_diagnostic.get("model"),
            "request_id": call_diagnostic.get("request_id"),
            "provider_request_id": call_diagnostic.get(
                "provider_request_id"
            ),
        },
    )
