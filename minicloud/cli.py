import argparse
from .config import load_settings


def main():
    p = argparse.ArgumentParser(description='MiniCloud operator utilities')
    p.add_argument('command', choices=['token'])
    args = p.parse_args()
    if args.command == 'token':
        print(load_settings().token)


if __name__ == '__main__':
    main()
