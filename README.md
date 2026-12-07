# Last Resort Hotels

Last Resort Hotels is a hotel management and reservation system developed for the Database Design and Implementation course. It uses Flask and SQLite for customer reservations, hotel operations, event management, billing, and reporting.

## Technologies

- Python
- Flask
- SQLite
- HTML
- CSS
- Jinja2
- JavaScript

## Features

- Search room availability and save a reservation.
- Register guests, update contact details, and assign rooms.
- Create events, book facilities, and record attendance.
- Record invoice payments and service charges.
- Update stay privacy settings and front-desk messages.
- Staff sign-in for the operations portal.
- Fifteen SQL reports, with CSV export.

## Project Structure

`app.py` defines the pages. `db.py` opens SQLite. `operations.py` saves changes in a transaction. The other Python modules load rooms, guests, events, billing, the dashboard, and the reports. `templates/` holds the public site and staff portal. `static/` holds the stylesheet, script, and photographs.

`last_resort_v3.db` is the working database. `last_resort_v3.sql` is the supplied database definition. `queries_v3.sql` contains the 15 reports. `test_writes.py` checks the write workflows.

## Installation and Setup

From this folder in Command Prompt:

```cmd
pip install -r requirements.txt
copy .env.example .env
```

Skip the copy when `.env` already exists. Replacing it would discard the current staff login and secret key.

Generate a Flask secret key:

```cmd
python -c "import secrets; print(secrets.token_hex(32))"
```

Put that value, along with a staff username and password, in `.env`:

```ini
FLASK_SECRET_KEY=your_secret_key
STAFF_USERNAME=your_username
STAFF_PASSWORD=your_password
```

`.env` stays on this computer. `.env.example` contains placeholders only.

## Running the Application

```cmd
python app.py
```

Public website: http://127.0.0.1:5000

Staff portal: http://127.0.0.1:5000/staff

The staff portal asks for the username and password from `.env`. The public pages, including reservation, do not.

## Database

`last_resort_v3.db` is the SQLite database the website opens. Reservations, guest changes, events, payments, messages, and the other staff actions are saved there and remain after a refresh or restart.

`last_resort_v3.sql` contains the supplied table definitions and setup. `queries_v3.sql` contains the 15 project reports. The application does not change those files or the table design. Report pages keep the date ranges written in the query file. The dashboard counts are current totals.

If the SQLite command-line program is installed, the database can be inspected with:

```cmd
sqlite3 last_resort_v3.db
```

## Testing

```cmd
python test_writes.py
```

The test copies the database to a temporary file and writes only to that copy. The working database is left as it was.

## Limitations

A reservation cannot be cancelled, because the reservation table has no status for that and existing rows are kept. The public contact form and the public event inquiry are not stored. A payment is a ledger entry for the demonstration. The site does not collect or charge a card.
