"""Keep Selkies windowed pointer movement aligned with the displayed video."""
import os
import sys
import tempfile
from pathlib import Path

ANCHOR = "_sinkBox(e,t,n=!1){"
MANUAL_GEOMETRY = """
if (window.manual_resolution || window.manualResolution) {
    // The decoded frame and its fitted CSS rectangle are in different units.
    // In particular, the canvas backing store is not always the frame size.
    for (const id of ['videoStream', 'stream', 'videoWorkerCanvas', 'videoCanvas']) {
        const visible = document.getElementById(id);
        if (!visible) continue;
        const rect = visible.getBoundingClientRect();
        if (!(rect.width > 0 && rect.height > 0)) continue;
        const video = visible.tagName === 'VIDEO';
        const sinkW = video ? visible.videoWidth : (e || visible).width;
        const sinkH = video ? visible.videoHeight : (e || visible).height;
        if (!(sinkW > 0 && sinkH > 0)) continue;
        const fit = video && getComputedStyle(visible).objectFit !== 'fill'
            ? Math.min(rect.width / sinkW, rect.height / sinkH) : null;
        const boxW = fit === null ? rect.width : sinkW * fit;
        const boxH = fit === null ? rect.height : sinkH * fit;
        return {boxLeft: rect.left + (rect.width - boxW) / 2,
                boxTop: rect.top + (rect.height - boxH) / 2,
                boxW, boxH, sinkW, sinkH};
    }
}
"""


RAW_ANCHOR = "_handleRawPointerUpdate(e){"
WINDOWED_HOVER = """
// In an embedded window, use the same absolute mouse coordinates as clicks.
// Preserve raw deltas for gaming with pointer lock and in fullscreen.
if (e.pointerType === 'mouse' && window.parent !== window && !this._isStreamLocked()) {
    let fullscreen = !!document.fullscreenElement;
    try {
        fullscreen ||= !!window.parent.document.fullscreenElement;
    } catch (_) {
        // The stream may be embedded across origins.
    }
    if (!fullscreen) {
        this._rawMotionSeen = false;
        return;
    }
}
"""


def main(path):
    original = path.read_text()
    patched = original
    for anchor, addition in ((ANCHOR, MANUAL_GEOMETRY), (RAW_ANCHOR, WINDOWED_HOVER)):
        replacement = anchor + addition
        if replacement in patched:
            continue
        if patched.count(anchor) != 1:
            raise SystemExit("Unexpected Selkies input implementation")
        patched = patched.replace(anchor, replacement, 1)
    if patched == original:
        return
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as output:
        temporary = Path(output.name)
        try:
            output.write(patched)
            output.close()
            temporary.chmod(path.stat().st_mode & 0o777)
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
