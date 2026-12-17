@echo off
setlocal
set "VENV=%LOCALAPPDATA%\zbench-venv"
if not exist "%VENV%\Scripts\python.exe" (
  echo [zbench] creating Python env in "%VENV%" ...
  py -3 -m venv "%VENV%" || goto :fail
  "%VENV%\Scripts\python.exe" -m pip install --disable-pip-version-check --quiet "python-can==4.6.1" "gs-usb==0.3.1" "pyusb" "libusb-package" || goto :fail
)
"%VENV%\Scripts\python.exe" "%~dp0zbench.py" %*
exit /b %errorlevel%
:fail
echo [zbench] setup failed
exit /b 1
