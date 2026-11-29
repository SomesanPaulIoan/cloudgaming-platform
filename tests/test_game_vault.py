import base64
import os
import secrets
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from werkzeug.security import generate_password_hash

from app import app, db, digest
from game_vault import commit, latest, load


@unittest.skipUnless(os.environ.get("TEST_DATABASE_URL"), "requires test PostgreSQL")
class VaultTests(unittest.TestCase):
    def test_worker_grant_can_checkpoint_and_restore_on_next_rig(self):
        rig_key = secrets.token_urlsafe(32)
        with TemporaryDirectory() as directory, patch.dict(os.environ, {
            "DATABASE_URL": os.environ["TEST_DATABASE_URL"], "PCG_VAULT_ROOT": directory,
            "PCG_MULTI_VM_RIGS": "rig2", "PCG_RIG2_TOKEN_SHA256": digest(rig_key),
            "PCG_PUBLIC_GATEWAY": "0",
        }):
            gpu = "GPU-" + str(uuid4())
            with db() as conn:
                conn.execute(Path("schema.sql").read_text())
                conn.execute("INSERT INTO gpu_inventory(rig,gpu,pci_bdf,model) VALUES ('rig2',%s,'0000:70:00.0','Fixture GPU')", (gpu,))
                owners = [conn.execute("INSERT INTO accounts(username,password) VALUES (%s,'!') RETURNING id",
                    (uuid4().hex,)).fetchone()["id"] for _ in range(2)]

                def lease(conn, owner, rig, state):
                    session, token = uuid4(), secrets.token_urlsafe(32)
                    conn.execute("INSERT INTO sessions(id,account_id,rig,state,game_app_id) VALUES (%s,%s,%s,%s,3240220)",
                                 (session, owner, rig, state))
                    conn.execute("INSERT INTO game_save_grants VALUES (%s,%s,now()+interval '1 minute')",
                                 (digest(token), session))
                    return session, {"Authorization": "Bearer " + token}

                first, previous_grant = lease(conn, owners[0], "rig2", "BOOTING_VM")
                conn.execute("UPDATE sessions SET gpu=%s WHERE id=%s", (gpu, first))
            client = app.test_client()
            endpoint = "/internal/game-save"
            worker_url = "/internal/rig-worker/rig2"
            action = {"gpu": gpu, "action": "windows-save-grant", "args": [str(first)]}
            worker_headers = {"Authorization": "Bearer " + rig_key}
            self.assertEqual(client.post(worker_url, json=action).status_code, 403)
            issued = client.post(worker_url, json=action, headers=worker_headers)
            self.assertEqual(issued.status_code, 200)
            self.assertEqual(issued.headers["Cache-Control"], "no-store")
            self.assertEqual(client.get(endpoint, headers=previous_grant).status_code, 403)
            grant = {"Authorization": "Bearer " + issued.json["grant"]}
            files = {"ABCD1234/SGTA50001": "YWJj"}
            body = {"build": "25971420", "files": files, "parent": None}
            self.assertEqual(client.get(endpoint, headers=grant).json, {"id": None, "files": {}})
            self.assertEqual(client.post(endpoint, json=body, headers=grant).status_code, 409)
            with db() as conn:
                conn.execute("UPDATE sessions SET state='STOPPING' WHERE id=%s", (first,))
            saved = client.post(endpoint, json=body, headers=grant)
            self.assertEqual(saved.status_code, 201)
            self.assertEqual(saved.json["status"], "COMMITTED")
            self.assertEqual(client.post(endpoint, json=body, headers=grant).json, saved.json)
            with db() as conn:
                conn.execute("UPDATE sessions SET state='COMPLETED' WHERE id=%s", (first,))
                _, next_grant = lease(conn, owners[0], "rig1", "CREATING_VM")
                _, foreign_grant = lease(conn, owners[1], "rig2", "CREATING_VM")
            self.assertEqual(client.get(endpoint, headers=grant).status_code, 403)
            self.assertEqual(client.get(endpoint, headers=next_grant).json, {"id": saved.json["id"], "files": files})
            self.assertEqual(client.get(endpoint, headers=foreign_grant).json, {"id": None, "files": {}})

    def test_save_list_is_scoped_to_signed_in_account(self):
        origin = "http://127.0.0.1:8873"
        with TemporaryDirectory() as directory, patch.dict(os.environ, {
            "DATABASE_URL": os.environ["TEST_DATABASE_URL"], "PCG_VAULT_ROOT": directory,
            "APP_ORIGIN": origin,
        }):
            users = ["vault-" + uuid4().hex for _ in range(2)]
            password = "test-only-password"
            with db() as conn:
                conn.execute(Path("schema.sql").read_text())
                owners = [conn.execute("INSERT INTO accounts(username,password,email,email_verified_at) VALUES (%s,%s,%s,now()) RETURNING id",
                                       (user, generate_password_hash(password), user + "@example.test")).fetchone()["id"] for user in users]
                first = commit(conn, owners[0], {"ABCDE123/SGTA50015": "YQ=="},
                               build="25971420", rig="rig2")
                receipt = commit(conn, owners[0], {"ABCDE123/SGTA50015": "Yg=="},
                                 build="25971420", rig="rig3", parent=first["id"])
                conflict = commit(conn, owners[0], {"ABCDE123/SGTA50015": "Yw=="},
                                  build="25971420", rig="rig4", parent=first["id"])
                self.assertEqual(conflict["status"], "CONFLICT")
                self.assertEqual(load(conn, owners[0], first["id"]), {"ABCDE123/SGTA50015": "YQ=="})
            for user, expected_count in zip(users, (1, 0)):
                client = app.test_client()
                self.assertEqual(client.get("/api/game-saves").status_code, 401)
                logged_in = client.post("/api/login", json={"email": user + "@example.test", "password": password},
                                        headers={"Origin": origin})
                self.assertEqual(logged_in.status_code, 200)
                response = client.get("/api/game-saves")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(len(response.json), expected_count)
                if expected_count:
                    self.assertEqual(response.json[0]["id"], str(receipt["id"]))
                    self.assertNotIn("files", response.json[0])
    def test_versions_conflicts_checksum_and_ownership(self):
        with TemporaryDirectory() as directory, patch.dict(os.environ, {
            "DATABASE_URL": os.environ["TEST_DATABASE_URL"], "PCG_VAULT_ROOT": directory,
        }), db() as conn:
            conn.execute(Path("schema.sql").read_text())
            owners = [conn.execute("INSERT INTO accounts(username,password) VALUES (%s,'fixture') RETURNING id",
                                   ("vault-" + uuid4().hex,)).fetchone()["id"] for _ in range(2)]
            files = {"ABCDE123/SGTA50015": base64.b64encode(b"story progress").decode()}
            first = commit(conn, owners[0], files, build="25971420", rig="rig2")
            self.assertEqual(first["status"], "COMMITTED")
            self.assertEqual(load(conn, owners[0], first["id"]), files)
            with self.assertRaises(LookupError):
                load(conn, owners[1], first["id"])
            with self.assertRaises(ValueError):
                commit(conn, owners[0], {"../SGTA50015": "YQ=="}, build="25971420", rig="rig2")
            changed = {"ABCDE123/SGTA50015": "YQ=="}
            conflict = commit(conn, owners[0], changed, build="25971420", rig="rig3")
            self.assertEqual(conflict["status"], "CONFLICT")
            self.assertEqual(latest(conn, owners[0])["id"], first["id"])
            next_version = commit(conn, owners[0], changed, build="25971420", rig="rig3", parent=first["id"])
            conn.execute("UPDATE game_save_versions SET created_at=now()-interval '1 day' WHERE id=%s",
                         (next_version["id"],))
            self.assertEqual(latest(conn, owners[0])["id"], next_version["id"])
            (Path(directory) / f'{next_version["id"]}.json').write_text("bad")
            with self.assertRaises(OSError):
                load(conn, owners[0], next_version["id"])
            conn.rollback()
