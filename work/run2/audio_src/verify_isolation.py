"""Verify synthetic process-loopback isolation; reads only test capture files."""
import argparse
import array
import json
import math
from pathlib import Path
import wave


def magnitude(data, rate, freq):
    # Maximum amplitude in a 100 ms window, half-window hop.
    n = rate // 10
    table = [complex(math.cos(t), math.sin(t)) for t in
             (2*math.pi*i*freq/rate for i in range(n))]
    return max(2 * abs(sum(v*c for v,c in zip(data[i:i+n], table))) / n
               for i in range(0, len(data)-n+1, n//2))


def check(path):
    report = json.loads(Path(str(path)+".json").read_text(encoding="utf-8"))
    assert report["target_name"] == "synthetic-tone" and report["status"] == "closed"
    assert report["reason"] == "stop_file" and report["scope"] == "INCLUDE_TARGET_PROCESS_TREE"
    with wave.open(str(path), "rb") as source:
        assert source.getnchannels() == source.getsampwidth() == 2
        rate = source.getframerate()
        assert rate == 48000 and source.getnframes() == report["frames"]
        data = array.array("h", source.readframes(source.getnframes()))[::2]
    assert len(data) == report["source_frames"] + report["silence_inserted_frames"]
    stats = {"duration_seconds":len(data) / rate, "included_997_hz":magnitude(data,rate,997),
             "excluded_1931_hz":magnitude(data,rate,1931),
             "discontinuities": report["discontinuities"],
             "timestamp_errors": report["timestamp_errors"],
             "sync_delta_ms":1000*(len(data)/rate-report["wall_seconds"])}
    print(json.dumps(stats,ensure_ascii=False,indent=2))
    assert abs(stats["sync_delta_ms"]) < 25
    assert stats["included_997_hz"] > 10 and stats["excluded_1931_hz"] < 1
    return stats


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("wav", type=Path)
    check(parser.parse_args().wav)
