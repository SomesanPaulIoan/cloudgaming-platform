"""Serve Selkies' playback AudioWorklet as a trusted same-origin module."""
import re
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile

PLAYBACK = re.compile(r"audioWorklet\.addModule\(Nt\(`(\s*class AudioFrameProcessor\b.*?)`\)\)", re.S)
MODULE = "pcg-playback-worklet.js"
CALL = f'audioWorklet.addModule(new URL("{MODULE}", import.meta.url))'


def patch(bundle):
    source = bundle.read_text()
    if CALL in source and (bundle.parent / MODULE).is_file():
        return
    matches = list(PLAYBACK.finditer(source))
    if len(matches) != 1:
        raise ValueError("Unexpected Selkies playback worklet")
    worklet = matches[0].group(1).replace(r"\`", "`")
    if any(token in worklet for token in ("\\", "${")) or "registerProcessor('audio-frame-processor'" not in worklet:
        raise ValueError("Expected a literal audio worklet")
    (bundle.parent / MODULE).write_text(worklet)
    with NamedTemporaryFile(mode="w", dir=bundle.parent, delete=False) as output:
        draft = Path(output.name)
        try:
            output.write(PLAYBACK.sub(lambda _: CALL, source, count=1))
            output.close()
            draft.chmod(bundle.stat().st_mode & 0o777)
            draft.replace(bundle)
        finally:
            draft.unlink(missing_ok=True)


if __name__ == "__main__":
    patch(Path(sys.argv[1]))
