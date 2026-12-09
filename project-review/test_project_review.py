import json, unittest
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).parent))
from handoff_snapshot import parse_handoff_snapshot
from review_engine import Budget, build_status_matrix
from brief_review import brief_review
from project_resolver import load_project_registry, resolve_project
from github_snapshot import github_issue_snapshot


class ProjectReviewTests(unittest.TestCase):
    def test_plain_handoff_returns_explicit_unknown_not_failure(self):
        result = parse_handoff_snapshot("# Диадок #87\\nСвободный текст.", source="handoff:87", project="lab_skills")
        self.assertEqual(result["source_of_truth"], ["handoff:87"])
        self.assertIn("handoff_status_not_machine_readable", result["unknown"])
        self.assertEqual(result["status"], {})

    def test_parse_json_status_block(self):
        text = '''# Handoff\n```handoff-status\n{"project":"lab_skills","as_of":"2026-11-30T10:00:00Z","source_of_truth":["handoff:x"],"status":{"probe":"done","batch":"pending"}}\n```'''
        self.assertEqual(parse_handoff_snapshot(text)["status"]["probe"], "done")

    def test_parse_yaml_status_block(self):
        text = '''```yaml\nproject: lab_skills\nas_of: 2026-11-30T10:00:00Z\nsource_of_truth:\n  - handoff:x\nstatus:\n  probe: done\n  batch: pending\n```'''
        self.assertEqual(parse_handoff_snapshot(text)["status"]["batch"], "pending")

    def test_stale_claim(self):
        handoff = {"as_of":"2026-11-30T10:00:00Z", "status":{"batch":"pending"}}
        issue = {"comments":[{"date":"2026-11-30T18:00:00Z","body":"batch done, commit abc"}]}
        matrix = build_status_matrix(handoff, issue)
        self.assertEqual(matrix["done"], ["batch"])
        self.assertEqual(matrix["stale_claims"][0]["field"], "batch")

    def test_resolver(self):
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'projects.json'
            path.write_text(json.dumps({'projects': {'lab_skills': {'handoff_root': directory, 'issue_repo': 'org/repo'}}}), encoding='utf-8')
            self.assertEqual(resolve_project('lab_skills', load_project_registry(path)).issue_repo, 'org/repo')

    def test_plain_handoff_makes_review_partial(self):
        handoff = parse_handoff_snapshot("# Old handoff\nUnstructured text", source="handoff:old")
        result = brief_review({"issue": lambda: {"comments": []}}, handoff)
        self.assertTrue(result["partial"])
        self.assertIn("handoff_status_not_machine_readable", result["status_matrix"]["unknown"])

    def test_issue_error_makes_review_partial(self):
        result = brief_review({"issue": lambda: {"comments": [], "errors": [{"type": "HTTPError"}]}}, {"status": {}})
        self.assertTrue(result["partial"])
        self.assertIn("issue", result["unread_sources"])
        self.assertIn("issue_snapshot_failed", result["status_matrix"]["unknown"])

    def test_partial_review(self):
        b = Budget(max_tool_calls=1)
        output = brief_review({'issue': lambda: {'comments': []}, 'local': lambda: {}},
                              {'status': {'probe':'done'}}, b)
        self.assertTrue(output['partial'])
        self.assertEqual(output['unread_sources'], ['local'])

    def test_budget_limits_and_telemetry(self):
        b = Budget()
        for _ in range(20): self.assertTrue(b.allow("tool"))
        self.assertFalse(b.allow("tool"))
        t = b.telemetry()
        self.assertEqual(t["tool_calls"], 20)
        self.assertEqual(t["budget_remaining"]["tool_calls"], 0)

    def test_fixture_builds_stale_matrix(self):
        root = Path(__file__).parent / "fixtures"
        handoff = parse_handoff_snapshot((root / "handoff_old.yaml").read_text(encoding="utf-8"))
        issue = json.loads((root / "issue_snapshot.json").read_text(encoding="utf-8"))
        matrix = build_status_matrix(handoff, issue)
        self.assertIn("batch", matrix["done"])
        self.assertEqual(matrix["stale_claims"][0]["field"], "batch")

    def test_github_fake_opener_single_batch(self):
        class Response:
            def __init__(self, payload, headers=None):
                self.payload = payload
                self.headers = headers or {}
            def read(self): return json.dumps(self.payload).encode("utf-8")
            def close(self): pass

        calls = []
        def opener(request, timeout=0):
            calls.append((request.full_url, timeout, dict(request.header_items())))
            if request.full_url.endswith("/comments?per_page=2&page=1"):
                return Response([{"id": 1, "user": {"login": "u"}, "created_at": "2026-11-30T18:00:00Z", "body": "ok"}])
            return Response({"number": 87, "title": "T", "state": "open", "labels": [], "body": "B", "comments": 1}, {"X-RateLimit-Remaining": "42"})
        result = github_issue_snapshot("org/repo", 87, latest_comments=2, opener=opener)
        self.assertEqual(len(calls), 2)
        self.assertEqual(result["rate_limit"]["remaining"], 42)
        self.assertEqual(result["comments"][0]["author"], "u")

    def test_github_last_comments_across_page_boundary(self):
        class Response:
            headers = {}
            def __init__(self, payload): self.payload = payload
            def read(self): return json.dumps(self.payload).encode("utf-8")
            def close(self): pass
        calls = []
        def opener(request, timeout=0):
            calls.append(request.full_url)
            if "/comments?" in request.full_url:
                page = int(request.full_url.rsplit("page=", 1)[1])
                ids = {1: [1, 2], 2: [3, 4], 3: [5]}[page]
                return Response([{"id": item, "created_at": "2026-11-30T18:00:00Z"} for item in ids])
            return Response({"number": 87, "title": "T", "state": "open", "comments": 5})
        result = github_issue_snapshot("org/repo", 87, latest_comments=2, opener=opener)
        self.assertEqual([c["id"] for c in result["comments"]], [4, 5])
        self.assertEqual(len(calls), 3)
        self.assertTrue(calls[1].endswith("page=3"))

    def test_github_rejects_bool_issue_and_bad_repo(self):
        with self.assertRaises(ValueError): github_issue_snapshot("org/../repo", 87, opener=lambda *a, **k: None)
        with self.assertRaises(ValueError): github_issue_snapshot("org/repo", True, opener=lambda *a, **k: None)

    def test_budget_retries_only_external(self):
        with self.assertRaises(ValueError): Budget().allow("tool", retry=True)

    def test_input_validation_and_malformed_payloads(self):
        with self.assertRaises(ValueError): github_issue_snapshot("org/repo", 87, commits="abcdef1", opener=lambda *a, **k: None)
        with self.assertRaises(ValueError): parse_handoff_snapshot("```yaml\nas_of: 123\n```")
        with self.assertRaises(TypeError): brief_review({"bad": 1}, {}, Budget())

    def test_resolver_validation(self):
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'projects.json'
            path.write_text(json.dumps({'projects': {'x': {'handoff_root': directory, 'default_comments': 21}}}), encoding='utf-8')
            with self.assertRaises(ValueError): load_project_registry(path)

    def test_github_502_returns_partial_without_retry(self):
        class Failure:
            def __call__(self, request, timeout=0):
                raise OSError("502 upstream")
        result = github_issue_snapshot("org/repo", 87, opener=Failure())
        self.assertEqual(len(result["errors"]), 1)
        self.assertEqual(result["issue"], None)

    def test_github_http_status_is_error(self):
        class Response:
            status = 502
            headers = {}
            def read(self): return b'{"message":"bad gateway"}'
            def close(self): pass
        result = github_issue_snapshot("org/repo", 87, opener=lambda *a, **k: Response())
        self.assertEqual(result["errors"][0]["type"], "HTTPError")


if __name__ == "__main__": unittest.main()
