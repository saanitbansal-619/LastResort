"""Invoice, payment, charge, and service reads.

Allocated invoice amounts follow the supplied outstanding-balance
calculation: quantity times unit price times split percent, with tax
when the service is taxable. Payments are totaled separately so a
charge is not added again as a payment.
"""

import db


def services():
    rows = _fetch(
        """
        SELECT serviceID, serviceName, category, unit, isTaxable, unitPrice
        FROM Service
        ORDER BY category, serviceName
        """
    )
    items = []
    for row in rows:
        items.append(
            {
                "id": row["serviceID"],
                "name": row["serviceName"],
                "category": row["category"],
                "unit": row["unit"],
                "taxable": "Taxable" if row["isTaxable"] else "Not taxable",
                "price": row["unitPrice"],
            }
        )
    return items


def service_categories():
    rows = _fetch(
        """
        SELECT DISTINCT category
        FROM Service
        ORDER BY category
        """
    )
    return [row["category"] for row in rows]


def invoices(query, status):
    sql = """
    SELECT
        i.invoiceID,
        i.accountID,
        i.issueDate,
        i.dueDate,
        i.periodStart,
        i.periodEnd,
        i.status,
        b.accountType,
        g.guestFirstName,
        g.guestLastName,
        o.organizationName,
        e.EventName
    FROM Invoice AS i
    JOIN BillingAccount AS b ON b.accountID = i.accountID
    JOIN guest AS g ON g.guestID = b.guestID
    LEFT JOIN organization AS o ON o.organizationID = b.orgID
    LEFT JOIN Event AS e ON e.EventID = b.eventID
    WHERE (? = 'All statuses' OR i.status = ?)
    """
    params = [status, status]
    if query:
        sql += """
          AND (
                CAST(i.invoiceID AS TEXT) = ?
                OR CAST(i.accountID AS TEXT) = ?
                OR g.guestFirstName LIKE ?
                OR g.guestLastName LIKE ?
                OR IFNULL(o.organizationName, '') LIKE ?
                OR IFNULL(e.EventName, '') LIKE ?
          )
        """
        pattern = _pattern(query)
        params.extend([query.strip(), query.strip(), pattern, pattern, pattern, pattern])
    sql += " ORDER BY i.issueDate DESC, i.invoiceID DESC"
    items = []
    for row in _fetch(sql, params):
        items.append(_invoice_row(row))
    return items


def invoice_detail(invoice_id):
    rows = _fetch(
        """
        SELECT
            i.invoiceID,
            i.accountID,
            i.issueDate,
            i.dueDate,
            i.periodStart,
            i.periodEnd,
            i.taxRate,
            i.status,
            b.accountType,
            g.guestFirstName,
            g.guestLastName,
            o.organizationName,
            e.EventName
        FROM Invoice AS i
        JOIN BillingAccount AS b ON b.accountID = i.accountID
        JOIN guest AS g ON g.guestID = b.guestID
        LEFT JOIN organization AS o ON o.organizationID = b.orgID
        LEFT JOIN Event AS e ON e.EventID = b.eventID
        WHERE i.invoiceID = ?
        """,
        (invoice_id,),
    )
    if not rows:
        return None
    detail = _invoice_row(rows[0])
    detail["period_start"] = rows[0]["periodStart"]
    detail["period_end"] = rows[0]["periodEnd"]
    detail["tax_rate"] = rows[0]["taxRate"]
    detail["contact"] = rows[0]["guestFirstName"] + " " + rows[0]["guestLastName"]
    detail["lines"] = _lines(invoice_id)
    billed = _sum_lines(detail["lines"], "with_tax")
    paid = _payment_total(invoice_id)
    detail["billed"] = _money(billed)
    detail["paid"] = _money(paid)
    detail["balance_amount"] = round(billed - paid, 2)
    detail["balance"] = _money(detail["balance_amount"])
    return detail


def issued_invoices():
    """Issued invoices and the remaining balance, for the payment form."""
    rows = _fetch(
        """
        SELECT
            i.invoiceID,
            i.accountID,
            ROUND(
                COALESCE(
                    SUM(
                        c.quantity * c.unitPrice * a.splitPercent / 100.0
                        * (1 + i.taxRate * s.isTaxable)
                    ),
                    0
                ),
                2
            ) AS billed,
            (
                SELECT ROUND(COALESCE(SUM(p.amount), 0), 2)
                FROM PaymentEntry AS p
                WHERE p.invoiceID = i.invoiceID
            ) AS paid
        FROM Invoice AS i
        LEFT JOIN AllocationEntry AS a ON a.invoiceID = i.invoiceID
        LEFT JOIN Charge AS c ON c.chargeID = a.chargeID
        LEFT JOIN Service AS s ON s.serviceID = c.serviceID
        WHERE i.status = 'Issued'
        GROUP BY i.invoiceID
        ORDER BY i.invoiceID
        """
    )
    invoices = []
    for row in rows:
        balance = round(float(row["billed"] or 0) - float(row["paid"] or 0), 2)
        invoices.append(
            {
                "id": row["invoiceID"],
                "account_id": row["accountID"],
                "balance": balance,
                "label": "Invoice "
                + str(row["invoiceID"])
                + " · account "
                + str(row["accountID"])
                + " · $"
                + f"{balance:,.2f}"
                + " remaining",
            }
        )
    return invoices


def payments(query):
    sql = """
    SELECT
        p.paymentID,
        p.paymentDate,
        p.amount,
        p.method,
        p.deposit,
        p.invoiceID,
        p.accountID,
        p.referenceNumber
    FROM Payment AS p
    """
    params = ()
    if query:
        sql += """
        WHERE CAST(p.paymentID AS TEXT) = ?
           OR CAST(IFNULL(p.invoiceID, '') AS TEXT) = ?
           OR CAST(p.accountID AS TEXT) = ?
           OR p.referenceNumber LIKE ?
           OR p.method LIKE ?
        """
        pattern = _pattern(query)
        exact = query.strip()
        params = (exact, exact, exact, pattern, pattern)
    sql += " ORDER BY p.paymentDate DESC, p.paymentID DESC"
    items = []
    for row in _fetch(sql, params):
        kind = "Deposit" if row["deposit"] else "Payment"
        items.append(
            {
                "payment_id": row["paymentID"],
                "payment_date": row["paymentDate"],
                "amount": _money(row["amount"]),
                "method": row["method"],
                "kind": kind,
                "invoice_id": row["invoiceID"] if row["invoiceID"] is not None else "—",
                "account": row["accountID"],
                "reference": row["referenceNumber"],
            }
        )
    return items


def charges(query, category):
    sql = """
    SELECT
        c.chargeID,
        c.quantity,
        c.unitPrice,
        c.chargeStatus,
        c.chargeDatetime,
        c.description,
        s.serviceName,
        s.category,
        g.guestFirstName,
        g.guestLastName
    FROM Charge AS c
    JOIN Service AS s ON s.serviceID = c.serviceID
    JOIN guest AS g ON g.guestID = c.guestID
    WHERE (? = 'All categories' OR s.category = ?)
    """
    params = [category, category]
    if query:
        sql += """
          AND (
                s.serviceName LIKE ?
                OR g.guestFirstName LIKE ?
                OR g.guestLastName LIKE ?
                OR CAST(c.chargeID AS TEXT) = ?
          )
        """
        pattern = _pattern(query)
        params.extend([pattern, pattern, pattern, query.strip()])
    sql += " ORDER BY c.chargeDatetime DESC, c.chargeID DESC"
    items = []
    for row in _fetch(sql, params):
        amount = float(row["quantity"]) * float(row["unitPrice"])
        items.append(
            {
                "charge_id": row["chargeID"],
                "service": row["serviceName"],
                "category": row["category"],
                "guest": row["guestFirstName"] + " " + row["guestLastName"],
                "quantity": _number(row["quantity"]),
                "unit_price": _money(row["unitPrice"]),
                "total": _money(amount),
                "status": row["chargeStatus"],
                "when": row["chargeDatetime"],
                "description": row["description"] or "—",
            }
        )
    return items


def _invoice_row(row):
    if row["accountType"] == "Organization" and row["organizationName"]:
        party = row["organizationName"]
    elif row["accountType"] == "Event" and row["EventName"]:
        party = row["EventName"]
    else:
        party = row["guestFirstName"] + " " + row["guestLastName"]
    return {
        "id": row["invoiceID"],
        "account": "Account " + str(row["accountID"]),
        "account_id": row["accountID"],
        "party": party,
        "account_type": row["accountType"],
        "issued": row["issueDate"],
        "due": row["dueDate"],
        "status": row["status"],
    }


def _lines(invoice_id):
    rows = _fetch(
        """
        SELECT
            s.serviceName,
            c.quantity,
            c.unitPrice,
            a.splitPercent,
            s.isTaxable,
            i.taxRate,
            ROUND(c.quantity * c.unitPrice * a.splitPercent / 100.0, 2) AS allocated,
            ROUND(
                c.quantity * c.unitPrice * a.splitPercent / 100.0
                * (1 + i.taxRate * s.isTaxable),
                2
            ) AS with_tax
        FROM Invoice AS i
        JOIN ChargeAllocation AS a ON a.invoiceID = i.invoiceID
        JOIN Charge AS c ON c.chargeID = a.chargeID
        JOIN Service AS s ON s.serviceID = c.serviceID
        WHERE i.invoiceID = ?
        ORDER BY s.serviceName, c.chargeID
        """,
        (invoice_id,),
    )
    lines = []
    for row in rows:
        lines.append(
            {
                "service": row["serviceName"],
                "quantity": _number(row["quantity"]),
                "split": _number(row["splitPercent"]) + "%",
                "allocated": row["allocated"] or 0,
                "with_tax": row["with_tax"] or 0,
                "allocated_label": _money(row["allocated"] or 0),
                "with_tax_label": _money(row["with_tax"] or 0),
            }
        )
    return lines


def _sum_lines(lines, key):
    total = 0
    for line in lines:
        total += float(line[key] or 0)
    return total


def _payment_total(invoice_id):
    rows = _fetch(
        """
        SELECT COALESCE(SUM(amount), 0) AS paid
        FROM Payment
        WHERE invoiceID = ?
        """,
        (invoice_id,),
    )
    return float(rows[0]["paid"])


def _money(value):
    return f"${float(value):,.2f}"


def _number(value):
    number = float(value)
    if number == int(number):
        return str(int(number))
    return f"{number:.2f}"


def _pattern(query):
    cleaned = query.strip().replace("\\", "").replace("%", "").replace("_", "")
    return "%" + cleaned + "%"


def _fetch(sql, params=()):
    connection = db.get_connection()
    try:
        return connection.execute(sql, params).fetchall()
    finally:
        connection.close()
