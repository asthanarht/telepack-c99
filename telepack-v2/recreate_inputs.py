"""Fresh-run setup only. Regenerate original synthetic inputs, never benchmark copies."""
from pathlib import Path
import json
import subprocess
import urllib.request
import shutil

import prepare_hapt

ROOT = Path(__file__).resolve().parent
V1 = ROOT.parent / "telepack-c99"


def main():
    if (ROOT / "results" / "freeze.json").exists():
        raise SystemExit("Do not recreate inputs in a frozen experiment.")
    protocol = json.loads((V1 / "protocol.json").read_text())
    (ROOT / "data").mkdir(exist_ok=True)
    (ROOT / "results").mkdir(exist_ok=True)
    (ROOT / "archives").mkdir(exist_ok=True)
    for profile, trace in enumerate([protocol["training"], *protocol["heldout"]]):
        name = trace.get("name", "training")
        folder = V1 / "data" / ("heldout" if profile else "training")
        folder.mkdir(parents=True, exist_ok=True)
        raw = folder / (name + ".raw")
        if not raw.exists():
            subprocess.run([V1 / "build" / "telepack.exe", "generate", str(profile),
                            str(trace["rows"]), str(trace["seed"]), raw], check=True)
        ref = V1 / "results" / (name + ".input.json" if profile else "training.json")
        if prepare_hapt.sha(raw) != json.loads(ref.read_text())["sha256" if profile else "raw_sha256"]:
            raise ValueError(f"Input mismatch: {name}")
    zip_path = ROOT / "data" / "uci-hapt.zip"
    if not zip_path.exists():
        with urllib.request.urlopen(prepare_hapt.SOURCE, timeout=180) as response, zip_path.open("xb") as out:
            shutil.copyfileobj(response, out)
    prepare_hapt.main()


if __name__ == "__main__":
    main()
