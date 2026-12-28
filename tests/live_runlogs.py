"""Sample Snakemake logs shared by the log reader and run state tests. Hand-written in the wording of Snakemake 9
(and the SLURM executor plugin); every path, job ID, run ID and rule name in them is invented."""

# A run on one machine: rule blocks, Finished lines, step counts.
LOCAL_RUN = """\
Building DAG of jobs...
Using shell: /bin/bash
Provided cores: 1 (use --cores to define parallelism)
Rules claiming more threads will be scaled down.
Job stats:
job             count
------------  -------
download            1
make_samples        2
total               3

Select jobs to execute...
Execute 1 jobs...
[Tue Sep  9 14:49:59 2025]
localrule download:
    output: resources/panel.txt
    jobid: 2
    reason: Missing output files: resources/panel.txt
    resources: tmpdir=/tmp

[Tue Sep  9 14:50:02 2025]
Finished jobid: 2 (Rule: download)
1 of 3 steps (33%) done
Select jobs to execute...
Execute 1 jobs...
[Tue Sep  9 14:50:02 2025]
localrule make_samples:
    input: resources/panel.txt
    output: results/a.samples
    jobid: 1
    reason: Missing output files: results/a.samples
    wildcards: group=a
    resources: tmpdir=/tmp

[Tue Sep  9 14:50:03 2025]
Finished jobid: 1 (Rule: make_samples)
2 of 3 steps (67%) done
Select jobs to execute...
Execute 1 jobs...
[Tue Sep  9 14:50:03 2025]
localrule make_samples:
    input: resources/panel.txt
    output: results/b.samples
    jobid: 0
    reason: Missing output files: results/b.samples
    wildcards: group=b
    resources: tmpdir=/tmp

[Tue Sep  9 14:50:04 2025]
Finished jobid: 0 (Rule: make_samples)
3 of 3 steps (100%) done
Complete log(s): .snakemake/log/2025-09-09T144959.000000.snakemake.log
"""

# A SLURM run with job groups, as the controller logs it: each message is one logging call (no trailing newline).
# No `rule X:` blocks, since the jobs run inside the group jobs on the cluster.
SLURM_MESSAGES = [
    "Building DAG of jobs...",
    "Using shell: /bin/bash\nProvided cores: 8\nRules claiming more threads will be scaled down.",
    "Job stats:\njob                  count\n-----------------  -------\n"
    "merge                    1\nstar_align               2\nprepare                  1\ntotal                    4\n",
    "SLURM run ID: 1b2c3d4e-5f60-4a71-8b92-c3d4e5f60718",
    "Select jobs to execute...",
    "Job 7a8b9c0d-1e2f-4a3b-9c4d-5e6f7a8b9c0d has been submitted with SLURM jobid 4100001 "
    "(log: logs/slurm/4100001.log).",
    "[Fri Dec  4 12:01:22 2026]\nFinished jobid: 3 (Rule: prepare)\n1 of 4 steps (25%) done",
    "[Fri Dec  4 12:03:40 2026]\nFinished jobid: 2 (Rule: star_align)\n2 of 4 steps (50%) done",
    "[Fri Dec  4 12:03:41 2026]\nFinished jobid: 1 (Rule: star_align)\n3 of 4 steps (75%) done",
    "[Fri Dec  4 12:05:00 2026]\nFinished jobid: 0 (Rule: merge)\n4 of 4 steps (100%) done",
    "Complete log(s): .snakemake/log/2026-12-04T120000.000000.snakemake.log",
]
SLURM_RUN = "".join(m + "\n" for m in SLURM_MESSAGES)


def console(messages, copy_first=False):
    """The controller's console: each message once plain and once as `INFO:snakemake.logging:<message>`. The plain
    handler is on the snakemake logger itself and the prefixed one is the root logger's, which a record reaches
    after the logger's own handlers, so the plain copy comes first (copy_first=True is the other way round)."""
    out = []
    for m in messages:
        plain, prefixed = m + "\n", "INFO:snakemake.logging:" + m + "\n"
        out += [prefixed, plain] if copy_first else [plain, prefixed]
    return "".join(out)


CONSOLE_RUN = console(SLURM_MESSAGES)

RETRY_RUN = """\
Job stats:
job      count
-----  -------
align        1
total        1

[Fri Dec  4 12:01:22 2026]
rule align:
    input: data/a.fastq
    output: results/a.bam
    jobid: 5
    reason: Missing output files: results/a.bam
    resources: tmpdir=/tmp

[Fri Dec  4 12:02:00 2026]
Error in rule align:
    message: SLURM-job '4100001' failed, SLURM status is: 'FAILED'
    jobid: 5
    input: data/a.fastq
    output: results/a.bam
    log: logs/align.log (check log file(s) for error details)
    external_jobid: 4100001

Trying to restart job 5.
Select jobs to execute...
[Fri Dec  4 12:05:00 2026]
Finished jobid: 5 (Rule: align)
1 of 1 steps (100%) done
Complete log(s): .snakemake/log/x.snakemake.log
"""

FAILED_RUN = """\
[Fri Dec  4 12:01:22 2026]
rule align:
    jobid: 5
    resources: tmpdir=/tmp

[Fri Dec  4 12:02:00 2026]
Error in rule align:
    message: SLURM-job '4100001' failed, SLURM status is: 'FAILED'
    jobid: 5
    shell:
        bwa mem ref.fa a.fastq > a.bam
        (command exited with non-zero exit code)

Shutting down, this might take some time.
Exiting because a job execution failed. Look above for error messages
Complete log(s): .snakemake/log/x.snakemake.log
"""

# Ctrl-C (or a kill) while a job runs: Snakemake cancels the jobs, then still prints "Complete log(s)".
STOPPED_RUN = """\
[Fri Dec  4 12:01:22 2026]
rule align:
    input: data/a.fastq
    output: results/a.bam
    jobid: 5
    resources: tmpdir=/tmp

Terminating processes on user request, this might take some time.
Complete log(s): .snakemake/log/x.snakemake.log
"""

GROUP_ERROR_RUN = """\
[Fri Dec  4 12:02:00 2026]
Error in group 7a8b9c0d-1e2f-4a3b-9c4d-5e6f7a8b9c0d:
    message: SLURM-job '4100001' failed, SLURM status is: 'FAILED'
    jobs:
        rule star_align:
            jobid: 2
            output: results/a.bam
        rule merge:
            jobid: 0

Shutting down, this might take some time.
Exiting because a job execution failed. Look above for error messages
"""


# A real controller console has messages without a twin: lines before the logging starts, a banner that replaced the
# plain "Workflow has started!", Python warnings, a plain line with no copy. Made-up content; it holds the same run
# as SLURM_RUN, so it must give the same events.
ORPHAN_CONSOLE = (
    "Using profile profiles/cluster for setting default command line arguments.\n"
    "\n"
    "SNAKEMAKE\n=========\n  Date: 2026-12-04 12:00:00\n  Workflow ID: 00000000-0000-0000-0000-000000000000\n"
    "  Host: node-1\n  Snakemake version: 9.27.1\n\n"
    "INFO:snakemake.logging:Workflow has started!\n"
    + console(SLURM_MESSAGES[:1])
    + "rules.py:10: RuntimeWarning: coroutine was never awaited\n  return Resource(x)\n"
      "RuntimeWarning: Enable tracemalloc to get the object allocation traceback\n"
    + console(SLURM_MESSAGES[1:2])
    + "WARNING:snakemake.logging:Running in a SLURM job context, which is not recommended.\n"
    + console(SLURM_MESSAGES[2:6])
    + "A plain line that is not copied\n"
    + "INFO:snakemake.logging:A prefixed line that is not copied\n"
    + console(SLURM_MESSAGES[6:])
)
