"""A collector set to the fallback order runs on the first worker that passes its check, else on this computer."""
from collector_server.collection.domain import CollectorRecord
from collector_server.collection.models import CollectorConfig
from collector_server.collection.source_choice import resolve_fallback


def record(worker_id="fallback"):
    return CollectorRecord.from_config(CollectorConfig(name="C", source_type="worker", worker_id=worker_id, input_folder="/in", output_folder="/out"))


def test_the_first_passing_worker_is_used():
    assert resolve_fallback(record(), lambda: "mac").worker_id == "mac"


def test_this_computer_is_used_when_no_worker_passes():
    resolved = resolve_fallback(record(), lambda: None)
    assert (resolved.source_type, resolved.worker_id) == ("local", "")


def test_a_single_worker_choice_is_left_alone():
    assert resolve_fallback(record("studio"), lambda: "mac").worker_id == "studio"


def test_a_fallback_run_is_undone_on_the_machine_it_ran_on(db):
    from datetime import datetime

    from collector_server.collection.run_repository import RunRepository
    from collector_server.collection.undo import UndoService

    runs = RunRepository(db)
    db.execute("INSERT INTO collectors (name, source, transfer, enabled, kind, time, weekdays, day_of_month, cron) VALUES ('C','/in','copy',0,'daily','00:00','[]',1,'')")
    run = runs.add(1, datetime(2026, 12, 16), "manual", "done", "", worker_id="mac")
    asked = []
    undo = UndoService(None, runs, "local files", None, lambda worker_id: asked.append(worker_id) or "worker files")
    assert undo._files_for(runs.get(run.id)) == "worker files" and asked == ["mac"]
