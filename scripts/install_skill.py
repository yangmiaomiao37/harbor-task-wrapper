#!/usr/bin/env python3
"""Install a self-contained Codex skill from this checkout (no global runner needed)."""
import argparse
from pathlib import Path
import shutil


def install(destination):
    root = Path(__file__).resolve().parents[1]
    source = root / 'skills' / 'harbor-task-wrapper'
    destination = Path(destination).expanduser().absolute()
    if destination.exists() or destination.is_symlink():
        raise ValueError(f'Destination already exists; move it aside before installing: {destination}')
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, destination)
    (destination / 'scripts').mkdir(exist_ok=True)
    shutil.copy2(root / 'scripts' / 'harbor_wrap.py', destination / 'scripts' / 'harbor_wrap.py')
    return destination


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dest', type=Path, default=Path.home() / '.agents/skills/harbor-task-wrapper')
    args = parser.parse_args()
    try:
        print(f'Installed skill: {install(args.dest)}')
    except (OSError, ValueError) as exc:
        parser.exit(1, f'Error: {exc}\n')


if __name__ == '__main__':
    main()
