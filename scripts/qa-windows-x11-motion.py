"""Sample input-to-image reactions in the dedicated X11 QA display."""
import argparse
import ctypes as c
import json
from random import Random
from statistics import mean
from time import monotonic_ns, sleep


REGIONS = ((450, 430), (850, 455), (1130, 490), (1370, 495), (710, 665))


def bind(library, name, result, *argument_types):
    function = getattr(library, name)
    function.restype = result
    function.argtypes = argument_types
    return function


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trials", type=int, choices=range(1, 65), metavar="TRIALS")
    parser.add_argument("--minimum-matches", type=int, default=0)
    parser.add_argument("--sham", type=int, default=0, help="Interleaved intervals without input")
    args = parser.parse_args()
    if not 0 <= args.minimum_matches <= args.trials or not 0 <= args.sham <= 16:
        parser.error("Invalid minimum matches or sham count")
    order = [True] * args.trials + [False] * args.sham
    if args.sham:
        Random(20261129).shuffle(order)

    xlib = c.CDLL("libX11.so.6")
    xtest = c.CDLL("libXtst.so.6")
    ptr, integer, ulong = c.c_void_p, c.c_int, c.c_ulong
    open_display = bind(xlib, "XOpenDisplay", ptr, c.c_char_p)
    close_display = bind(xlib, "XCloseDisplay", integer, ptr)
    get_root = bind(xlib, "XDefaultRootWindow", ulong, ptr)
    get_image = bind(xlib, "XGetImage", ptr, ptr, ulong, integer, integer, c.c_uint, c.c_uint, ulong, integer)
    get_pixel = bind(xlib, "XGetPixel", ulong, ptr, integer, integer)
    destroy_image = bind(xlib, "XDestroyImage", integer, ptr)
    sync = bind(xlib, "XSync", integer, ptr, integer)
    move = bind(xtest, "XTestFakeRelativeMotionEvent", integer, ptr, integer, integer, ulong)
    display = open_display(None)
    if not display:
        raise RuntimeError("The dedicated X11 QA surface is unavailable")
    root = get_root(display)

    def sample():
        values = []
        for left, top in REGIONS:
            frame = get_image(display, root, left, top, 48, 16, ulong(-1).value, 2)
            if not frame:
                raise RuntimeError("X11 image sample failed")
            try:
                values.extend((get_pixel(frame, x, y) >> 8) & 255
                              for x in range(0, 48, 4) for y in range(0, 16, 4))
            finally:
                destroy_image(frame)
        return values

    def distance(reference, current):
        return mean(abs(a - b) for a, b in zip(reference, current))

    try:
        matched = sent = 0
        for trial, command in enumerate(order):
            reference = sample()
            control = []
            for _ in range(9):
                sleep(0.008)
                control.append(distance(reference, sample()))
            baseline = sample()
            started = monotonic_ns()
            if command:
                if not move(display, 80 if sent % 2 == 0 else -80, 0, 0):
                    raise RuntimeError("XTest relative input failed")
                sent += 1
            sync(display, 0)
            observations = []
            while monotonic_ns() - started < 400_000_000:
                image = sample()
                observations.append(((monotonic_ns() - started) / 1e6, distance(baseline, image)))
                sleep(0.0065)
            threshold = max(9, max(control) + 4)
            onset = next((a[0] for a, b in zip(observations, observations[1:])
                          if a[1] > threshold and b[1] > threshold), None)
            matched += command and onset is not None
            print(json.dumps({"trial": trial, "command": command, "startNs": started,
                              "onsetMs": onset, "threshold": threshold,
                              "maxBaseline": max(control), "peak": max(y for _, y in observations)}), flush=True)
            if matched + args.trials - sent < args.minimum_matches:
                break
            sleep(0.20)
    finally:
        close_display(display)


if __name__ == "__main__":
    main()
