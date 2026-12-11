# Benchmark: sync several sources against a simulated slow API. 
# Baseline is sequential.

import statistics
import tempfile
import time
from pathlib import Path

from snopout.connectors.fake import FakeConnector
from snopout.connectors.slow import SlowConnector
from snopout.db.loader import count_records
from snopout.db.schema import get_connection, init_db
from snopout.pipeline.runner import run_sync

SOURCES = 8
ITEMS = 20    # FakeConnector serves 2 items per page
PAGES = ITEMS // 2
LATENCY_S = 0.05    # simulated network wait per page
REPEATS = 3


def make_sources() -> list[SlowConnector]:
    return [SlowConnector(FakeConnector(ITEMS), LATENCY_S, name=f'fake-{i}') for i in range(SOURCES)]


def run_sequential(db_path: str) -> tuple[float, int]:
    conn = get_connection(db_path)
    init_db(conn)
    start = time.perf_counter()
    results = [run_sync(conn, source) for source in make_sources()]
    elapsed = time.perf_counter() - start
    rows = count_records(conn)
    conn.close()
    assert all(r.status == 'success' for r in results)
    return elapsed, rows


if __name__ == '__main__':
    print(f'sources={SOURCES} pages_per_source={PAGES} latency={LATENCY_S}s repeats={REPEATS}')
    print(f'total simulated wait: {SOURCES * PAGES * LATENCY_S:.2f} s')
    times = []
    for i in range(1, REPEATS + 1):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            elapsed, rows = run_sequential(str(Path(tmp) / 'bench.db'))
        times.append(elapsed)
        print(f'run {i}: sequential {elapsed:.2f} s, rows={rows}')
    print(f'median sequential: {statistics.median(times):.2f} s')