"""Convert the complete UCI MHEALTH logs to packed binary rows (23 x binary64 + int64 label).

Previously evaluated in the TPK3 draft. It is not blind for TPK4.
"""
import hashlib
import json
import math
from pathlib import Path
import struct
import zipfile

ROOT = Path(__file__).resolve().parent
SOURCE = "https://archive.ics.uci.edu/static/public/319/mhealth+dataset.zip"
EXPECTED = "16ad0ce709f3f00df18f348610d15bce0884b79e2143f57f446493673f02b8e0"


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def main():
    source = ROOT / "data" / "uci-mhealth.zip"
    if sha(source) != EXPECTED:
        raise ValueError("Unexpected MHEALTH source ZIP; do not substitute a different dataset")
    target = ROOT / "data" / "mhealth.raw"
    record = struct.Struct("<23dq")
    counts = []
    with zipfile.ZipFile(source) as z, target.open("xb") as out:
        for subject in range(1, 11):
            name = f"MHEALTHDATASET/mHealth_subject{subject}.log"
            count = 0
            with z.open(name) as f:
                for line in f:
                    fields = line.split()
                    if len(fields) != 24:
                        raise ValueError(f"Malformed row {count} in subject {subject}")
                    values = list(map(float, fields[:23]))
                    label = int(fields[23])
                    if not all(map(math.isfinite, values)) or not 0 <= label <= 12:
                        raise ValueError(f"Unexpected value in subject {subject}, row {count}")
                    out.write(record.pack(*values, label))
                    count += 1
            counts.append(count)
    rows = sum(counts)
    if target.stat().st_size != rows * record.size:
        raise ValueError("Unexpected output size")
    info = {"doi": "https://doi.org/10.24432/C5TW22", "license": "CC BY 4.0",
            "attribution": "O. Banos, R. Garcia, A. Saez (2014), MHEALTH, UCI Machine Learning Repository",
            "url": SOURCE, "source_sha256": EXPECTED, "sample_rate_Hz": 50,
            "conversion": "Subjects 1..10 in numeric order; each log line's 23 decimal sensor fields parsed with Python float() "
                          "to little-endian binary64, then the activity label as little-endian int64. No resampling or added fields.",
            "rows_by_subject": counts, "rows": rows, "schema": "d" * 23 + "i",
            "bytes": target.stat().st_size, "sha256": sha(target)}
    with (ROOT / "results" / "mhealth.input.json").open("x") as out:
        json.dump(info, out, indent=2)
    print(rows, info["bytes"], info["sha256"])


if __name__ == "__main__":
    main()
