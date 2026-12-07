"""Event, booking, attendance, and access reads.

Attendance counts are grouped by event, so extra room bookings
do not multiply the totals. Estimated attendance is stored separately
from the attendance rows.
"""

import datetime

import db


def events():
    """Every event, with host, attendance counts, and room bookings."""
    event_rows = _fetch(
        """
        SELECT
            e.EventID,
            e.EventName,
            e.EventType,
            e.StartDateTime,
            e.EndDateTime,
            e.EstimatedAttendance,
            e.EstimatedHotelGuests,
            g.guestFirstName,
            g.guestLastName,
            o.organizationName
        FROM Event AS e
        LEFT JOIN guest AS g ON g.guestID = e.HostGuestID
        LEFT JOIN organization AS o ON o.organizationID = e.HostOrganizationID
        ORDER BY e.StartDateTime, e.EventID
        """
    )
    counts = {}
    for row in _fetch(
        """
        SELECT
            EventID,
            SUM(CASE WHEN AttendanceStatus = 'Registered' THEN 1 ELSE 0 END) AS registered,
            SUM(CASE WHEN AttendanceStatus = 'Checked In' THEN 1 ELSE 0 END) AS checked_in,
            SUM(CASE WHEN AttendanceStatus = 'Cancelled' THEN 1 ELSE 0 END) AS cancelled
        FROM EventAttendance
        GROUP BY EventID
        """
    ):
        counts[row["EventID"]] = row

    bookings = {}
    for row in _fetch(
        """
        SELECT
            booking.BookingID,
            booking.EventID,
            booking.BookingDate,
            booking.BookingStatus,
            room.roomID,
            room.roomNumber,
            room.roomType,
            room.meetingCapacity,
            slot.TimeSlotID,
            slot.SlotName,
            slot.StartTime,
            slot.EndTime,
            h.hotelName
        FROM EventRoomBooking AS booking
        JOIN RoomDetail AS room ON room.roomID = booking.RoomID
        JOIN MeetingTimeSlot AS slot ON slot.TimeSlotID = booking.TimeSlotID
        JOIN Wings AS w ON w.wingID = room.wingID
        JOIN Building AS b ON b.buildingID = w.buildingID
        JOIN Hotel AS h ON h.hotelID = b.hotelID
        ORDER BY booking.BookingDate, slot.StartTime, booking.BookingID
        """
    ):
        bookings.setdefault(row["EventID"], []).append(_booking(row))

    items = []
    for row in event_rows:
        tally = counts.get(row["EventID"])
        registered = tally["registered"] if tally else 0
        checked_in = tally["checked_in"] if tally else 0
        cancelled = tally["cancelled"] if tally else 0
        recorded = registered + checked_in + cancelled
        start = _parsed(row["StartDateTime"])
        end = _parsed(row["EndDateTime"])
        items.append(
            {
                "id": row["EventID"],
                "name": row["EventName"],
                "type": row["EventType"],
                "host": _host(row),
                "start": row["StartDateTime"],
                "end": row["EndDateTime"],
                "day": start.day,
                "month": start.strftime("%b"),
                "date": start.strftime("%d %b %Y"),
                "time": start.strftime("%H:%M") + "\u2013" + end.strftime("%H:%M"),
                "attendance": row["EstimatedAttendance"],
                "hotel_guests": row["EstimatedHotelGuests"],
                "registered": registered,
                "checked_in": checked_in,
                "cancelled": cancelled,
                "registered_width": _width(registered, recorded),
                "checked_width": _width(checked_in, recorded),
                "cancelled_width": _width(cancelled, recorded),
                "status": _timing(end),
                "bookings": bookings.get(row["EventID"], []),
            }
        )
    return items


def schedule():
    """Every meeting time slot, including slots with no booking."""
    slots = _fetch(
        """
        SELECT TimeSlotID, SlotName, StartTime, EndTime
        FROM MeetingTimeSlot
        ORDER BY StartTime, TimeSlotID
        """
    )
    grouped = {row["TimeSlotID"]: [] for row in slots}
    for item in events():
        for booking in item["bookings"]:
            grouped.setdefault(booking["slot_id"], []).append(
                {
                    "id": item["id"],
                    "name": item["name"],
                    "venue": booking["venue"],
                    "status": booking["status"],
                    "date": booking["date"],
                }
            )
    columns = []
    for row in slots:
        start = str(row["StartTime"])[:5]
        end = str(row["EndTime"])[:5]
        columns.append(
            {
                "name": row["SlotName"],
                "time": start + "\u2013" + end,
                "events": grouped.get(row["TimeSlotID"], []),
            }
        )
    return columns


def time_slots():
    rows = _fetch(
        """
        SELECT TimeSlotID, SlotName, StartTime, EndTime
        FROM MeetingTimeSlot
        ORDER BY StartTime, TimeSlotID
        """
    )
    slots = []
    for row in rows:
        slots.append(
            {
                "id": row["TimeSlotID"],
                "name": row["SlotName"],
                "start": str(row["StartTime"])[:5],
                "end": str(row["EndTime"])[:5],
            }
        )
    return slots


def attendees(event_id):
    rows = _fetch(
        """
        SELECT
            a.AttendanceID,
            a.GuestID,
            a.AttendanceStatus,
            a.CheckInTime,
            g.guestFirstName,
            g.guestLastName
        FROM EventAttendance AS a
        JOIN guest AS g ON g.guestID = a.GuestID
        WHERE a.EventID = ?
        ORDER BY g.guestLastName, g.guestFirstName, a.AttendanceID
        """,
        (event_id,),
    )
    people = []
    for row in rows:
        people.append(
            {
                "id": row["AttendanceID"],
                "guest_id": row["GuestID"],
                "name": row["guestFirstName"] + " " + row["guestLastName"],
                "status": row["AttendanceStatus"],
                "check_in": row["CheckInTime"] or "",
            }
        )
    return people


def access_cards(query):
    sql = """
    SELECT
        card.CardID,
        card.CardStatus,
        card.IssueDate,
        card.ExpirationDate,
        g.guestID,
        g.guestFirstName,
        g.guestLastName
    FROM AccessCard AS card
    JOIN guest AS g ON g.guestID = card.GuestID
    """
    params = ()
    if query:
        sql += """
        WHERE g.guestFirstName LIKE ?
           OR g.guestLastName LIKE ?
           OR (g.guestFirstName || ' ' || g.guestLastName) LIKE ?
           OR CAST(card.CardID AS TEXT) = ?
           OR CAST(g.guestID AS TEXT) = ?
        """
        pattern = _pattern(query)
        params = (pattern, pattern, pattern, query.strip(), query.strip())
    sql += " ORDER BY card.CardID"
    cards = []
    for row in _fetch(sql, params):
        cards.append(
            {
                "card_id": row["CardID"],
                "guest_id": row["guestID"],
                "guest": row["guestFirstName"] + " " + row["guestLastName"],
                "status": row["CardStatus"],
                "issued": row["IssueDate"],
                "expires": row["ExpirationDate"],
            }
        )
    return cards


def access_logs(query):
    sql = """
    SELECT
        log.AccessLogID,
        log.AccessTime,
        log.AccessDirection,
        log.AccessGranted,
        card.CardID,
        g.guestFirstName,
        g.guestLastName,
        h.hotelName,
        room.roomNumber,
        room.roomType
    FROM AccessLog AS log
    JOIN AccessCard AS card ON card.CardID = log.CardID
    JOIN guest AS g ON g.guestID = card.GuestID
    JOIN RoomDetail AS room ON room.roomID = log.RoomID
    JOIN Wings AS w ON w.wingID = room.wingID
    JOIN Building AS b ON b.buildingID = w.buildingID
    JOIN Hotel AS h ON h.hotelID = b.hotelID
    """
    params = ()
    if query:
        sql += """
        WHERE g.guestFirstName LIKE ?
           OR g.guestLastName LIKE ?
           OR (g.guestFirstName || ' ' || g.guestLastName) LIKE ?
           OR room.roomNumber LIKE ?
           OR CAST(card.CardID AS TEXT) = ?
        """
        pattern = _pattern(query)
        params = (pattern, pattern, pattern, pattern, query.strip())
    sql += " ORDER BY log.AccessTime DESC, log.AccessLogID DESC"
    logs = []
    for row in _fetch(sql, params):
        granted = "Granted" if row["AccessGranted"] else "Denied"
        logs.append(
            {
                "log_id": row["AccessLogID"],
                "when": row["AccessTime"],
                "guest": row["guestFirstName"] + " " + row["guestLastName"],
                "card_id": row["CardID"],
                "room": _property(row["hotelName"]) + " " + row["roomNumber"],
                "room_type": row["roomType"],
                "direction": row["AccessDirection"],
                "result": granted,
            }
        )
    return logs


def _booking(row):
    venue = row["roomType"] + " " + row["roomNumber"]
    return {
        "id": row["BookingID"],
        "slot_id": row["TimeSlotID"],
        "date": row["BookingDate"],
        "status": row["BookingStatus"],
        "slot": row["SlotName"],
        "venue": _property(row["hotelName"]) + " · " + venue,
        "capacity": row["meetingCapacity"],
    }


def _host(row):
    if row["organizationName"]:
        return row["organizationName"]
    if row["guestFirstName"]:
        return row["guestFirstName"] + " " + row["guestLastName"]
    return "Host not recorded"


def _timing(end):
    if end < datetime.datetime.now():
        return "Past"
    return "Upcoming"


def _parsed(value):
    return datetime.datetime.fromisoformat(str(value))


def _width(part, total):
    if not total:
        return 0
    return round(100 * part / total)


def _property(hotel_name):
    if hotel_name == "Last Resort Lake Tahoe":
        return "Lake Tahoe"
    if hotel_name == "Last Resort Sedona":
        return "Sedona"
    return hotel_name


def _pattern(query):
    cleaned = query.strip().replace("\\", "").replace("%", "").replace("_", "")
    return "%" + cleaned + "%"


def _fetch(sql, params=()):
    connection = db.get_connection()
    try:
        return connection.execute(sql, params).fetchall()
    finally:
        connection.close()
