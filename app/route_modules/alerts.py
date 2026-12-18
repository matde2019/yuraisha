from datetime import date, datetime, timedelta
from flask import flash, jsonify, redirect, render_template, request, session, url_for
from mysql.connector import Error

from app.route_support import *

ALERT_CATEGORIES = {"overdue_payment", "low_stock", "delayed_delivery", "overdue_subsidy"}


def _safe_next_url():
    target = request.form.get("next", "").strip()
    if target.startswith("/") and not target.startswith("//"):
        return target
    return url_for("main.alerts")


def register_routes(main):
    @main.route("/alerts")
    @login_required
    def alerts():
        alerts_data = []
        alert_type = request.args.get("type", "")
        try:
            with db_cursor() as (connection, cursor):
                all_alerts = get_dynamic_alerts(cursor, connection)
                connection.commit()
                if alert_type in ALERT_CATEGORIES:
                    alerts_data = [a for a in all_alerts if a["type"] == alert_type]
                else:
                    alerts_data = all_alerts
        except Error:
            flash("Could not load alerts.", "danger")
        return render_template("alerts.html", alerts=alerts_data, current_type=alert_type)
    
    @main.route("/alerts/mark-read/<notification_id>", methods=["POST"])
    @login_required
    def alert_mark_read(notification_id):
        user_id = session.get("user_id")
        cache_key = f"user_read_alerts:{user_id}"
        read_alerts = notification_cache.get(cache_key) or set()
        read_alerts.add(notification_id)
        notification_cache.set(cache_key, read_alerts)

        if request.headers.get("X-Requested-With") == "fetch":
            unread_count = 0
            try:
                with db_cursor() as (connection, cursor):
                    all_alerts = get_dynamic_alerts(cursor, connection)
                    connection.commit()
                    unread_count = sum(1 for a in all_alerts if not a.get("is_read"))
            except Error:
                pass
            return jsonify({"ok": True, "notification_id": notification_id, "unread_count": unread_count})

        flash("Alert marked as read.", "success")
        return redirect(_safe_next_url())
    
    @main.route("/alerts/mark-all-read", methods=["POST"])
    @login_required
    def alerts_mark_all_read():
        user_id = session.get("user_id")
        cache_key = f"user_read_alerts:{user_id}"
        try:
            with db_cursor() as (connection, cursor):
                all_alerts = get_dynamic_alerts(cursor, connection)
                connection.commit()
                read_alerts = notification_cache.get(cache_key) or set()
                for alert in all_alerts:
                    read_alerts.add(alert["id"])
                notification_cache.set(cache_key, read_alerts)

            if request.headers.get("X-Requested-With") == "fetch":
                return jsonify({"ok": True, "unread_count": 0})
            flash("All alerts marked as read.", "success")
        except Error:
            if request.headers.get("X-Requested-With") == "fetch":
                return jsonify({"ok": False}), 500
            flash("Could not mark all alerts as read.", "danger")
        return redirect(_safe_next_url())
