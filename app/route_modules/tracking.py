from datetime import date, datetime, timedelta
import csv
import io

from flask import Response, flash, redirect, render_template, request, session, url_for
from mysql.connector import Error

from app.route_support import *


def _parse_datetime_input(raw_val, label):
    val = (raw_val or "").strip()
    if not val:
        return None
    try:
        return datetime.fromisoformat(val)
    except ValueError:
        try:
            return datetime.strptime(val, "%Y-%m-%d")
        except ValueError:
            raise ValueError(f"Invalid date/time format for {label}.")


def _resolve_supplier_material(cursor, supplier_id):
    """Map the selected supplier to its corresponding material_id in tbl_material."""
    cursor.execute("SELECT supplier_name FROM tbl_supplier WHERE supplier_id = %s", (supplier_id,))
    row = cursor.fetchone()
    if not row:
        raise ValueError("Selected supplier was not found.")
    sname = (row["supplier_name"] or "").strip().lower()
    if "box" in sname:
        target_material = "Empty Boxes"
    elif "fgv" in sname or "oil" in sname:
        target_material = "Cooking Oil (Kg)"
    elif "plastic" in sname:
        target_material = "Plastic Packs"
    else:
        raise ValueError(f"No material mapping found for supplier '{row['supplier_name']}'.")

    cursor.execute("SELECT material_id FROM tbl_material WHERE material_name = %s LIMIT 1", (target_material,))
    mat = cursor.fetchone()
    if not mat:
        raise ValueError(f"Material '{target_material}' does not exist in inventory.")
    return mat["material_id"]


def _format_supplier_dropdown_label(supplier_name):
    """Display supplier dropdown with unit suffix: Box supplier - pcs, Oil (FGV) - kg, Plastic packs - pcs."""
    sname = (supplier_name or "").strip().lower()
    if "box" in sname:
        return "Box supplier - pcs"
    if "fgv" in sname or "oil" in sname:
        return "Oil (FGV) - kg"
    if "plastic" in sname:
        return "Plastic packs - pcs"
    return supplier_name


def _apply_outbound_box_materials(cursor, quantity_boxes, multiplier=1):
    """Deduct (multiplier=1) or restore (multiplier=-1) materials for outbound boxes."""
    qty = int(quantity_boxes or 0)
    if qty <= 0:
        return
    oil_used = qty * 17.0
    plastic_used = qty * 17
    boxes_used = qty
    cursor.execute("SELECT material_id FROM tbl_material WHERE material_name = 'Cooking Oil (Kg)'")
    oil = cursor.fetchone()
    if oil:
        apply_material_delta(cursor, oil["material_id"], -oil_used * multiplier)
    cursor.execute("SELECT material_id FROM tbl_material WHERE material_name = 'Empty Boxes'")
    box = cursor.fetchone()
    if box:
        apply_material_delta(cursor, box["material_id"], -boxes_used * multiplier)
    cursor.execute("SELECT material_id FROM tbl_material WHERE material_name = 'Plastic Packs'")
    plastic = cursor.fetchone()
    if plastic:
        apply_material_delta(cursor, plastic["material_id"], -plastic_used * multiplier)


def _apply_inbound_purchase_materials(cursor, item_description, quantity_value, quantity_unit, multiplier=1):
    """Add (multiplier=1) or revert (multiplier=-1) raw material stock for a supplier purchase transaction."""
    qty = float(quantity_value or 0)
    if qty <= 0:
        return
    desc = (item_description or "").strip().lower()
    unit = (quantity_unit or "").strip().lower()

    if "oil" in desc or "fgv" in desc:
        target_material = "Cooking Oil (Kg)"
        delta_qty = qty * 1000.0 if "ton" in unit else qty
    elif "box" in desc:
        target_material = "Empty Boxes"
        delta_qty = qty
    elif "plastic" in desc:
        target_material = "Plastic Packs"
        delta_qty = qty
    else:
        return

    cursor.execute("SELECT material_id FROM tbl_material WHERE material_name = %s LIMIT 1", (target_material,))
    mat = cursor.fetchone()
    if mat:
        apply_material_delta(cursor, mat["material_id"], delta_qty * multiplier)


def register_routes(main):
    @main.route("/tracking")
    @login_required
    def tracking():
        deliveries = []
        materials = []
        suppliers = []
        next_inbound_tracking = "ID001"
        next_outbound_tracking = "OD001"
        existing_tracking_numbers = []
        status = request.args.get("status", "")
        movement_type = request.args.get("movement_type", "")
        search = request.args.get("q", "").strip()
        try:
            with db_cursor() as (connection, cursor):
                ensure_transaction_columns(cursor, connection)
                cursor.execute("SELECT material_id, material_name FROM tbl_material ORDER BY material_name")
                materials = cursor.fetchall()

                cursor.execute("SELECT supplier_id, supplier_name FROM tbl_supplier ORDER BY supplier_name")
                raw_suppliers = cursor.fetchall()
                suppliers = [
                    {
                        "supplier_id": s["supplier_id"],
                        "supplier_name": s["supplier_name"],
                        "display_label": _format_supplier_dropdown_label(s["supplier_name"]),
                    }
                    for s in raw_suppliers
                ]
                next_inbound_tracking = get_next_inbound_tracking_number(cursor)
                next_outbound_tracking = get_next_outbound_tracking_number(cursor)
                cursor.execute("SELECT DISTINCT tracking_number FROM tbl_delivery_log WHERE tracking_number IS NOT NULL AND tracking_number != ''")
                existing_set = {str(r["tracking_number"]).strip().upper() for r in cursor.fetchall()}
                cursor.execute("SELECT DISTINCT tracking_number FROM tbl_client_transaction WHERE tracking_number IS NOT NULL AND tracking_number != ''")
                existing_set.update(str(r["tracking_number"]).strip().upper() for r in cursor.fetchall())
                existing_tracking_numbers = sorted(existing_set)

                # Fetch Inbound Deliveries & Inbound Supplier Purchase Transactions
                if movement_type in ["", "inbound"]:
                    query = """
                        SELECT d.delivery_id as id, 'inbound' as movement_type, m.material_name, s.supplier_name as party_name, u.employee_name,
                               d.tracking_number, d.quantity_delivered as quantity, NULL as quantity_unit,
                               d.expected_arrival as expected_date, d.actual_arrival as actual_date, d.shipping_status as status,
                               d.supplier_id, d.material_id, FALSE as is_transaction
                        FROM tbl_delivery_log d
                        LEFT JOIN tbl_material m ON d.material_id = m.material_id
                        LEFT JOIN tbl_supplier s ON d.supplier_id = s.supplier_id
                        LEFT JOIN tbl_user u ON d.user_id = u.user_id
                        WHERE d.movement_type = 'inbound'
                    """
                    params = []
                    if status in SHIPPING_STATUSES:
                        query += " AND d.shipping_status = %s"
                        params.append(status)
                    if search:
                        query += " AND (s.supplier_name LIKE %s OR m.material_name LIKE %s OR d.tracking_number LIKE %s)"
                        params.extend([f"%{search}%", f"%{search}%", f"%{search}%"])
                    cursor.execute(query, params)
                    deliveries.extend(cursor.fetchall())

                    query_purchase_tx = """
                        SELECT t.transaction_id as id, 'inbound' as movement_type,
                               COALESCE(t.item_description, 'Supplier Material') as material_name,
                               t.client_name as party_name, u.employee_name,
                               t.tracking_number as tracking_number,
                               COALESCE(t.quantity_value, t.quantity_sold) as quantity,
                               t.quantity_unit as quantity_unit,
                               COALESCE(t.delivery_expected_at, t.transaction_date) as expected_date,
                               COALESCE(t.delivery_actual_at, CASE WHEN COALESCE(t.shipping_status, 'pending') = 'received' THEN t.transaction_date ELSE NULL END) as actual_date,
                               COALESCE(t.shipping_status, 'pending') as status,
                               NULL as supplier_id, NULL as material_id, TRUE as is_transaction
                        FROM tbl_client_transaction t
                        LEFT JOIN tbl_user u ON t.user_id = u.user_id
                        WHERE COALESCE(t.transaction_type, 'sale') = 'purchase'
                          AND COALESCE(t.hide_from_tracking, 0) = 0
                    """
                    params_ptx = []
                    if status in SHIPPING_STATUSES:
                        query_purchase_tx += " AND COALESCE(t.shipping_status, 'pending') = %s"
                        params_ptx.append(status)
                    if search:
                        query_purchase_tx += " AND (t.client_name LIKE %s OR COALESCE(t.item_description, '') LIKE %s OR COALESCE(t.tracking_number, '') LIKE %s)"
                        params_ptx.extend([f"%{search}%", f"%{search}%", f"%{search}%"])
                    cursor.execute(query_purchase_tx, params_ptx)
                    deliveries.extend(cursor.fetchall())

                # Fetch Outbound Client Transactions & Outbound Delivery Logs
                if movement_type in ["", "outbound"]:
                    query_log = """
                        SELECT d.delivery_id as id, 'outbound' as movement_type, 'Complete product' as material_name, d.client_name as party_name, u.employee_name,
                               d.tracking_number, d.quantity_delivered as quantity, 'boxes' as quantity_unit,
                               d.expected_arrival as expected_date, d.actual_arrival as actual_date, d.shipping_status as status,
                               NULL as supplier_id, NULL as material_id, FALSE as is_transaction
                        FROM tbl_delivery_log d
                        LEFT JOIN tbl_user u ON d.user_id = u.user_id
                        WHERE d.movement_type = 'outbound'
                    """
                    params_log = []
                    if status in SHIPPING_STATUSES:
                        query_log += " AND d.shipping_status = %s"
                        params_log.append(status)
                    if search:
                        query_log += " AND (d.client_name LIKE %s OR d.tracking_number LIKE %s)"
                        params_log.extend([f"%{search}%", f"%{search}%"])
                    cursor.execute(query_log, params_log)
                    deliveries.extend(cursor.fetchall())

                    query_tx = """
                        SELECT t.transaction_id as id, 'outbound' as movement_type, 'Complete product' as material_name, t.client_name as party_name, u.employee_name,
                               t.tracking_number as tracking_number, t.quantity_sold as quantity, 'boxes' as quantity_unit,
                               COALESCE(t.delivery_expected_at, t.transaction_date) as expected_date,
                               COALESCE(t.delivery_actual_at, CASE WHEN COALESCE(t.shipping_status, 'pending') = 'received' THEN t.transaction_date ELSE NULL END) as actual_date,
                               COALESCE(t.shipping_status, 'pending') as status,
                               NULL as supplier_id, NULL as material_id, TRUE as is_transaction
                        FROM tbl_client_transaction t
                        LEFT JOIN tbl_user u ON t.user_id = u.user_id
                        WHERE COALESCE(t.transaction_type, 'sale') = 'sale'
                          AND COALESCE(t.hide_from_tracking, 0) = 0
                    """
                    params_tx = []
                    if status in SHIPPING_STATUSES:
                        query_tx += " AND COALESCE(t.shipping_status, 'pending') = %s"
                        params_tx.append(status)

                    if search:
                        query_tx += " AND (t.client_name LIKE %s OR COALESCE(t.tracking_number, '') LIKE %s)"
                        params_tx.extend([f"%{search}%", f"%{search}%"])
                    cursor.execute(query_tx, params_tx)
                    deliveries.extend(cursor.fetchall())

                def get_sort_key(x):
                    val = x['expected_date']
                    if val is None:
                        return datetime.min
                    if isinstance(val, date) and not isinstance(val, datetime):
                        return datetime.combine(val, datetime.min.time())
                    return val
                deliveries.sort(key=get_sort_key, reverse=True)

        except Error:
            flash("Could not load delivery tracking.", "danger")

        return render_template(
            "tracking.html",
            deliveries=deliveries,
            materials=materials,
            suppliers=suppliers,
            next_inbound_tracking=next_inbound_tracking,
            next_outbound_tracking=next_outbound_tracking,
            existing_tracking_numbers=existing_tracking_numbers,
            current_status=status,
            current_movement_type=movement_type,
            current_search=search,
        )

    @main.route("/tracking/add", methods=["POST"])
    @role_required("admin", "manager")
    def tracking_add():
        try:
            supplier_id = int_form("supplier_id", "Supplier")
            tracking_number = request.form.get("tracking_number", "").strip().upper()
            if not tracking_number:
                raise ValueError("Tracking Number is required.")
            quantity_delivered = int_form("quantity_delivered", "Quantity")
            expected_arrival = _parse_datetime_input(request.form.get("expected_arrival"), "Expected Arrival")
            actual_arrival = _parse_datetime_input(request.form.get("actual_arrival"), "Actual Arrival")
            status = request.form.get("shipping_status", "pending")

            if status not in SHIPPING_STATUSES:
                raise ValueError("Invalid shipping status.")

            if status == "received" and not actual_arrival:
                actual_arrival = datetime.now()

            with db_cursor() as (connection, cursor):
                ensure_transaction_columns(cursor, connection)
                material_id = _resolve_supplier_material(cursor, supplier_id)
                cursor.execute(
                    "SELECT 1 FROM tbl_delivery_log WHERE UPPER(TRIM(tracking_number)) = %s LIMIT 1",
                    (tracking_number,),
                )
                if cursor.fetchone():
                    raise ValueError(f"Tracking number '{tracking_number}' already exists. Please use an unused tracking number.")
                cursor.execute(
                    "SELECT 1 FROM tbl_client_transaction WHERE UPPER(TRIM(tracking_number)) = %s LIMIT 1",
                    (tracking_number,),
                )
                if cursor.fetchone():
                    raise ValueError(f"Tracking number '{tracking_number}' already exists. Please use an unused tracking number.")

                cursor.execute(
                    """
                    INSERT INTO tbl_delivery_log (
                        supplier_id, material_id, user_id, tracking_number,
                        quantity_delivered, expected_arrival, actual_arrival, shipping_status, movement_type
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'inbound')
                    """,
                    (supplier_id, material_id, current_user_id(), tracking_number,
                     quantity_delivered, expected_arrival, actual_arrival, status)
                )
                delivery_id = cursor.lastrowid

                if status == "received":
                    apply_material_delta(cursor, material_id, quantity_delivered)

                connection.commit()

            log_audit("create", "delivery_log", delivery_id, "Added new inbound delivery tracking.")
            flash("Inbound delivery tracking added successfully.", "success")
        except ValueError as exc:
            flash(str(exc), "danger")
        except Error:
            flash("Could not add delivery tracking.", "danger")
        return redirect(url_for("main.tracking"))

    @main.route("/tracking/add-outbound", methods=["POST"])
    @role_required("admin", "manager")
    def tracking_add_outbound():
        """Add a new outbound delivery record with scheduled delivery date/time."""
        try:
            client_name = request.form.get("client_name", "").strip()
            tracking_number = request.form.get("tracking_number", "").strip().upper()
            if not tracking_number:
                raise ValueError("Tracking Number is required.")
            quantity_delivered = int_form("quantity_delivered", "Quantity")
            expected_arrival = _parse_datetime_input(request.form.get("delivered_at"), "Time Should Be Delivered")
            actual_arrival = _parse_datetime_input(request.form.get("actual_arrival"), "Actual Arrival")
            status = request.form.get("shipping_status", "").strip().lower()

            if not client_name:
                raise ValueError("Client name is required.")

            now = datetime.now()
            if status in SHIPPING_STATUSES:
                shipping_status = status
            elif expected_arrival and now >= expected_arrival:
                shipping_status = "delayed"
            else:
                shipping_status = "pending"

            if shipping_status == "received" and actual_arrival is None:
                actual_arrival = now

            with db_cursor() as (connection, cursor):
                ensure_transaction_columns(cursor, connection)
                cursor.execute(
                    "SELECT 1 FROM tbl_delivery_log WHERE UPPER(TRIM(tracking_number)) = %s LIMIT 1",
                    (tracking_number,),
                )
                if cursor.fetchone():
                    raise ValueError(f"Tracking number '{tracking_number}' already exists. Please use an unused tracking number.")
                cursor.execute(
                    "SELECT 1 FROM tbl_client_transaction WHERE UPPER(TRIM(tracking_number)) = %s LIMIT 1",
                    (tracking_number,),
                )
                if cursor.fetchone():
                    raise ValueError(f"Tracking number '{tracking_number}' already exists. Please use an unused tracking number.")

                cursor.execute(
                    """
                    INSERT INTO tbl_delivery_log (
                        user_id, tracking_number, quantity_delivered,
                        expected_arrival, actual_arrival, shipping_status,
                        movement_type, client_name
                    ) VALUES (%s, %s, %s, %s, %s, %s, 'outbound', %s)
                    """,
                    (current_user_id(), tracking_number, quantity_delivered,
                     expected_arrival, actual_arrival, shipping_status, client_name)
                )
                delivery_id = cursor.lastrowid
                if shipping_status == "received":
                    _apply_outbound_box_materials(cursor, quantity_delivered, 1)
                connection.commit()

            log_audit("create", "delivery_log", delivery_id, f"Added outbound delivery for {client_name}.")
            flash("Outbound delivery tracking added successfully.", "success")
        except ValueError as exc:
            flash(str(exc), "danger")
        except Error:
            flash("Could not add outbound delivery tracking.", "danger")
        return redirect(url_for("main.tracking"))

    @main.route("/tracking/edit/<int:delivery_id>", methods=["POST"])
    @role_required("admin", "manager")
    def tracking_edit(delivery_id):
        try:
            movement_type_field = request.form.get("movement_type", "inbound")
            tracking_number = request.form.get("tracking_number", "").strip().upper()
            if not tracking_number:
                raise ValueError("Tracking Number is required.")
            quantity_delivered = int_form("quantity_delivered", "Quantity")
            new_status = request.form.get("shipping_status", "pending")

            if new_status not in SHIPPING_STATUSES:
                raise ValueError("Invalid shipping status.")

            with db_cursor() as (connection, cursor):
                ensure_transaction_columns(cursor, connection)
                cursor.execute(
                    "SELECT material_id, quantity_delivered, shipping_status, movement_type FROM tbl_delivery_log WHERE delivery_id = %s",
                    (delivery_id,)
                )
                old_record = cursor.fetchone()
                if not old_record:
                    raise ValueError("Delivery record not found.")

                cursor.execute(
                    "SELECT 1 FROM tbl_delivery_log WHERE UPPER(TRIM(tracking_number)) = %s AND delivery_id != %s LIMIT 1",
                    (tracking_number, delivery_id),
                )
                if cursor.fetchone():
                    raise ValueError(f"Tracking number '{tracking_number}' already exists.")
                cursor.execute(
                    "SELECT 1 FROM tbl_client_transaction WHERE UPPER(TRIM(tracking_number)) = %s LIMIT 1",
                    (tracking_number,),
                )
                if cursor.fetchone():
                    raise ValueError(f"Tracking number '{tracking_number}' already exists.")

                if movement_type_field == "inbound":
                    supplier_id = int_form("supplier_id", "Supplier")
                    material_id = _resolve_supplier_material(cursor, supplier_id)
                    expected_arrival = _parse_datetime_input(request.form.get("expected_arrival"), "Expected Arrival")
                    actual_arrival = _parse_datetime_input(request.form.get("actual_arrival"), "Actual Arrival")

                    if new_status == "received" and not actual_arrival:
                        actual_arrival = datetime.now()

                    if old_record["shipping_status"] == "received" and old_record["material_id"]:
                        apply_material_delta(cursor, old_record["material_id"], -old_record["quantity_delivered"])

                    cursor.execute(
                        """
                        UPDATE tbl_delivery_log
                        SET supplier_id = %s, material_id = %s, tracking_number = %s,
                            quantity_delivered = %s, expected_arrival = %s, actual_arrival = %s,
                            shipping_status = %s, movement_type = 'inbound'
                        WHERE delivery_id = %s
                        """,
                        (supplier_id, material_id, tracking_number, quantity_delivered,
                         expected_arrival, actual_arrival, new_status, delivery_id)
                    )

                    if new_status == "received":
                        apply_material_delta(cursor, material_id, quantity_delivered)
                else:
                    client_name = request.form.get("client_name", "").strip()
                    if not client_name:
                        raise ValueError("Client name is required.")
                    expected_arrival = _parse_datetime_input(request.form.get("delivered_at"), "Time Should Be Delivered")
                    actual_arrival = _parse_datetime_input(request.form.get("actual_arrival"), "Actual Arrival")

                    if new_status == "received" and actual_arrival is None:
                        actual_arrival = datetime.now()

                    if old_record["shipping_status"] == "received":
                        _apply_outbound_box_materials(cursor, old_record["quantity_delivered"], -1)

                    cursor.execute(
                        """
                        UPDATE tbl_delivery_log
                        SET client_name = %s, tracking_number = %s,
                            quantity_delivered = %s, expected_arrival = %s, actual_arrival = %s,
                            shipping_status = %s, movement_type = 'outbound'
                        WHERE delivery_id = %s
                        """,
                        (client_name, tracking_number, quantity_delivered,
                         expected_arrival, actual_arrival, new_status, delivery_id)
                    )

                    if new_status == "received":
                        _apply_outbound_box_materials(cursor, quantity_delivered, 1)

                connection.commit()

            log_audit("update", "delivery_log", delivery_id, "Updated delivery tracking.")
            flash("Delivery tracking updated.", "success")
        except ValueError as exc:
            flash(str(exc), "danger")
        except Error:
            flash("Could not update delivery tracking.", "danger")
        return redirect(url_for("main.tracking"))

    @main.route("/tracking/edit-transaction/<int:transaction_id>", methods=["POST"])
    @role_required("admin", "manager")
    def tracking_edit_transaction(transaction_id):
        try:
            tracking_number = request.form.get("tracking_number", "").strip().upper()
            if not tracking_number:
                raise ValueError("Tracking Number is required.")
            new_status = request.form.get("shipping_status", "pending").strip().lower()
            if new_status not in SHIPPING_STATUSES:
                raise ValueError("Invalid shipping status.")

            with db_cursor() as (connection, cursor):
                ensure_transaction_columns(cursor, connection)
                cursor.execute(
                    """
                    SELECT transaction_id, COALESCE(transaction_type, 'sale') AS transaction_type,
                           client_name, item_description, quantity_sold, quantity_value, quantity_unit,
                           COALESCE(shipping_status, 'pending') AS old_status
                    FROM tbl_client_transaction
                    WHERE transaction_id = %s
                    """,
                    (transaction_id,),
                )
                old_tx = cursor.fetchone()
                if old_tx is None:
                    raise ValueError("Transaction tracking record not found.")

                cursor.execute(
                    "SELECT 1 FROM tbl_client_transaction WHERE UPPER(TRIM(tracking_number)) = %s AND transaction_id != %s LIMIT 1",
                    (tracking_number, transaction_id),
                )
                if cursor.fetchone():
                    raise ValueError(f"Tracking number '{tracking_number}' already exists. Please use a unique tracking number.")
                cursor.execute(
                    "SELECT 1 FROM tbl_delivery_log WHERE UPPER(TRIM(tracking_number)) = %s LIMIT 1",
                    (tracking_number,),
                )
                if cursor.fetchone():
                    raise ValueError(f"Tracking number '{tracking_number}' already exists. Please use a unique tracking number.")

                tx_type = old_tx["transaction_type"]
                if tx_type == "purchase":
                    party_name = request.form.get("supplier_name_tx", "").strip() or old_tx["client_name"]
                    expected_arrival = _parse_datetime_input(request.form.get("expected_arrival"), "Expected Arrival")
                    actual_arrival = _parse_datetime_input(request.form.get("actual_arrival"), "Actual Arrival")
                else:
                    party_name = request.form.get("client_name", "").strip()
                    if not party_name:
                        raise ValueError("Client name is required.")
                    expected_arrival = _parse_datetime_input(request.form.get("delivered_at"), "Time Should Be Delivered")
                    actual_arrival = _parse_datetime_input(request.form.get("actual_arrival"), "Actual Arrival")

                if new_status == "received" and actual_arrival is None:
                    actual_arrival = datetime.now()

                if old_tx["old_status"] == "received":
                    if tx_type == "purchase":
                        _apply_inbound_purchase_materials(
                            cursor, old_tx["item_description"], old_tx["quantity_value"], old_tx["quantity_unit"], -1
                        )
                    else:
                        _apply_outbound_box_materials(cursor, old_tx["quantity_sold"], -1)

                cursor.execute(
                    """
                    UPDATE tbl_client_transaction
                    SET client_name = %s, tracking_number = %s,
                        delivery_expected_at = %s, delivery_actual_at = %s,
                        shipping_status = %s
                    WHERE transaction_id = %s
                    """,
                    (
                        party_name, tracking_number,
                        expected_arrival, actual_arrival,
                        new_status, transaction_id,
                    ),
                )

                if new_status == "received":
                    if tx_type == "purchase":
                        _apply_inbound_purchase_materials(
                            cursor, old_tx["item_description"], old_tx["quantity_value"], old_tx["quantity_unit"], 1
                        )
                    else:
                        _apply_outbound_box_materials(cursor, old_tx["quantity_sold"], 1)

                connection.commit()

            log_audit("update", "transaction_tracking", transaction_id, f"Updated {tx_type} tracking for {party_name}.")
            flash("Delivery tracking updated.", "success")
        except ValueError as exc:
            flash(str(exc), "danger")
        except Error:
            flash("Could not update delivery tracking.", "danger")
        return redirect(url_for("main.tracking"))

    @main.route("/tracking/delete/<int:delivery_id>", methods=["POST"])
    @role_required("admin", "manager")
    def tracking_delete(delivery_id):
        try:
            with db_cursor() as (connection, cursor):
                cursor.execute(
                    "SELECT movement_type, material_id, quantity_delivered, shipping_status FROM tbl_delivery_log WHERE delivery_id = %s",
                    (delivery_id,)
                )
                old_record = cursor.fetchone()
                if not old_record:
                    raise ValueError("Delivery record not found.")

                if old_record["shipping_status"] == "received":
                    if old_record["movement_type"] == "outbound":
                        _apply_outbound_box_materials(cursor, old_record["quantity_delivered"], -1)
                    elif old_record["material_id"]:
                        apply_material_delta(cursor, old_record["material_id"], -old_record["quantity_delivered"])

                cursor.execute("DELETE FROM tbl_delivery_log WHERE delivery_id = %s", (delivery_id,))
                connection.commit()

            log_audit("delete", "delivery_log", delivery_id, "Deleted delivery tracking record.")
            flash("Delivery tracking record deleted.", "success")
        except ValueError as exc:
            flash(str(exc), "danger")
        except Error:
            flash("Could not delete delivery tracking record.", "danger")
        return redirect(url_for("main.tracking"))

    @main.route("/tracking/delete-all", methods=["POST"])
    @role_required("admin", "manager")
    def tracking_delete_all():
        try:
            with db_cursor() as (connection, cursor):
                ensure_transaction_columns(cursor, connection)
                cursor.execute("DELETE FROM tbl_delivery_log")
                deleted_logs = cursor.rowcount
                cursor.execute(
                    "UPDATE tbl_client_transaction SET hide_from_tracking = 1"
                )
                hidden_txs = cursor.rowcount
                connection.commit()
            log_audit(
                "delete_all",
                "delivery_log",
                None,
                f"Deleted {deleted_logs} delivery log records and hid {hidden_txs} transactions from tracking.",
            )
            flash(
                f"Cleared {deleted_logs} delivery log record(s) and {hidden_txs} transaction(s) from Tracking.",
                "success",
            )
        except Error:
            flash("Could not delete delivery tracking records.", "danger")
        return redirect(url_for("main.tracking"))