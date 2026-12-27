import os
import subprocess
import sys
import time

import run_jobs
from core import procs


def _ended_pid() -> int:
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    return p.pid  # Popen keeps its handle open, so Windows still knows the pid


def test_alive():
    p = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
    try:
        assert procs.alive(p.pid) and procs.alive(p.pid, by=time.time())
        assert p.poll() is None  # checking must not end it
        if os.name == "nt":  # started long after `by`: a reused pid
            assert not procs.alive(p.pid, by=time.time() - 3600)
    finally:
        p.kill()
        p.wait()
    assert not procs.alive(_ended_pid())
    assert not procs.alive(0)


def test_lock_held_while_its_process_runs(tmp_path):
    lock = tmp_path / "jobs.lock"
    assert run_jobs.acquire_lock(lock)
    assert f"pid {os.getpid()} " in lock.read_text(encoding="utf-8")
    assert not run_jobs.acquire_lock(lock)


def test_lock_of_a_dead_process_is_taken_over(tmp_path):
    lock = tmp_path / "jobs.lock"
    lock.write_text(f"pid {_ended_pid()} started 2026-12-25 16:38:38\n", encoding="utf-8")
    assert run_jobs.acquire_lock(lock)
    assert f"pid {os.getpid()} " in lock.read_text(encoding="utf-8")


def test_unreadable_lock_waits_for_the_stale_limit(tmp_path):
    lock = tmp_path / "jobs.lock"
    lock.write_text("", encoding="utf-8")  # another run is between creating and writing it
    assert not run_jobs.acquire_lock(lock)
    old = time.time() - (run_jobs.LOCK_STALE_HOURS + 1) * 3600
    os.utime(lock, (old, old))
    assert run_jobs.acquire_lock(lock)
