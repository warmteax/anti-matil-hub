DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
HOURS = list(range(8, 22))


def find_best_meeting_slots(members, availability_rows):
    """
    TODO (Friend 2):
    1. Build a 2D dictionary/matrix mapping (day, hour) -> list of available member names.
    2. Sort all time slots by highest number of available members descending.
    3. Return the top 5 meeting windows with attendance ratio (e.g., 4/4 members).
    """
    slot_map = {}
    for row in availability_rows:
        key = (row["day"], row["hour_slot"])
        slot_map.setdefault(key, []).append(row["member_name"])

    ranked = []
    for (day, hour), names in slot_map.items():
        ranked.append({
            "day": day,
            "hour": f"{hour:02d}:00 - {hour + 1:02d}:00",
            "count": len(names),
            "total": len(members),
            "names": ", ".join(names),
        })

    ranked.sort(key=lambda x: x["count"], reverse=True)
    return ranked[:5]
