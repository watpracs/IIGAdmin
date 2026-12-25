"""
IIG SalonFlow - Full Excel Importer (IIGp.xlsx & IIGs.xlsx)
Merges all photographers from both master Excel workbooks into iig_salonflow.db
with their latest IIG/p, IIG/s, IIG/r scores, awarded levels, portfolios, and dispatch records.
"""

import os
import re
import sqlite3
import openpyxl

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "iig_salonflow.db")
IIGP_PATH = os.path.join(BASE_DIR, "..", "data", "raw", "IIGp.xlsx")
IIGS_PATH = os.path.join(BASE_DIR, "..", "data", "raw", "IIGs.xlsx")


def canonical_key(name: str) -> str:
    """Normalize photographer name for matching across sheets."""
    s = (name or "").strip().lower()
    # Remove bracketed aliases like [Jhuma Sarkar|...]
    s = re.sub(r"\[.*?\]", "", s)
    # Remove parenthetical notes like (SANCTIONED) or (Profile Incomplete)
    s = re.sub(r"\(.*?\)", "", s)
    # Remove titles like Dr / Dr. / Prof
    s = re.sub(r"^(dr\.?|prof\.?)\s+", "", s.strip())
    # Collapse whitespace and punctuation
    s = re.sub(r"[^a-z0-9]", "", s)
    return s


def display_name_clean(name: str) -> str:
    s = re.sub(r"\[.*?\]", "", (name or "").strip())
    s = re.sub(r"\s+", " ", s).strip()
    return s


def parse_awarded_string(text: str) -> dict:
    """Parse strings like 'IIG/s20+p15', 'IIG/r7', 'IIG/p2', 'IIG/r3+s+p3'."""
    res = {"p": "None", "s": "None", "r": "None", "extra": ""}
    if not text or ":" not in text:
        return res
    raw = text.split(":", 1)[1].strip()
    if "Master" in raw:
        res["extra"] = raw
        return res
    # Remove leading IIG/
    body = re.sub(r"^IIG/", "", raw, flags=re.IGNORECASE)
    for part in body.split("+"):
        part = part.strip().lower()
        if not part:
            continue
        if part.startswith("p"):
            num = part[1:]
            res["p"] = "IIG/p" if not num or num == "1" else f"IIG/p{num}"
        elif part.startswith("s"):
            num = part[1:]
            res["s"] = "IIG/s" if not num or num == "1" else f"IIG/s{num}"
        elif part.startswith("r"):
            num = part[1:]
            res["r"] = "IIG/r1" if not num else f"IIG/r{num}"
    return res


def run_import():
    members = {}  # canonical_key -> dict

    def get_or_create(raw_name: str):
        clean = display_name_clean(raw_name)
        k = canonical_key(clean)
        if not k:
            return None
        if k not in members:
            members[k] = {
                "full_name": clean,
                "country": "India",
                "portfolio_url": "",
                "base_p": 0,
                "base_s": 0,
                "base_r": 0,
                "awarded_p": "None",
                "awarded_s": "None",
                "awarded_r": "None",
                "opt_out": 0,
                "notes": "",
            }
        # Prefer Title Case / cleaner display name over ALL CAPS
        if members[k]["full_name"].isupper() and not clean.isupper():
            members[k]["full_name"] = clean
        return members[k]

    # 1. Read IIGp.xlsx
    if os.path.exists(IIGP_PATH):
        wb_p = openpyxl.load_workbook(IIGP_PATH, read_only=True, data_only=True)
        ws_p = wb_p["Sheet1"]
        for idx, row in enumerate(ws_p.iter_rows(values_only=True)):
            if idx == 0 or not row or not row[0]:
                continue
            name = str(row[0]).strip()
            if name.lower() in ("iig photographer", "photographer"):
                continue
            score = row[1]
            if isinstance(score, (int, float)):
                pts = int(score)
            else:
                # Fallback: count checkmarks
                pts = sum(1 for c in row[2:] if c and "✓" in str(c))
            m = get_or_create(name)
            if m:
                m["base_p"] = max(m["base_p"], pts)

    # 2. Read IIGs.xlsx
    dispatches = []
    if os.path.exists(IIGS_PATH):
        wb_s = openpyxl.load_workbook(IIGS_PATH, read_only=True, data_only=True)

        # 2a. IIGs Score
        if "IIGs Score" in wb_s.sheetnames:
            ws_sc = wb_s["IIGs Score"]
            for idx, row in enumerate(ws_sc.iter_rows(values_only=True)):
                if idx == 0 or not row or not row[0]:
                    continue
                name = str(row[0]).strip()
                if name.lower() in ("photographer", "iig photographer"):
                    continue
                score = row[1]
                m = get_or_create(name)
                if not m:
                    continue
                if isinstance(score, str) and score.strip().upper() == "X":
                    m["opt_out"] = 1
                    # Also sum numeric individual awards for reference
                    aw_sum = sum(int(c) for c in row[2:] if isinstance(c, (int, float)))
                    m["base_s"] = max(m["base_s"], aw_sum)
                elif isinstance(score, (int, float)):
                    m["base_s"] = max(m["base_s"], int(score))
                else:
                    aw_sum = sum(int(c) for c in row[2:] if isinstance(c, (int, float)))
                    m["base_s"] = max(m["base_s"], aw_sum)

        # 2b. Awardees
        if "Awardees" in wb_s.sheetnames:
            ws_aw = wb_s["Awardees"]
            for row in ws_aw.iter_rows(values_only=True):
                if not row or not row[0]:
                    continue
                text = str(row[0]).strip()
                if ":" not in text:
                    continue
                nm = text.split(":", 1)[0].strip()
                parsed = parse_awarded_string(text)
                m = get_or_create(nm)
                if not m:
                    continue
                if parsed["p"] != "None":
                    m["awarded_p"] = parsed["p"]
                if parsed["s"] != "None":
                    m["awarded_s"] = parsed["s"]
                if parsed["r"] != "None":
                    m["awarded_r"] = parsed["r"]
                if parsed["extra"]:
                    m["notes"] = parsed["extra"]

        # 2c. R (Chairmen)
        if "R" in wb_s.sheetnames:
            ws_r = wb_s["R"]
            for row in ws_r.iter_rows(values_only=True):
                if not row or not row[0]:
                    continue
                nm = str(row[0]).strip()
                cnt = row[1]
                if isinstance(cnt, (int, float)):
                    m = get_or_create(nm)
                    if m:
                        m["base_r"] = max(m["base_r"], int(cnt))

        # 2d. www (Portfolios)
        if "www" in wb_s.sheetnames:
            ws_w = wb_s["www"]
            for row in ws_w.iter_rows(values_only=True):
                if not row or not row[0] or not row[1]:
                    continue
                nm = str(row[0]).strip()
                url = str(row[1]).strip()
                if url and not url.startswith("http"):
                    url = "https://" + url
                m = get_or_create(nm)
                if m:
                    m["portfolio_url"] = url

        # 2e. to Post (Dispatch Tracker)
        if "to Post" in wb_s.sheetnames:
            ws_tp = wb_s["to Post"]
            for row in ws_tp.iter_rows(values_only=True):
                if not row or not row[1]:
                    continue
                tag = str(row[0] or "").strip()
                item = str(row[1] or "").strip()
                status_raw = str(row[2] or "Pending").strip()
                extra = str(row[3] or "").strip()
                if tag.lower() in ("p", "p1", "p2", "p3", "p4", "p5", "p6", "p7", "p8", "p9", "p10") or tag.lower().startswith("s"):
                    series = "IIG/p" if tag.lower().startswith("p") else "IIG/s"
                    lvl = f"IIG/{tag.lower()}"
                    dispatches.append((item, series, lvl, "Pending", extra))
                elif "returned to chennai" in status_raw.lower():
                    dispatches.append((item, "IIG/s & Pins", extra or "Pending", "Returned to Chennai", status_raw))

    # Write into SQLite
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    # Clear existing members and re-seed cleanly from both Excel sheets
    # (preserving any manually added phone/email if present)
    cursor.execute("SELECT full_name, email, phone_number FROM members;")
    existing_contacts = {canonical_key(r[0]): (r[1], r[2]) for r in cursor.fetchall()}

    cursor.execute("DELETE FROM members;")
    for k, m in members.items():
        email, phone = existing_contacts.get(k, ("", ""))
        cursor.execute("""
        INSERT INTO members (
            full_name, country, email, phone_number, portfolio_url,
            base_iig_p_points, base_iig_s_awards, base_iig_r_salons,
            awarded_iig_p_level, awarded_iig_s_level, awarded_iig_r_level,
            opt_out_iigs, notes
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
        """, (
            m["full_name"], m["country"], email, phone, m["portfolio_url"],
            m["base_p"], m["base_s"], m["base_r"],
            m["awarded_p"], m["awarded_s"], m["awarded_r"],
            m["opt_out"], m["notes"],
        ))

    for nm, ser, lvl, dst, nt in dispatches:
        cursor.execute("""
        INSERT OR IGNORE INTO distinction_dispatches (member_name, series, level_label, dispatch_status, notes)
        VALUES (?, ?, ?, ?, ?);
        """, (nm, ser, lvl, dst, nt))

    conn.commit()
    conn.close()
    print(f"Successfully imported {len(members)} unique photographers and {len(dispatches)} dispatch records!")


if __name__ == "__main__":
    run_import()
