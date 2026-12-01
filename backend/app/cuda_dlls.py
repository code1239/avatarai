"""Make pip-installed NVIDIA DLLs (cuBLAS, cuDNN) visible on Windows.

CTranslate2 loads cublas64_12.dll / cudnn*.dll at runtime; installing the
`nvidia-*-cu12` wheels avoids a system-wide CUDA install.
"""

import glob
import os
import site
import sys


def register() -> None:
    if sys.platform != "win32":
        return
    for sp in site.getsitepackages():
        for d in glob.glob(os.path.join(sp, "nvidia", "*", "bin")):
            os.add_dll_directory(d)
            os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")
