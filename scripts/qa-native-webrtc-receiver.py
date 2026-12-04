"""LAN QA receiver for the CloudGaming direct sender. Requires Linux X11 and NVDEC."""
import ctypes as C
import json
import re
import ssl
import statistics
import sys
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import gi

for namespace in ("Gst", "GstRtp", "GstSdp", "GstVideo", "GstWebRTC"):
    gi.require_version(namespace, "1.0")
from gi.repository import GLib, Gst, GstRtp, GstSdp, GstVideo, GstWebRTC


def emit(name, result):
    print(name + " " + json.dumps(result, separators=(",", ":")), flush=True)


def summary(values):
    if len(values) < 2:
        return {"samples": len(values)}
    return {"samples": len(values), "p50Ms": round(statistics.median(values), 3),
            "p95Ms": round(statistics.quantiles(values, n=100, method="inclusive")[94], 3)}


class Display:
    def __init__(self):
        self.x = C.CDLL("libX11.so.6")
        ptr, ulong, integer = C.c_void_p, C.c_ulong, C.c_int
        self.open = self.bind("XOpenDisplay", ptr, C.c_char_p)
        self.root = self.bind("XDefaultRootWindow", ulong, ptr)
        self.create = self.bind("XCreateSimpleWindow", ulong, ptr, ulong, integer, integer,
                                C.c_uint, C.c_uint, C.c_uint, ulong, ulong)
        self.show = self.bind("XMapRaised", integer, ptr, ulong)
        self.move = self.bind("XWarpPointer", integer, ptr, ulong, ulong, integer, integer,
                              C.c_uint, C.c_uint, integer, integer)
        self.query = self.bind("XQueryPointer", integer, ptr, ulong,
                               C.POINTER(ulong), C.POINTER(ulong),
                               *([C.POINTER(integer)] * 4), C.POINTER(C.c_uint))
        self.sync = self.bind("XSync", integer, ptr, integer)
        self.close = self.bind("XCloseDisplay", integer, ptr)
        self.handle = self.open(None)
        if not self.handle:
            raise RuntimeError("QA X11 display unavailable")
        self.window = self.create(self.handle, self.root(self.handle), 0, 0, 1920, 1080, 0, 0, 0)
        self.show(self.handle, self.window)
        self.center()

    def bind(self, name, result, *args):
        function = getattr(self.x, name)
        function.restype = result
        function.argtypes = args
        return function

    def center(self):
        self.move(self.handle, 0, self.window, 0, 0, 0, 0, 960, 540)
        self.sync(self.handle, 0)

    def displacement(self):
        root, child = C.c_ulong(), C.c_ulong()
        screen_x, screen_y, x, y = (C.c_int() for _ in range(4))
        mask = C.c_uint()
        if not self.query(self.handle, self.window, C.byref(root), C.byref(child),
                          C.byref(screen_x), C.byref(screen_y), C.byref(x), C.byref(y), C.byref(mask)):
            return 0, 0
        return x.value - 960, y.value - 540


class Receiver:
    def __init__(self, config):
        self.config = config
        self.session = None
        self.motion = None
        self.control = None
        self.resume_pending = bool(config.get("resumePausedStory"))
        self.input_ready = False
        self.ready_reported = False
        self.ready_after = 0
        self.stage_visible_after = None
        self.proof = None
        self.sequence = 0
        self.frames = {stage: {} for stage in ("rtpAssembly", "decodeInput", "decodeOutput", "sinkInput")}
        self.display = Display()
        self.loop = GLib.MainLoop()
        self.failure = None
        self.pipeline = Gst.parse_launch(
            f"webrtcbin name=peer bundle-policy=max-bundle latency={int(config['jitterMs'])} "
            "rtph264depay name=depay ! h264parse ! nvh264dec name=decoder "
            "! video/x-raw(memory:GLMemory) "
            "! queue leaky=downstream max-size-buffers=1 max-size-bytes=0 max-size-time=0 "
            "! glcolorconvert ! glimagesink name=screen sync=false"
        )
        self.peer = self.pipeline.get_by_name("peer")
        self.peer.connect("pad-added", self.pad_added)
        self.peer.connect("on-data-channel", self.data_channel)
        self.rtp_arrival, self.rtp_released = {}, {}
        self.twcc_feedback = 0
        self.marker_pts = {}
        self.commands = []
        self.clocks = []
        self.clock_pending = {}
        self.clock_id = 0
        self.pulse_index = 0
        rtpbin = self.peer.get_by_name("rtpbin")
        if rtpbin:
            rtpbin.connect("new-jitterbuffer", self.jitter_buffer)
            rtpbin.connect("pad-added", self.rtcp_pad)
        screen = self.pipeline.get_by_name("screen")
        GstVideo.VideoOverlay.set_window_handle(screen, self.display.window)
        for element, pad, stage in (("depay", "src", "rtpAssembly"),
                                    ("decoder", "sink", "decodeInput"),
                                    ("decoder", "src", "decodeOutput"),
                                    ("screen", "sink", "sinkInput")):
            self.pipeline.get_by_name(element).get_static_pad(pad).add_probe(
                Gst.PadProbeType.BUFFER, self.mark_frame, stage)
        self.bus = self.pipeline.get_bus()
        self.bus.add_signal_watch()
        self.bus.connect("message::error", self.gst_error)
        self.tls = ssl.create_default_context(cafile=config["caFile"])

    def mark_frame(self, pad, info, stage):
        buffer = info.get_buffer()
        if buffer.pts != Gst.CLOCK_TIME_NONE:
            self.frames[stage][buffer.pts] = time.monotonic_ns()
        return Gst.PadProbeReturn.OK

    def rtcp_pad(self, rtpbin, pad):
        if pad.name.startswith("send_rtcp_src_"):
            pad.add_probe(Gst.PadProbeType.BUFFER, self.count_feedback)

    def count_feedback(self, pad, info):
        buffer = info.get_buffer()
        payload = buffer.extract_dup(0, buffer.get_size())
        offset = 0
        while offset + 4 <= len(payload):
            header = payload[offset:offset + 4]
            length = (1 + int.from_bytes(header[2:], "big")) * 4
            if header[0] >> 6 != 2 or offset + length > len(payload):
                break
            if header[0] & 31 == 15 and header[1] == 205:
                self.twcc_feedback += 1
            offset += length
        return Gst.PadProbeReturn.OK

    def jitter_buffer(self, rtpbin, jitter, session, ssrc):
        for pad, receipt in (("sink", self.rtp_arrival), ("src", self.rtp_released)):
            jitter.get_static_pad(pad).add_probe(Gst.PadProbeType.BUFFER, self.track_marker, receipt)

    def track_marker(self, pad, info, receipt):
        buffer = info.get_buffer()
        header = buffer.extract_dup(0, min(buffer.get_size(), 12))
        if len(header) == 12 and header[0] >> 6 == 2 and header[1] & 128:
            key = header[4:12]
            receipt.setdefault(key, time.monotonic_ns())
            if receipt is self.rtp_released and buffer.pts != Gst.CLOCK_TIME_NONE:
                self.marker_pts.setdefault(key, buffer.pts)
        return Gst.PadProbeReturn.OK

    def gst_error(self, bus, message):
        error, _ = message.parse_error()
        self.failure = f"{message.src.name}: {error.message}"
        self.loop.quit()

    def pad_added(self, peer, pad):
        if pad.get_direction() == Gst.PadDirection.SRC:
            pad.link(self.pipeline.get_by_name("depay").get_static_pad("sink"))

    def data_channel(self, peer, channel):
        if (channel.props.label == "cg-pilot-motion" and not self.motion
                and not channel.props.ordered and channel.props.max_packet_lifetime == 75):
            self.motion = channel
            channel.connect("on-message-string", self.message)
        elif channel.props.label == "cg-pilot-control" and not self.control and channel.props.ordered:
            self.control = channel
        else:
            channel.close()

    def message(self, channel, value):
        if re.fullmatch(r"[a-f0-9]{32}", value):
            self.proof = value
        elif match := re.fullmatch(r"clock:(\d+):([\d.]+):([\d.]+)", value):
            request = self.clock_pending.pop(int(match[1]), None)
            if request is not None:
                self.clocks.append({
                    "browserSendMs": request, "browserReceiveMs": time.monotonic_ns() / 1e6,
                    "windowsReceiveMs": float(match[2]), "windowsSendMs": float(match[3]),
                })

    def control_heartbeat(self):
        if self.ready_reported and not self.resume_pending:
            self.transmit(self.control)
        return True

    def clock_exchange(self):
        if self.motion and self.proof and self.motion.props.ready_state == GstWebRTC.WebRTCDataChannelState.OPEN:
            self.clock_id += 1
            self.clock_pending[self.clock_id] = time.monotonic_ns() / 1e6
            self.motion.emit("send-string", f"clock:{self.clock_id}")
        return True

    def pulse(self):
        if self.pulse_index >= 24:
            return False
        direction = 1 if self.pulse_index % 2 == 0 else -1
        event_at = time.monotonic_ns() / 1e6
        if self.transmit(self.motion, dx=390 * direction):
            self.commands.append({"seq": self.sequence, "eventAt": event_at, "at": time.monotonic_ns() / 1e6})
            self.pulse_index += 1
        return True

    def start_pulses(self):
        GLib.timeout_add(1370, self.pulse)
        return False

    def transmit(self, channel, keys=(), dx=0, dy=0):
        if (not channel or not self.proof or channel.props.ready_state != GstWebRTC.WebRTCDataChannelState.OPEN
                or channel.props.buffered_amount != 0):
            return False
        self.sequence += 1
        payload = json.dumps({"keys": list(keys), "buttons": 0, "dx": dx, "dy": dy}, separators=(",", ":"))
        channel.emit("send-string", f"{self.proof}:{self.sequence}:{payload}")
        return True

    def release_escape(self):
        if not self.transmit(self.control):
            return True
        self.resume_pending = False
        self.ready_after = time.monotonic() + 2
        return False

    def pointer(self):
        if self.resume_pending and not self.input_ready:
            if self.frames["sinkInput"] and self.proof:
                if self.stage_visible_after is None:
                    self.stage_visible_after = time.monotonic() + 1.5
                if time.monotonic() < self.stage_visible_after:
                    return True
                from PIL import ImageGrab
                image = ImageGrab.grab(bbox=(442, 292, 1478, 832)).resize((40, 25)).convert("RGB")
                read = getattr(image, "get_flattened_data", image.getdata)
                gray = sum(abs(r - g) < 5 and abs(r - b) < 5 and (45 <= r <= 70 or 115 <= r <= 126)
                           for r, g, b in read()) / 1000
                emit("QA_NATIVE_SCENE", {"pauseMapFraction": gray})
                if gray <= .55:
                    self.resume_pending = False
                elif self.transmit(self.control, keys=(27,)):
                    self.input_ready = True
                    GLib.timeout_add(180, self.release_escape)
            return True
        if (not self.resume_pending and self.proof and self.frames["decodeOutput"]
                and not self.ready_reported and time.monotonic() >= self.ready_after):
            self.ready_reported = True
            emit("QA_NATIVE_READY", {"input": True, "resumeRequested": self.input_ready})
            GLib.timeout_add_seconds(39, self.start_pulses)
        dx, dy = self.display.displacement()
        if dx or dy:
            self.display.center()
            self.transmit(self.motion, dx=dx, dy=dy)
        return True

    def signal(self, action, **fields):
        data = {"action": action, "session_id": self.session, **fields}
        request = Request(self.config["origin"] + "/qa/windows-signal", json.dumps(data).encode(),
                          {"Content-Type": "application/json", "Cookie": self.config["cookie"], "Origin": self.config["origin"]})
        with urlopen(request, context=self.tls, timeout=8) as response:
            return json.load(response) if response.status != 204 else None

    def operation(self, action, value=None, field=None):
        promise = Gst.Promise.new()
        self.peer.emit(action, value, promise)
        if promise.wait() != Gst.PromiseResult.REPLIED:
            raise RuntimeError(action + " did not reply")
        reply = promise.get_reply()
        if reply and reply.has_field("error"):
            raise RuntimeError(action + " rejected")
        if field:
            description = reply.get_value(field) if reply else None
            if not description:
                raise RuntimeError(action + " returned no SDP")
            # The boxed SDP in the reply belongs to the promise.
            return description.copy()
        return None

    def negotiate(self):
        start = self.signal("start", media_profile="video-only")
        self.session = start["session_id"]
        for _ in range(110):
            checkpoint = self.signal("offer")
            if checkpoint["generation"] != start["generation"]:
                raise RuntimeError("QA generation changed")
            if checkpoint["offer"]:
                break
            time.sleep(0.6)
        else:
            raise RuntimeError("No Windows offer")
        result, media = GstSdp.SDPMessage.new_from_text(checkpoint["offer"])
        if result != GstSdp.SDPResult.OK:
            raise RuntimeError("Invalid offer")
        twcc_uri = "http://www.ietf.org/id/draft-holmer-rmcat-transport-wide-cc-extensions-01"
        offered = re.search(r"^a=extmap:(\d+)(?:/\w+)? " + re.escape(twcc_uri) + r"\s*$",
                            checkpoint["offer"], re.MULTILINE)
        if not offered:
            raise RuntimeError("The private Windows offer lacks TWCC")
        caps = Gst.Caps.from_string(
            "application/x-rtp,media=video,encoding-name=H264,clock-rate=(int)90000,"
            f"payload=(int)96,rtcp-fb-transport-cc=(boolean)true,extmap-{offered[1]}=(string){twcc_uri}"
        )
        transceiver = self.peer.emit("add-transceiver", GstWebRTC.WebRTCRTPTransceiverDirection.RECVONLY, caps)
        transceiver.set_property("do-nack", True)
        transceiver.set_property("fec-type", GstWebRTC.WebRTCFECType.ULP_RED)
        self.operation("set-remote-description",
                       GstWebRTC.WebRTCSessionDescription.new(GstWebRTC.WebRTCSDPType.OFFER, media))
        answer = self.operation("create-answer", field="answer")
        # GStreamer 1.24 can omit the offered TWCC extmap on a receive-only answer.
        answer_sdp = answer.sdp.as_text()
        if "transport-cc" not in answer_sdp:
            raise RuntimeError("Native receiver could not negotiate the required TWCC feedback")
        if twcc_uri not in answer_sdp:
            extmap = f"a=extmap:{offered[1]}/recvonly {twcc_uri}\r\n"
            video = re.search(r"^m=video [^\n]+\n", answer_sdp, re.MULTILINE)
            if not video:
                raise RuntimeError("Native answer rejected video")
            answer_sdp = answer_sdp[:video.end()] + extmap + answer_sdp[video.end():]
            result, media = GstSdp.SDPMessage.new_from_text(answer_sdp)
            if result != GstSdp.SDPResult.OK:
                raise RuntimeError("Invalid local TWCC extension")
            answer = GstWebRTC.WebRTCSessionDescription.new(GstWebRTC.WebRTCSDPType.ANSWER, media)
        extension = Gst.ElementFactory.make("rtphdrexttwcc")
        extension.set_id(int(offered[1]))
        self.pipeline.get_by_name("depay").emit("add-extension", extension)
        self.operation("set-local-description", answer)
        for _ in range(120):
            if self.peer.props.ice_gathering_state == GstWebRTC.WebRTCICEGatheringState.COMPLETE:
                break
            time.sleep(0.05)
        else:
            raise RuntimeError("Native ICE gathering timed out")
        lines = self.peer.props.local_description.sdp.as_text().splitlines()
        output, ports = [], set()
        for line in lines:
            if line.startswith("a=candidate:"):
                candidate = line.split()
                if (candidate[1] != "1" or candidate[2].lower() != "udp"
                        or candidate[4] != self.config["address"]):
                    continue
                ports.add(candidate[5])
            output.append(line)
        if len(ports) != 1:
            raise RuntimeError("Expected a single authorized native UDP port")
        sdp = "\r\n".join(output) + "\r\n"
        self.signal("answer", generation=start["generation"], sdp=sdp)
        emit("QA_NATIVE_ANSWER", {"twcc": twcc_uri in sdp and "transport-cc" in sdp, "video": "m=video " in sdp})

    def run(self):
        try:
            if self.pipeline.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
                raise RuntimeError("Native receiver could not start")
            self.negotiate()
            GLib.timeout_add(2, self.pointer)
            GLib.timeout_add(45, self.control_heartbeat)
            GLib.timeout_add(400, self.clock_exchange)
            GLib.timeout_add_seconds(int(self.config["durationSeconds"]), self.loop.quit)
            self.loop.run()
            if self.failure:
                raise RuntimeError(self.failure)
            sink = self.pipeline.get_by_name("screen")
            if not sink.find_property("stats"):
                sink = sink.get_property("sink") if sink.find_property("sink") else None
            render = sink.get_property("stats") if sink and sink.find_property("stats") else None
            output = {"inputCommands": self.sequence, "decoder": "nvh264dec",
                      "decoderCaps": self.pipeline.get_by_name("decoder").get_static_pad("src").get_current_caps().to_string()
                      if self.frames["decodeOutput"] else None,
                      "rendered": render.get_value("rendered") if render else None,
                      "dropped": render.get_value("dropped") if render else None,
                      "twccFeedback": self.twcc_feedback}
            for name, values in self.frames.items():
                timestamps = list(values.values())
                output[name] = {"frames": len(timestamps), "fps": round(
                    1e9 * (len(timestamps) - 1) / (timestamps[-1] - timestamps[0]), 2) if len(timestamps) > 1 else 0,
                    "interval": summary([(end - start) / 1e6 for start, end in zip(timestamps, timestamps[1:])])}
            for first, second in (("decodeInput", "decodeOutput"), ("decodeOutput", "sinkInput"),
                                  ("rtpAssembly", "sinkInput")):
                output[first + "To" + second] = summary([
                    (self.frames[second][pts] - stamp) / 1e6 for pts, stamp in self.frames[first].items()
                    if pts in self.frames[second] and self.frames[second][pts] >= stamp])
            output["rtpMarkerJitter"] = summary([
                (self.rtp_released[key] - stamp) / 1e6 for key, stamp in self.rtp_arrival.items()
                if key in self.rtp_released and self.rtp_released[key] >= stamp])
            emit("QA_NATIVE_STATS", output)
            frames = []
            for key, pts in self.marker_pts.items():
                delivered = self.frames["sinkInput"].get(pts)
                arrived = self.rtp_arrival.get(key)
                if delivered is not None and arrived is not None and delivered >= arrived:
                    frames.append({"rtp": int.from_bytes(key[:4], "big"),
                                   "receiveAtMs": arrived / 1e6, "expectedDisplayAtMs": delivered / 1e6})
            emit("QA_GESTURES", {"inputHttp": self.commands, "frames": frames, "clocks": self.clocks})
            if not self.frames["decodeOutput"]:
                raise RuntimeError("No frames from NVDEC")
        finally:
            try:
                if self.session:
                    try:
                        self.signal("revoke")
                    except HTTPError as error:
                        if error.code != 404:
                            raise
            finally:
                self.pipeline.set_state(Gst.State.NULL)
                self.display.close(self.display.handle)


if __name__ == "__main__":
    Gst.init(None)
    Receiver(json.load(sys.stdin)).run()
