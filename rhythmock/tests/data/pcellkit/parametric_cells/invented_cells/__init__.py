"""INVENTED parametric transistors for rhythmock's tests, written the way KLayout
kits write theirs: a pya.Library of PCells. Like some real kits' cells, they
silently correct a size that is too small (coerce_parameters_impl), which
rhythmock must notice. No real process has these sizes."""
import pya

print("a kit may print while it loads; that must not disturb anything")

LMIN = {"LV": 0.15, "HV": 0.5}
WMIN = 0.2


class _Fet(pya.PCellDeclarationHelper):
    polarity = "n"

    def __init__(self):
        super().__init__()
        t = self.param("type", self.TypeList, "Device type")
        t.add_choice("thin oxide", "LV")
        t.add_choice("thick oxide", "HV")
        self.param("w", self.TypeDouble, "Width of one finger", default=0.4, unit="um")
        self.param("l", self.TypeDouble, "Length", default=0.15, unit="um")
        self.param("nf", self.TypeInt, "Number of fingers", default=1)
        self.param("gate_strap", self.TypeBoolean, "Gates joined by a strap", default=False)
        self.param("area", self.TypeDouble, "Gate area", readonly=True, unit="um^2", default=0.0)

    def display_text_impl(self):
        return f"{self.polarity}fet(W={self.w},L={self.l},NF={self.nf})"

    def coerce_parameters_impl(self):
        self.l = max(self.l, LMIN.get(self.type or "LV", LMIN["LV"]))
        self.w = max(self.w, WMIN)
        self.nf = max(self.nf, 1)
        self.area = self.w * self.l * self.nf

    def produce_impl(self):
        if self.nf > 40:
            raise RuntimeError("invented cell: too many fingers to draw")
        u = lambda v: int(round(v / self.layout.dbu))
        L = {n: self.layout.layer(g, 0) for n, g in
             (("NW", 1), ("AA", 2), ("GT", 3), ("NP", 4), ("PP", 5), ("HV", 6), ("CT", 7), ("MA", 8))}

        def box(layer, x1, y1, x2, y2):
            self.cell.shapes(L[layer]).insert(pya.Box(u(x1), u(y1), u(x2), u(y2)))

        w, l, nf = self.w, self.l, int(self.nf)
        sd, ct = 0.3, 0.1
        pitch = l + sd
        x_end = nf * pitch + sd
        box("AA", 0, 0, x_end, w)
        box("NP" if self.polarity == "n" else "PP", -0.1, -0.1, x_end + 0.1, w + 0.1)
        if self.polarity == "p":
            box("NW", -0.3, -0.3, x_end + 0.3, w + 0.3)
        if self.type == "HV":
            box("HV", -0.2, -0.2, x_end + 0.2, w + 0.2)
        for k in range(nf + 1):                     # source/drain: a column of contacts under one metal bar
            x = k * pitch + sd / 2
            n = max(1, int((w - 0.1 + 0.1) / 0.2))
            y0 = w / 2 - (n - 1) * 0.1
            for i in range(n):
                y = y0 + i * 0.2
                box("CT", x - ct / 2, y - ct / 2, x + ct / 2, y + ct / 2)
            box("MA", x - 0.07, 0, x + 0.07, w)
        for k in range(nf):                         # gates, each with a contacted pad above
            x = k * pitch + sd + l / 2
            box("GT", x - l / 2, -0.12, x + l / 2, w + 0.3)
            box("GT", x - max(l, 0.15) / 2, w + 0.15, x + max(l, 0.15) / 2, w + 0.35)
            box("CT", x - ct / 2, w + 0.2, x + ct / 2, w + 0.3)
            box("MA", x - 0.07, w + 0.17, x + 0.07, w + 0.33)
        if self.gate_strap and nf > 1:
            box("MA", sd + l / 2, w + 0.18, (nf - 1) * pitch + sd + l / 2, w + 0.32)


class nfet(_Fet):
    polarity = "n"


class pfet(_Fet):
    polarity = "p"


class Invented(pya.Library):
    def __init__(self):
        self.description = "Invented parametric cells"
        self.layout().register_pcell("nfet", nfet())
        self.layout().register_pcell("pfet", pfet())
        self.register("invented")
