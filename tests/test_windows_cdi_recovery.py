"""Regression checks for the generated NVIDIA CDI recovery mapping."""

from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[1]
SPEC = spec_from_file_location(
    "rig4_repair_pearl_cdi", ROOT / "scripts" / "rig4-repair-pearl-cdi.py",
)
MODULE = module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class GeneratedCDIEntryTests(TestCase):
    def test_patch_updates_only_the_requested_entry(self):
        first = f"GPU-{uuid4()}"
        second = f"GPU-{uuid4()}"
        document = {
            "cdiVersion": "0.7.0",
            "kind": "nvidia.com/gpu",
            "devices": [
                {
                    "name": first,
                    "containerEdits": {
                        "deviceNodes": [
                            {"path": "/dev/nvidia0", "major": 195, "minor": 0},
                            {"path": "/dev/dri/card1", "major": 226, "minor": 1},
                            {"path": "/dev/dri/renderD128", "major": 226, "minor": 128},
                        ],
                        "hooks": [{
                            "args": [
                                "create-symlinks",
                                f"../card1::/dev/dri/by-path/pci-0000:01:00.0-card",
                                f"../renderD128::/dev/dri/by-path/pci-0000:01:00.0-render",
                            ],
                        }],
                    },
                },
                {
                    "name": second,
                    "containerEdits": {
                        "deviceNodes": [
                            {"path": "/dev/nvidia1", "major": 195, "minor": 1},
                            {"path": "/dev/dri/card2", "major": 226, "minor": 2},
                            {"path": "/dev/dri/renderD129", "major": 226, "minor": 129},
                        ],
                        "hooks": [{
                            "args": [
                                "create-symlinks",
                                f"../card2::/dev/dri/by-path/pci-0000:42:00.0-card",
                                f"../renderD129::/dev/dri/by-path/pci-0000:42:00.0-render",
                            ],
                        }],
                    },
                },
            ],
        }
        identity = {
            "nvidia": ("/dev/nvidia2", 195, 2),
            "dri": {
                "card": ("card3", 226, 3),
                "render": ("renderD130", 226, 130),
            },
        }

        with patch.object(MODULE, "device_identity", return_value=identity):
            patched = MODULE.patch_cdi_document(document, "0000:41:00.0", first)

        edited, untouched = patched["devices"]
        self.assertEqual(edited["containerEdits"]["deviceNodes"][0]["path"], "/dev/nvidia2")
        self.assertIn("pci-0000:41:00.0-card", edited["containerEdits"]["hooks"][0]["args"][1])
        self.assertEqual(untouched["containerEdits"]["deviceNodes"][0]["path"], "/dev/nvidia1")
