DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
HOURS = list(range(8, 22))  # 08:00 to 21:00


def find_best_meeting_slots(members, availabilities):
    if not members or not availabilities:
        return []

    member_map = {m["id"]: m["name"] for m in members}
    total_members = len(member_map)
    slot_members = {}

    for row in availabilities:
        m_id = row["member_id"]
        if m_id not in member_map:
            continue
        key = (row["day"], int(row["hour_slot"]))
        slot_members.setdefault(key, set()).add(m_id)

    day_order = {day: idx for idx, day in enumerate(DAYS)}
    ranked_slots = []

    for (day, hour), present_ids in slot_members.items():
        count = len(present_ids)
        if count == 0:
            continue
        available_names = [member_map[mid] for mid in member_map if mid in present_ids]
        missing_names = [member_map[mid] for mid in member_map if mid not in present_ids]
        percentage = round((count / total_members) * 100)

        ranked_slots.append({
            "day": day,
            "hour": hour,
            "time_label": f"{hour:02d}:00 - {hour + 1:02d}:00",
            "count": count,
            "total": total_members,
            "percentage": percentage,
            "is_unanimous": count == total_members,
            "available_members": available_names,
            "missing_members": missing_names,
        })

    ranked_slots.sort(
        key=lambda s: (-s["count"], day_order.get(s["day"], 99), s["hour"])
    )
    return ranked_slots
