from flask import Flask, session, request, redirect, render_template, url_for, flash
import json, uuid
from datetime import datetime
from functools import wraps
import os
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.secret_key = "supersecretkey"
UPLOAD_FOLDER = os.path.join("static", "images")
ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "gif"}
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER

# ----------------- Helper Functions ----------------- #
def allowed_file(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS

def load_products():
    with open("data/products.json", "r") as f:
        return json.load(f)

def save_products(products):
    with open("data/products.json", "w") as f:
        json.dump(products, f, indent=4)

def append_order(order):
    with open("data/orders.jsonl", "a") as f:
        f.write(json.dumps(order) + "\n")


# ----------------- Session Initialization ----------------- #
@app.before_request
def init_session():
    if "cart" not in session:
        session["cart"] = {}


# ----------------- Routes ----------------- #
@app.route("/debug/clear_cart")
def clear_cart():
    session["cart"] = {}
    flash("Cart cleared for debugging!", "info")
    return redirect(url_for("catalog"))
    
@app.context_processor
def inject_session():
    # Always ensure 'cart' exists via init_session logic
    if 'cart' not in session:
        session['cart'] = {}
    # Return a dict with session data (avoids passing full session)
    return dict(
        session_cart=session.get('cart', {}),
        is_admin=session.get('is_admin', False)
    )

@app.route("/", methods=["GET"])
def catalog():
    products = load_products()

    search_query = request.args.get("q", "").lower()
    if search_query:
        products = [p for p in products if search_query in p["name"].lower()]

    return render_template("catalog.html", products=products)

@app.route("/cart/add", methods=["POST"])
def add_to_cart():
    product_id = request.form.get("product_id")
    qty = int(request.form.get("qty", 1))

    if qty < 1:
        return redirect(url_for("catalog"))

    cart = session["cart"]
    cart[product_id] = cart.get(product_id, 0) + qty
    session["cart"] = cart

    log_event("ADD TO CART", f"Product ID: {product_id} | Qty: {qty}")

    return redirect(url_for("catalog"))


@app.route("/cart", methods=["GET"])
def view_cart():
    products = load_products()
    cart = session.get("cart", {})
    cart_items = []
    total = 0

    for product_id, qty in cart.items():
        product = next((p for p in products if p["id"] == product_id), None)
        if product:
            item_total = product["price"] * qty
            total += item_total
            cart_items.append({
                "id": product_id,
                "name": product["name"],
                "price": product["price"],
                "qty": qty,
                "item_total": item_total,
                "stock": product["stock"]
            })

    return render_template("cart.html", cart_items=cart_items, total=total)
   
@app.route("/cart/update", methods=["POST"])
def update_cart():
    cart = session.get("cart", {})

    for product_id, qty in request.form.items():
        qty = int(qty)
        if qty <= 0:
            cart.pop(product_id, None)
        else:
            cart[product_id] = qty

    session["cart"] = cart

    log_event("UPDATE CART", f"New Cart State: {cart}")

    return redirect(url_for("view_cart"))

ADMIN = {
    "user": "admin",
    "pass": "12345"
}


@app.route("/checkout", methods=["GET"])
def checkout():
    cart = session.get("cart", {})
    if not cart:
        return redirect(url_for("view_cart"))  
    return render_template("checkout.html")

@app.route("/checkout", methods=["POST"])
def process_checkout():
    name = request.form.get("name")
    email = request.form.get("email")
    address = request.form.get("address")

    if not name or not email or not address:
        return "All fields are required!", 400

    products = load_products()
    cart = session.get("cart", {})

    for product_id, qty in cart.items(): 
        product = next((p for p in products if p["id"] == product_id), None)
        if not product or qty > product["stock"]:
            return f"Not enough stock for {product['name']}", 400


    order_id = str(uuid.uuid4())[:8]  
    total = 0
    items = []

    for product_id, qty in cart.items():
        product = next(p for p in products if p["id"] == product_id)
        total += product["price"] * qty
        items.append({
            "id": product_id,
            "name": product["name"],
            "price": product["price"],
            "qty": qty
        })

        product["stock"] -= qty

    save_products(products)

    order = {
        "id": order_id,
        "buyer": {
            "name": name,
            "email": email,
            "address": address
        },
        "items": items,
        "total": total,
        "created_at": datetime.now().isoformat()
    }

    append_order(order)

    log_event("CHECKOUT", f"Order ID: {order_id} | Customer: {name} | Total: {total} ETB")

    session["cart"] = {}

    session["last_order_id"] = order_id

    return redirect(url_for("order_summary", order_id=order_id))

@app.route("/order/<order_id>")
def order_summary(order_id):

    with open("data/orders.jsonl", "r") as f:
        for line in f:
            order = json.loads(line)
            if order["id"] == order_id:
                return render_template("order_summary.html", order=order)

    return "Order not found!", 404

@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        username = request.form.get("username")
        password = request.form.get("password")

        if username == ADMIN["user"] and password == ADMIN["pass"]:
            session["is_admin"] = True

            log_event("ADMIN LOGIN", f"User: {username}")

            return redirect(url_for("admin_products"))

            return redirect(url_for("admin_login"))

    return render_template("admin_login.html")

def admin_required(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if not session.get("is_admin"):
            return redirect(url_for("admin_login"))
        return f(*args, **kwargs)
    return wrapper

@app.route("/admin/products", methods=["GET"])
@admin_required
def admin_products():
    products = load_products()
    return render_template("admin_products.html", products=products)

@app.route("/admin/products", methods=["POST"])
@admin_required
def admin_products_post():
    products = load_products()

    product_id = request.form.get("id")
    name = request.form.get("name")
    price = int(request.form.get("price", 0))
    stock = int(request.form.get("stock", 0))
    image_file = request.files.get("image") 

    if not product_id or not name or price < 0 or stock < 0 or not image_file:
        flash("All fields are required, including a valid image file.", "error") 
        return redirect(url_for("admin_products"))

    if not allowed_file(image_file.filename):
        flash("Invalid file type. Allowed: png, jpg, jpeg, gif.", "error")
        return redirect(url_for("admin_products"))

    filename = secure_filename(image_file.filename)
    if filename == '':  #
        flash("Invalid filename.", "error")
        return redirect(url_for("admin_products"))
    

    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)


    image_path = os.path.join(app.config["UPLOAD_FOLDER"], filename)
    image_file.save(image_path)
    

    image_url = f"static/images/{filename}"


    existing = next((p for p in products if p["id"] == product_id), None)
    if existing:
        existing.update({
            "name": name,
            "price": price,
            "stock": stock,
            "image": image_url  
        })
        action = "UPDATED"
    else:
        products.append({
            "id": product_id,
            "name": name,
            "price": price,
            "stock": stock,
            "image": image_url  
        })
        action = "ADDED"

    save_products(products)

    log_event(f"ADMIN PRODUCT {action}", f"Product ID: {product_id}")

    return redirect(url_for("admin_products"))

@app.route("/admin/products/delete/<product_id>", methods=["POST"])
@admin_required
def delete_product(product_id):
    products = load_products()

    updated_products = [p for p in products if p["id"] != product_id]

    if len(updated_products) == len(products):

        log_event("ADMIN DELETE FAILED", f"Product ID: {product_id} not found")
    else:
        save_products(updated_products)
        log_event("ADMIN PRODUCT DELETED", f"Product ID: {product_id}")

    return redirect(url_for("admin_products"))

@app.route("/admin/logout")
def admin_logout():
    session.pop("is_admin", None)

    log_event("ADMIN LOGOUT", "Session ended")

    return redirect(url_for("catalog"))

from datetime import datetime

def log_event(action, details=""):
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    log_line = f"[{timestamp}] {action}"
    if details:
        log_line += f" | {details}"
    log_line += "\n"

    with open("data/audit.log", "a") as log_file:
        log_file.write(log_line)

if __name__ == "__main__":
    app.run(port=5000)