"""Modular workload, weight distribution, and overdue-risk calculations."""

from datetime import date


def _is_overdue(due_date_str, status, today):
    if status == "Done" or not due_date_str:
        return False
    try:
        return date.fromisoformat(due_date_str[:10]) < today
    except (ValueError, TypeError):
        return False


def calculate_workload_summary(members, tasks):
    """Aggregate task counts, assigned weights, completed weights, and overdue risks per member."""
    today = date.today()
    summary = []

    for m in members:
        mid = m["id"]
        member_tasks = [t for t in tasks if t.get("assignee_id") == mid]
        done_tasks = [t for t in member_tasks if t.get("status") == "Done"]
        overdue_tasks = [
            t for t in member_tasks if _is_overdue(t.get("due_date"), t.get("status"), today)
        ]

        total_weight = sum(int(t.get("weight") or 1) for t in member_tasks)
        completed_weight = sum(int(t.get("weight") or 1) for t in done_tasks)
        completion_rate = round((completed_weight / total_weight) * 100, 1) if total_weight > 0 else 0.0

        summary.append({
            "id": mid,
            "name": m["name"],
            "role": m.get("role", ""),
            "task_count": len(member_tasks),
            "done_count": len(done_tasks),
            "overdue_count": len(overdue_tasks),
            "total_weight": total_weight,
            "completed_weight": completed_weight,
            "completion_rate": completion_rate,
        })

    return summary
