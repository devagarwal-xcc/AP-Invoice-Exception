"""Dashboard and report responses."""

from app.engine.models import Model
from app.engine.state import FeedItem, KpiSnapshot


class Kpis(Model):
    invoices_today: int
    invoices_yesterday: int
    auto_matched_pct: float
    open_exceptions: int
    avg_days: float
    savings: float
    discounts: float
    credits: float
    savings_today: float
    duplicates: int


class NeedsAttention(Model):
    count: int
    high: int
    manager_pending: int


class TypeCount(Model):
    name: str
    value: int


class DayCount(Model):
    day: str
    label: str
    resolved: int


class Acceptance(Model):
    accepted: int
    overridden: int
    rejected: int
    total: int
    rate: float


class WeekSavings(Model):
    week: str
    discounts: int
    credits: int


class WeekResolution(Model):
    week: str
    days: float


class VendorCount(Model):
    id: str
    name: str
    count: int


class Dashboard(Model):
    kpis: Kpis
    yesterday: KpiSnapshot
    needs_attention: NeedsAttention
    exceptions_by_type: list[TypeCount]
    resolved_per_day: list[DayCount]
    unread_threads: int
    recent_activity: list[FeedItem]


class Reports(Model):
    savings: list[WeekSavings]
    resolution: list[WeekResolution]
    top_vendors: list[VendorCount]
    total_savings: int
    acceptance: Acceptance
    exceptions_by_type: list[TypeCount]
