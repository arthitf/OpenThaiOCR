"""จุดเริ่มโปรแกรม Arunlab Merge"""
import multiprocessing
import os
import sys


def main() -> int:
    if "--selftest" in sys.argv or os.environ.get("ARUNLAB_MERGE_SELFTEST"):
        from arunlab_merge.selftest import run
        return run()
    if "--version" in sys.argv:
        from arunlab_merge import __version__
        print(__version__)
        return 0
    from arunlab_merge.gui import run
    return run()


if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
