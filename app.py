from datetime import date
from flask import Flask, flash, redirect, render_template, request, url_for
import github_tracker
import models
import schedule_matcher
import task_manager

app = Flask(__name__)
app.secret_key = "anti-matil-hub-dev-key"
models.init_db()


def parse_github_input(owner_input, repo_input):
    for val in (owner_input, repo_input):
        if "github.com/" in val:
            part = val.split("github.com/")[1].strip().strip("/")
            segments = part.replace(".git", "").split("/")
            if len(segments) >= 2:
                return segments[0], segments[1]
    return owner_input.strip(), repo_input.strip()


@app.route("/")
def dashboard():
    project = models.get_project()
    members = models.get_members()
    tasks = models.get_tasks()

    github_stats, api_error = github_tracker.fetch_member_contributions(
        project["github_owner"], project["github_repo"], members
    )
    recent_commits = github_tracker.fetch_recent_commits(
        project["github_owner"], project["github_repo"], limit=5
    )
    workload_stats = task_manager.calculate_workload_summary(members, tasks)

    chart_labels = [m["name"] for m in members]
    commit_counts = [
        next((g["commit_count"] for g in github_stats if g["id"] == m["id"]), 0)
        for m in members
    ]
    task_weights = [
        next((w["total_weight"] for w in workload_stats if w["id"] == m["id"]), 0)
        for m in members
    ]

    try:
        days_left = (date.fromisoformat(project["deadline"]) - date.today()).days
    except ValueError:
        days_left = 0

    total_tasks = len(tasks)
    done_tasks = sum(1 for t in tasks if t["status"] == "Done")
    completion_pct = round((done_tasks / total_tasks) * 100) if total_tasks > 0 else 0
    at_risk_count = sum(1 for g in github_stats if "At Risk" in g["status"])

    kpis = {
        "days_left": days_left,
        "total_commits": sum(commit_counts),
        "completion_pct": completion_pct,
        "done_tasks": done_tasks,
        "total_tasks": total_tasks,
        "at_risk_count": at_risk_count,
    }

    return render_template(
        "dashboard.html",
        project=project,
        members=members,
        github_stats=github_stats,
        recent_commits=recent_commits,
        api_error=api_error,
        workload_stats=workload_stats,
        chart_labels=chart_labels,
        commit_counts=commit_counts,
        task_weights=task_weights,
        kpis=kpis,
    )


@app.route("/setup", methods=["POST"])
def setup():
    action = request.form.get("action")
    if action == "update_project":
        owner, repo = parse_github_input(
            request.form["github_owner"], request.form["github_repo"]
        )
        models.update_project(
            request.form["name"].strip(),
            owner,
            repo,
            request.form["deadline"],
        )
        flash(f"Project settings updated ({owner}/{repo}).", "success")
    elif action == "add_member":
        name = request.form["member_name"].strip()
        models.add_member(
            name,
            request.form["github_username"].strip().lstrip("@"),
            request.form["role"].strip(),
        )
        flash(f"Added team member: {name}.", "success")
    elif action == "delete_member":
        models.delete_member(int(request.form["member_id"]))
        flash("Team member removed.", "warning")
    return redirect(url_for("dashboard"))


@app.route("/tasks", methods=["GET", "POST"])
def tasks():
    if request.method == "POST":
        action = request.form.get("action")
        if action == "add":
            models.add_task(
                request.form["title"].strip(),
                int(request.form["assignee_id"]),
                int(request.form["weight"]),
                request.form["due_date"],
            )
            flash("New task added to the board.", "success")
        elif action == "status":
            models.update_task_status(
                int(request.form["task_id"]),
                request.form["status"],
            )
            flash(f"Task status updated to {request.form['status']}.", "info")
        elif action == "delete":
            models.delete_task(int(request.form["task_id"]))
            flash("Task deleted.", "warning")
        return redirect(url_for("tasks"))

    members = models.get_members()
    all_tasks = models.get_tasks()
    workload_stats = task_manager.calculate_workload_summary(members, all_tasks)

    total_tasks = len(all_tasks)
    done_tasks = sum(1 for t in all_tasks if t["status"] == "Done")
    completion_pct = round((done_tasks / total_tasks) * 100) if total_tasks > 0 else 0

    return render_template(
        "tasks.html",
        members=members,
        tasks=all_tasks,
        workload_stats=workload_stats,
        completion_pct=completion_pct,
        today_str=date.today().isoformat(),
    )


@app.route("/schedule", methods=["GET", "POST"])
def schedule():
    if request.method == "POST":
        member_id = int(request.form["member_id"])
        raw_slots = request.form.getlist("slots")
        parsed_slots = []
        for item in raw_slots:
            day, hour_str = item.split("-")
            parsed_slots.append((day, int(hour_str)))
        models.replace_member_availability(member_id, parsed_slots)
        flash("Availability schedule saved!", "success")
        return redirect(url_for("schedule"))

    members = models.get_members()
    availabilities = models.get_availabilities()
    best_slots = schedule_matcher.find_best_meeting_slots(members, availabilities)

    member_slots = {str(m["id"]): [] for m in members}
    for row in availabilities:
        mid = str(row["member_id"])
        if mid in member_slots:
            member_slots[mid].append(f"{row['day']}-{row['hour_slot']}")

    return render_template(
        "schedule.html",
        members=members,
        days=schedule_matcher.DAYS,
        hours=schedule_matcher.HOURS,
        best_slots=best_slots,
        member_slots=member_slots,
    )


if __name__ == "__main__":
    app.run(debug=True)
