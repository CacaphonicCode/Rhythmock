"""The FasterCap build (tools/fastercap/build.py) refuses a project folder whose path has
a space, before it downloads anything: the compiler pixi installs cannot work there, and
the failure it gives ("cc1: error: too many filenames given") says nothing useful."""
import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "fastercap" / "build.py"


def _script():
    spec = importlib.util.spec_from_file_location("fastercap_build", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_a_path_with_a_space_is_refused_with_what_to_do():
    reason = _script().why_not_here(Path("/home/someone/my projects/Rhythmock"), "linux")
    assert reason.lstrip().startswith("=") and "STOP: FasterCap cannot be built here" in reason
    assert "/home/someone/my projects/Rhythmock" in reason
    assert "rename the folder" in reason and "pixi clean" in reason and "pixi run build-fastercap" in reason


def test_a_path_without_a_space_is_accepted_on_linux_only():
    why_not_here = _script().why_not_here
    assert why_not_here(Path("/home/someone/my-projects/Rhythmock"), "linux") is None
    assert "Linux only" in why_not_here(Path("/home/someone/my-projects/Rhythmock"), "darwin")


def test_run_from_a_folder_with_a_space_it_stops_before_doing_anything(tmp_path):
    """The script itself, in a copy of the project's layout under "with space/"."""
    project = tmp_path / "with space" / "Rhythmock"
    place = project / "rhythmock" / "tools" / "fastercap"
    place.mkdir(parents=True)
    shutil.copyfile(SCRIPT, place / "build.py")
    shutil.copyfile(SCRIPT.parents[1] / "build_from_source.py", place.parent / "build_from_source.py")
    run = subprocess.run([sys.executable, str(place / "build.py")], capture_output=True, text=True, timeout=60)
    assert run.returncode != 0
    assert "STOP: FasterCap cannot be built here" in run.stderr and str(project) in run.stderr
    assert not (project / ".pixi").exists()
