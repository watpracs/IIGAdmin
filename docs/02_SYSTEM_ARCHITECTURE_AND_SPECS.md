# IIG SalonFlow: Technical Architecture & System Specifications

---

### 1. High-Level System Architecture

```mermaid
flowchart TD
    subgraph ClientLayer["User Interfaces (Zero-Friction Access)"]
        WA[WhatsApp Group & Broadcasts]
        PWA[IIG SalonFlow Micro-Web PWA]
        AdminUI[Admin Operations Dashboard]
    end

    subgraph GatewayLayer["API & Ingestion Gateway"]
        WABot[WhatsApp Cloud API / Bot Webhook]
        Parser[Smart Text Parser & Conflict Resolver]
        REST[REST API / FastEndpoints]
    end

    subgraph ServiceLayer["Core Domain Services"]
        SalonSvc[Salon & Circuit Lifecycle Service]
        MemberSvc[Member Registry & Profile Service]
        RegSvc[Registration & Headcount Engine]
        PaySvc[Multi-Currency Payment Reconciliation]
        DistEngine[Distinctions & Gamification Engine]
    end

    subgraph DataLayer["Storage & External Sync"]
        DB[(PostgreSQL / SQLite Master DB)]
        GSheetsSync[Google Sheets Two-Way Sync Worker]
        GSheets[IIG Google Sheets: IIG/p, IIG/s, Main List]
    end

    WA <--> WABot
    WA -->|Admin Pastes Text| Parser
    Parser --> RegSvc
    WABot --> RegSvc
    PWA <--> REST
    AdminUI <--> REST

    REST --> SalonSvc
    REST --> MemberSvc
    REST --> RegSvc
    REST --> PaySvc
    REST --> DistEngine

    SalonSvc --> DB
    MemberSvc --> DB
    RegSvc --> DB
    PaySvc --> DB
    DistEngine --> DB

    DB <--> GSheetsSync <--> GSheets
```

---

### 2. Core Data Models

#### A. Salons & Circuits (`salons`)
| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | UUID / Int | PRIMARY KEY | Unique Salon ID (e.g. 173 for Mothers Mercy) |
| `name` | VARCHAR(255) | NOT NULL | e.g. "Mothers Mercy Circuit-2026" |
| `sections` | INT | NOT NULL | Number of sections (e.g., 6) |
| `judgings` | INT | NOT NULL | Number of judgings (e.g., 3) |
| `patronage` | VARCHAR(100) | | e.g., "PSA / IIG / FIAP" |
| `closing_date` | DATE / TIMESTAMP | NOT NULL | Official deadline |
| `result_date` | DATE | | Probable result date |
| `website_url` | VARCHAR(500) | | Official submission portal |
| `currency_domestic` | VARCHAR(10) | | e.g., "INR" |
| `fee_domestic` | NUMERIC(10,2) | | Discounted group fee in INR (e.g., 1350) |
| `currency_intl` | VARCHAR(10) | | e.g., "USD" or "EUR" |
| `fee_intl` | NUMERIC(10,2) | | Discounted group fee in USD/EUR (e.g., 34.00) |
| `min_threshold` | INT | DEFAULT 10 | Target participants for group discount (e.g. 20) |
| `payment_target_inr` | VARCHAR(100) | | GPay/UPI (e.g. "8801166930", "drikkon28@gmail.com") |
| `payment_target_intl`| VARCHAR(100) | | PayPal ID (e.g. "email@threedots.in") |
| `status` | ENUM | | `UPCOMING`, `OPEN`, `CLOSING_SOON`, `CLOSED`, `JUDGING`, `RESULTS_OUT` |
| `won_best_club` | BOOLEAN | DEFAULT NULL | True if IIG won Best Club award (triggers IIG/p) |

#### B. Members (`members`)
| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | UUID / INT | PRIMARY KEY | Unique IIG Member ID |
| `full_name` | VARCHAR(255) | NOT NULL | Standardized Name (e.g. "Gottfried Catania") |
| `phone_number` | VARCHAR(50) | UNIQUE, INDEX | Phone with country code (e.g. "+356...", "+91...") |
| `email` | VARCHAR(255) | | Primary contact email |
| `country` | VARCHAR(100) | | Member Country (India, Malta, Cyprus, Sri Lanka, etc.) |
| `iig_distinction_level` | VARCHAR(50) | | Current distinction (e.g. "IIG/p4", "IIG/s2") |
| `opt_out_iigs` | BOOLEAN | DEFAULT FALSE | If member has opted out of IIG distinctions |
| `portfolio_url` | VARCHAR(500) | | Member portfolio link on IIG website |

#### C. Salon Registrations (`registrations`)
| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | UUID | PRIMARY KEY | Registration record ID |
| `salon_id` | INT | FK -> salons(id) | Linked Salon |
| `member_id` | INT | FK -> members(id) | Registered Member |
| `status` | ENUM | NOT NULL | `INTERESTED`, `UPLOADED`, `PAID`, `VERIFIED`, `WITHDRAWN` |
| `payment_method` | ENUM | | `GPAY`, `UPI`, `PAYPAL`, `BANK_TRANSFER`, `DIRECT_TO_ORGANIZER` |
| `payment_ref` | VARCHAR(100) | | Transaction ID / UTR / PayPal Ref |
| `registered_at` | TIMESTAMP | DEFAULT NOW() | Timestamp joined |
| `verified_by_admin` | INT | FK -> members(id) | Admin who approved payment |

#### D. Distinction Ledger (`distinction_ledger`)
| Column | Type | Constraints | Description |
| :--- | :--- | :--- | :--- |
| `id` | UUID | PRIMARY KEY | Ledger Entry |
| `member_id` | INT | FK -> members(id) | Member |
| `salon_id` | INT | FK -> salons(id) | Salon reference |
| `points_awarded` | INT | NOT NULL | +1 for Best Club win (`IIG/p`), or points for awards (`IIG/s`) |
| `award_type` | VARCHAR(100) | | `IIG_P_POINT`, `BEST_CLUB_WIN`, `INDIVIDUAL_MEDAL`, etc. |
| `created_at` | TIMESTAMP | DEFAULT NOW() | Date verified |

---

### 3. Concurrency & Race-Condition Solver

#### The Problem:
WhatsApp is an asynchronous distributed message board with no locking mechanism. If user A and user B fetch message version $N$ at the same second, user A adds their name, user B adds their name, and both submit, the second message completely erases user A's entry.

#### The Solution:
1. **Optimistic Locking via Unique DB Constraints**:
   `UNIQUE(salon_id, member_id)` guarantees a member can never be duplicated in the registration table.
2. **Atomic Headcount Counter**:
   When joining via the Micro-PWA, an atomic SQL increment is performed:
   ```sql
   INSERT INTO registrations (salon_id, member_id, status, registered_at)
   VALUES ($1, $2, 'UPLOADED_AND_PAID', NOW())
   ON CONFLICT (salon_id, member_id) 
   DO UPDATE SET status = EXCLUDED.status, updated_at = NOW();
   ```
3. **Smart Conflict Resolver (for incoming WhatsApp message dumps)**:
   When an admin pastes an incoming message string into the system:
   ```python
   def resolve_whatsapp_roster(raw_text, salon_id):
       parsed_names = extract_numbered_names(raw_text)
       existing_registrations = db.get_registrations(salon_id)
       
       # Set difference ensures no previously recorded name is ever lost
       merged_roster = merge_rosters(existing_registrations, parsed_names)
       db.upsert_registrations(salon_id, merged_roster)
       return generate_clean_whatsapp_broadcast(salon_id)
   ```

---

### 4. Integration with Google Sheets (Two-Way Sync)

Since the IIG executive committee currently relies on Google Sheets (`IIG/p Tracker`, `IIG/s Tracker`, `Main Salon List`), the architecture includes a **Google Sheets Sync Bridge**:
* **Inbound Sync**: Polling Google Sheets API (v4) once every 30 minutes to capture any manual edits made directly in the spreadsheet by committee leaders.
* **Outbound Sync**: When a salon is marked as `WON_BEST_CLUB = TRUE`, the webhook instantly writes rows into the official Google Sheet and recalculates member totals.
* **Zero Disruption Principle**: The committee does not have to throw away their existing Google Sheets. They get an automated real-time assistant that keeps them continuously updated.
