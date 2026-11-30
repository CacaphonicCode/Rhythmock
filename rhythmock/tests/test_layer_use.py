"""Which layers a design uses: shapes per layer in the whole design and in a region
(Layout.shape_counts), as agents get it (layout_query) and as the page gets it with every
picture (the X-Layers header of /img). The page's layer list itself: test_ui_browser.py."""
import json
import urllib.request

import pytest

from rhythmock.api import Session
from rhythmock.ui import serve


@pytest.fixture()
def S(pdk, tmp_path):
    S = Session(pdk, tmp_path)
    S.schematic_new("d")
    S.schematic_edit("d", "add_instance", instance="u1", master="INV_X1", connections={})
    S.layout_place("d", "u1", 0, 0)
    return S


def test_shapes_are_counted_per_layer_as_drawn(S):
    cell = S.lay("d").shape_counts()                          # the placed cell's own shapes count
    assert cell["metal1"] >= 4 and cell["poly"] >= 1 and cell["contact"] >= 3 and "metal2" not in cell
    S.layout_add_shapes("d", [{"type": "rect", "layer": "metal2", "bbox": [0, 5, 1, 5.1]},
                              {"type": "rect", "layer": "metal2", "bbox": [0.5, 5, 1.5, 5.1]},     # overlaps: still two
                              {"type": "path", "layer": "metal3", "points": [[0, 6], [2, 6], [2, 7]], "width": 0.1},
                              {"type": "label", "layer": "metal4", "x": 0, "y": 5, "text": "a"}])   # a label is no shape
    now = S.lay("d").shape_counts()
    assert now["metal2"] == 2 and now["metal3"] == 1 and "metal4" not in now
    assert {k: v for k, v in now.items() if k not in ("metal2", "metal3")} == cell
    assert all(n > 0 for n in now.values())                   # unused layers are left out


def test_a_via_counts_on_each_of_its_layers(S):
    before = S.lay("d").shape_counts()
    S.layout_add_shapes("d", [{"type": "via", "viadef": sorted(S.pdk.tech.via_defs)[0], "x": 0.0, "y": 5.0}])
    after = S.lay("d").shape_counts()
    assert len([k for k in after if after[k] > before.get(k, 0)]) == 3      # two metals and the cut


def test_a_region_counts_what_reaches_into_it(S):
    S.layout_add_shapes("d", [{"type": "rect", "layer": "metal2", "bbox": [0, 5, 1, 5.1]},
                              {"type": "rect", "layer": "metal2", "bbox": [3, 5, 4, 5.1]}])
    l = S.lay("d")
    assert l.shape_counts([0.5, 4.9, 3.5, 5.2]) == {"metal2": 2}             # partly inside counts
    assert l.shape_counts([0.5, 4.9, 2.9, 5.2]) == {"metal2": 1}
    assert l.shape_counts([1.0, 4.9, 3.0, 5.2]) == {}                        # only touching the edge: not in it
    assert l.shape_counts([50, 50, 60, 60]) == {}
    everything = l.bbox()
    assert l.shape_counts([everything[0] - 1, everything[1] - 1, everything[2] + 1, everything[3] + 1]) == l.shape_counts()


def test_the_count_follows_the_layout(S):
    assert "metal2" not in S.lay("d").shape_counts()
    made = S.layout_add_shapes("d", [{"type": "rect", "layer": "metal2", "bbox": [0, 5, 1, 5.1]}])
    assert S.lay("d").shape_counts()["metal2"] == 1
    S.layout_delete("d", [made["added"][0]["id"]])
    assert "metal2" not in S.lay("d").shape_counts()


def test_agents_get_it_from_layout_query(S):
    S.layout_add_shapes("d", [{"type": "rect", "layer": "metal2", "bbox": [0, 5, 1, 5.1]},
                              {"type": "rect", "layer": "metal2", "bbox": [3, 5, 4, 5.1]}])
    q = S.layout_query("d", limit=0)
    assert q["shapes_per_layer"] == S.lay("d").shape_counts() and "shapes_per_layer_in_bbox" not in q
    q = S.layout_query("d", bbox=[2.5, 4.5, 5, 6], limit=0)
    assert q["shapes_per_layer_in_bbox"] == {"metal2": 1} and q["shapes_per_layer"]["metal2"] == 2


def test_the_page_gets_it_with_every_picture(S, pdk, tmp_path):
    S.layout_add_shapes("d", [{"type": "rect", "layer": "metal2", "bbox": [0, 5, 1, 5.1]},
                              {"type": "rect", "layer": "metal2", "bbox": [3, 5, 4, 5.1]}])
    httpd = serve(Session(pdk, tmp_path), port=0, block=False)
    base = f"http://127.0.0.1:{httpd.server_address[1]}"

    def layers(query):
        with urllib.request.urlopen(f"{base}/img?design=d&w=400{query}") as r:
            return json.loads(r.headers["X-Layers"]), json.loads(r.headers["X-View"])["view"]

    try:
        whole = S.lay("d").shape_counts()
        use, _view = layers("")                                         # the whole design is in the picture
        assert use == {layer: [n, n] for layer, n in whole.items()}
        use, view = layers("&bbox=2.6,4.6,4.4,5.5")                     # one of the two metal2 strips
        assert view[0] > 1.0 and use["metal2"] == [1, 2]
        assert use["metal1"] == [0, whole["metal1"]] and set(use) == set(whole)
        use, _view = layers("&bbox=2.6,4.6,4.4,5.5&layers=metal1")      # hiding layers changes no number
        assert use["metal2"] == [1, 2]
    finally:
        httpd.shutdown()
