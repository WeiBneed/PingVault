"""内置 18 个高频国内外订阅服务模板库、别名词典与分步退订指南（工程规范 §12.4）。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

VALID_CATEGORIES: frozenset[str] = frozenset(
    {"AI 工具", "云服务", "影音娱乐", "效率工具", "开发服务", "其他"}
)

VALID_BILLING_CYCLES: frozenset[str] = frozenset(
    {"weekly", "monthly", "quarterly", "yearly"}
)


@dataclass(frozen=True, slots=True)
class ServiceTemplate:
    """单个内置高频服务模板定义（不可变值对象）。"""

    key: str
    name: str
    icon_code: str
    category: str
    default_amount: Decimal
    currency: str
    billing_cycle: str
    cancel_guide: str
    cancel_url: str
    aliases: tuple[str, ...]


# 严格锁定 18 个内置模板：国内高频 10 个 + 海外与开发者高频 8 个
BUILTIN_TEMPLATES: tuple[ServiceTemplate, ...] = (
    # ==================== 国内高频（10 个） ====================
    ServiceTemplate(
        key="tencent_video",
        name="腾讯视频 VIP",
        icon_code="TX",
        category="影音娱乐",
        default_amount=Decimal("25.00"),
        currency="CNY",
        billing_cycle="monthly",
        cancel_guide=(
            "1. 微信开通：打开微信 → 我 → 服务 → 钱包 → 底部「支付设置」→「自动续费」→ 选择腾讯视频关闭\n"
            "2. 支付宝开通：打开支付宝 → 我的 → 右上角设置 →「支付设置」→「免密支付/自动扣款」→ 关闭腾讯视频\n"
            "3. App 内查询：打开腾讯视频 App → 个人中心 → VIP 会员 → 续费管理 → 关闭自动续费"
        ),
        cancel_url="https://film.qq.com/",
        aliases=("腾讯视频", "腾讯视频vip", "深圳市腾讯计算机", "tencenvideo", "腾讯vip"),
    ),
    ServiceTemplate(
        key="iqiyi_vip",
        name="爱奇艺黄金 VIP",
        icon_code="IQ",
        category="影音娱乐",
        default_amount=Decimal("25.00"),
        currency="CNY",
        billing_cycle="monthly",
        cancel_guide=(
            "1. 打开爱奇艺 App → 我的 → 我的 VIP 会员 → 点击昵称下方「管理自动续费」→ 取消自动续费\n"
            "2. 微信/支付宝渠道：进入微信「支付设置 → 自动续费」或支付宝「免密支付/自动扣款」关闭北京爱奇艺科技扣款项\n"
            "3. Apple 订阅渠道：iPhone「设置」→ Apple ID →「订阅」→ 选择爱奇艺取消"
        ),
        cancel_url="https://vip.iqiyi.com/",
        aliases=("爱奇艺", "爱奇艺黄金vip", "爱奇艺会员", "北京爱奇艺科技有限公司", "iqiyi"),
    ),
    ServiceTemplate(
        key="bilibili_big",
        name="哔哩哔哩大会员",
        icon_code="BL",
        category="影音娱乐",
        default_amount=Decimal("15.00"),
        currency="CNY",
        billing_cycle="monthly",
        cancel_guide=(
            "1. 打开哔哩哔哩 App → 我的 →「我的大会员」→ 右上角「大会员服务协议/自动续费管理」→ 解约自动续费\n"
            "2. 微信/支付宝渠道：前往微信「服务 → 钱包 → 支付设置 → 自动续费」或支付宝「免密支付」关闭上海宽娱数码/幻电科技扣费"
        ),
        cancel_url="https://account.bilibili.com/big",
        aliases=("哔哩哔哩", "b站大会员", "哔哩哔哩大会员", "bilibili", "上海宽娱数码", "上海幻电信息"),
    ),
    ServiceTemplate(
        key="netease_music",
        name="网易云音乐黑胶 VIP",
        icon_code="WY",
        category="影音娱乐",
        default_amount=Decimal("15.00"),
        currency="CNY",
        billing_cycle="monthly",
        cancel_guide=(
            "1. 打开网易云音乐 App → 左上角菜单 →「会员中心」→ 右上角头像旁「管理自动续费」→ 关闭服务\n"
            "2. 微信/支付宝渠道：在微信「自动续费」或支付宝「免密支付/自动扣款」中关闭杭州网易云音乐扣费项"
        ),
        cancel_url="https://music.163.com/",
        aliases=("网易云音乐", "黑胶vip", "网易云黑胶", "杭州网易云音乐", "neteasemusic"),
    ),
    ServiceTemplate(
        key="qq_music",
        name="QQ 音乐豪华绿钻",
        icon_code="QM",
        category="影音娱乐",
        default_amount=Decimal("18.00"),
        currency="CNY",
        billing_cycle="monthly",
        cancel_guide=(
            "1. 打开 QQ 音乐 App → 我的 →「会员中心」→ 右上角更多「个人中心/已购项目」→ 管理自动续费并关闭\n"
            "2. 微信支付渠道：打开微信 → 我 → 服务 → 钱包 →「支付设置」→「自动续费」→ 关闭 QQ 音乐绿钻"
        ),
        cancel_url="https://y.qq.com/",
        aliases=("qq音乐", "豪华绿钻", "qq音乐绿钻", "腾讯音乐", "qqmusic"),
    ),
    ServiceTemplate(
        key="baidu_netdisk",
        name="百度网盘超级会员",
        icon_code="BD",
        category="效率工具",
        default_amount=Decimal("18.00"),
        currency="CNY",
        billing_cycle="monthly",
        cancel_guide=(
            "1. 打开百度网盘 App → 我的 →「会员中心」→ 右上角「管理自动续费」→ 点击取消自动续费\n"
            "2. 支付宝/微信渠道：进入支付宝「免密支付/自动扣款」或微信「自动续费」关闭度小满/北京百度网讯扣费服务"
        ),
        cancel_url="https://pan.baidu.com/buy/center",
        aliases=("百度网盘", "百度网盘超级会员", "百度云会员", "北京百度网讯", "baidunetdisk"),
    ),
    ServiceTemplate(
        key="quark_svip",
        name="夸克网盘 SVIP",
        icon_code="QK",
        category="效率工具",
        default_amount=Decimal("19.80"),
        currency="CNY",
        billing_cycle="monthly",
        cancel_guide=(
            "1. 打开夸克 App → 右下角网盘/个人中心 →「会员中心」→「续费管理」→ 取消连续包月\n"
            "2. 支付宝渠道（最常见）：支付宝 → 我的 → 设置 →「支付设置」→「免密支付/自动扣款」→ 找到夸克网盘并关闭服务"
        ),
        cancel_url="https://pan.quark.cn/",
        aliases=("夸克网盘", "夸克svip", "夸克会员", "广州市动景计算机", "quark"),
    ),
    ServiceTemplate(
        key="wps_super",
        name="WPS 超级会员",
        icon_code="WP",
        category="效率工具",
        default_amount=Decimal("15.00"),
        currency="CNY",
        billing_cycle="monthly",
        cancel_guide=(
            "1. 访问个人中心 vip.wps.cn 或打开 WPS App → 我 →「我的会员」→「续费管理」→ 关闭自动续费\n"
            "2. 微信/支付宝渠道：在微信「自动续费」或支付宝「免密支付」中关闭珠海金山办公软件扣费服务"
        ),
        cancel_url="https://vip.wps.cn/",
        aliases=("wps", "wps超级会员", "wps会员", "金山办公", "珠海金山办公软件"),
    ),
    ServiceTemplate(
        key="aliyun_ecs",
        name="阿里云（轻量/ECS）",
        icon_code="AL",
        category="云服务",
        default_amount=Decimal("99.00"),
        currency="CNY",
        billing_cycle="yearly",
        cancel_guide=(
            "1. 登录阿里云控制台 → 顶部「费用与成本」→ 左侧「续费管理」\n"
            "2. 切换至「自动续费」标签页，找到目标轻量应用服务器或 ECS 实例\n"
            "3. 点击右侧「开通不续费 / 设为手动续费」确认保存"
        ),
        cancel_url="https://renew.console.aliyun.com/",
        aliases=("阿里云", "阿里云计算", "阿里云轻量", "阿里云ecs", "aliyun", "alibabacloud"),
    ),
    ServiceTemplate(
        key="jd_plus",
        name="京东 PLUS 会员",
        icon_code="JD",
        category="其他",
        default_amount=Decimal("99.00"),
        currency="CNY",
        billing_cycle="yearly",
        cancel_guide=(
            "1. 打开京东 App → 我的 → 顶部「PLUS 会员」→ 右上角「立即续费/管理自动续费」→ 关闭先享后付或自动续费\n"
            "2. 微信支付渠道：打开微信 → 服务 → 钱包 →「支付设置」→「自动续费」→ 关闭京东 PLUS 扣费"
        ),
        cancel_url="https://plus.jd.com/",
        aliases=("京东plus", "京东plus会员", "京东会员", "网银在线", "jdplus"),
    ),
    # ==================== 海外与开发者高频（8 个） ====================
    ServiceTemplate(
        key="chatgpt_plus",
        name="ChatGPT Plus",
        icon_code="OA",
        category="AI 工具",
        default_amount=Decimal("20.00"),
        currency="USD",
        billing_cycle="monthly",
        cancel_guide=(
            "1. 网页端登录 chatgpt.com → 点击左下角/右上角个人头像 →「Settings」\n"
            "2. 切换至「Subscription（订阅）」菜单 → 点击「Manage」进入 Stripe 账单页 → 点击「Cancel Plan」\n"
            "3. 若通过 iOS App Store 订阅：iPhone「设置」→ Apple ID →「订阅」→ 选择 ChatGPT 取消"
        ),
        cancel_url="https://chatgpt.com/#settings/Subscription",
        aliases=("chatgpt", "chatgptplus", "openai", "openaichatgpt"),
    ),
    ServiceTemplate(
        key="cursor_pro",
        name="Cursor Pro",
        icon_code="CU",
        category="AI 工具",
        default_amount=Decimal("20.00"),
        currency="USD",
        billing_cycle="monthly",
        cancel_guide=(
            "1. 登录 cursor.com/settings 账户设置面板\n"
            "2. 点击 Billing 区域的「Manage Subscription」跳转 Stripe 账单管理页\n"
            "3. 点击「Cancel Plan」确认取消（试用期内取消不会产生正式扣款）"
        ),
        cancel_url="https://www.cursor.com/settings",
        aliases=("cursor", "cursorpro", "anysphere", "cursorai"),
    ),
    ServiceTemplate(
        key="claude_pro",
        name="Claude Pro",
        icon_code="CL",
        category="AI 工具",
        default_amount=Decimal("20.00"),
        currency="USD",
        billing_cycle="monthly",
        cancel_guide=(
            "1. 登录 claude.ai → 点击左下角个人头像 →「Settings」→「Billing」\n"
            "2. 点击「Cancel subscription」并确认取消续订，当前已付计费周期内仍可正常使用"
        ),
        cancel_url="https://claude.ai/settings/billing",
        aliases=("claude", "claudepro", "anthropic", "claudeai"),
    ),
    ServiceTemplate(
        key="github_copilot",
        name="GitHub Copilot",
        icon_code="GH",
        category="AI 工具",
        default_amount=Decimal("10.00"),
        currency="USD",
        billing_cycle="monthly",
        cancel_guide=(
            "1. 登录 GitHub → 右上角头像「Settings」→ 左侧「Billing and licensing」→「Plans and usage」\n"
            "2. 在 GitHub Copilot 区域点击「Edit / Cancel」→ 确认取消自动续费"
        ),
        cancel_url="https://github.com/settings/billing",
        aliases=("githubcopilot", "copilot", "github", "ghcopilot"),
    ),
    ServiceTemplate(
        key="apple_icloud",
        name="Apple iCloud+",
        icon_code="IC",
        category="云服务",
        default_amount=Decimal("21.00"),
        currency="CNY",
        billing_cycle="monthly",
        cancel_guide=(
            "1. 在 iPhone / iPad 打开「设置」→ 点击顶部个人 Apple ID 姓名\n"
            "2. 进入「iCloud」→「管理账户储存空间」→「更改储存空间方案」→ 选择「降级选项」切回免费 5GB\n"
            "3. 同时可在微信/支付宝免密设置中核查云上贵州 Apple 服务代扣项"
        ),
        cancel_url="https://support.apple.com/zh-cn/108318",
        aliases=("icloud", "icloud+", "appleicloud", "云上贵州", "苹果icloud"),
    ),
    ServiceTemplate(
        key="notion_plus",
        name="Notion Plus",
        icon_code="NT",
        category="效率工具",
        default_amount=Decimal("10.00"),
        currency="USD",
        billing_cycle="monthly",
        cancel_guide=(
            "1. 桌面端打开 Notion → 左侧栏「Settings & members」→「Billing」或「Upgrade / Plans」\n"
            "2. 点击「Downgrade to Free」降级至免费个人版以停止下期自动扣费"
        ),
        cancel_url="https://www.notion.so/",
        aliases=("notion", "notionplus", "notionai", "notionlabs"),
    ),
    ServiceTemplate(
        key="spotify_premium",
        name="Spotify Premium",
        icon_code="SP",
        category="影音娱乐",
        default_amount=Decimal("11.99"),
        currency="USD",
        billing_cycle="monthly",
        cancel_guide=(
            "1. 浏览器登录 spotify.com/account 账户概览页\n"
            "2. 在「Your plan（你的方案）」下方点击「Cancel plan / 取消订阅」并按页面提示确认到底"
        ),
        cancel_url="https://www.spotify.com/account/overview/",
        aliases=("spotify", "spotifypremium"),
    ),
    ServiceTemplate(
        key="youtube_premium",
        name="YouTube Premium",
        icon_code="YT",
        category="影音娱乐",
        default_amount=Decimal("13.99"),
        currency="USD",
        billing_cycle="monthly",
        cancel_guide=(
            "1. 登录 youtube.com/paid_memberships 已购会员管理页\n"
            "2. 点击「Manage membership（管理会员资格）」→ 点击「Deactivate（停用）」→ 选择「Continue to cancel」"
        ),
        cancel_url="https://www.youtube.com/paid_memberships",
        aliases=("youtube", "youtubepremium", "youtubemusic", "google*youtube"),
    ),
)

_TEMPLATE_BY_KEY: dict[str, ServiceTemplate] = {tpl.key: tpl for tpl in BUILTIN_TEMPLATES}
_NON_ALNUM_CJK_RE = re.compile(r"[\s\-_·•()（）\[\]【】]+")


def normalize_service_name(raw_name: str) -> str:
    """将商户或服务名归一化（去空白与括号装饰符、转小写），供模板匹配与收件箱两级查重共用。"""
    cleaned = _NON_ALNUM_CJK_RE.sub("", raw_name.strip().lower())
    return cleaned


def get_all_templates() -> tuple[ServiceTemplate, ...]:
    """返回全部 18 个内置高频服务模板。"""
    return BUILTIN_TEMPLATES


def get_template_by_key(template_key: str | None) -> ServiceTemplate | None:
    """按唯一键（template_key）精确查找内置模板。"""
    if not template_key:
        return None
    return _TEMPLATE_BY_KEY.get(template_key.strip())


def match_template_by_name(raw_name: str) -> ServiceTemplate | None:
    """根据原始服务名或账单商户名匹配内置模板（优先精确归一化匹配，其次别名包含匹配）。"""
    norm = normalize_service_name(raw_name)
    if not norm:
        return None

    # 1) 精确命中模板标准名或任一别名
    for tpl in BUILTIN_TEMPLATES:
        if norm == normalize_service_name(tpl.name):
            return tpl
        for alias in tpl.aliases:
            if norm == normalize_service_name(alias):
                return tpl

    # 2) 子串包含命中（处理如“深圳市腾讯计算机系统有限公司-腾讯视频自动续费”长账单摘要）
    for tpl in BUILTIN_TEMPLATES:
        for alias in tpl.aliases:
            norm_alias = normalize_service_name(alias)
            if len(norm_alias) >= 2 and norm_alias in norm:
                return tpl

    return None
