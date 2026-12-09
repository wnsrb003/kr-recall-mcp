"""Normalized records shared by the source adapters and the tool layer."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))


def today_kst() -> date:
    return datetime.now(KST).date()


def parse_date(value: str | None) -> date | None:
    """Parse the several date shapes Korean registries use."""
    if not value:
        return None
    raw = str(value).strip()
    for fmt, size in (
        ("%Y-%m-%d %H:%M:%S.%f", 26),
        ("%Y-%m-%d %H:%M:%S", 19),
        ("%Y-%m-%d", 10),
        ("%Y%m%d", 8),
        ("%Y.%m.%d", 10),
    ):
        try:
            return datetime.strptime(raw[:size], fmt).date()
        except ValueError:
            continue
    return None


@dataclass
class RecallRecord:
    """One row of any recall registry, normalized to English keys."""

    source: str
    source_label: str
    record_id: str
    product_name: str
    company: str = ""
    category: str = ""
    reason: str = ""
    grade: str = ""
    recall_method: str = ""
    lot_or_expiry: str = ""
    manufacture_date: str = ""
    barcode: str = ""
    report_no: str = ""
    address: str = ""
    phone: str = ""
    registered_at: str = ""
    starts_on: str = ""
    ends_on: str = ""
    image_urls: list[str] = field(default_factory=list)
    detail_url: str = ""
    ingredients: str = ""
    origin_country: str = ""
    match: dict[str, object] = field(default_factory=dict)

    def to_dict(self) -> dict[str, object]:
        payload: dict[str, object] = {
            "source": self.source,
            "source_label": self.source_label,
            "record_id": self.record_id,
            "product_name": self.product_name,
            "company": self.company,
        }
        optional = {
            "category": self.category,
            "reason": self.reason,
            "grade": self.grade,
            "recall_method": self.recall_method,
            "lot_or_expiry": self.lot_or_expiry,
            "manufacture_date": self.manufacture_date,
            "barcode": self.barcode,
            "report_no": self.report_no,
            "address": self.address,
            "phone": self.phone,
            "registered_at": self.registered_at,
            "starts_on": self.starts_on,
            "ends_on": self.ends_on,
            "ingredients": self.ingredients,
            "origin_country": self.origin_country,
            "detail_url": self.detail_url,
            "image_urls": self.image_urls,
            "match": self.match,
        }
        for key, value in optional.items():
            if value:
                payload[key] = value
        return payload

    def is_active(self, on: date | None = None) -> bool | None:
        """Whether the measure still applies today (None when undated)."""
        end = parse_date(self.ends_on)
        if end is None:
            return None
        current = on or today_kst()
        return end >= current


@dataclass
class Coverage:
    """What a search actually looked at, so an agent can judge completeness."""

    source: str
    mode: str  # live | demo | fixture
    records_scanned: int = 0
    window_days: int | None = None
    oldest_record: str = ""
    complete: bool = True
    note: str = ""

    def to_dict(self) -> dict[str, object]:
        payload: dict[str, object] = {
            "source": self.source,
            "data_mode": self.mode,
            "records_scanned": self.records_scanned,
            "complete": self.complete,
        }
        if self.window_days:
            payload["window_days"] = self.window_days
        if self.oldest_record:
            payload["oldest_record"] = self.oldest_record
        if self.note:
            payload["note"] = self.note
        return payload
