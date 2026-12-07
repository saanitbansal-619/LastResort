"""Automated checks for database changes.

The test copies last_resort_v3.db to a temporary folder and points the
application at that copy. It does not insert demonstration rows into the
working database.

Run from this folder:

    python test_writes.py
"""

import hashlib
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REAL_DB = ROOT / "last_resort_v3.db"
SQL_FILE = ROOT / "last_resort_v3.sql"
QUERY_FILE = ROOT / "queries_v3.sql"
BACKUP = Path(r"C:\Users\Saanit\Desktop\LastResort-original-backup") / "last_resort_v3.db"


def sha256(path):
    digest = hashlib.sha256()
    digest.update(Path(path).read_bytes())
    return digest.hexdigest()


def schema_text(path):
    connection = sqlite3.connect(path)
    try:
        rows = connection.execute(
            """
            SELECT sql FROM sqlite_master
            WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%'
            ORDER BY sql
            """
        ).fetchall()
    finally:
        connection.close()
    return "\n".join(row[0] for row in rows)


def table_counts(path):
    connection = sqlite3.connect(path)
    try:
        names = [
            row[0]
            for row in connection.execute(
                """
                SELECT name FROM sqlite_master
                WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
                ORDER BY name
                """
            )
        ]
        counts = {}
        for name in names:
            counts[name] = connection.execute(
                "SELECT COUNT(*) FROM " + name
            ).fetchone()[0]
    finally:
        connection.close()
    return counts


def report_counts(path):
    sys.path.insert(0, str(ROOT))
    import report_data

    connection = sqlite3.connect(
        "file:" + Path(path).resolve().as_posix() + "?mode=ro", uri=True
    )
    connection.execute("PRAGMA query_only = ON")
    try:
        counts = []
        for statement in report_data.load_statements():
            counts.append(len(connection.execute(statement).fetchall()))
    finally:
        connection.close()
    return counts


def integrity(path):
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        check = connection.execute("PRAGMA integrity_check").fetchone()[0]
        foreign = connection.execute("PRAGMA foreign_key_check").fetchall()
    finally:
        connection.close()
    return check, foreign


ORIGINAL_DB_HASH = sha256(REAL_DB)
ORIGINAL_SQL_HASH = sha256(SQL_FILE)
ORIGINAL_QUERY_HASH = sha256(QUERY_FILE)
ORIGINAL_SCHEMA = schema_text(REAL_DB)
ORIGINAL_COUNTS = table_counts(REAL_DB)
ORIGINAL_REPORTS = report_counts(REAL_DB)

os.environ["FLASK_SECRET_KEY"] = "test-secret-key-for-last-resort"
os.environ["STAFF_USERNAME"] = "staff"
os.environ["STAFF_PASSWORD"] = "test-password"

TEMP = tempfile.TemporaryDirectory()
TEMP_DB = Path(TEMP.name) / "last_resort_v3.db"
shutil.copy2(REAL_DB, TEMP_DB)
os.environ["LAST_RESORT_DB"] = str(TEMP_DB)

import app as hotel
import db

hotel.app.testing = True
RESULTS = []


def check(name, condition, detail=""):
    RESULTS.append((bool(condition), name, detail))
    print(("PASS " if condition else "FAIL ") + name + ((" — " + detail) if detail else ""))
    if not condition:
        raise AssertionError(name + " " + detail)


def count(sql, params=()):
    connection = db.get_connection()
    try:
        return connection.execute(sql, params).fetchone()[0]
    finally:
        connection.close()


def token_from(page):
    text = page.get_data(as_text=True)
    match = re.search(r'name="csrf_token" value="([^"]+)"', text)
    if not match:
        raise AssertionError("CSRF token was not rendered")
    return match.group(1)


def login(client):
    page = client.get("/staff/login")
    check("login page opens", page.status_code == 200)
    response = client.post(
        "/staff/login",
        data={
            "csrf_token": token_from(page),
            "username": "staff",
            "password": "test-password",
            "next": "/staff/overview",
        },
        follow_redirects=True,
    )
    check("staff login reaches overview", b"Hotel Operations Overview" in response.data)
    return token_from(response)


def run():
    public = hotel.app.test_client()
    blocked = public.get("/staff/overview")
    check("staff overview requires sign-in", blocked.status_code == 302)
    check(
        "staff redirect goes to login",
        "/staff/login" in blocked.headers.get("Location", ""),
    )
    export = public.get("/staff/reports/export")
    check("report download requires sign-in", export.status_code == 302)
    for path in ("/", "/destinations", "/rooms", "/experiences", "/events", "/contact", "/reserve"):
        response = public.get(path)
        check(path + " opens without staff sign-in", response.status_code == 200, str(response.status_code))

    wrong = hotel.app.test_client()
    login_page = wrong.get("/staff/login")
    rejected = wrong.post(
        "/staff/login",
        data={
            "csrf_token": token_from(login_page),
            "username": "staff",
            "password": "wrong-password",
            "next": "/staff/overview",
        },
        follow_redirects=True,
    )
    check("wrong password is rejected", b"were not accepted" in rejected.data)
    still_out = wrong.get("/staff/guests")
    check("rejected login does not open guest records", still_out.status_code == 302)

    before_reservations = count("SELECT COUNT(*) FROM Reservation")
    before_guests = count("SELECT COUNT(*) FROM guest")
    before_customers = count("SELECT COUNT(*) FROM customer")
    before_prefs = count("SELECT COUNT(*) FROM ReservationPreferenceSleeping")
    before_assignments = count("SELECT COUNT(*) FROM RoomAssignment")

    search = public.get(
        "/reserve",
        query_string={
            "searched": "1",
            "property": "Lake Tahoe",
            "check_in": "2027-08-10",
            "check_out": "2027-08-13",
            "guests": "2 guests",
            "room_type": "Any room",
        },
    )
    check("reservation search opens", search.status_code == 200)
    select = re.search(r'<select name="room_id".*?</select>', search.get_data(as_text=True), re.S)
    check("search offers a room", select is not None)
    room_ids = re.findall(r'value="(\d+)"', select.group(0))
    check("at least one room id is offered", len(room_ids) > 0, str(len(room_ids)))
    room_id = room_ids[0]
    form = {
        "csrf_token": token_from(search),
        "property": "Lake Tahoe",
        "check_in": "2027-08-10",
        "check_out": "2027-08-13",
        "guests": "2 guests",
        "room_type": "Any room",
        "first_name": "Test",
        "last_name": "Writer",
        "email": "writer.test.guest@example.com",
        "phone": "555-010-2027",
        "room_id": room_id,
        "location_pref": "",
        "proximity_pref": "Near pool",
    }
    saved = public.post("/reserve", data=form, follow_redirects=True)
    text = saved.get_data(as_text=True)
    check("reservation confirmation is shown", "Reservation " in text and "was saved" in text)
    found = re.search(r"Reservation (\d+)", text)
    check("confirmation includes an id", found is not None)
    reservation_id = int(found.group(1))
    check(
        "reservation count increased by one",
        count("SELECT COUNT(*) FROM Reservation") == before_reservations + 1,
        str(before_reservations) + " -> " + str(before_reservations + 1),
    )
    check("guest count increased by one", count("SELECT COUNT(*) FROM guest") == before_guests + 1)
    check(
        "customer count increased by one",
        count("SELECT COUNT(*) FROM customer") == before_customers + 1,
    )
    check(
        "sleeping preference count increased by one",
        count("SELECT COUNT(*) FROM ReservationPreferenceSleeping") == before_prefs + 1,
    )
    check(
        "assignment count increased by one",
        count("SELECT COUNT(*) FROM RoomAssignment") == before_assignments + 1,
    )
    link = count(
        """
        SELECT COUNT(*)
        FROM Reservation AS r
        JOIN guest AS g ON g.guestID = r.customerID
        JOIN ReservationPreference AS p ON p.reservationID = r.reservationID
        JOIN ReservationPreferenceSleeping AS s ON s.preferenceSID = p.reservationPreferenceID
        JOIN RoomAssignment AS a ON a.reservationPreferenceID = p.reservationPreferenceID
        WHERE r.reservationID = ?
          AND g.guestEmail = ?
          AND r.billingParty = r.customerID
          AND s.checkInDate = '2027-08-10'
          AND s.checkOutDate = '2027-08-13'
          AND a.roomID = ?
          AND s.proximityPref = 'Near pool'
        """,
        (reservation_id, "writer.test.guest@example.com", int(room_id)),
    )
    check("customer, guest, reservation, preference, and assignment are linked", link == 1)

    persisted = subprocess.check_output(
        [
            sys.executable,
            "-c",
            "import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); print(c.execute('SELECT COUNT(*) FROM Reservation WHERE reservationID=?', (sys.argv[2],)).fetchone()[0])",
            str(TEMP_DB),
            str(reservation_id),
        ],
        text=True,
    ).strip()
    check("a new process can read the reservation", persisted == "1", persisted)

    conflict_guests = count("SELECT COUNT(*) FROM guest")
    conflict = dict(form)
    conflict["email"] = "other.person@example.com"
    conflict["first_name"] = "Other"
    conflict["last_name"] = "Person"
    conflict["phone"] = "555-010-2028"
    conflict_page = public.post("/reserve", data=conflict, follow_redirects=True)
    check(
        "overlapping room is rejected",
        "not available" in conflict_page.get_data(as_text=True).lower(),
    )
    check(
        "rejected overlap does not add a guest",
        count("SELECT COUNT(*) FROM guest") == conflict_guests,
    )
    check(
        "rejected overlap does not add a reservation",
        count("SELECT COUNT(*) FROM Reservation") == before_reservations + 1,
    )

    mismatch = dict(form)
    mismatch["first_name"] = "Someone"
    mismatch["last_name"] = "Else"
    mismatch["room_id"] = room_ids[1] if len(room_ids) > 1 else room_id
    mismatch["check_in"] = "2027-09-01"
    mismatch["check_out"] = "2027-09-03"
    mismatch_page = public.post("/reserve", data=mismatch, follow_redirects=True)
    check(
        "same email with a different name is refused",
        "could not be confirmed" in mismatch_page.get_data(as_text=True),
    )
    check(
        "refused name match does not add a guest",
        count("SELECT COUNT(*) FROM guest") == conflict_guests,
    )

    invalid_guests = count("SELECT COUNT(*) FROM guest")
    invalid = dict(form)
    invalid["email"] = "partial.writer@example.com"
    invalid["check_out"] = "2027-08-01"
    invalid_page = public.post("/reserve", data=invalid, follow_redirects=True)
    check(
        "check-out before check-in is rejected",
        "Check-out must be after check-in" in invalid_page.get_data(as_text=True),
    )
    check(
        "invalid dates do not add a guest",
        count("SELECT COUNT(*) FROM guest") == invalid_guests,
    )

    customers_before_rollback = count("SELECT COUNT(*) FROM customer")
    duplicate_email = count(
        "SELECT guestEmail FROM guest WHERE guestID != (SELECT MAX(guestID) FROM guest) LIMIT 1"
    )
    # count() returns the first column, but the helper always returns fetchone()[0].
    # The statement above returns an email only if we select it as the value.
    rolled_back = False
    try:
        with db.transaction() as connection:
            customer_id = connection.execute(
                "INSERT INTO customer (customerType) VALUES ('Guest')"
            ).lastrowid
            email = connection.execute("SELECT guestEmail FROM guest LIMIT 1").fetchone()[0]
            connection.execute(
                """
                INSERT INTO guest (
                    guestID, guestFirstName, guestLastName, guestPhone, guestEmail
                ) VALUES (?, 'Rollback', 'Guest', '555-010-0000', ?)
                """,
                (customer_id, email),
            )
    except hotel.operations.OperationError:
        rolled_back = True
    except sqlite3.IntegrityError:
        rolled_back = True
    check("failed guest insert rolls the customer back", rolled_back)
    check(
        "customer count is unchanged after rollback",
        count("SELECT COUNT(*) FROM customer") == customers_before_rollback,
    )

    staff = hotel.app.test_client()
    login(staff)
    register = staff.get("/staff/guests?tab=reservations&q=" + str(reservation_id))
    check(
        "new reservation appears in the staff register",
        str(reservation_id).encode() in register.data and b"Test Writer" in register.data,
    )
    overview = staff.get("/staff/overview")
    check(
        "dashboard reservation count includes the new row",
        str(before_reservations + 1).encode() in overview.data,
    )

    room_to_change = count(
        """
        SELECT roomID FROM RoomDetail AS r
        WHERE r.roomStatus = 'Available' AND r.roomType = 'Sleeping' AND r.roomID != ?
          AND NOT EXISTS (
                SELECT 1 FROM RoomAssignment AS a
                JOIN ReservationPreferenceSleeping AS p
                  ON p.preferenceSID = a.reservationPreferenceID
                WHERE a.roomID = r.roomID AND p.checkOutDate > '2026-12-07'
          )
          AND NOT EXISTS (
                SELECT 1 FROM EventRoomBooking AS b
                WHERE b.RoomID = r.roomID AND b.BookingStatus = 'Confirmed'
                  AND b.BookingDate >= '2026-12-07'
          )
        ORDER BY roomID LIMIT 1
        """
        ,
        (int(room_id),),
    )
    # The helper named count returns one value. The SQL returns a room id.
    status_page = staff.get("/staff/inventory")
    token = token_from(status_page)
    changed = staff.post(
        "/staff/rooms/" + str(room_to_change) + "/status",
        data={"csrf_token": token, "room_status": "Under Repair", "tab": "rooms"},
        follow_redirects=True,
    )
    check("room status update is accepted", b"room status was updated" in changed.data)
    status_value = count(
        "SELECT roomStatus FROM RoomDetail WHERE roomID = ?",
        (room_to_change,),
    )
    check("database status is Under Repair", status_value == "Under Repair", str(status_value))
    offered = public.get(
        "/reserve",
        query_string={
            "searched": "1",
            "property": "Lake Tahoe",
            "check_in": "2027-12-01",
            "check_out": "2027-12-03",
            "guests": "1 guest",
            "room_type": "Any room",
        },
    )
    offered_select = re.search(
        r'<select name="room_id".*?</select>', offered.get_data(as_text=True), re.S
    )
    offered_ids = re.findall(r'value="(\d+)"', offered_select.group(0)) if offered_select else []
    check(
        "out-of-service room is not offered",
        str(room_to_change) not in offered_ids,
    )
    restored = staff.post(
        "/staff/rooms/" + str(room_to_change) + "/status",
        data={"csrf_token": token, "room_status": "Available", "tab": "rooms"},
        follow_redirects=True,
    )
    check("room status can be restored", b"room status was updated" in restored.data)

    guest_page = staff.get("/staff/guests")
    token = token_from(guest_page)
    registered = staff.post(
        "/staff/guests/register",
        data={
            "csrf_token": token,
            "first_name": "Desk",
            "last_name": "Register",
            "email": "desk.register@example.com",
            "phone": "555-010-3000",
        },
        follow_redirects=True,
    )
    check("staff can register a guest", b"was registered" in registered.data)
    updated = staff.post(
        "/staff/guests/"
        + str(count("SELECT guestID FROM guest WHERE guestEmail = 'desk.register@example.com'"))
        + "/contact",
        data={
            "csrf_token": token,
            "phone": "555-010-3001",
            "email": "desk.register@example.com",
        },
        follow_redirects=True,
    )
    check("staff can update a phone number", b"were updated" in updated.data)
    phone = count(
        "SELECT guestPhone FROM guest WHERE guestEmail = 'desk.register@example.com'"
    )
    check("updated phone is stored", phone == "555-010-3001", str(phone))

    preference_id = count(
        "SELECT reservationPreferenceID FROM ReservationPreference WHERE reservationID = ?",
        (reservation_id,),
    )
    bed_type = count(
        "SELECT bedType FROM ReservationPreferenceSleeping WHERE preferenceSID = ?",
        (preference_id,),
    )
    bed_num = count(
        "SELECT bedNum FROM ReservationPreferenceSleeping WHERE preferenceSID = ?",
        (preference_id,),
    )
    compatible = []
    connection = db.get_connection()
    try:
        for candidate in room_ids[1:]:
            row = connection.execute(
                """
                SELECT 1 FROM roomBed
                WHERE roomID = ? AND bedSize = ? AND bedQuantity >= ?
                """,
                (int(candidate), bed_type, bed_num),
            ).fetchone()
            if row is not None:
                compatible.append(candidate)
                break
    finally:
        connection.close()
    check("another compatible room is free", len(compatible) == 1, bed_type)
    moved = staff.post(
        "/staff/reservations/assign",
        data={
            "csrf_token": token,
            "reservation_id": str(reservation_id),
            "preference_id": str(preference_id),
            "room_id": compatible[0],
        },
        follow_redirects=True,
    )
    moved_ok = b"room assignment was saved" in moved.data
    check(
        "staff can move an assignment that has no stay",
        moved_ok,
        "" if moved_ok else moved.get_data(as_text=True)[:500],
    )
    check(
        "assignment points at the new room",
        str(
            count(
                "SELECT roomID FROM RoomAssignment WHERE reservationPreferenceID = ?",
                (preference_id,),
            )
        )
        == compatible[0],
    )

    event_page = staff.get("/staff/events")
    token = token_from(event_page)
    before_events = count("SELECT COUNT(*) FROM Event")
    created = staff.post(
        "/staff/events/create",
        data={
            "csrf_token": token,
            "event_name": "Test Writers Meeting",
            "event_type": "Meeting",
            "start": "2027-09-01T09:00",
            "end": "2027-09-01T12:00",
            "estimated_attendance": "10",
            "estimated_hotel_guests": "2",
            "host_kind": "guest",
            "host_guest_id": "1",
            "host_organization_id": "16",
        },
        follow_redirects=True,
    )
    check("event is created", b"was created" in created.data)
    event_id = count("SELECT MAX(EventID) FROM Event")
    check("event count increased by one", count("SELECT COUNT(*) FROM Event") == before_events + 1)
    slot_id = count("SELECT TimeSlotID FROM MeetingTimeSlot WHERE SlotName = 'Morning'")
    booked = staff.post(
        "/staff/events/book",
        data={
            "csrf_token": token,
            "event_id": str(event_id),
            "room_id": "12",
            "time_slot_id": str(slot_id),
            "booking_date": "2027-09-01",
            "booking_status": "Confirmed",
        },
        follow_redirects=True,
    )
    check("facility booking is saved", b"booking was saved" in booked.data)
    wall = staff.post(
        "/staff/events/book",
        data={
            "csrf_token": token,
            "event_id": str(event_id),
            "room_id": "10",
            "time_slot_id": str(slot_id),
            "booking_date": "2027-09-01",
            "booking_status": "Confirmed",
        },
        follow_redirects=True,
    )
    # Room 12 was booked above. Rooms 10 and 11 share a movable wall.
    check("ballroom booking is saved", b"booking was saved" in wall.data or b"was saved" in wall.data)
    blocked_wall = staff.post(
        "/staff/events/book",
        data={
            "csrf_token": token,
            "event_id": str(event_id),
            "room_id": "11",
            "time_slot_id": str(slot_id),
            "booking_date": "2027-09-01",
            "booking_status": "Confirmed",
        },
        follow_redirects=True,
    )
    check(
        "movable-wall neighbor cannot be confirmed at the same time",
        "movable wall" in blocked_wall.get_data(as_text=True),
    )
    booking_id = count("SELECT MAX(BookingID) FROM EventRoomBooking")
    duplicate_booking = staff.post(
        "/staff/events/book",
        data={
            "csrf_token": token,
            "event_id": str(event_id),
            "room_id": "12",
            "time_slot_id": str(slot_id),
            "booking_date": "2027-09-01",
            "booking_status": "Confirmed",
        },
        follow_redirects=True,
    )
    check(
        "conflicting confirmed booking is rejected",
        "already has a confirmed booking" in duplicate_booking.get_data(as_text=True),
    )
    check(
        "rejected booking does not add a row",
        count("SELECT COUNT(*) FROM EventRoomBooking WHERE EventID = ?", (event_id,)) == 2,
    )
    before_attendance = count("SELECT COUNT(*) FROM EventAttendance")
    added = staff.post(
        "/staff/events/attendance",
        data={
            "csrf_token": token,
            "event_id": str(event_id),
            "guest_id": "2",
            "attendance_status": "Registered",
        },
        follow_redirects=True,
    )
    check("attendee is registered", b"added to the attendance list" in added.data)
    attendance_id = count("SELECT MAX(AttendanceID) FROM EventAttendance")
    duplicate_attendee = staff.post(
        "/staff/events/attendance",
        data={
            "csrf_token": token,
            "event_id": str(event_id),
            "guest_id": "2",
            "attendance_status": "Registered",
        },
        follow_redirects=True,
    )
    check(
        "duplicate attendance is rejected",
        "already listed" in duplicate_attendee.get_data(as_text=True),
    )
    checked = staff.post(
        "/staff/attendance/" + str(attendance_id),
        data={
            "csrf_token": token,
            "event_id": str(event_id),
            "attendance_status": "Checked In",
            "check_in_time": "2027-09-01T09:05",
        },
        follow_redirects=True,
    )
    check("attendance status is updated", b"attendance record was updated" in checked.data)
    status = count(
        "SELECT AttendanceStatus FROM EventAttendance WHERE AttendanceID = ?",
        (attendance_id,),
    )
    check("attendance status is Checked In", status == "Checked In", str(status))
    check(
        "attendance count increased by one",
        count("SELECT COUNT(*) FROM EventAttendance") == before_attendance + 1,
    )
    listed = staff.get("/staff/events?tab=overview&event=" + str(event_id))
    check("new event appears on the events page", b"Test Writers Meeting" in listed.data)

    invoice_id = 10
    before_paid = count(
        "SELECT ROUND(COALESCE(SUM(amount), 0), 2) FROM PaymentEntry WHERE invoiceID = ?",
        (invoice_id,),
    )
    before_status = count("SELECT status FROM Invoice WHERE invoiceID = ?", (invoice_id,))
    billing = staff.get("/staff/billing?tab=invoices&invoice=10")
    token = token_from(billing)
    paid = staff.post(
        "/staff/payments",
        data={
            "csrf_token": token,
            "invoice_id": "10",
            "amount": "10.00",
            "method": "Cash",
            "reference": "TEST-PAY-10A",
        },
        follow_redirects=True,
    )
    check("partial payment is recorded", b"Payment " in paid.data and b"was recorded" in paid.data)
    after_paid = count(
        "SELECT ROUND(COALESCE(SUM(amount), 0), 2) FROM PaymentEntry WHERE invoiceID = 10"
    )
    check(
        "invoice payments increased by 10",
        abs(float(after_paid) - float(before_paid) - 10) < 0.001,
        str(before_paid) + " -> " + str(after_paid),
    )
    check(
        "partial payment leaves the invoice issued",
        count("SELECT status FROM Invoice WHERE invoiceID = 10") == "Issued",
    )
    over = staff.post(
        "/staff/payments",
        data={
            "csrf_token": token,
            "invoice_id": "10",
            "amount": "99999.00",
            "method": "Cash",
            "reference": "TEST-PAY-10B",
        },
        follow_redirects=True,
    )
    check("overpayment is rejected", "higher than the remaining balance" in over.get_data(as_text=True))
    check(
        "rejected overpayment is not stored",
        count("SELECT COUNT(*) FROM PaymentEntry WHERE referenceNumber = 'TEST-PAY-10B'") == 0,
    )
    balance = round(float(count(
        """
        SELECT ROUND(
            (
                SELECT ROUND(SUM(c.quantity * c.unitPrice * a.splitPercent / 100.0 * (1 + i.taxRate * s.isTaxable)), 2)
                FROM AllocationEntry a
                JOIN Charge c ON c.chargeID = a.chargeID
                JOIN Service s ON s.serviceID = c.serviceID
                JOIN Invoice i ON i.invoiceID = a.invoiceID
                WHERE a.invoiceID = 10
            ) - (
                SELECT ROUND(COALESCE(SUM(amount), 0), 2) FROM PaymentEntry WHERE invoiceID = 10
            ), 2)
        """
    )), 2)
    settled = staff.post(
        "/staff/payments",
        data={
            "csrf_token": token,
            "invoice_id": "10",
            "amount": f"{balance:.2f}",
            "method": "Wire Transfer",
            "reference": "TEST-PAY-10C",
        },
        follow_redirects=True,
    )
    check("final payment is recorded", b"was recorded" in settled.data)
    check(
        "fully paid invoice is marked Paid",
        count("SELECT status FROM Invoice WHERE invoiceID = 10") == "Paid",
        "was " + str(before_status),
    )
    before_charges = count("SELECT COUNT(*) FROM Charge")
    charged = staff.post(
        "/staff/charges",
        data={
            "csrf_token": token,
            "invoice_id": "13",
            "guest_id": "1",
            "service_id": "1",
            "quantity": "1",
            "description": "Test service charge",
        },
        follow_redirects=True,
    )
    check("service charge is recorded", b"was allocated" in charged.data)
    check(
        "charge and allocation were both saved",
        count("SELECT COUNT(*) FROM Charge") == before_charges + 1
        and count(
            """
            SELECT COUNT(*) FROM AllocationEntry
            WHERE invoiceID = 13 AND chargeID = (SELECT MAX(chargeID) FROM Charge)
            """
        )
        == 1,
    )
    check(
        "a new charge does not mark the invoice paid",
        count("SELECT status FROM Invoice WHERE invoiceID = 13") == "Issued",
    )

    directory_before = report_row_count(14)
    stay_id = count(
        """
        SELECT s.stayID
        FROM Stay s
        JOIN StayPrivacy p ON p.stayID = s.stayID AND p.keepWhereaboutsPrivate = 0
        WHERE s.actualCheckIn <= '2026-10-03 17:00:00'
          AND (s.actualCheckOut IS NULL OR s.actualCheckOut > '2026-10-03 17:00:00')
        ORDER BY s.stayID LIMIT 1
        """
    )
    stay_hotel = count(
        """
        SELECT h.hotelID
        FROM Stay AS s
        JOIN RoomAssignment AS a ON a.assignmentID = s.assignmentID
        JOIN RoomDetail AS r ON r.roomID = a.roomID
        JOIN Wings AS w ON w.wingID = r.wingID
        JOIN Building AS b ON b.buildingID = w.buildingID
        JOIN Hotel AS h ON h.hotelID = b.hotelID
        WHERE s.stayID = ?
        """,
        (stay_id,),
    )
    private = staff.post(
        "/staff/stays/privacy",
        data={"csrf_token": token, "stay_id": str(stay_id), "keep_private": "1"},
        follow_redirects=True,
    )
    check("privacy choice is saved", b"privacy choice was saved" in private.data)
    directory_private = report_row_count(14)
    check(
        "directory shrinks when whereabouts are marked private",
        directory_private < directory_before,
        str(directory_before) + " -> " + str(directory_private),
    )
    staff.post(
        "/staff/stays/privacy",
        data={"csrf_token": token, "stay_id": str(stay_id), "keep_private": "0"},
        follow_redirects=True,
    )
    check(
        "directory returns when the opt-in is restored",
        report_row_count(14) == directory_before,
    )
    pending_before = report_row_count(13)
    message = staff.post(
        "/staff/messages",
        data={
            "csrf_token": token,
            "hotel_id": str(stay_hotel),
            "recipient": "Directory Guest",
            "sender_name": "Front Desk Test",
            "callback": "555-010-4444",
            "stay_id": str(stay_id),
            "message_text": "A package is at the desk.",
        },
        follow_redirects=True,
    )
    check("guest message is recorded", b"was recorded" in message.data)
    check("pending message count increased", report_row_count(13) == pending_before + 1)
    message_id = count("SELECT MAX(messageID) FROM GuestMessage")
    delivered = staff.post(
        "/staff/messages/deliver",
        data={"csrf_token": token, "message_id": str(message_id), "stay_id": str(stay_id)},
        follow_redirects=True,
    )
    check("message is marked delivered", b"marked delivered" in delivered.data)
    check("pending message count returns", report_row_count(13) == pending_before)

    card = staff.post(
        "/staff/cards",
        data={
            "csrf_token": token,
            "guest_id": "1",
            "card_status": "Expired",
            "issue_date": "2027-01-01",
            "expiration_date": "2027-01-05",
        },
        follow_redirects=True,
    )
    check("access card is recorded", b"was recorded" in card.data)
    card_id = count("SELECT MAX(CardID) FROM AccessCard")
    logged = staff.post(
        "/staff/access-log",
        data={
            "csrf_token": token,
            "card_id": str(card_id),
            "room_id": "1",
            "direction": "In",
            "granted": "1",
            "access_time": "2027-01-02T15:00",
        },
        follow_redirects=True,
    )
    check("staff-entered access record is saved", b"Staff-entered access record" in logged.data)

    facilities = staff.get("/staff/inventory?tab=facilities")
    check("inventory shows movable-wall adjacency", b"movable wall" in facilities.data)
    rooms_page = staff.get("/staff/inventory?tab=rooms")
    check("inventory shows wing access", b"Near the pool" in rooms_page.data or b"Not near the pool" in rooms_page.data)

    routes = [
        "/staff/overview",
        "/staff/overview/export",
        "/staff/inventory",
        "/staff/inventory?tab=facilities&property=Sedona&kind=Meeting+Room&status=Available",
        "/staff/guests",
        "/staff/guests?tab=reservations&reservation_type=Sleeping&q=Test",
        "/staff/guests?tab=stays",
        "/staff/guests?tab=directory",
        "/staff/guests?tab=messages",
        "/staff/events",
        "/staff/events?tab=schedule",
        "/staff/events?tab=attendance",
        "/staff/events?tab=access&view=cards",
        "/staff/events?tab=access&view=logs",
        "/staff/billing",
        "/staff/billing?tab=payments",
        "/staff/billing?tab=charges",
        "/staff/billing?tab=services",
        "/rooms?property=Sedona&room_type=Classic+King&guests=2&bed=King&price=300",
        "/contact",
        "/events",
    ]
    for path in routes:
        response = staff.get(path) if path.startswith("/staff") else public.get(path)
        check(path + " responds", response.status_code == 200, str(response.status_code))
    for index in range(15):
        response = staff.get("/staff/reports?report=" + str(index))
        check("report " + str(index + 1) + " page opens", response.status_code == 200)
        download = staff.get("/staff/reports/export?report=" + str(index))
        check(
            "report " + str(index + 1) + " csv downloads",
            download.status_code == 200 and b"," in download.data,
        )

    temp_reports = report_counts(TEMP_DB)
    check("all 15 queries run on the temporary database", len(temp_reports) == 15)
    temp_check, temp_foreign = integrity(TEMP_DB)
    check("temporary database integrity_check", temp_check == "ok", str(temp_check))
    check("temporary database foreign_key_check", temp_foreign == [], str(temp_foreign))
    check(
        "temporary schema matches the original schema",
        schema_text(TEMP_DB) == ORIGINAL_SCHEMA,
    )


def report_row_count(index):
    import report_data

    return len(report_data.run(index)["rows"])


def main():
    failed = None
    try:
        run()
    except Exception as exc:
        failed = exc
        traceback.print_exc()
    finally:
        end_hash = sha256(REAL_DB)
        end_sql = sha256(SQL_FILE)
        end_query = sha256(QUERY_FILE)
        end_counts = table_counts(REAL_DB)
        end_reports = report_counts(REAL_DB)
        real_check, real_foreign = integrity(REAL_DB)
        print("--- working database ---")
        print("db hash unchanged", end_hash == ORIGINAL_DB_HASH, end_hash)
        print("sql hash unchanged", end_sql == ORIGINAL_SQL_HASH, end_sql)
        print("query hash unchanged", end_query == ORIGINAL_QUERY_HASH, end_query)
        print("schema unchanged", schema_text(REAL_DB) == ORIGINAL_SCHEMA)
        print("table counts unchanged", end_counts == ORIGINAL_COUNTS)
        print("report counts unchanged", end_reports == ORIGINAL_REPORTS, end_reports)
        print("integrity", real_check, "foreign keys", real_foreign)
        if BACKUP.is_file():
            print("backup schema match", schema_text(BACKUP) == ORIGINAL_SCHEMA)
        passed = sum(1 for item in RESULTS if item[0])
        print("checks passed", passed, "of", len(RESULTS))
        TEMP.cleanup()
    if failed is not None or any(not item[0] for item in RESULTS):
        sys.exit(1)
    if sha256(REAL_DB) != ORIGINAL_DB_HASH:
        sys.exit(1)


if __name__ == "__main__":
    main()
