from calendar import month_abbr, month_name
import hmac
import re
import secrets
import logging
from contextlib import contextmanager
from datetime import datetime, date, timedelta
from functools import wraps

from flask import abort, flash, request, session, url_for, redirect
from mysql.connector import Error

from app.db import get_db_connection

logging.basicConfig(filename='app.log', level=logging.INFO, format='%(asctime)s - %(message)s')

ROLES = {"admin", "manager"}
SHIPPING_STATUSES = {"pending", "received", "delayed"}
TRANSACTION_STATUSES = {"pending", "completed"}
TRANSACTION_TYPES = {"sale", "purchase"}
SUBSIDY_STATUSES = {"paid", "unpaid"}

LOGIN_LOCK_LIMIT = 5
LOGIN_LOCK_MINUTES = 15

_tx_schema_ensured = False
_subsidy_schema_ensured = False


def ensure_transaction_columns(cursor, connection=None):
    """Ensure tbl_client_transaction and tbl_delivery_log contain required columns."""
    global _tx_schema_ensured
    if _tx_schema_ensured:
        return
    cursor.execute("SHOW COLUMNS FROM tbl_client_transaction")
    rows = cursor.fetchall()
    existing = {row["Field"] if isinstance(row, dict) else row[0] for row in rows}
    if not existing:
        return
    migrations = [
        ("transaction_type", "ALTER TABLE tbl_client_transaction ADD COLUMN transaction_type VARCHAR(20) NOT NULL DEFAULT 'sale' AFTER user_id"),
        ("item_description", "ALTER TABLE tbl_client_transaction ADD COLUMN item_description VARCHAR(100) DEFAULT NULL AFTER client_name"),
        ("quantity_value", "ALTER TABLE tbl_client_transaction ADD COLUMN quantity_value DECIMAL(10,2) DEFAULT NULL AFTER quantity_sold"),
        ("quantity_unit", "ALTER TABLE tbl_client_transaction ADD COLUMN quantity_unit VARCHAR(30) DEFAULT NULL AFTER quantity_value"),
        ("unit_cost", "ALTER TABLE tbl_client_transaction ADD COLUMN unit_cost DECIMAL(10,2) DEFAULT NULL AFTER quantity_unit"),
        ("due_date", "ALTER TABLE tbl_client_transaction ADD COLUMN due_date DATE DEFAULT NULL AFTER transaction_date"),
        ("tracking_number", "ALTER TABLE tbl_client_transaction ADD COLUMN tracking_number VARCHAR(50) DEFAULT NULL AFTER due_date"),
        ("delivery_expected_at", "ALTER TABLE tbl_client_transaction ADD COLUMN delivery_expected_at DATETIME DEFAULT NULL AFTER tracking_number"),
        ("delivery_actual_at", "ALTER TABLE tbl_client_transaction ADD COLUMN delivery_actual_at DATETIME DEFAULT NULL AFTER delivery_expected_at"),
        ("shipping_status", "ALTER TABLE tbl_client_transaction ADD COLUMN shipping_status VARCHAR(20) DEFAULT NULL AFTER delivery_actual_at"),
        ("hide_from_tracking", "ALTER TABLE tbl_client_transaction ADD COLUMN hide_from_tracking TINYINT(1) NOT NULL DEFAULT 0 AFTER shipping_status"),
    ]
    changed = False
    for column_name, ddl in migrations:
        if column_name not in existing:
            cursor.execute(ddl)
            changed = True

    cursor.execute("SHOW COLUMNS FROM tbl_delivery_log")
    del_cols = {
        (row["Field"] if isinstance(row, dict) else row[0]): str(row["Type"] if isinstance(row, dict) else row[1]).lower()
        for row in cursor.fetchall()
    }
    if "tracking_number" in del_cols and "varchar" not in del_cols["tracking_number"]:
        cursor.execute("ALTER TABLE tbl_delivery_log MODIFY COLUMN tracking_number VARCHAR(50) NULL")
        changed = True
    if "expected_arrival" in del_cols and "datetime" not in del_cols["expected_arrival"]:
        cursor.execute("ALTER TABLE tbl_delivery_log MODIFY COLUMN expected_arrival DATETIME NULL")
        changed = True
    if "actual_arrival" in del_cols and "datetime" not in del_cols["actual_arrival"]:
        cursor.execute("ALTER TABLE tbl_delivery_log MODIFY COLUMN actual_arrival DATETIME NULL")
        changed = True

    if changed and connection is not None:
        connection.commit()
    _tx_schema_ensured = True


def ensure_subsidy_table(cursor, connection=None):
    """Ensure tbl_subsidy_tracker exists for monthly government subsidy tracking."""
    global _subsidy_schema_ensured
    if _subsidy_schema_ensured:
        return
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS tbl_subsidy_tracker (
            subsidy_id INT AUTO_INCREMENT PRIMARY KEY,
            subsidy_year INT NOT NULL,
            subsidy_month TINYINT NOT NULL,
            status VARCHAR(10) NOT NULL DEFAULT 'unpaid',
            updated_by INT DEFAULT NULL,
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
            UNIQUE KEY uq_subsidy_year_month (subsidy_year, subsidy_month),
            FOREIGN KEY (updated_by) REFERENCES tbl_user(user_id) ON DELETE SET NULL
        )
        """
    )
    cursor.execute(
        """
        SELECT COUNT(*) AS cnt
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = 'tbl_client'
          AND COLUMN_NAME = 'deal_box_per_month'
        """
    )
    if (cursor.fetchone() or {}).get("cnt", 0) == 0:
        cursor.execute("ALTER TABLE tbl_client ADD COLUMN deal_box_per_month INT NOT NULL DEFAULT 0 AFTER warning_threshold_pct")
    if connection is not None:
        connection.commit()
    _subsidy_schema_ensured = True


_CPO_CACHE = {"data": None, "fetched_at": 0.0}
_CPO_CACHE_TTL_SECONDS = 45 * 60
MPOB_CPO_URL = "https://bepi.mpob.gov.my/admin2/price_local_daily_view_cpo_msia.php?more=Y&jenis=1W"


def _predict_next_cpo_price(entries):
    """Predict tomorrow's CPO price using Linear Regression on the latest up to 7 trading days."""
    # entries is sorted newest-first: [(date, price), ...]
    recent = list(reversed(entries[:7]))  # oldest -> newest for regression
    n = len(recent)
    if n == 0:
        return None

    latest_date, latest_price = entries[0]
    tomorrow_date = latest_date + timedelta(days=1)
    # Skip weekends (Saturday=5, Sunday=6) to show next trading day
    if tomorrow_date.weekday() == 5:
        tomorrow_date += timedelta(days=2)
    elif tomorrow_date.weekday() == 6:
        tomorrow_date += timedelta(days=1)

    if n < 2:
        predicted_price = latest_price
        slope = 0.0
    else:
        xs = list(range(n))
        ys = [float(p) for _, p in recent]
        mean_x = sum(xs) / n
        mean_y = sum(ys) / n
        denom = sum((x - mean_x) ** 2 for x in xs)
        slope = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys)) / denom if denom else 0.0
        intercept = mean_y - slope * mean_x
        predicted_price = max(500.0, slope * n + intercept)

    diff_rm = predicted_price - latest_price
    diff_pct = (diff_rm / latest_price * 100.0) if latest_price > 0 else 0.0
    trend = "up" if diff_rm > 0.01 else ("down" if diff_rm < -0.01 else "flat")

    return {
        "price": round(predicted_price, 2),
        "price_formatted": f"RM {predicted_price:,.2f}",
        "target_date": tomorrow_date.strftime("%d %b %Y"),
        "change_rm": round(diff_rm, 2),
        "change_rm_formatted": f"{'+' if diff_rm > 0 else ('-' if diff_rm < 0 else '')}RM {abs(diff_rm):,.2f}",
        "change_pct": round(diff_pct, 2),
        "change_pct_formatted": f"{'+' if diff_pct > 0 else ('-' if diff_pct < 0 else '')}{abs(diff_pct):.2f}%",
        "trend": trend,
        "slope": round(slope, 2),
        "days_used": n,
        "method": f"{n}-Day Linear Trend",
    }


def fetch_mpob_cpo_price(force_refresh=False):
    """Fetch latest daily CPO price (RM/Tonne) from MPOB with 45-min cache and tomorrow prediction."""
    import time
    import requests
    from bs4 import BeautifulSoup

    now_ts = time.time()
    cached_data = _CPO_CACHE.get("data")
    if not force_refresh and cached_data and (now_ts - _CPO_CACHE.get("fetched_at", 0.0)) < _CPO_CACHE_TTL_SECONDS:
        return dict(cached_data)

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
        )
    }

    try:
        resp = requests.get(MPOB_CPO_URL, headers=headers, timeout=10)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        full_text = soup.get_text(" ", strip=True)

        year_match = re.search(r"\b(20[0-9]{2})\b", full_text)
        table_year = int(year_match.group(1)) if year_match else date.today().year

        month_names = {
            "january": 1, "jan": 1,
            "february": 2, "feb": 2,
            "march": 3, "mar": 3,
            "april": 4, "apr": 4,
            "may": 5,
            "june": 6, "jun": 6,
            "july": 7, "jul": 7,
            "august": 8, "aug": 8,
            "september": 9, "sep": 9, "sept": 9,
            "october": 10, "oct": 10,
            "november": 11, "nov": 11,
            "december": 12, "dec": 12,
        }

        entries = []
        for table in soup.find_all("table"):
            col_to_month = {}
            for tr in table.find_all("tr"):
                cells = [c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
                if not cells:
                    continue
                if not col_to_month:
                    found_months = {}
                    for idx, cell in enumerate(cells):
                        m_num = month_names.get(cell.strip().lower())
                        if m_num:
                            found_months[idx] = m_num
                    if len(found_months) >= 3:
                        col_to_month = found_months
                    continue

                first_cell = cells[0].strip()
                if not first_cell.isdigit():
                    continue
                day_num = int(first_cell)
                if not (1 <= day_num <= 31):
                    continue

                for idx, m_num in col_to_month.items():
                    if idx >= len(cells):
                        continue
                    raw_val = cells[idx].strip().upper()
                    if not raw_val or raw_val in ("PH", "NT", "-", "N/A", "NA"):
                        continue
                    cleaned = raw_val.replace(",", "")
                    if not re.match(r"^[0-9]+(?:\.[0-9]+)?$", cleaned):
                        continue
                    val = float(cleaned)
                    if not (500 <= val <= 20000):
                        continue
                    try:
                        d_obj = date(table_year, m_num, day_num)
                        entries.append((d_obj, val))
                    except ValueError:
                        continue

        if not entries:
            raise ValueError("Could not parse daily CPO prices from MPOB table.")

        entries.sort(key=lambda item: item[0], reverse=True)
        latest_date, latest_price = entries[0]
        ref_date = latest_date.strftime("%d %b %Y")
        prev_price = entries[1][1] if len(entries) > 1 else None
        change_rm = (latest_price - prev_price) if prev_price is not None else 0.0
        change_pct = ((change_rm / prev_price) * 100.0) if (prev_price and prev_price > 0) else 0.0
        trend = "up" if change_rm > 0 else ("down" if change_rm < 0 else "flat")

        prediction = _predict_next_cpo_price(entries)

        result = {
            "ok": True,
            "status": "live",
            "status_label": "Live • MPOB",
            "price": latest_price,
            "price_formatted": f"RM {latest_price:,.2f}",
            "reference_date": ref_date,
            "change_rm": round(change_rm, 2),
            "change_rm_formatted": f"{'+' if change_rm > 0 else ('-' if change_rm < 0 else '')}RM {abs(change_rm):,.2f}",
            "change_pct": round(change_pct, 2),
            "change_pct_formatted": f"{'+' if change_pct > 0 else ('-' if change_pct < 0 else '')}{abs(change_pct):.2f}%",
            "trend": trend,
            "prediction": prediction,
            "source": "Malaysian Palm Oil Board (MPOB)",
            "source_url": MPOB_CPO_URL,
            "fetched_at": datetime.now().strftime("%d %b %Y, %I:%M %p"),
        }
        _CPO_CACHE["data"] = result
        _CPO_CACHE["fetched_at"] = now_ts
        return dict(result)
    except Exception as exc:
        logging.warning(f"MPOB CPO price fetch failed: {exc}")
        if cached_data:
            fallback = dict(cached_data)
            fallback["status"] = "cached"
            fallback["status_label"] = "Cached / Last Updated"
            return fallback
        return {
            "ok": False,
            "status": "unavailable",
            "status_label": "Unavailable",
            "price": None,
            "price_formatted": "Unavailable",
            "reference_date": "-",
            "change_rm": 0.0,
            "change_rm_formatted": "RM 0.00",
            "change_pct": 0.0,
            "change_pct_formatted": "0.00%",
            "trend": "flat",
            "prediction": None,
            "source": "Malaysian Palm Oil Board (MPOB)",
            "source_url": MPOB_CPO_URL,
            "fetched_at": datetime.now().strftime("%d %b %Y, %I:%M %p"),
        }

def format_delay_message(delay_months):
    """Return human-readable overdue alert text for an unpaid subsidy month."""
    if delay_months <= 0:
        return ""
    if delay_months == 1:
        return "Payment Delayed: 1 month"
    return f"Delayed for {delay_months} months"


def build_subsidy_tracker(cursor, connection, target_year, today=None):
    """Load 12-month government subsidy status and calculate overdue delays."""
    today = today or date.today()
    ensure_subsidy_table(cursor, connection)
    cursor.execute(
        """
        SELECT subsidy_month, status
        FROM tbl_subsidy_tracker
        WHERE subsidy_year = %s
        """,
        (target_year,),
    )
    saved_statuses = {
        int(row["subsidy_month"]): (row["status"] or "unpaid").lower()
        for row in cursor.fetchall()
    }

    months_data = []
    overdue_months = []
    paid_count = 0

    for m in range(1, 13):
        status = saved_statuses.get(m, "unpaid")
        if status not in SUBSIDY_STATUSES:
            status = "unpaid"
        if status == "paid":
            paid_count += 1
            delay_months = 0
        else:
            delay_months = max(0, (today.year - target_year) * 12 + (today.month - m))

        delay_message = format_delay_message(delay_months)
        entry = {
            "month": m,
            "short_name": month_abbr[m],
            "full_name": month_name[m],
            "status": status,
            "delay_months": delay_months,
            "delay_message": delay_message,
        }
        months_data.append(entry)
        if delay_months >= 1:
            overdue_months.append(entry)

    return months_data, paid_count, overdue_months


def compute_sale_overdue_info(row, today=None):
    """Return (is_overdue, days_delayed) for a client sale row."""
    today = today or date.today()
    tx_type = (row.get("transaction_type") or "sale").lower()
    status = (row.get("transaction_status") or "").lower()
    if tx_type != "sale" or status != "pending":
        return False, 0

    due_date = row.get("due_date")
    tx_date = row.get("transaction_date")
    if isinstance(due_date, datetime):
        due_date = due_date.date()
    if isinstance(tx_date, datetime):
        tx_date = tx_date.date()

    if due_date is not None:
        effective_due = due_date
    elif tx_date is not None:
        effective_due = tx_date + timedelta(days=7)
    else:
        return False, 0

    if today > effective_due:
        return True, (today - effective_due).days
    return False, 0


def get_overdue_pending_sales(cursor, connection=None, today=None):
    """Fetch all overdue pending Client Sale transactions sorted by longest delay."""
    today = today or date.today()
    ensure_transaction_columns(cursor, connection)
    cursor.execute(
        """
        SELECT transaction_id, client_name, transaction_amount,
               transaction_date, due_date, transaction_type, transaction_status
        FROM tbl_client_transaction
        WHERE COALESCE(transaction_type, 'sale') = 'sale'
          AND transaction_status = 'pending'
        ORDER BY transaction_date ASC, transaction_id ASC
        """
    )
    overdue = []
    for row in cursor.fetchall():
        is_overdue, days_delayed = compute_sale_overdue_info(row, today=today)
        if not is_overdue:
            continue
        amount = float(row.get("transaction_amount") or 0)
        overdue.append({
            "transaction_id": row["transaction_id"],
            "tx_code": f"TRX-{row['transaction_id']}",
            "client_name": row["client_name"],
            "amount": amount,
            "amount_formatted": f"{amount:,.2f}",
            "transaction_date": row.get("transaction_date"),
            "due_date": row.get("due_date"),
            "days_delayed": days_delayed,
        })
    overdue.sort(key=lambda x: (-x["days_delayed"], x["transaction_id"]))
    return overdue


@contextmanager
def db_cursor(dictionary=True):
    connection = None
    cursor = None
    try:
        connection = get_db_connection()
        cursor = connection.cursor(dictionary=dictionary)
        yield connection, cursor
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None and connection.is_connected():
            connection.close()


def login_required(view_function):
    @wraps(view_function)
    def wrapped_view(**kwargs):
        if "user_id" not in session:
            flash("Please log in to access the system.", "warning")
            return redirect(url_for("main.login"))
        return view_function(**kwargs)
    return wrapped_view


def role_required(*allowed_roles):
    def decorator(view_function):
        @wraps(view_function)
        def wrapped_view(**kwargs):
            if "user_id" not in session:
                flash("Please log in to access the system.", "warning")
                return redirect(url_for("main.login"))
            if session.get("user_role") not in allowed_roles:
                flash("You do not have permission to access that page.", "danger")
                return redirect(url_for("main.dashboard"))
            return view_function(**kwargs)
        return wrapped_view
    return decorator


def csrf_token():
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


def protect_post_requests():
    if request.method != "POST":
        return
    expected = session.get("_csrf_token")
    supplied = request.form.get("_csrf_token") or request.headers.get("X-CSRF-Token")
    if not expected or not supplied or not hmac.compare_digest(expected, supplied):
        abort(400, description="Invalid security token.")


class SimpleCache:
    def __init__(self):
        self._data = {}

    def get(self, key):
        return self._data.get(key)

    def set(self, key, value):
        self._data[key] = value

    def delete(self, key):
        self._data.pop(key, None)


notification_cache = SimpleCache()


def get_dynamic_alerts(cursor, connection=None):
    alerts = []
    today = date.today()
    now = datetime.now()

    # 1. Overdue Pending Client Payments
    overdue_sales = get_overdue_pending_sales(cursor, connection, today=today)
    for item in overdue_sales:
        day_word = "day" if item["days_delayed"] == 1 else "days"
        alerts.append({
            "id": f"tx-overdue-{item['transaction_id']}",
            "title": f"Overdue Payment: {item['client_name']} ({item['tx_code']})",
            "message": f"RM {item['amount_formatted']} pending — delayed by {item['days_delayed']} {day_word}.",
            "type": "overdue_payment",
            "category_label": "Overdue Payment",
            "badge_class": "status-out-of-stock",
            "link_url": url_for("main.transactions", type="sale", status="pending"),
            "link_label": "View Sale",
            "remind_data": {
                "client": item["client_name"],
                "tx_id": item["tx_code"],
                "amount": item["amount_formatted"],
                "days": item["days_delayed"],
            },
            "created_at": now,
        })

    # 2. Low stock alerts
    cursor.execute(
        "SELECT material_id, material_name, current_quantity, low_stock_threshold "
        "FROM tbl_material WHERE current_quantity <= low_stock_threshold"
    )
    for mat in cursor.fetchall():
        alerts.append({
            "id": f"mat-{mat['material_id']}",
            "title": f"Low Stock: {mat['material_name']}",
            "message": f"{mat['material_name']} is at {mat['current_quantity']} (threshold: {mat['low_stock_threshold']}).",
            "type": "low_stock",
            "category_label": "Low Stock",
            "badge_class": "status-out-of-stock",
            "link_url": url_for("main.inventory", status="low_stock"),
            "link_label": "View Inventory",
            "created_at": now,
        })

    # 3. Delayed deliveries
    cursor.execute(
        "UPDATE tbl_delivery_log "
        "SET shipping_status = 'delayed' "
        "WHERE shipping_status = 'pending' AND expected_arrival < NOW()"
    )
    cursor.execute(
        "SELECT d.delivery_id, d.movement_type, d.expected_arrival, d.client_name, s.supplier_name "
        "FROM tbl_delivery_log d "
        "LEFT JOIN tbl_supplier s ON d.supplier_id = s.supplier_id "
        "WHERE d.shipping_status != 'received' AND d.expected_arrival < NOW()"
    )
    for d in cursor.fetchall():
        date_str = d['expected_arrival'].strftime('%Y-%m-%d %H:%M:%S') if d['expected_arrival'] else 'Unknown'
        party = d['supplier_name'] if d['movement_type'] == 'inbound' else d['client_name']
        alerts.append({
            "id": f"del-{d['delivery_id']}",
            "title": f"Delayed Delivery: TRK-{d['delivery_id']}",
            "message": f"Delivery to/from {party or 'Unknown'} was expected on {date_str} and is now delayed.",
            "type": "delayed_delivery",
            "category_label": "Delayed Delivery",
            "badge_class": "status-low-stock",
            "link_url": url_for("main.tracking", status="delayed"),
            "link_label": "View Tracking",
            "created_at": now,
        })

    # 4. Overdue Government Subsidies
    _, _, overdue_subsidies = build_subsidy_tracker(cursor, connection, today.year, today=today)
    for sub in overdue_subsidies:
        alerts.append({
            "id": f"subsidy-{today.year}-{sub['month']:02d}",
            "title": f"Overdue Subsidy: {sub['short_name']} {today.year}",
            "message": f"{sub['full_name']} {today.year} subsidy is unpaid ({sub['delay_message']}).",
            "type": "overdue_subsidy",
            "category_label": "Overdue Subsidy",
            "badge_class": "status-out-of-stock",
            "link_url": url_for("main.dashboard", year=today.year),
            "link_label": "Update Subsidy",
            "created_at": now,
        })

    # 5. Client Credit Limit Warnings
    for client in get_clients_with_metrics(cursor, connection):
        if client["is_warning"]:
            alerts.append({
                "id": f"client-credit-{client['client_id']}",
                "title": f"Credit Limit Warning: {client['client_name']}",
                "message": (
                    f"Unpaid balance RM {client['unpaid_balance']:,.2f} is at "
                    f"{client['utilization_pct']:.0f}% of RM {client['credit_limit']:,.2f} "
                    f"credit limit (threshold: {client['warning_threshold_pct']}%)."
                ),
                "type": "credit_warning",
                "category_label": "Credit Warning",
                "badge_class": "status-low-stock",
                "link_url": url_for("main.clients", q=client["client_name"]),
                "link_label": "View Client",
                "created_at": now,
            })

    # Assign is_read status based on the in-memory cache
    user_id = session.get("user_id")
    read_alerts = set()
    if user_id:
        cache_key = f"user_read_alerts:{user_id}"
        read_alerts = notification_cache.get(cache_key) or set()

    for alert in alerts:
        alert["is_read"] = alert["id"] in read_alerts

    # Show unread alerts first while preserving category priority
    alerts.sort(key=lambda a: 1 if a["is_read"] else 0)
    return alerts


def inject_global_values():
    alerts = []
    overdue_sales = []
    suppliers_directory = []
    if session.get("user_id"):
        try:
            with db_cursor() as (connection, cursor):
                alerts = get_dynamic_alerts(cursor, connection)
                overdue_sales = get_overdue_pending_sales(cursor, connection)
                suppliers_directory = get_suppliers_with_contacts(cursor, connection)
                connection.commit()
        except Error:
            pass
            
    unread_alerts = [a for a in alerts if not a.get("is_read")]
    latest_alert = unread_alerts[0] if unread_alerts else None
    overdue_sales_total = sum(item["amount"] for item in overdue_sales)
    
    return {
        "csrf_token": csrf_token,
        "all_alerts": alerts,
        "all_alerts_count": len(alerts),
        "unread_alerts": unread_alerts,
        "unread_alerts_count": len(unread_alerts),
        "latest_unread_alert": latest_alert,
        "overdue_sales": overdue_sales,
        "overdue_sales_count": len(overdue_sales),
        "overdue_sales_total": overdue_sales_total,
        "overdue_sales_total_formatted": f"{overdue_sales_total:,.2f}",
        "suppliers_directory": suppliers_directory,
        "suppliers_count": len(suppliers_directory),
    }


def ensure_supplier_columns(cursor, connection=None):
    """Ensure tbl_supplier has contact_phone and contact_email columns."""
    cursor.execute("SHOW COLUMNS FROM tbl_supplier")
    existing = {
        (row["Field"] if isinstance(row, dict) else row[0])
        for row in cursor.fetchall()
    }
    changed = False
    if "contact_phone" not in existing:
        cursor.execute("ALTER TABLE tbl_supplier ADD COLUMN contact_phone VARCHAR(50) NULL")
        changed = True
    if "contact_email" not in existing:
        cursor.execute("ALTER TABLE tbl_supplier ADD COLUMN contact_email VARCHAR(150) NULL")
        changed = True
    if changed and connection is not None:
        connection.commit()


def get_suppliers_with_contacts(cursor, connection=None, search=None):
    """Return suppliers ordered by name with contact_phone and contact_email."""
    ensure_supplier_columns(cursor, connection)
    query = "SELECT supplier_id, supplier_name, contact_phone, contact_email FROM tbl_supplier WHERE 1=1"
    params = []
    if search:
        query += " AND (supplier_name LIKE %s OR COALESCE(contact_phone, '') LIKE %s OR COALESCE(contact_email, '') LIKE %s)"
        like = f"%{search}%"
        params.extend([like, like, like])
    query += " ORDER BY supplier_name ASC"
    cursor.execute(query, params)
    return cursor.fetchall()


def current_user_id():
    return session.get("user_id")


def is_valid_email(email):
    return bool(re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email or ""))


def validate_password(password):
    if len(password) < 8:
        return "Password must be at least 8 characters long."
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        return "Password must include letters and numbers."
    return None


def decimal_form(name, label, minimum=0):
    raw = request.form.get(name, "").strip().replace(",", "")
    try:
        value = float(raw)
    except ValueError:
        raise ValueError(f"{label} must be a valid number.")
    if value < minimum:
        raise ValueError(f"{label} cannot be less than {minimum}.")
    return value


def int_form(name, label, minimum=0):
    value = decimal_form(name, label, minimum)
    if int(value) != value:
        raise ValueError(f"{label} must be a whole number.")
    return int(value)


def date_form(name, label, required=False):
    raw = request.form.get(name, "").strip()
    if not raw and not required:
        return None
    try:
        return datetime.strptime(raw, "%Y-%m-%d").date()
    except ValueError:
        raise ValueError(f"{label} must use YYYY-MM-DD format.")


def log_audit(action, entity_type, entity_id=None, details=None):
    if not current_user_id():
        return
    logging.info(f"User {current_user_id()} performed '{action}' on {entity_type} {entity_id or ''}: {details}")


def apply_material_delta(cursor, material_id, delta):
    cursor.execute("SELECT current_quantity FROM tbl_material WHERE material_id = %s", (material_id,))
    mat = cursor.fetchone()
    if mat is None:
        raise ValueError("Selected material does not exist.")
    new_quantity = float(mat["current_quantity"]) + float(delta)
    if new_quantity < 0:
        raise ValueError("Quantity deduction cannot exceed available stock.")
    cursor.execute("UPDATE tbl_material SET current_quantity = %s WHERE material_id = %s", (new_quantity, material_id))


def ensure_client_tables(cursor, connection=None):
    """Ensure tbl_client, tbl_client_contact, and tbl_client_delay_log exist."""
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS tbl_client (
            client_id INT AUTO_INCREMENT PRIMARY KEY,
            client_name VARCHAR(100) NOT NULL UNIQUE,
            credit_limit DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
            warning_threshold_pct INT NOT NULL DEFAULT 80,
            deal_box_per_month INT NOT NULL DEFAULT 0,
            status VARCHAR(20) NOT NULL DEFAULT 'active',
            delayed_payment_count INT NOT NULL DEFAULT 0,
            cutoff_lifted_at DATETIME NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
        )
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS tbl_client_contact (
            contact_id INT AUTO_INCREMENT PRIMARY KEY,
            client_id INT NOT NULL,
            contact_type ENUM('phone', 'email') NOT NULL,
            contact_value VARCHAR(150) NOT NULL,
            contact_label VARCHAR(50) NOT NULL DEFAULT '',
            CONSTRAINT fk_client_contact_client
                FOREIGN KEY (client_id) REFERENCES tbl_client(client_id) ON DELETE CASCADE
        )
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS tbl_client_delay_log (
            transaction_id INT PRIMARY KEY,
            client_id INT NOT NULL,
            recorded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            CONSTRAINT fk_delay_log_client
                FOREIGN KEY (client_id) REFERENCES tbl_client(client_id) ON DELETE CASCADE
        )
        """
    )
    cursor.execute(
        """
        SELECT COUNT(*) AS cnt
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = 'tbl_client'
          AND COLUMN_NAME = 'deal_box_per_month'
        """
    )
    if (cursor.fetchone() or {}).get("cnt", 0) == 0:
        cursor.execute("ALTER TABLE tbl_client ADD COLUMN deal_box_per_month INT NOT NULL DEFAULT 0 AFTER warning_threshold_pct")
    cursor.execute(
        """
        SELECT COUNT(*) AS cnt
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE()
          AND TABLE_NAME = 'tbl_client'
          AND COLUMN_NAME = 'cutoff_lifted_at'
        """
    )
    if (cursor.fetchone() or {}).get("cnt", 0) == 0:
        cursor.execute("ALTER TABLE tbl_client ADD COLUMN cutoff_lifted_at DATETIME NULL AFTER delayed_payment_count")
    if connection is not None:
        connection.commit()


def get_client_unpaid_balance(cursor, client_name):
    """Return total RM of pending client sales for the given client name."""
    cursor.execute(
        """
        SELECT COALESCE(SUM(transaction_amount), 0) AS unpaid_total
        FROM tbl_client_transaction
        WHERE COALESCE(transaction_type, 'sale') = 'sale'
          AND transaction_status = 'pending'
          AND LOWER(TRIM(client_name)) = LOWER(TRIM(%s))
        """,
        (client_name,),
    )
    row = cursor.fetchone() or {}
    return float(row.get("unpaid_total") or 0)


def compute_second_delay_cap(deal_boxes, monthly_boxes_ordered):
    """Return max Pending sale boxes allowed on 2nd delay."""
    deal = int(deal_boxes or 0)
    ordered = int(monthly_boxes_ordered or 0)
    remaining = max(0, deal - ordered)
    if deal <= 0:
        return 100
    return min(100, remaining // 2)


def sync_client_cutoff_statuses(cursor, connection=None):
    """Record pending client sales per client and escalate 3-tier status immediately."""
    ensure_client_tables(cursor, connection)
    cursor.execute(
        """
        SELECT transaction_id, client_name
        FROM tbl_client_transaction
        WHERE COALESCE(transaction_type, 'sale') = 'sale'
          AND transaction_status = 'pending'
        """
    )
    pending_sales = cursor.fetchall()
    if not pending_sales:
        return

    cursor.execute("SELECT client_id, client_name, delayed_payment_count, status FROM tbl_client")
    clients_by_name = {
        (row["client_name"] or "").strip().lower(): row
        for row in cursor.fetchall()
    }
    if not clients_by_name:
        return

    cursor.execute("SELECT transaction_id FROM tbl_client_delay_log")
    logged_tx_ids = {row["transaction_id"] for row in cursor.fetchall()}

    updated = False
    for sale in pending_sales:
        tx_id = sale["transaction_id"]
        if tx_id in logged_tx_ids:
            continue
        client_key = (sale.get("client_name") or "").strip().lower()
        client = clients_by_name.get(client_key)
        if not client:
            continue
        cursor.execute(
            "INSERT IGNORE INTO tbl_client_delay_log (transaction_id, client_id) VALUES (%s, %s)",
            (tx_id, client["client_id"]),
        )
        new_count = int(client["delayed_payment_count"] or 0) + 1
        if new_count >= 3:
            new_status = "cutoff"
        elif new_count == 2:
            new_status = "limited"
        elif new_count == 1:
            new_status = "warning_1"
        else:
            new_status = "active"
        cursor.execute(
            "UPDATE tbl_client SET delayed_payment_count = %s, status = %s WHERE client_id = %s",
            (new_count, new_status, client["client_id"]),
        )
        client["delayed_payment_count"] = new_count
        client["status"] = new_status
        logged_tx_ids.add(tx_id)
        updated = True

    if updated and connection is not None:
        connection.commit()


def get_clients_with_metrics(cursor, connection=None, status_filter=None, search=None):
    """Return clients enriched with contacts, unpaid balance, credit utilization, and monthly deal metrics."""
    sync_client_cutoff_statuses(cursor, connection)

    query = "SELECT * FROM tbl_client WHERE 1=1"
    params = []
    if status_filter in ("active", "warning_1", "limited", "cutoff"):
        query += " AND status = %s"
        params.append(status_filter)
    if search:
        query += " AND client_name LIKE %s"
        params.append(f"%{search}%")
    query += " ORDER BY client_name ASC"
    cursor.execute(query, params)
    clients = cursor.fetchall()

    if not clients:
        return []

    cursor.execute("SELECT * FROM tbl_client_contact ORDER BY contact_id ASC")
    contacts_by_client = {}
    for contact in cursor.fetchall():
        contacts_by_client.setdefault(contact["client_id"], []).append(contact)

    cursor.execute(
        """
        SELECT LOWER(TRIM(client_name)) AS client_key, COALESCE(SUM(transaction_amount), 0) AS unpaid_total
        FROM tbl_client_transaction
        WHERE COALESCE(transaction_type, 'sale') = 'sale'
          AND transaction_status = 'pending'
        GROUP BY LOWER(TRIM(client_name))
        """
    )
    unpaid_by_name = {
        (row["client_key"] or ""): float(row["unpaid_total"] or 0)
        for row in cursor.fetchall()
    }

    cursor.execute(
        """
        SELECT LOWER(TRIM(client_name)) AS client_key,
               COALESCE(SUM(quantity_sold), 0) AS monthly_boxes,
               COALESCE(SUM(transaction_amount), 0) AS monthly_amount
        FROM tbl_client_transaction
        WHERE COALESCE(transaction_type, 'sale') = 'sale'
          AND YEAR(transaction_date) = YEAR(CURDATE())
          AND MONTH(transaction_date) = MONTH(CURDATE())
        GROUP BY LOWER(TRIM(client_name))
        """
    )
    monthly_by_name = {
        (row["client_key"] or ""): {
            "boxes": int(row["monthly_boxes"] or 0),
            "amount": float(row["monthly_amount"] or 0),
        }
        for row in cursor.fetchall()
    }

    for client in clients:
        cid = client["client_id"]
        credit_limit = float(client.get("credit_limit") or 0)
        threshold_pct = int(client.get("warning_threshold_pct") or 80)
        client_key = (client["client_name"] or "").strip().lower()
        unpaid = unpaid_by_name.get(client_key, 0.0)
        utilization_pct = (unpaid / credit_limit * 100.0) if credit_limit > 0 else 0.0
        is_warning = credit_limit > 0 and utilization_pct >= threshold_pct
        is_over_limit = credit_limit > 0 and unpaid > credit_limit

        m_info = monthly_by_name.get(client_key, {"boxes": 0, "amount": 0.0})
        deal_boxes = int(client.get("deal_box_per_month") or 0)
        monthly_boxes = m_info["boxes"]
        avg_box_price = (m_info["amount"] / monthly_boxes) if monthly_boxes > 0 else 0.0

        contacts = contacts_by_client.get(cid, [])
        client["credit_limit"] = credit_limit
        client["warning_threshold_pct"] = threshold_pct
        client["unpaid_balance"] = unpaid
        client["utilization_pct"] = utilization_pct
        client["is_warning"] = is_warning
        client["is_over_limit"] = is_over_limit
        client["monthly_boxes_ordered"] = monthly_boxes
        client["monthly_boxes_remaining"] = max(deal_boxes - monthly_boxes, 0)
        client["limited_max_boxes"] = (
            compute_second_delay_cap(deal_boxes, monthly_boxes)
            if int(client.get("delayed_payment_count") or 0) == 2
            else None
        )
        client["avg_box_price"] = avg_box_price
        client["monthly_deal_total_price"] = deal_boxes * avg_box_price
        client["phones"] = [c for c in contacts if c["contact_type"] == "phone"]
        client["emails"] = [c for c in contacts if c["contact_type"] == "email"]

    return clients


def get_next_outbound_tracking_number(cursor):
    """Return the lowest unused 3-digit outbound tracking number (OD001 to OD999)."""
    used_nums = set()
    cursor.execute(
        "SELECT tracking_number FROM tbl_delivery_log WHERE tracking_number IS NOT NULL AND tracking_number != ''"
    )
    for row in cursor.fetchall():
        raw = str(row["tracking_number"]).strip().upper()
        if raw.startswith("OD"):
            raw = raw[2:]
        if raw.isdigit():
            val = int(raw)
            if 1 <= val <= 999:
                used_nums.add(val)

    cursor.execute(
        "SELECT tracking_number FROM tbl_client_transaction WHERE tracking_number IS NOT NULL AND tracking_number != ''"
    )
    for row in cursor.fetchall():
        raw = str(row["tracking_number"]).strip().upper()
        if raw.startswith("OD"):
            raw = raw[2:]
        if raw.isdigit():
            val = int(raw)
            if 1 <= val <= 999:
                used_nums.add(val)

    for num in range(1, 1000):
        if num not in used_nums:
            return f"OD{num:03d}"
    return "OD999"


def get_next_inbound_tracking_number(cursor):
    """Return the lowest unused 3-digit inbound tracking number (ID001 to ID999)."""
    used_nums = set()
    cursor.execute(
        "SELECT tracking_number FROM tbl_delivery_log WHERE tracking_number IS NOT NULL AND tracking_number != ''"
    )
    for row in cursor.fetchall():
        raw = str(row["tracking_number"]).strip().upper()
        if raw.startswith("ID"):
            raw = raw[2:]
        if raw.isdigit():
            val = int(raw)
            if 1 <= val <= 999:
                used_nums.add(val)

    cursor.execute(
        "SELECT tracking_number FROM tbl_client_transaction WHERE tracking_number IS NOT NULL AND tracking_number != ''"
    )
    for row in cursor.fetchall():
        raw = str(row["tracking_number"]).strip().upper()
        if raw.startswith("ID"):
            raw = raw[2:]
        if raw.isdigit():
            val = int(raw)
            if 1 <= val <= 999:
                used_nums.add(val)

    for num in range(1, 1000):
        if num not in used_nums:
            return f"ID{num:03d}"
    return "ID999"


def ensure_payment_tables(cursor, connection=None):
    """Ensure tbl_company_payment_info and tbl_payment_receipt exist."""
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS tbl_company_payment_info (
            id INT PRIMARY KEY DEFAULT 1,
            bank_name VARCHAR(100) NOT NULL DEFAULT '',
            account_name VARCHAR(150) NOT NULL DEFAULT '',
            account_number VARCHAR(60) NOT NULL DEFAULT '',
            qr_image_path VARCHAR(255) NOT NULL DEFAULT '',
            qr_image_data LONGBLOB NULL,
            qr_image_mime VARCHAR(100) NULL,
            updated_by INT NULL,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
        )
        """
    )
    cursor.execute("SHOW COLUMNS FROM tbl_company_payment_info")
    pay_cols = {
        (row["Field"] if isinstance(row, dict) else row[0])
        for row in cursor.fetchall()
    }
    if "qr_image_data" not in pay_cols:
        cursor.execute("ALTER TABLE tbl_company_payment_info ADD COLUMN qr_image_data LONGBLOB NULL AFTER qr_image_path")
    if "qr_image_mime" not in pay_cols:
        cursor.execute("ALTER TABLE tbl_company_payment_info ADD COLUMN qr_image_mime VARCHAR(100) NULL AFTER qr_image_data")
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS tbl_payment_receipt (
            receipt_id INT AUTO_INCREMENT PRIMARY KEY,
            transaction_id INT NOT NULL,
            payment_date DATE NOT NULL,
            reference_number VARCHAR(100) NOT NULL DEFAULT '',
            amount_paid DECIMAL(12, 2) NOT NULL DEFAULT 0.00,
            payment_method VARCHAR(50) NOT NULL DEFAULT 'Online Transfer',
            receipt_file_path VARCHAR(255) NOT NULL DEFAULT '',
            receipt_file_name VARCHAR(255) NOT NULL DEFAULT '',
            is_verified TINYINT(1) NOT NULL DEFAULT 0,
            uploaded_by INT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    if connection is not None:
        connection.commit()