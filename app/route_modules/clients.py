from flask import flash, redirect, render_template, request, url_for
from mysql.connector import Error

from app.route_support import *


def _parse_contacts():
    """Parse phone and email lists with optional labels from form submission."""
    contacts = []
    phone_values = request.form.getlist("phone_values[]")
    phone_labels = request.form.getlist("phone_labels[]")
    for idx, val in enumerate(phone_values):
        cleaned = val.strip()
        if cleaned:
            label = phone_labels[idx].strip() if idx < len(phone_labels) else ""
            if len(cleaned) > 150:
                raise ValueError("Phone number must be 150 characters or fewer.")
            contacts.append(("phone", cleaned, label[:50]))

    email_values = request.form.getlist("email_values[]")
    email_labels = request.form.getlist("email_labels[]")
    for idx, val in enumerate(email_values):
        cleaned = val.strip()
        if cleaned:
            if not is_valid_email(cleaned):
                raise ValueError(f"Invalid email address: {cleaned}")
            label = email_labels[idx].strip() if idx < len(email_labels) else ""
            contacts.append(("email", cleaned, label[:50]))

    return contacts


def _save_client_contacts(cursor, client_id, contacts):
    cursor.execute("DELETE FROM tbl_client_contact WHERE client_id = %s", (client_id,))
    for contact_type, contact_value, contact_label in contacts:
        cursor.execute(
            """
            INSERT INTO tbl_client_contact (client_id, contact_type, contact_value, contact_label)
            VALUES (%s, %s, %s, %s)
            """,
            (client_id, contact_type, contact_value, contact_label),
        )


def register_routes(main):
    @main.route("/clients")
    @login_required
    def clients():
        tab = request.args.get("tab", "all").strip().lower()
        if tab not in ("all", "cutoff", "suppliers"):
            tab = "all"
        search = request.args.get("q", "").strip()

        all_clients = []
        displayed_clients = []
        suppliers = []
        cutoff_count = 0
        warning_count = 0
        total_unpaid = 0.0

        try:
            with db_cursor() as (connection, cursor):
                full_clients = get_clients_with_metrics(cursor, connection)
                suppliers = get_suppliers_with_contacts(cursor, connection, search=search or None)
                cutoff_count = sum(1 for c in full_clients if c["status"] == "cutoff")
                warning_count = sum(
                    1
                    for c in full_clients
                    if c["is_warning"]
                    or c.get("status") in ("warning_1", "limited")
                    or int(c.get("delayed_payment_count") or 0) in (1, 2)
                )
                total_unpaid = sum(c["unpaid_balance"] for c in full_clients)
                all_clients = full_clients
                if search:
                    s_low = search.lower()
                    filtered_clients = [c for c in full_clients if s_low in (c.get("client_name") or "").lower()]
                else:
                    filtered_clients = full_clients
                if tab == "cutoff":
                    displayed_clients = [c for c in filtered_clients if c["status"] == "cutoff"]
                else:
                    displayed_clients = filtered_clients
        except Error:
            flash("Could not load clients.", "danger")

        return render_template(
            "clients.html",
            clients=displayed_clients,
            suppliers=suppliers,
            total_clients=len(all_clients),
            cutoff_count=cutoff_count,
            warning_count=warning_count,
            total_unpaid=f"{total_unpaid:,.2f}",
            current_tab=tab,
            current_search=search,
        )

    @main.route("/clients/add", methods=["POST"])
    @role_required("admin", "manager")
    def client_add():
        try:
            client_name = request.form.get("client_name", "").strip()
            if not client_name:
                raise ValueError("Client/Buyer Name is required.")
            if len(client_name) > 100:
                raise ValueError("Client/Buyer Name must be 100 characters or fewer.")

            credit_limit = decimal_form("credit_limit", "Credit Limit Amount (RM)", minimum=0)
            threshold_pct = int_form("warning_threshold_pct", "Limit Warning Threshold (%)", minimum=1)
            if threshold_pct > 100:
                raise ValueError("Limit Warning Threshold (%) cannot exceed 100.")
            deal_box_per_month = int_form("deal_box_per_month", "Deal Box Per Month", minimum=0)

            contacts = _parse_contacts()

            with db_cursor() as (connection, cursor):
                ensure_client_tables(cursor, connection)
                cursor.execute(
                    "SELECT client_id FROM tbl_client WHERE LOWER(TRIM(client_name)) = LOWER(TRIM(%s))",
                    (client_name,),
                )
                if cursor.fetchone():
                    raise ValueError(f"A client named '{client_name}' already exists.")

                cursor.execute(
                    """
                    INSERT INTO tbl_client (client_name, credit_limit, warning_threshold_pct, deal_box_per_month)
                    VALUES (%s, %s, %s, %s)
                    """,
                    (client_name, credit_limit, threshold_pct, deal_box_per_month),
                )
                client_id = cursor.lastrowid
                _save_client_contacts(cursor, client_id, contacts)
                connection.commit()

            log_audit("create", "client", client_id, f"Created client {client_name}")
            flash(f"Client '{client_name}' added.", "success")
        except (ValueError, Error) as exc:
            flash(str(exc), "danger")
        return redirect(url_for("main.clients"))

    @main.route("/clients/edit/<int:client_id>", methods=["POST"])
    @role_required("admin", "manager")
    def client_edit(client_id):
        try:
            client_name = request.form.get("client_name", "").strip()
            if not client_name:
                raise ValueError("Client/Buyer Name is required.")
            if len(client_name) > 100:
                raise ValueError("Client/Buyer Name must be 100 characters or fewer.")

            credit_limit = decimal_form("credit_limit", "Credit Limit Amount (RM)", minimum=0)
            threshold_pct = int_form("warning_threshold_pct", "Limit Warning Threshold (%)", minimum=1)
            if threshold_pct > 100:
                raise ValueError("Limit Warning Threshold (%) cannot exceed 100.")
            deal_box_per_month = int_form("deal_box_per_month", "Deal Box Per Month", minimum=0)

            contacts = _parse_contacts()

            with db_cursor() as (connection, cursor):
                ensure_client_tables(cursor, connection)
                cursor.execute("SELECT client_id FROM tbl_client WHERE client_id = %s", (client_id,))
                if not cursor.fetchone():
                    raise ValueError("Client record not found.")

                cursor.execute(
                    """
                    UPDATE tbl_client
                    SET client_name = %s, credit_limit = %s, warning_threshold_pct = %s, deal_box_per_month = %s
                    WHERE client_id = %s
                    """,
                    (client_name, credit_limit, threshold_pct, deal_box_per_month, client_id),
                )
                _save_client_contacts(cursor, client_id, contacts)
                connection.commit()

            log_audit("update", "client", client_id, f"Updated client {client_name}")
            flash(f"Client '{client_name}' updated.", "success")
        except (ValueError, Error) as exc:
            flash(str(exc), "danger")
        return redirect(url_for("main.clients"))

    @main.route("/clients/lift-cutoff/<int:client_id>", methods=["POST"])
    @role_required("admin")
    def client_lift_cutoff(client_id):
        try:
            with db_cursor() as (connection, cursor):
                ensure_client_tables(cursor, connection)
                cursor.execute("SELECT client_name, status FROM tbl_client WHERE client_id = %s", (client_id,))
                client = cursor.fetchone()
                if not client:
                    raise ValueError("Client record not found.")

                cursor.execute(
                    """
                    UPDATE tbl_client
                    SET status = 'active', delayed_payment_count = 0, cutoff_lifted_at = NOW()
                    WHERE client_id = %s
                    """,
                    (client_id,),
                )
                connection.commit()

            log_audit("lift_cutoff", "client", client_id, f"Lifted cutoff for {client['client_name']}")
            flash(f"Cutoff lifted and '{client['client_name']}' reactivated.", "success")
        except (ValueError, Error) as exc:
            flash(str(exc), "danger")
        return redirect(url_for("main.clients", tab=request.form.get("tab", "cutoff")))

    @main.route("/clients/delete/<int:client_id>", methods=["POST"])
    @role_required("admin", "manager")
    def client_delete(client_id):
        try:
            with db_cursor() as (connection, cursor):
                ensure_client_tables(cursor, connection)
                cursor.execute("SELECT client_name FROM tbl_client WHERE client_id = %s", (client_id,))
                client = cursor.fetchone()
                if not client:
                    raise ValueError("Client record not found.")
                cursor.execute("DELETE FROM tbl_client WHERE client_id = %s", (client_id,))
                connection.commit()

            log_audit("delete", "client", client_id, f"Deleted client {client['client_name']}")
            flash(f"Client '{client['client_name']}' deleted.", "success")
        except (ValueError, Error) as exc:
            flash(str(exc), "danger")
        return redirect(url_for("main.clients", tab=request.form.get("tab", "all")))


    @main.route("/suppliers/add", methods=["POST"])
    @role_required("admin", "manager")
    def supplier_add():
        try:
            supplier_name = request.form.get("supplier_name", "").strip()
            if not supplier_name:
                raise ValueError("Supplier Name is required.")
            if len(supplier_name) > 100:
                raise ValueError("Supplier Name must be 100 characters or fewer.")

            contact_phone = request.form.get("contact_phone", "").strip() or None
            if contact_phone and len(contact_phone) > 50:
                raise ValueError("Phone Number must be 50 characters or fewer.")

            contact_email = request.form.get("contact_email", "").strip() or None
            if contact_email:
                if len(contact_email) > 150:
                    raise ValueError("Email Address must be 150 characters or fewer.")
                if not is_valid_email(contact_email):
                    raise ValueError("Please provide a valid Email Address.")

            with db_cursor() as (connection, cursor):
                ensure_supplier_columns(cursor, connection)
                cursor.execute(
                    "SELECT supplier_id FROM tbl_supplier WHERE LOWER(TRIM(supplier_name)) = LOWER(TRIM(%s))",
                    (supplier_name,),
                )
                if cursor.fetchone():
                    raise ValueError(f"A supplier named '{supplier_name}' already exists.")

                cursor.execute(
                    "INSERT INTO tbl_supplier (supplier_name, contact_phone, contact_email) VALUES (%s, %s, %s)",
                    (supplier_name, contact_phone, contact_email),
                )
                supplier_id = cursor.lastrowid
                connection.commit()

            log_audit("create", "supplier", supplier_id, f"Created supplier {supplier_name}")
            flash(f"Supplier '{supplier_name}' added.", "success")
        except (ValueError, Error) as exc:
            flash(str(exc), "danger")
        return redirect(url_for("main.clients", tab="suppliers"))

    @main.route("/suppliers/edit/<int:supplier_id>", methods=["POST"])
    @role_required("admin", "manager")
    def supplier_edit(supplier_id):
        try:
            supplier_name = request.form.get("supplier_name", "").strip()
            if not supplier_name:
                raise ValueError("Supplier Name is required.")
            if len(supplier_name) > 100:
                raise ValueError("Supplier Name must be 100 characters or fewer.")

            contact_phone = request.form.get("contact_phone", "").strip() or None
            if contact_phone and len(contact_phone) > 50:
                raise ValueError("Phone Number must be 50 characters or fewer.")

            contact_email = request.form.get("contact_email", "").strip() or None
            if contact_email:
                if len(contact_email) > 150:
                    raise ValueError("Email Address must be 150 characters or fewer.")
                if not is_valid_email(contact_email):
                    raise ValueError("Please provide a valid Email Address.")

            with db_cursor() as (connection, cursor):
                ensure_supplier_columns(cursor, connection)
                cursor.execute("SELECT supplier_id FROM tbl_supplier WHERE supplier_id = %s", (supplier_id,))
                if not cursor.fetchone():
                    raise ValueError("Supplier record not found.")

                cursor.execute(
                    """
                    UPDATE tbl_supplier
                    SET supplier_name = %s, contact_phone = %s, contact_email = %s
                    WHERE supplier_id = %s
                    """,
                    (supplier_name, contact_phone, contact_email, supplier_id),
                )
                connection.commit()

            log_audit("update", "supplier", supplier_id, f"Updated supplier {supplier_name}")
            flash(f"Supplier '{supplier_name}' updated.", "success")
        except (ValueError, Error) as exc:
            flash(str(exc), "danger")
        return redirect(url_for("main.clients", tab="suppliers"))

    @main.route("/suppliers/delete/<int:supplier_id>", methods=["POST"])
    @role_required("admin", "manager")
    def supplier_delete(supplier_id):
        try:
            with db_cursor() as (connection, cursor):
                ensure_supplier_columns(cursor, connection)
                cursor.execute("SELECT supplier_name FROM tbl_supplier WHERE supplier_id = %s", (supplier_id,))
                supplier = cursor.fetchone()
                if not supplier:
                    raise ValueError("Supplier record not found.")

                cursor.execute("DELETE FROM tbl_supplier WHERE supplier_id = %s", (supplier_id,))
                connection.commit()

            log_audit("delete", "supplier", supplier_id, f"Deleted supplier {supplier['supplier_name']}")
            flash(f"Supplier '{supplier['supplier_name']}' deleted.", "success")
        except (ValueError, Error) as exc:
            flash(str(exc), "danger")
        return redirect(url_for("main.clients", tab="suppliers"))
