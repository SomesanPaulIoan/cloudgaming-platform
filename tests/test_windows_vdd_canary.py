from hashlib import sha256
from pathlib import Path
import unittest
from zipfile import ZipFile


class WindowsVirtualDisplayCanaryTests(unittest.TestCase):
    def test_reviewed_driver_package_and_setup_invariants(self):
        archive = Path("guest/windows/assets/vdd-26.12.3-driver.zip")
        self.assertEqual(
            sha256(archive.read_bytes()).hexdigest(),
            "9238068c6288e05445381e7bfb111d71e1a554d44f5f9293d5156d181c83c066",
        )
        helper = Path("scripts/windows-vdd-canary.py").read_text()
        self.assertIn("SetupDiSetDeviceRegistryProperty", helper)
        self.assertIn('CharSet=CharSet.Unicode', helper)
        self.assertIn("def create_device", helper)
        self.assertIn("def remove_device", helper)
        self.assertIn("did not initialize", helper)
        self.assertIn("VddMode\\result.txt", helper)
        self.assertIn("def force_native_1440p_settings", helper)
        self.assertIn("def stage_displayconfig", helper)
        self.assertIn("Set-DisplayResolution", helper)
        self.assertEqual(
            sha256(Path(
                "guest/windows/assets/displayconfig-3.0.2/DisplayConfig.dll").read_bytes()).hexdigest(),
            "081fd8967ef5b37a5b011a0e7f96b00c1d4e50e3d5e31730366bd161ccfb99f3",
        )
        with ZipFile(archive) as package:
            self.assertIn(
                b"<D3D12SwapChain>true</D3D12SwapChain>",
                package.read("vdd_settings.xml"),
            )
        self.assertIn(
            b"<D3D12SwapChain>false</D3D12SwapChain>",
            helper.encode(),
        )
        self.assertIn("/disable-device", helper)
        self.assertIn("CustomerConsole]::Run", helper)
        control = Path("guest/windows/Control-QAPearlSeat.ps1").read_text()
        self.assertIn("The interactive Pearl process did not start. $detail", control)
        self.assertIn("miner.stderr", control)
        self.assertIn("launcher.pid", control)
        self.assertIn("The idle miner launcher returned no process ID", control)
        worker = Path("scripts/windows-catalog-worker.py").read_text()
        self.assertIn('invoke("remove-vdd")', worker)
        self.assertNotIn('invoke("disable-vdd")', worker)
        self.assertNotIn('invoke("mode-dormant")', worker)
        self.assertIn("deferred-after-customer-logon", worker)
        self.assertIn('invoke_canary_vdd(runtime, "create-vdd")', worker)
        self.assertIn('invoke_canary_vdd(runtime, "remove-vdd")', worker)
        self.assertIn("Windows VDD {action} failed", worker)

    def test_vdd_device_is_absent_across_profile_transitions(self):
        lifecycle = Path("windows_catalog_worker.py").read_text()
        self.assertLess(
            lifecycle.index("self.display_mode(False)"),
            lifecycle.index("return lease.cleanup()"),
        )
        self.assertLess(
            lifecycle.index("lease.prepare()"),
            lifecycle.index("self.display_mode(True)"),
        )

    def test_native_1440p_capture_and_sender_are_explicit(self):
        capture = Path("guest/windows/Test-QAWebRtc.ps1").read_text()
        sender = Path("windows_sender.py").read_text()
        self.assertIn('width=$PilotWidth,height=$PilotHeight', capture)
        self.assertIn("FitClient", capture)
        self.assertIn("The native 1440p customer display is unavailable.", capture)
        self.assertIn("IddCx adapters are intentionally absent", capture)
        self.assertIn("NATIVE_IDD_READY", capture)
        self.assertIn("$nativeDisplay.Mode.Width", capture)
        self.assertIn("No NVIDIA render adapter is available for WGC.", capture)
        self.assertIn("EnablePerMonitorV2", capture)
        self.assertIn('"monitor-handle=$($monitor.ToInt64())"', capture)
        controller = Path("guest/windows/Run-QAPilotInput.ps1").read_text()
        self.assertIn("QAPilotMonitor", controller)
        self.assertIn("verified GTA window or monitor", controller)
        self.assertIn('media["PCG_CS2_WIDTH"] == 2560', sender)
        self.assertIn('args += " -UseWindowAdapter"', sender)
        self.assertIn("max-size-buffers=2", capture)
        self.assertIn("$encoderPreset = 'p3'", capture)
        self.assertIn('"preset=$encoderPreset"', capture)
        self.assertIn("'vbv-buffer-size=150'", capture)
        self.assertNotIn("num-buffers=", capture)

    def test_developer_desktop_keeps_quality_floor_and_continuous_capture(self):
        capture = Path("guest/windows/Test-QAWebRtc.ps1").read_text()
        controller = Path("guest/windows/PilotGst.cs").read_text()
        self.assertIn("minimumAdaptiveKbps", controller)
        self.assertIn('"min-bitrate"', controller)
        self.assertIn("requestedVideoKbps / 2", controller)
        self.assertIn("captureTimesByPts", controller)
        self.assertIn("TryTracePts", controller)
        self.assertIn("$pulseSource = @'", capture)
        self.assertIn("$displayPulseProcess = Start-Process", capture)
        self.assertIn("[System.Windows.Forms.Application]::Run", capture)
        self.assertIn("$encodedWidth = 1920", capture)
        self.assertIn("$encodedHeight = 1080", capture)
        self.assertIn("$encoderElement = if ($DeveloperDesktop) { 'mfh264enc' }", capture)
        self.assertIn("'low-latency=true'", capture)
        self.assertIn('[Math]::Min($PilotVideoKbps, 12000)', capture)
        self.assertIn("if ($DeveloperDesktop -and $PilotVideoKbps -gt 12000)", capture)

    def test_developer_1080p_is_native_end_to_end(self):
        import importlib.util
        from zipfile import ZipFile

        spec = importlib.util.spec_from_file_location(
            "windows_vdd_canary", "scripts/windows-vdd-canary.py")
        canary = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(canary)
        with ZipFile("guest/windows/assets/vdd-26.12.3-driver.zip") as package:
            settings = canary.force_native_settings(
                package.read("vdd_settings.xml"), 1920, 1080)
        self.assertIn(b"<width>1920</width>", settings)
        self.assertIn(b"<height>1080</height>", settings)
        self.assertIn(b"<fallback_width>1920</fallback_width>", settings)
        self.assertIn(b"<fallback_height>1080</fallback_height>", settings)

        helper = Path("scripts/windows-vdd-canary.py").read_text()
        self.assertIn("def force_native_settings", helper)
        self.assertIn("def force_native_1440p_settings", helper)
        self.assertIn('"--width"', helper)
        self.assertIn('"--height"', helper)
        worker = Path("scripts/windows-catalog-worker.py").read_text()
        self.assertIn('developer_raw.get("width", 1920)', worker)
        self.assertIn('developer_raw.get("height", 1080)', worker)
        self.assertIn("((1920, 1080), (2560, 1440))", worker)
        self.assertIn('invoke("install", archive, "--width"', worker)
        self.assertIn('runtime, "mode", "--width"', worker)
        sender = Path("windows_sender.py").read_text()
        self.assertIn("((1920, 1080), (2560, 1440))", sender)
        lifecycle = Path("windows_catalog_worker.py").read_text()
        self.assertIn('self.developer.get("width", 1920)', lifecycle)
        self.assertIn('self.developer.get("height", 1080)', lifecycle)
        capture = Path("guest/windows/Test-QAWebRtc.ps1").read_text()
        self.assertIn("PrimaryScreen", capture)
        self.assertIn("The developer primary desktop is not", capture)
        session = Path("static/developer-session.js").read_text()
        self.assertIn("stats.refreshFps ?? videoRow.refreshFps", session)
        self.assertIn("display_cadence: stats.displayCadence", session)
        player = Path("static/windows-player.js").read_text()
        self.assertIn(
            "displayFps,\n        refreshFps,\n        displayCadence,", player)

    def test_developer_libraries_are_mounted_before_gta_and_compiler_source(self):
        guest = Path("windows_warm_guest.py").read_text()
        developer = guest[guest.index("class _DeveloperLease"):]
        self.assertLess(
            developer.index('script = SCRIPTS / "Prepare-DeveloperLibraries.ps1"'),
            developer.index("self.sender.prepare_gta_prerequisites()"),
        )
        prerequisites = Path("guest/windows/Prepare-GtaPrerequisites.ps1").read_text()
        self.assertIn("$developerLibraries = Join-Path $PSScriptRoot 'Prepare-DeveloperLibraries.ps1'", prerequisites)
        worker = Path("scripts/windows-catalog-worker.py").read_text()
        self.assertLess(
            worker.index("install_game_only_capture(runtime, game_only_capture)"),
            worker.index("installer.install_developer_scripts()"),
        )

    def test_reviewed_wgc_4ms_plugin_has_exact_stock_rollback(self):
        plugin = Path(
            "guest/windows/assets/gstd3d11-wgc-1.28.9-4ms.dll"
        )
        self.assertEqual(
            sha256(plugin.read_bytes()).hexdigest(),
            "13c9ada5fec2d8ad2f17adba3f6a1c3de047aa703ea8ef3d21b410b86eed8dc9",
        )
        worker = Path("scripts/windows-catalog-worker.py").read_text()
        self.assertIn(
            'WGC_STOCK_SHA256 = '
            '"178489dbccb3e9dcc92db20875176dca1df71892a9b1787ab4342f0465250b96"',
            worker,
        )
        self.assertIn(
            "def install_wgc_4ms_plugin(runtime):",
            worker,
        )
        self.assertIn(
            "$backup = $plugin + '.stock-1.28.9'",
            worker,
        )
        self.assertIn(
            "Copy-Item -LiteralPath $plugin -Destination $backup",
            worker,
        )
        self.assertIn(
            "if ($backupHash -ne $stock)",
            worker,
        )
        self.assertIn(
            "gst-inspect-1.0.exe",
            worker,
        )

    def test_gta_auth_surface_is_fail_closed_with_scoped_pointer(self):
        capture = Path("guest/windows/Get-CustomerStreamWindow.ps1").read_text()
        input_controller = Path("guest/windows/Run-QAPilotInput.ps1").read_text()
        sender = Path("windows_sender.py").read_text()
        self.assertIn("$title -match '^\\s*ERR_'", capture)
        self.assertIn("function Test-CustomerSteamLoginWindow", capture)
        self.assertIn("ActiveUser -eq 0", capture)
        self.assertIn("Login = $login", capture)
        self.assertIn("$loginInteractive = $CustomerPhase -eq 'auth'", input_controller)
        self.assertIn("(Test-CustomerSteamLoginWindow)", input_controller)
        self.assertIn("$authKeyboardOnly = $CustomerPhase -eq 'auth'", input_controller)
        self.assertIn("$agreementKeyboardOnly", input_controller)
        self.assertIn("$agreementInteractive", input_controller)
        self.assertIn("$authPointerSafe", input_controller)
        self.assertIn("$state.absolute.x -ge 1800", input_controller)
        self.assertIn("$state.absolute.y -ge 1800", input_controller)
        self.assertIn("$state.authClick -and $authPointerSafe", input_controller)
        self.assertIn("must not open certificate private-key UI", capture)
        self.assertIn("$authSurfaceReady = $CustomerPhase -eq 'auth'", input_controller)
        self.assertIn("$gst.WaitForInput(2)", input_controller)
        self.assertIn("@(17,18,91,92)", input_controller)
        self.assertIn("if ($authShortcutBlocked) { continue }", input_controller)
        self.assertIn("$pointerSafe = if ($authKeyboardOnly)", input_controller)
        self.assertIn("[QAPilotInput]::WindowVisible($handle,$game.Id)", input_controller)
        self.assertIn("($SyntheticPattern -or [QAPilotInput]::Foreground", input_controller)
        self.assertIn("($CustomerPhase -eq 'game' -or $SyntheticPattern)", input_controller)
        self.assertIn("Test-CustomerSteamAgreementWindow", input_controller)
        self.assertIn("Steam login surface ended", Path(
            "guest/windows/Test-QAWebRtc.ps1").read_text())
        self.assertIn("[QAPilotInput]::WindowTitle($handle) -ceq $target.Title", Path(
            "guest/windows/Test-QAWebRtc.ps1").read_text())
        self.assertIn("ensure_webrtc_firewall", Path("windows_sender.py").read_text())
        self.assertIn("Steam no longer reports an active Enhanced agreement", Path(
            "guest/windows/Test-QAWebRtc.ps1").read_text())
        self.assertIn("def wait_for_gta_content", sender)
        self.assertIn("GTA_CONTENT_READY:", sender)
        self.assertIn('result = "WAITING_FOR_STEAM_LAUNCH"', sender)
        self.assertNotIn("result = sender.launch_gta_executable()", sender)
        self.assertNotIn("-nobattleye", sender)
        self.assertNotIn("-nobattleye", Path("guest/windows/Start-QAGame.ps1").read_text())

    def test_direct_webrtc_negotiates_before_static_wgc_frame(self):
        pilot = Path("guest/windows/PilotGst.cs").read_text()
        negotiate = pilot[
            pilot.index("void NegotiateDirect()"):
            pilot.index("static bool AcceptsDirectAudio")]
        self.assertIn(
            "SetDirectRtpCaps(peer, \"sink_0\", DirectVideoCaps(), \"pcg-direct-video\")",
            negotiate)
        self.assertIn("gst_event_new_caps(caps)", pilot)
        self.assertIn("gst_event_new_stream_start(streamId)", pilot)
        self.assertIn("gst_pad_get_peer(pad)", pilot)
        self.assertIn("gst_pad_push_event(upstream, capsEvent)", pilot)
        self.assertIn("Do not make ICE/SDP wait for the", pilot)
        self.assertIn("encoding-name=H264", pilot)
        self.assertIn("rtcp-fb-transport-cc=(boolean)true", pilot)
        self.assertIn("max-size-buffers=2", Path("guest/windows/Test-QAWebRtc.ps1").read_text())
        self.assertIn("vbv-buffer-size=150", Path("guest/windows/Test-QAWebRtc.ps1").read_text())
        self.assertNotIn("num-buffers=", Path("guest/windows/Test-QAWebRtc.ps1").read_text())
        self.assertIn('SetUIntProperty(pay, "ssrc", directVideoSsrc', pilot)
        self.assertIn('"ssrc=(uint)" + directVideoSsrc', pilot)
        self.assertIn('",extmap-1=(string)" + TwccUri', pilot)
        self.assertIn("candidate=", pilot)

    def test_software_input_to_present_pattern_has_verified_marker(self):
        executable = Path("guest/windows/QAPatternSwapchain.exe")
        digest = sha256(executable.read_bytes()).hexdigest()
        self.assertEqual(
            digest,
            "46831b01fa2d626322526dce8e00c46b6b6ae521e07889eaebf10367f4a17129",
        )
        self.assertIn(digest, Path("guest/windows/Show-QADirect3D.ps1").read_text())
        self.assertIn("PlayoutMaxMs = 0", Path("guest/windows/Show-QADirect3D.ps1").read_text())
        self.assertIn("Separate audio sync requires the private direct-audio sender",
                      Path("guest/windows/Test-QAWebRtc.ps1").read_text())
        source = Path("guest/windows/QAPatternSwapchain.cpp").read_text()
        self.assertIn("WM_KEYDOWN", source)
        self.assertIn("VK_F12", source)
        self.assertIn("marker = (marker + 1) & 0xff", source)
        self.assertIn("PCG_QA_MARKER_EVENT", source)
        self.assertIn("PCG_QA_MARKER_PRESENT", source)
        self.assertIn("direct3d-render.log", Path(
            "guest/windows/Show-QADirect3D.ps1").read_text())
        self.assertIn("cloudgaming-gta-pipeline-timing.log", Path(
            "guest/windows/Run-QAPilotInput.ps1").read_text())
        benchmark = Path("scripts/qa-input-to-present.cjs").read_text()
        self.assertIn("requestVideoFrameCallback", benchmark)
        self.assertIn("inputToPresentMs", benchmark)
        self.assertIn("Physical keyboard scan", benchmark)
        self.assertIn("canvas.width = 208", benchmark)
        self.assertIn("getImageData(0, 0, canvas.width, canvas.height)", benchmark)
        stream = Path("windows_customer_stream.py").read_text()
        lifecycle = Path("windows_catalog_worker.py").read_text()
        self.assertIn("qa_pattern_width", stream)
        self.assertIn("qa_pattern_height", stream)
        self.assertIn('pending.get("qa_pattern_width")', lifecycle)
        self.assertIn('pending.get("qa_pattern_height")', lifecycle)
        self.assertIn('"qa-pattern-resolution"', lifecycle)
        self.assertIn("from pathlib import Path", lifecycle)


if __name__ == "__main__":
    unittest.main()
