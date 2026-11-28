"""The stand-in agent command: print the arguments it was given."""

import sys


def main() -> int:
    print("\n".join(sys.argv[1:]))
    return 9
