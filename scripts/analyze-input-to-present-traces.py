#!/usr/bin/env python3
"""Join browser, Windows input, renderer and GStreamer latency traces."""
from argparse import ArgumentParser
import json
from pathlib import Path
import re


MARKER_EVENT = re.compile(r"PCG_QA_MARKER_EVENT id=(\d+) qpc=(\d+)")
MARKER_PRESENT = re.compile(r"PCG_QA_MARKER_PRESENT id=(\d+) qpc=(\d+)")
PIPELINE = re.compile(
    r"PILOT_FRAME\s+([0-9.]+)\s+"
    r"(trace_selected|trace_encode_in|trace_encode_out|trace_parse_out|"
    r"trace_rtp|trace_pacer_in|trace_pacer_out|trace_video_pay_in)")


def percentile(values, fraction):
    ordered = sorted(value for value in values if value is not None)
    if not ordered:
        return None
    return round(ordered[min(len(ordered) - 1, int((len(ordered) - 1) * fraction))], 3)


def distribution(values):
    return {
        "samples": sum(value is not None for value in values),
        "p50": percentile(values, 0.50),
        "p95": percentile(values, 0.95),
        "p99": percentile(values, 0.99),
        "max": round(max((value for value in values if value is not None), default=0), 3)
        or None,
    }


def read_text(path):
    return path.read_text("utf-8-sig", errors="replace") if path.is_file() else ""


def marker_records(text):
    events, presents = [], []
    for line in text.splitlines():
        match = MARKER_EVENT.search(line)
        if match:
            events.append((int(match.group(1)), int(match.group(2))))
        match = MARKER_PRESENT.search(line)
        if match:
            presents.append((int(match.group(1)), int(match.group(2))))
    return events, presents


def input_rows(path):
    if not path.is_file():
        return []
    rows = json.loads(path.read_text("utf-8-sig"))
    return [
        row for row in rows
        if row.get("accepted", 0) > 0 and row.get("keyCount", 0) > 0
    ]


def take_marker(records, marker, cursor):
    for index in range(cursor, len(records)):
        if records[index][0] == marker:
            return records[index], index + 1
    return None, cursor


def first_stage(stages, name, after, limit_ms):
    for timestamp in stages.get(name, []):
        if after <= timestamp <= after + limit_ms:
            return timestamp
    return None


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("--qpc-frequency", type=int, default=10_000_000)
    parser.add_argument("--stage-window-ms", type=float, default=250)
    args = parser.parse_args()

    browser = json.loads((args.evidence / "input-to-present.json").read_text())
    renderer_text = read_text(args.evidence / "direct3d-render.log")
    pipeline_text = read_text(args.evidence / "gta-pipeline-timing.log")
    timing_rows = input_rows(args.evidence / "cloudgaming-qa-input-timing.json")
    events, presents = marker_records(renderer_text)

    stages = {}
    for line in pipeline_text.splitlines():
        match = PIPELINE.search(line)
        if match:
            stages.setdefault(match.group(2), []).append(float(match.group(1)))
    for values in stages.values():
        values.sort()

    event_cursor = present_cursor = timing_cursor = 0
    samples = []
    for trial in browser.get("trials", []):
        if not trial.get("valid"):
            continue
        event, next_event = take_marker(events, trial["expected"], event_cursor)
        present, next_present = take_marker(presents, trial["expected"], present_cursor)
        if event is None or present is None or present[1] < event[1]:
            continue
        event_cursor, present_cursor = next_event, next_present
        timing = timing_rows[timing_cursor] if timing_cursor < len(timing_rows) else {}
        timing_cursor += bool(timing)

        event_ms = event[1] * 1000 / args.qpc_frequency
        present_ms = present[1] * 1000 / args.qpc_frequency
        selected = first_stage(stages, "trace_selected", present_ms, args.stage_window_ms)
        encode_in = first_stage(
            stages, "trace_encode_in", selected or present_ms, args.stage_window_ms)
        encode_out = first_stage(
            stages, "trace_encode_out", encode_in or selected or present_ms,
            args.stage_window_ms)
        parse_out = first_stage(
            stages, "trace_parse_out", encode_out or encode_in or selected or present_ms,
            args.stage_window_ms)
        rtp = first_stage(
            stages, "trace_rtp", parse_out or encode_out or selected or present_ms,
            args.stage_window_ms)
        input_end_ms = timing.get("sendInputEndMonoMs")
        samples.append({
            "marker": trial["expected"],
            "receiveToInjectStartMs": timing.get("receiveToInjectStartMs"),
            "receiveToInjectEndMs": timing.get("receiveToInjectEndMs"),
            "injectEndToRenderEventMs": (
                event_ms - input_end_ms if input_end_ms is not None else None),
            "renderEventToPresentMs": present_ms - event_ms,
            "presentToSelectedMs": (
                selected - present_ms if selected is not None else None),
            "selectedToEncodeInMs": (
                encode_in - selected
                if encode_in is not None and selected is not None else None),
            "encodeInToOutMs": (
                encode_out - encode_in
                if encode_out is not None and encode_in is not None else None),
            "encodeOutToParseMs": (
                parse_out - encode_out
                if parse_out is not None and encode_out is not None else None),
            "parseToRtpMs": (
                rtp - parse_out if rtp is not None and parse_out is not None else None),
            "eventToDataChannelMs": trial.get("sendMs"),
            "dataChannelToClientPresentationMs": trial.get(
                "presentationTime", 0) - trial.get("sendAt", 0)
                if trial.get("sendAt") is not None else None,
            "receiveToClientPresentationMs": trial.get(
                "presentationTime", 0) - trial.get("receiveTime", 0)
                if trial.get("receiveTime") is not None else None,
            "decodeProcessingMs": trial.get("processingDuration", 0) * 1000
                if trial.get("processingDuration") is not None else None,
        })

    fields = [
        "receiveToInjectStartMs", "receiveToInjectEndMs",
        "injectEndToRenderEventMs", "renderEventToPresentMs",
        "presentToSelectedMs", "selectedToEncodeInMs", "encodeInToOutMs",
        "encodeOutToParseMs", "parseToRtpMs", "eventToDataChannelMs",
        "dataChannelToClientPresentationMs", "receiveToClientPresentationMs",
        "decodeProcessingMs",
    ]
    result = {
        "source": str(args.evidence),
        "method": (
            "Same-clock Windows QPC joins only server-side stages. "
            "Client DataChannel/RVFC values are reported separately; no "
            "cross-clock subtraction is claimed."
        ),
        "qpcFrequency": args.qpc_frequency,
        "trials": len(browser.get("trials", [])),
        "validBrowserTrials": browser.get("validSamples"),
        "matchedServerTrials": len(samples),
        "stages": {field: distribution([row.get(field) for row in samples])
                   for field in fields},
        "inputToPresent": browser.get("inputToPresentMs"),
        "rtt": (browser.get("media") or {}).get("rttMs"),
        "jitterBufferMs": (browser.get("media") or {}).get("jitterBufferMs"),
        "samples": samples,
    }
    target = args.evidence / "latency-breakdown.json"
    target.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({
        "output": str(target),
        "matchedServerTrials": len(samples),
        "stages": result["stages"],
    }, indent=2))


if __name__ == "__main__":
    main()
