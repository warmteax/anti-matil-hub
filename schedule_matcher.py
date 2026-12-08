from datetime import datetime, timedelta
import math

DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
HOURS = list(range(8, 22))


def build_two_week_days(now=None):
    now = now or datetime.now()
    days_list = []
    for offset in range(14):
        target_dt = now + timedelta(days=offset)
        day_short = DAYS[target_dt.weekday()]
        date_short = target_dt.strftime("%b %d")
        days_list.append({
            "offset": offset,
            "date_iso": target_dt.strftime("%Y-%m-%d"),
            "day_short": day_short,
            "date_short": date_short,
            "full_label": f"{day_short}, {date_short}",
            "week_num": 1 if offset < 7 else 2,
            "is_today": offset == 0,
        })
    return days_list


def evaluate_meeting_vote(members, availabilities, now=None):
    now = now or datetime.now()
    two_week_days = build_two_week_days(now)
    total_members = len(members)

    if total_members == 0:
        return {
            "best_slots": [],
            "recommended_meeting": None,
            "voted_members": [],
            "pending_members": [],
            "all_voted": False,
            "vote_pct": 0,
            "slot_counts": {},
            "two_week_days": two_week_days,
        }

    voted_ids = {row["member_id"] for row in availabilities}
    voted_members = [m for m in members if m["id"] in voted_ids]
    pending_members = [m for m in members if m["id"] not in voted_ids]
    all_voted = len(voted_members) == total_members
    vote_pct = round((len(voted_members) / total_members) * 100)

    member_names = {m["id"]: m["name"] for m in members}
    all_names = [m["name"] for m in members]

    slot_map = {}
    for row in availabilities:
        key = (row["day"], row["hour_slot"])
        slot_map.setdefault(key, set()).add(row["member_id"])

    slot_counts = {}
    chronological_slots = []

    for d_info in two_week_days:
        day_offset = d_info["offset"]
        date_iso = d_info["date_iso"]
        day_name = d_info["day_short"]
        date_display = d_info["full_label"]
        target_dt = now + timedelta(days=day_offset)

        for hour in HOURS:
            # Support both exact YYYY-MM-DD dates and any legacy weekday rows
            mids = slot_map.get((date_iso, hour), set()) | slot_map.get((day_name, hour), set())
            count = len(mids)
            slot_counts[f"{date_iso}|{hour}"] = count

            if day_offset == 0 and hour <= now.hour:
                continue
            if count == 0:
                continue

            avail_names = [member_names[mid] for mid in mids if mid in member_names]
            missing_names = [n for n in all_names if n not in avail_names]
            pct = round((count / total_members) * 100)

            start_stamp = target_dt.strftime("%Y%m%d") + f"T{hour:02d}0000"
            end_stamp = target_dt.strftime("%Y%m%d") + f"T{hour + 1:02d}0000"
            time_label = f"{hour:02d}:00 - {hour + 1:02d}:00"

            chronological_slots.append({
                "day_offset": day_offset,
                "week_num": d_info["week_num"],
                "day": day_name,
                "date_iso": date_iso,
                "date_display": date_display,
                "hour": hour,
                "time_label": time_label,
                "full_label": f"{date_display} • {time_label}",
                "gcal_dates": f"{start_stamp}/{end_stamp}",
                "count": count,
                "total": total_members,
                "percentage": pct,
                "available_members": avail_names,
                "missing_members": missing_names,
                "is_unanimous": count == total_members,
                "meets_quorum": count >= math.ceil(0.75 * total_members),
            })

    unanimous_slots = [s for s in chronological_slots if s["is_unanimous"]]
    quorum_slots = [s for s in chronological_slots if s["meets_quorum"]]

    recommended_meeting = None
    if unanimous_slots:
        recommended_meeting = {**unanimous_slots[0], "match_tier": "100% Unanimous Match"}
    elif quorum_slots:
        recommended_meeting = {**quorum_slots[0], "match_tier": "75%+ Quorum Match"}

    ranked_slots = sorted(
        chronological_slots,
        key=lambda s: (-s["count"], s["day_offset"], s["hour"]),
    )

    return {
        "best_slots": ranked_slots,
        "recommended_meeting": recommended_meeting,
        "voted_members": voted_members,
        "pending_members": pending_members,
        "all_voted": all_voted,
        "vote_pct": vote_pct,
        "slot_counts": slot_counts,
        "two_week_days": two_week_days,
    }


def find_best_meeting_slots(members, availabilities):
    return evaluate_meeting_vote(members, availabilities)["best_slots"]
