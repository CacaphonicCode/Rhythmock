"""`python -m virtmock ...` runs the same command line as `virtmock ...`.

Useful when the `virtmock` command is not found: the virtual environment is not
activated, or (Windows) pip's Scripts folder is not on PATH.
"""
from .cli import main

if __name__ == "__main__":
    main()
