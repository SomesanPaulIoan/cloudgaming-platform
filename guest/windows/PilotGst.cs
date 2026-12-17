using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Net;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;

public sealed class PilotGst : IDisposable
{
    const string Gst = "gstreamer-1.0-0.dll";
    const string GObject = "gobject-2.0-0.dll";
    const string GLib = "glib-2.0-0.dll";
    const string GstWebRTC = "gstwebrtc-1.0-0.dll";
    const string GstApp = "gstapp-1.0-0.dll";
    const string MotionLabel = "cg-pilot-motion";
    const string ControlLabel = "cg-pilot-control";
    const string TelemetryLabel = "cg-pilot-telemetry";
    const CallingConvention C = CallingConvention.Cdecl;
    const double ProofLifetimeMs = 300;
    const double ProofIntervalMs = 65;
    // GstBuffer's public Windows x64 ABI places pts after GstMiniObject and pool.
    const int GstBufferPtsOffset = 72;

    [UnmanagedFunctionPointer(C)]
    delegate void ConsumerAdded(IntPtr sink, IntPtr peer, IntPtr webrtc, IntPtr user);
    [UnmanagedFunctionPointer(C)]
    delegate void MessageString(IntPtr channel, IntPtr text, IntPtr user);
    [UnmanagedFunctionPointer(C)]
    delegate void ChannelClosed(IntPtr channel, IntPtr user);
    [UnmanagedFunctionPointer(C)]
    delegate void Notify(IntPtr element, IntPtr property, IntPtr user);
    [UnmanagedFunctionPointer(C)]
    delegate int PayloaderSetup(IntPtr sink, IntPtr peer, IntPtr stream, IntPtr payloader, IntPtr user);
    [UnmanagedFunctionPointer(C)]
    delegate int PadProbe(IntPtr pad, IntPtr info, IntPtr user);
    [UnmanagedFunctionPointer(C)]
    delegate void DeepElementAdded(IntPtr bin, IntPtr parent, IntPtr element, IntPtr user);
    [UnmanagedFunctionPointer(C)]
    delegate int NewSample(IntPtr sink, IntPtr user);

    [DllImport(Gst, CallingConvention=C)] static extern void gst_init(IntPtr argc, IntPtr argv);
    [DllImport(Gst, CallingConvention=C)] static extern IntPtr gst_parse_launch(string description, out IntPtr error);
    [DllImport(Gst, CallingConvention=C)] static extern IntPtr gst_bin_get_by_name(IntPtr bin, string name);
    [DllImport(Gst, CallingConvention=C)] static extern IntPtr gst_object_get_name(IntPtr element);
    [DllImport(Gst, CallingConvention=C)] static extern IntPtr gst_element_get_static_pad(IntPtr element, string name);
    [DllImport(Gst, CallingConvention=C)] static extern IntPtr gst_pad_get_peer(IntPtr pad);
    [DllImport(Gst, CallingConvention=C)] static extern IntPtr gst_ghost_pad_get_target(IntPtr pad);
    [DllImport(Gst, CallingConvention=C)] static extern UIntPtr gst_ghost_pad_get_type();
    [DllImport(Gst, CallingConvention=C)] static extern IntPtr gst_pad_get_parent_element(IntPtr pad);
    [DllImport(Gst, CallingConvention=C)] static extern IntPtr gst_object_get_parent(IntPtr obj);
    [DllImport(Gst, CallingConvention=C)] static extern IntPtr gst_object_ref(IntPtr obj);
    [DllImport(Gst, CallingConvention=C)] static extern IntPtr gst_element_get_clock(IntPtr element);
    [DllImport(Gst, CallingConvention=C)] static extern ulong gst_clock_get_time(IntPtr clock);
    [DllImport(Gst, CallingConvention=C)] static extern ulong gst_element_get_base_time(IntPtr element);
    [DllImport(Gst, CallingConvention=C)] static extern IntPtr gst_query_new_latency();
    [DllImport(Gst, CallingConvention=C)] static extern int gst_element_query(IntPtr element, IntPtr query);
    [DllImport(Gst, CallingConvention=C)] static extern void gst_query_parse_latency(IntPtr query, out int live, out ulong min, out ulong max);
    [DllImport(Gst, CallingConvention=C)] static extern UIntPtr gst_pad_add_probe(IntPtr pad, uint mask, PadProbe callback, IntPtr user, IntPtr destroy);
    [DllImport(Gst, CallingConvention=C)] static extern IntPtr gst_pad_probe_info_get_buffer(IntPtr info);
    [DllImport(Gst, CallingConvention=C)] static extern IntPtr gst_pad_probe_info_get_buffer_list(IntPtr info);
    [DllImport(Gst, CallingConvention=C)] static extern uint gst_buffer_list_length(IntPtr list);
    [DllImport(Gst, CallingConvention=C)] static extern IntPtr gst_buffer_list_get(IntPtr list, uint index);
    [DllImport(Gst, CallingConvention=C)] static extern UIntPtr gst_buffer_extract(IntPtr buffer, UIntPtr offset, [Out] byte[] data, UIntPtr size);
    [DllImport(Gst, CallingConvention=C)] static extern UIntPtr gst_buffer_get_size(IntPtr buffer);
    [DllImport(GstApp, CallingConvention=C)] static extern IntPtr gst_app_sink_pull_sample(IntPtr sink);
    [DllImport(Gst, CallingConvention=C)] static extern IntPtr gst_sample_get_buffer(IntPtr sample);
    [DllImport(Gst, CallingConvention=C)] static extern IntPtr gst_element_get_bus(IntPtr element);
    [DllImport(Gst, CallingConvention=C)] static extern int gst_element_set_state(IntPtr element, int state);
    [DllImport(Gst, CallingConvention=C)] static extern IntPtr gst_bus_timed_pop_filtered(IntPtr bus, ulong timeout, uint types);
    [DllImport(Gst, CallingConvention=C)] static extern void gst_message_parse_error(IntPtr message, out IntPtr error, out IntPtr debug);
    [DllImport(Gst, CallingConvention=C)] static extern void gst_mini_object_unref(IntPtr obj);
    [DllImport(Gst, CallingConvention=C)] static extern IntPtr gst_structure_new_from_string(string description);
    [DllImport(Gst, CallingConvention=C)] static extern void gst_structure_free(IntPtr structure);
    [DllImport(GObject, CallingConvention=C)] static extern UIntPtr g_signal_connect_data(
        IntPtr instance, string signal, IntPtr callback, IntPtr data, IntPtr destroy, uint flags);
    [DllImport(GObject, CallingConvention=C)] static extern void g_signal_emit_by_name(
        IntPtr instance, string signal, string label, IntPtr options, out IntPtr channel);
    [DllImport(GObject, CallingConvention=C, EntryPoint="g_signal_emit_by_name")] static extern void GetIndexedObject(
        IntPtr instance, string signal, int index, out IntPtr value);
    [DllImport(GObject, CallingConvention=C)] static extern void g_object_unref(IntPtr obj);
    [DllImport(GObject, CallingConvention=C)] static extern void g_object_get(
        IntPtr obj, string property, out IntPtr value, IntPtr end);
    [DllImport(GObject, CallingConvention=C, EntryPoint="g_object_get")] static extern void GetUIntProperty(
        IntPtr obj, string property, out uint value, IntPtr end);
    [DllImport(GObject, CallingConvention=C, EntryPoint="g_object_get")] static extern void GetInt64Property(
        IntPtr obj, string property, out long value, IntPtr end);
    [DllImport(GObject, CallingConvention=C, EntryPoint="g_object_set")] static extern void SetIntProperty(
        IntPtr obj, string property, int value, IntPtr end);
    [DllImport(GObject, CallingConvention=C, EntryPoint="g_object_set")] static extern void SetUIntProperty(
        IntPtr obj, string property, uint value, IntPtr end);
    [DllImport(GObject, CallingConvention=C, EntryPoint="g_object_set")] static extern void SetStringProperty(
        IntPtr obj, string property, string value, IntPtr end);
    [DllImport(GObject, CallingConvention=C)] static extern int g_type_check_instance_is_a(IntPtr instance, UIntPtr type);
    [DllImport(GLib, CallingConvention=C)] static extern void g_error_free(IntPtr error);
    [DllImport(GLib, CallingConvention=C)] static extern void g_free(IntPtr pointer);
    [DllImport(GstWebRTC, CallingConvention=C)] static extern void gst_webrtc_data_channel_send_string(IntPtr channel, string message);

    const string GstSdp = "gstsdp-1.0-0.dll";
    const string GstRtp = "gstrtp-1.0-0.dll";

    [UnmanagedFunctionPointer(C)]
    delegate IntPtr AuxSender(IntPtr peer, IntPtr transport, IntPtr user);

    [DllImport(Gst, CallingConvention=C)] static extern IntPtr gst_element_factory_make(string name, string instance);
    [DllImport("kernel32.dll")] static extern bool GetProcessTimes(
        IntPtr process, out long created, out long exited, out long kernel, out long user);
    [DllImport("kernel32.dll")] static extern bool GetSystemTimes(
        out long idle, out long kernel, out long user);
    [StructLayout(LayoutKind.Sequential)]
    struct NvmlUtilization { public uint Gpu; public uint Memory; }
    [StructLayout(LayoutKind.Sequential)]
    struct NvmlMemory { public ulong Total; public ulong Free; public ulong Used; }
    [DllImport("nvml.dll")] static extern int nvmlInit_v2();
    [DllImport("nvml.dll")] static extern int nvmlDeviceGetHandleByIndex_v2(
        uint index, out IntPtr device);
    [DllImport("nvml.dll")] static extern int nvmlDeviceGetUtilizationRates(
        IntPtr device, out NvmlUtilization utilization);
    [DllImport("nvml.dll")] static extern int nvmlDeviceGetMemoryInfo(
        IntPtr device, out NvmlMemory memory);
    [DllImport(Gst, CallingConvention=C)] static extern IntPtr gst_pad_get_current_caps(IntPtr pad);
    [DllImport(Gst, CallingConvention=C)] static extern IntPtr gst_caps_from_string(string caps);
    [DllImport(Gst, CallingConvention=C)] static extern IntPtr gst_event_new_stream_start(string streamId);
    [DllImport(Gst, CallingConvention=C)] static extern IntPtr gst_event_new_caps(IntPtr caps);
    [DllImport(Gst, CallingConvention=C)] static extern int gst_pad_push_event(IntPtr pad, IntPtr capsEvent);
    [DllImport(Gst, CallingConvention=C)] static extern IntPtr gst_promise_new();
    [DllImport(Gst, CallingConvention=C)] static extern int gst_promise_wait(IntPtr promise);
    [DllImport(Gst, CallingConvention=C)] static extern IntPtr gst_promise_get_reply(IntPtr promise);
    [DllImport(Gst, CallingConvention=C)] static extern IntPtr gst_structure_get_value(IntPtr structure, string field);
    [DllImport(GObject, CallingConvention=C)] static extern IntPtr g_value_get_boxed(IntPtr value);
    [DllImport(GObject, CallingConvention=C, EntryPoint="g_signal_emit_by_name")] static extern void EmitPointers(
        IntPtr instance, string signal, IntPtr first, IntPtr second);
    [DllImport(GObject, CallingConvention=C, EntryPoint="g_signal_emit_by_name")] static extern void AddExtension(
        IntPtr instance, string signal, IntPtr extension);
    [DllImport(GstSdp, CallingConvention=C)] static extern IntPtr gst_sdp_message_as_text(IntPtr message);
    [DllImport(GstSdp, CallingConvention=C)] static extern int gst_sdp_message_new_from_text(string text, out IntPtr message);
    [DllImport(GstSdp, CallingConvention=C)] static extern int gst_sdp_message_free(IntPtr message);
    [DllImport(GstWebRTC, CallingConvention=C)] static extern IntPtr gst_webrtc_session_description_new(int type, IntPtr message);
    [DllImport(GstWebRTC, CallingConvention=C)] static extern void gst_webrtc_session_description_free(IntPtr description);
    [DllImport(GstRtp, CallingConvention=C)] static extern IntPtr gst_rtp_header_extension_create_from_uri(string uri);
    [DllImport(GstRtp, CallingConvention=C)] static extern void gst_rtp_header_extension_set_id(IntPtr extension, uint id);
    [DllImport(Gst, CallingConvention=C)] static extern int gst_mini_object_is_writable(IntPtr obj);
    [DllImport(Gst, CallingConvention=C)] static extern IntPtr gst_mini_object_copy(IntPtr obj);
    [DllImport(Gst, CallingConvention=C)] static extern void gst_pad_probe_info_set_buffer(IntPtr info, IntPtr buffer);
    [DllImport(Gst, CallingConvention=C)] static extern void gst_pad_probe_info_set_buffer_list(IntPtr info, IntPtr list);
    [DllImport(Gst, CallingConvention=C)] static extern IntPtr gst_buffer_list_get_writable(IntPtr list, uint index);
    [DllImport(GstRtp, CallingConvention=C)] static extern int gst_rtp_buffer_map(IntPtr buffer, int flags, ref RtpBuffer rtp);
    [DllImport(GstRtp, CallingConvention=C)] static extern void gst_rtp_buffer_unmap(ref RtpBuffer rtp);
    [DllImport(GstRtp, CallingConvention=C)] static extern byte gst_rtp_buffer_get_payload_type(ref RtpBuffer rtp);
    [DllImport(GstRtp, CallingConvention=C)] static extern int gst_rtp_buffer_add_extension_onebyte_header(
        ref RtpBuffer rtp, byte id, byte[] data, uint size);

    // Public GStreamer 1.28 x64 ABI: pointer/state, eight pointer-sized slots,
    // and four 104-byte GstMapInfo entries.
    [StructLayout(LayoutKind.Sequential, Size=496)]
    struct RtpBuffer { public IntPtr buffer; }

    readonly AuxSender onDirectAux;
    readonly PadProbe onPlayout;
    IntPtr directPacer;
    bool directSender;
    bool directAudio;
    bool separateAudioSync;
    int playoutMaxMs;
    int playoutNegotiated;
    const byte PlayoutId = 3;
    const string PlayoutUri = "http://www.webrtc.org/experiments/rtp-hdrext/playout-delay";
    const string TwccUri = "http://www.ietf.org/id/draft-holmer-rmcat-transport-wide-cc-extensions-01";

    [StructLayout(LayoutKind.Sequential)]
    struct GError { public uint domain; public int code; public IntPtr message; }

    public sealed class Packet
    {
        public long Sequence;
        public string Json;
        public long ReceivedUtcMs;
        public long ReceiveTick;
        public long MailboxTick;
        public double ProofAgeMs;
        public bool Motion;
        public double AgeMs { get { return 1000.0 * (Stopwatch.GetTimestamp() - ReceiveTick) / Stopwatch.Frequency; } }
    }

    readonly ConsumerAdded consumer;
    readonly MessageString onMessage;
    readonly ChannelClosed onOpen;
    readonly ChannelClosed onClose;
    readonly Notify onRate;
    readonly Notify onTrace;
    readonly PayloaderSetup onPayloader;
    readonly PadProbe onRtp;
    readonly PadProbe onPacketize;
    readonly PadProbe onAppsrc;
    readonly PadProbe onPacer;
    readonly PadProbe onFec;
    readonly DeepElementAdded onWebRtcElement;
    readonly PadProbe afterWhipClock;
    readonly NewSample onPixels;
    readonly object visualLock = new object();
    byte[] lastPixels, visualReference;
    long visualSequence;
    long visualStart;
    long firstVisualTick;
    bool tracing;
    bool reportedLatency;
    string pipelineLatency;
    string audioSourceLatency;
    bool unsyncedWhipVideo;
    bool inspectedWhipClock;
    double whipClockEnteredMs;
    IntPtr encodedQueue;
    IntPtr videoEncoder, gccEstimator;
    uint directVideoSsrc;
    uint directAudioSsrc;
    bool followGcc;
    int requestedVideoKbps;
    int minimumAdaptiveKbps = 1000;
    long lastRateSample;
    long packetizerBytes, pacerBytes, pacerInputBytes;
    readonly long[] pacerPayloadTypeBytes = new long[128];
    long pacerPaddingPacketBytes;
    long fecPackets, fecBytes, beforeRedPackets, beforeRedBytes;
    int fecPercent, observedFecPercent = -1, observedImportantFecPercent = -1;
    int frameTraceCapacity = 8192;
    readonly Queue<string> frameTrace = new Queue<string>();
    readonly object mailbox = new object();
    readonly AutoResetEvent inputReady = new AutoResetEvent(false);
    bool disposing;
    volatile bool telemetryRequested;
    volatile bool telemetryOpen;
    IntPtr telemetryChannel;
    readonly object metricsLock = new object();
    readonly Dictionary<long, double> captureTimesByPts = new Dictionary<long, double>();
    readonly Queue<KeyValuePair<long, double>> captureOrder =
        new Queue<KeyValuePair<long, double>>();
    readonly Queue<double> encodeStarts = new Queue<double>();
    readonly Queue<double> encodeEnds = new Queue<double>();
    readonly List<double> captureLatencies = new List<double>();
    readonly List<double> encodeLatencies = new List<double>();
    readonly List<double> packetizeLatencies = new List<double>();
    long captureCount, encodeCount, lastMetricCapture, lastMetricEncode;
    long lastMetricsAt, lastMetricPacketBytes;
    double captureFps, encodeFps, videoBitrateKbps;
    long lastCpuIdle, lastCpuKernel, lastCpuUser;
    bool cpuSampleReady;
    bool nvmlTried, nvmlReady;
    IntPtr nvmlDevice;
    readonly Queue<KeyValuePair<string, long>> proofs = new Queue<KeyValuePair<string, long>>();
    readonly Queue<Packet> controlUpdates = new Queue<Packet>();
    long lastProof;
    long lastClockRequest;
    long clockRequest;
    long clockReceived;
    volatile bool channelOpen;
    volatile bool controlOpen;
    volatile bool channelOpened;
    long highest = -1;
    long highestControl = -1;
    Packet packet, controls;
    long lastTraceFlush;
    IntPtr pipeline, bus, channel, controlChannel;
    string endpoint;
    Timer leaseWatch;
    int checkingLease;
    int leaseErrors;
    volatile bool leaseLost;

    public bool LeaseLost { get { return leaseLost; } }

    public PilotGst()
    {
        consumer = AddConsumer;
        onDirectAux = DirectAux;
        onPlayout = WritePlayout;
        onMessage = Receive;
        onOpen = OpenChannel;
        onClose = CloseChannel;
        onRate = PrintRate;
        onTrace = TraceFrame;
        onPayloader = AttachRtp;
        afterWhipClock = TraceWhipClock;
        onRtp = TraceRtp;
        onPacketize = TracePacketizerInput;
        onAppsrc = TraceAppsrc;
        onPacer = TracePacer;
        onFec = TraceFec;
        onWebRtcElement = OnWebRtcElement;
        onPixels = TracePixels;
    }

    static void Connect(IntPtr instance, string signal, Delegate callback)
    {
        if (g_signal_connect_data(instance, signal, Marshal.GetFunctionPointerForDelegate(callback),
                                  IntPtr.Zero, IntPtr.Zero, 0) == UIntPtr.Zero)
            throw new InvalidOperationException("GStreamer signal unavailable: " + signal);
    }

    int WritePlayout(IntPtr pad, IntPtr info, IntPtr user)
    {
        if (Volatile.Read(ref playoutNegotiated) == 0) return 1;
        uint kind = (uint)Marshal.ReadInt32(info);
        if ((kind & 16) != 0)
        {
            IntPtr buffer = gst_pad_probe_info_get_buffer(info);
            if (buffer == IntPtr.Zero) return 1;
            if (gst_mini_object_is_writable(buffer) == 0)
            {
                buffer = gst_mini_object_copy(buffer);
                if (buffer == IntPtr.Zero) return 1;
                gst_pad_probe_info_set_buffer(info, buffer);
            }
            WritePlayoutPacket(buffer);
        }
        else if ((kind & 32) != 0)
        {
            IntPtr list = gst_pad_probe_info_get_buffer_list(info);
            if (list == IntPtr.Zero) return 1;
            if (gst_mini_object_is_writable(list) == 0)
            {
                list = gst_mini_object_copy(list);
                if (list == IntPtr.Zero) return 1;
                gst_pad_probe_info_set_buffer_list(info, list);
            }
            for (uint index = 0; index < gst_buffer_list_length(list); index++)
                WritePlayoutPacket(gst_buffer_list_get_writable(list, index));
        }
        return 1;
    }

    void WritePlayoutPacket(IntPtr buffer)
    {
        var rtp = new RtpBuffer();
        if (buffer == IntPtr.Zero || gst_rtp_buffer_map(buffer, 3, ref rtp) == 0) return;
        try
        {
            byte payloadType = gst_rtp_buffer_get_payload_type(ref rtp);
            if (payloadType != 96 && payloadType != 97 && payloadType != 111) return;
            byte[] limits = { 0, 0, (byte)(playoutMaxMs / 10) };
            gst_rtp_buffer_add_extension_onebyte_header(ref rtp, PlayoutId, limits, 3);
        }
        finally { gst_rtp_buffer_unmap(ref rtp); }
    }

    static bool HasPlayout(string sdp)
    {
        return Array.Exists(sdp.Split('\n'), line =>
            line.TrimEnd('\r') == "a=extmap:" + PlayoutId + " " + PlayoutUri);
    }

    public void Start(string description, string privateEndpoint, bool unsyncedVideo, bool lan,
                      int requestedFecPercent, int videoKbps, int playoutDelayMs,
                      bool separateAudio)
    {
        Start(description, privateEndpoint, unsyncedVideo, lan, requestedFecPercent,
              videoKbps, playoutDelayMs, separateAudio, false);
    }

    public void Start(string description, string privateEndpoint, bool unsyncedVideo, bool lan,
                      int requestedFecPercent, int videoKbps, int playoutDelayMs,
                      bool separateAudio, bool telemetry)
    {
        if (playoutDelayMs != 0 && playoutDelayMs != 10 &&
                playoutDelayMs != 20 && playoutDelayMs != 30)
            throw new InvalidOperationException("Unsupported RTP playout-delay limit.");
        playoutMaxMs = playoutDelayMs;
        separateAudioSync = separateAudio;
        telemetryRequested = telemetry;
        endpoint = privateEndpoint;
        fecPercent = requestedFecPercent;
        gst_init(IntPtr.Zero, IntPtr.Zero);
        IntPtr error;
        pipeline = gst_parse_launch(description, out error);
        if (error != IntPtr.Zero) throw new InvalidOperationException(TakeError(error));
        if (pipeline == IntPtr.Zero) throw new InvalidOperationException("GStreamer pipeline unavailable.");
        directSender = description.Contains("name=direct_sender ");
        directAudio = directSender && description.Contains("name=direct_audio_pay ");
        if (separateAudioSync && !directAudio)
            throw new InvalidOperationException("Separate audio sync requires the direct audio track.");
        // A 24-command diagnostic spans longer than the default trace ring.
        if ((lan || directSender) && requestedFecPercent == 10) frameTraceCapacity = 65536;
        bool directStun = directSender && description.Contains("stun-server=stun://31.97.46.227:27049 ");
        if (directSender && ((!lan && !directStun) || requestedFecPercent != 10))
            throw new InvalidOperationException("Direct sender requires an explicitly authorized QA ICE route.");
        if (lan && !directSender)
        {
            IntPtr sender = gst_bin_get_by_name(pipeline, "sender");
            if (sender == IntPtr.Zero) throw new InvalidOperationException("Missing private LAN sender.");
            try { SetStringProperty(sender, "stun-server", null, IntPtr.Zero); }
            finally { g_object_unref(sender); }
        }
        bus = gst_element_get_bus(pipeline);
        if (!directSender) Attach("sender", "consumer-added", consumer);
        Attach("capture_rate", "notify::last-message", onRate);
        Attach("encode_rate", "notify::last-message", onRate);
        // The WGC path has no trace_dxgi element; gate on the common
        // trace_selected identity so capture/encode/parse stage timestamps are
        // emitted for both DXGI and WGC capture.
        tracing = description.Contains("name=trace_selected");
        unsyncedWhipVideo = tracing && unsyncedVideo;
        requestedVideoKbps = videoKbps;
        if (tracing)
        {
            videoEncoder = gst_bin_get_by_name(pipeline, "pilot_adaptive_nvenc");
            followGcc = videoEncoder != IntPtr.Zero;
            if (!followGcc) videoEncoder = gst_bin_get_by_name(pipeline, "pilot_nvenc");
            encodedQueue = gst_bin_get_by_name(pipeline, "pilot_encoded_queue");
            // trace_dxgi only exists on the DXGI capture path; trace_selected is
            // the common capture-output identity for both DXGI and WGC.
            foreach (string stage in new[] { "trace_selected", "trace_encode_in", "trace_encode_out", "trace_parse_out", "trace_whip" })
                Attach(stage, "notify::last-message", onTrace);
            if (description.Contains("name=trace_audio_encode_out"))
            {
                Attach("trace_audio_encode_out", "notify::last-message", onTrace);
                Attach("trace_wasapi_out", "notify::last-message", onTrace);
            }
            if (!directSender) Attach("sender", "payloader-setup", onPayloader);
            // pilot_pixels only exists outside the auth phase (the auth
            // pipeline skips the pixel probe), so attach it conditionally.
            if (description.Contains("name=pilot_pixels"))
                Attach("pilot_pixels", "new-sample", onPixels);
        }
        if (directSender) ConfigureDirect();
        if (gst_element_set_state(pipeline, 4) == 0)
            throw new InvalidOperationException(CheckError() ?? "GStreamer could not enter PLAYING.");
        if (directSender) NegotiateDirect();
        leaseWatch = new Timer(CheckLease, null, 0, 200);
    }

    public bool DirectSender { get { return directSender; } }

    IntPtr DirectAux(IntPtr peer, IntPtr transport, IntPtr user)
    {
        return gst_object_ref(directPacer);
    }

    void ConfigureDirect()
    {
        IntPtr peer = gst_bin_get_by_name(pipeline, "direct_sender");
        IntPtr pay = gst_bin_get_by_name(pipeline, "direct_pay");
        try
        {
            if (peer == IntPtr.Zero || pay == IntPtr.Zero)
                throw new InvalidOperationException("Direct sender or packetizer is missing.");
            directVideoSsrc = (uint)(Guid.NewGuid().GetHashCode() & 0x7fffffff);
            if (directVideoSsrc == 0) directVideoSsrc = 1;
            SetUIntProperty(pay, "ssrc", directVideoSsrc, IntPtr.Zero);
            ConfigureIcePortRange(peer);
            directPacer = gst_element_factory_make("rtpgccbwe", "rtpgccbwe_direct");
            if (directPacer == IntPtr.Zero)
                throw new InvalidOperationException("GCC is required for the direct sender.");
            int pacedKbps = requestedVideoKbps > 0 ? requestedVideoKbps : 5000;
            // A sparse static desktop gives GCC too little traffic to measure
            // the path and previously collapsed the 1440p encoder to a few
            // Mbps. Keep a quality floor, while leaving headroom up to the
            // requested rate for adaptation. The pacer ceiling includes RTP
            // and recovery overhead.
            minimumAdaptiveKbps = Math.Max(
                requestedVideoKbps >= 8000 ? 8000 : 1000,
                requestedVideoKbps > 0 ? requestedVideoKbps / 2 : 1000);
            if (requestedVideoKbps > 0)
                minimumAdaptiveKbps = Math.Min(requestedVideoKbps, minimumAdaptiveKbps);
            SetIntProperty(
                directPacer, "min-bitrate",
                Math.Max(1000000, minimumAdaptiveKbps * 1250), IntPtr.Zero);
            // Start at the nominal CBR rate: pacing below the encode rate
            // forces a standing backlog in front of webrtcbin until GCC ramps.
            SetIntProperty(directPacer, "estimated-bitrate", Math.Max(1000000, pacedKbps * 1000), IntPtr.Zero);
            SetIntProperty(directPacer, "max-bitrate", pacedKbps * 1250, IntPtr.Zero);
            Connect(peer, "request-aux-sender", onDirectAux);
            IntPtr transceiver;
            GetIndexedObject(peer, "get-transceiver", 0, out transceiver);
            if (transceiver == IntPtr.Zero)
                throw new InvalidOperationException("Direct sender has no video transceiver.");
            try
            {
                SetIntProperty(transceiver, "direction", 2, IntPtr.Zero); // sendonly
                SetIntProperty(transceiver, "do-nack", 1, IntPtr.Zero);
                SetIntProperty(transceiver, "fec-type", 1, IntPtr.Zero); // ULP RED
                SetIntProperty(transceiver, "fec-percentage", fecPercent, IntPtr.Zero);
            }
            finally { g_object_unref(transceiver); }

            IntPtr extension = gst_rtp_header_extension_create_from_uri(TwccUri);
            if (extension == IntPtr.Zero)
                throw new InvalidOperationException("Transport-wide congestion feedback is required.");
            try
            {
                gst_rtp_header_extension_set_id(extension, 1);
                AddExtension(pay, "add-extension", extension);
            }
            finally { g_object_unref(extension); }
            if (playoutMaxMs > 0)
            {
                IntPtr output = gst_element_get_static_pad(directPacer, "src");
                if (output == IntPtr.Zero)
                    throw new InvalidOperationException("Direct pacer RTP output is missing.");
                try { gst_pad_add_probe(output, 16 | 32, onPlayout, IntPtr.Zero, IntPtr.Zero); }
                finally { g_object_unref(output); }
            }
            AttachRtpPads("video_0", pay);
            IntPtr audioPay = gst_bin_get_by_name(pipeline, "direct_audio_pay");
            if (audioPay != IntPtr.Zero)
            {
                try
                {
                    directAudioSsrc = (uint)(Guid.NewGuid().GetHashCode() & 0x7fffffff);
                    if (directAudioSsrc == 0) directAudioSsrc = 1;
                    SetUIntProperty(audioPay, "ssrc", directAudioSsrc, IntPtr.Zero);
                    if (separateAudioSync)
                    {
                        IntPtr audioPad = gst_element_get_static_pad(peer, "sink_1");
                        if (audioPad == IntPtr.Zero)
                            throw new InvalidOperationException("Direct audio pad is missing.");
                        try { SetStringProperty(audioPad, "msid", "pcg-cs2-audio", IntPtr.Zero); }
                        finally { g_object_unref(audioPad); }
                    }
                    IntPtr audioTransceiver;
                    GetIndexedObject(peer, "get-transceiver", 1, out audioTransceiver);
                    if (audioTransceiver == IntPtr.Zero)
                        throw new InvalidOperationException("Direct audio transceiver is missing.");
                    try { SetIntProperty(audioTransceiver, "direction", 2, IntPtr.Zero); }
                    finally { g_object_unref(audioTransceiver); }
                    AttachRtpPads("audio_0", audioPay);
                }
                finally { g_object_unref(audioPay); }
            }
        }
        finally
        {
            if (pay != IntPtr.Zero) g_object_unref(pay);
            if (peer != IntPtr.Zero) g_object_unref(peer);
        }
    }

    static void ConfigureIcePortRange(IntPtr peer)
    {
        string minimum = Environment.GetEnvironmentVariable("PCG_WEBRTC_PORT_MIN");
        string maximum = Environment.GetEnvironmentVariable("PCG_WEBRTC_PORT_MAX");
        if (String.IsNullOrEmpty(minimum) && String.IsNullOrEmpty(maximum)) return;
        int minPort, maxPort;
        if (!Int32.TryParse(minimum, out minPort) || !Int32.TryParse(maximum, out maxPort) ||
            minPort < 1024 || minPort > maxPort || maxPort > 65535)
            throw new InvalidOperationException("Invalid authorized WebRTC UDP port range.");
        IntPtr agent;
        g_object_get(peer, "ice-agent", out agent, IntPtr.Zero);
        if (agent == IntPtr.Zero) throw new InvalidOperationException("WebRTC ICE agent is unavailable.");
        try
        {
            SetUIntProperty(agent, "min-rtp-port", (uint)minPort, IntPtr.Zero);
            SetUIntProperty(agent, "max-rtp-port", (uint)maxPort, IntPtr.Zero);
            uint actualMin, actualMax;
            GetUIntProperty(agent, "min-rtp-port", out actualMin, IntPtr.Zero);
            GetUIntProperty(agent, "max-rtp-port", out actualMax, IntPtr.Zero);
            if (actualMin != (uint)minPort || actualMax != (uint)maxPort)
                throw new InvalidOperationException(
                    "WebRTC ICE ignored the authorized UDP port range.");
            Console.WriteLine(string.Format(CultureInfo.InvariantCulture,
                "QA direct ICE UDP port range {0}-{1}", minPort, maxPort));
        }
        finally { g_object_unref(agent); }
    }

    static void RequirePromise(IntPtr promise)
    {
        if (gst_promise_wait(promise) != 2)
            throw new InvalidOperationException("WebRTC operation did not reply.");
        IntPtr reply = gst_promise_get_reply(promise);
        if (reply != IntPtr.Zero && gst_structure_get_value(reply, "error") != IntPtr.Zero)
            throw new InvalidOperationException("WebRTC operation rejected the session description.");
    }

    static void ApplyDescription(IntPtr peer, string action, IntPtr description)
    {
        IntPtr promise = gst_promise_new();
        try
        {
            EmitPointers(peer, action, description, promise);
            RequirePromise(promise);
        }
        finally { gst_mini_object_unref(promise); }
    }

    void NegotiateDirect()
    {
        IntPtr peer = gst_bin_get_by_name(pipeline, "direct_sender");
        try
        {
            // Official dialogs can be static. Do not make ICE/SDP wait for the
            // first WGC frame; pin the reviewed RTP caps and negotiate before
            // media starts flowing.
            if (!SetDirectRtpCaps(peer, "sink_0", DirectVideoCaps(), "pcg-direct-video"))
                throw new InvalidOperationException("Direct video RTP caps were rejected.");
            WaitForDirectCaps(peer, "sink_0");
            IntPtr audioPad = gst_element_get_static_pad(peer, "sink_1");
            bool hasAudio = audioPad != IntPtr.Zero;
            if (hasAudio)
            {
                g_object_unref(audioPad);
                if (!SetDirectRtpCaps(peer, "sink_1", DirectAudioCaps(), "pcg-direct-audio"))
                    throw new InvalidOperationException("Direct audio RTP caps were rejected.");
                WaitForDirectCaps(peer, "sink_1");
            }
            AddConsumer(IntPtr.Zero, IntPtr.Zero, peer, IntPtr.Zero);
            if (channel == IntPtr.Zero || controlChannel == IntPtr.Zero)
                throw new InvalidOperationException("Direct sender could not create both input channels.");
            IntPtr offerPromise = gst_promise_new();
            try
            {
                EmitPointers(peer, "create-offer", IntPtr.Zero, offerPromise);
                RequirePromise(offerPromise);
                IntPtr reply = gst_promise_get_reply(offerPromise);
                IntPtr value = reply == IntPtr.Zero ? IntPtr.Zero : gst_structure_get_value(reply, "offer");
                if (value == IntPtr.Zero) throw new InvalidOperationException("WebRTC offer missing.");
                ApplyDescription(peer, "set-local-description", g_value_get_boxed(value));
            }
            finally { gst_mini_object_unref(offerPromise); }
            WaitForDirectCondition(delegate
            {
                uint state;
                GetUIntProperty(peer, "ice-gathering-state", out state, IntPtr.Zero);
                return state == 2;
            }, "ICE gathering");

            IntPtr local;
            g_object_get(peer, "local-description", out local, IntPtr.Zero);
            if (local == IntPtr.Zero) throw new InvalidOperationException("Local SDP missing.");
            string offer;
            try
            {
                IntPtr text = gst_sdp_message_as_text(Marshal.ReadIntPtr(local, IntPtr.Size));
                if (text == IntPtr.Zero) throw new InvalidOperationException("Local SDP was empty.");
                try { offer = Marshal.PtrToStringAnsi(text); }
                finally { g_free(text); }
            }
            finally { gst_webrtc_session_description_free(local); }

            if (!offer.Contains(TwccUri) || !offer.Contains("transport-cc") || !offer.Contains("a=candidate:"))
                throw new InvalidOperationException(
                    "Direct SDP lacks ICE or congestion feedback " +
                    "(twcc=" + offer.Contains(TwccUri) +
                    ", transport-cc=" + offer.Contains("transport-cc") +
                    ", candidate=" + offer.Contains("a=candidate:") +
                    ", ssrc=" + offer.Contains("a=ssrc:") + ").");
            if (separateAudioSync && !offer.Contains("msid:pcg-cs2-audio"))
                throw new InvalidOperationException("Direct audio SDP lacks the separate stream ID.");
            if (playoutMaxMs > 0 && !HasPlayout(offer))
                throw new InvalidOperationException("Direct SDP lacks the playout-delay extension.");
            string answer = ExchangeDirectOffer(offer);
            if (hasAudio && !AcceptsDirectAudio(answer))
                throw new InvalidOperationException("Browser did not accept the direct audio track.");
            if (playoutMaxMs > 0 && !HasPlayout(answer))
                throw new InvalidOperationException("Browser did not negotiate the playout-delay extension.");
            // Chrome may reuse the offered extmap while omitting unsupported feedback formats.
            if (!answer.Contains(TwccUri) || !answer.Contains("transport-cc"))
                throw new InvalidOperationException("Browser did not negotiate congestion feedback.");
            IntPtr message;
            if (gst_sdp_message_new_from_text(answer, out message) != 0 || message == IntPtr.Zero)
                throw new InvalidOperationException("Browser SDP could not be parsed.");
            IntPtr desc = gst_webrtc_session_description_new(3, message); // answer
            if (desc == IntPtr.Zero)
            {
                gst_sdp_message_free(message);
                throw new InvalidOperationException("Browser SDP could not be applied.");
            }
            try { ApplyDescription(peer, "set-remote-description", desc); }
            finally { gst_webrtc_session_description_free(desc); }
            if (playoutMaxMs > 0)
            {
                Volatile.Write(ref playoutNegotiated, 1);
                Console.WriteLine("QA direct RTP playout-delay negotiated: 0-" + playoutMaxMs + " ms");
            }
            Console.WriteLine("QA direct webrtcbin SDP accepted with TWCC");
        }
        finally { g_object_unref(peer); }
    }

    static bool AcceptsDirectAudio(string answer)
    {
        foreach (string line in answer.Split('\n'))
        {
            if (!line.StartsWith("m=audio ", StringComparison.Ordinal)) continue;
            string[] fields = line.TrimEnd('\r').Split(' ');
            uint port;
            return fields.Length >= 4 && UInt32.TryParse(fields[1], out port) && port > 0;
        }
        return false;
    }

    string DirectVideoCaps()
    {
        string caps = "application/x-rtp,media=video,encoding-name=H264,clock-rate=90000," +
            "payload=96,rtcp-fb-transport-cc=(boolean)true," +
            "ssrc=(uint)" + directVideoSsrc +
            ",extmap-1=(string)" + TwccUri;
        if (playoutMaxMs > 0)
            caps += ",extmap-3=(string)" + PlayoutUri;
        return caps;
    }

    string DirectAudioCaps()
    {
        string caps = "application/x-rtp,media=audio,encoding-name=OPUS,clock-rate=48000,payload=111," +
            "ssrc=(uint)" + directAudioSsrc;
        caps += ",extmap-1=(string)" + TwccUri;
        if (playoutMaxMs > 0)
            caps += ",extmap-3=(string)" + PlayoutUri;
        return caps;
    }

    static bool SetDirectRtpCaps(
        IntPtr peer, string name, string value, string streamId)
    {
        IntPtr pad = gst_element_get_static_pad(peer, name);
        if (pad == IntPtr.Zero) return false;
        try
        {
            IntPtr caps = gst_caps_from_string(value);
            if (caps == IntPtr.Zero) return false;
            try
            {
                IntPtr capsEvent = gst_event_new_caps(caps);
                if (capsEvent == IntPtr.Zero) return false;
                IntPtr upstream = gst_pad_get_peer(pad);
                if (upstream == IntPtr.Zero)
                {
                    gst_mini_object_unref(capsEvent);
                    return false;
                }
                try
                {
                    IntPtr start = gst_event_new_stream_start(streamId);
                    if (start == IntPtr.Zero)
                    {
                        gst_mini_object_unref(capsEvent);
                        return false;
                    }
                    if (gst_pad_push_event(upstream, start) == 0)
                    {
                        gst_mini_object_unref(capsEvent);
                        return false;
                    }
                    return gst_pad_push_event(upstream, capsEvent) != 0;
                }
                finally { g_object_unref(upstream); }
                // gst_pad_push_event takes ownership of the event.
            }
            finally { gst_mini_object_unref(caps); }
        }
        finally { g_object_unref(pad); }
    }

    void WaitForDirectCaps(IntPtr peer, string name)
    {
        IntPtr pad = gst_element_get_static_pad(peer, name);
        if (pad == IntPtr.Zero) throw new InvalidOperationException("Direct sender pad is missing: " + name);
        try
        {
            WaitForDirectCondition(delegate
            {
                IntPtr caps = gst_pad_get_current_caps(pad);
                if (caps == IntPtr.Zero) return false;
                gst_mini_object_unref(caps);
                return true;
            }, name + " caps");
        }
        finally { g_object_unref(pad); }
    }

    void WaitForDirectCondition(Func<bool> ready, string operation)
    {
        var deadline = Stopwatch.StartNew();
        while (deadline.Elapsed.TotalSeconds < 8)
        {
            if (ready()) return;
            string error = CheckError();
            if (error != null) throw new InvalidOperationException(error);
            Thread.Sleep(25);
        }
        throw new TimeoutException("Direct sender timeout waiting for " + operation);
    }

    string ExchangeDirectOffer(string offer)
    {
        byte[] bytes = Encoding.UTF8.GetBytes(offer);
        var request = (HttpWebRequest)WebRequest.Create(endpoint);
        request.Method = "POST";
        request.ContentType = "application/sdp";
        request.ContentLength = bytes.Length;
        request.Proxy = null;
        request.AllowAutoRedirect = false;
        request.Timeout = 45000;
        request.ReadWriteTimeout = 5000;
        using (Stream stream = request.GetRequestStream()) stream.Write(bytes, 0, bytes.Length);
        using (var response = (HttpWebResponse)request.GetResponse())
        {
            if (response.StatusCode != HttpStatusCode.Created ||
                response.ContentLength < 1 || response.ContentLength > 65536 ||
                response.ContentType != "application/sdp")
                throw new InvalidOperationException("Unexpected response from the private SDP bridge.");
            using (var reader = new StreamReader(response.GetResponseStream(), Encoding.UTF8))
                return reader.ReadToEnd();
        }
    }

    void CheckLease(object unused)
    {
        if (!channelOpened || leaseLost || Interlocked.Exchange(ref checkingLease, 1) != 0) return;
        try
        {
            var request = (HttpWebRequest)WebRequest.Create(endpoint.Substring(0, endpoint.LastIndexOf('/')) + "/lease");
            request.Proxy = null;
            request.KeepAlive = false;
            request.Timeout = 500;
            request.AllowAutoRedirect = false;
            if (directSender) request.Headers["X-PCG-Media-Connected"] = "1";
            if (directSender && tracing) request.Headers["X-Pilot-QA-Wire-Clock"] = "1";
            long sent = Stopwatch.GetTimestamp();
            using (var response = (HttpWebResponse)request.GetResponse())
            {
                long received = Stopwatch.GetTimestamp();
                leaseLost = response.StatusCode != HttpStatusCode.NoContent;
                long epochNs;
                if (!leaseLost && directSender && tracing &&
                    long.TryParse(response.Headers["X-Pilot-QA-Wire-Clock"], out epochNs))
                    RecordFrame(string.Format(CultureInfo.InvariantCulture, "PILOT_FRAME {0:F3} trace_wire_clock {1:F3} {2}",
                        Milliseconds(received), Milliseconds(sent), epochNs));
            }
            leaseErrors = 0;
        }
        catch (WebException e)
        {
            using (var response = e.Response as HttpWebResponse)
            {
                if (response != null && response.StatusCode == HttpStatusCode.Gone) leaseLost = true;
                else if (++leaseErrors >= 2)
                {
                    Console.Error.WriteLine("Pilot lease check failed: " + e.Status);
                    leaseLost = true;
                }
            }
        }
        finally { Interlocked.Exchange(ref checkingLease, 0); }
    }

    void Attach(string name, string signal, Delegate callback)
    {
        IntPtr element = gst_bin_get_by_name(pipeline, name);
        if (element == IntPtr.Zero) throw new InvalidOperationException("Missing GStreamer element: " + name);
        try { Connect(element, signal, callback); }
        finally { g_object_unref(element); }
    }

    void AddConsumer(IntPtr sink, IntPtr peer, IntPtr webrtc, IntPtr user)
    {
        try
        {
            if (channel != IntPtr.Zero) return; // The WHIP sender has a single consumer.
            if (tracing) Connect(webrtc, "deep-element-added", onWebRtcElement);
            if (followGcc || fecPercent >= 0)
            {
                // WHIP bypasses its encoder controller for pre-encoded H.264.
                // Its video-only transceiver otherwise keeps webrtcbin's 100% FEC default.
                IntPtr transceiver;
                GetIndexedObject(webrtc, "get-transceiver", 0, out transceiver);
                if (transceiver != IntPtr.Zero)
                {
                    SetIntProperty(transceiver, "fec-percentage", fecPercent >= 0 ? fecPercent : 10, IntPtr.Zero);
                    g_object_unref(transceiver);
                }
            }
            channel = CreateChannel(webrtc, MotionLabel, "options, ordered=(boolean)false, max-packet-lifetime=(int)75");
            controlChannel = CreateChannel(webrtc, ControlLabel, "options, ordered=(boolean)true");
            if (telemetryRequested)
                telemetryChannel = CreateChannel(webrtc, TelemetryLabel, "options, ordered=(boolean)true");
        }
        catch (Exception) { Console.Error.WriteLine("Pilot data channel could not be initialized."); }
    }

    void OnWebRtcElement(IntPtr bin, IntPtr parent, IntPtr element, IntPtr user)
    {
        IntPtr name = gst_object_get_name(element);
        if (name == IntPtr.Zero) return;
        string elementName = Marshal.PtrToStringAnsi(name);
        g_free(name);
        if (elementName.StartsWith("rtpulpfecenc", StringComparison.Ordinal))
        {
            IntPtr output = gst_element_get_static_pad(element, "src");
            if (output != IntPtr.Zero)
            {
                gst_pad_add_probe(output, 16 | 32, onFec, element, IntPtr.Zero);
                g_object_unref(output);
            }
            return;
        }
        if (!elementName.StartsWith("rtpgccbwe", StringComparison.Ordinal)) return;
        IntPtr reference = gst_object_ref(element);
        if (Interlocked.CompareExchange(ref gccEstimator, reference, IntPtr.Zero) != IntPtr.Zero)
            g_object_unref(reference);
        foreach (string direction in new[] { "sink", "src" })
        {
            IntPtr pad = gst_element_get_static_pad(element, direction);
            if (pad == IntPtr.Zero) continue;
            gst_pad_add_probe(pad, 16 | 32, onPacer, direction == "src" ? new IntPtr(1) : IntPtr.Zero, IntPtr.Zero);
            g_object_unref(pad);
        }
    }

    int TracePacer(IntPtr pad, IntPtr info, IntPtr user)
    {
        string stage = user == IntPtr.Zero ? "trace_pacer_in" : "trace_pacer_out";
        uint kind = (uint)Marshal.ReadInt32(info);
        if ((kind & 16) != 0) RecordRtp(gst_pad_probe_info_get_buffer(info), false, stage);
        else if ((kind & 32) != 0)
        {
            IntPtr list = gst_pad_probe_info_get_buffer_list(info);
            if (list != IntPtr.Zero)
                for (uint i = 0; i < gst_buffer_list_length(list); i++)
                    RecordRtp(gst_buffer_list_get(list, i), false, stage);
        }
        return 1;
    }

    int TraceFec(IntPtr pad, IntPtr info, IntPtr encoder)
    {
        uint payloadType;
        if (observedFecPercent < 0)
        {
            uint percentage, important;
            GetUIntProperty(encoder, "percentage", out percentage, IntPtr.Zero);
            GetUIntProperty(encoder, "percentage-important", out important, IntPtr.Zero);
            observedImportantFecPercent = (int)important;
            Volatile.Write(ref observedFecPercent, (int)percentage);
        }
        GetUIntProperty(encoder, "pt", out payloadType, IntPtr.Zero);
        uint kind = (uint)Marshal.ReadInt32(info);
        if ((kind & 16) != 0) CountFec(gst_pad_probe_info_get_buffer(info), payloadType);
        else if ((kind & 32) != 0)
        {
            IntPtr list = gst_pad_probe_info_get_buffer_list(info);
            if (list != IntPtr.Zero)
                for (uint i = 0; i < gst_buffer_list_length(list); i++)
                    CountFec(gst_buffer_list_get(list, i), payloadType);
        }
        return 1;
    }

    void CountFec(IntPtr buffer, uint payloadType)
    {
        if (buffer == IntPtr.Zero || payloadType > 127) return;
        byte[] octet = new byte[1];
        if (gst_buffer_extract(buffer, (UIntPtr)1, octet, (UIntPtr)1).ToUInt64() != 1) return;
        long size = (long)gst_buffer_get_size(buffer).ToUInt64();
        Interlocked.Increment(ref beforeRedPackets);
        Interlocked.Add(ref beforeRedBytes, size);
        if ((octet[0] & 127) != payloadType) return;
        Interlocked.Increment(ref fecPackets);
        Interlocked.Add(ref fecBytes, size);
    }

    IntPtr CreateChannel(IntPtr webrtc, string label, string settings)
    {
        IntPtr result;
        IntPtr options = gst_structure_new_from_string(settings);
        if (options == IntPtr.Zero) throw new InvalidOperationException("Invalid input channel options.");
        try { g_signal_emit_by_name(webrtc, "create-data-channel", label, options, out result); }
        finally { gst_structure_free(options); }
        if (result == IntPtr.Zero) throw new InvalidOperationException("Could not create input channel.");
        Connect(result, "on-message-string", onMessage);
        Connect(result, "on-open", onOpen);
        Connect(result, "on-close", onClose);
        return result;
    }

    void Receive(IntPtr sender, IntPtr text, IntPtr user)
    {
        if (text == IntPtr.Zero) return;
        long tick = Stopwatch.GetTimestamp();
        long utc = DateTimeOffset.UtcNow.ToUnixTimeMilliseconds();
        int length = 0;
        while (length <= 512 && Marshal.ReadByte(text, length) != 0) length++;
        if (length > 512) return;
        string message = Marshal.PtrToStringAnsi(text, length);
        if (sender == channel && message.StartsWith("clock:", StringComparison.Ordinal))
        {
            long id;
            if (long.TryParse(message.Substring(6), out id) && id > 0)
            {
                lock (mailbox)
                {
                    if (!disposing && channelOpen && Milliseconds(tick - lastClockRequest) >= 250)
                    {
                        lastClockRequest = clockReceived = tick;
                        clockRequest = id;
                        inputReady.Set();
                    }
                }
            }
            return;
        }
        // Diagnostic-only fast echo for DataChannel RTT measurement. The
        // browser sends "echo:<id>" and the sender replies immediately with
        // "echo:<id>:<server_ms>". This path is outside the proof/input state
        // machine and never injects input.
        if ((sender == channel || sender == controlChannel) &&
                message.StartsWith("echo:", StringComparison.Ordinal))
        {
            long id;
            if (long.TryParse(message.Substring(5), out id) && id > 0 && channelOpen)
            {
                string reply = string.Format(CultureInfo.InvariantCulture,
                    "echo:{0}:{1:F3}", id, Milliseconds(tick));
                gst_webrtc_data_channel_send_string(channel, reply);
            }
            return;
        }
        if (length < 35) return;
        int separator = message.IndexOf(':', 33);
        long sequence;
        if (message[32] != ':' || separator < 34 || separator > 49 ||
            !long.TryParse(message.Substring(33, separator - 33), out sequence) ||
            sequence < 0 || sequence >= (1L << 53)) return;
        lock (mailbox)
        {
            bool motion = sender == channel;
            if (disposing || !channelOpen || sequence <= (motion ? highest : highestControl)) return;
            string proof = message.Substring(0, 32);
            double age = -1;
            foreach (var candidate in proofs)
                if (candidate.Key == proof) age = Milliseconds(tick - candidate.Value);
            if (age < 0 || age > ProofLifetimeMs) return;
            var received = new Packet {
                Sequence = sequence, Json = message.Substring(separator + 1),
                ReceivedUtcMs = utc, ReceiveTick = tick, ProofAgeMs = age, Motion = motion,
                MailboxTick = Stopwatch.GetTimestamp()
            };
            if (motion) { highest = sequence; packet = received; }
            else
            {
                highestControl = sequence;
                controls = received;
                if (controlUpdates.Count == 8) controlUpdates.Dequeue();
                controlUpdates.Enqueue(received);
            }
            inputReady.Set();
        }
    }

    void CloseChannel(IntPtr sender, IntPtr user)
    {
        if (sender == telemetryChannel)
        {
            telemetryOpen = false;
            return;
        }
        lock (mailbox)
        {
            channelOpen = false;
            controlOpen = false;
            packet = controls = null;
            proofs.Clear();
            controlUpdates.Clear();
            clockRequest = 0;
            if (!disposing) inputReady.Set();
        }
    }

    void OpenChannel(IntPtr sender, IntPtr user)
    {
        if (sender == channel) channelOpen = true;
        if (sender == controlChannel) controlOpen = true;
        if (sender == telemetryChannel) telemetryOpen = true;
        if (sender == channel || sender == controlChannel) channelOpened = true;
    }

    public bool ControlOpen { get { return controlOpen; } }

    static double Milliseconds(long ticks) { return 1000.0 * ticks / Stopwatch.Frequency; }

    public void PublishProof()
    {
        SampleBitrate();
        FlushTrace();
        if (tracing && channelOpened && !reportedLatency)
        {
            reportedLatency = true;
            IntPtr audioSource = gst_bin_get_by_name(pipeline, "pilot_wasapi");
            if (audioSource != IntPtr.Zero)
            {
                long bufferTime, latencyTime;
                GetInt64Property(audioSource, "actual-buffer-time", out bufferTime, IntPtr.Zero);
                GetInt64Property(audioSource, "actual-latency-time", out latencyTime, IntPtr.Zero);
                g_object_unref(audioSource);
                audioSourceLatency = string.Format(CultureInfo.InvariantCulture,
                    "PILOT_FRAME {0:F3} trace_audio_source_latency {1} {2}",
                    Milliseconds(Stopwatch.GetTimestamp()), bufferTime, latencyTime);
            }
            IntPtr query = gst_query_new_latency();
            try
            {
                if (gst_element_query(pipeline, query) != 0)
                {
                    int live;
                    ulong min, max;
                    gst_query_parse_latency(query, out live, out min, out max);
                    pipelineLatency = string.Format(CultureInfo.InvariantCulture,
                        "PILOT_FRAME {0:F3} trace_pipeline_latency {1} {2} {3}",
                        Milliseconds(Stopwatch.GetTimestamp()), live, min, max);
                }
            }
            finally { gst_mini_object_unref(query); }
        }
        long request, received;
        lock (mailbox)
        {
            request = clockRequest;
            received = clockReceived;
            clockRequest = 0;
        }
        if (request > 0 && channelOpen)
        {
            string reply = string.Format(CultureInfo.InvariantCulture, "clock:{0}:{1:F3}:{2:F3}",
                request, Milliseconds(received), Milliseconds(Stopwatch.GetTimestamp()));
            gst_webrtc_data_channel_send_string(channel, reply);
        }
        long now = Stopwatch.GetTimestamp();
        if (!channelOpen || Milliseconds(now - lastProof) < ProofIntervalMs) return;
        string proof = Guid.NewGuid().ToString("N");
        lock (mailbox)
        {
            if (!channelOpen) return;
            while (proofs.Count > 0 && Milliseconds(now - proofs.Peek().Value) > ProofLifetimeMs)
                proofs.Dequeue();
            proofs.Enqueue(new KeyValuePair<string, long>(proof, now));
            lastProof = now;
        }
        gst_webrtc_data_channel_send_string(channel, proof);
    }

    void SampleBitrate()
    {
        IntPtr estimator = Volatile.Read(ref gccEstimator);
        if (estimator == IntPtr.Zero || videoEncoder == IntPtr.Zero) return;
        long now = Stopwatch.GetTimestamp();
        if (Milliseconds(now - lastRateSample) < 250) return;
        lastRateSample = now;
        uint estimate, current, limit;
        GetUIntProperty(estimator, "estimated-bitrate", out estimate, IntPtr.Zero);
        GetUIntProperty(estimator, "max-bitrate", out limit, IntPtr.Zero);
        GetUIntProperty(videoEncoder, "bitrate", out current, IntPtr.Zero);
        if (followGcc && estimate > 0 && limit > 0)
        {
            int target = (int)(Math.Min(estimate, limit) / 1250);
            target = Math.Max(minimumAdaptiveKbps, target);
            if (requestedVideoKbps > 0)
                target = Math.Min(requestedVideoKbps, target);
            int next = (int)current;
            if (target < current * 0.95)
                next = Math.Max(target, (int)(current * 0.85));
            else if (target > current * 1.10)
                next = Math.Min(target, (int)(current * 1.15));
            if (next != current)
            {
                SetIntProperty(videoEncoder, "bitrate", next, IntPtr.Zero);
                GetUIntProperty(videoEncoder, "bitrate", out current, IntPtr.Zero);
            }
        }
        RecordFrame(string.Format(CultureInfo.InvariantCulture, "PILOT_FRAME {0:F3} trace_gcc {1} {2} {3}",
            Milliseconds(now), estimate, limit, current));
        if (directSender)
        {
            long created, exited, kernel, user;
            if (GetProcessTimes(new IntPtr(-1), out created, out exited, out kernel, out user))
                RecordFrame(string.Format(CultureInfo.InvariantCulture, "PILOT_FRAME {0:F3} trace_sender_cpu {1:F3}",
                    Milliseconds(now), (kernel + user) / 10000.0));
        }
        RecordFrame(string.Format(CultureInfo.InvariantCulture, "PILOT_FRAME {0:F3} trace_transport_octets {1} {2} {3}",
            Milliseconds(now), Interlocked.Read(ref packetizerBytes), Interlocked.Read(ref pacerBytes),
            Interlocked.Read(ref pacerInputBytes)));
        var payloadTypes = new StringBuilder();
        for (int i = 0; i < pacerPayloadTypeBytes.Length; i++)
        {
            long bytes = Interlocked.Read(ref pacerPayloadTypeBytes[i]);
            if (bytes != 0) payloadTypes.AppendFormat(CultureInfo.InvariantCulture, " {0}:{1}", i, bytes);
        }
        RecordFrame(string.Format(CultureInfo.InvariantCulture, "PILOT_FRAME {0:F3} trace_pacer_mix {1}{2}",
            Milliseconds(now), Interlocked.Read(ref pacerPaddingPacketBytes), payloadTypes));
        RecordFrame(string.Format(CultureInfo.InvariantCulture, "PILOT_FRAME {0:F3} trace_ulp_fec {1} {2} {3} {4} {5} {6}",
            Milliseconds(now), Interlocked.Read(ref fecPackets), Interlocked.Read(ref fecBytes),
            Volatile.Read(ref observedFecPercent), observedImportantFecPercent,
            Interlocked.Read(ref beforeRedPackets), Interlocked.Read(ref beforeRedBytes)));
    }

    public Packet Latest()
    {
        lock (mailbox) { return packet; }
    }

    public Packet LatestControls()
    {
        lock (mailbox) { return controls; }
    }

    public void SendInputReady()
    {
        if (channelOpen && controlOpen && controlChannel != IntPtr.Zero)
            gst_webrtc_data_channel_send_string(controlChannel, "input-ready");
    }

    public void WaitForInput(int milliseconds)
    {
        inputReady.WaitOne(milliseconds);
    }

    public Packet TakeControlUpdate()
    {
        lock (mailbox)
        {
            while (controlUpdates.Count > 0)
            {
                Packet next = controlUpdates.Dequeue();
                if (next.AgeMs + next.ProofAgeMs < ProofLifetimeMs)
                {
                    if (controlUpdates.Count > 0) inputReady.Set();
                    return next;
                }
            }
            return null;
        }
    }

    void PrintRate(IntPtr element, IntPtr property, IntPtr user)
    {
        IntPtr value;
        g_object_get(element, "last-message", out value, IntPtr.Zero);
        if (value == IntPtr.Zero) return;
        IntPtr name = gst_object_get_name(element);
        try { Console.WriteLine(Marshal.PtrToStringAnsi(name) + ": " + Marshal.PtrToStringAnsi(value)); }
        finally
        {
            if (name != IntPtr.Zero) g_free(name);
            g_free(value);
        }
    }

    void TraceFrame(IntPtr element, IntPtr property, IntPtr user)
    {
        double at = Milliseconds(Stopwatch.GetTimestamp());
        IntPtr value;
        g_object_get(element, "last-message", out value, IntPtr.Zero);
        if (value == IntPtr.Zero) return;
        try
        {
            string message = Marshal.PtrToStringAnsi(value);
            if (!message.StartsWith("chain", StringComparison.Ordinal)) return;
            IntPtr name = gst_object_get_name(element);
            try
            {
                string stage = Marshal.PtrToStringAnsi(name);
                if (stage == "trace_wasapi_out")
                {
                    IntPtr clock = gst_element_get_clock(pipeline);
                    if (clock != IntPtr.Zero)
                    {
                        ulong tick = gst_clock_get_time(clock), origin = gst_element_get_base_time(pipeline);
                        if (tick >= origin)
                            message += " clock-running-ns=" + (tick - origin).ToString(CultureInfo.InvariantCulture);
                        g_object_unref(clock);
                    }
                }
                if (stage == "trace_whip" && !directSender)
                {
                    if (!inspectedWhipClock) AttachWhipClock(element);
                    whipClockEnteredMs = at;
                }
                if (stage == "trace_parse_out" && encodedQueue != IntPtr.Zero)
                {
                    uint level;
                    GetUIntProperty(encodedQueue, "current-level-buffers", out level, IntPtr.Zero);
                    RecordFrame(string.Format(CultureInfo.InvariantCulture,
                        "PILOT_FRAME {0:F3} trace_encoded_queue_level {1}", at, level));
                }
                TrackTiming(stage, at, message);
                string record = string.Format(CultureInfo.InvariantCulture, "PILOT_FRAME {0:F3} {1} {2}", at, stage, message);
                RecordFrame(record);
            }
            finally { if (name != IntPtr.Zero) g_free(name); }
        }
        finally { g_free(value); }
    }

    static void AppendTiming(List<double> samples, double value)
    {
        if (double.IsNaN(value) || double.IsInfinity(value) || value < 0 || value > 2000) return;
        samples.Add(value);
        if (samples.Count > 600) samples.RemoveAt(0);
    }

    static bool TryTracePts(string message, out long pts)
    {
        pts = 0;
        const string marker = "pts: ";
        int start = message.IndexOf(marker, StringComparison.Ordinal);
        if (start < 0) return false;
        start += marker.Length;
        int firstColon = message.IndexOf(':', start);
        if (firstColon < 0) return false;
        int secondColon = message.IndexOf(':', firstColon + 1);
        if (secondColon < 0) return false;
        int dot = message.IndexOf('.', secondColon + 1);
        if (dot < 0) return false;
        long hours, minutes;
        if (!long.TryParse(message.Substring(start, firstColon - start),
                NumberStyles.None, CultureInfo.InvariantCulture, out hours) ||
            !long.TryParse(message.Substring(firstColon + 1, secondColon - firstColon - 1),
                NumberStyles.None, CultureInfo.InvariantCulture, out minutes))
            return false;
        int wholeStart = secondColon + 1;
        int wholeEnd = wholeStart;
        while (wholeEnd < dot && message[wholeEnd] >= '0' && message[wholeEnd] <= '9')
            wholeEnd++;
        int fractionEnd = dot + 1;
        while (fractionEnd < message.Length && message[fractionEnd] >= '0' && message[fractionEnd] <= '9')
            fractionEnd++;
        if (wholeEnd != dot || fractionEnd == dot + 1) return false;
        long seconds = long.Parse(message.Substring(wholeStart, dot - wholeStart),
            NumberStyles.None, CultureInfo.InvariantCulture);
        string fraction = message.Substring(dot + 1, fractionEnd - dot - 1);
        if (fraction.Length > 9) fraction = fraction.Substring(0, 9);
        fraction = fraction.PadRight(9, '0');
        long nanoseconds = long.Parse(fraction, NumberStyles.None, CultureInfo.InvariantCulture);
        pts = checked(((hours * 60 + minutes) * 60 + seconds) * 1000000000L + nanoseconds);
        return true;
    }

    void TrackTiming(string stage, double at, string message)
    {
        lock (metricsLock)
        {
            if (stage == "trace_selected")
            {
                captureCount++;
                long pts;
                if (TryTracePts(message, out pts))
                {
                    captureTimesByPts[pts] = at;
                    captureOrder.Enqueue(new KeyValuePair<long, double>(pts, at));
                    while (captureOrder.Count > 256)
                    {
                        KeyValuePair<long, double> old = captureOrder.Dequeue();
                        double recorded;
                        if (captureTimesByPts.TryGetValue(old.Key, out recorded) &&
                                Math.Abs(recorded - old.Value) < 0.0001)
                            captureTimesByPts.Remove(old.Key);
                    }
                }
            }
            else if (stage == "trace_encode_in")
            {
                long pts;
                if (TryTracePts(message, out pts))
                {
                    double capturedAt;
                    if (captureTimesByPts.TryGetValue(pts, out capturedAt))
                    {
                        AppendTiming(captureLatencies, at - capturedAt);
                        captureTimesByPts.Remove(pts);
                    }
                }
                encodeStarts.Enqueue(at);
                while (encodeStarts.Count > 64) encodeStarts.Dequeue();
            }
            else if (stage == "trace_encode_out")
            {
                encodeCount++;
                if (encodeStarts.Count > 0)
                    AppendTiming(encodeLatencies, at - encodeStarts.Dequeue());
                encodeEnds.Enqueue(at);
                while (encodeEnds.Count > 64) encodeEnds.Dequeue();
            }
            else if (stage == "trace_parse_out" && encodeEnds.Count > 0)
            {
                AppendTiming(packetizeLatencies, at - encodeEnds.Dequeue());
            }
        }
    }

    void AttachWhipClock(IntPtr identity)
    {
        inspectedWhipClock = true;
        IntPtr source = gst_element_get_static_pad(identity, "src");
        if (source == IntPtr.Zero) return;
        IntPtr ghost = gst_pad_get_peer(source);
        g_object_unref(source);
        if (ghost == IntPtr.Zero) return;
        IntPtr target = g_type_check_instance_is_a(ghost, gst_ghost_pad_get_type()) != 0
            ? gst_ghost_pad_get_target(ghost) : IntPtr.Zero;
        g_object_unref(ghost);
        if (target == IntPtr.Zero) return;
        IntPtr clock = gst_pad_get_parent_element(target);
        g_object_unref(target);
        if (clock == IntPtr.Zero) return;
        IntPtr name = gst_object_get_name(clock);
        bool isClock = name != IntPtr.Zero &&
            Marshal.PtrToStringAnsi(name).StartsWith("clocksync", StringComparison.Ordinal);
        g_free(name);
        IntPtr output = isClock ? gst_element_get_static_pad(clock, "src") : IntPtr.Zero;
        g_object_unref(clock);
        if (output == IntPtr.Zero) return;
        if (unsyncedWhipVideo) ConfigureWhipVideoSink(output);
        gst_pad_add_probe(output, 16, afterWhipClock, IntPtr.Zero, IntPtr.Zero);
        g_object_unref(output);
    }

    static void ConfigureWhipVideoSink(IntPtr clockOutput)
    {
        IntPtr downstream = gst_pad_get_peer(clockOutput);
        if (downstream == IntPtr.Zero) return;
        IntPtr sink = gst_pad_get_parent_element(downstream);
        g_object_unref(downstream);
        if (sink == IntPtr.Zero) return;
        IntPtr name = gst_object_get_name(sink);
        if (name != IntPtr.Zero && Marshal.PtrToStringAnsi(name).StartsWith("appsink", StringComparison.Ordinal))
        {
            SetIntProperty(sink, "sync", 0, IntPtr.Zero);
            Console.WriteLine("QA WHIP video appsink clock sync disabled");
        }
        g_free(name);
        g_object_unref(sink);
    }

    int TraceWhipClock(IntPtr pad, IntPtr info, IntPtr user)
    {
        // clocksync pushes synchronously from the same video streaming thread as trace_whip.
        double now = Milliseconds(Stopwatch.GetTimestamp());
        RecordFrame(string.Format(CultureInfo.InvariantCulture,
            "PILOT_FRAME {0:F3} trace_whip_clock_ms {1:F3}", now, now - whipClockEnteredMs));
        return 1;
    }

    int AttachRtp(IntPtr sink, IntPtr peer, IntPtr stream, IntPtr payloader, IntPtr user)
    {
        if (Marshal.PtrToStringAnsi(peer) == "discovery") return 0;
        return AttachRtpPads(Marshal.PtrToStringAnsi(stream), payloader);
    }

    int AttachRtpPads(string name, IntPtr payloader)
    {
        bool audio = name.StartsWith("audio_", StringComparison.Ordinal);
        if (!audio && !name.StartsWith("video_", StringComparison.Ordinal)) return 0;
        if (!audio)
        {
            IntPtr parent = gst_object_get_parent(payloader);
            if (parent != IntPtr.Zero)
            {
                IntPtr source = gst_bin_get_by_name(parent, name);
                if (source != IntPtr.Zero)
                {
                    IntPtr output = gst_element_get_static_pad(source, "src");
                    if (output != IntPtr.Zero)
                    {
                        gst_pad_add_probe(output, 16, onAppsrc, source, IntPtr.Zero);
                        g_object_unref(output);
                    }
                    g_object_unref(source);
                }
                g_object_unref(parent);
            }
            IntPtr input = gst_element_get_static_pad(payloader, "sink");
            if (input != IntPtr.Zero)
            {
                gst_pad_add_probe(input, 16, onPacketize, IntPtr.Zero, IntPtr.Zero);
                g_object_unref(input);
            }
        }
        IntPtr pad = gst_element_get_static_pad(payloader, "src");
        if (pad == IntPtr.Zero) return 0;
        try { gst_pad_add_probe(pad, 16 | 32, onRtp, audio ? new IntPtr(1) : IntPtr.Zero, IntPtr.Zero); }
        finally { g_object_unref(pad); }
        return 0;
    }

    int TraceAppsrc(IntPtr pad, IntPtr info, IntPtr source)
    {
        IntPtr buffer = gst_pad_probe_info_get_buffer(info);
        if (buffer != IntPtr.Zero)
        {
            long buffers;
            GetInt64Property(source, "current-level-buffers", out buffers, IntPtr.Zero);
            RecordFrame(string.Format(CultureInfo.InvariantCulture, "PILOT_FRAME {0:F3} trace_appsrc_out {1} {2}",
                Milliseconds(Stopwatch.GetTimestamp()), BufferPts(buffer), buffers));
        }
        return 1;
    }

    int TracePacketizerInput(IntPtr pad, IntPtr info, IntPtr user)
    {
        IntPtr buffer = gst_pad_probe_info_get_buffer(info);
        if (buffer != IntPtr.Zero)
            RecordFrame(string.Format(CultureInfo.InvariantCulture, "PILOT_FRAME {0:F3} trace_video_pay_in {1}",
                Milliseconds(Stopwatch.GetTimestamp()), BufferPts(buffer)));
        return 1;
    }

    int TraceRtp(IntPtr pad, IntPtr info, IntPtr user)
    {
        // Probe info begins with the probe type. Only call the accessor for that type.
        uint kind = (uint)Marshal.ReadInt32(info);
        bool audio = user != IntPtr.Zero;
        if ((kind & 16) != 0) RecordRtp(gst_pad_probe_info_get_buffer(info), audio);
        else if ((kind & 32) != 0)
        {
            IntPtr list = gst_pad_probe_info_get_buffer_list(info);
            if (list != IntPtr.Zero)
                for (uint i = 0; i < gst_buffer_list_length(list); i++) RecordRtp(gst_buffer_list_get(list, i), audio);
        }
        return 1; // GST_PAD_PROBE_OK
    }

    void RecordRtp(IntPtr buffer, bool audio, string stage = null)
    {
        if (buffer == IntPtr.Zero) return;
        bool pacerOutput = stage == "trace_pacer_out";
        long size = pacerOutput ? (long)gst_buffer_get_size(buffer).ToUInt64() : 0;
        if (stage == null && !audio)
            Interlocked.Add(ref packetizerBytes, (long)gst_buffer_get_size(buffer).ToUInt64());
        else if (stage == "trace_pacer_in")
            Interlocked.Add(ref pacerInputBytes, (long)gst_buffer_get_size(buffer).ToUInt64());
        else if (pacerOutput)
            Interlocked.Add(ref pacerBytes, size);
        byte[] header = new byte[12];
        if (gst_buffer_extract(buffer, UIntPtr.Zero, header, (UIntPtr)12).ToUInt64() != 12 ||
            (header[0] >> 6) != 2) return;
        if (pacerOutput)
        {
            Interlocked.Add(ref pacerPayloadTypeBytes[header[1] & 127], size);
            if ((header[0] & 32) != 0) Interlocked.Add(ref pacerPaddingPacketBytes, size);
        }
        if (!audio && (header[1] & 128) == 0) return;
        uint timestamp = ((uint)header[4] << 24) | ((uint)header[5] << 16) | ((uint)header[6] << 8) | header[7];
        RecordFrame(string.Format(CultureInfo.InvariantCulture, "PILOT_FRAME {0:F3} {1} {2} {3}",
            Milliseconds(Stopwatch.GetTimestamp()), stage ?? (audio ? "trace_audio_rtp" : "trace_rtp"), timestamp, BufferPts(buffer)));
    }

    static long BufferPts(IntPtr buffer)
    {
        return IntPtr.Size == 8 ? Marshal.ReadInt64(buffer, GstBufferPtsOffset) : -1;
    }

    void RecordFrame(string record)
    {
        lock (frameTrace)
        {
            if (frameTrace.Count == frameTraceCapacity) frameTrace.Dequeue();
            frameTrace.Enqueue(record);
        }
    }

    // Persist the in-memory trace periodically so an operator can pull it from
    // the guest while the session is still live, before the session overlay is
    // discarded by cleanup. Dispose() still writes the final authoritative copy.
    void FlushTrace()
    {
        if (!tracing) return;
        long now = Stopwatch.GetTimestamp();
        if (Milliseconds(now - lastTraceFlush) < 5000) return;
        lastTraceFlush = now;
        string[] snapshot;
        lock (frameTrace) { snapshot = frameTrace.ToArray(); }
        try { File.WriteAllLines(Path.Combine(Path.GetTempPath(), "cloudgaming-gta-pipeline-timing.log"), snapshot); }
        catch {}
    }

    public void WatchVisual(long sequence)
    {
        if (!tracing) return;
        lock (visualLock)
        {
            visualSequence = sequence;
            visualStart = Stopwatch.GetTimestamp();
            firstVisualTick = 0;
            visualReference = lastPixels;
        }
    }

    int TracePixels(IntPtr sink, IntPtr user)
    {
        IntPtr sample = gst_app_sink_pull_sample(sink);
        if (sample == IntPtr.Zero) return 0;
        try
        {
            byte[] pixels = new byte[64 * 36 * 4];
            IntPtr buffer = gst_sample_get_buffer(sample);
            if (buffer == IntPtr.Zero ||
                gst_buffer_extract(buffer, UIntPtr.Zero, pixels, (UIntPtr)pixels.Length).ToUInt64() != (ulong)pixels.Length)
                return 0;
            long now = Stopwatch.GetTimestamp();
            lock (visualLock)
            {
                if (lastPixels != null)
                    RecordFrame(string.Format(CultureInfo.InvariantCulture, "PILOT_FRAME {0:F3} trace_pixels {1:F3}",
                        Milliseconds(now), PixelChange(lastPixels, pixels)));
                lastPixels = pixels;
                if (visualReference != null)
                {
                    if ((firstVisualTick != 0 && Milliseconds(now - firstVisualTick) > 100) ||
                        Milliseconds(now - visualStart) > 900)
                    {
                        visualReference = null;
                        return 0;
                    }
                    double change = PixelChange(visualReference, pixels);
                    if (change >= 3)
                    {
                        string stage = firstVisualTick == 0 ? "trace_visual" : "trace_visual_followup";
                        RecordFrame(string.Format(CultureInfo.InvariantCulture, "PILOT_FRAME {0:F3} {1} {2} {3:F3} {4}",
                            Milliseconds(now), stage, visualSequence, change, BufferPts(buffer)));
                        if (firstVisualTick == 0) firstVisualTick = now;
                    }
                }
            }
            return 0;
        }
        finally { gst_mini_object_unref(sample); }
    }

    static double PixelChange(byte[] a, byte[] b)
    {
        int sum = 0;
        // Upper scene strip excludes most character idle motion and the HUD.
        for (int i = 4 * 64 * 3; i < 4 * 64 * 17; i += 4)
            sum += Math.Abs(a[i + 2] - b[i + 2]);
        return sum / (64.0 * 14);
    }

    string TakeError(IntPtr error)
    {
        if (error == IntPtr.Zero) return "GStreamer error.";
        try
        {
            string value = Marshal.PtrToStringAnsi(((GError)Marshal.PtrToStructure(error, typeof(GError))).message);
            return value.Replace(endpoint, "[probe]");
        }
        finally { g_error_free(error); }
    }

    public string CheckError()
    {
        IntPtr message = gst_bus_timed_pop_filtered(bus, 0, 2); // GST_MESSAGE_ERROR
        if (message == IntPtr.Zero) return null;
        try
        {
            IntPtr error, debug;
            gst_message_parse_error(message, out error, out debug);
            string description = TakeError(error);
            if (debug == IntPtr.Zero) return description;
            try { return description + " " + Marshal.PtrToStringAnsi(debug).Replace(endpoint, "[probe]"); }
            finally { g_free(debug); }
        }
        finally { gst_mini_object_unref(message); }
    }

    static double Percentile(List<double> values, double quantile)
    {
        if (values.Count == 0) return 0;
        double[] sorted = values.ToArray();
        Array.Sort(sorted);
        int index = (int)Math.Ceiling(sorted.Length * quantile) - 1;
        if (index < 0) index = 0;
        if (index >= sorted.Length) index = sorted.Length - 1;
        return sorted[index];
    }

    static string PercentileJson(List<double> values)
    {
        if (values.Count == 0) return "null";
        return string.Format(CultureInfo.InvariantCulture,
            "{{\"p50\":{0:F3},\"p95\":{1:F3},\"p99\":{2:F3},\"samples\":{3}}}",
            Percentile(values, 0.50), Percentile(values, 0.95),
            Percentile(values, 0.99), values.Count);
    }

    void ReadGpuMetrics(out uint utilization, out ulong used, out ulong total)
    {
        utilization = 0;
        used = 0;
        total = 0;
        if (!nvmlTried)
        {
            nvmlTried = true;
            try
            {
                nvmlReady = nvmlInit_v2() == 0 &&
                    nvmlDeviceGetHandleByIndex_v2(0, out nvmlDevice) == 0;
            }
            catch (DllNotFoundException) { nvmlReady = false; }
            catch (EntryPointNotFoundException) { nvmlReady = false; }
        }
        if (!nvmlReady) return;
        try
        {
            NvmlUtilization rates;
            if (nvmlDeviceGetUtilizationRates(nvmlDevice, out rates) == 0)
                utilization = rates.Gpu;
            NvmlMemory memory;
            if (nvmlDeviceGetMemoryInfo(nvmlDevice, out memory) == 0)
            {
                used = memory.Used;
                total = memory.Total;
            }
        }
        catch (DllNotFoundException) { nvmlReady = false; }
        catch (EntryPointNotFoundException) { nvmlReady = false; }
    }

    double ReadCpuUtilization()
    {
        long idle, kernel, user;
        if (!GetSystemTimes(out idle, out kernel, out user)) return 0;
        double result = 0;
        if (cpuSampleReady)
        {
            long idleDelta = idle - lastCpuIdle;
            long kernelDelta = kernel - lastCpuKernel;
            long userDelta = user - lastCpuUser;
            long total = kernelDelta + userDelta;
            if (total > 0)
                result = Math.Max(0, Math.Min(100, 100.0 * (total - idleDelta) / total));
        }
        lastCpuIdle = idle;
        lastCpuKernel = kernel;
        lastCpuUser = user;
        cpuSampleReady = true;
        return result;
    }

    public void PublishTelemetry()
    {
        if (!telemetryRequested || !telemetryOpen || telemetryChannel == IntPtr.Zero) return;
        long now = Stopwatch.GetTimestamp();
        string capture;
        string encoding;
        string packetize;
        double captureValue, encodeValue, bitrateValue;
        lock (metricsLock)
        {
            if (lastMetricsAt > 0)
            {
                double elapsed = Milliseconds(now - lastMetricsAt);
                if (elapsed >= 250)
                {
                    double seconds = elapsed / 1000.0;
                    captureFps = (captureCount - lastMetricCapture) / seconds;
                    encodeFps = (encodeCount - lastMetricEncode) / seconds;
                    long bytes = Interlocked.Read(ref packetizerBytes);
                    videoBitrateKbps = Math.Max(0, (bytes - lastMetricPacketBytes) * 8.0 / seconds / 1000.0);
                    lastMetricCapture = captureCount;
                    lastMetricEncode = encodeCount;
                    lastMetricPacketBytes = bytes;
                    lastMetricsAt = now;
                }
            }
            else
            {
                lastMetricCapture = captureCount;
                lastMetricEncode = encodeCount;
                lastMetricPacketBytes = Interlocked.Read(ref packetizerBytes);
                lastMetricsAt = now;
            }
            capture = PercentileJson(captureLatencies);
            encoding = PercentileJson(encodeLatencies);
            packetize = PercentileJson(packetizeLatencies);
            captureValue = captureFps;
            encodeValue = encodeFps;
            bitrateValue = videoBitrateKbps;
        }
        uint gpuUtil, encoderTarget = 0, gccEstimate = 0, gccMax = 0;
        ulong vramUsed, vramTotal;
        ReadGpuMetrics(out gpuUtil, out vramUsed, out vramTotal);
        IntPtr estimator = Volatile.Read(ref gccEstimator);
        if (estimator != IntPtr.Zero)
        {
            GetUIntProperty(estimator, "estimated-bitrate", out gccEstimate, IntPtr.Zero);
            GetUIntProperty(estimator, "max-bitrate", out gccMax, IntPtr.Zero);
        }
        IntPtr encoder = Volatile.Read(ref videoEncoder);
        if (encoder != IntPtr.Zero)
            GetUIntProperty(encoder, "bitrate", out encoderTarget, IntPtr.Zero);
        double cpu = ReadCpuUtilization();
        var json = new StringBuilder(512);
        json.Append("{\"source\":\"windows_guest_measured\"");
        json.AppendFormat(CultureInfo.InvariantCulture, ",\"at_ms\":{0:F3}", Milliseconds(now));
        json.AppendFormat(CultureInfo.InvariantCulture, ",\"capture_fps\":{0:F2}", captureValue);
        json.AppendFormat(CultureInfo.InvariantCulture, ",\"encode_fps\":{0:F2}", encodeValue);
        json.Append(",\"capture_pipeline_ms\":").Append(capture);
        json.Append(",\"encoding_ms\":").Append(encoding);
        json.Append(",\"packetize_ms\":").Append(packetize);
        json.AppendFormat(CultureInfo.InvariantCulture, ",\"video_bitrate_kbps\":{0:F2}", bitrateValue);
        json.AppendFormat(CultureInfo.InvariantCulture, ",\"gcc_estimate_kbps\":{0:F1}", gccEstimate / 1000.0);
        json.AppendFormat(CultureInfo.InvariantCulture, ",\"gcc_max_kbps\":{0:F1}", gccMax / 1000.0);
        json.AppendFormat(CultureInfo.InvariantCulture, ",\"encoder_target_kbps\":{0}", encoderTarget);
        json.AppendFormat(CultureInfo.InvariantCulture, ",\"gpu_util_pct\":{0}", gpuUtil);
        json.AppendFormat(CultureInfo.InvariantCulture, ",\"vram_used_mb\":{0:F0}", vramUsed / 1048576.0);
        json.AppendFormat(CultureInfo.InvariantCulture, ",\"vram_total_mb\":{0:F0}", vramTotal / 1048576.0);
        json.AppendFormat(CultureInfo.InvariantCulture, ",\"cpu_util_pct\":{0:F1}", cpu);
        json.Append('}');
        gst_webrtc_data_channel_send_string(telemetryChannel, json.ToString());
    }

    public void Dispose()
    {
        lock (mailbox)
        {
            if (disposing) return;
            disposing = true;
        }
        if (leaseWatch != null) leaseWatch.Dispose();
        if (pipeline == IntPtr.Zero) { inputReady.Dispose(); return; }
        gst_element_set_state(pipeline, 1); // GST_STATE_NULL
        if (channel != IntPtr.Zero) g_object_unref(channel);
        if (controlChannel != IntPtr.Zero) g_object_unref(controlChannel);
        if (telemetryChannel != IntPtr.Zero) g_object_unref(telemetryChannel);
        if (bus != IntPtr.Zero) g_object_unref(bus);
        if (encodedQueue != IntPtr.Zero) g_object_unref(encodedQueue);
        if (gccEstimator != IntPtr.Zero) g_object_unref(gccEstimator);
        if (directPacer != IntPtr.Zero) g_object_unref(directPacer);
        if (videoEncoder != IntPtr.Zero) g_object_unref(videoEncoder);
        g_object_unref(pipeline);
        pipeline = IntPtr.Zero;
        inputReady.Dispose();
        lock (frameTrace)
        {
            if (frameTrace.Count > 0)
            {
                if (pipelineLatency != null) frameTrace.Enqueue(pipelineLatency);
                if (audioSourceLatency != null) frameTrace.Enqueue(audioSourceLatency);
                File.WriteAllLines(Path.Combine(Path.GetTempPath(), "cloudgaming-gta-pipeline-timing.log"), frameTrace);
            }
        }
    }
}
