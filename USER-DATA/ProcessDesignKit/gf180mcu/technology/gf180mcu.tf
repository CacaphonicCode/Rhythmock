; GF180MCU technology for rhythmock, written by hand (2026-11-25) because the kit
; is published for KLayout and Magic, not as a Virtuoso technology file.
;
; Layer numbers: the kit's KLayout rule deck, design_rules/gf180mcu.drc
; ("polygons(22, 0)" ...). Rule values: the same deck, each from the rule named
; in the comment (its description states the value, or its code does where the
; description has none). Only rules this file's language can say and rhythmock
; checks are here; the kit's deck checks all of them (pdk.toml [[drc.decks]]).
; Metal stack: option C of the kit's runner (5 metal layers, 9K top metal,
; MIM option B), the one pdk.toml passes to the deck.
; 3.3 V devices; the 5 V / 6 V rules (inside Dualgate) are left to the deck.
controls(
 techParams( ( dummy 1 ) )
)
layerDefinitions(
 techPurposes(
  ( drawing  252 drw )
  ( label    237 lbl )
  ( boundary 236 bnd )
 )
 techLayers(
  ( PR_bndry  0  PRb )
  ( DNWELL    12 DNW )
  ( Nwell     21 NW )
  ( LVPWELL   204 LVP )
  ( COMP      22 CO )
  ( Poly2     30 PO )
  ( Nplus     32 NP )
  ( Pplus     31 PP )
  ( Dualgate  55 DG )
  ( V5_XTOR   112 V5 )
  ( SAB       49 SAB )
  ( RES_MK    110 RES )
  ( CAP_MK    117 CAP )
  ( MOS_CAP_MK 166 MCP )
  ( DIODE_MK  115 DIO )
  ( Contact   33 CT )
  ( Metal1    34 M1 )
  ( Via1      35 V1 )
  ( Metal2    36 M2 )
  ( Via2      38 V2 )
  ( Metal3    42 M3 )
  ( Via3      40 V3 )
  ( Metal4    46 M4 )
  ( Via4      41 V4 )
  ( Metal5    81 M5 )
  ( Via5      82 V5c )
  ( MetalTop  53 MT )
 )
)
layerRules(
 functions(
  ( Nwell    "nwell"     1 )
  ( Nplus    "nplus"     14 )
  ( Pplus    "pplus"     15 )
  ( Dualgate "recognition" 16 )
  ( COMP     "diffusion" 2 )
  ( Poly2    "poly"      3 )
  ( Contact  "cut"       4 )
  ( Metal1   "metal"     5 )
  ( Via1     "cut"       6 )
  ( Metal2   "metal"     7 )
  ( Via2     "cut"       8 )
  ( Metal3   "metal"     9 )
  ( Via3     "cut"       10 )
  ( Metal4   "metal"     11 )
  ( Via4     "cut"       12 )
  ( Metal5   "metal"     13 )
 )
 routingDirections(
  ( Metal1 "horizontal" ) ( Metal2 "vertical" ) ( Metal3 "horizontal" )
  ( Metal4 "vertical" ) ( Metal5 "horizontal" )
 )
 streamLayers(
  ( ("PR_bndry" "drawing") 0 0 t )
  ( ("DNWELL" "drawing") 12 0 t )
  ( ("Nwell" "drawing") 21 0 t )
  ( ("LVPWELL" "drawing") 204 0 t )
  ( ("COMP" "drawing") 22 0 t )
  ( ("COMP" "label") 22 10 t )
  ( ("Poly2" "drawing") 30 0 t )
  ( ("Poly2" "label") 30 10 t )
  ( ("Nplus" "drawing") 32 0 t )
  ( ("Pplus" "drawing") 31 0 t )
  ( ("Dualgate" "drawing") 55 0 t )
  ( ("V5_XTOR" "drawing") 112 1 t )
  ( ("SAB" "drawing") 49 0 t )
  ( ("RES_MK" "drawing") 110 5 t )
  ( ("CAP_MK" "drawing") 117 5 t )
  ( ("MOS_CAP_MK" "drawing") 166 5 t )
  ( ("DIODE_MK" "drawing") 115 5 t )
  ( ("Contact" "drawing") 33 0 t )
  ( ("Metal1" "drawing") 34 0 t )
  ( ("Metal1" "label") 34 10 t )
  ( ("Via1" "drawing") 35 0 t )
  ( ("Metal2" "drawing") 36 0 t )
  ( ("Metal2" "label") 36 10 t )
  ( ("Via2" "drawing") 38 0 t )
  ( ("Metal3" "drawing") 42 0 t )
  ( ("Metal3" "label") 42 10 t )
  ( ("Via3" "drawing") 40 0 t )
  ( ("Metal4" "drawing") 46 0 t )
  ( ("Metal4" "label") 46 10 t )
  ( ("Via4" "drawing") 41 0 t )
  ( ("Metal5" "drawing") 81 0 t )
  ( ("Metal5" "label") 81 10 t )
  ( ("Via5" "drawing") 82 0 t )
  ( ("MetalTop" "drawing") 53 0 t )
  ( ("MetalTop" "label") 53 10 t )
 )
)
viaDefs(
 standardViaDefs(
  ; metal over via 0.06 on all sides: wide enough (0.38) that the end-of-line rules
  ; V*.3c / V*.4b (< 0.34 um wide) do not apply
  ( M1_M2 Metal1 Metal2 ("Via1" 0.26 0.26) (1 1 (0.26 0.26)) (0.06 0.06) (0.06 0.06) (0.0 0.0) (0.0 0.0) (0.0 0.0) )
  ( M2_M3 Metal2 Metal3 ("Via2" 0.26 0.26) (1 1 (0.26 0.26)) (0.06 0.06) (0.06 0.06) (0.0 0.0) (0.0 0.0) (0.0 0.0) )
  ( M3_M4 Metal3 Metal4 ("Via3" 0.26 0.26) (1 1 (0.26 0.26)) (0.06 0.06) (0.06 0.06) (0.0 0.0) (0.0 0.0) (0.0 0.0) )
  ( M4_M5 Metal4 Metal5 ("Via4" 0.26 0.26) (1 1 (0.26 0.26)) (0.06 0.06) (0.06 0.06) (0.0 0.0) (0.0 0.0) (0.0 0.0) )
 )
)
constraintGroups(
 ( "foundry" nil
   spacings(
    ( minWidth   "COMP"     0.22 )      ; DF.1a_3.3V
    ( minSpacing "COMP"     0.28 )      ; DF.3a_3.3V
    ( minArea    "COMP"     0.2025 )    ; DF.9_3.3V
    ( minWidth   "Poly2"    0.18 )      ; PL.1_3.3V
    ( minSpacing "Poly2"    0.24 )      ; PL.3a_3.3V
    ( minWidth   "Nwell"    0.86 )      ; NW.1a_3.3V
    ( minSameNetSpacing "Nwell" 0.6 )   ; NW.2a_3.3V
    ( minSpacing "Nwell"    1.4 )       ; NW.2b_3.3V
    ( minWidth   "Nplus"    0.4 )       ; NP.1
    ( minSpacing "Nplus"    0.4 )       ; NP.2
    ( minArea    "Nplus"    0.35 )      ; NP.8a
    ( minWidth   "Pplus"    0.4 )       ; PP.1
    ( minSpacing "Pplus"    0.4 )       ; PP.2
    ( minArea    "Pplus"    0.35 )      ; PP.8a
    ( minWidth   "Dualgate" 0.7 )       ; DV.5
    ( minSpacing "Dualgate" 0.44 )      ; DV.2
    ( minWidth   "Contact"  0.22 )      ; CO.1 (min and max)
    ( maxWidth   "Contact"  0.22 )      ; CO.1
    ( minSpacing "Contact"  0.25 )      ; CO.2a
    ( minWidth   "Metal1"   0.23 )      ; M1.1
    ( minSpacing "Metal1"   0.23 )      ; M1.2a
    ( minArea    "Metal1"   0.1444 )    ; M1.3
    ( minWidth   "Via1"     0.26 )      ; V1.1 (min and max)
    ( maxWidth   "Via1"     0.26 )      ; V1.1
    ( minSpacing "Via1"     0.26 )      ; V1.2a
    ( minWidth   "Metal2"   0.28 )      ; M2.1
    ( minSpacing "Metal2"   0.28 )      ; M2.2a
    ( minArea    "Metal2"   0.1444 )    ; M2.3
    ( minWidth   "Via2"     0.26 )      ; V2.1
    ( maxWidth   "Via2"     0.26 )      ; V2.1
    ( minSpacing "Via2"     0.26 )      ; V2.2a
    ( minWidth   "Metal3"   0.28 )      ; M3.1
    ( minSpacing "Metal3"   0.28 )      ; M3.2a
    ( minArea    "Metal3"   0.1444 )    ; M3.3
    ( minWidth   "Via3"     0.26 )      ; V3.1
    ( maxWidth   "Via3"     0.26 )      ; V3.1
    ( minSpacing "Via3"     0.26 )      ; V3.2a
    ( minWidth   "Metal4"   0.28 )      ; M4.1
    ( minSpacing "Metal4"   0.28 )      ; M4.2a
    ( minArea    "Metal4"   0.1444 )    ; M4.3
    ( minWidth   "Via4"     0.26 )      ; V4.1
    ( maxWidth   "Via4"     0.26 )      ; V4.1
    ( minSpacing "Via4"     0.26 )      ; V4.2a
    ( minWidth   "Metal5"   0.28 )      ; M5.1
    ( minSpacing "Metal5"   0.28 )      ; M5.2a
    ( minArea    "Metal5"   0.1444 )    ; M5.3
   )
   orderedSpacings(
    ( minEnclosure "COMP"   "Contact" 0.07 )   ; CO.4
    ( minEnclosure "Poly2"  "Contact" 0.07 )   ; CO.3
    ( minEnclosure "Metal1" "Contact" 0.005 )  ; CO.6 (code: 0.005)
    ( minEnclosure "Metal1" "Via1"    0.0 )    ; V1.3a (code: inside)
    ( minEnclosure "Metal2" "Via1"    0.01 )   ; V1.4a (code: 0.01)
    ( minEnclosure "Metal2" "Via2"    0.01 )   ; V2.3b
    ( minEnclosure "Metal3" "Via2"    0.01 )   ; V2.4a
    ( minEnclosure "Metal3" "Via3"    0.01 )   ; V3.3b
    ( minEnclosure "Metal4" "Via3"    0.01 )   ; V3.4a
    ( minEnclosure "Metal4" "Via4"    0.01 )   ; V4.3b
    ( minEnclosure "Metal5" "Via4"    0.01 )   ; V4.4a
    ( minEnclosure "Nwell"  "COMP"    0.12 )   ; DF.4d_3.3V (n-type taps; p-type devices need 0.43, DF.4c, checked by the deck)
    ( minExtension "Poly2"  "COMP"    0.22 )   ; PL.4_3.3V (gate end cap)
   )
 )
)
