"""One frozen runtime, three executable names; multiprocessing spawn remains supported."""

import multiprocessing
import os
import sys
from pathlib import Path


def main():
    if "--self-test" in sys.argv:
        import tempfile

        from backend.app.main import create_app
        from backend.app.storage import Storage

        with tempfile.TemporaryDirectory() as folder:
            previous = os.environ.get("LOCALVOICE_HOME")
            os.environ["LOCALVOICE_HOME"] = folder
            try:
                storage = Storage(Path(folder) / "test.db")
                assert len(create_app(storage=storage).routes) >= 20
                storage.close()
            finally:
                if previous is None:
                    os.environ.pop("LOCALVOICE_HOME", None)
                else:
                    os.environ["LOCALVOICE_HOME"] = previous
        return
    name = Path(sys.executable).stem
    if name.lower() == "lovox":
        from backend.app.launcher import main as launch

        launch()
    elif "Backend" in name:
        from backend.app.main import serve

        serve()
    elif "Updater" in name:
        from updater.main import main as update

        update()
    elif "Register" in name:
        import runpy

        from backend.app.config import RESOURCE

        runpy.run_path(str(RESOURCE / "scripts/register_host.py"), run_name="__main__")
    else:
        import runpy

        from backend.app.config import RESOURCE

        runpy.run_path(str(RESOURCE / "native-host/host.py"), run_name="__main__")


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
