import shutil
import sys

import pytest

HAS = {
    "wsl": shutil.which("wslpath") is not None,
    "windows": sys.platform == "win32" or shutil.which("uv.exe") is not None,
}


def pytest_collection_modifyitems(items):
    for item in items:
        for need, here in HAS.items():
            if item.get_closest_marker(need) and not here:
                item.add_marker(pytest.mark.skip(reason=f"needs {need}"))
