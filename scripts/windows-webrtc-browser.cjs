const fs = require("node:fs");
const { chromium } = require("playwright");

(async () => {
    const ticket = fs.readFileSync(process.argv[2], "utf8").trim();
    if (!/^[A-Za-z0-9_-]{32}$/.test(ticket)) throw new Error("Invalid probe ticket");
    const browser = await chromium.launch({
        executablePath: process.env.PCG_QA_CHROME || undefined,
        args: ["--disable-features=WebRtcHideLocalIpsWithMdns", "--autoplay-policy=no-user-gesture-required"],
    });
    try {
        const page = await browser.newPage();
        await page.goto(`http://127.0.0.1:18751/${ticket}/`);
        const hasH264 = await page.evaluate(() => RTCRtpReceiver.getCapabilities("video")
            .codecs.some(codec => codec.mimeType.toLowerCase() === "video/h264"));
        if (!hasH264) throw new Error("This browser build does not advertise H.264 reception");
        await page.locator("#fullscreen").click();
        await page.waitForFunction(() => typeof window.fullscreenVerified === "boolean");
        const result = await page.evaluate(() => window.result);
        if (result.protocol !== "udp" || result.codec?.toLowerCase() !== "video/h264" ||
            result.resolution.join("x") !== "1920x1080") {
            throw new Error("Unexpected negotiated video transport");
        }
        if (process.env.PCG_QA_WGC === "1") {
            const matched = await page.evaluate(() => {
                const video = document.querySelector("video");
                const canvas = Object.assign(document.createElement("canvas"), { width: 32, height: 32 });
                const ctx = canvas.getContext("2d");
                ctx.drawImage(video, 0, 0, 32, 32);
                const pixels = ctx.getImageData(0, 0, 32, 32).data;
                let matches = 0;
                for (let i=0; i<pixels.length; i+=4) {
                    if (Math.abs(pixels[i] - 26) < 16 && Math.abs(pixels[i+1] - 46) < 16 &&
                        Math.abs(pixels[i+2] - 80) < 16) matches++;
                }
                return matches / 1024;
            });
            if (matched < 0.65) throw new Error("Decoded video does not match the isolated QA window");
            result.qaWindowPixelMatch = matched;
        }
        result.fullscreen = await page.evaluate(() => document.fullscreenElement === document.getElementById('player'));
        if (!result.fullscreen) throw new Error("Fullscreen was not established");
        await page.locator("#audio").click();
        result.audioUnmuted = await page.locator("video").evaluate(video => !video.muted);
        if (!result.audioUnmuted) throw new Error("The video remained muted");
        console.log(JSON.stringify(result));
    } finally {
        await browser.close();
    }
})().catch(error => { console.error(error.message); process.exitCode = 1; });
