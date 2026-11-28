"""Join private pilot browser and Windows input receipts by sequence."""
import argparse
import json
from pathlib import Path
from statistics import quantiles


def describe(values):
    values = list(values)
    if not values:
        return {"samples": 0}
    cuts = quantiles(values, n=100, method="inclusive") if len(values) > 1 else values * 99
    return {"samples": len(values), **{f"p{p}_ms": round(cuts[p - 1], 2) for p in (50, 95, 99)}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("browser_export", type=Path)
    parser.add_argument("windows_receipt", type=Path)
    parser.add_argument("--windows-ahead-ms", type=float, help="Measured Windows UTC offset relative to the browser")
    parser.add_argument("--clock-uncertainty-ms", type=float)
    args = parser.parse_args()
    if ((args.windows_ahead_ms is None) != (args.clock_uncertainty_ms is None) or
            (args.clock_uncertainty_ms is not None and args.clock_uncertainty_ms < 0)):
        parser.error("An independently measured clock offset and its uncertainty must be supplied together")

    browser = json.loads(args.browser_export.read_text())
    windows = {sample["seq"]: sample for sample in json.loads(args.windows_receipt.read_text())}
    events = [sample for sample in browser["inputHttp"] if sample.get("eventAt") is not None]
    joined = [(event, windows[event["seq"]]) for event in events if event["seq"] in windows]
    injected = [(event, win) for event, win in joined if win["accepted"] > 0]
    output = {
        "eventToSend": describe(event["at"] - event["eventAt"] for event in events),
        "httpRoundTrip": describe(s["durationMs"] for s in browser["inputHttp"] if s.get("http") == 204),
        "joinedEvents": len(joined),
        "eventsWithAcceptedInjection": len(injected),
        "windowsReceiveThroughInjection": describe(win["receiveToInjectEndMs"] for _, win in injected),
        "sendToWindowsReceiveUpperBound": describe(
            win["inputProofAgeMs"] for _, win in injected if win.get("inputProofAgeMs") is not None
        ),
        "discardedBrowserMotion": sum(bool(sample.get("discardedMotion")) for sample in browser["inputHttp"]),
    }
    if args.windows_ahead_ms is not None:
        if injected and any("sentUtcMs" not in event for event, _ in injected):
            parser.error("Browser export lacks per-event UTC timestamps")
        corrected = []
        for event, win in injected:
            browser_age = event["at"] - event["eventAt"]
            duration = win["receivedUtcMs"] - args.windows_ahead_ms - event["sentUtcMs"] + browser_age
            bound = win.get("inputProofAgeMs")
            if duration < -args.clock_uncertainty_ms:
                continue
            if bound is not None and duration > browser_age + bound + args.clock_uncertainty_ms:
                continue
            corrected.append(duration)
        output["clockUncertaintyMs"] = args.clock_uncertainty_ms
        output["inconsistentClockSamples"] = len(injected) - len(corrected)
        output["eventToWindowsReceive"] = describe(corrected)
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
