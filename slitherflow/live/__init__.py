"""`slitherflow live`: follow a running Snakemake pipeline on its map, in the browser.

Nothing outside this folder imports it, except the `live` command in cli.py; it uses only `draw`, `load_spec`, the
interactive page and the themes from the rest of slitherflow. So changes here can't break drawing a map, and the
whole folder could be removed.

    follow.py       reads the run's log as it grows, here or over ssh
    runlog.py       log text -> events (a job started, finished, failed ...)
    messages.py     names the rule of a job the log gives only a `message:` for
    schedulers.py   asks SLURM which jobs are queued and what they used
    runstate.py     events + queue -> how the run is going, as a snapshot
    run.py          LiveRun: ties the four above together, safely across threads
    replay.py       plays a finished log back instead
    geometry.py     where the stations and lines are on the drawn map
    page.py, web/   the page
    server.py       serves the page and the snapshots, on this computer only
"""
from .server import serve_live      # noqa: F401
