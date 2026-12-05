from datetime import datetime
import os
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


def init_db():
    conn = get_db()
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS projects (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            github_owner TEXT NOT NULL,
            github_repo TEXT NOT NULL,
            deadline TEXT NOT NULL,
            project_type TEXT DEFAULT 'github',
            team_pin TEXT DEFAULT ''
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS members (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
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
            member_id INTEGER NOT NULL,
            day TEXT NOT NULL,
            hour_slot INTEGER NOT NULL,
            FOREIGN KEY (member_id) REFERENCES members (id)
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS activity_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            message TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)

    _ensure_column(cur, "projects", "project_type", "TEXT DEFAULT 'github'")
    _ensure_column(cur, "projects", "team_pin", "TEXT DEFAULT ''")
    _ensure_column(cur, "members", "email", "TEXT DEFAULT ''")
    _ensure_column(cur, "members", "phone", "TEXT DEFAULT ''")

    cur.execute("SELECT COUNT(*) FROM projects")
    if cur.fetchone()[0] == 0:
        cur.execute(
            "INSERT INTO projects (name, github_owner, github_repo, deadline, project_type, team_pin) VALUES (?, ?, ?, ?, ?, ?)",
            ("DDP1 Anti-Matil Hub", "warmteax", "anti-matil-hub", "2026-12-10", "github", ""),
        )

    conn.commit()
    conn.close()


def log_activity(message):
    conn = get_db()
    ts = datetime.now().strftime("%b %d, %H:%M")
    conn.execute("INSERT INTO activity_logs (message, created_at) VALUES (?, ?)", (message, ts))
    conn.execute("DELETE FROM activity_logs WHERE id NOT IN (SELECT id FROM activity_logs ORDER BY id DESC LIMIT 25)")
    conn.commit()
    conn.close()


def get_recent_activities(limit=8):
    conn = get_db()
    rows = conn.execute("SELECT * FROM activity_logs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_project():
    conn = get_db()
    project = conn.execute("SELECT * FROM projects LIMIT 1").fetchone()
    conn.close()
    return dict(project) if project else None


def update_project(name, github_owner, github_repo, deadline, project_type="github", team_pin=""):
    conn = get_db()
    conn.execute(
        "UPDATE projects SET name = ?, github_owner = ?, github_repo = ?, deadline = ?, project_type = ?, team_pin = ? WHERE id = 1",
        (name, github_owner, github_repo, deadline, project_type, team_pin),
    )
    conn.commit()
    conn.close()


def get_members():
    conn = get_db()
    rows = conn.execute("SELECT * FROM members").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def add_member(name, github_username, role, email="", phone=""):
    conn = get_db()
    conn.execute(
        "INSERT INTO members (name, github_username, role, email, phone) VALUES (?, ?, ?, ?, ?)",
        (name, github_username, role, email, phone),
    )
    conn.commit()
    conn.close()


def update_member(member_id, name, github_username, role, email="", phone=""):
    conn = get_db()
    conn.execute(
        "UPDATE members SET name = ?, github_username = ?, role = ?, email = ?, phone = ? WHERE id = ?",
        (name, github_username, role, email, phone, member_id),
    )
    conn.commit()
    conn.close()


def delete_member(member_id):
    conn = get_db()
    conn.execute("DELETE FROM availabilities WHERE member_id = ?", (member_id,))
    conn.execute("UPDATE tasks SET assignee_id = NULL WHERE assignee_id = ?", (member_id,))
    conn.execute("DELETE FROM members WHERE id = ?", (member_id,))
    conn.commit()
    conn.close()


def get_tasks():
    conn = get_db()
    rows = conn.execute("""
        SELECT tasks.*, members.name AS assignee_name
        FROM tasks
        LEFT JOIN members ON tasks.assignee_id = members.id
        ORDER BY tasks.id DESC
    """).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def add_task(title, assignee_id, weight, due_date):
    conn = get_db()
    conn.execute(
        "INSERT INTO tasks (title, assignee_id, weight, status, due_date) VALUES (?, ?, ?, 'Todo', ?)",
        (title, assignee_id, weight, due_date),
    )
    conn.commit()
    conn.close()


def update_task(task_id, title, assignee_id, weight, due_date):
    conn = get_db()
    conn.execute(
        "UPDATE tasks SET title = ?, assignee_id = ?, weight = ?, due_date = ? WHERE id = ?",
        (title, assignee_id, weight, due_date, task_id),
    )
    conn.commit()
    conn.close()


def update_task_status(task_id, status):
    conn = get_db()
    conn.execute("UPDATE tasks SET status = ? WHERE id = ?", (status, task_id))
    conn.commit()
    conn.close()


def delete_task(task_id):
    conn = get_db()
    conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
    conn.commit()
    conn.close()


def get_availabilities():
    conn = get_db()
    rows = conn.execute("""
        SELECT availabilities.*, members.name AS member_name
        FROM availabilities
        JOIN members ON availabilities.member_id = members.id
    """).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def replace_member_availability(member_id, slots):
    conn = get_db()
    conn.execute("DELETE FROM availabilities WHERE member_id = ?", (member_id,))
    conn.executemany(
        "INSERT INTO availabilities (member_id, day, hour_slot) VALUES (?, ?, ?)",
        [(member_id, day, hour) for day, hour in slots],
    )
    conn.commit()
    conn.close()
