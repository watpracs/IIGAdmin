"""
IIG SalonFlow - Distinction Calculation Engine (IIG/p, IIG/r, IIG/s)
Implements the exact official rules for India International Group distinctions.
"""


def calc_iig_p_level(points: int) -> str:
    """
    IIG/p (Free, IIG Members):
    - 1 point per salon where IIG wins Best Club/Group award and member participated.
    - 10 pts -> IIG/p, 20 pts -> IIG/p2, ..., 100 pts -> IIG/p10
    - After IIG/p10 (100 pts), +50 pts per level:
      150 pts -> IIG/p15, 200 pts -> IIG/p20, 250 pts -> IIG/p25, etc.
    """
    if points < 10:
        return "None"
    if points < 100:
        tier = points // 10
        return "IIG/p" if tier == 1 else f"IIG/p{tier}"
    if points < 150:
        return "IIG/p10"
    extra_steps = (points - 100) // 50
    level_num = 10 + (extra_steps * 5)
    return f"IIG/p{level_num}"


def next_iig_p_target(points: int) -> tuple[str, int]:
    """Return (next_level_name, points_needed)."""
    if points < 10:
        return "IIG/p", 10 - points
    if points < 100:
        next_tier = (points // 10) + 1
        return f"IIG/p{next_tier}", (next_tier * 10) - points
    extra_steps = (points - 100) // 50
    next_level_num = 10 + ((extra_steps + 1) * 5)
    next_threshold = 100 + ((extra_steps + 1) * 50)
    return f"IIG/p{next_level_num}", next_threshold - points


def calc_iig_r_level(chaired_count: int) -> str:
    """
    IIG/r (Free, Chairmen of IIG-recognized Salons/Circuits):
    - 10 salons -> IIG/r1
    - 20 salons -> IIG/r2
    - Additional 10 salons per level -> IIG/r3, IIG/r4, ...
    """
    if chaired_count < 10:
        return "None"
    tier = chaired_count // 10
    return f"IIG/r{tier}"


def next_iig_r_target(chaired_count: int) -> tuple[str, int]:
    """Return (next_level_name, salons_needed)."""
    next_tier = (chaired_count // 10) + 1
    return f"IIG/r{next_tier}", (next_tier * 10) - chaired_count


def calc_iig_s_level(awards_count: int, opt_out: bool = False) -> str:
    """
    IIG/s (Open worldwide, $70 or INR 3500):
    - 10 individual awards in IIG-recognized salons/circuits -> IIG/s
    - Each additional 10 awards -> IIG/s2, IIG/s3, ...
    """
    if opt_out or awards_count < 10:
        return "Opted Out" if opt_out else "None"
    tier = awards_count // 10
    return "IIG/s" if tier == 1 else f"IIG/s{tier}"


def next_iig_s_target(awards_count: int, opt_out: bool = False) -> tuple[str, int]:
    """Return (next_level_name, awards_needed)."""
    if opt_out:
        return "Opted Out", 0
    if awards_count < 10:
        return "IIG/s", 10 - awards_count
    next_tier = (awards_count // 10) + 1
    return f"IIG/s{next_tier}", (next_tier * 10) - awards_count
