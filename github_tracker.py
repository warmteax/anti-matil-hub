import requests


def fetch_member_contributions(owner, repo, members):
    """
    TODO (Friend 1):
    1. Call GitHub REST API: f"https://api.github.com/repos/{owner}/{repo}/commits?per_page=100"
    2. Handle HTTP errors / rate limits safely with try/except.
    3. Match commit author['login'] (case-insensitive) against each member's github_username.
    4. Flag members with 0 commits or no commit in the last 3 days as 'At Risk (Matil)'.
    """
    results = []
    for m in members:
        results.append({
            "id": m["id"],
            "name": m["name"],
            "github_username": m["github_username"],
            "commit_count": 0,
            "percentage": 0.0,
            "last_commit": "Not synced yet",
            "status": "Pending API Implementation",
        })
    return results, None
