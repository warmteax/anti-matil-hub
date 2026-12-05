from datetime import date, datetime, timedelta
import os
import random
import sqlite3

DB_NAME = os.path.join(os.path.dirname(os.path.abspath(__file__)), "project_hub.db")


def get_db():
    conn = sqlite3.connect(DB_NAME)
    conn.row_factory = sqlite3.Row
    return conn


def _ensure_column(cur, table, column, col_def):
    existing = [row[1] for row in cur.execute(f"PRAGMA table_info({table})").fetchall()]
    if column not in existing:
        cur.execute(f"ALTER TABLE {table} ADD COLUMN {column} {col_def}")


def _compute_expires_at(deadline_str):
    try:
        d = date.fromisoformat(deadline_str)
    except (ValueError, TypeError):
        d = date.today()
    return (d + timedelta(days=14)).isoformat()


def _generate_unique_code(cur):
    while True:
        code = f"{random.randint(100000000, 999999999)}"
        exists = cur.execute("SELECT 1 FROM projects WHERE room_code = ?", (code,)).fetchone()
        if not exists:
            return code


def format_room_code(code):
    digits = "".join(ch for ch in (code or "") if ch.isdigit())
    if len(digits) == 9:
        return f"{digits[:3]} - {digits[3:6]} - {digits[6:]}"
    return digits


def init_db():
    conn = get_db()
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS projects (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            room_code TEXT UNIQUE,
            name TEXT NOT NULL,
            leader_email TEXT DEFAULT '',
            github_owner TEXT DEFAULT '',
            github_repo TEXT DEFAULT '',
            deadline TEXT NOT NULL,
            expires_at TEXT DEFAULT '',
            project_type TEXT DEFAULT 'github',
            team_pin TEXT DEFAULT '',
            meet_link TEXT DEFAULT ''
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS members (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id INTEGER DEFAULT 1,
            name TEXT NOT NULL,
            github_username TEXT DEFAULT '',
            role TEXT NOT NULL,
            email TEXT DEFAULT '',
            phone TEXT DEFAULT ''
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id INTEGER DEFAULT 1,
            title TEXT NOT NULL,
            assignee_id INTEGER,
            weight INTEGER DEFAULT 1,
            status TEXT DEFAULT 'Todo',
            due_date TEXT,
            FOREIGN KEY (assignee_id) REFERENCES members (id)
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS availabilities (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id INTEGER DEFAULT 1,
            member_id INTEGER NOT NULL,
            day TEXT NOT NULL,
            hour_slot INTEGER NOT NULL,
            FOREIGN KEY (member_id) REFERENCES members (id)
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS activity_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id INTEGER DEFAULT 1,
            message TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)

    _ensure_column(cur, "projects", "room_code", "TEXT")
    _ensure_column(cur, "projects", "leader_email", "TEXT DEFAULT ''")
    _ensure_column(cur, "projects", "expires_at", "TEXT DEFAULT ''")
    _ensure_column(cur, "projects", "project_type", "TEXT DEFAULT 'github'")
    _ensure_column(cur, "projects", "team_pin", "TEXT DEFAULT ''")
    _ensure_column(cur, "projects", "meet_link", "TEXT DEFAULT ''")

    _ensure_column(cur, "members", "project_id", "INTEGER DEFAULT 1")
    _ensure_column(cur, "members", "email", "TEXT DEFAULT ''")
    _ensure_column(cur, "members", "phone", "TEXT DEFAULT ''")
    _ensure_column(cur, "tasks", "project_id", "INTEGER DEFAULT 1")
    _ensure_column(cur, "availabilities", "project_id", "INTEGER DEFAULT 1")
    _ensure_column(cur, "activity_logs", "project_id", "INTEGER DEFAULT 1")

    # Backfill room_code and expires_at for any legacy rooms
    rows = cur.execute("SELECT id, room_code, deadline, expires_at FROM projects").fetchall()
    for row in rows:
        code = row["room_code"] or _generate_unique_code(cur)
        exp = row["expires_at"] or _compute_expires_at(row["deadline"])
        cur.execute(
            "UPDATE projects SET room_code = ?, expires_at = ? WHERE id = ?",
            (code, exp, row["id"]),
        )

    conn.commit()
    conn.close()


def cleanup_expired_rooms():
    conn = get_db()
    cur = conn.cursor()
    today_iso = date.today().isoformat()
    expired = cur.execute(
        "SELECT id FROM projects WHERE expires_at != '' AND expires_at < ?",
        (today_iso,),
    ).fetchall()
    for row in expired:
        pid = row["id"]
        cur.execute("DELETE FROM availabilities WHERE project_id = ?", (pid,))
        cur.execute("DELETE FROM tasks WHERE project_id = ?", (pid,))
        cur.execute("DELETE FROM members WHERE project_id = ?", (pid,))
        cur.execute("DELETE FROM activity_logs WHERE project_id = ?", (pid,))
        cur.execute("DELETE FROM projects WHERE id = ?", (pid,))
    conn.commit()
    conn.close()


def create_room(name, leader_email, deadline, project_type="github", github_owner="", github_repo="", team_pin=""):
    cleanup_expired_rooms()
    conn = get_db()
    cur = conn.cursor()
    code = _generate_unique_code(cur)
    expires_at = _compute_expires_at(deadline)
    cur.execute(
        """
        INSERT INTO projects (room_code, name, leader_email, github_owner, github_repo, deadline, expires_at, project_type, team_pin, meet_link)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '')
        """,
        (code, name, leader_email, github_owner, github_repo, deadline, expires_at, project_type, team_pin),
    )
    project_id = cur.lastrowid
    conn.commit()
    project = cur.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    conn.close()
    return dict(project)


def get_room_by_code(raw_code):
    cleanup_expired_rooms()
    digits = "".join(ch for ch in (raw_code or "") if ch.isdigit())
    if not digits:
        return None
    conn = get_db()
    row = conn.execute("SELECT * FROM projects WHERE room_code = ?", (digits,)).fetchone()
    conn.close()
    return dict(row) if row else None


def get_default_room():
    cleanup_expired_rooms()
    conn = get_db()
    row = conn.execute("SELECT * FROM projects ORDER BY id ASC LIMIT 1").fetchone()
    conn.close()
    return dict(row) if row else None


def update_project(project_id, name, leader_email, github_owner, github_repo, deadline, project_type="github", team_pin=""):
    expires_at = _compute_expires_at(deadline)
    conn = get_db()
    conn.execute(
        """
        UPDATE projects
        SET name = ?, leader_email = ?, github_owner = ?, github_repo = ?, deadline = ?, expires_at = ?, project_type = ?, team_pin = ?
        WHERE id = ?
        """,
        (name, leader_email, github_owner, github_repo, deadline, expires_at, project_type, team_pin, project_id),
    )
    conn.commit()
    conn.close()


def update_meet_link(project_id, meet_link):
    conn = get_db()
    conn.execute("UPDATE projects SET meet_link = ? WHERE id = ?", (meet_link.strip(), project_id))
    conn.commit()
    conn.close()


def log_activity(project_id, message):
    conn = get_db()
    ts = datetime.now().strftime("%b %d, %H:%M")
    conn.execute(
        "INSERT INTO activity_logs (project_id, message, created_at) VALUES (?, ?, ?)",
        (project_id, message, ts),
    )
    conn.execute(
        """
        DELETE FROM activity_logs
        WHERE project_id = ? AND id NOT IN (
            SELECT id FROM activity_logs WHERE project_id = ? ORDER BY id DESC LIMIT 25
        )
        """,
        (project_id, project_id),
    )
    conn.commit()
    conn.close()


def get_recent_activities(project_id, limit=6):
    conn = get_db()
    rows = conn.execute(
        "SELECT * FROM activity_logs WHERE project_id = ? ORDER BY id DESC LIMIT ?",
        (project_id, limit),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_members(project_id):
    conn = get_db()
    rows = conn.execute("SELECT * FROM members WHERE project_id = ?", (project_id,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def add_member(project_id, name, github_username, role, email="", phone=""):
    conn = get_db()
    conn.execute(
        "INSERT INTO members (project_id, name, github_username, role, email, phone) VALUES (?, ?, ?, ?, ?, ?)",
        (project_id, name, github_username, role, email, phone),
    )
    conn.commit()
    conn.close()


def update_member(project_id, member_id, name, github_username, role, email="", phone=""):
    conn = get_db()
    conn.execute(
        "UPDATE members SET name = ?, github_username = ?, role = ?, email = ?, phone = ? WHERE id = ? AND project_id = ?",
        (name, github_username, role, email, phone, member_id, project_id),
    )
    conn.commit()
    conn.close()


def delete_member(project_id, member_id):
    conn = get_db()
    conn.execute("DELETE FROM availabilities WHERE member_id = ? AND project_id = ?", (member_id, project_id))
    conn.execute("UPDATE tasks SET assignee_id = NULL WHERE assignee_id = ? AND project_id = ?", (member_id, project_id))
    conn.execute("DELETE FROM members WHERE id = ? AND project_id = ?", (member_id, project_id))
    conn.commit()
    conn.close()


def get_tasks(project_id):
    conn = get_db()
    rows = conn.execute(
        """
        SELECT tasks.*, members.name AS assignee_name
        FROM tasks
        LEFT JOIN members ON tasks.assignee_id = members.id
        WHERE tasks.project_id = ?
        ORDER BY tasks.id DESC
        """,
        (project_id,),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def add_task(project_id, title, assignee_id, weight, due_date):
    conn = get_db()
    conn.execute(
        "INSERT INTO tasks (project_id, title, assignee_id, weight, status, due_date) VALUES (?, ?, ?, ?, 'Todo', ?)",
        (project_id, title, assignee_id, weight, due_date),
    )
    conn.commit()
    conn.close()


def update_task(project_id, task_id, title, assignee_id, weight, due_date):
    conn = get_db()
    conn.execute(
        "UPDATE tasks SET title = ?, assignee_id = ?, weight = ?, due_date = ? WHERE id = ? AND project_id = ?",
        (title, assignee_id, weight, due_date, task_id, project_id),
    )
    conn.commit()
    conn.close()


def update_task_status(project_id, task_id, status):
    conn = get_db()
    conn.execute(
        "UPDATE tasks SET status = ? WHERE id = ? AND project_id = ?",
        (status, task_id, project_id),
    )
    conn.commit()
    conn.close()


def delete_task(project_id, task_id):
    conn = get_db()
    conn.execute("DELETE FROM tasks WHERE id = ? AND project_id = ?", (task_id, project_id))
    conn.commit()
    conn.close()


def get_availabilities(project_id):
    conn = get_db()
    rows = conn.execute(
        """
        SELECT availabilities.*, members.name AS member_name
        FROM availabilities
        JOIN members ON availabilities.member_id = members.id
        WHERE availabilities.project_id = ?
        """,
        (project_id,),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def replace_member_availability(project_id, member_id, slots):
    conn = get_db()
    conn.execute(
        "DELETE FROM availabilities WHERE member_id = ? AND project_id = ?",
        (member_id, project_id),
    )
    conn.executemany(
        "INSERT INTO availabilities (project_id, member_id, day, hour_slot) VALUES (?, ?, ?, ?)",
        [(project_id, member_id, day, hour) for day, hour in slots],
    )
    conn.commit()
    conn.close()
