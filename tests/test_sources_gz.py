"""Saved RIS Live data can be gzip-compressed, appended to across restarts, and cut short."""
import gzip
import os

from leakradar import sources

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO = os.path.join(ROOT, "samples", "demo_updates.jsonl")


def _demo_lines():
    import subprocess, sys
    if not os.path.exists(DEMO):
        subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "make_demo_data.py")], check=True)
    return [l for l in open(DEMO) if l.strip() and not l.startswith("#")]


def test_gz_append_twice_reads_like_plain(tmp_path):
    lines = _demo_lines()
    gz = str(tmp_path / "raw.jsonl.gz")
    half = len(lines) // 2
    for chunk in (lines[:half], lines[half:]):          # two sessions -> two gzip members
        with sources._open_text(gz, "a") as f:
            f.writelines(chunk)
    plain = [(o.ts, o.prefix, o.as_path) for o in sources.jsonl_file(DEMO)]
    packed = [(o.ts, o.prefix, o.as_path) for o in sources.jsonl_file(gz)]
    assert packed == plain and len(plain) > 0


def test_truncated_gz_is_read_up_to_the_cut(tmp_path):
    lines = _demo_lines()
    full = str(tmp_path / "full.jsonl.gz")
    with gzip.open(full, "wt") as f:
        f.writelines(lines * 50)
    data = open(full, "rb").read()
    cut = str(tmp_path / "cut.jsonl.gz")
    open(cut, "wb").write(data[: len(data) * 2 // 3])   # collection killed mid-write
    got = list(sources.jsonl_file(cut))
    assert 0 < len(got) < len(list(sources.jsonl_file(full)))
