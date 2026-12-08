# Reviewed WGC plugin provenance and rollback

The production installer uses this server-side plugin:

```text
guest/windows/assets/gstd3d11-wgc-1.28.9-4ms.dll
SHA-256 13c9ada5fec2d8ad2f17adba3f6a1c3de047aa703ea8ef3d21b410b86eed8dc9
```

It is built from the official GStreamer `1.28.9` source archive:

```text
gstreamer-1.28.9.tar.xz
SHA-256 4a4e0b7bf84f868378c48f143a7ac3a98923b488a5b74f1a35ba46bc3c43f6b1
https://gstreamer.freedesktop.org/src/gstreamer/gstreamer-1.28.9.tar.xz
```

The complete set of local source changes is preserved as patches in this
directory. The reviewed WGC change is
`gst-1.28.9-wgc-4ms.patch`; the session scoping, UUID and no-desktop
fallback patches are also retained so the exact plugin can be reproduced.

The installer accepts only the reviewed DLL digest. It requires the existing
plugin to match the stock `1.28.9` digest before replacing it, preserves that
binary as `gstd3d11.dll.stock-1.28.9`, verifies the rollback digest, and asks
`gst-inspect-1.0` to confirm that the reviewed DLL supplies
`d3d11screencapturesrc`.

```text
stock gstd3d11.dll SHA-256
178489dbccb3e9dcc92db20875176dca1df71892a9b1787ab4342f0465250b96
```

GStreamer is distributed under the LGPL. Any redistribution of the modified
plugin should include the upstream source archive, these patches and the
build instructions required by the applicable LGPL version. Commercial and
legal review of the combined GStreamer, Windows and GPU runtime remains a
founder-owned release gate; this technical package does not replace that
review.
