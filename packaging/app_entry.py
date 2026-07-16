"""Entry point for the packaged COIScope.app (PyInstaller).

Keeps user data (settings, database, filing cache) in a stable
per-user location instead of the read-only app bundle.
"""

import os
import sys


def _data_dir() -> str:
    if sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support/COIScope")
    elif os.name == "nt":
        base = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")),
                            "COIScope")
    else:
        base = os.path.expanduser("~/.coiscope")
    os.makedirs(base, exist_ok=True)
    return base


def main() -> None:
    data_dir = _data_dir()
    os.chdir(data_dir)  # config, database and cache live here

    from coiscope.config import Config
    from coiscope.gui import launch

    config = Config.load(data_dir)
    config.cache_dir = os.path.join(data_dir, "edgar_cache")
    launch(config=config, db_path=os.path.join(data_dir, "coiscope.db"))


if __name__ == "__main__":
    main()
