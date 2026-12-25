@echo off
setlocal
cd /d "%~dp0"
set "PATH=C:\Qt\Tools\mingw1310_64\bin;%PATH%"
if not exist bin mkdir bin
windres -i resource.rc -o bin\resource.o
if errorlevel 1 exit /b 1
gcc -O2 -Wall -Wextra -municode -mwindows -DUNICODE -D_UNICODE -finput-charset=UTF-8 ^
    -isystem include ^
    -o bin\DSBridgeSetup.exe main.c bin\resource.o ^
    -lcomctl32 -lshlwapi -lbcrypt -lws2_32 -lshell32 -luser32 -lgdi32 -ladvapi32 -lole32 -luuid -ldwmapi
if errorlevel 1 exit /b 1
if not exist bin\WebView2Loader.dll (
    echo ERROR: bin\WebView2Loader.dll not found. Copy it from Microsoft.Web.WebView2 NuGet package.
    exit /b 1
)
echo Build OK: %~dp0bin\DSBridgeSetup.exe
endlocal
