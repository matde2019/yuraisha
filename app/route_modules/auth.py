from datetime import date, datetime, timedelta
import logging
import secrets

from flask import Response, flash, redirect, render_template, request, session, url_for
from mysql.connector import Error
from werkzeug.security import check_password_hash, generate_password_hash

from app.route_support import *

def _is_login_locked(now):
    lock_until = session.get("login_lock_until")
    return bool(lock_until and datetime.fromisoformat(lock_until) > now)

def _record_auth_failure(now):
    failures = int(session.get("login_failures", 0)) + 1
    session["login_failures"] = failures
    if failures >= LOGIN_LOCK_LIMIT:
        session["login_lock_until"] = (
            now + timedelta(minutes=LOGIN_LOCK_MINUTES)
        ).isoformat()

def register_routes(main):
    @main.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            login_id = request.form.get("login_id", "").strip().lower()
            password = request.form.get("password", "")
            now = datetime.utcnow()
            if _is_login_locked(now):
                flash("Too many failed attempts. Please try again later.", "danger")
                return redirect(url_for("main.login"))
    
            if not login_id or not password:
                flash("Please enter your username/email and password.", "danger")
                return redirect(url_for("main.login"))
    
            try:
                with db_cursor() as (connection, cursor):
                    cursor.execute(
                        """
                        SELECT user_id, employee_name, username, email, password, user_role
                        FROM tbl_user
                        WHERE username = %s OR email = %s
                        """,
                        (login_id, login_id),
                    )
                    user = cursor.fetchone()
                    valid = user is not None and check_password_hash(
                        user["password"], password
                    )
                    if not valid:
                        _record_auth_failure(now)
                        flash("Invalid username/email or password.", "danger")
                        return redirect(url_for("main.login"))
    
                    session.clear()
                    session.permanent = bool(request.form.get("remember"))
                    session["user_id"] = user["user_id"]
                    session["user_name"] = user["employee_name"]
                    session["username"] = user["username"]
                    session["user_role"] = user["user_role"]
                    session["_csrf_token"] = secrets.token_urlsafe(32)
            except Error:
                flash("Could not connect to the database. Please check your MySQL setup.", "danger")
                return redirect(url_for("main.login"))
    
            log_audit("login", "user", current_user_id(), "User signed in.")
            flash("Login successful.", "success")
            return redirect(url_for("main.dashboard"))
    
        return render_template("login.html")
    
    
    @main.route("/change-password", methods=["GET", "POST"])
    def change_password():
        if request.method != "POST":
            return redirect(url_for("main.login"))

        now = datetime.utcnow()
        if _is_login_locked(now):
            flash("Too many failed attempts. Please try again later.", "danger")
            return redirect(url_for("main.login"))

        login_id = request.form.get("login_id", "").strip().lower()
        current_password = request.form.get("current_password", "")
        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not login_id or not current_password or not new_password or not confirm_password:
            flash("Please fill in all password change fields.", "danger")
            return redirect(url_for("main.login"))

        password_error = validate_password(new_password)
        if password_error:
            flash(password_error, "danger")
            return redirect(url_for("main.login"))

        if new_password != confirm_password:
            flash("New passwords do not match.", "danger")
            return redirect(url_for("main.login"))

        try:
            with db_cursor() as (connection, cursor):
                cursor.execute(
                    """
                    SELECT user_id, password
                    FROM tbl_user
                    WHERE username = %s OR email = %s
                    """,
                    (login_id, login_id),
                )
                user = cursor.fetchone()
                if user is None or not check_password_hash(user["password"], current_password):
                    _record_auth_failure(now)
                    flash("Invalid username/email or current password.", "danger")
                    return redirect(url_for("main.login"))

                cursor.execute(
                    "UPDATE tbl_user SET password = %s WHERE user_id = %s",
                    (generate_password_hash(new_password), user["user_id"]),
                )
                connection.commit()
                session.pop("login_failures", None)
                session.pop("login_lock_until", None)
                logging.info(
                    f"User {user['user_id']} performed 'change_password' on user {user['user_id']}: User changed password from login page."
                )
        except Error:
            flash("Could not update password. Please check your MySQL setup.", "danger")
            return redirect(url_for("main.login"))

        flash("Password updated successfully. You can now sign in with your new password.", "success")
        return redirect(url_for("main.login"))


    @main.route("/register", methods=["GET", "POST"])
    @role_required("admin")
    def register():
        return redirect(url_for("main.admin_users"))
    
    
    @main.route("/logout")
    def logout():
        if current_user_id():
            log_audit("logout", "user", current_user_id(), "User signed out.")
        session.clear()
        flash("You have been logged out.", "info")
        return redirect(url_for("main.login"))

    @main.route("/profile", methods=["GET", "POST"])
    @login_required
    def profile():
        user = None
        try:
            with db_cursor() as (connection, cursor):
                cursor.execute(
                    """
                    SELECT user_id, employee_name, username, email, password, user_role
                    FROM tbl_user
                    WHERE user_id = %s
                    """,
                    (current_user_id(),),
                )
                user = cursor.fetchone()
                if user is None:
                    session.clear()
                    flash("Please log in again.", "warning")
                    return redirect(url_for("main.login"))

                if request.method == "POST":
                    action = request.form.get("action", "")
                    if action == "update_name":
                        employee_name = request.form.get("full_name", "").strip()
                        if not employee_name:
                            raise ValueError("Full name is required.")
                        if len(employee_name) > 100:
                            raise ValueError("Full name is too long.")
                        cursor.execute(
                            "UPDATE tbl_user SET employee_name = %s WHERE user_id = %s",
                            (employee_name, current_user_id()),
                        )
                        connection.commit()
                        session["user_name"] = employee_name
                        log_audit("update_profile", "user", current_user_id(), "Updated profile name.")
                        flash("Profile name updated.", "success")
                        return redirect(url_for("main.profile"))

                    if action == "change_password":
                        current_password = request.form.get("current_password", "")
                        new_password = request.form.get("new_password", "")
                        confirm_password = request.form.get("confirm_password", "")
                        if not check_password_hash(user["password"], current_password):
                            raise ValueError("Current password is incorrect.")
                        password_error = validate_password(new_password)
                        if password_error:
                            raise ValueError(password_error)
                        if new_password != confirm_password:
                            raise ValueError("New passwords do not match.")
                        cursor.execute(
                            "UPDATE tbl_user SET password = %s WHERE user_id = %s",
                            (generate_password_hash(new_password), current_user_id()),
                        )
                        connection.commit()
                        log_audit("change_password", "user", current_user_id(), "User changed own password.")
                        flash("Password changed successfully.", "success")
                        return redirect(url_for("main.profile"))

                    raise ValueError("Unknown profile action.")
        except ValueError as exc:
            flash(str(exc), "danger")
            return redirect(url_for("main.profile"))
        except Error:
            flash("Could not update profile. Please check your MySQL setup.", "danger")
            return redirect(url_for("main.dashboard"))

        # Remap user for the template compatibility
        user_compat = dict(user)
        user_compat['full_name'] = user['employee_name']
        user_compat['role'] = user['user_role']
        return render_template("profile.html", user=user_compat)
