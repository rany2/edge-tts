#!/bin/sh
set -ux
find src examples -name '*.py' | xargs pylint
find src examples -name '*.py' | xargs mypy
find tests -name '*.py' | xargs pylint --rcfile=tests/.pylintrc
find tests -name '*.py' | xargs mypy
