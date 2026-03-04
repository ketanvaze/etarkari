import sqlite3, os, pdfkit, qrcode, platform, random
from importlib.util import source_hash
from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify
from fontTools.misc.filenames import userNameToFileName
from werkzeug.security import check_password_hash, generate_password_hash
from reports import reports_bp
from db import get_connection
from db import enable_wal_mode
from datetime import date, datetime, timedelta
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user
import unicodedata
from config import DevelopmentConfig, ProductionConfig
from functools import wraps
from twilio.rest import Client
from dotenv import load_dotenv
load_dotenv()

def get_pdfkit_config():
    if platform.system() == "Windows":
        wkhtml_path = r"C:\Program Files\wkhtmltopdf\bin\wkhtmltopdf.exe"
    else:
        wkhtml_path = "/usr/bin/wkhtmltopdf"

    if not os.path.exists(wkhtml_path):
        raise RuntimeError("wkhtmltopdf not installed")

    return pdfkit.configuration(wkhtmltopdf=wkhtml_path)

enable_wal_mode()

app = Flask(__name__)

if os.getenv("FLASK_ENV") == "production":
    app.config.from_object(ProductionConfig)
else:
    app.config.from_object(DevelopmentConfig)

app.secret_key = os.getenv("SECRET_KEY", "dev-secret-key")

app.permanent_session_lifetime = timedelta(minutes=10)

class User(UserMixin):
    def __init__(self, id, username, role, mobile=None, is_mobile_verified=0):
        self.id = id
        self.username = username
        self.role = role
        self.mobile = mobile
        self.is_mobile_verified = is_mobile_verified

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = "login"
@login_manager.unauthorized_handler
def unauthorized():
    flash("Session expired. Please login again.", "warning")
    return redirect(url_for("login"))

@login_manager.user_loader
def load_user(user_id):
    conn = get_connection()
    user = conn.execute(
        "SELECT * FROM users WHERE id = ?",
        (user_id,)
    ).fetchone()
    conn.close()

    if user:
        return User(
            user["id"],
            user["username"],
            user["role"],
            user["mobile"],
            user["is_mobile_verified"]
        )
    return None

# -------------------- LOGIN -------------------- #
@app.route("/", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form["username"].strip().lower()
        password = request.form["password"]

        # Block reserved username
        if username == "admin":
            flash("Invalid username or password", "error")
            return redirect(url_for("login"))

        conn = get_connection()
        user = conn.execute(
            "SELECT * FROM users WHERE username = ?",
            (username,)
        ).fetchone()
        conn.close()

        if user and check_password_hash(user["password_hash"], password):

            # ----------- Block login if mobile not verified
            # 🚨 Case 1: No mobile at all
            # if not user["mobile"]:
            #     user_obj = User(
            #         user["id"],
            #         user["username"],
            #         user["role"],
            #         user["mobile"],
            #         user["is_mobile_verified"]
            #     )
            #     login_user(user_obj)
            #     flash("Please update your mobile number.", "warning")
            #     return redirect(url_for("update_mobile"))
            #
            # # 🚨 Case 2: Mobile exists but not verified
            # if user["is_mobile_verified"] == 0:
            #     session["otp_user_id"] = user["id"]
            #     flash("Please verify your mobile first.", "warning")
            #     return redirect(url_for("verify_otp"))

            # ------ Case 3: All good ---- If verified → allow Login using Flask-Login
            user_obj = User(user["id"], user["username"], user["role"], user["mobile"], user["is_mobile_verified"])
            login_user(user_obj)
            session.permanent = True

            return redirect(url_for("dashboard"))

        else:
            flash("Invalid username or password", "error")
            return redirect(url_for("login"))

    return render_template("login.html")

@app.before_request
def session_timeout_check():
    session.permanent = True

# ----------------- My Profile ----------------- #
@app.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    conn = get_connection()

    if request.method == "POST":
        mobile = request.form.get("mobile")
        marketyard = request.form.get("marketyard")
        godline_tag = request.form.get("godline_tag")
        company_name = request.form.get("company_name")
        address_line1 = request.form.get("address_line1")
        address_line2 = request.form.get("address_line2")
        co_owners_name = request.form.get("co_owners_name")
        co_owners_mob = request.form.get("co_owners_mob")
        managers_name = request.form.get("manager_name")
        managers_mob = request.form.get("managers_mob")
        # upi_id = request.form.get("upi_id").strip()

        conn.execute("""
            UPDATE users
            SET mobile = ?, marketyard_name = ?, godline_tag = ?, company_name = ?, address_line1 = ?, address_line2 = ?, 
                co_owner_name = ?, co_owner_mobile = ?, manager_name = ?, manager_mobile = ?
            WHERE id = ?
        """,(mobile, marketyard, godline_tag, company_name, address_line1, address_line2, co_owners_name, co_owners_mob,
             managers_name, managers_mob,
             # upi_id,
             current_user.id))

        conn.commit()

        flash("Profile updated successfully", "success")

        return redirect(url_for("dashboard"))

    user = conn.execute(
        "SELECT * FROM users WHERE id = ?", (current_user.id,)
    ).fetchone()

    marketyards = ["वाई", "कराड", "सातारा", "नाशिक"]

    conn.close()

    return render_template("profile.html", user = user, marketyards = marketyards)

# -------------------- UPDATE MOBILE --------------------
@app.route("/update-mobile", methods=["GET", "POST"])
@login_required
def update_mobile():
    if request.method == "POST":
        mobile = request.form.get("mobile", "").strip()

        if not mobile:
            flash("Mobile number is required.", "error")
            return redirect(url_for("update_mobile"))

        if not mobile.isdigit() or len(mobile) != 10 or mobile[0] not in "6789":
            flash("Enter valid 10-digit mobile number.", "error")
            return redirect(url_for("update_mobile"))

        conn = get_connection()

        # Check duplicate mobile
        existing = conn.execute(
            "SELECT id FROM users WHERE mobile = ? AND id != ?",
            (mobile, current_user.id)
        ).fetchone()

        if existing:
            conn.close()
            flash("Mobile already registered with another account.", "error")
            return redirect(url_for("update_mobile"))

        conn.execute(
            "UPDATE users SET mobile = ?, is_mobile_verified = 0 WHERE id = ?",
            (mobile, current_user.id)
        )
        conn.commit()
        conn.close()

        # send_otp(current_user.id, mobile)
        #
        # session["otp_user_id"] = current_user.id
        #
        # flash("OTP sent for verification.", "success")
        # return redirect(url_for("verify_otp"))

        flash("Mobile updated successfully.", "success")
        return redirect(url_for("dashboard"))

    return render_template("update_mobile.html")

# -------------------- ENFORCE MOBILE VERIFICATION WHILE USER REGISTERATION --------------------
def mobile_verified_required(f):
    # @wraps(f)
    # def decorated_function(*args, **kwargs):
    #     if not current_user.is_authenticated:
    #         return redirect(url_for("login"))
    #
    #     if not current_user.mobile:
    #         return redirect(url_for("update_mobile"))
    #
    #     if current_user.is_mobile_verified == 0:
    #         session["otp_user_id"] = current_user.id
    #         return redirect(url_for("verify_otp"))
    #
    #     return f(*args, **kwargs)
    # return decorated_function
    return f

# ---------------- Uniqueness Check function for entered text -------------- #
def normalize_text_entered(text_entered: str) -> str:
    return unicodedata.normalize("NFKC", text_entered.strip())

# ---------------- Add Extend Session ---------------- #
@app.route("/extend-session", methods=["POST"])
@login_required
def extend_session():
    session.permanent = True
    return jsonify(status="extended")

# -------------------- LOGOUT --------------------
@app.route("/logout")
@login_required
def logout():
    logout_user()
    session.clear()
    return redirect(url_for("login"))

# -------------------- REGISTER --------------------
@app.route("/register", methods=["GET", "POST"])
def register():

    if request.method == "POST":
        username = request.form["username"].strip().lower()
        password = request.form["password"]
        mobile = request.form.get("mobile", "").strip()

        # ------------ Mobile Validation ----------------------
        if not mobile:
            flash("Mobile number is required", "error")
            return redirect(url_for("register"))

        if not mobile.isdigit() or len(mobile) != 10 or mobile[0] not in "6789":
            flash("Enter valid 10-digit mobile number", "error")
            return redirect(url_for("register"))

        # Block reserved usernames
        if username == "admin":
            flash("This username is reserved. Please choose another.", "error")
            return redirect(url_for("register"))

        conn = get_connection()

        # -------------- Check if user already exists  ------------
        existing_user = conn.execute(
            "SELECT 1 FROM users WHERE username = ?",
            (username,)
        ).fetchone()

        if existing_user:
            conn.close()
            flash("Username already exists. Please choose another.", "error")
            return redirect(url_for("register"))

        # ----------- Check duplicate mobile-------------
        existing_mobile = conn.execute(
            "SELECT 1 FROM users WHERE mobile = ?",
            (mobile,)
        ).fetchone()

        if existing_mobile:
            conn.close()
            flash("Mobile already registered.", "error")
            return redirect(url_for("register"))

        try:
            password_hash = generate_password_hash(password)
            conn.execute(
                "INSERT INTO users (username, password_hash, role, mobile, is_mobile_verified) VALUES (?, ?, ?, ?, 0)",
                (username, password_hash, "user", mobile)
            )
            conn.commit()

            user = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()

            conn.close()

            # ---------- Store user_id temporarily for OTP Validation
            # session["otp_user_id"] = user["id"]
            # send_otp(user["id"], mobile)
            #
            # flash("OTP sent to your mobile.", "success")
            # return redirect(url_for("verify_otp"))
            flash("Account created successfully. Please login.", "success")
            return redirect(url_for("login"))

        except sqlite3.Error as e:
            conn.close()
            print("REGISTER ERROR:", e)  # keep for dev, remove in prod
            flash("Something went wrong. Please try again.", "error")
            return redirect(url_for("register"))

    return render_template("register.html")

# -------------------- DB HELPER FUNCTIONS --------------------
def generate_otp():
    return str(random.randint(100000, 999999))

def send_otp(user_id, mobile):
    otp = generate_otp()
    expiry = datetime.now() + timedelta(minutes=5)

    conn = get_connection()
    conn.execute(
        "UPDATE users SET otp_code = ?, otp_expiry = ?, is_mobile_verified = 0 WHERE id = ?",
        (otp, expiry.isoformat(), user_id)
    )
    conn.commit()
    conn.close()

    # DEV MODE PRINT
    if app.debug:
        print(f"[DEV OTP] Mobile: {mobile} | OTP: {otp}")

    # Send SMS
    try:
        account_sid = os.environ.get("TWILIO_ACCOUNT_SID")
        auth_token = os.environ.get("TWILIO_AUTH_TOKEN")
        from_number = os.environ.get("TWILIO_PHONE_NUMBER")

        client = Client(account_sid, auth_token)

        message = client.messages.create(
            body=f"Your eTarkari OTP is {otp}. Valid for 5 minutes.",
            from_=from_number,
            to=f"+91{mobile}"
        )

        print("SMS sent:", message.sid)

    except Exception as e:
        print("SMS ERROR:", e)

# -------------------- VERIFY OTP --------------------
@app.route("/verify-otp", methods=["GET", "POST"])
def verify_otp():
    if "otp_user_id" not in session:
        flash("Session expired. Please register/login again.", "error")
        return redirect(url_for("login"))

    user_id = session["otp_user_id"]

    if request.method == "POST":
        entered_otp = request.form.get("otp", "").strip()

        if not entered_otp.isdigit() or len(entered_otp) != 6:
            flash("Enter valid 6-digit OTP.", "error")
            return redirect(url_for("verify_otp"))

        conn = get_connection()
        user = conn.execute(
            "SELECT otp_code, otp_expiry FROM users WHERE id = ?",
            (user_id,)
        ).fetchone()

        if not user:
            conn.close()
            flash("User not found.", "error")
            return redirect(url_for("login"))

        # -------- OTP Expiry Check ----------
        if user["otp_expiry"] is None:
            conn.close()
            flash("OTP expired. Please request new OTP.", "error")
            return redirect(url_for("verify_otp"))

        expiry_time = datetime.fromisoformat(user["otp_expiry"])

        if datetime.now() > expiry_time:
            conn.close()
            flash("OTP expired. Please request new OTP.", "error")
            return redirect(url_for("verify_otp"))

        # -------- OTP Match Check ----------
        if entered_otp != user["otp_code"]:
            conn.close()
            flash("Invalid OTP.", "error")
            return redirect(url_for("verify_otp"))

        # -------- Mark Verified ----------
        conn.execute(
            """
            UPDATE users 
            SET is_mobile_verified = 1,
                otp_code = NULL,
                otp_expiry = NULL
            WHERE id = ?
            """,
            (user_id,)
        )
        conn.commit()
        conn.close()

        session.pop("otp_user_id", None)

        flash("Mobile verified successfully. Please login.", "success")
        return redirect(url_for("login"))

    return render_template("verify_otp.html")

# -------------------- RESEND OTP --------------------
@app.route("/resend-otp")
def resend_otp():
    if "otp_user_id" not in session:
        flash("Session expired.", "error")
        return redirect(url_for("login"))

    user_id = session["otp_user_id"]

    conn = get_connection()
    user = conn.execute(
        "SELECT mobile FROM users WHERE id = ?",
        (user_id,)
    ).fetchone()
    conn.close()

    if not user:
        flash("User not found.", "error")
        return redirect(url_for("login"))

    send_otp(user_id, user["mobile"])

    flash("New OTP sent.", "success")
    return redirect(url_for("verify_otp"))

# -------------------- FORGOT PASSWORD --------------------
@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if request.method == "POST":
        username = request.form["username"].strip().lower()

        conn = get_connection()
        user = conn.execute(
            "SELECT id FROM users WHERE username = ?",
            (username,)
        ).fetchone()
        conn.close()

        if not user:
            flash("Username does not exist.", "error")
            return redirect(url_for("forgot_password"))

        # store user temporarily in session
        session["reset_user_id"] = user["id"]
        return redirect(url_for("reset_password"))

    return render_template("forgot_password.html")

# -------------------- RESET PASSWORD --------------------
@app.route("/reset-password", methods=["GET", "POST"])
def reset_password():
    if "reset_user_id" not in session:
        flash("Invalid password reset attempt.", "error")
        return redirect(url_for("login"))

    if request.method == "POST":
        new_password = request.form["password"]
        password_hash = generate_password_hash(new_password)

        conn = get_connection()
        conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (password_hash, session["reset_user_id"])
        )
        conn.commit()
        conn.close()

        session.pop("reset_user_id", None)
        flash("Password reset successfully. Please login.", "success")
        return redirect(url_for("login"))

    return render_template("reset_password.html")

# -------------------- DASHBOARD --------------------
@app.route("/dashboard")
@login_required
# @mobile_verified_required
def dashboard():
    return render_template(
        "dashboard_home.html",
        username=current_user.username
    )

# --------------------- FARMER TRANSACTIONS ----------------
@app.route("/farmer-transactions", methods=["GET"])
@login_required
def farmer_transactions():

    conn = get_connection()

    farmers = conn.execute(
        """
        SELECT farmer_id, farmer_name
        FROM farmer_master
        WHERE user_id = ?
          AND is_active = 1
        ORDER BY farmer_name
        """,
        (current_user.id,)
    ).fetchall()

    items = conn.execute(
        """
        SELECT item_id, item_name, aadat
        FROM item_master
        WHERE user_id = ?
          AND is_active = 1
        ORDER BY item_name
        """,
        (current_user.id,)
    ).fetchall()

    # Check if draft already exists
    draft_bill = conn.execute("""
        SELECT DISTINCT bill_no
        FROM draft_order_details_farmer
            WHERE user_id = ?
            ORDER BY bill_no DESC
            LIMIT 1
        """, (current_user.id,)).fetchone()

    if draft_bill:
        bill_no = draft_bill["bill_no"]
    else :
        bill_no = conn.execute("""
        SELECT COALESCE(MAX(bill_no), 0) + 1
        FROM bill_details_farmer
        WHERE user_id = ?
        """,
        (current_user.id,)
    ).fetchone()[0]

    bill_header = conn.execute("""
                               SELECT farmer_id
                               FROM draft_order_details_farmer
                               WHERE user_id = ? AND bill_no = ?
                                   LIMIT 1
                               """, (current_user.id, bill_no)).fetchone()

    # Load Draft Items
    draft_items = conn.execute("""
        SELECT d.draft_id, d.item_id, d.item_name, d.qty, d.rate, d.price, i.aadat
        FROM draft_order_details_farmer d
        JOIN item_master i
            ON d.item_id = i.item_id
        WHERE d.user_id = ? AND d.bill_no = ?
        ORDER BY d.draft_id
    """, (current_user.id, bill_no)).fetchall()

    conn.close()

    return render_template(
        "farmer_transactions.html",
        bill_no=bill_no,
        farmers=farmers,
        items=items,
        draft_items=draft_items,
        # selected_farmer_id=bill["farmer_id"] if bill else None
        bill_header=bill_header
    )

@app.route("/draft/add-farmer-item", methods=["POST"])
@login_required
def draft_add_farmer_item():

    data = request.get_json()
    if not data:
        return jsonify(status="invalid_json"), 400

    conn = get_connection()
    cur = conn.cursor()

    try:
        cur.execute("""
            INSERT INTO draft_order_details_farmer
            (user_id, bill_no, farmer_id, item_id, item_name, qty, rate, price)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            current_user.id,
            data["bill_no"],
            data["farmer_id"],
            data["item_id"],
            data["item_name"],
            data["qty"],
            data["rate"],
            data["price"]
        ))

        draft_id = cur.lastrowid
        conn.commit()
    finally:
        conn.close()

    return jsonify(status="ok", draft_id=draft_id)

@app.route("/draft/delete-farmer-items", methods=["POST"])
@login_required
def draft_delete_farmer_items():
    data = request.get_json()
    draft_ids = data.get("draft_ids", [])

    # Convert to real ints (CRITICAL)
    try:
        draft_ids = [int(x) for x in draft_ids]
    except:
        return jsonify(status="bad_ids"), 400

    if not draft_ids:
        return jsonify(status="no_items")

    conn = get_connection()

    for draft_id in draft_ids:
        conn.execute("""
            DELETE FROM draft_order_details_farmer
            WHERE user_id = ? AND draft_id = ?
                """, (current_user.id, draft_id))

    conn.commit()
    conn.close()

    return jsonify(status= "ok")

@app.route("/save-farmer-bill", methods=["POST"])
@login_required
def save_farmer_bill():
    conn = get_connection()

    # 🔒 STEP 3: REAL bill number locking
    bill_no = conn.execute(
        """
        SELECT COALESCE(MAX(bill_no), 0) + 1
        FROM bill_details_farmer
        WHERE user_id = ?
        """,
        (current_user.id,)
    ).fetchone()[0]

    # collect form data
    farmer_id = request.form["farmer_id"]
    bill_date = request.form["bill_date"]
    gross_amount = request.form["gross_amount"]
    total_charges = request.form["total_charges"]
    net_amount = request.form["net_amount"]

    conn.execute(
        """
        INSERT INTO bill_details_farmer (
            user_id, bill_no, bill_date,
            farmer_id, gross_amount,
            total_charges, net_amount
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            current_user.id,
            bill_no,
            bill_date,
            farmer_id,
            gross_amount,
            total_charges,
            net_amount
        )
    )

    conn.commit()
    conn.close()

    return redirect(url_for("farmer_transactions"))

# --------------------- VENDOR TRANSACTIONS ----------------
@app.route("/vendor-transactions", methods=["GET"])
@login_required
def vendor_transactions():
    conn = get_connection()

    vendors = conn.execute(
        """
        SELECT vendor_id, vendor_name
        FROM vendor_master
        WHERE user_id = ?
          AND is_active = 1
        ORDER BY vendor_name
        """,
        (current_user.id,)
    ).fetchall()

    items = conn.execute(
        """
        SELECT item_id, item_name, aadat
        FROM item_master
        WHERE user_id = ?
          AND is_active = 1
        ORDER BY item_name
        """,
        (current_user.id,)
    ).fetchall()

    # Check if draft already exists
    draft_bill = conn.execute("""
        SELECT DISTINCT bill_no
        FROM draft_order_details_vendor
            WHERE user_id = ?
            ORDER BY bill_no DESC
            LIMIT 1
        """, (current_user.id,)).fetchone()

    if draft_bill:
        bill_no = draft_bill["bill_no"]
    else :
        bill_no = conn.execute("""
        SELECT COALESCE(MAX(bill_no), 0) + 1
        FROM bill_details_vendor
        WHERE user_id = ?
        """,
        (current_user.id,)
    ).fetchone()[0]

    bill_header = conn.execute("""
                               SELECT vendor_id
                               FROM draft_order_details_vendor
                               WHERE user_id = ? AND bill_no = ?
                                   LIMIT 1
                               """, (current_user.id, bill_no)).fetchone()

    # Load Draft Items
    draft_items = conn.execute("""
        SELECT d.draft_id, d.item_id, d.item_name, d.qty, d.rate, d.price, i.aadat
        FROM draft_order_details_vendor d
        JOIN item_master i
            ON d.item_id = i.item_id
        WHERE d.user_id = ? AND d.bill_no = ?
        ORDER BY d.draft_id
    """, (current_user.id, bill_no)).fetchall()

    conn.close()

    return render_template(
        "vendor_transactions.html",
        bill_no=bill_no,
        vendors=vendors,
        items=items,
        draft_items=draft_items,
        # selected_vendor_id=bill["vendor_id"] if bill else None
        bill_header=bill_header
    )

@app.route("/draft/add-vendor-item", methods=["POST"])
@login_required
def draft_add_vendor_item():
    data = request.get_json()
    if not data:
        return jsonify(status="invalid_json"), 400

    conn = get_connection()
    cur = conn.cursor()

    try:
        cur.execute("""
            INSERT INTO draft_order_details_vendor
            (user_id, bill_no, vendor_id, item_id, item_name, qty, rate, price)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            current_user.id,
            data["bill_no"],
            data["vendor_id"],
            data["item_id"],
            data["item_name"],
            data["qty"],
            data["rate"],
            data["price"]
        ))

        draft_id = cur.lastrowid
        conn.commit()
    finally:
        conn.close()

    return jsonify(status="ok", draft_id=draft_id)

@app.route("/draft/delete-vendor-items", methods=["POST"])
@login_required
def draft_delete_vendor_items():
    data = request.get_json()
    draft_ids = data.get("draft_ids", [])

    # Convert to real ints (CRITICAL)
    try:
        draft_ids = [int(x) for x in draft_ids]
    except:
        return jsonify(status="bad_ids"), 400

    if not draft_ids:
        return jsonify(status="no_items")

    conn = get_connection()

    for draft_id in draft_ids:
        conn.execute("""
            DELETE FROM draft_order_details_vendor
            WHERE user_id = ? AND draft_id = ?
                """, (current_user.id, draft_id))

    conn.commit()
    conn.close()

    return jsonify(status= "ok")

@app.route("/save-vendor-bill", methods=["POST"])
@login_required
def save_vendor_bill():
    conn = get_connection()

    # 🔒 STEP 3: REAL bill number locking
    bill_no = conn.execute(
        """
        SELECT COALESCE(MAX(bill_no), 0) + 1
        FROM bill_details_vendor
        WHERE user_id = ?
        """,
        (current_user.id,)
    ).fetchone()[0]

    # collect form data
    vendor_id = request.form["vendor_id"]
    bill_date = request.form["bill_date"]
    gross_amount = request.form["gross_amount"]
    total_charges = request.form["total_charges"]
    net_amount = request.form["net_amount"]

    conn.execute(
        """
        INSERT INTO bill_details_vendor (
            user_id, bill_no, bill_date,
            vendor_id, gross_amount,
            total_charges, net_amount
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            current_user.id,
            bill_no,
            bill_date,
            vendor_id,
            gross_amount,
            total_charges,
            net_amount
        )
    )

    conn.commit()
    conn.close()

    return redirect(url_for("vendor_transactions"))

@app.route("/vendor/pending/<int:vendor_id>/<int:bill_no>")
@login_required
def vendor_pending(vendor_id, bill_no):

    conn = get_connection()

    row = conn.execute("""
            SELECT COALESCE(pending_amount, 0)
            FROM vendor_master
            WHERE vendor_id = ? AND user_id = ?
        """, (vendor_id,current_user.id)).fetchone()

    conn.close()

    pending = row[0] if row else 0

    return {
        "pending_amount": round(pending, 2)
    }

# ---------------- FARMER DETAILS MANAGEMENT -------------------
@app.route("/farmers")
@login_required
def farmer_list():
    conn = get_connection()
    farmers = conn.execute(
        """
        SELECT farmer_id, farmer_name, farmer_mobile, farmer_city
        FROM farmer_master
        WHERE user_id = ?
          AND is_active = 1
        ORDER BY farmer_name
        """,
        (current_user.id,)
    ).fetchall()
    conn.close()

    return render_template("farmer_list.html", farmers=farmers)

@app.route("/farmers/add", methods=["GET", "POST"])
@login_required
def farmer_add():
    if request.method == "GET":
        return render_template("farmer_form.html", mode="add")

    try:
        raw_name = request.form["farmer_name"]
        if not raw_name:
            return jsonify(status="error",
                           message = "शेतकऱ्याचे नाव आवश्यक आहे."
                           ), 400
        farmer_id = request.form.get("farmer_id")
        farmer_name = normalize_text_entered(raw_name)

        mobile = request.form["farmer_mobile"].strip()
        city = request.form["farmer_city"].strip()

        conn = get_connection()
        cur = conn.cursor()

        cur.execute("""
            SELECT farmer_id, is_active FROM farmer_master
                WHERE farmer_name = ? AND user_id = ?
        """, (farmer_name, current_user.id))
        row = cur.fetchone()

        ## Duplicate and existing active farmer
        if row and row["is_active"] == 1 :
            if not farmer_id or int(row["farmer_id"]) != int(farmer_id):
                return jsonify(
                    status="exists_active",
                    message="हा शेतकरी आधीपासून अस्तित्वात आहे. शेतकऱ्याचे नाव बदलून पुन्हा प्रयत्न करा."
                )

        ## Duplicate but deleted farmer
        if row and row["is_active"] == 0 :
            return jsonify(
                status="exists_deleted",
                message ="हा शेतकरी आधी Delete केला होता. पुन्हा Activate करायचा आहे का?",
                farmer_id = row["farmer_id"]
            )

        if mobile and not mobile.isdigit():
            return jsonify(
                status="error",
                message="मोबाईल नंबर फक्त इंग्रजी अंकांत (0–9) असावा."
            ), 400

        ## Update farmer information
        if farmer_id:
            cur.execute("""
                UPDATE farmer_master
                SET farmer_mobile = ?, farmer_city = ?
                WHERE farmer_id = ? AND user_id = ?
            """, (mobile, city, farmer_id, current_user.id)
            )
            conn.commit()
            conn.close()
            return jsonify(
                status="updated",
                message="शेतकरी माहिती यशस्वीरित्या Update केली."
            )

        ## New Farmer Registeration
        cur.execute(
            """
            INSERT INTO farmer_master (user_id, farmer_name, farmer_mobile, farmer_city)
            VALUES (?, ?, ?, ?)
            """, (current_user.id, raw_name, mobile, city)
        )
        conn.commit()
        conn.close()

        return jsonify(
            status = "created",
            message = "शेतकरी यशस्वीरित्या Save केला."
        )

    except Exception as e:
        print("Farmer Add Error:", e)
        return jsonify(
            status = "Error",
            message = "Something went wrong."
        ), 500

@app.route("/farmer/reactivate", methods=["POST"])
@login_required
def farmer_reactivate():
    data = request.get_json(silent=True)
    if not data or "farmer_id" not in data:
        return jsonify(status="error",
                       message="Invalid request"
                       ), 400

    farmer_id = data["farmer_id"]
    mobile = data.get("farmer_mobile", "").strip()
    city = data.get("farmer_city", "").strip()

    conn = get_connection()
    conn.execute("""
        UPDATE farmer_master SET is_active = 1, farmer_mobile = ?, farmer_city = ?
            WHERE farmer_id = ? AND user_id = ?
    """, (mobile, city, farmer_id, current_user.id))

    conn.commit()
    conn.close()

    return jsonify(status="reactivated",
                   message="Farmer reactivated successfully")

@app.route("/farmers/edit/<int:farmer_id>", methods=["GET", "POST"])
@login_required
def farmer_edit(farmer_id):
    conn = get_connection()

    farmer = conn.execute("""
        SELECT * FROM farmer_master
        WHERE farmer_id = ? AND user_id = ?
    """, (farmer_id, current_user.id)).fetchone()
    conn.close()

    if not farmer:
        flash("शेतकरी सापडला नाही", "error")
        return redirect(url_for("farmer_list"))

    return render_template("farmer_form.html", mode="edit", farmer=farmer)

@app.route("/farmers/delete/<int:farmer_id>", methods=["POST"])
@login_required
def farmer_delete(farmer_id):
    conn = get_connection()
    conn.execute(
        """
        UPDATE farmer_master
        SET is_active = 0
        WHERE farmer_id = ? AND user_id = ?
        """,
        (farmer_id, current_user.id)
    )
    conn.commit()
    conn.close()

    flash("शेतकरी हटवला गेला", "success")
    return redirect(url_for("farmer_list"))

# ---------------- VENDOR DETAILS MANAGEMENT -------------------
@app.route("/vendors")
@login_required
def vendor_list():
    conn = get_connection()
    vendors = conn.execute(
        """
        SELECT vendor_id, vendor_name, vendor_mobile, vendor_city, pending_amount
        FROM vendor_master
        WHERE user_id = ?
          AND is_active = 1
        ORDER BY vendor_name
        """,
        (current_user.id,)
    ).fetchall()
    conn.close()

    return render_template("vendor_list.html", vendors=vendors)

@app.route("/vendors/add", methods=["GET", "POST"])
@login_required
def vendor_add():
    if request.method == "GET":
        return render_template("vendor_form.html", mode="add")

    try:
        raw_name = request.form["vendor_name"]
        if not raw_name:
            return jsonify(status="error",
                           message = "व्यापाऱ्याचे नाव आवश्यक आहे."
                           ), 400
        vendor_id = request.form.get("vendor_id")
        vendor_name = normalize_text_entered(raw_name)

        mobile = request.form["vendor_mobile"].strip()
        city = request.form["vendor_city"].strip()
        pending = request.form.get("pending_amount", 0) or 0

        conn = get_connection()
        cur = conn.cursor()

        cur.execute("""
            SELECT vendor_id, is_active FROM vendor_master
                WHERE vendor_name = ? AND user_id = ?
        """, (vendor_name, current_user.id))
        row = cur.fetchone()

        ## Duplicate and existing active vendor
        if row and row["is_active"] == 1 :
            if not vendor_id or int(row["vendor_id"]) != int(vendor_id):
                return jsonify(
                    status="exists_active",
                    message="हा व्यापारी आधीपासून अस्तित्वात आहे. व्यापाऱ्याचे नाव बदलून पुन्हा प्रयत्न करा."
                )

        ## Duplicate but deleted vendor
        if row and row["is_active"] == 0 :
            return jsonify(
                status="exists_deleted",
                message ="हा व्यापारी आधी Delete केला होता. पुन्हा Activate करायचा आहे का?",
                vendor_id = row["vendor_id"]
            )

        if mobile and not mobile.isdigit():
            return jsonify(
                status="error",
                message="मोबाईल नंबर फक्त इंग्रजी अंकांत (0–9) असावा."
            ), 400

        ## Update vendor information
        if vendor_id:
            # 🔎 Check if vendor has any finalized bills
            cur.execute("""
                    SELECT 1
                    FROM bill_details_vendor
                    WHERE vendor_id = ?
                    LIMIT 1
                """, (vendor_id,))
            bill_exists = cur.fetchone()

            # 🚨 If any bill exists → block pending update completely
            if bill_exists:
                cur.execute("""
                    UPDATE vendor_master
                    SET vendor_mobile = ?, vendor_city = ?
                    WHERE vendor_id = ? AND user_id = ?
                """, (mobile, city, vendor_id, current_user.id)
                )
                conn.commit()
                conn.close()
                return jsonify(
                    status="updated",
                    message="व्यापारी माहिती यशस्वीरित्या Update केली."
                )

            # ✅ No bills yet → allow full update including pending
            cur.execute("""
                UPDATE vendor_master
                SET vendor_mobile = ?,
                    vendor_city = ?,
                    pending_amount = ?
                WHERE vendor_id = ? AND user_id = ?
            """, (mobile, city, pending, vendor_id, current_user.id))

            conn.commit()
            conn.close()

            return jsonify(
                status="updated",
                message="व्यापारी माहिती यशस्वीरित्या Update केली."
            )

        ## New vendor Registeration
        cur.execute(
            """
            INSERT INTO vendor_master (user_id, vendor_name, vendor_mobile, vendor_city, pending_amount)
            VALUES (?, ?, ?, ?, ?)
            """, (current_user.id, raw_name, mobile, city, pending)
        )
        conn.commit()
        conn.close()

        return jsonify(
            status = "created",
            message = "व्यापारी यशस्वीरित्या Save केला."
        )

    except Exception as e:
        print("vendor Add Error:", e)
        return jsonify(
            status = "Error",
            message = "Something went wrong."
        ), 500

@app.route("/vendor/reactivate", methods=["POST"])
@login_required
def vendor_reactivate():
    data = request.get_json(silent=True)
    if not data or "vendor_id" not in data:
        return jsonify(status="error",
                       message="Invalid request"
                       ), 400

    vendor_id = data["vendor_id"]
    mobile = data.get("vendor_mobile", "").strip()
    city = data.get("vendor_city", "").strip()

    conn = get_connection()
    conn.execute("""
        UPDATE vendor_master SET is_active = 1, vendor_mobile = ?, vendor_city = ?
            WHERE vendor_id = ? AND user_id = ?
    """, (mobile, city, vendor_id, current_user.id))

    conn.commit()
    conn.close()

    return jsonify(status="reactivated",
                   message="vendor reactivated successfully")

@app.route("/vendors/edit/<int:vendor_id>", methods=["GET", "POST"])
@login_required
def vendor_edit(vendor_id):
    conn = get_connection()

    # Fetch vendor (CORRECT WAY)
    vendor = conn.execute("""
        SELECT * FROM vendor_master
        WHERE vendor_id = ? AND user_id = ?
    """, (vendor_id, current_user.id)).fetchone()

    if not vendor:
        conn.close()
        flash("व्यापारी सापडला नाही", "error")
        return redirect(url_for("vendor_list"))

    # 🔎 Check if bills exist
    bill_exists = conn.execute("""
        SELECT 1 FROM bill_details_vendor
        WHERE vendor_id = ?
        LIMIT 1
    """, (vendor_id,)).fetchone()

    has_bill = bill_exists is not None

    conn.close()

    return render_template(
        "vendor_form.html",
        mode="edit",
        vendor=vendor,
        has_bill=has_bill
    )

@app.route("/vendors/delete/<int:vendor_id>", methods=["POST"])
@login_required
def vendor_delete(vendor_id):
    conn = get_connection()
    conn.execute(
        """
        UPDATE vendor_master
        SET is_active = 0
        WHERE vendor_id = ? AND user_id = ?
        """,
        (vendor_id, current_user.id)
    )
    conn.commit()
    conn.close()

    flash("व्यापारी हटवला गेला", "success")
    return redirect(url_for("vendor_list"))

# ---------------- ITEM DETAILS MANAGEMENT -------------------
@app.route("/items")
@login_required
def item_list():
    conn = get_connection()
    items = conn.execute(
        """
        SELECT item_id, item_name, aadat
        FROM item_master
        WHERE user_id = ?
          AND is_active = 1
        ORDER BY item_name
        """,
        (current_user.id,)
    ).fetchall()
    conn.close()

    source = request.args.get('source', 'farmer')

    return render_template("item_list.html", items=items, source=source)

@app.route("/items/add", methods=["GET", "POST"])
@login_required
def item_add():
    if request.method == "GET":
        return render_template("item_form.html", mode="add")

    try:
        raw_name = request.form["item_name"].strip()
        if not raw_name:
            return jsonify(status="error", message="शेतीमालाचे नाव आवश्यक आहे."), 400

        item_id = request.form.get("item_id")
        item_name = normalize_text_entered(raw_name)
        aadat = float(request.form.get("aadat", 0) or 0)

        conn = get_connection()
        cur = conn.cursor()

        # 🔍 Check existing item
        cur.execute("""
            SELECT item_id, is_active
            FROM item_master
            WHERE item_name = ? AND user_id = ?
        """, (item_name, current_user.id))
        row = cur.fetchone()

        # ❌ Active duplicate
        if row and row["is_active"] == 1:
            if not item_id or int(row["item_id"]) != int(item_id):
                return jsonify(
                    status="exists_active", message="हा शेतीमाल आधीपासून अस्तित्वात आहे."
                )

        # ⚠ Deleted item → Reactivate
        if row and row["is_active"] == 0:
            return jsonify(
                status="exists_deleted", message="हा शेतीमाल आधी Delete केला होता. पुन्हा Activate करायचा आहे का?",
                item_id=row["item_id"]
            )

        # 🔄 UPDATE (edit mode)
        if item_id:
            cur.execute("""
                UPDATE item_master
                SET aadat = ?
                WHERE item_id = ? AND user_id = ?
            """, (aadat, item_id, current_user.id))

            conn.commit()
            conn.close()

            return jsonify(status="updated", message="शेतीमाल माहिती यशस्वीरित्या Update केली.")

        # ✅ New item
        cur.execute("""
            INSERT INTO item_master (user_id, item_name, aadat, is_active)
            VALUES (?, ?, ?, 1)
        """, (current_user.id, raw_name, aadat))

        conn.commit()
        conn.close()

        return jsonify(status="created", message="शेतीमाल यशस्वीरित्या Save केला.")

    except Exception as e:
        print("Item Add Error:", e)
        return jsonify(status="error", message="काहीतरी चूक झाली."), 500

@app.route("/item/reactivate", methods=["POST"])
@login_required
def item_reactivate():
    data = request.get_json(silent=True)
    if not data or "item_id" not in data:
        return jsonify(status="error", message="Invalid request"), 400

    item_id = data["item_id"]
    aadat = float(data.get("aadat", 0) or 0)

    conn = get_connection()
    conn.execute("""
        UPDATE item_master
        SET is_active = 1, aadat = ?
        WHERE item_id = ? AND user_id = ?
    """, (aadat, item_id, current_user.id))
    conn.commit()
    conn.close()

    return jsonify(status="reactivated",
                   message="शेतीमाल पुन्हा सक्रिय केला.")

@app.route("/items/edit/<int:item_id>", methods=["GET", "POST"])
@login_required
def item_edit(item_id):
    conn = get_connection()

    item = conn.execute("""
        SELECT * FROM item_master
        WHERE item_id = ? AND user_id = ?
        """, (item_id, current_user.id)).fetchone()

    if not item:
        conn.close()
        flash("शेतीमाल सापडला नाही", "error")
        return redirect(url_for("item_list"))

    conn.close()
    return render_template("item_form.html", mode="edit", item=item)

@app.route("/items/delete/<int:item_id>", methods=["POST"])
@login_required
def item_delete(item_id):
    conn = get_connection()
    conn.execute(
        """
        UPDATE item_master
        SET is_active = 0
        WHERE item_id = ? AND user_id = ?
        """,
        (item_id, current_user.id)
    )
    conn.commit()
    conn.close()

    flash("शेतीमाल हटवला गेला", "success")
    return redirect(url_for("item_list"))

# -------------- Farmer PRINT Billboard ------------------
@app.route("/farmer-bill/finalize", methods=["POST"])
@login_required
def finalize_farmer_bill():
    data = request.get_json()
    bill_date = date.today().isoformat()
    bill_no = data["bill_no"]

    hamali = float(data["hamali"])
    tolai = float(data["tolai"])
    motor_bhade = float(data["motor_bhade"])
    uchal = float(data["uchal"])
    total_charges = float(data["total_charges"])
    gross = float(data["gross_amount"])
    net = float(data["net_amount"])

    conn = get_connection()
    try:
        conn.execute("BEGIN")

        # Draft rows
        draft_rows = conn.execute("""
            SELECT farmer_id, item_id, item_name, qty, rate, price
            FROM draft_order_details_farmer
            WHERE user_id = ? AND bill_no = ?
        """, (current_user.id, bill_no)).fetchall()

        if not draft_rows:
            conn.rollback()
            return jsonify(status="empty"), 400

        farmer_id = draft_rows[0]["farmer_id"]

        # Bill header
        conn.execute("""
             INSERT INTO bill_details_farmer
             (user_id, bill_no, bill_date, farmer_id, gross_amount, total_charges, net_amount,
              hamali, tolai, motor_bhade, uchal, status)
             VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'FINAL') ON CONFLICT(user_id, bill_no)
            DO
             UPDATE SET
                 farmer_id = excluded.farmer_id,
                 gross_amount = excluded.gross_amount,
                 total_charges = excluded.total_charges,
                 net_amount = excluded.net_amount,
                 hamali = excluded.hamali,
                 tolai = excluded.tolai,
                 motor_bhade = excluded.motor_bhade,
                 uchal = excluded.uchal,
                 status = 'FINAL'
             """, (
                 current_user.id, bill_no, bill_date, farmer_id,
                 gross, total_charges, net,
                 hamali, tolai, motor_bhade, uchal
             ))

        # Line items
        for r in draft_rows:
            conn.execute("""
                INSERT INTO order_details_farmer
                (user_id, bill_no, farmer_id, item_id, item_name, qty, rate, price)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                current_user.id, bill_no, farmer_id,
                r["item_id"], r["item_name"], r["qty"], r["rate"], r["price"]
            ))

        # Delete draft
        conn.execute("""
            DELETE FROM draft_order_details_farmer
            WHERE user_id = ? AND bill_no = ?
        """, (current_user.id, bill_no))

        # Load final bill
        bill = conn.execute("""
                            SELECT b.bill_no,
                                   b.bill_date,
                                   f.farmer_name,
                                   b.hamali,
                                   b.tolai,
                                   b.motor_bhade,
                                   b.uchal,
                                   b.total_charges,
                                   b.gross_amount,
                                   b.net_amount
                            FROM bill_details_farmer b
                                     JOIN farmer_master f ON b.farmer_id = f.farmer_id
                            WHERE b.user_id = ?
                              AND b.bill_no = ?
                            """, (current_user.id, bill_no)).fetchone()

        items = conn.execute("""
                             SELECT o.item_name, o.qty, o.rate, o.price, IFNULL(i.aadat, 0) AS aadat
                             FROM order_details_farmer o
                                      LEFT JOIN item_master i ON o.item_id = i.item_id AND i.user_id = o.user_id
                             WHERE o.user_id = ?
                               AND o.bill_no = ?
                             """, (current_user.id, bill_no)).fetchall()

        total_aadat = sum(row["aadat"] for row in items)

        # 🔥 Generate PDF
        pdf_path = generate_farmer_bill_pdf(bill, items, total_aadat, current_user.id)

        # Save pdf path
        conn.execute("""
                     UPDATE bill_details_farmer
                     SET pdf_path = ?
                     WHERE user_id = ?
                       AND bill_no = ?
                     """, (pdf_path, current_user.id, bill_no))

        conn.commit()
        return jsonify(status="ok")

    except Exception as e:
        conn.rollback()
        import traceback
        traceback.print_exc()     # prints full SQL error
        return jsonify(error=str(e)), 500

    finally:
        conn.close()

@app.route("/farmer-bill/print/<int:bill_no>")
@login_required
def print_farmer_bill(bill_no):
    paper = request.args.get("paper", "80") # default 80 mm

    conn = get_connection()

    bill = conn.execute("""
        SELECT
            b.bill_no,
            b.bill_date,
            f.farmer_name,
            b.hamali,
            b.tolai,
            b.motor_bhade,
            b.uchal,
            b.total_charges,
            b.gross_amount,
            b.net_amount        
        FROM bill_details_farmer b        
        JOIN farmer_master f ON b.farmer_id = f.farmer_id        
        WHERE b.user_id = ? AND b.bill_no = ?
    """, (current_user.id, bill_no)).fetchone()

    if not bill:
        conn.close()
        return "Bill not found", 404

    items = conn.execute("""
        SELECT o.item_name, o.qty, o.rate, o.price, IFNULL(i.aadat, 0) AS aadat
        FROM order_details_farmer o
        LEFT JOIN item_master i ON o.item_id = i.item_id AND i.user_id = o.user_id
        WHERE o.user_id = ? AND o.bill_no = ?
    """, (current_user.id, bill_no)).fetchall()

    total_aadat = sum(row["aadat"] for row in items)

    conn.close()

    return render_template("farmer_bill_print.html", bill=bill, items=items, total_aadat=total_aadat,
                           paper=paper)

def generate_farmer_bill_pdf(bill, items, total_aadat, user_id):
    total_aadat = sum(row["aadat"] for row in items)

    html = render_template("farmer_bill_print.html", bill=bill,
                           items=items, total_aadat=total_aadat)

    folder = "static/farmer/bills"
    os.makedirs(folder, exist_ok=True)

    pdf_path = f"{folder}/bill_{user_id}_{bill['bill_no']}.pdf"

    config = get_pdfkit_config()

    options = {
        "page-width": "80mm",
        "margin-top": "2mm",
        "margin-bottom": "5mm",
        "margin-left": "2mm",
        "margin-right": "2mm",
        "zoom": "1.1",   # ⬆ increase text size ~10%
        "encoding": "UTF-8",
        "disable-smart-shrinking": ""
    }

    pdfkit.from_string(html, pdf_path, configuration=config, options=options)

    return pdf_path

@app.route("/next-bill-no")
@login_required
def next_bill_no():
    conn = get_connection()
    next_no = conn.execute("""
        SELECT COALESCE(MAX(bill_no),0)+1
        FROM bill_details_farmer
            WHERE user_id = ?
                """, (current_user.id,)).fetchone()[0]
    conn.close()

    return jsonify(bill_no=next_no)

# -------- VENDOR PRINT Billboard ---------------------------
@app.route("/vendor-bill/finalize", methods=["POST"])
@login_required
def finalize_vendor_bill():
    data = request.get_json()
    bill_date = date.today().isoformat()
    bill_no = data["bill_no"]

    aadat = float(data.get("aadat", 0))
    paid_amount = float(data.get("paid_amount", 0))
    gross = float(data.get("gross_amount", 0))

    # Backend calculates current net safely
    current_net = gross + aadat

    conn = get_connection()
    try:
        conn.execute("BEGIN")

        # Draft rows
        draft_rows = conn.execute("""
            SELECT vendor_id, item_id, item_name, qty, rate, price
            FROM draft_order_details_vendor
            WHERE user_id = ? AND bill_no = ?
        """, (current_user.id, bill_no)).fetchall()

        if not draft_rows and paid_amount <= 0:
            conn.rollback()
            return jsonify(status="error", error="बिल रिकामे आहे."), 400

        if draft_rows:
            vendor_id = draft_rows[0]["vendor_id"]
        else:
            # Payment-only bill: get vendor_id from request
            vendor_id = data.get("vendor_id")

        # Get Actual Previous Pending Amount form Database
        row = conn.execute("""
            SELECT pending_amount FROM vendor_master
            WHERE user_id = ? AND vendor_id = ?
        """, (current_user.id, vendor_id)).fetchone()

        previous_pending = row["pending_amount"] if row and row["pending_amount"] else 0

        new_pending = previous_pending + current_net - paid_amount

        # Bill header
        conn.execute("""
            INSERT INTO bill_details_vendor
            (user_id, bill_no, bill_date, vendor_id,
             gross_amount, pending_amount, aadat, paid_amount, net_amount, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'FINAL')
            ON CONFLICT(user_id, bill_no)
            DO UPDATE SET
                vendor_id = excluded.vendor_id,
                gross_amount = excluded.gross_amount,
                pending_amount = excluded.pending_amount,
                aadat = excluded.aadat,
                paid_amount = excluded.paid_amount,
                net_amount = excluded.net_amount,
                status = 'FINAL'
        """, (
            current_user.id, bill_no, bill_date, vendor_id,
            gross, previous_pending, aadat, paid_amount, current_net
        ))

        # Update Pending amount in Vendor Master
        conn.execute("""
            UPDATE vendor_master
            SET pending_amount = ?
            WHERE user_id = ? AND vendor_id = ?
        """, (round(new_pending, 2), current_user.id, vendor_id))

        # Line items
        for r in draft_rows:
            conn.execute("""
                INSERT INTO order_details_vendor
                (user_id, bill_no, vendor_id, item_id, item_name, qty, rate, price)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                current_user.id, bill_no, vendor_id,
                r["item_id"], r["item_name"], r["qty"], r["rate"], r["price"]
            ))

        # Delete draft
        conn.execute("""
            DELETE FROM draft_order_details_vendor
            WHERE user_id = ? AND bill_no = ?
        """, (current_user.id, bill_no))

        # Load final bill
        bill = conn.execute("""
            SELECT b.bill_no,
                   b.bill_date,
                   v.vendor_name,
                   b.pending_amount,
                   b.aadat,
                   b.paid_amount,
                   b.gross_amount,
                   b.net_amount
            FROM bill_details_vendor b
            JOIN vendor_master v ON b.vendor_id = v.vendor_id
            WHERE b.user_id = ? AND b.bill_no = ?
        """, (current_user.id, bill_no)).fetchone()

        items = conn.execute("""
            SELECT item_name, qty, rate, price
            FROM order_details_vendor
            WHERE user_id = ? AND bill_no = ?
        """, (current_user.id, bill_no)).fetchall()

        upi_row = conn.execute(
            "SELECT upi_id FROM users WHERE id = ?",
            (current_user.id,)
        ).fetchone()

        upi_qr_path = None

        if upi_row and upi_row["upi_id"]:
            upi_id = upi_row["upi_id"]

            qr_folder = "static/upi"
            os.makedirs(qr_folder, exist_ok=True)

            upi_qr_path = os.path.abspath(
                os.path.join(qr_folder, f"upi_{current_user.id}.png")
            )

            if not os.path.exists(upi_qr_path):
                upi_string = f"upi://pay?pa={upi_id}&pn=eTarkari"


                qr = qrcode.QRCode(
                    version=2,
                    error_correction=qrcode.constants.ERROR_CORRECT_Q,
                    box_size=10,  # 🔥 perfect for thermal print
                    border=1
                )

                qr.add_data(upi_string)
                qr.make(fit=True)

                img = qr.make_image(fill_color="black", back_color="white")
                img.save(upi_qr_path)

        pdf_path = generate_vendor_bill_pdf(bill, items, current_user.id, upi_qr_path, new_pending)

        conn.execute("""
            UPDATE bill_details_vendor
            SET pdf_path = ?
            WHERE user_id = ? AND bill_no = ?
        """, (pdf_path, current_user.id, bill_no))

        conn.commit()
        return jsonify(status="ok")

    except Exception as e:
        conn.rollback()
        import traceback
        traceback.print_exc()
        return jsonify(status="error", error=str(e)), 500

    finally:
        conn.close()

@app.route("/vendor-bill/print/<int:bill_no>")
@login_required
def print_vendor_bill(bill_no):
    paper = request.args.get("paper", "80")  # default 80mm

    conn = get_connection()

    bill = conn.execute("""
        SELECT
            b.bill_no,
            b.bill_date,
            v.vendor_name,
            b.pending_amount,
            b.aadat,
            b.paid_amount,
            b.gross_amount,
            b.net_amount
        FROM bill_details_vendor b
        JOIN vendor_master v ON b.vendor_id = v.vendor_id
        WHERE b.user_id = ? AND b.bill_no = ?
    """, (current_user.id, bill_no)).fetchone()

    if not bill:
        conn.close()
        return "Bill not found", 404

    items = conn.execute("""
        SELECT o.item_name, o.qty, o.rate, o.price
        FROM order_details_vendor o
        WHERE o.user_id = ? AND o.bill_no = ?
    """, (current_user.id, bill_no)).fetchall()

    # 🔥 Calculate balance after payment
    opening_pending = bill["pending_amount"] or 0
    current_net = bill["net_amount"] or 0
    paid = bill["paid_amount"] or 0

    total_payable = opening_pending + current_net
    closing_balance = total_payable - paid

    conn.close()

    return render_template(
        "vendor_bill_print.html",
        bill=bill,
        items=items,
        paper=paper,
        opening_pending=opening_pending,
        current_net=current_net,
        total_payable=round(total_payable, 2),
        closing_balance=round(closing_balance, 2),
    )

def generate_vendor_bill_pdf(bill, items, user_id, upi_qr_path=None, new_pending=None):
    """
    Generate 80mm thermal PDF for vendor bill
    """

    opening_pending = bill["pending_amount"] or 0
    current_net = bill["net_amount"] or 0
    paid = bill["paid_amount"] or 0

    total_payable = opening_pending + current_net
    closing_balance = total_payable - paid

    html = render_template(
        "vendor_bill_print.html",
        bill=bill,
        items=items,
        upi_qr_path=upi_qr_path,
        opening_pending=opening_pending,
        current_net=current_net,
        total_payable=round(total_payable, 2),
        closing_balance=round(closing_balance, 2),
    )

    folder = "static/vendor/bills"
    os.makedirs(folder, exist_ok=True)

    pdf_path = f"{folder}/bill_{user_id}_{bill['bill_no']}.pdf"

    config = get_pdfkit_config()

    options = {
        "page-width": "80mm",
        "margin-top": "5mm",
        "margin-bottom": "5mm",
        "margin-left": "5mm",
        "margin-right": "5mm",
        "encoding": "UTF-8",
        "disable-smart-shrinking": "",
        "enable-local-file-access": ""
    }

    pdfkit.from_string(
        html,
        pdf_path,
        configuration=config,
        options=options
    )

    return pdf_path

@app.route("/vendor/next-bill-no")
@login_required
def next_vendor_bill_no():
    conn = get_connection()
    next_no = conn.execute("""
        SELECT COALESCE(MAX(bill_no), 0) + 1
        FROM bill_details_vendor
        WHERE user_id = ?
    """, (current_user.id,)).fetchone()[0]

    conn.close()
    return jsonify(bill_no=next_no)

# -------------------- QR Code Storage --------------------
@app.route("/settings/upi", methods=["GET", "POST"])
@login_required
def upi_settings():
    if request.method == "POST":
        upi_id = request.form["upi_id"].strip()

        conn = get_connection()
        conn.execute(
            "UPDATE users SET upi_id = ? WHERE user_id = ?",
            (upi_id, current_user.id)
        )
        conn.commit()
        conn.close()

        return "UPI saved"

    return render_template("upi_settings.html")
# def upload_upi_qr():#
#     if request.method == "POST":
#         file = request.files.get("upi_qr")
#         if not file:
#             return "No file", 400
#
#         folder = "static/upi"
#         os.makedirs(folder, exist_ok=True)
#
#         filename = f"user_{session['user_id']}.png"
#         path = os.path.join(folder, filename)
#         file.save(path)
#
#         conn = get_connection()
#         conn.execute(
#             "UPDATE users SET upi_qr_path = ? WHERE user_id = ?",
#             (path, current_user.id)
#         )
#         conn.commit()
#         conn.close()
#
#         return "QR uploaded successfully"
#
#     return render_template("upload_upi_qr.html")

def generate_upi_qr(upi_id, user_id):
    payload = f"upi://pay?pa={upi_id}&pn=Merchant"

    folder = "static/upi"
    os.makedirs(folder, exist_ok=True)

    path = f"{folder}/upi_{user_id}.png"

    img = qrcode.make(payload)
    img.save(path)

    return os.path.abspath(path)

# --------------------- Register blueprint BEFORE running app ------
app.register_blueprint(reports_bp, url_prefix="/reports")

# -------------------- APP START --------------------
if __name__ == "__main__":
    app.run(debug=True)