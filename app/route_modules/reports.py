from calendar import month_abbr
from datetime import date, datetime
import csv
import io

from flask import Response, flash, redirect, render_template, request, send_file, url_for
from mysql.connector import Error

from app.route_support import *

REPORT_TYPES = {"inventory", "delivery", "transaction", "subsidy"}


def _linear_regression_series(values):
    """Return (fitted_values, next_period_forecast, slope) for y = m*x + c."""
    n = len(values)
    if n == 0:
        return [], 0.0, 0.0
    if n == 1:
        val = max(0.0, float(values[0]))
        return [round(val, 2)], round(val, 2), 0.0

    xs = list(range(n))
    mean_x = sum(xs) / n
    mean_y = sum(values) / n
    denom = sum((x - mean_x) ** 2 for x in xs)
    slope = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, values)) / denom if denom else 0.0
    intercept = mean_y - slope * mean_x

    fitted = [round(max(0.0, slope * x + intercept), 2) for x in xs]
    forecast_next = round(max(0.0, slope * n + intercept), 2)
    return fitted, forecast_next, round(slope, 2)


def _build_regression_analytics(cursor, start="", end=""):
    """Aggregate monthly completed sales & expenses and compute linear regression trendlines."""
    query = """
        SELECT YEAR(transaction_date) AS yr,
               MONTH(transaction_date) AS mo,
               COALESCE(SUM(CASE WHEN COALESCE(transaction_type, 'sale') = 'sale' AND transaction_status = 'completed' THEN transaction_amount ELSE 0 END), 0) AS money_in,
               COALESCE(SUM(CASE WHEN transaction_type = 'purchase' AND transaction_status = 'completed' THEN transaction_amount ELSE 0 END), 0) AS money_out
        FROM tbl_client_transaction
        WHERE transaction_date IS NOT NULL
    """
    params = []
    if start:
        query += " AND transaction_date >= %s"
        params.append(start)
    if end:
        query += " AND transaction_date <= %s"
        params.append(end)
    query += " GROUP BY YEAR(transaction_date), MONTH(transaction_date) ORDER BY yr ASC, mo ASC"
    cursor.execute(query, params)
    rows = cursor.fetchall()

    if not rows:
        today = date.today()
        labels = [f"{month_abbr[m]} {today.year}" for m in range(1, 13)]
        zeros = [0.0] * 12
        return {
            "labels": labels,
            "sales_actual": zeros,
            "expenses_actual": zeros,
            "sales_trend": zeros,
            "expenses_trend": zeros,
            "forecast_label": "Next Month",
            "forecast_sales": 0.0,
            "forecast_expenses": 0.0,
            "sales_slope": 0.0,
            "expenses_slope": 0.0,
            "has_data": False,
        }

    # Build continuous monthly timeline from first recorded month to last recorded month
    first_yr, first_mo = int(rows[0]["yr"]), int(rows[0]["mo"])
    last_yr, last_mo = int(rows[-1]["yr"]), int(rows[-1]["mo"])
    data_map = {
        (int(r["yr"]), int(r["mo"])): (float(r["money_in"] or 0), float(r["money_out"] or 0))
        for r in rows
    }

    labels, sales_actual, expenses_actual = [], [], []
    cur_yr, cur_mo = first_yr, first_mo
    while (cur_yr, cur_mo) <= (last_yr, last_mo):
        mi, mo = data_map.get((cur_yr, cur_mo), (0.0, 0.0))
        labels.append(f"{month_abbr[cur_mo]} {cur_yr}")
        sales_actual.append(round(mi, 2))
        expenses_actual.append(round(mo, 2))
        if cur_mo == 12:
            cur_yr += 1
            cur_mo = 1
        else:
            cur_mo += 1

    sales_trend, forecast_sales, sales_slope = _linear_regression_series(sales_actual)
    expenses_trend, forecast_expenses, expenses_slope = _linear_regression_series(expenses_actual)

    next_mo = 1 if last_mo == 12 else last_mo + 1
    next_yr = last_yr + 1 if last_mo == 12 else last_yr
    forecast_label = f"{month_abbr[next_mo]} {next_yr}"

    return {
        "labels": labels,
        "sales_actual": sales_actual,
        "expenses_actual": expenses_actual,
        "sales_trend": sales_trend,
        "expenses_trend": expenses_trend,
        "forecast_label": forecast_label,
        "forecast_sales": forecast_sales,
        "forecast_expenses": forecast_expenses,
        "sales_slope": sales_slope,
        "expenses_slope": expenses_slope,
        "has_data": True,
    }


def _default_summary(today=None):
    today = today or date.today()
    return {
        "total_sales": 0.0,
        "total_expenses": 0.0,
        "net_profit": 0.0,
        "pending_sales": 0.0,
        "sales_count": 0,
        "purchase_count": 0,
        "subsidy_year": today.year,
        "subsidy_paid_count": 0,
        "subsidy_overdue_count": 0,
        "subsidy_status_note": "All due months paid",
        "subsidy_months": [],
        "regression": {
            "labels": [],
            "sales_actual": [],
            "expenses_actual": [],
            "sales_trend": [],
            "expenses_trend": [],
            "forecast_label": "Next Month",
            "forecast_sales": 0.0,
            "forecast_expenses": 0.0,
            "sales_slope": 0.0,
            "expenses_slope": 0.0,
            "has_data": False,
        },
    }


def register_routes(main):
    def report_date_filters():
        report_type = request.args.get("type", "inventory")
        if report_type not in REPORT_TYPES:
            report_type = "inventory"
        start = request.args.get("start", "").strip()
        end = request.args.get("end", "").strip()
        status = request.args.get("status", "").strip().lower()
        return report_type, start, end, status

    def compute_report_summary(cursor, connection, start="", end=""):
        ensure_transaction_columns(cursor, connection)
        tx_query = """
            SELECT
                COALESCE(SUM(CASE WHEN COALESCE(transaction_type, 'sale') = 'sale' AND transaction_status = 'completed' THEN transaction_amount ELSE 0 END), 0) AS total_sales,
                COALESCE(SUM(CASE WHEN transaction_type = 'purchase' AND transaction_status = 'completed' THEN transaction_amount ELSE 0 END), 0) AS total_expenses,
                COALESCE(SUM(CASE WHEN COALESCE(transaction_type, 'sale') = 'sale' AND transaction_status = 'pending' THEN transaction_amount ELSE 0 END), 0) AS pending_sales,
                COALESCE(SUM(CASE WHEN COALESCE(transaction_type, 'sale') = 'sale' THEN 1 ELSE 0 END), 0) AS sales_count,
                COALESCE(SUM(CASE WHEN transaction_type = 'purchase' THEN 1 ELSE 0 END), 0) AS purchase_count
            FROM tbl_client_transaction
            WHERE 1=1
        """
        params = []
        if start:
            tx_query += " AND transaction_date >= %s"
            params.append(start)
        if end:
            tx_query += " AND transaction_date <= %s"
            params.append(end)
        cursor.execute(tx_query, params)
        tx_row = cursor.fetchone() or {}

        total_sales = float(tx_row.get("total_sales") or 0)
        total_expenses = float(tx_row.get("total_expenses") or 0)
        net_profit = total_sales - total_expenses
        pending_sales = float(tx_row.get("pending_sales") or 0)

        today = date.today()
        subsidy_year = today.year
        for raw_date in (end, start):
            if raw_date:
                try:
                    subsidy_year = datetime.strptime(raw_date, "%Y-%m-%d").year
                    break
                except ValueError:
                    pass

        subsidy_months, paid_count, overdue_months = build_subsidy_tracker(
            cursor, connection, subsidy_year, today=today
        )
        max_overdue = max(overdue_months, key=lambda m: m["delay_months"], default=None)
        subsidy_status_note = max_overdue["delay_message"] if max_overdue else "All due months paid"
        regression = _build_regression_analytics(cursor, start, end)

        return {
            "total_sales": total_sales,
            "total_expenses": total_expenses,
            "net_profit": net_profit,
            "pending_sales": pending_sales,
            "sales_count": int(tx_row.get("sales_count") or 0),
            "purchase_count": int(tx_row.get("purchase_count") or 0),
            "subsidy_year": subsidy_year,
            "subsidy_paid_count": paid_count,
            "subsidy_overdue_count": len(overdue_months),
            "subsidy_status_note": subsidy_status_note,
            "subsidy_months": subsidy_months,
            "regression": regression,
        }
    
    def build_report(report_type, start="", end="", status=""):
        rows = []
        columns = []
        title = ""
        summary = _default_summary()
        with db_cursor() as (connection, cursor):
            summary = compute_report_summary(cursor, connection, start, end)

            if report_type == "inventory":
                title = "Inventory Report"
                columns = ["ID", "Material Name", "Current Quantity", "Low Stock Threshold", "Last Updated"]
                cursor.execute(
                    """
                    SELECT material_id, material_name, current_quantity, low_stock_threshold, last_updated
                    FROM tbl_material
                    ORDER BY material_name
                    """
                )
                rows = [
                    [
                        row["material_id"],
                        row["material_name"],
                        row["current_quantity"],
                        row["low_stock_threshold"],
                        row["last_updated"],
                    ]
                    for row in cursor.fetchall()
                ]
            elif report_type == "delivery":
                title = "Delivery Log Report"
                columns = ["Delivery ID", "Supplier / Client", "Material", "Quantity", "Expected Arrival", "Actual Arrival", "Status"]
                query_log = """
                    SELECT COALESCE(d.tracking_number, CONCAT('DEL-', d.delivery_id)) AS delivery_ref,
                           COALESCE(s.supplier_name, d.client_name, '-') AS party_name,
                           COALESCE(m.material_name, 'Finished Boxes') AS material_name,
                           d.quantity_delivered AS quantity,
                           d.expected_arrival, d.actual_arrival, d.shipping_status
                    FROM tbl_delivery_log d
                    LEFT JOIN tbl_supplier s ON d.supplier_id = s.supplier_id
                    LEFT JOIN tbl_material m ON d.material_id = m.material_id
                    WHERE 1=1
                """
                params_log = []
                if start:
                    query_log += " AND DATE(COALESCE(d.expected_arrival, d.actual_arrival)) >= %s"
                    params_log.append(start)
                if end:
                    query_log += " AND DATE(COALESCE(d.expected_arrival, d.actual_arrival)) <= %s"
                    params_log.append(end)
                cursor.execute(query_log, params_log)
                combined = list(cursor.fetchall())

                query_tx = """
                    SELECT COALESCE(t.tracking_number, CONCAT('TRX-', t.transaction_id)) AS delivery_ref,
                           t.client_name AS party_name,
                           COALESCE(t.item_description, 'Finished Boxes') AS material_name,
                           CASE WHEN COALESCE(t.transaction_type, 'sale') = 'sale' THEN t.quantity_sold ELSE t.quantity_value END AS quantity,
                           COALESCE(t.delivery_expected_at, t.transaction_date) AS expected_arrival,
                           COALESCE(
                               t.delivery_actual_at,
                               CASE WHEN COALESCE(t.shipping_status, CASE WHEN t.transaction_status = 'completed' THEN 'received' ELSE 'pending' END) = 'received'
                                    THEN t.transaction_date ELSE NULL END
                           ) AS actual_arrival,
                           COALESCE(t.shipping_status, CASE WHEN t.transaction_status = 'completed' THEN 'received' ELSE 'pending' END) AS shipping_status
                    FROM tbl_client_transaction t
                    WHERE COALESCE(t.hide_from_tracking, 0) = 0
                      AND (
                          t.tracking_number IS NULL
                          OR t.tracking_number = ''
                          OR NOT EXISTS (
                              SELECT 1 FROM tbl_delivery_log d WHERE d.tracking_number = t.tracking_number
                          )
                      )
                """
                params_tx = []
                if start:
                    query_tx += " AND DATE(COALESCE(t.delivery_expected_at, t.transaction_date)) >= %s"
                    params_tx.append(start)
                if end:
                    query_tx += " AND DATE(COALESCE(t.delivery_expected_at, t.transaction_date)) <= %s"
                    params_tx.append(end)
                cursor.execute(query_tx, params_tx)
                combined.extend(cursor.fetchall())

                def _delivery_sort_key(r):
                    val = r.get("expected_arrival")
                    if val is None:
                        return datetime.min
                    if isinstance(val, datetime):
                        return val
                    if isinstance(val, date):
                        return datetime.combine(val, datetime.min.time())
                    return datetime.min

                if status in {"received", "delayed", "pending"}:
                    combined = [
                        r for r in combined
                        if str(r.get("shipping_status") or "").strip().lower() == status
                    ]

                combined.sort(key=_delivery_sort_key, reverse=True)
                rows = [
                    [
                        row["delivery_ref"],
                        row["party_name"],
                        row["material_name"],
                        row["quantity"],
                        row["expected_arrival"],
                        row["actual_arrival"],
                        row["shipping_status"],
                    ]
                    for row in combined
                ]
            elif report_type == "subsidy":
                title = f"Government Subsidy Report ({summary['subsidy_year']})"
                columns = ["Month", "Year", "Status", "Delay Alert"]
                rows = [
                    [
                        m["full_name"],
                        summary["subsidy_year"],
                        m["status"].title(),
                        m["delay_message"] or "On Track",
                    ]
                    for m in summary["subsidy_months"]
                ]
            else:
                ensure_transaction_columns(cursor, connection)
                title = "Transaction Report"
                columns = [
                    "Transaction ID",
                    "Type",
                    "Client / Supplier",
                    "Item / Description",
                    "Quantity",
                    "Amount (RM)",
                    "Status",
                    "Date",
                    "Recorded By",
                ]
                query = """
                    SELECT t.transaction_id, t.transaction_type, t.client_name, t.item_description,
                           t.quantity_sold, t.quantity_value, t.quantity_unit,
                           t.transaction_amount, t.transaction_status, t.transaction_date, u.employee_name
                    FROM tbl_client_transaction t
                    LEFT JOIN tbl_user u ON t.user_id = u.user_id
                    WHERE 1=1
                """
                params = []
                if start:
                    query += " AND t.transaction_date >= %s"
                    params.append(start)
                if end:
                    query += " AND t.transaction_date <= %s"
                    params.append(end)
                if status in {"completed", "pending"}:
                    query += " AND LOWER(t.transaction_status) = %s"
                    params.append(status)
                query += " ORDER BY t.transaction_date DESC, t.transaction_id DESC"
                cursor.execute(query, params)
                rows = []
                for row in cursor.fetchall():
                    tx_type = row.get("transaction_type") or "sale"
                    type_label = "Client Sale" if tx_type == "sale" else "Supplier Purchase"
                    if tx_type == "sale":
                        item_label = row.get("item_description") or "Finished Oil Boxes"
                        qty_label = f"{row['quantity_sold']} boxes"
                    else:
                        item_label = row.get("item_description") or ""
                        qty_val = row.get("quantity_value") if row.get("quantity_value") is not None else 0
                        qty_unit = row.get("quantity_unit") or ""
                        qty_label = f"{qty_val} {qty_unit}".strip()
                    rows.append([
                        row["transaction_id"],
                        type_label,
                        row["client_name"],
                        item_label,
                        qty_label,
                        f"{float(row['transaction_amount']):.2f}",
                        row["transaction_status"],
                        row["transaction_date"],
                        row["employee_name"],
                    ])
        return title, columns, rows, summary
    
    @main.route("/reports")
    @role_required("admin", "manager")
    def reports():
        report_type, start, end, status = report_date_filters()
        title = "Report"
        columns = []
        rows = []
        summary = _default_summary()
        try:
            title, columns, rows, summary = build_report(report_type, start, end, status)
        except Error:
            flash("Could not generate report.", "danger")
        return render_template(
            "reports.html",
            report_type=report_type,
            report_title=title,
            columns=columns,
            rows=rows,
            summary=summary,
            start=start,
            end=end,
            status=status,
        )
    
    @main.route("/reports/export.pdf")
    @main.route("/reports/export.csv")
    @role_required("admin", "manager")
    def reports_export():
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.lib.units import mm
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

        report_type, start, end, status = report_date_filters()
        try:
            title, columns, rows, summary = build_report(report_type, start, end, status)
        except Error:
            flash("Could not export report.", "danger")
            return redirect(url_for("main.reports"))

        buffer = io.BytesIO()
        page_size = landscape(A4)
        doc = SimpleDocTemplate(
            buffer,
            pagesize=page_size,
            leftMargin=14 * mm,
            rightMargin=14 * mm,
            topMargin=14 * mm,
            bottomMargin=14 * mm,
        )
        styles = getSampleStyleSheet()
        elements = [
            Paragraph("<b>Yuraisha Bright Sdn. Bhd.</b>", styles["Title"]),
            Paragraph(f"<b>{title}</b>", styles["Heading2"]),
            Paragraph(
                f"Generated: {datetime.now().strftime('%d %b %Y, %I:%M %p')} | "
                f"Date Range: {start or 'Start'} to {end or 'Present'}",
                styles["Normal"],
            ),
            Spacer(1, 10),
        ]

        kpi_data = [
            [
                "Total Client Sales (RM)",
                "Total Supplier Expenses (RM)",
                "Net Profit (RM)",
                f"Subsidy Status ({summary['subsidy_year']})",
            ],
            [
                f"RM {summary['total_sales']:,.2f}",
                f"RM {summary['total_expenses']:,.2f}",
                f"RM {summary['net_profit']:,.2f}",
                f"{summary['subsidy_paid_count']}/12 Paid ({summary['subsidy_status_note']})",
            ],
        ]
        avail_width = page_size[0] - 28 * mm
        kpi_table = Table(kpi_data, colWidths=[avail_width / 4.0] * 4)
        kpi_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e3a8a")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 9),
                    ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                    ("BACKGROUND", (0, 1), (-1, 1), colors.HexColor("#f8fafc")),
                    ("TOPPADDING", (0, 0), (-1, -1), 6),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ]
            )
        )
        elements.append(kpi_table)
        elements.append(Spacer(1, 12))

        cell_style = styles["Normal"]
        cell_style.fontSize = 8
        cell_style.leading = 10
        header_style = styles["Normal"].clone("Hdr")
        header_style.fontSize = 8.5
        header_style.textColor = colors.white

        table_data = [[Paragraph(f"<b>{col}</b>", header_style) for col in columns]]
        for r in rows:
            table_data.append([Paragraph(str(val if val is not None else "-"), cell_style) for val in r])
        if not rows:
            table_data.append([Paragraph("No records found.", cell_style)] + [""] * (len(columns) - 1))

        col_width = avail_width / max(len(columns), 1)
        data_table = Table(table_data, colWidths=[col_width] * len(columns), repeatRows=1)
        data_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f172a")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
                    ("TOPPADDING", (0, 0), (-1, -1), 5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                    ("LEFTPADDING", (0, 0), (-1, -1), 5),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        elements.append(data_table)

        doc.build(elements)
        buffer.seek(0)
        return send_file(
            buffer,
            as_attachment=True,
            download_name="Yuraisha_Bright_Report.pdf",
            mimetype="application/pdf",
        )