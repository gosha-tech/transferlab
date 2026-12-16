#!/usr/bin/env python3
"""Build the player registry and site from the checked-in provider snapshots."""
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def main():
    stages = (
        ('prepare.py',),
        ('catalog_expansion.py', '--embed', '_site/index.html'),
        ('enrich_profiles.py',),
        ('tournaments_build.py', '_site/index.html'),
        ('hidden_gems.py', '_site/index.html'),
        ('account_build.py', '_site/index.html'),
        ('forecast_backtest.py', '_site/index.html'),
    )
    for script, *arguments in stages:
        subprocess.run([sys.executable, str(ROOT/'scripts'/script), *arguments], check=True, cwd=ROOT)
    target = ROOT/'_site/assets'
    target.mkdir(parents=True, exist_ok=True)
    for asset in (ROOT/'assets').iterdir():
        if asset.is_file():
            shutil.copyfile(asset,target/asset.name)


if __name__ == '__main__':
    main()
