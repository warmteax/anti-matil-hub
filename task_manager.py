from datetime import date


def calculate_workload_summary(members, tasks):
    """
    TODO (Friend 3):
    1. Calculate total assigned weight and completed weight per member.
    2. Use datetime.date to count overdue tasks (due_date < today and status != 'Done').
    3. Compute a fairness status ('Balanced', 'Overloaded', or 'Under-contributing').
    """
    summary = []
    for m in members:
        member_tasks = [t for t in tasks if t["assignee_id"] == m["id"]]
        total_weight = sum(t["weight"] for t in member_tasks)
        done_weight = sum(t["weight"] for t in member_tasks if t["status"] == "Done")
        summary.append({
            "id": m["id"],
            "name": m["name"],
            "task_count": len(member_tasks),
            "total_weight": total_weight,
            "done_weight": done_weight,
            "overdue_count": 0,
            "status": "Balanced" if total_weight > 0 else "No Tasks",
        })
    return summary
