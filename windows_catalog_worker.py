"""Run an assigned catalog lease through the real Windows launcher and GOLDEN."""
from contextlib import nullcontext
import logging
from pathlib import Path
from time import monotonic, sleep
from uuid import UUID

from windows_display import prepare_display
from windows_lease_network import WindowsLeaseNetwork
from windows_pilot_signaling import SignalingConflict
from windows_sender import WindowsSender, run_developer_desktop, run_golden, run_pattern
from windows_qemu import WindowsQemuLauncher
from windows_warm_seat import WindowsHandoffCancelled
from windows_games import CATALOG_APP_IDS


LOG = logging.getLogger(__name__)


class WindowsCatalogWorker:
    def __init__(self, backend, worker, gpu, request, username, *, stopping, audio=False,
                 gpu_scope=nullcontext, warm_runtime=None, cs2_worker=None,
                 virtual_display=None, display_mode=None, configure_dwm=None,
                 developer=None):
        self.backend = backend
        self.worker = worker
        self.gpu = gpu
        self.request = request
        self.username = username
        self.stopping = stopping
        self.audio = audio
        self.gpu_scope = gpu_scope
        self.warm_runtime = warm_runtime
        self.cs2_worker = cs2_worker
        self.virtual_display = virtual_display
        self.display_mode = display_mode
        self.configure_dwm = configure_dwm
        self.developer = developer
        self.next_health_check = 0
        self.next_mining_check = 0

    def serve(self, stop_event, wait_seconds=2):
        """Poll for customer leases until the service is asked to stop."""
        while not stop_event.is_set():
            try:
                pending = self.run_pending()
            except OSError as exc:
                # A controller/gateway restart is transient. Keep the verified
                # images and worker process alive instead of rehashing them.
                LOG.warning("Windows controller unavailable (%s: %s); retrying",
                            type(exc).__name__, exc)
                pending = False
            if not pending:
                stop_event.wait(wait_seconds)

    def run_pending(self):
        if self.developer is not None:
            return self.run_developer_pending()
        applications = sorted(self.warm_runtime.games) if self.warm_runtime is not None else [
            app_id for app_id, worker in ((3240220, self.worker), (730, self.cs2_worker))
            if worker is not None
        ]
        health = None
        if self.warm_runtime is not None:
            now = monotonic()
            if now >= self.next_health_check:
                self.warm_runtime.verify_owner()
                self.next_health_check = now + 15
            if not self.warm_runtime.seat.idle():
                try:
                    self.warm_runtime.seat.reconcile()
                except Exception:
                    # A post-lease miner restart is retryable. Keep the
                    # permanent Windows VM and its GPU assignment alive
                    # instead of forcing a full slot reboot.
                    LOG.exception("Windows idle miner reconciliation will retry")
                return False
            # Mining remains a commercially available state while Pearl waits
            # for its first accepted post-lease share. Verify that share on a
            # bounded cadence without delaying the catalog heartbeat.
            if (self.warm_runtime.seat.phase() == "mining"
                    and now >= self.next_mining_check):
                try:
                    self.warm_runtime.seat.reconcile()
                except Exception:
                    LOG.exception("Windows Pearl share verification will retry")
                self.next_mining_check = monotonic() + 5
            health = self.warm_runtime.health()
        pending = self.backend.request(self.gpu, "windows-pending", [], apps=applications,
                                       health=health)
        if not pending:
            return False
        if self.warm_runtime is not None:
            return self.run_warm_lease(pending)
        with self.gpu_scope():
            return self.run_lease(pending)

    def run_lease(self, pending):
        session = UUID(pending["id"])
        generation = pending["generation"]
        app_id = pending.get("app_id", 3240220)
        def media(**payload):
            return self.backend.windows_media(self.gpu, session, **payload)

        def control(action, *args):
            return self.backend.request(self.gpu, action, [str(session), *args])

        if app_id not in (3240220, 730) or (app_id == 730 and (self.cs2_worker is None or pending["setup"])):
            LOG.error("Unsupported Windows lease %s for Steam AppID %s on this slot", session, app_id)
            control("stop")
            control("finalize", "FAILED")
            return True
        worker = self.cs2_worker if app_id == 730 else self.worker

        request = self.request(session)
        media(operation="claim", generation=generation)
        token = None
        ready = False
        try:
            worker.launcher.resources.select_profile(session, pending["account_id"], pending["setup"])
            for state in ("PREPARING_GPU", "CREATING_VM", "BOOTING_VM"):
                control("advance", state)
            token = worker.start(request)
            if control("state") not in ("STOPPING", "CLEANING"):
                control("advance", "PREPARING_STREAM")
                runtime = worker.launcher.load_running(session, token)
                network = WindowsLeaseNetwork(runtime, session)
                sender = WindowsSender(runtime, self.username, request.slot.egress, app_id=app_id)
                if app_id == 730:
                    worker.launcher.start_windows_steam(session, token)

                def launch_game():
                    if app_id == 3240220:
                        worker.launcher.start_windows_game(session, token)
                    elif sender.launch_authenticated_game() not in ("CS2_LAUNCH_DISPATCHED", "ALREADY_LAUNCHING"):
                        raise RuntimeError("Steam authentication was lost before the CS2 launch")

                ready = run_golden(sender, network, media, generation,
                    lambda: self.stopping() or control("state") in ("STOPPING", "CLEANING"),
                    audio=self.audio, setup=pending["setup"],
                    launch_game=launch_game, sender_turn=pending.get("sender_turn"))
        except SignalingConflict:
            LOG.info("Windows signaling ended for %s", session)
        except Exception:
            LOG.exception("Windows catalog lease %s failed", session)
        finally:
            control("stop")
            if token is None:
                token = next((owner for item, owner, _ in worker.leases.active()
                              if item.session == session), None)
            if token is not None and not worker.stop(session, token):
                raise RuntimeError("Windows hardware remains fenced after lease cleanup")
            control("finalize", "COMPLETED" if ready else "FAILED")
        return True

    def run_developer_pending(self):
        """Serve the isolated Developer Full Access slot without commercial jobs."""
        warm = self.warm_runtime
        if warm is None or not self.developer:
            raise RuntimeError("Developer Full Access requires the warm Windows runtime")
        warm.verify_owner()
        if not warm.seat.idle():
            warm.seat.reconcile()
            return False
        pending = self.backend.request(self.gpu, "developer-pending", [])
        if not pending:
            return False
        return self.run_developer(pending)

    def run_developer(self, pending):
        machine_id = UUID(pending["id"])
        lease_id = UUID(pending["lease_id"])
        generation = int(pending["generation"])
        warm = self.warm_runtime

        def media(payload):
            if not isinstance(payload, dict):
                raise ValueError("Invalid developer media request")
            return self.backend.request(
                self.gpu, "developer-media", [str(lease_id)], developer=payload)

        lease = warm.lease_developer(lease_id, "pcg-dev")
        handled = False
        display = self.display_mode
        display_enabled = False

        def set_display(enabled):
            nonlocal display_enabled
            if display is None:
                return None
            if enabled:
                # Mark the intent before create-device/mode so a partial
                # failure still tears the virtual monitor down before the
                # console returns to the idle mining account.
                display_enabled = True
            try:
                return display(enabled)
            finally:
                if not enabled:
                    display_enabled = False

        def cleanup():
            try:
                if display_enabled and display is not None:
                    set_display(False)
            except Exception:
                LOG.exception("Could not detach the developer virtual display")
            return lease.cleanup()

        try:
            with warm.seat.checkout(
                    lease_id, lease.volume, lease.username, cleanup, admin=True):
                sender, network = lease.prepare_developer()
                set_display(True)
                if self.configure_dwm is not None:
                    self.configure_dwm()
                run_developer_desktop(
                    sender, network, media, generation, self.stopping,
                    width=self.developer.get("width", 1920),
                    height=self.developer.get("height", 1080),
                    video_kbps=self.developer.get("video_kbps", 20000),
                    fec_percent=self.developer.get("fec_percent", 10),
                    audio_kbps=self.developer.get("audio_kbps", 128),
                    audio_frame_ms=self.developer.get("audio_frame_ms", 10),
                    playout_max_ms=self.developer.get("playout_max_ms", 20),
                    restart=lease.reboot,
                    display_disable=(
                        (lambda: set_display(False))
                        if display is not None else None),
                    display_ready=(
                        (lambda: set_display(True))
                        if display is not None else None),
                    configure_dwm=self.configure_dwm)
                handled = True
        except Exception as error:
            LOG.exception("Developer Full Access machine %s failed", machine_id)
            try:
                media({"operation": "failed", "generation": generation,
                       "error": f"{type(error).__name__}: {error}"[:900]})
            except Exception:
                LOG.exception("Could not publish developer failure state")
            return True
        if handled:
            try:
                media({"operation": "stopped", "generation": generation,
                       "detail": "Mașina virtuală a fost oprită și GPU-ul a fost eliberat"})
            except Exception:
                LOG.exception("Could not publish developer stopped state")
        return True

    def run_warm_lease(self, pending):
        session = UUID(pending["id"])
        generation = pending["generation"]
        app_id = pending.get("app_id", 3240220)
        warm = self.warm_runtime
        if app_id not in CATALOG_APP_IDS:
            raise ValueError("Unsupported warm Windows catalog title")

        def media(**payload):
            return self.backend.windows_media(self.gpu, session, **payload)

        def control(action, *args):
            return self.backend.request(self.gpu, action, [str(session), *args])

        def stopping():
            return self.stopping() or control("state") in ("STOPPING", "CLEANING")

        pipeline_started = monotonic()
        timing = {}
        # Resolve the encrypted volume and seat identity first. A provisioning
        # error must not consume a reservation or disturb the idle miner.
        qa_pattern = pending.get("qa_pattern") is True
        lease = warm.lease(
            session, pending["account_id"], pending["setup"], app_id,
            synthetic=qa_pattern)
        timing["lease"] = monotonic() - pipeline_started
        media(operation="claim", generation=generation)
        control("advance", "PREPARING_GPU")
        timing["allocated"] = monotonic() - pipeline_started
        ready = False
        customer_stopped = False

        def cleanup():
            if self.display_mode is not None:
                self.display_mode(False)
            control("stop")
            return lease.cleanup()

        def sync_profile():
            if not hasattr(warm.profiles, "sync_push"):
                return
            try:
                warm.profiles.sync_push(pending["account_id"])
            except Exception:
                # The replication layer keeps a dirty marker and retries before
                # the next pull. Mining and session finalization must still
                # proceed when the authority is temporarily unavailable.
                LOG.exception("Portable profile %s will retry its authority push",
                              pending["account_id"])

        def finalize(state):
            for attempt in range(6):
                try:
                    control("finalize", state)
                    return
                except OSError:
                    if attempt == 5:
                        raise
                    sleep(1.5 * (attempt + 1))

        try:
            with warm.seat.checkout(session, lease.volume, lease.username, cleanup,
                                    enroll=lease.enroll):
                timing["seat_ready"] = monotonic() - pipeline_started
                try:
                    if not stopping():
                        # Keep the existing backend transition contract. The
                        # seat is already running during both preparation stages.
                        control("advance", "CREATING_VM")
                        control("advance", "BOOTING_VM")
                        timing["vm_state"] = monotonic() - pipeline_started
                        sender, network = (
                            lease.prepare_pattern() if qa_pattern else lease.prepare())
                        timing["guest_ready"] = monotonic() - pipeline_started
                        if not stopping():
                            if self.display_mode is not None:
                                self.display_mode(True)
                                timing["virtual_display"] = monotonic() - pipeline_started
                            if self.configure_dwm is not None:
                                self.configure_dwm()
                                timing["dwm_60hz"] = monotonic() - pipeline_started
                            control("advance", "PREPARING_STREAM")
                            timing["stream_state"] = monotonic() - pipeline_started
                            if qa_pattern:
                                planned = pending.get("planned_seconds")
                                duration = min(750, max(90, int(planned or 180) + 30))
                                width = pending.get("qa_pattern_width")
                                height = pending.get("qa_pattern_height")
                                if width is None or height is None:
                                    marker = Path(warm.runtime.directory) / "qa-pattern-resolution"
                                    if (marker.is_file() and not marker.is_symlink()
                                            and marker.stat().st_size <= 16):
                                        fields = marker.read_text(encoding="ascii").strip().split("x")
                                        if (len(fields) == 2 and fields[0].isdigit()
                                                and fields[1].isdigit()):
                                            width, height = map(int, fields)
                                if width is None or height is None:
                                    width, height = 2560, 1440
                                if (width, height) not in ((1920, 1080), (2560, 1440)):
                                    raise ValueError("Unsupported synthetic stream resolution")
                                ready = run_pattern(
                                    sender, network, media, generation, stopping,
                                    width=width, height=height, duration=duration)
                            else:
                                ready = run_golden(sender, network, media, generation, stopping,
                                    audio=self.audio, setup=pending["setup"], launch_game=lease.launch_game,
                                    sender_turn=pending.get("sender_turn"))
                            timing["ready"] = monotonic() - pipeline_started
                except SignalingConflict:
                    LOG.info("Windows warm signaling ended for %s", session)
                    customer_stopped = True
                except Exception:
                    LOG.exception("Windows warm lease %s failed", session)
        except WindowsHandoffCancelled:
            LOG.warning("Windows handoff %s was cancelled before profile attachment", session)
            customer_stopped = True
            control("stop")
        except Exception:
            # Checkout can fail while a profile is attached or a miner is
            # quiesced. Leave the slot fenced until its durable state is reconciled.
            LOG.exception("Windows warm pipeline setup failed for %s", session)
            control("stop")
            try:
                finalize("FAILED")
            except Exception:
                LOG.exception("Could not report failed cleanup for %s", session)
            LOG.info("Warm pipeline failure %s timings: %s", session, timing)
            raise
        # A dashboard cancellation is a successful session lifecycle even if
        # the customer stopped on an official login/update screen before the
        # first gameplay frame. It must not be surfaced or compensated as a
        # platform failure after cleanup has already succeeded.
        if control("state") in ("STOPPING", "CLEANING"):
            customer_stopped = True
        LOG.info("Warm pipeline %s timings: %s", session, timing)
        finalize("COMPLETED" if ready or customer_stopped else "FAILED")
        # Publishing the terminal lease state must not wait for a large profile
        # delta. The dirty marker remains authoritative if this process stops
        # during the handoff, and this worker does not accept another lease
        # until the push completes.
        sync_profile()
        return True


def prepare_catalog_guest(username, save_upstream, build, display_assets, *, story_mode=False):
    def prepare(runtime, domain):
        request = domain.request
        started = monotonic()
        sender = WindowsSender(runtime, username, request.slot.egress)
        network = WindowsLeaseNetwork(runtime, request.session)
        network.prepare()
        sender.synchronize_clock()
        if not sender.configure():
            raise RuntimeError("The Windows guest did not configure its lease adapters")
        if not getattr(runtime, "save_bridge_started", False):
            runtime.uplink_cleanup.enter_context(network.saves(save_upstream))
            runtime.save_bridge_started = True
        network_ready = monotonic()
        sender.install_capture_scripts(story_mode=story_mode)
        if not getattr(runtime, "display_ready", False):
            prepare_display(runtime, display_assets)
            runtime.display_ready = True
        display_ready = monotonic()
        if runtime.windows_setup:
            LOG.info("%s: Steam setup network %.1fs, capture and display %.1fs",
                     request.session, network_ready - started, display_ready - network_ready)
            return
        if not sender.mount_library(build):
            raise RuntimeError("The Windows guest did not attach its Enhanced library")
        library_ready = monotonic()
        if not getattr(runtime, "gta_prerequisites_ready", False):
            sender.prepare_gta_prerequisites()
            runtime.gta_prerequisites_ready = True
        LOG.info("%s: Windows network %.1fs, capture and display %.1fs, library %.1fs, GTA prerequisites %.1fs",
                 request.session, network_ready - started, display_ready - network_ready,
                 library_ready - display_ready, monotonic() - library_ready)

    return prepare


def prepare_cs2_guest(username, build, digest, display_assets):
    def prepare(runtime, domain):
        request = domain.request
        sender = WindowsSender(runtime, username, request.slot.egress, app_id=730)
        WindowsLeaseNetwork(runtime, request.session).prepare()
        sender.synchronize_clock()
        if not sender.configure():
            raise RuntimeError("The Windows guest did not configure the CS2 network")
        sender.install_capture_scripts()
        if not sender.mount_library(build, executable_sha256=digest, stop_steam_only=True):
            raise RuntimeError("Steam did not release the CS2 library before attachment")
        WindowsQemuLauncher.attach_cs2_library(runtime, request.session)
        if not sender.mount_library(build, executable_sha256=digest):
            raise RuntimeError("The Windows guest did not verify the CS2 library")
        prepare_display(runtime, display_assets)

    return prepare
