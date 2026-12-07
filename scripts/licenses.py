"""Collect installed runtime licenses for an auditable binary distribution."""

import importlib.metadata as metadata
import json
import shutil
import sys
from pathlib import Path

from packaging.requirements import Requirement

DIRECT = [
    "fastapi",
    "uvicorn",
    "wsproto",
    "numpy",
    "onnxruntime",
    "soundfile",
    "psutil",
    "python-multipart",
    "cryptography",
    "num2words",
    "httpx",
    "imageio-ffmpeg",
    "tiny-voca-ru",
    "pywebview",
]
seen = set()
rows = []
folder = Path("assets/licenses")
folder.mkdir(parents=True, exist_ok=True)


def visit(name):
    dist = metadata.distribution(name)
    canonical = dist.metadata["Name"].lower().replace("_", "-")
    if canonical in seen:
        return
    seen.add(canonical)
    row = {
        "name": dist.metadata["Name"],
        "version": dist.version,
        # These wheel metadata fields are absent/inaccurate; upstream license texts are preserved.
        "license": {"proxy-tools": "BSD-3-Clause", "clr-loader": "MIT"}.get(canonical)
        or dist.metadata.get("License-Expression")
        or dist.metadata.get("License"),
        "classifiers": [c for c in dist.metadata.get_all("Classifier", []) if c.startswith("License")],
        "project_urls": dist.metadata.get_all("Project-URL", []),
    }
    rows.append(row)
    for file in dist.files or []:
        if (
            any(word in str(file).lower() for word in ["license", "copying", "notice"])
            and dist.locate_file(file).is_file()
            and Path(file).suffix.lower() not in {".py", ".pyc"}
        ):
            target = folder / canonical / str(file).replace("/", "_").replace("\\", "_")
            target.parent.mkdir(exist_ok=True)
            shutil.copyfile(dist.locate_file(file), target)
    for raw in dist.requires or []:
        req = Requirement(raw)
        if req.marker is None or req.marker.evaluate({"extra": ""}):
            visit(req.name)


for name in DIRECT:
    visit(name)
# The bundled interpreter/bootloader and JavaScript runtime code also require notices.
python_license = Path(sys.base_prefix) / "LICENSE.txt"
(folder / "cpython").mkdir(exist_ok=True)
shutil.copyfile(python_license, folder / "cpython/LICENSE.txt")
bootloader = metadata.distribution("pyinstaller")
for file in bootloader.files or []:
    if str(file).endswith("licenses/COPYING.txt"):
        (folder / "pyinstaller").mkdir(exist_ok=True)
        shutil.copyfile(bootloader.locate_file(file), folder / "pyinstaller/COPYING.txt")
npm_packages = ["vue", "pinia", "lucide-vue-next", "vite", "esbuild"]
npm_packages += [
    "@vue/" + name
    for name in (
        "shared",
        "reactivity",
        "runtime-core",
        "runtime-dom",
        "compiler-core",
        "compiler-dom",
        "compiler-sfc",
    )
]
for name in npm_packages:
    package = Path("frontend/node_modules") / name
    for license_path in package.glob("LICENSE*"):
        if license_path.is_file():
            target = folder / "javascript" / name.replace("/", "_").replace("@", "")
            target.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(license_path, target / license_path.name)
Path("requirements-runtime.lock").write_text(
    "\n".join(f"{r['name']}=={r['version']}" for r in sorted(rows, key=lambda r: r["name"].lower())) + "\n",
    encoding="utf-8",
)
(folder / "python-packages.json").write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
print(f"Collected metadata and license texts for {len(rows)} runtime packages")
