"""Last Resort Hotels, Flask edition.

Operational pages read last_resort_v3.db. The connection is read-only.
data.py still supplies photographs and marketing copy.

Nothing here writes a reservation, payment, inquiry, or booking.
Pass filter values as bound parameters.
Do not build SQL by joining user input into the statement text.

Run from this folder:

    python app.py
"""

import csv
import datetime
import io

from flask import Flask, Response, redirect, render_template, request, url_for

import billing_data
import data
import db
import event_data
import guest_data
import overview_data
import report_data
import room_data

app = Flask(__name__)


@app.context_processor
def template_helpers():
    """Values available in every template."""

    def media(path):
        """Turn a data.py image path into a URL."""
        if str(path).startswith(("http://", "https://")):
            return path
        return url_for("static", filename=path)

    return {"media": media}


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
        # The inquiry is read only so the redirect can keep the search panel.
        # Names, email, phone, and requests are not stored or sent anywhere.
        # DATABASE: insert an inquiry here later, then show a real status.
        search = reserve_search(request.form)
        target = {"sent": "1"}
        if request.form.get("searched") == "1":
            target["searched"] = "1"
            target.update(search)
        return redirect(url_for("reserve", **target))

    search = reserve_search(request.args)
    searched = request.args.get("searched") == "1"
    rooms = []
    notice = ""
    if searched:
        rooms, notice = reservation_results(search)
    return render_template(
        "reserve.html",
        page="reserve",
        photos=data.PHOTOS,
        rooms=rooms,
        notice=notice,
        search=search,
        searched=searched,
        sent=request.args.get("sent") == "1",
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
        # The form is acknowledged only. Nothing is written to the database.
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
        # The form is acknowledged only. Nothing is written to the database.
        return redirect(url_for("contact", sent="1"))
    return render_template(
        "contact.html",
        page="contact",
        photos=data.PHOTOS,
        sent=request.args.get("sent") == "1",
    )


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


if __name__ == "__main__":
    # Confirm the read-only file opens before serving pages.
    status = db.check_connection()
    key_state = "on" if status["foreign_keys"] else "off"
    print("Database connected:", status["path"])
    print("Tables:", status["tables"], "| Foreign keys:", key_state)
    print("Hotels:", ", ".join(status["hotels"]))
    app.run(debug=True)
