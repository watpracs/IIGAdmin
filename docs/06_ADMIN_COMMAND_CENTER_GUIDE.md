# IIG Admin Command Center: Operational Workflow & Distinction Rules

## Why Admin-First?
Since IIG's global photography community is already comfortable in the **WhatsApp Group**, forcing every member to switch to a web app on day one creates friction. Instead, **IIG Admin Command Center** gives the **Admin Team** (Sadiqur Rahman, Subrata Nath, Mrinal Sen, Maheswaran Karthikeyan, Udayan Sankar Pal, etc.) a single, unified backend that replaces scattered Excel sheets while keeping WhatsApp as the member-facing channel.

---

## Core Admin Workflows

### 1. Managing All Contests (IIG Patronaged + Non-IIG Group Discount)
- **IIG Patronaged / Recognized Contests**: Tagged `is_iig_patronage = True`, with **Salon Chairman** recorded (automatically feeds **IIG/r**).
- **External Club-Discount Contests** (e.g., FIAP/PSA salons without IIG patronage where IIG enters as a club for discounts): Tagged `is_iig_patronage = False`—still tracks participants, `(U/P)` status, and **Best Club Wins** (`IIG/p`).
- **1-Click WhatsApp Roster Import**: Paste any numbered WhatsApp list (e.g., *Uttar Purv International-2026*) using **📥 Paste WA**; the parser normalizes `(U/P)` / `(U)` / `(P)` statuses and auto-registers new photographers into the Members DB without dropping any names.

### 2. Updating Results & Generating Celebration Posts
Once a contest's results are published:
1. Open **🏅 Results & Awards** and select the contest.
2. Check **🏆 IIG Won Best Club / Group Award** if IIG won (automatically credits **+1 `IIG/p` point** to every participant).
3. Mark each photographer's **Accepted** status, **Awards Won** count (automatically credits **`IIG/s`** if the contest has IIG patronage), and **Award Details** (e.g., `Jury Choice + Explorist HM + Explorist Bronze`).
4. Click **🎉 Generate Celebration WA Post** to produce the ready-to-send WhatsApp celebration message.

### 3. Automated 3-Series Distinction Rules
| Series | Eligibility & Fee | Point / Award Rule | Level Ladder |
| :--- | :--- | :--- | :--- |
| **IIG/p** | IIG Members · **Free** (Lapel Pin + eCert) | **+1 pt** per salon where IIG wins Best Club/Group award and member participated | `10`→`IIG/p`, `20`→`IIG/p2` ... `100`→`IIG/p10`, then **+50 pts/level** (`150`→`IIG/p15`, `200`→`IIG/p20`...) |
| **IIG/r** | Salon/Circuit Chairmen · **Free** (Cert + Annual Pin) | **1 credit** per IIG-recognized Salon/Circuit chaired | `10`→`IIG/r1`, `20`→`IIG/r2`, `30`→`IIG/r3` (+10 per level) |
| **IIG/s** | Worldwide · **$70 / ₹3500** (Pin + eCert) | **1 award** per individual award won in IIG-recognized salons/circuits | `10`→`IIG/s`, `20`→`IIG/s2`, `30`→`IIG/s3` (+10 per level). Respects `X` opt-out flag. |

### 4. Pin & eCertificate Dispatch Tracking
The **🎖️ Distinctions (p/r/s)** tab includes a **Dispatch Tracker** (`Pending`, `Sent`, `Returned to Chennai`) so no earned pin or certificate is ever forgotten.
