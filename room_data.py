"""Read rooms and event spaces from last_resort_v3.db.

These functions only run SELECT statements. A writable transaction
may pass its own connection into the availability check so the
check and the later insert share one lock.

roomID is the identifier used in links. roomNumber is only the
number printed on the card, because the same number exists at
both hotels.
"""

import db
import data

# Filter values from the website, and the hotelName stored in Hotel.
HOTEL_NAMES = {
    "Lake Tahoe": "Last Resort Lake Tahoe",
    "Sedona": "Last Resort Sedona",
}

# Shared FROM clause. RoomCategory is included so each room keeps
# the bed installation recorded for its type (Permanent, Foldaway, or None).
ROOM_FROM = """
FROM RoomDetail AS r
JOIN Wings AS w ON w.wingID = r.wingID
JOIN Building AS b ON b.buildingID = w.buildingID
JOIN Hotel AS h ON h.hotelID = b.hotelID
JOIN RoomCategory AS c ON c.roomType = r.roomType
"""

# The public labels are not stored in roomType. Classic King and
# Double Queen come from roomBed. Luxury Suite is a Suite.
# Meeting Room is the display name for roomType Meeting.
TYPE_FILTER = """
AND (
    ? = 'All'
    OR (? = 'Classic King' AND r.roomType = 'Sleeping'
        AND EXISTS (
            SELECT 1 FROM roomBed AS king_bed
            WHERE king_bed.roomID = r.roomID
              AND king_bed.bedSize = 'King'
              AND king_bed.bedQuantity = 1
        )
        AND NOT EXISTS (
            SELECT 1 FROM roomBed AS other_bed
            WHERE other_bed.roomID = r.roomID
              AND other_bed.bedSize != 'King'
        ))
    OR (? = 'Double Queen' AND r.roomType = 'Sleeping'
        AND EXISTS (
            SELECT 1 FROM roomBed AS queen_bed
            WHERE queen_bed.roomID = r.roomID
              AND queen_bed.bedSize = 'Queen'
              AND queen_bed.bedQuantity = 2
        )
        AND NOT EXISTS (
            SELECT 1 FROM roomBed AS other_bed
            WHERE other_bed.roomID = r.roomID
              AND other_bed.bedSize != 'Queen'
        ))
    OR (? = 'Luxury Suite' AND r.roomType = 'Suite')
    OR (? = 'Meeting Room' AND r.roomType = 'Meeting')
    OR (? = 'Ballroom' AND r.roomType = 'Ballroom')
    OR (? = 'Pool Patio' AND r.roomType = 'Pool Patio')
    OR (? = 'Courtyard' AND r.roomType = 'Courtyard')
)
"""


def inventory_counts():
    """Count every room and event space, with no filters applied."""
    connection = db.get_connection()
    try:
        row = connection.execute(
            """
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN roomType = 'Sleeping' THEN 1 ELSE 0 END) AS sleeping,
                SUM(CASE WHEN roomType = 'Suite' THEN 1 ELSE 0 END) AS suites,
                SUM(CASE WHEN roomType NOT IN ('Sleeping', 'Suite') THEN 1 ELSE 0 END) AS facilities
            FROM RoomDetail
            """
        ).fetchone()
    finally:
        connection.close()
    return {
        "total": row["total"],
        "sleeping": row["sleeping"],
        "suites": row["suites"],
        "facilities": row["facilities"],
    }


def public_rooms(filters):
    """Sleeping rooms and suites whose recorded status is Available.

    Available means the room record is in service. It does not mean
    the room is free for a particular arrival and departure date.
    """
    hotel_name = HOTEL_NAMES.get(filters["property"], "")
    bed = filters["bed"]
    params = (
        filters["property"],
        hotel_name,
        int(filters["guests"]),
        int(filters["price"]),
        bed,
        bed,
    )
    params = params + _type_params(filters["room_type"])
    where = """
    WHERE r.roomType IN ('Sleeping', 'Suite')
      AND r.roomStatus = 'Available'
      AND (? = 'All' OR h.hotelName = ?)
      AND r.sleepingCapacity >= ?
      AND r.baseRate <= ?
      AND (
            ? = 'All'
            OR EXISTS (
                SELECT 1 FROM roomBed AS bed_choice
                WHERE bed_choice.roomID = r.roomID
                  AND bed_choice.bedSize = ?
            )
      )
    """ + TYPE_FILTER
    return _load_rooms(where, params)


def public_room(room_id):
    """One guest room, looked up by roomID. Facilities are excluded."""
    where = """
    WHERE r.roomID = ?
      AND r.roomType IN ('Sleeping', 'Suite')
      AND r.roomStatus = 'Available'
    """
    rooms = _load_rooms(where, (room_id,))
    if not rooms:
        return None
    return rooms[0]


# Shared occupancy tests. Checkout day is free. A confirmed event booking
# on a date inside the stay blocks that room. The assignment test can ignore
# one assignment so a room change is not blocked by itself.
OCCUPIED_SQL = """
      AND NOT EXISTS (
            SELECT 1
            FROM RoomAssignment AS assigned
            JOIN ReservationPreferenceSleeping AS pref
              ON pref.preferenceSID = assigned.reservationPreferenceID
            WHERE assigned.roomID = r.roomID
              AND pref.checkInDate < ?
              AND pref.checkOutDate > ?
              AND (? IS NULL OR assigned.assignmentID != ?)
      )
      AND NOT EXISTS (
            SELECT 1
            FROM Stay AS stay
            JOIN RoomAssignment AS assigned
              ON assigned.assignmentID = stay.assignmentID
            WHERE assigned.roomID = r.roomID
              AND date(stay.actualCheckIn) < ?
              AND (
                    stay.actualCheckOut IS NULL
                    OR date(stay.actualCheckOut) > ?
              )
      )
      AND NOT EXISTS (
            SELECT 1
            FROM EventRoomBooking AS booking
            WHERE booking.RoomID = r.roomID
              AND booking.BookingStatus = 'Confirmed'
              AND booking.BookingDate >= ?
              AND booking.BookingDate < ?
      )
"""


def available_rooms(property_name, arrival, departure, guests, room_label):
    """In-service rooms with no overlapping assignment, stay, or confirmed booking.

    The date tests follow the supplied two-queen availability statement:
    an existing assignment or stay overlaps when it starts before departure
    and ends after arrival. A confirmed event booking overlaps when its
    date is on or after arrival and before departure.

    A reservation that has no room assignment does not block a specific room,
    because there is no roomID to compare. Room status Available means the
    room is in service. It is not, by itself, proof of an open date.
    """
    hotel_name = HOTEL_NAMES.get(property_name, "")
    selected = room_label
    if selected == "Any room":
        selected = "All"
    params = _availability_params(
        guests, property_name, hotel_name, arrival, departure, None
    )
    params = params + _type_params(selected)
    where = _availability_where("") + TYPE_FILTER
    return _load_rooms(where, params)


def sleeping_room_available(
    connection,
    room_id,
    property_name,
    arrival,
    departure,
    guests,
    room_label,
    exclude_assignment_id=None,
):
    """Return one in-service room row when it is free for these dates.

    property_name may be All. room_label may be Any room. The connection
    can be the open write transaction.
    """
    if property_name in ("", "All", None):
        hotel_name = ""
        property_key = "All"
    else:
        hotel_name = HOTEL_NAMES.get(property_name, "")
        property_key = property_name
    selected = room_label or "All"
    if selected == "Any room":
        selected = "All"
    params = _availability_params(
        guests,
        property_key,
        hotel_name,
        arrival,
        departure,
        exclude_assignment_id,
    )
    params = params + (room_id,) + _type_params(selected)
    row = connection.execute(
        """
        SELECT
            r.roomID,
            r.roomNumber,
            r.roomType,
            r.sleepingCapacity,
            r.meetingCapacity,
            r.roomStatus,
            h.hotelName
        """
        + ROOM_FROM
        + _availability_where("AND r.roomID = ?")
        + TYPE_FILTER,
        params,
    ).fetchone()
    return row


def available_room_choices(
    arrival, departure, guests, bed_size, bed_quantity, exclude_assignment_id=None
):
    """Staff list of sleeping rooms free for one preference."""
    params = _availability_params(
        guests, "All", "", arrival, departure, exclude_assignment_id
    )
    bed_params = (bed_size, bed_size, bed_quantity)
    connection = db.get_connection()
    try:
        rows = connection.execute(
            """
            SELECT r.roomID, r.roomNumber, r.roomType, h.hotelName
            """
            + ROOM_FROM
            + _availability_where("")
            + """
              AND (
                    ? IS NULL
                    OR EXISTS (
                        SELECT 1
                        FROM roomBed AS bed
                        WHERE bed.roomID = r.roomID
                          AND bed.bedSize = ?
                          AND bed.bedQuantity >= ?
                    )
              )
            ORDER BY h.hotelID, r.roomNumber
            """,
            params + bed_params,
        ).fetchall()
    finally:
        connection.close()
    choices = []
    for row in rows:
        choices.append(
            {
                "id": row["roomID"],
                "label": _short_hotel(row["hotelName"])
                + " "
                + row["roomNumber"]
                + " · "
                + row["roomType"],
            }
        )
    return choices


def all_room_options():
    """Every room and facility, for staff forms that must name a roomID."""
    connection = db.get_connection()
    try:
        rows = connection.execute(
            """
            SELECT r.roomID, r.roomNumber, r.roomType, h.hotelName
            """
            + ROOM_FROM
            + """
            ORDER BY h.hotelID, r.roomNumber
            """
        ).fetchall()
    finally:
        connection.close()
    options = []
    for row in rows:
        options.append(
            {
                "id": row["roomID"],
                "label": _short_hotel(row["hotelName"])
                + " "
                + row["roomNumber"]
                + " · "
                + row["roomType"],
            }
        )
    return options


def _availability_where(extra_sql):
    return (
        """
    WHERE r.roomType IN ('Sleeping', 'Suite')
      AND r.roomStatus = 'Available'
      AND r.sleepingCapacity >= ?
      AND (? = 'All' OR h.hotelName = ?)
    """
        + OCCUPIED_SQL
        + extra_sql
    )


def _availability_params(
    guests, property_name, hotel_name, arrival, departure, exclude_assignment_id
):
    return (
        guests,
        property_name,
        hotel_name,
        departure,
        arrival,
        exclude_assignment_id,
        exclude_assignment_id,
        departure,
        arrival,
        arrival,
        departure,
    )


def preview_rooms():
    """Three Lake Tahoe cards: Classic King, Double Queen, Luxury Suite.

    Each card is the first Available room of that label, in room-number
    order. Photographs still come from data.py.
    """
    rooms = public_rooms(
        {
            "property": "Lake Tahoe",
            "room_type": "All",
            "guests": "1",
            "bed": "All",
            "price": "500",
        }
    )
    chosen = []
    for label in ("Classic King", "Double Queen", "Luxury Suite"):
        for room in rooms:
            if room["type"] == label:
                chosen.append(room)
                break
    return chosen


def staff_rooms(filters):
    """Every sleeping room and suite, including repair and renovation."""
    return _staff_query(
        filters,
        "r.roomType IN ('Sleeping', 'Suite')",
    )


def staff_facilities(filters):
    """Meeting rooms, ballrooms, the pool patio, and the courtyard."""
    return _staff_query(
        filters,
        "r.roomType IN ('Meeting', 'Ballroom', 'Pool Patio', 'Courtyard')",
    )


def _staff_query(filters, group_sql):
    hotel_name = HOTEL_NAMES.get(filters["property"], "")
    selected_type = filters["kind"]
    if selected_type == "All types":
        selected_type = "All"
    params = (
        filters["property"],
        hotel_name,
        filters["status"],
        filters["status"],
    )
    params = params + _type_params(selected_type)
    where = (
        "WHERE "
        + group_sql
        + """
      AND (? = 'All' OR h.hotelName = ?)
      AND (? = 'All statuses' OR r.roomStatus = ?)
    """
        + TYPE_FILTER
    )
    return _load_rooms(where, params)


def _type_params(selected):
    """TYPE_FILTER compares the same choice once in each branch."""
    return (selected,) * 8


def _load_rooms(where_sql, params):
    connection = db.get_connection()
    try:
        rows = connection.execute(
            """
            SELECT
                r.roomID,
                r.roomNumber,
                r.roomType,
                r.sleepingCapacity,
                r.meetingCapacity,
                r.baseRate,
                r.roomStatus,
                r.smokingStatus,
                r.hasToilet,
                r.hasBath,
                h.hotelName,
                b.buildingName,
                w.wingName,
                w.nearPool,
                w.nearGarage,
                w.handicapAccess,
                c.bedType
            """
            + ROOM_FROM
            + where_sql
            + """
            ORDER BY h.hotelID, b.buildingID, r.roomNumber
            """,
            params,
        ).fetchall()
        bed_rows = connection.execute(
            """
            SELECT roomID, bedSize, bedQuantity
            FROM roomBed
            ORDER BY roomID, bedSize
            """
        ).fetchall()
        adjacency_rows = connection.execute(
            """
            SELECT
                a.roomID1,
                a.roomID2,
                a.isMovableWall,
                h1.hotelName AS hotel1,
                r1.roomNumber AS number1,
                h2.hotelName AS hotel2,
                r2.roomNumber AS number2
            FROM roomAdjacency AS a
            JOIN RoomDetail AS r1 ON r1.roomID = a.roomID1
            JOIN Wings AS w1 ON w1.wingID = r1.wingID
            JOIN Building AS b1 ON b1.buildingID = w1.buildingID
            JOIN Hotel AS h1 ON h1.hotelID = b1.hotelID
            JOIN RoomDetail AS r2 ON r2.roomID = a.roomID2
            JOIN Wings AS w2 ON w2.wingID = r2.wingID
            JOIN Building AS b2 ON b2.buildingID = w2.buildingID
            JOIN Hotel AS h2 ON h2.hotelID = b2.hotelID
            """
        ).fetchall()
    finally:
        connection.close()

    beds_by_room = {}
    for bed in bed_rows:
        beds_by_room.setdefault(bed["roomID"], []).append(bed)
    neighbors = {}
    for item in adjacency_rows:
        left = _neighbor_text(item["hotel2"], item["number2"], item["isMovableWall"])
        right = _neighbor_text(item["hotel1"], item["number1"], item["isMovableWall"])
        neighbors.setdefault(item["roomID1"], []).append(left)
        neighbors.setdefault(item["roomID2"], []).append(right)

    rooms = []
    for row in rows:
        rooms.append(
            _room_record(
                row,
                beds_by_room.get(row["roomID"], []),
                neighbors.get(row["roomID"], []),
            )
        )
    return rooms


def _neighbor_text(hotel_name, room_number, movable):
    label = _short_hotel(hotel_name) + " " + room_number
    if movable:
        return label + " (movable wall)"
    return label


def _room_record(row, bed_rows, neighbors=None):
    """Turn one SQL row into the field names the templates already use."""
    label = _display_label(row["roomType"], bed_rows)
    property_name = _short_hotel(row["hotelName"])
    if row["roomType"] in ("Sleeping", "Suite"):
        capacity = row["sleepingCapacity"]
        name = property_name + " " + label
    else:
        capacity = row["meetingCapacity"]
        name = label + " " + row["roomNumber"]

    return {
        "id": row["roomID"],
        "number": row["roomNumber"],
        "name": name,
        "property": property_name,
        "building": row["buildingName"],
        "wing": row["wingName"],
        "type": label,
        "room_type": row["roomType"],
        "beds": _beds_text(bed_rows),
        "bed_installation": row["bedType"],
        "capacity": capacity,
        "rate": _whole_number(row["baseRate"]),
        "status": row["roomStatus"],
        "smoking": row["smokingStatus"],
        "bathroom": _bathroom_text(row["hasBath"], row["hasToilet"]),
        "image": data.room_photo(property_name, label),
        "near_pool": "Near the pool" if row["nearPool"] else "Not near the pool",
        "near_garage": "Near the garage" if row["nearGarage"] else "Not near the garage",
        "accessible": (
            "Wing has step-free access"
            if row["handicapAccess"]
            else "Wing is not marked step-free"
        ),
        "adjacencies": neighbors or [],
    }


def _display_label(room_type, bed_rows):
    if room_type == "Suite":
        return "Luxury Suite"
    if room_type == "Sleeping":
        if _one_bed(bed_rows, "King", 1):
            return "Classic King"
        if _one_bed(bed_rows, "Queen", 2):
            return "Double Queen"
        return "Sleeping"
    if room_type == "Meeting":
        return "Meeting Room"
    return room_type


def _one_bed(bed_rows, size, quantity):
    return (
        len(bed_rows) == 1
        and bed_rows[0]["bedSize"] == size
        and bed_rows[0]["bedQuantity"] == quantity
    )


def _beds_text(bed_rows):
    if not bed_rows:
        return ""
    if len(bed_rows) == 1:
        quantity = bed_rows[0]["bedQuantity"]
        size = bed_rows[0]["bedSize"]
        unit = "bed" if quantity == 1 else "beds"
        return str(quantity) + " " + size + " " + unit
    parts = []
    for bed in bed_rows:
        size = bed["bedSize"]
        if size == "Regular":
            size = "regular"
        parts.append(str(bed["bedQuantity"]) + " " + size)
    return " + ".join(parts) + " bed"


def _bathroom_text(has_bath, has_toilet):
    if has_bath and has_toilet:
        return "Bath and toilet"
    if has_toilet:
        return "Toilet"
    if has_bath:
        return "Bath"
    return "None recorded"


def _short_hotel(hotel_name):
    if hotel_name == "Last Resort Lake Tahoe":
        return "Lake Tahoe"
    if hotel_name == "Last Resort Sedona":
        return "Sedona"
    return hotel_name


def _whole_number(value):
    number = float(value)
    if number == int(number):
        return int(number)
    return number
