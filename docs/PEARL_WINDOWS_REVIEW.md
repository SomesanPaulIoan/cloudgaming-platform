# Pearl Fortune v2.4.2 Windows review

The quarantined binary was extracted from the official Pearl Fortune v2.4.2 Windows asset. Archive SHA-256 `997ce64d222e8249c38ba8bb498905f61d383f2cffb145706548e63cb680293f` matches the release digest. Extracted `miner.exe` SHA-256 is `3beeea1c6716c9a638dda842983b174d25fe5bd5d5876966150a1297269b95e7`. The PE certificate table address and length are both zero. The archive match establishes provenance relative to that release, and no Authenticode signature establishes publisher identity for the executable. [Official release](https://github.com/pearlfortune/pearl-miner/releases/tag/v2.4.2)

Defender event 1117 recorded `Trojan:Win32/Bearfoos.B!ml`, threat ID 2147731849, severity Severe, real-time detection and successful quarantine. The event names the executable and scheduled task as affected resources. The VM has no running miner and Defender real-time protection is active. No exclusion or quarantine override was applied. A similar classification is documented by a different miner publisher. It does not establish the verdict for this artifact. [Unrelated public report](https://github.com/redPeaRL-miner/redpearl-miner-releases/blob/main/HELP.md)

Prior operator telemetry showed the approved miner process, TLS connectivity to the configured Pearl Fortune pool and six accepted shares in a controlled run. There is no complete historical process and network capture retained for that run. Verify the publisher build and persistence or network behavior in a clean isolated image before any future resumption. User credentials and session profiles are excluded from the report.

## Submission text

Please review the attached original `miner.exe` from the Pearl Fortune v2.4.2 Windows release. Microsoft Defender Antivirus detected `Trojan:Win32/Bearfoos.B!ml` on Windows 11 Enterprise LTSC evaluation, build 26100, and quarantined it. Security intelligence was 1.463.478.0 and engine 1.1.26110.3. The event was 1117 and the threat ID was 2147731849. The SHA-256 of the executable is `3beeea1c6716c9a638dda842983b174d25fe5bd5d5876966150a1297269b95e7`. The archive matches the digest published by the release. We request a verdict and any details useful for validation. The sample is only the published executable. Please omit wallet, task arguments and private host details from further correspondence.

For the maintainer, request a signed build, release provenance and an independent analysis of the exact hash. [Microsoft sample submission](https://www.microsoft.com/en-us/wdsi/filesubmission)
