from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4
import os

import steam_link
from windows_game_lifecycle import Job, advance, timeout_action


ORIGIN = "https://qa.example.test"
STATE = "z" * 43
STEAM_ID = "76561198000000001"


def assertion(state=STATE):
    identity = f"https://steamcommunity.com/openid/id/{STEAM_ID}"
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "openid.ns": steam_link.NAMESPACE, "openid.mode": "id_res",
        "openid.op_endpoint": steam_link.PROVIDER, "openid.claimed_id": identity,
        "openid.identity": identity, "openid.return_to": steam_link.return_to(ORIGIN,state),
        "openid.response_nonce": timestamp + "abcdefghijkl", "openid.assoc_handle": "handle",
        "openid.signed": ",".join(sorted(steam_link.SIGNED)), "openid.sig": "provider-proof",
    }


class PolicyTests(TestCase):
    @patch("steam_link.requests.post")
    def test_assertion_and_endpoint(self, post):
        post.return_value = SimpleNamespace(status_code=200,text="ns:placeholder\nis_valid:true\n")
        fields = assertion()
        self.assertEqual(steam_link.verify(fields,ORIGIN,STATE)[0],STEAM_ID)
        self.assertEqual(post.call_args.args[0],steam_link.PROVIDER)
        self.assertFalse(post.call_args.kwargs["allow_redirects"])
        self.assertEqual(post.call_args.kwargs["data"]["openid.mode"],"check_authentication")
        for key,value in [
                ("openid.signed","identity"),
                ("openid.op_endpoint","https://evil.test"),
                ("openid.return_to",steam_link.return_to(ORIGIN,"other")),
                ("openid.response_nonce","2020-01-01T00:00:00Zexpired")]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                steam_link.verify({**fields,key:value},ORIGIN,STATE)
        self.assertEqual(post.call_count,1)

    @patch("steam_link.requests.get")
    def test_library_empty_private_and_rate_limit(self, get):
        get.return_value = SimpleNamespace(status_code=200,json=lambda:{"response":{}})
        self.assertIsNone(steam_link.owned_games(STEAM_ID,"test-token"))
        get.return_value.json = lambda: {"response":{"game_count":0}}
        self.assertEqual(steam_link.owned_games(STEAM_ID,"test-token"),[])
        get.return_value.status_code = 429
        with self.assertRaisesRegex(RuntimeError, "temporar"):
            steam_link.owned_games(STEAM_ID,"test-token")

    @patch("steam_link.requests.get")
    def test_profile_only_returns_requested_account_and_steam_avatar(self, get):
        avatar = "https://avatars.steamstatic.com/" + "a" * 40 + "_medium.jpg"
        players = [{"steamid":"76561198000000002","personaname":"Different user"},
                   {"steamid":STEAM_ID,"personaname":"QA Steam","avatarmedium":avatar}]
        get.return_value = SimpleNamespace(status_code=200,json=lambda:{"response":{"players":players}})
        self.assertEqual(steam_link.public_profile(STEAM_ID,"test-token"),("QA Steam",avatar))
        players[1]["avatarmedium"] = "https://avatars.steamstatic.com.attacker.test/user.jpg"
        self.assertEqual(steam_link.public_profile(STEAM_ID,"test-token"),("QA Steam",None))

    def test_windows_timeout_media_and_lease(self):
        now = datetime.now(timezone.utc)
        stream = Job("CONNECTING_STREAM",now)
        with self.assertRaises(ValueError):
            advance(stream,"READY",now)
        ready = advance(stream,"READY",now,media_verified=True)
        self.assertIs(advance(ready,"READY",now),ready)
        self.assertEqual(timeout_action(stream,now+timedelta(minutes=2)),"stop_failed")
        stop = advance(stream,"STOPPING",now,failed=True)
        clean = advance(stop,"CLEANUP",now)
        self.assertEqual(timeout_action(clean,now+timedelta(minutes=2)),"reconcile_lease")
        with self.assertRaises(ValueError):
            advance(clean,"FAILED",now)
        with self.assertRaises(ValueError):
            advance(clean,"COMPLETED",now,lease_released=True)
        self.assertEqual(advance(clean,"FAILED",now,lease_released=True).state,"FAILED")


@skipUnless(os.environ.get("PCG_V2_TEST_DATABASE_URL"),"isolated PostgreSQL required")
class PostgresTests(TestCase):
    def setUp(self):
        from app import app, db, digest, login_cookie
        self.db = db
        self.env = patch.dict(os.environ,{
            "DATABASE_URL":os.environ["PCG_V2_TEST_DATABASE_URL"],"APP_ORIGIN":ORIGIN,
            "PCG_V2_QA":"1","PCG_STEAM_WEB_API_KEY":"unit-test",
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        self.clients = []
        self.ids = []
        with db() as conn:
            for i in range(2):
                token = uuid4().hex
                account = conn.execute("""INSERT INTO accounts(username,password,admin)
                    VALUES (%s,'disabled-test-password',true) RETURNING id""",(token,)).fetchone()["id"]
                conn.execute("INSERT INTO login_tokens VALUES (%s,%s,now()+interval '1 hour')",
                             (digest(token),account))
                client = app.test_client()
                client.set_cookie(login_cookie(),token,domain="qa.example.test",secure=True)
                self.ids.append(account)
                self.clients.append(client)
        self.addCleanup(self.cleanup_accounts)

    def cleanup_accounts(self):
        with self.db() as conn:
            conn.execute("DELETE FROM login_tokens WHERE account_id=ANY(%s)",(self.ids,))
            conn.execute("DELETE FROM accounts WHERE id=ANY(%s)",(self.ids,))

    def post(self, client, path, data=None, origin=ORIGIN):
        return client.post("/api/v2/"+path,json=data or {},base_url=ORIGIN,headers={"Origin":origin})

    def start(self, client):
        response = self.post(client,"steam/start")
        self.assertEqual(response.status_code,200)
        callback = parse_qs(urlsplit(response.json["url"]).query)["openid.return_to"][0]
        return parse_qs(urlsplit(callback).query)["state"][0]

    @patch("steam_link.verify")
    @patch("steam_link.public_profile", return_value=("QA Steam", None))
    @patch("steam_link.owned_games")
    def test_link_replay_cross_account_privacy_unlink(self, owned, profile, verify):
        a,b = self.clients
        verify.return_value = (STEAM_ID,uuid4().hex)
        state = self.start(a)
        fields = assertion(state)
        data = {"state":state,"fields":fields}
        self.assertEqual(self.post(a,"steam/verify",data,origin="https://evil.test").status_code,403)
        self.assertEqual(self.post(b,"steam/verify",data).status_code,403)
        verify.assert_not_called()
        self.assertEqual(self.post(a,"steam/verify",data).status_code,200)
        self.assertEqual(self.post(a,"steam/verify",data).status_code,403)
        state_b = self.start(b)
        verify.return_value = (STEAM_ID,uuid4().hex)
        self.assertEqual(self.post(b,"steam/verify",{"state":state_b,"fields":assertion(state_b)}).status_code,409)
        owned.return_value = None
        self.assertEqual(self.post(a,"steam/sync").json["status"],"unavailable")
        self.assertEqual(self.post(a,"steam/sync").status_code,429)
        self.assertNotIn(STEAM_ID,b.get("/qa/catalog",base_url=ORIGIN).get_data(as_text=True))
        self.assertIn("privată",a.get("/qa/catalog",base_url=ORIGIN).get_data(as_text=True))
        self.assertIn("QA Steam",a.get("/qa/catalog",base_url=ORIGIN).get_data(as_text=True))
        self.assertEqual(self.post(a,"favorite/3240220",{"selected":True}).status_code,200)
        self.assertIn('data-favorite="true"',a.get("/qa/catalog",base_url=ORIGIN).get_data(as_text=True))
        self.assertNotIn('data-favorite="true"',b.get("/qa/catalog",base_url=ORIGIN).get_data(as_text=True))
        self.assertEqual(self.post(a,"steam/unlink").status_code,200)
        self.assertNotIn(STEAM_ID,a.get("/qa/catalog",base_url=ORIGIN).get_data(as_text=True))

    def test_admin_catalog_edit_cannot_publish(self):
        app_id = 1500000000 + uuid4().int % 500000000
        data = dict(app_id=app_id, title="Titlu QA", description="Descriere QA",
                    genre="Test", launcher="steam", free_to_play=False, state="AVAILABLE")
        def remove_game():
            with self.db() as conn:
                conn.execute("DELETE FROM v2_games WHERE app_id=%s", (app_id,))
        self.addCleanup(remove_game)
        client = self.clients[0]
        self.assertEqual(client.post("/qa/catalog", base_url=ORIGIN,
                                     headers={"Origin": "https://evil.test"}, json=data).status_code, 403)
        saved = client.post("/qa/catalog", base_url=ORIGIN, headers={"Origin": ORIGIN}, json=data)
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.json["state"], "LICENSE_PENDING")
        edited = client.post("/qa/catalog", base_url=ORIGIN, headers={"Origin": ORIGIN},
                             json={**data, "title": "Alt titlu QA"})
        self.assertEqual(edited.json["state"], "LICENSE_PENDING")
        self.assertIn("Alt titlu QA", client.get("/qa/catalog", base_url=ORIGIN).get_data(as_text=True))

    def test_catalog_rights_and_qa_gate(self):
        from psycopg.errors import CheckViolation
        with self.assertRaises(CheckViolation), self.db() as conn:
            conn.execute("UPDATE v2_games SET state='AVAILABLE' WHERE app_id=3240220")
        with patch.dict(os.environ,{"PCG_V2_QA":"0"}):
            self.assertEqual(self.clients[0].get("/qa/catalog",base_url=ORIGIN).status_code,404)
        self.assertEqual(self.clients[0].get("/auth/steam/callback",base_url=ORIGIN).headers["Referrer-Policy"],"no-referrer")

    def test_steam_callback_requires_original_login_session(self):
        from app import app, digest, login_cookie
        token = uuid4().hex
        client = app.test_client()
        client.set_cookie(login_cookie(),token,domain="qa.example.test",secure=True)
        with self.db() as conn:
            conn.execute("INSERT INTO login_tokens VALUES (%s,%s,now()+interval '1 hour')",
                         (digest(token),self.ids[0]))
        state = self.start(self.clients[0])
        with patch("steam_link.verify") as verify:
            self.assertEqual(self.post(client,"steam/verify",{"state":state,"fields":assertion(state)}).status_code,403)
            verify.assert_not_called()


class GoldenImageTests(TestCase):
    def test_qcow_manifest_and_backing_rejection(self):
        from hashlib import file_digest
        import shutil
        import subprocess
        from tempfile import TemporaryDirectory
        from windows_golden import manifest

        if not shutil.which("qemu-img"):
            self.skipTest("qemu-img missing")
        with TemporaryDirectory() as directory:
            root = Path(directory)
            base, overlay, packages = (root / file for file in ("base.qcow2","overlay.qcow2","packages.json"))
            packages.write_text('{"packages":[]}')
            subprocess.run(["qemu-img","create","-q","-f","qcow2",str(base),"64G"],check=True)
            subprocess.run(["qemu-img","create","-q","-f","qcow2","-F","qcow2","-b",str(base),str(overlay)],check=True)
            for path in (base,overlay):
                path.chmod(0o400)
            def digest(path):
                with path.open("rb") as stream:
                    return file_digest(stream,"sha256").hexdigest()
            release = manifest(base,digest(base),"qa-01","26100.1",packages)
            self.assertEqual(release["approval"],"qa-candidate")
            with self.assertRaises(ValueError):
                manifest(overlay,digest(overlay),"qa-01","26100.1",packages)
            with self.assertRaises(ValueError):
                manifest(base,"0" * 64,"qa-01","26100.1",packages)


@skipUnless(os.environ.get("PCG_V2_TEST_DATABASE_URL"),"isolated PostgreSQL required")
class PublicOriginTests(TestCase):
    def test_routes_check_live_role_and_only_store_session_digest(self):
        import runpy
        from werkzeug.test import Client
        from werkzeug.wrappers import Response
        from app import db, digest

        with patch.dict(os.environ,{"DATABASE_URL":os.environ["PCG_V2_TEST_DATABASE_URL"]}):
            origin = runpy.run_path("scripts/serve-v2-https-origin.py")["origin"]
            origin_url = "https://cloudgaming.ro"
            anonymous = Client(origin,Response)
            self.assertEqual(anonymous.get("/qa/catalog",base_url=origin_url).status_code,401)
            self.assertEqual(anonymous.get("/api/admin/accounts",base_url=origin_url).status_code,404)
            token = "r" * 43
            client = Client(origin,Response)
            client.set_cookie("__Host-pcg-auth",token,domain="cloudgaming.ro",secure=True)
            fake_id = uuid4().int % (2**60)
            with patch("requests.get") as get:
                get.return_value = SimpleNamespace(status_code=200,json=lambda:{"admin":False,"id":fake_id})
                self.assertEqual(client.get("/qa/catalog",base_url=origin_url).status_code,404)
                get.return_value = SimpleNamespace(status_code=200,json=lambda:{"admin":True,"id":fake_id})
                try:
                    self.assertEqual(client.get("/qa/catalog",base_url=origin_url).status_code,200)
                    with db() as con:
                        self.assertIsNone(con.execute("SELECT 1 FROM login_tokens WHERE token_hash=%s",(token,)).fetchone())
                        self.assertIsNotNone(con.execute("SELECT 1 FROM login_tokens WHERE token_hash=%s",(digest(token),)).fetchone())
                finally:
                    with db() as con:
                        con.execute("DELETE FROM login_tokens WHERE token_hash=%s",(digest(token),))
                        con.execute("DELETE FROM accounts WHERE username=%s",(f"live-qa-admin-{fake_id}",))
