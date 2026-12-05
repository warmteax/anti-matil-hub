from datetime import date, datetime
import json
import os
import smtplib
from email.message import EmailMessage
from urllib.parse import quote
from flask import Flask, Response, flash, redirect, render_template, request, session, url_for
import github_tracker
import models
import schedule_matcher
import task_manager

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "anti-matil-hub-dev-key")
models.init_db()

LAST_REMINDER_SENT = {}


def get_effective_pin(project):
    return ((project or {}).get("team_pin") or os.environ.get("TEAM_PIN") or "").strip()


def is_team_unlocked(project):
    pin = get_effective_pin(project)
    return (not pin) or (session.get("unlocked_pin") == pin)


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
        reminders[mid] = {
            "pending_count": len(pending),
            "message": msg,
            "wa_url": wa_url,
            "has_email": bool(m.get("email")),
            "has_phone": bool(phone_clean),
        }
    return reminders


@app.route("/unlock", methods=["POST"])
def unlock():
    project = models.get_project()
    pin = get_effective_pin(project)
    entered = request.form.get("pin", "").strip()
    if pin and entered == pin:
        session["unlocked_pin"] = pin
        flash("Team workspace unlocked for this session.", "success")
    else:
        flash("Incorrect Team PIN.", "danger")
    return redirect(request.referrer or url_for("dashboard"))


@app.route("/lock", methods=["POST"])
def lock():
    session.pop("unlocked_pin", None)
    flash("Workspace locked (read-only mode).", "info")
    return redirect(request.referrer or url_for("dashboard"))


@app.route("/")
def dashboard():
    project = models.get_project()
    members = models.get_members()
    tasks = models.get_tasks()
    is_github_project = (project.get("project_type") or "github") == "github"
    pin_enabled = bool(get_effective_pin(project))
    unlocked = is_team_unlocked(project)

    workload_stats = task_manager.calculate_workload_summary(members, tasks)
    workload_by_id = {w["id"]: w for w in workload_stats}
    total_completed_weight = sum(w.get("completed_weight", 0) for w in workload_stats)

    if is_github_project:
        raw_github, api_error = github_tracker.fetch_member_contributions(
            project["github_owner"], project["github_repo"], members
        )
        recent_commits = github_tracker.fetch_recent_commits(
            project["github_owner"], project["github_repo"], limit=5
        )
    else:
        api_error = None
        recent_commits = []
        raw_github = [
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

    total_commits = sum(g["commit_count"] for g in raw_github)
    team_stats = []

    for g in raw_github:
        mid = g["id"]
        w = workload_by_id.get(mid, {})
        t_count = w.get("task_count", 0)
        d_count = w.get("done_count", 0)
        o_count = w.get("overdue_count", 0)
        c_weight = w.get("completed_weight", 0)

        task_share = round((c_weight / total_completed_weight) * 100, 1) if total_completed_weight > 0 else 0.0
        commit_share = g["commit_share"]

        if is_github_project:
            if total_commits > 0 and total_completed_weight > 0:
                fairness_score = round(0.5 * commit_share + 0.5 * task_share, 1)
            elif total_commits > 0:
                fairness_score = commit_share
            else:
                fairness_score = task_share

            if g["commit_count"] == 0 and d_count == 0 and t_count == 0:
                status = "At Risk (Inactive)"
            elif g["commit_count"] == 0 and d_count == 0:
                status = "At Risk (0 Commits & 0 Done)"
            elif o_count > 0:
                status = f"At Risk ({o_count} Overdue)"
            elif g["commit_count"] == 0 and d_count > 0:
                status = "Active (Task-Focused)"
            elif g["idle_days"] is not None and g["idle_days"] > 3 and d_count == 0:
                status = f"At Risk ({g['idle_days']}d Idle)"
            else:
                status = "Active"
        else:
            fairness_score = task_share
            if t_count == 0:
                status = "At Risk (No Tasks)"
            elif o_count > 0:
                status = f"At Risk ({o_count} Overdue)"
            else:
                status = "Active"

        team_stats.append({
            **g,
            "done_count": d_count,
            "completed_weight": c_weight,
            "fairness_score": fairness_score,
            "status": status,
        })

    chart_labels = [m["name"] for m in members]
    primary_series = [
        next((g["commit_count"] for g in team_stats if g["id"] == m["id"]), 0)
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
    at_risk_count = sum(1 for g in team_stats if "At Risk" in g["status"])

    kpis = {
        "days_left": days_left,
        "total_commits": sum(primary_series),
        "completion_pct": completion_pct,
        "done_tasks": done_tasks,
        "total_tasks": total_tasks,
        "at_risk_count": at_risk_count,
    }

    reminders = build_member_reminders(members, tasks, project["name"])
    activities = models.get_recent_activities(limit=6)

    return render_template(
        "dashboard.html",
        project=project,
        is_github_project=is_github_project,
        pin_enabled=pin_enabled,
        unlocked=unlocked,
        members=members,
        github_stats=team_stats,
        recent_commits=recent_commits,
        activities=activities,
        api_error=api_error,
        workload_stats=workload_stats,
        chart_labels=chart_labels,
        commit_counts=primary_series,
        task_weights=task_weights,
        kpis=kpis,
        reminders=reminders,
    )


@app.route("/export/json")
def export_json():
    project = models.get_project()
    members = models.get_members()
    tasks = models.get_tasks()
    availabilities = models.get_availabilities()
    payload = {
        "exported_at": datetime.now().isoformat(),
        "project": {k: v for k, v in project.items() if k != "team_pin"},
        "members": members,
        "tasks": tasks,
        "availabilities": availabilities,
    }
    filename = f"anti-matil-backup-{date.today().isoformat()}.json"
    return Response(
        json.dumps(payload, indent=2),
        mimetype="application/json",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@app.route("/remind/<int:member_id>", methods=["POST"])
def remind_member(member_id):
    project = models.get_project()
    if not is_team_unlocked(project):
        flash("Workspace is locked. Enter the Team PIN first.", "warning")
        return redirect(request.referrer or url_for("dashboard"))

    now_ts = datetime.now().timestamp()
    last_ts = LAST_REMINDER_SENT.get(member_id, 0)
    if now_ts - last_ts < 60:
        flash("Cooldown active: wait 60 seconds before sending another email reminder.", "warning")
        return redirect(request.referrer or url_for("dashboard"))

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
            f"SMTP not configured (set SMTP_EMAIL & SMTP_PASSWORD). Use the WhatsApp button for {member['name']}.",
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
        models.log_activity(f"Sent email reminder to {member['name']}")
        flash(f"Reminder email sent to {member['name']} ({member['email']})!", "success")
    except Exception as exc:
        flash(f"Failed to send SMTP email: {exc}", "danger")

    return redirect(request.referrer or url_for("dashboard"))


@app.route("/setup", methods=["POST"])
def setup():
    project = models.get_project()
    if not is_team_unlocked(project):
        flash("Workspace is locked. Enter the Team PIN first to edit settings or members.", "warning")
        return redirect(url_for("dashboard"))

    action = request.form.get("action")
    if action == "update_project":
        project_type = request.form.get("project_type", "github")
        owner, repo = parse_github_input(
            request.form.get("github_owner", ""), request.form.get("github_repo", "")
        )
        new_pin = request.form.get("team_pin", "").strip()
        models.update_project(
            request.form["name"].strip(),
            owner,
            repo,
            request.form["deadline"],
            project_type,
            new_pin,
        )
        if new_pin:
            session["unlocked_pin"] = new_pin
        else:
            session.pop("unlocked_pin", None)
        models.log_activity("Updated project configuration")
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
        models.log_activity(f"Added team member: {name}")
        flash(f"Added team member: {name}.", "success")
    elif action == "edit_member":
        member_id = int(request.form["member_id"])
        name = request.form["member_name"].strip()
        models.update_member(
            member_id,
            name,
            request.form.get("github_username", "").strip().lstrip("@"),
            request.form["role"].strip(),
            request.form.get("email", "").strip(),
            request.form.get("phone", "").strip(),
        )
        models.log_activity(f"Updated profile for {name}")
        flash(f"Updated team member: {name}.", "success")
    elif action == "delete_member":
        models.delete_member(int(request.form["member_id"]))
        models.log_activity("Removed a team member")
        flash("Team member removed.", "warning")
    return redirect(url_for("dashboard"))


@app.route("/tasks", methods=["GET", "POST"])
def tasks():
    project = models.get_project()
    unlocked = is_team_unlocked(project)

    if request.method == "POST":
        if not unlocked:
            flash("Workspace is locked. Enter the Team PIN on Dashboard first.", "warning")
            return redirect(url_for("tasks"))

        action = request.form.get("action")
        if action == "add":
            title = request.form["title"].strip()
            models.add_task(
                title,
                int(request.form["assignee_id"]),
                int(request.form["weight"]),
                request.form["due_date"],
            )
            models.log_activity(f"Created task: '{title}'")
            flash("New task added to the board.", "success")
        elif action == "edit":
            title = request.form["title"].strip()
            models.update_task(
                int(request.form["task_id"]),
                title,
                int(request.form["assignee_id"]),
                int(request.form["weight"]),
                request.form["due_date"],
            )
            models.log_activity(f"Edited task: '{title}'")
            flash("Task updated.", "success")
        elif action == "status":
            st = request.form["status"]
            models.update_task_status(int(request.form["task_id"]), st)
            models.log_activity(f"Marked a task as {st}")
            flash(f"Task status updated to {st}.", "info")
        elif action == "delete":
            models.delete_task(int(request.form["task_id"]))
            models.log_activity("Deleted a task")
            flash("Task deleted.", "warning")
        return redirect(url_for("tasks"))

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
        unlocked=unlocked,
        pin_enabled=bool(get_effective_pin(project)),
    )


@app.route("/schedule", methods=["GET", "POST"])
def schedule():
    project = models.get_project()
    unlocked = is_team_unlocked(project)
    members = models.get_members()

    if request.method == "POST":
        if not unlocked:
            flash("Workspace is locked. Enter the Team PIN on Dashboard first.", "warning")
            return redirect(url_for("schedule"))

        member_id = int(request.form["member_id"])
        raw_slots = request.form.getlist("slots")
        parsed_slots = []
        for item in raw_slots:
            day, hour_str = item.split("-")
            parsed_slots.append((day, int(hour_str)))
        models.replace_member_availability(member_id, parsed_slots)
        member_name = next((m["name"] for m in members if m["id"] == member_id), "Member")
        models.log_activity(f"{member_name} updated free schedule ({len(parsed_slots)} slots)")
        flash("Availability schedule saved!", "success")
        return redirect(url_for("schedule"))

    availabilities = models.get_availabilities()
    best_slots = schedule_matcher.find_best_meeting_slots(members, availabilities)

    guest_emails = ",".join(m["email"] for m in members if m.get("email"))
    for s in best_slots[:12]:
        wa_text = (
            f"Halo tim *{project['name']}*! Jadwal rapat paling cocok: "
            f"*{s['day']} ({s['time_label']})* ({s['count']}/{s['total']} anggota bisa: "
            f"{', '.join(s['available_members'])})."
        )
        gcal_title = quote(f"Team Sync: {project['name']}")
        gcal_details = quote(
            f"Matched via Anti-Matil Hub ({s['day']} {s['time_label']}).\n"
            f"Available: {', '.join(s['available_members'])}"
        )
        s["wa_invite_text"] = wa_text
        s["gcal_url"] = (
            f"https://calendar.google.com/calendar/render?action=TEMPLATE"
            f"&text={gcal_title}&details={gcal_details}"
            + (f"&add={quote(guest_emails)}" if guest_emails else "")
        )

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
        unlocked=unlocked,
        pin_enabled=bool(get_effective_pin(project)),
    )


if __name__ == "__main__":
    app.run(debug=True)
