#!/usr/bin/env python3
"""Save every slide as a PNG, and as one PDF, in images/. Needs Google Chrome, Chromium, Edge or Brave.

    python3 images.py                  4:5, for LinkedIn, X and Instagram
    python3 images.py --shapes all     4:5, 16:9 and 9:16
"""
import argparse
import concurrent.futures
import glob
import json
import os
import pathlib
import re
import shutil
import struct
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PAGE = pathlib.Path(HERE, "token-wrapped.html").as_uri()
OUT = os.path.join(HERE, "images")
SHAPES = {"4x5": ("post", (540, 675), 4), "16x9": ("wide", (1200, 675), 2), "9x16": ("tall", (540, 960), 4)}  # card, page size, scale


def find_browser():
    apps = "/Applications/%s.app/Contents/MacOS/%s"
    places = [os.environ.get("CHROME")] + [apps % (n, n) for n in ("Google Chrome", "Chromium", "Microsoft Edge", "Brave Browser")]
    places += [shutil.which(n) for n in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge", "brave-browser", "chrome")]
    for root in (os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)"), os.environ.get("LOCALAPPDATA")):
        places += [os.path.join(root, *p) for p in (("Google", "Chrome", "Application", "chrome.exe"), ("Microsoft", "Edge", "Application", "msedge.exe"))] if root else []
    for place in places:
        if place and os.path.exists(place):
            return place
    sys.exit("No Chrome, Chromium, Edge or Brave found. Install one, or set CHROME to its path.")


def browse(url, *args):
    folder = tempfile.mkdtemp()  # a throwaway profile, so the person's own browser is left alone
    try:
        return subprocess.run([BROWSER, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run", "--virtual-time-budget=3000",
                               "--user-data-dir=" + folder, *args, url], capture_output=True, timeout=90).stdout.decode("utf-8", "ignore")
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def png_parts(path):
    """Size, colours per pixel, and the compressed pixels of a PNG."""
    with open(path, "rb") as handle:
        data = handle.read()
    width, height, depth, kind, _, _, laced = struct.unpack(">IIBBBBB", data[16:29])
    if depth != 8 or kind != 2 or laced:
        return None
    at, pixels = 8, b""
    while at < len(data):
        size, name = struct.unpack(">I4s", data[at:at + 8])
        pixels += data[at + 8:at + 8 + size] if name == b"IDAT" else b""
        at += size + 12
    return width, height, pixels


def make_pdf(pngs, path):
    """One full-page image per slide. A PDF can hold a PNG's pixels as they are, so nothing needs installing."""
    objects, pages = [], []
    for i, png in enumerate(pngs):
        parts = png_parts(png)
        if not parts:
            print("Skipped the PDF: %s is not a plain RGB image." % os.path.basename(png))
            return False
        w, h, pixels = parts
        n, page_w, page_h = 3 + i * 3, 1080, round(1080 * h / w)
        draw = b"q %d 0 0 %d 0 0 cm /I Do Q" % (page_w, page_h)
        objects += [b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 %d %d]/Resources<</XObject<</I %d 0 R>>>>/Contents %d 0 R>>" % (page_w, page_h, n + 1, n + 2),
                    b"<</Type/XObject/Subtype/Image/Width %d/Height %d/ColorSpace/DeviceRGB/BitsPerComponent 8/Filter/FlateDecode"
                    b"/DecodeParms<</Predictor 15/Colors 3/BitsPerComponent 8/Columns %d>>/Length %d>>stream\n" % (w, h, w, len(pixels)) + pixels + b"\nendstream",
                    b"<</Length %d>>stream\n" % len(draw) + draw + b"\nendstream"]
        pages.append(b"%d 0 R" % n)
    objects = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Count %d/Kids[%s]>>" % (len(pages), b" ".join(pages))] + objects
    data, spots = bytearray(b"%PDF-1.4\n"), []
    for i, body in enumerate(objects):
        spots.append(len(data))
        data += b"%d 0 obj" % (i + 1) + body + b"endobj\n"
    end = len(data)
    data += b"xref\n0 %d\n0000000000 65535 f \n" % (len(spots) + 1) + b"".join(b"%010d 00000 n \n" % s for s in spots)
    data += b"trailer<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % (len(spots) + 1, end)
    with open(path, "wb") as handle:
        handle.write(data)
    return True


def main():
    global BROWSER
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--shapes", default="4x5", help="all, or any of 4x5,16x9,9x16")
    args = parser.parse_args()
    shapes = list(SHAPES) if args.shapes == "all" else args.shapes.split(",")
    BROWSER = find_browser()
    if not os.path.exists(os.path.join(HERE, "token-wrapped.html")):
        sys.exit("Run build.py first.")
    match = re.search(r'<pre id="out">(.*?)</pre>', browse(PAGE + "?export", "--dump-dom"), re.S)
    if not match:
        sys.exit("The page did not load. Open token-wrapped.html in a browser and look at the console.")
    found = json.loads(match[1])
    slides, jobs, order = [s for s in found["slides"] if s != "card"], [], {}
    for name in shapes:
        card, (w, h), scale = SHAPES[name]
        folder, extras = os.path.join(OUT, name), os.path.join(OUT, name, "extras")
        os.makedirs(extras, exist_ok=True)
        for old in glob.glob(os.path.join(glob.escape(folder), "[0-9][0-9] *.png")) + glob.glob(os.path.join(glob.escape(extras), "*.png")):
            os.remove(old)
        order[name] = [os.path.join(folder, "01 main-card.png")] + [os.path.join(folder, "%02d %s.png" % (i, s)) for i, s in enumerate(slides, 2)]
        jobs.append(("?card=%s-light" % card, order[name][0], w, h, scale))
        jobs.append(("?card=%s-dark" % card, os.path.join(extras, "main-card-dark.png"), w, h, scale))
        jobs += [("?still&only=" + s, path, w, h, scale) for s, path in zip(slides, order[name][1:])]
        jobs += [("?still&only=" + s, os.path.join(extras, s + ".png"), w, h, scale) for s in found["extras"]]
    with concurrent.futures.ThreadPoolExecutor(max(2, min(6, (os.cpu_count() or 4) // 2))) as pool:
        list(pool.map(lambda j: browse(PAGE + j[0], "--window-size=%d,%d" % j[2:4], "--force-device-scale-factor=%d" % j[4], "--screenshot=" + j[1]), jobs))
    lost = [j[1] for j in jobs if not os.path.exists(j[1])]
    if lost:
        sys.exit("Not saved: %s" % lost)
    for name, pages in order.items():
        make_pdf(pages, os.path.join(OUT, "Token Wrapped %s.pdf" % name))
    print("Saved %d slides in %s, plus extras and a PDF, in %s" % (len(slides) + 1, ", ".join(shapes), OUT))


if __name__ == "__main__":
    main()
