import time
from dataclasses import replace
from typing import Any

from snopout.connectors.base import BaseConnector
from snopout.models import Record


class SlowConnector(BaseConnector):
    def __init__(self, inner: BaseConnector, latency_s: float, name: str) -> None:
        self._inner = inner
        self._latency_s = latency_s
        self.name = name  

    def authenticate(self) -> None:
        self._inner.authenticate()

    def fetch_page(self, cursor: str | None) -> tuple[list[dict[str, Any]], str | None]:
        time.sleep(self._latency_s)  # the thread is idle here, which is what threads can overlap
        return self._inner.fetch_page(cursor)

    def transform(self, raw: dict[str, Any]) -> Record:
        return replace(self._inner.transform(raw), connector=self.name)