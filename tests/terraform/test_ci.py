"""Exercise Terraform orchestration without cloud access or real apply."""
import importlib.util
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("terraform_ci", ROOT / "tools/terraform/ci.py")
ci = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ci)
merge_spec = importlib.util.spec_from_file_location("terraform_merge", ROOT / "tools/terraform/check_merge.py")
merge = importlib.util.module_from_spec(merge_spec)
merge_spec.loader.exec_module(merge)
prepare_spec = importlib.util.spec_from_file_location("terraform_prepare", ROOT / "tools/terraform/prepare_bootstrap.py")
prepare = importlib.util.module_from_spec(prepare_spec)
prepare_spec.loader.exec_module(prepare)


class TerraformCITest(unittest.TestCase):
    def invoke(self, mode, changed=True, failed_plan=False):
        calls = []
        plan_paths = []
        def command(arguments, directory, **kwargs):
            calls.append(arguments)
            if arguments[0] == "plan":
                if failed_plan:
                    raise ci.TerraformError("plan failed")
                path = Path(next(a.removeprefix("-out=") for a in arguments if a.startswith("-out=")))
                path.write_bytes(b"fixture binary plan")
                plan_paths.append(path)
                return subprocess.CompletedProcess([], 2 if changed else 0, "Plan: fixture\n", "")
            if arguments[0] == "apply":
                self.assertEqual(Path(arguments[-1]).read_bytes(), b"fixture binary plan")
            return subprocess.CompletedProcess([], 0, "ok\n", "")
        with mock.patch.object(ci, "run", side_effect=command), \
                mock.patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": ""}):
            if failed_plan:
                with self.assertRaises(ci.TerraformError):
                    ci.execute(mode, "udm", ROOT)
            else:
                ci.execute(mode, "udm", ROOT)
        self.assertTrue(all(not path.exists() for path in plan_paths))
        return calls

    def test_validate_never_initializes_a_remote_backend_or_plans(self):
        calls = self.invoke("validate")
        self.assertIn("-backend=false", next(c for c in calls if c[0] == "init"))
        self.assertFalse(any(c[0] in ("plan", "apply") for c in calls))

    def test_speculative_plan_never_writes_a_lock_or_applies(self):
        calls = self.invoke("plan")
        self.assertIn("-lock=false", next(c for c in calls if c[0] == "plan"))
        self.assertFalse(any(c[0] == "apply" for c in calls))

    def test_apply_uses_only_the_just_generated_plan_and_locks_state(self):
        calls = self.invoke("apply")
        self.assertEqual(sum(c[0] == "plan" for c in calls), 1)
        self.assertEqual(sum(c[0] == "apply" for c in calls), 1)
        for call in calls:
            if call[0] in ("plan", "apply"):
                self.assertIn("-lock-timeout=300s", call)
                self.assertNotIn("-lock=false", call)

    def test_no_change_apply_is_skipped(self):
        calls = self.invoke("apply", changed=False)
        self.assertFalse(any(c[0] == "apply" for c in calls))

    def test_failed_plan_never_applies(self):
        calls = self.invoke("apply", failed_plan=True)
        self.assertFalse(any(c[0] == "apply" for c in calls))

    def test_unknown_root_is_rejected_before_execution(self):
        with mock.patch.object(ci, "run") as run:
            with self.assertRaises(ci.TerraformError):
                ci.execute("apply", "../../other", ROOT)
            run.assert_not_called()

    def test_summary_escapes_output_and_does_not_contain_binary_plan(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "summary.md"
            with mock.patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": str(path)}):
                ci.summary("udm", "plan", subprocess.CompletedProcess([], 2, "<script>bad</script>\n", ""), changed=True)
            text = path.read_text()
            self.assertIn("&lt;script&gt;", text)
            self.assertNotIn("<script>", text)
            self.assertIn("speculative", text)

    def test_only_an_actual_merge_into_this_repository_main_can_apply(self):
        commit = "a" * 40
        pull = {"merged_at": "2026-12-22T00:00:00Z", "merge_commit_sha": commit,
                "base": {"ref": "main", "repo": {"full_name": "firstTimeFreeNow/UDM"}}}
        self.assertTrue(merge.is_merged_commit([pull], "firstTimeFreeNow/UDM", commit))
        for value in [[], [{**pull, "merged_at": None}],
                      [{**pull, "merge_commit_sha": "b" * 40}],
                      [{**pull, "base": {"ref": "other"}}]]:
            self.assertFalse(merge.is_merged_commit(value, "firstTimeFreeNow/UDM", commit))

    def test_bootstrap_copy_removes_backend_and_never_overwrites_existing_state(self):
        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary) / "initial"
            prepare.prepare(ROOT, destination)
            self.assertNotIn('backend "gcs"', (destination / "versions.tf").read_text())
            self.assertTrue((destination / ".terraform.lock.hcl").exists())
            state = destination / "terraform.tfstate"
            state.write_text("preserve")
            with self.assertRaises(FileExistsError):
                prepare.prepare(ROOT, destination)
            self.assertEqual(state.read_text(), "preserve")


if __name__ == "__main__":
    unittest.main()
