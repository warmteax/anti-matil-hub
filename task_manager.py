from datetime import date


def calculate_workload_summary(members, tasks):
    if not members:
        return []

    today = date.today()
    stats_by_id = {
        m["id"]: {
            "id": m["id"],
            "name": m["name"],
            "role": m["role"],
            "task_count": 0,
            "done_count": 0,
            "overdue_count": 0,
            "total_weight": 0,
            "completed_weight": 0,
            "status": "Balanced",
        }
        for m in members
    }

    for t in tasks:
        assignee_id = t.get("assignee_id")
        if assignee_id not in stats_by_id:
            continue

        entry = stats_by_id[assignee_id]
        weight = int(t.get("weight") or 1)
        status = t.get("status", "Todo")

        entry["task_count"] += 1
        entry["total_weight"] += weight

        if status == "Done":
            entry["done_count"] += 1
            entry["completed_weight"] += weight
        else:
            due_str = t.get("due_date")
            if due_str:
                try:
                    if date.fromisoformat(due_str) < today:
                        entry["overdue_count"] += 1
                except ValueError:
                    pass

    results = list(stats_by_id.values())
    total_team_weight = sum(r["total_weight"] for r in results)
    avg_weight = total_team_weight / len(results) if results else 0

    for r in results:
        if total_team_weight == 0:
            r["status"] = "Balanced"
        elif r["total_weight"] > avg_weight * 1.3:
            r["status"] = "Overloaded"
        elif r["total_weight"] < avg_weight * 0.6:
            r["status"] = "Under-contributing"
        else:
            r["status"] = "Balanced"

    return results
