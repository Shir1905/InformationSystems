"""
FLYTAU - Main Application
=========================
Flask web application for flight booking system.
All database operations use the Manager classes from utils.py.
"""

from flask import Flask, render_template, redirect, request, session
from flask_session import Session
from datetime import timedelta, datetime
import mysql.connector as mdb
import re

# Import all managers and utilities from unified utils.py
from utils import (
    # Database & Auth
    db_cur, login_required, admin_required,
    # Manager Classes
    AuthManager, FlightManager, OrderManager, SeatManager, Formatters, AdminFlightManager, PlaneManager, CrewManager, ReportsManager
)

app = Flask(__name__)
app.secret_key = "dev_secret_key"
app.config.update(
    SESSION_TYPE="filesystem",
    SESSION_FILE_DIR="./flask_session_data",
    SESSION_PERMANENT=True,
    PERMANENT_SESSION_LIFETIME=timedelta(minutes=10),
    SESSION_REFRESH_EACH_REQUEST=True,
    SESSION_COOKIE_SECURE=False  # Should be True in production
)
Session(app)


# ============================================================================
# PUBLIC ROUTES
# ============================================================================

@app.route("/", methods=["GET", "POST"])
def homepage():
    """Main homepage with flight search functionality."""
    airports_list = FlightManager.get_airports()
    
    if request.method == 'POST':
        origin_input = request.form['origin']
        destination_input = request.form['destination']
        date = request.form['date']

        # Parse user input (City (Code) -> Code)
        origin = Formatters.resolve_airport_code(origin_input, airports_list)
        destination = Formatters.resolve_airport_code(destination_input, airports_list)

        # Search and format flights
        flights_data = FlightManager.search_flights(origin, destination, date if date else None)
        flights = Formatters.format_flight_results(flights_data)
        
        return render_template('flights.html', 
                               flights=flights, 
                               origin=origin, 
                               destination=destination, 
                               date=date if date else 'Any Date')

    return render_template('home_page.html', flights=None, airports=airports_list)


@app.route("/flight_board")
def flight_board():
    """Displays the full board of all upcoming active flights."""
    flights_data = FlightManager.get_all_upcoming_flights()
    flights = Formatters.format_flight_results(flights_data)
    
    return render_template('flights.html', 
                           flights=flights,
                           origin=None, 
                           destination=None, 
                           date=None)


@app.route("/register", methods=["GET", "POST"])
def register():
    """User registration route."""
    # Max birth date is 18 years ago (must be 18+ to register)
    from datetime import timedelta
    max_birth_date = (datetime.now() - timedelta(days=18*365)).strftime('%Y-%m-%d')

    if request.method == "POST":
        # Get phone count and values
        phone_count = int(request.form.get("phone_count", 1))
        phone_values = request.form.getlist("phone_num")
        
        # Check if this is an "add phone" request
        if request.form.get("add_phone"):
            # Increment phone count and re-render form with existing values
            return render_template("register.html", 
                                   today=max_birth_date,
                                   phone_count=phone_count + 1,
                                   phone_values=phone_values,
                                   # Preserve other form values
                                   form_data=request.form)
        
        # Regular registration submission
        first_name = request.form.get("first_name")
        last_name = request.form.get("last_name")
        email = request.form.get("email")
        password = request.form.get("password")
        passport_num = request.form.get("passport_num")
        birth_date = request.form.get("birth_date")
        
        # Get first phone number (required) - filter empty values
        phone_numbers = [p for p in phone_values if p and len(p) == 10]
        phone_num = phone_numbers[0] if phone_numbers else None

        # Helper to re-render with error
        def render_error(msg):
            return render_template("register.html", 
                                   error=msg, 
                                   today=max_birth_date,
                                   phone_count=phone_count,
                                   phone_values=phone_values,
                                   form_data=request.form)

        # Validate all fields
        if not all([first_name, last_name, email, phone_num, birth_date, passport_num, password]):
            return render_error("Please fill all required fields")
        
        # Validate phone numbers (10 digits each)
        for i, phone in enumerate(phone_numbers):
            if not phone.isdigit() or len(phone) != 10:
                return render_error(f"Phone #{i+1} must be exactly 10 digits")
        
        # Check if email already exists
        email_status = AuthManager.check_email_exists(email)
        if email_status == 'registered':
            return render_error("Customer already registered with this email")
        elif email_status == 'guest':
            return render_error("Email already exists in system (perhaps as Guest). Please contact support.")
        
        # Check if passport number already exists
        if AuthManager.check_passport_exists(passport_num):
            return render_error("Passport number already in use. Please use a different one.")

        # Create the new customer 
        try:
            # Prepare additional phones list (excluding the primary one if needed, but the util handles that check too)
            additional_phones = phone_numbers[1:] if len(phone_numbers) > 1 else []
            
            AuthManager.create_registered_customer_v2(
                email, first_name, last_name, phone_num, passport_num, password, birth_date, 
                additional_phones=additional_phones
            )
            
            return redirect("/login?success=Registration successful! Please login.")
        except mdb.Error as e:
            return render_error(f"Registration failed: {e}")

    return render_template("register.html", today=max_birth_date, phone_count=1, phone_values=[])


@app.route("/login", methods=["GET", "POST"])
def login():
    """User/Admin login route."""
    if request.method == "POST":
        username = request.form["username"]  # Email or Employee ID
        password = request.form["password"]
        role = request.form.get("role", "customer")

        if role == 'admin':
            # Admin login
            manager = AuthManager.authenticate_admin(username, password)
            if manager:
                session['customer_email'] = manager[0]
                session["first_name"] = manager[1]
                session["customer_type"] = "admin"
                session["is_admin"] = True
                return redirect("/admin")
            else:
                return render_template("login.html", error="Invalid Admin ID or Password", login_role='admin')
        else:
            # Customer login
            user = AuthManager.authenticate_customer(username, password)
            if user:
                session["customer_email"] = user[0]
                session["first_name"] = user[1]
                session["customer_type"] = "registered"
                session["is_admin"] = False
                return redirect("/dashboard")
            else:
                return render_template("login.html", error="Invalid Email or Password", login_role='customer')

    # GET Request
    role = request.args.get('role', 'customer')
    error = request.args.get('error')
    return render_template("login.html", login_role=role, error=error)


@app.route("/logout")
def logout():
    session.clear()
    return redirect("/")


@app.route("/lookup", methods=["GET", "POST"])
def order_lookup():
    """Guest order lookup - find booking by Order ID + Email"""
    order_data = None
    error = None
    email = None
    
    # Pre-fill email if user is logged in
    if "customer_email" in session:
        email = session["customer_email"]

    if request.method == "POST":
        order_id = request.form.get("order_id")
        email = request.form.get("email")
        
        if not order_id or not email:
            error = "Please enter both Order ID and Email."
        else:
            order_id = order_id.strip()
            email = email.strip()
            order_data = OrderManager.lookup_order_by_id_email(order_id, email)
            if not order_data:
                error = "Order not found. Please check Order ID and Email."
    
    return render_template("lookup.html", order=order_data, error=error, email=email)


# ============================================================================
# CUSTOMER ROUTES
# ============================================================================

@app.route("/dashboard")
@login_required
def customer_dashboard():
    """Customer dashboard with profile and token balance."""
    user_email = session["customer_email"]
    
    # Get profile data (includes tokens from REGISTERED_CUSTOMER)
    profile_data = AuthManager.get_customer_details(user_email)

    # Fetch all phone numbers
    phones = AuthManager.get_customer_phones(user_email)
    if profile_data and phones:
        profile_data['phones_list'] = phones
    
    # Extract tokens safely
    tokens = profile_data.get('tokens', 0.0) if profile_data else 0.0
            
    return render_template("customer_dashboard.html", tokens=tokens, profile=profile_data)


@app.route("/select_flight", methods=["POST"])
def select_flight():
    """Store selected flight in session and redirect to purchase."""
    flight_num_from_form = request.form.get("flight_num")
    session["flight_num"] = flight_num_from_form
    return redirect("/purchase")


@app.route("/purchase", methods=["GET", "POST"])
@app.route("/purchase/<flight_num>", methods=["GET", "POST"])
def purchase_ticket(flight_num=None):
    """Seat selection page for purchasing tickets."""
    if flight_num:
        session["flight_num"] = flight_num

    flight_num = session.get("flight_num")
    if not flight_num:
        return redirect("/")

    # Get flight info using FlightManager
    flight_info = FlightManager.get_flight_seat_info(flight_num)
    if not flight_info:
        return "Flight not found error"
    
    total_seats_amount = int(flight_info[1])
    business_rows = int(flight_info[2])
    
    # Get taken seats and generate seat map using SeatManager
    # Get taken seats and generate seat map using SeatManager
    taken_seats = SeatManager.get_taken_seats(flight_num)
    dynamic_seats = SeatManager.generate_seat_map(total_seats_amount)
    
    # Get Prices
    _, prices = FlightManager.get_flight_details_for_checkout(flight_num)

    if request.method == "POST":
        return redirect("/checkout")

    return render_template("purchase.html",
                           flight_num=flight_num,
                           seats=dynamic_seats,
                           taken_seats=taken_seats,
                           business_rows=business_rows,
                           class_prices=prices,
                           error=request.args.get("error"))


@app.route("/checkout", methods=["GET", "POST"])
def checkout():
    """Step 2: Passenger Details and Booking Confirmation"""
    
    # Get data from form
    flight_num = request.form.get("flight_num") or request.args.get("flight_num")
    selected_seats = request.form.getlist("seats")
    
    # Filter out empty values and validate seats exist
    selected_seats = [s.strip() for s in selected_seats if s and s.strip()]
    
    if not flight_num:
        return redirect("/")
    
    if not selected_seats:
        return redirect(f"/purchase/{flight_num}?error=Please select at least one seat before continuing")
    
    # --- Helper: Prepare View Data (Shared for GET and Error Re-render) ---
    def get_checkout_context(error_msg=None, form_data=None):
        flight_details, prices = FlightManager.get_flight_details_for_checkout(flight_num)
        
        # Calculate Total Price using SeatManager utility
        total_price = SeatManager.calculate_total_price(flight_num, selected_seats) if flight_details else 0

        # Defaults
        defaults = {
            'first_name': "", 'last_name': "", 'email': "", 
            'phone': "", 'passport': ""
        }
        
        # Pre-fill from Registered User
        if "customer_email" in session:
            profile = AuthManager.get_customer_details(session["customer_email"])
            if profile:
                defaults['first_name'] = profile["first_name"]
                defaults['last_name'] = profile["last_name"]
                defaults['email'] = profile["email"]
                defaults['phone'] = profile["phone"]
                defaults['passport'] = profile.get("passport", "")
        
        # Override with Form Data if provided (for error re-render)
        if form_data:
            defaults['first_name'] = form_data.get('first_name', defaults['first_name'])
            defaults['last_name'] = form_data.get('last_name', defaults['last_name'])
            defaults['email'] = form_data.get('email', defaults['email'])
            defaults['phone'] = form_data.get('phone_num', defaults['phone'])

        user_tokens = 0
        if session.get("customer_type") == "registered":
             details = AuthManager.get_customer_details(session.get("customer_email"))
             user_tokens = details['tokens'] if details else 0

        return render_template("checkout.html",
                               flight_num=flight_num,
                               selected_seats=selected_seats,
                               flight_details=flight_details or {},
                               total_price=total_price,
                               default_first_name=defaults['first_name'],
                               default_last_name=defaults['last_name'],
                               default_email=defaults['email'],
                               default_phone=defaults['phone'],
                               default_passport=defaults['passport'],
                               user_tokens=user_tokens,
                               error=error_msg)

    # --- POST Handling ---
    if request.method == "POST" and request.form.get("first_name"):
        first_name = request.form.get("first_name")
        last_name = request.form.get("last_name")
        email = request.form.get("email")
        phone_num = request.form.get("phone_num")
        
        # Determine customer type
        customer_type = "GUEST"
        if session.get("customer_type") == "registered":
            customer_type = "REGISTERED"
            email = session["customer_email"]
        
        # Guest Validation
        if customer_type == "GUEST":
            if not all([first_name, last_name, email, phone_num]):
                return get_checkout_context(error_msg="Guest users must provide full details (Name, Email, Phone).", form_data=request.form)
            
            if not phone_num.isdigit() or len(phone_num) != 10:
                return get_checkout_context(error_msg="Phone number must be exactly 10 digits.", form_data=request.form)

            try:
                AuthManager.create_guest_customer(email, first_name, last_name, phone_num)
            except:
                pass
        
        try:
            # Calculate price correctly based on seat class (Business/Economy)
            total_price = SeatManager.calculate_total_price(flight_num, selected_seats)
            
            # Deduct Tokens if Registered
            if customer_type == "REGISTERED":
                AuthManager.deduct_tokens(email, total_price)
            
            # Create Order
            order_id = OrderManager.get_next_order_id()
            OrderManager.create_order(order_id, email, customer_type, total_price, flight_num)
            SeatManager.book_seats(flight_num, selected_seats, order_id)
            
            # Update Revenue
            ReportsManager.add_revenue(total_price)
            
            # Confirmation Details
            flight_info = FlightManager.get_flight_confirmation_details(flight_num)

            return render_template("confirmation.html",
                                   order_id=order_id,
                                   flight_num=flight_num,
                                   origin=flight_info.get("origin", ""),
                                   destination=flight_info.get("destination", ""),
                                   flight_date=flight_info.get("date", ""),
                                   flight_time=flight_info.get("time", ""),
                                   seats=', '.join(selected_seats),
                                   passenger_name=f"{first_name} {last_name}",
                                   email=email,
                                   total_price=total_price)

        except Exception as e:
            return get_checkout_context(error_msg=f"An error occurred during booking: {e}", form_data=request.form)
    
    # --- GET Handling ---
    return get_checkout_context()


@app.route("/orders", methods=["GET"])
@login_required
def view_orders():
    """View user's flight orders with filtering."""
    user_email = session["customer_email"]
    filter_type = request.args.get("filter", "all")
    
    # Fetch and format orders using Manager classes
    results = OrderManager.get_user_orders(user_email, filter_type)
    my_orders = Formatters.format_orders_for_display(results)
    
    return render_template("orders.html", orders=my_orders, current_filter=filter_type)


@app.route("/cancel_order/<order_id>", methods=["POST"])
@login_required
def cancel_order(order_id):
    """Pre-check cancellation: Check time and show confirmation."""
    try:
        # Get info
        result = OrderManager.get_order_cancellation_info(order_id)
        if not result:
            return redirect("/orders?error=Order not found")
        
        flight_date, flight_time, total_price_paid, email = result
        total_price_paid = float(total_price_paid)
        
        refund_amount, fine_message = OrderManager.calculate_refund(
            flight_date, flight_time, total_price_paid
        )
        
        # If refund is 0, cancellation is not allowed (< 36 hours)
        if refund_amount == 0:
             return redirect("/orders?error=Cannot cancel flight less than 36 hours before departure.")
        
        fee = total_price_paid - refund_amount
        
        return render_template("confirm_cancel.html", 
                               order_id=order_id,
                               fee=fee,
                               refund=refund_amount,
                               total=total_price_paid)
                               
    except Exception as e:
        return redirect(f"/orders?error=System Error: {e}")


@app.route("/process_cancel/<order_id>", methods=["POST"])
@login_required
def process_cancel(order_id):
    """Process the actual cancellation after confirmation."""
    try:
        result = OrderManager.get_order_cancellation_info(order_id)
        if not result:
             return redirect("/orders?error=Order not found")
             
        flight_date, flight_time, total_price_paid, email = result
        total_price_paid = float(total_price_paid)
        
        refund_amount, fine_message = OrderManager.calculate_refund(
            flight_date, flight_time, total_price_paid
        )
        
        # Calculate Fee
        fee_amount = total_price_paid - refund_amount

        # Execute DB Update (passing fee_amount)
        OrderManager.cancel_order_with_refund(order_id, refund_amount, email, fee_amount)
        
        return redirect("/orders?message=Cancelled successfully! Refund added to tokens.")
        
    except Exception as e:
        return redirect(f"/orders?error=Processing Failed: {e}")


@app.route("/guest_cancel_order/<order_id>", methods=["POST"])
def guest_cancel_order(order_id):
    """Guest order cancellation - Pre-check using email verification."""
    email = request.form.get("email")
    
    if not email:
        return redirect("/lookup?error=Email is required for cancellation")
    
    try:
        # Verify the order belongs to this email
        order_data = OrderManager.lookup_order_by_id_email(order_id, email)
        if not order_data:
            return redirect("/lookup?error=Order not found or email mismatch")
        
        # Get cancellation info
        result = OrderManager.get_order_cancellation_info(order_id)
        if not result:
            return redirect("/lookup?error=Order not found")
        
        flight_date, flight_time, total_price_paid, order_email = result
        total_price_paid = float(total_price_paid)
        
        refund_amount, fine_message = OrderManager.calculate_refund(
            flight_date, flight_time, total_price_paid
        )
        
        # If refund is 0, cancellation is not allowed (< 36 hours)
        if refund_amount == 0:
            return redirect("/lookup?error=Cannot cancel flight less than 36 hours before departure.")
        
        fee = total_price_paid - refund_amount
        
        return render_template("confirm_cancel.html", 
                               order_id=order_id,
                               fee=fee,
                               refund=refund_amount,
                               total=total_price_paid,
                               email=email,
                               is_guest=True)
                               
    except Exception as e:
        return redirect(f"/lookup?error=System Error: {e}")


@app.route("/guest_process_cancel/<order_id>", methods=["POST"])
def guest_process_cancel(order_id):
    """Guest order cancellation - Process the actual cancellation."""
    email = request.form.get("email")
    
    if not email:
        return redirect("/lookup?error=Email is required for cancellation")
    
    try:
        # Verify the order belongs to this email
        order_data = OrderManager.lookup_order_by_id_email(order_id, email)
        if not order_data:
            return redirect("/lookup?error=Order not found or email mismatch")
        
        result = OrderManager.get_order_cancellation_info(order_id)
        if not result:
            return redirect("/lookup?error=Order not found")
             
        flight_date, flight_time, total_price_paid, order_email = result
        total_price_paid = float(total_price_paid)
        
        refund_amount, fine_message = OrderManager.calculate_refund(
            flight_date, flight_time, total_price_paid
        )
        
        # Calculate Fee
        fee_amount = total_price_paid - refund_amount

        # Execute DB Update (passing fee_amount)
        # Note: Guests don't get token refunds, just fee is recorded
        OrderManager.cancel_order_with_refund(order_id, refund_amount, email, fee_amount)
        
        return redirect("/lookup?success=Order cancelled successfully!")
        
    except Exception as e:
        return redirect(f"/lookup?error=Processing Failed: {e}")


# ============================================================================
# ADMIN ROUTES
# ============================================================================

@app.route("/admin")
@admin_required
def admin_dashboard():
    """Admin main dashboard."""
    message = request.args.get("message")
    return render_template("admin_dashboard.html", message=message)


@app.route("/admin/profits")
@admin_required
def show_profits():
    """Show company profits."""
    profits = OrderManager.get_company_profits()
    return render_template("profits.html", profits=profits)


@app.route("/manager")
@admin_required
def manager():
    """Flight management page for admins."""
    status_filter = request.args.get('status', 'ALL')
    flights = AdminFlightManager.get_all_flights_for_manage(status_filter)
    return render_template("manager.html", 
                           flights=flights, 
                           current_filter=status_filter,
                           first_name=session.get('first_name', 'Admin'))


@app.route("/admin/cancel_flight/<int:flight_num>", methods=["GET"])
@admin_required
def show_cancel_flight_page(flight_num):
    """Show flight cancellation confirmation page."""
    flight = AdminFlightManager.get_flight_details(flight_num)
    if not flight:
        return f"Flight not found. <a href='/manager'>Back</a>"
    return render_template("cancel_flight.html", flight=flight)


@app.route("/admin/confirm_cancel_flight/<int:flight_num>", methods=["POST"])
@admin_required
def confirm_cancel_flight_route(flight_num):
    """Confirm and execute flight cancellation."""
    try:
        AdminFlightManager.cancel_flight_by_admin(flight_num)
        return redirect("/manager?status=ALL&msg=Flight cancelled successfully")
    except Exception as e:
        return f"Error cancelling flight: {e} <a href='/manager'>Back</a>"


@app.route("/admin/crew_locations", methods=["GET", "POST"])
@admin_required
def crew_locations():
    """Admin route to track crew locations at specific times."""
    target_time = datetime.now()
    
    if request.method == "POST":
        time_str = request.form.get("target_time")
        if time_str:
            try:
                target_time = datetime.strptime(time_str, "%Y-%m-%dT%H:%M")
            except ValueError:
                pass # Fallback to now if error
                
    crew_data = AdminFlightManager.get_all_crew_locations(target_time)
    
    return render_template("crew_locations.html", 
                           crew_data=crew_data,
                           current_time=target_time)

@app.route("/create_flight", methods=["GET", "POST"])
@admin_required
def create_flight():
    """Admin route to create a new flight - Step 1: Select airports, date, time."""
    if request.method == "POST":
        origin_airport = request.form.get("origin_airport")
        destination_airport = request.form.get("destination_airport")
        flight_date = request.form.get("date")
        flight_time = request.form.get("time")
        
        # Helper to re-render form with error
        def render_error(msg):
            airports = AdminFlightManager.get_airports_for_form()
            first_name = session.get("first_name", "")
            today_date = datetime.now().strftime("%Y-%m-%d")
            return render_template("create_flight.html", 
                                   airports=airports,
                                   first_name=first_name,
                                   surname="",
                                   min_date=today_date,
                                   error=msg)

        if origin_airport == destination_airport:
            return render_error("Origin and Destination cannot be the same.")
        
        # Validate date is in the future
        try:
            flight_dt = datetime.strptime(f"{flight_date} {flight_time}", "%Y-%m-%d %H:%M")
            if flight_dt < datetime.now():
                return "Cannot create a flight in the past. Please select a future date and time."
        except ValueError:
            return "Invalid date/time format."
        
        try:
            duration = AdminFlightManager.calculate_flight_duration(origin_airport, destination_airport)
        except Exception as e:
            return render_error(f"Error getting route duration: {e}. Route may not exist.")
        
        try:
            planes = AdminFlightManager.get_available_planes(duration, flight_date, flight_time)
        except Exception as e:
            return render_error(f"No planes available: {e}")
        
        try:
            pilots = AdminFlightManager.get_available_pilots(duration, flight_date, flight_time, origin_airport)
        except Exception as e:
            return render_error(f"No pilots available: {e}")
        
        try:
            attendants = AdminFlightManager.get_available_flight_attendants(duration, flight_date, flight_time, origin_airport)
        except Exception as e:
            return render_error(f"No flight attendants available: {e}")
        
        flight_num = int(AdminFlightManager.get_next_flight_number())
        
        return render_template("final_create_flight.html",
                               flight_num=flight_num,
                               origin=origin_airport,
                               destination=destination_airport,
                               date=flight_date,
                               time=flight_time,
                               duration=duration,
                               planes=planes,
                               pilots=pilots,
                               attendants=attendants)
    
    # GET request - show form
    airports = AdminFlightManager.get_airports_for_form()
    first_name = session.get("first_name", "")
    today_date = datetime.now().strftime("%Y-%m-%d")
    
    return render_template("create_flight.html", 
                           airports=airports,
                           first_name=first_name,
                           surname="",
                           min_date=today_date)


@app.route("/final_create_flight", methods=["POST"])
@admin_required
def final_create_flight():
    """Admin route to create a new flight - Step 2: Select plane and crew, then redirect to pricing."""
    try:
        flight_num = int(request.form.get("flight_num"))
        origin = request.form.get("origin")
        destination = request.form.get("destination")
        flight_date = request.form.get("date")
        flight_time = request.form.get("time")
        duration = float(request.form.get("duration"))
        
        plane_id = request.form.get("plane")
        pilot_ids = request.form.getlist("pilot")
        attendant_ids = request.form.getlist("flight_attendants")
    except ValueError:
        return "Invalid input data format (numbers expected)", 400
    
    error_message = None
    plane_size = None
    total_seats = 0
    
    if not plane_id:
        error_message = "❌ Please select a plane"
    else:
        try:
            plane_size = AdminFlightManager.get_plane_size(plane_id)
            total_seats = AdminFlightManager.get_plane_capacity(plane_id)
            if total_seats == 0:
                # Fallback if capacity not in DB
                total_seats = 180 if plane_size == 'BIG' else 120
            
            min_pilots = 3 if plane_size == 'BIG' else 2
            if len(pilot_ids) != min_pilots:
                error_message = f"❌ You must select exactly {min_pilots} pilots for a {plane_size} plane"
            
            min_attendants = 6 if plane_size == 'BIG' else 3
            if not error_message and len(attendant_ids) != min_attendants:
                error_message = f"❌ You must select exactly {min_attendants} flight attendants for a {plane_size} plane"
        except Exception as e:
            error_message = f"❌ Error validating plane: {e}"
    
    # If validation failed, reload form with error
    if error_message:
        try:
            planes = AdminFlightManager.get_available_planes(duration, flight_date, flight_time)
            pilots = AdminFlightManager.get_available_pilots(duration, flight_date, flight_time, origin)
            attendants = AdminFlightManager.get_available_flight_attendants(duration, flight_date, flight_time, origin)
        except Exception:
            planes, pilots, attendants = [], [], []
        
        return render_template("final_create_flight.html",
                               flight_num=flight_num,
                               origin=origin,
                               destination=destination,
                               date=flight_date,
                               time=flight_time,
                               duration=duration,
                               planes=planes,
                               pilots=pilots,
                               attendants=attendants,
                               error=error_message)
    
    # Validation passed - redirect to pricing page (Step 3)
    return render_template("flight_pricing.html",
                           flight_num=flight_num,
                           origin=origin,
                           destination=destination,
                           date=flight_date,
                           time=flight_time,
                           duration=duration,
                           plane_id=plane_id,
                           plane_size=plane_size,
                           total_seats=total_seats,
                           pilot_ids=pilot_ids,
                           attendant_ids=attendant_ids)


@app.route("/submit_create_flight", methods=["POST"])
@admin_required
def submit_create_flight():
    """Admin route - Step 3: Final submission with pricing."""
    try:
        flight_num = int(request.form.get("flight_num"))
        origin = request.form.get("origin")
        destination = request.form.get("destination")
        flight_date = request.form.get("date")
        flight_time = request.form.get("time")
        duration = float(request.form.get("duration"))
        plane_id = request.form.get("plane")
        total_seats = int(request.form.get("total_seats"))
        pilot_ids = request.form.getlist("pilot")
        attendant_ids = request.form.getlist("flight_attendants")
        economy_price = int(request.form.get("economy_price", 100))
        business_price = int(request.form.get("business_price", 150))
    except ValueError:
        return "Invalid input data format", 400

    try:
        plane_config = AdminFlightManager.get_plane_config(plane_id)
        plane_size = plane_config['size']
        business_rows = plane_config['business_rows']
        
        pilots = AdminFlightManager.validate_flight_pilots(pilot_ids, plane_size)
        attendants = AdminFlightManager.validate_flight_attendants(attendant_ids, plane_size)
        
        AdminFlightManager.create_new_flight(
            origin=origin,
            destination=destination,
            flight_date=flight_date,
            flight_time=flight_time,
            flight_num=flight_num,
            plane_id=plane_id,
            pilots=pilots,
            flight_attendants=attendants,
            total_seats=total_seats,
            duration=duration,
            business_rows=business_rows,
            economy_price=economy_price,
            business_price=business_price
        )
        
        return redirect("/admin?message=Flight created successfully!")
        
    except Exception as e:
        try:
            planes = AdminFlightManager.get_available_planes(duration, flight_date, flight_time)
            pilots_list = AdminFlightManager.get_available_pilots(duration, flight_date, flight_time, origin)
            attendants_list = AdminFlightManager.get_available_flight_attendants(duration, flight_date, flight_time, origin)
        except Exception:
            planes, pilots_list, attendants_list = [], [], []
        
        return render_template("final_create_flight.html",
                               flight_num=flight_num,
                               origin=origin,
                               destination=destination,
                               date=flight_date,
                               time=flight_time,
                               duration=duration,
                               planes=planes,
                               pilots=pilots_list,
                               attendants=attendants_list,
                               error=f"❌ Flight creation failed: {e}")


@app.route("/admin/flights", methods=["GET"])
@admin_required
def add_flight():
    """Redirect to create flight page."""
    return redirect("/create_flight")


@app.route("/admin/flights/cancel", methods=["GET"])
@admin_required
def cancel_flight():
    """Redirect to manager for flight cancellation."""
    return redirect("/manager")


@app.route("/admin/reports", methods=["GET"])
@admin_required
def reports():
    """Admin reports page."""
    metrics = ReportsManager.get_key_metrics()
    revenue_data = ReportsManager.get_revenue_by_month()
    top_destinations = ReportsManager.get_top_destinations()
    top_pilots = ReportsManager.get_top_pilots()
    top_attendants = ReportsManager.get_top_attendants()
    
    # New flight statistics
    flight_stats = ReportsManager.get_flight_stats()
    busiest_day = ReportsManager.get_busiest_day()
    top_routes = ReportsManager.get_top_routes()
    
    # New Graph Data
    booking_trend = ReportsManager.get_bookings_cancellation_trend()
    flight_status_dist = ReportsManager.get_flight_status_distribution()
    customer_rev_dist = ReportsManager.get_customer_revenue_distribution()
    
    # Generate automated conclusions
    conclusions = ReportsManager.get_data_conclusions(revenue_data, flight_stats, top_destinations)
    
    # Calculate max revenue and add height percentages for chart
    max_rev = max([r['revenue'] for r in revenue_data]) if revenue_data else 0
    max_rev = max_rev if max_rev > 0 else 1  # Prevent division by zero
    
    for r in revenue_data:
        r['height_pct'] = (r['revenue'] / max_rev) * 100
        r['formatted_rev'] = "{:,.0f}".format(r['revenue'])

    admin_name = session.get('first_name')

    return render_template("admin_reports.html",
                           metrics=metrics,
                           revenue_data=revenue_data,
                           top_destinations=top_destinations,
                           top_pilots=top_pilots,
                           top_attendants=top_attendants,
                           flight_stats=flight_stats,
                           busiest_day=busiest_day,
                           top_routes=top_routes,
                           conclusions=conclusions,
                           booking_trend=booking_trend,
                           flight_status_dist=flight_status_dist,
                           customer_rev_dist=customer_rev_dist,
                           admin_name=admin_name)


@app.route("/create_plane", methods=["GET", "POST"])
@admin_required
def create_plane():
    """Admin route to create a new plane."""
    manufacturers = PlaneManager.get_manufacturers()
    next_plane_id = PlaneManager.get_next_plane_id()
    today_date = datetime.now().strftime("%Y-%m-%d")  # For database
    today_date_display = datetime.now().strftime("%d-%m-%Y")  # For display (DD-MM-YYYY)
    
    # Get pre-selected size from query param
    selected_size = request.args.get('size')
    
    if request.method == "POST":
        manufacturer = request.form.get("manufacturer")
        size = request.form.get("size")
        # If size wasn't in form (e.g. initial select), check if it was in query args
        if not size and selected_size:
             size = selected_size

        purchase_date = request.form.get("purchase_date", today_date)
        
        # Get size-specific fields
        business_rows = request.form.get("business_rows")
        tourist_rows = request.form.get("tourist_rows")
        tourist_seats = request.form.get("tourist_seats")
        
        # Helper to re-render form with error
        def render_error(msg):
            return render_template("create_plane.html",
                                   manufacturers=manufacturers,
                                   next_plane_id=next_plane_id,
                                   today_date=today_date,
                                   today_date_display=today_date_display,
                                   selected_size=size,
                                   error=msg)
        
        # Validate size selection
        if not size:
            return render_error("Please select a plane size (BIG or SMALL)")
            
        try:
            # Validate input data logic
            PlaneManager.validate_plane_data(
                manufacturer=manufacturer,
                size=size,
                business_rows=int(business_rows) if business_rows not in (None, '') else 0,
                tourist_rows=int(tourist_rows) if tourist_rows not in (None, '') else 0,
                tourist_seats=int(tourist_seats) if tourist_seats not in (None, '') else 0
            )
            
            # Create the plane
            PlaneManager.create_plane(
                next_plane_id, 
                manufacturer, 
                size, 
                purchase_date, 
                business_rows=int(business_rows) if business_rows not in (None, '') else 0,
                tourist_rows=int(tourist_rows) if tourist_rows not in (None, '') else 0,
                tourist_seats=int(tourist_seats) if tourist_seats not in (None, '') else 0
            )
            
            return redirect("/admin?message=Plane " + str(next_plane_id) + " created successfully!")
            
        except ValueError as e:
            return render_error(str(e))
        except Exception as e:
            return render_error(f"Failed to add plane: {e}")
    
    # GET request - show form
    return render_template("create_plane.html",
                           manufacturers=manufacturers,
                           next_plane_id=next_plane_id,
                           today_date=today_date,
                           today_date_display=today_date_display,
                           selected_size=selected_size)



@app.route("/add_crew", methods=["GET", "POST"])
@admin_required
def add_crew():
    """Admin route to add a pilot or flight attendant."""
    today_date = datetime.now().strftime("%Y-%m-%d")

    if request.method == "POST":
        role = request.form.get("role")
        emp_id = request.form.get("id")
        first_name = request.form.get("first_name")
        last_name = request.form.get("last_name")
        phone_num = request.form.get("phone_num")
        city = request.form.get("city")
        street = request.form.get("street")
        house_num = request.form.get("house_num")
        start_date = request.form.get("work_start_date")
        
        success = False
        message = ""
        
        if not house_num.isdigit():
             return render_template("add_crew.html", error="House number must be an integer", today_date=today_date)
        
        # Validation: Address must be English
        english_pattern = re.compile(r"^[A-Za-z\s\-]+$")
        if not english_pattern.match(city) or not english_pattern.match(street):
             return render_template("add_crew.html", error="Address (City/Street) must be in English", today_date=today_date)

        # Validation: Names must be Hebrew
        hebrew_pattern = re.compile(r"^[\u0590-\u05FF\s]+$")
        if not hebrew_pattern.match(first_name) or not hebrew_pattern.match(last_name):
             return render_template("add_crew.html", error="Names must contain only Hebrew characters", today_date=today_date)

        try:
            is_qualified = 1 if request.form.get("long_flight_qualified") else 0
            if role == "Pilot":
                license_id = request.form.get("license_id")
                success, message = CrewManager.add_pilot(
                    emp_id, first_name, last_name, phone_num, city, street, house_num, start_date, license_id, is_qualified
                )
            elif role == "Flight Attendant":
                success, message = CrewManager.add_attendant(
                    emp_id, first_name, last_name, phone_num, city, street, house_num, start_date, is_qualified
                )
            else:
                message = "Invalid Role Selected"
        except Exception as e:
            message = f"Error: {str(e)}"
            
        if success:
            return render_template("add_crew.html", success=message, today_date=today_date)
        else:
            return render_template("add_crew.html", error=message, today_date=today_date)

    return render_template("add_crew.html", today_date=today_date)


@app.route("/manage_crew", methods=["GET"])
@admin_required
def manage_crew():
    """Admin route to view and manage crew members."""
    crew_list = CrewManager.get_all_crew()
    # Check deletability for each crew member
    for crew in crew_list:
        can_delete, msg, _ = CrewManager.check_crew_deletable(crew['id'])
        crew['can_delete'] = can_delete
        crew['delete_message'] = msg
    
    message = request.args.get('message')
    error = request.args.get('error')
    return render_template("manage_crew.html", crew_list=crew_list, message=message, error=error)


@app.route("/delete_crew/<employee_id>", methods=["POST"])
@admin_required
def delete_crew(employee_id):
    """Admin route to delete a crew member."""
    success, message = CrewManager.delete_crew(employee_id)
    if success:
        return redirect(f"/manage_crew?message={message}")
    else:
        return redirect(f"/manage_crew?error={message}")


@app.route("/create_admin", methods=["GET", "POST"])
@admin_required
def create_admin():
    """Admin route to create a new administrator."""
    today_date = datetime.now().strftime("%Y-%m-%d")
    
    if request.method == "POST":
        employee_id = request.form.get("employee_id", "").strip()
        password = request.form.get("password", "").strip()
        first_name = request.form.get("first_name", "").strip()
        last_name = request.form.get("last_name", "").strip()
        phone_num = request.form.get("phone_num", "").strip()
        city = request.form.get("city", "").strip()
        street = request.form.get("street", "").strip()
        house_num = request.form.get("house_num", "").strip()
        work_start_date = request.form.get("work_start_date", today_date)
        
        # Helper to re-render form with error
        def render_error(msg):
            return render_template("create_admin.html",
                                   today_date=today_date,
                                   error=msg)
        
        # Validate all fields are filled
        if not all([employee_id, password, first_name, last_name, phone_num, city, street, house_num]):
            return render_error("Please fill all required fields")
        
        if not house_num.isdigit():
             return render_error("House number must be an integer")
        
        # Validation: Address must be English
        english_pattern = re.compile(r"^[A-Za-z\s\-]+$")
        if not english_pattern.match(city) or not english_pattern.match(street):
             return render_error("Address (City/Street) must be in English")
        
        # Validate Names are Hebrew
        hebrew_pattern = re.compile(r"^[\u0590-\u05FF\s]+$")
        if not hebrew_pattern.match(first_name) or not hebrew_pattern.match(last_name):
             return render_error("Names must contain only Hebrew characters")

        if not house_num.isdigit():
             return render_error("House number must be an integer")
        
        # Validation: Address must be English
        english_pattern = re.compile(r"^[A-Za-z\s\-]+$")
        if not english_pattern.match(city) or not english_pattern.match(street):
             return render_error("Address (City/Street) must be in English")

        # Validate employee_id format (9 digits)
        if not employee_id.isdigit() or len(employee_id) != 9:
            return render_error("Employee ID must be exactly 9 digits")
        
        # Validate phone number format (10 digits)
        if not phone_num.isdigit() or len(phone_num) != 10:
            return render_error("Phone number must be exactly 10 digits")
        
        # Validate password length
        if len(password) < 4:
            return render_error("Password must be at least 4 characters")
        
        # Check if employee ID already exists
        if AuthManager.check_employee_exists(employee_id):
            return render_error("Employee ID already exists in the system")
        
        try:
            # Create the admin
            AuthManager.create_admin(
                employee_id=employee_id,
                password=password,
                first_name=first_name,
                last_name=last_name,
                phone_num=phone_num,
                city=city,
                street=street,
                house_num=house_num,
                work_start_date=work_start_date
            )
            
            return redirect("/admin?message=Admin created successfully! (ID: " + employee_id + ")")
            
        except Exception as e:
            return render_error(f"Failed to create admin: {e}")
    
    # GET request - show form
    return render_template("create_admin.html", today_date=today_date)





# ============================================================================
# RUN APPLICATION
# ============================================================================

if __name__ == "__main__":
    app.run(debug=True)
