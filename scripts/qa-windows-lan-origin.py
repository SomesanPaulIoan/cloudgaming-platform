"""Temporary authenticated QA origin for the single approved Rig 1 receiver."""
import atexit
import json
import os
import secrets
import signal
import socket
import subprocess
import sys
from pathlib import Path
from threading import Lock
from uuid import uuid4
import psycopg

os.umask(0o077)
if os.getuid() == 0 or socket.gethostname().split(".")[0] != "paul-ioan-somesan-rig-ai-2":
    raise SystemExit("Run under the existing Rig 2 QA operator")
root = Path(__file__).resolve().parents[1]
if len(sys.argv) not in (2, 3) or (len(sys.argv) == 3 and sys.argv[2] not in ("video", "audio")):
    raise SystemExit("Usage: qa-windows-lan-origin.py PRIVATE_DIRECTORY [video|audio]")
game_only = sys.argv[2:]
expected_profile = 'separate' if game_only == ['audio'] else 'golden-performance'
work = Path(sys.argv[1]).resolve(strict=True)
if work.stat().st_uid != os.getuid() or work.stat().st_mode & 0o077:
    raise SystemExit("Expected an owned private receipt directory")
if subprocess.run(["systemctl", "is-active", "--quiet", "pcg-private-gta-pilot"]).returncode == 0:
    raise SystemExit("The normal pilot supervisor must be quiesced for isolated QA")
sys.path.insert(0,str(root))
bind='192.168.1.136'
peer='192.168.1.140'
mac='d4:5d:64:bc:53:2e'
port=18456
origin=f'https://{bind}:{port}'
admin_dsn=f'dbname=postgres host={root / "runtime"} port=55442'
dbname=f'pilot_browser_{uuid4().hex}'
dsn=f'dbname={dbname} host={root / "runtime"} port=55442'
dbadmin=psycopg.connect(admin_dsn,autocommit=True)
if dbadmin.execute("SELECT 1 FROM v2_windows_pilot_signal WHERE released_at IS NULL").fetchone():
    raise SystemExit("A normal pilot lease still owns the Windows seat")
dbadmin.execute(f'CREATE DATABASE {dbname}')
child=None
bridge_lock = Lock()

@atexit.register
def cleanup():
    global child
    if child and child.poll() is None:
        child.terminate()
        try:child.wait(timeout=90)
        except subprocess.TimeoutExpired: print('QA child cleanup timed out',file=sys.stderr)
    dbadmin.execute(f'DROP DATABASE {dbname}')
    (work / 'client.json').unlink(missing_ok=True)

os.environ.update(DATABASE_URL=dsn,APP_ORIGIN=origin,PCG_V2_QA='1',PCG_V2_WINDOWS_PILOT_OWNER='audit-test',
    PCG_V2_WINDOWS_PILOT_ENABLED='1',PCG_V2_WINDOWS_PILOT_INPUT='1',PCG_V2_WINDOWS_PILOT_DATA_CHANNEL='1',
    PCG_V2_WINDOWS_PILOT_MEDIA_PROFILES='1',PCG_V2_WINDOWS_PILOT_RELAY='0')
from app import app, digest, login_cookie
import gaming_v2, windows_pilot_signaling
from flask import request
from werkzeug.serving import run_simple
from werkzeug.wrappers import Response

token=secrets.token_urlsafe(32)
with psycopg.connect(dsn) as db:
    db.execute((root/'schema.sql').read_text())
    db.execute((root/'migrations/windows-pilot-signaling.sql').read_text())
    for migration in ("cloudgaming-v2.sql", "cloudgaming-v2-steam-profile.sql", "cloudgaming-v2-cs2.sql", "cloudgaming-v2-windows-seats.sql"):
        db.execute((root/'migrations'/migration).read_text())
    account=db.execute("INSERT INTO accounts(username,password,admin) VALUES ('audit-test','!',true) RETURNING id").fetchone()[0]
    db.execute("INSERT INTO login_tokens VALUES (%s,%s,now()+interval '20 minutes')",(digest(token),account))
(work/'client.json').write_text(json.dumps(dict(origin=origin,token=token,cookie=login_cookie())))

# Isolated LAN fixture. The real private ingress only accepts its configured public peers.
gaming_v2.pilot_settings=lambda: dict(peer=peer,stun=f'stun:{bind}:9',direct_peer='',direct_stun='')
endpoint=windows_pilot_signaling.media_endpoint
windows_pilot_signaling.media_endpoint=lambda sdp,host,**_: endpoint(sdp,host,lan=True)

@app.after_request
def run_bridge(response):
    with bridge_lock:
        return launch_bridge(response)


def launch_bridge(response):
    global child
    if request.path!='/qa/windows-signal' or request.method!='POST' or response.status_code!=200:
        return response
    if child is not None and child.poll() is not None:
        child = None
    if (request.json.get('action') != 'start' or request.json.get('media_profile') != expected_profile
            or child is not None):
        return response
    data=response.get_json()
    pid=subprocess.check_output(['systemctl','show','pcg-v2-windows-seat01','-p','MainPID','--value'],text=True).strip()
    names=subprocess.check_output(['sudo','-n','python3','-c',
        'import runpy; print(runpy.run_path("scripts/start-windows-pilot-supervisor.py")["find_namespace"]()[0])'],
        text=True,cwd=root).strip()
    assert pid and names.startswith('pcg-staging-')
    env={
        'PCG_WINDOWS_PILOT_DATABASE_URL':dsn,'PCG_V2_WINDOWS_PILOT_PEER_IPV4':peer,
        'PCG_V2_WINDOWS_PILOT_INPUT':'1','PCG_V2_WINDOWS_PILOT_DXGI':'1',
        'PCG_V2_WINDOWS_PILOT_DATA_CHANNEL':'1','PCG_V2_WINDOWS_PILOT_DIRECT_SENDER':'1',
        'PCG_V2_WINDOWS_PILOT_VIDEO_KBPS':'5000','PCG_V2_WINDOWS_PILOT_FEC_PERCENT':'10',
        'PCG_V2_WINDOWS_PILOT_KEEP_WARM':'1',
    }
    child=subprocess.Popen(['sudo','-n','ip','netns','exec',names,'setpriv','--reuid',str(os.getuid()),
        '--regid',str(os.getgid()),'--clear-groups','env',*(f'{k}={v}' for k,v in env.items()),
        sys.executable,str(root/'scripts/windows-pilot-bridge.py'),names.removeprefix('pcg-staging-'),
        str(account),data['session_id'],str(data['generation']),'--lan','--lan-mac',mac,
        *(('--lan-game-only', game_only[0]) if game_only else ())],cwd=root)
    return response

def scope(environ,start_response):
    if environ['REMOTE_ADDR'] not in (peer,bind) or environ['PATH_INFO'] not in (
        '/qa/windows-pilot','/qa/windows-signal','/qa/catalog','/static/v2-windows-pilot.js','/static/v2-catalog.css'):
        return Response(status=404)(environ,start_response)
    return app(environ,start_response)

signal.signal(signal.SIGTERM,lambda *_: sys.exit(0))
run_simple(bind,port,scope,threaded=True,ssl_context=(work/'cert.pem',work/'key.pem'))
