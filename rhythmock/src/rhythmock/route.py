"""Baseline grid router (helper, not a sign-off tool).

Routes signal nets on the layers listed in pdk.toml [routing].layers using
the routing grid of the tech file.  Each layer is used only in its
preferred direction; nets are routed one after another with Dijkstra, no
rip-up.  Existing geometry, keep-out and locked regions are obstacles.
Nets it cannot finish are reported so an agent (or a human) can complete
them by hand.
"""
from __future__ import annotations

import heapq
import math
from collections import defaultdict

import klayout.db as kdb

from .layout import Layout, LayoutError
from .schematic import Schematic


class _Grid:
    def __init__(self, layout: Layout, margin_tracks: int = 4):
        pdk = layout.pdk
        self.layout = layout
        d = layout._d
        rc = pdk.routing
        self.layers: list[str] = list(rc.get("layers", []))
        self.pin_layer: str = rc.get("pin_layer", "metal1")
        if not self.layers:
            raise LayoutError("pdk.toml [routing].layers is empty")
        g0 = pdk.tech.routing_grids.get(self.layers[0], {})
        px = g0.get("verticalPitch") or g0.get("horizontalPitch")
        py = g0.get("horizontalPitch") or px
        if not px:
            lp = pdk.lef.layers.get(self.layers[0], {}).get("pitch")
            if not lp:
                raise LayoutError(f"no routing pitch for {self.layers[0]} in tech file or LEF")
            px = py = lp[0]
        self.px, self.py = d(px), d(py)
        off = d(rc.get("track_offset", px / 2))
        self.dirs = []
        for l in self.layers:
            dr = pdk.tech.routing_dirs.get(l) or pdk.lef.layers.get(l, {}).get("direction", "")
            self.dirs.append("v" if dr.lower().startswith("v") else "h")
        self.w = [d(pdk.rule_value("minWidth", l, default=px / 2)) for l in self.layers]
        self.sp = [d(pdk.rule_value("minSpacing", l, default=px / 2)) for l in self.layers]
        # wide upper layers use every n-th track of the base grid
        self.stride = [max(1, math.ceil((w + s) / (self.px if dr == "v" else self.py)))
                       for w, s, dr in zip(self.w, self.sp, self.dirs)]
        bb = layout.bbox()
        if bb is None:
            raise LayoutError("layout is empty")
        x1, y1, x2, y2 = [d(v) for v in bb]
        self.i0 = math.floor((x1 - off) / self.px) - margin_tracks
        self.j0 = math.floor((y1 - off) / self.py) - margin_tracks
        self.ni = math.ceil((x2 - off) / self.px) + margin_tracks - self.i0 + 1
        self.nj = math.ceil((y2 - off) / self.py) + margin_tracks - self.j0 + 1
        self.off = off
        # vias between consecutive routing layers and from the pin layer
        self.vias = [pdk.via_between(a, b) for a, b in zip([self.pin_layer] + self.layers[:-1], self.layers)]
        if any(v is None for v in self.vias):
            raise LayoutError("missing viaDef between routing layers")
        # along-track clearance (in nodes) between wire ends / via pads of different nets
        self.halo = []
        for k in range(len(self.layers)):
            ph = max(self.pad(k, self.vias[k])[1], self.pad(k, self.vias[k + 1])[1] if k + 1 < len(self.vias) else 0)
            pitch = self.py if self.dirs[k] == "v" else self.px
            self.halo.append(max(1, math.ceil((2 * ph + self.sp[k]) / pitch) - 1))
        self.occ: dict[tuple[int, int, int], str] = {}
        self.blocked: set[tuple[int, int, int]] = set()
        self.via_blocked: set[tuple[int, int, int]] = set()   # (k, i, j): via below layer k
        self._obstacles()

    def x(self, i): return self.off + (self.i0 + i) * self.px
    def y(self, j): return self.off + (self.j0 + j) * self.py
    def near_i(self, x): return round((x - self.off) / self.px) - self.i0
    def near_j(self, y): return round((y - self.off) / self.py) - self.j0

    def pad(self, k: int, vd) -> tuple[list[float], int]:
        """Enclosure of routing layer k around a cut of `vd`, long side along the track."""
        u = self.layout._u
        d = self.layout._d
        e_long = d(max(max(vd.enc1), max(vd.enc2), 0.0))
        cw, ch = d(vd.cut_w), d(vd.cut_h)
        w = self.w[k]
        if self.dirs[k] == "v":
            e_long = max(e_long, -(-(w - ch) // 2))       # pad at least as long as the wire is wide
            return [u(max(0, -(-(w - cw) // 2))), u(e_long)], e_long + ch // 2
        e_long = max(e_long, -(-(w - cw) // 2))
        return [u(e_long), u(max(0, -(-(w - ch) // 2)))], e_long + cw // 2

    def _mark(self, region: kdb.Region, halo: int, target: set, k: int):
        if region.is_empty():
            return
        for p in region.sized(halo).merged().each():
            b = p.bbox()
            ia, ib = max(0, self.near_i(b.left) - 1), min(self.ni - 1, self.near_i(b.right) + 1)
            ja, jb = max(0, self.near_j(b.bottom) - 1), min(self.nj - 1, self.near_j(b.top) + 1)
            simple = p.is_box()
            for i in range(ia, ib + 1):
                for j in range(ja, jb + 1):
                    pt = kdb.Point(self.x(i), self.y(j))
                    if (b.contains(pt) if simple else p.inside(pt)):
                        target.add((k, i, j))

    def _obstacles(self):
        lay = self.layout
        regs = lay.regions()
        d = lay._d
        cons: dict[str, kdb.Region] = defaultdict(kdb.Region)
        for c in lay.constraints:
            if c["kind"] == "keepin":
                continue
            box = kdb.Box(*[d(v) for v in c["bbox"]])
            names = lay.pdk.layer_names() if c["layers"] == "all" else c["layers"]
            for n in names:
                cons[n].insert(box)
        # outside a keep-in area is an obstacle on the layers it names
        whole = kdb.Region(kdb.Box(self.x(0) - self.px * 8, self.y(0) - self.py * 8,
                                   self.x(self.ni - 1) + self.px * 8, self.y(self.nj - 1) + self.py * 8))
        for n, allowed in lay.keepin_area().items():
            cons[n].insert(whole - allowed)
        for k, l in enumerate(self.layers):
            vd = self.vias[k]
            ext = max(self.pad(k, vd)[1], self.w[k] // 2)
            self._mark(regs.get(l, kdb.Region()), self.sp[k] + ext, self.blocked, k)
            self._mark(cons[l], ext, self.blocked, k)
            cut = vd.cut_layer
            cs = d(lay.pdk.rule_value("minSpacing", cut, default=vd.cut_space[0]) or 0)
            self._mark(regs.get(cut, kdb.Region()), cs + d(vd.cut_w) // 2, self.via_blocked, k)
            self._mark(cons[cut], d(vd.cut_w) // 2, self.via_blocked, k)

    def free(self, node, net) -> bool:
        k, i, j = node
        if not (0 <= i < self.ni and 0 <= j < self.nj) or node in self.blocked:
            return False
        di, dj = (0, 1) if self.dirs[k] == "v" else (1, 0)
        if self.stride[k] > 1 and ((self.i0 + i) if di == 0 else (self.j0 + j)) % self.stride[k]:
            return False
        for s in range(-self.halo[k], self.halo[k] + 1):
            o = self.occ.get((k, i + s * di, j + s * dj))
            if o is not None and o != net:
                return False
        return True

    def claim(self, node, net):
        self.occ[node] = net


def _access_candidates(grid: _Grid, layout: Layout, inst: dict, pin: str) -> list:
    """All legal via positions from the pin (pin layer) up to routing layer 0:
    [(cost, track, node, (cx, cy), reserved_nodes)], cheapest first."""
    pdk = layout.pdk
    d = layout._d
    vd = grid.vias[0]
    reg = layout.pin_region(inst, pin).get(grid.pin_layer)
    if reg is None or reg.is_empty():
        return []
    cw, ch = d(vd.cut_w), d(vd.cut_h)
    g = max(1, int(round(pdk.mfg_grid / pdk.dbu)))
    vertical = grid.dirs[0] == "v"
    b = reg.bbox()
    # enclosure of the cut by the pin layer as the via definition asks for it
    # (long on two opposite sides, short on the others; either orientation)
    pin_side = vd.enc1 if vd.layer1 == grid.pin_layer else vd.enc2
    e_long, e_short = d(max(pin_side)), d(min(pin_side))
    all_pin_layer = layout.regions().get(grid.pin_layer, kdb.Region())
    own = all_pin_layer.interacting(reg)
    other = all_pin_layer - own
    pw = d(pdk.rule_value("minWidth", grid.pin_layer, default=0.0) or 0.0)
    psp = d(pdk.rule_value("minSpacing", grid.pin_layer, default=0.0) or 0.0)
    base_bad = own.width_check(pw).count() + own.notch_check(psp).count() if pw and psp else 0

    def landing(cut_box: kdb.Box):
        """(penalty, pad box or None): how the pin layer can enclose this cut."""
        if e_long <= 0:
            return 0, None
        shapes = [cut_box.enlarged(e_short, e_long), cut_box.enlarged(e_long, e_short)]
        for sh in shapes:
            if (kdb.Region(sh) - reg).is_empty():
                return 0, None                                  # the pin itself encloses the cut
        for sh in shapes:                                       # add a pad if it breaks nothing
            pad = kdb.Region(sh)
            if psp and not pad.separation_check(other, psp).is_empty():
                continue
            merged = (own + pad).merged()
            if pw and psp and merged.width_check(pw).count() + merged.notch_check(psp).count() > base_bad:
                continue
            return 60, sh
        return 4000, None                                       # last resort: no enclosure
    out = []
    tracks = range(max(0, grid.near_i(b.left) - 1), min(grid.ni, grid.near_i(b.right) + 2)) if vertical else \
        range(max(0, grid.near_j(b.bottom) - 1), min(grid.nj, grid.near_j(b.top) + 2))
    lo, hi = (b.bottom, b.top) if vertical else (b.left, b.right)
    half = (ch if vertical else cw) // 2
    pitch = grid.py if vertical else grid.px
    cross_pitch = grid.px if vertical else grid.py
    max_off = max(0, cross_pitch - grid.w[0] - grid.sp[0]) // g * g
    offsets = [0] + [sgn * o for o in range(g, max_off + 1, g) for sgn in (1, -1)]
    for t, off in ((t, o) for t in tracks for o in offsets):
        if off and any(c[1] == t for c in out):
            continue                    # only leave the track centre when nothing fits on it
        tc = (grid.x(t) if vertical else grid.y(t)) + off
        if (tc - (cw if vertical else ch) // 2) % g:
            continue
        cands = []
        n_lo = (grid.near_j(lo) if vertical else grid.near_i(lo)) - 1
        n_hi = (grid.near_j(hi) if vertical else grid.near_i(hi)) + 1
        for n in range(n_lo, n_hi + 1):
            cands.append(grid.y(n) if vertical else grid.x(n))
        step = max(g, ((hi - lo) // 12) // g * g)
        s = lo + half
        s += (-(s - half)) % g
        while s <= hi - half:
            cands.append(s)
            s += step
        for s in cands:
            if (s - half) % g:
                continue
            cx, cy = (tc, s) if vertical else (s, tc)
            cut = kdb.Region(kdb.Box(cx - cw // 2, cy - ch // 2, cx - cw // 2 + cw, cy - ch // 2 + ch))
            if not (cut - reg).is_empty():
                continue
            penalty, pad = landing(cut.bbox())
            n = grid.near_j(s) if vertical else grid.near_i(s)
            node = (0, t, n) if vertical else (0, n, t)
            if node in grid.via_blocked:
                continue
            nc = grid.y(n) if vertical else grid.x(n)
            reserve = []
            for m in range(n - 2, n + 3):
                mc = grid.y(m) if vertical else grid.x(m)
                if min(abs(mc - s), abs(mc - nc)) < pitch or min(s, nc) <= mc <= max(s, nc):
                    reserve.append((0, t, m) if vertical else (0, m, t))
            out.append((abs(s - nc) + 4 * abs(off) + penalty, t, node, (cx, cy), reserve, pad, penalty >= 4000))
    out.sort(key=lambda c: (c[0], c[1], c[2]))
    return out


def _dijkstra(grid: _Grid, net: str, sources: set, targets: set, via_cost: int = 6, limit: int = 400000):
    dist = {s: 0 for s in sources}
    prev: dict = {}
    pq = [(0, s) for s in sources]
    heapq.heapify(pq)
    nl = len(grid.layers)
    n = 0
    while pq:
        c, node = heapq.heappop(pq)
        if c > dist.get(node, 1e18):
            continue
        if node in targets:
            path = [node]
            while node in prev:
                node = prev[node]
                path.append(node)
            return path
        n += 1
        if n > limit:
            break
        k, i, j = node
        di, dj = (0, 1) if grid.dirs[k] == "v" else (1, 0)
        nbrs = [((k, i + di, j + dj), 1), ((k, i - di, j - dj), 1)]
        if k + 1 < nl and (k + 1, i, j) not in grid.via_blocked:
            nbrs.append(((k + 1, i, j), via_cost))
        if k > 0 and (k, i, j) not in grid.via_blocked:
            nbrs.append(((k - 1, i, j), via_cost))
        for nb, w in nbrs:
            if nb in targets or grid.free(nb, net):
                nc = c + w
                if nc < dist.get(nb, 1e18):
                    dist[nb] = nc
                    prev[nb] = node
                    heapq.heappush(pq, (nc, nb))
    return None


def _emit(grid: _Grid, path: list, net: str) -> list[dict]:
    u = grid.layout._u
    objs = []
    run = [path[0]]
    for a, b in zip(path, path[1:]):
        if a[0] == b[0]:
            run.append(b)
            continue
        objs += _wire(grid, run, net)
        k = max(a[0], b[0])
        vd = grid.vias[k]
        objs.append({"type": "via", "viadef": vd.name, "x": u(grid.x(a[1])), "y": u(grid.y(a[2])), "net": net,
                     "enc1": grid.pad(k - 1, vd)[0], "enc2": grid.pad(k, vd)[0], "by": "router"})
        run = [b]
    objs += _wire(grid, run, net)
    return objs


def _wire(grid: _Grid, run: list, net: str) -> list[dict]:
    if len(run) < 2:
        return []
    u = grid.layout._u
    k = run[0][0]
    h = grid.w[k] // 2
    xs = [grid.x(n[1]) for n in run]
    ys = [grid.y(n[2]) for n in run]
    return [{"type": "rect", "layer": grid.layers[k], "net": net, "by": "router",
             "bbox": [u(min(xs) - h), u(min(ys) - h), u(max(xs) - h + grid.w[k]), u(max(ys) - h + grid.w[k])]}]


def auto_route(layout: Layout, sch: Schematic, nets: list[str] | None = None, rip_up: bool = False,
               add_port_labels: bool = True, max_iterations: int = 8) -> dict:
    if rip_up:
        ids = [o["id"] for o in layout.objects.values() if o.get("by") == "router"
               and (nets is None or o.get("net") in nets or o.get("text") in nets)]
        if ids:
            layout.delete(ids)
    grid = _Grid(layout)
    u = layout._u
    sup = sch.supply_nets()
    all_nets = sch.nets(include_supplies=False)
    port_nets = sch.port_nets()
    todo = [n for n in (nets or sorted(all_nets)) if n not in sup]
    unknown = [n for n in todo if n not in all_nets]
    if unknown:
        raise LayoutError(f"unknown net(s): {unknown}")
    linst = {o["name"]: o for o in layout.instances()}
    labelled = {o["text"] for o in layout.objects.values() if o["type"] == "label"}

    # 1. pin access for every terminal of every net (reserve before routing)
    acc: dict[str, list] = {}
    failed: dict[str, str] = {}
    objs: list[dict] = []
    vd0 = grid.vias[0]
    order = sorted(todo, key=lambda n: (len(all_nets[n]), n))
    pads: dict = {}
    bare_vias: list[str] = []
    pins = []
    for net in order:
        for iname, pin in all_nets[net]:
            if iname in sch.devices:
                failed[net] = f"{iname} is a primitive transistor; route this net by hand"
                break
            if iname not in linst:
                failed[net] = f"instance {iname} is not placed"
                break
            c = _access_candidates(grid, layout, linst[iname], pin)
            pins.append((len({x[1] for x in c}), len(c), net, iname, pin, c))
    # most constrained pins choose first
    for _, _, net, iname, pin, cands in sorted(pins, key=lambda p: p[:5]):
        if net in failed:
            continue
        for _cost, _t, node, xy, reserve, pad, bare in cands:
            if all(grid.free(r, net) for r in reserve):
                for r in reserve:
                    grid.claim(r, net)
                acc.setdefault(net, []).append((node, xy[0], xy[1], f"{iname}.{pin}"))
                if pad is not None:
                    pads[(net, xy)] = pad
                if bare:
                    bare_vias.append(f"{iname}.{pin}")
                break
        else:
            failed[net] = f"no legal via access to {iname}.{pin}"
    for net in order:
        acc.setdefault(net, [])
    # 2. route; nets that fail are moved to the front and everything is retried
    access_failed = dict(failed)
    base_occ = dict(grid.occ)

    def span(n):
        t = acc.get(n) or []
        return (max((x[0][1] for x in t), default=0) - min((x[0][1] for x in t), default=0)
                + max((x[0][2] for x in t), default=0) - min((x[0][2] for x in t), default=0))

    def route_all(order_):
        grid.occ = dict(base_occ)
        objs_, routed_, failed_ = [], [], {}
        for net in order_:
            terms = acc[net]
            if not terms or (len(terms) < 2 and net not in port_nets):
                continue
            net_objs = []
            for node, cx, cy, _ in terms:
                if (net, (cx, cy)) in pads:
                    pb = pads[(net, (cx, cy))]
                    net_objs.append({"type": "rect", "layer": grid.pin_layer, "net": net, "by": "router",
                                     "bbox": [u(pb.left), u(pb.bottom), u(pb.right), u(pb.top)]})
                net_objs.append({"type": "via", "viadef": vd0.name, "x": u(cx), "y": u(cy), "net": net,
                                 "enc1": [0, 0], "enc2": grid.pad(0, vd0)[0], "by": "router"})
                nx, ny = grid.x(node[1]), grid.y(node[2])
                if (nx, ny) != (cx, cy):
                    # stub on the track centre from the (possibly off-grid) via to its grid node
                    h = grid.w[0] // 2
                    ax, ay = (nx, cy) if grid.dirs[0] == "v" else (cx, ny)
                    net_objs.append({"type": "rect", "layer": grid.layers[0], "net": net, "by": "router",
                                     "bbox": [u(min(nx, ax) - h), u(min(ny, ay) - h),
                                              u(max(nx, ax) - h + grid.w[0]), u(max(ny, ay) - h + grid.w[0])]})
            tree = {terms[0][0]}
            rest = sorted(terms[1:], key=lambda t: abs(t[0][1] - terms[0][0][1]) + abs(t[0][2] - terms[0][0][2]))
            claimed, ok = [], True
            for node, *_ in rest:
                if node in tree:
                    continue
                path = _dijkstra(grid, net, {node}, tree)
                if path is None:
                    ok = False
                    failed_[net] = "no path found (congestion or obstacles)"
                    break
                for q in path:
                    if q not in tree:
                        grid.claim(q, net)
                        claimed.append(q)
                    tree.add(q)
                net_objs += _emit(grid, path, net)
            if not ok:
                for q in claimed:
                    grid.occ.pop(q, None)
                continue
            if add_port_labels:
                for pname in port_nets.get(net, []):
                    if pname not in labelled:
                        net_objs.append({"type": "label", "layer": grid.layers[0], "x": u(terms[0][1]),
                                         "y": u(terms[0][2]), "text": pname, "by": "router"})
            objs_ += net_objs
            routed_.append(net)
        return objs_, routed_, failed_

    order = sorted((n for n in order if n not in access_failed), key=lambda n: (span(n), n))
    best = None
    for _ in range(max(1, max_iterations)):
        res = route_all(order)
        if best is None or len(res[2]) < len(best[2]):
            best = res
        if not res[2]:
            break
        bad = [n for n in order if n in res[2]]
        new_order = bad + [n for n in order if n not in res[2]]
        if new_order == order:
            break
        order = new_order
    objs, routed, route_failed = best
    failed = {**access_failed, **route_failed}
    skipped = 0
    for o in objs:
        try:
            layout.add(o, _batch=True)
        except LayoutError:
            skipped += 1
    return {"routed": routed, "n_routed": len(routed), "pin_layer_pads_added": len(pads),
            "pin_vias_without_viadef_enclosure": bare_vias,
            "failed": [{"net": n, "reason": r, "pins": [f"{i}.{p}" for i, p in all_nets[n]]} for n, r in failed.items()],
            "objects_added": len(objs) - skipped, "skipped_due_to_constraints": skipped,
            "layers": grid.layers}
