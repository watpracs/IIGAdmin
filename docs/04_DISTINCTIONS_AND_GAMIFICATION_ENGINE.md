# IIG Distinctions & Gamification Engine: Mechanics & Architecture

---

### 1. Overview of IIG Distinctions

The India International Group (IIG) distinction framework is unique because it combines **collective club excellence** with **individual artistic achievement** and **service to the photography community**.

```
                           ┌──────────────────────────┐
                           │   IIG Distinction Suite  │
                           └─────────────┬────────────┘
         ┌───────────────────────┬───────┴───────────────┬──────────────────────┐
         ▼                       ▼                       ▼                      ▼
    ┌──────────┐           ┌──────────┐            ┌──────────┐           ┌──────────┐
    │  IIG/p   │           │  IIG/s   │            │  IIG/r   │           │   Pins   │
    │(Club Win)│           │(Awards)  │            │(Chairmen)│           │(Pres/Svc)│
    └──────────┘           └──────────┘            └──────────┘           └──────────┘
```

---

### 2. Distinction Breakdown & Business Logic

#### A. IIG/p Distinction (Participation in Best Club Wins)
* **Philosophy**: Photography is often a solitary art, but competing as a club builds team camaraderie. When IIG wins "Best Club" or "Best Group" in an international salon or circuit, all members who participated contributed to that victory.
* **Point Allocation Rule**:
  * Every member who submitted entries to a salon/circuit where IIG wins the **Best Group Award** receives **1 point**.
* **Distinction Ladder**:
  * **10 Points** $\rightarrow$ **IIG/p**
  * **20 Points** $\rightarrow$ **IIG/p2**
  * **30 Points** $\rightarrow$ **IIG/p3**
  * And so on in increments of 10 points.
* **Automated Logic**:
  ```python
  def process_salon_result(salon_id, won_best_club):
      if won_best_club:
          participants = get_registered_participants(salon_id, status="VERIFIED")
          for member in participants:
              add_distinction_point(
                  member_id=member.id,
                  salon_id=salon_id,
                  type="IIG_P",
                  points=1
              )
              check_and_notify_tier_advancement(member.id, category="IIG_P")
  ```

#### B. IIG/s Distinction (Individual Salon Awards)
* **Philosophy**: Honors individual artistic brilliance and award-winning photography in IIG-patronaged salons.
* **Calculation**:
  * Based on cumulative individual awards, medals, and honorable mentions secured by the photographer in salons patronized or recognized by IIG.
  * Members have the option to opt-out if they prefer not to pursue it (`opt_out_iigs = True`).

#### C. IIG/r Distinction (Chairmen Recognition)
* **Philosophy**: Introduced in 2026 to celebrate the unsung heroes of photography salons — the **Salon and Circuit Chairmen**.
  * Chairmen take immense personal, legal, and financial risk to host salons, adhere to strict FIAP/PSA guidelines, and provide platforms for photographers to earn acceptances.
* **Criteria & Levels**:
  * **IIG/r1**: Served as Chairman for **10** IIG-recognized Salons or Circuits.
  * **IIG/r2**: Served as Chairman for **20** Salons or Circuits.
  * **Subsequent Levels**: Each additional 10 Salons/Circuits unlocks the next tier.
* **Cost & Benefits**:
  * 100% Free of charge.
  * Digital and physical Certificate for each level earned.
  * Commemorative custom pin awarded annually.

#### D. The IIG Presidential Pin
* **Criteria**: Awarded strictly to the top individual contributors who helped IIG win the highest number of Best Club/Group Awards throughout the calendar year (Jan 1 to Dec 25).
* **Current 2026 Benchmark**:
  * IIG has won **63+ Best Club awards** in 2026 alone!
  * Top Leaderboard Example:
    1. **Gottfried Catania** — 63/63 wins (100% participation!)
    2. **Alessio R Darmanin** — 53 wins
    3. **Naresh Agrawal** — 46 wins
    4. **Manasi Roy** — 42 wins
    5. **Sunil Vyas** — 42 wins
    6. **Hans-Peter Hornbostel** — 36 wins
    7. **Luigi De Rosa** — 36 wins
    8. **Ramaswami GN** — 35 wins
    9. **Udayan Sankar Pal** — 35 wins
* **Feature in SalonFlow**: Real-time dynamic leaderboard showing live positions, encouraging healthy, friendly competition.

#### E. The IIG Service Pin & Chairman's Honor
* **Criteria**: Discretionary honors bestowed by IIG President (Maheswaran Karthikeyan) and Chairman (Mrinal Sen) upon recommendation by senior administrators (Sadiqur Rahman, Udayan Sankar Pal) for extraordinary dedication to the group.

---

### 3. Gamification & Engagement Mechanics in SalonFlow

To motivate members and increase salon turnout:

1. **The "Discount Unlocker" Progress Bar**:
   * Visual gauge showing: *"3 more participants needed to unlock the ₹1350 bulk discount!"*
   * Triggers community advocacy: Members share the link with their photography friends to cross the finish line together.
2. **Personal Distinction Passport**:
   * Each member has a personalized profile showing:
     * Current IIG/p points and distance to next badge (e.g. `7 / 10 points to IIG/p2`).
     * History of entered salons.
     * Total money saved via IIG group discounts ($320+ saved this year!).
3. **One-Click Shareable Badge**:
   * When an IIG member earns a distinction or IIG wins Best Club, a beautifully rendered social card (Instagram square & story format) is generated automatically.
