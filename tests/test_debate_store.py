"""DebateStore: v2 record, event log and audit log round-trips; strictly ordered events."""

from __future__ import annotations

from pathlib import Path

from src.engine.engine import DebateEngine, EventSink
from src.llm.fake import FakeRuntime
from src.storage.debates import DebateStore
from src.storage.paths import DataLayout
from tests.engine_helpers import ScriptedDebate, make_record, run_to_end


def test_record_events_and_llm_log_round_trip(data_root: Path) -> None:
    store = DebateStore(DataLayout(data_root))
    record = make_record()
    sink = EventSink(store, record.situation_slug, record.debate_id)
    engine = DebateEngine(record, FakeRuntime(ScriptedDebate()), sink, store=store,
                          retry_delay_s=0.0, sleep=lambda _s: None)
    run_to_end(engine)

    loaded = store.load(record.situation_slug, record.debate_id)
    assert loaded.debate_id == record.debate_id and loaded.turns
    events = store.load_events(record.situation_slug, record.debate_id)
    seqs = [e.seq for e in events]
    assert seqs and seqs == sorted(set(seqs))
    assert [r.debate_id for r in store.list_records(record.situation_slug)] == [record.debate_id]
    llm_log = DataLayout(data_root).debate_file(record.situation_slug, record.debate_id).with_suffix(".llm.jsonl")
    assert llm_log.is_file() and llm_log.read_text(encoding="utf-8").strip()
