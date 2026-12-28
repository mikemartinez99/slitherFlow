import os
import re
import shlex
import shutil
import subprocess
import time
from pathlib import PurePosixPath, PureWindowsPath

import pytest

from slitherflow.live import follow
from slitherflow.live.follow import LocalLog, RemoteLog, job_file, open_log

FAKESSH = os.path.join(os.path.dirname(__file__), "data", "fakessh")


@pytest.fixture
def fake_ssh(monkeypatch, tmp_path):
    if os.name == "nt":
        pytest.skip("the fake ssh is a bash script")
    calls = tmp_path / "fakessh.log"
    calls.write_text("")
    monkeypatch.setattr(follow, "SSH", [FAKESSH])
    monkeypatch.setenv("FAKESSH_LOG", str(calls))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    return calls


@pytest.fixture
def remote_project(tmp_path):
    logs = tmp_path / "proj dir" / ".snakemake" / "log"
    logs.mkdir(parents=True)
    old, new = logs / "old.snakemake.log", logs / "new.snakemake.log"
    old.write_text("old\n")
    new.write_text("new\n")
    os.utime(old, (1, 1))
    return tmp_path / "proj dir", new


@pytest.fixture(autouse=True)
def no_stray_processes(tmp_path):
    """Fails a test that leaves a process (a tail, an ssh) running whose command line mentions its tmp_path."""
    yield
    if os.name == "nt":                  # no pgrep
        return
    for _ in range(40):
        found = subprocess.run(["pgrep", "-fl", str(tmp_path)], stdout=subprocess.PIPE).stdout
        if not found:
            return
        time.sleep(0.05)
    pytest.fail(f"left running: {found.decode()}")


@pytest.fixture
def opened(no_stray_processes):          # set up after the guard, so it is torn down (closed) before it checks
    logs = []
    yield logs.append
    for log in logs:
        log.close()


def read_until(log, want, seconds=10):
    got, end = b"", time.time() + seconds
    while len(got) < len(want) and time.time() < end:
        got += log.read()
        time.sleep(0.02)
    return got


def test_local_log_reads_only_new_bytes(tmp_path):
    p = tmp_path / "a.snakemake.log"
    log = LocalLog(p)
    assert log.read() == b""                      # not created yet
    p.write_bytes(b"one\n")
    assert log.read() == b"one\n"
    with open(p, "ab") as f:
        f.write(b"two\n")
    assert log.read() == b"two\n"
    assert log.status is None
    log.close()


def test_local_run(tmp_path):
    log = LocalLog(tmp_path / "x")
    assert log.run("printf '\\377ok'") == "�ok"
    with pytest.raises(Exception):
        log.run("exit 3")


def test_open_log_local(tmp_path):
    p = tmp_path / "a.snakemake.log"
    with pytest.raises(SystemExit, match="nope"):
        open_log(str(tmp_path / "nope"), ".")
    p.write_text("x")
    assert isinstance(open_log(str(p), "."), LocalLog)


def test_open_log_latest(tmp_path):
    with pytest.raises(SystemExit, match="no Snakemake log"):
        open_log("latest", str(tmp_path))
    logs = tmp_path / ".snakemake" / "log"
    logs.mkdir(parents=True)
    a, b = logs / "a.snakemake.log", logs / "b.snakemake.log"
    a.write_text("a")
    b.write_text("b")
    os.utime(a, (1, 1))
    assert open_log("latest", str(tmp_path)).path == b


def logs_in(folder, **texts):
    """Logs named for their place in time, 1.snakemake.log first, written in that order."""
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in texts.items():
        p = folder / f"{name[1:]}.snakemake.log"
        p.write_bytes(text.encode())                        # as is: Windows would write \r\n
        os.utime(p, (int(name[1:]),) * 2)
    return folder


DRAWN = "Building DAG of jobs...\n"         # all that drawing a map (snakemake --rulegraph) logs
RUN = DRAWN + "Job stats:\njob  count\n"


def test_latest_skips_the_log_that_drawing_a_map_leaves(tmp_path):
    logs = logs_in(tmp_path / ".snakemake" / "log", _1=RUN, _2=RUN, _3=DRAWN)
    log = open_log("latest", str(tmp_path))
    assert log.path == logs / "2.snakemake.log" and log.read() == RUN.encode()


def test_latest_moves_on_when_a_newer_run_lists_its_jobs(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(follow, "NEWER", 0)
    logs = logs_in(tmp_path / ".snakemake" / "log", _1=RUN, _2=RUN, _3=DRAWN)
    log = open_log("latest", str(tmp_path))
    assert log.read() == RUN.encode() and log.read() == b""
    logs_in(logs, _3=RUN + "3\n")
    assert log.read() == (RUN + "3\n").encode() and log.path == logs / "3.snakemake.log"
    assert "a newer run has started" in capsys.readouterr().out
    with open(logs / "2.snakemake.log", "a") as f:          # the older one goes on: no going back to it
        f.write("more\n")
    assert log.read() == b"" and log.path == logs / "3.snakemake.log"


def test_ssh_skips_the_log_that_drawing_a_map_leaves(fake_ssh, tmp_path, opened):
    logs = logs_in(tmp_path / "proj dir" / ".snakemake" / "log", _1=RUN, _2=RUN, _3=DRAWN)
    log = RemoteLog(f"ssh://h{tmp_path}/proj%20dir")
    opened(log)
    assert log.path == str(logs / "2.snakemake.log")


def test_ssh_url_with_a_project_finds_the_newest_log(fake_ssh, remote_project, opened):
    proj, newest = remote_project
    log = RemoteLog(f"ssh://cluster{proj}")
    opened(log)
    assert str(log) == "cluster:" + str(newest)
    first = [l for l in fake_ssh.read_text().splitlines() if not l.startswith("-G")][0]
    assert "ls -t" in first
    assert read_until(log, b"new\n") == b"new\n"


def test_ssh_user_and_explicit_log(fake_ssh, remote_project, opened):
    _, newest = remote_project
    log = RemoteLog(f"ssh://me@cluster:2222{newest}")
    opened(log)
    assert str(log) == f"me@cluster:{newest}"
    assert read_until(log, b"new\n") == b"new\n"
    assert "-p 2222" in fake_ssh.read_text()


def test_ssh_home_folder(fake_ssh, tmp_path, opened):
    logs = tmp_path / "home" / "proj dir" / ".snakemake" / "log"
    logs.mkdir(parents=True)
    (logs / "r.snakemake.log").write_text("hi\n")
    log = RemoteLog("ssh://h/~/proj%20dir")
    opened(log)
    probe = next(l for l in fake_ssh.read_text().splitlines() if "ls -t" in l)
    assert shlex.split(probe)[-3:-1] == ["sh", "-c"]               # under sh, whatever the login shell
    assert "ls -t ~/'proj dir'/.snakemake/log/*.snakemake.log" in shlex.split(probe)[-1]
    assert read_until(log, b"hi\n") == b"hi\n"


def test_remote_quoting():
    assert follow._remote("~/proj dir/x") == "~/'proj dir/x'"
    assert follow._remote("/a b/c") == "'/a b/c'"
    assert follow._remote("/plain") == "/plain"


def test_every_call_shares_one_connection(fake_ssh, remote_project, opened):
    proj, _ = remote_project
    log = RemoteLog(f"ssh://cluster{proj}")
    opened(log)
    read_until(log, b"new\n")
    assert log.run("echo hello") == "hello\n"
    log.close()
    lines = [l for l in fake_ssh.read_text().splitlines() if "ControlPath" in l]
    paths = {re.search(r"ControlPath=(\S+)", l).group(1) for l in lines}
    assert len(lines) >= 4 and len(paths) == 1
    for opt in ("ControlMaster=auto", "ControlPersist=600", "ServerAliveInterval=30"):
        assert all(opt in l for l in lines)
    assert any("-O exit" in l for l in lines)
    assert not os.path.exists(os.path.dirname(paths.pop()))


def test_no_shared_connection_where_ssh_cannot_share(fake_ssh, remote_project, monkeypatch, opened):
    monkeypatch.setattr(follow, "SHARE", False)          # as on Windows
    proj, new = remote_project
    log = RemoteLog(f"ssh://cluster{proj}")
    opened(log)
    assert read_until(log, b"new\n") == b"new\n"
    log.close()
    calls = fake_ssh.read_text()
    assert "Control" not in calls and "-O " not in calls and "-G" not in calls


def test_users_own_controlpath_wins(fake_ssh, tmp_path, monkeypatch, opened):
    fake = tmp_path / "ssh2"
    fake.write_text(f'#!/bin/bash\n[ "$1" = -G ] && {{ echo "controlmaster auto"; echo "controlpath /mine/%C"; '
                    f'exit 0; }}\nexec {FAKESSH} "$@"\n')
    fake.chmod(0o755)
    monkeypatch.setattr(follow, "SSH", [str(fake)])
    f = tmp_path / "a.log"
    f.write_text("x")
    log = RemoteLog(f"ssh://h{f}")
    opened(log)
    log.run("true")
    assert "ControlPath" not in fake_ssh.read_text()


@pytest.mark.parametrize("settings", ["controlmaster false\ncontrolpath /mine/%C",       # ssh -G's unset master
                                      "controlmaster no\ncontrolpath /mine/%C",
                                      "controlmaster auto\ncontrolpath none",
                                      "controlmaster auto"])
def test_users_controlpath_without_a_master_is_not_enough(fake_ssh, tmp_path, monkeypatch, opened, settings):
    fake = tmp_path / "ssh2"
    fake.write_text(f'#!/bin/bash\n[ "$1" = -G ] && {{ printf "%s\\n" {shlex.quote(settings)}; exit 0; }}\n'
                    f'exec {FAKESSH} "$@"\n')
    fake.chmod(0o755)
    monkeypatch.setattr(follow, "SSH", [str(fake)])
    f = tmp_path / "a.log"
    f.write_text("x")
    opened(RemoteLog(f"ssh://h{f}"))
    assert "ControlPath=" in fake_ssh.read_text()                 # ours, not theirs


def test_reconnects_and_resumes(fake_ssh, tmp_path, opened):
    f = tmp_path / "r.snakemake.log"
    f.write_text("abc\n")
    log = RemoteLog(f"ssh://h{f}", backoff=0.1)
    opened(log)
    assert read_until(log, b"abc\n") == b"abc\n"
    log._proc.kill()
    seen = set()
    with open(f, "a") as fh:
        fh.write("def\n")
    got, end = b"", time.time() + 10
    while got != b"def\n" and time.time() < end:
        got += log.read()
        seen.add(log.status)
        time.sleep(0.02)
    assert got == b"def\n"
    time.sleep(0.2)
    assert log.status is None
    assert any(s and "lost the connection to h" in s for s in seen)


def test_status_clears_on_a_quiet_log_after_reconnect(fake_ssh, tmp_path, opened):
    f = tmp_path / "r.snakemake.log"
    f.write_text("abc\n")
    log = RemoteLog(f"ssh://h{f}", backoff=0.1, settle=0.5)
    opened(log)
    assert read_until(log, b"abc\n") == b"abc\n"
    log._proc.kill()
    end = time.time() + 10
    while not log.status and time.time() < end:
        time.sleep(0.02)
    assert "reconnecting" in log.status
    while log.status and time.time() < end:
        time.sleep(0.02)
    assert log.status is None and log.read() == b""


def test_a_reconnect_waiting_at_a_login_keeps_its_warning(fake_ssh, tmp_path, monkeypatch, opened):
    fake = tmp_path / "ssh2"                     # the shared connection is not back: `-O check` fails
    fake.write_text(f'#!/bin/bash\n[[ " $* " == *" -O check "* ]] && exit 1\nexec {FAKESSH} "$@"\n')
    fake.chmod(0o755)
    monkeypatch.setattr(follow, "SSH", [str(fake)])
    f = tmp_path / "r.snakemake.log"
    f.write_text("abc\n")
    log = RemoteLog(f"ssh://h{f}", backoff=0.1, settle=0.1)
    opened(log)
    assert read_until(log, b"abc\n") == b"abc\n"
    log._proc.kill()
    end = time.time() + 10
    while not log.status and time.time() < end:
        time.sleep(0.02)
    assert "log in" in log.status and "terminal" in log.status
    time.sleep(0.6)
    assert log.status and "reconnecting" in log.status
    with open(f, "a") as fh:                     # bytes arriving show it is back
        fh.write("def\n")
    assert read_until(log, b"def\n") == b"def\n"
    assert log.status is None


@pytest.mark.skipif(not os.path.exists("/bin/csh"), reason="no csh here")
def test_remote_commands_work_under_a_csh_login_shell(fake_ssh, remote_project, tmp_path, monkeypatch, opened):
    fake = tmp_path / "ssh2"     # ssh hands the command to the login shell: here csh, but for the tail (a plain
    fake.write_text(open(FAKESSH).read().replace(     # command; csh would not exec it, leaving it behind in a test)
        'exec bash -c "$*"', 'case "$*" in "tail "*) exec bash -c "$*" ;; *) exec /bin/csh -f -c "$*" ;; esac'))
    fake.chmod(0o755)
    monkeypatch.setattr(follow, "SSH", [str(fake)])
    proj, newest = remote_project
    log = RemoteLog(f"ssh://cluster{proj}")
    opened(log)
    assert str(log) == "cluster:" + str(newest)
    assert read_until(log, b"new\n") == b"new\n"
    assert log.run("echo a; echo b") == "a\nb\n"


def test_control_path_is_short_enough_for_ssh(fake_ssh, tmp_path, opened):
    f = tmp_path / "r.log"
    f.write_text("a")
    log = RemoteLog(f"ssh://h{f}")
    opened(log)
    assert len(log._dir) + 1 + 40 + 17 < 104


def test_close_stops_everything(fake_ssh, tmp_path):
    f = tmp_path / "r.log"
    f.write_text("a")
    log = RemoteLog(f"ssh://h{f}")
    read_until(log, b"a")
    log.close()
    assert not log._thread.is_alive()
    assert log._proc.poll() is not None


@pytest.mark.parametrize("url", ["ssh://", "ssh://host", "ssh://host/", "ssh:///path", "ssh://[x/p",
                                 "ssh://host:port/p", "ssh://-oProxyCommand=x/p", "ssh://-oX@host/p"])
def test_bad_urls_exit_with_a_message(url):
    with pytest.raises(SystemExit, match="ssh://host/path"):
        open_log(url, ".")


@pytest.mark.parametrize("ssh", [["/no/such/ssh"], []])
def test_a_missing_ssh_exits_with_a_message(monkeypatch, tmp_path, ssh):
    monkeypatch.setattr(follow, "SSH", ssh)
    private = tmp_path / "private"
    monkeypatch.setattr(follow, "_private_dir", lambda: (private.mkdir(), str(private))[1])
    with pytest.raises(SystemExit, match="could not run ssh"):
        RemoteLog("ssh://cluster/runs/a.log")
    assert not private.exists()


def test_ssh_log_file_with_any_name_is_followed_directly(fake_ssh, tmp_path, opened):
    out = tmp_path / "logs" / "slurm-123.out"
    out.parent.mkdir()
    out.write_text("console\n")
    log = RemoteLog(f"ssh://cluster{out}")
    opened(log)
    assert str(log) == f"cluster:{out}"
    assert read_until(log, b"console\n") == b"console\n"


def test_ssh_missing_path_exits_with_a_message(fake_ssh, tmp_path):
    with pytest.raises(SystemExit, match="no such log or folder"):
        RemoteLog(f"ssh://cluster{tmp_path}/nope.out")


# ---- files the run's log names ------------------------------------------------------------------------------------
@pytest.mark.parametrize("log, name, want", [
    ("/p/run dir/.snakemake/log/x.snakemake.log", "logs/a b.log", "'/p/run dir/logs/a b.log'"),
    ("/p/run/slurm-1.out", "logs/a.log", "/p/run/logs/a.log"),                 # a console log: its own folder
    ("/p/run/.snakemake/log/x.snakemake.log", "/abs/a.log", "/abs/a.log"),
    ("~/proj/.snakemake/log/x.snakemake.log", "logs/it's.log", "~/'proj/logs/it'\"'\"'s.log'"),   # ~ still expands
    ("/p/.snakemake/log/x.log", "logs/$(touch x);.log", "'/p/logs/$(touch x);.log'"),
])
def test_a_file_named_in_the_log_is_found_from_the_runs_folder_and_quoted(log, name, want):
    assert follow._remote(str(job_file(log, name, PurePosixPath))) == want


@pytest.mark.parametrize("log, name, want", [
    (r"C:\proj\.snakemake\log\r.snakemake.log", "logs/a.log", r"C:\proj\logs\a.log"),
    (r"C:\my proj\console.out", r"logs\a b.log", r"C:\my proj\logs\a b.log"),
    (r"C:\proj\.snakemake\log\r.snakemake.log", r"D:\scratch\a.log", r"D:\scratch\a.log"),
    (r".snakemake\log\r.snakemake.log", "logs/a.log", r"logs\a.log"),
])
def test_a_file_named_in_a_log_on_windows_is_found_from_the_runs_folder(log, name, want):
    assert job_file(PureWindowsPath(log), name, PureWindowsPath) == PureWindowsPath(want)


def test_a_local_log_reads_the_files_it_names_without_a_shell(tmp_path, monkeypatch):
    monkeypatch.setattr(subprocess, "run", None)
    logs = tmp_path / ".snakemake" / "log"
    logs.mkdir(parents=True)
    log = LocalLog(logs / "r.snakemake.log")
    (tmp_path / "a.log").write_bytes(b"one\ntwo\r\nthree\rstill three\nfour")
    assert log.tail("a.log", 2, 100) == "three\rstill three\nfour"            # as tail -n: only \n ends a line
    assert log.tail("a.log", 9, 100) == "one\ntwo\r\nthree\rstill three\nfour"
    assert log.tail("a.log", 9, 6) == "e\nfour"
    (tmp_path / "a.log").write_bytes(b"one\ntwo\n")
    assert log.tail("a.log", 1, 100) == "two\n" and log.tail(str(tmp_path / "a.log"), 1, 100) == "two\n"
    assert log.tail("gone.log", 1, 100) is None and log.tail(".snakemake", 1, 100) is None
    (tmp_path / "b.tsv").write_bytes(b"s\tcpu_time\r\n1\t2\r\n3\t4\r\n")
    (tmp_path / "empty.tsv").write_bytes(b"")
    assert log.ends(["b.tsv", "gone.tsv", "empty.tsv"]) == [["s\tcpu_time", "3\t4"], [], []]


def test_a_remote_log_reads_many_files_in_one_command():
    log, seen = RemoteLog.__new__(RemoteLog), []             # no connection: only the command it would send
    log.path, log.run = "/p/.snakemake/log/x.log", lambda cmd: seen.append(cmd) or "#sf\nh\nlast\n#sf\n"
    paths = [f"benchmarks/it's {i}.tsv" for i in range(400)]
    got = log.ends(paths)
    assert got[:2] == [["h", "last"], []] and len(got) == 400
    assert len(seen) == 1 and seen[0].count(".tsv") == 400 and len(seen[0]) < 64 * 1024
    assert "'/p/benchmarks/it'\"'\"'s 0.tsv'" in seen[0]


def _remote_run(log, events):
    from slitherflow.live.run import LiveRun
    from slitherflow.live.runstate import RunState
    run = LiveRun(log, RunState({"r"}), "none", {"r"})
    run.state.apply(events, received=0)
    return run


def test_a_jobs_log_and_benchmark_are_read_over_ssh(fake_ssh, remote_project, opened):
    from datetime import datetime
    proj, _ = remote_project                             # "proj dir": a space to quote
    (proj / "logs").mkdir()
    (proj / "logs" / "it's a.log").write_text("boom <here>\n")
    (proj / "b").mkdir()
    (proj / "b" / "x 1.tsv").write_text("s\tmax_rss\tcpu_time\n4.5\t10\t2\n")
    log = RemoteLog(f"ssh://cluster{proj}")
    opened(log)
    run = _remote_run(log, [{"t": "time", "at": datetime(2026, 12, 4, 12)},
                            {"t": "files", "job": "1", "log": "logs/it's a.log", "benchmark": "b/x 1.tsv"},
                            {"t": "start", "job": "1", "rule": "r"}, {"t": "done", "job": "1", "rule": "r"},
                            {"t": "files", "job": "2", "log": "logs/gone.log", "benchmark": None},
                            {"t": "start", "job": "2", "rule": "r"}])
    assert run.joblog("1") == {"path": "logs/it's a.log", "text": "boom <here>\n", "note": None}
    assert "not there" in run.joblog("2")["note"]                     # the remote exit status comes back
    d = run.details("r", usage=True)
    assert next(j for j in d["jobs"] if j["id"] == "1")["max_rss"] == 10 << 20


def test_a_jobs_log_under_the_remote_home_keeps_its_tilde(fake_ssh, tmp_path, opened):
    logs = tmp_path / "home" / "proj dir" / ".snakemake" / "log"
    logs.mkdir(parents=True)
    (logs / "r.snakemake.log").write_text("hi\n")
    (tmp_path / "home" / "proj dir" / "a.log").write_text("from home\n")
    log = RemoteLog("ssh://h/~/proj%20dir/.snakemake/log/r.snakemake.log")
    opened(log)
    run = _remote_run(log, [{"t": "files", "job": "1", "log": "a.log", "benchmark": None},
                            {"t": "start", "job": "1", "rule": "r"}])
    assert run.joblog("1")["text"] == "from home\n"
    sent = [shlex.split(line)[-1] for line in fake_ssh.read_text().splitlines()]    # the commands, in any order: the
    assert any("tail -n 80 ~/'proj dir/a.log'" in cmd for cmd in sent)              # tail -F may be logged late


def test_commands_run_at_once_each_get_their_own_output(fake_ssh, remote_project, opened):
    # the squeue poll and a click's sacct or tail can overlap: neither may read the other's output
    import threading
    proj, _ = remote_project
    log = RemoteLog(f"ssh://cluster{proj}")
    opened(log)
    got = {}
    def one(word):
        got[word] = log.run(f"sleep 0.3; echo {word}")
    threads = [threading.Thread(target=one, args=(w,)) for w in ("alpha", "bravo", "charlie")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert got == {"alpha": "alpha\n", "bravo": "bravo\n", "charlie": "charlie\n"}
