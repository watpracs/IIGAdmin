# IIG SalonFlow: Project Roadmap & Implementation Plan

---

### 1. Phased Rollout Strategy (Change Management)

In volunteer and cultural organizations like the India International Group (IIG), member demographics range from tech-savvy young creators to revered senior master photographers across multiple countries. 

> [!IMPORTANT]
> **Adoption Principle**: A top-down mandate forcing everyone to download an app or log into an unfamiliar portal will face resistance. The system must adapt to their existing habits (WhatsApp), while providing a dramatically faster, 10x better experience.

```mermaid
timeline
    title IIG SalonFlow Implementation Roadmap
    Phase 1 (Week 1 - 2) : Admin Assistant CLI & WhatsApp Formatter : Clean JSON Data Ingestion : Database Foundation
    Phase 2 (Week 3 - 4) : 1-Tap Mobile Micro-Portal (PWA) : Live Headcount Thermometer : 1-Click WhatsApp Broadcast Generator
    Phase 3 (Week 5 - 6) : Google Sheets Two-Way Sync : Automated Distinction Ledger : Presidential Pin Leaderboard
    Phase 4 (Week 7+)    : WhatsApp Bot / Interactive Polls : Automated Salon Result Scraping : Digital Certificate Generation
```

---

### 2. Detailed Work Breakdown Structure (WBS)

#### Phase 1: Rapid Wins for Organizers (Weeks 1 – 2)
* **Objective**: Remove the administrative burden of parsing, fixing, and formatting WhatsApp messages immediately.
* **Deliverables**:
  1. **Master Salon Database**: 189+ Salons imported from Excel into structured JSON/SQLite schema.
  2. **Smart List Assistant CLI / Web Utility**:
     * Admins paste whatever messy text comes in WhatsApp.
     * System automatically:
       * Identifies salon name, closing date, fees, conditions.
       * Cleans and normalizes participant names (e.g. `gottfried catania (u/p)` -> `Gottfried Catania [Uploaded & Paid]`).
       * Detects any missing names compared to the prior broadcast.
       * Outputs the exact, perfectly numbered WhatsApp text ready to copy-paste back.

#### Phase 2: Frictionless Member Portal (Weeks 3 – 4)
* **Objective**: Eliminate the need for members to copy-paste the whole message in WhatsApp.
* **Deliverables**:
  1. **Mobile Micro-Portal (PWA)**:
     * Fast, lightweight single-page web app optimized for mobile smartphones.
     * Every salon announcement in WhatsApp gets a clean link: `👉 Join / View Status: https://iig.photos/s/173`
     * When tapped, the member sees:
       * Salon Title, Patronage badges (PSA, FIAP, IIG).
       * Deadline countdown timer.
       * **Headcount Progress Bar**: e.g., *"16 / 20 Registered — 4 more needed to lock in INR 1350 / USD 34!"*
       * Quick Search / Autocomplete by Name or IIG Member ID.
       * One-tap buttons: `[I Have Uploaded]` `[I Have Paid]`.
  2. **Admin Verification Dashboard**:
     * Admins see a single dashboard showing who has paid via GPay, UPI, or PayPal.
     * One-click "Verify & Lock" button.
     * Generates the final participant list file formatted for circuit chairmen.

#### Phase 3: Distinction & Recognition Engine (Weeks 5 – 6)
* **Objective**: Automate calculation of IIG/p, IIG/s, and Presidential Pin leaderboards.
* **Deliverables**:
  1. **Two-Way Google Sheets Sync**:
     * Automatically keeps the official Google Sheets updated in real-time.
  2. **Distinction Ledger**:
     * When an admin marks "IIG Won Best Club" on a completed salon, the system awards +1 point to every participant.
     * Notifies members: *"Congratulations! You just earned 1 point for Mothers Mercy Circuit. You now have 9 points — 1 more needed for IIG/p!"*
  3. **Live Presidential Pin & Service Pin Leaderboard**:
     * Visual leaderboard celebrating top participants (Gottfried Catania, Alessio R Darmanin, Manasi Roy, etc.).

#### Phase 4: Full Automation & Expansion (Week 7+)
* **Objective**: Self-operating salon notifications and automated result ingestion.
* **Deliverables**:
  1. **WhatsApp Cloud Bot / Twilio**:
     * Interactive WhatsApp list messages and automated deadline reminders (3 days before closing, 24 hours before closing).
  2. **Chairman Recognition Portal (IIG/r)**:
     * Dedicated view tracking how many salons each organizer has hosted under IIG patronage.
  3. **Digital Distinction Certificates**:
     * High-resolution, downloadable PDF certificates when milestones are achieved.

---

### 3. Risk Matrix & Mitigations

| Risk | Likelihood | Impact | Mitigation Strategy |
| :--- | :---: | :---: | :--- |
| **Elderly members reluctant to use a website** | High | Medium | Keep WhatsApp copy-paste supported! The admin assistant tool lets admins paste any text an elderly member sends, and the system merges it instantly. |
| **Duplicate names due to slight spelling differences** | Medium | Medium | Fuzzy name matching (`RapidFuzz` / Levenshtein distance) maps `"Narendu Ghosh"` and `"NARENDU GHOSH"` to the exact same canonical member ID. |
| **Currency and Payment confusion (INR vs USD/EUR)** | High | High | Display separate payment instructions side-by-side (UPI/GPay for Indian members, PayPal for international members) with copy-to-clipboard for UPI/PayPal IDs. |
| **Sudden Deadline Extensions by Salon Organizers** | High | Low | Admins can update the closing date with one tap in the portal, which automatically regenerates the WhatsApp reminder with `(EXTENDED)`. |
