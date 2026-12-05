from datetime import datetime, timezone
import requests


def fetch_member_contributions(owner, repo, members):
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

    for item in commits:
        author = item.get("author")
        if not author or not author.get("login"):
            continue
        username = author["login"].lower()
        commit_counts[username] = commit_counts.get(username, 0) + 1

        commit_date_str = item.get("commit", {}).get("author", {}).get("date")
        if commit_date_str and username not in last_commit_dates:
            last_commit_dates[username] = datetime.fromisoformat(
                commit_date_str.replace("Z", "+00:00")
            )

    total_team_commits = sum(
        commit_counts.get(m["github_username"].lower(), 0) for m in members
    )
    now = datetime.now(timezone.utc)
    results = []

    for m in members:
        uname = m["github_username"].lower()
        count = commit_counts.get(uname, 0)
        percentage = round((count / total_team_commits) * 100, 1) if total_team_commits > 0 else 0.0

        last_date = last_commit_dates.get(uname)
        if count == 0:
            status = "At Risk (0 Commits)"
        elif last_date and (now - last_date).days > 3:
            status = f"At Risk ({(now - last_date).days}d Idle)"
        else:
            status = "Active"

        results.append({
            "id": m["id"],
            "name": m["name"],
            "role": m.get("role", ""),
            "github_username": m["github_username"],
            "commit_count": count,
            "percentage": percentage,
            "status": status,
        })

    return results, None


def fetch_recent_commits(owner, repo, limit=5):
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
            "avatar_url": author_obj.get("avatar_url", ""),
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
            "github_username": m["github_username"],
            "commit_count": 0,
            "percentage": 0.0,
            "status": "At Risk (No Data)",
        }
        for m in members
    ]
