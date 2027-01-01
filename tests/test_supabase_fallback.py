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
