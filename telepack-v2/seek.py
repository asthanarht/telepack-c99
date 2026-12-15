"""Optional post-run diagnostic; no codec changes, parameter selection, or retiming."""
import argparse
import json
import pathlib
import random
import subprocess
from statistics import median

from experiment import ROOT, BUILD, RESULTS, PROTO, base, source, validate


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cc", required=True)
    cc = pathlib.Path(parser.parse_args().cc).resolve()
    frozen = json.loads((RESULTS / "freeze.json").read_text())
    validate(frozen)
    build = json.loads((RESULTS / "build.json").read_text())
    assert base.sha(cc) == build["compiler_sha256"]
    commands = []
    for version, folder, flags in (("v1", pathlib.Path("..") / "telepack-c99", []),
                                   ("v2", pathlib.Path("."), ["-DTP_BATCH"])):
        cmd = ["cc", "-O3", "-std=c99", "-Wall", "-Wextra", "-Wpedantic", "-Werror",
               *flags, "-I", str(folder), "seek_probe.c", str(folder / "telepack.c"),
               "-o", str(pathlib.Path("build") / f"seek-{version}.exe")]
        commands.append([cc.name, *cmd])
        subprocess.run([cc, *cmd], cwd=ROOT, check=True)
    plan = [(n, v, rep) for n in PROTO["traces"] for v in ("v1","v2") for rep in range(3)]
    random.Random(800933).shuffle(plan)
    trials = []
    for name, version, rep in plan:
        archive = ROOT / "archives" / f"{name}-{version}-0.tpk"
        run = base.execute([BUILD / f"seek-{version}.exe", archive, source(name)])
        stats = json.loads(run["stdout"])
        assert stats["queries"] == (stats["rows"] + 255) // 256
        assert stats["rows"] * (48 if name == "hapt-imu" else 61) == frozen["inputs"][name]["bytes"]
        trials.append({"trace": name, "codec": version, "repeat": rep, **stats})
    summary = {}
    for name in PROTO["traces"]:
        summary[name] = {}
        for version in ("v1", "v2"):
            group = [r for r in trials if r["trace"] == name and r["codec"] == version]
            summary[name][version] = {k: median(r[k] for r in group) for k in ("median_us", "p95_us")}
    base.save(RESULTS / "seek.json", {
        "note": "Exploratory, post-freeze. Warm OS cache; no cache flush. Timed random fseek, read, decoder initialization, CRC, frame decode, row iteration and packing; excludes index construction and source-byte check. Median of three run-level percentiles.",
        "commands": commands, "source_sha256": base.sha(ROOT / "seek_probe.c"), "trials": trials, "summary": summary})
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
