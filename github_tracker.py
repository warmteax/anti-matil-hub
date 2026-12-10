from datetime import datetime, timezone
import os
import requests


def _github_get(url, timeout=10):
    base_headers = {"Accept": "application/vnd.github+json"}
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if token:
        auth_headers = {**base_headers, "Authorization": f"Bearer {token}"}
        resp = requests.get(url, headers=auth_headers, timeout=timeout)
        if resp.status_code != 401:
            return resp
    return requests.get(url, headers=base_headers, timeout=timeout)


def fetch_member_contributions(owner, repo, members):
    if not owner or not repo:
        return _empty_stats(members), None

    url = f"https://api.github.com/repos/{owner}/{repo}/commits?per_page=100"

    try:
        response = _github_get(url, timeout=10)
        if response.status_code == 404:
            return _empty_stats(members), f"Repository '{owner}/{repo}' not found or is private."
        if response.status_code == 403:
            return _empty_stats(members), "GitHub API rate limit exceeded. Add a valid GITHUB_TOKEN in WSGI or try again shortly."
        response.raise_for_status()
        commits = response.json()
    except requests.RequestException as exc:
        return _empty_stats(members), f"Network error connecting to GitHub: {exc}"

    commit_counts = {}
    last_commit_dates = {}

    alias_to_member_id = {}
    for m in members:
        mid = m["id"]
        for alias in (
            m.get("github_username") or "",
            m.get("name") or "",
            (m.get("email") or "").split("@")[0],
        ):
            clean = alias.strip().lower()
            if clean:
                alias_to_member_id[clean] = mid

    for item in commits:
        author_obj = item.get("author") or {}
        git_author = item.get("commit", {}).get("author", {})

        candidates = [
            (author_obj.get("login") or "").lower(),
            (git_author.get("name") or "").lower(),
            (git_author.get("email") or "").split("@")[0].lower(),
        ]

        matched_id = None
        for cand in candidates:
            if cand and cand in alias_to_member_id:
                matched_id = alias_to_member_id[cand]
                break

        if matched_id is None and not author_obj.get("login"):
            owner_clean = owner.strip().lower()
            if owner_clean in alias_to_member_id:
                matched_id = alias_to_member_id[owner_clean]

        if matched_id is None:
            continue

        commit_counts[matched_id] = commit_counts.get(matched_id, 0) + 1
        commit_date_str = git_author.get("date")
        if commit_date_str :
            commit_date = datetime.fromisformat(commit_date_str.replace("z", "+00;00"))
            if matched_id not in last_commit_dates or commit_date > last_commit_dates[matched_id]:
                last_commit_dates[matched_id] = commit_date
            

    total_team_commits = sum(commit_counts.values())
    now = datetime.now(timezone.utc)
    results = []

    for m in members:
        mid = m["id"]
        count = commit_counts.get(mid, 0)
        percentage = round((count / total_team_commits) * 100, 1) if total_team_commits > 0 else 0.0
        last_date = last_commit_dates.get(mid)
        idle_days = (now - last_date).days if last_date else None

        results.append({
            "id": mid,
            "name": m["name"],
            "role": m.get("role", ""),
            "github_username": m.get("github_username", ""),
            "email": m.get("email", ""),
            "phone": m.get("phone", ""),
            "commit_count": count,
            "commit_share": percentage,.

            "idle_days": idle_days,
        })

    return results, None


def fetch_recent_commits(owner, repo, limit=5):
    if not owner or not repo:
        return []
    url = f"https://api.github.com/repos/{owner}/{repo}/commits?per_page={limit}"
    try:
        response = _github_get(url, timeout=8)
        if response.status_code != 200:
            return []
        items = response.json()
    except requests.RequestException:
        return []

    feed = []
    for item in items:
        commit_info = item.get("commit", {})
        author_obj = item.get("author") or {}
        login = author_obj.get("login") or commit_info.get("author", {}).get("name", "unknown")
        raw_date = commit_info.get("author", {}).get("date", "")
        short_date = raw_date.replace("T", " ").replace("Z", " UTC")[:16] if raw_date else ""
        first_line = (commit_info.get("message") or "").splitlines()[0]

        feed.append({
            "sha": (item.get("sha") or "")[:7],
            "message": first_line,
            "author": login,
            "date": short_date,
            "url": item.get("html_url", "#"),
        })
    return feed


def _empty_stats(members):
    return [
        {
            "id": m["id"],
            "name": m["name"],
            "role": m.get("role", ""),
            "github_username": m.get("github_username", ""),
            "email": m.get("email", ""),
            "phone": m.get("phone", ""),
            "commit_count": 0,
            "commit_share": 0.0,
            "idle_days": None,
        }
        for m in members
    ]
