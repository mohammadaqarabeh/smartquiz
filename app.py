import csv
import io
import random
import sqlite3
from functools import wraps
from flask import Flask, Response, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
app.secret_key = "change-this-secret-in-production"
DB_PATH = "smartquiz.db"

USERS = {
    "admin": {"password": generate_password_hash("admin123"), "role": "admin"},
    "student": {"password": generate_password_hash("1234"), "role": "student"},
}

DEFAULT_QUESTIONS = [
    ("Which HTTP method is mainly used to update a resource?", "GET", "PUT", "HEAD", "OPTIONS", "PUT", "Easy"),
    ("Which data structure follows FIFO order?", "Stack", "Queue", "Tree", "Graph", "Queue", "Easy"),
    ("What does HTTP 401 mean?", "Created", "Forbidden", "Unauthorized", "Not Found", "Unauthorized", "Medium"),
    ("Which SQL clause filters grouped records?", "WHERE", "ORDER BY", "HAVING", "GROUP", "HAVING", "Medium"),
]


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(error):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = sqlite3.connect(DB_PATH)
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS questions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            question TEXT NOT NULL,
            opt_a TEXT NOT NULL,
            opt_b TEXT NOT NULL,
            opt_c TEXT NOT NULL,
            opt_d TEXT NOT NULL,
            answer TEXT NOT NULL,
            difficulty TEXT NOT NULL
        )
        """
    )
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS submissions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            student_name TEXT NOT NULL,
            role TEXT NOT NULL,
            score INTEGER NOT NULL,
            total INTEGER NOT NULL,
            percent INTEGER NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    count = db.execute("SELECT COUNT(*) FROM questions").fetchone()[0]
    if count == 0:
        db.executemany(
            """
            INSERT INTO questions (question, opt_a, opt_b, opt_c, opt_d, answer, difficulty)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            DEFAULT_QUESTIONS,
        )
    db.commit()
    db.close()


def login_required(role=None):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if "user" not in session:
                return redirect(url_for("login"))
            if role and session.get("role") != role:
                return redirect(url_for("quiz"))
            return fn(*args, **kwargs)
        return wrapper
    return decorator


@app.route("/", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        chosen_role = request.form.get("role", "student")
        user = USERS.get(username)
        if user and user["role"] == chosen_role and check_password_hash(user["password"], password):
            session["user"] = username
            session["role"] = user["role"]
            return redirect(url_for("quiz"))
        error = "بيانات الدخول أو الدور غير صحيحة."
    return render_template("login.html", error=error)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/quiz", methods=["GET", "POST"])
@login_required()
def quiz():
    db = get_db()
    if request.method == "POST":
        student_name = request.form.get("student_name", session["user"]).strip() or session["user"]
        q_ids = request.form.getlist("q_ids")
        score = 0
        for qid in q_ids:
            row = db.execute("SELECT answer FROM questions WHERE id = ?", (qid,)).fetchone()
            if row and request.form.get(f"q_{qid}") == row["answer"]:
                score += 1
        total = len(q_ids)
        percent = int((score / total) * 100) if total else 0
        db.execute(
            "INSERT INTO submissions (student_name, role, score, total, percent) VALUES (?, ?, ?, ?, ?)",
            (student_name, session["role"], score, total, percent),
        )
        db.commit()
        return render_template(
            "quiz.html",
            result={"name": student_name, "score": score, "total": total, "percent": percent},
            questions=[],
        )

    level = request.args.get("level", "All")
    if level in ("Easy", "Medium"):
        rows = db.execute("SELECT * FROM questions WHERE difficulty = ?", (level,)).fetchall()
    else:
        rows = db.execute("SELECT * FROM questions").fetchall()
    questions = [dict(r) for r in rows]
    random.shuffle(questions)
    return render_template("quiz.html", result=None, questions=questions, level=level)


@app.route("/bank", methods=["GET", "POST"])
@login_required(role="admin")
def bank():
    db = get_db()
    if request.method == "POST":
        opt_a = request.form["opt_a"].strip()
        opt_b = request.form["opt_b"].strip()
        opt_c = request.form["opt_c"].strip()
        opt_d = request.form["opt_d"].strip()
        answer_map = {"A": opt_a, "B": opt_b, "C": opt_c, "D": opt_d}
        answer = answer_map.get(request.form.get("answer", "A"), opt_a)

        db.execute(
            """
            INSERT INTO questions (question, opt_a, opt_b, opt_c, opt_d, answer, difficulty)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                request.form["question"].strip(),
                opt_a,
                opt_b,
                opt_c,
                opt_d,
                answer,
                request.form["difficulty"],
            ),
        )
        db.commit()
        return redirect(url_for("bank"))
    questions = db.execute("SELECT * FROM questions ORDER BY id DESC").fetchall()
    return render_template("bank.html", questions=questions)


@app.route("/bank/delete/<int:qid>", methods=["POST"])
@login_required(role="admin")
def delete_question(qid):
    db = get_db()
    db.execute("DELETE FROM questions WHERE id = ?", (qid,))
    db.commit()
    return redirect(url_for("bank"))


@app.route("/logs")
@login_required()
def logs():
    rows = get_db().execute("SELECT * FROM submissions ORDER BY id DESC").fetchall()
    return render_template("logs.html", rows=rows)


@app.route("/logs/export.csv")
@login_required()
def export_csv():
    rows = get_db().execute(
        "SELECT student_name, role, score, total, percent, created_at FROM submissions ORDER BY id DESC"
    ).fetchall()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Student", "Role", "Score", "Total", "Percent", "Created At"])
    for r in rows:
        writer.writerow([r["student_name"], r["role"], r["score"], r["total"], r["percent"], r["created_at"]])
    return Response(
        "\ufeff" + buf.getvalue(),
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=submissions.csv"},
    )


init_db()

if __name__ == "__main__":
    app.run(debug=True)