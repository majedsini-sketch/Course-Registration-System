import sys
import sqlite3
import csv
import os
import json
from PyQt6 import QtWidgets, uic, QtGui, QtCore
from PyQt6.QtWidgets import (
    QDialog, QApplication, QMainWindow, QMessageBox, QInputDialog,
    QVBoxLayout, QTableWidget, QTableWidgetItem,
    QHeaderView, QWidget, QLineEdit, QLabel, QDialogButtonBox,
    QTabWidget, QHBoxLayout, QTextEdit, QComboBox, QTimeEdit,
    QPushButton
)



from PyQt6.QtCore import QTimer, Qt

# =======================================================================
# 1. BACKEND: DATABASE SYSTEM
# =======================================================================
dataBaseName = "course_registration.db"
configFileName = "app_config.json"


class registrationSystem:
    def __init__(self):
        self.connection = sqlite3.connect(dataBaseName)
        self.connection.execute("PRAGMA foreign_keys = 1;")
        self.cursor = self.connection.cursor()
        self.create_tables()
        self.import_initial_data()

    def get_course_enrollment_stats(self):
            """
            Returns list of tuples:
            (course_code, course_name, enrolled, capacity, fill_rate)
            used by ReportingDashboard.
            """
            try:
                query = """
                    SELECT 
                        c.course_code,
                        c.course_name,
                        COUNT(CASE WHEN r.status = 'enrolled' THEN 1 END) AS enrolled,
                        c.max_capacity AS capacity,
                        ROUND(
                             CASE 
                                WHEN c.max_capacity > 0 THEN 
                                    COUNT(CASE WHEN r.status = 'enrolled' THEN 1 END) * 100.0 / c.max_capacity
                             ELSE 0
                        END, 1
                    ) AS fill_rate
                FROM courses c
                LEFT JOIN sections s 
                    ON s.course_code = c.course_code
                LEFT JOIN registrations r 
                    ON r.section_id = s.section_id
                GROUP BY c.course_code, c.course_name, c.max_capacity
                ORDER BY enrolled DESC;
            """
                self.cursor.execute(query)
                return self.cursor.fetchall()

            except Exception as e:
                print("Error in get_course_enrollment_stats:", e)
                return []


    def get_program_registration_stats(self):
            """
            Return a list of program-level registration statistics.
            Each item is a dict with: program, total_students, total_enrollments.
            """
            try:
                self.cursor.execute("""
                    SELECT 
                        st.program,                         -- برنامج الطالب (مثلاً EE, CS ...)
                        COUNT(DISTINCT st.student_id) AS total_students,
                        COUNT(r.section_id) AS total_enrollments
                    FROM registrations r
                    JOIN students st ON r.student_id = st.student_id
                    WHERE r.status = 'enrolled'
                    GROUP BY st.program
                    ORDER BY total_enrollments DESC;
                """)
    
                stats = []
                for program, total_students, total_enrollments in self.cursor.fetchall():
                    stats.append({
                        "program": program,
                        "total_students": total_students,
                        "total_enrollments": total_enrollments,
                    })
                return stats
    
            except Exception as e:
                print("Error in get_program_registration_stats:", e)
                return []


    def close(self):
        self.connection.close()

    def create_tables(self):
        try:
            # Users Table
            self.cursor.execute("""CREATE TABLE IF NOT EXISTS users(
                user_id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN('admin','student')));""")

            # Students Table
            self.cursor.execute("""CREATE TABLE IF NOT EXISTS students(
                student_id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                program TEXT NOT NULL,
                level INTEGER NOT NULL,
                max_credits INTEGER,
                FOREIGN KEY(user_id) REFERENCES users(user_id));""")

            # Courses Table
            self.cursor.execute("""CREATE TABLE IF NOT EXISTS courses(
                course_code TEXT PRIMARY KEY,
                course_name TEXT NOT NULL,
                course_credits INTEGER NOT NULL CHECK(course_credits > 0),
                lecture_hours INTEGER NOT NULL CHECK(lecture_hours >= 0),
                lab_hours INTEGER NOT NULL CHECK(lab_hours >= 0),
                max_capacity INTEGER DEFAULT 50);""")

            # Sections Table
            self.cursor.execute("""CREATE TABLE IF NOT EXISTS sections(
                section_id INTEGER PRIMARY KEY AUTOINCREMENT,
                course_code TEXT NOT NULL,
                section_number TEXT NOT NULL,
                day TEXT NOT NULL,
                start_time TEXT NOT NULL,
                end_time TEXT NOT NULL,
                room TEXT,
                type TEXT,
                max_capacity INTEGER NOT NULL,
                instructor TEXT,
                UNIQUE(course_code, section_number),
                FOREIGN KEY(course_code) REFERENCES courses(course_code));""")

            # Registrations Table
            self.cursor.execute("""CREATE TABLE IF NOT EXISTS registrations(
                registration_id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id TEXT NOT NULL,
                section_id INTEGER NOT NULL,
                status TEXT DEFAULT 'enrolled',
                FOREIGN KEY(student_id) REFERENCES students(student_id),
                FOREIGN KEY(section_id) REFERENCES sections(section_id));""")

            # --- NEW: WAITLISTS TABLE ---
            self.cursor.execute("""CREATE TABLE IF NOT EXISTS waitlists(
                waitlist_id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id TEXT NOT NULL,
                section_id INTEGER NOT NULL,
                reason TEXT DEFAULT 'credit_limit',
                timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(student_id) REFERENCES students(student_id),
                FOREIGN KEY(section_id) REFERENCES sections(section_id));""")

            # Prerequisites & Transcripts
            self.cursor.execute("""CREATE TABLE IF NOT EXISTS prerequisites(
                course_code TEXT NOT NULL,
                prerequisite_code TEXT NOT NULL,
                PRIMARY KEY(course_code, prerequisite_code));""")

            self.cursor.execute("""CREATE TABLE IF NOT EXISTS transcripts(
                student_id TEXT NOT NULL,
                course_code TEXT NOT NULL,
                grade TEXT NOT NULL,
                PRIMARY KEY(student_id, course_code));""")

            self.cursor.execute("""CREATE TABLE IF NOT EXISTS program_plans(
                program TEXT NOT NULL, level INTEGER NOT NULL, course_code TEXT NOT NULL);""")
            

             # Faculty Table
            self.cursor.execute("""CREATE TABLE IF NOT EXISTS faculty(
                faculty_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                email TEXT UNIQUE,
                department TEXT);""")

            # Faculty Availability Table
            self.cursor.execute("""CREATE TABLE IF NOT EXISTS faculty_availability(
                availability_id INTEGER PRIMARY KEY AUTOINCREMENT,
                faculty_id TEXT NOT NULL,
                day TEXT NOT NULL,
                start_time TEXT NOT NULL,
                end_time TEXT NOT NULL,
                FOREIGN KEY(faculty_id) REFERENCES faculty(faculty_id));""")

            # Faculty Assignments Table
            self.cursor.execute("""CREATE TABLE IF NOT EXISTS faculty_assignments(
                assignment_id INTEGER PRIMARY KEY AUTOINCREMENT,
                faculty_id TEXT NOT NULL,
                section_id INTEGER NOT NULL,
                UNIQUE(faculty_id, section_id),
                FOREIGN KEY(faculty_id) REFERENCES faculty(faculty_id),
                FOREIGN KEY(section_id) REFERENCES sections(section_id));""")


            self.connection.commit()
        except Exception as e:
            print(f"Database setup error: {e}")

    # --- DATA IMPORT LOGIC ---
    def import_initial_data(self):
        # 1. Import Courses
        if os.path.exists("courses.csv"):
            try:
                with open("courses.csv", "r", encoding="utf-8-sig") as f:
                    reader = csv.reader(f)
                    header = next(reader, None)
                    for row in reader:
                        if len(row) < 3: continue
                        code, name, credits = row[0].strip(), row[1].strip(), row[2].strip()
                        self.cursor.execute("""
                            INSERT OR IGNORE INTO courses 
                            (course_code, course_name, course_credits, lecture_hours, lab_hours, max_capacity) 
                            VALUES (?, ?, ?, 3, 0, 50)
                        """, (code, name, int(credits) if credits.isdigit() else 3))
                self.connection.commit()
            except Exception as e:
                print(f"Error loading courses.csv: {e}")

        # 2. Import Prerequisites
        if os.path.exists("prerequisites.csv"):
            try:
                with open("prerequisites.csv", "r", encoding="utf-8-sig") as f:
                    reader = csv.reader(f)
                    next(reader, None)
                    for row in reader:
                        if len(row) < 2: continue
                        course, prereq = row[0].strip(), row[1].strip()
                        self.cursor.execute(
                            "INSERT OR IGNORE INTO courses (course_code, course_name, course_credits, lecture_hours, lab_hours) VALUES (?, ?, 3, 3, 0)",
                            (course, course))
                        self.cursor.execute(
                            "INSERT OR IGNORE INTO courses (course_code, course_name, course_credits, lecture_hours, lab_hours) VALUES (?, ?, 3, 3, 0)",
                            (prereq, prereq))

                        self.cursor.execute("""
                            INSERT OR IGNORE INTO prerequisites (course_code, prerequisite_code) 
                            VALUES (?, ?)
                        """, (course, prereq))
                self.connection.commit()
            except Exception as e:
                print(f"Error loading prerequisites.csv: {e}")

        # 3. Import Program Plans
        if os.path.exists("plans.csv"):
            try:
                with open("plans.csv", "r", encoding="utf-8-sig") as f:
                    reader = csv.reader(f)
                    next(reader, None)
                    for row in reader:
                        if len(row) < 3: continue
                        prog, lvl, code = row[0].strip(), row[1].strip(), row[2].strip()
                        self.cursor.execute(
                            "INSERT OR IGNORE INTO courses (course_code, course_name, course_credits, lecture_hours, lab_hours) VALUES (?, ?, 3, 3, 0)",
                            (code, code))
                        self.cursor.execute("""INSERT OR IGNORE INTO program_plans 
                            (program, level, course_code) VALUES (?, ?, ?)""", (prog, lvl, code))
                self.connection.commit()
            except Exception as e:
                print(f"Error loading plans.csv: {e}")

        # 4. Import Sections
        if os.path.exists("sections.csv"):
            try:
                with open("sections.csv", "r", encoding="utf-8-sig") as f:
                    reader = csv.reader(f)
                    next(reader, None)
                    for row in reader:
                        if len(row) < 9: continue
                        self.cursor.execute(
                            "INSERT OR IGNORE INTO courses (course_code, course_name, course_credits, lecture_hours, lab_hours) VALUES (?, ?, 3, 3, 0)",
                            (row[0], row[0]))

                        self.cursor.execute("""
                            INSERT OR IGNORE INTO sections 
                            (course_code, section_number, day, start_time, end_time, room, type, max_capacity, instructor)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """, (row[0], row[1], row[2], row[3], row[4], row[5], row[6], row[7], row[8]))
                self.connection.commit()
            except Exception as e:
                print(f"Error loading sections.csv: {e}")
        else:
            self.auto_generate_sections_if_empty()

    def auto_generate_sections_if_empty(self):
        try:
            self.cursor.execute("SELECT COUNT(*) FROM sections")
            count = self.cursor.fetchone()[0]
            if count == 0:
                self.cursor.execute("SELECT course_code FROM courses")
                all_courses = self.cursor.fetchall()
                for row in all_courses:
                    code = row[0]
                    self.cursor.execute("""
                        INSERT OR IGNORE INTO sections 
                        (course_code, section_number, day, start_time, end_time, room, type, max_capacity, instructor)
                        VALUES (?, '1', 'Mon', '09:00', '10:00', 'Room 101', 'Lecture', 50, 'TBA')
                    """, (code,))
                self.connection.commit()
        except Exception as e:
            print(f"Error auto-generating sections: {e}")

    # --- HELPER: GET CURRENT CREDIT TOTAL ---
    def get_total_credits(self, student_id):
        try:
            query = """
                SELECT SUM(c.course_credits)
                FROM registrations r
                JOIN sections s ON r.section_id = s.section_id
                JOIN courses c ON s.course_code = c.course_code
                WHERE r.student_id = ? AND r.status = 'enrolled'
            """
            self.cursor.execute(query, (student_id,))
            result = self.cursor.fetchone()[0]
            return result if result else 0
        except:
            return 0

    def validate_schedule(self, student_id, section_ids):
        if not student_id: return False, "student id should not be empty"
        if not section_ids: return False, "No sections selected"

        # Student Info
        self.cursor.execute("SELECT program, level, max_credits FROM students WHERE student_id = ?", (student_id,))
        student_data = self.cursor.fetchone()
        if not student_data: return False, "Student not found"
        student_program, student_level, student_max_credits = student_data

        # Max credits default to 21 for validation generally,
        # but we handle the 18 credit waitlist rule specifically in register_student_to_section
        student_max_credits = student_max_credits if student_max_credits else 21

        # Completed Courses
        self.cursor.execute("SELECT course_code FROM transcripts WHERE student_id = ?", (student_id,))
        completed_courses = [row[0] for row in self.cursor.fetchall()]

        # Current Schedule
        self.cursor.execute("""
            SELECT s.section_id, s.course_code, s.day, s.start_time, s.end_time, c.course_credits
            FROM registrations r
            JOIN sections s ON r.section_id = s.section_id
            JOIN courses c ON s.course_code = c.course_code
            WHERE r.student_id = ? AND r.status = 'enrolled'
        """, (student_id,))
        current_schedule = []
        current_credits = 0
        for row in self.cursor.fetchall():
            current_schedule.append({
                "section_id": row[0], "course_code": row[1], "day": row[2],
                "start_time": row[3], "end_time": row[4]
            })
            current_credits += row[5]

        # Validate New Sections
        new_credits = 0
        for section_id in section_ids:
            if any(s['section_id'] == section_id for s in current_schedule):
                return False, "Already enrolled in this section"

            self.cursor.execute("""
                SELECT s.section_id, s.course_code, s.day, s.start_time, s.end_time,
                       s.max_capacity, c.course_credits
                FROM sections s
                JOIN courses c ON s.course_code = c.course_code
                WHERE s.section_id = ?
            """, (section_id,))
            sec_row = self.cursor.fetchone()
            if not sec_row: return False, f"Section ID {section_id} not found"

            s_id, c_code, day, start, end, cap, creds = sec_row

            if any(s['course_code'] == c_code for s in current_schedule):
                return False, f"Already enrolled in {c_code}"

            # Check Prerequisites
            self.cursor.execute("SELECT prerequisite_code FROM prerequisites WHERE course_code = ?", (c_code,))
            for pre_row in self.cursor.fetchall():
                if pre_row[0] not in completed_courses:
                    return False, f"Missing prerequisite {pre_row[0]} for course {c_code}"

            # Check Capacity
            self.cursor.execute("SELECT COUNT(*) FROM registrations WHERE section_id = ? AND status = 'enrolled'",
                                (section_id,))
            enrolled_count = self.cursor.fetchone()[0]
            if enrolled_count >= cap:
                return False, f"Section {c_code} is full"

            # Check Time Conflicts
            for curr in current_schedule:
                if curr["day"] == day:
                    if (start < curr["end_time"]) and (end > curr["start_time"]):
                        return False, f"Time conflict: {c_code} ({start}-{end}) overlaps with {curr['course_code']}"

            new_credits += creds

        # We allow going over credit limit here because the Register function handles the Waitlist logic
        # But we do keep a hard cap if you want (e.g. 21)
        if (current_credits + new_credits) > 24:
            return False, "Exceeds absolute hard limit (24)"

        return True, "Schedule Valid"

    # --- REGISTER METHOD (UPDATED WITH WAITLIST LOGIC) ---
    def register_student_to_section(self, student_id, course_code):
        try:
            course_code = course_code.upper().strip()
            student_id = student_id.strip()

            # 1. Get Course Credits
            self.cursor.execute("SELECT course_credits FROM courses WHERE course_code = ?", (course_code,))
            res = self.cursor.fetchone()
            if not res: return False, "Course not found."
            new_credits = res[0]

            # 2. Get Current Credits
            current_credits = self.get_total_credits(student_id)

            # 3. Find Sections
            self.cursor.execute("SELECT section_id FROM sections WHERE course_code = ?", (course_code,))
            rows = self.cursor.fetchall()
            if not rows:
                return False, f"Course '{course_code}' has no scheduled sections."

            # 4. CHECK 18 CREDIT LIMIT
            MAX_CREDIT_LIMIT = 18

            # If adding this course pushes total over 18, add to waitlist
            if (current_credits + new_credits) > MAX_CREDIT_LIMIT:
                target_section = rows[0][0]  # Simple logic: pick first section

                # Check duplicate waitlist
                self.cursor.execute("SELECT 1 FROM waitlists WHERE student_id=? AND section_id=?",
                                    (student_id, target_section))
                if self.cursor.fetchone():
                    return False, "Already on waitlist."

                self.cursor.execute("""
                    INSERT INTO waitlists (student_id, section_id, reason) 
                    VALUES (?, ?, 'Credit Limit Reached')
                """, (student_id, target_section))
                self.connection.commit()
                return True, f"Credit limit ({MAX_CREDIT_LIMIT}) reached.\n'{course_code}' added to WAITLIST."

            # 5. Normal Registration Loop
            last_error = "Unknown error"
            for row in rows:
                section_id = row[0]
                is_valid, msg = self.validate_schedule(student_id, [section_id])

                if is_valid:
                    self.cursor.execute(
                        "INSERT INTO registrations (student_id, section_id, status) VALUES (?, ?, 'enrolled')",
                        (student_id, section_id))
                    self.connection.commit()
                    return True, f"Registered for {course_code}"
                else:
                    last_error = msg

            return False, f"Cannot register: {last_error}"

        except Exception as e:
            return False, f"System Error: {e}"

    def drop_course(self, student_id, course_code):
        try:
            course_code = course_code.upper().strip()
            student_id = student_id.strip()

            # Check Enrolled
            self.cursor.execute("""
                SELECT r.registration_id 
                FROM registrations r
                JOIN sections s ON r.section_id = s.section_id
                WHERE r.student_id = ? AND s.course_code = ?
            """, (student_id, course_code))
            row = self.cursor.fetchone()

            if row:
                self.cursor.execute("DELETE FROM registrations WHERE registration_id = ?", (row[0],))
                self.connection.commit()
                return True, f"Dropped {course_code}."

            # Check Waitlist
            self.cursor.execute("""
                SELECT w.waitlist_id 
                FROM waitlists w
                JOIN sections s ON w.section_id = s.section_id
                WHERE w.student_id = ? AND s.course_code = ?
            """, (student_id, course_code))
            row_w = self.cursor.fetchone()

            if row_w:
                self.cursor.execute("DELETE FROM waitlists WHERE waitlist_id = ?", (row_w[0],))
                self.connection.commit()
                return True, f"Removed {course_code} from Waitlist."

            return False, f"Not enrolled or waitlisted in {course_code}."

        except Exception as e:
            return False, f"Error: {e}"

    # --- DATA RETRIEVAL ---
    def get_student_schedule(self, student_id):
        try:
            query = """
                SELECT 
                    c.course_name, s.course_code, s.section_number,
                    s.day, s.start_time, s.end_time, s.room, s.instructor
                FROM registrations r
                JOIN sections s ON r.section_id = s.section_id
                JOIN courses c ON s.course_code = c.course_code
                WHERE r.student_id = ? AND r.status = 'enrolled'
                ORDER BY 
                    CASE 
                        WHEN s.day = 'Sun' THEN 1 WHEN s.day = 'Mon' THEN 2
                        WHEN s.day = 'Tue' THEN 3 WHEN s.day = 'Wed' THEN 4
                        WHEN s.day = 'Thu' THEN 5 ELSE 6
                    END, s.start_time
            """
            self.cursor.execute(query, (student_id,))
            return True, self.cursor.fetchall()
        except Exception as e:
            return False, str(e)

    # --- UPDATED: Get Current Enrollments AND Waitlist ---
    def get_current_registrations(self, student_id):
        try:
            # Union of Enrolled and Waitlisted items
            query = """
                SELECT c.course_code, c.course_name, c.course_credits, s.section_number, 'Enrolled' as status
                FROM registrations r
                JOIN sections s ON r.section_id = s.section_id
                JOIN courses c ON s.course_code = c.course_code
                WHERE r.student_id = ? AND r.status = 'enrolled'

                UNION ALL

                SELECT c.course_code, c.course_name, c.course_credits, s.section_number, 'WAITLIST' as status
                FROM waitlists w
                JOIN sections s ON w.section_id = s.section_id
                JOIN courses c ON s.course_code = c.course_code
                WHERE w.student_id = ?
            """
            self.cursor.execute(query, (student_id, student_id))
            return True, self.cursor.fetchall()
        except Exception as e:
            return False, str(e)

    def get_student_history(self, student_id):
        try:
            query = """
                SELECT t.course_code, c.course_name, c.course_credits, t.grade 
                FROM transcripts t
                JOIN courses c ON t.course_code = c.course_code
                WHERE t.student_id = ?
            """
            self.cursor.execute(query, (student_id,))
            return True, self.cursor.fetchall()
        except Exception as e:
            return False, str(e)
        
    
    def add_faculty(self, faculty_id, name, email, department):
        try:
            self.cursor.execute(
            "INSERT INTO faculty(faculty_id, name, email, department) VALUES(?,?,?,?)",
            (faculty_id, name, email, department)
        )
            self.connection.commit()
            return True, "Faculty added"
        except sqlite3.IntegrityError as e:
             return False, str(e)
        


    def add_faculty_availability(self, faculty_id, day, start_time, end_time):
        self.cursor.execute(
             "INSERT INTO faculty_availability(faculty_id, day, start_time, end_time) VALUES(?,?,?,?)",
            (faculty_id, day, start_time, end_time)
       )
        self.connection.commit()



    def get_faculty_schedule(self, faculty_id):
        query = """
            SELECT s.day, s.start_time, s.end_time, c.course_code
            FROM faculty_assignments fa
            JOIN sections s ON fa.section_id = s.section_id
            JOIN courses c ON s.course_code = c.course_code
            WHERE fa.faculty_id = ?
        """
        self.cursor.execute(query, (faculty_id,))
        return self.cursor.fetchall()
    

    def assign_faculty_to_section(self, faculty_id, section_id):
        self.cursor.execute(
            "SELECT day, start_time, end_time FROM sections WHERE section_id = ?",
            (section_id,)
       )
        sec = self.cursor.fetchone()
        if not sec:
            return False, "Section not found"
        day, start, end = sec

    # check conflicts with existing assignments
        query = """
            SELECT s.day, s.start_time, s.end_time, c.course_code
            FROM faculty_assignments fa
            JOIN sections s ON fa.section_id = s.section_id
            JOIN courses c ON s.course_code = c.course_code
            WHERE fa.faculty_id = ?
         """
        self.cursor.execute(query, (faculty_id,))
        for d, st, et, code in self.cursor.fetchall():
           if d == day and (start < et) and (end > st):
                return False, f"Time conflict with {code}"

        try:
            self.cursor.execute(
              "INSERT INTO faculty_assignments(faculty_id, section_id) VALUES(?,?)",
              (faculty_id, section_id)
            )
            self.connection.commit()
            return True, "Assigned successfully"
        except sqlite3.IntegrityError as e:
            return False, str(e)



    
    


        
    
    
        


        

    def get_all_courses(self):
        self.cursor.execute("SELECT course_code, course_name, course_credits FROM courses")
        return True, self.cursor.fetchall()

    def update_course(self, code, name, credits):
        try:
            self.cursor.execute("UPDATE courses SET course_name=?, course_credits=? WHERE course_code=?",
                                (name, credits, code))
            self.connection.commit()
            return True, "Updated"
        except:
            return False, "Error"

    def get_student(self, sid):
        self.cursor.execute("SELECT * FROM students WHERE student_id=?", (sid,))
        row = self.cursor.fetchone()
        if row: return True, row
        return False, "Not found"

    # --- VERIFY LOGIN (Check Password) ---
    def verify_login(self, sid, password):
        try:
            # Join students and users to check password
            query = """
                SELECT s.student_id, s.name, u.password_hash 
                FROM students s
                JOIN users u ON s.user_id = u.user_id
                WHERE s.student_id = ?
            """
            self.cursor.execute(query, (sid,))
            row = self.cursor.fetchone()

            if not row:
                return False, "not found"

            stored_hash = row[2]
            if password == stored_hash:
                return True, row
            else:
                return False, "Incorrect password."
        except Exception as e:
            return False, f"DB Error: {e}"

    def add_student(self, sid, name, prog, password):
        try:
            email = f"{sid}@university.edu"
            self.cursor.execute("INSERT INTO users (email, password_hash, role) VALUES (?, ?, ?)",
                                (email, password, "student"))
            uid = self.cursor.lastrowid
            self.cursor.execute(
                "INSERT INTO students (student_id, user_id, name, email, program, level, max_credits) VALUES (?, ?, ?, ?, ?, 1, 18)",
                (sid, uid, name, email, prog))
            self.connection.commit()
            return True, "Added"
        except Exception as e:
            return False, str(e)


db_system = None


# =======================================================================
# 2. GUI: SEARCH VIEW
# =======================================================================
class CsvTableWidget(QWidget):
    def __init__(self, csv_filename):
        super().__init__()
        layout = QVBoxLayout(self)
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText(f"Search {csv_filename}...")
        self.search_input.textChanged.connect(self.filter_table)
        layout.addWidget(self.search_input)
        self.table = QTableWidget()
        layout.addWidget(self.table)
        self.load_data(csv_filename)

    def load_data(self, filename):
        if not os.path.exists(filename):
            self.table.setColumnCount(1);
            self.table.setItem(0, 0, QTableWidgetItem("Not Found"))
            return
        try:
            with open(filename, "r", encoding="utf-8-sig") as f:
                reader = list(csv.reader(f))
                if reader:
                    self.table.setColumnCount(len(reader[0]))
                    self.table.setHorizontalHeaderLabels(reader[0])
                    self.table.setRowCount(len(reader) - 1)
                    for r, row in enumerate(reader[1:]):
                        for c, val in enumerate(row):
                            self.table.setItem(r, c, QTableWidgetItem(str(val)))
        except:
            pass

    def filter_table(self, text):
        text = text.lower()
        for row in range(self.table.rowCount()):
            match = False
            for col in range(self.table.columnCount()):
                item = self.table.item(row, col)
                if item and text in item.text().lower(): match = True; break
            self.table.setRowHidden(row, not match)


class CombinedSearchWindow(QDialog):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Search Courses & Plans")
        self.setMinimumSize(700, 500)
        layout = QVBoxLayout(self)
        tabs = QTabWidget()
        layout.addWidget(tabs)
        tabs.addTab(CsvTableWidget("plans.csv"), "Plans")
        tabs.addTab(CsvTableWidget("prerequisites.csv"), "Prerequisites")
        tabs.addTab(CsvTableWidget("courses.csv"), "Course List")
        self.back_btn = QPushButton("Back to Main Menu")
        layout.addWidget(self.back_btn)


# =======================================================================
# 3. GUI: DIALOGS
# =======================================================================
class EnrollmentDialog(QDialog):
    def __init__(self, parent=None, current_id=None):
        super().__init__(parent)
        self.current_id = current_id
        self.setWindowTitle("Register Course")
        self.setFixedSize(350, 200)
        layout = QVBoxLayout(self)

        # Styling labels
        lbl_student = QLabel(f"Student ID: {self.current_id}" if self.current_id else "Student ID:")
        lbl_student.setStyleSheet("font-weight: bold; color: #333;")

        lbl_course = QLabel("Course Code:")
        lbl_course.setStyleSheet("font-weight: bold; color: #333;")

        if not self.current_id:
            self.student_input = QLineEdit()
            layout.addWidget(lbl_student)
            layout.addWidget(self.student_input)
        else:
            layout.addWidget(lbl_student)

        self.course_input = QLineEdit()
        self.course_input.setPlaceholderText("e.g. CS101")

        self.btn_enroll = QPushButton("Enroll")
        self.btn_enroll.setStyleSheet("""
            QPushButton {
                background-color: #28a745; 
                color: white; 
                padding: 8px; 
                border-radius: 4px;
            }
            QPushButton:hover {
                background-color: #218838;
            }
        """)
        self.btn_enroll.clicked.connect(self.submit_enrollment)

        layout.addWidget(lbl_course)
        layout.addWidget(self.course_input)
        layout.addWidget(self.btn_enroll)

    def submit_enrollment(self):
        s_id = self.current_id if self.current_id else self.student_input.text().strip()
        c_code = self.course_input.text().strip()

        if not s_id or not c_code:
            QMessageBox.warning(self, "Error", "All fields required")
            return

        success, message = db_system.register_student_to_section(s_id, c_code)
        if success:
            QMessageBox.information(self, "Result", message)
            self.accept()
        else:
            QMessageBox.warning(self, "Failed", message)


class MyPlanWindow(QDialog):
    def __init__(self, student_id=None):
        super().__init__()
        self.student_id = student_id
        self.setWindowTitle("My Current Courses")
        self.setMinimumSize(750, 450)

        self.layout = QVBoxLayout(self)

        # Header
        header_lbl = QLabel("Current Semester Enrollments")
        header_lbl.setStyleSheet("font-size: 16px; font-weight: bold; margin-bottom: 10px;")
        self.layout.addWidget(header_lbl)

        self.tableWidget = QTableWidget()
        self.tableWidget.setAlternatingRowColors(True)
        self.tableWidget.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.layout.addWidget(self.tableWidget)

        self.refresh_table()

        self.closeButton = QPushButton("Close")
        self.closeButton.setStyleSheet("padding: 6px;")
        self.closeButton.clicked.connect(self.reject)
        self.layout.addWidget(self.closeButton)

    def refresh_table(self):
        if self.student_id:
            success, rows = db_system.get_current_registrations(self.student_id)
            if not success: return
            headers = ["Code", "Name", "Credits", "Section", "Status"]  # Added Status
        else:
            success, rows = db_system.get_all_courses()
            if not success: return
            headers = ["Code", "Name", "Credits"]

        self.tableWidget.setColumnCount(len(headers))
        self.tableWidget.setHorizontalHeaderLabels(headers)
        self.tableWidget.setRowCount(len(rows))
        for r, data in enumerate(rows):
            for c, val in enumerate(data):
                item = QTableWidgetItem(str(val))
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)

                # Color code waitlist items
                if "WAITLIST" in str(val):
                    item.setForeground(QtGui.QColor("red"))
                    item.setFont(QtGui.QFont("Arial", 10, QtGui.QFont.Weight.Bold))

                self.tableWidget.setItem(r, c, item)



class ReportingDashboard(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Reporting & Analytics Dashboard")
        self.setMinimumSize(800, 500)

        layout = QVBoxLayout(self)

        title = QLabel("Course Enrollment Statistics")
        title.setStyleSheet("font-size: 16px; font-weight: bold; margin-bottom: 10px;")
        layout.addWidget(title)

        self.table = QTableWidget()
        self.table.setColumnCount(5)
        self.table.setHorizontalHeaderLabels(
            ["Course Code", "Name", "Enrolled", "Capacity", "Fill Rate (%)"]
        )
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table)

        self.program_table = QTableWidget()
        self.program_table.setColumnCount(2)
        self.program_table.setHorizontalHeaderLabels(["Program", "Total Registrations"])
        self.program_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        layout.addWidget(QLabel("Program-wise Registrations"))
        layout.addWidget(self.program_table)

        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignmentFlag.AlignRight)

        self.load_data()

    def load_data(self):
        stats = db_system.get_course_enrollment_stats()
        self.table.setRowCount(len(stats))
        for row_idx, (code, name, enrolled, capacity, fill_rate) in enumerate(stats):
            self.table.setItem(row_idx, 0, QTableWidgetItem(str(code)))
            self.table.setItem(row_idx, 1, QTableWidgetItem(str(name)))
            self.table.setItem(row_idx, 2, QTableWidgetItem(str(enrolled)))
            self.table.setItem(row_idx, 3, QTableWidgetItem(str(capacity)))
            self.table.setItem(row_idx, 4, QTableWidgetItem(str(fill_rate)))

       
        prog_stats = db_system.get_program_registration_stats()
        self.program_table.setRowCount(len(prog_stats))

        for row_idx, stat in enumerate(prog_stats):
            program = stat["program"]
            total = stat["total_enrollments"] 

            self.program_table.setItem(row_idx, 0, QTableWidgetItem(str(program)))
            self.program_table.setItem(row_idx, 1, QTableWidgetItem(str(total)))





class FacultyModule(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Faculty Module & Availability Management")
        self.setMinimumSize(800, 500)

        main_layout = QVBoxLayout(self)

        form_layout = QHBoxLayout()
        left = QVBoxLayout()
        right = QVBoxLayout()

        self.fac_id = QLineEdit()
        self.fac_name = QLineEdit()
        self.fac_email = QLineEdit()
        self.fac_dept = QLineEdit()

        left.addWidget(QLabel("Faculty ID"))
        left.addWidget(self.fac_id)
        left.addWidget(QLabel("Name"))
        left.addWidget(self.fac_name)
        left.addWidget(QLabel("Email"))
        left.addWidget(self.fac_email)
        left.addWidget(QLabel("Department"))
        left.addWidget(self.fac_dept)

        add_fac_btn = QPushButton("Add / Save Faculty")
        add_fac_btn.clicked.connect(self.add_faculty)
        left.addWidget(add_fac_btn)

        # Day as dropdown list
        self.av_day = QComboBox()
        self.av_day.addItems(["Sun", "Mon", "Tue", "Wed", "Thu"])

        # Start time as time picker
        self.av_start = QTimeEdit()
        self.av_start.setDisplayFormat("HH:mm")

        # End time as time picker
        self.av_end = QTimeEdit()
        self.av_end.setDisplayFormat("HH:mm")


        right.addWidget(QLabel("Availability Day (e.g. Sun)"))
        right.addWidget(self.av_day)
        right.addWidget(QLabel("Start Time (HH:MM)"))
        right.addWidget(self.av_start)
        right.addWidget(QLabel("End Time (HH:MM)"))
        right.addWidget(self.av_end)

        add_av_btn = QPushButton("Add Availability")
        add_av_btn.clicked.connect(self.add_availability)
        right.addWidget(add_av_btn)

        form_layout.addLayout(left)
        form_layout.addLayout(right)
        main_layout.addLayout(form_layout)

        self.assign_fac_id = QLineEdit()
        self.assign_section_id = QLineEdit()
        assign_layout = QHBoxLayout()
        assign_layout.addWidget(QLabel("Faculty ID"))
        assign_layout.addWidget(self.assign_fac_id)
        assign_layout.addWidget(QLabel("Section ID"))
        assign_layout.addWidget(self.assign_section_id)
        assign_btn = QPushButton("Assign Faculty to Section")
        assign_btn.clicked.connect(self.assign_faculty)
        assign_layout.addWidget(assign_btn)
        main_layout.addLayout(assign_layout)

        self.output = QTextEdit()
        self.output.setReadOnly(True)
        main_layout.addWidget(self.output)

        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        main_layout.addWidget(close_btn, alignment=Qt.AlignmentFlag.AlignRight)

    def add_faculty(self):
        fid = self.fac_id.text().strip()
        name = self.fac_name.text().strip()
        email = self.fac_email.text().strip()
        dept = self.fac_dept.text().strip()
        if not fid or not name:
            QMessageBox.warning(self, "Error", "Faculty ID and Name required")
            return
        ok, msg = db_system.add_faculty(fid, name, email, dept)
        self.output.append(msg)

    def add_availability(self):
        fid = self.fac_id.text().strip()
        day = self.av_day.currentText().strip()
        st = self.av_start.time().toString("HH:mm")
        et = self.av_end.time().toString("HH:mm")

        if not fid or not day:
             QMessageBox.warning(self, "Error", "All availability fields required")
             return

        db_system.add_faculty_availability(fid, day, st, et)
        self.output.append(f"Availability added for {fid} on {day} {st}-{et}")



    def assign_faculty(self):
        fid = self.assign_fac_id.text().strip()
        try:
            sec_id = int(self.assign_section_id.text().strip())
        except ValueError:
            QMessageBox.warning(self, "Error", "Section ID must be integer")
            return
        ok, msg = db_system.assign_faculty_to_section(fid, sec_id)
        if ok:
            self.output.append(msg)
        else:
            self.output.append("Failed: " + msg)







class TimetableView(QDialog):
    def __init__(self, student_id=None):
        super().__init__()
        self.student_id = student_id
        self.setWindowTitle("My Timetable")
        self.setMinimumSize(900, 500)

        layout = QVBoxLayout(self)

        header_layout = QHBoxLayout()
        self.lbl_info = QLabel(f"Weekly Schedule for Student ID: {student_id if student_id else 'Unknown'}")
        self.lbl_info.setStyleSheet("font-size: 16px; font-weight: bold; color: #333; margin-bottom: 10px;")
        header_layout.addWidget(self.lbl_info)
        layout.addLayout(header_layout)

        self.table = QTableWidget()
        self.table.setColumnCount(8)
        self.table.setHorizontalHeaderLabels(
            ["Course Name", "Code", "Section", "Day", "Start", "End", "Room", "Instructor"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setAlternatingRowColors(True)
        self.table.setStyleSheet("alternate-background-color: #f9f9f9;")
        layout.addWidget(self.table)

        self.btn_close = QPushButton("Close")
        self.btn_close.setStyleSheet("padding: 6px;")
        self.btn_close.clicked.connect(self.reject)
        layout.addWidget(self.btn_close)

        if self.student_id:
            self.load_schedule()

    def load_schedule(self):
        success, rows = db_system.get_student_schedule(self.student_id)
        if not success:
            QMessageBox.warning(self, "Error", f"Could not load schedule: {rows}")
            return

        self.table.setRowCount(len(rows))
        for r, row_data in enumerate(rows):
            for c, val in enumerate(row_data):
                item = QTableWidgetItem(str(val))
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.table.setItem(r, c, item)


class RegisterWindow(QDialog):
    def __init__(self, stacked_widget, main_app_window):
        super().__init__()
        try:
            uic.loadUi("register.ui", self)
        except:
            self.setup_fallback_ui()

        self.stacked_widget = stacked_widget
        self.main_app_window = main_app_window

        if hasattr(self, 'ac'): self.ac.clicked.connect(self.open_add_dialog)
        if hasattr(self, 'dc'): self.dc.clicked.connect(self.prompt_and_delete_course)
        if hasattr(self, 'gb'): self.gb.clicked.connect(self.go_to_main_menu)

    def setup_fallback_ui(self):
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.setSpacing(15)

        btn_style = """
            QPushButton {
                font-size: 14px;
                padding: 10px;
                border-radius: 5px;
                background-color: #007bff;
                color: white;
            }
            QPushButton:hover { background-color: #0056b3; }
        """

        self.ac = QPushButton("Add Course")
        self.ac.setFixedSize(220, 50)
        self.ac.setStyleSheet(btn_style.replace("#007bff", "#28a745").replace("#0056b3", "#218838"))  # Green

        self.dc = QPushButton("Drop Course")
        self.dc.setFixedSize(220, 50)
        self.dc.setStyleSheet(btn_style.replace("#007bff", "#dc3545").replace("#0056b3", "#c82333"))  # Red

        self.gb = QPushButton("Go Back")
        self.gb.setFixedSize(220, 50)
        self.gb.setStyleSheet(btn_style.replace("#007bff", "#6c757d").replace("#0056b3", "#5a6268"))  # Gray

        layout.addWidget(self.ac, alignment=Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.dc, alignment=Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.gb, alignment=Qt.AlignmentFlag.AlignCenter)

    def go_to_main_menu(self):
        self.stacked_widget.setCurrentWidget(self.main_app_window)

    def open_add_dialog(self):
        current_id = self.main_app_window.current_student_id
        dialog = EnrollmentDialog(self, current_id=current_id)
        dialog.exec()

    def prompt_and_delete_course(self):
        current_id = self.main_app_window.current_student_id
        if not current_id:
            QMessageBox.warning(self, "Error", "No student logged in.")
            return

        code, ok = QInputDialog.getText(self, "Drop Course", "Enter course code to drop (e.g. CS101):")
        if ok and code.strip():
            success, message = db_system.drop_course(current_id, code)
            if success:
                QMessageBox.information(self, "Success", message)
            else:
                QMessageBox.warning(self, "Failed", message)


class LoginWindow(QDialog):
    def __init__(self, stacked_widget, main_app_window):
        super().__init__()

        ui_loaded = False
        try:
            uic.loadUi("Log in.ui", self)
            if hasattr(self, 'Id') and hasattr(self, 'login'):
                ui_loaded = True

            # === DYNAMIC FIX: FIND PASSWORD FIELD & LABEL ===
            if ui_loaded:
                # 1. Setup Password Field
                if hasattr(self, 'password'):
                    self.password.setEchoMode(QLineEdit.EchoMode.Password)
                elif not hasattr(self, 'password'):
                    # Create missing password field
                    self.password = QLineEdit(self)
                    self.password.setPlaceholderText("Enter Password")
                    self.password.setEchoMode(QLineEdit.EchoMode.Password)
                    self.password.setFixedWidth(200)
                    self.password.setStyleSheet("background-color: white; color: black;")

                    # Position intelligent placement next to label
                    found_label = False
                    for child in self.findChildren(QLabel):
                        if "password" in child.text().lower():
                            lbl_geom = child.geometry()
                            self.password.setGeometry(
                                lbl_geom.x() + lbl_geom.width() + 10,
                                lbl_geom.y(),
                                180,
                                lbl_geom.height()
                            )
                            found_label = True
                            self.password.show()
                            break

                    if not found_label and self.layout():
                        self.layout().addWidget(self.password)

                # 2. RESIZE PASSWORD TO MATCH ID FIELD
                if hasattr(self, 'Id') and hasattr(self, 'password'):
                    id_geom = self.Id.geometry()
                    self.password.setGeometry(
                        id_geom.x(),  # Same X as ID
                        self.password.y(),  # Keep Y position (next to label or wherever it was placed)
                        id_geom.width(),  # Match Width
                        id_geom.height()  # Match Height
                    )
                    # Also match style
                    self.password.setStyleSheet(self.Id.styleSheet())

                # 3. MATCH FONT SIZES
                id_label = None
                pw_label = None

                for child in self.findChildren(QLabel):
                    txt = child.text().lower()
                    if "password" in txt:
                        pw_label = child
                    elif "id" in txt:
                        id_label = child

                if id_label and pw_label:
                    pw_label.setFont(id_label.font())
                    pw_label.setStyleSheet(id_label.styleSheet())

        except Exception as e:
            print(f"UI Load Error: {e}")
            ui_loaded = False

        if not ui_loaded:
            self.setup_fallback_ui()

        self.stacked_widget = stacked_widget
        self.main_app_window = main_app_window

        try:
            self.login.clicked.disconnect()
        except:
            pass
        self.login.clicked.connect(self.loginf)

    def load_remembered_user(self):
        if os.path.exists(configFileName):
            try:
                with open(configFileName, 'r') as f:
                    data = json.load(f)
                    last_user = data.get('last_user', '')
                    if last_user and hasattr(self, 'Id'):
                        self.Id.setText(last_user)
            except:
                pass

    def setup_fallback_ui(self):
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.setSpacing(10)

        self.lbl_title = QLabel("Student Portal Login")
        self.lbl_title.setStyleSheet("font-size: 18px; font-weight: bold; margin-bottom: 10px;")

        self.Id = QLineEdit()
        self.Id.setPlaceholderText("Enter Student ID")
        self.Id.setFixedWidth(220)
        self.Id.setStyleSheet("padding: 5px;")

        self.password = QLineEdit()
        self.password.setPlaceholderText("Enter Password")
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.password.setFixedWidth(220)
        self.password.setStyleSheet("padding: 5px;")

        self.login = QPushButton("Login / Register")
        self.login.setFixedWidth(220)
        self.login.setStyleSheet("""
            QPushButton {
                background-color: #007bff; 
                color: white; 
                padding: 8px; 
                border-radius: 4px;
                font-weight: bold;
            }
            QPushButton:hover { background-color: #0056b3; }
        """)

        layout.addWidget(self.lbl_title, alignment=Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.Id, alignment=Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.password, alignment=Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.login, alignment=Qt.AlignmentFlag.AlignCenter)

    def loginf(self):
        try:
            user_id = self.Id.text().strip()
            # Access using self.password (lowercase) to match UI file/logic
            password_text = self.password.text().strip()

            if not user_id or not password_text:
                QMessageBox.warning(self, "Input Error", "Please enter both ID and Password.")
                return

            success, result = db_system.verify_login(user_id, password_text)

            if success:
                # Save successful login
                with open(configFileName, 'w') as f:
                    json.dump({'last_user': user_id}, f)

                student_name = result[1]
                self.main_app_window.current_student_id = user_id
                QMessageBox.information(self, "Welcome", f"Welcome, {user_id}!")
                self.stacked_widget.setCurrentWidget(self.main_app_window)
            else:
                if result == "not found":
                    if QMessageBox.question(self, "Create Account?",
                                            f"Student ID {user_id} not found.\nCreate new profile with this password?",
                                            QMessageBox.StandardButton.Yes) == QMessageBox.StandardButton.Yes:
                        db_system.add_student(user_id, "New Student", "Computer", password_text)

                        # Save new user immediately
                        with open(configFileName, 'w') as f:
                            json.dump({'last_user': user_id}, f)

                        QMessageBox.information(self, "Created",
                                                "Profile created successfully.\nYou are now logged in.")

                        # Auto-login after creation
                        self.main_app_window.current_student_id = user_id
                        self.stacked_widget.setCurrentWidget(self.main_app_window)
                else:
                    QMessageBox.warning(self, "Login Failed", result)
        except Exception as e:
            QMessageBox.critical(self, "System Error", f"An error occurred: {str(e)}")


class FinalProject(QMainWindow):
    def __init__(self, stacked_widget):
        super().__init__()
        self.current_student_id = None
        self.stacked_widget = stacked_widget

        try:
            uic.loadUi("Final project1.ui", self)
            self.ui_loaded = True
        except:
            self.ui_loaded = False
            self.setup_fallback_ui()

        if hasattr(self, 'register_2'):
            self.register_2.clicked.connect(self.open_register)
        if hasattr(self, 'mp'):
            self.mp.clicked.connect(self.open_plan)
        if hasattr(self, 'cs'):
            self.cs.clicked.connect(self.open_search)
        if hasattr(self, 'tv'):
            self.tv.clicked.connect(self.open_timetable)
        if hasattr(self, 'reporting_btn'):
            self.reporting_btn.clicked.connect(self.open_reporting)
        if hasattr(self, 'faculty_btn'):
            self.faculty_btn.clicked.connect(self.open_faculty)




    def setup_fallback_ui(self):
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        layout = QVBoxLayout(central_widget)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.setSpacing(15)

        title = QLabel("University Registration System")
        title.setStyleSheet("font-size: 20px; font-weight: bold; margin-bottom: 20px; color: #333;")
        layout.addWidget(title, alignment=Qt.AlignmentFlag.AlignCenter)

        btn_style = """
            QPushButton {
                font-size: 14px;
                padding: 10px;
                border-radius: 5px;
                background-color: #17a2b8;
                color: white;
                min-width: 200px;
            }
            QPushButton:hover { background-color: #138496; }
        """

        self.register_2 = QPushButton("Register Courses")
        self.register_2.setStyleSheet(btn_style)

        self.mp = QPushButton("My Current Courses")
        self.mp.setStyleSheet(btn_style)

        self.tv = QPushButton("My Timetable")
        self.tv.setStyleSheet(btn_style)

        self.cs = QPushButton("Search Courses")
        self.cs.setStyleSheet(btn_style)

        layout.addWidget(self.register_2, alignment=Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.mp, alignment=Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.tv, alignment=Qt.AlignmentFlag.AlignCenter)
        self.reporting_btn = QPushButton("Reporting Dashboard")
        self.reporting_btn.setStyleSheet(btn_style)
        layout.addWidget(self.reporting_btn, alignment=Qt.AlignmentFlag.AlignCenter)
        self.faculty_btn = QPushButton("Faculty Module")
        self.faculty_btn.setStyleSheet(btn_style)
        layout.addWidget(self.faculty_btn, alignment=Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.cs, alignment=Qt.AlignmentFlag.AlignCenter)

        self.register_2.clicked.connect(self.open_register)
        self.mp.clicked.connect(self.open_plan)
        self.tv.clicked.connect(self.open_timetable)
        self.cs.clicked.connect(self.open_search)

    def open_register(self):
        self.stacked_widget.setCurrentIndex(2)

    def open_plan(self):
        if not self.current_student_id:
            QMessageBox.warning(self, "Error", "Please log in first.")
            return
        self.plan_window = MyPlanWindow(student_id=self.current_student_id)
        self.plan_window.exec()

    def open_search(self):
        self.stacked_widget.setCurrentIndex(3)

    def open_timetable(self):
        if not self.current_student_id:
            QMessageBox.warning(self, "Error", "Please log in first.")
            return
        self.timetable_window = TimetableView(student_id=self.current_student_id)
        self.timetable_window.exec()

    def open_reporting(self):
        dlg = ReportingDashboard(self)
        dlg.exec()

    def open_faculty(self):
        dlg = FacultyModule(self)
        dlg.exec()


if __name__ == '__main__':
    # KEEP DB: DO NOT DELETE IT anymore, to allow persistence
    if not os.path.exists("course_registration.db"):
        pass

    db_system = registrationSystem()

    app = QApplication(sys.argv)

    # Set application style
    app.setStyle("Fusion")

    widget = QtWidgets.QStackedWidget()
    widget.setFixedSize(900, 600)
    widget.setWindowTitle("Course Registration System")

    main_menu = FinalProject(widget)

    login_win = LoginWindow(widget, main_menu)
    register_win = RegisterWindow(widget, main_menu)
    search_win = CombinedSearchWindow()
    search_win.back_btn.clicked.connect(lambda: widget.setCurrentWidget(main_menu))

    widget.addWidget(login_win)  # Index 0
    widget.addWidget(main_menu)  # Index 1
    widget.addWidget(register_win)  # Index 2
    widget.addWidget(search_win)  # Index 3

    widget.setCurrentIndex(0)
    widget.show()
    sys.exit(app.exec())