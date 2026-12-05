# Anti-Matil Hub

Group project accountability dashboard, workload balancer, and meeting overlap finder built with Python, Flask, SQLite, and the GitHub REST API.

## Features
- **GitHub Contribution & Anti-Matil Monitor:** Fetches live commit counts from a target GitHub repository, compares commits against assigned task weights, and flags inactive members (0 commits or >3 days idle).
- **Task & Workload Balancer:** Tracks task weights (1, 3, 5), completion status, overdue items, and workload distribution (Overloaded, Balanced, Under-contributing).
- **Meeting Time Overlap Finder:** Aggregates weekly availability grids across team members and ranks unanimous (100%) and partial meeting windows.

## Setup & Run

    git clone git@github.com:warmteax/anti-matil-hub.git
    cd anti-matil-hub
    python3 -m venv .venv
    source .venv/bin/activate
    pip install -r requirements.txt
    python app.py

Then open http://127.0.0.1:5000 in your browser.
