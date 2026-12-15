# Reproducing the Telepack comparisons

The [README](README.md#benchmark-results) contains the measured results.
Each version keeps its own `protocol.json`, `evidence/freeze.json`,
`evidence/trials/`, `evidence/scoreboard.csv` and `evidence/REPORT.md`.
The four directories are siblings because later experiments reuse earlier
inputs, executables, manifests and the process timer.

## Check one recorded archive size

This shorter path needs only the v4 CLI, not Python or any baseline.
Run these commands from `telepack-v4` after [building `tp.exe`](README.md#build-and-run).
Use fresh filenames. Profile 1 and seed 710093 come from the
[original generator protocol](telepack-c99/protocol.json).

```powershell
.\tp.exe generate 1 1000000 710093 imu.raw
.\tp.exe encode Tffffffddfib imu.raw imu.tpk 256
.\tp.exe decode imu.tpk imu.restored
(Get-Item imu.tpk).Length
Get-FileHash imu.raw, imu.restored, imu.tpk
```

The expected archive is **28,651,304 bytes**. Compare the two raw hashes
and the archive hash to this [recorded trial](telepack-v4/evidence/trials/02-imu-high-noise-v4-0.json).
The input is 61,000,000 bytes, including the injected IEEE-754 edge cases.
This checks the deterministic output, not the published timing.

## Rebuild the four experiments

Use a **fresh, disposable checkout** for this path. The historical process
meter and build checks target **Windows ARM64** with x64 emulation for
cross-build checks. The original setup used ARM64 Python 3.12, Zig 0.14.1
and PowerShell. Keep Python assertions enabled. Allow at least 10 GB free
for builds, inputs and all repetitions. Zstd level 19 can take considerable time.

1. Obtain the upstream source ZIPs for [LZ4 v1.11.1](https://github.com/lz4/lz4/releases/tag/v1.11.1)
   and [Zstd v1.5.7](https://github.com/facebook/zstd/releases/tag/v1.5.7).
   Compare their SHA-256 values with `baseline_source_sha256` in the
   [v1 freeze](telepack-c99/evidence/freeze.json). Extract them under
   `telepack-c99\tools\lz4-1.11.1` and `telepack-c99\tools\zstd-1.5.7`.
   Each directory must directly contain `lib` and `programs`.
2. Download [HAPT](https://archive.ics.uci.edu/static/public/341/smartphone+based+recognition+of+human+activities+and+postural+transitions.zip)
   and [MHEALTH](https://archive.ics.uci.edu/static/public/319/mhealth+dataset.zip)
   as `telepack-v2\data\uci-hapt.zip` and `telepack-v4\data\uci-mhealth.zip`.
   Create the two `data` directories first. The conversion scripts check
   the ZIP hashes before reading the recordings. See the [dataset credits](README.md#inputs-and-reproducibility).
3. Start at the repository root with `zig.exe` and `python` on `PATH`.
   Run the blocks in order. The initial build produces the two single-thread
   baselines used throughout. The `Run` helper stops on the first failed command.

```powershell
$cc = (Get-Command zig.exe -ErrorAction Stop).Source
function Run {
    python -B @args
    if ($LASTEXITCODE -ne 0) { throw "Failed: $args" }
}
Run .\telepack-c99\build.py --cc $cc --cross --sanitize --baselines
Run .\telepack-c99\benchmark.py test
Run .\telepack-c99\benchmark.py train
Run .\telepack-c99\benchmark.py freeze
Run .\telepack-c99\benchmark.py run
Run .\telepack-c99\analyze_results.py
```

V1 selects a batch size on training data, then generates the four benchmark
files only after freezing its schedule. The v2 `check` stage writes a new
example and the CLI deliberately refuses to overwrite an existing archive.
Move the reference aside first and compare it with the regenerated file.

```powershell
Run .\telepack-v2\build.py --cc $cc --cross --sanitize
Run .\telepack-v2\prepare_hapt.py
$fixture = '.\telepack-v2\examples\mixed-v2.tpk'
Move-Item -LiteralPath $fixture -Destination .\telepack-v2\build\reference.tpk -ErrorAction Stop
Run .\telepack-v2\experiment.py check
if ((Get-FileHash $fixture).Hash -ne (Get-FileHash .\telepack-v2\build\reference.tpk).Hash) {
    throw 'V2 example mismatch'
}
Run .\telepack-v2\experiment.py freeze
Run .\telepack-v2\experiment.py run
Run .\telepack-v2\seek.py --cc $cc
Run .\telepack-v2\report.py
```

Keep the earlier builds, data and results in place. V3 and v4 verify the
previous stage's comparator hashes. Do not rebuild after a freeze or copy
the published `evidence` into `results` to initialize a new run.

```powershell
Run .\telepack-v3\build.py --cc $cc --cross --sanitize
Run .\telepack-v3\experiment.py check
Run .\telepack-v3\experiment.py freeze
Run .\telepack-v3\experiment.py run
Run .\telepack-v3\experiment.py post
Run .\telepack-v3\report.py

Run .\telepack-v4\build.py --cc $cc --cross --sanitize
Run .\telepack-v4\prepare_mhealth.py
Run .\telepack-v4\experiment.py check
Run .\telepack-v4\experiment.py freeze
Run .\telepack-v4\experiment.py run
Run .\telepack-v4\verify.py
Run .\telepack-v4\report.py
```

Compare `results\scoreboard.csv` in each directory with the corresponding
`evidence\scoreboard.csv`. Check input and archive hashes before comparing
times. A fresh run creates its own freeze; paths, executable hashes, timestamps,
timings and working sets may differ. The harnesses retain full archives in
`archives` and remove temporary decoded copies after comparison.

`verify.py` checks the current six outputs. Its optional `--historical`
mode also needs private, obsolete TPK3 revision 0 archives that are not
distributed here. Only compatibility hashes for that draft appear in the
[original verification record](telepack-v4/evidence/verified.json); no draft
performance numbers are part of the matrices.

## Evidence provenance

The source snapshots keep their original line endings for SHA-256 checks.
In the public v1 metadata only, absolute working-directory prefixes were
removed from 44 JSON files. The original v1 freeze digest in `stages.jsonl`
is `94390a7d90bca4cacfb0917cc10d1c366f42f7844b4bfe96bf3ff83b4844ff89`;
the exported freeze digest is
`a4c705bb58b1e9a40d1a4263cd6d6c399e52d0f993929a4facffde05fbf8857a`.
The embedded hashes of the original build, tests and training JSON therefore
do not authenticate the path-normalized versions. Input, archive and source
hashes were not changed. Later freezes are published byte-for-byte.
