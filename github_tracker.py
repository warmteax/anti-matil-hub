from datetime import datetime, timezone
import requests


def fetch_member_contributions(owner, repo, members):
    if not owner or not repo:
        return _empty_stats(members), None

    url = f"https://api.github.com/repos/{owner}/{repo}/commits?per_page=100"
    headers = {"Accept": "application/vnd.github+json"}

    try:
        response = requests.get(url, headers=headers, timeout=10)
        if response.status_code == 404:
            return _empty_stats(members), f"Repository '{owner}/{repo}' not found or is private."
        if response.status_code == 403:
            return _empty_stats(members), "GitHub API rate limit exceeded. Try again in a few minutes."
        response.raise_for_status()
        commits = response.json()
    except requests.RequestException as exc:
        return _empty_stats(members), f"Network error connecting to GitHub: {exc}"

    commit_counts = {}
    last_commit_dates = {}

    # Build lookup aliases for each member (github_username, full name, email prefix)
    alias_to_member_id = {}
    for m in members:
        mid = m["id"]
        for alias in (
            m.get("github_username", ""),
            m.get("name", ""),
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

        # Fallback: if repo owner matches member's github_username and commit has unlinked local WSL email
        if matched_id is None and not author_obj.get("login"):
            owner_clean = owner.strip().lower()
            if owner_clean in alias_to_member_id:
                matched_id = alias_to_member_id[owner_clean]

        if matched_id is None:
            continue

        commit_counts[matched_id] = commit_counts.get(matched_id, 0) + 1
        commit_date_str = git_author.get("date")
        if commit_date_str and matched_id not in last_commit_dates:
            last_commit_dates[matched_id] = datetime.fromisoformat(
                commit_date_str.replace("Z", "+00:00")
            )

    total_team_commits = sum(commit_counts.values())
    now = datetime.now(timezone.utc)
    results = []

    for m in members:
        mid = m["id"]
        count = commit_counts.get(mid, 0)
        percentage = round((count / total_team_commits) * 100, 1) if total_team_commits > 0 else 0.0

        last_date = last_commit_dates.get(mid)
        if count == 0:
            status = "At Risk (0 Commits)"
        elif last_date and (now - last_date).days > 3:
            status = f"At Risk ({(now - last_date).days}d Idle)"
        else:
            status = "Active"

        results.append({
            "id": mid,
            "name": m["name"],
            "role": m.get("role", ""),
            "github_username": m.get("github_username", ""),
            "email": m.get("email", ""),
            "phone": m.get("phone", ""),
            "commit_count": count,
            "percentage": percentage,
            "status": status,
        })

    return results, None


def fetch_recent_commits(owner, repo, limit=5):
    if not owner or not repo:
        return []
    url = f"https://api.github.com/repos/{owner}/{repo}/commits?per_page={limit}"
    headers = {"Accept": "application/vnd.github+json"}
    try:
        response = requests.get(url, headers=headers, timeout=8)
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
            "percentage": 0.0,
            "status": "At Risk (No Data)",
        }
        for m in members
    ]
