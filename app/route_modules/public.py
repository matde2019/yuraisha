from calendar import month_abbr, month_name, monthrange
from datetime import date, datetime, timedelta
from flask import flash, jsonify, redirect, render_template, request, session, url_for
from mysql.connector import Error

from app.route_support import *


def _build_cashflow_datasets(cursor, today):
    """Build Money In (sales) vs Money Out (purchases) series for week, month, and year."""
    # Overall completed Net Balance
    cursor.execute(
        """
        SELECT
            COALESCE(SUM(CASE WHEN COALESCE(transaction_type, 'sale') = 'sale' AND transaction_status = 'completed' THEN transaction_amount ELSE 0 END), 0) AS total_in,
            COALESCE(SUM(CASE WHEN transaction_type = 'purchase' AND transaction_status = 'completed' THEN transaction_amount ELSE 0 END), 0) AS total_out
        FROM tbl_client_transaction
        """
    )
    bal_row = cursor.fetchone() or {}
    total_in = float(bal_row.get("total_in") or 0)
    total_out = float(bal_row.get("total_out") or 0)
    net_balance = total_in - total_out

    # 1. This Week (Mon - Sun)
    week_start = today - timedelta(days=today.weekday())
    week_end = week_start + timedelta(days=6)
    cursor.execute(
        """
        SELECT DATE(transaction_date) AS tx_day,
               COALESCE(SUM(CASE WHEN COALESCE(transaction_type, 'sale') = 'sale' THEN transaction_amount ELSE 0 END), 0) AS money_in,
               COALESCE(SUM(CASE WHEN transaction_type = 'purchase' THEN transaction_amount ELSE 0 END), 0) AS money_out
        FROM tbl_client_transaction
        WHERE transaction_status = 'completed'
          AND DATE(transaction_date) BETWEEN %s AND %s
        GROUP BY DATE(transaction_date)
        """,
        (week_start, week_end),
    )
    week_map = {
        row["tx_day"]: (float(row["money_in"] or 0), float(row["money_out"] or 0))
        for row in cursor.fetchall()
    }
    day_names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    week_labels, week_in, week_out = [], [], []
    for i in range(7):
        d = week_start + timedelta(days=i)
        mi, mo = week_map.get(d, (0.0, 0.0))
        week_labels.append(day_names[i])
        week_in.append(round(mi, 2))
        week_out.append(round(mo, 2))

    # 2. This Month (Day 1 to last day of current month)
    days_in_month = monthrange(today.year, today.month)[1]
    cursor.execute(
        """
        SELECT DAY(transaction_date) AS tx_dom,
               COALESCE(SUM(CASE WHEN COALESCE(transaction_type, 'sale') = 'sale' THEN transaction_amount ELSE 0 END), 0) AS money_in,
               COALESCE(SUM(CASE WHEN transaction_type = 'purchase' THEN transaction_amount ELSE 0 END), 0) AS money_out
        FROM tbl_client_transaction
        WHERE transaction_status = 'completed'
          AND YEAR(transaction_date) = %s
          AND MONTH(transaction_date) = %s
        GROUP BY DAY(transaction_date)
        """,
        (today.year, today.month),
    )
    month_map = {
        int(row["tx_dom"]): (float(row["money_in"] or 0), float(row["money_out"] or 0))
        for row in cursor.fetchall()
    }
    month_labels, month_in, month_out = [], [], []
    for dom in range(1, days_in_month + 1):
        mi, mo = month_map.get(dom, (0.0, 0.0))
        month_labels.append(f"{dom} {month_abbr[today.month]}")
        month_in.append(round(mi, 2))
        month_out.append(round(mo, 2))

    # 3. This Year (Jan - Dec)
    cursor.execute(
        """
        SELECT MONTH(transaction_date) AS tx_m,
               COALESCE(SUM(CASE WHEN COALESCE(transaction_type, 'sale') = 'sale' THEN transaction_amount ELSE 0 END), 0) AS money_in,
               COALESCE(SUM(CASE WHEN transaction_type = 'purchase' THEN transaction_amount ELSE 0 END), 0) AS money_out
        FROM tbl_client_transaction
        WHERE transaction_status = 'completed'
          AND YEAR(transaction_date) = %s
        GROUP BY MONTH(transaction_date)
        """,
        (today.year,),
    )
    year_map = {
        int(row["tx_m"]): (float(row["money_in"] or 0), float(row["money_out"] or 0))
        for row in cursor.fetchall()
    }
    year_labels, year_in, year_out = [], [], []
    for m in range(1, 13):
        mi, mo = year_map.get(m, (0.0, 0.0))
        year_labels.append(month_abbr[m])
        year_in.append(round(mi, 2))
        year_out.append(round(mo, 2))

    return {
        "net_balance_formatted": f"{'-' if net_balance < 0 else ''}RM {abs(net_balance):,.2f}",
        "total_in_formatted": f"RM {total_in:,.2f}",
        "total_out_formatted": f"RM {total_out:,.2f}",
        "week": {
            "labels": week_labels,
            "money_in": week_in,
            "money_out": week_out,
            "total_in": f"RM {sum(week_in):,.2f}",
            "total_out": f"RM {sum(week_out):,.2f}",
            "net": f"{'-' if (sum(week_in) - sum(week_out)) < 0 else ''}RM {abs(sum(week_in) - sum(week_out)):,.2f}",
        },
        "month": {
            "labels": month_labels,
            "money_in": month_in,
            "money_out": month_out,
            "total_in": f"RM {sum(month_in):,.2f}",
            "total_out": f"RM {sum(month_out):,.2f}",
            "net": f"{'-' if (sum(month_in) - sum(month_out)) < 0 else ''}RM {abs(sum(month_in) - sum(month_out)):,.2f}",
        },
        "year": {
            "labels": year_labels,
            "money_in": year_in,
            "money_out": year_out,
            "total_in": f"RM {sum(year_in):,.2f}",
            "total_out": f"RM {sum(year_out):,.2f}",
            "net": f"{'-' if (sum(year_in) - sum(year_out)) < 0 else ''}RM {abs(sum(year_in) - sum(year_out)):,.2f}",
        },
    }


def register_routes(main):
    @main.route("/")
    def index():
        if session.get("user_id"):
            return redirect(url_for("main.dashboard"))
        return render_template("index.html")
    
    @main.route("/dashboard")
    @login_required
    def dashboard():
        today = date.today()
        try:
            subsidy_year = int(request.args.get("year", today.year))
            if subsidy_year < 2000 or subsidy_year > 2100:
                subsidy_year = today.year
        except (TypeError, ValueError):
            subsidy_year = today.year

        totals = {
            "total_items": 0,
            "low_stock_count": 0,
            "deliveries_mtd": 0,
            "transactions_count": 0,
            "inventory_value": 0,
        }
        alerts_data = []
        recent_txs = []
        chart_rows = []
        overdue_sales_count = 0
        overdue_sales_total = 0.0
        cashflow_data = {
            "net_balance_formatted": "RM 0.00",
            "total_in_formatted": "RM 0.00",
            "total_out_formatted": "RM 0.00",
            "week": {"labels": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"], "money_in": [0]*7, "money_out": [0]*7, "total_in": "RM 0.00", "total_out": "RM 0.00", "net": "RM 0.00"},
            "month": {"labels": [], "money_in": [], "money_out": [], "total_in": "RM 0.00", "total_out": "RM 0.00", "net": "RM 0.00"},
            "year": {"labels": [month_abbr[m] for m in range(1, 13)], "money_in": [0]*12, "money_out": [0]*12, "total_in": "RM 0.00", "total_out": "RM 0.00", "net": "RM 0.00"},
        }
        subsidy_months = [
            {
                "month": m,
                "short_name": month_abbr[m],
                "full_name": month_name[m],
                "status": "unpaid",
                "delay_months": 0,
                "delay_message": "",
            }
            for m in range(1, 13)
        ]
        subsidy_paid_count = 0
        subsidy_overdue_months = []
    
        try:
            with db_cursor() as (connection, cursor):
                ensure_transaction_columns(cursor, connection)
                cursor.execute("SELECT COALESCE(SUM(current_quantity), 0) AS total FROM tbl_material")
                totals["total_items"] = float(cursor.fetchone()["total"])
                
                cursor.execute("SELECT COUNT(*) AS count FROM tbl_material WHERE current_quantity <= low_stock_threshold")
                totals["low_stock_count"] = cursor.fetchone()["count"]
                
                cursor.execute(
                    """
                    SELECT COUNT(*) AS count
                    FROM tbl_delivery_log
                    WHERE MONTH(COALESCE(expected_arrival, actual_arrival)) = MONTH(CURRENT_DATE)
                      AND YEAR(COALESCE(expected_arrival, actual_arrival)) = YEAR(CURRENT_DATE)
                    """
                )
                manual_deliveries_mtd = int((cursor.fetchone() or {}).get("count") or 0)

                cursor.execute(
                    """
                    SELECT COUNT(*) AS count
                    FROM tbl_client_transaction t
                    WHERE COALESCE(t.hide_from_tracking, 0) = 0
                      AND MONTH(COALESCE(t.delivery_expected_at, t.transaction_date)) = MONTH(CURRENT_DATE)
                      AND YEAR(COALESCE(t.delivery_expected_at, t.transaction_date)) = YEAR(CURRENT_DATE)
                      AND (
                          t.tracking_number IS NULL
                          OR t.tracking_number = ''
                          OR NOT EXISTS (
                              SELECT 1 FROM tbl_delivery_log d
                              WHERE d.tracking_number = t.tracking_number
                          )
                      )
                    """
                )
                synced_deliveries_mtd = int((cursor.fetchone() or {}).get("count") or 0)
                totals["deliveries_mtd"] = manual_deliveries_mtd + synced_deliveries_mtd

                cursor.execute(
                    """
                    SELECT COUNT(*) AS count
                    FROM tbl_client_transaction
                    WHERE MONTH(transaction_date) = MONTH(CURRENT_DATE)
                      AND YEAR(transaction_date) = YEAR(CURRENT_DATE)
                    """
                )
                totals["transactions_count"] = int((cursor.fetchone() or {}).get("count") or 0)

                # Calculate overdue pending client sales for the dashboard banner
                cursor.execute(
                    """
                    SELECT * FROM tbl_client_transaction
                    WHERE COALESCE(transaction_type, 'sale') = 'sale'
                    AND transaction_status = 'pending'
                    """
                )
                for tx in cursor.fetchall():
                    is_overdue, _ = compute_sale_overdue_info(tx)
                    if is_overdue:
                        overdue_sales_count += 1
                        overdue_sales_total += float(tx.get("transaction_amount") or 0)
                
                all_alerts = get_dynamic_alerts(cursor, connection)
                alerts_data = [a for a in all_alerts if not a.get("is_read")][:3]
                
                cursor.execute(
                    "SELECT * FROM tbl_client_transaction ORDER BY transaction_date DESC, transaction_id DESC LIMIT 5"
                )
                recent_txs = cursor.fetchall()
                
                cursor.execute(
                    """
                    SELECT material_name AS category, current_quantity AS total
                    FROM tbl_material
                    ORDER BY material_name
                    """
                )
                chart_rows = cursor.fetchall()

                cashflow_data = _build_cashflow_datasets(cursor, today)

                subsidy_months, subsidy_paid_count, subsidy_overdue_months = build_subsidy_tracker(
                    cursor, connection, subsidy_year, today=today
                )
        except Error:
            flash("Dashboard data could not be loaded. Please check the database connection.", "danger")
    
        return render_template(
            "dashboard.html",
            current_month_name=date.today().strftime("%B"),
            total_items=f"{totals['total_items']:,.0f}",
            low_stock_count=totals["low_stock_count"],
            deliveries_mtd=totals["deliveries_mtd"],
            transactions_count=f"{totals['transactions_count']:,}",
            alerts=alerts_data,
            transactions=recent_txs,
            chart_rows=chart_rows,
            cashflow_data=cashflow_data,
            overdue_sales_count=overdue_sales_count,
            overdue_sales_total=f"{overdue_sales_total:,.2f}",
            subsidy_year=subsidy_year,
            subsidy_years=[today.year - 1, today.year, today.year + 1],
            subsidy_months=subsidy_months,
            subsidy_paid_count=subsidy_paid_count,
            subsidy_overdue_months=subsidy_overdue_months,
        )

    @main.route("/dashboard/subsidy", methods=["POST"])
    @login_required
    def subsidy_update():
        today = date.today()
        try:
            year = int(request.form.get("year", today.year))
            month = int(request.form.get("month", 0))
            status = request.form.get("status", "").strip().lower()
            if year < 2000 or year > 2100 or month < 1 or month > 12 or status not in SUBSIDY_STATUSES:
                raise ValueError("Invalid subsidy month or status.")
            with db_cursor() as (connection, cursor):
                ensure_subsidy_table(cursor, connection)
                cursor.execute(
                    """
                    INSERT INTO tbl_subsidy_tracker (subsidy_year, subsidy_month, status, updated_by)
                    VALUES (%s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        status = VALUES(status),
                        updated_by = VALUES(updated_by)
                    """,
                    (year, month, status, current_user_id()),
                )
                connection.commit()
            log_audit("update", "subsidy_tracker", f"{year}-{month:02d}", f"Marked {month_abbr[month]} {year} as {status}.")
            flash(f"Government subsidy for {month_name[month]} {year} marked as {status.title()}.", "success")
            return redirect(url_for("main.dashboard", year=year))
        except ValueError as exc:
            flash(str(exc), "danger")
        except Error:
            flash("Could not save government subsidy status.", "danger")
        return redirect(url_for("main.dashboard"))

    @main.route("/api/cpo-price")
    @login_required
    def api_cpo_price():
        force_refresh = request.args.get("force", "").strip() == "1"
        return jsonify(fetch_mpob_cpo_price(force_refresh=force_refresh))