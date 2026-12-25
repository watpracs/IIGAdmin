# IIG SalonFlow: Cloud Architecture & WhatsApp Push Guide
## How to Store All Data Online and Automate WhatsApp Broadcasts

---

### 1. Cloud Architecture Overview

To transition from local spreadsheets to a 24/7 internet-hosted system accessible by photographers worldwide:

```mermaid
flowchart TD
    subgraph AdminsAndMembers["Admins & Photographers Worldwide"]
        Admin[IIG Admin Phone / PC]
        Member[Member Phone / Desktop]
        WA[IIG WhatsApp Group]
    end

    subgraph CloudHosting["Cloud Application Tier (Free Tier Available)"]
        Web[IIG SalonFlow App: Vercel / Render / Railway]
        APIs[REST API & Real-Time Sync Engine]
    end

    subgraph CloudDatabase["Internet Database Tier (Free Managed Postgres)"]
        DB[(Supabase / Neon PostgreSQL Cloud DB)]
    end

    Admin -->|Adds New Competition| Web
    Admin -->|Click 'Push to WhatsApp'| WA
    WA -->|Members click link inside WhatsApp| Web
    Member -->|1-Tap Join: Uploaded & Paid| Web
    Web <--> APIs <--> DB
```

---

### 2. Storing Data & Progress on the Internet (Cloud Database)

#### Recommended Architecture: Supabase + Render / Vercel (100% Free Tier)
* **Supabase** provides:
  * A hosted PostgreSQL database in the cloud.
  * Real-time WebSockets (when Chamara clicks "Join", everyone else's screen updates the progress bar instantly without refreshing!).
  * Automatic daily cloud backups.
  * Web dashboard where admins can view, search, and edit data directly like a spreadsheet.

#### 3-Step Setup for Supabase:
1. Go to [supabase.com](https://supabase.com) and create a free project named `iig-salonflow`.
2. Open the **SQL Editor** in Supabase and paste the provided [`d:\IIG\data\processed\schema.sql`](file:///d:/IIG/data/processed/schema.sql).
3. Copy your project connection URL (`postgresql://postgres:[PASSWORD]@db.[REF].supabase.co:5432/postgres`) and set it as an environment variable:
   ```bash
   DATABASE_URL=postgresql://postgres:[PASSWORD]@db.[REF].supabase.co:5432/postgres
   ```

---

### 3. How Admins Enter New Competitions Easily

Admins can enter new salons through the modern Web UI:

1. Click the **"➕ Add New Competition"** button in the header.
2. Enter:
   * **Competition Name**: e.g., *"Mothers Mercy Circuit-2026"*
   * **Website**: `https://mothersmercy.drikkon.com/`
   * **Closing Date**: `16th October 2026`
   * **Discounted Fee**: `USD 34 or INR 1350`
   * **Target Threshold**: `20`
   * **Patronage**: `PSA / IIG`
3. Click **"Save to Cloud Database"**.
4. The competition is instantly live on the web and ready to be broadcast.

---

### 4. How the Direct WhatsApp Push Works

There are three ways to push announcements to WhatsApp:

#### Method A: Instant 1-Click WhatsApp Direct Push (Recommended — Zero Cost, Zero Approval)
* **How it works**: Uses the standard WhatsApp API deep-link:
  ```
  https://api.whatsapp.com/send?text=[URL_ENCODED_MESSAGE]
  ```
* **User Experience**:
  1. Admin clicks **"🚀 Push to WhatsApp"** on any salon card.
  2. A preview modal appears showing the formatted text and the live join link (e.g. `https://iig.photos/s/173`).
  3. Admin clicks **"🟢 Direct Send via WhatsApp"**.
  4. WhatsApp automatically opens (WhatsApp Web on desktop, or WhatsApp App on iPhone/Android).
  5. Admin selects the **IIG WhatsApp Group** and clicks **Send**.
  6. The complete formatted roster, threshold count, and 1-click join link are posted in 2 seconds!

#### Method B: Automated Linked Device Bot (`whatsapp-web.js` / Baileys)
* **How it works**: A lightweight background Node.js service links to an IIG admin's phone via QR code once.
* **User Experience**:
  * Whenever an admin clicks "Broadcast to Group", the server sends the message directly into the IIG WhatsApp group chat with zero manual intervention.

#### Method C: Meta WhatsApp Cloud API (Official Business API)
* Uses Meta's Graph API (`https://graph.facebook.com/v18.0/[PHONE_NUMBER_ID]/messages`).
* Sends templated broadcast messages directly to members' WhatsApp numbers without risk of bans.

---

### 5. Deploying the Application to the Internet for Free

You can deploy the complete fullstack application in `d:\IIG\app\` in under 5 minutes:

#### Deploying on Render.com (Free Web Service):
1. Create a free account on [render.com](https://render.com).
2. Connect your GitHub repository containing the `d:\IIG` folder.
3. Set the build and start commands:
   * **Build Command**: `pip install -r requirements.txt`
   * **Start Command**: `gunicorn -w 2 -b 0.0.0.0:$PORT server:app` (or `python server.py`)
4. Your application will be live at `https://iig-salonflow.onrender.com`!
