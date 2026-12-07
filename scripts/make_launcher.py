"""Give the shared bootloader a GUI subsystem for the user-facing launcher only."""

import os
from pathlib import Path

import pefile

path = Path(os.environ.get("LOCALVOICE_BUILD_ROOT", "dist")) / "LocalVoice.Host/Lovox.exe"
with pefile.PE(str(path)) as executable:
    executable.OPTIONAL_HEADER.Subsystem = 2  # IMAGE_SUBSYSTEM_WINDOWS_GUI
    executable.OPTIONAL_HEADER.CheckSum = executable.generate_checksum()
    executable.write(str(path))
