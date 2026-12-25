import os
import subprocess
import sys
from pathlib import Path


def test_a_refusal_is_a_sentence(tmp_path):
    here = Path(__file__).resolve().parents[1]
    paths = [str(here), str(here.parent / "local-tape-transcriber"), os.environ.get("PYTHONPATH", "")]
    done = subprocess.run([sys.executable, "-m", "status_board", *["build", "--roots", str(tmp_path / "not here")]], capture_output=True, text=True,
                          env={**os.environ, "PYTHONPATH": os.pathsep.join(paths)})
    assert done.returncode == 2
    assert done.stderr.startswith("STOPPED: ") and "Traceback" not in done.stderr


def test_a_taken_report_name_is_told_before_the_work(tmp_path, monkeypatch):
    import pytest
    sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parents[2] / "local-tape-transcriber")]
    from status_board import cli
    for name in ("taken.md", "one.mp4"):
        (tmp_path / name).write_text("mine", encoding="utf-8")
    worked = []
    monkeypatch.setattr(cli, "build_board", lambda *a, **k: worked.append(1))
    with pytest.raises(ValueError, match="already exists"):
        cli.main(["build", "--roots", str(tmp_path), "--out", str(tmp_path / "taken.md")])
    assert not worked
