from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from config import config

LOCAL_TZ = ZoneInfo(config.TIMEZONE)


def format_local(moment: datetime, with_zone: bool = False) -> str:
    local = moment.replace(tzinfo=timezone.utc).astimezone(LOCAL_TZ)
    text = f"{local:%d.%m.%Y} в {local:%H:%M}"
    if with_zone:
        hours, minutes = divmod(int(local.utcoffset().total_seconds()) // 60, 60)
        text += f" (UTC{hours:+d}{f':{minutes:02d}' if minutes else ''})"
    return text
