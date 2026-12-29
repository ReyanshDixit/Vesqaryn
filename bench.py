"""Local-only benchmark. Report nearest-rank percentiles, including process startup."""
import json
import math
import os
import resource
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from journal import Journal
from planner import DEFAULT

with tempfile.TemporaryDirectory() as root:
    j = Journal(Path(root),DEFAULT)
    for name in ("cold_cli_doctor","warm_create_and_run_system_info"):
        times = []
        cpu = time.process_time()
        for _ in range(25):
            start = time.perf_counter()
            if name=="cold_cli_doctor":
                subprocess.run([sys.executable,"v.py","doctor"],check=True,
                               env=dict(os.environ,VESQ_HOME=root),stdout=subprocess.DEVNULL)
            else:
                t = j.create([dict(id="x",kind="system",args=dict(op="info"),after=[])])
                if j.run(t["id"])["state"]!="completed":
                    raise RuntimeError
            times.append((time.perf_counter()-start)*1000)
        times.sort()
        print(json.dumps(dict(case=name,n=len(times),p50_ms=round(times[12],2),
            p95_ms=round(times[math.ceil(.95*len(times))-1],2),
            parent_cpu_s=round(time.process_time()-cpu,3),
            parent_maxrss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)))
