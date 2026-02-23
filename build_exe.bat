@echo off
REM ============================================================================
REM Build Script for Scale Keyboard Input
REM Creates a standalone Windows executable that can run on any computer
REM ============================================================================

echo.
echo ========================================
echo  Scale Keyboard Input - Build Script
echo ========================================
echo.

REM Check if Python is installed
python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python is not installed or not in PATH!
    echo Please install Python 3.8+ from https://www.python.org/downloads/
    echo Make sure to check "Add Python to PATH" during installation.
    pause
    exit /b 1
)

echo [OK] Python found:
python --version
echo.

REM Install/Upgrade pip
echo [STEP 1] Upgrading pip...
python -m pip install --upgrade pip --quiet
echo [OK] pip upgraded
echo.

REM Install required packages
echo [STEP 2] Installing required packages...
echo   - pyinstaller
echo   - pyserial
echo   - pystray
echo   - pillow
echo   - keyboard
echo   - pyautogui
echo   - pywin32 (for startup shortcut creation)
echo.

pip install pyinstaller pyserial pystray pillow keyboard pyautogui pywin32 --quiet
if errorlevel 1 (
    echo [ERROR] Failed to install required packages!
    pause
    exit /b 1
)
echo [OK] All packages installed
echo.

REM Clean up old build files
echo [STEP 3] Cleaning up old build files...
if exist "build" rmdir /s /q "build"
if exist "dist" rmdir /s /q "dist"
if exist "*.spec" del /q "*.spec"
echo [OK] Cleanup complete
echo.

REM Build the executable
echo [STEP 4] Building executable...
echo.

REM Check if icon exists
set ICON_PARAM=
if exist "icon.ico" (
    echo [OK] Using icon.ico for the executable
    set ICON_PARAM=--icon=icon.ico
) else (
    echo [INFO] No icon.ico found, using default icon
)

REM Build with PyInstaller
echo Building...
pyinstaller --onefile --windowed %ICON_PARAM% --name "ScaleKeyboardInput" --add-data "icon.ico;." --hidden-import="PIL._tkinter_finder" --hidden-import="pystray._win32" --collect-all pystray --noconfirm scale_keyboard_input.py

if errorlevel 1 (
    echo.
    echo [ERROR] Build failed!
    echo Please check the error messages above.
    pause
    exit /b 1
)

echo.
echo ========================================
echo  BUILD SUCCESSFUL!
echo ========================================
echo.
echo Executable created at: dist\ScaleKeyboardInput.exe
echo.

REM Copy additional files to dist folder
echo [STEP 5] Copying additional files...
if exist "icon.ico" (
    copy /y "icon.ico" "dist\" >nul
    echo [OK] icon.ico copied to dist folder
)

REM Create a portable package folder
if not exist "dist\ScaleKeyboardInput_Portable" mkdir "dist\ScaleKeyboardInput_Portable"
move /y "dist\ScaleKeyboardInput.exe" "dist\ScaleKeyboardInput_Portable\" >nul
if exist "icon.ico" copy /y "icon.ico" "dist\ScaleKeyboardInput_Portable\" >nul
echo [OK] Created portable package folder
echo.

REM Create README for the portable package
echo Creating README.txt...
(
echo Scale Keyboard Input v2.0
echo ========================
echo.
echo A lightweight Windows system tray application that reads weight data 
echo from a serial scale and transmits it as keyboard input.
echo.
echo HOW TO USE:
echo -----------
echo 1. Double-click ScaleKeyboardInput.exe to run
echo 2. Configure your COM port and settings in the dialog
echo 3. Click "Start Application"
echo 4. The app will run in the system tray
echo 5. Right-click the tray icon for options
echo.
echo FEATURES:
echo ---------
echo - Automatic weight detection and transmission
echo - Manual weight transmission via hotkey (default: Ctrl+Alt+W)
echo - Configurable COM port and baud rate
echo - Windows startup option
echo - System tray interface
echo.
echo REQUIREMENTS:
echo -------------
echo - Windows 7 or later
echo - Serial scale connected to a COM port
echo.
echo For support, check the logs folder for diagnostic information.
echo.
echo (c) 2026
) > "dist\ScaleKeyboardInput_Portable\README.txt"
echo [OK] README.txt created
echo.

echo ========================================
echo  BUILD COMPLETE!
echo ========================================
echo.
echo Portable package location:
echo   %cd%\dist\ScaleKeyboardInput_Portable
echo.
echo You can copy the "ScaleKeyboardInput_Portable" folder to any
echo Windows computer and run ScaleKeyboardInput.exe
echo.
echo The executable is standalone and does NOT require Python.
echo.

REM Open the dist folder
echo Opening output folder...
start "" "dist\ScaleKeyboardInput_Portable"

echo.
echo Press any key to exit...
pause >nul