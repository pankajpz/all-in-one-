import os
import sqlite3
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, session, flash, g
from werkzeug.security import generate_password_hash, check_password_hash

APP_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(APP_DIR, "food_delivery.db")

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-this-development-secret-before-deployment")
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db

@app.teardown_appcontext
def close_db(error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()

def init_db():
    db = sqlite3.connect(DB_PATH)
    db.execute("PRAGMA foreign_keys = ON")
    db.executescript("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        phone TEXT NOT NULL UNIQUE,
        email TEXT UNIQUE,
        password_hash TEXT NOT NULL,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS admins (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT NOT NULL UNIQUE,
        password_hash TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS menu_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        description TEXT DEFAULT '',
        category TEXT DEFAULT 'Food',
        price REAL NOT NULL,
        image_url TEXT DEFAULT '',
        available INTEGER DEFAULT 1
    );
    CREATE TABLE IF NOT EXISTS orders (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        customer_name TEXT NOT NULL,
        phone TEXT NOT NULL,
        address TEXT NOT NULL,
        latitude REAL,
        longitude REAL,
        total REAL NOT NULL,
        status TEXT DEFAULT 'Pending',
        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(user_id) REFERENCES users(id)
    );
    CREATE TABLE IF NOT EXISTS order_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        order_id INTEGER NOT NULL,
        menu_item_id INTEGER,
        item_name TEXT NOT NULL,
        quantity INTEGER NOT NULL,
        price REAL NOT NULL,
        FOREIGN KEY(order_id) REFERENCES orders(id) ON DELETE CASCADE,
        FOREIGN KEY(menu_item_id) REFERENCES menu_items(id) ON DELETE SET NULL
    );
    """)
    count = db.execute("SELECT COUNT(*) FROM menu_items").fetchone()[0]
    if count == 0:
        starter_menu = [
            ("Veg Burger", "Fresh vegetable patty burger", "Fast Food", 70, ""),
            ("Cheese Pizza", "Cheese pizza with classic toppings", "Fast Food", 160, ""),
            ("Veg Sandwich", "Toasted sandwich with fresh vegetables", "Snacks", 60, ""),
            ("Veg Biryani", "Aromatic vegetable biryani", "Meals", 130, ""),
            ("Paneer Meal", "Paneer curry with rice or chapati", "Meals", 150, ""),
            ("French Fries", "Crispy salted fries", "Snacks", 80, ""),
        ]
        db.executemany(
            "INSERT INTO menu_items(name,description,category,price,image_url) VALUES(?,?,?,?,?)",
            starter_menu
        )
    admin_count = db.execute("SELECT COUNT(*) FROM admins").fetchone()[0]
    if admin_count == 0:
        username = os.environ.get("ADMIN_USERNAME", "admin")
        password = os.environ.get("ADMIN_PASSWORD", "ChangeMe123!")
        db.execute(
            "INSERT INTO admins(username,password_hash) VALUES(?,?)",
            (username, generate_password_hash(password))
        )
    db.commit()
    db.close()

def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            flash("Please login first.", "warning")
            return redirect(url_for("login"))
        return fn(*args, **kwargs)
    return wrapper

def admin_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if "admin_id" not in session:
            flash("Admin login required.", "warning")
            return redirect(url_for("admin_login"))
        return fn(*args, **kwargs)
    return wrapper

@app.context_processor
def common_values():
    return {"cart_count": sum(session.get("cart", {}).values())}

@app.route("/")
def home():
    db = get_db()
    items = db.execute("SELECT * FROM menu_items WHERE available=1 ORDER BY category,name").fetchall()
    return render_template("index.html", items=items)

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        phone = request.form.get("phone", "").strip()
        email = request.form.get("email", "").strip() or None
        password = request.form.get("password", "")
        if not name or not phone or len(password) < 8:
            flash("Name, phone and a password of at least 8 characters are required.", "danger")
            return render_template("register.html")
        db = get_db()
        try:
            cur = db.execute(
                "INSERT INTO users(name,phone,email,password_hash) VALUES(?,?,?,?)",
                (name, phone, email, generate_password_hash(password))
            )
            db.commit()
            session["user_id"] = cur.lastrowid
            session["user_name"] = name
            flash("Account created successfully.", "success")
            return redirect(url_for("home"))
        except sqlite3.IntegrityError:
            flash("This phone number or email is already registered.", "danger")
    return render_template("register.html")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        phone = request.form.get("phone", "").strip()
        password = request.form.get("password", "")
        user = get_db().execute("SELECT * FROM users WHERE phone=?", (phone,)).fetchone()
        if user and check_password_hash(user["password_hash"], password):
            session["user_id"] = user["id"]
            session["user_name"] = user["name"]
            return redirect(url_for("home"))
        flash("Invalid phone number or password.", "danger")
    return render_template("login.html")

@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("home"))

@app.route("/cart")
def cart():
    cart_data = session.get("cart", {})
    items = []
    total = 0
    if cart_data:
        ids = [int(x) for x in cart_data.keys()]
        placeholders = ",".join("?" for _ in ids)
        rows = get_db().execute(
            f"SELECT * FROM menu_items WHERE id IN ({placeholders}) AND available=1", ids
        ).fetchall()
        for item in rows:
            qty = int(cart_data.get(str(item["id"]), 0))
            subtotal = item["price"] * qty
            total += subtotal
            items.append({"item": item, "quantity": qty, "subtotal": subtotal})
    return render_template("cart.html", items=items, total=total)

@app.route("/cart/add/<int:item_id>", methods=["POST"])
def add_to_cart(item_id):
    item = get_db().execute(
        "SELECT id FROM menu_items WHERE id=? AND available=1", (item_id,)
    ).fetchone()
    if not item:
        flash("This menu item is not available.", "danger")
        return redirect(url_for("home"))
    cart_data = session.get("cart", {})
    key = str(item_id)
    cart_data[key] = min(int(cart_data.get(key, 0)) + 1, 20)
    session["cart"] = cart_data
    flash("Added to cart.", "success")
    return redirect(url_for("cart"))

@app.route("/cart/update", methods=["POST"])
def update_cart():
    cart_data = session.get("cart", {})
    for key in list(cart_data.keys()):
        try:
            qty = int(request.form.get(f"qty_{key}", 0))
            if qty <= 0:
                cart_data.pop(key, None)
            else:
                cart_data[key] = min(qty, 20)
        except ValueError:
            cart_data.pop(key, None)
    session["cart"] = cart_data
    return redirect(url_for("cart"))

@app.route("/checkout", methods=["GET", "POST"])
@login_required
def checkout():
    cart_data = session.get("cart", {})
    if not cart_data:
        flash("Your cart is empty.", "warning")
        return redirect(url_for("home"))
    if request.method == "POST":
        customer_name = request.form.get("customer_name", "").strip()
        phone = request.form.get("phone", "").strip()
        address = request.form.get("address", "").strip()
        lat_raw = request.form.get("latitude", "").strip()
        lon_raw = request.form.get("longitude", "").strip()
        if not customer_name or not phone or not address:
            flash("Please enter your name, phone number and full delivery address.", "danger")
            return render_template("checkout.html")
        try:
            latitude = float(lat_raw) if lat_raw else None
            longitude = float(lon_raw) if lon_raw else None
            if latitude is not None and not (-90 <= latitude <= 90):
                raise ValueError()
            if longitude is not None and not (-180 <= longitude <= 180):
                raise ValueError()
        except ValueError:
            flash("Location coordinates are invalid. Please try again.", "danger")
            return render_template("checkout.html")

        db = get_db()
        ids = [int(x) for x in cart_data.keys()]
        placeholders = ",".join("?" for _ in ids)
        rows = db.execute(
            f"SELECT * FROM menu_items WHERE id IN ({placeholders}) AND available=1", ids
        ).fetchall()
        row_map = {str(r["id"]): r for r in rows}
        total = 0
        order_lines = []
        for item_id, qty in cart_data.items():
            item = row_map.get(item_id)
            if item:
                qty = min(max(int(qty), 1), 20)
                total += item["price"] * qty
                order_lines.append((item["id"], item["name"], qty, item["price"]))
        if not order_lines:
            flash("Your cart items are no longer available.", "danger")
            session["cart"] = {}
            return redirect(url_for("home"))
        cur = db.execute(
            """INSERT INTO orders(user_id,customer_name,phone,address,latitude,longitude,total)
               VALUES(?,?,?,?,?,?,?)""",
            (session["user_id"], customer_name, phone, address, latitude, longitude, total)
        )
        order_id = cur.lastrowid
        db.executemany(
            """INSERT INTO order_items(order_id,menu_item_id,item_name,quantity,price)
               VALUES(?,?,?,?,?)""",
            [(order_id, *line) for line in order_lines]
        )
        db.commit()
        session["cart"] = {}
        return redirect(url_for("order_success", order_id=order_id))
    user = get_db().execute("SELECT * FROM users WHERE id=?", (session["user_id"],)).fetchone()
    return render_template("checkout.html", user=user)

@app.route("/order-success/<int:order_id>")
@login_required
def order_success(order_id):
    order = get_db().execute(
        "SELECT * FROM orders WHERE id=? AND user_id=?", (order_id, session["user_id"])
    ).fetchone()
    if not order:
        return redirect(url_for("home"))
    return render_template("order_success.html", order=order)

@app.route("/my-orders")
@login_required
def my_orders():
    orders = get_db().execute(
        "SELECT * FROM orders WHERE user_id=? ORDER BY id DESC", (session["user_id"],)
    ).fetchall()
    return render_template("my_orders.html", orders=orders)

@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        admin = get_db().execute("SELECT * FROM admins WHERE username=?", (username,)).fetchone()
        if admin and check_password_hash(admin["password_hash"], password):
            session["admin_id"] = admin["id"]
            session["admin_name"] = admin["username"]
            return redirect(url_for("admin_dashboard"))
        flash("Invalid admin username or password.", "danger")
    return render_template("admin_login.html")

@app.route("/admin")
@admin_required
def admin_dashboard():
    db = get_db()
    orders = db.execute("SELECT * FROM orders ORDER BY id DESC").fetchall()
    customers = db.execute("SELECT id,name,phone,email,created_at FROM users ORDER BY id DESC").fetchall()
    items = db.execute("SELECT * FROM menu_items ORDER BY id DESC").fetchall()
    order_lines = {}
    for order in orders:
        order_lines[order["id"]] = db.execute(
            "SELECT item_name, quantity, price FROM order_items WHERE order_id=?",
            (order["id"],)
        ).fetchall()
    return render_template("admin.html", orders=orders, customers=customers, items=items, order_lines=order_lines)

@app.route("/admin/order/<int:order_id>/status", methods=["POST"])
@admin_required
def update_order_status(order_id):
    status = request.form.get("status", "")
    allowed = {"Pending", "Accepted", "Preparing", "Out for Delivery", "Delivered", "Cancelled"}
    if status in allowed:
        get_db().execute("UPDATE orders SET status=? WHERE id=?", (status, order_id))
        get_db().commit()
        flash(f"Order #{order_id} updated.", "success")
    return redirect(url_for("admin_dashboard"))

@app.route("/admin/menu/add", methods=["POST"])
@admin_required
def add_menu_item():
    name = request.form.get("name", "").strip()
    description = request.form.get("description", "").strip()
    category = request.form.get("category", "").strip() or "Food"
    try:
        price = float(request.form.get("price", "0"))
    except ValueError:
        price = 0
    if name and 0 < price <= 100000:
        get_db().execute(
            "INSERT INTO menu_items(name,description,category,price) VALUES(?,?,?,?)",
            (name, description, category, price)
        )
        get_db().commit()
        flash("Menu item added.", "success")
    else:
        flash("Enter a valid item name and price.", "danger")
    return redirect(url_for("admin_dashboard"))

@app.route("/admin/menu/<int:item_id>/toggle", methods=["POST"])
@admin_required
def toggle_menu_item(item_id):
    get_db().execute(
        "UPDATE menu_items SET available=CASE available WHEN 1 THEN 0 ELSE 1 END WHERE id=?",
        (item_id,)
    )
    get_db().commit()
    return redirect(url_for("admin_dashboard"))

@app.route("/admin/logout")
def admin_logout():
    session.pop("admin_id", None)
    session.pop("admin_name", None)
    return redirect(url_for("home"))

if __name__ == "__main__":
    init_db()
    app.run(debug=True)
