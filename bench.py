#!/usr/bin/env python3
import sys

try:
    import resource
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
except ImportError:
    pass

from slicerbench.cli import main

if __name__ == "__main__":
    sys.exit(main())
