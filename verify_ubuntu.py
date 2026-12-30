"""Optional maintainer check. Run from the repository root with local Docker."""

import json
import os
import subprocess as sp
import sys
import tempfile

IMAGE = "citymesh-noble:local"
BUILD = """FROM ubuntu:24.04
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends python3 python-is-python3 && python -c "import sqlite3,sys; assert sys.version_info[:2]==(3,12)"
USER ubuntu
WORKDIR /home/ubuntu
"""

# Extract committed files into a case-sensitive Linux filesystem, no host mounts.
RUN = """
set -eu
mkdir project
cd project
tar -xf -
. /etc/os-release
echo "$PRETTY_NAME $(uname -m) uid=$(id -u)"
test "$VERSION_ID" = 24.04
test "$(uname -m)" = x86_64
test "$(id -u)" != 0
python -V
cat /sys/fs/cgroup/cpu.max /sys/fs/cgroup/memory.max
export PORT=18274 CITYMESH_DATA_DIR=/home/ubuntu/state
mkdir "$CITYMESH_DATA_DIR"
python -c '
import json, subprocess, sys
assert sys.version_info[:2] == (3, 12)
manifest = json.load(open("citymesh.json"))
for step in ("setup", "test"):
    subprocess.run(manifest[step], check=True, timeout=900 if step=="setup" else 600)
'
python acceptance/check.py --manage --setup
python benchmark.py
du -sh .
echo "Container peak bytes"
cat /sys/fs/cgroup/memory.peak
"""


def main():
    host = (
        os.getenv("DOCKER_HOST")
        or json.loads(sp.check_output(["docker", "context", "inspect"]))[0][
            "Endpoints"
        ]["docker"]["Host"]
    )
    if not host.startswith(("unix://", "npipe://")):
        sys.exit("Select a local Docker engine first.")
    docker = ["docker", "--host", host]
    if "--build" in sys.argv:
        sp.run([*docker, "build", "-t", IMAGE, "-"], input=BUILD.encode(), check=True)
    commit = sp.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    print("Testing committed files at", commit, flush=True)
    with tempfile.TemporaryFile() as archive:
        sp.run(["git", "archive", "--format=tar", commit], stdout=archive, check=True)
        archive.seek(0)
        sp.run(
            [
                *docker,
                "run",
                "--rm",
                "-i",
                "--pull=never",
                "--network=none",
                "--cpus=2",
                "--cpuset-cpus=0,1",
                "--memory=4g",
                "--memory-swap=4g",
                "--cap-drop=ALL",
                "--security-opt=no-new-privileges",
                IMAGE,
                "timeout",
                "2400",
                "sh",
                "-c",
                RUN,
            ],
            stdin=archive,
            check=True,
        )


if __name__ == "__main__":
    main()
