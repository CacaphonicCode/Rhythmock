; Hand-written miniature technology file used only by the test-suite.
; It exercises tech-file constructs that the FreePDK45 file does not use
; (streamLayers, mfgGridResolution, minArea, minExtension, spacing tables ...).
controls(
 techParams(
  ( dummy 1 )
  ( wmin 0.1 )
 )
)
layerDefinitions(
 techLayers(
  ( OD   1  OD )
  ( PO   2  PO )
  ( CO   3  CO )
  ( M1   4  M1 )
  ( V1   5  V1 )
  ( M2   6  M2 )
 )
 techPurposes(
  ( drawing 252 drw )
  ( hv 101 hv )
 )
)
layerRules(
 functions(
  ( OD "ndiff" 1 )
  ( PO "poly"  2 )
  ( CO "cut"   3 )
  ( M1 "metal" 4 )
  ( V1 "cut"   5 )
  ( M2 "metal" 6 )
 )
 routingDirections(
  ( M1 "horizontal" )
  ( M2 "vertical" )
 )
 streamLayers(
  ( ("OD" "drawing") 1 0 t )
  ( ("PO" "drawing") 2 0 t )
  ( ("CO" "drawing") 3 0 t )
  ( ("M1" "drawing") 4 0 t )
  ( ("V1" "drawing") 5 0 t )
  ( ("M2" "drawing") 6 0 t )
  ( ("M1" "hv") 4 1 t )
 )
)
viaDefs(
 customViaDefs(
  ( M1_M2_ring "someLib" "ringVia" "layout" "M1" "M2" 1.5 )
 )
 standardViaDefs(
  ( M1_M2 M1 M2 ("V1" 0.1 0.1) (1 1 (0.1 0.1)) (0.05 0.02) (0.02 0.05) (0.0 0.0) (0.0 0.0) (0.0 0.0) )
 )
)
constraintGroups(
 ( "foundry" nil
   spacings(
    ( minWidth   "M1" 0.1 )
    ( minSpacing "M1" 0.1 )
    ( minArea    "M1" 0.05 )
    ( minWidth   "M2" 0.1 )
    ( minSpacing "M2" 0.1 )
    ( maxWidth   "M2" 2.0 )
    ( minEnclosedArea "M2" 0.2 )
    ( minWidth   "PO" 0.06 )
    ( minSpacing "OD" "PO" 0.05 'ref "PO.S.2" )
    ( minNumCut  "V1" 2 )
    ( minWidth   ("V1" "drawing") 0.1 )
   )
   orderedSpacings(
    ( minEnclosure "M1" "V1" 0.02 )
    ( minExtension "PO" "OD" 0.1 )
   )
   spacingTables(
    ( minSpacing "M1"
      (( "width" nil nil ) 0.1 )
      ( 0.0 0.1  0.5 0.3 )
    )
   )
 )
 ( "other" nil
   spacings(
    ( minWidth "M1" 5.0 )
   )
 )
)
; ---- groups below exercise constraint kinds one at a time (selected by the tests) ----
constraintGroups(
 ( "g_ext" nil
   orderedSpacings(
    ( minExtensionDistance "M2" "V1" 0.03 )
    ( minExtensionDistance "PO" "OD" 'vertical 0.1 'ref "PO.EX.1" )
    ( minExtensionDistance "M1" "CO" 0.02 'coincidentAllowed )
    ( minOppExtension "M1" "V1" (0.0 0.05) )
   )
 )
 ( "g_via" nil
   spacings(
    ( viaSpacing "V1" 'numCuts 3 'distance 0.25 0.2 'description "three or more neighbours" )
    ( minSpacing "V1" 0.1 )
    ( viaSpacing "CO" 'cutClass 0.1 'numCuts 2 'distance 0.3 0.2 )
   )
 )
 ( "g_lpp" nil
   spacings(
    ( minSameNetSpacing ("M1" "hv") 0.3 )
    ( minSameNetSpacing ("M1" "drawing") ("M1" "hv") 0.2 )
    ( minWidth ("M1" "hv") 0.4 )
   )
 )
 ( "g_stub" nil
   spacingTables(
    ( minStubInfluenceSpacing "M2"
      (( "width" nil nil "distance" nil nil ))
      ( (0.5 0.4) 0.3 )
    )
   )
 )
 ( "g_prec" nil
   spacings(
    ( minWidth "M1" 0.1 )
    ( minWidth "M1" 0.5 )
    ( minWidth "M2" techParam("wmin") )
   )
 )
 ( "g_and" nil nil 'and
   spacings(
    ( minWidth "M1" 0.1 )
    ( minWidth "M1" 0.5 )
   )
 )
 ( "g_or" nil nil 'or
   spacings(
    ( minWidth "M1" 0.1 )
   )
 )
 ( "g_ant" nil
   antennaModels(
    ( "default"
      antenna(
       ( areaRatio "M1" 50.0 )
       ( diffAreaRatio "M1" ((0.0 50.0) (1.0 200.0)) )
      )
      cumulativeMetalAntenna(
       ( areaRatio 80.0 )
      )
      cumulativeViaAntenna(
       ( areaRatio 20.0 )
      )
    )
   )
 )
)
physicalRules(
 mfgGridResolution(
  ( 0.01 )
 )
)
