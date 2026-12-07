"""Counts for the staff overview. Every figure is a SELECT."""

import datetime

import db
import guest_data


def load():
    connection = db.get_connection()
    try:
        counts = connection.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM Hotel) AS hotels,
                (SELECT COUNT(*) FROM RoomDetail) AS rooms,
                (SELECT COUNT(*) FROM RoomDetail WHERE roomStatus = 'Available') AS available,
                (SELECT COUNT(*) FROM RoomDetail WHERE roomStatus = 'Under Repair') AS under_repair,
                (SELECT COUNT(*) FROM RoomDetail WHERE roomStatus = 'Renovation') AS renovation,
                (SELECT COUNT(*) FROM guest) AS guests,
                (SELECT COUNT(*) FROM organization) AS organizations,
                (SELECT COUNT(*) FROM Reservation) AS reservations,
                (SELECT COUNT(*) FROM Stay) AS stays,
                (SELECT COUNT(*) FROM Stay WHERE actualCheckOut IS NOT NULL) AS completed_stays,
                (SELECT COUNT(*) FROM Event) AS events,
                (SELECT COUNT(*) FROM Event WHERE EndDateTime >= ?) AS events_not_ended,
                (SELECT COUNT(*) FROM Invoice) AS invoices,
                (SELECT COUNT(*) FROM Invoice WHERE status = 'Issued') AS issued_invoices,
                (SELECT COUNT(*) FROM Invoice WHERE status = 'Paid') AS paid_invoices,
                (SELECT COUNT(*) FROM PaymentEntry) AS payments,
                (SELECT ROUND(COALESCE(SUM(amount), 0), 2) FROM PaymentEntry) AS payment_total
            """,
            (datetime.datetime.now().isoformat(sep=" "),),
        ).fetchone()
        featured_row = connection.execute(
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
            ORDER BY e.EndDateTime DESC
            LIMIT 1
            """
        ).fetchone()
    finally:
        connection.close()

    hotels = counts["hotels"]
    rooms = counts["rooms"]
    available = counts["available"]
    repair = counts["under_repair"]
    renovation = counts["renovation"]
    repair_end = 0
    available_end = 0
    if rooms:
        available_end = round(100 * available / rooms, 2)
        repair_end = round(100 * (available + repair) / rooms, 2)

    if counts["events_not_ended"]:
        event_note = "Includes an event that has not ended."
    else:
        event_note = "Every recorded event has already ended."

    overview = {
        "date_label": datetime.date.today().strftime("%d %B %Y"),
        "properties": hotels,
        "properties_note": "Last Resort Lake Tahoe and Last Resort Sedona",
        "records": rooms,
        "records_note": (
            str(available)
            + " recorded Available, "
            + str(repair)
            + " under repair, "
            + str(renovation)
            + " renovation. Available is a room status, not an open date."
        ),
        "reservations": counts["reservations"],
        "reservations_note": "Recorded reservations. This is not an in-house count.",
        "events": counts["events"],
        "events_note": event_note,
        "registered_guests": counts["guests"],
        "organizations": counts["organizations"],
        "completed_stays": counts["completed_stays"],
        "stays": counts["stays"],
        "invoices": counts["invoices"],
        "issued_invoices": counts["issued_invoices"],
        "paid_invoices": counts["paid_invoices"],
        "payments": counts["payments"],
        "payment_total": f"${float(counts['payment_total']):,.2f}",
        "chart_total": rooms,
        "available": available,
        "under_repair": repair,
        "renovation": renovation,
        "available_end": available_end,
        "repair_end": repair_end,
    }
    featured = _featured(featured_row)
    recent = guest_data.search_reservations("", "All types", limit=8)
    return overview, featured, recent


def _featured(row):
    if row is None:
        return None
    end = datetime.datetime.fromisoformat(str(row["EndDateTime"]))
    start = datetime.datetime.fromisoformat(str(row["StartDateTime"]))
    if end < datetime.datetime.now():
        heading = "Most recent event"
        kicker = "Historical record"
        status = "Past"
    else:
        heading = "Upcoming event"
        kicker = "Has not ended"
        status = "Upcoming"
    if row["organizationName"]:
        host = row["organizationName"]
    elif row["guestFirstName"]:
        host = row["guestFirstName"] + " " + row["guestLastName"]
    else:
        host = "Host not recorded"
    return {
        "id": row["EventID"],
        "heading": heading,
        "kicker": kicker,
        "status": status,
        "name": row["EventName"],
        "when": start.strftime("%d %B %Y") + " · " + start.strftime("%H:%M") + "–" + end.strftime("%H:%M"),
        "host": host,
        "attendance": row["EstimatedAttendance"],
        "hotel_guests": row["EstimatedHotelGuests"],
    }
