from rhythmock.techfile import parse_sexpr


def test_sexpr_named_lists_and_comments():
    root = parse_sexpr('a( ( "x" 1.5 nil t ) ; comment\n b( sym ) )')
    a = root[0]
    assert a.head == "a" and a[0] == ["x", 1.5, None, True] and a[1].head == "b"


def test_freepdk45_techfile(pdk):
    t = pdk.tech
    assert t.functions["metal1"] == "metal" and t.functions["via1"] == "cut"
    assert t.routing_dirs["metal2"] == "vertical"
    assert t.routing_grids["metal1"]["horizontalPitch"] == 0.19
    v = t.via_defs["M2_M1"]
    assert (v.layer1, v.layer2, v.cut_layer, v.cut_w) == ("metal1", "metal2", "via1", 0.065)
    assert v.enc1 == (0.0, 0.035)
    ids = {r.id: r.value for r in t.rules_for(["foundry"])}
    assert ids["minWidth(metal1)"] == 0.065
    assert ids["minSpacing(poly,contact)"] == 0.09
    assert len(t.rules_for(["foundry"])) == 98
    assert pdk.layermap[("metal1", "drawing")] == (11, 0)
    assert pdk.metal_stack()[0] == ("metal1", "via1", "metal2")


def test_minipdk_constructs(minipdk):
    t = minipdk.tech
    assert minipdk.mfg_grid == 0.01                       # mfgGridResolution from the tf
    assert minipdk.layermap[("M2", "drawing")] == (6, 0)  # streamLayers from the tf
    rules = {r.id: r for r in t.rules_for(["foundry"])}
    assert rules["minSpacing(OD,PO)"].params["ref"] == "PO.S.2"
    assert rules["minWidth(V1:drawing)"].value == 0.1     # ("V1" "drawing") layer-purpose form
    assert rules["minWidth(V1:drawing)"].lpps == [("V1", "drawing")]
    table = [r for r in t.rules if "Table" in r.section][0]
    assert table.value == [[[0.0], 0.1], [[0.5], 0.3]] and table.params["index"] == ["width"]
    assert "other" in t.groups and len(t.rules_for(["other"])) == 1


def test_lef_and_cdl(pdk):
    m = pdk.lef.macros["NAND2_X1"]
    assert (m.width, m.height) == (0.57, 1.4)
    assert pdk.signal_pins("NAND2_X1") == ["A1", "A2", "ZN"]
    assert pdk.supply_pins("NAND2_X1") == {"VDD": "POWER", "VSS": "GROUND"}
    assert len(pdk.cdl["NAND2_X1"].devices) == 4
    assert pdk.lef.sites["FreePDK45_38x28_10R_NP_162NW_34O"] == (0.19, 1.4)


def test_new_constructs(minipdk):
    t = minipdk.tech
    by = {(r.group, r.id): r for r in t.rules}
    assert t.group_operators["g_and"] == "and" and t.group_operators["g_or"] == "or" and t.group_operators["foundry"] == "precedence"
    assert t.custom_via_defs["M1_M2_ring"] == {"lib": "someLib", "cell": "ringVia", "view": "layout", "layer1": "M1", "layer2": "M2"}
    r = by[("g_ext", "minExtensionDistance(PO,OD)")]
    assert r.value == 0.1 and r.params == {"vertical": True, "ref": "PO.EX.1"}          # flag does not swallow the value
    assert by[("g_ext", "minExtensionDistance(M1,CO)")].params == {"coincidentAllowed": True}
    assert by[("g_ext", "minOppExtension(M1,V1)")].value == [0.0, 0.05]
    v = by[("g_via", "viaSpacing(V1)")]
    assert v.value == 0.2 and v.params["numCuts"] == 3 and v.params["distance"] == 0.25
    assert by[("g_lpp", "minSameNetSpacing(M1:drawing,M1:hv)")].lpps == [("M1", "drawing"), ("M1", "hv")]
    s = by[("g_stub", "minStubInfluenceSpacing(M2)")]
    assert s.params["index"] == ["width", "distance"] and s.value == [[[0.5, 0.4], 0.3]]
    assert by[("g_prec", "minWidth(M2)")].value == 0.1                                      # techParam("wmin") resolved
    a = by[("g_ant", "antennaModel(default)")].value
    assert a["layers"]["M1"]["areaRatio"] == {"value": 50.0, "side": False}
    assert a["layers"]["M1"]["diffAreaRatio"]["value"] == [[0.0, 50.0], [1.0, 200.0]]
    assert a["cumulativeMetal"]["areaRatio"]["value"] == 80.0 and a["cumulativeVia"]["areaRatio"]["value"] == 20.0
