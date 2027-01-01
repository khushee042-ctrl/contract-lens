import os, sys, tempfile, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.pop("SUPABASE_URL", None); os.environ.pop("SUPABASE_SERVICE_ROLE_KEY", None)
from core import auth, storage


def bundle(cid, owner):
    contract = {"id": cid, "title": cid, "filename": f"{cid}.pdf", "file_path": "/tmp/x.pdf",
                "contract_type": "NDA", "parties": [], "health_score": 80,
                "executive_summary": "", "status": "In Review", "model_trace": {},
                "created_at": "2027-01-01", "user_id": owner}
    risks = [{"id": f"r_{cid}", "kind": "k", "severity": "high", "title": "t", "explanation": "e"}]
    obs = [{"id": f"o_{cid}", "owner": "Legal", "action_title": "do", "due_date": "2027-02-01"}]
    chunks = [{"id": f"c_{cid}", "page_number": 1, "section_title": "S", "content": "liability cap clause"}]
    return contract, chunks, risks, obs, []


class AuthTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "t.db"
        storage.init_db(self.db)
        for cid, owner in [("ctr_demo", "demo"), ("ctr_a", "usr_a"), ("ctr_b", "usr_b")]:
            c, ch, r, o, rem = bundle(cid, owner)
            storage.save_contract_bundle(c, ch, r, o, rem, db_path=self.db)

    def tearDown(self):
        self.tmp.cleanup()

    def test_signup_login_logout(self):
        res = auth.signup("A@Example.com", "password123", db_path=self.db)
        self.assertEqual(res["user"]["email"], "a@example.com")
        self.assertEqual(auth.user_for_token(res["token"], db_path=self.db)["email"], "a@example.com")
        with self.assertRaises(auth.AuthError) as ctx:
            auth.signup("a@example.com", "password123", db_path=self.db)
        self.assertEqual(ctx.exception.status, 409)
        with self.assertRaises(auth.AuthError):
            auth.login("a@example.com", "wrong-password", db_path=self.db)
        with self.assertRaises(auth.AuthError):
            auth.login("nobody@example.com", "password123", db_path=self.db)
        res2 = auth.login("a@example.com", "password123", db_path=self.db)
        auth.logout(res2["token"], db_path=self.db)
        self.assertIsNone(auth.user_for_token(res2["token"], db_path=self.db))
        # password + token never stored in plaintext
        user = storage.get_user_by_email("a@example.com", db_path=self.db)
        self.assertNotIn("password123", user["password_hash"])
        self.assertTrue(user["password_hash"].startswith("pbkdf2_sha256$"))

    def test_isolation_and_demo_readonly(self):
        ids_a = {c["id"] for c in storage.list_contracts(self.db, owner_id="usr_a")}
        self.assertEqual(ids_a, {"ctr_demo", "ctr_a"})
        self.assertIsNone(storage.get_contract_detail("ctr_b", self.db, owner_id="usr_a"))
        self.assertIsNotNone(storage.get_contract_detail("ctr_demo", self.db, owner_id="usr_a"))
        self.assertFalse(storage.delete_contract("ctr_b", self.db, owner_id="usr_a"))
        self.assertFalse(storage.delete_contract("ctr_demo", self.db, owner_id="usr_a"))
        self.assertIsNone(storage.update_contract_status("ctr_demo", "Active", self.db, owner_id="usr_a"))
        self.assertIsNone(storage.update_obligation_status("o_ctr_demo", "completed", self.db, owner_id="usr_a"))
        self.assertIsNone(storage.get_risk_by_id("r_ctr_b", self.db, owner_id="usr_a"))
        self.assertEqual(storage.hybrid_search_chunks("liability", None, db_path=self.db, owner_id="usr_a")[0]["contract_id"] in ids_a, True)
        self.assertTrue(storage.delete_contract("ctr_a", self.db, owner_id="usr_a"))

    def test_guest_merge_on_signup(self):
        c, ch, r, o, rem = bundle("ctr_guest", "guest:abc-123")
        storage.save_contract_bundle(c, ch, r, o, rem, db_path=self.db)
        res = auth.signup("g@example.com", "password123", guest_id="abc-123", db_path=self.db)
        ids = {x["id"] for x in storage.list_contracts(self.db, owner_id=res["user"]["id"])}
        self.assertIn("ctr_guest", ids)
        guest_ids = {x["id"] for x in storage.list_contracts(self.db, owner_id="guest:abc-123")}
        self.assertNotIn("ctr_guest", guest_ids)


if __name__ == "__main__":
    unittest.main()
