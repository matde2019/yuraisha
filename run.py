import os
import mysql.connector
from app import create_app


def _init_db_if_empty(flask_app):
    """Import yuraisha_inventory.sql automatically if the database has no tables yet."""
    sql_path = os.path.join(os.path.dirname(__file__), "yuraisha_inventory.sql")
    if not os.path.exists(sql_path):
        return
    try:
        conn = mysql.connector.connect(
            host=flask_app.config["MYSQL_HOST"],
            port=flask_app.config["MYSQL_PORT"],
            user=flask_app.config["MYSQL_USER"],
            password=flask_app.config["MYSQL_PASSWORD"],
            database=flask_app.config["MYSQL_DATABASE"],
        )
        cur = conn.cursor()
        cur.execute("SHOW TABLES LIKE 'tbl_user'")
        if cur.fetchone() is None:
            with open(sql_path, encoding="utf-8") as f:
                sql = f.read()
            for stmt in sql.split(";\n"):
                if stmt.strip():
                    cur.execute(stmt)
            conn.commit()
        cur.close()
        conn.close()
    except Exception as exc:
        print(f"[startup] DB auto-init skipped: {exc}")


app = create_app()
_init_db_if_empty(app)


if __name__ == "__main__":
    app.run(debug=True)
