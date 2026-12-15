from collector_server.production.queue import JobQueue
from collector_server.production.repositories import BatchRepository
from collector_server.production.worker_store import StoredWorkers, WorkerSettings, WorkerStore
from tests.production.test_disk_reservation import env, ssh_worker  # noqa: F401  (env is a fixture: a queue with a fake worker and fake ssh)
from tests.production.test_queue import NOW, wait_started
from tests.production.test_ssh_worker import fake_ssh  # noqa: F401  (a fixture: the stand-in ssh that "up.example" answers through)


def test_a_third_process_on_worker_card_waits_while_two_run_on_the_worker(env):  # noqa: F811
    build, add, runner, passes, ssh = env
    ssh.free_space(10**9)
    queue = build("ssh-1")
    first, second, third = add(), add(), add()
    assert queue.tick() == [first, second]
    wait_started(runner, 2)
    assert queue.tick() == []
    assert passes.get(third).status == "queued"
    runner.release(first)
    queue.wait_idle()
    assert queue.tick() == [third]  # a freed slot starts the next card
    wait_started(runner, 3)
    for card in (second, third):
        runner.release(card)
    queue.wait_idle()


def test_the_worker_setting_is_the_most_process_on_worker_cards_that_run_at_once(env, db):  # noqa: F811
    build, add, runner, passes, ssh = env
    ssh.free_space(10**9)
    store = WorkerStore(db)
    worker = store.add(WorkerSettings(name="Studio Mac", addresses=["up.example"], ssh_user="andy", concurrency=3))
    queue = JobQueue(passes, BatchRepository(db), runner, StoredWorkers(store, build=lambda record: ssh_worker(record.id)), lambda: NOW)
    cards = [add(run_on=worker.id) for _ in range(4)]
    assert queue.tick() == cards[:3]
    wait_started(runner, 3)
    assert queue.tick() == []
    assert passes.get(cards[3]).status == "queued"
    runner.release(cards[0])
    queue.wait_idle()
    assert queue.tick() == [cards[3]]
    wait_started(runner, 4)
    for card in cards[1:]:
        runner.release(card)
    queue.wait_idle()


def test_a_normal_batch_still_runs_one_card_per_worker(env):  # noqa: F811
    build, add, runner, passes, ssh = env
    ssh.free_space(10**9)
    queue = build("ssh-1")
    first, second = add(mode="normal"), add(mode="normal")
    assert queue.tick() == [first]
    wait_started(runner, 1)
    assert queue.tick() == []
    runner.release(first)
    queue.wait_idle()
    assert queue.tick() == [second]
    wait_started(runner, 2)
    runner.release(second)
    queue.wait_idle()


def test_a_process_on_worker_card_waits_while_a_normal_card_runs_on_the_worker(env):  # noqa: F811
    build, add, runner, passes, ssh = env
    ssh.free_space(10**9)
    queue = build("ssh-1")
    normal, on_worker = add(mode="normal"), add()
    assert queue.tick() == [normal]
    wait_started(runner, 1)
    assert queue.tick() == []
    assert passes.get(on_worker).status == "queued"
    runner.release(normal)
    queue.wait_idle()
    assert queue.tick() == [on_worker]
    wait_started(runner, 2)
    runner.release(on_worker)
    queue.wait_idle()
