from datetime import date, datetime, timedelta
import csv
import io

from flask import Response, flash, redirect, render_template, request, session, url_for
from mysql.connector import Error

from app.route_support import *


def register_routes(main):
    def _resolve_choice(select_name, custom_name, label, max_len=100):
        choice = request.form.get(select_name, "").strip()
        value = request.form.get(custom_name, "").strip() if choice == "Other" else choice
        if not value:
            raise ValueError(f"Please provide a valid {label}.")
        if len(value) > max_len:
            raise ValueError(f"{label} must be {max_len} characters or fewer.")
        return value

    @main.route("/transactions")
    @login_required
    def transactions():
        txs = []
        clients = []
        total_sales = 0.0
        total_expenses = 0.0
        pending_payments = 0.0
        total_company_debt = 0.0
        pending_invoices = 0
        sales_count = 0
        purchase_count = 0
        tx_type = request.args.get("type", "").strip().lower()
        status = request.args.get("status", "").strip().lower()
        claim_filter = request.args.get("claim", "").strip().lower()
        search = request.args.get("q", "").strip()
        try:
            with db_cursor() as (connection, cursor):
                ensure_transaction_columns(cursor, connection)
                clients = get_clients_with_metrics(cursor, connection)
                cursor.execute(
                    """
                    SELECT
                        COALESCE(SUM(CASE WHEN COALESCE(transaction_type, 'sale') = 'sale' AND transaction_status = 'completed' THEN transaction_amount ELSE 0 END), 0) AS total_sales,
                        COALESCE(SUM(CASE WHEN transaction_type = 'purchase' AND transaction_status = 'completed' THEN transaction_amount ELSE 0 END), 0) AS total_expenses,
                        COALESCE(SUM(CASE WHEN COALESCE(transaction_type, 'sale') = 'sale' AND transaction_status = 'pending' THEN transaction_amount ELSE 0 END), 0) AS pending_payments,
                        COALESCE(SUM(CASE WHEN transaction_type = 'purchase' AND transaction_status = 'pending' THEN transaction_amount ELSE 0 END), 0) AS total_company_debt,
                        COALESCE(SUM(CASE WHEN COALESCE(transaction_type, 'sale') = 'sale' AND transaction_status = 'pending' THEN 1 ELSE 0 END), 0) AS pending_invoices,
                        COALESCE(SUM(CASE WHEN COALESCE(transaction_type, 'sale') = 'sale' THEN 1 ELSE 0 END), 0) AS sales_count,
                        COALESCE(SUM(CASE WHEN COALESCE(transaction_type, 'sale') = 'purchase' THEN 1 ELSE 0 END), 0) AS purchase_count
                    FROM tbl_client_transaction
                    WHERE MONTH(transaction_date) = MONTH(CURRENT_DATE)
                      AND YEAR(transaction_date) = YEAR(CURRENT_DATE)
                    """
                )
                summary = cursor.fetchone() or {}
                total_sales = float(summary.get("total_sales") or 0)
                total_expenses = float(summary.get("total_expenses") or 0)
                pending_payments = float(summary.get("pending_payments") or 0)
                total_company_debt = float(summary.get("total_company_debt") or 0)
                pending_invoices = int(summary.get("pending_invoices") or 0)
                sales_count = int(summary.get("sales_count") or 0)
                purchase_count = int(summary.get("purchase_count") or 0)

                query = """
                    SELECT t.*, u.employee_name
                    FROM tbl_client_transaction t
                    LEFT JOIN tbl_user u ON t.user_id = u.user_id
                    WHERE 1=1
                """
                params = []
                if tx_type in TRANSACTION_TYPES:
                    query += " AND COALESCE(t.transaction_type, 'sale') = %s"
                    params.append(tx_type)
                if status in TRANSACTION_STATUSES:
                    query += " AND t.transaction_status = %s"
                    params.append(status)
                if claim_filter == "to_claim":
                    query += " AND COALESCE(t.transaction_type, 'sale') = 'sale' AND t.transaction_status = 'pending'"
                elif claim_filter == "debt":
                    query += " AND t.transaction_type = 'purchase' AND t.transaction_status = 'pending'"
                if search:
                    query += " AND (t.client_name LIKE %s OR COALESCE(t.item_description, '') LIKE %s OR COALESCE(u.employee_name, '') LIKE %s)"
                    params.extend([f"%{search}%", f"%{search}%", f"%{search}%"])
                query += " ORDER BY t.transaction_date DESC, t.transaction_id DESC"
                cursor.execute(query, params)
                txs = cursor.fetchall()
                for tx in txs:
                    is_overdue, days_delayed = compute_sale_overdue_info(tx)
                    tx["is_overdue"] = is_overdue
                    tx["days_delayed"] = days_delayed
        except Error:
            flash("Could not load transactions.", "danger")

        net_balance_raw = total_sales - total_expenses
        net_balance = f"{'-' if net_balance_raw < 0 else ''}RM {abs(net_balance_raw):,.2f}"

        return render_template(
            "transactions.html",
            current_month_name=date.today().strftime("%B"),
            transactions=txs,
            clients=clients,
            total_sales=f"{total_sales:,.2f}",
            total_expenses=f"{total_expenses:,.2f}",
            net_balance=net_balance,
            net_balance_raw=net_balance_raw,
            pending_payments=f"{pending_payments:,.2f}",
            total_to_claim=f"{pending_payments:,.2f}",
            total_company_debt=f"{total_company_debt:,.2f}",
            pending_invoices=pending_invoices,
            sales_count=sales_count,
            purchase_count=purchase_count,
            current_type=tx_type,
            current_status=status,
            current_claim=claim_filter,
            current_search=search,
        )

    @main.route("/transactions/add", methods=["POST"])
    @role_required("admin", "manager")
    def transaction_add():
        return save_transaction()

    @main.route("/transactions/edit/<int:transaction_id>", methods=["POST"])
    @role_required("admin", "manager")
    def transaction_edit(transaction_id):
        return save_transaction(transaction_id)

    def save_transaction(transaction_id=None):
        try:
            transaction_type = request.form.get("transaction_type", "sale").strip().lower()
            if transaction_type not in TRANSACTION_TYPES:
                raise ValueError("Please select a valid transaction type.")

            if transaction_type == "sale":
                party_name = request.form.get("client_name", "").strip()
                if not party_name:
                    raise ValueError("Please provide a valid Client Name.")
                if len(party_name) > 100:
                    raise ValueError("Client Name must be 100 characters or fewer.")
                quantity_sold = int_form("quantity_sold", "Quantity sold", minimum=1)
                quantity_value = float(quantity_sold)
                quantity_unit = "boxes"
                item_description = "Finished Oil Boxes"
                unit_cost = None
                amount = decimal_form("transaction_amount", "Transaction Amount", minimum=0)
                status = request.form.get("transaction_status", "completed").strip().lower()
                tx_date = date_form("transaction_date", "Transaction date", required=True)
                due_date = date_form("due_date", "Due date", required=False)
                if due_date and due_date < tx_date:
                    raise ValueError("Due date cannot be earlier than the transaction date.")
                if status not in TRANSACTION_STATUSES:
                    raise ValueError("Please select a valid transaction status.")
                oil_used_kg = quantity_sold * 17.0
                plastic_used_units = quantity_sold * 17
            else:
                party_name = _resolve_choice("supplier_choice", "custom_supplier_name", "Supplier Name", max_len=100)
                item_description = _resolve_choice("item_choice", "custom_item_description", "Item / Description", max_len=100)
                quantity_value = decimal_form("purchase_quantity", "Quantity", minimum=0.01)
                quantity_unit = _resolve_choice("unit_choice", "custom_unit", "Unit", max_len=30)
                raw_unit_cost = request.form.get("unit_cost", "").strip()
                unit_cost = decimal_form("unit_cost", "Unit Cost", minimum=0) if raw_unit_cost else None
                amount = decimal_form("purchase_amount", "Total Amount", minimum=0)
                status = request.form.get("purchase_status", "completed").strip().lower() or "completed"
                if status not in TRANSACTION_STATUSES:
                    raise ValueError("Please select a valid transaction status.")
                tx_date = date_form("purchase_date", "Purchase date", required=True)
                due_date = None
                quantity_sold = 0
                oil_used_kg = 0.0
                plastic_used_units = 0

            with db_cursor() as (connection, cursor):
                ensure_transaction_columns(cursor, connection)
                sync_client_cutoff_statuses(cursor, connection)

                if transaction_type == "sale" and status == "pending":
                    cursor.execute(
                        "SELECT client_id, client_name, credit_limit, status, delayed_payment_count, deal_box_per_month "
                        "FROM tbl_client WHERE LOWER(TRIM(client_name)) = LOWER(TRIM(%s))",
                        (party_name,),
                    )
                    client_record = cursor.fetchone()
                    if client_record:
                        is_admin_override = (
                            session.get("user_role") == "admin"
                            and request.form.get("admin_override") == "1"
                        )
                        delay_count = int(client_record.get("delayed_payment_count") or 0)
                        if (client_record["status"] == "cutoff" or delay_count >= 3) and not is_admin_override:
                            raise ValueError(
                                f"Client '{client_record['client_name']}' is in CUTOFF status (3+ delayed payments). "
                                "Regular users cannot create Pending sales for cutoff clients — use a Completed/cash sale or an Admin override."
                            )
                        if (client_record["status"] == "limited" or delay_count == 2) and not is_admin_override:
                            deal_boxes = int(client_record.get("deal_box_per_month") or 0)
                            if transaction_id:
                                cursor.execute(
                                    """
                                    SELECT COALESCE(SUM(quantity_sold), 0) AS monthly_boxes
                                    FROM tbl_client_transaction
                                    WHERE COALESCE(transaction_type, 'sale') = 'sale'
                                      AND LOWER(TRIM(client_name)) = LOWER(TRIM(%s))
                                      AND YEAR(transaction_date) = %s
                                      AND MONTH(transaction_date) = %s
                                      AND transaction_id != %s
                                    """,
                                    (party_name, tx_date.year, tx_date.month, transaction_id),
                                )
                            else:
                                cursor.execute(
                                    """
                                    SELECT COALESCE(SUM(quantity_sold), 0) AS monthly_boxes
                                    FROM tbl_client_transaction
                                    WHERE COALESCE(transaction_type, 'sale') = 'sale'
                                      AND LOWER(TRIM(client_name)) = LOWER(TRIM(%s))
                                      AND YEAR(transaction_date) = %s
                                      AND MONTH(transaction_date) = %s
                                    """,
                                    (party_name, tx_date.year, tx_date.month),
                                )
                            monthly_ordered = int((cursor.fetchone() or {}).get("monthly_boxes") or 0)
                            max_allowed = compute_second_delay_cap(deal_boxes, monthly_ordered)
                            if quantity_sold > max_allowed:
                                remaining = max(0, deal_boxes - monthly_ordered)
                                raise ValueError(
                                    f"Client '{client_record['client_name']}' is on 2nd-delay limit "
                                    f"(remaining monthly deal: {remaining} boxes, max allowed per Pending sale: {max_allowed} boxes). "
                                    "Use a Completed/cash sale or an Admin override."
                                )
                        credit_limit = float(client_record.get("credit_limit") or 0)
                        if credit_limit > 0:
                            current_unpaid = get_client_unpaid_balance(cursor, party_name)
                            if transaction_id:
                                cursor.execute(
                                    "SELECT transaction_amount, transaction_status, client_name FROM tbl_client_transaction WHERE transaction_id = %s",
                                    (transaction_id,),
                                )
                                existing_tx = cursor.fetchone()
                                if (
                                    existing_tx
                                    and existing_tx["transaction_status"] == "pending"
                                    and (existing_tx["client_name"] or "").strip().lower() == party_name.lower()
                                ):
                                    current_unpaid -= float(existing_tx["transaction_amount"] or 0)
                            if (current_unpaid + float(amount)) > credit_limit and not is_admin_override:
                                raise ValueError(
                                    f"Credit limit exceeded for '{client_record['client_name']}': "
                                    f"Unpaid balance (RM {current_unpaid:,.2f}) + this sale (RM {float(amount):,.2f}) "
                                    f"exceeds credit limit of RM {credit_limit:,.2f}. Admin override required."
                                )

                if transaction_id:
                    cursor.execute(
                        "SELECT transaction_id FROM tbl_client_transaction WHERE transaction_id = %s",
                        (transaction_id,),
                    )
                    if cursor.fetchone() is None:
                        raise ValueError("Transaction record was not found.")

                    cursor.execute(
                        """
                        UPDATE tbl_client_transaction
                        SET transaction_type = %s, client_name = %s, item_description = %s,
                            quantity_sold = %s, quantity_value = %s, quantity_unit = %s,
                            unit_cost = %s, oil_used_kg = %s, plastic_used_units = %s,
                            transaction_amount = %s, transaction_status = %s,
                            transaction_date = %s, due_date = %s
                        WHERE transaction_id = %s
                        """,
                        (
                            transaction_type, party_name, item_description,
                            quantity_sold, quantity_value, quantity_unit,
                            unit_cost, oil_used_kg, plastic_used_units,
                            amount, status, tx_date, due_date, transaction_id,
                        ),
                    )
                    entity_id = transaction_id
                    action = "update"
                    message = "Transaction updated."
                else:
                    if transaction_type == "sale":
                        tracking_num = get_next_outbound_tracking_number(cursor)
                    else:
                        tracking_num = get_next_inbound_tracking_number(cursor)

                    # Start with shipping_status = 'pending' so stock updates once marked Received in Tracking
                    initial_shipping_status = "pending"
                    cursor.execute(
                        """
                        INSERT INTO tbl_client_transaction
                        (user_id, transaction_type, client_name, item_description,
                         quantity_sold, quantity_value, quantity_unit, unit_cost,
                         oil_used_kg, plastic_used_units, transaction_amount,
                         transaction_status, transaction_date, due_date, tracking_number, shipping_status)
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            current_user_id(), transaction_type, party_name, item_description,
                            quantity_sold, quantity_value, quantity_unit, unit_cost,
                            oil_used_kg, plastic_used_units, amount, status, tx_date, due_date,
                            tracking_num, initial_shipping_status,
                        ),
                    )
                    entity_id = cursor.lastrowid
                    action = "create"
                    if transaction_type == "sale":
                        message = f"Client sale recorded (Tracking: {tracking_num}). Please go to the Tracking tab to set delivery date & time."
                    else:
                        message = f"Supplier purchase recorded (Tracking: {tracking_num}). Please go to the Tracking tab to set arrival date & time."

                connection.commit()
                if transaction_type == "sale" and status == "pending":
                    sync_client_cutoff_statuses(cursor, connection)
            log_audit(action, "transaction", entity_id, f"{message} Type: {transaction_type}, Party: {party_name}.")
            flash(message, "success")
            if action == "create":
                flash("Reminder: Go to the Delivery Tracking tab to set the delivery date and time and mark as Received once delivered.", "info")
        except ValueError as exc:
            flash(str(exc), "danger")
        except Error:
            flash("Could not save transaction.", "danger")
        return redirect(url_for("main.transactions"))

    @main.route("/transactions/delete/<int:transaction_id>", methods=["POST"])
    @role_required("admin", "manager")
    def transaction_delete(transaction_id):
        try:
            with db_cursor() as (connection, cursor):
                ensure_transaction_columns(cursor, connection)
                cursor.execute("DELETE FROM tbl_client_transaction WHERE transaction_id = %s", (transaction_id,))
                connection.commit()
                if transaction_type == "sale" and status == "pending":
                    sync_client_cutoff_statuses(cursor, connection)
            log_audit("delete", "transaction", transaction_id, "Deleted transaction.")
            flash("Transaction deleted.", "success")
        except Error:
            flash("Could not delete transaction.", "danger")
        return redirect(url_for("main.transactions"))