"""Guest, reservation, stay, directory, and message reads.

Search text is bound as a parameter. Guest IDs are the database keys.
A missing privacy choice is treated as private for the directory.
"""

import datetime

import db
import report_data


def search_guests(query):
    """Guest directory rows. IDs are not renumbered after a search."""
    sql = """
    SELECT
        g.guestID,
        g.guestFirstName,
        g.guestLastName,
        g.guestPhone,
        g.guestEmail,
        c.customerType,
        o.organizationName
    FROM guest AS g
    JOIN customer AS c ON c.customerID = g.guestID
    LEFT JOIN organization AS o ON o.representativeGuestID = g.guestID
    """
    params = ()
    if query:
        sql += """
        WHERE g.guestFirstName LIKE ?
           OR g.guestLastName LIKE ?
           OR (g.guestFirstName || ' ' || g.guestLastName) LIKE ?
           OR g.guestEmail LIKE ?
           OR g.guestPhone LIKE ?
           OR CAST(g.guestID AS TEXT) = ?
           OR IFNULL(o.organizationName, '') LIKE ?
        """
        pattern = _pattern(query)
        params = (pattern, pattern, pattern, pattern, pattern, query.strip(), pattern)
    sql += " ORDER BY g.guestLastName, g.guestFirstName, g.guestID"
    rows = _fetch(sql, params)
    guests = []
    for row in rows:
        guests.append(
            {
                "guest_id": row["guestID"],
                "name": row["guestFirstName"] + " " + row["guestLastName"],
                "phone": row["guestPhone"],
                "email": row["guestEmail"],
                "customer_type": row["customerType"],
                "organization": row["organizationName"] or "—",
            }
        )
    return guests


def guest_detail(guest_id):
    """One guest, plus the reservations and stays already on file."""
    rows = _fetch(
        """
        SELECT
            g.guestID,
            g.guestFirstName,
            g.guestLastName,
            g.guestPhone,
            g.guestEmail,
            c.customerType,
            o.organizationName
        FROM guest AS g
        JOIN customer AS c ON c.customerID = g.guestID
        LEFT JOIN organization AS o ON o.representativeGuestID = g.guestID
        WHERE g.guestID = ?
        """,
        (guest_id,),
    )
    if not rows:
        return None
    row = rows[0]
    reservations = search_reservations("", "All types", customer_id=guest_id)
    stays = search_stays("", guest_id=guest_id)
    return {
        "guest_id": row["guestID"],
        "name": row["guestFirstName"] + " " + row["guestLastName"],
        "phone": row["guestPhone"],
        "email": row["guestEmail"],
        "customer_type": row["customerType"],
        "organization": row["organizationName"] or "—",
        "reservations": reservations,
        "stays": stays[:8],
        "stay_count": len(stays),
    }


def search_reservations(
    query, reservation_type, customer_id=None, reservation_id=None, limit=None
):
    """Reservation records. A missing assignment is reported, not invented."""
    sql = """
    SELECT
        r.reservationID,
        r.reservationType,
        r.dateResMade,
        r.customerID,
        r.billingParty,
        CASE
            WHEN g.guestID IS NOT NULL
                THEN g.guestFirstName || ' ' || g.guestLastName
            ELSE o.organizationName
        END AS customer_name,
        (
            SELECT MIN(pref.checkInDate)
            FROM ReservationPreference AS rp
            JOIN ReservationPreferenceSleeping AS pref
              ON pref.preferenceSID = rp.reservationPreferenceID
            WHERE rp.reservationID = r.reservationID
        ) AS check_in,
        (
            SELECT MAX(pref.checkOutDate)
            FROM ReservationPreference AS rp
            JOIN ReservationPreferenceSleeping AS pref
              ON pref.preferenceSID = rp.reservationPreferenceID
            WHERE rp.reservationID = r.reservationID
        ) AS check_out,
        (
            SELECT GROUP_CONCAT(
                CASE h.hotelName
                    WHEN 'Last Resort Lake Tahoe' THEN 'Lake Tahoe '
                    WHEN 'Last Resort Sedona' THEN 'Sedona '
                    ELSE ''
                END || room.roomNumber,
                ', '
            )
            FROM ReservationPreference AS rp
            JOIN RoomAssignment AS assigned
              ON assigned.reservationPreferenceID = rp.reservationPreferenceID
            JOIN RoomDetail AS room ON room.roomID = assigned.roomID
            JOIN Wings AS w ON w.wingID = room.wingID
            JOIN Building AS b ON b.buildingID = w.buildingID
            JOIN Hotel AS h ON h.hotelID = b.hotelID
            WHERE rp.reservationID = r.reservationID
        ) AS rooms
    FROM Reservation AS r
    LEFT JOIN guest AS g ON g.guestID = r.customerID
    LEFT JOIN organization AS o ON o.organizationID = r.customerID
    WHERE (? = 'All types' OR r.reservationType = ?)
    """
    params = [reservation_type, reservation_type]
    if reservation_id is not None:
        sql += " AND r.reservationID = ?"
        params.append(reservation_id)
    if customer_id is not None:
        sql += """
          AND (
                r.customerID = ?
                OR r.customerID IN (
                    SELECT organizationID
                    FROM organization
                    WHERE representativeGuestID = ?
                )
          )
        """
        params.extend([customer_id, customer_id])
    if query:
        sql += """
          AND (
                (g.guestFirstName || ' ' || g.guestLastName) LIKE ?
                OR IFNULL(o.organizationName, '') LIKE ?
                OR CAST(r.reservationID AS TEXT) = ?
                OR EXISTS (
                    SELECT 1
                    FROM ReservationPreference AS rp
                    JOIN RoomAssignment AS assigned
                      ON assigned.reservationPreferenceID = rp.reservationPreferenceID
                    JOIN RoomDetail AS room ON room.roomID = assigned.roomID
                    WHERE rp.reservationID = r.reservationID
                      AND room.roomNumber LIKE ?
                )
          )
        """
        pattern = _pattern(query)
        params.extend([pattern, pattern, query.strip(), pattern])
    sql += " ORDER BY r.dateResMade DESC, r.reservationID DESC"
    if limit is not None:
        sql += " LIMIT ?"
        params.append(int(limit))
    rows = _fetch(sql, params)
    reservations = []
    for row in rows:
        reservations.append(
            {
                "id": row["reservationID"],
                "customer": row["customer_name"] or "Customer " + str(row["customerID"]),
                "customer_id": row["customerID"],
                "type": row["reservationType"],
                "date_made": row["dateResMade"],
                "check_in": row["check_in"] or "—",
                "check_out": row["check_out"] or "—",
                "room": row["rooms"] or "Not assigned",
                "billing_party": row["billingParty"],
            }
        )
    return reservations


def reservation_detail(reservation_id):
    """Preferences and assignments for one reservation."""
    matches = search_reservations(
        "", "All types", reservation_id=reservation_id
    )
    if not matches:
        return None
    detail = dict(matches[0])
    detail["sleeping"] = _fetch_dicts(
        """
        SELECT
            pref.preferenceSID AS preference_id,
            pref.checkInDate AS check_in,
            pref.checkOutDate AS check_out,
            pref.guestsNum AS guests,
            pref.bedNum AS bed_count,
            pref.bedType AS bed_type,
            pref.proximityPref AS proximity,
            pref.locationPref AS location
        FROM ReservationPreference AS rp
        JOIN ReservationPreferenceSleeping AS pref
          ON pref.preferenceSID = rp.reservationPreferenceID
        WHERE rp.reservationID = ?
        ORDER BY pref.checkInDate
        """,
        (reservation_id,),
    )
    detail["meetings"] = _fetch_dicts(
        """
        SELECT
            pref.preferenceMID AS preference_id,
            pref.date AS meeting_date,
            pref.guestNum AS guests,
            pref.usageTime AS usage_time,
            pref.roomNum AS rooms_requested
        FROM ReservationPreference AS rp
        JOIN ReservationPreferenceMeeting AS pref
          ON pref.preferenceMID = rp.reservationPreferenceID
        WHERE rp.reservationID = ?
        ORDER BY pref.date
        """,
        (reservation_id,),
    )
    detail["assignments"] = _fetch_dicts(
        """
        SELECT
            assigned.assignmentID AS assignment_id,
            assigned.reservationPreferenceID AS preference_id,
            assigned.roomID AS room_id,
            room.roomNumber AS room_number,
            h.hotelName AS hotel_name,
            CASE
                WHEN EXISTS (
                    SELECT 1
                    FROM Stay AS stay
                    WHERE stay.assignmentID = assigned.assignmentID
                ) THEN 1
                ELSE 0
            END AS has_stay
        FROM RoomAssignment AS assigned
        JOIN ReservationPreference AS rp
          ON rp.reservationPreferenceID = assigned.reservationPreferenceID
        JOIN RoomDetail AS room ON room.roomID = assigned.roomID
        JOIN Wings AS w ON w.wingID = room.wingID
        JOIN Building AS b ON b.buildingID = w.buildingID
        JOIN Hotel AS h ON h.hotelID = b.hotelID
        WHERE rp.reservationID = ?
        ORDER BY assigned.assignmentID
        """,
        (reservation_id,),
    )
    for row in detail["sleeping"]:
        row["bed_type_value"] = row["bed_type"] or ""
        row["proximity_value"] = row["proximity"] or ""
        row["location_value"] = row["location"] or ""
        row["bed_type"] = row["bed_type"] or "—"
        row["proximity"] = row["proximity"] or "—"
        row["location"] = row["location"] or "—"
    return detail


def search_stays(query, guest_id=None):
    """Actual stays. These are separate from the reservation that preceded them."""
    sql = """
    SELECT
        s.stayID,
        s.guestID,
        s.actualCheckIn,
        s.actualCheckOut,
        g.guestFirstName,
        g.guestLastName,
        h.hotelName,
        room.roomNumber,
        room.roomID,
        p.keepWhereaboutsPrivate
    FROM Stay AS s
    JOIN guest AS g ON g.guestID = s.guestID
    JOIN RoomAssignment AS assigned ON assigned.assignmentID = s.assignmentID
    JOIN RoomDetail AS room ON room.roomID = assigned.roomID
    JOIN Wings AS w ON w.wingID = room.wingID
    JOIN Building AS b ON b.buildingID = w.buildingID
    JOIN Hotel AS h ON h.hotelID = b.hotelID
    LEFT JOIN StayPrivacy AS p ON p.stayID = s.stayID
    WHERE 1 = 1
    """
    params = []
    if guest_id is not None:
        sql += " AND s.guestID = ?"
        params.append(guest_id)
    if query:
        sql += """
          AND (
                g.guestFirstName LIKE ?
                OR g.guestLastName LIKE ?
                OR (g.guestFirstName || ' ' || g.guestLastName) LIKE ?
                OR CAST(s.stayID AS TEXT) = ?
                OR CAST(s.guestID AS TEXT) = ?
                OR room.roomNumber LIKE ?
          )
        """
        pattern = _pattern(query)
        params.extend([pattern, pattern, pattern, query.strip(), query.strip(), pattern])
    sql += " ORDER BY s.actualCheckIn DESC, s.stayID DESC"
    stays = []
    for row in _fetch(sql, params):
        property_name = _property(row["hotelName"])
        stays.append(
            {
                "stay_id": row["stayID"],
                "guest_id": row["guestID"],
                "guest": row["guestFirstName"] + " " + row["guestLastName"],
                "room": property_name + " " + row["roomNumber"],
                "room_id": row["roomID"],
                "check_in": row["actualCheckIn"],
                "check_out": row["actualCheckOut"] or "Not recorded",
                "duration": _nights(row["actualCheckIn"], row["actualCheckOut"]),
                "privacy": _privacy(row["keepWhereaboutsPrivate"]),
            }
        )
    return stays


def guest_options():
    """Names for staff dropdowns. Email addresses are not included."""
    rows = _fetch(
        """
        SELECT guestID, guestFirstName, guestLastName
        FROM guest
        ORDER BY guestLastName, guestFirstName, guestID
        """
    )
    return [
        {
            "id": row["guestID"],
            "name": row["guestFirstName"] + " " + row["guestLastName"],
        }
        for row in rows
    ]


def organization_options():
    rows = _fetch(
        """
        SELECT organizationID, organizationName
        FROM organization
        ORDER BY organizationName
        """
    )
    return [
        {"id": row["organizationID"], "name": row["organizationName"]}
        for row in rows
    ]


def undelivered_messages():
    """Operational queue for delivery actions. The report query is separate."""
    rows = _fetch(
        """
        SELECT
            m.messageID,
            m.hotelID,
            m.intendedRecipient,
            m.senderName,
            m.matchedStayID,
            m.receivedAt,
            h.hotelName
        FROM GuestMessage AS m
        JOIN Hotel AS h ON h.hotelID = m.hotelID
        WHERE m.deliveredAt IS NULL
        ORDER BY m.receivedAt, m.messageID
        """
    )
    messages = []
    for row in rows:
        messages.append(
            {
                "id": row["messageID"],
                "hotel_id": row["hotelID"],
                "hotel": _property(row["hotelName"]),
                "recipient": row["intendedRecipient"],
                "sender": row["senderName"],
                "stay_id": row["matchedStayID"],
                "received": row["receivedAt"],
            }
        )
    return messages


def directory():
    """Supplied opt-in directory for 3 October 2026 at 17:00."""
    return report_data.run(14)


def pending_messages():
    """Supplied queue of messages that have not been delivered."""
    return report_data.run(13)


def _privacy(value):
    if value is None:
        return "No choice recorded — treated as private"
    if value == 0:
        return "Opted in to the directory"
    return "Private"


def _nights(check_in, check_out):
    if not check_in or not check_out:
        return "Checkout not recorded"
    start = datetime.date.fromisoformat(str(check_in)[:10])
    end = datetime.date.fromisoformat(str(check_out)[:10])
    nights = (end - start).days
    if nights == 1:
        return "1 night"
    return str(nights) + " nights"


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


def _fetch_dicts(sql, params):
    rows = []
    for row in _fetch(sql, params):
        rows.append({key: row[key] for key in row.keys()})
    return rows
