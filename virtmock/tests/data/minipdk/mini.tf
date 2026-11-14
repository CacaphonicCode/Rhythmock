; Hand-written miniature technology file used only by the test-suite.
; It exercises tech-file constructs that the FreePDK45 file does not use
; (streamLayers, mfgGridResolution, minArea, minExtension, spacing tables ...).
controls(
 techParams(
  ( dummy 1 )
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
 )
)
viaDefs(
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
physicalRules(
 mfgGridResolution(
  ( 0.01 )
 )
)
