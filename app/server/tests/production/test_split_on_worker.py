import itertools
import os
import threading

import pytest

from collector_server.production.builtin import build_registry
from collector_server.production.catalog import StageLibrary
from collector_server.production.output_paths import claim_root, output_paths
from collector_server.production.picture_cache import PictureCache
from collector_server.production.process_on_worker import SCRATCH_ROOT
from collector_server.production.queue import JobQueue
from collector_server.production.repositories import BatchRepository, PassRepository
from collector_server.production.schema import ensure_schema
from collector_server.production.service import ProductionService
from collector_server.production.stage_api import StageStep
from collector_server.production.worker_store import LOCAL_ID, FixedWorkers
from collector_server.shared.worker import LocalWorker
from tests.production.helpers import FakePipelines, make_clip, requires_ffmpeg
from tests.production.test_disk_reservation import ssh_worker
from tests.production.test_process_on_worker import JOIN, NOW, SMALL, Env, sabotage_fetch, worker_for
from tests.production.test_queue import wait_started
from tests.production.test_ssh_worker import fake_ssh  # noqa: F401  (fake_ssh is a fixture)

SPLIT = {**SMALL, "limit_length": {"maxSeconds": 4, "choice": "split", "minRemainderSeconds": 0}}  # nine seconds in three clips: 4, 4 and 1
ABANDONED = "The split was abandoned"


@pytest.fixture
def env(db, tmp_path, fake_ssh):  # noqa: F811
    return Env(db, tmp_path, worker_for(fake_ssh))


@pytest.fixture
def service(db, env, tmp_path):
    return ProductionService(env.batches, env.passes, env.logs, StageLibrary(build_registry()), FakePipelines(), lambda: NOW,
                             str(env.out), ["local"], pictures=PictureCache(str(tmp_path / "cache")))


def three_clips(env, seconds=3):
    for name in ("a", "b", "c"):
        make_clip(env.inbox / f"{name}.mp4", seconds=seconds)


def split_folder(env, first):
    """The worker folder of a split: the first card's own folder, which holds the clips every part renders from."""
    return env.scratch / str(first.batch_id) / str(first.id)


def copy_lines(env, card):
    return [line for line in env.logs.for_pass(card.id, "pipeline") if "to the worker" in line]


@requires_ffmpeg
def test_a_long_video_on_a_worker_batch_splits_into_parts_without_the_refusal(env):
    three_clips(env)
    first = env.run(env.queue(settings=SPLIT))
    assert first.status == "review" and first.error is None
    assert (first.part_number, first.part_count) == (1, 3)
    assert [(p.part_number, p.part_count, p.split_of) for p in env.passes.children(first.id)] == [(2, 3, first.id), (3, 3, first.id)]


@requires_ffmpeg
def test_the_first_card_keeps_its_worker_copies_after_its_run_ends(env):
    three_clips(env)
    first = env.run(env.queue(settings=SPLIT))
    assert sorted(os.listdir(split_folder(env, first) / "input")) == ["a.mp4", "b.mp4", "c.mp4"]  # the clips the parts render from
    assert sorted(os.listdir(split_folder(env, first))) == ["input"]  # its own intermediates and result folder are gone
    assert os.path.isfile(first.output.path)  # its own video is on the NAS as usual


@requires_ffmpeg
def test_each_part_card_renders_from_the_kept_copies_and_writes_its_output_in_the_usual_layout(env):
    three_clips(env)
    first = env.run(env.queue(settings=SPLIT))
    second, third = [env.run(part) for part in env.passes.children(first.id)]
    for card in (second, third):
        assert card.status == "review" and card.error is None
        assert copy_lines(env, card) == []  # no clip is copied from the NAS again
        folder, _ = output_paths(env.batches.get(card.batch_id), card.id, card.number)
        assert card.output.path == os.path.join(folder, "output.mp4")
        assert os.path.getsize(card.output.path) == card.output.size_bytes
        assert sorted(os.listdir(folder)) == [".short-editor-pass", "output.mp4"]
    assert abs(second.output.duration - 4.0) < 0.4 and abs(third.output.duration - 1.0) < 0.4


@requires_ffmpeg
def test_the_worker_copies_are_deleted_only_after_the_last_part_finishes(env):
    three_clips(env)
    first = env.run(env.queue(settings=SPLIT))
    second, third = env.passes.children(first.id)
    env.run(second)
    assert os.path.isfile(split_folder(env, first) / "input" / "c.mp4")  # the last part still needs them
    env.run(third)
    assert not os.path.exists(split_folder(env, first))


@requires_ffmpeg
def test_a_part_that_fails_abandons_the_split_and_removes_its_copies(env):
    three_clips(env)
    first = env.run(env.queue(settings=SPLIT))
    second, third = env.passes.children(first.id)
    sabotage_fetch(env.worker, times=10)  # every final copy back comes back the wrong size, so the part fails
    failed = env.run(second)
    assert failed.status == "failed" and "could not be copied to the NAS" in failed.error
    assert env.passes.get(third.id).status == "failed" and ABANDONED in env.passes.get(third.id).error
    assert not os.path.exists(split_folder(env, first))  # nothing is left on the worker
    assert env.passes.get(first.id).status == "review"


@requires_ffmpeg
def test_a_paused_part_resumes_from_the_stages_it_finished(env):
    three_clips(env)
    first = env.run(env.queue(settings=SPLIT))
    second, _ = env.passes.children(first.id)
    env.passes.update(second.id, resume_at=None, status="queued")  # as a part looks once a pause has cleared its start point
    resumed = env.run(second)
    assert resumed.status == "review" and resumed.error is None
    log = env.logs.for_pass(resumed.id, "pipeline")
    assert not any(line.startswith("Limit length started") for line in log)
    assert copy_lines(env, resumed) == []


@requires_ffmpeg
def test_running_the_first_card_again_replaces_its_part_cards_and_removes_the_copies_after_the_last_part(env, service):
    three_clips(env)
    first = env.run(env.queue(settings=SPLIT))
    before = {part.part_number: part.id for part in env.passes.children(first.id)}
    service.save_stage_settings(first.id, "limit_length", {"maxSeconds": 2, "minRemainderSeconds": 0})
    first = env.run(service.rerun_from(first.id, 0))  # a fresh run of the first card splits again
    after = {part.part_number: part.id for part in env.passes.children(first.id)}
    assert first.part_count == 5 and sorted(after) == [2, 3, 4, 5]
    assert after[2] == before[2] and after[3] == before[3]  # the part cards are updated, not duplicated
    for number in (2, 3, 4, 5):
        env.run(env.passes.get(after[number]))
        assert os.path.isdir(split_folder(env, first)) is (number < 5)  # the copies stay until the last part is done
    assert not os.path.exists(split_folder(env, first))


@requires_ffmpeg
def test_a_normal_split_is_unchanged_and_its_parts_render_on_this_computer_without_worker_copies(env):
    three_clips(env)
    steps = [StageStep(key=k, settings=SPLIT.get(k, {})) for k in JOIN]
    batch = env.batches.create("Normal", str(env.inbox), None, steps, LOCAL_ID, str(env.out), NOW)
    card = env.passes.create(batch.id, NOW)
    env.runner.run(card.id, LocalWorker())
    first = env.passes.get(card.id)
    parts = env.passes.children(first.id)
    assert first.status == "review" and [part.part_number for part in parts] == [2, 3]
    assert not os.path.exists(env.scratch)  # nothing is copied to a worker
    part = env.passes.get(parts[0].id)
    env.runner.run(part.id, LocalWorker())
    assert env.passes.get(part.id).status == "review"


# ---- the queue: a split holds its reservation, its parts run one at a time, and an abandoned split lets go


class SplitRunner:
    """Stands in for PassRunner. A card runs until the test releases it. A first card that is set to split makes its part cards
    queued when it runs, as PassRunner does. A card ends with the status in `ends`, or review."""

    def __init__(self, passes):
        self.passes = passes
        self.started = []
        self.gates = {}
        self.ends = {}
        self.parts = {}

    def run(self, pass_id, worker):
        self.passes.update(pass_id, only_if_status="queued", status="running")
        self.started.append(pass_id)
        self.gates.setdefault(pass_id, threading.Event()).wait(5)
        card = self.passes.get(pass_id)
        if card.split_of is None and self.parts.get(pass_id, 1) > 1 and not self.passes.children(pass_id):
            count = self.parts[pass_id]
            self.passes.update(pass_id, part_number=1, part_count=count)
            for number in range(2, count + 1):
                part = self.passes.create(card.batch_id, NOW, folder=card.folder)
                self.passes.update(part.id, split_of=pass_id, part_number=number, part_count=count, status="queued")
        self.passes.update(pass_id, status=self.ends.get(pass_id, "review"))

    def release(self, pass_id):
        self.gates.setdefault(pass_id, threading.Event()).set()


@pytest.fixture
def queue_env(db, tmp_path, fake_ssh):  # noqa: F811
    ensure_schema(db)
    batches, passes = BatchRepository(db), PassRepository(db)
    runner = SplitRunner(passes)
    numbers = itertools.count(1)

    def build(*worker_ids, scratch_root=SCRATCH_ROOT):
        workers = FixedWorkers({worker_id: ssh_worker(worker_id) for worker_id in worker_ids})
        return JobQueue(passes, batches, runner, workers, lambda: NOW, scratch_root=scratch_root)

    def add(run_on="ssh-1", input_bytes=0, parts=1):
        folder = tmp_path / f"in{next(numbers)}"
        folder.mkdir()
        if input_bytes:
            (folder / "clip.mp4").write_bytes(b"x" * input_bytes)
        batch = batches.create("B", str(folder), None, [StageStep(key="scan_folder")], run_on, str(tmp_path / "out"), NOW, mode="process_on_worker")
        card = passes.create(batch.id, NOW).id
        runner.parts[card] = parts
        return card

    return build, add, runner, passes, fake_ssh


def test_a_split_holds_the_first_cards_reservation_until_its_last_part_ends(queue_env):
    build, add, runner, passes, ssh = queue_env
    ssh.free_space(700)
    queue = build("ssh-1")
    first = add(input_bytes=400, parts=2)  # reserves 600 of 700 bytes
    other = add(input_bytes=400)
    assert queue.tick() == [first]
    wait_started(runner, 1)
    runner.release(first)
    queue.wait_idle()
    [part] = [child.id for child in passes.children(first)]
    assert queue.tick() == [part]  # the part starts on the copies the reservation still holds
    wait_started(runner, 2)
    assert queue.tick() == []  # the other card has no room while the split holds its reservation
    runner.release(part)
    queue.wait_idle()
    assert queue.tick() == [other]  # released once the last part has ended


def test_a_part_does_not_start_while_another_card_of_its_split_is_running(queue_env):
    build, add, runner, passes, ssh = queue_env
    ssh.free_space(10**9)
    queue = build("ssh-1")
    first = add(input_bytes=10, parts=3)
    assert queue.tick() == [first]
    wait_started(runner, 1)
    runner.release(first)
    queue.wait_idle()
    second, third = [child.id for child in passes.children(first)]
    assert queue.tick() == [second]
    wait_started(runner, 2)
    assert queue.tick() == []  # the third part waits for the second to end
    assert third not in runner.started
    runner.release(second)
    queue.wait_idle()


@pytest.mark.parametrize("ending", ["failed", "stopped"])
def test_a_part_that_fails_or_stops_abandons_the_split_and_releases_its_reservation(queue_env, ending):
    build, add, runner, passes, ssh = queue_env
    ssh.free_space(700)
    queue = build("ssh-1")
    first = add(input_bytes=400, parts=3)  # reserves 600 of 700 bytes
    other = add(input_bytes=400)
    assert queue.tick() == [first]
    wait_started(runner, 1)
    runner.release(first)
    queue.wait_idle()
    second, third = [child.id for child in passes.children(first)]
    assert queue.tick() == [second]
    wait_started(runner, 2)
    runner.ends[second] = ending
    runner.release(second)
    queue.wait_idle()
    assert queue.tick() == [other]  # the reservation is released, so the other card starts
    assert passes.get(third).status == "failed" and ABANDONED in passes.get(third).error  # the part that never ran is failed too
    assert third not in runner.started


def test_a_restart_clears_the_copies_of_a_split_whose_part_was_running(queue_env, tmp_path):
    build, add, runner, passes, ssh = queue_env
    ssh.free_space(10**9)
    scratch = tmp_path / "scratch"
    queue = build("ssh-1", scratch_root=str(scratch))
    first = add(input_bytes=10, parts=2)
    card = passes.get(first)
    part = passes.create(card.batch_id, NOW, folder=card.folder).id
    passes.update(part, split_of=first, part_number=2, part_count=2, status="running")
    split = scratch / str(card.batch_id) / str(first)
    claim_root(str(split.parent))
    (split / "input").mkdir(parents=True)
    (split / "input" / "clip.mp4").write_bytes(b"x")
    queue.recover()
    assert not split.exists()  # the copies the running part used are removed with it


@requires_ffmpeg
def test_parts_render_where_their_first_card_left_the_clips_after_the_work_folder_changes(env, tmp_path):
    three_clips(env)
    env.worker.work_folder = str(tmp_path / "old")
    first = env.run(env.queue(settings=SPLIT))
    env.worker.work_folder = str(tmp_path / "new")
    second, third = [env.run(part) for part in env.passes.children(first.id)]

    assert [card.status for card in (second, third)] == ["review", "review"]
    assert [card.work_folder for card in (second, third)] == [str(tmp_path / "old")] * 2
    assert not (tmp_path / "old" / str(first.batch_id) / str(first.id)).exists()  # gone with the last part
    assert not (tmp_path / "new").exists()


def test_a_restart_clears_copies_from_the_folder_the_card_started_in(queue_env, tmp_path):
    build, add, runner, passes, ssh = queue_env
    queue = build("ssh-1", scratch_root=str(tmp_path / "new"))
    card = passes.get(add())
    passes.update(card.id, status="running", work_folder=str(tmp_path / "old"))
    copies = tmp_path / "old" / str(card.batch_id) / str(card.id)
    claim_root(str(copies.parent))
    (copies / "input").mkdir(parents=True)
    queue.recover()
    assert not copies.exists()


@requires_ffmpeg
def test_running_the_first_card_again_in_a_new_work_folder_removes_the_copies_in_the_old_one(env, tmp_path):
    three_clips(env)
    env.worker.work_folder = str(tmp_path / "old")
    first = env.run(env.queue(settings=SPLIT))
    second, third = env.passes.children(first.id)
    env.worker.work_folder = str(tmp_path / "new")
    env.passes.update(first.id, status="queued")
    again = env.run(first)

    assert again.status == "review" and again.error is None
    old = tmp_path / "old" / str(first.batch_id)
    assert [card.id for card in (first, second, third) if (old / str(card.id)).exists()] == []  # no copies are left behind
    assert [env.run(part).status for part in env.passes.children(first.id)] == ["review", "review"]


@requires_ffmpeg
def test_parts_split_before_work_folders_existed_render_from_the_default_folder(env, tmp_path):
    three_clips(env)
    first = env.run(env.queue(settings=SPLIT))
    for card in (first, *env.passes.children(first.id)):
        env.passes.update(card.id, work_folder="")  # as the upgrade leaves a split made before it
    env.worker.work_folder = str(tmp_path / "new")

    assert [env.run(part).status for part in env.passes.children(first.id)] == ["review", "review"]
    assert not split_folder(env, first).exists()
