* INVENTED models for rhythmock's tests; no silicon was measured (see README.md)
.model nlv.0 nmos level=54 version=4.5
+ lmin=0.15u lmax=0.25u wmin=0.2u wmax=1.0u
+ toxe=4e-9 vth0=0.3 u0=0.045 rdsw=200 vsat=9e4 k1=0.5
.model nlv.1 nmos level=54 version=4.5
+ lmin=0.15u lmax=0.25u wmin=1.0u wmax=5.0u
+ toxe=4e-9 vth0=0.4 u0=0.045 rdsw=200 vsat=9e4 k1=0.5
.model nlv.2 nmos level=54 version=4.5
+ lmin=0.25u lmax=1.0u wmin=0.2u wmax=1.0u
+ toxe=4e-9 vth0=0.5 u0=0.045 rdsw=200 vsat=9e4 k1=0.5
.model nlv.3 nmos level=54 version=4.5
+ lmin=0.25u lmax=1.0u wmin=1.0u wmax=5.0u
+ toxe=4e-9 vth0=0.6 u0=0.045 rdsw=200 vsat=9e4 k1=0.5
.model plv.0 pmos level=54 version=4.5
+ lmin=0.15u lmax=0.25u wmin=0.2u wmax=1.0u
+ toxe=4e-9 vth0=-0.3 u0=0.012 rdsw=200 vsat=9e4 k1=0.5
.model plv.1 pmos level=54 version=4.5
+ lmin=0.15u lmax=0.25u wmin=1.0u wmax=5.0u
+ toxe=4e-9 vth0=-0.4 u0=0.012 rdsw=200 vsat=9e4 k1=0.5
.model plv.2 pmos level=54 version=4.5
+ lmin=0.25u lmax=1.0u wmin=0.2u wmax=1.0u
+ toxe=4e-9 vth0=-0.5 u0=0.012 rdsw=200 vsat=9e4 k1=0.5
.model plv.3 pmos level=54 version=4.5
+ lmin=0.25u lmax=1.0u wmin=1.0u wmax=5.0u
+ toxe=4e-9 vth0=-0.6 u0=0.012 rdsw=200 vsat=9e4 k1=0.5
.subckt nhv d g s b w=1u l=0.5u as=0 ad=0 ps=0 pd=0
m0 d g s b nhv_in w={w} l={l} as={as} ad={ad} ps={ps} pd={pd}
.model nhv_in.0 nmos level=54 version=4.5
+ lmin=0.5u lmax=2.0u wmin=0.2u wmax=5.0u
+ toxe=4e-9 vth0=0.7 u0=0.04 rdsw=200 vsat=9e4 k1=0.5
.ends nhv
.subckt phv d g s b w=1u l=0.5u as=0 ad=0 ps=0 pd=0
m0 d g s b phv_in w={w} l={l} as={as} ad={ad} ps={ps} pd={pd}
.model phv_in.0 pmos level=54 version=4.5
+ lmin=0.5u lmax=2.0u wmin=0.2u wmax=5.0u
+ toxe=4e-9 vth0=-0.7 u0=0.011 rdsw=200 vsat=9e4 k1=0.5
.ends phv
