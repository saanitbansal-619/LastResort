# Last Resort Hotels

A Flask site for the Last Resort Hotels database project. The public website and staff portal follow the approved Figma design. Rooms, guests, reservations, stays, events, billing, access records, and reports come from `last_resort_v3.db`.

The schema in `last_resort_v3.sql` and the 15 statements in `queries_v3.sql` are unchanged. The application does not add, remove, or rename tables or columns. Legitimate hotel operations may insert or update rows. Historical rows are not deleted.

An original copy of the database, taken before write support was added, is kept outside this folder at `../LastResort-original-backup/last_resort_v3.db`. That folder also holds `original_schema.sql`.

Protected file hashes at the time of that backup:

| File | SHA-256 |
| --- | --- |
| `last_resort_v3.db` | `849e122d19805a4681060797e00a3bf843488b516faa78b70369565690ffbca6` |
| `last_resort_v3.sql` | `2dafd53e0fd79242f425987421bba38475ee2d6b22d8231a3ec8c0b327c21f90` |
| `queries_v3.sql` | `8125785741b6529576b7fbfdcfe015327b67e18c5cec7659f961fcbd0d0ec246` |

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
  db.py                  read-only connections and writable transactions
  auth.py                staff session and form tokens
  operations.py          inserts and updates
  room_data.py           rooms, facilities, and date search
  guest_data.py          guests, reservations, stays, directory, messages
  event_data.py          events, bookings, attendance, access
  billing_data.py        invoices, payments, charges, services
  overview_data.py       staff dashboard counts
  report_data.py         the 15 supplied queries
  data.py                photograph names only
  test_writes.py         automated checks against a temporary database copy
  last_resort_v3.db      working database
  last_resort_v3.sql     supplied schema and load script (do not edit)
  queries_v3.sql         supplied report statements (do not edit)
  requirements.txt
  .env.example           placeholder staff settings
  templates/             Jinja2 pages
  static/                CSS, JavaScript, and images
```

## Install and run

From this folder:

```bash
pip install -r requirements.txt
```

Create a local `.env` file from `.env.example`, or set the variables in the shell. On PowerShell:

```powershell
$env:FLASK_SECRET_KEY = "replace-with-a-long-random-string"
$env:STAFF_USERNAME = "staff"
$env:STAFF_PASSWORD = "replace-with-a-local-password"
python app.py
```

Open `http://127.0.0.1:5000`. Public pages do not require a sign-in. The staff portal asks for the username and password from the environment. Those values are not stored in the database and are not written in the source code.

Flask 2.2 or newer is enough. The project was checked with Flask 2.2.

If `FLASK_SECRET_KEY` is missing, the process uses a temporary key and the sign-in ends when the process stops. If the staff username or password is missing, the sign-in page explains that and does not accept a login.

## Database connection

`db.py` opens `last_resort_v3.db` beside `app.py`. Paths are based on the application folder, not a fixed Windows path.

Searches, lists, and reports use a read-only SQLite URI (`mode=ro`) with `PRAGMA query_only = ON` and `PRAGMA foreign_keys = ON`.

A route that creates or updates a record opens a separate writable connection, turns foreign keys on, and starts `BEGIN IMMEDIATE`. The work uses parameter placeholders. The connection commits only after every statement in that operation succeeds. Any failure rolls the transaction back and closes the connection. A refresh uses the POST-Redirect-GET pattern, so it does not submit the form again.

`LAST_RESORT_DB` can point at another SQLite file. Leave it unset for normal use. `python test_writes.py` sets it to a temporary copy.

## What changes the database

Public:

- Reserve saves a sleeping reservation after a date search and a room choice. It creates a `customer` and `guest` when the email is new. It reuses a guest only when that email matches one guest and the first and last name match. It does not show the stored guest's other records, and it does not change a stored phone number. It writes `Reservation`, `ReservationPreference`, `ReservationPreferenceSleeping`, and `RoomAssignment`. The billing party is that guest's customer id. It does not create a `Stay`, an account, or a payment.

Staff, after sign-in:

- Register a guest, or update a guest's phone and email.
- Assign a free room to a sleeping preference, or move an assignment that is not linked to a stay.
- Update sleeping and meeting preferences. Dates and bed choices stay put when a stay already uses the assignment.
- Change a room or facility status to Available, Under Repair, or Renovation. A room with a current or future assignment, stay, or confirmed booking is not taken out of service.
- Create an event, update its details, book a facility and time slot, register an attendee, and update attendance. Checked-in rows store a check-in time.
- Record a payment on an issued invoice, or allocate a service charge to an issued invoice. The service price comes from `Service`. No card number is collected.
- Update a stay's whereabouts choice, record a front-desk guest message, and mark that message delivered when it is matched to a stay.
- Issue an access card, update its recorded status and expiration, and record an access attempt. Those rows do not operate a lock.

## What stays read-only

- The public contact form. There is no contact table.
- The public event inquiry form. There is no table for an unconfirmed inquiry, and the form does not create an `Event` or a booking.
- Free-text special requests on the reservation form. `ReservationPreferenceSleeping` has location and proximity columns, not a note column.
- Reservation cancellation. `Reservation` has no status column, and rows are not deleted to imitate a cancellation.
- Report dates. The 15 statements still use the dates written in `queries_v3.sql`.
- Photographs, destination copy, and experience descriptions. Prices are shown only when they match a `Service` row.

## Transactions and validation

Each write checks required fields, dates, numbers, and foreign keys on the server before it commits. Staff and public POST forms include a session token so another site cannot submit them. SQLite integrity errors are shown as a short message. The raw SQL error is not shown. Submitted values are kept on the form when validation fails. A success message is shown only after the commit.

Availability is checked again inside the write transaction, immediately before the room assignment is saved. Overlapping assignments, stays, and confirmed event bookings block the room. Checkout day is free. A reservation with no room assignment does not block a specific room.

## Restore the original database

Stop `python app.py`, then copy the backup over the working file.

PowerShell, from this folder:

```powershell
Copy-Item ..\LastResort-original-backup\last_resort_v3.db .\last_resort_v3.db -Force
```

That backup was made before application writes. It does not contain reservations saved after that point. Restoring it discards later operational rows as well as any mistakes.

## The 15 supplied queries

The statements are read from `queries_v3.sql` and executed unchanged. Dashboard cards are current counts. Report pages keep the historical periods below. A new row outside a report's dates does not have to appear in that report.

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

CSV downloads use the Export view and Export summary links. They require a staff sign-in.

## Safe testing

`python test_writes.py` copies the working database to a temporary file, points `LAST_RESORT_DB` at that copy, and deletes the copy when it finishes. It checks reservations, room status, events, payments, privacy, messages, staff sign-in, the main routes, all 15 queries, `PRAGMA integrity_check`, and `PRAGMA foreign_key_check`. It also checks that the working database hash, both SQL file hashes, the schema, and the working table counts did not change.

Do not point a manual test at the working database if you need to throw the rows away. Copy `last_resort_v3.db` yourself and set `LAST_RESORT_DB` to that copy.

## Known limitations

- Staff sign-in is one shared password in the environment. It is not production authentication: there are no accounts, lockouts, or password resets, and no password is stored in SQLite.
- Reservations cannot be cancelled without a status column or a delete. Deletes are not used.
- A future reservation does not create a `Stay`.
- Public reservation text notes are not stored.
- Contact messages and public event inquiries are not stored.
- The supplied access-card rows use only the status `Expired`, so new cards use that recorded status. Issue and expiration dates are still saved. The access log has no column for who entered a row. The form and the confirmation say that a row saved there is a staff-entered record and does not operate a lock.
- Payments are ledger rows. Choosing Credit Card records that method name. The site does not collect a card number or charge a card.
- A payment with the same invoice, amount, and method on the same calendar day is rejected, as is a repeated reference number. An amount above the remaining balance is rejected. The invoice becomes Paid only when an issued invoice's remaining balance reaches zero.
- Confirmed facility bookings conflict when the time slots overlap. Rooms joined by a movable wall also conflict. Ordinary adjacency does not.
- `Available` is a room-status value. A date search also requires no overlapping assignment, stay, or confirmed event booking.
- The public room list shows in-service sleeping rooms and suites. It does not check dates.
- Photographs are reused by room label. The database does not store images.
- Reports 4, 5, 7, and 11–15 use the dates written in `queries_v3.sql`.
- The privacy directory is the supplied opt-in query. Guests with no privacy row, or with whereabouts marked private, are left out.
- A guest message can be marked delivered only after it is matched to a stay, because that is what the table requires.
