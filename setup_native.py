# -*- coding: utf-8 -*-
"""编译同步引擎的原生热路径扩展（Windows x64，需要 MSVC Build Tools）。

用法：python setup_native.py build_ext --inplace
产物：sync_native.cp312-win_amd64.pyd（PyInstaller 会随 import 一起打进 exe）
"""
import sys

from setuptools import Extension, setup

import pybind11

if sys.platform == "win32":
    extra = ["/std:c++17", "/O2", "/EHsc", "/utf-8"]
    libraries = ["shell32"]
else:
    extra = ["-O3", "-std=c++17"]
    libraries = []

setup(
    name="sync_native",
    ext_modules=[Extension(
        "sync_native", ["sync_native.cpp"],
        include_dirs=[pybind11.get_include()],
        language="c++",
        extra_compile_args=extra,
        libraries=libraries,
    )],
    script_args=sys.argv[1:],
)
