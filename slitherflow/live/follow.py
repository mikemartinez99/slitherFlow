"""Where the log bytes come from: a file here, or a file on another computer followed over ssh.

Both kinds give read() (the bytes that arrived since the last call, never blocking), run(cmd) (a shell command, run
where the log is, for squeue), and tail() and ends(), which read the files the run's log names. A log here reads those
in Python, as Windows has no POSIX shell; one over ssh reads them with shell commands."""
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlparse

SSH = os.environ.get("SLITHERFLOW_SSH", "ssh").split()      # for testing without a cluster
SHARE = os.name != "nt"         # Windows' OpenSSH has no ControlMaster: there, each command logs in on its own
TIMEOUT = 30
JOBS = "Job stats:"             # only a run with jobs to do logs this: drawing a map or a dry run leaves a log without it
NEWER = 5                       # seconds between looks for a newer run


def _decode(out):
    return out.decode("utf-8", errors="replace")


def _remote(path):
    """A path for the remote shell: quoted, but with a leading ~/ left for it to expand."""
    return "~/" + shlex.quote(path[2:]) if path.startswith("~/") else shlex.quote(path)


def job_file(log, path, kind):
    """Where `path`, a file named in the run's log at `log` (a job's log or benchmark), is, as a `kind`: Path for a log
    here, PurePosixPath for one over ssh. A relative path is relative to the pipeline's working directory: the folder
    holding the log's `.snakemake` folder, or for another log (a controller job's console) the log's own folder."""
    if path.startswith("~/"):
        return kind(path)
    parts = kind(log).parts
    at = max((i for i, p in enumerate(parts) if p == ".snakemake"), default=len(parts) - 1)
    return kind(*parts[:at], path)                       # an absolute `path` drops what is before it


def _private_dir():
    """A private (0700) folder with a short path: ssh refuses a ControlPath of 104 bytes or more, and the
    default temp folder on a Mac is already about 70."""
    try:
        return tempfile.mkdtemp(prefix="sf-", dir="/tmp")
    except OSError:
        return tempfile.mkdtemp(prefix="sf-")


class LocalLog:
    """A log file on this computer."""
    status = None

    def __init__(self, path):
        self.path, self.offset = Path(path), 0

    def __str__(self):
        return str(self.path)

    def read(self):
        try:
            with open(self.path, "rb") as f:
                f.seek(self.offset)
                data = f.read()
        except FileNotFoundError:                        # the run may not have created it yet
            return b""
        self.offset += len(data)
        return data

    def run(self, cmd):
        out = subprocess.run(cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             stdin=subprocess.DEVNULL, timeout=TIMEOUT, check=True)
        return _decode(out.stdout)

    def _file(self, path):
        found = job_file(self.path, path, Path)
        return found.expanduser() if path.startswith("~/") else found

    def tail(self, path, lines, size):
        """The last `lines` lines of a file the run's log names, `size` bytes at most; None if it can't be read."""
        try:
            with open(self._file(path), "rb") as f:
                f.seek(max(0, f.seek(0, os.SEEK_END) - size))
                data = f.read(size)
        except (OSError, ValueError):                    # ValueError: a path no file can have
            return None
        return _decode(b"\n".join(data.split(b"\n")[-lines - data.endswith(b"\n"):]))    # its last \n ends a line

    def ends(self, paths):
        """[[first line, last line]] of files the run's log names; [] for one that is empty or can't be read."""
        out = []
        for path in paths:
            try:
                lines = _decode(self._file(path).read_bytes()).splitlines()
            except (OSError, ValueError):
                lines = []
            out.append(lines[:1] + lines[-1:])
        return out

    def close(self):
        pass


class LatestLog(LocalLog):
    """The newest run in a folder of Snakemake logs. When a newer run lists its jobs, it moves on to that one: `path`
    changes, and read() starts again from the top."""

    def __init__(self, folder):
        self.folder, self.runs, self.looked = Path(folder), set(), time.monotonic()
        logs = self._newest_first()
        if not logs:
            sys.exit(f"no Snakemake log in {folder}; start the run first, or give --log")
        super().__init__(next(filter(self._is_run, logs), logs[0]))

    def _newest_first(self):
        found = []
        for p in self.folder.glob("*.snakemake.log"):
            try:
                found.append((p.stat().st_mtime, p))
            except OSError:                              # deleted since it was listed
                pass
        return [p for _, p in sorted(found, reverse=True)]

    def _is_run(self, path):
        if path not in self.runs:
            try:
                with open(path, encoding="utf-8", errors="replace") as f:
                    if any(line.startswith(JOBS) for line in f):
                        self.runs.add(path)
            except OSError:
                pass
        return path in self.runs

    def read(self):
        if time.monotonic() - self.looked >= NEWER:
            self.looked = time.monotonic()
            # a log is named for when its run began, so two runs at once can't pull this back and forth
            newer = [p for p in self.folder.glob("*.snakemake.log") if p.name > self.path.name]
            run = next(filter(self._is_run, sorted(newer, reverse=True)), None)
            if run:
                self.path, self.offset = run, 0
                print(f"a newer run has started: following {self}", flush=True)
        return super().read()


class RemoteLog:
    """A log on another computer: `ssh://[user@]host[:port]/path`, where the path is a log file (any name) or a
    project folder (its newest run), and `/~/x` is `x` under the remote home. Uses your own ssh (config, keys, agent),
    through one shared connection, so a password or two-factor prompt comes once, in this terminal."""

    def __init__(self, url, backoff=2.0, settle=2.0):
        try:
            u = urlparse(url)
            scheme, user, host, path, port = u.scheme, u.username, u.hostname, unquote(u.path), u.port
        except ValueError:                               # e.g. ssh://[x/p, or a port that is not a number
            scheme = user = host = path = port = None
        self.host = (f"{user}@" if user else "") + (host or "")
        if scheme != "ssh" or not host or not path or path == "/" or self.host.startswith("-"):
            sys.exit(f"give the log as ssh://host/path, not {url}")     # a leading - would be an ssh option
        self.port = ["-p", str(port)] if port else []
        path = path[1:] if path.startswith("/~") else path
        self.status = None
        self._backoff, self._settle, self._stop = backoff, settle, threading.Event()
        self._plock = threading.Lock()                   # close() and starting a tail must not interleave
        self._chunks, self._lock = [], threading.Lock()
        self._received, self._proc, self._thread = 0, None, None
        self._dir, self._first, self._control = _private_dir(), True, []
        try:
            if SHARE and not self._users_own_controlpath():
                self._control = ["-o", "ControlMaster=auto", "-o", f"ControlPath={self._dir}/%C",
                                 "-o", "ControlPersist=600", "-o", "ServerAliveInterval=30"]
            project = path.rstrip("/") or "/"
            q = _remote(project)                         # also the login: one call decides file or folder
            logs = f"ls -t {q}/.snakemake/log/*.snakemake.log 2>/dev/null"
            out = self.run(f"if test -d {q}; then echo D; {logs} | while IFS= read -r f; do"
                           f" if grep -q '^{JOBS}' \"$f\"; then echo \"$f\"; break; fi; done; {logs} | head -1;"
                           f" elif test -e {q}; then echo F; fi").splitlines()
            if not out:
                sys.exit(f"no such log or folder on {self.host}: {path}")
            if out[0] == "D":                            # a pipeline folder: its newest run, else its newest log
                path = "".join(out[1:2]).strip()
                if not path:
                    sys.exit(f"no Snakemake logs in {project} on {self.host}")
        except subprocess.SubprocessError as e:
            self.close()
            sys.exit(f"ssh to {self.host} failed: {e}")
        except OSError as e:                             # no ssh, or a bad SLITHERFLOW_SSH
            self.close()
            sys.exit(f"could not run ssh ({' '.join(SSH) or 'nothing given'}): {e.strerror or e}")
        except BaseException:
            self.close()
            raise
        self.path = path
        self._thread = threading.Thread(target=self._follow, daemon=True)
        self._thread.start()

    def __str__(self):
        return f"{self.host}:{self.path}"

    def _users_own_controlpath(self):
        """Whether the user's ssh config shares connections to this host itself: a ControlPath other than none
        and a ControlMaster other than no (`ssh -G` prints an unset one as false)."""
        try:
            out = subprocess.run([*SSH, "-G", *self.port, self.host], stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, timeout=TIMEOUT)
        except (OSError, subprocess.SubprocessError):
            return False
        opts = {}
        for line in _decode(out.stdout).splitlines():
            key, _, value = line.partition(" ")
            opts[key.lower()] = value.strip().lower()
        return (opts.get("controlpath", "none") != "none"
                and opts.get("controlmaster", "no") not in ("no", "false"))

    def _ssh(self, command):
        if not SSH:
            raise FileNotFoundError(2, "no ssh command given")
        return [*SSH, *self._control, *self.port, self.host, command]

    def run(self, cmd):
        """Run `cmd` on the remote host, under sh whatever the login shell (tcsh, fish), and return its output.
        The very first call may prompt for a password on the terminal, so it gets the terminal and no timeout;
        stdout goes to a file, because the shared connection's background process would keep a pipe open."""
        first, self._first = self._first, False
        command = self._ssh("sh -c " + shlex.quote(cmd))
        # a file of its own: the queue's squeue and a click's sacct or tail can run at the same time
        with tempfile.TemporaryFile(dir=self._dir) as out:
            if first:
                subprocess.run(command, stdout=out, check=True)
            else:
                subprocess.run(command, stdout=out, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                               timeout=TIMEOUT, check=True)
            out.seek(0)
            return _decode(out.read())

    def _file(self, path):
        return _remote(str(job_file(self.path, path, PurePosixPath)))

    def tail(self, path, lines, size):
        """As LocalLog.tail, in one command."""
        q = self._file(path)
        try:
            return self.run(f"test -r {q} || exit 3; tail -n {lines} {q} | tail -c {size}")
        except subprocess.CalledProcessError as e:
            if e.returncode == 3:
                return None
            raise

    def ends(self, paths):
        """As LocalLog.ends, in one command."""
        text = self.run('for f in %s; do echo "#sf"; head -n 1 "$f" 2>/dev/null; tail -n 1 "$f" 2>/dev/null; done; true'
                        % " ".join(map(self._file, paths)))
        blocks = [b.splitlines() for b in text.split("#sf\n")[1:]]
        return blocks + [[]] * (len(paths) - len(blocks))

    def _follow(self):
        delay = self._backoff
        while not self._stop.is_set():
            with self._plock:
                if self._stop.is_set():
                    return
                try:
                    self._proc = subprocess.Popen(
                        self._ssh(f"tail -c +{self._received + 1} -F {_remote(self.path)}"),
                        stdout=subprocess.PIPE, stdin=subprocess.DEVNULL)
                except OSError:
                    self._proc = None
            ended = threading.Event()
            if self._proc:
                threading.Thread(target=self._watch, args=(self._proc, ended), daemon=True).start()
            while self._proc and (data := self._proc.stdout.read1(65536)):
                with self._lock:
                    self._chunks.append(data)
                    self._received += len(data)
                    self.status = None
                delay = self._backoff
            if self._proc:
                self._proc.wait()
            with self._lock:
                ended.set()
                if self._stop.is_set():
                    return
                self.status = (f"lost the connection to {self.host}; reconnecting (if ssh asks you to log in "
                               "again, it asks in the terminal where slitherflow runs)")
            self._stop.wait(delay)
            delay = min(delay * 2, 60)

    def _watch(self, proc, ended):
        """Clear the reconnecting warning on a quiet log too, once the connection is really back: not just the
        tail still running (it may sit at a password prompt) but our shared connection answering `-O check`.
        With the user's own ControlPath only new bytes clear it (in _follow)."""
        while not ended.wait(self._settle):
            if self.status is None or proc.poll() is not None or not self._control:
                return
            try:
                ok = subprocess.run([*SSH, *self._control, *self.port, "-O", "check", self.host],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    stdin=subprocess.DEVNULL, timeout=TIMEOUT).returncode == 0
            except (OSError, subprocess.SubprocessError):
                ok = False
            if ok:
                with self._lock:
                    if proc.poll() is None and not ended.is_set():
                        self.status = None
                return

    def read(self):
        with self._lock:
            data, self._chunks = b"".join(self._chunks), []
        return data

    def close(self):
        with self._plock:
            self._stop.set()
            proc = self._proc
        if proc and proc.poll() is None:
            proc.terminate()
        if self._thread:
            self._thread.join(timeout=5)
        if proc:
            if proc.stdout:
                proc.stdout.close()
        if self._control:
            try:
                subprocess.run([*SSH, *self._control, *self.port, "-O", "exit", self.host],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               stdin=subprocess.DEVNULL, timeout=TIMEOUT)
            except (OSError, subprocess.SubprocessError):
                pass
        shutil.rmtree(self._dir, ignore_errors=True)


def open_log(log, project):
    """The source for --log: a file, `latest` (the project's newest run), or ssh://..."""
    if log.startswith("ssh:"):
        return RemoteLog(log)
    if log == "latest":
        return LatestLog(Path(project) / ".snakemake" / "log")
    if not Path(log).is_file():
        sys.exit(f"no such log file: {log}")
    return LocalLog(log)
