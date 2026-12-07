"""Last Resort Hotels, Flask edition.

Operational pages read last_resort_v3.db. Routes that save a reservation,
payment, guest change, or similar record use a writable transaction.
data.py still supplies photographs and marketing copy.

Pass filter values as bound parameters.
Do not build SQL by joining user input into the statement text.

Run from this folder:

    python app.py
"""

import csv
import datetime
import io
import sqlite3

from flask import (
    Flask,
    Response,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

import auth
import billing_data
import data
import db
import event_data
import guest_data
import operations
import overview_data
import report_data
import room_data

auth.load_local_env()
app = Flask(__name__)
app.secret_key, EPHEMERAL_SECRET = auth.secret_key()


@app.context_processor
def template_helpers():
    """Values available in every template."""

    def media(path):
        """Turn a data.py image path into a URL."""
        if str(path).startswith(("http://", "https://")):
            return path
        return url_for("static", filename=path)

    kept = session.get("kept_form")
    if kept is None:
        kept = {}
    return {
        "media": media,
        "csrf_token": auth.csrf_token,
        "kept": kept,
        "staff_user": session.get("staff_user"),
    }


@app.before_request
def protect_writes_and_staff():
    """POST forms need a token. Staff pages need a session."""
    if request.method == "POST" and not auth.csrf_ok():
        flash("The form expired. Reload the page and submit it again.", "error")
        return redirect(auth.safe_return(url_for("home")))
    if request.path.startswith("/staff") and request.endpoint != "staff_login":
        if not auth.staff_logged_in():
            target = request.full_path if request.method == "GET" else "/staff"
            return redirect(url_for("staff_login", next=target))


@app.after_request
def drop_kept_form(response):
    """Form values are shown once, on the next rendered page."""
    if request.method == "GET":
        session.pop("kept_form", None)
    return response


@app.template_filter("status_class")
def status_class(value):
    """'Under Repair' becomes the CSS class under-repair."""
    return str(value).lower().replace(" ", "-")


@app.template_filter("money")
def money(value):
    """1500 becomes 1,500. Used for facility base rates."""
    return f"{int(value):,}"


def choice(name, allowed, default):
    """Read one query parameter, or use the default when it is unknown."""
    value = request.args.get(name, default)
    if value not in allowed:
        return default
    return value


def read_index(name, count, default):
    raw = request.args.get(name, "")
    if raw.isdigit():
        number = int(raw)
        if 0 <= number < count:
            return number
    return default


def read_optional_index(name, count):
    raw = request.args.get(name)
    if raw is None or not str(raw).isdigit():
        return None
    number = int(raw)
    if 0 <= number < count:
        return number
    return None


def is_date(value):
    try:
        datetime.date.fromisoformat(value)
    except (TypeError, ValueError):
        return False
    return True


def read_int(name):
    raw = request.args.get(name, "")
    if str(raw).isdigit():
        return int(raw)
    return None


def keep_form():
    kept = {}
    for key in request.form:
        if key in ("csrf_token", "password"):
            continue
        kept[key] = request.form.get(key, "")
    session["kept_form"] = kept


def attempt(action, fallback):
    """Run a database change and redirect. Success is flashed only after commit."""
    try:
        return action()
    except operations.OperationError as exc:
        keep_form()
        flash(str(exc), "error")
        return redirect(auth.safe_return(fallback))
    except sqlite3.IntegrityError:
        keep_form()
        flash(
            "That change could not be saved because it conflicts with an existing record.",
            "error",
        )
        return redirect(auth.safe_return(fallback))
    except sqlite3.OperationalError:
        keep_form()
        flash("The database was busy. Submit the form again.", "error")
        return redirect(auth.safe_return(fallback))


def csv_download(filename, headers, rows):
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(headers)
    for row in rows:
        writer.writerow(row)
    return Response(
        buffer.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=" + filename},
    )


def price_label(value):
    number = float(value)
    if number == int(number):
        return f"{int(number):,}"
    return f"{number:,.2f}"


def room_filters():
    """Public room-browser filters. Names match the form fields."""
    return {
        "property": choice("property", ["All", "Lake Tahoe", "Sedona"], "All"),
        "room_type": choice(
            "room_type",
            ["All", "Classic King", "Double Queen", "Luxury Suite"],
            "All",
        ),
        "guests": choice("guests", ["1", "2", "3", "4"], "1"),
        "bed": choice("bed", ["All", "King", "Queen"], "All"),
        "price": choice("price", ["220", "300", "500"], "500"),
    }


def render_rooms(selected_room):
    filters = room_filters()
    return render_template(
        "rooms.html",
        page="rooms",
        photos=data.PHOTOS,
        filters=filters,
        rooms=room_data.public_rooms(filters),
        selected_room=selected_room,
    )


@app.route("/")
def home():
    return render_template(
        "home.html",
        page="home",
        photos=data.PHOTOS,
        preview_rooms=room_data.preview_rooms(),
    )


@app.route("/destinations")
def destinations():
    return render_template(
        "destinations.html",
        page="destinations",
        photos=data.PHOTOS,
    )


@app.route("/rooms")
def rooms():
    return render_rooms(None)


@app.route("/rooms/<int:room_id>")
def room_detail(room_id):
    room = room_data.public_room(room_id)
    if room is None:
        return redirect(url_for("rooms", **room_filters()))
    return render_rooms(room)


def reserve_search(source):
    """Read the public search fields. Unknown values fall back to the form defaults."""
    property_name = source.get("property", "Lake Tahoe")
    if property_name not in ("Lake Tahoe", "Sedona"):
        property_name = "Lake Tahoe"
    guests = source.get("guests", "1 guest")
    if guests not in ("1 guest", "2 guests", "3 guests", "4 guests"):
        guests = "1 guest"
    room_type = source.get("room_type", "Any room")
    if room_type not in ("Any room", "Classic King", "Double Queen", "Luxury Suite"):
        room_type = "Any room"
    check_in = source.get("check_in", "")
    check_out = source.get("check_out", "")
    return {
        "property": property_name,
        "check_in": check_in if is_date(check_in) else "",
        "check_out": check_out if is_date(check_out) else "",
        "guests": guests,
        "room_type": room_type,
    }


def reservation_results(search):
    """Return matching rooms, or a notice when the dates cannot be searched."""
    if not search["check_in"] or not search["check_out"]:
        return [], "Enter a check-in date and a check-out date."
    arrival = datetime.date.fromisoformat(search["check_in"])
    departure = datetime.date.fromisoformat(search["check_out"])
    if departure <= arrival:
        return [], "Check-out must be after check-in."
    guest_count = int(search["guests"].split()[0])
    rooms = room_data.available_rooms(
        search["property"],
        search["check_in"],
        search["check_out"],
        guest_count,
        search["room_type"],
    )
    return rooms, ""


@app.route("/reserve", methods=["GET", "POST"])
def reserve():
    if request.method == "POST":
        search = reserve_search(request.form)

        def action():
            receipt = operations.create_public_reservation(request.form)
            session["reservation_receipt"] = receipt
            session.pop("kept_form", None)
            flash("The reservation was saved.", "success")
            target = {"confirmed": "1", "searched": "1"}
            target.update(search)
            return redirect(url_for("reserve", **target))

        fallback = {"searched": "1"}
        fallback.update(search)
        return attempt(action, url_for("reserve", **fallback))

    if request.args.get("clear") == "1":
        session.pop("reservation_receipt", None)
        return redirect(url_for("reserve"))
    search = reserve_search(request.args)
    searched = request.args.get("searched") == "1"
    rooms = []
    notice = ""
    if searched:
        rooms, notice = reservation_results(search)
    receipt = None
    if request.args.get("confirmed") == "1":
        receipt = session.get("reservation_receipt")
    options = operations.option_lists()
    return render_template(
        "reserve.html",
        page="reserve",
        photos=data.PHOTOS,
        rooms=rooms,
        notice=notice,
        search=search,
        searched=searched,
        receipt=receipt,
        location_prefs=options["location_prefs"],
        proximity_prefs=options["proximity_prefs"],
    )


@app.route("/experiences")
def experiences():
    prices = {}
    for service in billing_data.services():
        prices[service["name"]] = price_label(service["price"])
    return render_template(
        "experiences.html",
        page="experiences",
        photos=data.PHOTOS,
        prices=prices,
    )


@app.route("/events", methods=["GET", "POST"])
def events():
    if request.method == "POST":
        # There is no inquiry table. This does not create an Event or a booking.
        return redirect(url_for("events", sent="1"))
    facilities = room_data.staff_facilities(
        {"property": "All", "kind": "All types", "status": "All statuses"}
    )
    return render_template(
        "events.html",
        page="events",
        photos=data.PHOTOS,
        facilities=facilities,
        sent=request.args.get("sent") == "1",
    )


@app.route("/contact", methods=["GET", "POST"])
def contact():
    if request.method == "POST":
        # There is no contact table. Guest messages are only for an in-house stay.
        return redirect(url_for("contact", sent="1"))
    return render_template(
        "contact.html",
        page="contact",
        photos=data.PHOTOS,
        sent=request.args.get("sent") == "1",
    )


@app.route("/staff/login", methods=["GET", "POST"])
def staff_login():
    if auth.staff_logged_in():
        return redirect(url_for("staff_overview"))
    error = ""
    if request.method == "POST":
        if not auth.credentials_configured():
            error = "Set STAFF_USERNAME and STAFF_PASSWORD before signing in."
        elif auth.password_matches(
            request.form.get("username", ""), request.form.get("password", "")
        ):
            session["staff_user"] = request.form.get("username", "").strip()
            session.pop("kept_form", None)
            return redirect(auth.safe_staff_target(request.form.get("next")))
        else:
            error = "Those staff credentials were not accepted."
            keep_form()
    return render_template(
        "staff/login.html",
        page="login",
        photos=data.PHOTOS,
        error=error,
        configured=auth.credentials_configured(),
        ephemeral_secret=EPHEMERAL_SECRET,
        next_url=auth.safe_staff_target(request.args.get("next")),
    )


@app.route("/staff/logout", methods=["POST"])
def staff_logout():
    session.pop("staff_user", None)
    flash("You have signed out of the staff portal.", "success")
    return redirect(url_for("staff_login"))


@app.route("/staff")
def staff_home():
    return redirect(url_for("staff_overview"))


@app.route("/staff/overview")
def staff_overview():
    overview, featured, reservations = overview_data.load()
    return render_template(
        "staff/overview.html",
        page="overview",
        overview=overview,
        featured=featured,
        reservations=reservations,
    )


@app.route("/staff/overview/export")
def export_overview():
    overview, featured, reservations = overview_data.load()
    headers = ["Measure", "Value"]
    rows = [
        ["Properties", overview["properties"]],
        ["Room and facility records", overview["records"]],
        ["Available status", overview["available"]],
        ["Under repair", overview["under_repair"]],
        ["Renovation", overview["renovation"]],
        ["Guests", overview["registered_guests"]],
        ["Organizations", overview["organizations"]],
        ["Reservations", overview["reservations"]],
        ["Stays", overview["stays"]],
        ["Completed stays", overview["completed_stays"]],
        ["Events", overview["events"]],
        ["Invoices", overview["invoices"]],
        ["Issued invoices", overview["issued_invoices"]],
        ["Paid invoices", overview["paid_invoices"]],
        ["Payments", overview["payments"]],
        ["Payment total", overview["payment_total"]],
    ]
    if featured:
        rows.append(["Most recent or upcoming event", featured["name"]])
        rows.append(["Event timing", featured["status"]])
    return csv_download("overview.csv", headers, rows)


def inventory_filters():
    return {
        "property": choice("property", ["All", "Lake Tahoe", "Sedona"], "All"),
        "kind": choice(
            "kind",
            [
                "All types",
                "Classic King",
                "Double Queen",
                "Luxury Suite",
                "Meeting Room",
                "Ballroom",
                "Pool Patio",
                "Courtyard",
            ],
            "All types",
        ),
        "status": choice(
            "status",
            ["All statuses", "Available", "Under Repair", "Renovation"],
            "All statuses",
        ),
    }


@app.route("/staff/inventory")
def staff_inventory():
    filters = inventory_filters()
    tab = choice("tab", ["rooms", "facilities"], "rooms")
    counts = room_data.inventory_counts()
    if tab == "rooms":
        total = counts["sleeping"] + counts["suites"]
    else:
        total = counts["facilities"]
    filtered = (
        filters["property"] != "All"
        or filters["kind"] != "All types"
        or filters["status"] != "All statuses"
    )
    return render_template(
        "staff/inventory.html",
        page="inventory",
        tab=tab,
        filters=filters,
        filtered=filtered,
        total=total,
        counts=counts,
        rooms=room_data.staff_rooms(filters),
        facilities=room_data.staff_facilities(filters),
    )


@app.route("/staff/guests")
def staff_guests():
    tab = choice(
        "tab",
        ["guests", "reservations", "stays", "directory", "messages"],
        "guests",
    )
    query = request.args.get("q", "").strip()
    reservation_type = choice(
        "reservation_type",
        ["All types", "Sleeping", "Meeting", "Both"],
        "All types",
    )
    guest_rows = []
    reservations = []
    stays = []
    directory = None
    messages = None
    guest = None
    reservation = None
    if tab == "guests":
        guest_rows = guest_data.search_guests(query)
        guest_id = read_int("guest")
        if guest_id is not None:
            guest = guest_data.guest_detail(guest_id)
    elif tab == "reservations":
        reservations = guest_data.search_reservations(query, reservation_type)
        reservation_id = read_int("reservation")
        if reservation_id is not None:
            reservation = guest_data.reservation_detail(reservation_id)
        if reservation is not None:
            _attach_room_choices(reservation)
    elif tab == "stays":
        stays = guest_data.search_stays(query)
        guest_id = read_int("guest")
        if guest_id is not None:
            guest = guest_data.guest_detail(guest_id)
    elif tab == "directory":
        directory = guest_data.directory()
    else:
        messages = guest_data.pending_messages()
    return render_template(
        "staff/guests.html",
        page="guests",
        tab=tab,
        query=query,
        reservation_type=reservation_type,
        guest_rows=guest_rows,
        reservations=reservations,
        stays=stays,
        directory=directory,
        messages=messages,
        guest=guest,
        reservation=reservation,
        options=operations.option_lists(),
        undelivered=guest_data.undelivered_messages() if tab == "messages" else [],
    )


@app.route("/staff/events")
def staff_events():
    tab = choice(
        "tab",
        ["overview", "schedule", "attendance", "access"],
        "overview",
    )
    events = event_data.events()
    selected = read_int("event")
    chosen = None
    for item in events:
        if item["id"] == selected:
            chosen = item
    if chosen is None and events:
        chosen = events[-1]
        selected = chosen["id"]
    schedule = event_data.schedule() if tab == "schedule" else []
    view = choice("view", ["cards", "logs"], "cards")
    query = request.args.get("q", "").strip()
    cards = []
    logs = []
    if tab == "access":
        if view == "cards":
            cards = event_data.access_cards(query)
        else:
            logs = event_data.access_logs(query)
    return render_template(
        "staff/events.html",
        page="events",
        tab=tab,
        events=events,
        selected=selected,
        event=chosen,
        schedule=schedule,
        view=view,
        query=query,
        cards=cards,
        logs=logs,
        options=operations.option_lists(),
        guests=guest_data.guest_options(),
        organizations=guest_data.organization_options(),
        facilities=room_data.staff_facilities(
            {"property": "All", "kind": "All types", "status": "All statuses"}
        ),
        slots=event_data.time_slots(),
        attendees=event_data.attendees(chosen["id"])
        if tab == "attendance" and chosen
        else [],
        room_options=room_data.all_room_options() if tab == "access" else [],
    )


@app.route("/staff/billing")
def staff_billing():
    tab = choice("tab", ["invoices", "payments", "charges", "services"], "invoices")
    query = request.args.get("q", "").strip()
    status = choice("status", ["All statuses", "Issued", "Paid"], "All statuses")
    categories = billing_data.service_categories()
    category = choice("category", ["All categories"] + categories, "All categories")
    invoices = []
    payments = []
    charges = []
    services = []
    selected_invoice = None
    outstanding = None
    issued_count = 0
    paid_count = 0
    if tab == "invoices":
        invoices = billing_data.invoices(query, status)
        issued_count = len(billing_data.invoices("", "Issued"))
        paid_count = len(billing_data.invoices("", "Paid"))
        outstanding = report_data.run(8)
        invoice_id = read_int("invoice")
        if invoice_id is not None:
            selected_invoice = billing_data.invoice_detail(invoice_id)
    elif tab == "payments":
        payments = billing_data.payments(query)
    elif tab == "charges":
        charges = billing_data.charges(query, category)
    else:
        services = billing_data.services()
    return render_template(
        "staff/billing.html",
        page="billing",
        tab=tab,
        query=query,
        status=status,
        category=category,
        categories=categories,
        invoices=invoices,
        payments=payments,
        charges=charges,
        services=services,
        selected_invoice=selected_invoice,
        outstanding=outstanding,
        issued_count=issued_count,
        paid_count=paid_count,
        options=operations.option_lists(),
        issued=billing_data.issued_invoices()
        if tab in ("invoices", "charges")
        else [],
        guest_choices=guest_data.guest_options() if tab == "charges" else [],
        service_choices=billing_data.services() if tab == "charges" else [],
    )


@app.route("/staff/reports")
def staff_reports():
    reports = report_data.reports()
    selected = read_index("report", len(reports), 0)
    return render_template(
        "staff/reports.html",
        page="reports",
        reports=reports,
        selected=selected,
        result=report_data.run(selected),
    )


@app.route("/staff/reports/export")
def export_report():
    reports = report_data.reports()
    selected = read_index("report", len(reports), 0)
    result = report_data.run(selected)
    filename = "report-" + str(result["number"]) + ".csv"
    return csv_download(filename, result["headers"], result["rows"])


def _attach_room_choices(reservation):
    """Rooms that are free for each sleeping preference on this reservation."""
    assignments = {
        item["preference_id"]: item for item in reservation.get("assignments", [])
    }
    for pref in reservation["sleeping"]:
        assignment = assignments.get(pref["preference_id"])
        pref["assignment"] = assignment
        exclude = assignment["assignment_id"] if assignment else None
        bed_type = pref.get("bed_type_value") or None
        pref["room_choices"] = room_data.available_room_choices(
            pref["check_in"],
            pref["check_out"],
            pref["guests"],
            bed_type,
            pref["bed_count"],
            exclude,
        )


@app.route("/staff/guests/register", methods=["POST"])
def register_guest():
    def action():
        guest_id = operations.register_guest(request.form)
        flash("Guest " + str(guest_id) + " was registered.", "success")
        return redirect(url_for("staff_guests", tab="guests", guest=guest_id))

    return attempt(action, url_for("staff_guests", tab="guests"))


@app.route("/staff/guests/<int:guest_id>/contact", methods=["POST"])
def update_guest_contact(guest_id):
    def action():
        operations.update_guest_contact(guest_id, request.form)
        flash("The guest's phone and email were updated.", "success")
        return redirect(url_for("staff_guests", tab="guests", guest=guest_id))

    return attempt(action, url_for("staff_guests", tab="guests", guest=guest_id))


@app.route("/staff/reservations/assign", methods=["POST"])
def assign_reservation_room():
    reservation_id = request.form.get("reservation_id", "")

    def action():
        operations.assign_reservation_room(request.form)
        flash("The room assignment was saved.", "success")
        return redirect(
            url_for("staff_guests", tab="reservations", reservation=reservation_id)
        )

    return attempt(
        action,
        url_for("staff_guests", tab="reservations", reservation=reservation_id),
    )


@app.route("/staff/reservations/preference", methods=["POST"])
def update_sleeping_preference():
    reservation_id = request.form.get("reservation_id", "")

    def action():
        operations.update_sleeping_preference(request.form)
        flash("The sleeping preference was updated.", "success")
        return redirect(
            url_for("staff_guests", tab="reservations", reservation=reservation_id)
        )

    return attempt(
        action,
        url_for("staff_guests", tab="reservations", reservation=reservation_id),
    )


@app.route("/staff/reservations/meeting", methods=["POST"])
def update_meeting_preference():
    reservation_id = request.form.get("reservation_id", "")

    def action():
        operations.update_meeting_preference(request.form)
        flash("The meeting preference was updated.", "success")
        return redirect(
            url_for("staff_guests", tab="reservations", reservation=reservation_id)
        )

    return attempt(
        action,
        url_for("staff_guests", tab="reservations", reservation=reservation_id),
    )


@app.route("/staff/stays/privacy", methods=["POST"])
def update_stay_privacy():
    def action():
        operations.update_stay_privacy(request.form)
        flash("The stay privacy choice was saved.", "success")
        return redirect(url_for("staff_guests", tab="stays"))

    return attempt(action, url_for("staff_guests", tab="stays"))


@app.route("/staff/messages", methods=["POST"])
def create_guest_message():
    def action():
        message_id = operations.create_guest_message(request.form)
        flash("Message " + str(message_id) + " was recorded.", "success")
        return redirect(url_for("staff_guests", tab="messages"))

    return attempt(action, url_for("staff_guests", tab="messages"))


@app.route("/staff/messages/deliver", methods=["POST"])
def deliver_guest_message():
    def action():
        operations.deliver_guest_message(request.form)
        flash("The message was marked delivered.", "success")
        return redirect(url_for("staff_guests", tab="messages"))

    return attempt(action, url_for("staff_guests", tab="messages"))


@app.route("/staff/rooms/<int:room_id>/status", methods=["POST"])
def update_room_status(room_id):
    tab = request.form.get("tab", "rooms")
    if tab not in ("rooms", "facilities"):
        tab = "rooms"

    def action():
        operations.update_room_status(room_id, request.form)
        flash("The room status was updated.", "success")
        return redirect(url_for("staff_inventory", tab=tab))

    return attempt(action, url_for("staff_inventory"))


@app.route("/staff/events/create", methods=["POST"])
def create_event():
    def action():
        event_id = operations.create_event(request.form)
        flash("Event " + str(event_id) + " was created.", "success")
        return redirect(url_for("staff_events", tab="overview", event=event_id))

    return attempt(action, url_for("staff_events", tab="overview"))


@app.route("/staff/events/<int:event_id>/update", methods=["POST"])
def update_event(event_id):
    def action():
        operations.update_event(event_id, request.form)
        flash("The event was updated.", "success")
        return redirect(url_for("staff_events", tab="overview", event=event_id))

    return attempt(action, url_for("staff_events", tab="overview", event=event_id))


@app.route("/staff/events/book", methods=["POST"])
def book_facility():
    event_id = request.form.get("event_id", "")

    def action():
        operations.book_facility(request.form)
        flash("The facility booking was saved.", "success")
        return redirect(url_for("staff_events", tab="overview", event=event_id))

    return attempt(action, url_for("staff_events", tab="overview", event=event_id))


@app.route("/staff/bookings/<int:booking_id>/status", methods=["POST"])
def update_booking_status(booking_id):
    event_id = request.form.get("event_id", "")

    def action():
        operations.update_booking_status(booking_id, request.form)
        flash("The booking status was updated.", "success")
        return redirect(url_for("staff_events", tab="overview", event=event_id))

    return attempt(action, url_for("staff_events", tab="overview", event=event_id))


@app.route("/staff/events/attendance", methods=["POST"])
def add_attendee():
    event_id = request.form.get("event_id", "")

    def action():
        operations.add_attendee(request.form)
        flash("The guest was added to the attendance list.", "success")
        return redirect(url_for("staff_events", tab="attendance", event=event_id))

    return attempt(action, url_for("staff_events", tab="attendance", event=event_id))


@app.route("/staff/attendance/<int:attendance_id>", methods=["POST"])
def update_attendance(attendance_id):
    event_id = request.form.get("event_id", "")

    def action():
        operations.update_attendance(attendance_id, request.form)
        flash("The attendance record was updated.", "success")
        return redirect(url_for("staff_events", tab="attendance", event=event_id))

    return attempt(action, url_for("staff_events", tab="attendance", event=event_id))


@app.route("/staff/cards", methods=["POST"])
def issue_access_card():
    def action():
        card_id = operations.issue_access_card(request.form)
        flash(
            "Card "
            + str(card_id)
            + " was recorded. This page does not control a lock or a card reader.",
            "success",
        )
        return redirect(url_for("staff_events", tab="access", view="cards"))

    return attempt(action, url_for("staff_events", tab="access", view="cards"))


@app.route("/staff/cards/update", methods=["POST"])
def update_access_card():
    def action():
        operations.update_access_card(request.form)
        flash(
            "The card record was updated. This page does not control a lock.",
            "success",
        )
        return redirect(url_for("staff_events", tab="access", view="cards"))

    return attempt(action, url_for("staff_events", tab="access", view="cards"))


@app.route("/staff/access-log", methods=["POST"])
def record_access_attempt():
    def action():
        log_id = operations.record_access_attempt(request.form)
        flash(
            "Staff-entered access record "
            + str(log_id)
            + " was saved. It does not operate a lock or a card reader.",
            "success",
        )
        return redirect(url_for("staff_events", tab="access", view="logs"))

    return attempt(action, url_for("staff_events", tab="access", view="logs"))


@app.route("/staff/payments", methods=["POST"])
def record_payment():
    invoice_id = request.form.get("invoice_id", "")

    def action():
        result = operations.record_payment(request.form)
        flash(
            "Payment "
            + str(result["payment_id"])
            + " was recorded. Remaining balance: $"
            + f"{result['remaining']:,.2f}"
            + ". No card number was stored.",
            "success",
        )
        return redirect(url_for("staff_billing", tab="invoices", invoice=invoice_id))

    return attempt(
        action, url_for("staff_billing", tab="invoices", invoice=invoice_id)
    )


@app.route("/staff/charges", methods=["POST"])
def record_service_charge():
    def action():
        charge_id = operations.record_service_charge(request.form)
        flash(
            "Charge "
            + str(charge_id)
            + " was allocated to the selected invoice.",
            "success",
        )
        return redirect(url_for("staff_billing", tab="charges"))

    return attempt(action, url_for("staff_billing", tab="charges"))


if __name__ == "__main__":
    status = db.check_connection()
    key_state = "on" if status["foreign_keys"] else "off"
    print("Database connected:", status["path"])
    print("Tables:", status["tables"], "| Foreign keys:", key_state)
    print("Hotels:", ", ".join(status["hotels"]))
    if EPHEMERAL_SECRET or not auth.credentials_configured():
        print("Staff sign-in is not configured. See README.md for environment variables.")
    app.run(debug=True)
