"""Rendered pictures (web UI and the agents' render tool) show where they are:
the x=0 / y=0 axes, a grid at a round spacing and its coordinates."""
import klayout.db as kdb
import pytest

from rhythmock.layout import Layout
from rhythmock.render import _add_axes, _nice_step, render_png


@pytest.mark.parametrize("span,step", [(10.6, 2), (1.5, 0.2), (0.07, 0.01), (37, 5), (8, 1)])
def test_grid_spacing_is_round(span, step):
    assert _nice_step(span) == pytest.approx(step)


def _shapes(bbox, width=400, height=300):
    lay = kdb.Layout()
    lay.dbu = 0.001
    top = lay.create_cell("TOP")
    extra = {}
    _add_axes(lay, top, bbox, width, height, lambda v: int(round(v / lay.dbu)), extra)
    by_name = {name: lay.layer(n, dt) for (n, dt), name in extra.items()}
    edges = lambda name: [s.edge for s in top.shapes(by_name[name]).each() if s.is_edge()]
    texts = [s.text.string for s in top.shapes(by_name["ticks"]).each() if s.is_text()]
    return edges("axes"), edges("grid"), texts


def test_axes_through_the_origin_with_labels():
    axes, grid, texts = _shapes([-1, -1, 3, 2])
    assert any(e.p1.x == e.p2.x == 0 for e in axes) and any(e.p1.y == e.p2.y == 0 for e in axes)
    assert len(grid) >= 4 and "0,0" in texts and "2" in texts


def test_origin_out_of_view_still_has_coordinates():
    axes, grid, texts = _shapes([2, 2, 4, 3.5])
    assert axes == [] and "0,0" not in texts
    assert {"2.5", "3", "3.5"} <= set(texts)          # the visible coordinates are labelled


def test_render_with_and_without_axes(pdk, tmp_path):
    l = Layout(pdk, "a")
    l.add({"type": "rect", "layer": "metal1", "bbox": [-1, -1, 3, 2]})
    a = render_png(l, str(tmp_path / "a.png"), width=300)
    b = render_png(l, str(tmp_path / "b.png"), width=300, axes=False)
    assert open(a, "rb").read()[:4] == b"\x89PNG" and open(a, "rb").read() != open(b, "rb").read()


def test_no_layer_is_drawn_with_a_dot_pattern(pdk):
    """Dot patterns blend differently at each zoom level: the picture used to turn from
    orange to green when the browser window changed size."""
    from rhythmock.render import _HATCH, _HOLLOW, _SOLID, layer_style
    looks = {n: layer_style(pdk, n)["pattern"] for n in pdk.layer_names()}
    assert set(looks.values()) <= {_SOLID, _HOLLOW, _HATCH}
    assert looks["nimplant"] == looks["pimplant"] == _HOLLOW and looks["metal1"] == _HATCH
    assert layer_style(pdk, "nwell")["transparent"]                  # wells never hide what is in them
