# IIG SalonFlow 📸
### The Operational Modernization Platform for India International Group (IIG)
**Website**: [indiainternationalgroup.com](https://indiainternationalgroup.com/)

---

## 🌟 Overview & Purpose

**India International Group (IIG)** coordinates participation in over 200+ international photography circuits/salons annually, helping Indian and international photographers secure prestigious distinctions (**IIG/p**, **IIG/s**, **IIG/r**, **Presidential Pin**, **Service Pin**), claim **Best Club / Group** awards, and unlock bulk entry discounts (saving photographers 30% to 50% on salon entry fees).

**IIG SalonFlow** solves the core operational bottleneck: transitioning from error-prone WhatsApp copy-paste message chains and scattered spreadsheets into an online, internet-backed, single-source-of-truth platform where admins can easily add competitions, directly push formatted messages to WhatsApp with 1-click join links, and track real-time progress.

---

## 📁 Workspace Directory Structure

```
d:\IIG/
├── README.md                                  <-- You are here
├── app/                                       <-- Production Fullstack Web Application
│   ├── server.py                              <-- Flask Web App & REST API Engine
│   ├── iig_salonflow.db                       <-- Embedded SQLite Master DB (189 Salons)
│   ├── requirements.txt                       <-- Python Cloud Dependencies
│   └── Procfile                               <-- 1-Click Cloud Deployment (Render/Railway)
├── docs/                                      <-- Architectural & Strategic Specs
│   ├── 01_EXECUTIVE_SUMMARY_AND_VISION.md     <-- Problem analysis & stakeholder needs
│   ├── 02_SYSTEM_ARCHITECTURE_AND_SPECS.md   <-- DB models, APIs, concurrency engine
│   ├── 03_ROADMAP_AND_IMPLEMENTATION_PLAN.md  <-- 4-phase rollout & change management
│   ├── 04_DISTINCTIONS_AND_GAMIFICATION_ENGINE.md <-- IIG/p, IIG/s, IIG/r, Pin rules
│   └── 05_CLOUD_HOSTING_AND_DEPLOYMENT_GUIDE.md   <-- Supabase + Cloud Hosting Guide
├── data/
│   ├── raw/MAIN_SALON_CIRCUIT_LIST_OF_IIG_2026.xlsx  <-- Master 2026 Excel list
│   └── processed/
│       ├── salons_2026.json                   <-- 189 Parsed Salons in structured JSON
│       └── schema.sql                         <-- PostgreSQL/SQLite Database Schema
└── prototypes/
    ├── web-portal/index.html                  <-- Standalone Interactive Frontend Prototype
    └── whatsapp_tool/whatsapp_roster_manager.py <-- WhatsApp Parser & Conflict Resolver CLI
```

---

## 🚀 Quick Start: Running the Real Online App

### 1. Launch the Server Locally
From PowerShell in `d:\IIG\app`:
```powershell
python server.py
```
Open **`http://localhost:5000`** in any browser.

**Key Features Available Immediately:**
- **189 Preloaded Salons**: Seeded directly from the master 2026 Excel sheet.
- **➕ Add New Competition (Admin)**: Form to add title, closing date, discount fee, threshold, website, and patronage.
- **🚀 Push to WhatsApp**: Generates formatted broadcast message with the direct clickable link and opens WhatsApp with 1 click.
- **➕ Join Circuit**: Photographers can add their name and toggle `(U/P)` status; updates the counter in real time.

### 2. Deploying to the Internet for Free
Follow the step-by-step instructions in [`05_CLOUD_HOSTING_AND_DEPLOYMENT_GUIDE.md`](file:///d:/IIG/docs/05_CLOUD_HOSTING_AND_DEPLOYMENT_GUIDE.md) to host your database on **Supabase** (free managed PostgreSQL) and the web app on **Render.com** or **Railway** in under 5 minutes.
