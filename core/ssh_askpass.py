#!/usr/bin/env python3
import os
import sys

def main():
    secret = os.environ.get("BOINC_MON_SSH_SECRET", "")
    if not secret:
        sys.exit(1)
    sys.stdout.write(secret + "\n")
    sys.stdout.flush()

if __name__ == "__main__":
    main()

