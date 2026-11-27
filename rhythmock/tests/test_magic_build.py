"""The Magic build (tools/magic/build.py): how it picks one kit variant out of open_pdks'
technology sources, and that it refuses a project folder whose path has a space before
it downloads anything (as the FasterCap build does)."""
import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from rhythmock import magic

SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "magic" / "build.py"

SOURCE = """\
### a note to the preprocessor
tech
  TECHNAME
end
# an ordinary comment stays
#ifdef METALS5 || METALS6
five or six
#endif (METALS5 || METALS6)
#ifdef METALS3
three
#elseif defined(METALS4)
four
#elseif defined (METALS5)
five
#else
other
#endif
#ifdef MIM && METALS5
mim on five
#ifdef THICKMET3P0
thick
#elseif THICKMET0P9 || THICKMET1P1
thin
#endif
#else (!(MIM && METALS5))
no mim on five
#endif
#ifdef (MIM && METALS4)
never
#endif
#undef MIM
#ifdef MIM
MIM rules
#endif
#define MIM
#ifdef MIM
again
#endif
#ifdef METAL6
#ifdef MIM
inside something off
#else
neither
#endif
#endif
 version REVISION
"""


def _script():
    spec = importlib.util.spec_from_file_location("magic_build", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_one_variant_is_picked_out_of_the_source():
    made = _script().select_variant(SOURCE, {"METALS5", "MIM", "THICKMET0P9"}, {"TECHNAME": "kitC", "REVISION": "1234"})
    assert made.splitlines() == ["tech", "  kitC", "end", "# an ordinary comment stays", "five or six", "five",
                                 "mim on five", "thin", "again", " version 1234"]


def test_another_variant_gets_the_other_lines():
    made = _script().select_variant(SOURCE, {"METALS4", "MIM", "THICKMET3P0"}, {})
    assert made.splitlines() == ["tech", "  TECHNAME", "end", "# an ordinary comment stays", "four", "no mim on five",
                                 "never", "again", " version REVISION"]


@pytest.mark.parametrize("source, problem", [("#ifdef A\nx\n", "not closed"), ("#endif\n", "without #ifdef"),
                                             ("#ifdef A + B\n#endif\n", "not understood")])
def test_a_source_it_does_not_understand_is_refused(source, problem):
    with pytest.raises(ValueError, match=problem):
        _script().select_variant(source, set(), {})


def test_a_path_with_a_space_is_refused_with_what_to_do():
    reason = _script().why_not_here(Path("/home/someone/my projects/Rhythmock"), "linux")
    assert "STOP: Magic cannot be built here" in reason and "/home/someone/my projects/Rhythmock" in reason
    assert "pixi clean" in reason and "pixi run build-magic" in reason
    assert _script().why_not_here(Path("/home/someone/my-projects/Rhythmock"), "linux") is None
    assert "Linux only" in _script().why_not_here(Path("/home/someone/my-projects/Rhythmock"), "win32")


def test_run_from_a_folder_with_a_space_it_stops_before_doing_anything(tmp_path):
    project = tmp_path / "with space" / "Rhythmock"
    place = project / "rhythmock" / "tools" / "magic"
    place.mkdir(parents=True)
    shutil.copyfile(SCRIPT, place / "build.py")
    shutil.copyfile(SCRIPT.parents[1] / "build_from_source.py", place.parent / "build_from_source.py")
    run = subprocess.run([sys.executable, str(place / "build.py")], capture_output=True, text=True, timeout=60)
    assert run.returncode != 0
    assert "STOP: Magic cannot be built here" in run.stderr and str(project) in run.stderr
    assert not (project / ".pixi").exists()


def test_the_capacitors_of_magics_netlist_are_read():
    netlist = ("* NGSPICE file created from inv.ext - technology: gf180mcuC\n.subckt inv a y VSS VDD\n"
               "X0 y a VSS SUB nfet_03v3 ad=4.4n pd=0.288m as=4.4n ps=0.288m w=100 l=28\n"
               "C0 w_n43_357# a 0.0824f\nC3 w_n43_357# VSS 0\nC5 a y 0.0859f\nC14 w_n43_357# SUB 0.69326f ; **FLOATING\n"
               "C15 a SUB 1.5e-15\n.ends\n")
    assert magic._capacitors(netlist) == [("w_n43_357#", "a", 0.0824), ("w_n43_357#", "VSS", 0.0), ("a", "y", 0.0859),
                                          ("w_n43_357#", "SUB", 0.69326), ("a", "SUB", pytest.approx(1.5))]
    with pytest.raises(magic.MagicError, match="not understood"):
        magic._capacitors("C1 a b 3k\n")
