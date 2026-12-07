# Last Resort Hotels

A read-only Flask site for the Last Resort Hotels database project. The public website and staff portal follow the approved Figma design. Operational numbers, rooms, guests, reservations, stays, events, billing, access records, and reports come from `last_resort_v3.db`.

The database file, `last_resort_v3.sql`, and `queries_v3.sql` were finalized by the group. The application opens the database in read-only mode and does not change the schema or any stored row.

## Technologies

- Python 3
- Flask
- SQLite through Python's built-in `sqlite3` module
- HTML, CSS, and Jinja2
- A small amount of JavaScript for menus, filters, and row clicks

No React, Node, Tailwind, Bootstrap, or SQLAlchemy.

## Folder structure

```
LastResort/
  app.py                 routes
  db.py                  read-only SQLite connection
  room_data.py           rooms, facilities, and date search
  guest_data.py          guests, reservations, stays, directory, messages
  event_data.py          events, bookings, attendance, access
  billing_data.py        invoices, payments, charges, services
  overview_data.py       staff dashboard counts
  report_data.py         the 15 supplied queries
  data.py                photograph names only
  last_resort_v3.db      supplied database (do not edit)
  last_resort_v3.sql     supplied schema and load script (do not edit)
  queries_v3.sql         supplied report statements (do not edit)
  requirements.txt
  templates/             Jinja2 pages
  static/                CSS, JavaScript, and images
```

## Install and run

From this folder:

```bash
pip install -r requirements.txt
python app.py
```

Open `http://127.0.0.1:5000`. The staff portal is linked from the public header and is not password-protected. It cannot insert, update, or delete database rows.

Flask 2.2 or newer is enough. The project was checked with Flask 2.2.

## Database connection

`db.py` opens `last_resort_v3.db` beside `app.py` with a read-only SQLite URI (`mode=ro`) and turns on foreign key checks for that connection. Paths are based on the application folder, not a fixed Windows path.

## What the site shows

Public pages:

- Home, with three Lake Tahoe room cards from the database
- Destinations, with the approved property descriptions
- Rooms & Suites, filtered by property, type, guests, bed, and maximum rate
- Room details addressed by `roomID`
- Reserve, a read-only date search. Submitting the form does not save a reservation
- Experiences, with recorded service prices where a card names a real service
- Weddings & Events, listing the six event spaces and an inquiry form that is not stored
- Contact, with a form that is not stored

Staff pages:

- Overview counts and a clearly labeled historical event when nothing is upcoming
- Rooms & Facilities for all 51 rooms and event spaces
- Guests, reservations, stays, the privacy directory, and pending messages
- Events, facility schedule, attendance, access cards, and the access log
- Billing for invoices, payments, charges, services, and outstanding balances
- Reports for all 15 supplied queries, with CSV export

## The 15 supplied queries

`report_data.py` reads `queries_v3.sql` and runs each statement unchanged. Fixed dates inside a query are kept and shown on the report.

| # | Report | Where it appears |
| --- | --- | --- |
| 1 | Advance booking by customer type | Reports |
| 2 | Pool and garage preference match | Reports |
| 3 | Repeat guests | Reports |
| 4 | Occupancy by building, 14 Sep–11 Oct 2026 | Reports |
| 5 | Two-queen sample stay, 11–15 Nov 2026 | Reports. The public Reserve page uses the same overlap rules with the dates the visitor enters. |
| 6 | Confirmed seats below estimated attendance | Reports |
| 7 | Checkouts by property, 14 Sep–12 Oct 2026 | Reports |
| 8 | Service category revenue | Reports |
| 9 | Outstanding invoice balances | Reports and Billing |
| 10 | Allocated charges by account type | Reports |
| 11 | Event attendance, 14 Sep–12 Oct 2026 | Reports. The Events attendance tab lists every event, not only this window. |
| 12 | Confirmed bookings by time slot, same window | Reports. The facility schedule shows every recorded booking. |
| 13 | Estimated hotel guests by event type, same window | Reports |
| 14 | Pending guest messages | Reports and Guests → Messages |
| 15 | Privacy directory as of 3 Oct 2026, 17:00 | Reports and Guests → Directory |

CSV downloads use the Export view and Export summary links.

## Known limitations

- The portal does not authenticate staff and does not provide production security.
- Forms do not save inquiries, reservations, messages, payments, privacy choices, or access changes.
- `Available` is a room-status value. A room is included in a date search only when that status is Available and no assignment, stay, or confirmed event booking overlaps the dates. Reservations that were never assigned to a room are not treated as holding a particular room.
- The public room list shows in-service sleeping rooms and suites. It does not check dates.
- Photographs are reused by room label. The database does not store images.
- Destination and experience paragraphs are marketing copy. Prices are shown only when they match a `Service` row.
- Report 5, and reports 4, 7, and 11–15, use the dates written in `queries_v3.sql`. The site does not replace those dates with today.
- The privacy directory is the supplied opt-in query. Guests with no privacy row, or with whereabouts marked private, are left out. Stay room numbers are shown only on the staff stay register.
- Guest messages are not created or marked delivered.
- Some staff tables are long because they list the recorded rows. Search boxes narrow them.
- The original Figma sample used six rooms, seven guests, and placeholder invoice totals. Those samples are no longer the source of operational numbers.

## Sharing the project

Keep `last_resort_v3.db`, `last_resort_v3.sql`, and `queries_v3.sql` in this folder and do not edit them. `__pycache__` does not need to be committed. From `LastResort`, run `python app.py`.
