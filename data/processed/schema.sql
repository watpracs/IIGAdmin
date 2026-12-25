-- ====================================================================
-- IIG SalonFlow Admin Command Center - Master Database Schema
-- Compatible with SQLite (local) & PostgreSQL / Supabase (cloud)
-- ====================================================================

-- 1. Full Photographer Member Database
CREATE TABLE IF NOT EXISTS members (
    id SERIAL PRIMARY KEY,
    full_name VARCHAR(255) NOT NULL UNIQUE,
    country VARCHAR(100) DEFAULT 'India',
    email VARCHAR(255),
    phone_number VARCHAR(50),
    portfolio_url TEXT,
    base_iig_p_points INTEGER DEFAULT 0,   -- Historical IIG/p points before 2026
    base_iig_s_awards INTEGER DEFAULT 0,   -- Historical IIG/s awards before 2026
    base_iig_r_salons INTEGER DEFAULT 0,   -- Historical Chaired salons before 2026
    opt_out_iigs BOOLEAN DEFAULT FALSE,    -- "X" flag in IIG/s tracker
    notes TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 2. Contests Database (Both IIG-Patronaged & External Group-Discount Contests)
CREATE TABLE IF NOT EXISTS salons (
    id SERIAL PRIMARY KEY,
    sl_no TEXT,
    name VARCHAR(255) NOT NULL,
    website TEXT,
    patronage VARCHAR(150) DEFAULT 'PSA / IIG',
    is_iig_patronage BOOLEAN DEFAULT TRUE, -- TRUE = IIG recognized (counts for IIG/s & IIG/r), FALSE = External club-discount contest
    chairman_name VARCHAR(255),            -- Counts toward IIG/r if is_iig_patronage = TRUE
    closing_date TEXT NOT NULL,
    fees TEXT,
    threshold INTEGER DEFAULT 20,
    country VARCHAR(100) DEFAULT 'India',
    paypal TEXT,
    upi TEXT,
    status VARCHAR(50) DEFAULT 'OPEN',     -- OPEN, CLOSED, RESULTS_OUT
    won_best_club BOOLEAN DEFAULT FALSE,   -- TRUE = every participant gets +1 IIG/p point
    results_released BOOLEAN DEFAULT FALSE,
    is_pinned BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 3. Contest Participation & Results Tracker
CREATE TABLE IF NOT EXISTS participants (
    id SERIAL PRIMARY KEY,
    salon_id INTEGER NOT NULL REFERENCES salons(id) ON DELETE CASCADE,
    member_id INTEGER REFERENCES members(id) ON DELETE SET NULL,
    name VARCHAR(255) NOT NULL,
    status VARCHAR(50) DEFAULT 'Uploaded & Paid', -- Interested, Uploaded, Paid, Uploaded & Paid, Verified
    payment_method VARCHAR(50),
    payment_ref VARCHAR(100),
    accepted BOOLEAN DEFAULT FALSE,
    awards_count INTEGER DEFAULT 0,        -- Individual awards won in this contest (feeds IIG/s if is_iig_patronage=TRUE)
    award_details TEXT,                    -- e.g. "Jury Choice + Explorist HM + Explorist Bronze"
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(salon_id, name)
);

-- 4. Distinction Pin & eCertificate Dispatch Tracker
CREATE TABLE IF NOT EXISTS distinction_dispatches (
    id SERIAL PRIMARY KEY,
    member_name VARCHAR(255) NOT NULL,
    series VARCHAR(20) NOT NULL,           -- IIG/p, IIG/s, IIG/r
    level_label VARCHAR(50) NOT NULL,      -- e.g. IIG/p9, IIG/s15, IIG/r2
    dispatch_status VARCHAR(50) DEFAULT 'Pending', -- Pending, Sent, Returned to Chennai, Opted Out
    notes TEXT,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(member_name, series, level_label)
);
