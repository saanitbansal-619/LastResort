"""Run the 15 supplied reports in queries_v3.sql.

The statements are read from that file and executed unchanged.
This module does not rewrite, parameterize, or save over the file.
Each report keeps the dates written into its SQL.
"""

from pathlib import Path

import db

QUERY_PATH = Path(__file__).resolve().parent / "queries_v3.sql"

# Titles describe the statement in file order. The SQL itself is not copied here.
REPORTS = [
    {
        "title": "Advance booking by customer type",
        "question": "How far ahead do individual guests and organizations book sleeping rooms?",
        "period": "All recorded sleeping-room preferences",
    },
    {
        "title": "Pool and garage preference match",
        "question": "Of the pool, garage, and parking requests, how many were assigned to a matching wing?",
        "period": "Assigned sleeping-room preferences",
    },
    {
        "title": "Repeat guests",
        "question": "Which guests have more than one completed stay, and how many nights did those stays cover?",
        "period": "Completed stays (checkout recorded)",
    },
    {
        "title": "Occupancy by building",
        "question": "What share of sleeping-room nights were occupied in each building? Out-of-service rooms stay in the inventory. The checkout day is not an occupied night.",
        "period": "14 September 2026 through 11 October 2026",
    },
    {
        "title": "Two-queen rooms for a sample stay",
        "question": "How many in-service two-queen rooms for four guests were free of assignment, stay, and confirmed event conflicts?",
        "period": "Arrival 11 November 2026, departure 15 November 2026",
    },
    {
        "title": "Confirmed seats below estimated attendance",
        "question": "Where is confirmed meeting-room capacity lower than the event's estimated attendance?",
        "period": "All confirmed bookings",
    },
    {
        "title": "Checkouts by property",
        "question": "How many stays checked out in the reporting window, and how long were those completed visits?",
        "period": "Checkout from 14 September 2026 until 12 October 2026",
    },
    {
        "title": "Service category revenue",
        "question": "What is the recorded pre-tax charge total for each service category? This is not a payment total.",
        "period": "All recorded charges",
    },
    {
        "title": "Outstanding invoice balances",
        "question": "Which accounts still owe money on invoices that are not marked paid? Tax is included. Only payments linked to an invoice are subtracted. An unapplied deposit is separate.",
        "period": "Invoices whose status is not Paid",
    },
    {
        "title": "Allocated charges by account type",
        "question": "How were pre-tax charges allocated across individual, organization, and event accounts?",
        "period": "All charge allocations",
    },
    {
        "title": "Event attendance in the reporting window",
        "question": "For events that started in the window, how many attendance rows are registered, checked in, or cancelled? Estimated attendance is a separate forecast.",
        "period": "Events starting from 14 September 2026 until 12 October 2026",
    },
    {
        "title": "Confirmed bookings by time slot",
        "question": "How many confirmed room bookings fell in each meeting time slot, including slots with none?",
        "period": "Booking dates from 14 September 2026 until 12 October 2026",
    },
    {
        "title": "Estimated hotel guests by event type",
        "question": "How many events of each type were forecast, and how many overnight hotel guests did those forecasts expect? These are estimates, not stays.",
        "period": "Events starting from 14 September 2026 until 12 October 2026",
    },
    {
        "title": "Pending guest messages",
        "question": "Which front-desk messages are still undelivered? A message with no matched stay still needs to be matched before it can be delivered.",
        "period": "Messages with no delivery time",
    },
    {
        "title": "Privacy directory",
        "question": "Which guests in house at the demo time had explicitly opted in to a whereabouts directory? Guests without that opt-in are omitted.",
        "period": "As of 3 October 2026, 17:00",
    },
]

MONEY_COLUMNS = {
    "revenue",
    "lowestRate",
    "amountOwed",
    "amountAllocated",
}
PERCENT_COLUMNS = {"matchPct", "grossOccupancyPct"}
CHART_COLUMNS = (
    "matchPct",
    "grossOccupancyPct",
    "revenue",
    "amountAllocated",
    "expectedHotelGuests",
    "confirmedRoomBookings",
    "avgDaysInAdvance",
    "seatShortfall",
    "qualifyingRooms",
    "nightsStayed",
)

LABELS = {
    "CustomerType": "Customer type",
    "totalBookings": "Bookings",
    "avgDaysInAdvance": "Average days in advance",
    "preference": "Preference",
    "requestedRooms": "Requested rooms",
    "matchedRooms": "Matched rooms",
    "matchPct": "Match percent",
    "guestID": "Guest ID",
    "guestFirstName": "First name",
    "guestLastName": "Last name",
    "totalStays": "Stays",
    "totalNightsStayed": "Nights stayed",
    "hotelName": "Property",
    "buildingName": "Building",
    "overnightRooms": "Sleeping rooms",
    "occupiedRoomNights": "Occupied room nights",
    "grossRoomNights": "Gross room nights",
    "grossOccupancyPct": "Gross occupancy",
    "qualifyingRooms": "Qualifying rooms",
    "lowestRate": "Lowest base rate",
    "EventName": "Event",
    "BookingDate": "Booking date",
    "SlotName": "Time slot",
    "EstimatedAttendance": "Estimated attendance",
    "confirmedSeats": "Confirmed seats",
    "seatShortfall": "Seat shortfall",
    "completedStays": "Completed stays",
    "nightsStayed": "Nights stayed",
    "averageNights": "Average nights",
    "category": "Service category",
    "numCharges": "Charges",
    "revenue": "Recorded charge total",
    "accountID": "Account ID",
    "accountType": "Account type",
    "amountOwed": "Amount owed",
    "amountAllocated": "Amount allocated",
    "StartDateTime": "Start",
    "registered": "Registered",
    "checkedIn": "Checked in",
    "cancelled": "Cancelled",
    "confirmedRoomBookings": "Confirmed bookings",
    "EventType": "Event type",
    "eventCount": "Events",
    "expectedHotelGuests": "Estimated hotel guests",
    "messageID": "Message ID",
    "intendedRecipient": "Recipient",
    "senderName": "Sender",
    "callbackContact": "Callback",
    "messageText": "Message",
    "receivedAt": "Received",
    "nextStep": "Next step",
}


def load_statements():
    """Split queries_v3.sql into individual statements, leaving the file untouched."""
    text = QUERY_PATH.read_text(encoding="utf-8")
    statements = []
    current = []
    for line in text.splitlines():
        if line.strip().startswith("--"):
            continue
        if line.strip() == "":
            continue
        current.append(line)
        if line.strip().endswith(";"):
            statements.append("\n".join(current).strip())
            current = []
    if current:
        statements.append("\n".join(current).strip())
    return statements


def reports():
    """Pair each supplied statement with its title. Raises if the file shape changes."""
    statements = load_statements()
    if len(statements) != len(REPORTS):
        raise RuntimeError(
            "queries_v3.sql has "
            + str(len(statements))
            + " statements, and the report list has "
            + str(len(REPORTS))
            + "."
        )
    paired = []
    for index, spec in enumerate(REPORTS):
        item = dict(spec)
        item["number"] = index + 1
        item["sql"] = statements[index]
        paired.append(item)
    return paired


def run(index):
    """Execute one supplied statement and format the result for a template."""
    spec = reports()[index]
    connection = db.get_connection()
    try:
        cursor = connection.execute(spec["sql"])
        columns = [item[0] for item in cursor.description]
        raw_rows = cursor.fetchall()
    finally:
        connection.close()

    headers = [_label(name) for name in columns]
    display_rows = []
    for raw in raw_rows:
        display_rows.append([_format(columns[i], raw[i]) for i in range(len(columns))])

    return {
        "number": spec["number"],
        "title": spec["title"],
        "question": spec["question"],
        "period": spec["period"],
        "headers": headers,
        "rows": display_rows,
        "chart": _chart(columns, raw_rows),
    }


def _label(name):
    if name in LABELS:
        return LABELS[name]
    folded = name.lower()
    for key, value in LABELS.items():
        if key.lower() == folded:
            return value
    return name


def _format(column, value):
    if value is None:
        return "—"
    if column in PERCENT_COLUMNS:
        return f"{float(value):,.1f}%"
    if column in MONEY_COLUMNS:
        return f"${float(value):,.2f}"
    if isinstance(value, float):
        if value == int(value):
            return f"{int(value):,}"
        return f"{value:,.2f}"
    return value


def _chart(columns, raw_rows):
    """Use the existing bar chart when a report is short enough to read that way."""
    if not raw_rows or len(raw_rows) > 12:
        return None
    value_name = None
    for name in CHART_COLUMNS:
        if name in columns:
            value_name = name
            break
    if value_name is None:
        return None
    label_name = None
    for name in columns:
        if name != value_name:
            sample = raw_rows[0][name]
            if isinstance(sample, str):
                label_name = name
                break
    if label_name is None:
        return None
    values = []
    for row in raw_rows:
        number = row[value_name]
        if number is None:
            number = 0
        values.append(float(number))
    largest = max(values) if values else 0
    if largest <= 0:
        largest = 1
    bars = []
    for row, number in zip(raw_rows, values):
        bars.append(
            {
                "label": row[label_name],
                "width": round(100 * number / largest),
                "display": _format(value_name, row[value_name]),
            }
        )
    return {"caption": LABELS.get(value_name, value_name), "bars": bars}
