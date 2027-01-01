import os, sys, unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parent.parent; sys.path.insert(0,str(ROOT))
os.environ.pop("SUPABASE_URL",None); os.environ.pop("SUPABASE_SERVICE_ROLE_KEY",None)
from core import storage
class SupabaseFallbackTests(unittest.TestCase):
    def test_no_env_is_sqlite(self):
        self.assertEqual(storage.database_status()["database"],"sqlite")
        self.assertFalse(storage._use_supabase())
        self.assertTrue(storage._use_supabase.__defaults__ is not None)
    def test_explicit_db_path_never_supabase(self):
        os.environ["SUPABASE_URL"]="https://example.invalid"; os.environ["SUPABASE_SERVICE_ROLE_KEY"]="x"
        try: self.assertFalse(storage._use_supabase("/tmp/x.db"))
        finally: os.environ.pop("SUPABASE_URL"); os.environ.pop("SUPABASE_SERVICE_ROLE_KEY")
    def test_unreachable_falls_back(self):
        os.environ["SUPABASE_URL"]="https://127.0.0.1:9"; os.environ["SUPABASE_SERVICE_ROLE_KEY"]="x"
        storage._SB_FAILED_UNTIL=0
        try:
            self.assertIsInstance(storage.list_contracts(), list)
            self.assertEqual(storage.database_status()["database"],"sqlite-fallback")
        finally:
            os.environ.pop("SUPABASE_URL"); os.environ.pop("SUPABASE_SERVICE_ROLE_KEY"); storage._SB_FAILED_UNTIL=0
    def test_schema_rls(self):
        sql=(ROOT/"supabase"/"schema.sql").read_text()
        for t in ("cl_contracts","cl_chunks","cl_risks","cl_obligations","cl_reminders","cl_playbook"):
            self.assertIn(f"create table if not exists public.{t}",sql)
            self.assertIn(f"alter table public.{t} enable row level security",sql)
        self.assertNotIn("create policy",sql.lower())
if __name__=="__main__": unittest.main()

class SupabaseHeaderTests(unittest.TestCase):
    def _capture_headers(self, key):
        import io, json as _json
        from unittest import mock
        os.environ["SUPABASE_URL"]="https://example.supabase.co"
        os.environ["SUPABASE_SERVICE_ROLE_KEY"]=key
        seen={}
        class Resp:
            def __enter__(self): return self
            def __exit__(self,*a): return False
            def read(self): return b"[]"
        def fake(req, timeout=15):
            seen.update({k.lower():v for k,v in req.header_items()})
            return Resp()
        try:
            with mock.patch.object(storage.urllib.request,"urlopen",fake):
                storage._sb_request("GET","cl_playbook",{"select":"id"})
        finally:
            os.environ.pop("SUPABASE_URL",None); os.environ.pop("SUPABASE_SERVICE_ROLE_KEY",None)
        return seen
    def test_sb_secret_apikey_only(self):
        h=self._capture_headers("sb_secret_fakefakefake")
        self.assertEqual(h.get("apikey"),"sb_secret_fakefakefake")
        self.assertNotIn("authorization",h)
        self.assertEqual(storage._sb_key_kind("sb_secret_x"),"secret")
        self.assertEqual(storage._sb_key_kind("sb_publishable_x"),"publishable-wrong-key")
    def test_legacy_jwt_both_headers(self):
        import base64, json as _json
        def b64(o): return base64.urlsafe_b64encode(_json.dumps(o).encode()).decode().rstrip("=")
        jwt=f"{b64({'alg':'HS256'})}.{b64({'role':'service_role'})}.sig"
        h=self._capture_headers(jwt)
        self.assertEqual(h.get("authorization"),f"Bearer {jwt}")
        self.assertEqual(storage._sb_key_kind(jwt),"service_role")
        anon=f"{b64({'alg':'HS256'})}.{b64({'role':'anon'})}.sig"
        self.assertEqual(storage._sb_key_kind(anon),"anon-wrong-key")
