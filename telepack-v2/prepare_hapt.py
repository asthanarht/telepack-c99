"""Convert the complete UCI HAPT raw IMU recordings to packed six-axis binary64."""
import hashlib
import json
import math
from pathlib import Path
import struct
import zipfile

ROOT = Path(__file__).resolve().parent
SOURCE = "https://archive.ics.uci.edu/static/public/341/smartphone+based+recognition+of+human+activities+and+postural+transitions.zip"
EXPECTED = "4ac4ae064227c07045a99551876b54d204837e995e298b6488559e209b3deb09"


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def main():
    source = ROOT / "data" / "uci-hapt.zip"
    if sha(source) != EXPECTED:
        raise ValueError("Unexpected HAPT source ZIP; do not substitute a different dataset")
    target = ROOT / "data" / "hapt-imu.raw"
    pair_counts = []
    record = struct.Struct("<6d")
    with zipfile.ZipFile(source) as z, target.open("xb") as out:
        acc = sorted(n for n in z.namelist() if n.startswith("RawData/acc_exp"))
        gyro = sorted(n for n in z.namelist() if n.startswith("RawData/gyro_exp"))
        if len(acc) != 61 or [n.replace("acc_exp", "gyro_exp") for n in acc] != gyro:
            raise ValueError("Incomplete accelerometer/gyroscope file pairing")
        for index, (a, g) in enumerate(zip(acc, gyro), 1):
            count = 0
            with z.open(a) as ax, z.open(g) as gx:
                for x, y in zip(ax, gx, strict=True):
                    left, right = x.split(), y.split()
                    if len(left) != 3 or len(right) != 3:
                        raise ValueError(f"Malformed triple in experiment {index}, row {count}")
                    values = list(map(float, left + right))
                    if not all(map(math.isfinite, values)):
                        raise ValueError(f"Non-finite input in experiment {index}, row {count}")
                    out.write(record.pack(*values))
                    count += 1
            pair_counts.append(count)
    rows = sum(pair_counts)
    if rows != 1122772 or target.stat().st_size != rows * record.size:
        raise ValueError("Unexpected raw sample count")
    info = {"doi": "https://doi.org/10.24432/C54G7M", "license": "CC BY 4.0",
            "attribution": "J. Reyes-Ortiz, D. Anguita, L. Oneto, X. Parra (2015), UCI HAPT",
            "url": SOURCE, "source_sha256": EXPECTED, "sample_rate_Hz": 50,
            "conversion": "All paired raw logs in lexicographic experiment order; per index acc xyz then gyro xyz, six little-endian binary64. No resampling, synthetic fields, features or labels.",
            "rows_by_experiment": pair_counts, "rows": rows, "schema": "dddddd",
            "bytes": target.stat().st_size, "sha256": sha(target)}
    with (ROOT / "results" / "hapt-imu.input.json").open("x") as out:
        json.dump(info, out, indent=2)
    print(rows, info["bytes"], info["sha256"])


if __name__ == "__main__":
    main()
