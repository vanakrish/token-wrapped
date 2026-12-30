#!/usr/bin/env python3
"""data/*.json -> report.json -> token-wrapped.html

    python3 build.py --name Maya            every export in data/
    python3 build.py --name Maya a.json     just these files
"""
import argparse
import base64
import glob
import json
import os
import sys

import report

HERE = os.path.dirname(os.path.abspath(__file__))


def read(*name):
    with open(os.path.join(HERE, *name), "rb") as handle:
        return handle.read()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("files", nargs="*")
    parser.add_argument("--name", default="", help="first name for the main card; leave out for none")
    args = parser.parse_args()
    files = args.files or sorted(glob.glob(os.path.join(HERE, "data", "*.json")))
    if not files:
        sys.exit("No exports in data/. Run collect.py first.")
    data = report.main(files, args.name.strip())
    page = read("design", "template.html").decode()
    for key, value in {"__FONT__": base64.b64encode(read("design", "inter.woff2")).decode(),
                       "__DATA__": json.dumps(data).replace("<", "\\u003c"),
                       "__LOGOS__": read("design", "logos.json").decode()}.items():
        page = page.replace(key, value)
    out = os.path.join(HERE, "token-wrapped.html")
    with open(out, "w", encoding="utf-8") as handle:
        handle.write(page)
    print("\nWrote", out)


if __name__ == "__main__":
    main()
