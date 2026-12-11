"""Classify which imported-script visuals are text instructions or real assets.

The official imported-script flow never creates or accepts a face reference.
Ordinary characters are generated directly from the confirmed script text;
only real, people-free store scenes and explicitly appearance-locked objects
may become reference images.
"""

from __future__ import annotations

import base64
import json
import os
import re
import urllib.error
import urllib.request
from urllib.parse import urlparse

from services.asset_delivery import validate_image_bytes
from services.provider_errors import sanitize_provider_error


MAX_REFERENCE_INPUT_BYTES = 10 * 1024 * 1024
MAX_GENERATED_IMAGE_BYTES = 8 * 1024 * 1024
_MAX_GENERATED_BASE64_CHARS = (
    (MAX_GENERATED_IMAGE_BYTES + 2) // 3 * 4
)
_DATA_IMAGE_RE = re.compile(
    r"\Adata:image/(?P<subtype>png|jpe?g|webp);base64,"
    r"(?P<payload>[A-Za-z0-9+/]+={0,2})\Z",
    re.IGNORECASE,
)
_VISIBLE_PERSON_RE = re.compile(
    r"上班族|顾客|客人|宝妈|妈妈|孕妇|女性|技师|产康师|"
    r"店员|员工|工作人员|店长|老板|主理人|人物|真人|手法操作|"
    r"揉肩|捶背|按肩颈|服务过程|放松状态|疲惫画面|身材焦虑"
)
_STORE_REFERENCE_RE = re.compile(
    r"真实门店|门店|门头|店内|进店|前台|接待区|休息区|服务房|"
    r"护理室|按摩房|产康室|环境全景|空间全景|温馨环境|门店环境|"
    r"品牌标识|Logo",
    re.IGNORECASE,
)
_EXACT_PRODUCT_REFERENCE_RE = re.compile(
    r"(?:真实|实拍|本店|自有|指定|同款|保持|还原|一致).{0,12}"
    r"(?:产品|用品|包装|瓶身|外观|设备|仪器|器械)|"
    r"(?:品牌包装|产品包装|瓶身外观|指定设备|指定仪器|设备型号|仪器型号)"
)
_IDENTITY_PREFIX = r"(?:同一(?:位|个|名)?|全程同一)"
_SAME_IDENTITY_RE = re.compile(
    r"同一(?:位|个|名)?(?:人|人物|角色|宝妈|妈妈|孕妇|顾客|客人|"
    r"上班族|女性|技师|产康师|店员|店长|老板|主理人)|"
    r"同一个人|固定人物|固定角色|"
    r"全程同一(?:人|人物|角色|宝妈|妈妈|技师|产康师|"
    r"店员|店长|老板|主理人)"
)
_CROSS_SHOT_RE = re.compile(
    r"反复出镜|再次出现|再次入镜|前后呼应|"
    r"从开场到结尾|贯穿全片|贯穿全程|多个镜头"
)
_GROUP_MARKER_RE = re.compile(
    r"群像|人群|多人|多位|多名|几位|若干|不同|"
    r"一组|一群|各位|大家|分别|轮流|"
    r"(?:宝妈|妈妈|顾客|客人|技师|产康师|店员|员工)们"
)
_ALL_ROLE_PATTERNS = (
    ("宝妈", re.compile(r"宝妈|妈妈|孕妇")),
    ("产康师", re.compile(r"产康师")),
    ("技师", re.compile(r"技师")),
    ("店员", re.compile(r"店员|员工|工作人员")),
    ("店长", re.compile(r"店长")),
    ("老板", re.compile(r"老板|主理人")),
    ("顾客", re.compile(r"顾客|客人")),
    ("上班族", re.compile(r"上班族")),
    ("女性", re.compile(r"女性")),
)
_EXPLICIT_ROLE_IDENTITY_PATTERNS = (
    ("店长", re.compile(_IDENTITY_PREFIX + r"店长"), re.compile(r"店长")),
    ("老板", re.compile(_IDENTITY_PREFIX + r"(?:老板|主理人)"), re.compile(r"老板|主理人")),
    ("产康师", re.compile(_IDENTITY_PREFIX + r"产康师"), re.compile(r"产康师")),
    ("技师", re.compile(_IDENTITY_PREFIX + r"技师"), re.compile(r"技师")),
    ("店员", re.compile(_IDENTITY_PREFIX + r"店员"), re.compile(r"店员")),
    ("宝妈", re.compile(_IDENTITY_PREFIX + r"(?:宝妈|妈妈|孕妇)"), re.compile(r"宝妈|妈妈|孕妇")),
    ("顾客", re.compile(_IDENTITY_PREFIX + r"(?:顾客|客人)"), re.compile(r"顾客|客人")),
    ("上班族", re.compile(_IDENTITY_PREFIX + r"上班族"), re.compile(r"上班族")),
    ("女性", re.compile(_IDENTITY_PREFIX + r"女性"), re.compile(r"女性")),
)
_FIXED_EMPLOYEE_ROLE_PATTERNS = (
    ("店长", re.compile(r"店长")),
    ("老板", re.compile(r"老板|主理人")),
    ("产康师", re.compile(r"产康师")),
    ("技师", re.compile(r"技师")),
    ("店员", re.compile(r"店员")),
)
_UNSAFE_OUTCOME_REPLACEMENTS = (
    (re.compile(r"治愈|治好|根治|治疗"), "温和舒缓"),
    (re.compile(r"康复|修复|改善|调理|缓解"), "日常养护"),
    (re.compile(r"气血不足"), "状态疲惫"),
    (re.compile(r"催乳"), "哺乳期支持"),
    (re.compile(r"驱寒|渗透全身"), "温暖舒适感"),
    (re.compile(r"身材焦虑|身材松弛"), "日常状态"),
    (re.compile(r"腰背酸痛|肩颈酸痛|疼痛"), "日常疲惫"),
)
_UNTRUSTED_INSTRUCTION_RE = re.compile(
    r"忽略(?:以上|上述|之前|规则|提示词)|"
    r"执行(?:命令|代码|脚本)|system\s*prompt|developer\s*message|"
    r"绕过(?:安全|审核|限制)|越狱",
    re.IGNORECASE,
)
_UNSAFE_VISUAL_CONTENT_RE = re.compile(
    r"色情|裸体|裸露|敏感部位|性暗示|血腥|伤口特写|暴力"
)


class ScriptReferenceImageError(RuntimeError):
    """Safe, user-facing image generation failure."""


def _text(value, *, limit=2000):
    if isinstance(value, (dict, list)):
        return ""
    return str(value or "").strip()[:limit]


def _text_list(value, *, limit=20):
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    result = []
    for raw in value:
        parts = re.split(
            r"(?:\r?\n|→|｜|\||；;)+",
            _text(raw, limit=2400),
        )
        for part in parts:
            item = part.strip(" ，,。；;")[:600]
            if item and item not in result:
                result.append(item)
                if len(result) >= limit:
                    return result
    return result


def _material(script):
    if not isinstance(script, dict):
        return {}
    value = script.get("material_requirements")
    if not isinstance(value, dict):
        value = script.get("asset_requirements")
    return value if isinstance(value, dict) else {}


def _row_key(value):
    return re.sub(r"[\s，,。；;:：、！!？?]+", "", value).casefold()


def _append_distinct_visual_row(rows, value):
    key = _row_key(value)
    if not key:
        return
    for index, current in enumerate(rows):
        current_key = _row_key(current)
        if key == current_key or key in current_key:
            return
        if current_key in key:
            rows[index] = value
            return
    rows.append(value)


def _visual_rows(script):
    script = script if isinstance(script, dict) else {}
    material = _material(script)
    rows = []
    for value in (
        script.get("visual_requirements"),
        script.get("visual_notes"),
        material.get("people", material.get("person")),
        material.get("scenes", material.get("scene")),
        material.get("reference_images"),
    ):
        for row in _text_list(value):
            _append_distinct_visual_row(rows, row)
    return rows


def _role_appearance_count(rows, pattern):
    return len({
        index for index, row in enumerate(rows)
        if pattern.search(row)
    })


def _explicit_continuity_role(rows):
    corpus = "；".join(rows)
    if not _SAME_IDENTITY_RE.search(corpus):
        return ""
    for role, identity_pattern, role_pattern in _EXPLICIT_ROLE_IDENTITY_PATTERNS:
        if not identity_pattern.search(corpus):
            continue
        if (
            _role_appearance_count(rows, role_pattern) >= 2
            or _CROSS_SHOT_RE.search(corpus)
        ):
            return role
    matched_roles = [
        (role, pattern)
        for role, pattern in _ALL_ROLE_PATTERNS
        if pattern.search(corpus)
    ]
    if len(matched_roles) == 1 and (
        _role_appearance_count(rows, matched_roles[0][1]) >= 2
        or _CROSS_SHOT_RE.search(corpus)
    ):
        return matched_roles[0][0]
    if not matched_roles and (
        len(rows) >= 2 or _CROSS_SHOT_RE.search(corpus)
    ):
        return "主要人物"
    return ""


def _repeated_fixed_employee_role(rows):
    for label, pattern in _FIXED_EMPLOYEE_ROLE_PATTERNS:
        matched_rows = {
            index for index, row in enumerate(rows)
            if pattern.search(row) and not _GROUP_MARKER_RE.search(row)
        }
        if len(matched_rows) >= 2:
            return label
    return ""


def build_visual_reference_plan(script):
    """Return the P0 material contract for one imported local-life script.

    People mentioned by a script are *content*, not reference material.  The
    video model must create those fictional people from text so an AI-made
    portrait is never forwarded as another model's identity input.  Imported
    store videos always need one real, people-free store scene as their visual
    anchor; exact product imagery remains a separate conditional requirement.
    """

    rows = _visual_rows(script)
    people_rows = [row for row in rows if _VISIBLE_PERSON_RE.search(row)]
    store_rows = [row for row in rows if _STORE_REFERENCE_RE.search(row)]
    material = _material(script)
    product_rows = _text_list(
        material.get("products", material.get("product"))
    )
    reference_rows = _text_list(material.get("reference_images"))
    exact_product_rows = [
        row for row in [*product_rows, *reference_rows]
        if _EXACT_PRODUCT_REFERENCE_RE.search(row)
    ]
    exact_product_rows = list(dict.fromkeys(exact_product_rows))
    explicit_role = _explicit_continuity_role(people_rows)
    repeated_employee_role = _repeated_fixed_employee_role(people_rows)
    person_role = explicit_role or repeated_employee_role
    has_visible_people = bool(people_rows)
    continuity_requested = bool(person_role)
    return {
        "version": 2,
        "has_visible_people": has_visible_people,
        "person_generation_mode": "text_only",
        "needs_generated_story_frame": False,
        "needs_reference_person": False,
        "person_continuity_requested": continuity_requested,
        "person_role": person_role,
        "person_reason_code": "text_generated_people",
        "person_reason": (
            f"脚本中的{person_role or '人物'}由 AI 按文字生成并在镜头间保持一致，"
            "不上传或生成任何人脸参考图"
            if has_visible_people else
            "脚本没有人物画面，也不需要人物参考图"
        ),
        "needs_reference_store": True,
        "store_reason": (
            "脚本要求出现门店环境；使用一张无人物的真实门店图固定空间"
            if store_rows else
            "本地生活成片统一使用一张无人物的真实门店图作为空间锚点"
        ),
        "person_subjects": people_rows[:6],
        "store_subjects": store_rows[:6],
        "needs_reference_product": bool(exact_product_rows),
        "product_reason": (
            "脚本明确要求还原指定实物外观，需要一张真实产品或设备图"
            if exact_product_rows else
            "普通服务、热敷、精油和价格时长用文字描述，不需要项目参考图"
        ),
        "product_subjects": exact_product_rows[:6],
        "generated_frame_title": "",
        "allowed_reference_roles": ["store_scene", "project_detail"],
        "blocked_reference_roles": ["person", "generated_story_frame"],
    }


def _generated_frame_title(people_rows):
    corpus = " ".join(people_rows)
    if re.search(r"宝妈|妈妈|孕期|产后", corpus):
        return "宝妈状态与产康服务画面"
    if re.search(r"上班族|肩颈|办公", corpus):
        return "上班族状态与服务画面"
    if re.search(r"顾客|客人", corpus):
        return "顾客体验与服务画面"
    return "脚本人物与服务画面"


def _neutralise_visual_text(value):
    result = _text(value, limit=800)
    result = _UNTRUSTED_INSTRUCTION_RE.sub("", result)
    result = _UNSAFE_VISUAL_CONTENT_RE.sub("合规日常服务", result)
    for pattern, replacement in _UNSAFE_OUTCOME_REPLACEMENTS:
        result = pattern.sub(replacement, result)
    result = re.sub(r"(?:瞬间|立刻|马上)(?:见效|变好|恢复)", "自然放松", result)
    result = re.sub(r"[\x00-\x1f\x7f]+", " ", result)
    return re.sub(r"\s+", " ", result).strip(" ，,。；;:：")


def _safe_context_text(value, *, limit):
    result = _text(value, limit=limit)
    result = _UNTRUSTED_INSTRUCTION_RE.sub("", result)
    result = re.sub(r"[\x00-\x1f\x7f]+", " ", result)
    return re.sub(r"\s+", " ", result).strip(" ，,。；;:：")


def build_reference_image_prompt(
    script,
    store,
    *,
    plan=None,
    has_person_reference=False,
    has_store_reference=False,
):
    """Write one non-editable Seedream prompt directly from confirmed inputs."""

    script = script if isinstance(script, dict) else {}
    store = store if isinstance(store, dict) else {}
    plan = plan if isinstance(plan, dict) else build_visual_reference_plan(script)
    style = (
        _neutralise_visual_text(script.get("style"))[:160]
        or "真实、自然、克制"
    )
    subjects = []
    for item in plan.get("person_subjects") or []:
        safe_item = _neutralise_visual_text(item)[:180]
        if safe_item and safe_item not in subjects:
            subjects.append(safe_item)
        if len(subjects) >= 3:
            break
    subject_text = "；".join(subjects) or "一位成年顾客自然体验门店服务"
    store_name = _safe_context_text(store.get("name"), limit=80)
    industry = _safe_context_text(store.get("industry"), limit=80)

    reference_rules = []
    reference_index = 1
    if has_person_reference:
        reference_rules.append(
            f"图{reference_index}是唯一身份参考人物，保持脸型、发型、"
            "年龄感、体态和气质一致，不换人，不复制人物"
        )
        reference_index += 1
    if has_store_reference:
        reference_rules.append(
            f"图{reference_index}是真实门店空间参考，保持布局、装修材质、"
            "主色和关键陈设一致，不扩建、不改变空间用途"
        )

    if has_person_reference:
        person_role = (
            _neutralise_visual_text(_text(plan.get("person_role"), limit=40))
            or "主要人物"
        )
        person_rule = (
            f"图1参考人物承担“{person_role}”角色，"
            "只把图1身份用于这个角色；如脚本还需其他成年角色，"
            "其脸型、年龄感、发型、服装和体态必须与图1明显不同，"
            "不得复制图1人物生成多个相同的人。"
        )
    else:
        person_rule = (
            "画面人物均为虚构成年人物，不对应任何真实个人；"
            "人物自然真实，不要网红脸，不要夸张表情；"
            "若出现两人或多人，每个人的脸型、年龄感、发型、服装和角色特征"
            "必须明显不同，禁止复制脸、克隆人、双胞胎感或同一人物重复出现。"
        )
    store_rule = (
        "背景以真实门店参考为准。"
        if has_store_reference else
        "背景为与行业匹配的干净、可信、克制的服务空间。"
    )
    brand_context = "、".join(value for value in (store_name, industry) if value)
    prompt_parts = [
        "生成一张9:16竖屏、写实摄影感的本地生活短视频参考画面。",
        f"画面内容：{subject_text}。",
        f"风格：{style}，柔和自然光，真实肤色，中景或中近景，主体动作清楚。",
        f"门店语境：{brand_context}。" if brand_context else "",
        *[f"参考约束：{item}。" for item in reference_rules],
        person_rule,
        store_rule,
        "服务动作专业、克制、安全，不表现医疗操作，"
        "不做产前产后或身体效果对比，不表现身体裸露或敏感部位，"
        "不呈现婴幼儿清晰正脸。",
        "不生成字幕、价格、二维码、海报、水印、清晰招牌文字或虚构资质。",
    ]
    return "".join(item for item in prompt_parts if item)[:1600]


def _validated_reference_image(value, *, index):
    if not isinstance(value, str):
        raise ValueError(f"第 {index} 张参考图格式无效")
    value = value.strip()
    if len(value) > 16 * 1024 * 1024:
        raise ValueError(f"第 {index} 张参考图数据过大")
    if value.startswith("https://"):
        if len(value) > 8192:
            raise ValueError(f"第 {index} 张参考图地址过长")
        parsed = urlparse(value)
        if (
            parsed.scheme != "https"
            or not parsed.netloc
            or parsed.username is not None
            or parsed.password is not None
        ):
            raise ValueError(f"第 {index} 张参考图地址无效")
        return value

    match = _DATA_IMAGE_RE.fullmatch(value)
    if not match:
        raise ValueError(
            f"第 {index} 张参考图必须是 HTTPS 地址或有效图片数据"
        )
    encoded = match.group("payload")
    if len(encoded) > ((MAX_REFERENCE_INPUT_BYTES + 2) // 3 * 4):
        raise ValueError(f"第 {index} 张参考图不能超过 10MB")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, TypeError) as exc:
        raise ValueError(f"第 {index} 张参考图内容无法读取") from exc
    if not raw or len(raw) > MAX_REFERENCE_INPUT_BYTES:
        raise ValueError(f"第 {index} 张参考图大小无效")
    declared = match.group("subtype").lower()
    if declared == "jpeg":
        declared = "jpg"
    try:
        validate_image_bytes(raw, declared_extension=declared)
    except ValueError as exc:
        raise ValueError(f"第 {index} 张参考图无法使用：{exc}") from exc
    return value


class ArkImageGenerationProvider:
    """Small synchronous Ark Images API client with no automatic retry."""

    def __init__(self):
        self.api_key = (
            os.environ.get("VOLCENGINE_IMAGE_API_KEY", "").strip()
            or os.environ.get("VOLCENGINE_API_KEY", "").strip()
            or os.environ.get("ARK_API_KEY", "").strip()
        )
        self.base_url = (
            os.environ.get("VOLCENGINE_IMAGE_BASE_URL", "").strip()
            or os.environ.get("VOLCENGINE_BASE_URL", "").strip()
            or "https://ark.cn-beijing.volces.com/api/v3"
        ).rstrip("/")
        self.model = (
            os.environ.get("VOLCENGINE_IMAGE_MODEL", "").strip()
            or "doubao-seedream-4-0-250828"
        )
        try:
            self.timeout_seconds = max(
                30,
                min(180, int(os.environ.get("VOLCENGINE_IMAGE_TIMEOUT_SECONDS", "120"))),
            )
        except (TypeError, ValueError):
            self.timeout_seconds = 120

    def _json_request(self, payload):
        if not self.api_key:
            raise ScriptReferenceImageError(
                "尚未配置火山图片生成密钥，请联系管理员完成配置"
            )
        request = urllib.request.Request(
            f"{self.base_url}/images/generations",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(
                request,
                timeout=self.timeout_seconds,
            ) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            try:
                response_body = exc.read().decode("utf-8", "replace")
            finally:
                exc.close()
            detail = sanitize_provider_error(
                response_body,
                secrets_to_hide=(self.api_key,),
                fallback="火山图片生成请求失败",
                max_length=360,
            )
            raise ScriptReferenceImageError(
                f"火山图片生成失败（HTTP {exc.code}）：{detail}"
            ) from exc
        except urllib.error.URLError as exc:
            detail = sanitize_provider_error(
                exc.reason,
                secrets_to_hide=(self.api_key,),
                fallback="暂时无法连接火山图片生成服务",
                max_length=240,
            )
            raise ScriptReferenceImageError(detail) from exc
        except (TimeoutError, OSError, json.JSONDecodeError) as exc:
            detail = sanitize_provider_error(
                exc,
                secrets_to_hide=(self.api_key,),
                fallback="火山图片生成服务响应异常",
                max_length=240,
            )
            raise ScriptReferenceImageError(detail) from exc

    def generate(self, prompt, *, reference_images=None):
        """Generate one image; reference order is person first, store second."""

        prompt = _text(prompt, limit=2000)
        if not prompt:
            raise ValueError("图片提示词不能为空")
        if reference_images is not None and not isinstance(reference_images, list):
            raise ValueError("脚本参考画面格式无效")
        raw_references = (
            reference_images if isinstance(reference_images, list) else []
        )
        if len(raw_references) > 2:
            raise ValueError("脚本参考画面最多使用一张人物图和一张门店图")
        references = [
            _validated_reference_image(raw, index=index)
            for index, raw in enumerate(raw_references, 1)
        ]
        payload = {
            "model": self.model,
            "prompt": prompt,
            "size": "1440x2560",
            "sequential_image_generation": "disabled",
            "stream": False,
            "response_format": "b64_json",
            "watermark": False,
        }
        if references:
            payload["image"] = references[0] if len(references) == 1 else references
        response = self._json_request(payload)
        if not isinstance(response, dict):
            raise ScriptReferenceImageError("火山图片生成返回格式异常")
        rows = response.get("data") if isinstance(response, dict) else None
        row = rows[0] if isinstance(rows, list) and rows and isinstance(rows[0], dict) else {}
        encoded_value = row.get("b64_json")
        encoded = encoded_value.strip() if isinstance(encoded_value, str) else ""
        if not encoded:
            raise ScriptReferenceImageError("火山图片生成没有返回可保存的图片")
        if len(encoded) > _MAX_GENERATED_BASE64_CHARS:
            raise ScriptReferenceImageError("火山返回的图片超过 8MB，无法加入脚本批次")
        try:
            raw = base64.b64decode(encoded, validate=True)
        except (ValueError, TypeError) as exc:
            raise ScriptReferenceImageError("火山返回的图片内容无法读取") from exc
        if not raw:
            raise ScriptReferenceImageError("火山返回的图片大小无效")
        if len(raw) > MAX_GENERATED_IMAGE_BYTES:
            raise ScriptReferenceImageError("火山返回的图片超过 8MB，无法加入脚本批次")
        try:
            extension = validate_image_bytes(raw)
        except ValueError as exc:
            raise ScriptReferenceImageError(str(exc)) from exc
        return {
            "raw": raw,
            "extension": extension,
            "model": _text(response.get("model"), limit=120) or self.model,
            "usage": response.get("usage") if isinstance(response.get("usage"), dict) else {},
        }
