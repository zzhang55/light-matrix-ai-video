from pathlib import Path
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BaseDocTemplate,
    Frame,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "output" / "pdf"
OUT.mkdir(parents=True, exist_ok=True)
PDF_PATH = OUT / "光影矩阵正式充值与会员定价测算.pdf"

FONT_REGULAR = "/System/Library/Fonts/Supplemental/Arial Unicode.ttf"
FONT_BOLD = "/System/Library/Fonts/STHeiti Medium.ttc"
pdfmetrics.registerFont(TTFont("CN", FONT_REGULAR))
pdfmetrics.registerFont(TTFont("CN-Bold", FONT_BOLD))

BRAND = colors.HexColor("#18231d")
GREEN = colors.HexColor("#5b8f5a")
LIME = colors.HexColor("#d7f36b")
MINT = colors.HexColor("#eaf4e6")
LINE = colors.HexColor("#d7ddd2")
TEXT = colors.HexColor("#273126")
MUTED = colors.HexColor("#667064")
WARN = colors.HexColor("#fff3df")


def money(value):
    return f"¥{value:,.2f}"


def pct(value):
    return f"{value * 100:.1f}%"


packages = [
    ("体验包", 39, 1200),
    ("入门包", 99, 3600),
    ("标准包", 199, 8000),
    ("增长包", 499, 22000),
    ("专业包", 999, 50000),
]

actions = [
    ("创意刷新", 79, "一次生成 10s / 20s / 30s 三档创意"),
    ("深度定制创意", 169, "针对一条创意改风格、目标人群或钩子"),
    ("脚本重写", 99, "脚本预览后的改写，可给会员免费次数"),
    ("10s 标准视频", 1135, "720P 标准生成"),
    ("20s 标准视频", 2035, "720P 标准生成"),
    ("30s 标准视频", 2935, "720P 标准生成"),
    ("1080P 高清视频", "标准视频 x 1.8", "后续作为高阶权益开放"),
    ("优先生成", "+15%", "高峰期排队优先权"),
]

deduct = {10: 1135, 20: 2035, 30: 2935}
direct_cost = {10: 6.03, 20: 12.03, 30: 18.03}
payment_fee = 0.006

memberships = [
    ("免费试用", 0, 300, "每周 3 次免费创意刷新；仅体验脚本和少量功能"),
    ("创作版", 199, 8000, "1 个门店；去水印；创意库；标准生成"),
    ("增长版", 499, 22000, "3 个门店；优先队列；1080P 可用；更多模板"),
    ("专业版", 999, 50000, "10 个门店；团队账号；品牌模板；优先支持"),
    ("连锁/代运营", None, None, "多门店、批量生成和人工运营服务，单独报价"),
]


def p(text, style):
    return Paragraph(str(text), style)


styles = getSampleStyleSheet()
styles.add(
    ParagraphStyle(
        "TitleCN",
        fontName="CN-Bold",
        fontSize=26,
        leading=34,
        textColor=BRAND,
        alignment=TA_LEFT,
        spaceAfter=12,
    )
)
styles.add(
    ParagraphStyle(
        "SubTitleCN",
        fontName="CN",
        fontSize=12,
        leading=19,
        textColor=MUTED,
        alignment=TA_LEFT,
        spaceAfter=16,
    )
)
styles.add(
    ParagraphStyle(
        "H1CN",
        fontName="CN-Bold",
        fontSize=17,
        leading=23,
        textColor=BRAND,
        spaceBefore=4,
        spaceAfter=10,
    )
)
styles.add(
    ParagraphStyle(
        "H2CN",
        fontName="CN-Bold",
        fontSize=12,
        leading=17,
        textColor=GREEN,
        spaceBefore=8,
        spaceAfter=6,
    )
)
styles.add(
    ParagraphStyle(
        "BodyCN",
        fontName="CN",
        fontSize=9.5,
        leading=15,
        textColor=TEXT,
        spaceAfter=6,
    )
)
styles.add(
    ParagraphStyle(
        "SmallCN",
        fontName="CN",
        fontSize=7.8,
        leading=11,
        textColor=MUTED,
        spaceAfter=4,
    )
)
styles.add(
    ParagraphStyle(
        "CellCN",
        fontName="CN",
        fontSize=7.4,
        leading=9.5,
        textColor=TEXT,
        alignment=TA_CENTER,
    )
)
styles.add(
    ParagraphStyle(
        "CellLeftCN",
        fontName="CN",
        fontSize=7.4,
        leading=9.5,
        textColor=TEXT,
        alignment=TA_LEFT,
    )
)
styles.add(
    ParagraphStyle(
        "TableHeadCN",
        fontName="CN-Bold",
        fontSize=7.4,
        leading=9.5,
        textColor=colors.white,
        alignment=TA_CENTER,
    )
)
styles.add(
    ParagraphStyle(
        "Metric",
        fontName="CN-Bold",
        fontSize=18,
        leading=22,
        textColor=BRAND,
        alignment=TA_CENTER,
    )
)
styles.add(
    ParagraphStyle(
        "MetricLabel",
        fontName="CN",
        fontSize=8,
        leading=11,
        textColor=MUTED,
        alignment=TA_CENTER,
    )
)


def header_footer(canvas, doc):
    canvas.saveState()
    canvas.setFillColor(MUTED)
    canvas.setFont("CN", 7)
    canvas.drawString(15 * mm, 10 * mm, "光影矩阵 - 正式充值与会员定价测算")
    canvas.drawRightString(doc.pagesize[0] - 15 * mm, 10 * mm, f"{doc.page}")
    canvas.restoreState()


def make_doc(path, page_size=A4):
    doc = BaseDocTemplate(
        str(path),
        pagesize=page_size,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=15 * mm,
        bottomMargin=16 * mm,
    )
    frame = Frame(
        doc.leftMargin,
        doc.bottomMargin,
        doc.width,
        doc.height,
        id="normal",
    )
    doc.addPageTemplates([PageTemplate(id="page", frames=[frame], onPage=header_footer)])
    return doc


def table(data, col_widths=None, head=True, font_size=7.4, align="CENTER"):
    rows = []
    for r, row in enumerate(data):
        rows.append([
            p(cell, styles["TableHeadCN" if head and r == 0 else ("CellLeftCN" if align == "LEFT" else "CellCN")])
            for cell in row
        ])
    t = Table(rows, colWidths=col_widths, repeatRows=1 if head else 0)
    cmd = [
        ("FONTNAME", (0, 0), (-1, -1), "CN"),
        ("GRID", (0, 0), (-1, -1), 0.35, LINE),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]
    if head:
        cmd.extend([
            ("BACKGROUND", (0, 0), (-1, 0), BRAND),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "CN-Bold"),
        ])
    for i in range(1 if head else 0, len(data)):
        if i % 2 == 0:
            cmd.append(("BACKGROUND", (0, i), (-1, i), colors.HexColor("#f8faf6")))
    t.setStyle(TableStyle(cmd))
    return t


def metric_cards(items):
    data = []
    row = []
    for value, label in items:
        row.append(p(value, styles["Metric"]))
    data.append(row)
    row = []
    for value, label in items:
        row.append(p(label, styles["MetricLabel"]))
    data.append(row)
    t = Table(data, colWidths=[42 * mm] * len(items))
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), MINT),
        ("BOX", (0, 0), (-1, -1), 0.5, LINE),
        ("INNERGRID", (0, 0), (-1, -1), 0.3, colors.white),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
    ]))
    return t


story = []

story.append(p("光影矩阵正式充值与会员定价测算", styles["TitleCN"]))
story.append(p("老板沟通版 | 基于阿里云百炼官方模型价格与当前 MVP 功能设计 | 2026-07-09", styles["SubTitleCN"]))
story.append(metric_cards([
    ("¥0.6/秒", "Wan 2.7 R2V 720P 官方视频成本"),
    ("1,135 点", "建议 10s 标准视频扣点"),
    ("¥25.74", "增长包下 10s 用户折算价"),
    ("约 72%-76%", "增长包视频直接贡献毛利率"),
]))
story.append(Spacer(1, 10))
story.append(p("一页结论", styles["H1CN"]))
story.append(p("1. 现有 10 / 19 / 28 的小额货币不适合正式商业化，用户太容易按秒反推成本。建议改成“光影点”：大额点数、不规则扣点、会员权益打包。", styles["BodyCN"]))
story.append(p("2. 官方硬成本中，视频生成是主成本：Wan 2.7 R2V 720P 为 0.6 元/秒，10s / 20s / 30s 的供应商视频成本约为 6 / 12 / 18 元；Qwen 文案成本通常是几分钱级别。", styles["BodyCN"]))
story.append(p("3. 推荐主推 499 元增长包：22,000 光影点。按 10s 视频 1,135 点计算，用户折算约 25.74 元/条；扣除 API 成本和 0.6% 支付通道费后，我们每条约净贡献 19.56 元。", styles["BodyCN"]))
story.append(p("4. 会员采用“月费 + 每月光影点 + 权益”的结构，充值包作为补点工具。会员更利于锁客，充值包更适合临时补量。", styles["BodyCN"]))
story.append(p("测算口径说明：本 PDF 中“净利润/净贡献”指订单收入减供应商 API 成本和支付通道费后的直接贡献利润，暂不包含税费、人工客服、投流、服务器和公司固定成本。支付通道费按 0.6% 估算。", styles["SmallCN"]))

story.append(PageBreak())
story.append(p("1. 官方成本基线", styles["H1CN"]))
story.append(p("当前项目使用阿里云百炼 DashScope：Qwen 负责创意、脚本和分镜，Wan 2.7 R2V 负责真实参考生视频。以下价格来自阿里云百炼模型价格页，实际优惠以控制台为准。", styles["BodyCN"]))
cost_rows = [
    ["成本项", "官方计费口径", "中国内地价格", "本项目影响"],
    ["Qwen-plus 输入", "按输入 Token", "0.8 元 / 百万 Token", "创意、脚本、分镜输入成本，单次通常很低"],
    ["Qwen-plus 输出", "按输出 Token", "2 元 / 百万 Token", "创意、脚本、分镜输出成本，单次通常几分钱级"],
    ["Wan 2.7 R2V 720P", "按成功输出视频秒数", "0.6 元 / 秒", "当前标准视频主成本"],
    ["Wan 2.7 R2V 1080P", "按成功输出视频秒数", "1 元 / 秒", "建议放到高阶会员或额外扣点"],
]
story.append(table(cost_rows, [34 * mm, 42 * mm, 36 * mm, 68 * mm], align="LEFT"))
story.append(Spacer(1, 8))
video_cost_rows = [["视频规格", "视频 API 成本", "文案/脚本估算", "直接成本合计", "说明"]]
for d in [10, 20, 30]:
    video = d * 0.6
    text_cost = 0.03
    video_cost_rows.append([f"{d}s 720P", money(video), money(text_cost), money(video + text_cost), "不含失败补偿、人工和税费"])
story.append(table(video_cost_rows, [30 * mm, 34 * mm, 34 * mm, 34 * mm, 48 * mm]))
story.append(Spacer(1, 8))
story.append(p("官方规则要点：视频生成按成功输出秒数计费，请求失败不产生视频费用。产品侧仍建议保留自动退款、失败免费重试和人工补偿入口，避免用户争议。", styles["BodyCN"]))
story.append(p("参考来源：阿里云百炼模型价格 https://help.aliyun.com/zh/model-studio/model-pricing；阿里云百炼视频生成 https://help.aliyun.com/zh/model-studio/use-video-generation", styles["SmallCN"]))

story.append(PageBreak())
story.append(p("2. 光影点充值包设计", styles["H1CN"]))
story.append(p("定价目标：用户能理解自己买的是创作权益，但不能轻易把单条视频和供应商秒级成本直接对应。充值包采用大额点数和不规则扣点。", styles["BodyCN"]))
package_rows = [["充值包", "售价", "获得光影点", "用户每点成本", "定位"]]
for name, price, pts in packages:
    package_rows.append([name, money(price), f"{pts:,} 点", money(price / pts), {
        "体验包": "试一次，低门槛",
        "入门包": "小店轻量使用",
        "标准包": "适合初次付费",
        "增长包": "建议主推，高性价比",
        "专业包": "高频使用或代运营",
    }[name]])
story.append(table(package_rows, [28 * mm, 28 * mm, 35 * mm, 35 * mm, 54 * mm]))
story.append(Spacer(1, 8))
action_rows = [["功能", "建议扣点", "产品说明"]]
for name, pts, note in actions:
    action_rows.append([name, str(pts), note])
story.append(table(action_rows, [38 * mm, 32 * mm, 110 * mm], align="LEFT"))
story.append(Spacer(1, 8))
story.append(p("建议命名：不要叫“货币”，叫“光影点”或“创作点”。用户感知是购买创作额度和工具权益，不是购买可直接比价的 API 秒数。", styles["BodyCN"]))

story.append(PageBreak())
story.append(p("3. 用户侧视频折算价格", styles["H1CN"]))
story.append(p("下表展示不同充值包下，用户生成一条标准视频实际相当于花多少钱。商家端不建议展示此表，只在内部用于定价判断。", styles["BodyCN"]))
user_price_rows = [["充值包", "每点成本", "10s 视频 1,135点", "20s 视频 2,035点", "30s 视频 2,935点", "可生成视频数参考"]]
for name, price, pts in packages:
    pp = price / pts
    user_price_rows.append([
        name,
        money(pp),
        money(deduct[10] * pp),
        money(deduct[20] * pp),
        money(deduct[30] * pp),
        f"约 {pts // deduct[10]} 条10s / {pts // deduct[20]} 条20s / {pts // deduct[30]} 条30s",
    ])
story.append(table(user_price_rows, [24 * mm, 28 * mm, 32 * mm, 32 * mm, 32 * mm, 42 * mm]))
story.append(Spacer(1, 8))
story.append(p("主推增长包 499 元时：10s 约 25.74 元/条，20s 约 46.16 元/条，30s 约 66.58 元/条。这个价格对商家仍比人工拍摄低很多，同时给我们保留足够重试和服务空间。", styles["BodyCN"]))

story.append(PageBreak())
story.append(p("4. 我们的单条净贡献测算", styles["H1CN"]))
story.append(p("净贡献 = 用户折算收入 - 视频 API 成本 - 文案脚本估算成本 - 支付通道费。这里按支付费率 0.6% 测算，不含税费、人工和固定成本。", styles["BodyCN"]))
profit_rows = [["充值包", "视频", "用户折算收入", "直接成本", "支付费", "净贡献", "贡献率"]]
for name, price, pts in packages:
    pp = price / pts
    for d in [10, 20, 30]:
        revenue = deduct[d] * pp
        fee = revenue * payment_fee
        cost = direct_cost[d]
        profit = revenue - fee - cost
        profit_rows.append([name, f"{d}s", money(revenue), money(cost), money(fee), money(profit), pct(profit / revenue)])
story.append(table(profit_rows, [22 * mm, 18 * mm, 30 * mm, 26 * mm, 24 * mm, 28 * mm, 24 * mm]))
story.append(Spacer(1, 8))
story.append(p("解读：包越大，用户每点成本越低，我们的单条利润会下降，但仍保持较健康的直接贡献率。主推增长包的贡献率大约在 72%-76%；专业包约在 69%-73%。", styles["BodyCN"]))

story.append(PageBreak())
story.append(p("5. 会员档位与整包净利", styles["H1CN"]))
story.append(p("会员建议采用“每月光影点 + 功能权益”的方式。充值包解决临时补点，会员解决持续使用和客户留存。", styles["BodyCN"]))
member_rows = [["会员", "月费", "每月点数", "视频数量参考", "核心权益"]]
for name, price, pts, note in memberships:
    if price is None:
        member_rows.append([name, "定制", "定制", "按门店数和生成量报价", note])
    else:
        member_rows.append([
            name,
            money(price),
            f"{pts:,} 点",
            f"{pts // deduct[10]} 条10s / {pts // deduct[20]} 条20s / {pts // deduct[30]} 条30s",
            note,
        ])
story.append(table(member_rows, [24 * mm, 24 * mm, 28 * mm, 46 * mm, 58 * mm], align="LEFT"))
story.append(Spacer(1, 8))
full_rows = [["套餐/会员", "收入", "点数", "全部用于10s净利", "全部用于20s净利", "全部用于30s净利", "净利率区间"]]
for name, price, pts in packages[2:]:
    values = []
    margins = []
    for d in [10, 20, 30]:
        cost = (pts / deduct[d]) * direct_cost[d]
        fee = price * payment_fee
        net = price - fee - cost
        values.append(net)
        margins.append(net / price)
    full_rows.append([name, money(price), f"{pts:,}", money(values[0]), money(values[1]), money(values[2]), f"{min(margins)*100:.1f}%-{max(margins)*100:.1f}%"])
story.append(table(full_rows, [24 * mm, 24 * mm, 26 * mm, 32 * mm, 32 * mm, 32 * mm, 26 * mm]))
story.append(Spacer(1, 8))
story.append(p("说明：上表假设用户把点数全部消耗在同一种视频上，用于测算平台需要承担的最大 API 消耗。真实使用中会混合创意刷新、定制、脚本和不同视频时长，通常会让毛利更稳定。", styles["SmallCN"]))

story.append(PageBreak())
story.append(p("6. 最终建议", styles["H1CN"]))
story.append(p("建议第一版正式支付不要做太复杂，先上线：充值包、会员、订单、支付状态、点数流水、失败退款。暂不做优惠券、发票自动化、复杂企业价和动态成本定价。", styles["BodyCN"]))
final_rows = [
    ["决策项", "建议"],
    ["主推产品", "499 元增长包 + 499 元/月增长版会员"],
    ["货币名称", "光影点，不叫货币/金币，降低金融属性"],
    ["标准扣点", "10s 1,135 点；20s 2,035 点；30s 2,935 点"],
    ["高清策略", "1080P 放在增长版以上，并按标准视频 x 1.8 扣点"],
    ["免费策略", "免费用户每周 3 次创意刷新；脚本预览可免费；真实视频不免费或只给一次体验券"],
    ["退款策略", "供应商没有成功生成任何镜头则自动退点；部分镜头失败优先免费重试失败镜头"],
    ["后台必须看", "订单收入、点数发放、点数消耗、供应商成本、单用户毛利、失败退款"],
    ["商家端不要展示", "每秒成本、供应商模型价格、平台毛利"],
]
story.append(table(final_rows, [38 * mm, 142 * mm], align="LEFT"))
story.append(p("风险提醒", styles["H2CN"]))
story.append(p("1. 如果后续视频模型价格变化，需要在后台维护成本配置，而不是写死扣点。2. 如果开放 1080P 或优先队列，需要单独监控成本。3. 税费、人工服务和渠道分佣会进一步影响真实净利润，正式财务版需要继续补充。", styles["BodyCN"]))


doc = make_doc(PDF_PATH)
doc.build(story)
print(PDF_PATH)
