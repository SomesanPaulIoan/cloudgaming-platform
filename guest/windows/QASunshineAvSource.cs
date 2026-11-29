// Local software marker measurement. Invoked only by the dedicated QA pattern.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Threading;

public sealed class QASunshineAvSource : IDisposable
{
    const string Gst = "gstreamer-1.0-0.dll";
    const string App = "gstapp-1.0-0.dll";
    const CallingConvention Abi = CallingConvention.Cdecl;

    [DllImport(Gst, CallingConvention = Abi)] static extern void gst_init(IntPtr argc, IntPtr argv);
    [DllImport(Gst, CallingConvention = Abi)] static extern IntPtr gst_parse_launch(string description, out IntPtr error);
    [DllImport(Gst, CallingConvention = Abi)] static extern int gst_element_set_state(IntPtr element, int state);
    [DllImport(Gst, CallingConvention = Abi)] static extern IntPtr gst_bin_get_by_name(IntPtr bin, string name);
    [DllImport(Gst, CallingConvention = Abi)] static extern void gst_object_unref(IntPtr pointer);
    [DllImport(Gst, CallingConvention = Abi)] static extern IntPtr gst_sample_get_buffer(IntPtr sample);
    [DllImport(Gst, CallingConvention = Abi)] static extern UIntPtr gst_buffer_extract(IntPtr buffer, UIntPtr offset, byte[] destination, UIntPtr length);
    [DllImport(Gst, CallingConvention = Abi)] static extern void gst_mini_object_unref(IntPtr pointer);
    [DllImport(App, CallingConvention = Abi)] static extern IntPtr gst_app_sink_try_pull_sample(IntPtr sink, ulong timeout);

    readonly Stopwatch clock = Stopwatch.StartNew();
    readonly List<double> flashes = new List<double>();
    readonly List<double> tones = new List<double>();
    readonly double[] sine = new double[480];
    readonly double[] cosine = new double[480];
    IntPtr pipeline, videoSink, audioSink;
    Thread videoWorker, audioWorker;
    volatile bool stopping;

    public QASunshineAvSource(uint patternPid)
    {
        for (int i = 0; i < sine.Length; i++) {
            double phase = i * 2 * Math.PI * 1500 / 48000;
            sine[i] = Math.Sin(phase);
            cosine[i] = Math.Cos(phase);
        }
        gst_init(IntPtr.Zero, IntPtr.Zero);
        IntPtr error;
        string description =
            "d3d11screencapturesrc capture-api=dxgi monitor-index=0 show-cursor=false " +
            "crop-x=952 crop-y=532 crop-width=16 crop-height=16 ! " +
            "video/x-raw,format=BGRA,width=16,height=16,framerate=60/1 ! " +
            "appsink name=pixels sync=false max-buffers=1 drop=true " +
            "wasapi2src loopback=true loopback-mode=include-process-tree loopback-target-pid=" + patternPid +
            " low-latency=true ! audioconvert ! audioresample ! audio/x-raw,format=F32LE,channels=1,rate=48000 ! " +
            "audiobuffersplit output-buffer-duration=1/100 ! appsink name=pcm sync=false max-buffers=4 drop=true";
        pipeline = gst_parse_launch(description, out error);
        try {
            if (pipeline == IntPtr.Zero || error != IntPtr.Zero) throw new InvalidOperationException("Cannot assemble local A/V capture");
            videoSink = gst_bin_get_by_name(pipeline, "pixels");
            audioSink = gst_bin_get_by_name(pipeline, "pcm");
            if (videoSink == IntPtr.Zero || audioSink == IntPtr.Zero || gst_element_set_state(pipeline, 4) == 0)
                throw new InvalidOperationException("Cannot start local A/V capture");
            videoWorker = StartWorker(videoSink, new byte[16 * 16 * 4], IsWhite, flashes);
            audioWorker = StartWorker(audioSink, new byte[480 * 4], HasTone, tones);
        } catch {
            Dispose();
            throw;
        }
    }

    static bool IsWhite(byte[] bytes)
    {
        const int center = (8 * 16 + 8) * 4;
        return bytes[center] >= 220 && bytes[center + 1] >= 220 && bytes[center + 2] >= 220;
    }

    bool HasTone(byte[] bytes)
    {
        double real = 0, imaginary = 0;
        for (int i = 0; i < sine.Length; i++) {
            double sample = BitConverter.ToSingle(bytes, i * 4);
            real += sample * cosine[i];
            imaginary += sample * sine[i];
        }
        return 2 * Math.Sqrt(real * real + imaginary * imaginary) / sine.Length > 0.02;
    }

    Thread StartWorker(IntPtr sink, byte[] bytes, Predicate<byte[]> marker, List<double> events)
    {
        var worker = new Thread(() => {
            bool prior = false;
            while (!stopping) {
                IntPtr sample = gst_app_sink_try_pull_sample(sink, 50000000);
                if (sample == IntPtr.Zero) continue;
                try {
                    double observed = clock.Elapsed.TotalMilliseconds;
                    IntPtr buffer = gst_sample_get_buffer(sample);
                    if (buffer == IntPtr.Zero ||
                        gst_buffer_extract(buffer, UIntPtr.Zero, bytes, (UIntPtr)bytes.Length).ToUInt64() != (ulong)bytes.Length)
                        continue;
                    bool present = marker(bytes);
                    if (present && !prior) events.Add(observed);
                    prior = present;
                } finally {
                    gst_mini_object_unref(sample);
                }
            }
        });
        worker.IsBackground = true;
        worker.Start();
        return worker;
    }

    public double[] Flashes { get { return flashes.ToArray(); } }
    public double[] Tones { get { return tones.ToArray(); } }

    public void Dispose()
    {
        stopping = true;
        if (videoWorker != null) videoWorker.Join();
        if (audioWorker != null) audioWorker.Join();
        if (pipeline != IntPtr.Zero) gst_element_set_state(pipeline, 1);
        if (videoSink != IntPtr.Zero) gst_object_unref(videoSink);
        if (audioSink != IntPtr.Zero) gst_object_unref(audioSink);
        if (pipeline != IntPtr.Zero) gst_object_unref(pipeline);
        videoSink = audioSink = pipeline = IntPtr.Zero;
    }
}
