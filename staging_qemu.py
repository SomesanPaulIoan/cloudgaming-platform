"""QEMU staging launcher. Privileged PCI/network preparation is a separate owner."""
import json
import os
from pathlib import Path
import socket
import subprocess
import time


def gaming_cpu_layout(topology, allowed):
    """Reserve separate physical cores for guest, emulator and block I/O."""
    cores = {}
    for line in topology.splitlines():
        if not line or line.startswith("#"):
            continue
        cpu, core, node = map(int, line.split(","))
        cores.setdefault((node, core), []).append(cpu)
    groups = sorted((key, sorted(siblings)) for key, siblings in cores.items()
                    if set(siblings) <= allowed and 0 not in siblings)
    for node in sorted({key[0] for key, _ in groups}):
        local = [siblings for key, siblings in groups if key[0] == node]
        if len(local) >= 10:
            return node, [siblings[0] for siblings in local[:8]], local[8], local[9]
    raise RuntimeError("Gaming QA needs ten eligible physical cores in one NUMA node")



class QemuLauncher:
    def __init__(self, resources):
        self.resources = resources

    @staticmethod
    def qmp(path, command, arguments=None):
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(5)
            sock.connect(str(path))
            with sock.makefile("rwb") as wire:
                if "QMP" not in json.loads(wire.readline()):
                    raise RuntimeError("Invalid QMP console")
                for action, args in (("qmp_capabilities", None), (command, arguments)):
                    request = {"execute": action}
                    if args is not None:
                        request["arguments"] = args
                    wire.write(json.dumps(request).encode() + b"\n")
                    wire.flush()
                    while raw := wire.readline():
                        reply = json.loads(raw)
                        if "event" in reply:
                            continue
                        if "error" in reply:
                            raise RuntimeError(reply["error"])
                        break
                    else:
                        raise RuntimeError("QMP disconnected")
                return reply["return"]

    def start_or_reconcile(self, domain, token, disk):
        if domain.request.guest != "ubuntu":
            raise ValueError("The Ubuntu QEMU launcher cannot start a Windows domain")
        session = domain.request.session
        # prepare must validate/reconcile PCI, TAPs and CID against this lease.
        runtime = self.resources.prepare(domain, token)
        control = runtime.sockets / "qmp.sock"
        if control.exists():
            actual = self.qmp(control, "query-uuid")
            if actual["UUID"] != str(session):
                raise RuntimeError("QMP ownership mismatch")
            self.resources.ensure_relay(runtime, session, token)
            return

        disk = Path(disk).resolve(strict=True)
        request = domain.request
        if not Path("/dev/kvm").exists():
            raise RuntimeError("KVM is required")
        placement = None
        if getattr(runtime, "qa_gaming_placement", False):
            if (request.vcpus, request.ram_mib) != (8, 16384) or domain.pci_functions[0] != "0000:01:00.0":
                raise RuntimeError("Unexpected lease for experimental gaming placement")
            topology = subprocess.check_output(["lscpu", "-p=CPU,CORE,NODE"], text=True, timeout=5)
            placement = gaming_cpu_layout(topology, os.sched_getaffinity(0))
        args = [*runtime.argv_prefix,
            "qemu-system-x86_64", "-no-user-config", "-name", "pcg-" + str(session),
            "-uuid", str(session), "-machine", "q35,accel=kvm", "-cpu", "host",
            "-m", str(request.ram_mib), "-smp", str(request.vcpus), "-display", "none",
            "-drive", "if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd",
            "-drive", f"if=pflash,format=raw,file={runtime.directory / 'vars.fd'}",
            "-drive", f"if=virtio,format=qcow2,file={disk}",
            "-drive", f"media=cdrom,format=raw,readonly=on,file={disk.parent / 'browser.iso'}",
            "-qmp", f"unix:{control},server=on,wait=off",
            "-serial", f"file:{runtime.sockets / 'serial.log'}",
            "-device", f"vhost-vsock-pci,guest-cid={runtime.cid}",
            "-device", "virtio-serial-pci",
            "-chardev", f"socket,id=agent,path={runtime.sockets / 'agent.sock'},server=on,wait=off",
            "-device", "virtserialport,chardev=agent,name=org.qemu.guest_agent.0",
        ]
        if placement:
            node, _, _, _ = placement
            args[args.index("-smp") + 1] = "8,sockets=1,cores=8,threads=1"
            system_drive = f"if=virtio,format=qcow2,file={disk}"
            drive_index = args.index(system_drive)
            del args[drive_index - 1:drive_index + 1]
            args.extend(["-S", "-object",
                         f"memory-backend-ram,id=qa-ram,size=16384M,host-nodes={node},policy=bind",
                         "-numa", "node,nodeid=0,memdev=qa-ram", "-object", "iothread,id=qa-storage",
                         "-drive", f"if=none,id=qa-os,format=qcow2,file={disk},cache=none,aio=threads",
                         "-device", "virtio-blk-pci,drive=qa-os,iothread=qa-storage"])
        if getattr(runtime, "sandbox", False):
            args += ["-sandbox", "on,obsolete=deny,elevateprivileges=deny,spawn=deny,resourcecontrol=deny"]
        if runtime.game_disk is not None:
            readonly = ",readonly=on" if getattr(runtime, "game_readonly", False) else ""
            args += ["-drive", f"if=virtio,format=qcow2,file={runtime.game_disk}{readonly}"]
        if cache := getattr(runtime, "steam_cache", None):
            args += ["-drive", f"if=virtio,format=raw,file={cache},readonly=on"]
        if fixture := getattr(runtime, "qa_game_fixture", None):
            args += ["-drive", f"if=none,id=qa-game,format=raw,file={fixture},readonly=on",
                     "-device", "virtio-blk-pci,drive=qa-game,serial=pcg-qa-stk"]
        for index, tap in enumerate((runtime.media_tap, runtime.egress_tap)):
            if index == 1 and runtime.egress_mac:
                mac = f",mac={runtime.egress_mac}"
            else:
                mac = ""
            key = f"tap{index}"
            args += ["-netdev", f"tap,id={key},ifname={tap},script=no,downscript=no",
                     "-device", f"virtio-net-pci,netdev={key}{mac}"]
        for pci in domain.pci_functions:
            args += ["-device", f"vfio-pci,host={pci}"]
        log_path = runtime.directory / "qemu.log"
        with log_path.open("ab") as log:
            process = subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT,
                                       start_new_session=True)
        self.resources.record_process(runtime, token, process)
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            if process.poll() is not None:
                with log_path.open("rb") as log:
                    log.seek(max(0, log_path.stat().st_size - 4096))
                    detail = log.read().decode(errors="replace").strip()
                raise RuntimeError(f"{session}: QEMU exited with {process.returncode} before opening "
                                   f"its console: {detail or 'no diagnostic output'}")
            if control.exists():
                try:
                    actual = self.qmp(control, "query-uuid")
                except (ConnectionError, TimeoutError):
                    time.sleep(0.2)
                    continue
                if actual["UUID"] != str(session):
                    raise RuntimeError("QMP ownership mismatch")
                if placement:
                    _, cpu_ids, emulator, storage = placement
                    vcpus = sorted(self.qmp(control, "query-cpus-fast"), key=lambda row: row["cpu-index"])
                    io = next(row["thread-id"] for row in self.qmp(control, "query-iothreads")
                              if row["id"] == "qa-storage")
                    if len(vcpus) != len(cpu_ids):
                        raise RuntimeError("Unexpected gaming vCPU topology")
                    vcpu_tids = {row["thread-id"]: {cpu} for row, cpu in zip(vcpus, cpu_ids)}
                    for entry in Path(f"/proc/{process.pid}/task").iterdir():
                        tid = int(entry.name)
                        affinity = vcpu_tids.get(tid, set(storage if tid == io else emulator))
                        try:
                            os.sched_setaffinity(tid, affinity)
                            if os.sched_getaffinity(tid) != affinity:
                                raise RuntimeError("Gaming thread affinity could not be verified")
                        except ProcessLookupError:
                            if tid in vcpu_tids or tid == io or tid == process.pid:
                                raise
                    self.qmp(control, "cont")
                self.resources.ensure_relay(runtime, session, token)
                return
            time.sleep(0.1)
        raise TimeoutError("QEMU console did not become ready")

    def _verify_cleanup_owner(self, runtime, session):
        if self.qmp(runtime.sockets / "qmp.sock", "query-uuid")["UUID"] != str(session):
            raise RuntimeError("Refused shutdown of a different VM")

    def cleanup_verified(self, session, token):
        # load must refuse an unknown or stale lease, even when no QEMU exists.
        runtime = self.resources.load(session, token)
        control = runtime.sockets / "qmp.sock"
        self.resources.revoke_relay(runtime, session, token)
        process = runtime.process
        if control.exists() and (process is None or process.poll() is None):
            try:
                self._verify_cleanup_owner(runtime, session)
                self.qmp(control, "system_powerdown")
            except OSError:
                # QEMU may exit between checking the process and opening QMP.
                if process is None or process.poll() is None:
                    raise
        if not self.resources.wait_stopped(runtime, token):
            if not getattr(runtime, "allow_forced_stop", False) or process is None:
                return False
            if process.poll() is None:
                self._verify_cleanup_owner(runtime, session)
                try:
                    self.qmp(control, "quit")
                except ConnectionError:
                    # QEMU may close the socket before acknowledging quit.
                    pass
            if not self.resources.wait_stopped(runtime, token):
                return False
        # release must verify this exact VM is gone and preserve pending saves.
        return self.resources.release(runtime, session, token)
