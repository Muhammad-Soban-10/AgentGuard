# Ensures `backend/` is on sys.path so `from app...` imports resolve when pytest is
# invoked from this directory (pytest's default "prepend" import mode only adds a
# test file's nearest __init__.py-less ancestor; this conftest.py forces that to be
# `backend/` itself, since `backend/tests/` intentionally has no __init__.py).
