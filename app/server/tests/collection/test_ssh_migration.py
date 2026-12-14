from collector_server.collection.collector_repository import CollectorRepository
from collector_server.collection.ssh_migration import migrate_ssh_collectors
from collector_server.production.schema import ensure_schema
from collector_server.production.worker_store import WorkerStore


def an_ssh_collector(db, name, host, user, folder="/volume1/clips"):
    """A collector as the old typed-in SSH source saved it."""
    repo = CollectorRepository(db)
    record = repo.add(name, folder)
    db.execute("UPDATE collectors SET source_type='ssh', ssh_host=?, ssh_user=?, ssh_key_path='~/.ssh/id_ed25519', output_folder='/out' WHERE id=?", (host, user, record.id))
    return record.id


def test_an_ssh_collector_becomes_a_worker_source_on_a_worker_made_from_its_host_and_user(db):
    ensure_schema(db)
    store = WorkerStore(db)
    collector_id = an_ssh_collector(db, "Coach", "coach-nas", "andy")
    assert migrate_ssh_collectors(db, store) == 1
    config = CollectorRepository(db).get(collector_id).config()
    worker = store.get(config.worker_id)
    assert config.source_type == "worker"
    assert (worker.addresses, worker.ssh_user, worker.kind) == (["coach-nas"], "andy", "ssh")
    assert config.input_folder == "/volume1/clips" and config.output_folder == "/out"


def test_collectors_on_the_same_host_and_user_share_one_worker(db):
    ensure_schema(db)
    store = WorkerStore(db)
    first = an_ssh_collector(db, "A", "coach-nas", "andy")
    second = an_ssh_collector(db, "B", "coach-nas", "andy", "/volume1/other")
    other_user = an_ssh_collector(db, "C", "coach-nas", "sam")
    migrate_ssh_collectors(db, store)
    repo = CollectorRepository(db)
    ids = [repo.get(i).worker_id for i in (first, second, other_user)]
    assert ids[0] == ids[1] != ids[2]
    assert len([w for w in store.list() if w.kind == "ssh"]) == 2


def test_running_the_migration_again_changes_nothing(db):
    ensure_schema(db)
    store = WorkerStore(db)
    an_ssh_collector(db, "Coach", "coach-nas", "andy")
    migrate_ssh_collectors(db, store)
    assert migrate_ssh_collectors(db, store) == 0
    assert len(store.list()) == 2  # This computer and the new worker


def test_local_collectors_are_left_alone(db):
    ensure_schema(db)
    local = CollectorRepository(db).add("Cam", "/Volumes/CamA")
    migrate_ssh_collectors(db, WorkerStore(db))
    config = CollectorRepository(db).get(local.id).config()
    assert config.source_type == "local" and config.worker_id == ""


def test_a_collector_whose_host_cannot_be_a_worker_is_asked_to_pick_one(db):
    ensure_schema(db)
    collector_id = an_ssh_collector(db, "Odd", "coach-nas", "")  # no user name
    migrate_ssh_collectors(db, WorkerStore(db))
    config = CollectorRepository(db).get(collector_id).config()
    assert config.source_type == "worker" and config.worker_id == ""
