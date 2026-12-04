/** Collect browser exports for one authorized, disposable QA VM. */
const { chromium } = require('playwright');
const { randomUUID } = require('node:crypto');
const { gunzipSync } = require('node:zlib');
const { execFileSync, spawn } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const {comparePlayer} = require('./qa-browser-pacing.cjs');
const origin = 'https://cloudgaming.ro';
const qa = JSON.parse(fs.readFileSync(0, 'utf8'));
const output = process.argv[2];
const scene = process.argv[3] || 'motion';
const pinVcpu = process.argv.includes('--pin-vcpu');
const receiverPlayout = process.argv.includes('--receiver-playout');
const requestedProfile = process.argv[4] || 'both';
assert(['both','auto-22','50ms-10','50ms-12','50ms-15','50ms-18','50ms-22','auto-15','20ms-15'].includes(requestedProfile));
assert(['motion','video','3d','kart','av'].includes(scene));
if (!output || !qa.email.endsWith('@example.test')) throw new Error('Use a dedicated QA identity and output directory');
const sleep = ms => new Promise(r => setTimeout(r, ms));
const measureSeconds = qa.measureSeconds ?? 620;
assert([120,620].includes(measureSeconds));

const rig = qa.rig || 'rig4';
assert(['rig2','rig3','rig4'].includes(rig));
const publicIp = rig === 'rig4' ? '86.124.100.90' : '86.125.131.3';
const endpoints = {
  rig3: 'paul-ioan-somesan-rig-ai-3@100.123.210.104',
  rig4: 'paul-ioan-somesan-rig-ai-4@100.80.13.40',
};
const sshOptions = ['-i', process.env.HOME + '/.ssh/pcg-rig-audit-ed25519',
  '-o', 'BatchMode=yes', '-o', 'IdentitiesOnly=yes', '-o', 'StrictHostKeyChecking=yes',
  '-o', 'ConnectTimeout=5'];
const rigSsh = [...sshOptions, endpoints[rig]];
const quote = value => "'" + value.replaceAll("'", "'\\''") + "'";
const nodeCommand = (target, args) => target === 'rig2' ? args :
  ['ssh', ...sshOptions, endpoints[target], args.map(quote).join(' ')];
const rigPython = args => nodeCommand(rig, ['sudo','-n','python3','-',...args]);
const browserRig = rig === 'rig4' ? 'rig2' : 'rig4';
const asSpawn = ([binary,...args]) => [binary,args];

function telemetry(session) {
  const rigLog = fs.openSync(path.join(output, 'rig4-counters.jsonl'), 'wx', 0o600);
  const wanLog = fs.openSync(path.join(output, 'wan-icmp.log'), 'wx', 0o600);
  const sampler = fs.openSync(path.join(__dirname, 'qa-rig-sample.py'), 'r');
  try {
    const processes = [
      spawn(...asSpawn(rigPython([session,'1600',rig])),
        {stdio:[sampler, rigLog, 'inherit']}),
      spawn(...asSpawn(nodeCommand(browserRig,['ping','-D','-n','-i','1','-c','1600',publicIp])),
        {stdio:['ignore', wanLog, 'inherit']}),
    ];
    for (const child of processes) {
      child.on('error', error => console.error('Auxiliary telemetry:', error.message));
    }
    return processes;
  } finally {
    for (const fd of [rigLog, wanLog, sampler]) fs.closeSync(fd);
  }
}

function guestAgent(session, commandName, args) {
  const request = JSON.stringify({execute:commandName, arguments:args});
  const helper = `import json,socket
with socket.socket(socket.AF_UNIX) as s:
 s.settimeout(5)
 s.connect("/var/lib/pcg-vm/" + ${JSON.stringify(session)} + "/qemu/agent.sock")
 s.sendall((${JSON.stringify(request)}+"\\n").encode())
 print(s.makefile("rb").readline().decode(),end="")`;
  const [binary,commandArgs] = asSpawn(nodeCommand(rig,['sudo','-n','python3','-c',helper]));
  const reply = JSON.parse(execFileSync(binary,commandArgs,{encoding:'utf8',timeout:15000,maxBuffer:4*1024*1024}));
  if (reply.error) throw new Error(reply.error.desc);
  return reply.return;
}

async function checkNativeEngine(session) {
  const source=`import os,re,subprocess,sys
from pathlib import Path
lines=subprocess.check_output(["/usr/bin/ss","-H","-ltnp","sport", "=", ":8080"],text=True)
pids=set(re.findall(r"pid=(\\d+)",lines))
assert len(pids)==1
pid=pids.pop()
paths={os.readlink(f"/proc/{pid}/exe")}
assert paths=={"/opt/pcg-selkies-rust/opt/selkies/bin/selkies"}, "Unexpected owner of server socket"
arguments=Path(f"/proc/{pid}/cmdline").read_bytes().split(bytes([0]))
if sys.argv[2] in ("rig2","rig3"):
 assert b"--video-bitrate=15000,8000-25000" in arguments, "Unexpected Rust encoder startup bitrate"
if sys.argv[1]=="capture-50":
 assert b"--framerate=50-50" in arguments
if sys.argv[1]=="copy-input":
 assert b"PIXELFLUX_NVENC_DIRECT=0" in Path(f"/proc/{pid}/environ").read_bytes().split(bytes([0]))
print(next(iter(paths)))`;
  const {pid}=guestAgent(session,'guest-exec',{path:'/usr/bin/python3',
    arg:['-c',source,qa.nvencVariant??'reference',rig],'capture-output':true});
  for (let attempt=0;attempt<12;attempt++) {
    await sleep(200);
    const status=guestAgent(session,'guest-exec-status',{pid});
    if (!status.exited) continue;
    assert.equal(status.exitcode,0,'The QA listener does not belong to the pinned Rust binary');
    return Buffer.from(status['out-data'],'base64').toString().trim();
  }
  throw new Error('QA engine verification timed out');
}

async function exportGuestTrace(session, destination) {
  const command = [
    'from pathlib import Path',
    'import gzip,os,shutil',
    'trace=Path(f"/run/user/{os.getuid()}/pcg-frame-trace.tsv")',
    'with trace.open("rb") as source, gzip.open("/tmp/pcg-frame-trace.tsv.gz","xb") as target:',
    '    shutil.copyfileobj(source,target)',
  ].join('\n');
  const {pid}=guestAgent(session,'guest-exec',{path:'/usr/sbin/runuser',
    arg:['-u','gaming','--','/usr/bin/python3','-c',command]});
  for(let attempt=0;attempt<35;attempt++){
    await sleep(250);
    const state=guestAgent(session,'guest-exec-status',{pid});
    if (!state.exited) continue;
    assert.equal(state.exitcode,0,'Unable to compress the QA frame trace');
    const handle=guestAgent(session,'guest-file-open',{path:'/tmp/pcg-frame-trace.tsv.gz',mode:'rb'});
    const output=fs.openSync(destination,'wx',0o600);
    try {
      let exported=0;
      while (exported<16*1024*1024) {
        const chunk=guestAgent(session,'guest-file-read',{handle,count:262144});
        const bytes=Buffer.from(chunk['buf-b64']||'','base64');
        fs.writeFileSync(output,bytes);
        exported+=bytes.length;
        if (chunk.eof) return;
        assert(bytes.length>0,'Empty guest trace read before EOF');
      }
      throw new Error('Compressed QA trace exceeded the bounded export');
    } finally {
      fs.closeSync(output);
      guestAgent(session,'guest-file-close',{handle});
    }
  }
  throw new Error('Timed out exporting the guest frame trace');
}

async function workload(session) {
  const source = fs.readFileSync(path.join(__dirname,'qa-gaming-motion.py'),'utf8');
  const duration = scene==='kart' ? String(measureSeconds+45) : '1500';
  const {pid} = guestAgent(session,'guest-exec',{path:'/usr/sbin/runuser',
    arg:['-u','gaming','--','/usr/bin/setpriv','--no-new-privs','--','/usr/bin/python3','-c',source,duration,scene,
      ...(scene==='kart' && process.env.PCG_QA_NATIVE_GL_TRACE ?
        [fs.readFileSync(process.env.PCG_QA_NATIVE_GL_TRACE).toString('base64')] : [])],
    'capture-output':true});
  await sleep(2000);
  const status = guestAgent(session,'guest-exec-status',{pid});
  if (status.exited) throw new Error('X11 workload quit: ' + Buffer.from(status['err-data']||'', 'base64').toString().slice(-700));
  if (scene === 'video' || scene === 'kart' || scene === 'av') {
    const waitSeconds = scene === 'kart' ? 215 : 85;
    const deadline = Date.now() + waitSeconds*1000;
    const {pid: readiness} = guestAgent(session, 'guest-exec', {path:'/usr/sbin/runuser',
      arg:['-u','gaming','--','/bin/bash','-c',
        'for ((i=0;i<'+(waitSeconds*2)+';i++)); do [[ -f /tmp/pcg-qa-'+scene+'-ready ]] && exit 0; sleep .5; done; exit 1']});
    while (true) {
      const probe = guestAgent(session,'guest-exec-status',{pid:readiness});
      const playback = guestAgent(session,'guest-exec-status',{pid});
      if (playback.exited) throw new Error('Video workload exited: ' +
        Buffer.from(playback['err-data']||'', 'base64').toString().slice(-700));
      if (probe.exited && probe.exitcode === 0) break;
      if (probe.exited || Date.now() >= deadline) throw new Error('Video workload readiness timed out');
      await sleep(2000);
    }
    await sleep(2000);
  }
  console.log('Guest workload started:',scene, scene === 'video' ? '(480 source PTS verified at 60 Hz)' : '');
}

async function openPeer(page, session) {
  await page.goto(origin + '/gaming/session/' + session);
  await page.locator('#connect').click();
  await page.locator('#quality-toggle').click();
  await page.frameLocator('#player').locator('#playButton').click({timeout:3000}).catch(()=>{});
}

async function pauseBrowserMedia(page, session) {
  await openPeer(page,session);
  await page.waitForFunction(()=>document.querySelector('#quality-metrics')?.textContent.includes('Direct · UDP'),
    null,{timeout:45000});
  const player=page.frames().find(frame=>frame.url().includes('/s/'+session));
  if (!player) throw new Error('QA player unavailable to keep the VM leased');
  return player.evaluate(async()=>{
    const channel=(window.qaInputChannels||[]).find(data=>data.readyState==='open');
    const peer=(window.qaPeers||[]).find(peer=>peer.connectionState==='connected');
    if (!channel || !peer) throw new Error('No active holder for the QA VM lease');
    const decoded=async()=>[...(await peer.getStats()).values()].find(row=>
      row.type==='inbound-rtp' && !row.isRemote && row.kind==='video')?.framesDecoded;
    channel.send('STOP_VIDEO');
    channel.send('STOP_AUDIO');
    await new Promise(resolve=>setTimeout(resolve,1500));
    const before=await decoded();
    await new Promise(resolve=>setTimeout(resolve,3000));
    const after=await decoded();
    if (!Number.isFinite(before) || before!==after || channel.readyState!=='open')
      throw new Error('Competing WebRTC video has not paused');
    return {before,after,channel:channel.readyState};
  });
}

async function selectedIce(page, session) {
  const player=page.frames().find(frame=>frame.url().includes('/s/'+session));
  if (!player) return null;
  return player.evaluate(async(expectedIp)=>{
    for (const peer of window.qaPeers || []) {
      if (peer.connectionState !== 'connected') continue;
      const stats = await peer.getStats();
      for (const transport of stats.values()) {
        if (transport.type !== 'transport') continue;
        const pair=stats.get(transport.selectedCandidatePairId);
        const local=stats.get(pair?.localCandidateId), remote=stats.get(pair?.remoteCandidateId);
        if (!local || !remote || !pair.nominated || pair.state !== 'succeeded') continue;
        const videoExtensions=peer.getReceivers().filter(r=>r.track.kind==='video')
          .flatMap(r=>r.getParameters().headerExtensions || []).filter(ext=>!ext.encrypted);
        const inboundVideo=[...stats.values()].find(row=>row.type==='inbound-rtp' && row.kind==='video' &&
          row.transportId===transport.id && /h264/i.test(stats.get(row.codecId)?.mimeType??''));
        const videoCodecs = peer.getReceivers().filter(r => r.track.kind === 'video')
          .flatMap(r => r.getParameters().codecs || []).map(codec => ({
            mimeType: codec.mimeType, payloadType: codec.payloadType,
          }));
        return {localProtocol:local.protocol, remoteProtocol:remote.protocol,videoSsrc:inboundVideo?.ssrc??null,
          videoPayloadType: stats.get(inboundVideo?.codecId)?.payloadType ?? null, videoCodecs,
          localType:local.candidateType, remoteType:remote.candidateType,
          videoTimingExtensionId:videoExtensions.find(
            ext=>ext.uri==='http://www.webrtc.org/experiments/rtp-hdrext/video-timing')?.id??null,
          absSendTimeExtensionId:videoExtensions.find(
            ext=>ext.uri==='http://www.webrtc.org/experiments/rtp-hdrext/abs-send-time')?.id??null,
          hostCandidateObserved:remote.address===expectedIp || null};
      }
    }
    return null;
  },publicIp);
}

async function waitForRustReconnect(page, session) {
  await openPeer(page, session);
  const deadline = Date.now() + 45000;
  while (Date.now() < deadline) {
    const player = page.frames().find(frame => frame.url().includes('/s/' + session));
    if (player && isDirectUdp(await selectedIce(page, session).catch(() => null))) {
      const decoded = await player.evaluate(async () => {
        for (const peer of window.qaPeers || []) {
          if (peer.connectionState !== 'connected') continue;
          const rows = [...(await peer.getStats()).values()];
          if (rows.some(row => row.type === 'inbound-rtp' && row.kind === 'video' && row.framesDecoded > 5))
            return true;
        }
        return false;
      }).catch(() => false);
      if (decoded) return;
    }
    await sleep(300);
  }
  throw new Error('Rust player did not resume video on a direct UDP candidate pair');
}

async function audioVideoOffset(page, session) {
  const player=page.frames().find(frame=>frame.url().includes('/s/'+session));
  if (!player) throw new Error('QA player unavailable');
  return player.evaluate(async()=>{
    const peer=(window.qaPeers||[]).find(p=>p.connectionState==='connected');
    const receivers=peer?.getReceivers()??[];
    const track=receivers.find(r=>r.track.kind==='audio')?.track;
    const videoTrack=receivers.find(r=>r.track.kind==='video')?.track;
    const video=[...document.querySelectorAll('video')].find(v=>v.videoWidth &&
      v.srcObject?.getVideoTracks?.().includes(videoTrack));
    if (!track || !video) throw new Error('QA audio or video track unavailable');
    const sound=new AudioContext();
    const source=sound.createMediaStreamSource(new MediaStream([track]));
    const analyser=sound.createAnalyser();
    analyser.fftSize=256;
    const mute=sound.createGain();
    mute.gain.value=0;
    source.connect(analyser).connect(mute).connect(sound.destination);
    const samples=new Float32Array(analyser.fftSize);
    const surface=document.createElement('canvas');
    surface.width=surface.height=2;
    const context=surface.getContext('2d',{willReadFrequently:true});
    const audio=[], visuals=[], playoutStats=[];
    let talking=false, green=false, callback, interval, statsInterval;
    try {
      await Promise.race([sound.resume(),new Promise((_,reject)=>setTimeout(()=>
        reject(new Error('QA Web Audio could not resume')),2500))]);
      interval=setInterval(()=>{
        analyser.getFloatTimeDomainData(samples);
        const active=samples.some(sample=>Math.abs(sample)>0.04);
        if (active && !talking) audio.push(performance.now());
        talking=active;
      },5);
      statsInterval=setInterval(async()=>{
        try {
          const tracks=[...(await peer.getStats()).values()].filter(s=>s.type==='inbound-rtp');
          const audio=tracks.find(s=>s.kind==='audio')?.estimatedPlayoutTimestamp;
          const video=tracks.find(s=>s.kind==='video')?.estimatedPlayoutTimestamp;
          if (Number.isFinite(audio) && Number.isFinite(video))
            playoutStats.push(Number((audio-video).toFixed(1)));
        } catch {}
      },250);
      function frame(_, metadata) {
        context.drawImage(video,0,0,2,2);
        const rgba=context.getImageData(0,0,2,2).data;
        const bright=rgba[1]>180 && rgba[0]<60 && rgba[2]<60 &&
                     rgba[13]>180 && rgba[12]<60 && rgba[14]<60;
        if (bright && !green) visuals.push(metadata.expectedDisplayTime);
        green=bright;
        callback=video.requestVideoFrameCallback(frame);
      }
      callback=video.requestVideoFrameCallback(frame);
      await new Promise(resolve=>setTimeout(resolve,15000));
    } finally {
      clearInterval(interval);
      clearInterval(statsInterval);
      if (callback!==undefined) video.cancelVideoFrameCallback(callback);
      await sound.close();
    }
    const pairs=[];
    for (const pulse of visuals) {
      const tone=audio.find(value=>Math.abs(value-pulse)<500);
      if (tone!==undefined) pairs.push(Number((tone-pulse).toFixed(1)));
    }
    if (pairs.length<3) throw new Error('Insufficient paired A/V test pulses');
    return {method:'Web Audio analysis time minus compositor expected display for synthetic pulses',
      audioPulses:audio.length,videoPulses:visuals.length,audioMinusVideoMs:pairs,
      receiverEstimatedAudioMinusVideoMs:playoutStats};
  });
}

function isDirectUdp(ice) {
  return ice?.localProtocol==='udp' && ice?.remoteProtocol==='udp' &&
    ![ice.localType,ice.remoteType].includes('relay');
}

async function inputToVideo(page, session) {
  guestAgent(session,'guest-exec',{path:'/usr/sbin/runuser',
    arg:['-u','gaming','--','/usr/bin/touch','/tmp/pcg-qa-enable-input-probe']});
  await sleep(700);
  const player = page.frames().find(frame=>frame.url().includes('/s/'+session));
  if (!player) throw new Error('Authorized QA player frame unavailable');
  const results=[];
  for (let i=0;i<12;i++) {
    const result=await player.evaluate(()=>{
      const tracks=new Set((window.qaPeers||[]).flatMap(peer=>peer.getReceivers().map(receiver=>receiver.track)));
      const element=[...document.querySelectorAll('video')].find(video=>
        video.videoWidth && !video.paused && video.srcObject?.getVideoTracks?.().some(track=>tracks.has(track)));
      if (!element) throw new Error('Active WebRTC video element unavailable');
      const channel=(window.qaInputChannels||[]).find(data=>data.readyState==='open');
      if (!channel) throw new Error('Browser QA input data channel unavailable');
      const canvas=document.createElement('canvas');
      canvas.width=8;
      canvas.height=6;
      const context=canvas.getContext('2d',{willReadFrequently:true});
      context.imageSmoothingEnabled=false;
      return new Promise(resolve=>{
        const started=performance.now();
        let callback;
        const onFrame=(_,frame)=>{
          context.drawImage(element,0,0,8,6);
          const colors=context.getImageData(0,0,8,6).data;
          let green=0;
          for (let pixel=0;pixel<colors.length;pixel+=4) {
            if (colors[pixel+1]>200 && colors[pixel]<55 && colors[pixel+2]<55) green++;
          }
          if (green>=16 && frame.expectedDisplayTime>=started) {
            clearTimeout(timeout);
            resolve(frame.expectedDisplayTime-started);
          } else {
            callback=element.requestVideoFrameCallback(onFrame);
          }
        };
        const timeout=setTimeout(()=>{
          element.cancelVideoFrameCallback(callback);
          resolve(null);
        },1700);
        callback=element.requestVideoFrameCallback(onFrame);
        channel.send('kd,65478');
        setTimeout(()=>{if(channel.readyState==='open') channel.send('ku,65478');},80);
      });
    });
    results.push(result);
    await sleep(520);
  }
  const {pid}=guestAgent(session,'guest-exec',{path:'/usr/sbin/runuser',
    arg:['-u','gaming','--','/usr/bin/python3','-c',
      'from pathlib import Path; p=Path("/tmp/pcg-qa-input-events.jsonl");print(len(p.read_text().splitlines()) if p.exists() else 0)'],
    'capture-output':true});
  let guestPulses=null;
  for(let attempt=0;attempt<8;attempt++){
    await sleep(150);
    const evidence=guestAgent(session,'guest-exec-status',{pid});
    if(evidence.exited){
      if(evidence.exitcode===0) guestPulses=Number(Buffer.from(evidence['out-data']||'','base64').toString().trim());
      break;
    }
  }
  return {method:'authenticated browser data channel key pulse to the first compositor frame containing the guest response',
    measurementsMs:results,guestPulses};
}

async function checkPresentationControls(page, session) {
  const player=page.frames().find(frame=>frame.url().includes('/s/'+session));
  if (!player) throw new Error('Authorized QA player unavailable');
  await page.locator('#fullscreen').click();
  const fullscreen=await page.waitForFunction(()=>Boolean(document.fullscreenElement),
    null,{timeout:4000}).then(()=>true,()=>false);
  const pointerLock=await player.waitForFunction(()=>Boolean(document.pointerLockElement),
    null,{timeout:2500}).then(()=>true,()=>false);
  await page.evaluate(async()=>{if(document.fullscreenElement) await document.exitFullscreen();});
  const source=`import glob, os, select, struct, time
from pathlib import Path
assert Path("/run/browser-seed/qa-direct-port").is_file()
deadline=time.monotonic()+6
fds=[]
while not fds and time.monotonic()<deadline:
 for node in glob.glob("/sys/class/input/event*"):
  name=Path(node,"device/name").read_text().lower()
  if "x-box 360" in name or "xbox 360" in name:
   fds.append(os.open("/dev/input/"+Path(node).name,os.O_RDONLY|os.O_NONBLOCK))
 if not fds: time.sleep(.1)
event=struct.Struct("@llHHi")
pressed=False
while fds and time.monotonic()<deadline:
 ready=select.select(fds,[],[],.25)[0]
 for fd in ready:
  for _,_,kind,code,value in event.iter_unpack(os.read(fd,event.size*16)):
   if kind==1 and code==304 and value==1: pressed=True
   if kind==1 and code==304 and value==0 and pressed:
    print("virtual-gamepad-button-observed")
    raise SystemExit
raise SystemExit(1)`;
  const {pid}=guestAgent(session,'guest-exec',{path:'/usr/bin/python3',arg:['-c',source],'capture-output':true});
  try {
    await player.evaluate(async()=>{
      const channel=(window.qaInputChannels||[]).find(c=>c.readyState==='open');
      if (!channel) throw new Error('Gamepad input data channel unavailable');
      channel.send('js,c,0,UUEgR2FtZXBhZA==,4,17');
      await new Promise(resolve=>setTimeout(resolve,900));
      channel.send('js,b,0,0,1');
      await new Promise(resolve=>setTimeout(resolve,100));
      channel.send('js,b,0,0,0');
    });
    for (let attempt=0;attempt<18;attempt++) {
      await sleep(250);
      const result=guestAgent(session,'guest-exec-status',{pid});
      if (result.exited) {
        const gamepad=result.exitcode===0 && Buffer.from(result['out-data']||'','base64').toString()
          .includes('virtual-gamepad-button-observed');
        return {fullscreen,pointerLock,syntheticGamepadToEvdev:gamepad};
      }
    }
    return {fullscreen,pointerLock,syntheticGamepadToEvdev:false};
  } finally {
    await player.evaluate(()=>(window.qaInputChannels||[]).find(c=>c.readyState==='open')?.send('js,d,0'));
  }
}

(async () => {
  const executablePath = process.env.PCG_QA_CHROME;
  const browser = process.env.PCG_QA_CDP ? await chromium.connectOverCDP(process.env.PCG_QA_CDP) : await chromium.launch({
    ...(executablePath ? {executablePath} : {channel:'chromium'}),
    args: ['--autoplay-policy=no-user-gesture-required'],
  });
  const context = await browser.newContext({viewport:{width:1440,height:900}});
  const request = context.request;
  const headers = {Origin: origin};
  let session;
  let sidecars = [];
  try {
    const capabilityPage = await context.newPage();
    try {
      await capabilityPage.goto(origin + '/health');
      const supportsH264 = await capabilityPage.evaluate(() =>
        RTCRtpReceiver.getCapabilities('video')?.codecs.some(codec => codec.mimeType.toLowerCase() === 'video/h264'));
      if (!supportsH264) throw new Error('QA browser lacks H.264 WebRTC receive capability');
    } finally {
      await capabilityPage.close();
    }
    const login = await request.post(origin + '/api/login', {headers, data:{email:qa.email,password:qa.password}});
    assert.equal(login.status(), 200);
    const started = await request.post(origin + '/api/sessions', {headers, data:{
      qa:true, qa_transport:'webrtc', rig, gpu:qa.gpu, game_app_id:271590,
      duration_seconds:1800, request_id:randomUUID(),
      ...(receiverPlayout ? {qa_playout:'receiver'} : {}),
      ...(qa.hardware ? {qa_hardware:qa.hardware} : {}),
      ...(qa.network ? {qa_network:qa.network} : {}),
      ...(qa.trace ? {qa_trace:true} : {}),
    }});
    if (!started.ok()) throw new Error('QA allocation: ' + (await started.json()).error);
    session = (await started.json()).id;
    assert(/^[a-f0-9-]{36}$/.test(session));
    sidecars = telemetry(session);
    const status = async () => (await (await request.get(origin + '/api/sessions/' + session)).json()).state;
    for (let i=0; i<160; i++) {
      const state=await status();
      if (state==='READY') break;
      if (['FAILED','STOPPING','CLEANING','COMPLETED'].includes(state) || i===159) throw new Error('VM: '+state);
      await sleep(2000);
    }
    const shape = JSON.parse(execFileSync(...asSpawn(rigPython([session,'--inspect'])),
      {input:fs.readFileSync(path.join(__dirname,'qa-pin-rig4-vcpu.py')),encoding:'utf8',timeout:15000}));
    assert.deepEqual([shape.vcpus,shape.ramMiB],qa.expectedShape || [8,16384]);
    if (qa.rustEngine) {
      const executable=await checkNativeEngine(session);
      fs.writeFileSync(path.join(output,'guest-engine.txt'),executable+'\n',{mode:0o600,flag:'wx'});
      const anonymous=await browser.newContext();
      try {
        const denied=await anonymous.request.get(origin+'/s/'+session+'/',{maxRedirects:0});
        assert([401,403,404].includes(denied.status()),'An ungranted player request was accepted');
      } finally {
        await anonymous.close();
      }
    }
    console.log(rig + ' QA VM ready', JSON.stringify(shape), qa.network || 'natural path');
    fs.writeFileSync(path.join(output,'vm-shape.txt'),JSON.stringify(shape),{mode:0o600,flag:'wx'});
    if (pinVcpu) {
      const evidence = execFileSync('ssh', [...rigSsh, 'sudo -n python3 - ' + session],
        {input:fs.readFileSync(path.join(__dirname,'qa-pin-rig4-vcpu.py')),encoding:'utf8',timeout:15000});
      fs.writeFileSync(path.join(output,'vcpu-pinning.txt'),evidence,{mode:0o600,flag:'wx'});
      console.log('Pinned QA vCPU threads:',evidence.trim());
    }
    await workload(session);
    const page=await context.newPage();
    await page.addInitScript(()=>{
      window.qaLongTasks=[];
      if (PerformanceObserver.supportedEntryTypes.includes('longtask')) {
        new PerformanceObserver(list=>{
          for (const entry of list.getEntries()) {
            if (window.qaLongTasks.length >= 2000) break;
            window.qaLongTasks.push({at:performance.timeOrigin+entry.startTime,ms:entry.duration});
          }
        }).observe({type:'longtask',buffered:true});
      }
      if (self === parent || !window.RTCPeerConnection) return;
      window.qaPeers=[];
      window.qaInputChannels=[];
      window.RTCPeerConnection = new Proxy(window.RTCPeerConnection,{
        construct(target,args,newTarget) {
          const peer=Reflect.construct(target,args,newTarget);
          window.qaPeers.push(peer);
          peer.addEventListener('datachannel', event=>{
            if (event.channel.label==='input') window.qaInputChannels.push(event.channel);
          });
          return peer;
        }
      });
    });
    page.on('pageerror', error => console.log('Player JavaScript error:',error.name,error.message.slice(0,160)));
    page.on('websocket', socket=>{
      if(socket.url().includes('/api/webrtc/signaling')) console.log('Signaling WebSocket opened');
    });
    if (qa.sunshineLoopback || qa.ffmpegReference || qa.gstreamerReference) {
      const holder=await pauseBrowserMedia(page,session);
      fs.writeFileSync(path.join(output,'paused-qa-lease.txt'),JSON.stringify(holder),{mode:0o600,flag:'wx'});
      console.log('QA lease held via WebRTC signaling with video and audio paused');
      const probeName=qa.gstreamerReference?'gstreamer-nvenc':qa.ffmpegReference?'ffmpeg-nvenc':'sunshine-loopback';
      const source=fs.readFileSync(path.join(__dirname,'qa-'+probeName+'.py'),'utf8');
      const {pid}=guestAgent(session,'guest-exec',{path:'/usr/sbin/runuser',
        arg:['-u','gaming','--','/usr/bin/setpriv','--no-new-privs','--',
          '/usr/bin/python3','-c',source,String(measureSeconds)],'capture-output':true});
      for (let attempt=0;attempt<215;attempt++) {
        await sleep(4500);
        const probe=guestAgent(session,'guest-exec-status',{pid});
        if (!probe.exited) continue;
        fs.writeFileSync(path.join(output,probeName+'.txt'),
          Buffer.from(probe['out-data']||'','base64'),{mode:0o600,flag:'wx'});
        if(probe.exitcode!==0) throw new Error(probeName+': ' +
          Buffer.from(probe['err-data']||'','base64').toString().slice(-1200));
        console.log(probeName+' guest probe ended');
        return;
      }
      throw new Error(probeName+' guest probe timed out');
    }
    for (const [label, buffer, bitrate] of [
      ['auto-22','','22000'], ['50ms-15','50','15000'], ['50ms-10','50','10000'],
      ['50ms-12','50','12000'], ['50ms-18','50','18000'], ['50ms-22','50','22000'],
      ['auto-15','','15000'], ['20ms-15','20','15000'],
    ]) {
      if (requestedProfile === 'both' ? !['auto-22','50ms-15'].includes(label) : requestedProfile!==label) continue;
      await openPeer(page,session);
      try {
        await page.waitForFunction(() => document.querySelector('#quality-metrics')?.textContent.includes('Direct · UDP'),null,{timeout:45000});
      } catch (error) {
        const player=page.frames().find(frame=>frame.url().includes('/s/'));
        if(player) {
          const diagnostic=await player.evaluate(async()=>{
            const peers=await Promise.all((window.qaPeers||[]).map(async peer=>{
              const stats=await peer.getStats();
              const rows=[...stats.values()];
              const pairs=rows.filter(r=>r.type==='transport').map(r=>{
                const pair=stats.get(r.selectedCandidatePairId);
                const remote=stats.get(pair?.remoteCandidateId);
                return {state:pair?.state,protocol:remote?.protocol,type:remote?.candidateType,
                        port:remote?.port,received:pair?.bytesReceived,rxResponses:pair?.responsesReceived};
              });
              return {state:peer.connectionState,ice:peer.iceConnectionState,pairs,
                inbound:rows.filter(r=>r.type==='inbound-rtp').map(r=>({
                  kind:r.kind,packets:r.packetsReceived,decoded:r.framesDecoded,
                }))};
            }));
            return {peers,video:[...document.querySelectorAll('video')].map(v=>[v.videoWidth,v.videoHeight,v.currentTime])};
          });
          fs.writeFileSync(path.join(output,'connection-failure.txt'),JSON.stringify(diagnostic),{mode:0o600});
          console.log('Direct probe diagnostics:',JSON.stringify(diagnostic));
        }
        throw error;
      }
      if (rig !== 'rig4') {
        assert.equal(await page.locator('#qa-bitrate-target').inputValue(), '15000',
          'The alternate Rig QA monitor must open at its 15 Mbps reference');
      }
      await page.locator('#qa-jitter-target').selectOption(buffer);
      await page.locator('#qa-bitrate-target').selectOption(bitrate);
      await page.waitForFunction(({buffer,bitrate})=>{
        const s=document.querySelector('#qa-tuning-status')?.textContent;
        return s?.includes('Buffer acceptat: '+(buffer?buffer+' ms':'automat')) &&
          s.includes(Number(bitrate)/1000+' Mbps');
      },{buffer,bitrate},{timeout:15000});
      const selected=await selectedIce(page,session);
      assert(isDirectUdp(selected),'Initial ICE pair is not direct UDP');
      console.log(label,'accepted; recording',measureSeconds,'seconds');
      if (qa.trace) {
        const seconds=String(measureSeconds+5);
        const timing=[selected?.videoTimingExtensionId,selected?.absSendTimeExtensionId]
          .map(extension=>Number.isInteger(extension)?extension:0).join(' ');
        const browserPython = args => nodeCommand(browserRig,['sudo','-n','python3','-',...args]);
        const headerMode = process.env.PCG_QA_PACKET_HEADERS === '1';
        const captures=[
          [rigPython([session,seconds,'rig','ice','0','0',rig]),'-ice-edge.jsonl'],
          [browserPython([session,seconds,'browser','ice','0','0',rig]),'-ice-browser.jsonl'],
          [rigPython([session,seconds,'rig','rtp',...timing.split(' '),rig]),'-rtp-edge.jsonl'],
          [browserPython([session,seconds,'browser','rtp','0','0',rig]),'-rtp-browser.jsonl'],
        ];
        if (headerMode) {
          captures.push(
            [rigPython([session,seconds,'rig','rtp','0','0',rig,'packet-headers']),'-packets-edge.jsonl'],
            [browserPython([session,seconds,'browser','rtp','0','0',rig,'packet-headers']),'-packets-browser.jsonl'],
            [rigPython([session,seconds,'source','rtp','0','0',rig,'packet-headers']),'-packets-source.jsonl'],
          );
        }
        if (rig === 'rig2' && qa.network === 'add17' && process.env.PCG_QA_CLIENT_TAIL === '1') {
          captures.push([rigPython([session,seconds,'source','rtp','0','0',rig]),'-rtp-source.jsonl']);
        }
        for (const [invocation,suffix] of captures) {
          const [command,args] = asSpawn(invocation);
          const source=fs.openSync(path.join(__dirname,'qa-ice-edge.py'),'r');
          const edge=fs.openSync(path.join(output,label+suffix),'wx',0o600);
          try {
            const child=spawn(command,args,{stdio:[source,edge,'inherit']});
            child.on('error',error=>console.error('QA ICE probe:',error.message));
            sidecars.push(child);
          } finally {
            fs.closeSync(source);
            fs.closeSync(edge);
          }
        }
      }
      const capacityStep=process.env.PCG_QA_CAPACITY_STEP==='1';
      const clientTail=process.env.PCG_QA_CLIENT_TAIL==='1';
      if (qa.network === 'variable' || (rig==='rig2' && qa.network==='add17' && (capacityStep || clientTail))) {
        const spikeSource=fs.openSync(path.join(__dirname,'qa-netem-spikes.py'),'r');
        const spikeLog=fs.openSync(path.join(output,label+'-network-spikes.jsonl'),'wx',0o600);
        try {
          const ordered=qa.orderedJitter ? ['rate-1gbit'] : [];
          const spikeProfile=rig==='rig2' ? ['mac-spikes'] : [];
          if (rig==='rig2' && qa.orderedJitter && capacityStep)
            spikeProfile.push('capacity-step');
          if (rig==='rig2' && qa.orderedJitter && clientTail)
            spikeProfile.push('client-tail');
          const spikes=spawn(...asSpawn(rigPython([session,String(measureSeconds),...ordered,...spikeProfile])),
            {stdio:[spikeSource,spikeLog,'inherit']});
          spikes.on('error',error=>console.error('QA spike probe:',error.message));
          sidecars.push(spikes);
        } finally {
          fs.closeSync(spikeSource);
          fs.closeSync(spikeLog);
        }
      }
      if (qa.orderedJitter) {
        const pathToEvents=path.join(output,label+'-network-spikes.jsonl');
        const ordering=capacityStep || clientTail ? 'pfifo' : 'rate-1gbit';
        let installed=false;
        for(let attempt=0;attempt<40;attempt++){
          installed=fs.readFileSync(pathToEvents,'utf8').includes('"packetOrdering": "'+ordering+'"');
          if(installed) break;
          await sleep(150);
        }
        assert(installed,'Ordered netem profile could not be confirmed');
      }
      if (process.env.PCG_QA_PACING_MODES) {
        const modes=process.env.PCG_QA_PACING_MODES.split(',');
        assert(rig === 'rig2' && requestedProfile === 'auto-15' && modes.length <= 3);
        const frame=page.frames().find(frame=>frame.url().includes('/s/'+session));
        assert(frame, 'The QA stream iframe must be available');
        await page.evaluate(()=>{
          const iframe=document.querySelector('#player');
          window.addEventListener('message', event=>{
            if (event.source!==iframe.contentWindow || event.origin!==location.origin ||
                ![10000,12000,15000,18000].includes(event.data?.bitrate)) return;
            if (event.data.type==='qaStreamTuningStatus') {
              iframe.contentWindow.postMessage({type:'qaPacingRateSent', bitrate:event.data.bitrate},location.origin);
              return;
            }
            if (event.data.type!=='qaPacingRate') return;
            iframe.contentWindow.postMessage({type:'qaStreamTuning', target:null, bitrate:event.data.bitrate},location.origin);
          });
        });
        const seconds=modes.length===1 ? measureSeconds : 120;
        if (process.env.PCG_QA_CLIENT_CLOCKS === '1') {
          const anchorSource = 'import time,json; a=time.time_ns(); b=time.monotonic_ns(); c=time.time_ns(); print(json.dumps(dict(epochNs=(a+c)//2,monotonicNs=b,spanNs=c-a)))';
          const [command, args] = asSpawn(nodeCommand(browserRig, ['python3', '-c', anchorSource]));
          const anchor = execFileSync(command,args,{timeout:10000});
          fs.writeFileSync(path.join(output,'client-clock-anchor.txt'),anchor,{mode:0o600,flag:'wx'});
          for (const cpu of [0,12]) {
            const [binary, clockArgs] = asSpawn(nodeCommand(browserRig,
              ['python3','-',String(cpu),String(measureSeconds + 15),'--late-only']));
            const script = fs.openSync(path.join(__dirname,'qa-deadline-clock.py'),'r');
            const sink = fs.openSync(path.join(output,'client-clock-'+cpu+'.csv'),'wx',0o600);
            try {
              sidecars.push(spawn(binary,clockArgs,{stdio:[script,sink,'inherit']}));
            } finally {
              fs.closeSync(script);
              fs.closeSync(sink);
            }
          }
        }
        const impairment=process.env.PCG_QA_CLIENT_TAIL==='1' ? 'client-tail' :
          process.env.PCG_QA_CAPACITY_STEP==='1' ? 'capacity-step' : null;
        await comparePlayer(page,frame,output,modes,seconds,{scene,rig,network:qa.network??'natural',ice:selected,
          impairment,packetOrdering:qa.orderedJitter && impairment ? 'pfifo' : null,engine:'rust-1af613f'});
        assert(isDirectUdp(await selectedIce(page,session)), 'QA comparison ended without direct UDP');
        if (scene === 'motion' && modes.length === 1 && modes[0] === 'closed') {
          const input = await inputToVideo(page, session);
          fs.writeFileSync(path.join(output,'pacing-closed-input.txt'), JSON.stringify(input),
            {mode:0o600,flag:'wx'});
        }
        if (process.env.PCG_QA_VULKAN_SMOKE === '1') {
          const source=fs.readFileSync(path.join(__dirname,'qa-vulkan-frametime-smoke.py'),'utf8');
          const {pid}=guestAgent(session,'guest-exec',{path:'/usr/bin/python3',arg:['-c',source],'capture-output':true});
          for (let attempt=0;attempt<75;attempt++) {
            await sleep(2000);
            const probe=guestAgent(session,'guest-exec-status',{pid});
            if (!probe.exited) continue;
            if (probe.exitcode===0 && !probe['out-truncated']) {
              fs.writeFileSync(path.join(output,'vulkan-frame-log.csv'), Buffer.from(probe['out-data'],'base64'),
                {mode:0o600,flag:'wx'});
              console.log('Native Vulkan probe produced a frame log');
            } else {
              console.log('Native Vulkan probe failed:',Buffer.from(probe['err-data']??'','base64').toString().slice(-1000));
            }
            break;
          }
        }
        continue;
      }
      const startedAt=Date.now()+10000;
      if (qa.engineResources) {
        const probe=fs.readFileSync(path.join(__dirname,'qa-guest-resources.py'),'utf8');
        guestAgent(session,'guest-exec',{path:'/usr/bin/python3',arg:['-c',probe,String(measureSeconds)]});
      }
      await sleep((measureSeconds + 10) * 1000);
      const [download]=await Promise.all([page.waitForEvent('download'),page.locator('#quality-export').click()]);
      const file = await download.path();
      let diagnostic;
      if (process.env.PCG_QA_CDP) {
        assert(/^\/tmp\/playwright-artifacts-[A-Za-z0-9]+\/[a-f0-9-]{36}$/.test(file),
          'Unexpected external Chrome artifact path');
        const [binary, args] = asSpawn(nodeCommand(browserRig, ['cat', '--', file]));
        diagnostic = execFileSync(binary, args, {encoding:'utf8', timeout:20000, maxBuffer:32*1024*1024});
      } else {
        diagnostic = fs.readFileSync(file,'utf8');
      }
      const report=JSON.parse(diagnostic);
      report.samples=report.samples.filter(s=>Date.parse(s.at)>=startedAt);
      const selectedAtEnd=await selectedIce(page,session).catch(()=>null);
      const browserLongTasks = {};
      for (const frame of page.frames()) {
        const name = frame===page.mainFrame()?'page':frame.url().includes('/s/')?'player':null;
        if (name) browserLongTasks[name]=await frame.evaluate(start=>
          (window.qaLongTasks||[]).filter(sample=>sample.at>=start),startedAt);
      }
      const gaps = report.samples.slice(1).map((sample,index)=>
        Date.parse(sample.at)-Date.parse(report.samples[index].at)).filter(value=>value>3000);
      report.qa = {scene, rig, hardware:shape, network:qa.network ?? 'natural', screen:measureSeconds<600,
        ice:selected, iceAtEnd:selectedAtEnd, samplingGapsMs:gaps,
        browserLongTasks, engine:qa.rustEngine?'rust-1af613f':'python-2.2.1',
        nvencVariant:qa.nvencVariant,
        packetOrdering:qa.orderedJitter?'rate-1gbit':null};
      try {
        const windowMs=Date.parse(report.samples.at(-1)?.at)-Date.parse(report.samples[0]?.at);
        assert(windowMs>=(measureSeconds===120 ? 115000 : 600000),'Export shorter than the required window');
        assert(report.samples.every(s=>s.transport==='Direct · UDP' && s.bufferTargetMs===(buffer?Number(buffer):null)),
          'Export contains non-direct UDP or wrong receiver setting');
        assert(report.samples.some(s=>s.streamFps>0),'No decoded video in the export');
        assert(report.samples.every(s=>s.resolution==="1920×1080" && /h264/i.test(s.codec)),
          'Wrong resolution or negotiated codec in the export');
      } catch(error) {
        fs.writeFileSync(path.join(output,label+'-unqualified.txt'),JSON.stringify({...report,error:error.message}),
          {mode:0o600,flag:'wx'});
        throw error;
      }
      fs.writeFileSync(path.join(output,label+'.json'),JSON.stringify(report),{mode:0o600,flag:'wx'});
      console.log(label,report.samples.length,'samples; stream authenticated and measured');
      if (qa.engineResources) {
        const {pid}=guestAgent(session,'guest-exec',{path:'/usr/bin/gzip',
          arg:['-c','/tmp/pcg-qa-resources.jsonl'],'capture-output':true});
        for (let attempt=0;attempt<12;attempt++) {
          await sleep(200);
          const state=guestAgent(session,'guest-exec-status',{pid});
          if (!state.exited) continue;
          assert(state.exitcode===0 && !state['out-truncated'],'QA guest resource sample unavailable');
          fs.writeFileSync(path.join(output,label+'-resources.jsonl'),gunzipSync(Buffer.from(state['out-data'],'base64')),
            {mode:0o600,flag:'wx'});
          break;
        }
      }
      if (qa.nvencTiming) {
        const source=`from pathlib import Path
import re,subprocess
lines=subprocess.check_output(["/usr/bin/ss","-H","-ltnp","sport","=",":8080"],text=True)
pid=re.search(r"pid=(\\d+)",lines).group(1)
assert "/opt/pcg-qa-nvenc/libnvidia-encode.so.1" in Path(f"/proc/{pid}/maps").read_text()
print("NVENC timing adapter loaded",flush=True)
subprocess.run(["journalctl","-u","pcg-browser-desktop","-o","cat","--no-pager",
                "--grep","^PCG_QA_NVENC_TIMING "],check=False)`;
        const {pid}=guestAgent(session,'guest-exec',{path:'/usr/bin/python3',
          arg:['-c',source],'capture-output':true});
        for (let attempt=0;attempt<12;attempt++) {
          await sleep(200);
          const state=guestAgent(session,'guest-exec-status',{pid});
          if (!state.exited) continue;
          assert(state.exitcode===0 && !state['out-truncated'],'QA NVENC timing adapter unavailable');
          const timing=Buffer.from(state['out-data'],'base64');
          if (qa.nvencVariant==='preset-p1') assert(timing.includes('H264 P1 initialized'),'QA P1 override not observed');
          fs.writeFileSync(path.join(output,label+'-nvenc-timing.txt'),timing,
            {mode:0o600,flag:'wx'});
          break;
        }
      }
      if (qa.trace && !qa.rustEngine) {
        const sample = fs.readFileSync(path.join(__dirname,'qa-sender-trace-summary.py'),'utf8');
        const {pid} = guestAgent(session,'guest-exec',{path:'/usr/sbin/runuser',
          arg:['-u','gaming','--','/usr/bin/python3','-c',sample],'capture-output':true});
        for (let attempt=0;attempt<12;attempt++) {
          await sleep(250);
          const capture=guestAgent(session,'guest-exec-status',{pid});
          if (capture.exited) {
            if (capture.exitcode!==0 || capture['out-truncated']) {
              throw new Error('Guest frame trace unavailable: ' +
                Buffer.from(capture['err-data']||'','base64').toString().slice(-700));
            }
            const sender = JSON.parse(Buffer.from(capture['out-data']||'','base64').toString());
            const browserFrames = new Set(report.samples.flatMap(sample => sample.rtpFrameIds || []));
            sender.browserRtpMatches = sender.rtpTimestampsTail.filter(id => browserFrames.has(id)).length;
            for (const gap of [...(sender.worstCapturedFrameGaps||[]), ...(sender.worstOnWireFrameGaps||[])]) {
              gap.bothFramesPresented = browserFrames.has(gap.before) && browserFrames.has(gap.after);
            }
            fs.writeFileSync(path.join(output,label+'-sender-summary.txt'),JSON.stringify(sender,null,2),
              {mode:0o600,flag:'wx'});
            break;
          }
        }
      }
      if (qa.trace && !qa.rustEngine) {
        await exportGuestTrace(session,path.join(output,label+'-sender.tsv.gz')).catch(error=>{
          console.log('Full QA trace export unavailable:',error.message);
        });
      }
      if (scene==='av') {
        const offsets=await audioVideoOffset(page,session);
        fs.writeFileSync(path.join(output,label+'-av.txt'),JSON.stringify(offsets),{mode:0o600,flag:'wx'});
        console.log('QA A/V pulses matched:',offsets.audioMinusVideoMs.length);
      }
      if (scene==='kart') {
        await sleep(45000);
        if (process.env.PCG_QA_NATIVE_GL_TRACE) {
          const summarize = `import json, math
from pathlib import Path
f = Path("/tmp/pcg-qa-sdl-frames.csv")
values = sorted(int(line.split(",")[1])/1e6 for line in f.read_text().splitlines()) if f.is_file() else []
print(json.dumps({"method":"native SDL/OpenGL swap return intervals", "frames":len(values),
    "frametimeMs":{str(p):round(values[math.ceil(len(values)*p/100)-1],3)
                   for p in (50,95,99,99.9,100)} if values else None}))
`;
          const native = guestAgent(session,'guest-exec',{path:'/usr/bin/python3',
            arg:['-c',summarize],'capture-output':true});
          for (let i=0;i<20;i++) {
            await sleep(200);
            const result=guestAgent(session,'guest-exec-status',{pid:native.pid});
            if (!result.exited) continue;
            if (result.exitcode===0) {
              const summary=Buffer.from(result['out-data']||'','base64').toString();
              fs.writeFileSync(path.join(output,'guest-native-frametime.json'),summary,{mode:0o600,flag:'wx'});
              console.log('Native game timing:',summary.trim());
            }
            break;
          }
        }

        const {pid}=guestAgent(session,'guest-exec',{path:'/usr/bin/tail',
          arg:['-c','9000','/tmp/pcg-qa-kart.log'],'capture-output':true});
        for(let attempt=0;attempt<10;attempt++){
          await sleep(200);
          const capture=guestAgent(session,'guest-exec-status',{pid});
          if(capture.exited){
            if(capture.exitcode===0)
              fs.writeFileSync(path.join(output,'guest-kart.txt'),Buffer.from(capture['out-data']||'','base64'),
                {mode:0o600,flag:'wx'});
            break;
          }
        }
      }
      if (scene==='3d') {
        const {pid}=guestAgent(session,'guest-exec',{path:'/usr/bin/grep',
          arg:['-E','GL_RENDERER|GL_VERSION|Running synchronized|frames in .* FPS','/tmp/pcg-qa-3d.log'],
          'capture-output':true});
        for(let attempt=0;attempt<10;attempt++){
          await sleep(200);
          const capture=guestAgent(session,'guest-exec-status',{pid});
          if(capture.exited){
            if(capture.exitcode===0)
              fs.writeFileSync(path.join(output,'guest-3d.txt'),Buffer.from(capture['out-data']||'','base64'),
                {mode:0o600,flag:'wx'});
            break;
          }
        }
      }
      if(scene==='motion') {
        const input = await inputToVideo(page, session).catch(error=>({error:error.message,measurementsMs:[]}));
        fs.writeFileSync(path.join(output,label+'-input.txt'),JSON.stringify(input),{mode:0o600,flag:'wx'});
        console.log('QA input-to-frame captures',input.measurementsMs.filter(Number.isFinite).length,
          'of',input.measurementsMs.length);
        if (qa.rustEngine) {
          const controls=await checkPresentationControls(page,session).catch(error=>({error:error.message}));
          fs.writeFileSync(path.join(output,label+'-controls.txt'),JSON.stringify(controls),{mode:0o600,flag:'wx'});
        }
        const {pid}=guestAgent(session,'guest-exec',{path:'/usr/sbin/runuser',
          arg:['-u','gaming','--','/usr/bin/cat','/tmp/pcg-qa-motion-cadence.jsonl'],'capture-output':true});
        for(let attempt=0;attempt<10;attempt++){
          await sleep(200);
          const capture=guestAgent(session,'guest-exec-status',{pid});
          if(capture.exited){
            if(capture.exitcode===0 && !capture['out-truncated']) {
              fs.writeFileSync(path.join(output,'guest-motion-cadence.jsonl'),
                Buffer.from(capture['out-data']||'','base64'),{mode:0o600});
            }
            break;
          }
        }
      }
      if (qa.rustEngine && (scene === 'motion' || scene === 'kart')) {
        await waitForRustReconnect(page, session);
        assert.equal(await status(), 'READY', 'QA VM did not survive browser reconnect');
        console.log('Rust browser reconnected on the same READY VM');
      }
    }
  } finally {
    for (const child of sidecars) child.kill();
    if(session) {
      const stopped=await request.post(origin+'/api/sessions/'+session+'/stop',{headers,data:{}});
      if(!stopped.ok()) throw new Error('Stop failed: '+stopped.status());
      for(let i=0;i<50;i++){
        const status=await (await request.get(origin+'/api/sessions/'+session)).json();
        if(['COMPLETED','FAILED'].includes(status.state)){console.log('QA cleanup',status.state);break;}
        if(i===49) throw new Error('Cleanup not confirmed');
        await sleep(2000);
      }
    }
    await context.close();
    await browser.close();
  }
})().catch(error=>{console.error(error.stack||error.message);process.exitCode=1;});
