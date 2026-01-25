"""
FLYTAU - Unified Utilities Module
==================================
This module contains all database helpers, formatters, and managers for the FLYTAU flight booking system.
Organized into classes for better structure and maintainability.
"""

import mysql.connector as mdb
import contextlib
import re
from datetime import datetime, timedelta
from functools import wraps
from flask import session, redirect


# ============================================================================
# DATABASE CONNECTION MANAGERS
# ============================================================================

@contextlib.contextmanager
def db_cur():
    """
    Context manager for database connection.
    Connects to the DB, yields a cursor, and ensures connection is closed.
    Uses autocommit for simple operations.
    """
    mydb = None
    cursor = None
    try:
        mydb = mdb.connect(
            host="Shirgoldner.mysql.pythonanywhere-services.com", 
            user='Shirgoldner', 
            password='rootroot', 
            database="Shirgoldner$FLYTAU_DB", 
            autocommit=True, 
            use_pure=True
        )
        cursor = mydb.cursor(buffered=True)
        yield cursor
    except mdb.Error as err:
        raise err
    finally:
        if cursor:  
            cursor.close()
        if mydb:
            mydb.close()


@contextlib.contextmanager
def db_transaction():
    """
    Context manager for database transactions.
    If no exception occurs, commits changes. If exception occurs, rolls back ALL changes.
    Use this for operations that need atomicity (like creating a flight with all related records).
    """
    mydb = None
    cursor = None
    try:
        mydb = mdb.connect(
            host="Shirgoldner.mysql.pythonanywhere-services.com", 
            user='Shirgoldner', 
            password='rootroot', 
            database="Shirgoldner$FLYTAU_DB", 
            autocommit=False, 
            use_pure=True
        )
        cursor = mydb.cursor(buffered=True)
        yield cursor
        mydb.commit()
    except Exception as err:
        if mydb:
            mydb.rollback()
        raise err
    finally:
        if cursor:  
            cursor.close()
        if mydb:
            mydb.close()


# ============================================================================
# AUTHENTICATION DECORATORS
# ============================================================================

def login_required(f):
    """
    Decorator to require login for a route.
    Redirects to /login if not logged in.
    """
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if "customer_email" not in session:
            return redirect("/login")
        return f(*args, **kwargs)
    return decorated_function


def admin_required(f):
    """
    Decorator to require admin privileges.
    Redirects to login page with error if not admin.
    """
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not session.get("is_admin"):
            return redirect("/login?role=admin&error=Admin Access Required")
        return f(*args, **kwargs)
    return decorated_function


# ============================================================================
# FORMATTERS CLASS - Data formatting utilities
# ============================================================================

class Formatters:
    """Utility class for formatting data for display."""
    
    @staticmethod
    def resolve_airport_code(user_input, airports):
        """
        Resolves the airport code from user input.
        Input can be 'Paris (CDG)' or 'Paris' or 'CDG'.
        Returns: airport code string
        """
        if not user_input:
            return user_input
            
        # 1. Try extracting code from parentheses: "Paris (CDG)" -> "CDG"
        match = re.search(r'\(([A-Z]{3})\)$', user_input)
        if match:
            return match.group(1)
        
        # 2. Try mapping from city name to code
        city_map = {city.lower(): code for code, city in airports}
        if user_input.lower() in city_map:
            return city_map[user_input.lower()]
        
        # 3. Assume input is the code itself
        return user_input

    @staticmethod
    def calculate_flight_times(dep_time_delta, duration_hours):
        """
        Calculates departure and arrival strings (HH:MM) given a departure timedelta and duration.
        Returns: (departure_time_str, arrival_time_str)
        """
        if isinstance(duration_hours, str):
            duration_hours = float(duration_hours)
        
        base_time = (datetime.min + dep_time_delta).time()
        flight_datetime = datetime.combine(datetime.min, base_time)
        arrival_datetime = flight_datetime + timedelta(hours=duration_hours)
        
        departure_str = base_time.strftime('%H:%M')
        arrival_str = arrival_datetime.time().strftime('%H:%M')
        
        return departure_str, arrival_str

    @staticmethod
    def format_flight_time(time_obj):
        """
        Formats time object/string to HH:MM format.
        Handles timedelta (common from DB) and strings.
        Returns: formatted time string
        """
        if not time_obj:
            return ""
        
        # Handle timedelta
        if hasattr(time_obj, 'seconds'):
            seconds = int(time_obj.seconds)
            h = seconds // 3600
            m = (seconds % 3600) // 60
            return f"{h:02}:{m:02}"
            
        # Handle string
        s = str(time_obj)
        if len(s) == 7 and s[1] == ':': 
            s = "0" + s
        return s[:5]

    @staticmethod
    def format_flight_results(flights_data):
        """
        Converts raw DB rows to list of flight dictionaries.
        Returns: list of flight dicts
        """
        flights = []
        for row in flights_data:
            dep_time = row[3]
            duration_hours = row[5]
            
            departure_time_str, arrival_time_str = Formatters.calculate_flight_times(dep_time, duration_hours)

            # Format prices for display
            raw_prices = row[6] if row[6] else ""
            formatted_prices = []
            if raw_prices:
                for p in raw_prices.split(", "):
                    parts = p.split(":")
                    if len(parts) == 2:
                        # Clean format: "Economy $100" (no colon)
                        formatted_prices.append(f"{parts[0].title()} ${float(parts[1]):.0f}")
            
            flights.append({
                'flight_num': row[0],
                'flight_id': row[0],
                'origin': row[1],
                'destination': row[2],
                'date': row[4],
                'time': departure_time_str,
                'departure_time': departure_time_str,
                'arrival_time': arrival_time_str,
                'duration': row[5],
                'price': formatted_prices  # Return list of strings
            })
        return flights

    @staticmethod
    def format_orders_for_display(results):
        """
        Converts raw order rows to list of order dictionaries for display.
        Groups seats by order_id. Uses extended query format with 10 columns.
        Returns: list of order dicts
        """
        my_orders_map = {}
        now = datetime.now()
        
        for row in results:
            order_id = row[0]
            flight_date = row[4]
            flight_time_val = row[5]
            seat_str = f"{row[6]}{row[7]}"
            price = row[8]
            status_db = row[9]

            if order_id not in my_orders_map:
                # determine status display
                if status_db == 'ACTIVE':
                    if flight_date < now.date():
                         status = "OCCURRED"
                         status_class = "status-green"
                    else:
                         status = "ACTIVE"
                         status_class = "status-green"
                elif status_db == 'CANCELLED_BY_SYSTEM':
                     status = "Cancelled by System"
                     status_class = "status-red"
                elif status_db == 'CANCELLED_BY_CUSTOMER':
                     status = "Cancelled by Customer"
                     status_class = "status-red"
                elif 'CANCELLED' in status_db:
                     status = "CANCELLED"
                     status_class = "status-red"
                else:
                     status = status_db
                     status_class = "status-green"

                flight_time_str = Formatters.format_flight_time(flight_time_val)
                
                my_orders_map[order_id] = {
                    "ticket_id": order_id,
                    "flight_num": row[1],
                    "date": flight_date.strftime("%d/%m/%Y"),
                    "origin": row[2],
                    "destination": row[3],
                    "time": flight_time_str,
                    "seats": [seat_str],
                    "price": price,
                    "status": status,
                    "status_class": status_class,
                    "seat": ""
                }
            else:
                my_orders_map[order_id]["seats"].append(seat_str)

        my_orders = list(my_orders_map.values())
        for order in my_orders:
            order["seat"] = ", ".join(order["seats"])
            
        return my_orders


# ============================================================================
# FLIGHT MANAGER CLASS - Flight-related database operations
# ============================================================================

class FlightManager:
    """Manager class for flight-related database operations."""
    
    @staticmethod
    def get_airports():
        """
        Fetches list of airports from DB.
        Returns: list of tuples (AIRPORT_NAME, CITY)
        """
        with db_cur() as cursor:
            cursor.execute("SELECT AIRPORT_NAME, CITY FROM AIRPORT ORDER BY CITY")
            return cursor.fetchall()

    @staticmethod
    def search_flights(origin, destination, date=None):
        """
        Searches for flights between two airports.
        Returns: raw database rows
        """
        with db_cur() as cursor:
            query = """
                SELECT 
                    F.FLIGHT_NUM, 
                    R.ORIGIN_AIRPORT, 
                    R.DESTINATION_AIRPORT, 
                    F.FLIGHT_TIME, 
                    DATE_FORMAT(F.FILGHT_DATE, '%Y-%m-%d') as FLIGHT_DATE, 
                    R.DURATION,
                    GROUP_CONCAT(CONCAT(FC.CLASS_TYPE, ':', FC.CLASS_PRICE) SEPARATOR ', ') as PRICES
                FROM FLIGHT F
                JOIN ROUTE R ON F.ROUTE_ID = R.ROUTE_ID
                JOIN FLIGHT_CLASS FC ON F.FLIGHT_NUM = FC.FLIGHT_NUM AND F.PLANE_ID = FC.PLANE_ID
                WHERE R.ORIGIN_AIRPORT = %s AND R.DESTINATION_AIRPORT = %s
                AND F.FLIGHT_STATUS = 'ACTIVE'
            """
            params = [origin, destination]

            if date:
                query += " AND F.FILGHT_DATE = %s"
                params.append(date)

            query += " GROUP BY F.FLIGHT_NUM, R.ORIGIN_AIRPORT, R.DESTINATION_AIRPORT, F.FLIGHT_TIME, FLIGHT_DATE, R.DURATION"
            
            cursor.execute(query, tuple(params))
            return cursor.fetchall()

    @staticmethod
    def get_flight_seat_info(flight_num):
        """
        Gets flight info for seat selection (plane size, total seats, business rows).
        Returns: tuple (plane_size, total_seats, business_rows) or None
        Note: TOTAL_SEATS calculated from CLASS table. Rows assumed 6 seats/row.
        """
        with db_cur() as cursor:
            cursor.execute("""
                SELECT P.SIZE, 
                       (SELECT COALESCE(SUM(SEAT_COUNT), 0) FROM CLASS WHERE PLANE_ID = P.PLANE_ID) as TOTAL_SEATS,
                       (SELECT COALESCE(SEAT_COUNT, 0)/6 FROM CLASS WHERE PLANE_ID = P.PLANE_ID AND CLASS_TYPE='BUSINESS') as BUSINESS_ROWS
                FROM FLIGHT F 
                JOIN PLANE P ON F.PLANE_ID = P.PLANE_ID 
                WHERE F.FLIGHT_NUM = %s
            """, (flight_num,))
            row = cursor.fetchone()
            if row:
                return (row[0], int(row[1]), int(row[2]) if row[2] else 0)
            return None

    @staticmethod
    def get_flight_details_for_checkout(flight_num):
        """
        Gets flight details and price for checkout display.
        Returns: tuple (flight_details dict, prices dict)
        prices dict format: {'ECONOMY': 100.0, 'BUSINESS': 150.0}
        """
        with db_cur() as cursor:
            # 1. Get Flight Details
            cursor.execute("""
                SELECT R.ORIGIN_AIRPORT, R.DESTINATION_AIRPORT, F.FILGHT_DATE, F.FLIGHT_TIME
                FROM FLIGHT F
                JOIN ROUTE R ON F.ROUTE_ID = R.ROUTE_ID
                WHERE F.FLIGHT_NUM = %s
            """, (flight_num,))
            result = cursor.fetchone()
            
            if not result:
                return None, {}
            
            flight_details = {
                "origin": result[0],
                "destination": result[1],
                "date": result[2].strftime("%d/%m/%Y") if result[2] else "",
                "time": Formatters.format_flight_time(result[3])
            }

            # 2. Get Prices for all classes
            cursor.execute("""
                SELECT CLASS_TYPE, CLASS_PRICE 
                FROM FLIGHT_CLASS 
                WHERE FLIGHT_NUM = %s
            """, (flight_num,))
            
            prices = {}
            for row in cursor.fetchall():
                prices[row[0]] = float(row[1])
                
            # Return actual prices from DB (empty dict if none found)
            if not prices:
                prices = {}
            
            return flight_details, prices

    @staticmethod
    def get_flight_confirmation_details(flight_num):
        """
        Gets flight details for the confirmation page.
        Returns: dict with origin, destination, date, time
        """
        with db_cur() as cursor:
            cursor.execute("""
                SELECT R.ORIGIN_AIRPORT, R.DESTINATION_AIRPORT, F.FILGHT_DATE, F.FLIGHT_TIME
                FROM FLIGHT F
                JOIN ROUTE R ON F.ROUTE_ID = R.ROUTE_ID
                WHERE F.FLIGHT_NUM = %s
            """, (flight_num,))
            result = cursor.fetchone()
            
            if not result:
                return {}
            
            return {
                "origin": result[0] or "",
                "destination": result[1] or "",
                "date": result[2].strftime("%d/%m/%Y") if result[2] else "",
                "time": Formatters.format_flight_time(result[3])
            }


# ============================================================================
# AUTH MANAGER CLASS - Authentication and customer management
# ============================================================================

    @staticmethod
    def get_all_upcoming_flights():
        """
        Fetches all upcoming active flights.
        Returns: raw database rows
        """
        with db_cur() as cursor:
            query = """
                SELECT 
                    F.FLIGHT_NUM, 
                    R.ORIGIN_AIRPORT, 
                    R.DESTINATION_AIRPORT, 
                    F.FLIGHT_TIME, 
                    DATE_FORMAT(F.FILGHT_DATE, '%Y-%m-%d') as FLIGHT_DATE, 
                    R.DURATION,
                    GROUP_CONCAT(CONCAT(FC.CLASS_TYPE, ':', FC.CLASS_PRICE) SEPARATOR ', ') as PRICES
                FROM FLIGHT F
                JOIN ROUTE R ON F.ROUTE_ID = R.ROUTE_ID
                LEFT JOIN FLIGHT_CLASS FC ON F.FLIGHT_NUM = FC.FLIGHT_NUM AND F.PLANE_ID = FC.PLANE_ID
                WHERE F.FLIGHT_STATUS = 'ACTIVE' AND F.FILGHT_DATE >= CURDATE()
                GROUP BY F.FLIGHT_NUM, R.ORIGIN_AIRPORT, R.DESTINATION_AIRPORT, F.FLIGHT_TIME, FLIGHT_DATE, R.DURATION
                ORDER BY FLIGHT_DATE, F.FLIGHT_TIME
            """
            cursor.execute(query)
            return cursor.fetchall()


class AuthManager:
    """Manager class for authentication and customer-related operations."""
    
    @staticmethod
    def get_customer_phones(email):
        """
        Fetches all phone numbers for a customer.
        Returns a list of strings.
        """
        with db_cur() as cursor:
            # Fetch from the new table
            cursor.execute("SELECT PHONE_NUM FROM CUSTOMER_PHONE_NUMBERS WHERE EMAIL = %s", (email,))
            results = cursor.fetchall()
            
            if results:
                return [row[0] for row in results]
            
            return []

    @staticmethod
    def check_email_exists(email):
        """
        Checks if email exists in CUSTOMER or REGISTERED_CUSTOMER tables.
        Returns: 'registered' | 'guest' | None
        """
        with db_cur() as cursor:
            cursor.execute("SELECT EMAIL FROM CUSTOMER WHERE EMAIL=%s", (email,))
            if cursor.fetchone():
                cursor.execute("SELECT EMAIL FROM REGISTERED_CUSTOMER WHERE EMAIL=%s", (email,))
                if cursor.fetchone():
                    return 'registered'
                return 'guest'
        return None

    @staticmethod
    def check_passport_exists(passport_num):
        """
        Checks if passport number exists in REGISTERED_CUSTOMER table.
        Returns: True if exists, False otherwise
        """
        with db_cur() as cursor:
            cursor.execute("SELECT PASSPORT_NUM FROM REGISTERED_CUSTOMER WHERE PASSPORT_NUM=%s", (passport_num,))
            if cursor.fetchone():
                return True
        return False

    @staticmethod
    def create_registered_customer_v2(email, first_name, last_name, phone_num, passport_num, password, birth_date, additional_phones=None):
        """
        Creates a new registered customer in both CUSTOMER and REGISTERED_CUSTOMER tables.
        Also inserts primary and additional phones into CUSTOMER_PHONE_NUMBERS.
        Returns: True on success, raises exception on failure
        """
        with db_transaction() as cursor:
            # 1. Insert into base CUSTOMER table (No PHONE_NUM here)
            cursor.execute("""
                INSERT INTO CUSTOMER (EMAIL, FIRST_NAME, LAST_NAME, CUSTOMER_TYPE)
                VALUES (%s, %s, %s, 'REGISTERED')
            """, (email, first_name, last_name))
            
            # 2. Insert Primary Phone into CUSTOMER_PHONE_NUMBERS
            cursor.execute("""
                INSERT INTO CUSTOMER_PHONE_NUMBERS (EMAIL, PHONE_NUM)
                VALUES (%s, %s)
            """, (email, phone_num))
            
            # 3. Insert Additional Phones
            if additional_phones:
                for p in additional_phones:
                    if p != phone_num: # Avoid duplicate
                         cursor.execute("""
                            INSERT INTO CUSTOMER_PHONE_NUMBERS (EMAIL, PHONE_NUM)
                            VALUES (%s, %s)
                        """, (email, p))

            # 4. Insert into REGISTERED_CUSTOMER (Normalized: No Name/Phone/Type columns)
            cursor.execute("""
                INSERT INTO REGISTERED_CUSTOMER (EMAIL, PASSPORT_NUM, CUSTOMER_PASSWORD, BIRTH_DATE, REGISTRATION_DATE, TOKENS)
                VALUES (%s, %s, %s, %s, CURDATE(), 0)
            """, (email, passport_num, password, birth_date))
        
        return True

    @staticmethod
    def create_guest_customer(email, first_name, last_name, phone_num):
        """
        Creates a guest customer if doesn't exist.
        Returns: True on success
        """
        with db_transaction() as cursor:
            cursor.execute("SELECT EMAIL FROM CUSTOMER WHERE EMAIL=%s", (email,))
            if not cursor.fetchone():
                cursor.execute(
                    "INSERT INTO CUSTOMER (EMAIL, FIRST_NAME, LAST_NAME, CUSTOMER_TYPE) VALUES (%s, %s, %s, 'GUEST')",
                    (email, first_name, last_name)
                )
                # Insert phone number into CUSTOMER_PHONE_NUMBERS
                cursor.execute(
                    "INSERT INTO CUSTOMER_PHONE_NUMBERS (EMAIL, PHONE_NUM) VALUES (%s, %s)",
                    (email, phone_num)
                )
        return True

    @staticmethod
    def authenticate_customer(email, password):
        """
        Authenticates a registered customer by email and password.
        Returns: tuple (email, first_name, customer_type) or None
        """
        with db_cur() as cursor:
            cursor.execute("""
                SELECT C.EMAIL, C.FIRST_NAME, C.CUSTOMER_TYPE 
                FROM REGISTERED_CUSTOMER RC
                JOIN CUSTOMER C ON RC.EMAIL = C.EMAIL
                WHERE RC.EMAIL = %s AND RC.CUSTOMER_PASSWORD = %s
            """, (email, password))
            return cursor.fetchone()

    @staticmethod
    def authenticate_admin(employee_id, password):
        """
        Authenticates an admin/manager by employee ID and password.
        Returns: tuple (employee_id, first_name, last_name) or None
        """
        with db_cur() as cursor:
            cursor.execute("""
                SELECT M.EMPLOYEE_ID, E.FIRST_NAME, E.LAST_NAME 
                FROM MANAGER M 
                JOIN EMPLOYEE E ON M.EMPLOYEE_ID = E.EMPLOYEE_ID 
                WHERE M.EMPLOYEE_ID = %s AND M.ADMIN_PASSWORD = %s
            """, (employee_id, password))
            return cursor.fetchone()

    @staticmethod
    def get_customer_details(email):
        """
        Fetches full details for a registered customer (for profile display).
        Returns: dict with customer columns or None
        """
        sql_query = """
            SELECT C.FIRST_NAME, C.LAST_NAME, 
                   (SELECT PHONE_NUM FROM CUSTOMER_PHONE_NUMBERS WHERE EMAIL = %s LIMIT 1) as PHONE_NUM,
                   RC.PASSPORT_NUM, 
                   DATE_FORMAT(RC.BIRTH_DATE, '%Y-%m-%d'), 
                   DATE_FORMAT(RC.REGISTRATION_DATE, '%d/%m/%Y'), 
                   C.EMAIL,
                   COALESCE(RC.TOKENS, 0),
                   RC.CUSTOMER_PASSWORD
            FROM REGISTERED_CUSTOMER RC
            JOIN CUSTOMER C ON RC.EMAIL = C.EMAIL
            WHERE RC.EMAIL = %s
        """
        
        try:
            with db_cur() as cursor:
                cursor.execute(sql_query, (email, email))
                row = cursor.fetchone()
        except Exception:
            # If query failed (likely missing column), try to fix schema in a fresh connection
            try:
                with db_cur() as cursor:
                    cursor.execute("ALTER TABLE REGISTERED_CUSTOMER ADD COLUMN TOKENS INT DEFAULT 0")
            except Exception:
                pass # Column might exist or other error, proceed to retry

            # Retry the query with a fresh connection
            with db_cur() as cursor:
                cursor.execute(sql_query, (email, email))
                row = cursor.fetchone()

        if row:
            return {
                "first_name": row[0],
                "last_name": row[1],
                "phone": row[2],
                "passport": row[3],
                "birth_date": row[4],
                "registration_date": row[5],
                "email": row[6],
                "tokens": row[7],
                "password": row[8]
            }
        return None

    @staticmethod
    def check_employee_exists(employee_id):
        """
        Checks if employee ID already exists in EMPLOYEE table.
        Returns: True if exists, False otherwise
        """
        with db_cur() as cursor:
            cursor.execute("SELECT 1 FROM EMPLOYEE WHERE EMPLOYEE_ID = %s", (employee_id,))
            return cursor.fetchone() is not None

    @staticmethod
    def create_admin(employee_id, password, first_name, last_name, phone_num, city, street, house_num, work_start_date):
        """
        Creates a new admin/manager in the database.
        Inserts into both EMPLOYEE and MANAGER tables.
        Returns: True on success, raises exception on failure
        """
        with db_transaction() as cursor:
            # Insert into EMPLOYEE table first
            cursor.execute("""
                INSERT INTO EMPLOYEE (EMPLOYEE_ID, FIRST_NAME, LAST_NAME, PHONE_NUM, CITY, STREET, HOUSE_NUM, WORK_START_DATE)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """, (employee_id, first_name, last_name, phone_num, city, street, house_num, work_start_date))
            
            # Insert into MANAGER table
            cursor.execute("""
                INSERT INTO MANAGER (EMPLOYEE_ID, ADMIN_PASSWORD)
                VALUES (%s, %s)
            """, (employee_id, password))
            
            return True

    @staticmethod
    def deduct_tokens(email, max_amount):
        """
        Deducts tokens from a registered customer's account.
        Deducts min(current_tokens, max_amount) to avoid negative balance.
        Silently fails if any error occurs (as per original behavior).
        Returns: amount actually deducted, or 0 if failed/no tokens
        """
        try:
            with db_cur() as cursor:
                # Get current tokens
                cursor.execute("SELECT COALESCE(TOKENS, 0) FROM REGISTERED_CUSTOMER WHERE EMAIL = %s", (email,))
                result = cursor.fetchone()
                current_tokens = float(result[0]) if result else 0
                
                if current_tokens > 0:
                    tokens_to_deduct = min(current_tokens, max_amount)
                    cursor.execute(
                        "UPDATE REGISTERED_CUSTOMER SET TOKENS = TOKENS - %s WHERE EMAIL = %s",
                        (tokens_to_deduct, email)
                    )
                    return tokens_to_deduct
            return 0
        except Exception:
            return 0

# ============================================================================
# ORDER MANAGER CLASS - Order-related database operations
# ============================================================================

class OrderManager:
    """Manager class for order-related database operations."""
    
    @staticmethod
    def get_next_order_id():
        """
        Generates the next sequential Order ID.
        Returns: int
        """
        with db_cur() as cursor:
            cursor.execute("SELECT MAX(ORDER_ID) FROM ORDERS")
            max_id = cursor.fetchone()[0]
            if max_id:
                return int(max_id) + 1
            return 10000 # Start from 10000 if table empty
            
    @staticmethod
    def get_user_orders(email, filter_type="all"):
        """
        Fetches user orders from DB with optional filtering.
        Returns: raw database rows (10 columns)
        """
        # Ensure FLIGHT_NUM column exists (trigger logic from create_order if needed, 
        # but here we assume it exists or query might fail on first run if create_order wasn't called.
        # Ideally we'd run the fix here too, but for flow simplicity we rely on the fix being run globally or lazily).
        
        base_query = """
            SELECT 
                O.ORDER_ID, 
                F.FLIGHT_NUM, 
                R.ORIGIN_AIRPORT, 
                R.DESTINATION_AIRPORT,
                F.FILGHT_DATE, 
                F.FLIGHT_TIME,
                S.ROW_NUM, 
                S.COL_NUM,
                O.TOTAL_PRICE,
                O.ORDER_STATUS
            FROM ORDERS O
            LEFT JOIN SEAT S ON O.ORDER_ID = S.ORDER_ID
            JOIN FLIGHT F ON O.FLIGHT_NUM = F.FLIGHT_NUM
            JOIN ROUTE R ON F.ROUTE_ID = R.ROUTE_ID
            WHERE O.EMAIL = %s
        """
        
        # Support aliases: "completed" is treated as "occurred"
        if filter_type == "completed":
            filter_type = "occurred"

        if filter_type == "active":
            base_query += " AND O.ORDER_STATUS = 'ACTIVE' AND F.FILGHT_DATE >= CURDATE()"
        elif filter_type == "occurred":
            # Primary: orders explicitly marked as OCCURRED in DB
            # Fallback: old data where status stayed ACTIVE but flight date is in the past
            base_query += " AND (O.ORDER_STATUS = 'OCCURRED' OR (O.ORDER_STATUS = 'ACTIVE' AND F.FILGHT_DATE < CURDATE()))"
        elif filter_type == "cancelled_customer":
            base_query += " AND O.ORDER_STATUS = 'CANCELLED_BY_CUSTOMER'"
        elif filter_type == "cancelled_system":
            base_query += " AND O.ORDER_STATUS = 'CANCELLED_BY_SYSTEM'"
        
        # Add simpler default 'cancelled' filter just in case
        if filter_type == "all":
            # Show everything
            pass
        
        base_query += " ORDER BY F.FILGHT_DATE DESC"
        
        try:
            with db_cur() as cursor:
                cursor.execute(base_query, (email,))
                return cursor.fetchall()
        except Exception:
             # Self-healing: FLIGHT_NUM column missing? Add and backfill.
             try:
                 with db_cur() as cursor:
                     cursor.execute("ALTER TABLE ORDERS ADD COLUMN FLIGHT_NUM VARCHAR(45)")
                     cursor.execute("UPDATE ORDERS O JOIN SEAT S ON O.ORDER_ID = S.ORDER_ID SET O.FLIGHT_NUM = S.FLIGHT_NUM")
             except Exception:
                 pass
             
             # Retry query
             with db_cur() as cursor:
                cursor.execute(base_query, (email,))
                return cursor.fetchall()

    @staticmethod
    def lookup_order_by_id_email(order_id, email):
        """
        Looks up an order by Order ID and Email.
        Returns: dict with order details or None if not found
        """
        with db_cur() as cursor:
            # Self-healing check (FLIGHT_NUM) is done in create_order/get_user_orders, 
            # assume available here or handle gracefully by falling back if needed.
            # We use O.FLIGHT_NUM for joining.
            cursor.execute("""
                SELECT O.ORDER_ID, O.TOTAL_PRICE, O.ORDER_STATUS, O.CREATION_DATE,
                       O.FLIGHT_NUM, R.ORIGIN_AIRPORT, R.DESTINATION_AIRPORT, F.FILGHT_DATE,
                       COALESCE(O.CANCELLATION_FEE, 0) as CANCELLATION_FEE
                FROM ORDERS O
                JOIN FLIGHT F ON O.FLIGHT_NUM = F.FLIGHT_NUM
                JOIN ROUTE R ON F.ROUTE_ID = R.ROUTE_ID
                WHERE O.ORDER_ID = %s AND LOWER(O.EMAIL) = LOWER(%s)
                LIMIT 1
            """, (order_id, email))
            result = cursor.fetchone()
            
            if not result:
                # If O.FLIGHT_NUM is null (old order before migration), try fallback via SEAT
                cursor.execute("""
                    SELECT O.ORDER_ID, O.TOTAL_PRICE, O.ORDER_STATUS, O.CREATION_DATE,
                           F.FLIGHT_NUM, R.ORIGIN_AIRPORT, R.DESTINATION_AIRPORT, F.FILGHT_DATE,
                           COALESCE(O.CANCELLATION_FEE, 0) as CANCELLATION_FEE
                    FROM ORDERS O
                    JOIN SEAT S ON O.ORDER_ID = S.ORDER_ID
                    JOIN FLIGHT F ON S.FLIGHT_NUM = F.FLIGHT_NUM
                    JOIN ROUTE R ON F.ROUTE_ID = R.ROUTE_ID
                    WHERE O.ORDER_ID = %s AND LOWER(O.EMAIL) = LOWER(%s)
                    LIMIT 1
                """, (order_id, email))
                result = cursor.fetchone()
                
                if not result:
                    return None
            
            # Get Seat Info (may be empty for cancelled orders)
            cursor.execute("SELECT CONCAT(ROW_NUM, COL_NUM) FROM SEAT WHERE ORDER_ID = %s", (order_id,))
            seats = [row[0] for row in cursor.fetchall()]
            
            # Get Business/Economy pricing
            flight_num = result[4]
            plane_info = FlightManager.get_flight_seat_info(flight_num)
            business_rows = plane_info[2] if plane_info else 0
            
            _, prices = FlightManager.get_flight_details_for_checkout(flight_num)
            economy_price = prices.get('ECONOMY', 0)
            business_price = prices.get('BUSINESS', 0)
            
            seats_details = []
            for seat in seats:
                import re
                match = re.match(r"(\d+)", seat)
                seat_class = "Economy"
                seat_price = economy_price
                
                if match:
                    row_num = int(match.group(1))
                    if row_num <= business_rows:
                        seat_class = "Business"
                        seat_price = business_price
                
                seats_details.append({
                    "seat_id": seat,
                    "class": seat_class,
                    "price": int(seat_price)
                })

            flight_date = result[7]
            cancellation_fee = float(result[8]) if len(result) > 8 else 0
            now = datetime.now()
            hours_until_flight = (datetime.combine(flight_date, datetime.min.time()) - now).total_seconds() / 3600
            can_cancel = hours_until_flight > 36 and result[2] == 'ACTIVE'
            
            # For cancelled orders, refund = total_price - cancellation_fee
            total_price = float(result[1])
            refund_amount = total_price - cancellation_fee if cancellation_fee > 0 else total_price

            return {
                "order_id": result[0],
                "total_price": total_price,
                "cancellation_fee": cancellation_fee,
                "refund_amount": refund_amount,
                "price_per_seat": int(total_price / len(seats)) if seats else 0,
                "status": result[2],
                "flight_num": result[4],
                "origin": result[5],
                "destination": result[6],
                "flight_date": result[7].strftime("%d/%m/%Y") if result[7] else "",
                "seats": ", ".join(seats),
                "seats_details": seats_details,
                "can_cancel": can_cancel,
                "creation_date": result[3].strftime("%d/%m/%Y") if result[3] else ""
            }

    @staticmethod
    def get_order_cancellation_info(order_id):
        """
        Gets order info needed for cancellation (flight date, time, total price).
        Returns: tuple (flight_date, flight_time, total_price) or None
        """
        with db_cur() as cursor:
            cursor.execute("""
                SELECT F.FILGHT_DATE, F.FLIGHT_TIME, O.TOTAL_PRICE, O.EMAIL
                FROM ORDERS O
                JOIN SEAT S ON O.ORDER_ID = S.ORDER_ID
                JOIN FLIGHT F ON S.FLIGHT_NUM = F.FLIGHT_NUM
                WHERE O.ORDER_ID = %s
                LIMIT 1
            """, (order_id,))
            return cursor.fetchone()

    @staticmethod
    def calculate_refund(flight_date, flight_time, total_price_paid):
        """
        Calculates refund amount based on time until flight.
        Returns: tuple (refund_amount, order_status, message)
        """
        if isinstance(flight_time, timedelta):
            flight_time_val = (datetime.min + flight_time).time()
        else:
            flight_time_val = flight_time

        departure_datetime = datetime.combine(flight_date, flight_time_val)
        hours_until_flight = (departure_datetime - datetime.now()).total_seconds() / 3600
        
        # ORDER_STATUS is ENUM in schema: ACTIVE / CANCELLED_BY_CUSTOMER / CANCELLED_BY_SYSTEM / OCCURRED
        # We only compute refund + message here; status is handled by cancel_order_with_refund().
        if hours_until_flight > 36:
            refund_amount = total_price_paid * 0.95
            message = f"Refund amount (after 5% fee): ${refund_amount:.2f}"
        else:
            refund_amount = 0.0
            message = "Cancellation less than 36h before flight. No refund."
        
        return refund_amount, message

    @staticmethod
    def create_order(order_id, email, customer_type, total_price, flight_num):
        """
        Creates a new order in the database.
        Includes self-healing for schema updates (FLIGHT_NUM column).
        """
        with db_cur() as cursor:
            # Self-healing: Ensure FLIGHT_NUM column exists
            try:
                cursor.execute("SELECT FLIGHT_NUM FROM ORDERS LIMIT 1")
            except Exception:
                cursor.execute("ALTER TABLE ORDERS ADD COLUMN FLIGHT_NUM VARCHAR(45)")
                # Backfill existing orders from SEAT table
                cursor.execute("""
                    UPDATE ORDERS O 
                    JOIN SEAT S ON O.ORDER_ID = S.ORDER_ID 
                    SET O.FLIGHT_NUM = S.FLIGHT_NUM
                """)
            
            cursor.execute("""
                INSERT INTO ORDERS (ORDER_ID, EMAIL, CUSTOMER_TYPE, ORDER_STATUS, TOTAL_PRICE, CREATION_DATE, FLIGHT_NUM)
                VALUES (%s, %s, %s, 'ACTIVE', %s, CURDATE(), %s)
            """, (order_id, email, customer_type, total_price, flight_num))

    @staticmethod
    def cancel_order_with_refund(order_id, refund_amount, email, fee_amount):
        """
        Cancels an order, saves cancellation fee, and refunds tokens.
        Keeps TOTAL_PRICE as original for display purposes.
        """
        # Self-healing: Ensure CANCELLATION_FEE column exists
        try:
             with db_cur() as cursor:
                cursor.execute("SELECT CANCELLATION_FEE FROM ORDERS LIMIT 1")
        except Exception:
            try:
                with db_cur() as cursor:
                    cursor.execute("ALTER TABLE ORDERS ADD COLUMN CANCELLATION_FEE FLOAT DEFAULT 0")
            except:
                pass

        with db_transaction() as cursor:
            # 1. Update Order Status (schema enum) AND Save Fee
            cursor.execute("""
                UPDATE ORDERS 
                SET ORDER_STATUS = 'CANCELLED_BY_CUSTOMER', CANCELLATION_FEE = %s
                WHERE ORDER_ID = %s
            """, (fee_amount, order_id))
            
            # 2. Release Seats (make available again, keep ORDER_ID for history)
            cursor.execute("UPDATE SEAT SET AVAILABILITY = 1 WHERE ORDER_ID = %s", (order_id,))
            
            # 3. Add Refund to Tokens (Only for Registered Customers)
            # Check if email is registered first
            cursor.execute("SELECT 1 FROM REGISTERED_CUSTOMER WHERE EMAIL = %s", (email,))
            if cursor.fetchone():
                cursor.execute("""
                    UPDATE REGISTERED_CUSTOMER 
                    SET TOKENS = COALESCE(TOKENS, 0) + %s 
                    WHERE EMAIL = %s
                """, (refund_amount, email))
            
            return True

    @staticmethod
    def get_company_profits():
        """
        Gets total company profits:
        - Full price for ACTIVE orders
        - Cancellation fee for CANCELLED_BY_CUSTOMER
        - Nothing for CANCELLED_BY_SYSTEM (full refund)
        """
        try:
            with db_cur() as cursor:
                # Ensure CANCELLATION_FEE column exists
                try:
                    cursor.execute("SELECT CANCELLATION_FEE FROM ORDERS LIMIT 1")
                except Exception:
                    cursor.execute("ALTER TABLE ORDERS ADD COLUMN CANCELLATION_FEE FLOAT DEFAULT 0")
                
                # Calculate profits with consistent logic
                cursor.execute("""
                    SELECT COALESCE(SUM(
                        CASE 
                            WHEN ORDER_STATUS = 'CANCELLED_BY_SYSTEM' THEN 0
                            WHEN ORDER_STATUS = 'CANCELLED_BY_CUSTOMER' THEN COALESCE(CANCELLATION_FEE, 0)
                            ELSE CAST(TOTAL_PRICE AS DECIMAL(10,2))
                        END
                    ), 0) as TOTAL_PROFIT 
                    FROM ORDERS
                """)
                result = cursor.fetchone()
                return float(result[0]) if result and result[0] else 0
        except Exception as e:
            return 0



# SEAT MANAGER CLASS - Seat-related database operations


class SeatManager:
    """Manager class for seat-related database operations."""
    
    @staticmethod
    def generate_seat_map(total_seats):
        """
        Generates a list of seat identifiers (e.g., '1A', '1B') based on total seats.
        Assumes 6 seats per row (A-F).
        Returns: list of seat codes
        """
        seats = []
        letters = ['A', 'B', 'C', 'D', 'E', 'F']
        
        current_seat_count = 0
        row = 1
        
        while current_seat_count < total_seats:
            for letter in letters:
                if current_seat_count < total_seats:
                    seats.append(f"{row}{letter}")
                    current_seat_count += 1
            row += 1
        return seats

    @staticmethod
    def get_taken_seats(flight_num):
        """
        Gets list of taken seat codes for a flight.
        Returns: list of seat codes like ['1A', '1B', '2C']
        """
        with db_cur() as cursor:
            cursor.execute("""
                SELECT CONCAT(ROW_NUM, COL_NUM) 
                FROM SEAT 
                WHERE FLIGHT_NUM = %s AND AVAILABILITY = 0
            """, (flight_num,))
            return [row[0] for row in cursor.fetchall()]

    @staticmethod
    def get_seat_price(flight_num, class_type='ECONOMY'):
        """
        Gets the price per seat for a flight and class.
        Returns: float price or 100.0 as default
        """
        with db_cur() as cursor:
            cursor.execute("""
                SELECT FC.CLASS_PRICE 
                FROM FLIGHT_CLASS FC
                JOIN FLIGHT F ON FC.FLIGHT_NUM = F.FLIGHT_NUM AND FC.PLANE_ID = F.PLANE_ID
                WHERE F.FLIGHT_NUM = %s AND FC.CLASS_TYPE = %s
            """, (flight_num, class_type))
            res = cursor.fetchone()
            return float(res[0]) if res else 0

    @staticmethod
    def book_seats(flight_num, selected_seats, order_id):
        """
        Books the selected seats for an order.
        Determines correct price per seat based on seat class (Business/Economy).
        Raises Exception if seat is already taken.
        """
        with db_cur() as cursor:
            # Get PLANE_ID for this flight
            cursor.execute("""
                SELECT F.PLANE_ID 
                FROM FLIGHT F
                WHERE F.FLIGHT_NUM = %s
                LIMIT 1
            """, (flight_num,))
            flight_info = cursor.fetchone()
            plane_id = flight_info[0] if flight_info else None
            
            # Get business rows count for this flight
            seat_info = FlightManager.get_flight_seat_info(flight_num)
            business_rows_count = seat_info[2] if seat_info else 0
            
            # Get class prices from DB
            _, prices = FlightManager.get_flight_details_for_checkout(flight_num)
            economy_price = prices.get('ECONOMY', 0)
            business_price = prices.get('BUSINESS', 0)
            
            for seat_code in selected_seats:
                # Skip empty or invalid seat codes
                if not seat_code or len(seat_code) < 2:
                    continue
                    
                row_num = seat_code[:-1]
                col_num = seat_code[-1]
                
                # Determine class and price for this seat
                seat_row = int(row_num)
                if seat_row <= business_rows_count:
                    class_type = 'BUSINESS'
                    seat_price = business_price
                else:
                    class_type = 'ECONOMY'
                    seat_price = economy_price
                
                cursor.execute("""
                    SELECT AVAILABILITY FROM SEAT 
                    WHERE FLIGHT_NUM = %s AND PLANE_ID = %s AND ROW_NUM = %s AND COL_NUM = %s
                """, (flight_num, plane_id, row_num, col_num))
                s_res = cursor.fetchone()
                
                if s_res and s_res[0] == 0:
                    raise Exception(f"Seat {seat_code} was just taken by someone else.")
                
                if s_res:
                    cursor.execute("""
                        UPDATE SEAT SET AVAILABILITY = 0, ORDER_ID = %s, PRICE = %s, CLASS_TYPE = %s
                        WHERE FLIGHT_NUM = %s AND PLANE_ID = %s AND ROW_NUM = %s AND COL_NUM = %s
                    """, (order_id, seat_price, class_type, flight_num, plane_id, row_num, col_num))
                else:
                    cursor.execute("""
                        INSERT INTO SEAT (ROW_NUM, COL_NUM, PRICE, AVAILABILITY, FLIGHT_NUM, CLASS_TYPE, ORDER_ID, PLANE_ID)
                        VALUES (%s, %s, %s, 0, %s, %s, %s, %s)
                    """, (row_num, col_num, seat_price, flight_num, class_type, order_id, plane_id))

    @staticmethod
    def calculate_total_price(flight_num, selected_seats):
        """
        Calculates total price for selected seats based on their class.
        Seats in business rows (row number <= business_rows_count) get business price.
        All other seats get economy price.
        Returns: float total price
        """
        # Get flight seat info (includes business rows count)
        seat_info = FlightManager.get_flight_seat_info(flight_num)
        business_rows_count = seat_info[2] if seat_info else 0
        
        # Get class prices
        _, prices = FlightManager.get_flight_details_for_checkout(flight_num)
        economy_price = prices.get('ECONOMY', 0)
        business_price = prices.get('BUSINESS', 0)
        
        total_price = 0
        for seat in selected_seats:
            # Skip empty or invalid seat codes
            if not seat or len(seat) < 2:
                continue
            # Extract row number from seat code (e.g., "12A" -> 12)
            match = re.match(r"(\d+)", seat)
            if match and int(match.group(1)) <= business_rows_count:
                total_price += business_price
            elif match:
                total_price += economy_price
        
        return total_price



# ADMIN FLIGHT MANAGER CLASS - Admin operations for flights


class AdminFlightManager:
    """Manager class for admin flight operations (creation, cancellation, etc.)."""
    
    @staticmethod
    def calculate_flight_duration(origin, destination):
        """
        Get flight duration from the ROUTE table in the database.
        Returns duration in hours (float).
        """
        with db_cur() as cursor:
            cursor.execute("""
                SELECT DURATION FROM ROUTE 
                WHERE ORIGIN_AIRPORT = %s AND DESTINATION_AIRPORT = %s
            """, (origin, destination))
            result = cursor.fetchone()
            if result:
                return float(result[0])
            raise ValueError("Route not found")

    @staticmethod
    def get_airports_for_form():
        """
        Fetches airports formatted for form dropdowns.
        Returns: list of dicts with airport_id and airport_name
        """
        airports = []
        with db_cur() as cursor:
            cursor.execute("SELECT AIRPORT_NAME, CITY FROM AIRPORT ORDER BY CITY")
            results = cursor.fetchall()
            for row in results:
                airports.append({
                    "airport_id": row[0],
                    "airport_name": f"{row[1]} ({row[0]})"
                })
        return airports

    @staticmethod
    def get_available_planes(duration, flight_date, flight_time):
        """
        Get available planes based on flight duration.
        Long flights (>6 hours) need BIG planes.
        Planes must be available 24 hours after landing from previous flight.
        Returns: list of plane tuples
        """
        from datetime import datetime, timedelta
        
        # Parse requested flight datetime
        requested_datetime = datetime.strptime(f"{flight_date} {flight_time}", "%Y-%m-%d %H:%M")
        
        with db_cur() as cursor:
            # Get all planes (filtered by size if needed)
            # Include calculated TOTAL_SEATS based on SIZE (BIG=180, SMALL=120)
            if duration > 6:
                cursor.execute("SELECT PLANE_ID, MANIFACTURER, SIZE FROM PLANE WHERE SIZE = 'BIG'")
            else:
                cursor.execute("SELECT PLANE_ID, MANIFACTURER, SIZE FROM PLANE")
            
            all_planes = cursor.fetchall()
            available_planes = []
            
            for plane in all_planes:
                plane_id = plane[0]
                
                # Check all ACTIVE flights for this plane in the last 2 days
                cursor.execute("""
                    SELECT F.FILGHT_DATE, F.FLIGHT_TIME, R.DURATION
                    FROM FLIGHT F
                    JOIN ROUTE R ON F.ROUTE_ID = R.ROUTE_ID
                    WHERE F.PLANE_ID = %s 
                    AND F.FLIGHT_STATUS = 'ACTIVE'
                    AND F.FILGHT_DATE >= DATE_SUB(%s, INTERVAL 2 DAY)
                    AND F.FILGHT_DATE <= %s
                """, (plane_id, flight_date, flight_date))
                
                flights = cursor.fetchall()
                is_available = True
                
                for f_date, f_time, f_duration in flights:
                    # Calculate landing time of existing flight
                    if hasattr(f_time, 'seconds'):
                        flight_time_obj = (datetime.min + f_time).time()
                    else:
                        flight_time_obj = datetime.strptime(str(f_time), "%H:%M:%S").time()
                    
                    departure_dt = datetime.combine(f_date, flight_time_obj)
                    landing_dt = departure_dt + timedelta(hours=float(f_duration))
                    earliest_next_flight = landing_dt + timedelta(hours=24)
                    
                    # Check if requested flight is at least 24 hours after landing
                    if requested_datetime < earliest_next_flight:
                        is_available = False
                        break
                
                if is_available:
                    # Fetch real capacity from DB
                    capacity = AdminFlightManager.get_plane_capacity(plane_id)
                    # Append tuple with capacity (ID, Manufacturer, Size, Capacity)
                    available_planes.append((plane[0], plane[1], plane[2], capacity))
            
            if not available_planes:
                raise ValueError("No planes available (24h rest period required after each flight)")
            return available_planes

    @staticmethod
    def get_available_pilots(duration, flight_date, flight_time, origin_airport=None):
        """
        Get available pilots based on duration and date.
        - 24h rest after landing required
        - Pilot must be at origin_airport (their last landing destination)
        - Only pilots with NO flights ever have no location constraint
        """
        from datetime import datetime, timedelta
        
        requested_datetime = datetime.strptime(f"{flight_date} {flight_time}", "%Y-%m-%d %H:%M")
        
        with db_cur() as cursor:
            # Get all pilots (filtered by long flight qualification if needed)
            if duration > 6:
                cursor.execute("""
                    SELECT P.EMPLOYEE_ID, E.FIRST_NAME, E.LAST_NAME 
                    FROM PILOT P 
                    JOIN EMPLOYEE E ON P.EMPLOYEE_ID = E.EMPLOYEE_ID
                    WHERE P.LONG_FLIGHT_QUALIFICATION = 1
                """)
            else:
                cursor.execute("""
                    SELECT P.EMPLOYEE_ID, E.FIRST_NAME, E.LAST_NAME 
                    FROM PILOT P 
                    JOIN EMPLOYEE E ON P.EMPLOYEE_ID = E.EMPLOYEE_ID
                """)
            
            all_pilots = cursor.fetchall()
            available_pilots = []
            
            for pilot in all_pilots:
                pilot_id = pilot[0]
                is_available = True
                
                # Get pilot's MOST RECENT flight ever (to find current location)
                cursor.execute("""
                    SELECT R.DESTINATION_AIRPORT
                    FROM PILOTS_IN_FLIGHT PIF
                    JOIN FLIGHT F ON PIF.FLIGHT_NUM = F.FLIGHT_NUM
                    JOIN ROUTE R ON F.ROUTE_ID = R.ROUTE_ID
                    WHERE PIF.EMPLOYEE_ID = %s 
                    AND F.FLIGHT_STATUS = 'ACTIVE'
                    ORDER BY F.FILGHT_DATE DESC, F.FLIGHT_TIME DESC
                    LIMIT 1
                """, (pilot_id,))
                
                location_result = cursor.fetchone()
                current_location = location_result[0] if location_result else None
                
                # Check location constraint: pilot must be at origin_airport
                # Only applies if pilot has previous flights (current_location is not None)
                if origin_airport and current_location:
                    if current_location != origin_airport:
                        is_available = False
                
                if not is_available:
                    continue
                
                # Check 24h rest - only check flights in last 2 days
                cursor.execute("""
                    SELECT F.FILGHT_DATE, F.FLIGHT_TIME, R.DURATION
                    FROM PILOTS_IN_FLIGHT PIF
                    JOIN FLIGHT F ON PIF.FLIGHT_NUM = F.FLIGHT_NUM
                    JOIN ROUTE R ON F.ROUTE_ID = R.ROUTE_ID
                    WHERE PIF.EMPLOYEE_ID = %s 
                    AND F.FLIGHT_STATUS IN ('ACTIVE', 'CANCELLED_BY_ADMIN')
                    AND F.FILGHT_DATE >= DATE_SUB(%s, INTERVAL 2 DAY)
                    AND F.FILGHT_DATE <= %s
                """, (pilot_id, flight_date, flight_date))
                
                flights = cursor.fetchall()
                
                for f_date, f_time, f_duration in flights:
                    if hasattr(f_time, 'seconds'):
                        flight_time_obj = (datetime.min + f_time).time()
                    else:
                        flight_time_obj = datetime.strptime(str(f_time), "%H:%M:%S").time()
                    
                    departure_dt = datetime.combine(f_date, flight_time_obj)
                    landing_dt = departure_dt + timedelta(hours=float(f_duration))
                    earliest_next_flight = landing_dt + timedelta(hours=24)
                    
                    if requested_datetime < earliest_next_flight:
                        is_available = False
                        break
                
                if is_available:
                    available_pilots.append(pilot)
            
            if not available_pilots:
                raise ValueError("No pilots available (24h rest and location constraints)")
            return available_pilots

    @staticmethod
    def get_available_flight_attendants(duration, flight_date, flight_time, origin_airport=None):
        """
        Get available flight attendants based on duration and date.
        - 24h rest after landing required
        - Attendant must be at origin_airport (their last landing destination)
        - Only attendants with NO flights ever have no location constraint
        """
        from datetime import datetime, timedelta
        
        requested_datetime = datetime.strptime(f"{flight_date} {flight_time}", "%Y-%m-%d %H:%M")
        
        with db_cur() as cursor:
            # Get all flight attendants (filtered by long flight qualification if needed)
            if duration > 6:
                cursor.execute("""
                    SELECT FA.EMPLOYEE_ID, E.FIRST_NAME, E.LAST_NAME 
                    FROM FLIGHT_ATTENDANT FA 
                    JOIN EMPLOYEE E ON FA.EMPLOYEE_ID = E.EMPLOYEE_ID
                    WHERE FA.LONG_FLIGHT_QUALIFICATION = 1
                """)
            else:
                cursor.execute("""
                    SELECT FA.EMPLOYEE_ID, E.FIRST_NAME, E.LAST_NAME 
                    FROM FLIGHT_ATTENDANT FA 
                    JOIN EMPLOYEE E ON FA.EMPLOYEE_ID = E.EMPLOYEE_ID
                """)
            
            all_attendants = cursor.fetchall()
            available_attendants = []
            
            for attendant in all_attendants:
                attendant_id = attendant[0]
                is_available = True
                
                # Get attendant's MOST RECENT flight ever (to find current location)
                cursor.execute("""
                    SELECT R.DESTINATION_AIRPORT
                    FROM FLIGHT_ATTENDANT_IN_FLIGHT FAIF
                    JOIN FLIGHT F ON FAIF.FLIGHT_NUM = F.FLIGHT_NUM
                    JOIN ROUTE R ON F.ROUTE_ID = R.ROUTE_ID
                    WHERE FAIF.EMPLOYEE_ID = %s 
                    AND F.FLIGHT_STATUS = 'ACTIVE'
                    ORDER BY F.FILGHT_DATE DESC, F.FLIGHT_TIME DESC
                    LIMIT 1
                """, (attendant_id,))
                
                location_result = cursor.fetchone()
                current_location = location_result[0] if location_result else None
                
                # Check location constraint: attendant must be at origin_airport
                if origin_airport and current_location:
                    if current_location != origin_airport:
                        is_available = False
                
                if not is_available:
                    continue
                
                # Check 24h rest - only check flights in last 2 days
                cursor.execute("""
                    SELECT F.FILGHT_DATE, F.FLIGHT_TIME, R.DURATION
                    FROM FLIGHT_ATTENDANT_IN_FLIGHT FAIF
                    JOIN FLIGHT F ON FAIF.FLIGHT_NUM = F.FLIGHT_NUM
                    JOIN ROUTE R ON F.ROUTE_ID = R.ROUTE_ID
                    WHERE FAIF.EMPLOYEE_ID = %s 
                    AND F.FLIGHT_STATUS IN ('ACTIVE', 'CANCELLED_BY_ADMIN')
                    AND F.FILGHT_DATE >= DATE_SUB(%s, INTERVAL 2 DAY)
                    AND F.FILGHT_DATE <= %s
                """, (attendant_id, flight_date, flight_date))
                
                flights = cursor.fetchall()
                
                for f_date, f_time, f_duration in flights:
                    if hasattr(f_time, 'seconds'):
                        flight_time_obj = (datetime.min + f_time).time()
                    else:
                        flight_time_obj = datetime.strptime(str(f_time), "%H:%M:%S").time()
                    
                    departure_dt = datetime.combine(f_date, flight_time_obj)
                    landing_dt = departure_dt + timedelta(hours=float(f_duration))
                    earliest_next_flight = landing_dt + timedelta(hours=24)
                    
                    if requested_datetime < earliest_next_flight:
                        is_available = False
                        break
                
                if is_available:
                    available_attendants.append(attendant)
            
            if not available_attendants:
                raise ValueError("No flight attendants available (24h rest and location constraints)")
            return available_attendants

    @staticmethod
    def get_next_flight_number():
        """Get the next available flight number."""
        with db_cur() as cursor:
            cursor.execute("SELECT COALESCE(MAX(FLIGHT_NUM), 0) + 1 FROM FLIGHT")
            result = cursor.fetchone()
            return result[0] if result else 1

    @staticmethod
    def get_plane_size(plane_id):
        """Fetch the size of a specific plane."""
        with db_cur() as cursor:
            cursor.execute("SELECT SIZE FROM PLANE WHERE PLANE_ID = %s", (plane_id,))
            res = cursor.fetchone()
            return res[0] if res else None

    @staticmethod
    def get_plane_config(plane_id):
        """Fetch size and business rows config for a plane."""
        with db_cur() as cursor:
            # Try to fetch BUSINESS_ROWS, default to 0 if column doesn't exist (handled by DB schema update)
            cursor.execute("SELECT SIZE, BUSINESS_ROWS FROM PLANE WHERE PLANE_ID = %s", (plane_id,))
            res = cursor.fetchone()
            if res:
                return {'size': res[0], 'business_rows': res[1]}
            return None

    @staticmethod
    def validate_flight_plane(plane_id):
        """Validate that exactly one plane is selected."""
        if not plane_id:
            raise ValueError("Select a plane")
        return plane_id

    @staticmethod
    def get_plane_capacity(plane_id):
        """Fetch total seat count for a plane from the CLASS table."""
        with db_cur() as cursor:
            # User expectation: SEAT_COUNT is a property in every class
            cursor.execute("SELECT SUM(SEAT_COUNT) FROM CLASS WHERE PLANE_ID = %s", (plane_id,))
            res = cursor.fetchone()
            return int(res[0]) if res and res[0] else 0

    @staticmethod
    def validate_flight_pilots(pilot_ids, plane_size):
        """Validate the correct number of pilots based on plane size."""
        if not pilot_ids:
            raise ValueError("Select pilots")
        
        if isinstance(pilot_ids, str):
            pilot_ids = [pilot_ids]
        
        required = 3 if plane_size == 'BIG' else 2
        
        if len(pilot_ids) < required:
            raise ValueError(f"Need at least {required} pilots for a {plane_size} plane")
        return pilot_ids[:required]

    @staticmethod
    def validate_flight_attendants(attendant_ids, plane_size):
        """Validate the correct number of flight attendants based on plane size."""
        if not attendant_ids:
            raise ValueError("Select flight attendants")
        
        if isinstance(attendant_ids, str):
            attendant_ids = [attendant_ids]
        
        required = 6 if plane_size == 'BIG' else 3
        
        if len(attendant_ids) < required:
            raise ValueError(f"Need at least {required} flight attendants for a {plane_size} plane")
        return attendant_ids[:required]

    @staticmethod
    def create_new_flight(origin, destination, flight_date, flight_time, flight_num, 
                          plane_id, pilots, flight_attendants, total_seats, duration, 
                          business_rows=0, economy_price=100, business_price=150, route_id=None):
        """
        Insert a new flight into the database.
        Returns: flight_num on success, raises exception on failure
        """
        with db_transaction() as cursor:
            if not route_id:
                cursor.execute("""
                    SELECT ROUTE_ID FROM ROUTE 
                    WHERE ORIGIN_AIRPORT = %s AND DESTINATION_AIRPORT = %s
                """, (origin, destination))
                route_result = cursor.fetchone()
                if route_result:
                    route_id = route_result[0]
                else:
                    cursor.execute("""
                        INSERT INTO ROUTE (ORIGIN_AIRPORT, DESTINATION_AIRPORT, DURATION)
                        VALUES (%s, %s, %s)
                    """, (origin, destination, duration))
                    cursor.execute("SELECT LAST_INSERT_ID()")
                    route_id = cursor.fetchone()[0]
            
            cursor.execute("""
                INSERT INTO FLIGHT (FLIGHT_NUM, ROUTE_ID, FLIGHT_STATUS, FLIGHT_TIME, FILGHT_DATE, PLANE_ID)
                VALUES (%s, %s, 'ACTIVE', %s, %s, %s)
            """, (flight_num, route_id, flight_time, flight_date, plane_id))
            
            total_rows = total_seats // 6
            
            if duration > 6 and business_rows > 0:
                # Insert FLIGHT_CLASS records for pricing
                cursor.execute("""
                    INSERT INTO FLIGHT_CLASS (FLIGHT_NUM, PLANE_ID, CLASS_TYPE, CLASS_PRICE)
                    VALUES (%s, %s, 'BUSINESS', %s)
                """, (flight_num, plane_id, business_price))
                
                cursor.execute("""
                    INSERT INTO FLIGHT_CLASS (FLIGHT_NUM, PLANE_ID, CLASS_TYPE, CLASS_PRICE)
                    VALUES (%s, %s, 'ECONOMY', %s)
                """, (flight_num, plane_id, economy_price))
                
                # Insert Business Seats
                for row in range(1, business_rows + 1):
                    for col_letter in ['A', 'B', 'C', 'D', 'E', 'F']:
                        cursor.execute("""
                            INSERT INTO SEAT (ROW_NUM, COL_NUM, PRICE, AVAILABILITY, FLIGHT_NUM, CLASS_TYPE, PLANE_ID)
                            VALUES (%s, %s, %s, 1, %s, 'BUSINESS', %s)
                        """, (row, col_letter, business_price, flight_num, plane_id))
                
                # Insert Economy Seats
                for row in range(business_rows + 1, total_rows + 1):
                    for col_letter in ['A', 'B', 'C', 'D', 'E', 'F']:
                        cursor.execute("""
                            INSERT INTO SEAT (ROW_NUM, COL_NUM, PRICE, AVAILABILITY, FLIGHT_NUM, CLASS_TYPE, PLANE_ID)
                            VALUES (%s, %s, %s, 1, %s, 'ECONOMY', %s)
                        """, (row, col_letter, economy_price, flight_num, plane_id))
            else:
                # Economy only
                cursor.execute("""
                    INSERT INTO FLIGHT_CLASS (FLIGHT_NUM, PLANE_ID, CLASS_TYPE, CLASS_PRICE)
                    VALUES (%s, %s, 'ECONOMY', %s)
                """, (flight_num, plane_id, economy_price))
                
                for row in range(1, total_rows + 1):
                    for col_letter in ['A', 'B', 'C', 'D', 'E', 'F']:
                        cursor.execute("""
                            INSERT INTO SEAT (ROW_NUM, COL_NUM, PRICE, AVAILABILITY, FLIGHT_NUM, CLASS_TYPE, PLANE_ID)
                            VALUES (%s, %s, %s, 1, %s, 'ECONOMY', %s)
                        """, (row, col_letter, economy_price, flight_num, plane_id))
            
            for pilot_id in pilots:
                cursor.execute("""
                    INSERT INTO PILOTS_IN_FLIGHT (EMPLOYEE_ID, FLIGHT_NUM)
                    VALUES (%s, %s)
                """, (pilot_id, flight_num))
            
            for attendant_id in flight_attendants:
                cursor.execute("""
                    INSERT INTO FLIGHT_ATTENDANT_IN_FLIGHT (EMPLOYEE_ID, FLIGHT_NUM)
                    VALUES (%s, %s)
                """, (attendant_id, flight_num))
            
            return flight_num

    @staticmethod
    def get_all_flights_for_manage(status_filter='ALL'):
        """
        Fetch all flights for admin management, optionally filtered by status.
        Returns: list of dicts
        """
        with db_cur() as cursor:
            query = """
                SELECT F.FLIGHT_NUM, R.ORIGIN_AIRPORT, R.DESTINATION_AIRPORT, 
                       F.FILGHT_DATE, F.FLIGHT_TIME, F.FLIGHT_STATUS, 
                       (SELECT COUNT(*) FROM ORDERS O 
                        JOIN SEAT S ON O.ORDER_ID = S.ORDER_ID 
                        WHERE S.FLIGHT_NUM = F.FLIGHT_NUM AND O.ORDER_STATUS = 'ACTIVE') as BOOKED_SEATS
                FROM FLIGHT F
                JOIN ROUTE R ON F.ROUTE_ID = R.ROUTE_ID
            """
            
            params = []
            if status_filter != 'ALL':
                query += " WHERE F.FLIGHT_STATUS = %s"
                params.append(status_filter)
                
            query += " ORDER BY F.FILGHT_DATE ASC, F.FLIGHT_TIME ASC"
            
            cursor.execute(query, tuple(params))
            results = cursor.fetchall()
            
            flights = []
            for row in results:
                flight_dt = datetime.combine(row[3], (datetime.min + row[4]).time()) if isinstance(row[4], timedelta) else datetime.combine(row[3], row[4])
                hours_until = (flight_dt - datetime.now()).total_seconds() / 3600
                can_cancel = hours_until > 72 and row[5] != 'CANCELLED_BY_SYSTEM'
                
                flights.append({
                    'flight_num': row[0],
                    'origin': row[1],
                    'destination': row[2],
                    'date': row[3],
                    'time': row[4],
                    'status': row[5],
                    'booked_seats': row[6],
                    'can_cancel': can_cancel,
                    'hours_until': hours_until,
                    'flight_dt': flight_dt  # Added for sorting
                })
            
            # Smart Sort: Future flights (ASC), then Past flights (DESC)
            now = datetime.now()
            future_flights = sorted(
                [f for f in flights if f['flight_dt'] >= now],
                key=lambda x: x['flight_dt']
            )
            past_flights = sorted(
                [f for f in flights if f['flight_dt'] < now],
                key=lambda x: x['flight_dt'],
                reverse=True
            )
            
            return future_flights + past_flights

    @staticmethod
    def cancel_flight_by_admin(flight_num):
        """
        Cancels a flight if it's more than 72 hours away.
        Includes revenue counter update and token refunds.
        Returns: True on success, raises ValueError on failure.
        """
        with db_transaction() as cursor:
            cursor.execute("""
                SELECT FILGHT_DATE, FLIGHT_TIME, FLIGHT_STATUS 
                FROM FLIGHT WHERE FLIGHT_NUM = %s FOR UPDATE
            """, (flight_num,))
            result = cursor.fetchone()
            
            if not result:
                raise ValueError("Flight not found")
                
            flight_date = result[0]
            flight_time = result[1]
            status = result[2]
            
            if status == 'CANCELLED_BY_SYSTEM':
                raise ValueError("Flight is already cancelled")
                
            flight_dt = datetime.combine(flight_date, (datetime.min + flight_time).time()) if isinstance(flight_time, timedelta) else datetime.combine(flight_date, flight_time)
            hours_until = (flight_dt - datetime.now()).total_seconds() / 3600
            
            if hours_until <= 72:
                raise ValueError("Cannot cancel flight less than 72 hours before departure")
                
            # Revenue Counter Logic
            cursor.execute("""
                SELECT SUM(TOTAL_PRICE) FROM ORDERS WHERE ORDER_ID IN (
                    SELECT DISTINCT ORDER_ID FROM SEAT WHERE FLIGHT_NUM = %s
                ) AND ORDER_STATUS = 'ACTIVE'
            """, (flight_num,))
            res = cursor.fetchone()
            refund_amount = float(res[0]) if res and res[0] else 0.0
            
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS REVENUE_COUNTER (
                    ID INT PRIMARY KEY DEFAULT 1,
                    TOTAL_REVENUE DECIMAL(15, 2) DEFAULT 0
                )
            """)
            cursor.execute("INSERT IGNORE INTO REVENUE_COUNTER (ID, TOTAL_REVENUE) VALUES (1, 0)")
            
            if refund_amount > 0:
                cursor.execute("UPDATE REVENUE_COUNTER SET TOTAL_REVENUE = TOTAL_REVENUE - %s WHERE ID = 1", (refund_amount,))
                
            # Token refunds to users
            cursor.execute("""
                SELECT O.EMAIL, SUM(O.TOTAL_PRICE) 
                FROM ORDERS O 
                WHERE O.ORDER_ID IN (
                    SELECT DISTINCT ORDER_ID FROM SEAT WHERE FLIGHT_NUM = %s
                ) AND O.ORDER_STATUS = 'ACTIVE'
                GROUP BY O.EMAIL
            """, (flight_num,))
            user_refunds = cursor.fetchall()
            
            # Update REGISTERED_CUSTOMER tokens directly
            for email, amount in user_refunds:
                if amount and float(amount) > 0:
                    cursor.execute("""
                        UPDATE REGISTERED_CUSTOMER 
                        SET TOKENS = COALESCE(TOKENS, 0) + %s 
                        WHERE EMAIL = %s
                    """, (amount, email))

            # Cancel all valid orders for this flight
            cursor.execute("""
                UPDATE ORDERS O
                LEFT JOIN SEAT S ON O.ORDER_ID = S.ORDER_ID
                SET O.ORDER_STATUS = 'CANCELLED_BY_SYSTEM'
                WHERE (S.FLIGHT_NUM = %s OR O.FLIGHT_NUM = %s) AND O.ORDER_STATUS = 'ACTIVE'
            """, (flight_num, flight_num))

            cursor.execute("UPDATE FLIGHT SET FLIGHT_STATUS = 'CANCELLED_BY_SYSTEM' WHERE FLIGHT_NUM = %s", (flight_num,))
            
            return True

    @staticmethod
    def get_all_crew_locations(target_datetime):
        """
        Get location of all crew members at a specific time.
        Returns: list of dicts
        """
        from datetime import datetime, timedelta
        
        with db_cur() as cursor:
            # Get all Pilots
            cursor.execute("""
                SELECT P.EMPLOYEE_ID, E.FIRST_NAME, E.LAST_NAME, 'Pilot' as ROLE
                FROM PILOT P JOIN EMPLOYEE E ON P.EMPLOYEE_ID = E.EMPLOYEE_ID
            """)
            pilots = cursor.fetchall()
            
            # Get all Flight Attendants
            cursor.execute("""
                SELECT FA.EMPLOYEE_ID, E.FIRST_NAME, E.LAST_NAME, 'Flight Attendant' as ROLE
                FROM FLIGHT_ATTENDANT FA JOIN EMPLOYEE E ON FA.EMPLOYEE_ID = E.EMPLOYEE_ID
            """)
            attendants = cursor.fetchall()
            
            all_crew = pilots + attendants
            crew_data = []
            
            for crew in all_crew:
                emp_id, fname, lname, role = crew
                
                # Find latest active/occurred flight before target time logic
                # To be efficient, we query flights for this person
                cursor.execute("""
                    SELECT F.FLIGHT_NUM, R.ORIGIN_AIRPORT, R.DESTINATION_AIRPORT, 
                           F.FILGHT_DATE, F.FLIGHT_TIME, R.DURATION
                    FROM FLIGHT F
                    JOIN ROUTE R ON F.ROUTE_ID = R.ROUTE_ID
                    LEFT JOIN PILOTS_IN_FLIGHT PIF ON F.FLIGHT_NUM = PIF.FLIGHT_NUM
                    LEFT JOIN FLIGHT_ATTENDANT_IN_FLIGHT FAIF ON F.FLIGHT_NUM = FAIF.FLIGHT_NUM
                    WHERE (PIF.EMPLOYEE_ID = %s OR FAIF.EMPLOYEE_ID = %s)
                    AND F.FLIGHT_STATUS != 'CANCELLED_BY_SYSTEM'
                    ORDER BY F.FILGHT_DATE DESC, F.FLIGHT_TIME DESC
                """, (emp_id, emp_id))
                
                flights = cursor.fetchall()
                
                last_relevant_flight = None
                for fl in flights:
                    # Handle timedelta if needed
                    flight_time_val = (datetime.min + fl[4]).time() if isinstance(fl[4], timedelta) else fl[4]
                    flight_dt = datetime.combine(fl[3], flight_time_val)
                    
                    if flight_dt <= target_datetime:
                        last_relevant_flight = fl
                        # Also calculate arrival to check if currently flying
                        break
                
                if not last_relevant_flight:
                    status = "Home Base"
                    location = "Unknown / Home"
                    details = "Has not flown recently"
                else:
                    f_num, origin, dest, f_date, f_time, duration = last_relevant_flight
                    flight_time_val = (datetime.min + f_time).time() if isinstance(f_time, timedelta) else f_time
                    departure_dt = datetime.combine(f_date, flight_time_val)
                    arrival_dt = departure_dt + timedelta(hours=duration)
                    
                    if target_datetime < arrival_dt:
                        status = "In Flight"
                        location = f"En Route: {origin} ➝ {dest}"
                        details = f"Flight {f_num} (Lands {arrival_dt.strftime('%H:%M')})"
                    else:
                        status = "At Airport"
                        location = dest
                        details = f"Landed from Flight {f_num} at {arrival_dt.strftime('%H:%M')}"

                crew_data.append({
                    'id': emp_id,
                    'name': f"{fname} {lname}",
                    'role': role,
                    'status': status,
                    'location': location,
                    'details': details
                })
                
            return crew_data

    @staticmethod
    def get_flight_details(flight_num):
        """
        Fetch details for a single flight for admin confirmation.
        """
        with db_cur() as cursor:
            cursor.execute("""
                SELECT F.FLIGHT_NUM, R.ORIGIN_AIRPORT, R.DESTINATION_AIRPORT, 
                       F.FILGHT_DATE, F.FLIGHT_TIME, F.FLIGHT_STATUS,
                       (SELECT COUNT(*) FROM ORDERS O 
                        JOIN SEAT S ON O.ORDER_ID = S.ORDER_ID 
                        WHERE S.FLIGHT_NUM = F.FLIGHT_NUM AND O.ORDER_STATUS = 'ACTIVE') as BOOKED_SEATS
                FROM FLIGHT F
                JOIN ROUTE R ON F.ROUTE_ID = R.ROUTE_ID
                WHERE F.FLIGHT_NUM = %s
            """, (flight_num,))
            row = cursor.fetchone()
            
            if not row:
                return None
                
            flight_dt = datetime.combine(row[3], (datetime.min + row[4]).time()) if isinstance(row[4], timedelta) else datetime.combine(row[3], row[4])
            hours_until = (flight_dt - datetime.now()).total_seconds() / 3600
            
            return {
                'flight_num': row[0],
                'origin': row[1],
                'destination': row[2],
                'date': row[3],
                'time': row[4],
                'status': row[5],
                'booked_seats': row[6],
                'hours_until': hours_until
            }



# PLANE MANAGER CLASS - Plane-related database operations


class PlaneManager:
    """Manager class for plane-related database operations."""
    
    # Available manufacturers (as per existing data)
    MANUFACTURERS = ['Boeing', 'Airbus', 'Dassault']
    
    # Plane sizes
    SIZES = ['BIG', 'SMALL']
    
    # Seat configuration
    SEATS_PER_ROW = 6
    
    @staticmethod
    def get_manufacturers():
        """
        Returns the list of available plane manufacturers.
        Returns: list of manufacturer names
        """
        return PlaneManager.MANUFACTURERS
    
    @staticmethod
    def get_next_plane_id():
        """
        Get the next available plane ID (max existing + 1).
        Returns: int - next plane ID
        """
        with db_cur() as cursor:
            cursor.execute("SELECT COALESCE(MAX(CAST(PLANE_ID AS UNSIGNED)), 2000) + 1 FROM PLANE")
            result = cursor.fetchone()
            return result[0] if result else 2001
    
    @staticmethod
    def validate_plane_data(manufacturer, size, business_rows=None, tourist_rows=None, tourist_seats=None):
        """
        Validates plane creation data.
        
        For BIG planes (150+ seats): business_rows and tourist_rows are required
        For SMALL planes (up to 150 seats): tourist_seats is required
        
        Returns: dict with validated data including total_seats
        Raises: ValueError if validation fails
        """
        # Validate manufacturer
        if manufacturer not in PlaneManager.MANUFACTURERS:
            raise ValueError(f"Invalid manufacturer. Must be one of: {', '.join(PlaneManager.MANUFACTURERS)}")
        
        # Validate size
        if size not in PlaneManager.SIZES:
            raise ValueError(f"Invalid size. Must be one of: {', '.join(PlaneManager.SIZES)}")
        
        if size == 'BIG':
            # Validate business rows
            if business_rows is None:
                raise ValueError("Business class rows are required for BIG planes")
            try:
                business_rows = int(business_rows)
            except (ValueError, TypeError):
                raise ValueError("Business class rows must be a valid number")
            if business_rows < 0:
                raise ValueError("Business class rows cannot be negative")
            if business_rows > 10:
                raise ValueError("Business class rows cannot exceed 10")
            
            # Validate tourist rows
            if tourist_rows is None:
                raise ValueError("Tourist rows are required for BIG planes")
            try:
                tourist_rows = int(tourist_rows)
            except (ValueError, TypeError):
                raise ValueError("Tourist rows must be a valid number")
            if tourist_rows < 1:
                raise ValueError("Tourist rows must be at least 1")
            if tourist_rows > 50:
                raise ValueError("Tourist rows cannot exceed 50")
            
            # Total seats for BIG plane must be 150 or more
            total_rows = business_rows + tourist_rows
            total_seats = total_rows * PlaneManager.SEATS_PER_ROW
            
            if total_seats < 150:
                raise ValueError(f"BIG planes must have at least 150 seats (currently {total_seats}). Add more rows.")
            
            return {
                'manufacturer': manufacturer,
                'size': size,
                'business_rows': business_rows,
                'tourist_rows': tourist_rows,
                'total_seats': total_seats
            }
        
        else:  # SMALL plane
            # Validate tourist seats
            if tourist_seats is None:
                raise ValueError("Tourist seats count is required for SMALL planes")
            try:
                tourist_seats = int(tourist_seats)
            except (ValueError, TypeError):
                raise ValueError("Tourist seats must be a valid number")
            if tourist_seats < 90:
                raise ValueError("Tourist seats must be at least 90 for SMALL planes")
            if tourist_seats > 150:
                raise ValueError("SMALL planes cannot have more than 150 seats")
            if tourist_seats % PlaneManager.SEATS_PER_ROW != 0:
                raise ValueError(f"Tourist seats must be a multiple of {PlaneManager.SEATS_PER_ROW} (seats per row)")
            
            return {
                'manufacturer': manufacturer,
                'size': size,
                'tourist_seats': tourist_seats,
                'total_seats': tourist_seats
            }
    
    @staticmethod
    def create_plane(plane_id, manufacturer, size, purchase_date, business_rows=0, tourist_rows=0, tourist_seats=0):
        """
        Creates a new plane in the database.
        
        Args:
            plane_id: The plane ID (auto-generated)
            manufacturer: Boeing, Airbus, or Dassault
            size: BIG or SMALL
            purchase_date: Date of purchase
            business_rows: Number of business class rows (for BIG)
            tourist_rows: Number of tourist rows (for BIG)
            tourist_seats: Number of tourist seats (for SMALL)
            
        Returns: plane_id on success
        Raises: Exception on failure
        """
        with db_transaction() as cursor:
            # Self-healing: Ensure BUSINESS_ROWS column exists in PLANE
            try:
                cursor.execute("SELECT BUSINESS_ROWS FROM PLANE LIMIT 1")
            except Exception:
                try:
                    cursor.execute("ALTER TABLE PLANE ADD COLUMN BUSINESS_ROWS INT DEFAULT 0")
                except:
                    pass

            # Insert into PLANE
            cursor.execute("""
                INSERT INTO PLANE (PLANE_ID, MANIFACTURER, SIZE, PURCHASE_DATE, BUSINESS_ROWS)
                VALUES (%s, %s, %s, %s, %s)
            """, (str(plane_id), manufacturer, size, purchase_date, business_rows))
            
            # Insert into CLASS table based on size
            if size == 'BIG':
                # Business Class (if rows > 0)
                if business_rows > 0:
                    business_seats = business_rows * PlaneManager.SEATS_PER_ROW
                    cursor.execute("""
                        INSERT INTO CLASS (PLANE_ID, CLASS_TYPE, SEAT_COUNT) 
                        VALUES (%s, 'BUSINESS', %s)
                    """, (str(plane_id), business_seats))
                
                # Economy Class (from rows)
                if tourist_rows > 0:
                    economy_seats = tourist_rows * PlaneManager.SEATS_PER_ROW
                    cursor.execute("""
                        INSERT INTO CLASS (PLANE_ID, CLASS_TYPE, SEAT_COUNT) 
                        VALUES (%s, 'ECONOMY', %s)
                    """, (str(plane_id), economy_seats))
            
            elif size == 'SMALL':
                # Economy Class (from seats count directly)
                if tourist_seats > 0:
                    cursor.execute("""
                        INSERT INTO CLASS (PLANE_ID, CLASS_TYPE, SEAT_COUNT) 
                        VALUES (%s, 'ECONOMY', %s)
                    """, (str(plane_id), tourist_seats))
            
            return plane_id
    
    @staticmethod
    def get_all_planes():
        """
        Fetches all planes from the database.
        Returns: list of plane dicts
        """
        with db_cur() as cursor:
            cursor.execute("""
                SELECT PLANE_ID, MANIFACTURER, SIZE, PURCHASE_DATE 
                FROM PLANE 
                ORDER BY CAST(PLANE_ID AS UNSIGNED)
            """)
            results = cursor.fetchall()
            
            planes = []
            for row in results:
                planes.append({
                    'plane_id': row[0],
                    'manufacturer': row[1],
                    'size': row[2],
                    'purchase_date': row[3]
                })
            return planes



# BACKWARD COMPATIBILITY - Standalone function aliases

def generate_seat_map(total_seats):
    """Backward compatible alias for SeatManager.generate_seat_map"""
    return SeatManager.generate_seat_map(total_seats)

def resolve_airport_code(user_input, airports):
    """Backward compatible alias for Formatters.resolve_airport_code"""
    return Formatters.resolve_airport_code(user_input, airports)

def calculate_flight_times(dep_time_delta, duration_hours):
    """Backward compatible alias for Formatters.calculate_flight_times"""
    return Formatters.calculate_flight_times(dep_time_delta, duration_hours)

def get_airports():
    """Backward compatible alias for FlightManager.get_airports"""
    return FlightManager.get_airports()

def search_flights(origin, destination, date=None):
    """Backward compatible alias for FlightManager.search_flights"""
    return FlightManager.search_flights(origin, destination, date)

def format_flight_results(flights_data):
    """Backward compatible alias for Formatters.format_flight_results"""
    return Formatters.format_flight_results(flights_data)

def check_email_exists(email):
    """Backward compatible alias for AuthManager.check_email_exists"""
    return AuthManager.check_email_exists(email)

def create_registered_customer(email, first_name, last_name, phone_num, passport_num, password, birth_date):
    """Backward compatible alias for AuthManager.create_registered_customer"""
    return AuthManager.create_registered_customer(email, first_name, last_name, phone_num, passport_num, password, birth_date)

def authenticate_customer(email, password):
    """Backward compatible alias for AuthManager.authenticate_customer"""
    return AuthManager.authenticate_customer(email, password)

def authenticate_admin(employee_id, password):
    """Backward compatible alias for AuthManager.authenticate_admin"""
    return AuthManager.authenticate_admin(employee_id, password)

def get_user_orders(email, filter_type="all"):
    """Backward compatible alias for OrderManager.get_user_orders"""
    return OrderManager.get_user_orders(email, filter_type)

def format_orders_for_display(results):
    """Backward compatible alias for Formatters.format_orders_for_display"""
    return Formatters.format_orders_for_display(results)

def lookup_order_by_id_email(order_id, email):
    """Backward compatible alias for OrderManager.lookup_order_by_id_email"""
    return OrderManager.lookup_order_by_id_email(order_id, email)



# BACKWARD COMPATIBILITY - Manager.py function aliases


def calculate_flight_duration(origin, destination):
    """Backward compatible alias for AdminFlightManager.calculate_flight_duration"""
    return AdminFlightManager.calculate_flight_duration(origin, destination)

def get_airports_for_form():
    """Backward compatible alias for AdminFlightManager.get_airports_for_form"""
    return AdminFlightManager.get_airports_for_form()

def get_available_planes(duration, flight_date, flight_time):
    """Backward compatible alias for AdminFlightManager.get_available_planes"""
    return AdminFlightManager.get_available_planes(duration, flight_date, flight_time)

def get_available_pilots(duration, flight_date, flight_time, origin_airport=None):
    """Backward compatible alias for AdminFlightManager.get_available_pilots"""
    return AdminFlightManager.get_available_pilots(duration, flight_date, flight_time, origin_airport)

def get_available_flight_attendants(duration, flight_date, flight_time, origin_airport=None):
    """Backward compatible alias for AdminFlightManager.get_available_flight_attendants"""
    return AdminFlightManager.get_available_flight_attendants(duration, flight_date, flight_time, origin_airport)

def get_next_flight_number():
    """Backward compatible alias for AdminFlightManager.get_next_flight_number"""
    return AdminFlightManager.get_next_flight_number()

def get_plane_size(plane_id):
    """Backward compatible alias for AdminFlightManager.get_plane_size"""
    return AdminFlightManager.get_plane_size(plane_id)

def validate_flight_plane(plane_id):
    """Backward compatible alias for AdminFlightManager.validate_flight_plane"""
    return AdminFlightManager.validate_flight_plane(plane_id)

def validate_flight_pilots(pilot_ids, plane_size):
    """Backward compatible alias for AdminFlightManager.validate_flight_pilots"""
    return AdminFlightManager.validate_flight_pilots(pilot_ids, plane_size)

def validate_flight_attendants(attendant_ids, plane_size):
    """Backward compatible alias for AdminFlightManager.validate_flight_attendants"""
    return AdminFlightManager.validate_flight_attendants(attendant_ids, plane_size)

def create_new_flight(origin, destination, flight_date, flight_time, flight_num, 
                      plane_id, pilots, flight_attendants, total_seats, duration, 
                      business_rows=0, route_id=None):
    """Backward compatible alias for AdminFlightManager.create_new_flight"""
    return AdminFlightManager.create_new_flight(origin, destination, flight_date, flight_time, 
                                                 flight_num, plane_id, pilots, flight_attendants, 
                                                 total_seats, duration, business_rows, route_id)

def get_all_flights_for_manage(status_filter='ALL'):
    """Backward compatible alias for AdminFlightManager.get_all_flights_for_manage"""
    return AdminFlightManager.get_all_flights_for_manage(status_filter)

def cancel_flight_by_admin(flight_num):
    """Backward compatible alias for AdminFlightManager.cancel_flight_by_admin"""
    return AdminFlightManager.cancel_flight_by_admin(flight_num)

def get_flight_details(flight_num):
    """Backward compatible alias for AdminFlightManager.get_flight_details"""
    return AdminFlightManager.get_flight_details(flight_num)


# CREW MANAGER


class CrewManager:
    """Manages Pilots and Flight Attendants"""

    @staticmethod
    def add_pilot(pilot_id, first_name, last_name, phone, city, street, house_num, start_date, license_id, is_long_flight_qualified=False):
        with db_transaction() as cursor:
            # Insert into EMPLOYEE first (Parent Table)
            cursor.execute("""
                INSERT INTO EMPLOYEE (EMPLOYEE_ID, FIRST_NAME, LAST_NAME, PHONE_NUM, CITY, STREET, HOUSE_NUM, WORK_START_DATE)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """, (pilot_id, first_name, last_name, phone, city, street, house_num, start_date))
            
            # Self-healing table creation for PILOTS
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS PILOTS (
                    PILOT_ID INT PRIMARY KEY,
                    FIRST_NAME VARCHAR(255),
                    LAST_NAME VARCHAR(255),
                    LICENSE_NUMBER VARCHAR(255),
                    IS_LONG_FLIGHT_QUALIFIED BOOLEAN DEFAULT 0,
                    FOREIGN KEY (PILOT_ID) REFERENCES EMPLOYEE(EMPLOYEE_ID) ON DELETE CASCADE
                )
            """)

            # Check if column exists, if not add it
            try:
                cursor.execute("SELECT IS_LONG_FLIGHT_QUALIFIED FROM PILOTS LIMIT 1")
            except Exception:
                cursor.execute("ALTER TABLE PILOTS ADD COLUMN IS_LONG_FLIGHT_QUALIFIED BOOLEAN DEFAULT 0")
            
            # Insert into PILOTS
            cursor.execute("""
                INSERT INTO PILOTS (PILOT_ID, FIRST_NAME, LAST_NAME, LICENSE_NUMBER, IS_LONG_FLIGHT_QUALIFIED)
                VALUES (%s, %s, %s, %s, %s)
            """, (pilot_id, first_name, last_name, license_id, is_long_flight_qualified))
            
            return True, "Pilot added successfully!"

    @staticmethod
    def add_attendant(attendant_id, first_name, last_name, phone, city, street, house_num, start_date, is_long_flight_qualified=False):
        with db_transaction() as cursor:
             # Insert into EMPLOYEE first (Parent Table)
            cursor.execute("""
                INSERT INTO EMPLOYEE (EMPLOYEE_ID, FIRST_NAME, LAST_NAME, PHONE_NUM, CITY, STREET, HOUSE_NUM, WORK_START_DATE)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """, (attendant_id, first_name, last_name, phone, city, street, house_num, start_date))

            # Self-healing table creation for FLIGHT_ATTENDANTS
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS FLIGHT_ATTENDANTS (
                    ATTENDANT_ID INT PRIMARY KEY,
                    FIRST_NAME VARCHAR(255),
                    LAST_NAME VARCHAR(255),
                    IS_LONG_FLIGHT_QUALIFIED BOOLEAN DEFAULT 0,
                    FOREIGN KEY (ATTENDANT_ID) REFERENCES EMPLOYEE(EMPLOYEE_ID) ON DELETE CASCADE
                )
            """)

            # Check if column exists, if not add it
            try:
                cursor.execute("SELECT IS_LONG_FLIGHT_QUALIFIED FROM FLIGHT_ATTENDANTS LIMIT 1")
            except Exception:
                cursor.execute("ALTER TABLE FLIGHT_ATTENDANTS ADD COLUMN IS_LONG_FLIGHT_QUALIFIED BOOLEAN DEFAULT 0")
            
            # Insert into FLIGHT_ATTENDANTS
            cursor.execute("""
                INSERT INTO FLIGHT_ATTENDANTS (ATTENDANT_ID, FIRST_NAME, LAST_NAME, IS_LONG_FLIGHT_QUALIFIED)
                VALUES (%s, %s, %s, %s)
            """, (attendant_id, first_name, last_name, is_long_flight_qualified))
            
            return True, "Flight Attendant added successfully!"

    @staticmethod
    def get_all_crew():
        """Returns list of all pilots and flight attendants."""
        crew_list = []
        with db_cur() as cursor:
            # Get pilots from PILOT table (original schema)
            cursor.execute("""
                SELECT E.EMPLOYEE_ID, E.FIRST_NAME, E.LAST_NAME, E.PHONE_NUM, 'Pilot' as role
                FROM EMPLOYEE E
                JOIN PILOT P ON E.EMPLOYEE_ID = P.EMPLOYEE_ID
                ORDER BY E.FIRST_NAME, E.LAST_NAME
            """)
            for row in cursor.fetchall():
                crew_list.append({
                    'id': row[0],
                    'first_name': row[1],
                    'last_name': row[2],
                    'phone': row[3],
                    'role': row[4]
                })
            
            # Also get pilots from PILOTS table (created by add_pilot)
            try:
                cursor.execute("""
                    SELECT E.EMPLOYEE_ID, E.FIRST_NAME, E.LAST_NAME, E.PHONE_NUM, 'Pilot' as role
                    FROM EMPLOYEE E
                    JOIN PILOTS P ON E.EMPLOYEE_ID = P.PILOT_ID
                    WHERE E.EMPLOYEE_ID NOT IN (SELECT EMPLOYEE_ID FROM PILOT)
                    ORDER BY E.FIRST_NAME, E.LAST_NAME
                """)
                for row in cursor.fetchall():
                    crew_list.append({
                        'id': row[0],
                        'first_name': row[1],
                        'last_name': row[2],
                        'phone': row[3],
                        'role': row[4]
                    })
            except:
                pass  # PILOTS table may not exist
            
            # Get flight attendants from FLIGHT_ATTENDANT table (original schema)
            cursor.execute("""
                SELECT E.EMPLOYEE_ID, E.FIRST_NAME, E.LAST_NAME, E.PHONE_NUM, 'Flight Attendant' as role
                FROM EMPLOYEE E
                JOIN FLIGHT_ATTENDANT FA ON E.EMPLOYEE_ID = FA.EMPLOYEE_ID
                ORDER BY E.FIRST_NAME, E.LAST_NAME
            """)
            for row in cursor.fetchall():
                crew_list.append({
                    'id': row[0],
                    'first_name': row[1],
                    'last_name': row[2],
                    'phone': row[3],
                    'role': row[4]
                })
            
            # Also get attendants from FLIGHT_ATTENDANTS table (created by add_attendant)
            try:
                cursor.execute("""
                    SELECT E.EMPLOYEE_ID, E.FIRST_NAME, E.LAST_NAME, E.PHONE_NUM, 'Flight Attendant' as role
                    FROM EMPLOYEE E
                    JOIN FLIGHT_ATTENDANTS FA ON E.EMPLOYEE_ID = FA.ATTENDANT_ID
                    WHERE E.EMPLOYEE_ID NOT IN (SELECT EMPLOYEE_ID FROM FLIGHT_ATTENDANT)
                    ORDER BY E.FIRST_NAME, E.LAST_NAME
                """)
                for row in cursor.fetchall():
                    crew_list.append({
                        'id': row[0],
                        'first_name': row[1],
                        'last_name': row[2],
                        'phone': row[3],
                        'role': row[4]
                    })
            except:
                pass  # FLIGHT_ATTENDANTS table may not exist
                
        return crew_list

    @staticmethod
    def check_crew_deletable(employee_id):
        """
        Check if crew member can be deleted.
        Returns: (can_delete: bool, message: str, latest_flight_date: date or None)
        """
        with db_cur() as cursor:
            # Check if pilot with future flights
            cursor.execute("""
                SELECT MAX(F.FILGHT_DATE) 
                FROM PILOTS_IN_FLIGHT PIF
                JOIN FLIGHT F ON PIF.FLIGHT_NUM = F.FLIGHT_NUM
                WHERE PIF.EMPLOYEE_ID = %s 
                AND F.FILGHT_DATE >= CURDATE()
                AND F.FLIGHT_STATUS != 'CANCELLED_BY_SYSTEM'
            """, (employee_id,))
            result = cursor.fetchone()
            if result and result[0]:
                return False, f"Cannot delete - assigned to flights until {result[0].strftime('%d/%m/%Y')}", result[0]
            
            # Check if attendant with future flights
            cursor.execute("""
                SELECT MAX(F.FILGHT_DATE) 
                FROM FLIGHT_ATTENDANT_IN_FLIGHT FAIF
                JOIN FLIGHT F ON FAIF.FLIGHT_NUM = F.FLIGHT_NUM
                WHERE FAIF.EMPLOYEE_ID = %s 
                AND F.FILGHT_DATE >= CURDATE()
                AND F.FLIGHT_STATUS != 'CANCELLED_BY_SYSTEM'
            """, (employee_id,))
            result = cursor.fetchone()
            if result and result[0]:
                return False, f"Cannot delete - assigned to flights until {result[0].strftime('%d/%m/%Y')}", result[0]
            
            return True, "Can be deleted", None

    @staticmethod
    def delete_crew(employee_id):
        """Delete a crew member. Returns (success, message)."""
        can_delete, msg, _ = CrewManager.check_crew_deletable(employee_id)
        if not can_delete:
            return False, msg
        
        with db_transaction() as cursor:
            # Delete from PILOT/PILOTS tables (child tables)
            try:
                cursor.execute("DELETE FROM PILOT WHERE EMPLOYEE_ID = %s", (employee_id,))
            except:
                pass
            try:
                cursor.execute("DELETE FROM PILOTS WHERE PILOT_ID = %s", (employee_id,))
            except:
                pass
            
            # Delete from FLIGHT_ATTENDANT/FLIGHT_ATTENDANTS tables
            try:
                cursor.execute("DELETE FROM FLIGHT_ATTENDANT WHERE EMPLOYEE_ID = %s", (employee_id,))
            except:
                pass
            try:
                cursor.execute("DELETE FROM FLIGHT_ATTENDANTS WHERE ATTENDANT_ID = %s", (employee_id,))
            except:
                pass
            
            # Delete from EMPLOYEE (parent table)
            cursor.execute("DELETE FROM EMPLOYEE WHERE EMPLOYEE_ID = %s", (employee_id,))
            return True, "Crew member deleted successfully"



# REPORTS MANAGER CLASS - Admin Analytics and Reports

class ReportsManager:
    """Manager class for generating admin reports and statistics."""

    @staticmethod
    def add_revenue(amount):
        """
        Adds revenue to the global revenue counter.
        Creates the REVENUE_COUNTER table if it doesn't exist.
        """
        with db_cur() as cursor:
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS REVENUE_COUNTER (
                    ID INT PRIMARY KEY DEFAULT 1,
                    TOTAL_REVENUE DECIMAL(15, 2) DEFAULT 0
                )
            """)
            cursor.execute("INSERT IGNORE INTO REVENUE_COUNTER (ID, TOTAL_REVENUE) VALUES (1, 0)")
            cursor.execute("UPDATE REVENUE_COUNTER SET TOTAL_REVENUE = TOTAL_REVENUE + %s WHERE ID = 1", (amount,))

    @staticmethod
    def get_key_metrics():
        """
        Returns a dictionary of key high-level metrics:
        - Total Revenue (from orders)
        - Total Flight Hours (sum of duration of all occurred flights)
        - Total Active Flights
        - Total Customers (registered)
        """
        metrics = {
            'total_revenue': 0,
            'flight_revenue': 0,
            'cancellation_revenue': 0,
            'total_hours': 0,
            'total_flights': 0,
            'total_customers': 0
        }
        
        with db_cur() as cursor:
            # Total Revenue - consistent with Company Profits:
            # - Full price for ACTIVE orders
            # - Cancellation fee for CANCELLED_BY_CUSTOMER
            # - Nothing for CANCELLED_BY_SYSTEM
            try:
                cursor.execute("""
                    SELECT COALESCE(SUM(
                        CASE 
                            WHEN ORDER_STATUS = 'CANCELLED_BY_SYSTEM' THEN 0
                            WHEN ORDER_STATUS = 'CANCELLED_BY_CUSTOMER' THEN COALESCE(CANCELLATION_FEE, 0)
                            ELSE CAST(TOTAL_PRICE AS DECIMAL(10,2))
                        END
                    ), 0) FROM ORDERS
                """)
                res = cursor.fetchone()
                metrics['total_revenue'] = float(res[0]) if res and res[0] else 0.0
                
                # Revenue from flights only (non-cancelled orders)
                cursor.execute("""
                    SELECT COALESCE(SUM(CAST(TOTAL_PRICE AS DECIMAL(10,2))), 0) 
                    FROM ORDERS 
                    WHERE ORDER_STATUS NOT IN ('CANCELLED_BY_SYSTEM', 'CANCELLED_BY_CUSTOMER')
                """)
                res = cursor.fetchone()
                metrics['flight_revenue'] = float(res[0]) if res and res[0] else 0.0
                
                # Revenue from cancellation fees only
                cursor.execute("""
                    SELECT COALESCE(SUM(COALESCE(CANCELLATION_FEE, 0)), 0) 
                    FROM ORDERS 
                    WHERE ORDER_STATUS = 'CANCELLED_BY_CUSTOMER'
                """)
                res = cursor.fetchone()
                metrics['cancellation_revenue'] = float(res[0]) if res and res[0] else 0.0
                
            except:
                # Fallback if CANCELLATION_FEE column doesn't exist
                cursor.execute("SELECT SUM(TOTAL_PRICE) FROM ORDERS WHERE ORDER_STATUS NOT IN ('CANCELLED_BY_SYSTEM', 'CANCELLED_BY_CUSTOMER')")
                res = cursor.fetchone()
                metrics['total_revenue'] = float(res[0]) if res and res[0] else 0.0
                metrics['flight_revenue'] = metrics['total_revenue']
                metrics['cancellation_revenue'] = 0.0

            # Total Flight Hours (sum of duration of flights that have passed)
            cursor.execute("""
                SELECT SUM(R.DURATION) 
                FROM FLIGHT F 
                JOIN ROUTE R ON F.ROUTE_ID = R.ROUTE_ID
                WHERE F.FILGHT_DATE < CURDATE() 
                AND F.FLIGHT_STATUS != 'CANCELLED_BY_SYSTEM'
            """)
            res = cursor.fetchone()
            metrics['total_hours'] = float(res[0]) if res and res[0] else 0.0

            # Total Active/Upcoming Flights
            cursor.execute("SELECT COUNT(*) FROM FLIGHT WHERE FLIGHT_STATUS = 'ACTIVE' AND FILGHT_DATE >= CURDATE()")
            res = cursor.fetchone()
            metrics['total_flights'] = int(res[0]) if res and res[0] else 0

            # Total Registered Customers
            cursor.execute("SELECT COUNT(*) FROM REGISTERED_CUSTOMER")
            res = cursor.fetchone()
            metrics['total_customers'] = int(res[0]) if res and res[0] else 0

            # Total Orders
            cursor.execute("SELECT COUNT(*) FROM ORDERS WHERE ORDER_STATUS NOT IN ('CANCELLED_BY_SYSTEM', 'CANCELLED_BY_CUSTOMER')")
            res = cursor.fetchone()
            metrics['total_orders'] = int(res[0]) if res and res[0] else 0
            
            # Average Order Value
            if metrics['total_orders'] > 0 and metrics['flight_revenue'] > 0:
                metrics['avg_order_value'] = round(metrics['flight_revenue'] / metrics['total_orders'], 2)
            else:
                metrics['avg_order_value'] = 0
            
            # Guest vs Registered breakdown
            cursor.execute("SELECT COUNT(*) FROM ORDERS WHERE CUSTOMER_TYPE = 'GUEST' AND ORDER_STATUS NOT IN ('CANCELLED_BY_SYSTEM', 'CANCELLED_BY_CUSTOMER')")
            res = cursor.fetchone()
            metrics['guest_orders'] = int(res[0]) if res and res[0] else 0
            
            cursor.execute("SELECT COUNT(*) FROM ORDERS WHERE CUSTOMER_TYPE = 'REGISTERED' AND ORDER_STATUS NOT IN ('CANCELLED_BY_SYSTEM', 'CANCELLED_BY_CUSTOMER')")
            res = cursor.fetchone()
            metrics['registered_orders'] = int(res[0]) if res and res[0] else 0
            
            # Fleet Size (total planes)
            cursor.execute("SELECT COUNT(*) FROM PLANE")
            res = cursor.fetchone()
            metrics['fleet_size'] = int(res[0]) if res and res[0] else 0
            
            # Total Crew Count
            cursor.execute("SELECT COUNT(*) FROM PILOT")
            res = cursor.fetchone()
            pilot_count = int(res[0]) if res and res[0] else 0
            
            cursor.execute("SELECT COUNT(*) FROM FLIGHT_ATTENDANT")
            res = cursor.fetchone()
            attendant_count = int(res[0]) if res and res[0] else 0
            
            metrics['total_pilots'] = pilot_count
            metrics['total_attendants'] = attendant_count
            metrics['total_crew'] = pilot_count + attendant_count
            
            # Revenue per Flight Hour
            if metrics['total_hours'] > 0:
                metrics['revenue_per_hour'] = round(metrics['total_revenue'] / metrics['total_hours'], 2)
            else:
                metrics['revenue_per_hour'] = 0

        return metrics

    @staticmethod
    def get_revenue_by_month():
        """
        Returns revenue grouped by month for the last 12 months.
        Format: [{'month': 'Jan 2024', 'revenue': 12000}, ...]
        """
        data = []
        with db_cur() as cursor:
            # Group by Month-Year of Order Creation
            # Group by Month-Year of Order Creation
            cursor.execute("""
                SELECT DATE_FORMAT(CREATION_DATE, '%b %Y') as m_year, SUM(TOTAL_PRICE) 
                FROM ORDERS 
                WHERE ORDER_STATUS != 'CANCELLED_BY_SYSTEM'
                GROUP BY DATE_FORMAT(CREATION_DATE, '%Y-%m'), m_year
                ORDER BY DATE_FORMAT(CREATION_DATE, '%Y-%m') DESC
                LIMIT 12
            """)
            results = cursor.fetchall()
            
            for row in results:
                data.insert(0, {'month': row[0], 'revenue': float(row[1])})
                
        return data

    @staticmethod
    def get_top_destinations():
        """Returns top 5 popular destinations based on order count."""
        with db_cur() as cursor:
            cursor.execute("""
                SELECT R.DESTINATION_AIRPORT, COUNT(O.ORDER_ID) as order_count
                FROM ORDERS O
                JOIN FLIGHT F ON O.FLIGHT_NUM = F.FLIGHT_NUM
                JOIN ROUTE R ON F.ROUTE_ID = R.ROUTE_ID
                WHERE O.ORDER_STATUS = 'ACTIVE'
                GROUP BY R.DESTINATION_AIRPORT
                ORDER BY order_count DESC
                LIMIT 5
            """)
            # If no data, return default empty list
            return [{'city': row[0], 'count': row[1]} for row in cursor.fetchall()]

    @staticmethod
    def get_top_pilots():
        """Returns top 5 pilots with most flight hours."""
        data = []
        with db_cur() as cursor:
            cursor.execute("""
                SELECT E.FIRST_NAME, E.LAST_NAME, SUM(R.DURATION) as HOURS
                FROM PILOTS_IN_FLIGHT PIF
                JOIN FLIGHT F ON PIF.FLIGHT_NUM = F.FLIGHT_NUM
                JOIN ROUTE R ON F.ROUTE_ID = R.ROUTE_ID
                JOIN EMPLOYEE E ON PIF.EMPLOYEE_ID = E.EMPLOYEE_ID
                WHERE F.FILGHT_DATE < CURDATE()
                AND F.FLIGHT_STATUS != 'CANCELLED_BY_SYSTEM'
                GROUP BY PIF.EMPLOYEE_ID
                ORDER BY HOURS DESC
                LIMIT 5
            """)
            for row in cursor.fetchall():
                data.append({
                    'name': f"{row[0]} {row[1]}",
                    'hours': float(row[2]) if row[2] else 0.0
                })
        return data

    @staticmethod
    def get_top_attendants():
        """Returns top 5 flight attendants with most flight hours."""
        data = []
        with db_cur() as cursor:
            cursor.execute("""
                SELECT E.FIRST_NAME, E.LAST_NAME, SUM(R.DURATION) as HOURS
                FROM FLIGHT_ATTENDANT_IN_FLIGHT FAIF
                JOIN FLIGHT F ON FAIF.FLIGHT_NUM = F.FLIGHT_NUM
                JOIN ROUTE R ON F.ROUTE_ID = R.ROUTE_ID
                JOIN EMPLOYEE E ON FAIF.EMPLOYEE_ID = E.EMPLOYEE_ID
                WHERE F.FILGHT_DATE < CURDATE()
                AND F.FLIGHT_STATUS != 'CANCELLED_BY_SYSTEM'
                GROUP BY FAIF.EMPLOYEE_ID
                ORDER BY HOURS DESC
                LIMIT 5
            """)
            for row in cursor.fetchall():
                data.append({
                    'name': f"{row[0]} {row[1]}",
                    'hours': float(row[2]) if row[2] else 0.0
                })
        return data

    @staticmethod
    def get_data_conclusions(revenue_data, flight_stats, top_destinations):
        """
        Generates textual conclusions and insights based on the data.
        Returns a list of dicts: {'icon': '📈', 'title': 'Revenue Growth', 'text': '...', 'type': 'positive/negative/neutral'}
        """
        insights = []

        # 1. Revenue Trend Analysis
        if len(revenue_data) >= 2:
            current_month = revenue_data[0]['revenue']
            last_month = revenue_data[1]['revenue']
            
            if current_month > last_month * 1.1:
                insights.append({
                    'icon': '📈',
                    'title': 'Revenue Growth',
                    'text': f"Revenue is up compared to last month. Strong financial performance trend.",
                    'type': 'positive'
                })
            elif current_month < last_month * 0.9:
                insights.append({
                    'icon': '📉',
                    'title': 'Revenue Dip',
                    'text': f"Revenue has decreased compared to last month. Consider promotional campaigns.",
                    'type': 'negative'
                })
            else:
                insights.append({
                    'icon': '📊',
                    'title': 'Stable Revenue',
                    'text': "Revenue remains stable consistent with previous month's performance.",
                    'type': 'neutral'
                })

        # 2. Occupancy Efficiency
        if flight_stats['avg_occupancy'] > 85:
            insights.append({
                'icon': '🔥',
                'title': 'High Efficiency',
                'text': f"Fleet is operating at high efficiency with {flight_stats['avg_occupancy']}% average occupancy.",
                'type': 'positive'
            })
        elif flight_stats['avg_occupancy'] < 50:
            insights.append({
                'icon': '⚠️',
                'title': 'Low Occupancy',
                'text': f"Average occupancy is low ({flight_stats['avg_occupancy']}%). Consider route optimization.",
                'type': 'negative'
            })

        # 3. Reliability Check
        if flight_stats['cancellation_rate'] > 15:
            insights.append({
                'icon': '🚨',
                'title': 'High Cancellation Rate',
                'text': f"Cancellation rate is {flight_stats['cancellation_rate']}%. Immediate operational review recommended.",
                'type': 'negative'
            })
        elif flight_stats['cancellation_rate'] < 5:
             insights.append({
                'icon': '✅',
                'title': 'High Reliability',
                'text': "Flight operations are running smoothly with minimal cancellations.",
                'type': 'positive'
            })

        # 4. Top Destination Insight
        if top_destinations:
            top_city = top_destinations[0]['city']
            insights.append({
                'icon': '🏆',
                'title': 'Market Leader',
                'text': f"<b>{top_city}</b> is the top performing destination. Consider increasing frequency on this route.",
                'type': 'positive'
            })

        return insights

    @staticmethod
    def get_bookings_cancellation_trend():
        """
        Returns monthly data for bookings vs cancellations for the last 6 months.
        """
        data = []
        with db_cur() as cursor:
            # Check if we have data first
            cursor.execute("SELECT COUNT(*) FROM ORDERS")
            if cursor.fetchone()[0] == 0:
                return []
                
            # Get last 6 months data
            cursor.execute("""
                SELECT 
                    DATE_FORMAT(CREATION_DATE, '%b') as month_name,
                    DATE_FORMAT(CREATION_DATE, '%Y-%m') as sort_key,
                    COUNT(*) as total_bookings,
                    SUM(CASE WHEN ORDER_STATUS IN ('CANCELLED_BY_CUSTOMER', 'CANCELLED_BY_SYSTEM') THEN 1 ELSE 0 END) as cancellations
                FROM ORDERS
                WHERE CREATION_DATE >= DATE_SUB(CURDATE(), INTERVAL 6 MONTH)
                GROUP BY sort_key, month_name
                ORDER BY sort_key ASC
            """)
            results = cursor.fetchall()
            
            # If no results (e.g. no orders in last 6 months but table not empty), return empty list or dummy?
            # Better to return empty list and handle in template
            for row in results:
                data.append({
                    'month': row[0],
                    'bookings': int(row[2]),
                    'cancellations': int(row[3] if row[3] else 0)
                })
        return data

    @staticmethod
    def get_flight_status_distribution():
        """Returns distribution of flights by status."""
        data = []
        with db_cur() as cursor:
            cursor.execute("""
                SELECT FLIGHT_STATUS, COUNT(*) 
                FROM FLIGHT 
                WHERE FILGHT_DATE < CURDATE() + INTERVAL 1 MONTH -- Include recent past and near future
                GROUP BY FLIGHT_STATUS
            """)
            
            status_map = {}
            total = 0
            
            for row in cursor.fetchall():
                raw_status = row[0]
                count = int(row[1])
                
                # Consolidate statuses
                if raw_status in ['ACTIVE', 'ON_TIME', 'DELAYED']:
                    label = 'Active'
                elif raw_status in ['LANDED', 'ARRIVED']:
                    label = 'Completed'
                elif raw_status in ['CANCELLED', 'CANCELLED_BY_SYSTEM']:
                    label = 'Cancelled'
                else:
                    label = 'Other'
                    
                status_map[label] = status_map.get(label, 0) + count
                total += count
            
            # Format for chart
            colors = {'Active': '#3498db', 'Completed': '#2ecc71', 'Cancelled': '#e74c3c', 'Other': '#95a5a6'}
            for label, count in status_map.items():
                if total > 0:
                    data.append({
                        'label': label,
                        'count': count,
                        'percentage': round((count / total) * 100, 1),
                        'color': colors.get(label, '#95a5a6')
                    })
                    
        return data

    @staticmethod
    def get_customer_revenue_distribution():
        """Returns revenue split by Guest vs Registered."""
        data = []
        with db_cur() as cursor:
             cursor.execute("""
                SELECT CUSTOMER_TYPE, SUM(TOTAL_PRICE)
                FROM ORDERS
                WHERE ORDER_STATUS != 'CANCELLED_BY_SYSTEM'
                GROUP BY CUSTOMER_TYPE
             """)
             
             results = cursor.fetchall()
             total_rev = sum([float(r[1] or 0) for r in results])
             
             colors = {'REGISTERED': '#9b59b6', 'GUEST': '#f1c40f'}
             
             for row in results:
                 c_type = row[0]
                 rev = float(row[1] or 0)
                 if total_rev > 0:
                     data.append({
                         'label': 'Member' if c_type == 'REGISTERED' else 'Guest',
                         'value': rev,
                         'percentage': round((rev / total_rev) * 100, 1),
                         'color': colors.get(c_type, '#bdc3c7')
                     })
                     
        return data

    @staticmethod
    def get_flight_stats():
        """
        Returns flight-related statistics:
        - completed_flights: Number of past flights
        - cancelled_flights: Number of cancelled flights
        - cancellation_rate: Percentage of cancelled flights
        - avg_occupancy: Average seat occupancy percentage
        """
        stats = {
            'completed_flights': 0,
            'cancelled_flights': 0,
            'cancellation_rate': 0.0,
            'avg_occupancy': 0.0
        }
        
        with db_cur() as cursor:
            # Completed flights (past, non-cancelled)
            cursor.execute("""
                SELECT COUNT(*) FROM FLIGHT 
                WHERE FILGHT_DATE < CURDATE() 
                AND FLIGHT_STATUS != 'CANCELLED_BY_SYSTEM'
            """)
            res = cursor.fetchone()
            stats['completed_flights'] = int(res[0]) if res and res[0] else 0
            
            # Cancelled flights
            cursor.execute("""
                SELECT COUNT(*) FROM FLIGHT 
                WHERE FLIGHT_STATUS = 'CANCELLED_BY_SYSTEM'
            """)
            res = cursor.fetchone()
            stats['cancelled_flights'] = int(res[0]) if res and res[0] else 0
            
            # Total flights for cancellation rate
            cursor.execute("SELECT COUNT(*) FROM FLIGHT")
            res = cursor.fetchone()
            total_flights = int(res[0]) if res and res[0] else 0
            
            if total_flights > 0:
                stats['cancellation_rate'] = round((stats['cancelled_flights'] / total_flights) * 100, 1)
            
            # Average occupancy (seats booked / total seats for completed flights)
            cursor.execute("""
                SELECT COUNT(*)
                FROM SEAT S
                JOIN FLIGHT F ON S.FLIGHT_NUM = F.FLIGHT_NUM
                WHERE F.FILGHT_DATE < CURDATE() 
                AND F.FLIGHT_STATUS != 'CANCELLED_BY_SYSTEM'
                AND S.AVAILABILITY = 0
            """)
            res_booked = cursor.fetchone()
            total_booked = int(res_booked[0]) if res_booked else 0
            
            # 2. Get Total Capacity for those same flights (from CLASS table or PLANE table logic)
            cursor.execute("""
                SELECT SUM(C.SEAT_COUNT)
                FROM FLIGHT F
                JOIN CLASS C ON F.PLANE_ID = C.PLANE_ID
                WHERE F.FILGHT_DATE < CURDATE() 
                AND F.FLIGHT_STATUS != 'CANCELLED_BY_SYSTEM'
            """)
            res_capacity = cursor.fetchone()
            total_capacity = int(res_capacity[0]) if res_capacity and res_capacity[0] else 0
            
            if total_capacity > 0:
                stats['avg_occupancy'] = round((total_booked / total_capacity) * 100, 1)
        
        return stats

    @staticmethod
    def get_busiest_day():
        """Returns the day of week with most flights scheduled."""
        with db_cur() as cursor:
            cursor.execute("""
                SELECT DAYNAME(FILGHT_DATE) as day_name, COUNT(*) as flight_count
                FROM FLIGHT
                WHERE FLIGHT_STATUS != 'CANCELLED_BY_SYSTEM'
                GROUP BY DAYOFWEEK(FILGHT_DATE), day_name
                ORDER BY flight_count DESC
                LIMIT 1
            """)
            res = cursor.fetchone()
            if res:
                return {'day': res[0], 'count': res[1]}
            return {'day': 'N/A', 'count': 0}

    @staticmethod
    def get_top_routes():
        """Returns top 5 busiest routes by flight count."""
        with db_cur() as cursor:
            cursor.execute("""
                SELECT R.ORIGIN_AIRPORT, R.DESTINATION_AIRPORT, COUNT(F.FLIGHT_NUM) as flight_count
                FROM FLIGHT F
                JOIN ROUTE R ON F.ROUTE_ID = R.ROUTE_ID
                WHERE F.FLIGHT_STATUS != 'CANCELLED_BY_SYSTEM'
                GROUP BY R.ROUTE_ID
                ORDER BY flight_count DESC
                LIMIT 5
            """)
            return [{'origin': row[0], 'destination': row[1], 'count': row[2]} for row in cursor.fetchall()]

