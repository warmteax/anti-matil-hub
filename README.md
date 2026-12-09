# Anti-Matil Hub — Academic Team Accountability & Smart Meeting Coordinator

**Anti-Matil Hub** is a full-stack web application built with **Python (Flask)** and **SQLite** to prevent freeriding (*"matil"*) in university group projects. It unifies real-time GitHub commit tracking, weighted task accountability, automated risk detection, and a 2-week spare-time quorum scheduler with Google Calendar/Meet integration inside private 9-digit team rooms.

---

## 1. Problem Background & Target Users

### The Problem
In university group assignments (such as *Dasar-Dasar Pemrograman 1* / software engineering courses), teams frequently encounter three recurring bottlenecks:
1. **Invisible Freeriding (*Matil*) Until H-1:** Without objective contribution tracking, unequal workload only becomes visible right before submission, forcing active members to rush unfinished tasks.
2. **Fragmented Accountability Across Coding & Non-Coding Roles:** Pure commit counters penalize members handling UI design, documentation, or slide decks, while basic to-do lists miss actual code output.
3. **Endless Chat Polls for Meeting Coordination:** Coordinating a 1-hour sync across 4–6 student timetables via group chat wastes hours and often leads to either missed meetings or disorganized, overly frequent calls.

### Target Users & Measurable Impact
* **University Student Project Teams (3–8 members):** Gain transparent, role-fair visibility into everyone's progress and find optimal 2-week meeting windows in seconds.
* **Team Leaders & Teaching Assistants (*Asdos*):** Receive automatic *"At Risk"* alerts for inactive or overdue members, leader-controlled meeting cadence, and one-click JSON accountability exports.

---

## 2. Core Features & Uniqueness

* **Private 9-Digit Team Rooms (`123 - 456 - 789`):** Inspired by frictionless room-code portals, rooms are unlisted to outsiders, require member name identification upon entry, and auto-expire **14 days after the project deadline**.
* **Hybrid Fairness Engine (GitHub + Weighted Tasks):** Calculates each member's fairness score using **50% GitHub Commit Share + 50% Completed Task Weight Share** (or 100% weighted tasks in General/Non-GitHub mode) and flags members with 0 commits/tasks, >3 idle days, or overdue deliverables.
* **Personal Schedule Lock & 2-Week Drag-to-Paint Voting Grid:** Every member edits *only* their own spare time across **This Week and Next Week** (with exact calendar dates), while teammates can freely update jobdesks and Kanban tasks.
* **Leader-Controlled Meeting Cadence & Google Meet Sync:** Automatically identifies the earliest **100% Unanimous** or **75%+ Quorum** slot across 14 days, lets the Team Leader lock in one official meeting at a time (preventing daily/hourly meeting spam), and generates pre-filled Google Calendar + Google Meet invites.
* **4-Step Room Closure Safeguard:** Prevents accidental deletion by requiring Leader email verification, closure reason selection, 9-digit room code confirmation, and dual confirmation checkboxes.

---

## 3. Technologies & Concepts Beyond Class Material

This project integrates multiple technologies and architectural patterns beyond introductory Python console programming:

| Technology / Concept | Role in Core Functionality | Why It Was Chosen & How It Works |
| :--- | :--- | :--- |
| **Flask Web Framework & Jinja2 (`app.py`, `templates/`)** | HTTP routing, server-side sessions, POST-Redirect-GET workflows, and dynamic HTML rendering. | Enables multi-user browser access with stateless HTTP routes backed by Flask signed session cookies (`room_code`, `room_users`, `leader_rooms`). |
| **SQLite3 Relational Database & Auto-Migration (`models.py`)** | Persistent storage across 5 normalized tables (`projects`, `members`, `tasks`, `availabilities`, `activity_logs`). | Zero-configuration ACID persistence with `sqlite3.Row` factories, foreign-key relationships, and `PRAGMA table_info` schema auto-migration on startup. |
| **GitHub REST API Integration (`github_tracker.py`)** | Live commit fetching, multi-alias author attribution, and idle-day detection via `requests`. | Queries `/repos/{owner}/{repo}/commits`, maps GitHub logins/emails/names to team members, and gracefully falls back to unauthenticated requests on `401` or rate limits. |
| **14-Day Set-Intersection & Quorum Algorithm (`schedule_matcher.py`)** | Finds earliest 100% unanimous or 75%+ quorum meeting slots across a 2-week date matrix. | Builds a `(date_iso, hour_slot) -> set(member_ids)` map over 14 days × 14 hours, ranks valid future slots chronologically, and formats RFC-5545 timestamps for Google Calendar. |
| **Data Visualization & Interactive DOM Grid (`Chart.js`, Bootstrap 5)** | Comparative bar charts (`Commits vs. Task Weight`) and touch/mouse drag-to-select schedule matrix. | Converts backend Python arrays into interactive `<canvas>` charts via `tojson` and supports pointer drag painting across two weekly tabs. |
| **SMTP & WhatsApp Deep-Link Automation (`smtplib`, `urllib.parse`)** | Automated jobdesk reminders and meeting broadcasts. | Constructs URL-encoded `wa.me` messages with pending task breakdowns and supports SSL Gmail SMTP dispatch with a 60-second anti-spam cooldown. |

---

## 4. System Architecture & Folder Structure

    anti-matil-hub/
    ├── app.py                  # Flask routes, session auth, validation, error handlers, demo generator
    ├── models.py               # SQLite3 connection, schema init/migration, CRUD queries
    ├── github_tracker.py       # GitHub REST API client, multi-alias commit matcher, recent feed
    ├── schedule_matcher.py     # 14-day date builder & 100%/75% meeting quorum evaluation engine
    ├── task_manager.py         # Modular workload, task weight, and overdue risk calculator
    ├── requirements.txt        # Python package dependencies (Flask, requests)
    ├── .gitignore              # Excludes .venv, __pycache__, and local .db files
    ├── README.md               # Project documentation, setup guide, and architecture overview
    └── templates/
        ├── base.html           # Shared glassmorphism layout, navigation bar, and flash alerts
        ├── landing.html        # Private 9-digit room portal, Create Session modal, Instant Demo trigger
        ├── join_room.html      # Member name registration & invite link copy screen
        ├── dashboard.html      # KPI cards, Next Meeting banner, Fairness table, Chart.js, Safe Close modal
        ├── tasks.html          # Kanban/table task board, weight assignment, overdue alerts, reminders
        ├── schedule.html       # 2-week drag grid (This Week & Next Week), Leader meeting lock & GMeet sync
        └── error.html          # Styled 404 / 500 error fallback page

### Data Flow Overview
1. **Entry & Identification:** A user creates a private room (`POST /room/create`), launches a sample workspace (`POST /room/demo`), or enters via a 9-digit code (`GET/POST /join/<code>`), binding their name to `session["room_users"]`.
2. **Accountability Aggregation:** `GET /dashboard` merges live commit metrics (`github_tracker.py`) with weighted task progress (`task_manager.py`) to compute each member's Hybrid Fairness Score and status.
3. **2-Week Meeting Sync:** Members save personal availability (`POST /schedule`) into SQLite; `schedule_matcher.py` computes unanimous/quorum overlaps across 14 days, and the Leader locks in the official meeting (`POST /schedule` → `confirm_meeting`).

---

## 5. How to Install & Run Locally

### Prerequisites
* Python **3.10+** installed on your machine.

### Step-by-Step Setup
1. **Clone the repository:**

       git clone https://github.com/warmteax/anti-matil-hub.git
       cd anti-matil-hub

2. **Create and activate a virtual environment:**

       python3 -m venv .venv
       # Linux / macOS / WSL:
       source .venv/bin/activate
       # Windows PowerShell:
       # .venv\Scripts\Activate.ps1

3. **Install dependencies:**

       pip install -r requirements.txt

4. **Run the application:**

       python app.py

   Open **`http://127.0.0.1:5000`** in your browser. The SQLite database (`project_hub.db`) is created automatically on first run. Click **"Try Instant Demo Room"** on the homepage to explore a pre-populated team immediately, or click **"Create a New Session"** to start a fresh room.

### Optional Environment Variables
* `FLASK_SECRET_KEY` — Custom secret key for session signing.
* `GITHUB_TOKEN` — Personal access token to increase GitHub API rate limits from 60 to 5,000 requests/hour.
* `SMTP_EMAIL` & `SMTP_PASSWORD` — Gmail credentials for direct email reminders (WhatsApp reminders work out-of-the-box without configuration).

---

## 6. Team Members & Contributions

| Name | Role & Responsibilities |
| :--- | :--- |
| **Ahmad Mufadhdhal (2606895256)** | Flask Backend Architecture, SQLite Schema & Migrations (`app.py`, `models.py`), Leader Meeting Cadence & Core UI Templates (`base.html`, `landing.html`, `join_room.html`, `error.html`) |
| **Raya Mecca Dhianita Hakim (2606748906)** | GitHub REST API Tracker, Hybrid Fairness Scoring & Task Management (`github_tracker.py`, `task_manager.py`), Dashboard & Task Views (`dashboard.html`, `tasks.html`) |
| **Rayhan Rajodi Nofes (2606860050)** | 2-Week Quorum Scheduling Algorithm & Google Calendar/Meet Sync & Schedule UI (`schedule_matcher.py`, `schedule.html`), Chart.js Analytics & Documentation (`README.md`) |
