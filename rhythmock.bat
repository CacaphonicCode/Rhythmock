@echo off
rem Rhythmock launcher for Windows. Builds or repairs the environment in
rem RhythmockVirtEnv\ when needed, then runs rhythmock. See launcher.py.
rem   rhythmock flow rhythmock\examples\counter4.v --top counter4
rem   rhythmock --test          rhythmock --rebuild
setlocal
where py >nul 2>nul
if %ERRORLEVEL%==0 (
    py -3 "%~dp0launcher.py" %*
) else (
    python "%~dp0launcher.py" %*
)
exit /b %ERRORLEVEL%
