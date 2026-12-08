from datetime import date, datetime, timedelta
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
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "anti-matil-hub-secret-2026")
models.init_db()

LAST_REMINDER_SENT = {}


def get_active_project():
    code = session.get("room_code")
    if not code:
        return None
    project = models.get_room_by_code(code)
    if not project:
        session.pop("room_code", None)
    return project


def get_current_user_name(project):
    if not project:
        return ""
    users_map = session.get("room_users") or {}
    return (users_map.get(str(project["id"])) or "").strip()


def is_current_user_leader(project):
    if not project:
        return False
    leader_map = session.get("leader_rooms") or {}
    if leader_map.get(str(project["id"])):
        return True
    uname = get_current_user_name(project).lower()
    lname = (project.get("leader_name") or "").strip().lower()
    return bool(uname and lname and uname == lname)


def get_effective_pin(project):
    return ((project or {}).get("team_pin") or os.environ.get("TEAM_PIN") or "").strip()


def is_team_unlocked(project):
    pin = get_effective_pin(project)
    if not pin:
        return True
    unlocked_map = session.get("unlocked_rooms") or {}
    return unlocked_map.get(str(project["id"])) == pin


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


def build_gcal_and_meet_links(project, label, gcal_dates, attendees_str, tier):
    leader_email = (project.get("leader_email") or "").strip()
    members = models.get_members(project["id"])
    guest_emails = ",".join(m["email"] for m in members if m.get("email"))
    meet_part = f"\nGoogle Meet: {project['meet_link']}" if project.get("meet_link") else ""

    wa_text = (
        f"Halo tim *{project['name']}*! Jadwal rapat berikutnya ({tier}): "
        f"*{label}* (Peserta: {attendees_str}).{meet_part}"
    )
    gcal_title = quote(f"Team Sync: {project['name']}")
    gcal_details = quote(
        f"Confirmed via Anti-Matil Hub ({tier}).\n"
        f"Host Leader: {leader_email or 'Team Leader'}\n"
        f"Participants: {attendees_str}"
    )
    auth_param = f"&authuser={quote(leader_email)}" if leader_email else ""
    add_param = f"&add={quote(guest_emails)}" if guest_emails else ""
    gcal_url = (
        f"https://calendar.google.com/calendar/render?action=TEMPLATE"
        f"&text={gcal_title}&dates={gcal_dates}&details={gcal_details}"
        f"{auth_param}{add_param}"
    )
    instant_meet_url = (
        f"https://meet.google.com/new?authuser={quote(leader_email)}"
        if leader_email
        else "https://meet.google.com/new"
    )
    return wa_text, gcal_url, instant_meet_url


@app.context_processor
def inject_room_context():
    project = get_active_project()
    formatted_code = models.format_room_code(project["room_code"]) if project else ""
    return {
        "active_project": project,
        "formatted_room_code": formatted_code,
        "current_user_name": get_current_user_name(project),
        "is_leader": is_current_user_leader(project),
    }


@app.route("/")
def landing():
    active_project = get_active_project()
    return render_template(
        "landing.html",
        active_project=active_project,
        today_str=date.today().isoformat(),
    )


@app.route("/room/create", methods=["POST"])
def create_room():
    name = request.form.get("name", "").strip()
    leader_name = request.form.get("leader_name", "").strip()
    leader_email = request.form.get("leader_email", "").strip()
    deadline = request.form.get("deadline", "").strip()
    project_type = request.form.get("project_type", "github")
    owner, repo = parse_github_input(
        request.form.get("github_owner", ""), request.form.get("github_repo", "")
    )
    team_pin = request.form.get("team_pin", "").strip()

    if not name or not leader_name or not leader_email or not deadline:
        flash("Project title, leader name, leader email, and deadline are required.", "danger")
        return redirect(url_for("landing"))

    project = models.create_room(
        name=name,
        leader_name=leader_name,
        leader_email=leader_email,
        deadline=deadline,
        project_type=project_type,
        github_owner=owner,
        github_repo=repo,
        team_pin=team_pin,
    )
    pid_str = str(project["id"])
    session["room_code"] = project["room_code"]

    users_map = session.get("room_users") or {}
    users_map[pid_str] = leader_name
    session["room_users"] = users_map

    leader_map = session.get("leader_rooms") or {}
    leader_map[pid_str] = True
    session["leader_rooms"] = leader_map

    if team_pin:
        unlocked_map = session.get("unlocked_rooms") or {}
        unlocked_map[pid_str] = team_pin
        session["unlocked_rooms"] = unlocked_map

    models.log_activity(
        project["id"],
        f"Room created by {leader_name} ({leader_email}) • expires {project['expires_at']}",
    )
    flash(
        f"Room created! Share code {models.format_room_code(project['room_code'])} with your teammates.",
        "success",
    )
    return redirect(url_for("dashboard"))



@app.route("/room/demo", methods=["POST"])
def create_demo_room():
    today = date.today()
    deadline_str = (today + timedelta(days=10)).isoformat()
    project = models.create_room(
        name="DDP1 Group 4 - Anti-Matil Demo",
        leader_name="Albert (Leader)",
        leader_email="leader.demo@ui.ac.id",
        deadline=deadline_str,
        project_type="general",
        github_owner="",
        github_repo="",
        team_pin="",
    )
    pid = project["id"]
    pid_str = str(pid)

    # Leader was auto-added as first member; add 3 realistic teammates
    members = models.get_members(pid)
    leader_id = members[0]["id"]
    models.update_member(pid, leader_id, "Albert (Leader)", "", "Backend & Architecture", "leader.demo@ui.ac.id", "08120000001")
    models.add_member(pid, "Raya Mecca", "", "Frontend & UI/UX", "raya@ui.ac.id", "08120000002")
    models.add_member(pid, "Nadia Putri", "", "Database & API", "nadia@ui.ac.id", "08120000003")
    models.add_member(pid, "Bima Pratama", "", "QA & Documentation", "bima@ui.ac.id", "08120000004")

    all_members = models.get_members(pid)
    m_by_name = {m["name"]: m["id"] for m in all_members}
    raya_id = m_by_name["Raya Mecca"]
    nadia_id = m_by_name["Nadia Putri"]
    bima_id = m_by_name["Bima Pratama"]

    # Add interconnected tasks (Done, In Progress, Todo, and Overdue to showcase At-Risk detection)
    models.add_task(pid, "Design ERD & SQLite Schema", leader_id, 4, (today + timedelta(days=2)).isoformat())
    models.add_task(pid, "Build Responsive Dashboard UI", raya_id, 4, (today + timedelta(days=3)).isoformat())
    models.add_task(pid, "Implement Schedule Quorum Matcher", nadia_id, 5, (today + timedelta(days=4)).isoformat())
    models.add_task(pid, "Write Unit Tests & User Guide", bima_id, 3, (today - timedelta(days=1)).isoformat())

    tasks = models.get_tasks(pid)
    for t in tasks:
        if t["assignee_id"] in (leader_id, raya_id):
            models.update_task_status(pid, t["id"], "Done")
        elif t["assignee_id"] == nadia_id:
            models.update_task_status(pid, t["id"], "In Progress")

    # Add overlapping 2-week availability votes so Schedule & Meet shows an instant 100% Unanimous match
    two_weeks = schedule_matcher.build_two_week_days()
    target_day_1 = two_weeks[2]["date_iso"]
    target_day_2 = two_weeks[8]["date_iso"]
    models.replace_member_availability(pid, leader_id, [(target_day_1, 19), (target_day_1, 20), (target_day_2, 19)])
    models.replace_member_availability(pid, raya_id, [(target_day_1, 19), (target_day_1, 20), (target_day_2, 19)])
    models.replace_member_availability(pid, nadia_id, [(target_day_1, 19), (target_day_2, 19)])
    models.replace_member_availability(pid, bima_id, [(target_day_1, 19), (target_day_2, 20)])

    models.log_activity(pid, "Initialized interactive demo workspace with sample team & tasks")

    session["room_code"] = project["room_code"]
    users_map = session.get("room_users") or {}
    users_map[pid_str] = "Albert (Leader)"
    session["room_users"] = users_map

    leader_map = session.get("leader_rooms") or {}
    leader_map[pid_str] = True
    session["leader_rooms"] = leader_map

    flash(
        f"Demo room ready ({models.format_room_code(project['room_code'])})! Explore Dashboard, Task Board, and Schedule & Meet.",
        "success",
    )
    return redirect(url_for("dashboard"))


@app.route("/room/join", methods=["POST"])
def join_room_post():
    raw = (
        request.form.get("room_code")
        or f"{request.form.get('code1', '')}{request.form.get('code2', '')}{request.form.get('code3', '')}"
    )
    return redirect(url_for("join_room_code", code=raw))


@app.route("/join/<code>", methods=["GET", "POST"])
def join_room_code(code):
    project = models.get_room_by_code(code)
    if not project:
        flash("Room code not found or this session has expired (past Deadline + 14 days).", "danger")
        return redirect(url_for("landing"))

    pid = project["id"]
    pid_str = str(pid)

    if request.method == "POST":
        entered_name = request.form.get("member_name", "").strip()
        if not entered_name:
            flash("Please enter your name before joining the room.", "warning")
            return redirect(url_for("join_room_code", code=project["room_code"]))

        member, created = models.get_or_create_member_by_name(pid, entered_name)
        session["room_code"] = project["room_code"]

        users_map = session.get("room_users") or {}
        users_map[pid_str] = member["name"]
        session["room_users"] = users_map

        lname = (project.get("leader_name") or "").strip().lower()
        if lname and member["name"].strip().lower() == lname:
            leader_map = session.get("leader_rooms") or {}
            leader_map[pid_str] = True
            session["leader_rooms"] = leader_map

        if created:
            models.log_activity(pid, f"{member['name']} joined the room")
        flash(f"Welcome, {member['name']}! Entered room {project['name']}.", "success")
        return redirect(url_for("dashboard"))

    # If user already registered their name in this room and didn't request name switch, enter directly
    existing_name = (session.get("room_users") or {}).get(pid_str)
    if existing_name and not request.args.get("switch_name"):
        session["room_code"] = project["room_code"]
        return redirect(url_for("dashboard"))

    members = models.get_members(pid)
    return render_template(
        "join_room.html",
        project=project,
        formatted_code=models.format_room_code(project["room_code"]),
        existing_members=members,
        prefill_name=existing_name or "",
    )


@app.route("/room/verify-leader", methods=["POST"])
def verify_leader():
    project = get_active_project()
    if not project:
        return redirect(url_for("landing"))
    entered_email = request.form.get("leader_email", "").strip().lower()
    actual_email = (project.get("leader_email") or "").strip().lower()
    if actual_email and entered_email == actual_email:
        leader_map = session.get("leader_rooms") or {}
        leader_map[str(project["id"])] = True
        session["leader_rooms"] = leader_map
        flash("Leader status verified for this session.", "success")
    else:
        flash("Email does not match the registered Team Leader email.", "danger")
    return redirect(request.referrer or url_for("dashboard"))


@app.route("/room/close", methods=["POST"])
def close_room():
    project = get_active_project()
    if not project:
        return redirect(url_for("landing"))

    confirm_email = request.form.get("confirm_leader_email", "").strip().lower()
    confirm_code = "".join(ch for ch in request.form.get("confirm_room_code", "") if ch.isdigit())
    check_1 = request.form.get("confirm_check_1")
    check_2 = request.form.get("confirm_check_2")
    reason = request.form.get("close_reason", "").strip()

    actual_email = (project.get("leader_email") or "").strip().lower()
    if not actual_email or confirm_email != actual_email:
        flash("Room closure aborted: Leader email did not match.", "danger")
        return redirect(url_for("dashboard"))

    if confirm_code != project["room_code"]:
        flash("Room closure aborted: 9-digit Room Code did not match.", "danger")
        return redirect(url_for("dashboard"))

    if check_1 != "yes" or check_2 != "yes" or not reason:
        flash("Room closure aborted: Please answer all confirmation questions.", "warning")
        return redirect(url_for("dashboard"))

    pid_str = str(project["id"])
    models.delete_room(project["id"])
    session.pop("room_code", None)
    for key in ("room_users", "leader_rooms", "unlocked_rooms"):
        d = session.get(key) or {}
        d.pop(pid_str, None)
        session[key] = d

    flash(f"Room '{project['name']}' has been permanently closed.", "info")
    return redirect(url_for("landing"))


@app.route("/room/leave")
def leave_room():
    session.pop("room_code", None)
    return redirect(url_for("landing"))


@app.route("/unlock", methods=["POST"])
def unlock():
    project = get_active_project()
    if not project:
        return redirect(url_for("landing"))
    pin = get_effective_pin(project)
    entered = request.form.get("pin", "").strip()
    if pin and entered == pin:
        unlocked_map = session.get("unlocked_rooms") or {}
        unlocked_map[str(project["id"])] = pin
        session["unlocked_rooms"] = unlocked_map
        flash("Team workspace unlocked for this session.", "success")
    else:
        flash("Incorrect Team PIN.", "danger")
    return redirect(request.referrer or url_for("dashboard"))


@app.route("/lock", methods=["POST"])
def lock():
    project = get_active_project()
    if project:
        unlocked_map = session.get("unlocked_rooms") or {}
        unlocked_map.pop(str(project["id"]), None)
        session["unlocked_rooms"] = unlocked_map
        flash("Workspace locked (read-only mode).", "info")
    return redirect(request.referrer or url_for("dashboard"))


@app.route("/dashboard")
def dashboard():
    project = get_active_project()
    if not project:
        return redirect(url_for("landing"))
    if not get_current_user_name(project):
        return redirect(url_for("join_room_code", code=project["room_code"]))

    pid = project["id"]
    members = models.get_members(pid)
    tasks = models.get_tasks(pid)
    availabilities = models.get_availabilities(pid)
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

    vote_summary = schedule_matcher.evaluate_meeting_vote(members, availabilities)
    reminders = build_member_reminders(members, tasks, project["name"])
    activities = models.get_recent_activities(pid, limit=6)
    join_url = url_for("join_room_code", code=project["room_code"], _external=True)

    return render_template(
        "dashboard.html",
        project=project,
        join_url=join_url,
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
        vote_summary=vote_summary,
        reminders=reminders,
    )


@app.route("/export/json")
def export_json():
    project = get_active_project()
    if not project:
        return redirect(url_for("landing"))
    pid = project["id"]
    payload = {
        "exported_at": datetime.now().isoformat(),
        "project": {k: v for k, v in project.items() if k != "team_pin"},
        "members": models.get_members(pid),
        "tasks": models.get_tasks(pid),
        "availabilities": models.get_availabilities(pid),
    }
    filename = f"anti-matil-{project['room_code']}-{date.today().isoformat()}.json"
    return Response(
        json.dumps(payload, indent=2),
        mimetype="application/json",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@app.route("/remind/<int:member_id>", methods=["POST"])
def remind_member(member_id):
    project = get_active_project()
    if not project:
        return redirect(url_for("landing"))
    if not is_team_unlocked(project):
        flash("Workspace is locked. Enter the Team PIN first.", "warning")
        return redirect(request.referrer or url_for("dashboard"))

    pid = project["id"]
    now_ts = datetime.now().timestamp()
    last_ts = LAST_REMINDER_SENT.get((pid, member_id), 0)
    if now_ts - last_ts < 60:
        flash("Cooldown active: wait 60 seconds before sending another email reminder.", "warning")
        return redirect(request.referrer or url_for("dashboard"))

    members = models.get_members(pid)
    member = next((m for m in members if m["id"] == member_id), None)
    if not member or not member.get("email"):
        flash("Member does not have an email address saved.", "danger")
        return redirect(request.referrer or url_for("dashboard"))

    tasks = models.get_tasks(pid)
    reminders = build_member_reminders(members, tasks, project["name"])
    body = reminders[member_id]["message"]

    smtp_user = os.environ.get("SMTP_EMAIL")
    smtp_pass = os.environ.get("SMTP_PASSWORD")

    if not smtp_user or not smtp_pass:
        flash(
            f"SMTP not configured on server. Use the WhatsApp button to nudge {member['name']}.",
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

        LAST_REMINDER_SENT[(pid, member_id)] = now_ts
        models.log_activity(pid, f"Sent email reminder to {member['name']}")
        flash(f"Reminder email sent to {member['name']} ({member['email']})!", "success")
    except Exception as exc:
        flash(f"Failed to send SMTP email: {exc}", "danger")

    return redirect(request.referrer or url_for("dashboard"))


@app.route("/setup", methods=["POST"])
def setup():
    project = get_active_project()
    if not project:
        return redirect(url_for("landing"))
    if not is_team_unlocked(project):
        flash("Workspace is locked. Enter the Team PIN first to edit settings or members.", "warning")
        return redirect(url_for("dashboard"))

    pid = project["id"]
    action = request.form.get("action")
    if action == "update_project":
        project_type = request.form.get("project_type", "github")
        owner, repo = parse_github_input(
            request.form.get("github_owner", ""), request.form.get("github_repo", "")
        )
        new_pin = request.form.get("team_pin", "").strip()
        leader_name = request.form.get("leader_name", project.get("leader_name", "")).strip()
        leader_email = request.form.get("leader_email", "").strip()
        models.update_project(
            pid,
            request.form["name"].strip(),
            leader_name,
            leader_email,
            owner,
            repo,
            request.form["deadline"],
            project_type,
            new_pin,
        )
        unlocked_map = session.get("unlocked_rooms") or {}
        if new_pin:
            unlocked_map[str(pid)] = new_pin
        else:
            unlocked_map.pop(str(pid), None)
        session["unlocked_rooms"] = unlocked_map
        models.log_activity(pid, "Updated project & leader settings")
        flash("Project settings updated.", "success")
    elif action == "add_member":
        name = request.form["member_name"].strip()
        models.add_member(
            pid,
            name,
            request.form.get("github_username", "").strip().lstrip("@"),
            request.form["role"].strip(),
            request.form.get("email", "").strip(),
            request.form.get("phone", "").strip(),
        )
        models.log_activity(pid, f"Added team member: {name}")
        flash(f"Added team member: {name}.", "success")
    elif action == "edit_member":
        member_id = int(request.form["member_id"])
        name = request.form["member_name"].strip()
        models.update_member(
            pid,
            member_id,
            name,
            request.form.get("github_username", "").strip().lstrip("@"),
            request.form["role"].strip(),
            request.form.get("email", "").strip(),
            request.form.get("phone", "").strip(),
        )
        models.log_activity(pid, f"Updated role/profile for {name}")
        flash(f"Updated team member: {name}.", "success")
    elif action == "delete_member":
        models.delete_member(pid, int(request.form["member_id"]))
        models.log_activity(pid, "Removed a team member")
        flash("Team member removed.", "warning")
    return redirect(url_for("dashboard"))


@app.route("/tasks", methods=["GET", "POST"])
def tasks():
    project = get_active_project()
    if not project:
        return redirect(url_for("landing"))
    if not get_current_user_name(project):
        return redirect(url_for("join_room_code", code=project["room_code"]))

    pid = project["id"]
    unlocked = is_team_unlocked(project)

    if request.method == "POST":
        if not unlocked:
            flash("Workspace is locked. Enter the Team PIN on Dashboard first.", "warning")
            return redirect(url_for("tasks"))

        action = request.form.get("action")
        if action == "add":
            title = request.form["title"].strip()
            models.add_task(
                pid,
                title,
                int(request.form["assignee_id"]),
                int(request.form["weight"]),
                request.form["due_date"],
            )
            models.log_activity(pid, f"Created task: '{title}'")
            flash("New task added to the board.", "success")
        elif action == "edit":
            title = request.form["title"].strip()
            models.update_task(
                pid,
                int(request.form["task_id"]),
                title,
                int(request.form["assignee_id"]),
                int(request.form["weight"]),
                request.form["due_date"],
            )
            models.log_activity(pid, f"Edited task: '{title}'")
            flash("Task updated.", "success")
        elif action == "status":
            st = request.form["status"]
            models.update_task_status(pid, int(request.form["task_id"]), st)
            models.log_activity(pid, f"Marked a task as {st}")
            flash(f"Task status updated to {st}.", "info")
        elif action == "delete":
            models.delete_task(pid, int(request.form["task_id"]))
            models.log_activity(pid, "Deleted a task")
            flash("Task deleted.", "warning")
        return redirect(url_for("tasks"))

    members = models.get_members(pid)
    all_tasks = models.get_tasks(pid)
    workload_stats = task_manager.calculate_workload_summary(members, all_tasks)
    reminders = build_member_reminders(members, all_tasks, project["name"])

    total_tasks = len(all_tasks)
    done_tasks = sum(1 for t in all_tasks if t["status"] == "Done")
    completion_pct = round((done_tasks / total_tasks) * 100) if total_tasks > 0 else 0

    return render_template(
        "tasks.html",
        project=project,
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
    project = get_active_project()
    if not project:
        return redirect(url_for("landing"))

    user_name = get_current_user_name(project)
    if not user_name:
        return redirect(url_for("join_room_code", code=project["room_code"]))

    pid = project["id"]
    unlocked = is_team_unlocked(project)
    current_member, _ = models.get_or_create_member_by_name(pid, user_name)
    members = models.get_members(pid)
    leader = is_current_user_leader(project)

    if request.method == "POST":
        if not unlocked:
            flash("Workspace is locked. Enter the Team PIN on Dashboard first.", "warning")
            return redirect(url_for("schedule"))

        action = request.form.get("action", "vote")

        if action == "confirm_meeting":
            if not leader:
                flash("Only the Team Leader can lock in the official next meeting.", "danger")
                return redirect(url_for("schedule"))
            label = request.form.get("meeting_label", "").strip()
            date_iso = request.form.get("meeting_date_iso", "").strip()
            gcal_dates = request.form.get("meeting_gcal_dates", "").strip()
            attendees = request.form.get("meeting_attendees", "").strip()
            tier = request.form.get("meeting_tier", "").strip()
            meet_link = request.form.get("meet_link", project.get("meet_link", "")).strip()
            if label:
                models.set_confirmed_meeting(pid, label, date_iso, gcal_dates, attendees, tier, meet_link)
                models.log_activity(pid, f"Leader scheduled next meeting: {label}")
                flash(f"Next meeting confirmed for {label}!", "success")
            return redirect(url_for("schedule"))

        if action == "complete_meeting":
            if not leader:
                flash("Only the Team Leader can mark a meeting as conducted.", "danger")
                return redirect(url_for("schedule"))
            prev_label = project.get("next_meeting_label") or "team meeting"
            reset_votes = request.form.get("reset_votes") == "yes"
            models.clear_confirmed_meeting(pid, reset_votes=reset_votes)
            models.log_activity(pid, f"Completed meeting ({prev_label})")
            flash("Meeting marked as conducted! You can schedule the next one from member spare time when ready.", "success")
            return redirect(url_for("schedule"))

        if action == "save_meet_link":
            if not leader:
                flash("Only the Team Leader can update the Google Meet link.", "danger")
                return redirect(url_for("schedule"))
            meet_url = request.form.get("meet_link", "").strip()
            models.update_meet_link(pid, meet_url)
            models.log_activity(pid, "Leader updated Google Meet link")
            flash("Google Meet link saved for the whole team!", "success")
            return redirect(url_for("schedule"))

        # Strict personal schedule ownership: always saves to current_member["id"]
        raw_slots = request.form.getlist("slots")
        parsed_slots = []
        for item in raw_slots:
            sep = "|" if "|" in item else "-"
            day_val, hour_str = item.rsplit(sep, 1)
            parsed_slots.append((day_val, int(hour_str)))
        models.replace_member_availability(pid, current_member["id"], parsed_slots)
        models.log_activity(pid, f"{current_member['name']} updated their spare time ({len(parsed_slots)} slots)")
        flash(f"Your spare time schedule ({current_member['name']}) has been saved!", "success")
        return redirect(url_for("schedule"))

    availabilities = models.get_availabilities(pid)
    vote_summary = schedule_matcher.evaluate_meeting_vote(members, availabilities)
    best_slots = vote_summary["best_slots"]
    recommended = vote_summary["recommended_meeting"]

    def enrich_slot(slot_obj):
        if not slot_obj:
            return None
        wa_text, gcal_url, instant_meet_url = build_gcal_and_meet_links(
            project,
            slot_obj["full_label"],
            slot_obj["gcal_dates"],
            ", ".join(slot_obj["available_members"]),
            slot_obj.get("match_tier", ""),
        )
        slot_obj["wa_invite_text"] = wa_text
        slot_obj["gcal_url"] = gcal_url
        slot_obj["instant_meet_url"] = instant_meet_url
        return slot_obj

    recommended = enrich_slot(recommended)
    for s in best_slots[:12]:
        s["match_tier"] = "100% Unanimous" if s["is_unanimous"] else ("75%+ Quorum" if s["meets_quorum"] else "Partial")
        enrich_slot(s)

    confirmed_links = None
    if project.get("next_meeting_label"):
        wa_text, gcal_url, instant_meet_url = build_gcal_and_meet_links(
            project,
            project["next_meeting_label"],
            project.get("next_meeting_gcal_dates", ""),
            project.get("next_meeting_attendees", ""),
            project.get("next_meeting_tier", "Scheduled"),
        )
        confirmed_links = {
            "wa_invite_text": wa_text,
            "gcal_url": gcal_url,
            "instant_meet_url": instant_meet_url,
        }

    two_week_days = vote_summary["two_week_days"]
    weekday_to_dates = {}
    for d_info in two_week_days:
        weekday_to_dates.setdefault(d_info["day_short"], []).append(d_info["date_iso"])

    member_slots = {str(m["id"]): [] for m in members}
    for row in availabilities:
        mid = str(row["member_id"])
        if mid not in member_slots:
            continue
        day_val = row["day"]
        if len(day_val) == 10 and day_val[4] == "-":
            member_slots[mid].append(f"{day_val}|{row['hour_slot']}")
        else:
            for d_iso in weekday_to_dates.get(day_val, []):
                member_slots[mid].append(f"{d_iso}|{row['hour_slot']}")

    week1_days = [d for d in two_week_days if d["week_num"] == 1]
    week2_days = [d for d in two_week_days if d["week_num"] == 2]

    return render_template(
        "schedule.html",
        project=project,
        members=members,
        current_member=current_member,
        days=schedule_matcher.DAYS,
        two_week_days=two_week_days,
        week1_days=week1_days,
        week2_days=week2_days,
        hours=schedule_matcher.HOURS,
        best_slots=best_slots,
        recommended=recommended,
        confirmed_links=confirmed_links,
        vote_summary=vote_summary,
        member_slots=member_slots,
        unlocked=unlocked,
        pin_enabled=bool(get_effective_pin(project)),
    )



@app.errorhandler(404)
def page_not_found(_err):
    return render_template(
        "error.html",
        code=404,
        title="Page Not Found",
        message="The page or room link you requested does not exist or has expired.",
    ), 404


@app.errorhandler(500)
def internal_server_error(_err):
    return render_template(
        "error.html",
        code=500,
        title="Unexpected Application Error",
        message="Something went wrong while processing your request. Your saved room data is safe.",
    ), 500


if __name__ == "__main__":
    app.run(debug=True)
