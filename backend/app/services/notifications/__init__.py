"""多渠道通知适配器与冷却去重告警分发包。"""

from app.services.notifications.alert_dispatcher import (
    create_notification_channel,
    delete_notification_channel,
    dispatch_alert_events,
    get_notification_adapter,
    list_notification_channels,
    mount_default_probe_alert_hook,
    resolve_event_cooldown_hours,
    scan_and_dispatch_expiring_subscriptions,
    send_test_notification,
    update_notification_channel,
)
from app.services.notifications.base import (
    AlertEvent,
    NotificationAdapter,
    NotificationDeliveryError,
)
from app.services.notifications.desktop import (
    DesktopNotificationAdapter,
    DesktopPopupMessage,
    DesktopPopupQueue,
    desktop_popup_queue,
)
from app.services.notifications.dingtalk import (
    DingTalkNotificationAdapter,
    build_signed_dingtalk_url,
    compute_dingtalk_signature,
)
from app.services.notifications.feishu import FeishuNotificationAdapter
from app.services.notifications.smtp_email import SmtpEmailNotificationAdapter

__all__ = [
    "AlertEvent",
    "DesktopNotificationAdapter",
    "DesktopPopupMessage",
    "DesktopPopupQueue",
    "DingTalkNotificationAdapter",
    "FeishuNotificationAdapter",
    "NotificationAdapter",
    "NotificationDeliveryError",
    "SmtpEmailNotificationAdapter",
    "build_signed_dingtalk_url",
    "compute_dingtalk_signature",
    "create_notification_channel",
    "delete_notification_channel",
    "desktop_popup_queue",
    "dispatch_alert_events",
    "get_notification_adapter",
    "list_notification_channels",
    "mount_default_probe_alert_hook",
    "resolve_event_cooldown_hours",
    "scan_and_dispatch_expiring_subscriptions",
    "send_test_notification",
    "update_notification_channel",
]
