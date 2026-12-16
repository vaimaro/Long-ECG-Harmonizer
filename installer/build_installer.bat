@echo off
REM Builds a Windows Installer package in the repository root: LongECGHarmonizer-<version>-x64.msi
REM Step 1 builds the standalone program (build_exe.bat), step 2 wraps it into an .msi with WiX Toolset 6.
REM One-time setup of WiX (needs no .NET SDK):
REM   winget install --id WiXToolset.WiXCLI --version 6.0.2.0 --exact
REM   (WiX 7 also works but first asks you to accept its EULA: wix eula accept wix7)
REM Work from the repository root; ROOT has no trailing backslash (a trailing \" would escape the closing quote).
cd /d "%~dp0.."
set "ROOT=%CD%"

call "%ROOT%\installer\build_exe.bat" nopause
if errorlevel 1 (echo Program build failed & pause & exit /b 1)

set "WIX="
for /f "delims=" %%w in ('where wix 2^>nul') do if not defined WIX set "WIX=%%w"
if not defined WIX if exist "%ProgramFiles%\WiX Toolset v6.0\bin\wix.exe" set "WIX=%ProgramFiles%\WiX Toolset v6.0\bin\wix.exe"
if not defined WIX (
  echo WiX Toolset not found. Install it with:
  echo   winget install --id WiXToolset.WiXCLI --version 6.0.2.0 --exact
  pause & exit /b 1
)
"%WIX%" extension add -g WixToolset.UI.wixext/6.0.2 >nul

for /f tokens^=2^ delims^=^" %%v in ('findstr /b "__version__" long_ecg_harmonizer\__init__.py') do set "VER=%%v"
set "MSI=LongECGHarmonizer-%VER%-x64.msi"
if exist "%MSI%" del "%MSI%"

"%WIX%" build "%ROOT%\installer\LongECGHarmonizer.wxs" -arch x64 -ext WixToolset.UI.wixext -pdbtype none ^
  -d Version=%VER% -d "AppDir=%ROOT%\dist\LongECGHarmonizer" -d "ProjectDir=%ROOT%" ^
  -o "%ROOT%\%MSI%"
if %errorlevel% neq 0 (echo Installer build failed & pause & exit /b 1)
if not exist "%MSI%" (echo Installer build failed & pause & exit /b 1)
echo Done: %MSI%
if /i not "%~1"=="nopause" pause
