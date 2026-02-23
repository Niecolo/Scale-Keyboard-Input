# Scale Keyboard Input

A lightweight Windows system tray application that reads weight data from a serial scale and transmits it as keyboard input.

![Version](https://img.shields.io/badge/version-2.0-green)
![Platform](https://img.shields.io/badge/platform-Windows-blue)
![License](https://img.shields.io/badge/license-MIT-orange)

## Features

- **Automatic Weight Detection** - Continuously monitors serial port for weight data
- **Auto-Transmission** - Automatically transmits weight to the active application when received
- **Manual Transmission** - Press a hotkey to send the last weight reading
- **System Tray Integration** - Runs quietly in the background with easy access
- **Configurable Settings** - COM port, baud rate, decimal places, transmission delay, and more
- **Windows Startup** - Option to start automatically with Windows
- **Robust Error Handling** - Automatic reconnection, input validation, and error recovery
- **Single Instance** - Prevents multiple instances from running simultaneously
- **Duplicate Suppression** - Filters duplicate weight readings within a configurable threshold
- **Log Rotation** - Automatic log management with rotation

## Installation

### Option 1: Download Pre-built Executable

1. Download the latest release from the [Releases](../../releases) page
2. Extract the ZIP file to your preferred location
3. Run `ScaleKeyboardInput.exe`

### Option 2: Build from Source

#### Prerequisites

- Python 3.8 or higher
- pip (Python package manager)

#### Quick Build

1. Clone the repository:
   ```bash
   git clone https://github.com/yourusername/ScaleKeyboardInput.git
   cd ScaleKeyboardInput
   ```

2. Run the build script:
   ```bash
   build_exe.bat
   ```

The build script will:
- Install all required dependencies
- Create a standalone executable
- Package everything in `dist\ScaleKeyboardInput_Portable`

#### Manual Build

1. Install dependencies:
   ```bash
   pip install pyinstaller pyserial pystray pillow keyboard pyautogui pywin32
   ```

2. Build with PyInstaller:
   ```bash
   pyinstaller --onefile --windowed --icon=icon.ico --name "ScaleKeyboardInput" scale_keyboard_input.py
   ```

## Usage

### First Run

1. Launch `ScaleKeyboardInput.exe`
2. Configure your settings in the dialog:
   - **COM Port**: Select your scale's serial port
   - **Baud Rate**: Match your scale's baud rate (default: 9600)
   - **Decimal Places**: Number of decimal places for weight output
   - **Auto Transmit**: Automatically send weight when received
   - **Transmission Delay**: Delay before auto-transmitting (seconds)
   - **Hotkey**: Key combination for manual weight transmission
   - **Start with Windows**: Launch on Windows startup
   - **Show Notifications**: Display toast notifications
3. Click **Start Application**

### Daily Use

Once running, the application resides in the system tray:

- **Right-click the tray icon** for options:
  - Send Weight - Manually transmit the last weight
  - View Status - See current connection and weight info
  - Configure - View current settings
  - Restart Serial - Reconnect to the scale
  - About - Application information
  - Exit - Close the application

### Hotkey

Press the configured hotkey (default: `Ctrl+Alt+W`) at any time to transmit the last weight reading to the active application.

## Configuration

Configuration is stored in `config.json`:

```json
{
  "com_port": "COM4",
  "baud_rate": 9600,
  "decimal_places": 2,
  "auto_transmit": true,
  "transmission_delay": 1,
  "hotkey": "ctrl+alt+w",
  "start_with_windows": false,
  "show_notifications": true,
  "connection_timeout": 2,
  "max_retries": 3,
  "duplicate_threshold_ms": 500
}
```

| Setting | Description | Default |
|---------|-------------|---------|
| `com_port` | Serial port for scale connection | `COM4` |
| `baud_rate` | Serial communication speed | `9600` |
| `decimal_places` | Decimal places in weight output (0-4) | `2` |
| `auto_transmit` | Auto-send weight when received | `true` |
| `transmission_delay` | Delay before auto-transmit (seconds) | `1` |
| `hotkey` | Hotkey for manual transmission | `ctrl+alt+w` |
| `start_with_windows` | Start with Windows | `false` |
| `show_notifications` | Show toast notifications | `true` |
| `connection_timeout` | Connection timeout (seconds) | `2` |
| `max_retries` | Max reconnection attempts | `3` |
| `duplicate_threshold_ms` | Min time between same weights (ms) | `500` |

## Supported Scale Formats

The application parses multiple weight data formats:

1. **Reversed format** - `=123456` (common in certain scale models)
2. **Decimal format** - `123.45`
3. **Integer format** - `123456` (auto-converts large values from grams)

## Silent Mode

Run with `--silent` flag to skip the configuration dialog and use saved settings:

```bash
ScaleKeyboardInput.exe --silent
```

This is useful for automated startup scenarios.

## Logging

Logs are stored in the `logs` folder:
- `app.log` - Current log file
- Automatic rotation at 1 MB
- Up to 5 backup files retained

Logs are useful for troubleshooting connection issues or unexpected behavior.

## Requirements

- Windows 7 or later
- Serial scale connected via COM port
- Administrator rights (for Windows startup registration)

## Dependencies

- [pyserial](https://pypi.org/project/pyserial/) - Serial port communication
- [pystray](https://pypi.org/project/pystray/) - System tray icons
- [Pillow](https://pypi.org/project/Pillow/) - Image processing
- [keyboard](https://pypi.org/project/keyboard/) - Hotkey and keyboard input
- [pyautogui](https://pypi.org/project/PyAutoGUI/) - GUI automation
- [pywin32](https://pypi.org/project/pywin32/) - Windows API access

## Troubleshooting

### "Port not found"
- Check that your scale is connected
- Verify the COM port in Device Manager
- Try refreshing the port list

### "Access denied"
- Another application may be using the port
- Close other serial applications
- Try reconnecting

### "Port in use"
- Close any other applications using the serial port
- Restart the application

### Weight not transmitting
- Ensure the target application has focus
- Check that auto-transmit is enabled or use the hotkey
- Verify the scale is sending data (check logs)

### Hotkey not working
- Some applications may block global hotkeys
- Try a different hotkey combination
- Run as administrator if needed

## Contributing

Contributions are welcome! Please feel free to submit a Pull Request.

## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

## Acknowledgments

- Built with Python and PyInstaller
- System tray functionality powered by pystray
- Serial communication via pyserial

---

© 2026 Scale Keyboard Input