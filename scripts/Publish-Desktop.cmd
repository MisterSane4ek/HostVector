@echo off
setlocal
where dotnet >nul 2>nul
if errorlevel 1 (
  echo Install the .NET 10 SDK from https://dotnet.microsoft.com/download before building.
  exit /b 1
)
dotnet publish "%~dp0..\desktop\HostVector.Desktop\HostVector.Desktop.csproj" -c Release -r win-x64 --self-contained true -o "%~dp0..\dist\win-x64"
if errorlevel 1 exit /b 1
echo Build output: "%~dp0..\dist\win-x64"
