; INVENTED technology for rhythmock's tests of parametric cells. No real process
; has these layers, sizes or numbers.
controls(
 techParams( ( dummy 1 ) )
)
layerDefinitions(
 techLayers(
  ( NW 1 NW )
  ( AA 2 AA )
  ( GT 3 GT )
  ( NP 4 NP )
  ( PP 5 PP )
  ( CT 7 CT )
  ( MA 8 MA )
  ( VA 9 VA )
  ( MB 10 MB )
  ( HV 6 HV )
 )
 techPurposes( ( drawing 252 drw ) )
)
layerRules(
 functions(
  ( NW "nwell" 1 )
  ( AA "diffusion" 2 )
  ( GT "poly" 3 )
  ( CT "cut" 4 )
  ( MA "metal" 5 )
  ( VA "cut" 6 )
  ( MB "metal" 7 )
 )
 routingDirections( ( MA "horizontal" ) ( MB "vertical" ) )
 streamLayers(
  ( ("NW" "drawing") 1 0 t )
  ( ("AA" "drawing") 2 0 t )
  ( ("GT" "drawing") 3 0 t )
  ( ("NP" "drawing") 4 0 t )
  ( ("PP" "drawing") 5 0 t )
  ( ("HV" "drawing") 6 0 t )
  ( ("CT" "drawing") 7 0 t )
  ( ("MA" "drawing") 8 0 t )
  ( ("VA" "drawing") 9 0 t )
  ( ("MB" "drawing") 10 0 t )
 )
)
viaDefs(
 standardViaDefs(
  ( MA_MB MA MB ("VA" 0.1 0.1) (1 1 (0.1 0.1)) (0.05 0.05) (0.05 0.05) (0.0 0.0) (0.0 0.0) (0.0 0.0) )
 )
)
constraintGroups(
 ( "foundry" nil
   spacings(
    ( minWidth   "AA" 0.2 )
    ( minSpacing "AA" 0.2 )
    ( minWidth   "GT" 0.15 )
    ( minSpacing "GT" 0.15 )
    ( minWidth   "CT" 0.1 )
    ( minSpacing "CT" 0.1 )
    ( minWidth   "MA" 0.1 )
    ( minSpacing "MA" 0.1 )
    ( minWidth   "MB" 0.1 )
    ( minSpacing "MB" 0.1 )
   )
   orderedSpacings(
    ( minEnclosure "MA" "CT" 0.02 )
    ( minExtension "GT" "AA" 0.1 )
   )
 )
)
