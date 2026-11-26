# Pilot on Rig 2

## Pearl migration

The original Docker container is retained, with its original configuration and writable layer. The private project runtime directory contains full Docker inspect JSON, a filesystem export and its SHA-256. The original container had zero mounts and declared zero volumes. The five replacements retain the original image digest, environment, entrypoint, arguments (including wallet, worker and `--gpu-devices all`), user and working directory. Docker restricts each to one UUID. The replacements deliberately use restart policy `no` so subsequent maintenance and VFIO isolation have an explicit owner. The original retains `unless-stopped`.

| Container | PCI graphics address |
|---|---|
| pearl-gpu-01 | 0000:01:00.0 |
| pearl-gpu-81 | 0000:81:00.0 |
| pearl-gpu-82 | 0000:82:00.0 |
| pearl-gpu-c1 | 0000:c1:00.0 |
| pearl-gpu-c2 | 0000:c2:00.0 |

Migration validation correlates a live process in each container with exactly its expected NVIDIA UUID and checks a fresh nonzero proof rate across three samples. Pool acknowledgements are checked separately. The first attempt required an accepted share from every device in eight minutes. Four devices passed that stricter check, and 01:00.0 continued reporting a healthy proof rate without a share in that interval. The script restored the original before a second controlled cutover. Rollback stops and removes only the newly created containers, then starts the retained original. After a future GPU pilot begins, rollback to the original must wait until all GPUs are back on the host.

## Hypervisor without host upgrades

APT simulation using `--no-install-recommends` and the packages below plans zero upgrades and 17 installs, but also proposes configuring the existing unpacked `nvidia-docker2` package. Therefore the simulation is a dependency check only. The pilot downloads and extracts the archives into `runtime/hypervisor` and validates executable versions without running maintainer scripts. The container used to build Ubuntu has a separate package database. It uses only `/dev/kvm`, bounded CPU and memory, a local build directory and the signed Ubuntu image. The builder publishes no ports or host sockets.

```text
acl ipxe-qemu libbrlapi0.8 libcacard0 libslirp0 liburing2 libusbredirparser1t64
libvirt-clients libvirt-daemon-driver-qemu libvirt-daemon libfdt1 seabios ovmf
qemu-system-common=1:8.2.2+ds-0ubuntu1.18
qemu-system-data=1:8.2.2+ds-0ubuntu1.18
qemu-system-x86=1:8.2.2+ds-0ubuntu1.18
qemu-utils=1:8.2.2+ds-0ubuntu1.18
```

QEMU CLI and OVMF were used to boot the build guest before attempting PCI assignment. This proves KVM access in the bounded builder. For PCI assignment an administrator must provide a controlled system-libvirt or equivalent host device handoff. Host package installation can be deferred. A system service, sysfs writes or added host device privileges are separate from running the builder.

## Gate for first PCI cycle

1. Verify that Vast.ai cannot allocate `c1:00` during the test. The current CLI account returned no host machines, and the existing daemon is active.
2. Confirm sudo or approved administrator execution for the PCI device handoff and return. Keep only the test GPU in scope. Monitor the other four miners during the test.
3. Make the immutable golden image available to the QEMU service account in an appropriate libvirt storage directory. Create a 250 GB overlay and an ISO labelled CIDATA with `guest/pci-smoke.user-data` as user-data and an instance-specific meta-data. Generate a Q35 domain with both PCI functions and no network for the first boot.
4. Stop only `pearl-gpu-c1`. Confirm there are no relevant NVIDIA or audio handles before starting the domain. Capture the guest serial log and require `GAMING_PCI_PROBE_OK` for NVIDIA, Vulkan and synthetic NVENC.
5. Confirm the VM is stopped, both host drivers are restored and the same UUID is visible in NVIDIA telemetry. Start `pearl-gpu-c1` and confirm a fresh accepted share. Quarantine the GPU if recovery fails.

The next boot adds a dedicated isolated guest network, the session provisioner, ephemeral Tailscale and human Moonlight pairing. `guest/probe-stream.sh` tests real X11 capture and NVENC. Input, audio, login, GTA V and session teardown require live testing.

## Cutover outcome

The second cutover passed on all five devices. The retained original is stopped. The second backup and current replacement IDs are in `runtime/pearl-backup-20261120-102223/`. The first backup is retained separately. The wallet and configuration live only in Docker and the private backup. A 32 GiB virtual golden QCOW2 was built and cleanly shut down under QEMU/KVM and OVMF, passed qemu-img check, and was set to mode 0444. The PCI pilot disk, seed ISO and schema-validated domain are in the private `runtime/pci-smoke/` directory. The domain has not been started.

The build used Ubuntu's signed Noble image SHA-256 `04e8f2461a16a44e78a370284471f29616cdd9baf1893df25807b71f985b6c94`, guest kernel 6.8.0-147-generic, Ubuntu NVIDIA driver 580.178.04 and the official Sunshine 2026.914.233613 Noble package. The first PCI probe uses guest UEFI without Secure Boot because the image uses a DKMS module signed with a local build key. This is a guest setting.

Final verification of the second cutover found accepted submissions from each new container. Counts at the recorded checkpoint were 01=3, 81=1, 82=4, c1=2 and c2=3. All five remained running. The original stopped after Docker's 20-second grace period and is retained for rollback. Vast.ai remained active with the same main PID. No host reboot or package changes were performed.

The isolated 250 GB clone reported GAMING_IMAGE_CLONE_OK and shut down. It confirmed the installed package set and the NVIDIA module for the running guest kernel. PCI assignment and live NVENC remain pending.
