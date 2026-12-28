import io
import os
import uuid
from datetime import date

from flask import abort, current_app, flash, redirect, render_template, request, send_file, url_for
from mysql.connector import Error
from werkzeug.utils import secure_filename

from app.route_support import *

ALLOWED_QR_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}
ALLOWED_RECEIPT_EXTENSIONS = {"png", "jpg", "jpeg", "webp", "pdf"}


def _save_uploaded_file(file_storage, subdir, allowed_extensions):
    if not file_storage or not file_storage.filename:
        return None, None
    original_name = secure_filename(file_storage.filename)
    ext = original_name.rsplit(".", 1)[-1].lower() if "." in original_name else ""
    if ext not in allowed_extensions:
        allowed_str = ", ".join(sorted(allowed_extensions)).upper()
        raise ValueError(f"Invalid file type. Allowed formats: {allowed_str}.")

    rel_dir = os.path.join("uploads", subdir)
    abs_dir = os.path.join(current_app.static_folder, rel_dir)
    os.makedirs(abs_dir, exist_ok=True)

    unique_name = f"{uuid.uuid4().hex[:12]}_{original_name}"
    abs_path = os.path.join(abs_dir, unique_name)
    file_storage.save(abs_path)
    rel_path = f"uploads/{subdir}/{unique_name}"
    return rel_path, original_name


def _remove_uploaded_file(rel_path):
    if not rel_path:
        return
    clean_rel = rel_path.replace("\\", "/").lstrip("/")
    abs_path = os.path.abspath(os.path.join(current_app.static_folder, clean_rel))
    static_root = os.path.abspath(current_app.static_folder)
    if abs_path.startswith(static_root + os.sep) and os.path.isfile(abs_path):
        try:
            os.remove(abs_path)
        except OSError:
            pass


def register_routes(main):
    @main.route("/payments")
    @login_required
    def payments():
        search = request.args.get("q", "").strip()
        company_info = {
            "bank_name": "",
            "account_name": "Yuraisha Bright Sdn. Bhd.",
            "account_number": "",
            "qr_image_path": "",
        }
        receipts = []
        transactions = []

        try:
            with db_cursor() as (connection, cursor):
                ensure_transaction_columns(cursor, connection)
                ensure_payment_tables(cursor, connection)

                cursor.execute("SELECT * FROM tbl_company_payment_info WHERE id = 1")
                row = cursor.fetchone()
                if row:
                    company_info = row

                query = """
                    SELECT r.*, t.client_name, t.transaction_type, t.transaction_status,
                           t.transaction_amount, u.employee_name AS uploaded_by_name
                    FROM tbl_payment_receipt r
                    LEFT JOIN tbl_client_transaction t ON r.transaction_id = t.transaction_id
                    LEFT JOIN tbl_user u ON r.uploaded_by = u.user_id
                    WHERE 1=1
                """
                params = []
                if search:
                    like = f"%{search}%"
                    query += """
                        AND (
                            CAST(r.transaction_id AS CHAR) LIKE %s
                            OR COALESCE(t.client_name, '') LIKE %s
                            OR COALESCE(r.reference_number, '') LIKE %s
                            OR COALESCE(r.payment_method, '') LIKE %s
                        )
                    """
                    params.extend([like, like, like, like])
                query += " ORDER BY r.created_at DESC, r.receipt_id DESC"
                cursor.execute(query, params)
                receipts = cursor.fetchall()

                cursor.execute(
                    """
                    SELECT transaction_id, client_name, COALESCE(transaction_type, 'sale') AS transaction_type,
                           transaction_amount, transaction_status, transaction_date
                    FROM tbl_client_transaction
                    ORDER BY transaction_id DESC
                    LIMIT 200
                    """
                )
                transactions = cursor.fetchall()
        except Error:
            flash("Could not load payment & receipt records.", "danger")

        return render_template(
            "payments.html",
            company_info=company_info,
            receipts=receipts,
            transactions=transactions,
            current_search=search,
            today_str=date.today().isoformat(),
        )

    @main.route("/payments/company-info", methods=["POST"])
    @role_required("admin")
    def payments_update_company_info():
        try:
            bank_name = request.form.get("bank_name", "").strip()
            account_name = request.form.get("account_name", "").strip()
            account_number = request.form.get("account_number", "").strip()
            if not bank_name or not account_name or not account_number:
                raise ValueError("Bank Name, Account Name, and Account Number are required.")

            qr_file = request.files.get("qr_image")
            qr_bytes = None
            qr_mime = None
            if qr_file and qr_file.filename:
                ext = qr_file.filename.rsplit(".", 1)[-1].lower() if "." in qr_file.filename else ""
                if ext not in ALLOWED_QR_EXTENSIONS:
                    allowed_str = ", ".join(sorted(ALLOWED_QR_EXTENSIONS)).upper()
                    raise ValueError(f"Invalid file type. Allowed formats: {allowed_str}.")
                qr_bytes = qr_file.read()
                qr_mime = qr_file.mimetype or f"image/{'jpeg' if ext == 'jpg' else ext}"

            with db_cursor() as (connection, cursor):
                ensure_payment_tables(cursor, connection)
                cursor.execute(
                    "SELECT qr_image_path, qr_image_data, qr_image_mime FROM tbl_company_payment_info WHERE id = 1"
                )
                existing = cursor.fetchone()
                qr_path = existing["qr_image_path"] if existing else ""
                final_qr_data = qr_bytes if qr_bytes is not None else (existing["qr_image_data"] if existing else None)
                final_qr_mime = qr_mime if qr_mime is not None else (existing["qr_image_mime"] if existing else None)

                cursor.execute(
                    """
                    INSERT INTO tbl_company_payment_info
                        (id, bank_name, account_name, account_number, qr_image_path, qr_image_data, qr_image_mime, updated_by)
                    VALUES (1, %s, %s, %s, %s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        bank_name = VALUES(bank_name),
                        account_name = VALUES(account_name),
                        account_number = VALUES(account_number),
                        qr_image_path = VALUES(qr_image_path),
                        qr_image_data = VALUES(qr_image_data),
                        qr_image_mime = VALUES(qr_image_mime),
                        updated_by = VALUES(updated_by)
                    """,
                    (bank_name, account_name, account_number, qr_path, final_qr_data, final_qr_mime, current_user_id()),
                )
                connection.commit()

            log_audit("update", "company_payment_info", 1, f"Updated bank details ({bank_name})")
            flash("Company payment QR & bank details updated.", "success")
        except (ValueError, Error) as exc:
            flash(str(exc), "danger")
        return redirect(url_for("main.payments"))

    @main.route("/payments/company-qr")
    @login_required
    def payments_company_qr():
        try:
            with db_cursor() as (connection, cursor):
                ensure_payment_tables(cursor, connection)
                cursor.execute("SELECT qr_image_data, qr_image_mime FROM tbl_company_payment_info WHERE id = 1")
                row = cursor.fetchone()
                if row and row.get("qr_image_data"):
                    return send_file(
                        io.BytesIO(row["qr_image_data"]),
                        mimetype=row.get("qr_image_mime") or "image/png",
                    )
        except Error:
            pass
        abort(404)

    @main.route("/payments/company-qr/remove", methods=["POST"])
    @role_required("admin")
    def payments_remove_company_qr():
        try:
            with db_cursor() as (connection, cursor):
                ensure_payment_tables(cursor, connection)
                cursor.execute(
                    """
                    UPDATE tbl_company_payment_info
                    SET qr_image_path = '', qr_image_data = NULL, qr_image_mime = NULL, updated_by = %s
                    WHERE id = 1
                    """,
                    (current_user_id(),),
                )
                connection.commit()
            log_audit("delete", "company_payment_qr", 1, "Removed company payment QR code")
            flash("Company payment QR code removed.", "success")
        except Error:
            flash("Could not remove company payment QR code.", "danger")
        return redirect(url_for("main.payments"))

    @main.route("/payments/receipts/upload", methods=["POST"])
    @login_required
    def payments_upload_receipt():
        try:
            tx_id = int_form("transaction_id", "Transaction ID (TX ID)", minimum=1)
            payment_date = date_form("payment_date", "Payment Date", required=True)
            reference_number = request.form.get("reference_number", "").strip()
            if not reference_number:
                raise ValueError("Reference Number is required.")
            payment_method = request.form.get("payment_method", "Online Transfer").strip()
            if payment_method not in ("Online Transfer", "QR Pay", "Cash"):
                raise ValueError("Please select a valid Payment Method.")

            receipt_file = request.files.get("receipt_file")
            if not receipt_file or not receipt_file.filename:
                raise ValueError("Please upload a Receipt File (image or PDF).")
            rel_path, orig_name = _save_uploaded_file(receipt_file, "receipts", ALLOWED_RECEIPT_EXTENSIONS)

            with db_cursor() as (connection, cursor):
                ensure_payment_tables(cursor, connection)
                cursor.execute(
                    "SELECT transaction_id, transaction_amount FROM tbl_client_transaction WHERE transaction_id = %s",
                    (tx_id,),
                )
                tx_row = cursor.fetchone()
                if not tx_row:
                    _remove_uploaded_file(rel_path)
                    raise ValueError(f"Transaction TRX-{tx_id} was not found.")

                amount_paid = float(tx_row.get("transaction_amount") or 0)

                cursor.execute(
                    """
                    INSERT INTO tbl_payment_receipt
                    (transaction_id, payment_date, reference_number, amount_paid, payment_method,
                     receipt_file_path, receipt_file_name, uploaded_by)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        tx_id,
                        payment_date,
                        reference_number[:100],
                        amount_paid,
                        payment_method,
                        rel_path,
                        orig_name,
                        current_user_id(),
                    ),
                )
                receipt_id = cursor.lastrowid
                connection.commit()

            log_audit("create", "payment_receipt", receipt_id, f"Uploaded receipt for TRX-{tx_id}")
            flash(f"Payment receipt uploaded for TRX-{tx_id}.", "success")
        except (ValueError, Error) as exc:
            flash(str(exc), "danger")
        return redirect(url_for("main.payments"))

    @main.route("/payments/receipts/verify/<int:receipt_id>", methods=["POST"])
    @role_required("admin")
    def payments_verify_receipt(receipt_id):
        try:
            with db_cursor() as (connection, cursor):
                ensure_payment_tables(cursor, connection)
                cursor.execute(
                    "SELECT receipt_id, transaction_id FROM tbl_payment_receipt WHERE receipt_id = %s",
                    (receipt_id,),
                )
                receipt = cursor.fetchone()
                if not receipt:
                    raise ValueError("Receipt record not found.")

                cursor.execute(
                    "UPDATE tbl_payment_receipt SET is_verified = 1 WHERE receipt_id = %s",
                    (receipt_id,),
                )
                cursor.execute(
                    "UPDATE tbl_client_transaction SET transaction_status = 'completed' WHERE transaction_id = %s",
                    (receipt["transaction_id"],),
                )
                connection.commit()

            log_audit(
                "verify",
                "payment_receipt",
                receipt_id,
                f"Verified receipt and marked TRX-{receipt['transaction_id']} completed",
            )
            flash(
                f"Receipt verified and TRX-{receipt['transaction_id']} marked as Completed (Settled).",
                "success",
            )
        except (ValueError, Error) as exc:
            flash(str(exc), "danger")
        return redirect(url_for("main.payments"))

    @main.route("/payments/receipts/delete/<int:receipt_id>", methods=["POST"])
    @role_required("admin", "manager")
    def payments_delete_receipt(receipt_id):
        try:
            with db_cursor() as (connection, cursor):
                ensure_payment_tables(cursor, connection)
                cursor.execute(
                    "SELECT receipt_id, transaction_id, receipt_file_path FROM tbl_payment_receipt WHERE receipt_id = %s",
                    (receipt_id,),
                )
                receipt = cursor.fetchone()
                if not receipt:
                    raise ValueError("Receipt record not found.")

                cursor.execute(
                    "DELETE FROM tbl_payment_receipt WHERE receipt_id = %s",
                    (receipt_id,),
                )
                connection.commit()

            _remove_uploaded_file(receipt.get("receipt_file_path"))
            log_audit(
                "delete",
                "payment_receipt",
                receipt_id,
                f"Deleted receipt #{receipt_id} for TRX-{receipt['transaction_id']}",
            )
            flash(f"Payment receipt for TRX-{receipt['transaction_id']} deleted.", "success")
        except (ValueError, Error) as exc:
            flash(str(exc), "danger")
        return redirect(url_for("main.payments"))