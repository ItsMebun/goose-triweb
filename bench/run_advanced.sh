#!/bin/sh
# SPDX-License-Identifier: MIT
# Convenience wrapper for the offline advanced benchmark suite.
# Usage: ./bench/run_advanced.sh [--quick|--full] [--sections ...] [--output PATH]
set -eu
cd "$(dirname "$0")/.."
exec python3 bench/bench_suite.py "$@"
