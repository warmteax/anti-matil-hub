from flask import Flask, render_template, request, redirect, url_for
import models
import github_tracker
import schedule_matcher
import task_manager

app = Flask(__name__)
models.init_db()


@app.route("/")
def dashboard():
    project = models.get_project()
    members = models.get_members()
    tasks = models.get_tasks()

    github_stats, api_error = github_tracker.fetch_member_contributions(
        project["github_owner"], project["github_repo"], members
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

    return render_template(
        "dashboard.html",
        project=project,
        members=members,
        github_stats=github_stats,
        api_error=api_error,
        workload_stats=workload_stats,
        chart_labels=chart_labels,
        commit_counts=commit_counts,
        task_weights=task_weights,
    )


@app.route("/setup", methods=["POST"])
def setup():
    action = request.form.get("action")
    if action == "update_project":
        models.update_project(
            request.form["name"],
            request.form["github_owner"].strip(),
            request.form["github_repo"].strip(),
            request.form["deadline"],
        )
    elif action == "add_member":
        models.add_member(
            request.form["member_name"].strip(),
            request.form["github_username"].strip(),
            request.form["role"].strip(),
        )
    return redirect(url_for("dashboard"))


@app.route("/tasks", methods=["GET", "POST"])
def tasks():
    if request.method == "POST":
        action = request.form.get("action")
        if action == "add":
            models.add_task(
                request.form["title"],
                int(request.form["assignee_id"]),
                int(request.form["weight"]),
                request.form["due_date"],
            )
        elif action == "status":
            models.update_task_status(
                int(request.form["task_id"]),
                request.form["status"],
            )
        return redirect(url_for("tasks"))

    members = models.get_members()
    all_tasks = models.get_tasks()
    workload_stats = task_manager.calculate_workload_summary(members, all_tasks)
    return render_template(
        "tasks.html",
        members=members,
        tasks=all_tasks,
        workload_stats=workload_stats,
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
        return redirect(url_for("schedule"))

    members = models.get_members()
    availabilities = models.get_availabilities()
    best_slots = schedule_matcher.find_best_meeting_slots(members, availabilities)
    return render_template(
        "schedule.html",
        members=members,
        days=schedule_matcher.DAYS,
        hours=schedule_matcher.HOURS,
        best_slots=best_slots,
    )


if __name__ == "__main__":
    app.run(debug=True)
