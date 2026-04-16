from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class CorpCodeRecord:
    corp_code: str
    corp_name: str
    stock_code: str
    modify_date: str

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


@dataclass(frozen=True)
class DisclosureRecord:
    corp_cls: str
    corp_code: str
    corp_name: str
    stock_code: str
    report_name: str
    receipt_no: str
    filed_by: str
    receipt_date: str
    remarks: str

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


@dataclass(frozen=True)
class SyncState:
    last_disclosure_date: str | None = None
    last_corp_code_sync_date: str | None = None

    def to_dict(self) -> dict[str, str | None]:
        return asdict(self)
