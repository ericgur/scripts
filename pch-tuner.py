#!/usr/bin/env python3
#
# Usage: The idea is that this script can be edited by hand for the project you work on
#   There's no 'one fits all' solution for this
#
# You might need to adapt the following vars for your project:
#   - ITERATIONS
#   - PCH_FILENAME
#   - EXTRA_CMAKE_ARGS
#
# Note: The actual tests which are being run can be controlled by toggling (uncomment/comment)
# the functions at the end of this file.


import multiprocessing
import os
import os.path
import shutil
import re
import subprocess
import time
import argparse
from collections import defaultdict
from typing import Generator

# BEGIN: Constants

ROOT = os.getcwd()
BUILDROOT = os.path.join(ROOT, "build")
ITERATIONS = 1
FOR_REAL = True
SYS_HEADER_REGEX = re.compile(r"^#include *<(.*/)?(?P<header>[\w.]+)>")
USER_HEADER_REGEX = re.compile(r'^#include *\"(.*/)?(?P<header>[\w.]+)\"')

PCH_FILENAME = "pch.h"
EXTRA_CMAKE_ARGS = ["-DUSE_PRECOMPILED_HEADERS=OFF"]

# END: Constants

CURRENT_TIMING_FILE: str = ''


def find_files_by_regex(directory: str, pattern: str | re.Pattern[str], ignore_hidden: bool = True) -> Generator[str]:
    """
    Searches for files in a given directory whose names match a regular expression pattern.

    Args:
        directory (str): The path to the directory to search.
        pattern (str): The regular expression pattern to match filenames against.
        ignore_hidden (bool, optional): Whether to ignore hidden files.

    Returns:
        list: A list of filenames that match the pattern.
    """
    # Compile the regex pattern for efficiency
    if isinstance(pattern, str):
        regex = re.compile(pattern)
    else:
        regex = pattern

    try:
        for filename in os.listdir(directory):
            if ignore_hidden and filename.startswith('.'):
                continue

            path = os.path.join(directory, filename)
            if os.path.isdir(path):
                yield from find_files_by_regex(path, regex)
            elif regex.search(filename) is not None:
                yield path

    except FileNotFoundError:
        print(f"Error: Directory '{directory}' not found.")
    except Exception as e:
        print(f"An error occurred: {e}")


def run_command(cmd: list[str]) -> bool:
    print(f"Executing: {' '.join(cmd)}")
    if FOR_REAL:
        process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
        stdout, stderr = process.communicate()
        if process.returncode != 0:
            print(f"Error: Process returned {process.returncode}!")
            print("stdout:\n\n")
            print(stdout)
            print("stderr:\n\n")
            print(stderr)

        return process.returncode == 0
    return True


def nuke_build_dir():
    if FOR_REAL:
        if os.path.exists(BUILDROOT):
            shutil.rmtree(BUILDROOT)
        os.mkdir(BUILDROOT)


def run_cmake(clang, ninja, define=None):
    command = ["cmake"]

    if clang:
        command = command + ["-DCMAKE_C_COMPILER=clang", "-DCMAKE_CXX_COMPILER=clang++"]
    else:
        command = command + ["-DCMAKE_C_COMPILER=gcc", "-DCMAKE_CXX_COMPILER=g++"]
    if ninja:
        command = command + ["-G", "Ninja"]

    if define:
        command = command + ["-DCMAKE_CXX_FLAGS=-D" + define]

    command = command + EXTRA_CMAKE_ARGS + [".."]
    return run_command(command)


def compile_target(ninja):
    os.environ["MAKEFLAGS"] = f"-j{multiprocessing.cpu_count()}"
    command = ["make", "-j", f"{multiprocessing.cpu_count()}"]
    if ninja:
        command = ["ninja"]
    return run_command(command)


def set_output_file(filename):
    global CURRENT_TIMING_FILE
    CURRENT_TIMING_FILE = os.path.join(ROOT, filename)
    write_header()


def write_header():
    with open(CURRENT_TIMING_FILE, "w") as f:
        f.write("compiler,build system,ccache on,stage,time\n")


def add_output_line(clang, ninja, step, delta_time):
    with open(CURRENT_TIMING_FILE, "a+") as f:
        ccache_on = "ccache" in os.environ["PATH"]
        f.write("%s,%s,%s,%s,%s\n" % ("clang" if clang else "gcc", "ninja" if ninja else "make", "yes" if ccache_on else "no", step, int(round(delta_time))))


def make_clean(ninja):
    return run_command(["ninja" if ninja else "make", "clean"])


def time_and_write(clang, ninja, step):
    start = time.time()
    success = compile_target(ninja)
    end = time.time()
    add_output_line(clang, ninja, step, (end - start) if success else -1)


def one_go_with_compiler_and_build_system(clang, ninja):
    nuke_build_dir()
    os.makedirs(BUILDROOT, exist_ok=True)
    os.chdir(BUILDROOT)

    run_cmake(clang=clang, ninja=ninja)
    time_and_write(clang, ninja, "full build")

    # rebuild after make clean
    make_clean(ninja)
    time_and_write(clang, ninja, "clean build")


def compile_and_build_system_test():
    set_output_file("compilerAndBuild.csv")
    for i in range(ITERATIONS):
        print("compileAndBuildSystemTest------> Round %d of %d" % (i+1, ITERATIONS))
        for ninja in [0, 1]:
            for clang in [0, 1]:
                one_go_with_compiler_and_build_system(clang=clang, ninja=ninja)


def run_pch_permutation(headers):
    for index in range(len(headers)+1):
        sub_list = headers[:index]
        if FOR_REAL:
            with open(os.path.join(ROOT, PCH_FILENAME), "w") as f:
                for x in sub_list:
                    f.write("#include <%s>\n" % x)

        print(f"pchTest------> Using headers in PCH: {sub_list}")

        nuke_build_dir()
        os.makedirs(BUILDROOT, exist_ok=True)
        os.chdir(BUILDROOT)
        run_cmake(clang=1, ninja=1)
        compile_target(ninja=1)
        for i in range(ITERATIONS):
            print("pchTest------> Round %d of %d" % (index*ITERATIONS + i+1, ITERATIONS*len(headers)+1))
            make_clean(ninja=1)
            time_and_write(clang=1, ninja=1, step="/" + "/".join(sub_list))


def pch_test():
    set_output_file("PCH.csv")
    # run_pch_permutation(["QtCore", "QtGui", "QtWidgets", "chrono", "cmath", "optional", "mutex", "array", "vector", "numeric", "algorithm"])
    run_pch_permutation(["QtCore", "QtGui", "QtWidgets"])


def count_includes(filename, hist: defaultdict):
    with open(filename) as fp:
        for line in fp:
            if match := SYS_HEADER_REGEX.match(line):
                name = match['header']
                hist[name] += 1


def find_headers(filename, sys_header_dict, user_header_dict, ignore=("pch.h","stdafx.h")):
    basename = os.path.basename(filename)
    with open(filename) as fp:
        for line in fp:
            if match := SYS_HEADER_REGEX.match(line):
                name = match['header']
                if name not in ignore:
                    sys_header_dict[basename].add(name)
            elif match := USER_HEADER_REGEX.match(line):
                name = match['header']
                if name not in ignore:
                    user_header_dict[basename].add(name)


def is_cpp_source(name: str):
    return name.endswith(".cpp") or name.endswith(".c")


def find_system_includes(ignore_external: bool = True) -> list[str]:
    sys_header_hist = defaultdict(int)
    sys_header_dict = defaultdict(set)
    user_header_dict = defaultdict(set)

    src_file_pattern = r'.*\w+\.(?:h|hpp|c|cpp)$'
    for filename in find_files_by_regex(ROOT, src_file_pattern):
        if ignore_external:
            filename_lower = filename.lower()
            if "3rdparty" in filename_lower or "prefix" in filename_lower or "external" in filename_lower:
                continue

        find_headers(filename, sys_header_dict, user_header_dict)

    # Step #1
    # move non-system headers to the user header dict, keeping only external includes in sys_header_dict
    delete_list = []
    for src, headers in sys_header_dict.items():
        sys_headers = set()
        for header in headers:
            # if a header is a user source/header file, move it to the user dict
            if header in sys_header_dict or header in user_header_dict:
                user_header_dict[src].add(header)
            else:
                sys_headers.add(header)

        sys_header_dict[src] = sys_headers
        if not sys_headers:
            delete_list.append(src)

    for src in delete_list:
        del sys_header_dict[src]

    # Step #2
    # do multiple passes on the user_header_dict, converting the user includes to system includes
    while user_header_dict:
        delete_list = []
        # print(f"user_header_dict is size {len(user_header_dict)}")
        for src, headers in user_header_dict.items():
            sys_headers = set()
            user_headers = set()
            for header in headers:
                # ignore including of c/cpp files.
                if is_cpp_source(header):
                    continue

                if header in sys_header_dict:
                    for h in sys_header_dict[header]:
                        if h in sys_header_dict or h in user_header_dict:
                            user_headers.add(h)
                        else:
                            sys_headers.add(h)
                else:
                    user_headers.add(header)

            if sys_headers:
                sys_header_dict[src] |= sys_headers

            user_header_dict[src].clear()
            for header in user_headers:
                # make sure this is part of the project sources, if not, just ignore it
                if header in user_header_dict or header in sys_header_dict:
                    user_header_dict[src].add(header)

            if len(user_header_dict[src]) == 0:
                delete_list.append(src)

        for src in delete_list:
            del user_header_dict[src]

    # step #3
    # create system header histogram
    for src, headers in sys_header_dict.items():
        # histogram is not created for headers as their includes are already in the source file
        if not is_cpp_source(src):
            continue

        # histogram
        for header in headers:
            sys_header_hist[header] += 1


    file_list = sorted(sys_header_hist.items(), key=lambda x: x[1], reverse=True)
    out_file = "Most-Used-Includes.csv"
    with open(out_file, "w") as f:
        for key, count in file_list:
            f.write(f"{key}, {count}\n")
    print(f'findSystemIncludes: Generated {out_file}')
    return [key for (key, count) in file_list]


def pch_most_used_test():
    set_output_file("PCH-most-used.csv")

    nuke_build_dir()
    os.chdir(BUILDROOT)

    # We need to build it all first, so we get all the ui_* files into existence
    run_cmake(clang=1, ninja=1)
    compile_target(ninja=1)
    file_list = find_system_includes()

    steps = len(file_list)
    for stage in range(steps):
        with open(os.path.join(ROOT, PCH_FILENAME), "w") as f:
            for i in range(stage):
                f.write("#include<%s>\n" % file_list[i])

        run_cmake(clang=1, ninja=1)
        compile_target(ninja=1)
        for i in range(ITERATIONS):
            print("pchMostUsedTest------> Round %d of %d" % (stage*ITERATIONS + i+1, ITERATIONS*steps))
            make_clean(ninja=1)
            time_and_write(clang=1, ninja=1, step="%d" % stage)


def main():
    parser = argparse.ArgumentParser("find headers in a project")
    parser.add_argument('input', type=str, default=os.getcwd(), help='Project root directory')
    parser.add_argument('--find-system-includes', action='store_true', help='Run the findSystemIncludes test')
    args = parser.parse_args()

    global ROOT, BUILDROOT, ITERATIONS, FOR_REAL, PCH_FILENAME, EXTRA_CMAKE_ARGS
    ROOT = args.input
    BUILDROOT = os.path.join(ROOT, "build")
    # disable ccache
    os.environ['CCACHE_DISABLE'] = '1'

    if args.find_system_includes:
        find_system_includes()

    # compile_and_build_system_test()
    # pch_test()
    # pch_most_used_test()


if __name__ == '__main__':
    main()
