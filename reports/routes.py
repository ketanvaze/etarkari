from sqlite3.dbapi2 import paramstyle

from flask import render_template, request, session, redirect, url_for
from datetime import datetime, timedelta
from reports import reports_bp
from db import get_connection

@reports_bp.route("/")
def reports_home():
    return render_template("reports/reports_home.html")

@reports_bp.route("/pending-amount")
def pending_amount_report():
    db = get_connection()
    sort = request.args.get("sort", "id")

    user_id = session.get("user_id")
    if "user_id" not in session:
        return redirect(url_for("login"))

    if sort == "amount":
        order_clause = "pending_amount DESC"
    else:
        order_clause = "vendor_id ASC"

    query = f"""
        SELECT 
            vendor_id,
            vendor_name,
            pending_amount
        FROM vendor_master
        WHERE user_id = ?
        ORDER BY {order_clause}
    """

    data = db.execute(query, (user_id,)).fetchall()

    total_pending = sum(row["pending_amount"] for row in data)

    return render_template(
        "reports/pending_amount_report.html",
        data=data,
        sort=sort,
        total_pending=total_pending,
        today=datetime.now().strftime("%d/%m/%Y")
    )

@reports_bp.route("/pending-amount/print")
def pending_amount_print():
    db = get_connection()
    sort = request.args.get("sort", "id")

    user_id = session.get("user_id")
    if "user_id" not in session:
        return redirect(url_for("login"))

    if sort == "amount":
        order_clause = "pending_amount DESC"
    else:
        order_clause = "vendor_id ASC"

    query = f"""
        SELECT vendor_name, pending_amount
        FROM vendor_master
        WHERE user_id = ?
        ORDER BY {order_clause}
    """

    data = db.execute(query, (user_id,)).fetchall()
    total_pending = sum(row["pending_amount"] for row in data)

    from datetime import datetime

    return render_template(
        "reports/pending_amount_print.html",
        data=data,
        total_pending=total_pending,
        today=datetime.now().strftime("%d-%m-%Y %H:%M")
    )

@reports_bp.route("/vendor-wise", methods=["GET", "POST"])
def vendor_wise_report():
    db = get_connection()
    user_id = session.get("user_id")
    if "user_id" not in session:
        return redirect(url_for("login"))

    vendors = db.execute(
        "SELECT vendor_id, vendor_name FROM vendor_master WHERE user_id = ? ORDER BY vendor_name",
        (user_id,)).fetchall()

    today = datetime.today()
    one_month_ago = today - timedelta(days=30)

    # Default values
    from_date = one_month_ago.strftime("%Y-%m-%d")
    to_date = today.strftime("%Y-%m-%d")
    selected_vendor = None

    data = []
    total_amount = total_paid = total_pending = 0

    if request.method == "POST":
        selected_vendor = request.form.get("vendor_id", "").strip()
        from_date = request.form.get("from_date") or from_date
        to_date = request.form.get("to_date") or to_date

        # Normalize empty selection
        if selected_vendor == "":
            selected_vendor = None

        query = """
            SELECT
                v.vendor_name,
                b.bill_no,
                b.bill_date,
                b.net_amount,
                b.paid_amount,
                b.pending_amount
            FROM bill_details_vendor b
            INNER JOIN vendor_master v ON b.vendor_id = v.vendor_id
            WHERE v.user_id = ?
            AND b.bill_date BETWEEN ? AND ?
        """

        params = [user_id, from_date, to_date]

        # If vendor selected → filter
        if selected_vendor is not None:
            query += " AND b.vendor_id = ?"
            params.append(selected_vendor)

        query += " ORDER BY b.bill_date DESC"

        data = db.execute(query, tuple(params)).fetchall()

    return render_template(
        "reports/vendor_bill_details_report.html",
        vendors=vendors,
        data=data,
        from_date=from_date,
        to_date=to_date,
        selected_vendor=selected_vendor,
        total_amount=total_amount,
        total_paid=total_paid,
        total_pending=total_pending
    )