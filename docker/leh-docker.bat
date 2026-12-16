@echo off
REM Long ECG Harmonizer in Docker, opened in your web browser.
REM   leh-docker.bat                 recordings folder = <repository>\data
REM   leh-docker.bat D:\ecg          recordings folder = D:\ecg (listed in the Open dialog; exports go there too)
REM   leh-docker.bat --rebuild       rebuild the image first (after updating the code)
REM   leh-docker.bat --stop          stop the running application
REM Needs Docker Desktop running. Set LEH_PORT to use another port than 5006.
setlocal
REM Repository root, saved before "shift" changes %0
set "ROOT=%~dp0.."

set IMAGE=long-ecg-harmonizer-web:0.7.0
set NAME=long-ecg-harmonizer-web
if "%LEH_PORT%"=="" set LEH_PORT=5006
set REBUILD=
set DATA=

:args
if "%~1"=="" goto argsdone
if /i "%~1"=="--rebuild" (set REBUILD=1) else if /i "%~1"=="--stop" (docker stop %NAME% & exit /b 0) else (set "DATA=%~f1")
shift
goto args
:argsdone
REM Work from the repository root (Dockerfile, data folder); arguments are already resolved.
cd /d "%ROOT%"
if not defined DATA set "DATA=%CD%\data"

docker info >nul 2>&1 || (echo Docker is not running. Start Docker Desktop and try again. & pause & exit /b 1)

if not exist "%DATA%" mkdir "%DATA%"

if defined REBUILD goto build
docker image inspect %IMAGE% >nul 2>&1 && goto run
:build
echo Building the Docker image, this takes a few minutes the first time...
docker build --target web -t %IMAGE% . || (pause & exit /b 1)

:run
REM Replace a container left over from an earlier start.
docker rm -f %NAME% >nul 2>&1
docker run -d --rm --name %NAME% ^
  -p 127.0.0.1:%LEH_PORT%:5006 ^
  -e LEH_ALLOWED_ORIGINS=localhost:%LEH_PORT%,127.0.0.1:%LEH_PORT% ^
  -v "%DATA%:/data" ^
  -v leh-web-settings:/home/leh/.config ^
  -v leh-numba-cache:/home/leh/.cache/numba ^
  %IMAGE% >nul || (pause & exit /b 1)

set "URL=http://localhost:%LEH_PORT%/"
echo Waiting for the application to start...
for /l %%i in (1,1,60) do (
  curl -s -o nul "%URL%" && goto ready
  timeout /t 1 /nobreak >nul
)
echo The application did not start. Container log:
docker logs %NAME%
pause & exit /b 1

:ready
start "" "%URL%"
echo.
echo Long ECG Harmonizer is running at %URL%
echo Recordings folder: %DATA%
echo It keeps running after you close the browser tab. To stop it: docker\leh-docker.bat --stop
endlocal
