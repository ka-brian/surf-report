#!/bin/zsh
cd "$(dirname "$0")" && /usr/bin/python3 surf_report.py >> reports/run.log 2>&1
