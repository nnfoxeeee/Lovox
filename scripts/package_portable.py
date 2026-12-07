"""Package the built distribution without exclusive locks on Windows executables."""

import os
import zipfile
from pathlib import Path

distribution = Path(os.environ.get("LOCALVOICE_BUILD_ROOT", "dist"))
source = distribution / "portable"
target = distribution / "LocalVoice-Portable-x64.zip"
temporary = target.with_suffix(".zip.part")
try:
    with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(source.rglob("*")):
            if path.is_file() and path.name != "native-host.json":
                archive.write(path, path.relative_to(source).as_posix())
    temporary.replace(target)
finally:
    temporary.unlink(missing_ok=True)
print("Portable archive created")
