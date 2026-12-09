"""Single-batch, read-only GitHub issue snapshot."""
import json
import urllib.error
import urllib.request
from datetime import datetime, timezone


def github_issue_snapshot(repo, issue, latest_comments=5, commits=None,
                          include_body=True, include_labels=True, token=None,
                          opener=None):
    """Fetch bounded issue/comments/commits; errors are returned, never retried."""
    if (not isinstance(repo, str) or repo.count("/") != 1
            or any(not part or part in {".", ".."} or any(c.isspace() for c in part)
                   for part in repo.split("/"))):
        raise ValueError("repo must be owner/name")
    if not isinstance(issue, int) or isinstance(issue, bool) or issue <= 0:
        raise ValueError("issue must be a positive integer")
    if not isinstance(latest_comments, int) or isinstance(latest_comments, bool) or latest_comments < 0 or latest_comments > 20:
        raise ValueError("latest_comments must be 0..20")
    if commits is None:
        commits = []
    elif isinstance(commits, (str, bytes)):
        raise ValueError("commits must be a sequence of SHA prefixes")
    else:
        try:
            commits = list(commits)
        except TypeError as exc:
            raise ValueError("commits must be a sequence of SHA prefixes") from exc
    if len(commits) > 20:
        raise ValueError("at most 20 commits")
    if not all(isinstance(sha, str) and len(sha) >= 7 and all(c in '0123456789abcdefABCDEF' for c in sha) for sha in commits):
        raise ValueError("commits must be git SHA prefixes")
    opener = opener or urllib.request.urlopen
    base = f"https://api.github.com/repos/{repo}/issues/{issue}"
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "dsh-project-review"}
    if token: headers["Authorization"] = f"Bearer {token}"
    def get(url):
        request = urllib.request.Request(url, headers=headers, method="GET")
        response = opener(request, timeout=20)
        try:
            status = getattr(response, "status", None)
            if isinstance(status, int) and status >= 400:
                raise urllib.error.HTTPError(url, status, "GitHub HTTP error", getattr(response, "headers", None), None)
            payload = json.loads(response.read().decode("utf-8"))
            return payload, dict(getattr(response, "headers", {}))
        finally:
            close = getattr(response, "close", None)
            if close: close()
    started = datetime.now(timezone.utc).isoformat()
    result = {"issue": None, "body": None, "comments": [], "commits": [],
              "rate_limit": None, "errors": [], "provenance": {"repo": repo, "issue": issue},
              "timestamps": {"started_at": started}}
    try:
        issue_data, issue_headers = get(base)
        if not isinstance(issue_data, dict):
            raise ValueError("issue response must be an object")
        result["issue"] = {k: issue_data.get(k) for k in ("number", "title", "state", "updated_at", "html_url")}
        labels = issue_data.get("labels", []) or []
        if not isinstance(labels, list):
            raise ValueError("issue labels response must be a list")
        if include_labels: result["issue"]["labels"] = [x.get("name") for x in labels if isinstance(x, dict)]
        if include_body: result["body"] = issue_data.get("body")
        if latest_comments:
            # Issue comments are oldest-first. The issue's comment count gives
            # the final page, so this remains one bounded comments request.
            count = issue_data.get("comments")
            if not isinstance(count, int) or isinstance(count, bool) or count < 0:
                raise ValueError("issue comments count must be a nonnegative integer")
            page = max(1, (count + latest_comments - 1) // latest_comments)
            comments, _ = get(base + f"/comments?per_page={latest_comments}&page={page}")
            if not isinstance(comments, list):
                raise ValueError("comments response must be a list")
            if page > 1 and len(comments) < latest_comments:
                previous, _ = get(base + f"/comments?per_page={latest_comments}&page={page - 1}")
                if not isinstance(previous, list):
                    raise ValueError("comments response must be a list")
                comments = previous + comments
            result["comments"] = [{"id": x.get("id"), "author": (x.get("user") or {}).get("login"),
                                   "date": x.get("created_at"), "url": x.get("html_url"), "body": x.get("body")}
                                   for x in comments[-latest_comments:] if isinstance(x, dict)]
        for sha in commits:
            data, _ = get(f"https://api.github.com/repos/{repo}/commits/{sha}")
            if not isinstance(data, dict):
                raise ValueError("commit response must be an object")
            message = ((data.get("commit") or {}).get("message") or "").splitlines()
            files = data.get("files") or []
            if not isinstance(files, list):
                raise ValueError("commit files response must be a list")
            result["commits"].append({"sha": data.get("sha"), "message": message[0] if message else "",
                                      "files": [f.get("filename") for f in files if isinstance(f, dict)],
                                      "patch_summary": [f.get("status") for f in files if isinstance(f, dict)]})
        remaining = issue_headers.get("X-RateLimit-Remaining")
        result["rate_limit"] = {"remaining": int(remaining)} if remaining and remaining.isdigit() else None
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as exc:
        result["errors"].append({"type": type(exc).__name__, "message": str(exc)[:300]})
    result["timestamps"]["finished_at"] = datetime.now(timezone.utc).isoformat()
    return result
