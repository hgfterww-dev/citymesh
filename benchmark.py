"""End-to-end scale measurement against an isolated loopback server."""

import json
import tempfile
import threading
import time
from statistics import median
import sys
from pathlib import Path
from urllib.request import Request, urlopen

from server import BASE, Handler, Server, initialize


def peak_mib():
    """High-water resident memory of this process including SQLite and HTTP client."""
    if sys.platform == "win32":
        import ctypes as c
        from ctypes import wintypes

        class Counters(c.Structure):
            _fields_ = [
                ("size", wintypes.DWORD),
                ("faults", wintypes.DWORD),
                ("peak", c.c_size_t),
                ("rest", c.c_size_t * 7),
            ]

        counters = Counters()
        counters.size = c.sizeof(counters)
        kernel = c.windll.kernel32
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        if not c.windll.psapi.GetProcessMemoryInfo(
            wintypes.HANDLE(kernel.GetCurrentProcess()),
            c.byref(counters),
            counters.size,
        ):
            raise c.WinError()
        return counters.peak / 2**20
    import resource

    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (
        2**20 if sys.platform == "darwin" else 1024
    )


def measure(url, config):
    def post(path, data):
        request = Request(
            url + path, json.dumps(data).encode(), {"Content-Type": "application/json"}
        )
        with urlopen(request, timeout=120) as response:
            return json.load(response)

    s = post("", config)
    start = time.perf_counter()
    slowest = 0
    for day in range(0, 1000, 100):
        t0 = time.perf_counter()
        s = post("/" + s["worldId"] + "/advance", dict(ticks=100, expectedTick=day))
        slowest = max(slowest, time.perf_counter() - t0)
        assert s["tick"] == day + 100
    elapsed = time.perf_counter() - start
    latency = []
    for suffix in ["/metrics?fromTick=1", "/history?limit=1000"]:
        times = []
        for _ in range(5):
            t0 = time.perf_counter()
            with urlopen(url + "/" + s["worldId"] + suffix, timeout=120) as res:
                raw = res.read()
            times.append((time.perf_counter() - t0) * 1000)
            page = json.loads(raw)
            assert len(page.get("points", page.get("entries"))) == 1000
        latency.append(round(median(times), 2))
    print(
        f"{config['initialPopulation']:>7} {str(config['randomEvents']):5} "
        f"{elapsed:.3f}s {1000/elapsed:7.0f} ticks/s  max {slowest*1000:.1f} ms  reads {latency} ms"
    )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp, Server(
        ("127.0.0.1", 0), Handler
    ) as server:
        server.database = Path(temp) / "bench.sqlite"
        initialize(server.database)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        url = f"http://127.0.0.1:{server.server_port}" + BASE
        configs = [
            json.loads(p.read_text()) for p in Path("fixtures/worlds").glob("*.json")
        ]
        for config in sorted(configs, key=lambda c: c["initialPopulation"]):
            for on in (False, True):
                measure(url, config | dict(randomEvents=on))
        print(f"Peak process resident memory {peak_mib():.2f} MiB")
        server.shutdown()
        thread.join()
