from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class RawTrend:
    source_kind: str
    external_id: str
    title: str
    url: str
    channel_name: str = ""
    published_at: datetime | None = None
    view_count: int | None = None
    like_count: int | None = None
    comment_count: int | None = None
    duration_seconds: int | None = None
    keyword: str = ""
    views_per_hour: float | None = None
    raw: dict = field(default_factory=dict)
