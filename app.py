from datetime import date, datetime
import os
import smtplib
from email.message import EmailMessage
from urllib.parse import quote
from flask import Flask, flash, redirect, render_template, request, url_for
import github_tracker
import models
import schedule_matcher
import task_manager

app = Flask(__name__)
app.secret_key = "anti-matil-hub-dev-key"
models.init_db()

LAST_REMINDER_SENT = {}  # Cooldown tracker: member_id -> timestamp


def parse_github_input(owner_input, repo_input):
    for val in (owner_input, repo_input):
        if "github.com/" in val:
            part = val.split("github.com/")[1].strip().strip("/")
            segments = part.replace(".git", "").split("/")
            if len(segments) >= 2:
                return segments[0], segments[1]
    return owner_input.strip(), repo_input.strip()


def normalize_phone(raw_phone):
    digits = "".join(ch for ch in (raw_phone or "") if ch.isdigit())
    if digits.startswith("0"):
        digits = "62" + digits[1:]
    return digits


def build_member_reminders(members, tasks, project_name):
    reminders = {}
    for m in members:
        mid = m["id"]
        pending = [t for t in tasks if t.get("assignee_id") == mid and t.get("status") != "Done"]
        if pending:
            lines = "\n".join(
                f"- {t['title']} (Weight: {t['weight']} pts, Due: {t['due_date']})"
                for t in pending
            )
            msg = (
                f"Halo {m['name']}, reminder jobdesk untuk project '{project_name}':\n"
                f"{lines}\n\nMohon segera di-update progresnya di Anti-Matil Hub ya!"
            )
        else:
            msg = f"Halo {m['name']}, semua jobdesk kamu di project '{project_name}' sudah beres. Mantap!"

        phone_clean = normalize_phone(m.get("phone"))
        wa_url = f"https://wa.me/{phone_clean}?text={quote(msg)}" if phone_clean else ""
        mailto_url = (
            f"mailto:{m['email']}?subject={quote('Reminder Jobdesk: ' + project_name)}&body={quote(msg)}"
            if m.get("email")
            else ""
        )
        reminders[mid] = {
            "pending_count": len(pending),
            "message": msg,
            "wa_url": wa_url,
            "mailto_url": mailto_url,
            "has_email": bool(m.get("email")),
            "has_phone": bool(phone_clean),
        }
    return reminders


@app.route("/")
def dashboard():
    project = models.get_project()
    members = models.get_members()
    tasks = models.get_tasks()
    is_github_project = (project.get("project_type") or "github") == "github"

    workload_stats = task_manager.calculate_workload_summary(members, tasks)
    workload_by_id = {w["id"]: w for w in workload_stats}

    if is_github_project:
        github_stats, api_error = github_tracker.fetch_member_contributions(
            project["github_owner"], project["github_repo"], members
        )
        recent_commits = github_tracker.fetch_recent_commits(
            project["github_owner"], project["github_repo"], limit=5
        )
    else:
        api_error = None
        recent_commits = []
        github_stats = []
        for m in members:
            w = workload_by_id.get(m["id"], {})
            t_count = w.get("task_count", 0)
            d_count = w.get("done_count", 0)
            o_count = w.get("overdue_count", 0)
            pct = round((d_count / t_count) * 100, 1) if t_count > 0 else 0.0

            if t_count == 0:
                status = "At Risk (No Tasks)"
            elif o_count > 0:
                status = f"At Risk ({o_count} Overdue)"
            else:
                status = "Active"

            github_stats.append({
                "id": m["id"],
                "name": m["name"],
                "role": m.get("role", ""),
                "github_username": m.get("github_username", ""),
                "email": m.get("email", ""),
                "phone": m.get("phone", ""),
                "commit_count": d_count,
                "percentage": pct,
                "status": status,
            })

    chart_labels = [m["name"] for m in members]
    primary_series = [
        next((g["commit_count"] for g in github_stats if g["id"] == m["id"]), 0)
        if is_github_project
        else workload_by_id.get(m["id"], {}).get("completed_weight", 0)
        for m in members
    ]
    task_weights = [
        workload_by_id.get(m["id"], {}).get("total_weight", 0)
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
        "total_commits": sum(primary_series),
        "completion_pct": completion_pct,
        "done_tasks": done_tasks,
        "total_tasks": total_tasks,
        "at_risk_count": at_risk_count,
    }

    reminders = build_member_reminders(members, tasks, project["name"])

    return render_template(
        "dashboard.html",
        project=project,
        is_github_project=is_github_project,
        members=members,
        github_stats=github_stats,
        recent_commits=recent_commits,
        api_error=api_error,
        workload_stats=workload_stats,
        chart_labels=chart_labels,
        commit_counts=primary_series,
        task_weights=task_weights,
        kpis=kpis,
        reminders=reminders,
    )


@app.route("/remind/<int:member_id>", methods=["POST"])
def remind_member(member_id):
    now_ts = datetime.now().timestamp()
    last_ts = LAST_REMINDER_SENT.get(member_id, 0)
    if now_ts - last_ts < 60:
        flash("Cooldown active: wait 60 seconds before sending another email reminder to this member.", "warning")
        return redirect(request.referrer or url_for("dashboard"))

    project = models.get_project()
    members = models.get_members()
    member = next((m for m in members if m["id"] == member_id), None)
    if not member or not member.get("email"):
        flash("Member does not have an email address saved.", "danger")
        return redirect(request.referrer or url_for("dashboard"))

    tasks = models.get_tasks()
    reminders = build_member_reminders(members, tasks, project["name"])
    body = reminders[member_id]["message"]

    smtp_user = os.environ.get("SMTP_EMAIL")
    smtp_pass = os.environ.get("SMTP_PASSWORD")

    if not smtp_user or not smtp_pass:
        flash(
            f"SMTP not configured in terminal (set SMTP_EMAIL & SMTP_PASSWORD). Use the Mail App or WhatsApp button for {member['name']}.",
            "info",
        )
        return redirect(request.referrer or url_for("dashboard"))

    try:
        msg = EmailMessage()
        msg["Subject"] = f"[Anti-Matil Hub] Jobdesk Reminder - {project['name']}"
        msg["From"] = smtp_user
        msg["To"] = member["email"]
        msg.set_content(body)

        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=10) as server:
            server.login(smtp_user, smtp_pass)
            server.send_message(msg)

        LAST_REMINDER_SENT[member_id] = now_ts
        flash(f"Reminder email sent to {member['name']} ({member['email']})!", "success")
    except Exception as exc:
        flash(f"Failed to send SMTP email: {exc}", "danger")

    return redirect(request.referrer or url_for("dashboard"))


@app.route("/setup", methods=["POST"])
def setup():
    action = request.form.get("action")
    if action == "update_project":
        project_type = request.form.get("project_type", "github")
        owner, repo = parse_github_input(
            request.form.get("github_owner", ""), request.form.get("github_repo", "")
        )
        models.update_project(
            request.form["name"].strip(),
            owner,
            repo,
            request.form["deadline"],
            project_type,
        )
        flash("Project settings updated.", "success")
    elif action == "add_member":
        name = request.form["member_name"].strip()
        models.add_member(
            name,
            request.form.get("github_username", "").strip().lstrip("@"),
            request.form["role"].strip(),
            request.form.get("email", "").strip(),
            request.form.get("phone", "").strip(),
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

    project = models.get_project()
    members = models.get_members()
    all_tasks = models.get_tasks()
    workload_stats = task_manager.calculate_workload_summary(members, all_tasks)
    reminders = build_member_reminders(members, all_tasks, project["name"])

    total_tasks = len(all_tasks)
    done_tasks = sum(1 for t in all_tasks if t["status"] == "Done")
    completion_pct = round((done_tasks / total_tasks) * 100) if total_tasks > 0 else 0

    return render_template(
        "tasks.html",
        members=members,
        tasks=all_tasks,
        workload_stats=workload_stats,
        reminders=reminders,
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
