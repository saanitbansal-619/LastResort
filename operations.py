"""Database changes for reservations, guests, rooms, events, billing, and the desk.

Every change runs inside one writable transaction. Reads for screens stay
on the read-only connection. Nothing here alters the schema.
"""

import datetime
import sqlite3

import db
import room_data


class OperationError(Exception):
    """A validation problem. The transaction is rolled back."""

    def __init__(self, message):
        super().__init__(message)
        self.message = message


def create_public_reservation(form):
    """Save one sleeping reservation for a guest, with a room assignment.

    An existing guest is reused only when the email matches one record and
    the first and last name match. The phone number on file is not changed
    and no other guest information is returned.
    """
    property_name = _choice_text(
        form.get("property"), ("Lake Tahoe", "Sedona"), "Select a hotel."
    )
    check_in = _require_date(form.get("check_in"), "Enter a check-in date.")
    check_out = _require_date(form.get("check_out"), "Enter a check-out date.")
    if check_out <= check_in:
        raise OperationError("Check-out must be after check-in.")
    guests = {"1 guest": 1, "2 guests": 2, "3 guests": 3, "4 guests": 4}.get(
        form.get("guests", "")
    )
    if guests is None:
        raise OperationError("Select the number of guests.")
    room_type = _choice_text(
        form.get("room_type"),
        ("Any room", "Classic King", "Double Queen", "Luxury Suite"),
        "Select a room type.",
    )
    room_id = _require_int(form.get("room_id"), "Select an available room.")
    first = _required_text(form.get("first_name"), "Enter a first name.", 60)
    last = _required_text(form.get("last_name"), "Enter a last name.", 60)
    email = _email(form.get("email"))
    phone = _phone(form.get("phone"))
    location = (form.get("location_pref") or "").strip()
    proximity = (form.get("proximity_pref") or "").strip()

    with db.transaction() as connection:
        locations = _text_set(
            connection,
            "SELECT DISTINCT locationPref FROM ReservationPreferenceSleeping",
        )
        proximities = _text_set(
            connection,
            "SELECT DISTINCT proximityPref FROM ReservationPreferenceSleeping",
        )
        if location and location not in locations:
            raise OperationError("Select a recorded location preference.")
        if proximity and proximity not in proximities:
            raise OperationError("Select a recorded proximity preference.")
        _require_free_room(
            connection,
            room_id,
            property_name,
            check_in,
            check_out,
            guests,
            room_type,
            None,
        )
        guest_id, _created = _match_or_create_guest(
            connection, first, last, email, phone
        )
        bed_type, bed_num = _bed_for_room(connection, room_id)
        _require_known_bed(connection, bed_type, bed_num)
        today = datetime.date.today().isoformat()
        reservation_id = _insert(
            connection,
            """
            INSERT INTO Reservation
                (reservationType, customerID, dateResMade, billingParty)
            VALUES ('Sleeping', ?, ?, ?)
            """,
            (guest_id, today, guest_id),
        )
        preference_id = _insert(
            connection,
            "INSERT INTO ReservationPreference (reservationID) VALUES (?)",
            (reservation_id,),
        )
        _insert(
            connection,
            """
            INSERT INTO ReservationPreferenceSleeping (
                preferenceSID, checkInDate, checkOutDate, bedType, bedNum,
                guestsNum, locationPref, proximityPref, roomNum
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)
            """,
            (
                preference_id,
                check_in.isoformat(),
                check_out.isoformat(),
                bed_type,
                bed_num,
                guests,
                location or None,
                proximity or None,
            ),
        )
        room = _require_free_room(
            connection,
            room_id,
            property_name,
            check_in,
            check_out,
            guests,
            room_type,
            None,
        )
        _insert(
            connection,
            """
            INSERT INTO RoomAssignment (reservationPreferenceID, roomID)
            VALUES (?, ?)
            """,
            (preference_id, room_id),
        )
    return {
        "reservation_id": reservation_id,
        "property": property_name,
        "room_number": room["roomNumber"],
        "check_in": check_in.isoformat(),
        "check_out": check_out.isoformat(),
        "guest_name": first + " " + last,
    }


def register_guest(form):
    """Create a customer and a guest. Organizations are not created here."""
    first = _required_text(form.get("first_name"), "Enter a first name.", 60)
    last = _required_text(form.get("last_name"), "Enter a last name.", 60)
    email = _email(form.get("email"))
    phone = _phone(form.get("phone"))
    with db.transaction() as connection:
        taken = connection.execute(
            "SELECT guestID FROM guest WHERE guestEmail = ? COLLATE NOCASE",
            (email,),
        ).fetchone()
        if taken:
            raise OperationError("A guest with that email is already registered.")
        guest_id = _insert_guest(connection, first, last, email, phone)
    return guest_id


def update_guest_contact(guest_id, form):
    """Change phone and email. The guest's name is left as recorded."""
    email = _email(form.get("email"))
    phone = _phone(form.get("phone"))
    with db.transaction() as connection:
        guest = connection.execute(
            "SELECT guestID FROM guest WHERE guestID = ?",
            (guest_id,),
        ).fetchone()
        if guest is None:
            raise OperationError("That guest was not found.")
        taken = connection.execute(
            """
            SELECT guestID FROM guest
            WHERE guestEmail = ? COLLATE NOCASE AND guestID != ?
            """,
            (email, guest_id),
        ).fetchone()
        if taken:
            raise OperationError("Another guest already uses that email.")
        connection.execute(
            "UPDATE guest SET guestPhone = ?, guestEmail = ? WHERE guestID = ?",
            (phone, email, guest_id),
        )


def assign_reservation_room(form):
    """Assign a free room, or move an assignment that has no stay."""
    reservation_id = _require_int(form.get("reservation_id"), "Choose a reservation.")
    preference_id = _require_int(form.get("preference_id"), "Choose a preference.")
    room_id = _require_int(form.get("room_id"), "Choose a room.")
    with db.transaction() as connection:
        preference = _sleeping_preference(connection, reservation_id, preference_id)
        assignment = connection.execute(
            """
            SELECT assignmentID, roomID
            FROM RoomAssignment
            WHERE reservationPreferenceID = ?
            """,
            (preference_id,),
        ).fetchone()
        exclude = None
        if assignment is not None:
            if _assignment_has_stay(connection, assignment["assignmentID"]):
                raise OperationError(
                    "This assignment is already linked to a stay, so the room was not changed."
                )
            exclude = assignment["assignmentID"]
        _require_free_room(
            connection,
            room_id,
            "All",
            datetime.date.fromisoformat(preference["checkInDate"]),
            datetime.date.fromisoformat(preference["checkOutDate"]),
            preference["guestsNum"],
            "Any room",
            exclude,
        )
        _require_bed_on_room(
            connection, room_id, preference["bedType"], preference["bedNum"]
        )
        if assignment is None:
            _insert(
                connection,
                """
                INSERT INTO RoomAssignment (reservationPreferenceID, roomID)
                VALUES (?, ?)
                """,
                (preference_id, room_id),
            )
        else:
            connection.execute(
                "UPDATE RoomAssignment SET roomID = ? WHERE assignmentID = ?",
                (room_id, assignment["assignmentID"]),
            )


def update_sleeping_preference(form):
    """Update a sleeping preference. A recorded stay keeps its dates and bed."""
    reservation_id = _require_int(form.get("reservation_id"), "Choose a reservation.")
    preference_id = _require_int(form.get("preference_id"), "Choose a preference.")
    check_in = _require_date(form.get("check_in"), "Enter a check-in date.")
    check_out = _require_date(form.get("check_out"), "Enter a check-out date.")
    if check_out <= check_in:
        raise OperationError("Check-out must be after check-in.")
    guests = _bounded_int(form.get("guests"), "Enter the number of guests.", 1, 20)
    bed_choice = (form.get("bed_choice") or "").strip()
    if "|" in bed_choice:
        bed_type, bed_num_text = bed_choice.split("|", 1)
        bed_num = _bounded_int(bed_num_text, "Select a bed count.", 1, 4)
    else:
        bed_type = _required_text(form.get("bed_type"), "Select a bed type.", 20)
        bed_num = _bounded_int(form.get("bed_num"), "Select a bed count.", 1, 4)
    location = (form.get("location_pref") or "").strip()
    proximity = (form.get("proximity_pref") or "").strip()
    with db.transaction() as connection:
        if (bed_type, bed_num) not in _bed_pairs(connection):
            raise OperationError("Select a recorded bed preference.")
        if location and location not in _text_set(
            connection,
            "SELECT DISTINCT locationPref FROM ReservationPreferenceSleeping",
        ):
            raise OperationError("Select a recorded location preference.")
        if proximity and proximity not in _text_set(
            connection,
            "SELECT DISTINCT proximityPref FROM ReservationPreferenceSleeping",
        ):
            raise OperationError("Select a recorded proximity preference.")
        current = _sleeping_preference(connection, reservation_id, preference_id)
        assignment = connection.execute(
            """
            SELECT assignmentID, roomID FROM RoomAssignment
            WHERE reservationPreferenceID = ?
            """,
            (preference_id,),
        ).fetchone()
        has_stay = assignment is not None and _assignment_has_stay(
            connection, assignment["assignmentID"]
        )
        dates_changed = (
            check_in.isoformat() != current["checkInDate"]
            or check_out.isoformat() != current["checkOutDate"]
            or guests != current["guestsNum"]
            or bed_type != current["bedType"]
            or bed_num != current["bedNum"]
        )
        if has_stay and dates_changed:
            raise OperationError(
                "A stay is already recorded, so the dates, guest count, and bed were left unchanged."
            )
        if assignment is not None and not has_stay:
            _require_free_room(
                connection,
                assignment["roomID"],
                "All",
                check_in,
                check_out,
                guests,
                "Any room",
                assignment["assignmentID"],
            )
            _require_bed_on_room(connection, assignment["roomID"], bed_type, bed_num)
        elif assignment is None and guests > 20:
            raise OperationError("Enter a guest count from 1 to 20.")
        connection.execute(
            """
            UPDATE ReservationPreferenceSleeping
            SET checkInDate = ?, checkOutDate = ?, bedType = ?, bedNum = ?,
                guestsNum = ?, locationPref = ?, proximityPref = ?
            WHERE preferenceSID = ?
            """,
            (
                check_in.isoformat(),
                check_out.isoformat(),
                bed_type,
                bed_num,
                guests,
                location or None,
                proximity or None,
                preference_id,
            ),
        )


def update_meeting_preference(form):
    """Update a meeting preference that is already stored."""
    reservation_id = _require_int(form.get("reservation_id"), "Choose a reservation.")
    preference_id = _require_int(form.get("preference_id"), "Choose a preference.")
    meeting_date = _require_date(form.get("meeting_date"), "Enter a meeting date.")
    guests = _bounded_int(form.get("guests"), "Enter the number of guests.", 1, 500)
    rooms_requested = _bounded_int(
        form.get("rooms_requested"), "Enter how many rooms were requested.", 1, 6
    )
    usage = (form.get("usage_time") or "").strip()
    with db.transaction() as connection:
        slots = _text_set(
            connection, "SELECT SlotName FROM MeetingTimeSlot"
        )
        if usage not in slots:
            raise OperationError("Select a recorded meeting time.")
        current = connection.execute(
            """
            SELECT pref.date
            FROM ReservationPreference AS rp
            JOIN ReservationPreferenceMeeting AS pref
              ON pref.preferenceMID = rp.reservationPreferenceID
            WHERE rp.reservationID = ? AND pref.preferenceMID = ?
            """,
            (reservation_id, preference_id),
        ).fetchone()
        if current is None:
            raise OperationError("That meeting preference was not found.")
        assigned = connection.execute(
            """
            SELECT assignmentID FROM RoomAssignment
            WHERE reservationPreferenceID = ?
            """,
            (preference_id,),
        ).fetchone()
        if assigned is not None and meeting_date.isoformat() != current["date"]:
            raise OperationError(
                "This meeting preference has a room assignment, so the date was not changed."
            )
        connection.execute(
            """
            UPDATE ReservationPreferenceMeeting
            SET guestNum = ?, usageTime = ?, date = ?, roomNum = ?
            WHERE preferenceMID = ?
            """,
            (
                guests,
                usage,
                meeting_date.isoformat(),
                rooms_requested,
                preference_id,
            ),
        )


def update_room_status(room_id, form):
    """Change a room status to another status already stored in the database."""
    new_status = (form.get("room_status") or "").strip()
    with db.transaction() as connection:
        allowed = _text_set(connection, "SELECT DISTINCT roomStatus FROM RoomDetail")
        if new_status not in allowed:
            raise OperationError("That room status is not used in this database.")
        room = connection.execute(
            "SELECT roomID, roomStatus FROM RoomDetail WHERE roomID = ?",
            (room_id,),
        ).fetchone()
        if room is None:
            raise OperationError("That room was not found.")
        if room["roomStatus"] == new_status:
            raise OperationError("That room already has this status.")
        if new_status != "Available" and _room_still_committed(
            connection, room_id, datetime.date.today().isoformat()
        ):
            raise OperationError(
                "This room has a current or future assignment, stay, or confirmed booking, so its status was not changed."
            )
        connection.execute(
            "UPDATE RoomDetail SET roomStatus = ? WHERE roomID = ?",
            (new_status, room_id),
        )


def create_event(form):
    """Create an event hosted by one existing guest or one organization."""
    name = _required_text(form.get("event_name"), "Enter an event name.", 120)
    start = _require_datetime(form.get("start"), "Enter a start date and time.")
    end = _require_datetime(form.get("end"), "Enter an end date and time.")
    if end <= start:
        raise OperationError("The event must end after it starts.")
    attendance = _bounded_int(
        form.get("estimated_attendance"), "Enter the estimated attendance.", 1, 5000
    )
    hotel_guests = _bounded_int(
        form.get("estimated_hotel_guests"),
        "Enter the estimated number of hotel guests.",
        0,
        5000,
    )
    if hotel_guests > attendance:
        raise OperationError(
            "Estimated hotel guests cannot be higher than estimated attendance."
        )
    host_guest, host_org = _host_ids(form)
    with db.transaction() as connection:
        event_type = _require_member(
            connection,
            form.get("event_type"),
            "SELECT DISTINCT EventType FROM Event",
            "Select a recorded event type.",
        )
        _require_host(connection, host_guest, host_org)
        event_id = _insert(
            connection,
            """
            INSERT INTO Event (
                HostGuestID, HostOrganizationID, EventName, EventType,
                StartDateTime, EndDateTime, EstimatedAttendance, EstimatedHotelGuests
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                host_guest,
                host_org,
                name,
                event_type,
                _stamp(start),
                _stamp(end),
                attendance,
                hotel_guests,
            ),
        )
    return event_id


def update_event(event_id, form):
    """Update event details. Confirmed bookings must still fall inside the times."""
    name = _required_text(form.get("event_name"), "Enter an event name.", 120)
    start = _require_datetime(form.get("start"), "Enter a start date and time.")
    end = _require_datetime(form.get("end"), "Enter an end date and time.")
    if end <= start:
        raise OperationError("The event must end after it starts.")
    attendance = _bounded_int(
        form.get("estimated_attendance"), "Enter the estimated attendance.", 1, 5000
    )
    hotel_guests = _bounded_int(
        form.get("estimated_hotel_guests"),
        "Enter the estimated number of hotel guests.",
        0,
        5000,
    )
    if hotel_guests > attendance:
        raise OperationError(
            "Estimated hotel guests cannot be higher than estimated attendance."
        )
    host_guest, host_org = _host_ids(form)
    with db.transaction() as connection:
        event = connection.execute(
            "SELECT EventID FROM Event WHERE EventID = ?",
            (event_id,),
        ).fetchone()
        if event is None:
            raise OperationError("That event was not found.")
        event_type = _require_member(
            connection,
            form.get("event_type"),
            "SELECT DISTINCT EventType FROM Event",
            "Select a recorded event type.",
        )
        _require_host(connection, host_guest, host_org)
        if _confirmed_booking_outside(connection, event_id, start, end):
            raise OperationError(
                "A confirmed booking falls outside those times, so the event was not changed."
            )
        covered = connection.execute(
            """
            SELECT COALESCE(SUM(r.meetingCapacity), 0) AS seats
            FROM EventRoomBooking AS b
            JOIN RoomDetail AS r ON r.roomID = b.RoomID
            WHERE b.EventID = ? AND b.BookingStatus = 'Confirmed'
            """,
            (event_id,),
        ).fetchone()
        if int(covered["seats"]) and int(covered["seats"]) < attendance:
            raise OperationError(
                "Confirmed rooms no longer cover that attendance estimate. Lower the estimate or add a room first."
            )
        connection.execute(
            """
            UPDATE Event
            SET HostGuestID = ?, HostOrganizationID = ?, EventName = ?, EventType = ?,
                StartDateTime = ?, EndDateTime = ?,
                EstimatedAttendance = ?, EstimatedHotelGuests = ?
            WHERE EventID = ?
            """,
            (
                host_guest,
                host_org,
                name,
                event_type,
                _stamp(start),
                _stamp(end),
                attendance,
                hotel_guests,
                event_id,
            ),
        )


def book_facility(form):
    """Book one meeting facility for an event and a recorded time slot."""
    event_id = _require_int(form.get("event_id"), "Choose an event.")
    room_id = _require_int(form.get("room_id"), "Choose a facility.")
    slot_id = _require_int(form.get("time_slot_id"), "Choose a time slot.")
    booking_date = _require_date(form.get("booking_date"), "Enter a booking date.")
    status = (form.get("booking_status") or "").strip()
    with db.transaction() as connection:
        if status not in _text_set(
            connection, "SELECT DISTINCT BookingStatus FROM EventRoomBooking"
        ):
            raise OperationError("Select a recorded booking status.")
        _save_booking(
            connection, event_id, room_id, slot_id, booking_date, status, None
        )


def update_booking_status(booking_id, form):
    """Change a booking between recorded statuses, rechecking conflicts."""
    status = (form.get("booking_status") or "").strip()
    with db.transaction() as connection:
        if status not in _text_set(
            connection, "SELECT DISTINCT BookingStatus FROM EventRoomBooking"
        ):
            raise OperationError("Select a recorded booking status.")
        booking = connection.execute(
            """
            SELECT EventID, RoomID, TimeSlotID, BookingDate, BookingStatus
            FROM EventRoomBooking WHERE BookingID = ?
            """,
            (booking_id,),
        ).fetchone()
        if booking is None:
            raise OperationError("That booking was not found.")
        if booking["BookingStatus"] == status:
            raise OperationError("That booking already has this status.")
        _save_booking(
            connection,
            booking["EventID"],
            booking["RoomID"],
            booking["TimeSlotID"],
            datetime.date.fromisoformat(booking["BookingDate"]),
            status,
            booking_id,
        )


def add_attendee(form):
    """Register one existing guest for an event. Duplicates are rejected."""
    event_id = _require_int(form.get("event_id"), "Choose an event.")
    guest_id = _require_int(form.get("guest_id"), "Choose a guest.")
    status = (form.get("attendance_status") or "").strip()
    with db.transaction() as connection:
        _require_event(connection, event_id)
        _require_guest(connection, guest_id)
        status = _require_member(
            connection,
            status,
            "SELECT DISTINCT AttendanceStatus FROM EventAttendance",
            "Select a recorded attendance status.",
        )
        existing = connection.execute(
            """
            SELECT AttendanceID FROM EventAttendance
            WHERE EventID = ? AND GuestID = ?
            """,
            (event_id, guest_id),
        ).fetchone()
        if existing is not None:
            raise OperationError("That guest is already listed for this event.")
        check_in = _check_in_value(form, status)
        _insert(
            connection,
            """
            INSERT INTO EventAttendance
                (EventID, GuestID, AttendanceStatus, CheckInTime)
            VALUES (?, ?, ?, ?)
            """,
            (event_id, guest_id, status, check_in),
        )


def update_attendance(attendance_id, form):
    """Change attendance status and record a check-in time when required."""
    status = (form.get("attendance_status") or "").strip()
    with db.transaction() as connection:
        row = connection.execute(
            "SELECT AttendanceID, EventID FROM EventAttendance WHERE AttendanceID = ?",
            (attendance_id,),
        ).fetchone()
        if row is None:
            raise OperationError("That attendance record was not found.")
        status = _require_member(
            connection,
            status,
            "SELECT DISTINCT AttendanceStatus FROM EventAttendance",
            "Select a recorded attendance status.",
        )
        check_in = _check_in_value(form, status)
        connection.execute(
            """
            UPDATE EventAttendance
            SET AttendanceStatus = ?, CheckInTime = ?
            WHERE AttendanceID = ?
            """,
            (status, check_in, attendance_id),
        )


def issue_access_card(form):
    """Issue a card using a status value that already exists in the data."""
    guest_id = _require_int(form.get("guest_id"), "Choose a guest.")
    issue = _require_date(form.get("issue_date"), "Enter an issue date.")
    expires = _require_date(form.get("expiration_date"), "Enter an expiration date.")
    if expires < issue:
        raise OperationError("The expiration date must be on or after the issue date.")
    status = (form.get("card_status") or "").strip()
    with db.transaction() as connection:
        _require_guest(connection, guest_id)
        if status not in _text_set(
            connection, "SELECT DISTINCT CardStatus FROM AccessCard"
        ):
            raise OperationError("Select a recorded card status.")
        card_id = _insert(
            connection,
            """
            INSERT INTO AccessCard (GuestID, CardStatus, IssueDate, ExpirationDate)
            VALUES (?, ?, ?, ?)
            """,
            (guest_id, status, issue.isoformat(), expires.isoformat()),
        )
    return card_id


def update_access_card(form):
    """Update a card's recorded status and expiration date."""
    card_id = _require_int(form.get("card_id"), "Choose a card.")
    expires = _require_date(form.get("expiration_date"), "Enter an expiration date.")
    status = (form.get("card_status") or "").strip()
    with db.transaction() as connection:
        card = connection.execute(
            "SELECT CardID, IssueDate FROM AccessCard WHERE CardID = ?",
            (card_id,),
        ).fetchone()
        if card is None:
            raise OperationError("That card was not found.")
        if expires < datetime.date.fromisoformat(card["IssueDate"]):
            raise OperationError(
                "The expiration date must be on or after the issue date."
            )
        if status not in _text_set(
            connection, "SELECT DISTINCT CardStatus FROM AccessCard"
        ):
            raise OperationError("Select a recorded card status.")
        connection.execute(
            """
            UPDATE AccessCard
            SET CardStatus = ?, ExpirationDate = ?
            WHERE CardID = ?
            """,
            (status, expires.isoformat(), card_id),
        )


def record_access_attempt(form):
    """Store a staff-entered access attempt. This does not operate a lock."""
    card_id = _require_int(form.get("card_id"), "Choose a card.")
    room_id = _require_int(form.get("room_id"), "Choose a room.")
    direction = (form.get("direction") or "").strip()
    granted = form.get("granted")
    when = _require_datetime(form.get("access_time"), "Enter the access time.")
    if granted not in ("0", "1"):
        raise OperationError("Record whether access was granted or denied.")
    with db.transaction() as connection:
        card = connection.execute(
            "SELECT CardID FROM AccessCard WHERE CardID = ?",
            (card_id,),
        ).fetchone()
        if card is None:
            raise OperationError("That card was not found.")
        room = connection.execute(
            "SELECT roomID FROM RoomDetail WHERE roomID = ?",
            (room_id,),
        ).fetchone()
        if room is None:
            raise OperationError("That room was not found.")
        if direction not in _text_set(
            connection, "SELECT DISTINCT AccessDirection FROM AccessLog"
        ):
            raise OperationError("Select a recorded access direction.")
        log_id = _insert(
            connection,
            """
            INSERT INTO AccessLog (
                CardID, RoomID, AccessTime, AccessDirection, AccessGranted
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (card_id, room_id, _stamp(when), direction, int(granted)),
        )
    return log_id


def record_payment(form):
    """Apply one payment to an existing invoice, without taking card details."""
    invoice_id = _require_int(form.get("invoice_id"), "Choose an invoice.")
    amount = _money(form.get("amount"), "Enter the payment amount.")
    method = (form.get("method") or "").strip()
    reference = _reference(form.get("reference"))
    with db.transaction() as connection:
        if method not in _text_set(
            connection, "SELECT DISTINCT method FROM PaymentEntry"
        ):
            raise OperationError("Select a recorded payment method.")
        invoice, balance = _invoice_balance(connection, invoice_id)
        if invoice["status"] != "Issued":
            raise OperationError("Payments can be recorded on issued invoices.")
        if balance <= 0:
            raise OperationError("This invoice has no remaining balance.")
        if _cents(amount) > _cents(balance):
            raise OperationError(
                "That amount is higher than the remaining balance of $"
                + f"{balance:,.2f}"
                + "."
            )
        duplicate = connection.execute(
            "SELECT paymentID FROM PaymentEntry WHERE referenceNumber = ?",
            (reference,),
        ).fetchone()
        if duplicate is not None:
            raise OperationError("That reference number is already used.")
        today = datetime.date.today().isoformat()
        same_day = connection.execute(
            """
            SELECT paymentID FROM PaymentEntry
            WHERE invoiceID = ?
              AND ROUND(amount, 2) = ROUND(?, 2)
              AND method = ?
              AND date(paymentDate) = ?
            """,
            (invoice_id, amount, method, today),
        ).fetchone()
        if same_day is not None:
            raise OperationError(
                "This invoice already has that amount and method recorded today."
            )
        payment_id = _insert(
            connection,
            """
            INSERT INTO PaymentEntry (
                unbilledAccountID, invoiceID, paymentDate, amount,
                method, deposit, referenceNumber
            ) VALUES (NULL, ?, ?, ?, ?, 0, ?)
            """,
            (invoice_id, _stamp(datetime.datetime.now()), amount, method, reference),
        )
        remaining = round(balance - amount, 2)
        if _cents(remaining) == 0:
            connection.execute(
                """
                UPDATE Invoice SET status = 'Paid'
                WHERE invoiceID = ? AND status = 'Issued'
                """,
                (invoice_id,),
            )
            remaining = 0
    return {"payment_id": payment_id, "remaining": remaining}


def record_service_charge(form):
    """Add one service charge and allocate all of it to an issued invoice.

    The price comes from the Service row. No account is invented: the
    allocation uses the invoice the staff member selected.
    """
    invoice_id = _require_int(form.get("invoice_id"), "Choose an invoice.")
    guest_id = _require_int(form.get("guest_id"), "Choose a guest.")
    service_id = _require_int(form.get("service_id"), "Choose a service.")
    quantity = _money(form.get("quantity"), "Enter a quantity.")
    if quantity <= 0 or quantity > 500:
        raise OperationError("Enter a quantity greater than zero and at most 500.")
    description = (form.get("description") or "").strip()
    if len(description) > 200:
        raise OperationError("Keep the description to 200 characters.")
    stay_id = _optional_int(form.get("stay_id"))
    with db.transaction() as connection:
        if "Billed" not in _text_set(
            connection, "SELECT DISTINCT chargeStatus FROM Charge"
        ):
            raise OperationError("A billed charge status is not available.")
        invoice = connection.execute(
            "SELECT invoiceID, status FROM Invoice WHERE invoiceID = ?",
            (invoice_id,),
        ).fetchone()
        if invoice is None or invoice["status"] != "Issued":
            raise OperationError("Charges can be added only to an issued invoice.")
        _require_guest(connection, guest_id)
        service = connection.execute(
            "SELECT serviceID, unitPrice FROM Service WHERE serviceID = ?",
            (service_id,),
        ).fetchone()
        if service is None:
            raise OperationError("That service was not found.")
        if stay_id is not None:
            stay = connection.execute(
                "SELECT stayID FROM Stay WHERE stayID = ? AND guestID = ?",
                (stay_id, guest_id),
            ).fetchone()
            if stay is None:
                raise OperationError("That stay does not belong to the selected guest.")
        charge_id = _insert(
            connection,
            """
            INSERT INTO Charge (
                serviceID, guestID, stayID, bookingID, chargeDatetime,
                quantity, unitPrice, chargeStatus, description
            ) VALUES (?, ?, ?, NULL, ?, ?, ?, 'Billed', ?)
            """,
            (
                service_id,
                guest_id,
                stay_id,
                _stamp(datetime.datetime.now()),
                quantity,
                service["unitPrice"],
                description or None,
            ),
        )
        _insert(
            connection,
            """
            INSERT INTO AllocationEntry (
                chargeID, unbilledAccountID, invoiceID, splitPercent
            ) VALUES (?, NULL, ?, 100)
            """,
            (charge_id, invoice_id),
        )
    return charge_id


def update_stay_privacy(form):
    """Record or replace the whereabouts choice for one existing stay."""
    stay_id = _require_int(form.get("stay_id"), "Choose a stay.")
    choice = form.get("keep_private")
    if choice not in ("0", "1"):
        raise OperationError("Select whether whereabouts are private.")
    with db.transaction() as connection:
        stay = connection.execute(
            "SELECT stayID FROM Stay WHERE stayID = ?",
            (stay_id,),
        ).fetchone()
        if stay is None:
            raise OperationError("That stay was not found.")
        existing = connection.execute(
            "SELECT stayID FROM StayPrivacy WHERE stayID = ?",
            (stay_id,),
        ).fetchone()
        if existing is None:
            _insert(
                connection,
                """
                INSERT INTO StayPrivacy (stayID, keepWhereaboutsPrivate)
                VALUES (?, ?)
                """,
                (stay_id, int(choice)),
            )
        else:
            connection.execute(
                """
                UPDATE StayPrivacy
                SET keepWhereaboutsPrivate = ?
                WHERE stayID = ?
                """,
                (int(choice), stay_id),
            )


def create_guest_message(form):
    """Store a front-desk message. Delivery is a separate step."""
    hotel_id = _require_int(form.get("hotel_id"), "Choose a hotel.")
    recipient = _required_text(
        form.get("recipient"), "Enter the recipient's name.", 120
    )
    sender = _required_text(form.get("sender_name"), "Enter the sender's name.", 120)
    text = _required_text(form.get("message_text"), "Enter the message.", 1000)
    callback = (form.get("callback") or "").strip()
    if len(callback) > 120:
        raise OperationError("Keep the callback to 120 characters.")
    stay_id = _optional_int(form.get("stay_id"))
    with db.transaction() as connection:
        hotel = connection.execute(
            "SELECT hotelID FROM Hotel WHERE hotelID = ?",
            (hotel_id,),
        ).fetchone()
        if hotel is None:
            raise OperationError("That hotel was not found.")
        if stay_id is not None:
            stay_hotel = _stay_hotel(connection, stay_id)
            if stay_hotel is None or stay_hotel["hotelID"] != hotel_id:
                raise OperationError("That stay is not at the selected hotel.")
        message_id = _insert(
            connection,
            """
            INSERT INTO GuestMessage (
                hotelID, intendedRecipient, matchedStayID, senderName,
                callbackContact, messageText, receivedAt, deliveredAt
            ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL)
            """,
            (
                hotel_id,
                recipient,
                stay_id,
                sender,
                callback or None,
                text,
                _stamp(datetime.datetime.now()),
            ),
        )
    return message_id


def deliver_guest_message(form):
    """Mark a message delivered. A matched stay is required by the schema."""
    message_id = _require_int(form.get("message_id"), "Choose a message.")
    stay_text = (form.get("stay_id") or "").strip()
    with db.transaction() as connection:
        message = connection.execute(
            """
            SELECT messageID, hotelID, matchedStayID, receivedAt, deliveredAt
            FROM GuestMessage WHERE messageID = ?
            """,
            (message_id,),
        ).fetchone()
        if message is None:
            raise OperationError("That message was not found.")
        if message["deliveredAt"] is not None:
            raise OperationError("That message is already marked delivered.")
        stay_id = message["matchedStayID"]
        if stay_text:
            stay_id = _require_int(stay_text, "Choose a stay.")
        if stay_id is None:
            raise OperationError(
                "Match the message to a stay before marking it delivered."
            )
        stay_hotel = _stay_hotel(connection, stay_id)
        if stay_hotel is None or stay_hotel["hotelID"] != message["hotelID"]:
            raise OperationError("That stay is not at the message's hotel.")
        delivered = datetime.datetime.now().replace(microsecond=0)
        received = datetime.datetime.fromisoformat(str(message["receivedAt"]))
        if delivered < received:
            delivered = received
        updated = connection.execute(
            """
            UPDATE GuestMessage
            SET matchedStayID = ?, deliveredAt = ?
            WHERE messageID = ? AND deliveredAt IS NULL
            """,
            (stay_id, _stamp(delivered), message_id),
        )
        if updated.rowcount != 1:
            raise OperationError("That message could not be marked delivered.")


def option_lists():
    """Recorded values for staff dropdowns. These are not new statuses."""
    connection = db.get_connection()
    try:
        beds = []
        for row in connection.execute(
            """
            SELECT DISTINCT bedType, bedNum
            FROM ReservationPreferenceSleeping
            WHERE bedType IS NOT NULL
            ORDER BY bedType, bedNum
            """
        ):
            beds.append(
                {
                    "bed_type": row["bedType"],
                    "bed_num": row["bedNum"],
                    "label": str(row["bedNum"]) + " " + row["bedType"],
                }
            )
        return {
            "room_statuses": _column(
                connection, "SELECT DISTINCT roomStatus FROM RoomDetail ORDER BY 1"
            ),
            "event_types": _column(
                connection, "SELECT DISTINCT EventType FROM Event ORDER BY 1"
            ),
            "attendance_statuses": _column(
                connection,
                "SELECT DISTINCT AttendanceStatus FROM EventAttendance ORDER BY 1",
            ),
            "booking_statuses": _column(
                connection,
                "SELECT DISTINCT BookingStatus FROM EventRoomBooking ORDER BY 1",
            ),
            "payment_methods": _column(
                connection, "SELECT DISTINCT method FROM PaymentEntry ORDER BY 1"
            ),
            "card_statuses": _column(
                connection, "SELECT DISTINCT CardStatus FROM AccessCard ORDER BY 1"
            ),
            "access_directions": _column(
                connection,
                "SELECT DISTINCT AccessDirection FROM AccessLog ORDER BY 1",
            ),
            "location_prefs": _column(
                connection,
                """
                SELECT DISTINCT locationPref FROM ReservationPreferenceSleeping
                WHERE locationPref IS NOT NULL ORDER BY 1
                """,
            ),
            "proximity_prefs": _column(
                connection,
                """
                SELECT DISTINCT proximityPref FROM ReservationPreferenceSleeping
                WHERE proximityPref IS NOT NULL ORDER BY 1
                """,
            ),
            "usage_times": _column(
                connection,
                "SELECT SlotName FROM MeetingTimeSlot ORDER BY StartTime",
            ),
            "bed_choices": beds,
            "hotels": [
                {"id": row["hotelID"], "name": row["hotelName"]}
                for row in connection.execute(
                    "SELECT hotelID, hotelName FROM Hotel ORDER BY hotelID"
                )
            ],
        }
    finally:
        connection.close()


def _match_or_create_guest(connection, first, last, email, phone):
    matches = connection.execute(
        """
        SELECT guestID, guestFirstName, guestLastName
        FROM guest
        WHERE guestEmail = ? COLLATE NOCASE
        """,
        (email,),
    ).fetchall()
    if len(matches) > 1:
        raise OperationError(
            "That email could not be confirmed. No reservation was saved."
        )
    if len(matches) == 1:
        row = matches[0]
        if not _same_name(row["guestFirstName"], first) or not _same_name(
            row["guestLastName"], last
        ):
            raise OperationError(
                "That email could not be confirmed for the name entered. No reservation was saved."
            )
        return row["guestID"], False
    return _insert_guest(connection, first, last, email, phone), True


def _insert_guest(connection, first, last, email, phone):
    """A guest uses the same id as the customer row just created."""
    try:
        customer_id = _insert(
            connection,
            "INSERT INTO customer (customerType) VALUES ('Guest')",
            (),
        )
        _insert(
            connection,
            """
            INSERT INTO guest (
                guestID, guestFirstName, guestLastName, guestPhone, guestEmail
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (customer_id, first, last, phone, email),
        )
    except sqlite3.IntegrityError as exc:
        raise OperationError("That email is already registered.") from exc
    return customer_id


def _require_free_room(
    connection,
    room_id,
    property_name,
    check_in,
    check_out,
    guests,
    room_label,
    exclude_assignment_id,
):
    room = room_data.sleeping_room_available(
        connection,
        room_id,
        property_name,
        check_in.isoformat(),
        check_out.isoformat(),
        guests,
        room_label,
        exclude_assignment_id,
    )
    if room is None:
        raise OperationError(
            "That room is not available for these dates. It may be out of service or already reserved."
        )
    return room


def _bed_for_room(connection, room_id):
    rows = connection.execute(
        "SELECT bedSize, bedQuantity FROM roomBed WHERE roomID = ?",
        (room_id,),
    ).fetchall()
    for row in rows:
        if row["bedSize"] == "King":
            return "King", 1
    for row in rows:
        if row["bedSize"] == "Queen" and int(row["bedQuantity"]) >= 2:
            return "Queen", 2
    raise OperationError(
        "That room does not have a king bed or two queen beds, so the preference could not be stored."
    )


def _require_known_bed(connection, bed_type, bed_num):
    if (bed_type, bed_num) not in _bed_pairs(connection):
        raise OperationError(
            "That room's bed is not one of the recorded preference choices."
        )


def _require_bed_on_room(connection, room_id, bed_type, bed_num):
    if not bed_type:
        return
    row = connection.execute(
        """
        SELECT 1 FROM roomBed
        WHERE roomID = ? AND bedSize = ? AND bedQuantity >= ?
        """,
        (room_id, bed_type, bed_num),
    ).fetchone()
    if row is None:
        raise OperationError("That room does not have the requested bed.")


def _bed_pairs(connection):
    rows = connection.execute(
        """
        SELECT DISTINCT bedType, bedNum
        FROM ReservationPreferenceSleeping
        WHERE bedType IS NOT NULL
        """
    ).fetchall()
    return {(row["bedType"], int(row["bedNum"])) for row in rows}


def _sleeping_preference(connection, reservation_id, preference_id):
    row = connection.execute(
        """
        SELECT pref.*
        FROM ReservationPreference AS rp
        JOIN ReservationPreferenceSleeping AS pref
          ON pref.preferenceSID = rp.reservationPreferenceID
        WHERE rp.reservationID = ? AND pref.preferenceSID = ?
        """,
        (reservation_id, preference_id),
    ).fetchone()
    if row is None:
        raise OperationError("That sleeping preference was not found.")
    return row


def _assignment_has_stay(connection, assignment_id):
    row = connection.execute(
        "SELECT 1 FROM Stay WHERE assignmentID = ?",
        (assignment_id,),
    ).fetchone()
    return row is not None


def _room_still_committed(connection, room_id, today):
    checks = (
        (
            """
            SELECT 1
            FROM RoomAssignment AS assigned
            JOIN ReservationPreferenceSleeping AS pref
              ON pref.preferenceSID = assigned.reservationPreferenceID
            WHERE assigned.roomID = ? AND pref.checkOutDate > ?
            """,
            (room_id, today),
        ),
        (
            """
            SELECT 1
            FROM RoomAssignment AS assigned
            JOIN ReservationPreferenceMeeting AS pref
              ON pref.preferenceMID = assigned.reservationPreferenceID
            WHERE assigned.roomID = ? AND pref.date >= ?
            """,
            (room_id, today),
        ),
        (
            """
            SELECT 1
            FROM Stay AS stay
            JOIN RoomAssignment AS assigned
              ON assigned.assignmentID = stay.assignmentID
            WHERE assigned.roomID = ?
              AND (
                    stay.actualCheckOut IS NULL
                    OR date(stay.actualCheckOut) > ?
              )
            """,
            (room_id, today),
        ),
        (
            """
            SELECT 1 FROM EventRoomBooking
            WHERE RoomID = ?
              AND BookingStatus = 'Confirmed'
              AND BookingDate >= ?
            """,
            (room_id, today),
        ),
    )
    for sql, params in checks:
        if connection.execute(sql, params).fetchone() is not None:
            return True
    return False


def _host_ids(form):
    kind = form.get("host_kind")
    if kind == "guest":
        return _require_int(form.get("host_guest_id"), "Choose a host guest."), None
    if kind == "organization":
        return (
            None,
            _require_int(form.get("host_organization_id"), "Choose a host organization."),
        )
    raise OperationError("Choose a guest or an organization as the host.")


def _require_host(connection, host_guest, host_org):
    if host_guest is not None:
        _require_guest(connection, host_guest)
    if host_org is not None:
        row = connection.execute(
            "SELECT organizationID FROM organization WHERE organizationID = ?",
            (host_org,),
        ).fetchone()
        if row is None:
            raise OperationError("That organization was not found.")


def _require_event(connection, event_id):
    row = connection.execute(
        "SELECT EventID FROM Event WHERE EventID = ?",
        (event_id,),
    ).fetchone()
    if row is None:
        raise OperationError("That event was not found.")


def _require_guest(connection, guest_id):
    row = connection.execute(
        "SELECT guestID FROM guest WHERE guestID = ?",
        (guest_id,),
    ).fetchone()
    if row is None:
        raise OperationError("That guest was not found.")


def _save_booking(
    connection, event_id, room_id, slot_id, booking_date, status, booking_id
):
    event = connection.execute(
        """
        SELECT EventID, StartDateTime, EndDateTime, EstimatedAttendance
        FROM Event WHERE EventID = ?
        """,
        (event_id,),
    ).fetchone()
    if event is None:
        raise OperationError("That event was not found.")
    room = connection.execute(
        """
        SELECT roomID, roomType, meetingCapacity, roomStatus
        FROM RoomDetail WHERE roomID = ?
        """,
        (room_id,),
    ).fetchone()
    if room is None or room["roomType"] not in (
        "Meeting",
        "Ballroom",
        "Pool Patio",
        "Courtyard",
    ):
        raise OperationError("Choose a meeting facility.")
    if room["roomStatus"] != "Available":
        raise OperationError("That facility is not in service.")
    slot = connection.execute(
        "SELECT TimeSlotID, StartTime, EndTime FROM MeetingTimeSlot WHERE TimeSlotID = ?",
        (slot_id,),
    ).fetchone()
    if slot is None:
        raise OperationError("That time slot was not found.")
    slot_start, slot_end = _slot_window(booking_date, slot["StartTime"], slot["EndTime"])
    event_start = datetime.datetime.fromisoformat(str(event["StartDateTime"]))
    event_end = datetime.datetime.fromisoformat(str(event["EndDateTime"]))
    if not (slot_start < event_end and slot_end > event_start):
        raise OperationError("That time slot does not fall during the event.")
    if status == "Confirmed":
        if _booking_conflict(connection, room_id, booking_date, slot_id, booking_id):
            raise OperationError(
                "That facility already has a confirmed booking in this time period."
            )
        for neighbor in _movable_neighbors(connection, room_id):
            if _booking_conflict(connection, neighbor, booking_date, slot_id, booking_id):
                raise OperationError(
                    "The adjoining room with a movable wall is already confirmed for this time."
                )
        if _sleeping_covers(connection, room_id, booking_date):
            raise OperationError(
                "That room is already assigned to a sleeping reservation on this date."
            )
        others = _other_confirmed_seats(connection, event_id, booking_id)
        combined = _movable_group_capacity(connection, room_id)
        if (
            int(room["meetingCapacity"]) + others < int(event["EstimatedAttendance"])
            and combined + others < int(event["EstimatedAttendance"])
        ):
            raise OperationError(
                "Confirmed space does not cover the estimated attendance. Choose a larger room, book the adjoining ballroom, or save this booking as tentative."
            )
    if booking_id is None:
        _insert(
            connection,
            """
            INSERT INTO EventRoomBooking (
                EventID, RoomID, TimeSlotID, BookingDate, BookingStatus
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (event_id, room_id, slot_id, booking_date.isoformat(), status),
        )
    else:
        connection.execute(
            "UPDATE EventRoomBooking SET BookingStatus = ? WHERE BookingID = ?",
            (status, booking_id),
        )


def _booking_conflict(connection, room_id, booking_date, slot_id, ignore_booking_id):
    row = connection.execute(
        """
        SELECT b.BookingID
        FROM EventRoomBooking AS b
        JOIN MeetingTimeSlot AS existing ON existing.TimeSlotID = b.TimeSlotID
        JOIN MeetingTimeSlot AS chosen ON chosen.TimeSlotID = ?
        WHERE b.RoomID = ?
          AND b.BookingDate = ?
          AND b.BookingStatus = 'Confirmed'
          AND (? IS NULL OR b.BookingID != ?)
          AND chosen.StartTime < existing.EndTime
          AND chosen.EndTime > existing.StartTime
        """,
        (
            slot_id,
            room_id,
            booking_date.isoformat(),
            ignore_booking_id,
            ignore_booking_id,
        ),
    ).fetchone()
    return row is not None


def _movable_neighbors(connection, room_id):
    rows = connection.execute(
        """
        SELECT roomID2 AS other_id FROM roomAdjacency
        WHERE roomID1 = ? AND isMovableWall = 1
        UNION
        SELECT roomID1 FROM roomAdjacency
        WHERE roomID2 = ? AND isMovableWall = 1
        """,
        (room_id, room_id),
    ).fetchall()
    return [row["other_id"] for row in rows]


def _movable_group_capacity(connection, room_id):
    row = connection.execute(
        """
        SELECT COALESCE(SUM(meetingCapacity), 0) AS seats
        FROM RoomDetail
        WHERE roomID = ?
           OR roomID IN (
                SELECT roomID2 FROM roomAdjacency
                WHERE roomID1 = ? AND isMovableWall = 1
                UNION
                SELECT roomID1 FROM roomAdjacency
                WHERE roomID2 = ? AND isMovableWall = 1
           )
        """,
        (room_id, room_id, room_id),
    ).fetchone()
    return int(row["seats"])


def _other_confirmed_seats(connection, event_id, ignore_booking_id):
    row = connection.execute(
        """
        SELECT COALESCE(SUM(r.meetingCapacity), 0) AS seats
        FROM EventRoomBooking AS b
        JOIN RoomDetail AS r ON r.roomID = b.RoomID
        WHERE b.EventID = ?
          AND b.BookingStatus = 'Confirmed'
          AND (? IS NULL OR b.BookingID != ?)
        """,
        (event_id, ignore_booking_id, ignore_booking_id),
    ).fetchone()
    return int(row["seats"])


def _sleeping_covers(connection, room_id, booking_date):
    day = booking_date.isoformat()
    row = connection.execute(
        """
        SELECT 1
        FROM RoomAssignment AS assigned
        JOIN ReservationPreferenceSleeping AS pref
          ON pref.preferenceSID = assigned.reservationPreferenceID
        WHERE assigned.roomID = ?
          AND pref.checkInDate <= ?
          AND pref.checkOutDate > ?
        """,
        (room_id, day, day),
    ).fetchone()
    return row is not None


def _confirmed_booking_outside(connection, event_id, start, end):
    rows = connection.execute(
        """
        SELECT b.BookingDate, slot.StartTime, slot.EndTime
        FROM EventRoomBooking AS b
        JOIN MeetingTimeSlot AS slot ON slot.TimeSlotID = b.TimeSlotID
        WHERE b.EventID = ? AND b.BookingStatus = 'Confirmed'
        """,
        (event_id,),
    ).fetchall()
    for row in rows:
        slot_start, slot_end = _slot_window(
            datetime.date.fromisoformat(row["BookingDate"]),
            row["StartTime"],
            row["EndTime"],
        )
        if not (slot_start < end and slot_end > start):
            return True
    return False


def _slot_window(booking_date, start_time, end_time):
    day = booking_date.isoformat()
    start = datetime.datetime.fromisoformat(day + " " + str(start_time))
    end = datetime.datetime.fromisoformat(day + " " + str(end_time))
    return start, end


def _check_in_value(form, status):
    if status != "Checked In":
        return None
    when = _require_datetime(form.get("check_in_time"), "Enter the check-in time.")
    return _stamp(when)


def _invoice_balance(connection, invoice_id):
    invoice = connection.execute(
        """
        SELECT
            i.invoiceID,
            i.status,
            ROUND(
                COALESCE(
                    SUM(
                        c.quantity * c.unitPrice * a.splitPercent / 100.0
                        * (1 + i.taxRate * s.isTaxable)
                    ),
                    0
                ),
                2
            ) AS billed
        FROM Invoice AS i
        LEFT JOIN AllocationEntry AS a ON a.invoiceID = i.invoiceID
        LEFT JOIN Charge AS c ON c.chargeID = a.chargeID
        LEFT JOIN Service AS s ON s.serviceID = c.serviceID
        WHERE i.invoiceID = ?
        GROUP BY i.invoiceID
        """,
        (invoice_id,),
    ).fetchone()
    if invoice is None:
        raise OperationError("That invoice was not found.")
    paid = connection.execute(
        """
        SELECT ROUND(COALESCE(SUM(amount), 0), 2) AS paid
        FROM PaymentEntry WHERE invoiceID = ?
        """,
        (invoice_id,),
    ).fetchone()
    balance = round(float(invoice["billed"] or 0) - float(paid["paid"] or 0), 2)
    return invoice, balance


def _stay_hotel(connection, stay_id):
    return connection.execute(
        """
        SELECT h.hotelID
        FROM Stay AS stay
        JOIN RoomAssignment AS assigned ON assigned.assignmentID = stay.assignmentID
        JOIN RoomDetail AS room ON room.roomID = assigned.roomID
        JOIN Wings AS wing ON wing.wingID = room.wingID
        JOIN Building AS building ON building.buildingID = wing.buildingID
        JOIN Hotel AS h ON h.hotelID = building.hotelID
        WHERE stay.stayID = ?
        """,
        (stay_id,),
    ).fetchone()


def _insert(connection, sql, params):
    cursor = connection.execute(sql, params)
    return cursor.lastrowid


def _text_set(connection, sql):
    return {row[0] for row in connection.execute(sql) if row[0] is not None}


def _require_member(connection, value, sql, message):
    choice = (value or "").strip()
    if choice not in _text_set(connection, sql):
        raise OperationError(message)
    return choice


def _column(connection, sql):
    return [row[0] for row in connection.execute(sql) if row[0] is not None]


def _choice_text(value, allowed, message):
    if value not in allowed:
        raise OperationError(message)
    return value


def _required_text(value, message, limit):
    text = " ".join((value or "").split())
    if not text or len(text) > limit:
        raise OperationError(message)
    return text


def _require_int(value, message):
    text = (value or "").strip()
    if not text.isdigit():
        raise OperationError(message)
    return int(text)


def _optional_int(value):
    text = (value or "").strip()
    if not text:
        return None
    if not text.isdigit():
        raise OperationError("Enter a whole number, or leave the field blank.")
    return int(text)


def _bounded_int(value, message, low, high):
    number = _require_int(value, message)
    if number < low or number > high:
        raise OperationError(message)
    return number


def _require_date(value, message):
    try:
        return datetime.date.fromisoformat((value or "").strip())
    except ValueError:
        raise OperationError(message)


def _require_datetime(value, message):
    text = (value or "").strip().replace("T", " ")
    if len(text) == 16:
        text += ":00"
    try:
        return datetime.datetime.fromisoformat(text)
    except ValueError:
        raise OperationError(message)


def _stamp(value):
    return value.replace(microsecond=0).strftime("%Y-%m-%d %H:%M:%S")


def _email(value):
    text = (value or "").strip()
    if (
        len(text) > 120
        or " " in text
        or text.count("@") != 1
        or text.startswith("@")
        or text.endswith("@")
    ):
        raise OperationError("Enter an email address.")
    _local, domain = text.split("@")
    if "." not in domain or domain.startswith(".") or domain.endswith("."):
        raise OperationError("Enter an email address.")
    return text


def _phone(value):
    text = " ".join((value or "").split())
    digits = [character for character in text if character.isdigit()]
    if len(digits) < 7 or len(text) > 30:
        raise OperationError("Enter a phone number.")
    allowed = set("0123456789+ -().")
    if any(character not in allowed for character in text):
        raise OperationError("Enter a phone number using digits.")
    return text


def _money(value, message):
    text = (value or "").strip().replace("$", "").replace(",", "")
    if not text:
        raise OperationError(message)
    if text.count(".") > 1:
        raise OperationError(message)
    if "." in text and len(text.split(".")[1]) > 2:
        raise OperationError("Use at most two decimal places.")
    try:
        number = float(text)
    except ValueError:
        raise OperationError(message)
    if number < 0:
        raise OperationError(message)
    return round(number, 2)


def _reference(value):
    text = (value or "").strip()
    if len(text) < 4 or len(text) > 40:
        raise OperationError("Enter a reference of 4 to 40 characters.")
    allowed = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-")
    if any(character not in allowed for character in text):
        raise OperationError("Use letters, digits, and hyphens in the reference.")
    return text


def _cents(value):
    return int(round(float(value) * 100))


def _same_name(left, right):
    return " ".join(str(left).split()).casefold() == " ".join(str(right).split()).casefold()
