"""Immutable billing catalog and pure price calculations.

Balance mutation and order persistence intentionally remain in the application
transaction boundary so there is still only one charging/refund path.
"""
BILLING_NAME = "光影点"
BILLING_PACKAGES = [
    {"id":"trial","name":"体验包","price":39,"points":1200,"positioning":"试一次，低门槛"},
    {"id":"starter","name":"入门包","price":99,"points":3600,"positioning":"小店轻量使用"},
    {"id":"standard","name":"标准包","price":199,"points":8000,"positioning":"适合初次付费"},
    {"id":"growth","name":"增长包","price":499,"points":22000,"positioning":"建议主推，高性价比","recommended":True},
    {"id":"pro","name":"专业包","price":999,"points":50000,"positioning":"高频使用或代运营"},
]
BILLING_MEMBERSHIPS = [
    {"id":"free","name":"免费试用","price":0,"monthly_points":300,"store_limit":1,"free_idea_refresh":3,"features":["每周 3 次免费创意刷新","体验脚本和少量功能"]},
    {"id":"creator","name":"创作版","price":199,"monthly_points":8000,"store_limit":1,"free_idea_refresh":12,"features":["去水印","创意库","标准生成"]},
    {"id":"growth","name":"增长版","price":499,"monthly_points":22000,"store_limit":3,"free_idea_refresh":30,"features":["优先队列","1080P 可用","更多模板"],"recommended":True},
    {"id":"pro","name":"专业版","price":999,"monthly_points":50000,"store_limit":10,"free_idea_refresh":80,"features":["团队账号","品牌模板","优先支持"]},
]
BILLING_COSTS = {"idea_refresh":79,"idea_customization":169,"script_rewrite":99,"video":{10:1135,20:2035,30:2935,40:3835},"hd_multiplier":1.8,"priority_multiplier":1.15}


def billing_config():
    return {"name":BILLING_NAME,"packages":BILLING_PACKAGES,"memberships":BILLING_MEMBERSHIPS,"costs":BILLING_COSTS}


def package_by_id(package_id):
    return next((item for item in BILLING_PACKAGES if item["id"] == str(package_id)), None)


def membership_by_id(plan_id):
    return next((item for item in BILLING_MEMBERSHIPS if item["id"] == str(plan_id)), None)


def video_coin_cost_for_duration(duration):
    duration = int(duration or 10)
    if duration <= 10:
        return BILLING_COSTS["video"][10]
    if duration <= 20:
        return BILLING_COSTS["video"][20]
    if duration <= 30:
        return BILLING_COSTS["video"][30]
    return BILLING_COSTS["video"][40]
