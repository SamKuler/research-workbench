"""Run an experiment script with this skill's project connection profile."""

import argparse
import runpy
import sys
from pathlib import Path

from workbench_config import load_environment


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('script', type=Path)
    parser.add_argument('arguments', nargs=argparse.REMAINDER)
    args = parser.parse_args()
    try:
        load_environment()
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 1
    script = args.script.resolve()
    sys.argv = [str(script), *args.arguments]
    sys.path.insert(0, str(script.parent))
    runpy.run_path(str(script), run_name='__main__')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
