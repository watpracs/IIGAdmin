"""
IIG SalonFlow - Admin Command Center & Distinction Engine
Author: IIG Technology Initiative
Description: Admin-first platform for managing IIG-patronaged & club-discount contests,
             full photographer database, contest results/awards, WhatsApp imports/broadcasts,
             and automated IIG/p, IIG/r, and IIG/s distinction tracking.
"""

import os
import re
import io
import csv
import json
import shutil
import sqlite3
from difflib import SequenceMatcher
import urllib.parse
from datetime import datetime, date
from flask import Flask, request, jsonify, render_template_string, send_from_directory, Response

from distinctions import (
    calc_iig_p_level, next_iig_p_target,
    calc_iig_r_level, next_iig_r_target,
    calc_iig_s_level, next_iig_s_target,
)

app = Flask(__name__)
ADMIN_PIN = os.environ.get("ADMIN_PIN", "2026")
BUNDLED_DB_PATH = os.path.join(os.path.dirname(__file__), "iig_salonflow.db")
if os.environ.get("VERCEL"):
    DB_PATH = "/tmp/iig_salonflow.db"
    if not os.path.exists(DB_PATH) and os.path.exists(BUNDLED_DB_PATH):
        shutil.copy2(BUNDLED_DB_PATH, DB_PATH)
else:
    DB_PATH = BUNDLED_DB_PATH
JSON_SEED_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "processed", "salons_2026.json")


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def is_admin_authenticated() -> bool:
    pin = request.headers.get("X-Admin-Pin", "").strip()
    return pin == ADMIN_PIN


def require_admin():
    if not is_admin_authenticated():
        return jsonify({"error": "Admin login required. Click 'Admin Login' in the top bar."}), 403
    return None


def parse_closing_date(date_str):
    """Parse human-readable salon closing dates into (iso_str, days_left)."""
    if not date_str:
        return None, None
    cleaned = re.sub(r"(\d+)(st|nd|rd|th)\b", r"\1", str(date_str).strip(), flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", " ", cleaned)
    formats = ("%d %B %Y", "%d %b %Y", "%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y")
    for fmt in formats:
        try:
            dt = datetime.strptime(cleaned, fmt).date()
            return dt.isoformat(), (dt - date.today()).days
        except ValueError:
            continue
    return None, None


def init_db():
    conn = get_db()
    cursor = conn.cursor()

    # 1. Members table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS members (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        full_name TEXT NOT NULL UNIQUE,
        country TEXT DEFAULT 'India',
        email TEXT DEFAULT '',
        phone_number TEXT DEFAULT '',
        portfolio_url TEXT DEFAULT '',
        base_iig_p_points INTEGER DEFAULT 0,
        base_iig_s_awards INTEGER DEFAULT 0,
        base_iig_r_salons INTEGER DEFAULT 0,
        awarded_iig_p_level TEXT DEFAULT 'None',
        awarded_iig_s_level TEXT DEFAULT 'None',
        awarded_iig_r_level TEXT DEFAULT 'None',
        opt_out_iigs INTEGER DEFAULT 0,
        notes TEXT DEFAULT '',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    """)

    cursor.execute("PRAGMA table_info(members);")
    member_cols = {row[1] for row in cursor.fetchall()}
    for col_name, col_def in [
        ("awarded_iig_p_level", "TEXT DEFAULT 'None'"),
        ("awarded_iig_s_level", "TEXT DEFAULT 'None'"),
        ("awarded_iig_r_level", "TEXT DEFAULT 'None'"),
        ("last_active_date", "TEXT DEFAULT ''"),
    ]:
        if col_name not in member_cols:
            cursor.execute(f"ALTER TABLE members ADD COLUMN {col_name} {col_def};")

    # 2. Salons table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS salons (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        sl_no TEXT,
        name TEXT NOT NULL,
        website TEXT,
        patronage TEXT DEFAULT 'PSA / IIG',
        is_iig_patronage INTEGER DEFAULT 1,
        chairman_name TEXT DEFAULT '',
        closing_date TEXT NOT NULL,
        fees TEXT,
        threshold INTEGER DEFAULT 20,
        country TEXT DEFAULT 'India',
        paypal TEXT,
        upi TEXT,
        status TEXT DEFAULT 'OPEN',
        won_best_club INTEGER DEFAULT 0,
        results_released INTEGER DEFAULT 0,
        is_pinned INTEGER DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    """)

    # Safe migrations on existing salons table
    cursor.execute("PRAGMA table_info(salons);")
    salon_cols = {row[1] for row in cursor.fetchall()}
    for col_name, col_def in [
        ("is_pinned", "INTEGER DEFAULT 0"),
        ("is_iig_patronage", "INTEGER DEFAULT 1"),
        ("chairman_name", "TEXT DEFAULT ''"),
        ("results_released", "INTEGER DEFAULT 0"),
    ]:
        if col_name not in salon_cols:
            cursor.execute(f"ALTER TABLE salons ADD COLUMN {col_name} {col_def};")

    # 3. Participants table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS participants (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        salon_id INTEGER NOT NULL,
        member_id INTEGER,
        name TEXT NOT NULL,
        status TEXT DEFAULT 'Uploaded & Paid',
        payment_method TEXT DEFAULT '',
        payment_ref TEXT DEFAULT '',
        accepted INTEGER DEFAULT 0,
        awards_count INTEGER DEFAULT 0,
        award_details TEXT DEFAULT '',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(salon_id) REFERENCES salons(id),
        UNIQUE(salon_id, name)
    );
    """)

    cursor.execute("PRAGMA table_info(participants);")
    part_cols = {row[1] for row in cursor.fetchall()}
    for col_name, col_def in [
        ("member_id", "INTEGER"),
        ("accepted", "INTEGER DEFAULT 0"),
        ("awards_count", "INTEGER DEFAULT 0"),
        ("award_details", "TEXT DEFAULT ''"),
    ]:
        if col_name not in part_cols:
            cursor.execute(f"ALTER TABLE participants ADD COLUMN {col_name} {col_def};")

    # 4. Distinction Dispatches table
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS distinction_dispatches (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        member_name TEXT NOT NULL,
        series TEXT NOT NULL,
        level_label TEXT NOT NULL,
        dispatch_status TEXT DEFAULT 'Pending',
        notes TEXT DEFAULT '',
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(member_name, series, level_label)
    );
    """)
    conn.commit()

    # Seed salons from salons_2026.json if empty
    cursor.execute("SELECT COUNT(*) FROM salons;")
    if cursor.fetchone()[0] == 0 and os.path.exists(JSON_SEED_PATH):
        try:
            with open(JSON_SEED_PATH, "r", encoding="utf-8") as f:
                seed_data = json.load(f)
            for item in seed_data:
                thresh = 20
                cond = item.get("conditions", "")
                if cond and "+" in cond:
                    digits = "".join([c for c in cond if c.isdigit()])
                    if digits:
                        thresh = int(digits)
                pat = item.get("patronage", "PSA / IIG")
                is_iig = 1 if "IIG" in pat.upper() or "YES" in item.get("recognized", "").upper() else 0
                cursor.execute("""
                INSERT INTO salons (sl_no, name, website, patronage, is_iig_patronage, closing_date, fees, threshold, country, paypal, upi)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """, (
                    item.get("sl_no", ""),
                    item.get("name", "Untitled Salon"),
                    item.get("website", ""),
                    pat,
                    is_iig,
                    item.get("last_date", "TBD"),
                    item.get("fees", ""),
                    thresh,
                    item.get("country", "India"),
                    item.get("paypal_or_payment", ""),
                    item.get("paypal_or_payment", "")
                ))
            conn.commit()
        except Exception as e:
            print("Seeding error:", e)

    # Seed core IIG Members if empty (from official IIG sheets)
    cursor.execute("SELECT COUNT(*) FROM members;")
    if cursor.fetchone()[0] == 0:
        seed_members = [
            # (full_name, country, portfolio_url, base_p, base_s, base_r, opt_out)
            ("Gottfried Catania", "Malta", "", 100, 504, 0, 0),
            ("Alessio R Darmanin", "Malta", "https://www.alessiordarmanin.com/", 89, 250, 0, 0),
            ("Udayan Sankar Pal", "India", "https://udayansankarpal.com/", 200, 453, 0, 0),
            ("Subrata Bysack", "India", "", 100, 984, 0, 0),
            ("Mrinal Sen", "India", "https://mrrikksenphotography.com/", 100, 362, 1, 0),
            ("Abhijit Bandyopadhyay", "India", "", 150, 204, 0, 0),
            ("Manasi Roy", "India", "", 100, 226, 6, 0),
            ("Sankar Nath Chakrabarty", "India", "", 90, 243, 0, 0),
            ("Pantelis Kranos", "Cyprus", "", 90, 290, 0, 0),
            ("Luigi De Rosa", "Italy", "", 100, 278, 0, 0),
            ("Thanasis Hadjipavlou", "Cyprus", "", 100, 154, 0, 0),
            ("Abhijit Sarkar", "India", "", 0, 0, 73, 0),
            ("Narendu Ghosh", "India", "", 30, 10, 37, 0),
            ("Buket Ozatay", "Cyprus", "", 0, 0, 24, 0),
            ("Soham Sarkar", "India", "", 0, 0, 22, 0),
            ("Sudip Roychoudhury", "India", "", 0, 0, 21, 0),
            ("Tuhin Kanti Das", "India", "", 0, 0, 21, 0),
            ("Nino Mghebrishvili", "Georgia", "", 0, 0, 20, 0),
            ("Shehan Trek", "Sri Lanka", "", 0, 0, 20, 0),
            ("Sandeep Das", "India", "", 10, 40, 14, 0),
            ("Subhasis Karmakar", "India", "", 10, 14, 12, 0),
            ("Sumit Mukherjee", "India", "", 0, 0, 13, 0),
            ("Sadiqur Rahman", "India", "", 20, 30, 0, 0),
            ("Md. Iqbal Hossain", "Bangladesh", "", 40, 199, 0, 0),
            ("Naresh Agarwal", "India", "", 70, 0, 0, 1),
            ("Sunil Vyas", "India", "", 100, 10, 0, 1),
            ("Nilanjan Saha", "India", "", 29, 11, 0, 0),
            ("Anubhab Bondyopadhyay", "India", "", 10, 7, 0, 0),
            ("Biswajit Mandal", "India", "", 40, 15, 0, 1),
            ("Satyajit Das", "India", "", 10, 10, 0, 1),
            ("Sanjoy Kumar Dhar", "India", "", 10, 10, 0, 1),
            ("Abin Kumar Mukhopadhyay", "India", "", 10, 37, 0, 0),
            ("Punyabrata Barma", "India", "", 10, 10, 0, 1),
            ("Steven Stavri", "Cyprus", "https://steven-stavri-photography.com/Home_Page.html", 30, 55, 0, 0),
            ("Stefan Stuppnig", "Austria", "", 80, 116, 0, 0),
            ("Monika Egerer", "Germany", "", 20, 68, 0, 0),
            ("Partha Ghosh", "India", "", 30, 44, 0, 0),
            ("Prabir Kumar Roy", "India", "", 80, 56, 0, 0),
            ("Arjun Das", "India", "", 10, 19, 0, 0),
            ("Subham Banerjee", "India", "", 30, 10, 0, 0),
            ("Kalyan Bhattacharyya", "India", "", 150, 15, 0, 1),
            ("Sudhir Saxena", "India", "", 10, 60, 0, 1),
            ("Sitanath Paul", "India", "https://www.sitanathpaul.in/", 80, 75, 0, 0),
            ("Chinta Haran Ghosh", "India", "", 10, 39, 0, 0),
            ("Sanjeev Bulsara", "India", "", 0, 24, 0, 0),
            ("Ahmed Russell", "Bangladesh", "", 20, 10, 9, 1),
            ("Chamara Ranathunga", "Sri Lanka", "", 0, 4, 1, 0),
            ("Maheswaran Karthikeyan", "India", "http://www.maheswarank.com/", 10, 5, 0, 0),
            ("Sundar Gopalakrishnan", "India", "https://sundarg.com/", 30, 11, 0, 0),
            ("Somdutt Prasad", "India", "https://sight2020.org/", 150, 140, 0, 0),
        ]
        for name, country, url, bp, bs, br, opt in seed_members:
            cursor.execute("""
            INSERT OR IGNORE INTO members
            (full_name, country, portfolio_url, base_iig_p_points, base_iig_s_awards, base_iig_r_salons, opt_out_iigs)
            VALUES (?, ?, ?, ?, ?, ?, ?);
            """, (name, country, url, bp, bs, br, opt))
        conn.commit()

    # Ensure Uttar Purv International-2026 exists (from screenshot 1)
    cursor.execute("SELECT id FROM salons WHERE name LIKE '%Uttar Purv%';")
    up_row = cursor.fetchone()
    if not up_row:
        cursor.execute("""
        INSERT INTO salons (sl_no, name, website, patronage, is_iig_patronage, chairman_name, closing_date, fees, threshold, country, paypal, upi, is_pinned)
        VALUES ('377', 'Uttar Purv International-2026 (5 Sec/1 Jud)', 'https://up.indiainternationalgroup.com/', 'IIG / ICAP', 1, 'IIG', '28th December 2026', 'USD 9 or INR 600', 20, 'India', 'email@threedots.in', '8801166930', 1);
        """)
        up_id = cursor.lastrowid
        for nm, st in [
            ("Vinod Chauhan", "Interested"),
            ("Sitanath Paul", "Uploaded & Paid"),
            ("Chinta Haran Ghosh", "Interested"),
            ("Nikhil Pal", "Interested"),
            ("Sanjeev Bulsara", "Uploaded & Paid"),
            ("Ahmed Russell", "Interested"),
            ("Narendu Ghosh", "Uploaded & Paid"),
        ]:
            cursor.execute("INSERT OR IGNORE INTO participants (salon_id, name, status) VALUES (?, ?, ?);", (up_id, nm, st))
        conn.commit()

    # Ensure Mothers Mercy Circuit has participants
    cursor.execute("SELECT id FROM salons WHERE name LIKE '%Mothers Mercy%' LIMIT 1;")
    mm = cursor.fetchone()
    if mm:
        mm_id = mm[0]
        cursor.execute("UPDATE salons SET chairman_name = 'Sandeep Das', is_pinned = 1 WHERE id = ? AND (chairman_name IS NULL OR chairman_name = '');", (mm_id,))
        sample_members = [
            ("NARENDU GHOSH", "Uploaded & Paid"),
            ("Md. Iqbal Hossain", "Interested"),
            ("Manasi Roy", "Interested"),
            ("Anubhab Bondyopadhyay", "Interested"),
            ("Arjun Das", "Uploaded & Paid"),
            ("Sankar Nath Chakrabarty", "Uploaded & Paid"),
            ("Prabir Kumar Roy", "Uploaded & Paid"),
            ("Udayan Sankar Pal", "Uploaded & Paid"),
            ("Subham Banerjee", "Uploaded & Paid"),
            ("Monika Egerer", "Uploaded & Paid"),
            ("SUBIR MULLICK", "Uploaded & Paid"),
            ("GAUTAM KR BASU", "Uploaded & Paid"),
            ("Thanasis Hadjipavlou", "Uploaded & Paid"),
            ("Gottfried Catania", "Uploaded & Paid"),
            ("Dr. Asit Kumar Batabyal", "Uploaded & Paid"),
            ("STEVEN STAVRI", "Uploaded & Paid"),
            ("Partha Ghosh", "Uploaded & Paid"),
            ("Kalyan Bhattacharyya", "Uploaded & Paid"),
            ("Stefan Stuppnig", "Uploaded & Paid"),
            ("Sudhir Saxena", "Interested")
        ]
        for name, st in sample_members:
            cursor.execute("INSERT OR IGNORE INTO participants (salon_id, name, status) VALUES (?, ?, ?);", (mm_id, name, st))
        conn.commit()

    # Seed Residence on Earth sample results (from screenshot 2)
    cursor.execute("SELECT id FROM salons WHERE name LIKE '%Residence on Earth%' LIMIT 1;")
    roe = cursor.fetchone()
    if roe:
        roe_id = roe[0]
        cursor.execute("UPDATE salons SET won_best_club = 1, results_released = 1, chairman_name = 'Manasi Roy', is_pinned = 1 WHERE id = ?;", (roe_id,))
        roe_results = [
            ("Anubhab Bondyopadhyay", "Uploaded & Paid", 1, 3, "Jury Choice + Explorist HM + Explorist Bronze"),
            ("Sunil Vyas", "Uploaded & Paid", 1, 0, ""),
            ("Sanjoy Kumar Dhar", "Uploaded & Paid", 1, 4, "2 Explorist Silver + 2 Explorist HM"),
            ("Md. Iqbal Hossain", "Uploaded & Paid", 1, 4, "2 Explorist HM + Jury Choice + Chairperson's Choice"),
            ("Punyabrata Barma", "Uploaded & Paid", 1, 2, "Explorist HM + Chairperson's Choice"),
            ("Abhijit Bandyopadhyay", "Uploaded & Paid", 1, 5, "Jury Choice + 2 Explorist Gold + 2 Bronze"),
            ("Pantelis Kranos", "Uploaded & Paid", 1, 8, "BEST ENTRANT IN SALON 4 (IIG GOLD MEDAL) + Jury Choice + 3 Explorist HM + 2 PSA Gold + Explorist Gold + Explorist Silver"),
            ("Sankar Nath Chakrabarty", "Uploaded & Paid", 1, 13, "Explorist Gold + Explorist Silver + Explorist Bronze + 7 Jury Choice + 3 Explorist HM"),
            ("Alessio R Darmanin", "Uploaded & Paid", 1, 3, "Jury Choice + 2 Explorist HM"),
            ("Abin Kumar Mukhopadhyay", "Uploaded & Paid", 1, 3, "2 Jury Choice + Explorist HM"),
            ("Nilanjan Saha", "Uploaded & Paid", 1, 0, ""),
            ("Gottfried Catania", "Uploaded & Paid", 1, 6, "Explorist Silver + Explorist Bronze + 2 Jury Choice + Explorist HM + Chairperson's Choice"),
            ("Narendu Ghosh", "Uploaded & Paid", 1, 1, "Chairperson's Choice"),
            ("Biswajit Mandal", "Uploaded & Paid", 1, 17, "BEST ENTRANT IN SALON 1 (IIG GOLD MEDAL) + 3 Explorist HM + 4 Explorist Bronze + 6 Jury Choice + 2 Explorist Silver + 4 Explorist Gold + Chairperson's Choice"),
            ("Naresh Agarwal", "Uploaded & Paid", 1, 3, "2 Jury Choice + Explorist HM"),
            ("Satyajit Das", "Uploaded & Paid", 1, 6, "4 Jury Choice + Explorist Gold + Explorist HM"),
        ]
        for nm, st, acc, aw_cnt, aw_det in roe_results:
            cursor.execute("""
            INSERT OR IGNORE INTO participants (salon_id, name, status, accepted, awards_count, award_details)
            VALUES (?, ?, ?, ?, ?, ?);
            """, (roe_id, nm, st, acc, aw_cnt, aw_det))
        conn.commit()

    # Seed sample distinction dispatch records
    cursor.execute("SELECT COUNT(*) FROM distinction_dispatches;")
    if cursor.fetchone()[0] == 0:
        for nm, ser, lvl, dst, nt in [
            ("Alessio R Darmanin", "IIG/p", "IIG/p9", "Pending", "Reached 90 pts in Residence on Earth-2026"),
            ("Nilanjan Saha", "IIG/p", "IIG/p3", "Pending", "Reached 30 pts in Residence on Earth-2026"),
            ("Gottfried Catania", "IIG/s", "IIG/s50", "Pending", "500+ individual awards milestone"),
            ("Pantelis Kranos", "IIG/s", "IIG/s25", "Returned to Chennai", "Returned parcel - hold for next dispatch"),
        ]:
            cursor.execute("""
            INSERT OR IGNORE INTO distinction_dispatches (member_name, series, level_label, dispatch_status, notes)
            VALUES (?, ?, ?, ?, ?);
            """, (nm, ser, lvl, dst, nt))
        conn.commit()

    conn.close()


init_db()


def compute_all_members_summary(conn):
    """Aggregate live IIG/p, IIG/s, IIG/r stats for every photographer in members table."""
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM members ORDER BY full_name ASC;")
    members = cursor.fetchall()

    # Map lowercase name -> live points & awards from participants/salons
    cursor.execute("""
    SELECT p.name, s.won_best_club, s.is_iig_patronage, p.awards_count
    FROM participants p
    JOIN salons s ON p.salon_id = s.id;
    """)
    p_rows = cursor.fetchall()

    live_p = {}
    live_s = {}
    for pr in p_rows:
        key = pr["name"].strip().lower()
        if pr["won_best_club"]:
            live_p[key] = live_p.get(key, 0) + 1
        if pr["is_iig_patronage"] and pr["awards_count"]:
            live_s[key] = live_s.get(key, 0) + int(pr["awards_count"])

    # Live chaired salons from salons table
    cursor.execute("""
    SELECT chairman_name, COUNT(*) as cnt
    FROM salons
    WHERE is_iig_patronage = 1 AND chairman_name IS NOT NULL AND chairman_name != ''
    GROUP BY LOWER(chairman_name);
    """)
    live_r = {row["chairman_name"].strip().lower(): row["cnt"] for row in cursor.fetchall()}

    # Recent participation map (from participants table)
    cursor.execute("SELECT DISTINCT LOWER(name) as lname FROM participants;")
    active_participant_names = {row["lname"].strip() for row in cursor.fetchall()}

    enriched = []
    for m in members:
        key = m["full_name"].strip().lower()
        total_p = (m["base_iig_p_points"] or 0) + live_p.get(key, 0)
        total_s = (m["base_iig_s_awards"] or 0) + live_s.get(key, 0)
        total_r = (m["base_iig_r_salons"] or 0) + live_r.get(key, 0)
        opt_out = bool(m["opt_out_iigs"])

        p_lvl = calc_iig_p_level(total_p)
        p_next, p_need = next_iig_p_target(total_p)

        s_lvl = calc_iig_s_level(total_s, opt_out)
        s_next, s_need = next_iig_s_target(total_s, opt_out)

        r_lvl = calc_iig_r_level(total_r)
        r_next, r_need = next_iig_r_target(total_r)

        aw_p = (m["awarded_iig_p_level"] if "awarded_iig_p_level" in m.keys() else None) or "None"
        aw_s = (m["awarded_iig_s_level"] if "awarded_iig_s_level" in m.keys() else None) or "None"
        aw_r = (m["awarded_iig_r_level"] if "awarded_iig_r_level" in m.keys() else None) or "None"

        last_active_raw = (m["last_active_date"] if "last_active_date" in m.keys() else "") or ""
        if not last_active_raw:
            if key in active_participant_names or key in live_r:
                last_active_raw = date.today().isoformat()
        days_inactive = 999
        if last_active_raw:
            try:
                days_inactive = (date.today() - datetime.strptime(last_active_raw[:10], "%Y-%m-%d").date()).days
            except ValueError:
                days_inactive = 999
        inactive_over_90 = days_inactive > 90

        enriched.append({
            "id": m["id"],
            "full_name": m["full_name"],
            "country": m["country"] or "India",
            "email": m["email"] or "",
            "phone_number": m["phone_number"] or "",
            "portfolio_url": m["portfolio_url"] or "",
            "opt_out_iigs": opt_out,
            "last_active_date": last_active_raw,
            "days_inactive": days_inactive,
            "inactive_over_90": inactive_over_90,
            "iig_p_points": total_p,
            "iig_p_level": p_lvl,
            "awarded_iig_p_level": aw_p,
            "iig_p_next": p_next,
            "iig_p_needed": p_need,
            "iig_s_awards": total_s,
            "iig_s_level": s_lvl,
            "awarded_iig_s_level": aw_s,
            "iig_s_next": s_next,
            "iig_s_needed": s_need,
            "iig_r_salons": total_r,
            "iig_r_level": r_lvl,
            "awarded_iig_r_level": aw_r,
            "iig_r_next": r_next,
            "iig_r_needed": r_need,
        })
    return enriched


# ====================================================================
# REST API Endpoints
# ====================================================================

@app.route("/api/salons", methods=["GET"])
def get_salons():
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
    SELECT s.*, COUNT(p.id) as participant_count,
           COALESCE(SUM(p.awards_count), 0) as total_awards
    FROM salons s
    LEFT JOIN participants p ON s.id = p.salon_id
    GROUP BY s.id
    ORDER BY s.is_pinned DESC, s.id DESC;
    """)
    rows = cursor.fetchall()
    salons = []
    for r in rows:
        closing_iso, days_left = parse_closing_date(r["closing_date"])
        is_pinned = bool(r["is_pinned"])
        is_open = (days_left is not None and days_left >= 0) or is_pinned
        salons.append({
            "id": r["id"],
            "sl_no": r["sl_no"],
            "name": r["name"],
            "website": r["website"],
            "patronage": r["patronage"],
            "is_iig_patronage": bool(r["is_iig_patronage"]),
            "chairman_name": r["chairman_name"] or "",
            "closing_date": r["closing_date"],
            "closing_iso": closing_iso,
            "days_left": days_left,
            "is_open": is_open,
            "is_pinned": is_pinned,
            "won_best_club": bool(r["won_best_club"]),
            "results_released": bool(r["results_released"]),
            "fees": r["fees"],
            "threshold": r["threshold"],
            "country": r["country"],
            "paypal": r["paypal"],
            "upi": r["upi"],
            "status": r["status"],
            "participant_count": r["participant_count"],
            "total_awards": r["total_awards"],
            "discount_unlocked": r["participant_count"] >= r["threshold"],
        })
    conn.close()
    return jsonify(salons)


@app.route("/api/admin/login", methods=["POST"])
def admin_login():
    data = request.json or {}
    pin = str(data.get("pin", "")).strip()
    if pin == ADMIN_PIN:
        return jsonify({"success": True, "message": "Admin mode unlocked!"})
    return jsonify({"error": "Invalid Admin PIN"}), 401


@app.route("/api/salons", methods=["POST"])
def create_salon():
    err = require_admin()
    if err:
        return err
    data = request.json or {}
    name = data.get("name", "").strip()
    if not name:
        return jsonify({"error": "Salon name is required"}), 400

    closing_date = data.get("closing_date", "").strip()
    website = data.get("website", "").strip()
    fees = data.get("fees", "").strip()
    threshold = int(data.get("threshold", 20))
    patronage = data.get("patronage", "PSA / IIG").strip()
    is_iig_patronage = 1 if data.get("is_iig_patronage", True) else 0
    chairman_name = data.get("chairman_name", "").strip()
    country = data.get("country", "India").strip()
    paypal = data.get("paypal", "").strip()
    upi = data.get("upi", "").strip()
    is_pinned = 1 if data.get("is_pinned", True) else 0

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
    INSERT INTO salons (name, website, patronage, is_iig_patronage, chairman_name, closing_date, fees, threshold, country, paypal, upi, is_pinned)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
    """, (name, website, patronage, is_iig_patronage, chairman_name, closing_date, fees, threshold, country, paypal, upi, is_pinned))
    new_id = cursor.lastrowid
    conn.commit()
    conn.close()

    return jsonify({
        "success": True,
        "message": f"Competition '{name}' added!",
        "salon_id": new_id
    }), 201


@app.route("/api/salons/<int:salon_id>/toggle-pin", methods=["POST"])
def toggle_pin(salon_id):
    err = require_admin()
    if err:
        return err
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT is_pinned FROM salons WHERE id = ?;", (salon_id,))
    row = cursor.fetchone()
    if not row:
        conn.close()
        return jsonify({"error": "Salon not found"}), 404
    new_val = 0 if row["is_pinned"] else 1
    cursor.execute("UPDATE salons SET is_pinned = ? WHERE id = ?;", (new_val, salon_id))
    conn.commit()
    conn.close()
    return jsonify({"success": True, "is_pinned": bool(new_val)})


@app.route("/api/salons/<int:salon_id>", methods=["GET"])
def get_salon_details(salon_id):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM salons WHERE id = ?;", (salon_id,))
    salon = cursor.fetchone()
    if not salon:
        conn.close()
        return jsonify({"error": "Salon not found"}), 404

    cursor.execute("SELECT * FROM participants WHERE salon_id = ? ORDER BY id ASC;", (salon_id,))
    participants = cursor.fetchall()

    p_list = []
    for p in participants:
        p_list.append({
            "id": p["id"],
            "name": p["name"],
            "status": p["status"],
            "payment_method": p["payment_method"] or "",
            "accepted": bool(p["accepted"]),
            "awards_count": p["awards_count"] or 0,
            "award_details": p["award_details"] or "",
            "created_at": p["created_at"],
        })

    closing_iso, days_left = parse_closing_date(salon["closing_date"])
    result = {
        "id": salon["id"],
        "sl_no": salon["sl_no"],
        "name": salon["name"],
        "website": salon["website"],
        "patronage": salon["patronage"],
        "is_iig_patronage": bool(salon["is_iig_patronage"]),
        "chairman_name": salon["chairman_name"] or "",
        "closing_date": salon["closing_date"],
        "closing_iso": closing_iso,
        "days_left": days_left,
        "is_pinned": bool(salon["is_pinned"]),
        "won_best_club": bool(salon["won_best_club"]),
        "results_released": bool(salon["results_released"]),
        "fees": salon["fees"],
        "threshold": salon["threshold"],
        "country": salon["country"],
        "paypal": salon["paypal"],
        "upi": salon["upi"],
        "participants": p_list,
        "participant_count": len(p_list),
        "discount_unlocked": len(p_list) >= salon["threshold"],
    }
    conn.close()
    return jsonify(result)


@app.route("/api/salons/<int:salon_id>/join", methods=["POST"])
def join_salon(salon_id):
    err = require_admin()
    if err:
        return err
    data = request.json or {}
    name = data.get("name", "").strip()
    status = data.get("status", "Uploaded & Paid").strip()
    payment_method = data.get("payment_method", "UPI / GPay").strip()

    if not name:
        return jsonify({"error": "Participant name is required"}), 400

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT id FROM salons WHERE id = ?;", (salon_id,))
    if not cursor.fetchone():
        conn.close()
        return jsonify({"error": "Salon not found"}), 404

    # Auto-register in members database if not already present and mark active today
    today_iso = date.today().isoformat()
    cursor.execute("INSERT OR IGNORE INTO members (full_name, last_active_date) VALUES (?, ?);", (name, today_iso))
    cursor.execute("UPDATE members SET last_active_date = ? WHERE LOWER(full_name) = LOWER(?);", (today_iso, name))
    cursor.execute("SELECT id FROM members WHERE LOWER(full_name) = LOWER(?);", (name,))
    m_row = cursor.fetchone()
    member_id = m_row["id"] if m_row else None

    cursor.execute("""
    INSERT INTO participants (salon_id, member_id, name, status, payment_method)
    VALUES (?, ?, ?, ?, ?)
    ON CONFLICT(salon_id, name)
    DO UPDATE SET status = excluded.status, payment_method = excluded.payment_method, member_id = COALESCE(participants.member_id, excluded.member_id);
    """, (salon_id, member_id, name, status, payment_method))
    conn.commit()

    cursor.execute("SELECT COUNT(*) FROM participants WHERE salon_id = ?;", (salon_id,))
    new_count = cursor.fetchone()[0]
    conn.close()

    return jsonify({
        "success": True,
        "message": f"{name} saved ({status})!",
        "new_count": new_count
    })


@app.route("/api/salons/<int:salon_id>/import-whatsapp", methods=["POST"])
def import_whatsapp_roster(salon_id):
    """Parse pasted WhatsApp numbered list and upsert all participants without dropping anyone."""
    err = require_admin()
    if err:
        return err
    data = request.json or {}
    raw_text = data.get("raw_text", "")
    if not raw_text.strip():
        return jsonify({"error": "Paste WhatsApp message text first"}), 400

    num_pattern = re.compile(r"^[\u2007\s]*([0-9]+)[\.\)]\s*(.*)$")
    status_pattern = re.compile(r"\s*[\(\[](u\/p|up|u|p|paid|uploaded)[\)\]\*\s]*$", re.IGNORECASE)

    parsed = []
    for line in raw_text.splitlines():
        m = num_pattern.match(line.strip())
        if not m:
            continue
        raw_name = m.group(2).strip()
        if not raw_name:
            continue
        st_m = status_pattern.search(raw_name)
        status = "Interested"
        clean_name = raw_name
        if st_m:
            raw_st = st_m.group(1).lower()
            clean_name = raw_name[:st_m.start()].strip()
            if raw_st in ("u/p", "up"):
                status = "Uploaded & Paid"
            elif raw_st in ("u", "uploaded"):
                status = "Uploaded"
            elif raw_st in ("p", "paid"):
                status = "Paid"
        if clean_name:
            parsed.append((clean_name, status))

    if not parsed:
        return jsonify({"error": "No numbered participant names detected in text"}), 400

    conn = get_db()
    cursor = conn.cursor()
    today_iso = date.today().isoformat()
    for nm, st in parsed:
        cursor.execute("INSERT OR IGNORE INTO members (full_name, last_active_date) VALUES (?, ?);", (nm, today_iso))
        cursor.execute("UPDATE members SET last_active_date = ? WHERE LOWER(full_name) = LOWER(?);", (today_iso, nm))
        cursor.execute("SELECT id FROM members WHERE LOWER(full_name) = LOWER(?);", (nm,))
        m_row = cursor.fetchone()
        member_id = m_row["id"] if m_row else None
        cursor.execute("""
        INSERT INTO participants (salon_id, member_id, name, status)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(salon_id, name)
        DO UPDATE SET status = CASE WHEN excluded.status != 'Interested' THEN excluded.status ELSE participants.status END;
        """, (salon_id, member_id, nm, st))
    conn.commit()
    conn.close()

    return jsonify({"success": True, "imported_count": len(parsed), "message": f"Imported/merged {len(parsed)} photographers from WhatsApp text!"})


@app.route("/api/salons/<int:salon_id>/results", methods=["POST"])
def save_salon_results(salon_id):
    """Save contest results: Best Club win flag + per-participant accepted/awards."""
    err = require_admin()
    if err:
        return err
    data = request.json or {}
    won_best_club = 1 if data.get("won_best_club") else 0
    results_released = 1 if data.get("results_released", True) else 0
    participants = data.get("participants", [])

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT id FROM salons WHERE id = ?;", (salon_id,))
    if not cursor.fetchone():
        conn.close()
        return jsonify({"error": "Salon not found"}), 404

    cursor.execute("""
    UPDATE salons SET won_best_club = ?, results_released = ?, status = ?
    WHERE id = ?;
    """, (won_best_club, results_released, "RESULTS_OUT" if results_released else "OPEN", salon_id))

    for p in participants:
        pid = p.get("id")
        if not pid:
            continue
        cursor.execute("""
        UPDATE participants
        SET status = ?, accepted = ?, awards_count = ?, award_details = ?
        WHERE id = ? AND salon_id = ?;
        """, (
            p.get("status", "Uploaded & Paid"),
            1 if p.get("accepted") else 0,
            int(p.get("awards_count") or 0),
            p.get("award_details", "").strip(),
            pid,
            salon_id,
        ))

    conn.commit()
    conn.close()
    return jsonify({"success": True, "message": "Contest results & distinction points updated!"})


@app.route("/api/salons/<int:salon_id>/celebration-post", methods=["GET"])
def get_celebration_post(salon_id):
    """Generate the WhatsApp Result Celebration post (matching Sadiqur Rahman's format)."""
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM salons WHERE id = ?;", (salon_id,))
    s = cursor.fetchone()
    if not s:
        conn.close()
        return jsonify({"error": "Salon not found"}), 404

    cursor.execute("SELECT * FROM participants WHERE salon_id = ? ORDER BY id ASC;", (salon_id,))
    participants = cursor.fetchall()
    conn.close()

    total_awards = sum(int(p["awards_count"] or 0) for p in participants)
    patronage_str = (s["patronage"] or "").strip()
    lines = [
        "🎉🏆 Time for celebration once again...",
        "",
        f"🏆 We have together won the Best Group Award – {s['name']} | {s['country'] or 'India'}" if s["won_best_club"] else f"🏅 Results Released – {s['name']} | {s['country'] or 'India'}",
    ]
    if patronage_str:
        lines.append(f"🎖️ Patronage: {patronage_str}")
    lines.extend([
        "",
        f"📸 Our {len(participants)} IIG Photographers won {total_awards} individual awards!",
        ""
    ])
    for idx, p in enumerate(participants, 1):
        aw_cnt = int(p["awards_count"] or 0)
        medals = "🏅" * min(aw_cnt, 15) if aw_cnt > 0 else ""
        det = f" ({p['award_details']})" if p["award_details"] else ""
        if aw_cnt > 0:
            lines.append(f"{idx}. {p['name']}: {medals}{det}")
        else:
            lines.append(f"{idx}. {p['name']}" + (" (Accepted)" if p["accepted"] else ""))

    lines.append("\n---\n✨ Tracked in IIG SalonFlow | IIG/p & IIG/s points updated!")
    msg = "\n".join(lines)
    wa_url = f"https://api.whatsapp.com/send?text={urllib.parse.quote(msg)}"
    return jsonify({"message": msg, "whatsapp_url": wa_url})


@app.route("/api/salons/<int:salon_id>/whatsapp-text", methods=["GET"])
def get_whatsapp_text(salon_id):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM salons WHERE id = ?;", (salon_id,))
    s = cursor.fetchone()
    if not s:
        conn.close()
        return jsonify({"error": "Salon not found"}), 404

    cursor.execute("SELECT * FROM participants WHERE salon_id = ? ORDER BY id ASC;", (salon_id,))
    participants = cursor.fetchall()
    conn.close()

    count = len(participants)
    thresh = s["threshold"]
    host = request.host_url.rstrip("/")
    join_url = f"{host}/s/{salon_id}"

    if count >= thresh:
        status_line = f"🎉 Group Discount UNLOCKED! ({count}/{thresh}+ Participants)"
    else:
        status_line = f"⏳ Need {thresh - count} more to unlock {thresh}+ Group Discount! ({count}/{thresh})"

    msg = f"*{s['name']}*\n\n{status_line}\n\n"
    if s["website"]:
        msg += f"🔗 Website: {s['website']}\n"
    msg += f"📅 CLOSING: {s['closing_date']}\n"
    if s["fees"]:
        msg += f"💰 Entry Fee ({thresh}+): {s['fees']}\n"
    if s["paypal"] or s["upi"]:
        msg += f"💳 PayPal: {s['paypal'] or '-'} / GPay: {s['upi'] or '-'}\n"
    msg += f"\n👉 Direct Link: {join_url}\n\nPlease add your name:\n\n"

    for idx, p in enumerate(participants, 1):
        st_tag = " (U/P)" if p["status"] == "Uploaded & Paid" else (" (U)" if p["status"] == "Uploaded" else (" (P)" if p["status"] == "Paid" else ""))
        msg += f"{idx:>2}. {p['name']}{st_tag}\n"

    for j in range(1, 4):
        msg += f"{count + j:>2}.\n"

    msg += "\n---\n✨ Managed via IIG SalonFlow"
    wa_direct_url = f"https://api.whatsapp.com/send?text={urllib.parse.quote(msg)}"
    return jsonify({"message": msg, "whatsapp_url": wa_direct_url, "join_url": join_url})


@app.route("/api/members", methods=["GET"])
def get_members():
    conn = get_db()
    enriched = compute_all_members_summary(conn)
    conn.close()
    return jsonify(enriched)


@app.route("/api/members", methods=["POST"])
def create_member():
    err = require_admin()
    if err:
        return err
    data = request.json or {}
    full_name = data.get("full_name", "").strip()
    if not full_name:
        return jsonify({"error": "Full name is required"}), 400

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
    INSERT INTO members (full_name, country, email, phone_number, portfolio_url, base_iig_p_points, base_iig_s_awards, base_iig_r_salons, opt_out_iigs)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    ON CONFLICT(full_name) DO UPDATE SET
      country = excluded.country,
      email = excluded.email,
      phone_number = excluded.phone_number,
      portfolio_url = excluded.portfolio_url,
      opt_out_iigs = excluded.opt_out_iigs;
    """, (
        full_name,
        data.get("country", "India").strip(),
        data.get("email", "").strip(),
        data.get("phone_number", "").strip(),
        data.get("portfolio_url", "").strip(),
        int(data.get("base_iig_p_points") or 0),
        int(data.get("base_iig_s_awards") or 0),
        int(data.get("base_iig_r_salons") or 0),
        1 if data.get("opt_out_iigs") else 0,
    ))
    conn.commit()
    conn.close()
    return jsonify({"success": True, "message": f"Photographer '{full_name}' saved to Members DB!"}), 201


@app.route("/api/distinctions/overview", methods=["GET"])
def get_distinctions_overview():
    conn = get_db()
    members = compute_all_members_summary(conn)
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM distinction_dispatches ORDER BY updated_at DESC, id DESC;")
    dispatches = [dict(r) for r in cursor.fetchall()]
    conn.close()

    top_p = sorted(members, key=lambda x: x["iig_p_points"], reverse=True)[:20]
    top_s = sorted(members, key=lambda x: x["iig_s_awards"], reverse=True)[:20]
    top_r = sorted([m for m in members if m["iig_r_salons"] > 0], key=lambda x: x["iig_r_salons"], reverse=True)[:20]

    ready_to_award = []
    for m in members:
        if m["iig_p_level"] not in ("None", m["awarded_iig_p_level"]):
            ready_to_award.append({
                "member_id": m["id"],
                "full_name": m["full_name"],
                "series": "IIG/p",
                "earned_level": m["iig_p_level"],
                "awarded_level": m["awarded_iig_p_level"],
                "metric": f"{m['iig_p_points']} pts",
            })
        if m["iig_r_level"] not in ("None", m["awarded_iig_r_level"]):
            ready_to_award.append({
                "member_id": m["id"],
                "full_name": m["full_name"],
                "series": "IIG/r",
                "earned_level": m["iig_r_level"],
                "awarded_level": m["awarded_iig_r_level"],
                "metric": f"{m['iig_r_salons']} chaired",
            })
        if m["iig_s_level"] not in ("None", "Opted Out", m["awarded_iig_s_level"]):
            ready_to_award.append({
                "member_id": m["id"],
                "full_name": m["full_name"],
                "series": "IIG/s",
                "earned_level": m["iig_s_level"],
                "awarded_level": m["awarded_iig_s_level"],
                "metric": f"{m['iig_s_awards']} awards",
            })

    return jsonify({
        "iig_p": top_p,
        "iig_s": top_s,
        "iig_r": top_r,
        "ready_to_award": ready_to_award,
        "dispatches": dispatches,
        "total_members": len(members),
    })


@app.route("/api/salons/<int:salon_id>/export-club-list", methods=["GET"])
def export_club_list(salon_id):
    """One-click CSV export of verified/uploaded participants for Salon Chairmen."""
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM salons WHERE id = ?;", (salon_id,))
    s = cursor.fetchone()
    if not s:
        conn.close()
        return jsonify({"error": "Salon not found"}), 404

    cursor.execute("SELECT * FROM participants WHERE salon_id = ? ORDER BY id ASC;", (salon_id,))
    rows = cursor.fetchall()
    conn.close()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["IIG Club Entry List", s["name"]])
    writer.writerow(["Closing Date", s["closing_date"], "Group Fee", s["fees"] or ""])
    writer.writerow(["Club Name", "India International Group (IIG)", "Total Entrants", len(rows)])
    writer.writerow([])
    writer.writerow(["Sl. No.", "Photographer Name", "Status", "Payment Method", "Accepted", "Awards", "Award Details"])
    for idx, p in enumerate(rows, 1):
        writer.writerow([
            idx,
            p["name"],
            p["status"],
            p["payment_method"] or "",
            "Yes" if p["accepted"] else "No",
            p["awards_count"] or 0,
            p["award_details"] or "",
        ])

    safe_name = re.sub(r"[^a-zA-Z0-9_-]+", "_", s["name"])[:40]
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename=IIG_Club_List_{safe_name}.csv"},
    )


@app.route("/api/passport", methods=["GET"])
def get_passport():
    """Public My IIG Passport search for any photographer."""
    q = (request.args.get("q") or "").strip().lower()
    if not q:
        return jsonify({"matches": []})

    conn = get_db()
    members = compute_all_members_summary(conn)
    matches = [m for m in members if q in m["full_name"].lower()][:15]

    cursor = conn.cursor()
    for m in matches:
        cursor.execute("""
        SELECT series, level_label, dispatch_status, notes
        FROM distinction_dispatches
        WHERE LOWER(member_name) LIKE ?
        ORDER BY id DESC;
        """, (f"%{m['full_name'].lower()}%",))
        m["dispatches"] = [dict(r) for r in cursor.fetchall()]

        cursor.execute("""
        SELECT s.id, s.name, s.closing_date, s.won_best_club, p.status, p.awards_count, p.award_details
        FROM participants p
        JOIN salons s ON p.salon_id = s.id
        WHERE LOWER(p.name) = LOWER(?)
        ORDER BY s.id DESC LIMIT 20;
        """, (m["full_name"],))
        m["contests"] = [dict(r) for r in cursor.fetchall()]
    conn.close()
    return jsonify({"matches": matches})


@app.route("/api/distinctions/award", methods=["POST"])
def award_distinction():
    """Confer a newly earned distinction to an author & queue Pin/eCertificate dispatch."""
    err = require_admin()
    if err:
        return err
    data = request.json or {}
    member_id = data.get("member_id")
    series = data.get("series", "").strip()
    level_label = data.get("level_label", "").strip()

    col_map = {
        "IIG/p": "awarded_iig_p_level",
        "IIG/s": "awarded_iig_s_level",
        "IIG/r": "awarded_iig_r_level",
    }
    if series not in col_map or not member_id or not level_label:
        return jsonify({"error": "Invalid distinction award payload"}), 400

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT full_name FROM members WHERE id = ?;", (member_id,))
    row = cursor.fetchone()
    if not row:
        conn.close()
        return jsonify({"error": "Member not found"}), 404

    member_name = row["full_name"]
    cursor.execute(f"UPDATE members SET {col_map[series]} = ? WHERE id = ?;", (level_label, member_id))
    cursor.execute("""
    INSERT INTO distinction_dispatches (member_name, series, level_label, dispatch_status, notes)
    VALUES (?, ?, ?, 'Pending', 'Newly conferred - Pin & eCertificate pending')
    ON CONFLICT(member_name, series, level_label)
    DO UPDATE SET updated_at = CURRENT_TIMESTAMP;
    """, (member_name, series, level_label))
    conn.commit()
    conn.close()
    return jsonify({"success": True, "message": f"Awarded {level_label} to {member_name} & added to Dispatch Queue!"})


@app.route("/api/distinctions/import-iigp", methods=["POST"])
def import_iigp_csv():
    """Import pasted IIG/p tracker CSV rows (Name,SCORE,...) into members database."""
    err = require_admin()
    if err:
        return err
    data = request.json or {}
    raw_csv = data.get("raw_csv", "")
    if not raw_csv.strip():
        return jsonify({"error": "Paste IIG/p CSV rows first"}), 400

    imported = 0
    conn = get_db()
    cursor = conn.cursor()
    for line in raw_csv.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 2:
            continue
        name = parts[0]
        score_str = parts[1]
        if not name or name.lower() in ("iig photographer", "photographer"):
            continue
        if not score_str.isdigit():
            continue
        score = int(score_str)
        cursor.execute("""
        INSERT INTO members (full_name, base_iig_p_points)
        VALUES (?, ?)
        ON CONFLICT(full_name) DO UPDATE SET base_iig_p_points = MAX(members.base_iig_p_points, excluded.base_iig_p_points);
        """, (name, score))
        imported += 1
    conn.commit()
    conn.close()
    return jsonify({"success": True, "imported_count": imported, "message": f"Imported/updated {imported} photographers from IIG/p tracker!"})


def _normalize_name_tokens(name):
    cleaned = re.sub(r"[.,\-_'/()]+", " ", (name or "").lower())
    honorifics = {"dr", "mr", "mrs", "ms", "prof", "shri", "sri", "smt"}
    tokens = [t for t in cleaned.split() if t and t not in honorifics]
    return tokens, " ".join(tokens)


def _is_initial_match(toks_a, toks_b):
    """True when last names match closely and initials align in order with full tokens."""
    if len(toks_a) < 2 or len(toks_b) < 2:
        return False
    shorter, longer = (toks_a, toks_b) if len(toks_a) <= len(toks_b) else (toks_b, toks_a)
    if SequenceMatcher(None, shorter[-1], longer[-1]).ratio() < 0.85:
        return False
    # Check if at least one token is a 1-letter initial matching the other's token prefix
    has_initial = any(len(t) == 1 for t in shorter[:-1]) or any(len(t) == 1 for t in longer[:-1])
    if not has_initial:
        return False
    i = 0
    for lt in longer[:-1]:
        if i < len(shorter) - 1:
            st = shorter[i]
            if st == lt or (len(st) == 1 and lt.startswith(st)) or (len(lt) == 1 and st.startswith(lt)):
                i += 1
    return i == len(shorter) - 1


def _level_rank(lvl):
    if not lvl or lvl == "None":
        return 0
    m = re.search(r"(\d+)$", lvl)
    return int(m.group(1)) if m else 1


@app.route("/api/members/duplicates", methods=["GET"])
def find_duplicate_members():
    err = require_admin()
    if err:
        return err

    conn = get_db()
    summary = compute_all_members_summary(conn)
    conn.close()

    prepared = []
    buckets = {}
    for m in summary:
        toks, norm = _normalize_name_tokens(m["full_name"])
        if not toks:
            continue
        idx = len(prepared)
        prepared.append((m, toks, norm))
        keys = set()
        if toks[-1]:
            keys.add("L:" + toks[-1][:3])
        if toks[0]:
            keys.add("F:" + toks[0][:3])
        if len(toks) >= 2:
            keys.add("LF:" + toks[-1][0] + ":" + toks[0][0])
        for k in keys:
            buckets.setdefault(k, []).append(idx)

    seen_pairs = set()
    candidates = []
    for idxs in buckets.values():
        if len(idxs) > 120:
            # Skip overly broad buckets to keep scan sub-second
            continue
        for i in range(len(idxs)):
            for j in range(i + 1, len(idxs)):
                ia, ib = idxs[i], idxs[j]
                pair_key = (min(ia, ib), max(ia, ib))
                if pair_key in seen_pairs:
                    continue
                seen_pairs.add(pair_key)
                ma, ta, na = prepared[ia]
                mb, tb, nb = prepared[ib]

                reason = None
                score = 0
                if na == nb:
                    score, reason = 100, "Exact match (case / punctuation / title)"
                elif _is_initial_match(ta, tb):
                    score, reason = 93, "Initials vs full name"
                elif len(ta) >= 2 and len(tb) >= 2 and sorted(ta) == sorted(tb):
                    score, reason = 92, "Same words in different order"
                elif SequenceMatcher(None, ta[-1], tb[-1]).ratio() >= 0.85 and len(ta) != len(tb) and (ta[0] == tb[0] or (len(ta[0]) == 1 and tb[0].startswith(ta[0])) or (len(tb[0]) == 1 and ta[0].startswith(tb[0]))):
                    score, reason = 89, "Middle name added / omitted"
                else:
                    ratio = SequenceMatcher(None, na, nb).ratio()
                    if ratio >= 0.86:
                        score, reason = int(ratio * 100), f"Similar spelling ({score or int(ratio * 100)}%)"

                if score >= 86:
                    candidates.append({
                        "score": score,
                        "reason": reason,
                        "a": ma,
                        "b": mb,
                    })

    candidates.sort(key=lambda c: (-c["score"], c["a"]["full_name"].lower()))
    return jsonify({"duplicates": candidates[:80], "total_found": len(candidates)})


@app.route("/api/members/merge", methods=["POST"])
def merge_members():
    err = require_admin()
    if err:
        return err
    data = request.json or {}
    try:
        primary_id = int(data.get("primary_id"))
        duplicate_id = int(data.get("duplicate_id"))
    except (TypeError, ValueError):
        return jsonify({"error": "Valid primary_id and duplicate_id are required"}), 400

    if primary_id == duplicate_id:
        return jsonify({"error": "Cannot merge a member into themselves"}), 400

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM members WHERE id = ?;", (primary_id,))
    prim = cursor.fetchone()
    cursor.execute("SELECT * FROM members WHERE id = ?;", (duplicate_id,))
    dup = cursor.fetchone()
    if not prim or not dup:
        conn.close()
        return jsonify({"error": "One or both members not found"}), 404

    new_p = int(prim["base_iig_p_points"] or 0) + int(dup["base_iig_p_points"] or 0)
    new_s = int(prim["base_iig_s_awards"] or 0) + int(dup["base_iig_s_awards"] or 0)
    new_r = int(prim["base_iig_r_salons"] or 0) + int(dup["base_iig_r_salons"] or 0)

    best_p = prim["awarded_iig_p_level"] if _level_rank(prim["awarded_iig_p_level"]) >= _level_rank(dup["awarded_iig_p_level"]) else dup["awarded_iig_p_level"]
    best_s = prim["awarded_iig_s_level"] if _level_rank(prim["awarded_iig_s_level"]) >= _level_rank(dup["awarded_iig_s_level"]) else dup["awarded_iig_s_level"]
    best_r = prim["awarded_iig_r_level"] if _level_rank(prim["awarded_iig_r_level"]) >= _level_rank(dup["awarded_iig_r_level"]) else dup["awarded_iig_r_level"]

    opt_out = 1 if (prim["opt_out_iigs"] or dup["opt_out_iigs"]) else 0
    last_active = max(prim["last_active_date"] or "", dup["last_active_date"] or "")
    country = (prim["country"] or "").strip() or (dup["country"] or "").strip()
    phone = (prim["phone_number"] or "").strip() or (dup["phone_number"] or "").strip()
    email = (prim["email"] or "").strip() or (dup["email"] or "").strip()
    portfolio = (prim["portfolio_url"] or "").strip() or (dup["portfolio_url"] or "").strip()

    cursor.execute("""
    UPDATE members
    SET base_iig_p_points = ?, base_iig_s_awards = ?, base_iig_r_salons = ?,
        awarded_iig_p_level = ?, awarded_iig_s_level = ?, awarded_iig_r_level = ?,
        opt_out_iigs = ?, last_active_date = ?, country = ?, phone_number = ?, email = ?, portfolio_url = ?
    WHERE id = ?;
    """, (new_p, new_s, new_r, best_p, best_s, best_r, opt_out, last_active, country, phone, email, portfolio, primary_id))

    # Re-link contest participants safely without violating UNIQUE(salon_id, name)
    cursor.execute("SELECT * FROM participants WHERE member_id = ? OR LOWER(name) = LOWER(?);", (duplicate_id, dup["full_name"]))
    for dp in cursor.fetchall():
        cursor.execute("SELECT * FROM participants WHERE salon_id = ? AND (member_id = ? OR LOWER(name) = LOWER(?));", (dp["salon_id"], primary_id, prim["full_name"]))
        existing = cursor.fetchone()
        if existing:
            merged_acc = 1 if (existing["accepted"] or dp["accepted"]) else 0
            merged_aw = int(existing["awards_count"] or 0) + int(dp["awards_count"] or 0)
            det_parts = [x for x in [existing["award_details"], dp["award_details"]] if x]
            cursor.execute("UPDATE participants SET accepted = ?, awards_count = ?, award_details = ?, member_id = ? WHERE id = ?;",
                           (merged_acc, merged_aw, " + ".join(det_parts), primary_id, existing["id"]))
            cursor.execute("DELETE FROM participants WHERE id = ?;", (dp["id"],))
        else:
            cursor.execute("UPDATE participants SET member_id = ?, name = ? WHERE id = ?;", (primary_id, prim["full_name"], dp["id"]))

    cursor.execute("UPDATE salons SET chairman_name = ? WHERE LOWER(chairman_name) = LOWER(?);", (prim["full_name"], dup["full_name"]))

    cursor.execute("SELECT id, series, level_label FROM distinction_dispatch WHERE LOWER(member_name) = LOWER(?);", (dup["full_name"],))
    for drow in cursor.fetchall():
        cursor.execute("SELECT id FROM distinction_dispatch WHERE LOWER(member_name) = LOWER(?) AND series = ? AND level_label = ?;",
                       (prim["full_name"], drow["series"], drow["level_label"]))
        if cursor.fetchone():
            cursor.execute("DELETE FROM distinction_dispatch WHERE id = ?;", (drow["id"],))
        else:
            cursor.execute("UPDATE distinction_dispatch SET member_name = ? WHERE id = ?;", (prim["full_name"], drow["id"]))

    cursor.execute("DELETE FROM members WHERE id = ?;", (duplicate_id,))
    conn.commit()
    conn.close()

    return jsonify({
        "success": True,
        "message": f"Merged '{dup['full_name']}' into '{prim['full_name']}'!"
    })


@app.route("/api/distinctions/dispatch", methods=["POST"])
def update_dispatch():
    err = require_admin()
    if err:
        return err
    data = request.json or {}
    member_name = data.get("member_name", "").strip()
    series = data.get("series", "IIG/p").strip()
    level_label = data.get("level_label", "").strip()
    dispatch_status = data.get("dispatch_status", "Pending").strip()
    notes = data.get("notes", "").strip()

    if not member_name or not level_label:
        return jsonify({"error": "Member name and level label are required"}), 400

    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
    INSERT INTO distinction_dispatches (member_name, series, level_label, dispatch_status, notes)
    VALUES (?, ?, ?, ?, ?)
    ON CONFLICT(member_name, series, level_label)
    DO UPDATE SET dispatch_status = excluded.dispatch_status, notes = excluded.notes, updated_at = CURRENT_TIMESTAMP;
    """, (member_name, series, level_label, dispatch_status, notes))
    conn.commit()
    conn.close()
    return jsonify({"success": True, "message": f"Updated {member_name} ({level_label}) -> {dispatch_status}"})


@app.route("/favicon.ico")
def favicon():
    return send_from_directory(os.path.join(app.root_path, "static"), "iig-logo.png", mimetype="image/png")


@app.route("/me")
def my_passport_page():
    return render_template_string(HTML_TEMPLATE, focused_salon_id=0, initial_tab="passport")


@app.route("/s/<int:salon_id>")
def salon_deep_link(salon_id):
    return render_template_string(HTML_TEMPLATE, focused_salon_id=salon_id, initial_tab="contests")


@app.route("/")
def index():
    return render_template_string(HTML_TEMPLATE, focused_salon_id=0, initial_tab="contests")


# ====================================================================
# Admin Command Center Frontend UI
# ====================================================================

HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>IIG Salon &amp; Distinction Manager</title>
  <link rel="icon" type="image/png" href="/static/iig-logo.png">
  <link rel="apple-touch-icon" href="/static/iig-logo.png">
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700&family=Fraunces:opsz,wght@9..144,600;9..144,700;9..144,800&family=JetBrains+Mono:wght@400;600&display=swap" rel="stylesheet">
  <style>
    :root {
      --bg-base: #f7f4ef;
      --bg-surface: #ffffff;
      --bg-card: #ffffff;
      --bg-card-hover: #fcfaf7;
      --bg-subtle: #f1ece3;
      --border-color: #e5dfd3;
      --border-highlight: #0f5257;
      --text-main: #1f2937;
      --text-muted: #57534e;
      --primary: #0f5257;
      --primary-hover: #0a3d41;
      --gold: #b45309;
      --gold-bg: #fef3c7;
      --success: #047857;
      --success-bg: #d1fae5;
      --danger: #b91c1c;
      --danger-bg: #fee2e2;
      --purple: #6d28d9;
      --purple-bg: #ede9fe;
      --radius-sm: 10px;
      --radius-md: 14px;
      --radius-lg: 18px;
      --shadow-sm: 0 2px 8px rgba(31, 41, 55, 0.05);
      --shadow-md: 0 8px 24px rgba(31, 41, 55, 0.08);
      --transition: all 0.2s cubic-bezier(0.16, 1, 0.3, 1);
    }
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body {
      background: var(--bg-base); color: var(--text-main);
      font-family: 'DM Sans', -apple-system, BlinkMacSystemFont, sans-serif;
      min-height: 100vh; line-height: 1.55;
    }
    h1, h2, h3, .serif-title {
      font-family: 'Fraunces', Georgia, serif;
      letter-spacing: -0.01em;
    }
    header {
      background: rgba(255, 255, 255, 0.95); backdrop-filter: blur(12px);
      border-bottom: 1px solid var(--border-color);
      position: sticky; top: 0; z-index: 50; padding: 0.9rem 1.5rem;
      box-shadow: var(--shadow-sm);
    }
    .header-container {
      max-width: 1440px; margin: 0 auto;
      display: flex; align-items: center; justify-content: space-between; gap: 1rem; flex-wrap: wrap;
    }
    .brand { display: flex; align-items: center; gap: 0.85rem; text-decoration: none; color: inherit; }
    .brand-logo-img {
      width: 50px; height: 50px; border-radius: 50%;
      object-fit: contain; background: #ffffff; padding: 3px;
      border: 1px solid var(--border-color);
      box-shadow: 0 3px 10px rgba(15, 82, 87, 0.14);
    }
    .nav-tabs {
      display: flex; gap: 6px; background: var(--bg-subtle);
      padding: 5px; border-radius: var(--radius-md); border: 1px solid var(--border-color);
      flex-wrap: wrap;
    }
    .nav-btn {
      background: transparent; border: none; color: var(--text-muted);
      padding: 0.55rem 1.05rem; font-size: 0.86rem; font-weight: 600;
      cursor: pointer; border-radius: var(--radius-sm); transition: var(--transition);
    }
    .nav-btn.active { background: var(--primary); color: #fff; box-shadow: 0 2px 8px rgba(15, 82, 87, 0.2); }
    .nav-btn:hover:not(.active) { color: var(--text-main); background: rgba(255,255,255,0.6); }

    .btn {
      padding: 0.58rem 1rem; font-size: 0.84rem; font-weight: 600;
      border-radius: var(--radius-sm); border: none; cursor: pointer;
      transition: var(--transition); display: inline-flex; align-items: center;
      justify-content: center; gap: 0.4rem; text-decoration: none;
    }
    .btn-primary { background: var(--primary); color: #fff; }
    .btn-primary:hover { background: var(--primary-hover); }
    .btn-success { background: var(--success); color: #fff; }
    .btn-success:hover { background: #065f46; }
    .btn-gold { background: var(--gold-bg); color: var(--gold); border: 1px solid #fcd34d; }
    .btn-gold:hover { background: #fde68a; }
    .btn-secondary { background: var(--bg-surface); color: var(--text-main); border: 1px solid var(--border-color); }
    .btn-secondary:hover { background: var(--bg-subtle); }

    main { max-width: 1440px; margin: 1.5rem auto; padding: 0 1.5rem 3rem; }

    .spotlight-banner {
      background: linear-gradient(135deg, #ffffff 0%, #f0f7f7 100%);
      border: 1px solid #cde0e0; border-radius: var(--radius-lg);
      padding: 1.25rem 1.5rem; margin-bottom: 1.25rem;
      display: flex; align-items: center; justify-content: space-between; gap: 1rem; flex-wrap: wrap;
      box-shadow: var(--shadow-sm);
    }
    .controls-bar { display: flex; justify-content: space-between; align-items: center; gap: 1rem; margin-bottom: 1rem; flex-wrap: wrap; }
    .search-box { flex: 1; max-width: 440px; }
    .search-box input, .form-control {
      width: 100%; background: var(--bg-surface); border: 1px solid var(--border-color);
      border-radius: var(--radius-sm); padding: 0.65rem 0.95rem; color: var(--text-main); font-size: 0.88rem; outline: none;
    }
    .form-control:focus, .search-box input:focus { border-color: var(--primary); box-shadow: 0 0 0 3px rgba(15, 82, 87, 0.1); }

    .filter-pills { display: flex; gap: 0.5rem; flex-wrap: wrap; margin-bottom: 1.25rem; }
    .filter-btn {
      background: var(--bg-surface); border: 1px solid var(--border-color);
      color: var(--text-muted); padding: 0.48rem 0.95rem; border-radius: 999px;
      font-size: 0.82rem; font-weight: 600; cursor: pointer; transition: var(--transition);
    }
    .filter-btn.active { background: var(--primary); color: #fff; border-color: var(--primary); }
    .filter-btn:hover:not(.active) { background: var(--bg-subtle); color: var(--text-main); }

    .salons-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(410px, 1fr)); gap: 1.25rem; }
    .salon-card {
      background: var(--bg-card); border: 1px solid var(--border-color);
      border-radius: var(--radius-lg); padding: 1.35rem;
      display: flex; flex-direction: column; justify-content: space-between;
      box-shadow: var(--shadow-sm); transition: var(--transition);
    }
    .salon-card:hover { border-color: var(--border-highlight); box-shadow: var(--shadow-md); }

    .badge {
      font-size: 0.7rem; font-weight: 700; padding: 0.25rem 0.6rem;
      border-radius: 999px; text-transform: uppercase; letter-spacing: 0.3px;
    }
    .badge-iig { background: var(--gold-bg); color: var(--gold); border: 1px solid #fcd34d; }
    .badge-ext { background: var(--purple-bg); color: var(--purple); border: 1px solid #ddd6fe; }
    .badge-unlocked { background: var(--success-bg); color: var(--success); border: 1px solid #a7f3d0; }
    .badge-pinned { background: var(--danger-bg); color: var(--danger); border: 1px solid #fecaca; }
    .badge-closing { background: #e0f2fe; color: #0369a1; border: 1px solid #bae6fd; }

    .headcount-container {
      background: var(--bg-subtle); padding: 0.85rem; border-radius: var(--radius-md);
      border: 1px solid var(--border-color); margin-bottom: 1rem;
    }
    .progress-bar-bg { height: 8px; background: #e5dfd3; border-radius: 999px; overflow: hidden; margin-top: 0.45rem; }
    .progress-bar-fill { height: 100%; background: linear-gradient(90deg, #0f5257, #059669); border-radius: 999px; }

    .card-actions { display: flex; gap: 0.45rem; flex-wrap: wrap; }

    .panel-card {
      background: var(--bg-card); border: 1px solid var(--border-color);
      border-radius: var(--radius-lg); padding: 1.5rem; margin-bottom: 1.25rem;
      box-shadow: var(--shadow-sm);
    }
    table { width: 100%; border-collapse: collapse; font-size: 0.85rem; }
    th, td { padding: 0.78rem 0.9rem; text-align: left; border-bottom: 1px solid var(--border-color); }
    th { background: var(--bg-subtle); color: var(--text-muted); font-size: 0.72rem; text-transform: uppercase; letter-spacing: 0.6px; font-weight: 700; }
    tr:hover td { background: #fcfaf7; }

    .focused-card {
      max-width: 780px; margin: 0 auto; background: var(--bg-card);
      border: 1px solid var(--border-highlight); border-radius: var(--radius-lg); padding: 1.85rem;
      box-shadow: var(--shadow-md);
    }
    .roster-list { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: 0.5rem; margin: 1rem 0; }
    .roster-item {
      background: var(--bg-subtle); border: 1px solid var(--border-color);
      border-radius: 8px; padding: 0.45rem 0.75rem; font-size: 0.82rem;
      display: flex; justify-content: space-between; align-items: center;
    }

    .modal-backdrop {
      position: fixed; inset: 0; background: rgba(31, 41, 55, 0.55); backdrop-filter: blur(4px);
      display: none; align-items: center; justify-content: center; z-index: 100; padding: 1.25rem;
    }
    .modal-box {
      background: var(--bg-surface); border: 1px solid var(--border-color);
      border-radius: var(--radius-lg); width: 100%; max-width: 560px; padding: 1.6rem;
      max-height: 90vh; overflow-y: auto; box-shadow: var(--shadow-md);
    }
    .form-group { margin-bottom: 0.95rem; }
    .form-group label { display: block; font-size: 0.82rem; font-weight: 600; margin-bottom: 0.3rem; color: var(--text-muted); }

    .toast {
      position: fixed; bottom: 1.5rem; right: 1.5rem; background: #1f2937; color: #ffffff;
      padding: 0.85rem 1.35rem; border-radius: var(--radius-md);
      display: none; align-items: center; gap: 0.5rem; z-index: 200; font-weight: 600; font-size: 0.86rem;
      box-shadow: var(--shadow-md);
    }
    .grid-3 { display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); gap: 1.25rem; }

    /* Role-Based Admin Controls */
    .admin-only { display: none !important; }
    body.is-admin .admin-only { display: inline-flex !important; }
    body.is-admin div.admin-only { display: flex !important; }
    body.is-admin tr.admin-only { display: table-row !important; }

    /* Mobile Bottom Nav (Hidden on Desktop) */
    .mobile-bottom-nav {
      display: none;
      position: fixed; bottom: 0; left: 0; right: 0; z-index: 90;
      background: rgba(255, 255, 255, 0.98); backdrop-filter: blur(12px);
      border-top: 1px solid var(--border-color);
      box-shadow: 0 -4px 16px rgba(31, 41, 55, 0.08);
      padding: 0.35rem 0.25rem;
      justify-content: space-around; align-items: center;
    }
    .mobile-nav-btn {
      background: transparent; border: none; color: var(--text-muted);
      font-size: 0.68rem; font-weight: 600; cursor: pointer;
      display: flex; flex-direction: column; align-items: center; gap: 2px;
      padding: 0.35rem 0.5rem; border-radius: 10px; min-width: 58px; min-height: 46px;
    }
    .mobile-nav-btn span.ico { font-size: 1.15rem; }
    .mobile-nav-btn.active { color: var(--primary); background: #f0f7f7; font-weight: 700; }

    .modal-grid-2 { display: grid; grid-template-columns: 1fr 1fr; gap: 0.7rem; }
    @media (max-width: 768px) {
      .modal-grid-2 { grid-template-columns: 1fr; }
      .modal-box { max-height: 90vh; overflow-y: auto; padding: 1.15rem; }
      header { padding: 0.65rem 1rem; }
      .nav-tabs { display: none; }
      .mobile-bottom-nav { display: flex; }
      main { padding: 0 0.85rem 5.5rem 0.85rem; margin: 1rem auto; }
      .salons-grid { grid-template-columns: 1fr; }
      .grid-3 { grid-template-columns: 1fr; }
      .btn { min-height: 44px; padding: 0.6rem 0.9rem; font-size: 0.84rem; }
      .filter-btn { min-height: 38px; padding: 0.45rem 0.8rem; }
      .panel-card { padding: 1rem; }
      .spotlight-banner { padding: 1rem; }
      .toast { bottom: 5rem; right: 1rem; left: 1rem; }

      /* Responsive Card-Stack Tables */
      table.mobile-cards thead { display: none; }
      table.mobile-cards, table.mobile-cards tbody, table.mobile-cards tr, table.mobile-cards td {
        display: block; width: 100%;
      }
      table.mobile-cards tr {
        background: var(--bg-subtle); border: 1px solid var(--border-color);
        border-radius: 12px; padding: 0.75rem; margin-bottom: 0.75rem;
      }
      table.mobile-cards td {
        display: flex; justify-content: space-between; align-items: center;
        padding: 0.35rem 0; border-bottom: 1px solid rgba(0,0,0,0.05); text-align: right; gap: 0.5rem;
      }
      table.mobile-cards td:last-child { border-bottom: none; }
      table.mobile-cards td::before {
        content: attr(data-label); font-weight: 700; font-size: 0.74rem;
        color: var(--text-muted); text-transform: uppercase; text-align: left;
      }
    }
  </style>
</head>
<body>

  <header>
    <div class="header-container">
      <a href="/" class="brand">
        <img src="/static/iig-logo.png" alt="IIG Logo" class="brand-logo-img">
        <div>
          <div class="serif-title" style="font-size: 1.15rem; font-weight: 700; color: var(--primary);">India International Group</div>
          <div style="font-size: 0.75rem; color: var(--text-muted);">Admin Helper · Contests, Photographers &amp; Distinctions</div>
        </div>
      </a>

      <div class="nav-tabs" id="mainNav">
        <button class="nav-btn active" onclick="switchTab('contests', this)">📸 Active Contests</button>
        <button class="nav-btn" onclick="switchTab('results', this)">🏅 Contest Results</button>
        <button class="nav-btn" onclick="switchTab('members', this)">👥 Photographers</button>
        <button class="nav-btn" onclick="switchTab('distinctions', this)">🎖️ Distinctions</button>
        <button class="nav-btn" onclick="switchTab('passport', this)">🪪 My Passport</button>
      </div>

      <div style="display: flex; gap: 0.45rem; flex-wrap: wrap; align-items: center;">
        <button class="btn btn-primary admin-only" onclick="openNewSalonModal()">➕ Contest</button>
        <button class="btn btn-secondary admin-only" onclick="openNewMemberModal()">➕ Member</button>
        <button class="btn btn-gold" id="adminAuthBtn" onclick="toggleAdminAuth()">🔐 Admin Login</button>
      </div>
    </div>
  </header>

  <main>
    <div id="focusedView" style="display: none;"></div>

    <!-- TAB 1: CONTESTS & WHATSAPP -->
    <section id="tab-contests">
      <div class="spotlight-banner">
        <div>
          <div style="font-size: 0.98rem; font-weight: 700;">🔥 Admin Contests Hub (IIG Patronaged + Group Discount Contests)</div>
          <div style="font-size: 0.8rem; color: var(--text-muted);">
            Paste WhatsApp lists into any contest to save every participant without missing a record, or push announcements back to WhatsApp.
          </div>
        </div>
        <div id="statsPill" style="font-size: 0.82rem; font-weight: 700;">Loading...</div>
      </div>

      <div class="controls-bar">
        <div class="search-box">
          <input type="text" id="searchInput" placeholder="Search contest, chairman, country, or fee..." oninput="renderSalons()">
        </div>
      </div>

      <div class="filter-pills">
        <button class="filter-btn active" onclick="setFilter('active', this)">🔥 Active Now</button>
        <button class="filter-btn" onclick="setFilter('iig', this)">🎖️ IIG Patronaged</button>
        <button class="filter-btn" onclick="setFilter('external', this)">🏷️ Non-IIG Group Discount</button>
        <button class="filter-btn" onclick="setFilter('results', this)">✅ Results Released</button>
        <button class="filter-btn" onclick="setFilter('all', this)">📁 All Contests</button>
      </div>

      <div class="salons-grid" id="salonsGrid"></div>
    </section>

    <!-- TAB 2: RESULTS & AWARDS UPDATER -->
    <section id="tab-results" style="display: none;">
      <div class="panel-card">
        <div style="display: flex; justify-content: space-between; align-items: center; gap: 1rem; flex-wrap: wrap; margin-bottom: 1rem;">
          <div>
            <h2 style="font-size: 1.2rem; font-weight: 800;">🏅 Contest Results &amp; Awards Recorder</h2>
            <p style="font-size: 0.82rem; color: var(--text-muted);">
              Select a contest, mark if IIG won Best Club (+1 IIG/p to all participants), record individual awards (feeds IIG/s), and generate the WhatsApp celebration post.
            </p>
          </div>
          <div style="min-width: 320px;">
            <select id="resultsSalonSelect" class="form-control" onchange="loadSalonResultsEditor()"></select>
          </div>
        </div>

        <div id="resultsEditorBody"></div>
      </div>
    </section>

    <!-- TAB 3: PHOTOGRAPHERS MEMBER DIRECTORY -->
    <section id="tab-members" style="display: none;">
      <div class="panel-card">
        <div style="display: flex; justify-content: space-between; align-items: center; gap: 1rem; flex-wrap: wrap; margin-bottom: 1rem;">
          <div>
            <h2 style="font-size: 1.35rem; font-weight: 700;">👥 All Photographers Directory</h2>
            <p style="font-size: 0.85rem; color: var(--text-muted);">
              Includes every photographer from both <strong>IIG/p</strong> and <strong>IIG/s</strong> Excel sheets, showing their latest earned &amp; awarded distinctions.
            </p>
          </div>
          <div style="display:flex;gap:0.5rem;align-items:center;flex-wrap:wrap;">
            <button class="btn btn-gold admin-only" onclick="openDuplicatesModal()">🔀 Find &amp; Merge Duplicates</button>
            <div class="search-box" style="max-width: 340px;">
              <input type="text" id="memberSearchInput" placeholder="Type a photographer's name..." oninput="renderMembersTable()">
            </div>
          </div>
        </div>

        <div class="filter-pills" style="margin-bottom: 0.85rem;">
          <button class="filter-btn active" onclick="setMemberFilter('all', this)">All Photographers</button>
          <button class="filter-btn" onclick="setMemberFilter('has_distinction', this)">🎖️ Has Distinction</button>
          <button class="filter-btn" onclick="setMemberFilter('upgrade', this)">🎉 Ready for Upgrade</button>
          <button class="filter-btn" onclick="setMemberFilter('inactive_90', this)">⏰ Inactive &gt; 90 Days</button>
          <button class="filter-btn" onclick="setMemberFilter('opted_out', this)">Opted Out of IIG/s (X)</button>
          <span id="memberCountBadge" style="margin-left:auto;font-size:0.8rem;color:var(--text-muted);font-weight:600;align-self:center;"></span>
        </div>

        <div style="overflow-x: auto;">
          <table class="mobile-cards">
            <thead>
              <tr>
                <th>Photographer</th>
                <th>IIG/p (Club Wins)</th>
                <th>IIG/s (Individual Awards)</th>
                <th>IIG/r (Chairman)</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody id="membersTableBody"></tbody>
          </table>
        </div>
      </div>
    </section>

    <!-- TAB 4: DISTINCTIONS & DISPATCH QUEUE -->
    <section id="tab-distinctions" style="display: none;">
      <div class="filter-pills" id="distSubNav" style="margin-bottom: 1rem;">
        <button class="filter-btn active" onclick="switchDistSubTab('ready', this)" id="distTabBtnReady">🎉 Ready to Award</button>
        <button class="filter-btn" onclick="switchDistSubTab('leaderboards', this)">🏆 Leaderboards (p / r / s)</button>
        <button class="filter-btn" onclick="switchDistSubTab('dispatch', this)" id="distTabBtnDispatch">📦 Pin &amp; Certificate Dispatch</button>
      </div>

      <div id="dist-sub-ready">
        <div class="panel-card" style="border-color: #fcd34d;">
          <div style="display: flex; justify-content: space-between; align-items: center; gap: 1rem; flex-wrap: wrap; margin-bottom: 0.85rem;">
            <div>
              <h3 style="font-size: 1.2rem; font-weight: 700; color: var(--gold);">🎉 Ready to Award New Distinctions</h3>
              <p style="font-size: 0.84rem; color: var(--text-muted);">
                Photographers whose earned level (<strong>IIG/p</strong>, <strong>IIG/r</strong>, or <strong>IIG/s</strong>) is higher than their last awarded distinction. Click <strong>Award</strong> to confer it and queue their Pin &amp; eCertificate.
              </p>
            </div>
            <div style="display: flex; gap: 0.5rem; flex-wrap: wrap;">
              <button class="btn btn-primary admin-only" onclick="openImportIigpModal()">📥 Import IIG/p Spreadsheet</button>
              <button class="btn btn-success admin-only" onclick="copyNewDistinctionsWA()"><svg viewBox="0 0 24 24" width="15" height="15" fill="currentColor" style="flex-shrink:0;"><path d="M12.04 2C6.58 2 2.13 6.45 2.13 11.91c0 1.75.46 3.45 1.32 4.95L2 22l5.25-1.38c1.45.79 3.08 1.21 4.79 1.21 5.46 0 9.91-4.45 9.91-9.91C21.95 6.45 17.5 2 12.04 2zm5.82 14.01c-.25.7-1.44 1.34-2.01 1.41-.51.07-1.15.1-1.85-.12-.43-.14-.98-.32-1.69-.63-2.98-1.29-4.92-4.29-5.07-4.49-.15-.2-1.21-1.61-1.21-3.07 0-1.46.77-2.18 1.04-2.48.27-.3.59-.38.79-.38.2 0 .4 0 .57.01.18.01.43-.07.67.51.25.6.85 2.07.92 2.22.07.15.12.33.02.53-.1.2-.15.33-.3.5-.15.17-.31.38-.45.51-.15.15-.3.31-.13.61.17.3.76 1.25 1.63 2.03 1.12 1 2.06 1.31 2.36 1.46.3.15.47.12.65-.08.18-.2.74-.86.94-1.16.2-.3.4-.25.67-.15.27.1 1.72.81 2.01.96.3.15.5.22.57.35.07.13.07.75-.18 1.45z"/></svg> Congratulation WA Post</button>
            </div>
          </div>
          <div style="overflow-x: auto;">
            <table>
              <thead>
                <tr>
                  <th>Photographer</th>
                  <th>Series</th>
                  <th>Last Awarded</th>
                  <th>Newly Earned</th>
                  <th>Progress</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody id="readyToAwardBody"></tbody>
            </table>
          </div>
        </div>
      </div>

      <div id="dist-sub-leaderboards" style="display: none;">
        <div class="grid-3">
          <div class="panel-card">
            <h3 style="font-size: 1.05rem; font-weight: 700; color: var(--gold); margin-bottom: 0.4rem;">🎖️ IIG/p Series (Free · Best Club Wins)</h3>
            <p style="font-size: 0.78rem; color: var(--text-muted); margin-bottom: 0.85rem;">1 pt per Best Club win. 10–100 pts (+10 per level to IIG/p10), then +50 pts per level (IIG/p15, IIG/p20...).</p>
            <div id="distListP"></div>
          </div>
          <div class="panel-card">
            <h3 style="font-size: 1.05rem; font-weight: 700; color: #0369a1; margin-bottom: 0.4rem;">🏛️ IIG/r Series (Free · Chairmen)</h3>
            <p style="font-size: 0.78rem; color: var(--text-muted); margin-bottom: 0.85rem;">IIG/r1 at 10 IIG-recognized salons chaired, IIG/r2 at 20, +10 per subsequent level.</p>
            <div id="distListR"></div>
          </div>
          <div class="panel-card">
            <h3 style="font-size: 1.05rem; font-weight: 700; color: var(--success); margin-bottom: 0.4rem;">🌟 IIG/s Series ($70 / ₹3500 · Awards)</h3>
            <p style="font-size: 0.78rem; color: var(--text-muted); margin-bottom: 0.85rem;">10 individual awards in IIG-recognized salons = IIG/s, +10 per level (IIG/s2, IIG/s3...).</p>
            <div id="distListS"></div>
          </div>
        </div>
      </div>

      <div id="dist-sub-dispatch" style="display: none;">
        <div class="panel-card">
          <h3 style="font-size: 1.15rem; font-weight: 700; margin-bottom: 0.75rem;">📦 Pin &amp; eCertificate Dispatch Tracker</h3>
          <div style="overflow-x: auto;">
            <table class="mobile-cards">
              <thead>
                <tr>
                  <th>Photographer</th>
                  <th>Series</th>
                  <th>Level Earned</th>
                  <th>Dispatch Status</th>
                  <th>Notes</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody id="dispatchTableBody"></tbody>
            </table>
          </div>
        </div>
      </div>
    </section>

    <!-- TAB 5: MY IIG PASSPORT (/me) -->
    <section id="tab-passport" style="display: none;">
      <div class="panel-card" style="max-width: 820px; margin: 0 auto;">
        <h2 style="font-size: 1.45rem; font-weight: 700; margin-bottom: 0.35rem; color: var(--primary);">🪪 My IIG Passport</h2>
        <p style="font-size: 0.88rem; color: var(--text-muted); margin-bottom: 1.1rem;">
          Type your name to view your live <strong>IIG/p</strong>, <strong>IIG/s</strong>, and <strong>IIG/r</strong> distinction progress, Pin &amp; eCertificate parcel status, and recent contests.
        </p>
        <div style="display: flex; gap: 0.5rem; margin-bottom: 1.25rem; flex-wrap: wrap;">
          <input type="text" id="passportSearchInput" class="form-control" style="flex: 1; min-width: 220px;" placeholder="Start typing your full name (e.g. Gottfried Catania, Manasi Roy)..." oninput="debouncedPassportSearch()" onkeydown="if(event.key==='Enter') searchPassport()">
          <button class="btn btn-primary" onclick="searchPassport()">🔍 Look Up</button>
        </div>
        <div id="passportResults"></div>
      </div>
    </section>
  </main>

  <!-- Mobile Bottom Navigation -->
  <nav class="mobile-bottom-nav" id="mobileNav">
    <button class="mobile-nav-btn active" onclick="switchTab('contests', this, 'contests')"><span class="ico">📸</span><span>Contests</span></button>
    <button class="mobile-nav-btn" onclick="switchTab('results', this, 'results')"><span class="ico">🏅</span><span>Results</span></button>
    <button class="mobile-nav-btn" onclick="switchTab('members', this, 'members')"><span class="ico">👥</span><span>People</span></button>
    <button class="mobile-nav-btn" onclick="switchTab('distinctions', this, 'distinctions')"><span class="ico">🎖️</span><span>Awards</span></button>
    <button class="mobile-nav-btn" onclick="switchTab('passport', this, 'passport')"><span class="ico">🪪</span><span>Passport</span></button>
  </nav>

  <!-- Join / Add Participant Modal -->
  <div class="modal-backdrop" id="joinModal">
    <div class="modal-box">
      <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 1rem;">
        <h3 id="modalSalonTitle" style="font-size: 1.1rem; font-weight: 700;">Add / Update Participant</h3>
        <button onclick="closeModal('joinModal')" style="background:none;border:none;color:#94a3b8;font-size:1.2rem;cursor:pointer;">✕</button>
      </div>
      <div class="form-group">
        <label>Photographer Full Name:</label>
        <input type="text" id="joinName" class="form-control" placeholder="e.g. Chamara Ranathunga">
      </div>
      <div class="form-group">
        <label>Participation / Payment Status:</label>
        <select id="joinStatus" class="form-control">
          <option value="Uploaded & Paid">Uploaded &amp; Paid (U/P)</option>
          <option value="Uploaded">Uploaded Only (U)</option>
          <option value="Paid">Paid Only (P)</option>
          <option value="Interested">Interested (Name Added)</option>
        </select>
      </div>
      <div style="display: flex; gap: 0.7rem;">
        <button class="btn btn-primary" onclick="submitJoin()">Save Participant</button>
        <button class="btn btn-secondary" onclick="closeModal('joinModal')">Cancel</button>
      </div>
    </div>
  </div>

  <!-- Import WhatsApp List Modal -->
  <div class="modal-backdrop" id="importModal">
    <div class="modal-box" style="max-width: 600px;">
      <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.75rem;">
        <h3 id="importModalTitle" style="font-size: 1.1rem; font-weight: 700;">📥 Import WhatsApp Roster</h3>
        <button onclick="closeModal('importModal')" style="background:none;border:none;color:#94a3b8;font-size:1.2rem;cursor:pointer;">✕</button>
      </div>
      <p style="font-size: 0.8rem; color: var(--text-muted); margin-bottom: 0.85rem;">
        Paste the numbered list from the WhatsApp group (e.g. <code>1. Sitanath Paul (U/P)*</code>). Existing names are preserved and new names are added to the Members DB automatically.
      </p>
      <div class="form-group">
        <textarea id="importRawText" class="form-control" style="height: 200px; font-family: 'JetBrains Mono', monospace; font-size: 0.78rem;"></textarea>
      </div>
      <div style="display: flex; gap: 0.7rem;">
        <button class="btn btn-primary" onclick="submitWhatsAppImport()">Import &amp; Merge Roster</button>
        <button class="btn btn-secondary" onclick="closeModal('importModal')">Cancel</button>
      </div>
    </div>
  </div>

  <!-- WhatsApp Push Modal -->
  <div class="modal-backdrop" id="whatsappModal">
    <div class="modal-box" style="max-width: 600px;">
      <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.75rem;">
        <h3 style="font-size: 1.1rem; font-weight: 700;">🚀 Push to WhatsApp</h3>
        <button onclick="closeModal('whatsappModal')" style="background:none;border:none;color:#94a3b8;font-size:1.2rem;cursor:pointer;">✕</button>
      </div>
      <div class="form-group">
        <textarea id="whatsappMessageText" class="form-control" style="height: 240px; font-family: 'JetBrains Mono', monospace; font-size: 0.78rem;"></textarea>
      </div>
      <div style="display: flex; gap: 0.7rem;">
        <a id="waDirectBtn" href="#" target="_blank" class="btn btn-success" style="flex: 1;">🟢 Direct Send via WhatsApp</a>
        <button class="btn btn-secondary" onclick="copyWhatsAppModalText()">📋 Copy Text</button>
      </div>
    </div>
  </div>

  <!-- Add New Contest Modal -->
  <div class="modal-backdrop" id="newSalonModal">
    <div class="modal-box">
      <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 1rem;">
        <h3 style="font-size: 1.1rem; font-weight: 700;">➕ Add Contest (IIG or Club Discount)</h3>
        <button onclick="closeModal('newSalonModal')" style="background:none;border:none;color:#94a3b8;font-size:1.2rem;cursor:pointer;">✕</button>
      </div>
      <div class="form-group">
        <label>Contest Name:</label>
        <input type="text" id="newSalonName" class="form-control" placeholder="e.g. Uttar Purv International-2026">
      </div>
      <div class="form-group">
        <label>Website URL:</label>
        <input type="url" id="newSalonUrl" class="form-control" placeholder="https://...">
      </div>
      <div class="modal-grid-2">
        <div class="form-group">
          <label>Closing Date (Calendar):</label>
          <input type="date" id="newSalonClosing" class="form-control" style="min-height:44px;">
          <div style="display:flex;gap:0.35rem;margin-top:0.35rem;flex-wrap:wrap;">
            <button type="button" class="btn btn-secondary" style="padding:0.2rem 0.5rem;font-size:0.72rem;min-height:28px;" onclick="setClosingOffset(7)">+7d</button>
            <button type="button" class="btn btn-secondary" style="padding:0.2rem 0.5rem;font-size:0.72rem;min-height:28px;" onclick="setClosingOffset(14)">+14d</button>
            <button type="button" class="btn btn-secondary" style="padding:0.2rem 0.5rem;font-size:0.72rem;min-height:28px;" onclick="setClosingOffset(30)">+30d</button>
          </div>
        </div>
        <div class="form-group">
          <label>Discount Threshold:</label>
          <input type="number" id="newSalonThreshold" class="form-control" value="20">
        </div>
      </div>
      <div class="modal-grid-2">
        <div class="form-group">
          <label>Entry Fee:</label>
          <input type="text" id="newSalonFees" class="form-control" placeholder="USD 9 or INR 600">
        </div>
        <div class="form-group">
          <label>Patronage:</label>
          <input type="text" id="newSalonPatronage" class="form-control" value="PSA / IIG">
        </div>
      </div>
      <div class="modal-grid-2">
        <div class="form-group">
          <label>PayPal Email:</label>
          <input type="email" id="newSalonPaypal" class="form-control" placeholder="e.g. email@threedots.in">
        </div>
        <div class="form-group">
          <label>GPay / UPI / Other Payment:</label>
          <input type="text" id="newSalonUpi" class="form-control" placeholder="e.g. GPay: 8801166930 / Bank">
        </div>
      </div>
      <div class="form-group">
        <label>Salon Chairman (for IIG/r tracking):</label>
        <input type="text" id="newSalonChairman" class="form-control" placeholder="e.g. Narendu Ghosh">
      </div>
      <div class="form-group" style="display:flex;align-items:center;gap:0.5rem;">
        <input type="checkbox" id="newSalonIsIig" checked style="width:16px;height:16px;">
        <label for="newSalonIsIig" style="margin:0;color:var(--text-main);cursor:pointer;">🎖️ Has IIG Patronage / Recognition (counts for IIG/s &amp; IIG/r)</label>
      </div>
      <div class="form-group" style="display:flex;align-items:center;gap:0.5rem;">
        <input type="checkbox" id="newSalonPinned" checked style="width:16px;height:16px;">
        <label for="newSalonPinned" style="margin:0;color:var(--text-main);cursor:pointer;">🔥 Pin in Active WhatsApp Spotlight</label>
      </div>
      <div style="display: flex; gap: 0.7rem; margin-top: 1rem;">
        <button class="btn btn-primary" onclick="submitNewSalon()">Save Contest</button>
        <button class="btn btn-secondary" onclick="closeModal('newSalonModal')">Cancel</button>
      </div>
    </div>
  </div>

  <!-- Add New Member Modal -->
  <div class="modal-backdrop" id="newMemberModal">
    <div class="modal-box">
      <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 1rem;">
        <h3 style="font-size: 1.1rem; font-weight: 700;">👤 Add Photographer to Members DB</h3>
        <button onclick="closeModal('newMemberModal')" style="background:none;border:none;color:#94a3b8;font-size:1.2rem;cursor:pointer;">✕</button>
      </div>
      <div class="form-group">
        <label>Full Name:</label>
        <input type="text" id="newMemName" class="form-control" placeholder="Full Name">
      </div>
      <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 0.7rem;">
        <div class="form-group">
          <label>Country:</label>
          <input type="text" id="newMemCountry" class="form-control" value="India">
        </div>
        <div class="form-group">
          <label>WhatsApp / Phone:</label>
          <input type="text" id="newMemPhone" class="form-control" placeholder="+91...">
        </div>
      </div>
      <div style="display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 0.7rem;">
        <div class="form-group">
          <label>Base IIG/p Pts:</label>
          <input type="number" id="newMemP" class="form-control" value="0">
        </div>
        <div class="form-group">
          <label>Base IIG/s Awards:</label>
          <input type="number" id="newMemS" class="form-control" value="0">
        </div>
        <div class="form-group">
          <label>Base IIG/r Salons:</label>
          <input type="number" id="newMemR" class="form-control" value="0">
        </div>
      </div>
      <div class="form-group" style="display:flex;align-items:center;gap:0.5rem;">
        <input type="checkbox" id="newMemOptOut" style="width:16px;height:16px;">
        <label for="newMemOptOut" style="margin:0;color:var(--text-main);cursor:pointer;">Opted out of IIG/s ("X" mark)</label>
      </div>
      <div style="display: flex; gap: 0.7rem;">
        <button class="btn btn-primary" onclick="submitNewMember()">Save Member</button>
        <button class="btn btn-secondary" onclick="closeModal('newMemberModal')">Cancel</button>
      </div>
    </div>
  </div>

  <!-- Import IIG/p CSV Modal -->
  <div class="modal-backdrop" id="importIigpModal">
    <div class="modal-box" style="max-width: 620px;">
      <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.75rem;">
        <h3 style="font-size: 1.1rem; font-weight: 700;">📥 Import IIG/p Tracker CSV</h3>
        <button onclick="closeModal('importIigpModal')" style="background:none;border:none;color:#94a3b8;font-size:1.2rem;cursor:pointer;">✕</button>
      </div>
      <p style="font-size: 0.8rem; color: var(--text-muted); margin-bottom: 0.85rem;">
        Paste rows from your IIG/p Google Sheet / Excel (format: <code>Photographer Name,SCORE,✓,...</code>). It updates scores and automatically detects everyone eligible for a new <strong>IIG/p</strong> distinction.
      </p>
      <div class="form-group">
        <textarea id="importIigpCsvText" class="form-control" style="height: 200px; font-family: 'JetBrains Mono', monospace; font-size: 0.78rem;"></textarea>
      </div>
      <div style="display: flex; gap: 0.7rem;">
        <button class="btn btn-primary" onclick="submitImportIigp()">Import &amp; Recalculate</button>
        <button class="btn btn-secondary" onclick="closeModal('importIigpModal')">Cancel</button>
      </div>
    </div>
  </div>

  <!-- Admin Login Modal -->
  <div class="modal-backdrop" id="adminLoginModal">
    <div class="modal-box" style="max-width: 400px;">
      <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.85rem;">
        <h3 style="font-size: 1.15rem; font-weight: 700;">🔐 IIG Admin Login</h3>
        <button onclick="closeModal('adminLoginModal')" style="background:none;border:none;color:#94a3b8;font-size:1.2rem;cursor:pointer;">✕</button>
      </div>
      <p style="font-size: 0.82rem; color: var(--text-muted); margin-bottom: 1rem;">
        Enter the Admin PIN to unlock editing contests, saving results, awarding distinctions, and exporting club lists.<br>
        <span style="font-size: 0.75rem; color: var(--primary);">(Preview PIN: <strong>2026</strong>)</span>
      </p>
      <div class="form-group">
        <label>Admin PIN:</label>
        <input type="password" id="adminPinInput" class="form-control" placeholder="Enter PIN..." onkeydown="if(event.key==='Enter') submitAdminLogin()">
      </div>
      <div style="display: flex; gap: 0.7rem;">
        <button class="btn btn-primary" onclick="submitAdminLogin()">Unlock Admin Mode</button>
        <button class="btn btn-secondary" onclick="closeModal('adminLoginModal')">Cancel</button>
      </div>
    </div>
  </div>

  <!-- Find & Merge Duplicate Photographers Modal (Admin Only) -->
  <div class="modal-backdrop" id="duplicatesModal">
    <div class="modal-box" style="max-width: 820px; max-height: 90vh; overflow-y: auto;">
      <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 0.75rem;">
        <h3 style="font-size: 1.15rem; font-weight: 700;">🔀 Find &amp; Merge Duplicate Photographers</h3>
        <button onclick="closeModal('duplicatesModal')" style="background:none;border:none;color:#94a3b8;font-size:1.2rem;cursor:pointer;">✕</button>
      </div>
      <p style="font-size: 0.82rem; color: var(--text-muted); margin-bottom: 1rem;">
        Nothing is merged automatically. Review suggested matches (typos, initials vs. full names, middle names) and confirm which record to keep.
      </p>

      <div style="background: var(--bg-surface); border: 1px solid var(--border-color); border-radius: 12px; padding: 0.9rem; margin-bottom: 1rem;">
        <div style="font-size: 0.8rem; font-weight: 700; margin-bottom: 0.5rem;">Manual Merge (Pick Any Two Photographers)</div>
        <div class="modal-grid-2">
          <div class="form-group" style="margin-bottom:0;">
            <label>Keep Primary (Target):</label>
            <input type="text" id="manualPrimarySearch" class="form-control" list="membersDatalist" placeholder="Type name to keep...">
          </div>
          <div class="form-group" style="margin-bottom:0;">
            <label>Merge &amp; Remove (Duplicate):</label>
            <input type="text" id="manualDupSearch" class="form-control" list="membersDatalist" placeholder="Type duplicate name...">
          </div>
        </div>
        <datalist id="membersDatalist"></datalist>
        <div style="margin-top: 0.65rem;">
          <button class="btn btn-primary" onclick="runManualMerge()">🔀 Merge Selected Pair</button>
        </div>
      </div>

      <div id="duplicatesList"></div>
    </div>
  </div>

  <div class="toast" id="toast"><span>✅</span><span id="toastMsg">Saved!</span></div>

  <script>
    const FOCUSED_SALON_ID = {{ focused_salon_id }};
    const INITIAL_TAB = "{{ initial_tab | default('contests') }}";
    let allSalons = [];
    let allMembers = [];
    let currentSalonId = null;
    let currentFilter = 'active';
    let currentResultsSalon = null;
    let adminPin = sessionStorage.getItem('iig_admin_pin') || '';
    const WA_ICON = '<svg viewBox="0 0 24 24" width="15" height="15" fill="currentColor" style="flex-shrink:0;"><path d="M12.04 2C6.58 2 2.13 6.45 2.13 11.91c0 1.75.46 3.45 1.32 4.95L2 22l5.25-1.38c1.45.79 3.08 1.21 4.79 1.21 5.46 0 9.91-4.45 9.91-9.91C21.95 6.45 17.5 2 12.04 2zm5.82 14.01c-.25.7-1.44 1.34-2.01 1.41-.51.07-1.15.1-1.85-.12-.43-.14-.98-.32-1.69-.63-2.98-1.29-4.92-4.29-5.07-4.49-.15-.2-1.21-1.61-1.21-3.07 0-1.46.77-2.18 1.04-2.48.27-.3.59-.38.79-.38.2 0 .4 0 .57.01.18.01.43-.07.67.51.25.6.85 2.07.92 2.22.07.15.12.33.02.53-.1.2-.15.33-.3.5-.15.17-.31.38-.45.51-.15.15-.3.31-.13.61.17.3.76 1.25 1.63 2.03 1.12 1 2.06 1.31 2.36 1.46.3.15.47.12.65-.08.18-.2.74-.86.94-1.16.2-.3.4-.25.67-.15.27.1 1.72.81 2.01.96.3.15.5.22.57.35.07.13.07.75-.18 1.45z"/></svg>';

    function syncAdminUI() {
      const unlocked = !!adminPin;
      document.body.classList.toggle('is-admin', unlocked);
      const btn = document.getElementById('adminAuthBtn');
      if (btn) {
        btn.innerText = unlocked ? '🔓 Admin' : '🔒 Admin Login';
        btn.style.background = unlocked ? '#dcfce7' : '';
        btn.style.color = unlocked ? '#15803d' : '';
      }
      const resTab = document.getElementById('tab-results');
      if (resTab && resTab.style.display === 'block' && currentResultsSalon) {
        loadSalonResultsEditor();
      }
    }

    function toggleAdminAuth() {
      if (adminPin) {
        adminPin = '';
        sessionStorage.removeItem('iig_admin_pin');
        syncAdminUI();
        showToast('Logged out of Admin mode');
      } else {
        document.getElementById('adminPinInput').value = '';
        document.getElementById('adminLoginModal').style.display = 'flex';
        setTimeout(() => document.getElementById('adminPinInput').focus(), 50);
      }
    }

    async function submitAdminLogin() {
      const pin = document.getElementById('adminPinInput').value.trim();
      const res = await fetch('/api/admin/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ pin })
      });
      const data = await res.json();
      if (!res.ok) return alert(data.error || 'Invalid PIN');
      adminPin = pin;
      sessionStorage.setItem('iig_admin_pin', pin);
      syncAdminUI();
      closeModal('adminLoginModal');
      showToast('Admin mode unlocked!');
    }

    async function adminFetch(url, options = {}) {
      const headers = Object.assign({}, options.headers || {});
      if (adminPin) headers['X-Admin-Pin'] = adminPin;
      const res = await fetch(url, Object.assign({}, options, { headers }));
      if (res.status === 401 || res.status === 403) {
        adminPin = '';
        sessionStorage.removeItem('iig_admin_pin');
        syncAdminUI();
        document.getElementById('adminPinInput').value = '';
        document.getElementById('adminLoginModal').style.display = 'flex';
        showToast('Admin PIN required for this action');
      }
      return res;
    }

    function switchTab(tab, btn) {
      document.querySelectorAll('#mainNav .nav-btn').forEach(b => b.classList.remove('active'));
      document.querySelectorAll('#mobileNav .mobile-nav-btn').forEach(b => {
        b.classList.toggle('active', b.getAttribute('onclick')?.includes(`'${tab}'`));
      });
      if (btn) {
        btn.classList.add('active');
      } else {
        document.querySelectorAll('#mainNav .nav-btn').forEach(b => {
          if (b.getAttribute('onclick')?.includes(`'${tab}'`)) b.classList.add('active');
        });
      }
      document.getElementById('focusedView').style.display = 'none';
      ['contests', 'results', 'members', 'distinctions', 'passport'].forEach(t => {
        const el = document.getElementById('tab-' + t);
        if (el) el.style.display = (t === tab) ? 'block' : 'none';
      });
      if (tab === 'results') populateResultsDropdown();
      if (tab === 'members') loadMembers();
      if (tab === 'distinctions') loadDistinctions();
      if (tab === 'passport') {
        const inp = document.getElementById('passportSearchInput');
        if (inp) inp.focus();
      }
    }

    function formatDaysLeft(s) {
      if (s.days_left === null || s.days_left === undefined) return '';
      if (s.days_left === 0) return 'Closing Today!';
      if (s.days_left === 1) return 'Closing Tomorrow';
      if (s.days_left > 1) return `Closing in ${s.days_left}d`;
      return `Closed ${Math.abs(s.days_left)}d ago`;
    }

    async function loadSalons() {
      if (FOCUSED_SALON_ID > 0) {
        await loadFocusedSalon(FOCUSED_SALON_ID);
        return;
      }
      const res = await fetch('/api/salons');
      allSalons = await res.json();
      const activeCnt = allSalons.filter(s => s.is_open || s.is_pinned).length;
      document.getElementById('statsPill').innerText = `${activeCnt} Active · ${allSalons.length} Contests`;
      renderSalons();
    }

    async function loadFocusedSalon(salonId) {
      document.getElementById('tab-contests').style.display = 'none';
      const container = document.getElementById('focusedView');
      container.style.display = 'block';
      const res = await fetch(`/api/salons/${salonId}`);
      if (!res.ok) {
        container.innerHTML = `<div class="focused-card"><h2>Competition not found</h2><br><a href="/" class="btn btn-primary">← Back to Admin Hub</a></div>`;
        return;
      }
      const s = await res.json();
      const count = s.participant_count || 0;
      const thresh = s.threshold || 20;
      const percent = Math.min(100, Math.round((count / thresh) * 100));
      const unlocked = count >= thresh;
      container.innerHTML = `
        <div style="max-width:780px;margin:0 auto 1rem auto;"><a href="/" class="btn btn-secondary">← Back to Admin Command Center</a></div>
        <div class="focused-card">
          <div style="display:flex;gap:0.4rem;flex-wrap:wrap;margin-bottom:0.75rem;">
            <span class="badge ${s.is_iig_patronage ? 'badge-iig' : 'badge-ext'}">${s.is_iig_patronage ? 'IIG Patronaged' : 'External Club Discount'}</span>
            ${s.won_best_club ? '<span class="badge badge-unlocked">🏆 Best Club Won (+1 IIG/p)</span>' : ''}
            ${unlocked ? '<span class="badge badge-unlocked">🎉 Discount Unlocked</span>' : ''}
          </div>
          <h2 style="font-size:1.45rem;font-weight:800;margin-bottom:0.5rem;">${s.name}</h2>
          <div style="display:flex;gap:1.25rem;flex-wrap:wrap;font-size:0.86rem;color:var(--text-muted);margin-bottom:1rem;">
            <div>📅 <strong>Closing:</strong> ${s.closing_date}</div>
            <div>💰 <strong>Fee (${thresh}+):</strong> ${s.fees || '-'}</div>
            ${s.chairman_name ? `<div>🏛️ <strong>Chairman:</strong> ${s.chairman_name}</div>` : ''}
          </div>
          <div class="headcount-container">
            <div style="display:flex;justify-content:space-between;font-size:0.82rem;font-weight:600;">
              <span>Group Participation</span>
              <span style="color:${unlocked ? 'var(--success)' : 'var(--gold)'};">${count}/${thresh}</span>
            </div>
            <div class="progress-bar-bg"><div class="progress-bar-fill" style="width:${percent}%;"></div></div>
          </div>
          <div style="display:flex;gap:0.6rem;flex-wrap:wrap;margin-bottom:1.25rem;">
            <button class="btn btn-primary admin-only" onclick="openJoinModal(${s.id}, '${escapeQuotes(s.name)}')">➕ Add / Update Member</button>
            <button class="btn btn-secondary admin-only" onclick="openImportModal(${s.id}, '${escapeQuotes(s.name)}')">📥 Paste WhatsApp List</button>
            <button class="btn btn-success admin-only" onclick="openWhatsAppModal(${s.id})">${WA_ICON} Push to WhatsApp</button>
          </div>
          <div style="font-size:0.82rem;font-weight:700;color:var(--text-muted);">REGISTERED PHOTOGRAPHERS (${count})</div>
          <div class="roster-list">
            ${s.participants.map((p, idx) => `
              <div class="roster-item">
                <span><strong>${idx + 1}.</strong> ${p.name}</span>
                <span style="color:${p.status === 'Uploaded & Paid' ? 'var(--success)' : 'var(--gold)'};font-weight:700;">
                  ${p.status === 'Uploaded & Paid' ? 'U/P' : p.status}
                </span>
              </div>
            `).join('')}
          </div>
        </div>`;
    }

    function setFilter(f, btn) {
      currentFilter = f;
      document.querySelectorAll('.filter-btn').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      renderSalons();
    }

    function renderSalons() {
      const grid = document.getElementById('salonsGrid');
      const q = document.getElementById('searchInput').value.toLowerCase();
      grid.innerHTML = '';

      let filtered = allSalons.filter(s => {
        const match = s.name.toLowerCase().includes(q) ||
          (s.fees && s.fees.toLowerCase().includes(q)) ||
          (s.chairman_name && s.chairman_name.toLowerCase().includes(q)) ||
          (s.country && s.country.toLowerCase().includes(q));
        if (!match) return false;
        if (q.length > 0) return true;
        if (currentFilter === 'active') return s.is_pinned || s.is_open;
        if (currentFilter === 'iig') return s.is_iig_patronage;
        if (currentFilter === 'external') return !s.is_iig_patronage;
        if (currentFilter === 'results') return s.results_released || s.won_best_club;
        return true;
      });

      filtered.sort((a, b) => {
        if (a.is_pinned !== b.is_pinned) return a.is_pinned ? -1 : 1;
        if (a.days_left !== null && b.days_left !== null && a.days_left >= 0 && b.days_left >= 0) return a.days_left - b.days_left;
        return b.id - a.id;
      });

      filtered.forEach(s => {
        const count = s.participant_count || 0;
        const thresh = s.threshold || 20;
        const percent = Math.min(100, Math.round((count / thresh) * 100));
        const unlocked = count >= thresh;
        const daysText = formatDaysLeft(s);

        const card = document.createElement('div');
        card.className = 'salon-card';
        card.innerHTML = `
          <div>
            <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:0.4rem;margin-bottom:0.65rem;">
              <div style="display:flex;gap:0.35rem;flex-wrap:wrap;">
                <span class="badge ${s.is_iig_patronage ? 'badge-iig' : 'badge-ext'}">${s.is_iig_patronage ? (s.patronage || 'IIG') : 'Club Discount'}</span>
                ${s.is_pinned ? '<span class="badge badge-pinned">🔥 Active</span>' : ''}
                ${s.won_best_club ? '<span class="badge badge-unlocked">🏆 Best Club</span>' : ''}
                ${daysText ? `<span class="badge badge-closing">${daysText}</span>` : ''}
              </div>
              <button class="btn btn-secondary admin-only" style="padding:0.2rem 0.5rem;font-size:0.7rem;" onclick="togglePin(${s.id})">${s.is_pinned ? '📌 Pinned' : '📌 Pin'}</button>
            </div>
            <h3 style="font-size:1.02rem;font-weight:700;margin-bottom:0.35rem;">
              <a href="/s/${s.id}" style="color:inherit;text-decoration:none;">${s.name}</a>
            </h3>
            <div style="font-size:0.78rem;color:var(--text-muted);margin-bottom:0.75rem;">
              <div>📅 <strong>Closing:</strong> ${s.closing_date} · 💰 ${s.fees || '-'}</div>
              ${s.chairman_name ? `<div>🏛️ <strong>Chairman:</strong> ${s.chairman_name}</div>` : ''}
            </div>
            <div class="headcount-container">
              <div style="display:flex;justify-content:space-between;font-size:0.8rem;font-weight:600;">
                <span>Participants: ${count}/${thresh}</span>
                <span style="color:${unlocked ? 'var(--success)' : 'var(--gold)'};">${unlocked ? '🎉 Discount Unlocked' : `⏳ ${thresh - count} needed`}</span>
              </div>
              <div class="progress-bar-bg"><div class="progress-bar-fill" style="width:${percent}%;"></div></div>
            </div>
          </div>
          <div class="card-actions">
            <button class="btn btn-primary admin-only" onclick="openJoinModal(${s.id}, '${escapeQuotes(s.name)}')">➕ Add Entrant</button>
            <button class="btn btn-secondary admin-only" onclick="openImportModal(${s.id}, '${escapeQuotes(s.name)}')">📥 Paste WA</button>
            <button class="btn btn-success admin-only" onclick="openWhatsAppModal(${s.id})">${WA_ICON} WhatsApp</button>
            <button class="btn btn-gold ${(s.results_released || s.won_best_club) ? '' : 'admin-only'}" onclick="jumpToResults(${s.id})">🏅 ${(s.results_released || s.won_best_club) ? 'View Results' : 'Results'}</button>
            <a href="/api/salons/${s.id}/export-club-list" class="btn btn-secondary admin-only" style="text-decoration:none;">📄 Export CSV</a>
          </div>
        `;
        grid.appendChild(card);
      });
    }

    function jumpToResults(salonId) {
      const btn = document.querySelectorAll('#mainNav .nav-btn')[1];
      switchTab('results', btn);
      setTimeout(() => {
        document.getElementById('resultsSalonSelect').value = salonId;
        loadSalonResultsEditor();
      }, 50);
    }

    function populateResultsDropdown() {
      const sel = document.getElementById('resultsSalonSelect');
      if (sel.options.length === 0 && allSalons.length > 0) {
        allSalons.forEach(s => {
          const opt = document.createElement('option');
          opt.value = s.id;
          opt.text = `${s.name} (${s.participant_count} entrants)${s.won_best_club ? ' 🏆' : ''}`;
          sel.appendChild(opt);
        });
      }
      loadSalonResultsEditor();
    }

    async function loadSalonResultsEditor() {
      const salonId = document.getElementById('resultsSalonSelect').value;
      if (!salonId) return;
      const res = await fetch(`/api/salons/${salonId}`);
      currentResultsSalon = await res.json();
      const s = currentResultsSalon;

      const body = document.getElementById('resultsEditorBody');
      const isAdmin = !!adminPin;
      body.innerHTML = `
        <div style="display:flex;gap:1.25rem;align-items:center;flex-wrap:wrap;background:var(--bg-surface);padding:1rem;border-radius:12px;margin-bottom:1rem;border:1px solid var(--border-color);">
          ${isAdmin ? `
            <label style="display:flex;align-items:center;gap:0.5rem;font-weight:700;color:var(--gold);cursor:pointer;">
              <input type="checkbox" id="resWonBestClub" ${s.won_best_club ? 'checked' : ''} style="width:18px;height:18px;">
              🏆 IIG Won Best Club / Group Award (+1 IIG/p to all participants)
            </label>
            <label style="display:flex;align-items:center;gap:0.5rem;font-weight:600;cursor:pointer;">
              <input type="checkbox" id="resReleased" ${s.results_released ? 'checked' : ''} style="width:16px;height:16px;">
              ✅ Results Officially Released
            </label>
            <div style="margin-left:auto;display:flex;gap:0.5rem;flex-wrap:wrap;">
              <a href="/api/salons/${s.id}/export-club-list" class="btn btn-secondary" style="text-decoration:none;">📄 Export Club List</a>
              <button class="btn btn-primary" onclick="saveResults(${s.id})">💾 Save Results &amp; Update Points</button>
              <button class="btn btn-success" onclick="generateCelebrationPost(${s.id})">${WA_ICON} Celebration WA Post</button>
            </div>
          ` : `
            <div style="display:flex;gap:0.6rem;flex-wrap:wrap;align-items:center;">
              ${s.won_best_club ? '<span class="badge badge-unlocked">🏆 IIG Won Best Club Award (+1 IIG/p)</span>' : ''}
              ${s.results_released ? '<span class="badge badge-iig">✅ Results Officially Released</span>' : '<span class="badge badge-closing">⏳ Results Pending</span>'}
              <span style="font-size:0.84rem;color:var(--text-muted);">Viewing read-only results (${s.participants.length} entrants)</span>
            </div>
          `}
        </div>
        <div style="overflow-x:auto;">
          <table class="mobile-cards">
            <thead>
              <tr>
                <th>#</th>
                <th>Photographer</th>
                <th>Entry Status</th>
                <th>Accepted?</th>
                <th>Awards Won (IIG/s)</th>
                <th>Award Details (Medals / HM / Jury Choice)</th>
              </tr>
            </thead>
            <tbody>
              ${s.participants.map((p, idx) => `
                <tr data-pid="${p.id}">
                  <td data-label="#">${idx + 1}</td>
                  <td data-label="Photographer" style="font-weight:600;">${p.name}</td>
                  <td data-label="Entry Status">
                    ${isAdmin ? `
                      <select class="form-control res-status" style="padding:0.35rem 0.5rem;font-size:0.78rem;">
                        <option ${p.status === 'Uploaded & Paid' ? 'selected' : ''}>Uploaded &amp; Paid</option>
                        <option ${p.status === 'Uploaded' ? 'selected' : ''}>Uploaded</option>
                        <option ${p.status === 'Paid' ? 'selected' : ''}>Paid</option>
                        <option ${p.status === 'Interested' ? 'selected' : ''}>Interested</option>
                      </select>
                    ` : `<span style="font-size:0.84rem;color:var(--text-muted);">${p.status}</span>`}
                  </td>
                  <td data-label="Accepted?">${isAdmin ? `<input type="checkbox" class="res-accepted" ${p.accepted ? 'checked' : ''} style="width:16px;height:16px;">` : (p.accepted ? '<span class="badge badge-unlocked">✅ Accepted</span>' : '<span style="color:var(--text-muted);">—</span>')}</td>
                  <td data-label="Awards Won">${isAdmin ? `<input type="number" class="form-control res-awards" value="${p.awards_count || 0}" min="0" style="width:80px;padding:0.35rem 0.5rem;">` : (p.awards_count > 0 ? `<strong style="color:var(--gold);">🏅 ${p.awards_count}</strong>` : '<span style="color:var(--text-muted);">0</span>')}</td>
                  <td data-label="Award Details">${isAdmin ? `<input type="text" class="form-control res-details" value="${(p.award_details || '').replace(/"/g, '&quot;')}" placeholder="e.g. Jury Choice + Explorist HM" style="padding:0.35rem 0.5rem;">` : `<span style="font-size:0.84rem;">${p.award_details || '—'}</span>`}</td>
                </tr>
              `).join('')}
            </tbody>
          </table>
        </div>
      `;
    }

    async function saveResults(salonId) {
      const rows = document.querySelectorAll('#resultsEditorBody tbody tr');
      const participants = [];
      rows.forEach(tr => {
        participants.push({
          id: parseInt(tr.getAttribute('data-pid')),
          status: tr.querySelector('.res-status').value,
          accepted: tr.querySelector('.res-accepted').checked,
          awards_count: parseInt(tr.querySelector('.res-awards').value || '0'),
          award_details: tr.querySelector('.res-details').value.trim(),
        });
      });

      const res = await adminFetch(`/api/salons/${salonId}/results`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          won_best_club: document.getElementById('resWonBestClub').checked,
          results_released: document.getElementById('resReleased').checked,
          participants,
        })
      });
      const data = await res.json();
      if (data.success) {
        showToast(data.message);
        loadSalons();
      }
    }

    async function generateCelebrationPost(salonId) {
      const res = await fetch(`/api/salons/${salonId}/celebration-post`);
      const data = await res.json();
      document.getElementById('whatsappMessageText').value = data.message;
      document.getElementById('waDirectBtn').href = data.whatsapp_url;
      document.getElementById('whatsappModal').style.display = 'flex';
    }

    let currentMemberFilter = 'all';

    function setMemberFilter(f, btn) {
      currentMemberFilter = f;
      btn.parentElement.querySelectorAll('.filter-btn').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      renderMembersTable();
    }

    async function loadMembers() {
      const res = await fetch('/api/members');
      allMembers = await res.json();
      renderMembersTable();
    }

    function renderMembersTable() {
      const q = (document.getElementById('memberSearchInput').value || '').toLowerCase();
      const tbody = document.getElementById('membersTableBody');
      tbody.innerHTML = '';

      const matches = allMembers.filter(m => {
        const textMatch = m.full_name.toLowerCase().includes(q) || m.country.toLowerCase().includes(q);
        if (!textMatch) return false;
        if (currentMemberFilter === 'has_distinction') {
          return m.iig_p_level !== 'None' || (m.iig_s_level !== 'None' && m.iig_s_level !== 'Opted Out') || m.iig_r_level !== 'None' ||
                 m.awarded_iig_p_level !== 'None' || m.awarded_iig_s_level !== 'None' || m.awarded_iig_r_level !== 'None';
        }
        if (currentMemberFilter === 'upgrade') {
          return (m.iig_p_level !== 'None' && m.iig_p_level !== m.awarded_iig_p_level) ||
                 (m.iig_r_level !== 'None' && m.iig_r_level !== m.awarded_iig_r_level) ||
                 (m.iig_s_level !== 'None' && m.iig_s_level !== 'Opted Out' && m.iig_s_level !== m.awarded_iig_s_level);
        }
        if (currentMemberFilter === 'opted_out') return m.opt_out_iigs;
        if (currentMemberFilter === 'inactive_90') return m.inactive_over_90;
        return true;
      });

      matches.sort((a, b) => {
        const rank = (m) => m.opt_out_iigs ? 2 : (m.inactive_over_90 ? 1 : 0);
        const rDiff = rank(a) - rank(b);
        if (rDiff !== 0) return rDiff;
        return (a.full_name || '').localeCompare(b.full_name || '');
      });

      const shown = matches.slice(0, 120);
      document.getElementById('memberCountBadge').innerText = `Showing ${shown.length} of ${matches.length} photographers`;

      shown.forEach(m => {
        const tr = document.createElement('tr');
        const dispP = m.iig_p_level !== 'None' ? m.iig_p_level : m.awarded_iig_p_level;
        const dispS = (m.iig_s_level !== 'None' && m.iig_s_level !== 'Opted Out') ? m.iig_s_level : m.awarded_iig_s_level;
        const dispR = m.iig_r_level !== 'None' ? m.iig_r_level : m.awarded_iig_r_level;
        const pBadge = dispP !== 'None' ? `<span class="badge badge-iig">${dispP}</span>` : `<span style="color:var(--text-muted);">-</span>`;
        const sBadge = (dispS !== 'None' && !m.opt_out_iigs) ? `<span class="badge badge-unlocked">${dispS}</span>` : `<span style="color:var(--text-muted);">${m.opt_out_iigs ? 'Opted Out' : '-'}</span>`;
        const rBadge = dispR !== 'None' ? `<span class="badge badge-closing">${dispR}</span>` : `<span style="color:var(--text-muted);">-</span>`;
        const statusBadge = m.opt_out_iigs
          ? '<span class="badge badge-pinned">Opted Out (X)</span>'
          : (m.inactive_over_90
            ? `<span class="badge badge-closing">Inactive (${m.days_inactive}d)</span>`
            : '<span class="badge badge-unlocked">Active</span>');

        tr.innerHTML = `
          <td data-label="Photographer">
            <div style="font-weight:700;">${m.full_name}</div>
            ${m.portfolio_url ? `<a href="${m.portfolio_url}" target="_blank" style="font-size:0.74rem;color:var(--primary);text-decoration:none;">🌐 Portfolio ↗</a>` : ''}
          </td>
          <td data-label="IIG/p">${pBadge} <span style="color:var(--text-muted);font-size:0.78rem;">${m.iig_p_points} pts (Awarded: ${m.awarded_iig_p_level})</span></td>
          <td data-label="IIG/s">${sBadge} <span style="color:var(--text-muted);font-size:0.78rem;">${m.iig_s_awards} aw (Awarded: ${m.awarded_iig_s_level})</span></td>
          <td data-label="IIG/r">${rBadge} <span style="color:var(--text-muted);font-size:0.78rem;">${m.iig_r_salons} salons (Awarded: ${m.awarded_iig_r_level})</span></td>
          <td data-label="Status">${statusBadge}</td>
        `;
        tbody.appendChild(tr);
      });
    }

    let lastReadyToAward = [];

    function switchDistSubTab(sub, btn) {
      document.querySelectorAll('#distSubNav .filter-btn').forEach(b => b.classList.remove('active'));
      if (btn) btn.classList.add('active');
      ['ready', 'leaderboards', 'dispatch'].forEach(s => {
        document.getElementById('dist-sub-' + s).style.display = (s === sub) ? 'block' : 'none';
      });
    }

    async function loadDistinctions() {
      const res = await fetch('/api/distinctions/overview');
      const data = await res.json();
      lastReadyToAward = data.ready_to_award || [];
      document.getElementById('distTabBtnReady').innerText = `🎉 Ready to Award (${lastReadyToAward.length})`;
      document.getElementById('distTabBtnDispatch').innerText = `📦 Pin & Certificate Dispatch (${(data.dispatches || []).length})`;

      const readyBody = document.getElementById('readyToAwardBody');
      if (lastReadyToAward.length === 0) {
        readyBody.innerHTML = `<tr><td colspan="6" style="color:var(--text-muted);text-align:center;padding:1rem;">All eligible distinctions have been awarded!</td></tr>`;
      } else {
        readyBody.innerHTML = lastReadyToAward.map(r => `
          <tr>
            <td data-label="Photographer" style="font-weight:700;">${r.full_name}</td>
            <td data-label="Series"><strong>${r.series}</strong></td>
            <td data-label="Awarded" style="color:var(--text-muted);">${r.awarded_level}</td>
            <td data-label="Earned"><span class="badge badge-unlocked">${r.earned_level}</span></td>
            <td data-label="Progress">${r.metric}</td>
            <td data-label="Action">
              <button class="btn btn-gold admin-only" style="padding:0.28rem 0.65rem;font-size:0.75rem;"
                onclick="awardDistinction(${r.member_id}, '${escapeQuotes(r.series)}', '${escapeQuotes(r.earned_level)}')">
                🏅 Award ${r.earned_level}
              </button>
            </td>
          </tr>
        `).join('');
      }

      document.getElementById('distListP').innerHTML = data.iig_p.slice(0, 10).map((m, i) =>
        `<div style="display:flex;justify-content:space-between;padding:0.42rem 0;border-bottom:1px solid var(--border-color);font-size:0.84rem;">
          <span>${i+1}. ${m.full_name}</span>
          <strong style="color:var(--gold);">${m.iig_p_level} (${m.iig_p_points} pts)</strong>
        </div>`
      ).join('');
      document.getElementById('distListR').innerHTML = data.iig_r.slice(0, 10).map((m, i) =>
        `<div style="display:flex;justify-content:space-between;padding:0.42rem 0;border-bottom:1px solid var(--border-color);font-size:0.84rem;">
          <span>${i+1}. ${m.full_name}</span>
          <strong style="color:#0369a1;">${m.iig_r_level} (${m.iig_r_salons})</strong>
        </div>`
      ).join('');
      document.getElementById('distListS').innerHTML = data.iig_s.slice(0, 10).map((m, i) =>
        `<div style="display:flex;justify-content:space-between;padding:0.42rem 0;border-bottom:1px solid var(--border-color);font-size:0.84rem;">
          <span>${i+1}. ${m.full_name}</span>
          <strong style="color:var(--success);">${m.iig_s_level} (${m.iig_s_awards})</strong>
        </div>`
      ).join('');

      document.getElementById('dispatchTableBody').innerHTML = data.dispatches.map(d => `
        <tr>
          <td data-label="Photographer" style="font-weight:700;">${d.member_name}</td>
          <td data-label="Series">${d.series}</td>
          <td data-label="Level"><span class="badge badge-iig">${d.level_label}</span></td>
          <td data-label="Status"><span class="badge ${d.dispatch_status === 'Sent' ? 'badge-unlocked' : 'badge-pinned'}">${d.dispatch_status}</span></td>
          <td data-label="Notes" style="color:var(--text-muted);">${d.notes || ''}</td>
          <td data-label="Action">
            <button class="btn btn-secondary admin-only" style="padding:0.25rem 0.55rem;font-size:0.72rem;"
              onclick="markDispatchSent('${escapeQuotes(d.member_name)}','${escapeQuotes(d.series)}','${escapeQuotes(d.level_label)}')">
              Mark Sent
            </button>
          </td>
        </tr>
      `).join('');
    }

    async function markDispatchSent(member_name, series, level_label) {
      const res = await adminFetch('/api/distinctions/dispatch', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ member_name, series, level_label, dispatch_status: 'Sent', notes: 'Pin & eCertificate dispatched' })
      });
      const data = await res.json();
      if (data.success) { showToast(data.message); loadDistinctions(); }
    }

    async function awardDistinction(member_id, series, level_label) {
      const res = await adminFetch('/api/distinctions/award', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ member_id, series, level_label })
      });
      const data = await res.json();
      if (data.success) { showToast(data.message); loadDistinctions(); }
    }

    function openImportIigpModal() {
      document.getElementById('importIigpCsvText').value = '';
      document.getElementById('importIigpModal').style.display = 'flex';
    }

    async function submitImportIigp() {
      const raw_csv = document.getElementById('importIigpCsvText').value;
      const res = await adminFetch('/api/distinctions/import-iigp', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ raw_csv })
      });
      const data = await res.json();
      if (!res.ok) return alert(data.error || 'Import failed');
      showToast(data.message);
      closeModal('importIigpModal');
      loadDistinctions();
    }

    function copyNewDistinctionsWA() {
      if (lastReadyToAward.length === 0) return alert('No pending distinctions to announce.');
      let msg = "🎉 *Congratulations to our New IIG Distinction Recipients!* 🎉\\n\\n";
      lastReadyToAward.slice(0, 25).forEach((r, idx) => {
        msg += `${idx + 1}. *${r.full_name}* — ${r.earned_level} (${r.metric})\\n`;
      });
      msg += "\\n✨ Keep participating & winning together with IIG!";
      document.getElementById('whatsappMessageText').value = msg;
      document.getElementById('waDirectBtn').href = `https://api.whatsapp.com/send?text=${encodeURIComponent(msg)}`;
      document.getElementById('whatsappModal').style.display = 'flex';
    }

    function escapeQuotes(str) { return (str || '').replace(/'/g, "\\'"); }

    async function togglePin(id) {
      const res = await adminFetch(`/api/salons/${id}/toggle-pin`, { method: 'POST' });
      const data = await res.json();
      if (data.success) { showToast(data.is_pinned ? 'Pinned to Active Spotlight' : 'Unpinned'); loadSalons(); }
    }

    function openJoinModal(id, name) {
      currentSalonId = id;
      document.getElementById('modalSalonTitle').innerText = 'Add / Update: ' + name;
      document.getElementById('joinModal').style.display = 'flex';
      document.getElementById('joinName').focus();
    }

    async function submitJoin() {
      const name = document.getElementById('joinName').value.trim();
      const status = document.getElementById('joinStatus').value;
      if (!name) return alert('Enter photographer name');
      const res = await adminFetch(`/api/salons/${currentSalonId}/join`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name, status })
      });
      const data = await res.json();
      if (data.success) {
        showToast(data.message);
        closeModal('joinModal');
        document.getElementById('joinName').value = '';
        loadSalons();
      }
    }

    function openImportModal(id, name) {
      currentSalonId = id;
      document.getElementById('importModalTitle').innerText = '📥 Import WhatsApp Roster: ' + name;
      document.getElementById('importRawText').value = '';
      document.getElementById('importModal').style.display = 'flex';
    }

    async function submitWhatsAppImport() {
      const raw_text = document.getElementById('importRawText').value;
      const res = await adminFetch(`/api/salons/${currentSalonId}/import-whatsapp`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ raw_text })
      });
      const data = await res.json();
      if (!res.ok) return alert(data.error || 'Import failed');
      showToast(data.message);
      closeModal('importModal');
      loadSalons();
    }

    async function openWhatsAppModal(id) {
      const res = await fetch(`/api/salons/${id}/whatsapp-text`);
      const data = await res.json();
      document.getElementById('whatsappMessageText').value = data.message;
      document.getElementById('waDirectBtn').href = data.whatsapp_url;
      document.getElementById('whatsappModal').style.display = 'flex';
    }

    function copyWhatsAppModalText() {
      navigator.clipboard.writeText(document.getElementById('whatsappMessageText').value);
      showToast('Copied to clipboard!');
    }

    function setClosingOffset(days) {
      const d = new Date();
      d.setDate(d.getDate() + days);
      document.getElementById('newSalonClosing').value = d.toISOString().split('T')[0];
    }

    function openNewSalonModal() {
      if (!document.getElementById('newSalonClosing').value) setClosingOffset(14);
      document.getElementById('newSalonModal').style.display = 'flex';
    }

    async function submitNewSalon() {
      const name = document.getElementById('newSalonName').value.trim();
      const closing_date = document.getElementById('newSalonClosing').value.trim();
      if (!name || !closing_date) return alert('Name and Closing Date are required');
      const res = await adminFetch('/api/salons', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name,
          website: document.getElementById('newSalonUrl').value.trim(),
          closing_date,
          threshold: document.getElementById('newSalonThreshold').value,
          fees: document.getElementById('newSalonFees').value.trim(),
          patronage: document.getElementById('newSalonPatronage').value.trim(),
          paypal: document.getElementById('newSalonPaypal').value.trim(),
          upi: document.getElementById('newSalonUpi').value.trim(),
          chairman_name: document.getElementById('newSalonChairman').value.trim(),
          is_iig_patronage: document.getElementById('newSalonIsIig').checked,
          is_pinned: document.getElementById('newSalonPinned').checked,
        })
      });
      const data = await res.json();
      if (data.success) { showToast(data.message); closeModal('newSalonModal'); loadSalons(); }
    }

    function openNewMemberModal() { document.getElementById('newMemberModal').style.display = 'flex'; }

    async function submitNewMember() {
      const full_name = document.getElementById('newMemName').value.trim();
      if (!full_name) return alert('Full Name is required');
      const res = await adminFetch('/api/members', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          full_name,
          country: document.getElementById('newMemCountry').value.trim(),
          phone_number: document.getElementById('newMemPhone').value.trim(),
          base_iig_p_points: document.getElementById('newMemP').value,
          base_iig_s_awards: document.getElementById('newMemS').value,
          base_iig_r_salons: document.getElementById('newMemR').value,
          opt_out_iigs: document.getElementById('newMemOptOut').checked,
        })
      });
      const data = await res.json();
      if (data.success) { showToast(data.message); closeModal('newMemberModal'); loadMembers(); }
    }

    let passportTimer = null;
    function debouncedPassportSearch() {
      clearTimeout(passportTimer);
      passportTimer = setTimeout(() => searchPassport(), 160);
    }

    async function searchPassport() {
      const q = (document.getElementById('passportSearchInput').value || '').trim();
      const box = document.getElementById('passportResults');
      if (q.length < 2) {
        box.innerHTML = `<div class="panel-card" style="text-align:center;color:var(--text-muted);padding:2rem;">Type at least 2 letters of your name to view your IIG Passport.</div>`;
        return;
      }
      const res = await fetch(`/api/passport?q=${encodeURIComponent(q)}`);
      const data = await res.json();
      const matches = data.matches || [];
      if (matches.length === 0) {
        box.innerHTML = `<div class="panel-card" style="text-align:center;color:var(--text-muted);padding:2rem;">No photographer found matching "${q}".</div>`;
        return;
      }
      box.innerHTML = matches.map(m => `
        <div class="panel-card" style="margin-bottom:1.25rem;">
          <div style="display:flex;justify-content:space-between;align-items:flex-start;flex-wrap:wrap;gap:0.5rem;margin-bottom:1rem;">
            <div>
              <h2 style="font-size:1.35rem;font-weight:800;">${m.full_name}</h2>
              <div style="font-size:0.84rem;color:var(--text-muted);">
                ${m.country || 'IIG Member'}
                ${m.portfolio_url ? ` · <a href="${m.portfolio_url}" target="_blank" style="color:var(--primary);">🌐 Portfolio ↗</a>` : ''}
              </div>
            </div>
            ${m.opt_out_iigs ? '<span class="badge badge-pinned">IIG/s Opted Out</span>' : '<span class="badge badge-unlocked">Active IIG Member</span>'}
          </div>

          <div class="distinctions-grid" style="margin-bottom:1rem;">
            <div style="background:var(--bg-surface);border:1px solid var(--border-color);border-radius:12px;padding:0.9rem;">
              <div style="font-size:0.78rem;font-weight:700;color:var(--gold);">🌟 IIG/p (Participation)</div>
              <div style="font-size:1.25rem;font-weight:800;margin:0.25rem 0;">${m.iig_p_level} <span style="font-size:0.85rem;color:var(--text-muted);">(${m.iig_p_points} pts)</span></div>
              <div style="font-size:0.78rem;color:var(--text-muted);">Awarded: ${m.awarded_iig_p_level} · Next: ${m.iig_p_next} (${m.iig_p_needed} pts to go)</div>
            </div>
            <div style="background:var(--bg-surface);border:1px solid var(--border-color);border-radius:12px;padding:0.9rem;">
              <div style="font-size:0.78rem;font-weight:700;color:var(--success);">🏆 IIG/s (Awards)</div>
              <div style="font-size:1.25rem;font-weight:800;margin:0.25rem 0;">${m.iig_s_level} <span style="font-size:0.85rem;color:var(--text-muted);">(${m.iig_s_awards} awards)</span></div>
              <div style="font-size:0.78rem;color:var(--text-muted);">Awarded: ${m.awarded_iig_s_level} · ${m.opt_out_iigs ? 'Opted Out' : `Next: ${m.iig_s_next} (${m.iig_s_needed} awards to go)`}</div>
            </div>
            <div style="background:var(--bg-surface);border:1px solid var(--border-color);border-radius:12px;padding:0.9rem;">
              <div style="font-size:0.78rem;font-weight:700;color:#0369a1;">🏛️ IIG/r (Chairman)</div>
              <div style="font-size:1.25rem;font-weight:800;margin:0.25rem 0;">${m.iig_r_level} <span style="font-size:0.85rem;color:var(--text-muted);">(${m.iig_r_salons} salons)</span></div>
              <div style="font-size:0.78rem;color:var(--text-muted);">Awarded: ${m.awarded_iig_r_level} · Next: ${m.iig_r_next} (${m.iig_r_needed} salons to go)</div>
            </div>
          </div>

          ${(m.dispatches && m.dispatches.length > 0) ? `
            <div style="margin-bottom:1rem;">
              <div style="font-size:0.8rem;font-weight:700;color:var(--text-muted);margin-bottom:0.4rem;">📦 PIN &amp; CERTIFICATE DISPATCH</div>
              <div style="display:flex;gap:0.5rem;flex-wrap:wrap;">
                ${m.dispatches.map(d => `<span class="badge ${d.dispatch_status === 'Sent' ? 'badge-unlocked' : 'badge-pinned'}">${d.series} ${d.level_label}: ${d.dispatch_status}</span>`).join('')}
              </div>
            </div>
          ` : ''}

          ${(m.contests && m.contests.length > 0) ? `
            <div>
              <div style="font-size:0.8rem;font-weight:700;color:var(--text-muted);margin-bottom:0.4rem;">📸 RECENT CONTESTS ENTERED (${m.contests.length})</div>
              <div class="roster-list">
                ${m.contests.map(c => `
                  <div class="roster-item">
                    <span><a href="/s/${c.id}" style="color:inherit;text-decoration:none;font-weight:600;">${c.name}</a> ${c.won_best_club ? '🏆' : ''}</span>
                    <span style="font-size:0.78rem;color:var(--text-muted);">${c.status}${c.awards_count > 0 ? ` · 🏅 ${c.awards_count}` : ''}</span>
                  </div>
                `).join('')}
              </div>
            </div>
          ` : ''}
        </div>
      `).join('');
    }

    async function openDuplicatesModal() {
      document.getElementById('duplicatesModal').style.display = 'flex';
      const dl = document.getElementById('membersDatalist');
      if (allMembers.length === 0) await loadMembers();
      dl.innerHTML = allMembers.map(m => `<option value="${m.full_name} [#${m.id}]"></option>`).join('');
      await loadDuplicateCandidates();
    }

    async function loadDuplicateCandidates() {
      const box = document.getElementById('duplicatesList');
      box.innerHTML = '<div style="padding:1rem;color:var(--text-muted);">Scanning 3,300+ photographers for typos &amp; initial matches...</div>';
      const res = await adminFetch('/api/members/duplicates');
      if (!res.ok) { box.innerHTML = ''; return; }
      const data = await res.json();
      const dups = data.duplicates || [];
      if (dups.length === 0) {
        box.innerHTML = '<div style="padding:1rem;color:var(--success);font-weight:600;">No duplicate suggestions found!</div>';
        return;
      }
      box.innerHTML = `<div style="font-size:0.82rem;font-weight:700;color:var(--text-muted);margin-bottom:0.6rem;">FOUND ${data.total_found} SUGGESTED PAIRS (SHOWING TOP ${dups.length})</div>` +
        dups.map((d, idx) => `
          <div id="dup-card-${idx}" style="border:1px solid var(--border-color);border-radius:12px;padding:0.85rem;margin-bottom:0.75rem;background:var(--bg-card);">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:0.55rem;flex-wrap:wrap;gap:0.4rem;">
              <span class="badge badge-iig">${d.score}% · ${d.reason}</span>
              <button class="btn btn-secondary" style="padding:0.2rem 0.55rem;font-size:0.74rem;min-height:28px;" onclick="document.getElementById('dup-card-${idx}').remove()">Ignore</button>
            </div>
            <div class="modal-grid-2" style="align-items:stretch;">
              <div style="background:var(--bg-surface);padding:0.65rem;border-radius:8px;border:1px solid var(--border-color);">
                <div style="font-weight:700;">${d.a.full_name}</div>
                <div style="font-size:0.76rem;color:var(--text-muted);margin:0.2rem 0 0.5rem 0;">IIG/p: ${d.a.iig_p_points} (${d.a.awarded_iig_p_level}) · IIG/s: ${d.a.iig_s_awards} (${d.a.awarded_iig_s_level}) · IIG/r: ${d.a.iig_r_salons}</div>
                <button class="btn btn-primary" style="padding:0.3rem 0.65rem;font-size:0.75rem;min-height:32px;" onclick="confirmAndMerge(${d.a.id}, ${d.b.id}, '${escapeQuotes(d.a.full_name)}', '${escapeQuotes(d.b.full_name)}')">✅ Keep This &amp; Merge Right</button>
              </div>
              <div style="background:var(--bg-surface);padding:0.65rem;border-radius:8px;border:1px solid var(--border-color);">
                <div style="font-weight:700;">${d.b.full_name}</div>
                <div style="font-size:0.76rem;color:var(--text-muted);margin:0.2rem 0 0.5rem 0;">IIG/p: ${d.b.iig_p_points} (${d.b.awarded_iig_p_level}) · IIG/s: ${d.b.iig_s_awards} (${d.b.awarded_iig_s_level}) · IIG/r: ${d.b.iig_r_salons}</div>
                <button class="btn btn-primary" style="padding:0.3rem 0.65rem;font-size:0.75rem;min-height:32px;" onclick="confirmAndMerge(${d.b.id}, ${d.a.id}, '${escapeQuotes(d.b.full_name)}', '${escapeQuotes(d.a.full_name)}')">✅ Keep This &amp; Merge Left</button>
              </div>
            </div>
          </div>
        `).join('');
    }

    async function confirmAndMerge(primaryId, dupId, primaryName, dupName) {
      if (!confirm(`Confirm Merge?\\n\\nMerge "${dupName}" INTO "${primaryName}"?\\nAll points, awards, contests, and dispatch records will be combined under "${primaryName}". This cannot be undone.`)) return;
      const res = await adminFetch('/api/members/merge', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ primary_id: primaryId, duplicate_id: dupId })
      });
      const data = await res.json();
      if (!res.ok) return alert(data.error || 'Merge failed');
      showToast(data.message);
      await loadMembers();
      await loadDuplicateCandidates();
    }

    async function runManualMerge() {
      const pVal = document.getElementById('manualPrimarySearch').value;
      const dVal = document.getElementById('manualDupSearch').value;
      const pMatch = pVal.match(/\\[#(\\d+)\\]$/);
      const dMatch = dVal.match(/\\[#(\\d+)\\]$/);
      if (!pMatch || !dMatch) return alert('Please select both photographers from the dropdown list.');
      const pid = parseInt(pMatch[1]);
      const did = parseInt(dMatch[1]);
      await confirmAndMerge(pid, did, pVal.replace(/\\s*\\[#\\d+\\]$/, ''), dVal.replace(/\\s*\\[#\\d+\\]$/, ''));
    }

    function closeModal(id) { document.getElementById(id).style.display = 'none'; }
    function showToast(msg) {
      const t = document.getElementById('toast');
      document.getElementById('toastMsg').innerText = msg;
      t.style.display = 'flex';
      setTimeout(() => t.style.display = 'none', 3000);
    }

    syncAdminUI();
    if (INITIAL_TAB === 'passport') {
      switchTab('passport');
    }
    loadSalons();
  </script>
</body>
</html>
"""

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5050))
    print(f"IIG Admin Command Center running on http://localhost:{port}")
    app.run(host="0.0.0.0", port=port, debug=False)
