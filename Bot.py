import sys
import time
import json
import os
import re
import threading
import unicodedata
from itertools import combinations
from concurrent.futures import ThreadPoolExecutor, as_completed
import requests
import numpy as np
from scipy.stats import norm, poisson
from datetime import datetime, timedelta, timezone
import pytz

# ==========================================
# 1. CREDENTIALS & V17.6 CONFIGURATION
# ==========================================
DISCORD_WEBHOOK_URL = os.getenv("DISCORD_WEBHOOK_URL", "").strip()
DISCORD_WEBHOOK_URL_2 = os.getenv("DISCORD_WEBHOOK_URL_2", "").strip()

DISCORD_WEBHOOKS = {}
if DISCORD_WEBHOOK_URL:
    DISCORD_WEBHOOKS["primary"] = DISCORD_WEBHOOK_URL
if DISCORD_WEBHOOK_URL_2:
    DISCORD_WEBHOOKS["secondary"] = DISCORD_WEBHOOK_URL_2

NEW_PAID_ODDS_KEY = "b7d67c68e4dd79b7bc22fb02f8d82e73"
_env_odds_key = os.getenv("THE_ODDS_API_KEY", "").strip()
THE_ODDS_API_KEY = (
    NEW_PAID_ODDS_KEY
    if (not _env_odds_key or _env_odds_key == "9ecb23956a7654b951782fd28ec3a8b5")
    else _env_odds_key
)

# Market Toggles (V17.6: Weekly Auto-Recap + Green-Only 1Q + Calibrated 1H/1Q + -320 Builders)
SCAN_BUILDER_PARLAYS = True   # Active: 2 Daily Full-Slate Builder Parlays (9/10 + 60% Szn + Good Matchup)
SCAN_FULL_GAME = False        # Paused: Full-Game Spreads & Totals
SCAN_HALVES_QUARTERS = True   # Active: 1st Half & 1st Quarter Spreads & Totals (90m Window)
SCAN_PLAYER_PROPS = False     # Paused: Full-Game Single Player Props
SCAN_PRA_AND_3PM = False      # Only applies when SCAN_PLAYER_PROPS = True
SCAN_Q1_PLAYER_PROPS = True   # Active: Green-Only 1Q Starter Props (7/10 L10, 4/5 L5, 60% Szn, 90m Window)

# Season Gate, Trade Cooldown, Starter Warning & Star-Rest Controls
SEASON_START_DATE = "2026-10-20"       # Pulls full regular-season logs from opening night onward
MIN_SEASON_HIT_RATE = 0.60             # Player must hit the posted line in >= 60% of season games
TRADE_COOLDOWN_GAMES = 5               # Blocks ALL 1Q props for a team for 5 games after trading for a starter
NORMAL_STARTER_TEAM_L10_MIN_PCT = 0.50 # Warn if player hasn't started > 50% (6+/10) of team's L10 games
# Optional instant override if breaking trade news hits before ESPN updates rosters:
# Example: MANUAL_TRADED_STARTERS = {"Chicago Bulls": "2026-12-22"}
MANUAL_TRADED_STARTERS = {}

STAR_REST_MIN_PTS = 18.0          # Star threshold for rest notes (18+ PPG, 28+ PRA, or 7+ AST / 10+ REB starter)
STAR_REST_MIN_PRA = 28.0

# Builder Parlay Configuration
MAX_BUILDERS_PER_DAY = 2         # Max 2 non-overlapping builders per day across entire slate
BUILDER_MIN_LEGS = 2             # Minimum legs per builder parlay
BUILDER_MAX_LEGS = 4             # Maximum legs per builder parlay
BUILDER_MIN_PARLAY_ODDS = -110   # Minimum combined odds (-110 or better)
BUILDER_MAX_PARLAY_ODDS = 260    # Soft ceiling (+260) to keep builders realistic
BUILDER_MIN_L10_HITS = 9         # Strict >= 9/10 full-game L10 hit rate
BUILDER_MIN_LEG_ODDS = -320      # Tightened to -320 to avoid heavy-chalk landmines
BUILDER_MAX_LEG_ODDS = -115      # Steepest allowed alt leg (-115)
BUILDER_BOOK_PRIORITY = ["fanduel", "draftkings", "hardrockbet"]
BUILDER_MARKETS_LIST = (
    "player_points_alternate,player_rebounds_alternate,"
    "player_assists_alternate,player_threes_alternate"
)
BUILDER_SWEEP_RETRY_SECONDS = 3600   # If < 2 builders found, wait 60 mins before re-sweeping
BUILDER_PRE_FIRST_TIP_MINUTES = 240  # Start full-slate builder sweep within 4h of earliest tip

# Pre-Tip Window & Matinee Scheduling Controls
PRE_TIP_SCAN_WINDOW_MINUTES = 90 # 1Q Props & 1Q/1H Totals scan within 90 mins of tip-off
MATINEE_CUTOFF_HOUR_CT = 17.5    # Games tipping at/before 5:30 PM CST activate Matinee Shift
MATINEE_STOP_HOUR_CT = 16.08     # Matinee Shift exits cleanly by 4:05 PM CST before Evening Shift

# Calibrated EV, Dislocation, Hit-Rate, Juice & Flat Sizing Controls
FLAT_BET_UNITS = 1.0              # Flat 1.0u per play across all markets
MIN_EDGE_TEAM_MARKETS = 0.110     # 11.0% EV for 1Q/1H Spreads (and FG Spreads if re-enabled)
MIN_EDGE_PERIOD_TOTAL = 0.065     # 6.5% EV for 1Q/1H Totals (paired with 4.5-pt cap & 0.90 shrinkage)
MAX_PERIOD_TOTAL_DISLOCATION = 4.5 # Blocks 1Q/1H Totals disagreeing with consensus by > 4.5 pts
MIN_EDGE_FG_TOTAL = 0.050         # 5.0% Calibrated EV for FG Totals (if re-enabled)
MAX_FG_TOTAL_DISLOCATION = 6.5    # Blocks FG Totals disagreeing with consensus by > 6.5 pts
MIN_EDGE_PLAYER_PROPS = 0.065     # 6.5% Calibrated EV for FG Props (if re-enabled)
MAX_FG_PROP_GAP_PCT = 0.22        # Blocks FG Props where projection deviates > 22% from line
MIN_Q1_L10_HITS = 7               # Strictly for 1Q Starter Props (>= 7 hits in Last 10 games)
MIN_Q1_L5_HITS = 4                # Must ALSO hit >= 4 of Last 5 games (both required)
MAX_FG_PROP_JUICE = -140          # Blocks heavily juiced FG props (e.g., -146)
MAX_Q1_PROP_JUICE = -135          # Tightened to -135 for flat 1u profitability
MAX_FG_PROPS_PER_DAY = 5          # Caps daily slate to top 5 highest-EV FG props (if re-enabled)

# 10 Valid Bookmakers across US / US2 / EU = exactly 1 region credit in The Odds API
# (Do NOT pass 'regions' param when specifying cross-region 'bookmakers')
BOOKMAKERS_LIST = (
    "fanduel,draftkings,betmgm,williamhill_us,fanatics,"
    "espnbet,betrivers,hardrockbet,bovada,pinnacle"
)
PLAYABLE_US_BOOKS = {
    "fanduel", "draftkings", "betmgm", "williamhill_us",
    "fanatics", "espnbet", "betrivers", "hardrockbet", "bovada"
}
BOOK_LABELS = {
    "fanduel": "FD",
    "draftkings": "DK",
    "betmgm": "MGM",
    "williamhill_us": "CZR",
    "fanatics": "FAN",
    "espnbet": "ESPN",
    "betrivers": "BR",
    "hardrockbet": "HR",
    "bovada": "BOV",
    "pinnacle": "PIN"
}

MAX_DEEP_SCAN_GAMES_PER_RUN = 15 # Scans full slate (up to 15 games) per pass
LOOKBACK_DAYS_FOR_STATS = 30     # 30-day rolling window for live pace, DvP, and team splits

# Minimum Prop Line & Minutes Filters
MIN_PROP_LINE_PTS = 7.5
MIN_PROP_LINE_OTHER = 3.5
MIN_PROP_LINE_3PM = 1.5
MIN_FG_PROP_AVG_MINUTES = 24.0   # Core 24+ MPG starters only for Full-Game props
MIN_STARTER_AVG_MINUTES = 22.0   # Verified starter threshold for 1Q props & Builders

TRACKER_FILE = "tracked_all_markets.json"
LIVE_STATS_CACHE_FILE = "live_nba_stats_cache.json"
RECAP_POSTED_FILE = "daily_recaps_posted.json"
CACHE_SCHEMA_VERSION = "v17_4_szn_trade_rest_starter_warn"

SCORE_CHECK_SECONDS = 300     # Checks ESPN scores every 5 mins (FREE)
FANDUEL_SCAN_SECONDS = 1800   # Rescans every 30 mins (guarantees 2-3 passes inside 90-min window)
MAX_RUNTIME_SECONDS = 19800   # Clean exit at 5h 30m so GitHub Actions commits JSON state before 6h kill

_LAST_BUILDER_SWEEP_TS = 0.0
_THREAD_LOCAL = threading.local()

NBA_STD_DEV_TOTAL = 16.0
NBA_STD_DEV_SPREAD = 12.5
NBA_STD_DEV_H1_TOTAL = 11.5
NBA_STD_DEV_H1_SPREAD = 8.8
NBA_STD_DEV_Q1_TOTAL = 8.2
NBA_STD_DEV_Q1_SPREAD = 6.2
DEFAULT_HCA = 2.2
SPREAD_SHRINKAGE = 0.78       # Applied to true Net Rating differential (no double-halving)
PERIOD_TOTAL_SHRINKAGE = 0.90 # Light 10% league-avg regression (prevents artificial 1H Under bias)

# Venue-Specific Home Court Advantage (Altitude & Elite Home Tiers)
TEAM_HCA = {
    "Denver Nuggets": 3.6,
    "Utah Jazz": 3.1,
    "Boston Celtics": 2.6,
    "Oklahoma City Thunder": 2.5,
    "Minnesota Timberwolves": 2.4,
    "Cleveland Cavaliers": 2.4,
    "Golden State Warriors": 2.4,
    "New York Knicks": 2.4
}

DIVIDER = "⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯"

TEAM_ABBR = {
    "Atlanta Hawks": "ATL", "Boston Celtics": "BOS", "Brooklyn Nets": "BKN",
    "Charlotte Hornets": "CHA", "Chicago Bulls": "CHI", "Cleveland Cavaliers": "CLE",
    "Dallas Mavericks": "DAL", "Denver Nuggets": "DEN", "Detroit Pistons": "DET",
    "Golden State Warriors": "GSW", "Houston Rockets": "HOU", "Indiana Pacers": "IND",
    "Los Angeles Clippers": "LAC", "LA Clippers": "LAC", "Los Angeles Lakers": "LAL",
    "Memphis Grizzlies": "MEM", "Miami Heat": "MIA", "Milwaukee Bucks": "MIL",
    "Minnesota Timberwolves": "MIN", "New Orleans Pelicans": "NOP", "New York Knicks": "NYK",
    "Oklahoma City Thunder": "OKC", "Orlando Magic": "ORL", "Philadelphia 76ers": "PHI",
    "Phoenix Suns": "PHX", "Portland Trail Blazers": "POR", "Sacramento Kings": "SAC",
    "San Antonio Spurs": "SAS", "Toronto Raptors": "TOR", "Utah Jazz": "UTA",
    "Washington Wizards": "WAS"
}

def get_thread_session():
    if not hasattr(_THREAD_LOCAL, "session"):
        _THREAD_LOCAL.session = requests.Session()
    return _THREAD_LOCAL.session

def get_abbr(team_name):
    return TEAM_ABBR.get(team_name, team_name[:3].upper())

def get_team_hca(home_team):
    return TEAM_HCA.get(home_team, DEFAULT_HCA)

def normalize_name(name):
    if not name:
        return ""
    clean = unicodedata.normalize("NFKD", str(name)).encode("ASCII", "ignore").decode("utf-8")
    clean = clean.replace(".", "").replace("'", "").strip().lower()
    for suffix in [" jr", " sr", " iii", " ii", " iv"]:
        if clean.endswith(suffix):
            clean = clean[:-len(suffix)].strip()
    return clean

def normalize_team_name(name):
    if not name:
        return ""
    raw = str(name).strip()
    if raw == "LA Clippers":
        return "Los Angeles Clippers"
    if raw in TEAM_ABBR and raw != "LA Clippers":
        return raw
    raw_lower = raw.lower()
    abbr_overrides = {
        "gs": "Golden State Warriors",
        "no": "New Orleans Pelicans",
        "ny": "New York Knicks",
        "sa": "San Antonio Spurs",
        "utah": "Utah Jazz",
        "wsh": "Washington Wizards"
    }
    if raw_lower in abbr_overrides:
        return abbr_overrides[raw_lower]
    for full_name, abbr in TEAM_ABBR.items():
        if full_name == "LA Clippers":
            continue
        if raw.upper() == abbr or raw_lower == full_name.lower() or full_name.lower().endswith(" " + raw_lower):
            return full_name
    return raw

def parse_minutes(val):
    if val is None:
        return 0.0
    try:
        s = str(val).strip()
        if ":" in s:
            parts = s.split(":")
            return float(parts[0]) + (float(parts[1]) / 60.0)
        return float(s)
    except:
        return 0.0

def format_stat_val(val):
    try:
        f = float(val)
        return str(int(f)) if f.is_integer() else f"{f:.1f}"
    except:
        return str(val)

def load_json(filename, default_val):
    if os.path.exists(filename):
        try:
            with open(filename, "r") as f:
                return json.load(f)
        except:
            return default_val
    return default_val

def save_json(filename, data):
    with open(filename, "w") as f:
        json.dump(data, f, indent=2)

def american_to_implied_prob(odds_val):
    try:
        odds = float(odds_val)
        return abs(odds) / (abs(odds) + 100.0) if odds < 0 else 100.0 / (odds + 100.0)
    except:
        return 0.5238

def american_to_decimal(odds_val):
    try:
        odds = float(odds_val)
        return (1.0 + (100.0 / abs(odds))) if odds < 0 else (1.0 + (odds / 100.0))
    except:
        return 1.9091

def decimal_to_american(dec_val):
    try:
        d = float(dec_val)
        if d <= 1.001:
            return -10000
        if d >= 2.0:
            return int(round((d - 1.0) * 100.0))
        return int(round(-100.0 / (d - 1.0)))
    except:
        return -110

def profit_per_unit(odds_val):
    try:
        odds = float(odds_val)
        return (100.0 / abs(odds)) if odds < 0 else (odds / 100.0)
    except:
        return 0.9091

def fetch_today_espn_schedule_ct():
    """
    Fetches today's NBA slate from ESPN's free scoreboard.
    Returns list of dicts: {short_name, dt_utc, dt_ct, state} or None on request error.
    """
    central_tz = pytz.timezone("America/Chicago")
    now_ct = datetime.now(timezone.utc).astimezone(central_tz)
    today_espn = now_ct.strftime("%Y%m%d")
    today_iso = now_ct.strftime("%Y-%m-%d")
    url = f"https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard?dates={today_espn}"
    try:
        res = requests.get(url, timeout=10)
        if res.status_code != 200:
            return None
        data = res.json()
        games = []
        for ev in data.get("events", []):
            date_raw = ev.get("date", "")
            if not date_raw:
                continue
            dt_utc = datetime.fromisoformat(date_raw.replace("Z", "+00:00"))
            dt_ct = dt_utc.astimezone(central_tz)
            if dt_ct.strftime("%Y-%m-%d") != today_iso:
                continue
            state = ev.get("status", {}).get("type", {}).get("state", "pre")
            games.append({
                "short_name": ev.get("shortName", "NBA Game"),
                "dt_utc": dt_utc,
                "dt_ct": dt_ct,
                "state": state
            })
        return games
    except:
        return None

def is_espn_slate_complete_for_date(d_str):
    """
    Matinee & Weekly Recap Guard: Verifies via ESPN's free scoreboard that every NBA game
    scheduled on d_str (YYYY-MM-DD) has finished ('post') before firing a recap.
    """
    central_tz = pytz.timezone("America/Chicago")
    today_ct_str = datetime.now(timezone.utc).astimezone(central_tz).strftime("%Y-%m-%d")
    espn_date = d_str.replace("-", "")
    url = f"https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard?dates={espn_date}"
    try:
        res = requests.get(url, timeout=10)
        if res.status_code != 200:
            return d_str < today_ct_str
        data = res.json()
        for ev in data.get("events", []):
            date_raw = ev.get("date", "")
            if date_raw:
                ev_ct_str = (
                    datetime.fromisoformat(date_raw.replace("Z", "+00:00"))
                    .astimezone(central_tz)
                    .strftime("%Y-%m-%d")
                )
                if ev_ct_str != d_str:
                    continue
            st_type = ev.get("status", {}).get("type", {})
            state = st_type.get("state", "pre")
            st_name = str(st_type.get("name", "")).upper()
            if state != "post" and "POSTPONED" not in st_name and "CANCELED" not in st_name:
                return False
        return True
    except:
        return d_str < today_ct_str

def has_early_games_today():
    """Returns (has_early, early_labels) for any game tipping at or before 5:30 PM CST."""
    games = fetch_today_espn_schedule_ct()
    if games is None:
        return False, []
    early_labels = []
    for g in games:
        tip_hour_ct = g["dt_ct"].hour + (g["dt_ct"].minute / 60.0)
        if tip_hour_ct <= MATINEE_CUTOFF_HOUR_CT and g["state"] != "post":
            t_str = g["dt_ct"].strftime("%-I:%M%p").lower()
            early_labels.append(f"{g['short_name']} ({t_str})")
    return bool(early_labels), early_labels

def has_game_in_pre_tip_window(buffer_minutes=15):
    """
    Uses ESPN's free schedule to check whether any unstarted game today is within
    (PRE_TIP_SCAN_WINDOW_MINUTES + buffer_minutes) of tip-off before spending Odds API credits.
    """
    games = fetch_today_espn_schedule_ct()
    if games is None:
        return True
    now_utc = datetime.now(timezone.utc)
    max_window = PRE_TIP_SCAN_WINDOW_MINUTES + buffer_minutes
    for g in games:
        if g["state"] != "pre":
            continue
        mins_until_tip = (g["dt_utc"] - now_utc).total_seconds() / 60.0
        if 0 < mins_until_tip <= max_window:
            return True
    return False

def should_run_builder_sweep_now():
    """Returns True if the earliest unstarted game today is within 4 hours of tip-off."""
    games = fetch_today_espn_schedule_ct()
    if games is None:
        return True
    now_utc = datetime.now(timezone.utc)
    upcoming_mins = [
        (g["dt_utc"] - now_utc).total_seconds() / 60.0
        for g in games
        if g["state"] == "pre" and (g["dt_utc"] - now_utc).total_seconds() > 0
    ]
    if not upcoming_mins:
        return False
    return min(upcoming_mins) <= BUILDER_PRE_FIRST_TIP_MINUTES

def extract_fanduel_and_consensus(bookmakers_list):
    """Separates FanDuel markets from other major books to build de-vigged consensus."""
    fd_markets = []
    other_books = []
    for b in bookmakers_list or []:
        if b.get("key") == "fanduel":
            fd_markets = b.get("markets", [])
        else:
            other_books.append(b)
    return fd_markets, other_books

def get_devigged_total_or_prop_consensus(other_books, market_key, pick_dir, fd_line, player_name=None):
    """
    Returns (weighted_consensus_line, weighted_devigged_win_prob) across comparison books.
    Gives Pinnacle 2.0x sharp weight when available.
    """
    pts = []
    pts_w = []
    devig_probs = []
    probs_w = []
    target_norm = normalize_name(player_name) if player_name else None

    for b in other_books:
        b_weight = 2.0 if b.get("key") == "pinnacle" else 1.0
        for m in b.get("markets", []):
            if m.get("key") != market_key:
                continue
            over_o = None
            under_o = None
            for o in m.get("outcomes", []):
                if target_norm and normalize_name(o.get("description", "")) != target_norm:
                    continue
                if o.get("name") == "Over" and "point" in o:
                    over_o = o
                elif o.get("name") == "Under" and "point" in o:
                    under_o = o
            if over_o and under_o:
                b_line = float(over_o["point"])
                pts.append(b_line)
                pts_w.append(b_weight)
                p_over_raw = american_to_implied_prob(over_o["price"])
                p_under_raw = american_to_implied_prob(under_o["price"])
                tot_vig = p_over_raw + p_under_raw
                if tot_vig > 0:
                    fair_over = p_over_raw / tot_vig
                    fair_pick = fair_over if pick_dir == "Over" else (1.0 - fair_over)
                    line_diff = b_line - fd_line
                    if abs(line_diff) <= 1.5:
                        adj = (line_diff * 0.035) if pick_dir == "Over" else (-line_diff * 0.035)
                        devig_probs.append(float(np.clip(fair_pick + adj, 0.05, 0.95)))
                        probs_w.append(b_weight)

    avg_line = round(float(np.average(pts, weights=pts_w)), 1) if pts else None
    avg_prob = float(np.average(devig_probs, weights=probs_w)) if devig_probs else None
    return avg_line, avg_prob

def get_devigged_spread_consensus(other_books, market_key, pick_team, fd_line):
    """
    Returns (weighted_consensus_spread, weighted_devigged_win_prob) across comparison books.
    Gives Pinnacle 2.0x sharp weight when available.
    """
    pts = []
    pts_w = []
    devig_probs = []
    probs_w = []
    for b in other_books:
        b_weight = 2.0 if b.get("key") == "pinnacle" else 1.0
        for m in b.get("markets", []):
            if m.get("key") != market_key:
                continue
            pick_o = None
            opp_o = None
            for o in m.get("outcomes", []):
                if "point" not in o:
                    continue
                if normalize_team_name(o.get("name", "")) == pick_team:
                    pick_o = o
                else:
                    opp_o = o
            if pick_o and opp_o:
                b_line = float(pick_o["point"])
                pts.append(b_line)
                pts_w.append(b_weight)
                p_pick = american_to_implied_prob(pick_o["price"])
                p_opp = american_to_implied_prob(opp_o["price"])
                tot_vig = p_pick + p_opp
                if tot_vig > 0:
                    fair_pick = p_pick / tot_vig
                    line_diff = fd_line - b_line
                    if abs(line_diff) <= 1.5:
                        devig_probs.append(float(np.clip(fair_pick + (line_diff * 0.03), 0.05, 0.95)))
                        probs_w.append(b_weight)

    avg_line = round(float(np.average(pts, weights=pts_w)), 1) if pts else None
    avg_prob = float(np.average(devig_probs, weights=probs_w)) if devig_probs else None
    return avg_line, avg_prob

def extract_game_pace_48(sum_data, reg_scale):
    """Computes 48-minute-normalized NBA possessions (FGA + 0.44*FTA - OREB + TO)."""
    poss_list = []
    for tb in sum_data.get("boxscore", {}).get("teams", []):
        s_map = {s.get("name", ""): str(s.get("displayValue", "")) for s in tb.get("statistics", [])}
        fg_str = s_map.get("fieldGoalsMade-fieldGoalsAttempted", "")
        ft_str = s_map.get("freeThrowsMade-freeThrowsAttempted", "")
        oreb_str = s_map.get("offensiveRebounds", "")
        to_str = s_map.get("totalTurnovers") or s_map.get("turnovers", "")
        if "-" in fg_str and "-" in ft_str:
            try:
                fga = float(fg_str.split("-")[1])
                fta = float(ft_str.split("-")[1])
                oreb = float(oreb_str) if oreb_str else 0.0
                tov = float(to_str) if to_str else 0.0
                poss = fga + (0.44 * fta) - oreb + tov
                if 65.0 <= poss <= 135.0:
                    poss_list.append(poss)
            except:
                continue

    if len(poss_list) == 2:
        return float(np.clip(np.mean(poss_list) * reg_scale, 88.0, 112.0))

    poss_list = []
    for tb in sum_data.get("boxscore", {}).get("players", []):
        stat_blk = (tb.get("statistics") or [{}])[0]
        labels = stat_blk.get("labels", [])
        fg_idx = labels.index("FG") if "FG" in labels else -1
        ft_idx = labels.index("FT") if "FT" in labels else -1
        oreb_idx = labels.index("OREB") if "OREB" in labels else -1
        to_idx = labels.index("TO") if "TO" in labels else -1
        if fg_idx == -1 or ft_idx == -1:
            continue
        fga_sum, fta_sum, oreb_sum, to_sum = 0.0, 0.0, 0.0, 0.0
        for ath in stat_blk.get("athletes", []):
            s_vals = ath.get("stats", [])
            if not s_vals or ath.get("didNotPlay"):
                continue
            try:
                if "-" in str(s_vals[fg_idx]):
                    fga_sum += float(str(s_vals[fg_idx]).split("-")[1])
                if "-" in str(s_vals[ft_idx]):
                    fta_sum += float(str(s_vals[ft_idx]).split("-")[1])
                if oreb_idx != -1:
                    oreb_sum += float(s_vals[oreb_idx])
                if to_idx != -1:
                    to_sum += float(s_vals[to_idx])
            except:
                continue
        poss = fga_sum + (0.44 * fta_sum) - oreb_sum + to_sum
        if 65.0 <= poss <= 135.0:
            poss_list.append(poss)

    if len(poss_list) == 2:
        return float(np.clip(np.mean(poss_list) * reg_scale, 88.0, 112.0))
    return None

def extract_q1_player_stats_from_summary(sum_data):
    """
    Parses ESPN's play-by-play ('plays') array for Period 1 to compute exact
    1st Quarter PTS, REB, and AST for every active player in the game.
    """
    plays = sum_data.get("plays", [])
    p_boxes = sum_data.get("boxscore", {}).get("players", [])
    if not plays or not p_boxes:
        return {}

    id_to_norm = {}
    q1_stats = {}

    for tb in p_boxes:
        stat_blk = (tb.get("statistics") or [{}])[0]
        labels = stat_blk.get("labels", [])
        min_idx = labels.index("MIN") if "MIN" in labels else -1
        for ath in stat_blk.get("athletes", []):
            if ath.get("didNotPlay"):
                continue
            s_vals = ath.get("stats", [])
            if min_idx != -1 and s_vals:
                mins = parse_minutes(s_vals[min_idx])
                if mins <= 0.0:
                    continue
            ath_obj = ath.get("athlete", {})
            p_disp = ath_obj.get("displayName", "")
            ath_id = str(ath_obj.get("id", ""))
            if p_disp:
                norm_p = normalize_name(p_disp)
                q1_stats[norm_p] = {"PTS": 0.0, "REB": 0.0, "AST": 0.0}
                if ath_id:
                    id_to_norm[ath_id] = norm_p

    for play in plays:
        if play.get("period", {}).get("number") != 1:
            continue
        text = str(play.get("text", "")).strip()
        if not text:
            continue
        text_lower = text.lower()
        type_text = str(play.get("type", {}).get("text", "")).lower()
        parts = play.get("participants", [])

        if play.get("scoringPlay"):
            pts_val = float(play.get("scoreValue") or 0)
            if pts_val <= 0:
                if "free throw" in text_lower or "technical" in text_lower:
                    pts_val = 1.0
                elif "three point" in text_lower or "3-pt" in text_lower:
                    pts_val = 3.0
                else:
                    pts_val = 2.0

            scorer_norm = ""
            if parts:
                scorer_id = str(parts[0].get("athlete", {}).get("id", ""))
                scorer_norm = id_to_norm.get(scorer_id, "")
            if not scorer_norm and " makes " in text:
                scorer_norm = normalize_name(text.split(" makes ")[0])
            if scorer_norm in q1_stats:
                q1_stats[scorer_norm]["PTS"] += pts_val

            if "assist" in text_lower:
                assister_norm = ""
                if len(parts) >= 2:
                    ast_id = str(parts[1].get("athlete", {}).get("id", ""))
                    assister_norm = id_to_norm.get(ast_id, "")
                if not assister_norm and "(" in text:
                    inside_paren = text.split("(")[-1].split(")")[0]
                    ast_raw = (
                        inside_paren.replace(" assists", "")
                        .replace(" Assists", "")
                        .replace(" assist", "")
                        .replace(" Assist", "")
                        .strip()
                    )
                    assister_norm = normalize_name(ast_raw)
                if assister_norm in q1_stats:
                    q1_stats[assister_norm]["AST"] += 1.0

        elif "rebound" in type_text or "rebound" in text_lower:
            if "team rebound" in text_lower or "team" in type_text:
                continue
            reb_norm = ""
            if parts:
                reb_id = str(parts[0].get("athlete", {}).get("id", ""))
                reb_norm = id_to_norm.get(reb_id, "")
            if not reb_norm:
                reb_raw = (
                    text.split(" defensive rebound")[0]
                    .split(" offensive rebound")[0]
                    .split(" Defensive Rebound")[0]
                    .split(" Offensive Rebound")[0]
                    .strip()
                )
                reb_norm = normalize_name(reb_raw)
            if reb_norm in q1_stats:
                q1_stats[reb_norm]["REB"] += 1.0

    return q1_stats

def get_team_efficiency_baselines():
    return {
        "San Antonio Spurs": {"off": 119.4, "def": 107.5, "pace": 100.8, "opp_reb": 42.1, "opp_ast": 24.8, "q1_off": 30.2, "q1_def": 27.5, "h1_off": 60.5, "h1_def": 54.2},
        "Houston Rockets": {"off": 119.2, "def": 109.7, "pace": 99.5, "opp_reb": 41.5, "opp_ast": 24.2, "q1_off": 29.8, "q1_def": 27.1, "h1_off": 59.8, "h1_def": 54.8},
        "Golden State Warriors": {"off": 121.3, "def": 111.7, "pace": 101.2, "opp_reb": 44.2, "opp_ast": 26.1, "q1_off": 31.4, "q1_def": 28.2, "h1_off": 62.1, "h1_def": 56.0},
        "Minnesota Timberwolves": {"off": 117.2, "def": 106.0, "pace": 98.4, "opp_reb": 41.2, "opp_ast": 23.9, "q1_off": 29.1, "q1_def": 26.4, "h1_off": 58.4, "h1_def": 53.0},
        "Oklahoma City Thunder": {"off": 116.8, "def": 105.6, "pace": 100.5, "opp_reb": 45.8, "opp_ast": 24.0, "q1_off": 29.8, "q1_def": 26.2, "h1_off": 59.2, "h1_def": 52.8},
        "Los Angeles Lakers": {"off": 122.3, "def": 114.7, "pace": 101.4, "opp_reb": 44.6, "opp_ast": 27.4, "q1_off": 31.0, "q1_def": 28.9, "h1_off": 61.8, "h1_def": 57.5},
        "Portland Trail Blazers": {"off": 119.6, "def": 113.8, "pace": 99.8, "opp_reb": 44.9, "opp_ast": 26.8, "q1_off": 29.5, "q1_def": 28.4, "h1_off": 59.2, "h1_def": 56.8},
        "Memphis Grizzlies": {"off": 117.3, "def": 110.2, "pace": 100.9, "opp_reb": 43.2, "opp_ast": 25.4, "q1_off": 29.6, "q1_def": 27.8, "h1_off": 59.0, "h1_def": 55.2},
        "Dallas Mavericks": {"off": 115.8, "def": 111.0, "pace": 99.2, "opp_reb": 43.8, "opp_ast": 25.9, "q1_off": 28.9, "q1_def": 27.9, "h1_off": 58.0, "h1_def": 55.6},
        "Denver Nuggets": {"off": 116.0, "def": 115.6, "pace": 98.1, "opp_reb": 42.6, "opp_ast": 26.5, "q1_off": 29.2, "q1_def": 28.8, "h1_off": 58.5, "h1_def": 57.8},
        "Detroit Pistons": {"off": 114.3, "def": 106.2, "pace": 99.0, "opp_reb": 42.0, "opp_ast": 24.5, "q1_off": 28.4, "q1_def": 26.6, "h1_off": 57.0, "h1_def": 53.2},
        "Boston Celtics": {"off": 119.6, "def": 108.6, "pace": 98.7, "opp_reb": 42.4, "opp_ast": 24.1, "q1_off": 30.5, "q1_def": 27.0, "h1_off": 60.8, "h1_def": 54.0},
        "Los Angeles Clippers": {"off": 111.9, "def": 116.0, "pace": 97.8, "opp_reb": 43.5, "opp_ast": 26.2, "q1_off": 27.8, "q1_def": 29.1, "h1_off": 55.8, "h1_def": 58.0},
        "Phoenix Suns": {"off": 112.6, "def": 114.5, "pace": 99.1, "opp_reb": 44.2, "opp_ast": 26.4, "q1_off": 28.1, "q1_def": 28.6, "h1_off": 56.2, "h1_def": 57.5},
        "Toronto Raptors": {"off": 116.6, "def": 114.0, "pace": 100.2, "opp_reb": 44.0, "opp_ast": 26.7, "q1_off": 29.0, "q1_def": 28.5, "h1_off": 58.2, "h1_def": 57.0},
        "Atlanta Hawks": {"off": 115.5, "def": 113.3, "pace": 101.8, "opp_reb": 45.3, "opp_ast": 27.8, "q1_off": 29.4, "q1_def": 28.6, "h1_off": 58.8, "h1_def": 56.6},
        "New York Knicks": {"off": 114.6, "def": 108.5, "pace": 96.9, "opp_reb": 40.8, "opp_ast": 24.3, "q1_off": 28.6, "q1_def": 27.1, "h1_off": 57.2, "h1_def": 54.2},
        "Cleveland Cavaliers": {"off": 115.9, "def": 114.5, "pace": 98.5, "opp_reb": 43.1, "opp_ast": 25.6, "q1_off": 29.0, "q1_def": 28.6, "h1_off": 58.0, "h1_def": 57.2},
        "New Orleans Pelicans": {"off": 113.2, "def": 118.6, "pace": 99.4, "opp_reb": 45.6, "opp_ast": 27.9, "q1_off": 28.2, "q1_def": 29.6, "h1_off": 56.4, "h1_def": 59.2},
        "Miami Heat": {"off": 111.8, "def": 116.9, "pace": 97.2, "opp_reb": 43.4, "opp_ast": 26.0, "q1_off": 27.9, "q1_def": 29.2, "h1_off": 55.6, "h1_def": 58.4},
        "Utah Jazz": {"off": 104.4, "def": 116.0, "pace": 99.6, "opp_reb": 46.2, "opp_ast": 28.4, "q1_off": 26.2, "q1_def": 29.0, "h1_off": 52.2, "h1_def": 58.0},
        "Philadelphia 76ers": {"off": 111.3, "def": 108.3, "pace": 98.0, "opp_reb": 43.0, "opp_ast": 25.0, "q1_off": 27.8, "q1_def": 27.1, "h1_off": 55.5, "h1_def": 54.1},
        "Sacramento Kings": {"off": 108.5, "def": 121.6, "pace": 100.4, "opp_reb": 44.8, "opp_ast": 27.5, "q1_off": 27.2, "q1_def": 30.4, "h1_off": 54.2, "h1_def": 60.8},
        "Indiana Pacers": {"off": 110.4, "def": 114.3, "pace": 102.1, "opp_reb": 45.9, "opp_ast": 27.1, "q1_off": 27.6, "q1_def": 28.6, "h1_off": 55.0, "h1_def": 57.1},
        "Orlando Magic": {"off": 108.2, "def": 114.6, "pace": 98.3, "opp_reb": 41.9, "opp_ast": 24.6, "q1_off": 27.0, "q1_def": 28.6, "h1_off": 54.0, "h1_def": 57.3},
        "Washington Wizards": {"off": 109.0, "def": 118.2, "pace": 101.5, "opp_reb": 47.4, "opp_ast": 28.9, "q1_off": 27.4, "q1_def": 29.6, "h1_off": 54.6, "h1_def": 59.1},
        "Brooklyn Nets": {"off": 106.3, "def": 115.3, "pace": 97.6, "opp_reb": 44.5, "opp_ast": 26.4, "q1_off": 26.6, "q1_def": 28.8, "h1_off": 53.1, "h1_def": 57.6},
        "Milwaukee Bucks": {"off": 108.6, "def": 118.9, "pace": 99.3, "opp_reb": 45.2, "opp_ast": 27.2, "q1_off": 27.2, "q1_def": 29.8, "h1_off": 54.2, "h1_def": 59.5},
        "Charlotte Hornets": {"off": 106.5, "def": 114.6, "pace": 98.8, "opp_reb": 44.7, "opp_ast": 26.9, "q1_off": 26.6, "q1_def": 28.6, "h1_off": 53.2, "h1_def": 57.3},
        "Chicago Bulls": {"off": 108.6, "def": 121.6, "pace": 100.7, "opp_reb": 46.5, "opp_ast": 28.2, "q1_off": 27.2, "q1_def": 30.4, "h1_off": 54.2, "h1_def": 60.8}
    }

def get_fallback_player_baselines():
    raw_baselines = {
        "Jayson Tatum": {"PTS": 26.4, "REB": 8.5, "AST": 6.8, "POS": "F", "TEAM": "Boston Celtics"},
        "Jaylen Brown": {"PTS": 22.6, "REB": 6.6, "AST": 4.0, "POS": "G", "TEAM": "Philadelphia 76ers"},
        "Derrick White": {"PTS": 16.8, "REB": 4.3, "AST": 5.1, "POS": "G", "TEAM": "Boston Celtics"},
        "Jrue Holiday": {"PTS": 12.8, "REB": 4.8, "AST": 4.6, "POS": "G", "TEAM": "Boston Celtics"},
        "Kristaps Porzingis": {"PTS": 19.5, "REB": 7.1, "AST": 2.0, "POS": "C", "TEAM": "Boston Celtics"},
        "Payton Pritchard": {"PTS": 13.4, "REB": 3.2, "AST": 3.8, "POS": "G", "TEAM": "Boston Celtics"},
        "Al Horford": {"PTS": 8.6, "REB": 6.2, "AST": 2.6, "POS": "C", "TEAM": "Boston Celtics"},
        "Jalen Brunson": {"PTS": 26.6, "REB": 3.6, "AST": 6.8, "POS": "G", "TEAM": "New York Knicks"},
        "Karl-Anthony Towns": {"PTS": 24.5, "REB": 13.9, "AST": 3.1, "POS": "C", "TEAM": "New York Knicks"},
        "Mikal Bridges": {"PTS": 17.8, "REB": 3.9, "AST": 3.4, "POS": "F", "TEAM": "New York Knicks"},
        "OG Anunoby": {"PTS": 16.4, "REB": 5.1, "AST": 2.2, "POS": "F", "TEAM": "New York Knicks"},
        "Josh Hart": {"PTS": 6.5, "REB": 8.6, "AST": 5.2, "POS": "G", "TEAM": "New York Knicks"},
        "Shai Gilgeous-Alexander": {"PTS": 31.7, "REB": 5.6, "AST": 6.4, "POS": "G", "TEAM": "Oklahoma City Thunder"},
        "Jalen Williams": {"PTS": 21.4, "REB": 5.4, "AST": 5.1, "POS": "F", "TEAM": "Oklahoma City Thunder"},
        "Chet Holmgren": {"PTS": 18.2, "REB": 8.8, "AST": 2.6, "POS": "C", "TEAM": "Oklahoma City Thunder"},
        "Isaiah Hartenstein": {"PTS": 11.4, "REB": 10.8, "AST": 3.6, "POS": "C", "TEAM": "Oklahoma City Thunder"},
        "Damian Lillard": {"PTS": 20.4, "REB": 3.8, "AST": 4.9, "POS": "G", "TEAM": "Portland Trail Blazers"},
        "Donovan Clingan": {"PTS": 7.8, "REB": 10.7, "AST": 1.2, "POS": "C", "TEAM": "Portland Trail Blazers"},
        "Stephen Curry": {"PTS": 26.4, "REB": 4.5, "AST": 5.2, "POS": "G", "TEAM": "Golden State Warriors"},
        "Jimmy Butler": {"PTS": 18.8, "REB": 5.4, "AST": 4.8, "POS": "F", "TEAM": "Golden State Warriors"},
        "Kevin Durant": {"PTS": 27.4, "REB": 6.6, "AST": 4.8, "POS": "F", "TEAM": "Houston Rockets"},
        "Alperen Sengun": {"PTS": 21.6, "REB": 9.3, "AST": 7.0, "POS": "C", "TEAM": "Houston Rockets"},
        "Franz Wagner": {"PTS": 25.1, "REB": 5.7, "AST": 8.4, "POS": "F", "TEAM": "Orlando Magic"},
        "Wendell Carter Jr": {"PTS": 10.8, "REB": 8.7, "AST": 2.1, "POS": "C", "TEAM": "Orlando Magic"},
        "Walker Kessler": {"PTS": 10.4, "REB": 10.7, "AST": 1.4, "POS": "C", "TEAM": "Utah Jazz"},
        "LeBron James": {"PTS": 24.2, "REB": 7.4, "AST": 6.8, "POS": "F", "TEAM": "Philadelphia 76ers"},
        "Luka Doncic": {"PTS": 37.2, "REB": 9.1, "AST": 7.7, "POS": "G", "TEAM": "Los Angeles Lakers"},
        "Austin Reaves": {"PTS": 24.7, "REB": 4.2, "AST": 5.4, "POS": "G", "TEAM": "Los Angeles Lakers"},
        "Anthony Davis": {"PTS": 25.3, "REB": 10.1, "AST": 3.6, "POS": "C", "TEAM": "Washington Wizards"},
        "Trae Young": {"PTS": 24.2, "REB": 3.1, "AST": 8.6, "POS": "G", "TEAM": "Washington Wizards"},
        "Nikola Jokic": {"PTS": 29.1, "REB": 10.4, "AST": 9.1, "POS": "C", "TEAM": "Denver Nuggets"},
        "Jamal Murray": {"PTS": 24.9, "REB": 4.1, "AST": 6.5, "POS": "G", "TEAM": "Denver Nuggets"},
        "Anthony Edwards": {"PTS": 28.1, "REB": 5.8, "AST": 5.1, "POS": "G", "TEAM": "Minnesota Timberwolves"},
        "Rudy Gobert": {"PTS": 11.4, "REB": 10.9, "AST": 1.6, "POS": "C", "TEAM": "Minnesota Timberwolves"},
        "Devin Booker": {"PTS": 24.7, "REB": 4.6, "AST": 6.9, "POS": "G", "TEAM": "Phoenix Suns"},
        "Victor Wembanyama": {"PTS": 28.6, "REB": 11.9, "AST": 4.1, "POS": "C", "TEAM": "San Antonio Spurs"},
        "De'Aaron Fox": {"PTS": 24.6, "REB": 4.6, "AST": 6.1, "POS": "G", "TEAM": "San Antonio Spurs"},
        "Domantas Sabonis": {"PTS": 19.8, "REB": 13.4, "AST": 7.8, "POS": "C", "TEAM": "Sacramento Kings"},
        "Darius Acuff Jr": {"PTS": 25.7, "REB": 3.8, "AST": 7.3, "POS": "G", "TEAM": "Sacramento Kings"},
        "Giannis Antetokounmpo": {"PTS": 28.2, "REB": 12.6, "AST": 6.1, "POS": "F", "TEAM": "Miami Heat"},
        "Bam Adebayo": {"PTS": 20.2, "REB": 10.4, "AST": 4.1, "POS": "C", "TEAM": "Miami Heat"},
        "Davion Mitchell": {"PTS": 16.5, "REB": 3.2, "AST": 9.0, "POS": "G", "TEAM": "Miami Heat"},
        "Donovan Mitchell": {"PTS": 24.5, "REB": 4.4, "AST": 5.2, "POS": "G", "TEAM": "Cleveland Cavaliers"},
        "Darius Garland": {"PTS": 20.4, "REB": 2.8, "AST": 6.8, "POS": "G", "TEAM": "Cleveland Cavaliers"},
        "Tyrese Maxey": {"PTS": 26.5, "REB": 3.8, "AST": 6.4, "POS": "G", "TEAM": "Philadelphia 76ers"},
        "Joel Embiid": {"PTS": 19.5, "REB": 8.5, "AST": 3.5, "POS": "C", "TEAM": "Philadelphia 76ers"},
        "Cade Cunningham": {"PTS": 25.6, "REB": 6.4, "AST": 7.9, "POS": "G", "TEAM": "Detroit Pistons"},
        "Jalen Johnson": {"PTS": 19.6, "REB": 9.0, "AST": 7.5, "POS": "F", "TEAM": "Atlanta Hawks"},
        "Josh Giddey": {"PTS": 13.2, "REB": 6.8, "AST": 8.4, "POS": "G", "TEAM": "Chicago Bulls"},
        "Andrew Nembhard": {"PTS": 14.5, "REB": 3.5, "AST": 7.7, "POS": "G", "TEAM": "Indiana Pacers"},
        "Pascal Siakam": {"PTS": 20.6, "REB": 7.2, "AST": 3.8, "POS": "F", "TEAM": "Indiana Pacers"},
        "Moussa Diabate": {"PTS": 7.4, "REB": 10.6, "AST": 1.0, "POS": "C", "TEAM": "Charlotte Hornets"}
    }
    return {normalize_name(k): v for k, v in raw_baselines.items()}

def fetch_espn_season_averages():
    """Pulls official full-season player averages (PTS, REB, AST, 3PM, MIN) directly from ESPN."""
    season_map = {}
    base_url = "https://site.web.api.espn.com/apis/common/v3/sports/basketball/nba/statistics/byathlete"
    for page in range(1, 9):
        params = {
            "region": "us",
            "lang": "en",
            "contentorigin": "espn",
            "isqualified": "false",
            "page": page,
            "limit": 100
        }
        try:
            res = requests.get(base_url, params=params, timeout=10)
            if res.status_code != 200:
                break
            data = res.json()
            athletes = data.get("athletes", [])
            if not athletes:
                break

            top_cat_names = {}
            for c in data.get("categories", []):
                if c.get("name") and c.get("names"):
                    top_cat_names[c["name"]] = c["names"]

            for item in athletes:
                ath = item.get("athlete", {})
                p_disp = ath.get("displayName", "")
                if not p_disp:
                    continue
                norm_p = normalize_name(p_disp)
                t_raw = (
                    ath.get("team", {}).get("displayName")
                    or ath.get("teamName")
                    or ath.get("teamShortName")
                    or ""
                )
                t_name = normalize_team_name(t_raw) if t_raw else ""
                pos_abbr = ath.get("position", {}).get("abbreviation", "G")
                p_pos = "C" if "C" in pos_abbr else ("F" if "F" in pos_abbr else "G")

                stat_dict = {}
                for cat_blk in item.get("categories", []):
                    c_name = cat_blk.get("name", "")
                    names_list = cat_blk.get("names") or top_cat_names.get(c_name, [])
                    vals_list = cat_blk.get("values") or cat_blk.get("totals") or []
                    for k_name, v_val in zip(names_list, vals_list):
                        try:
                            stat_dict[k_name] = float(v_val)
                        except:
                            continue

                pts = stat_dict.get("avgPoints")
                reb = stat_dict.get("avgRebounds")
                ast = stat_dict.get("avgAssists")
                threes = stat_dict.get("avgThreePointFieldGoalsMade", 1.2)
                mins = stat_dict.get("avgMinutes", 20.0)

                if pts is not None and reb is not None and ast is not None and mins >= 8.0:
                    season_map[norm_p] = {
                        "NAME": p_disp,
                        "PTS": round(float(pts), 2),
                        "REB": round(float(reb), 2),
                        "AST": round(float(ast), 2),
                        "3PM": round(float(threes), 2),
                        "PRA": round(float(pts) + float(reb) + float(ast), 2),
                        "MIN": round(float(mins), 1),
                        "POS": p_pos,
                        "TEAM": t_name
                    }

            if page >= data.get("pagination", {}).get("pages", 1):
                break
        except:
            break
    return season_map

def _fetch_espn_scoreboard_day(args):
    d_espn, d_iso, days_ago = args
    sb_url = f"https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard?dates={d_espn}"
    found = []
    try:
        sess = get_thread_session()
        res = sess.get(sb_url, timeout=8)
        if res.status_code != 200:
            return found
        sb_data = res.json()
        for ev in sb_data.get("events", []):
            szn_type = ev.get("season", {}).get("type", 2)
            if szn_type not in (2, 3):
                continue
            if not ev.get("status", {}).get("type", {}).get("completed"):
                continue
            found.append((d_iso, days_ago, str(ev["id"])))
    except:
        pass
    return found

def _fetch_espn_game_summary(args):
    d_iso, days_ago, ev_id = args
    sum_url = f"https://site.api.espn.com/apis/site/v2/sports/basketball/nba/summary?event={ev_id}"
    try:
        sess = get_thread_session()
        res = sess.get(sum_url, timeout=10)
        if res.status_code == 200:
            return (d_iso, days_ago, ev_id, res.json())
    except:
        pass
    return None

def sync_live_nba_data():
    team_db = get_team_efficiency_baselines()
    player_db = get_fallback_player_baselines()

    central_tz = pytz.timezone("America/Chicago")
    now_ct = datetime.now(timezone.utc).astimezone(central_tz)
    today_str = now_ct.strftime("%Y-%m-%d")

    cached = load_json(LIVE_STATS_CACHE_FILE, {})
    if (
        cached.get("date") == today_str
        and cached.get("schema_version") == CACHE_SCHEMA_VERSION
        and cached.get("player_db")
        and cached.get("team_db")
        and "pos_def_mults" in cached
        and "fatigue_map" in cached
        and "traded_starter_cooldown" in cached
    ):
        return (
            cached["team_db"],
            cached["player_db"],
            cached["opp_ranks"],
            cached["pos_ranks"],
            cached["pos_def_mults"],
            cached["fatigue_map"],
            cached["traded_starter_cooldown"]
        )

    print("🔄 Syncing V17.6 NBA Engine: Full-Season 1Q/FG Logs, Team L10 Starts, Trade Cooldown, Live Pace & DvP...")

    # 1. Layer Official ESPN Season Averages on top of Fallback Dictionary
    espn_season_stats = fetch_espn_season_averages()
    for norm_p, s_data in espn_season_stats.items():
        prev_team = player_db.get(norm_p, {}).get("TEAM", "")
        resolved_team = s_data["TEAM"] if s_data["TEAM"] in TEAM_ABBR else prev_team
        player_db[norm_p] = {
            "NAME": s_data.get("NAME", norm_p.title()),
            "PTS": s_data["PTS"],
            "REB": s_data["REB"],
            "AST": s_data["AST"],
            "3PM": s_data["3PM"],
            "PRA": s_data["PRA"],
            "SZN_PTS": s_data["PTS"],
            "SZN_REB": s_data["REB"],
            "SZN_AST": s_data["AST"],
            "SZN_3PM": s_data["3PM"],
            "SZN_PRA": s_data["PRA"],
            "L10_PTS": s_data["PTS"],
            "L10_REB": s_data["REB"],
            "L10_AST": s_data["AST"],
            "L10_3PM": s_data["3PM"],
            "L10_PRA": s_data["PRA"],
            "L5_PTS": s_data["PTS"],
            "L5_REB": s_data["REB"],
            "L5_AST": s_data["AST"],
            "L5_3PM": s_data["3PM"],
            "L5_PRA": s_data["PRA"],
            "SZN_MIN": s_data["MIN"],
            "L5_MIN": s_data["MIN"],
            "MEDIAN_L5_MIN": s_data["MIN"],
            "RECENT_GAMES": 0,
            "LAST_10D_GAMES": 0,
            "IS_STARTER": False,
            "TEAM_L10_STARTS": 0,
            "TEAM_L10_GAMES": 0,
            "NOT_NORMAL_STARTER": False,
            "FG_PTS_L10": [],
            "FG_REB_L10": [],
            "FG_AST_L10": [],
            "FG_3PM_L10": [],
            "FG_PTS_SZN": [],
            "FG_REB_SZN": [],
            "FG_AST_SZN": [],
            "FG_3PM_SZN": [],
            "Q1_PTS_L10": [],
            "Q1_REB_L10": [],
            "Q1_AST_L10": [],
            "Q1_PTS_SZN": [],
            "Q1_REB_SZN": [],
            "Q1_AST_SZN": [],
            "POS": s_data["POS"],
            "TEAM": resolved_team
        }

    for norm_p, p_data in player_db.items():
        p_data.setdefault("NAME", norm_p.title())
        p_data.setdefault("3PM", round(p_data["PTS"] * 0.09, 2))
        p_data.setdefault("PRA", round(p_data["PTS"] + p_data["REB"] + p_data["AST"], 2))
        p_data.setdefault("SZN_MIN", 24.0)
        p_data.setdefault("L5_MIN", 24.0)
        p_data.setdefault("MEDIAN_L5_MIN", 24.0)
        p_data.setdefault("RECENT_GAMES", 0)
        p_data.setdefault("LAST_10D_GAMES", 0)
        p_data.setdefault("IS_STARTER", False)
        p_data.setdefault("TEAM_L10_STARTS", 0)
        p_data.setdefault("TEAM_L10_GAMES", 0)
        p_data.setdefault("NOT_NORMAL_STARTER", False)
        for k in ["PTS", "REB", "AST", "3PM", "PRA"]:
            p_data.setdefault(f"SZN_{k}", p_data[k])
            p_data.setdefault(f"L10_{k}", p_data[k])
            p_data.setdefault(f"L5_{k}", p_data[k])
        for k in ["PTS", "REB", "AST", "3PM"]:
            p_data.setdefault(f"FG_{k}_L10", [])
            p_data.setdefault(f"FG_{k}_SZN", [])
        for k in ["PTS", "REB", "AST"]:
            p_data.setdefault(f"Q1_{k}_L10", [])
            p_data.setdefault(f"Q1_{k}_SZN", [])

    try:
        st_url = "https://site.api.espn.com/apis/v2/sports/basketball/nba/standings"
        st_res = requests.get(st_url, timeout=10).json()
        for child in st_res.get("children", []):
            for entry in child.get("standings", {}).get("entries", []):
                t_name = normalize_team_name(entry.get("team", {}).get("displayName", ""))
                if t_name in team_db:
                    for s in entry.get("stats", []):
                        if s.get("name") == "avgPointsFor" and s.get("value"):
                            team_db[t_name]["off"] = float(s["value"])
                        elif s.get("name") == "avgPointsAgainst" and s.get("value"):
                            team_db[t_name]["def"] = float(s["value"])
    except:
        pass

    # 2. Build full-season date list (SEASON_START_DATE -> yesterday) and fetch concurrently
    try:
        szn_start_dt = datetime.strptime(SEASON_START_DATE, "%Y-%m-%d").date()
    except:
        szn_start_dt = (now_ct - timedelta(days=LOOKBACK_DAYS_FOR_STATS)).date()

    yesterday_date = (now_ct - timedelta(days=1)).date()
    total_szn_days = max(LOOKBACK_DAYS_FOR_STATS, (yesterday_date - szn_start_dt).days + 1)

    day_tasks = []
    for days_ago in range(total_szn_days, 0, -1):
        dt_obj = now_ct - timedelta(days=days_ago)
        day_tasks.append((dt_obj.strftime("%Y%m%d"), dt_obj.strftime("%Y-%m-%d"), days_ago))

    event_tasks = []
    seen_ev_ids = set()
    with ThreadPoolExecutor(max_workers=10) as ex:
        for day_events in ex.map(_fetch_espn_scoreboard_day, day_tasks):
            for ev_tuple in day_events:
                if ev_tuple[2] not in seen_ev_ids:
                    seen_ev_ids.add(ev_tuple[2])
                    event_tasks.append(ev_tuple)

    fetched_summaries = []
    with ThreadPoolExecutor(max_workers=10) as ex:
        futures = [ex.submit(_fetch_espn_game_summary, t) for t in event_tasks]
        for fut in as_completed(futures):
            res_item = fut.result()
            if res_item is not None:
                fetched_summaries.append(res_item)

    fetched_summaries.sort(key=lambda x: (x[0], x[2]))

    player_logs = {}
    team_played_dates = {t: set() for t in team_db}
    team_games_chron = {t: set() for t in team_db}
    team_game_logs = {
        t: {"off": [], "def": [], "home_off": [], "home_def": [], "away_off": [], "away_def": [], "pace": []}
        for t in team_db
    }
    opp_allowed_logs = {t: {"PTS": [], "REB": [], "AST": []} for t in team_db}
    opp_pos_allowed_logs = {
        t: {pos: {"PTS": [], "REB": [], "AST": []} for pos in ["G", "F", "C"]}
        for t in team_db
    }
    period_logs = {t: {"q1_off": [], "q1_def": [], "h1_off": [], "h1_def": []} for t in team_db}
    recent_days_played = {t: [] for t in team_db}
    played_ot_yesterday = set()

    for d_iso, days_ago, ev_id, sum_data in fetched_summaries:
        is_recent_window = (days_ago <= LOOKBACK_DAYS_FOR_STATS)
        q1_game_map = extract_q1_player_stats_from_summary(sum_data)

        comps = sum_data.get("header", {}).get("competitions", [{}])[0].get("competitors", [])
        if len(comps) == 2:
            home_c = next((c for c in comps if c.get("homeAway") == "home"), comps[0])
            away_c = next((c for c in comps if c.get("homeAway") == "away"), comps[1])
            h_t = normalize_team_name(home_c.get("team", {}).get("displayName", ""))
            a_t = normalize_team_name(away_c.get("team", {}).get("displayName", ""))

            if h_t in team_played_dates:
                team_played_dates[h_t].add(d_iso)
                team_games_chron[h_t].add((d_iso, ev_id))
            if a_t in team_played_dates:
                team_played_dates[a_t].add(d_iso)
                team_games_chron[a_t].add((d_iso, ev_id))

            if days_ago <= 3:
                if h_t in recent_days_played:
                    recent_days_played[h_t].append(days_ago)
                if a_t in recent_days_played:
                    recent_days_played[a_t].append(days_ago)

            h_lines = [float(x.get("displayValue") or x.get("value") or 0) for x in home_c.get("linescores", [])]
            a_lines = [float(x.get("displayValue") or x.get("value") or 0) for x in away_c.get("linescores", [])]
            num_periods = max(len(h_lines), len(a_lines), 4)
            reg_scale = 48.0 / (48.0 + 5.0 * max(0, num_periods - 4))

            if days_ago == 1 and num_periods > 4:
                played_ot_yesterday.add(h_t)
                played_ot_yesterday.add(a_t)

            if is_recent_window:
                h_score_raw = float(home_c.get("score") or sum(h_lines) or 0)
                a_score_raw = float(away_c.get("score") or sum(a_lines) or 0)
                if h_score_raw > 50 and a_score_raw > 50 and h_t in team_game_logs and a_t in team_game_logs:
                    h_pts_48 = h_score_raw * reg_scale
                    a_pts_48 = a_score_raw * reg_scale
                    team_game_logs[h_t]["off"].append(h_pts_48)
                    team_game_logs[h_t]["def"].append(a_pts_48)
                    team_game_logs[h_t]["home_off"].append(h_pts_48)
                    team_game_logs[h_t]["home_def"].append(a_pts_48)

                    team_game_logs[a_t]["off"].append(a_pts_48)
                    team_game_logs[a_t]["def"].append(h_pts_48)
                    team_game_logs[a_t]["away_off"].append(a_pts_48)
                    team_game_logs[a_t]["away_def"].append(h_pts_48)

                    game_pace_48 = extract_game_pace_48(sum_data, reg_scale)
                    if game_pace_48 is not None:
                        team_game_logs[h_t]["pace"].append(game_pace_48)
                        team_game_logs[a_t]["pace"].append(game_pace_48)

                if len(h_lines) >= 1 and len(a_lines) >= 1 and h_lines[0] > 0 and a_lines[0] > 0 and h_t in period_logs and a_t in period_logs:
                    period_logs[h_t]["q1_off"].append(h_lines[0])
                    period_logs[h_t]["q1_def"].append(a_lines[0])
                    period_logs[a_t]["q1_off"].append(a_lines[0])
                    period_logs[a_t]["q1_def"].append(h_lines[0])

                if len(h_lines) >= 2 and len(a_lines) >= 2 and (h_lines[0] + h_lines[1]) > 0 and (a_lines[0] + a_lines[1]) > 0 and h_t in period_logs and a_t in period_logs:
                    h1_h = h_lines[0] + h_lines[1]
                    h1_a = a_lines[0] + a_lines[1]
                    period_logs[h_t]["h1_off"].append(h1_h)
                    period_logs[h_t]["h1_def"].append(h1_a)
                    period_logs[a_t]["h1_off"].append(h1_a)
                    period_logs[a_t]["h1_def"].append(h1_h)

        p_boxes = sum_data.get("boxscore", {}).get("players", [])
        if len(p_boxes) == 2:
            team_totals = {}
            team_pos_totals = {}
            for tb in p_boxes:
                t_name = normalize_team_name(tb.get("team", {}).get("displayName", ""))
                stat_blk = tb.get("statistics", [{}])[0]
                labels = stat_blk.get("labels", [])
                min_idx = labels.index("MIN") if "MIN" in labels else -1
                pts_idx = labels.index("PTS") if "PTS" in labels else -1
                reb_idx = labels.index("REB") if "REB" in labels else -1
                ast_idx = labels.index("AST") if "AST" in labels else -1
                tpm_idx = labels.index("3PT") if "3PT" in labels else -1

                t_pts, t_reb, t_ast = 0.0, 0.0, 0.0
                pos_buckets = {pos: {"PTS": 0.0, "REB": 0.0, "AST": 0.0} for pos in ["G", "F", "C"]}
                active_slot = 0

                for ath in stat_blk.get("athletes", []):
                    if ath.get("didNotPlay"):
                        continue
                    ath_obj = ath.get("athlete", {})
                    p_disp = ath_obj.get("displayName", "")
                    pos_abbr = ath_obj.get("position", {}).get("abbreviation", "G")
                    p_pos_clean = "C" if "C" in pos_abbr else ("F" if "F" in pos_abbr else "G")
                    s_vals = ath.get("stats", [])
                    if not p_disp or not s_vals or pts_idx == -1:
                        continue
                    try:
                        mins = parse_minutes(s_vals[min_idx]) if min_idx != -1 else 0.0
                        if mins <= 0.0:
                            continue
                        active_slot += 1
                        is_game_starter = bool(ath.get("starter")) if "starter" in ath else (active_slot <= 5)

                        pts = float(s_vals[pts_idx]) if pts_idx != -1 else 0.0
                        reb = float(s_vals[reb_idx]) if reb_idx != -1 else 0.0
                        ast = float(s_vals[ast_idx]) if ast_idx != -1 else 0.0
                        tpm_raw = str(s_vals[tpm_idx]).split("-")[0] if tpm_idx != -1 else "0"
                        tpm = float(tpm_raw) if tpm_raw.isdigit() else 0.0

                        t_pts += pts
                        t_reb += reb
                        t_ast += ast

                        norm_p = normalize_name(p_disp)
                        mapped_pos = player_db.get(norm_p, {}).get("POS", p_pos_clean)
                        pos_buckets[mapped_pos]["PTS"] += pts
                        pos_buckets[mapped_pos]["REB"] += reb
                        pos_buckets[mapped_pos]["AST"] += ast

                        if norm_p not in player_logs:
                            player_logs[norm_p] = {
                                "NAME": p_disp,
                                "PTS": [], "REB": [], "AST": [], "3PM": [], "PRA": [], "MIN": [],
                                "STARTS": [], "LAST_10D_GAMES": 0,
                                "Q1_PTS": [], "Q1_REB": [], "Q1_AST": [],
                                "GAME_TEAMS": [],
                                "TEAM": t_name, "POS": mapped_pos
                            }
                        player_logs[norm_p]["NAME"] = p_disp
                        player_logs[norm_p]["PTS"].append(pts)
                        player_logs[norm_p]["REB"].append(reb)
                        player_logs[norm_p]["AST"].append(ast)
                        player_logs[norm_p]["3PM"].append(tpm)
                        player_logs[norm_p]["PRA"].append(pts + reb + ast)
                        player_logs[norm_p]["MIN"].append(mins)
                        player_logs[norm_p]["STARTS"].append(1 if is_game_starter else 0)
                        player_logs[norm_p]["GAME_TEAMS"].append((d_iso, ev_id, t_name, is_game_starter, mins))
                        if days_ago <= 10:
                            player_logs[norm_p]["LAST_10D_GAMES"] += 1
                        player_logs[norm_p]["TEAM"] = t_name

                        if norm_p in q1_game_map and (is_game_starter or mins >= 18.0):
                            player_logs[norm_p]["Q1_PTS"].append(q1_game_map[norm_p]["PTS"])
                            player_logs[norm_p]["Q1_REB"].append(q1_game_map[norm_p]["REB"])
                            player_logs[norm_p]["Q1_AST"].append(q1_game_map[norm_p]["AST"])
                    except:
                        continue
                team_totals[t_name] = {"PTS": t_pts, "REB": t_reb, "AST": t_ast}
                team_pos_totals[t_name] = pos_buckets

            if is_recent_window:
                t_names = list(team_totals.keys())
                if len(t_names) == 2:
                    t1, t2 = t_names[0], t_names[1]
                    if t1 in opp_allowed_logs and t2 in team_totals:
                        for k in ["PTS", "REB", "AST"]:
                            if team_totals[t2][k] > 0:
                                opp_allowed_logs[t1][k].append(team_totals[t2][k])
                            for pos in ["G", "F", "C"]:
                                if team_pos_totals[t2][pos][k] > 0:
                                    opp_pos_allowed_logs[t1][pos][k].append(team_pos_totals[t2][pos][k])
                    if t2 in opp_allowed_logs and t1 in team_totals:
                        for k in ["PTS", "REB", "AST"]:
                            if team_totals[t1][k] > 0:
                                opp_allowed_logs[t2][k].append(team_totals[t1][k])
                            for pos in ["G", "F", "C"]:
                                if team_pos_totals[t1][pos][k] > 0:
                                    opp_pos_allowed_logs[t2][pos][k].append(team_pos_totals[t1][pos][k])

    fatigue_map = {}
    for t_name, days_list in recent_days_played.items():
        unique_days = sorted(list(set(days_list)))
        is_b2b = (1 in unique_days)
        is_3in4 = (len(unique_days) >= 2)
        is_ot = (t_name in played_ot_yesterday)

        tags = []
        if is_b2b:
            tags.append("B2B")
        if is_3in4:
            tags.append("3in4")
        if is_ot:
            tags.append("OT")

        fatigue_map[t_name] = {
            "is_b2b": is_b2b,
            "is_3in4": is_3in4,
            "is_ot": is_ot,
            "tag": "/".join(tags) if tags else ""
        }

    team_last10_ev_map = {
        t_name: {ev for _, ev in sorted(ev_set)[-10:]}
        for t_name, ev_set in team_games_chron.items()
    }

    # 3. Compile Player Season + L10 + L5 Stats, Team L10 Start Rate & Mid-Season Traded Starters
    traded_starter_cooldown = {}

    for norm_p, logs in player_logs.items():
        games_count = len(logs["PTS"])
        if games_count >= 1:
            full_pts = float(np.mean(logs["PTS"]))
            full_reb = float(np.mean(logs["REB"]))
            full_ast = float(np.mean(logs["AST"]))
            full_3pm = float(np.mean(logs["3PM"]))
            full_pra = float(np.mean(logs["PRA"]))
            full_min = float(np.mean(logs["MIN"]))

            l10_pts = float(np.mean(logs["PTS"][-10:]))
            l10_reb = float(np.mean(logs["REB"][-10:]))
            l10_ast = float(np.mean(logs["AST"][-10:]))
            l10_3pm = float(np.mean(logs["3PM"][-10:]))
            l10_pra = float(np.mean(logs["PRA"][-10:]))

            l5_pts = float(np.mean(logs["PTS"][-5:]))
            l5_reb = float(np.mean(logs["REB"][-5:]))
            l5_ast = float(np.mean(logs["AST"][-5:]))
            l5_3pm = float(np.mean(logs["3PM"][-5:]))
            l5_pra = float(np.mean(logs["PRA"][-5:]))

            l5_min = float(np.mean(logs["MIN"][-5:]))
            median_l5_min = float(np.median(logs["MIN"][-5:]))

            if norm_p in espn_season_stats:
                szn_pts = espn_season_stats[norm_p]["PTS"]
                szn_reb = espn_season_stats[norm_p]["REB"]
                szn_ast = espn_season_stats[norm_p]["AST"]
                szn_3pm = espn_season_stats[norm_p]["3PM"]
                szn_pra = espn_season_stats[norm_p]["PRA"]
                szn_min = espn_season_stats[norm_p]["MIN"]
            elif norm_p in player_db and games_count < 6:
                szn_pts = 0.50 * full_pts + 0.50 * player_db[norm_p]["SZN_PTS"]
                szn_reb = 0.50 * full_reb + 0.50 * player_db[norm_p]["SZN_REB"]
                szn_ast = 0.50 * full_ast + 0.50 * player_db[norm_p]["SZN_AST"]
                szn_3pm = full_3pm
                szn_pra = szn_pts + szn_reb + szn_ast
                szn_min = full_min
            else:
                szn_pts, szn_reb, szn_ast, szn_3pm, szn_pra, szn_min = full_pts, full_reb, full_ast, full_3pm, full_pra, full_min

            starts_list = logs.get("STARTS", [])
            start_rate = float(np.mean(starts_list)) if starts_list else 0.0
            recent_starts = sum(starts_list[-5:])
            is_normal_starter = bool(
                games_count >= 3
                and szn_min >= MIN_STARTER_AVG_MINUTES
                and (start_rate >= 0.60 or recent_starts >= 3)
            )

            g_teams = logs.get("GAME_TEAMS", [])
            if g_teams:
                latest_box_team = g_teams[-1][2]
                espn_curr_team = espn_season_stats.get(norm_p, {}).get("TEAM", "")
                disp_name = logs.get("NAME") or norm_p.title()

                stint_start_date = g_teams[-1][0]
                stint_starts = 0
                had_prior_team = False
                for d_g, ev_g, t_g, st_g, _ in reversed(g_teams):
                    if t_g == latest_box_team:
                        stint_start_date = d_g
                        if st_g:
                            stint_starts += 1
                    else:
                        had_prior_team = True
                        break

                if had_prior_team and latest_box_team in team_played_dates:
                    is_traded_starter = bool(
                        is_normal_starter or (stint_starts >= 1 and szn_min >= 20.0)
                    )
                    if is_traded_starter:
                        games_since = sum(1 for dt in team_played_dates[latest_box_team] if dt >= stint_start_date)
                        if games_since < TRADE_COOLDOWN_GAMES:
                            traded_starter_cooldown.setdefault(latest_box_team, []).append(
                                f"{disp_name} ({games_since}/{TRADE_COOLDOWN_GAMES}g)"
                            )

                if (
                    espn_curr_team in team_played_dates
                    and espn_curr_team != latest_box_team
                    and is_normal_starter
                ):
                    traded_starter_cooldown.setdefault(espn_curr_team, []).append(
                        f"{disp_name} (0/{TRADE_COOLDOWN_GAMES}g - newly acquired)"
                    )

            pos_val = player_db.get(norm_p, {}).get("POS", logs.get("POS", "G"))
            live_team = espn_season_stats.get(norm_p, {}).get("TEAM", "")
            resolved_team = live_team if live_team in TEAM_ABBR else logs["TEAM"]

            team_l10_evs = team_last10_ev_map.get(resolved_team, set())
            team_l10_n = len(team_l10_evs)
            team_l10_starts = sum(
                1 for _, ev_g, t_g, st_g, _ in g_teams
                if t_g == resolved_team and ev_g in team_l10_evs and st_g
            )
            not_normal_starter = bool(
                team_l10_n > 0 and (team_l10_starts / float(team_l10_n)) <= NORMAL_STARTER_TEAM_L10_MIN_PCT
            )

            player_db[norm_p] = {
                "NAME": logs.get("NAME") or norm_p.title(),
                "PTS": round(0.40 * szn_pts + 0.60 * l10_pts, 2),
                "REB": round(0.40 * szn_reb + 0.60 * l10_reb, 2),
                "AST": round(0.40 * szn_ast + 0.60 * l10_ast, 2),
                "3PM": round(0.40 * szn_3pm + 0.60 * l10_3pm, 2),
                "PRA": round(0.40 * szn_pra + 0.60 * l10_pra, 2),
                "SZN_PTS": round(szn_pts, 1),
                "SZN_REB": round(szn_reb, 1),
                "SZN_AST": round(szn_ast, 1),
                "SZN_3PM": round(szn_3pm, 1),
                "SZN_PRA": round(szn_pra, 1),
                "L10_PTS": round(l10_pts, 1),
                "L10_REB": round(l10_reb, 1),
                "L10_AST": round(l10_ast, 1),
                "L10_3PM": round(l10_3pm, 1),
                "L10_PRA": round(l10_pra, 1),
                "L5_PTS": round(l5_pts, 1),
                "L5_REB": round(l5_reb, 1),
                "L5_AST": round(l5_ast, 1),
                "L5_3PM": round(l5_3pm, 1),
                "L5_PRA": round(l5_pra, 1),
                "SZN_MIN": round(szn_min, 1),
                "L5_MIN": round(l5_min, 1),
                "MEDIAN_L5_MIN": round(median_l5_min, 1),
                "RECENT_GAMES": games_count,
                "LAST_10D_GAMES": logs["LAST_10D_GAMES"],
                "IS_STARTER": is_normal_starter,
                "TEAM_L10_STARTS": team_l10_starts,
                "TEAM_L10_GAMES": team_l10_n,
                "NOT_NORMAL_STARTER": not_normal_starter,
                "FG_PTS_L10": logs["PTS"][-10:],
                "FG_REB_L10": logs["REB"][-10:],
                "FG_AST_L10": logs["AST"][-10:],
                "FG_3PM_L10": logs["3PM"][-10:],
                "FG_PTS_SZN": logs["PTS"],
                "FG_REB_SZN": logs["REB"],
                "FG_AST_SZN": logs["AST"],
                "FG_3PM_SZN": logs["3PM"],
                "Q1_PTS_L10": logs["Q1_PTS"][-10:],
                "Q1_REB_L10": logs["Q1_REB"][-10:],
                "Q1_AST_L10": logs["Q1_AST"][-10:],
                "Q1_PTS_SZN": logs["Q1_PTS"],
                "Q1_REB_SZN": logs["Q1_REB"],
                "Q1_AST_SZN": logs["Q1_AST"],
                "POS": pos_val,
                "TEAM": resolved_team
            }

    for raw_t, trade_dt in MANUAL_TRADED_STARTERS.items():
        norm_t = normalize_team_name(raw_t)
        if norm_t in team_played_dates:
            games_since = sum(1 for dt in team_played_dates[norm_t] if dt >= str(trade_dt))
            if games_since < TRADE_COOLDOWN_GAMES:
                traded_starter_cooldown.setdefault(norm_t, []).append(
                    f"Manual Trade Override ({games_since}/{TRADE_COOLDOWN_GAMES}g)"
                )

    for t_name, logs in opp_allowed_logs.items():
        if len(logs["REB"]) >= 2:
            team_db[t_name]["opp_reb"] = round(0.65 * float(np.mean(logs["REB"])) + 0.35 * team_db[t_name]["opp_reb"], 1)
        if len(logs["AST"]) >= 2:
            team_db[t_name]["opp_ast"] = round(0.65 * float(np.mean(logs["AST"])) + 0.35 * team_db[t_name]["opp_ast"], 1)
        if len(logs["PTS"]) >= 2:
            team_db[t_name]["def"] = round(0.80 * float(np.mean(logs["PTS"])) + 0.20 * team_db[t_name]["def"], 1)

    for t_name, g_logs in team_game_logs.items():
        base_off = team_db[t_name]["off"]
        base_def = team_db[t_name]["def"]

        if len(g_logs["off"]) >= 3:
            team_db[t_name]["l10_off"] = round(float(np.mean(g_logs["off"][-10:])), 1)
            team_db[t_name]["l10_def"] = round(float(np.mean(g_logs["def"][-10:])), 1)
        else:
            team_db[t_name]["l10_off"] = base_off
            team_db[t_name]["l10_def"] = base_def

        n_home = len(g_logs["home_off"])
        if n_home >= 2:
            w_h = min(0.75, n_home / 6.0)
            team_db[t_name]["home_off"] = round(w_h * float(np.mean(g_logs["home_off"])) + (1.0 - w_h) * base_off, 1)
            team_db[t_name]["home_def"] = round(w_h * float(np.mean(g_logs["home_def"])) + (1.0 - w_h) * base_def, 1)
        else:
            team_db[t_name]["home_off"] = base_off
            team_db[t_name]["home_def"] = base_def

        n_away = len(g_logs["away_off"])
        if n_away >= 2:
            w_a = min(0.75, n_away / 6.0)
            team_db[t_name]["away_off"] = round(w_a * float(np.mean(g_logs["away_off"])) + (1.0 - w_a) * base_off, 1)
            team_db[t_name]["away_def"] = round(w_a * float(np.mean(g_logs["away_def"])) + (1.0 - w_a) * base_def, 1)
        else:
            team_db[t_name]["away_off"] = base_off
            team_db[t_name]["away_def"] = base_def

        if len(g_logs["pace"]) >= 3:
            live_pace = float(np.mean(g_logs["pace"][-10:]))
            team_db[t_name]["pace"] = round(0.80 * live_pace + 0.20 * team_db[t_name]["pace"], 1)

    for t_name, p_logs in period_logs.items():
        if len(p_logs["q1_off"]) >= 2:
            team_db[t_name]["q1_off"] = round(0.65 * float(np.mean(p_logs["q1_off"])) + 0.35 * team_db[t_name]["q1_off"], 1)
            team_db[t_name]["q1_def"] = round(0.65 * float(np.mean(p_logs["q1_def"])) + 0.35 * team_db[t_name]["q1_def"], 1)
        if len(p_logs["h1_off"]) >= 2:
            team_db[t_name]["h1_off"] = round(0.65 * float(np.mean(p_logs["h1_off"])) + 0.35 * team_db[t_name]["h1_off"], 1)
            team_db[t_name]["h1_def"] = round(0.65 * float(np.mean(p_logs["h1_def"])) + 0.35 * team_db[t_name]["h1_def"], 1)

    pts_sorted = sorted(team_db.keys(), key=lambda x: team_db[x]["def"])
    reb_sorted = sorted(team_db.keys(), key=lambda x: team_db[x]["opp_reb"])
    ast_sorted = sorted(team_db.keys(), key=lambda x: team_db[x]["opp_ast"])

    opp_ranks = {}
    for t_name in team_db:
        opp_ranks[t_name] = {
            "PTS": pts_sorted.index(t_name) + 1,
            "REB": reb_sorted.index(t_name) + 1,
            "AST": ast_sorted.index(t_name) + 1,
            "3PM": pts_sorted.index(t_name) + 1,
            "PRA": pts_sorted.index(t_name) + 1
        }

    pos_avgs = {pos: {} for pos in ["G", "F", "C"]}
    team_pos_vals = {t: {pos: {} for pos in ["G", "F", "C"]} for t in team_db}

    for pos in ["G", "F", "C"]:
        for stat in ["PTS", "REB", "AST"]:
            all_vals = []
            for t_name in team_db:
                vals = opp_pos_allowed_logs[t_name][pos][stat]
                if vals:
                    all_vals.extend(vals)
            league_pos_avg = float(np.mean(all_vals)) if all_vals else 1.0
            pos_avgs[pos][stat] = max(1.0, league_pos_avg)

            for t_name in team_db:
                vals = opp_pos_allowed_logs[t_name][pos][stat]
                raw_pos_mean = float(np.mean(vals)) if len(vals) >= 2 else league_pos_avg
                team_pos_vals[t_name][pos][stat] = 0.65 * raw_pos_mean + 0.35 * league_pos_avg

    pos_ranks = {t: {pos: {} for pos in ["G", "F", "C"]} for t in team_db}
    pos_def_mults = {t: {pos: {} for pos in ["G", "F", "C"]} for t in team_db}

    for pos in ["G", "F", "C"]:
        for stat in ["PTS", "REB", "AST"]:
            sorted_teams = sorted(team_db.keys(), key=lambda x: team_pos_vals[x][pos][stat])
            for t_name in team_db:
                pos_ranks[t_name][pos][stat] = sorted_teams.index(t_name) + 1
                pos_def_mults[t_name][pos][stat] = round(team_pos_vals[t_name][pos][stat] / pos_avgs[pos][stat], 3)

    save_json(LIVE_STATS_CACHE_FILE, {
        "date": today_str,
        "schema_version": CACHE_SCHEMA_VERSION,
        "team_db": team_db,
        "player_db": player_db,
        "opp_ranks": opp_ranks,
        "pos_ranks": pos_ranks,
        "pos_def_mults": pos_def_mults,
        "fatigue_map": fatigue_map,
        "traded_starter_cooldown": traded_starter_cooldown
    })

    pace_sorted = sorted(team_db.items(), key=lambda x: x[1]["pace"], reverse=True)
    fast_str = ", ".join(f"{get_abbr(t)} ({d['pace']:.1f})" for t, d in pace_sorted[:3])
    slow_str = ", ".join(f"{get_abbr(t)} ({d['pace']:.1f})" for t, d in pace_sorted[-3:])
    starters_with_q1 = [k for k, v in player_db.items() if v.get("IS_STARTER") and len(v.get("Q1_PTS_SZN", [])) >= 7]
    print(f"✅ Synced {len(fetched_summaries)} season games & {len(player_db)} players ({len(starters_with_q1)} starters with 7+ 1Q logs)!")
    print(f"⏱️ Live Pace Audit — Fastest: [{fast_str}] | Slowest: [{slow_str}]")
    if traded_starter_cooldown:
        cool_str = ", ".join(f"{get_abbr(t)}: {', '.join(rs)}" for t, rs in traded_starter_cooldown.items())
        print(f"🚫 1Q Trade Cooldown Active (<{TRADE_COOLDOWN_GAMES}g): [{cool_str}]")
    else:
        print(f"✅ 1Q Trade Cooldown Check: No teams under {TRADE_COOLDOWN_GAMES}-game new-starter cooldown.")
    return team_db, player_db, opp_ranks, pos_ranks, pos_def_mults, fatigue_map, traded_starter_cooldown

def fetch_injured_players():
    """Returns (prop_excluded, confirmed_out, questionable_gtd, rested_players_info)."""
    prop_excluded = set()
    confirmed_out = set()
    questionable_gtd = set()
    rested_players_info = {}

    rest_pattern = re.compile(
        r"\b(rest|resting|rested|load management|injury management|injury maintenance)\b",
        re.IGNORECASE
    )

    def classify_injury(p_name, status_str, team_name="", inj_obj=None):
        if not p_name:
            return
        norm_p = normalize_name(p_name)
        s = str(status_str or "").lower()
        clean_status = ""
        if any(term in s for term in ["out", "doubtful", "injured", "suspension"]):
            prop_excluded.add(norm_p)
            confirmed_out.add(norm_p)
            clean_status = "Doubtful" if "doubtful" in s else "Out"
        elif any(term in s for term in ["questionable", "day-to-day", "gtd", "game time decision"]):
            prop_excluded.add(norm_p)
            questionable_gtd.add(norm_p)
            clean_status = "GTD"

        if clean_status and inj_obj is not None:
            details = inj_obj.get("details") or {}
            blob = " ".join([
                str(status_str or ""),
                str(details.get("type", "")),
                str(details.get("detail", "")),
                str(inj_obj.get("shortComment", "")),
                str(inj_obj.get("longComment", "")),
                str(inj_obj.get("description", ""))
            ])
            if rest_pattern.search(blob):
                prev = rested_players_info.get(norm_p, {})
                rested_players_info[norm_p] = {
                    "name": p_name,
                    "status": "Out" if (clean_status == "Out" or prev.get("status") == "Out") else clean_status,
                    "team": normalize_team_name(team_name) if team_name else prev.get("team", "")
                }

    try:
        inj_url = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/injuries"
        res = requests.get(inj_url, timeout=10).json()
        for team_entry in res.get("injuries", []):
            t_disp = team_entry.get("displayName", "")
            for inj in team_entry.get("injuries", []):
                classify_injury(
                    inj.get("athlete", {}).get("displayName"),
                    inj.get("status", ""),
                    team_name=t_disp,
                    inj_obj=inj
                )
    except:
        pass

    try:
        url = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard"
        res = requests.get(url, timeout=10).json()
        for event in res.get("events", []):
            for team in event["competitions"][0]["competitors"]:
                t_disp = team.get("team", {}).get("displayName", "")
                for inj in team.get("injuries", []):
                    classify_injury(
                        inj.get("athlete", {}).get("displayName"),
                        inj.get("status", ""),
                        team_name=t_disp,
                        inj_obj=inj
                    )
    except:
        pass

    return prop_excluded, confirmed_out, questionable_gtd, rested_players_info

def build_rested_stars_by_team(rested_players_info, player_db):
    """Filters rested players down to star-caliber players grouped by NBA team."""
    rested_stars = {}
    for norm_p, r_info in (rested_players_info or {}).items():
        p_data = player_db.get(norm_p, {})
        szn_pts = float(p_data.get("SZN_PTS", p_data.get("PTS", 0.0)))
        szn_pra = float(p_data.get("SZN_PRA", p_data.get("PRA", 0.0)))
        szn_ast = float(p_data.get("SZN_AST", p_data.get("AST", 0.0)))
        szn_reb = float(p_data.get("SZN_REB", p_data.get("REB", 0.0)))
        szn_min = float(p_data.get("SZN_MIN", 0.0))

        is_star = (
            szn_pts >= STAR_REST_MIN_PTS
            or szn_pra >= STAR_REST_MIN_PRA
            or (szn_min >= 28.0 and (szn_ast >= 7.0 or szn_reb >= 10.0))
        )
        if not is_star:
            continue

        t_name = normalize_team_name(r_info.get("team") or p_data.get("TEAM", ""))
        if not t_name:
            continue
        rested_stars.setdefault(t_name, []).append({
            "name": r_info.get("name") or p_data.get("NAME") or norm_p.title(),
            "status": r_info.get("status", "Out"),
            "ab": get_abbr(t_name)
        })
    return rested_stars

def format_game_rest_note(home, away, rested_stars_by_team, inline=False):
    """Returns a formatted star-rest note for a game, or empty string if none."""
    items = []
    for t_name in [away, home]:
        for s in rested_stars_by_team.get(t_name, []):
            items.append(f"{s['name']} ({s['ab']} - {s['status']})")
    if not items:
        return ""
    joined = ", ".join(items)
    if inline:
        return f"  •  💤 **Rest:** {joined}"
    return f"\n💤 **Star Rested:** {joined}"

def format_non_starter_warning(p_info, p_team, inline=False):
    """Returns a warning label if the player has not started > 50% of their team's last 10 games."""
    if not p_info.get("NOT_NORMAL_STARTER", False):
        return ""
    starts = int(p_info.get("TEAM_L10_STARTS", 0))
    games = int(p_info.get("TEAM_L10_GAMES", 0))
    if games <= 0:
        return ""
    t_ab = get_abbr(p_team)
    if inline:
        return f"  •  ⚠️ **Not Reg. Starter** *({starts}/{games} {t_ab} L{games})*"
    return f"\n⚠️ **Not Regular Starter:** Started {starts}/{games} of {t_ab}'s L{games} games"

def calc_team_injury_deduction(team_name, player_db, confirmed_out, questionable_gtd):
    """Deducts projected team points for Out (100%) & Questionable/GTD (55%) scorers."""
    penalty = 0.0
    gtd_star_count = 0
    for norm_p, p_data in player_db.items():
        if p_data.get("TEAM") != team_name or p_data.get("LAST_10D_GAMES", 0) < 1:
            continue
        pts = p_data.get("SZN_PTS", p_data.get("PTS", 0.0))
        if pts < 11.0:
            continue
        if norm_p in confirmed_out:
            penalty += (pts - 8.0) * 0.20
        elif norm_p in questionable_gtd:
            penalty += (pts - 8.0) * 0.11
            if pts >= 13.5:
                gtd_star_count += 1
    return min(penalty, 14.5), gtd_star_count

def calc_team_fatigue_penalty(team_name, is_home, fatigue_map):
    """Calculates graduated point penalty for B2B, 3-in-4, and OT hangover."""
    f_info = fatigue_map.get(team_name, {})
    pen = 0.0
    if f_info.get("is_b2b"):
        pen += 1.9 if is_home else 2.5
    if f_info.get("is_3in4"):
        pen += 0.9 if f_info.get("is_b2b") else (1.4 if is_home else 1.8)
    if f_info.get("is_ot"):
        pen += 0.8
    return min(pen, 4.2)

def calc_teammate_usage_boost(norm_p, team_name, player_pos, stat_code, player_db, confirmed_out, questionable_gtd):
    """Fresh-Injury Usage Boost (capped at +6%, only counts teammates active in last 10 days)."""
    if not team_name:
        return 1.0, 0.0, 0.0
    missing_pts = 0.0
    missing_ast = 0.0
    missing_reb = 0.0
    missing_team_mins = 0.0
    missing_pos_mins = 0.0

    for other_p, p_data in player_db.items():
        if other_p == norm_p or p_data.get("TEAM") != team_name or p_data.get("LAST_10D_GAMES", 0) < 1:
            continue
        weight = 1.0 if other_p in confirmed_out else (0.55 if other_p in questionable_gtd else 0.0)
        if weight <= 0.0:
            continue
        pts = p_data.get("SZN_PTS", p_data.get("PTS", 0.0))
        ast = p_data.get("SZN_AST", p_data.get("AST", 0.0))
        reb = p_data.get("SZN_REB", p_data.get("REB", 0.0))
        mins = p_data.get("SZN_MIN", 20.0)
        other_pos = p_data.get("POS", "G")

        if mins >= 16.0:
            missing_team_mins += mins * weight
            if other_pos == player_pos:
                missing_pos_mins += mins * weight
        if pts >= 14.0:
            missing_pts += pts * weight
        if ast >= 4.8:
            missing_ast += ast * weight
        if reb >= 6.0:
            missing_reb += reb * weight

    total_missing_impact = missing_pts + missing_ast + missing_reb
    pos_min_boost = min(0.03, missing_pos_mins * 0.0010)

    if stat_code in ["PTS", "3PM"]:
        mult = 1.0 + (missing_pts * 0.0016) + pos_min_boost
    elif stat_code == "AST":
        mult = 1.0 + (missing_ast * 0.0050) + pos_min_boost
    elif stat_code == "REB":
        mult = 1.0 + (missing_reb * 0.0040) + pos_min_boost
    else:
        mult = 1.0 + (total_missing_impact * 0.0013) + pos_min_boost

    return min(1.06, mult), total_missing_impact, missing_team_mins

def is_spot_starter_under_trap(pick_dir, stat_code, line, szn_avg, l10_avg, szn_min, usage_boost_mult, missing_team_impact, missing_team_mins):
    """Blocks Under bets when lines or usage spike due to fresh teammate absences."""
    if pick_dir != "Under":
        return False
    anchor = max(szn_avg, l10_avg, 0.5)
    if szn_min < MIN_FG_PROP_AVG_MINUTES:
        return True
    if missing_team_impact >= 30.0 or missing_team_mins >= 35.0:
        return True
    if szn_min < 29.0 and (missing_team_mins >= 18.0 or usage_boost_mult >= 1.02 or missing_team_impact >= 20.0):
        return True
    if line >= (anchor * 1.28):
        return True
    if stat_code == "PRA":
        if (line - anchor) >= 4.5:
            return True
        if (missing_team_impact >= 15.0 or missing_team_mins >= 18.0) and line >= (anchor * 1.18):
            return True
    if stat_code == "PTS" and (line - anchor) >= 3.5:
        return True
    if stat_code in ["REB", "AST"] and (line - anchor) >= 1.6:
        return True
    return False

def get_matchup_dot(opp_rank, pick_dir):
    if pick_dir == "Over":
        return "🟢" if opp_rank >= 21 else ("🔴" if opp_rank <= 10 else "🟡")
    else:
        return "🟢" if opp_rank <= 10 else ("🔴" if opp_rank >= 21 else "🟡")

def post_alert_to_discord(base_text, prefix="⏳ "):
    """Posts to all configured Discord webhooks and returns a {slot: message_id} dict."""
    if not DISCORD_WEBHOOKS:
        print("⚠️ Error: No DISCORD_WEBHOOK_URL secrets are set in GitHub Settings!")
        return {}
    msg_ids = {}
    for slot, webhook_url in DISCORD_WEBHOOKS.items():
        try:
            res = requests.post(
                f"{webhook_url}?wait=true",
                json={"content": f"{prefix}{base_text}"},
                timeout=10
            )
            if res.status_code in [200, 204]:
                data = res.json() if res.content else {}
                if data.get("id"):
                    msg_ids[slot] = data["id"]
            else:
                print(f"⚠️ Discord post error ({slot}, HTTP {res.status_code}): {res.text[:150]}")
        except Exception as e:
            print(f"⚠️ Discord post exception ({slot}): {e}")
    return msg_ids

def patch_discord_messages(bet, new_content):
    """Patches all Discord webhook copies of a tracked bet."""
    if not DISCORD_WEBHOOKS:
        return False
    target_msgs = bet.get("message_ids")
    if not target_msgs and bet.get("message_id"):
        target_msgs = {"primary": bet["message_id"]}
    any_patched = False
    for slot, m_id in (target_msgs or {}).items():
        webhook_url = DISCORD_WEBHOOKS.get(slot)
        if not webhook_url or not m_id:
            continue
        try:
            patch_res = requests.patch(
                f"{webhook_url}/messages/{m_id}",
                json={"content": new_content},
                timeout=10
            )
            if patch_res.status_code == 200:
                any_patched = True
            else:
                print(f"⚠️ Discord grade patch error ({slot}, HTTP {patch_res.status_code})")
        except Exception as e:
            print(f"⚠️ Discord grade patch exception ({slot}): {e}")
    return any_patched

def render_builder_text(bet):
    """Renders a Builder Parlay card with live leg statuses, season hit rate, bounce-back, starter & rest notes."""
    b_num = bet.get("builder_num", 1)
    p_type = bet.get("parlay_type", "Cross-Game")
    legs = bet.get("legs", [])
    book_lbl = BOOK_LABELS.get(bet.get("book", "fanduel"), "FD")
    juice = int(bet.get("juice", -110))

    lines = [
        f"**🧩 NBA BUILDER #{b_num} — {p_type} ({len(legs)} Legs)** `({juice:+d} • {book_lbl})`"
    ]
    for leg in legs:
        st = leg.get("status", "PENDING")
        l_icon = "✅" if st == "WIN" else ("❌" if st == "LOSS" else ("➖" if st == "PUSH" else "▫️"))
        act_str = ""
        if st != "PENDING" and leg.get("actual") is not None:
            act_val = leg["actual"]
            if act_val == "DNP":
                act_str = " *(DNP - Void)*"
            else:
                act_str = f" *(Act: {format_stat_val(act_val)})*"
        szn_str = ""
        if leg.get("szn_n"):
            szn_pct = (leg["szn_hits"] / float(leg["szn_n"])) * 100.0
            szn_str = f" • Szn: {leg['szn_hits']}/{leg['szn_n']} ({szn_pct:.0f}%)"
        bb_str = ""
        if leg.get("missed_last") and leg.get("last_val") is not None:
            bb_str = f"  •  🔄 **Bounce-Back** *(Last: {format_stat_val(leg['last_val'])})*"
        starter_warn_str = leg.get("starter_warn_inline", "")
        rest_str = leg.get("rest_inline", "")
        lines.append(
            f"{l_icon} **{leg['player']} — {leg['pick_dir']} {leg['line']} {leg['stat']}** `({int(leg['juice']):+d})`{act_str}\n"
            f"   🎯 **{leg['hits']}/10{szn_str}** *(Avg: {leg['fg_avg']:.1f})*{bb_str}  •  🟢 vs {leg['opp_ab']} Def: **#{leg['opp_def_rk']}** *({leg['pos']}: #{leg['emp_pos_rk']})*  •  🏀 {leg['matchup']} *({leg['time_short']})*{starter_warn_str}{rest_str}"
        )
    lines.append(DIVIDER)
    return "\n".join(lines)

def select_best_builder_combo(legs_pool, used_players):
    """Finds the best 2–4 leg non-overlapping builder parlay (-110 to +260)."""
    avail = [lg for lg in legs_pool if lg["norm_p"] not in used_players]
    if len(avail) < BUILDER_MIN_LEGS:
        return None

    ranked_pool = sorted(
        avail,
        key=lambda x: (
            x["hits"],
            x["matchup_strength"],
            1 if x.get("missed_last") else 0,
            x["cushion_ratio"],
            x["juice"]
        ),
        reverse=True
    )[:20]

    min_dec = american_to_decimal(BUILDER_MIN_PARLAY_ODDS) - 0.001
    max_dec = american_to_decimal(BUILDER_MAX_PARLAY_ODDS) + 0.01

    best_score = -1e9
    best_result = None

    for k in range(BUILDER_MIN_LEGS, min(BUILDER_MAX_LEGS, len(ranked_pool)) + 1):
        for combo in combinations(ranked_pool, k):
            team_stat_keys = {(lg["player_team"], lg["stat"], lg["pick_dir"]) for lg in combo}
            if len(team_stat_keys) < k:
                continue

            comb_dec = 1.0
            for lg in combo:
                comb_dec *= american_to_decimal(lg["juice"])

            if comb_dec < min_dec or comb_dec > max_dec:
                continue

            unique_games = len({lg["match_key"] for lg in combo})
            if unique_games == k:
                parlay_type = "Cross-Game"
                corr_bonus = 3.0
            elif unique_games == 1:
                parlay_type = "SGP"
                corr_bonus = 0.0
            else:
                parlay_type = "SGP+"
                corr_bonus = 1.5

            avg_hits = float(np.mean([lg["hits"] for lg in combo]))
            avg_m_str = float(np.mean([lg["matchup_strength"] for lg in combo]))
            avg_cush = float(np.mean([lg["cushion_ratio"] for lg in combo]))
            bounce_bonus = sum(0.35 for lg in combo if lg.get("missed_last"))
            leg_penalty = (k - 2) * 0.45
            odds_closeness = -abs(comb_dec - 2.15) * 0.65

            score = (
                (avg_hits * 5.0)
                + corr_bonus
                + (avg_m_str * 0.15)
                + min(avg_cush, 1.0) * 1.2
                + bounce_bonus
                - leg_penalty
                + odds_closeness
            )
            if score > best_score:
                best_score = score
                best_result = (combo, comb_dec, parlay_type)

    return best_result

def scan_daily_builder_parlays():
    """
    Full-Slate Builder Sweep:
    - Sweeps ALL remaining games on today's slate (independent of the 90-min 1Q window).
    - Posts up to 2 non-overlapping 2–4 leg builders (>= -110 odds, >= 9/10 L10, >= 60% Szn,
      leg floor -320, green matchup).
    - Flags non-regular starters (<= 50% of team's L10), rested stars, and bounce-back legs.
    """
    global _LAST_BUILDER_SWEEP_TS

    if not SCAN_BUILDER_PARLAYS:
        return

    central_tz = pytz.timezone("America/Chicago")
    now_utc = datetime.now(timezone.utc)
    today_ct_str = now_utc.astimezone(central_tz).strftime("%Y-%m-%d")

    tracked_bets = load_json(TRACKER_FILE, [])
    existing_builders_today = [
        b for b in tracked_bets
        if b.get("market") == "BUILDER_PARLAY" and b.get("bet_key", "").startswith(today_ct_str)
    ]
    if len(existing_builders_today) >= MAX_BUILDERS_PER_DAY:
        return

    now_ts = time.time()
    if _LAST_BUILDER_SWEEP_TS > 0 and (now_ts - _LAST_BUILDER_SWEEP_TS) < BUILDER_SWEEP_RETRY_SECONDS:
        return

    if not should_run_builder_sweep_now():
        return

    _LAST_BUILDER_SWEEP_TS = now_ts

    prop_excluded, confirmed_out, questionable_gtd, rested_players_info = fetch_injured_players()
    stats_db, player_db, opp_ranks, pos_ranks, pos_def_mults, fatigue_map, _ = sync_live_nba_data()
    rested_stars_by_team = build_rested_stars_by_team(rested_players_info, player_db)

    used_builder_players = set()
    for b in existing_builders_today:
        for lg in b.get("legs", []):
            if lg.get("player"):
                used_builder_players.add(normalize_name(lg["player"]))

    ev_list_url = "https://api.the-odds-api.com/v4/sports/basketball_nba/events"
    res = requests.get(ev_list_url, params={"apiKey": THE_ODDS_API_KEY}, timeout=10)
    if res.status_code != 200:
        print(f"⚠️ Builder Events API Error ({res.status_code}): {res.text[:150]}")
        return

    today_events = []
    for g in res.json():
        dt_utc = datetime.fromisoformat(g["commence_time"].replace("Z", "+00:00"))
        if dt_utc <= now_utc:
            continue
        date_str = dt_utc.astimezone(central_tz).strftime("%Y-%m-%d")
        if date_str != today_ct_str:
            continue
        today_events.append((g, dt_utc))

    if not today_events:
        return

    alt_stat_map = {
        "player_points_alternate": "PTS",
        "player_rebounds_alternate": "REB",
        "player_assists_alternate": "AST",
        "player_threes_alternate": "3PM"
    }

    best_legs_by_book = {bk: {} for bk in BUILDER_BOOK_PRIORITY}
    last_credits_rem = res.headers.get("x-requests-remaining")
    games_swept = 0

    for g, dt_utc in today_events[:MAX_DEEP_SCAN_GAMES_PER_RUN]:
        event_id = g["id"]
        home = normalize_team_name(g["home_team"])
        away = normalize_team_name(g["away_team"])
        h_ab = get_abbr(home)
        a_ab = get_abbr(away)
        time_short = dt_utc.astimezone(central_tz).strftime("%-I:%M%p").lower()
        match_key = f"{today_ct_str}_{away}_vs_{home}"
        rest_inline = format_game_rest_note(home, away, rested_stars_by_team, inline=True)

        h_ranks = opp_ranks.get(home, {"PTS": 15, "REB": 15, "AST": 15, "3PM": 15, "PRA": 15})
        a_ranks = opp_ranks.get(away, {"PTS": 15, "REB": 15, "AST": 15, "3PM": 15, "PRA": 15})

        ev_url = f"https://api.the-odds-api.com/v4/sports/basketball_nba/events/{event_id}/odds"
        ev_params = {
            "apiKey": THE_ODDS_API_KEY,
            "markets": BUILDER_MARKETS_LIST,
            "bookmakers": ",".join(BUILDER_BOOK_PRIORITY),
            "oddsFormat": "american"
        }
        ev_res = requests.get(ev_url, params=ev_params, timeout=10)
        if ev_res.headers.get("x-requests-remaining") is not None:
            last_credits_rem = ev_res.headers.get("x-requests-remaining")
        if ev_res.status_code != 200:
            continue
        games_swept += 1

        ev_data = ev_res.json()
        for b in ev_data.get("bookmakers", []):
            b_key = b.get("key", "")
            if b_key not in best_legs_by_book:
                continue

            for m in b.get("markets", []):
                m_key = m.get("key", "")
                if m_key not in alt_stat_map:
                    continue
                stat_code = alt_stat_map[m_key]
                dvp_stat_key = "PTS" if stat_code in ["PTS", "3PM"] else stat_code

                for o in m.get("outcomes", []):
                    p_name = o.get("description", "")
                    side = o.get("name", "")
                    if not p_name or side not in ["Over", "Under"] or "point" not in o:
                        continue

                    juice = int(o["price"])
                    if juice < BUILDER_MIN_LEG_ODDS or juice > BUILDER_MAX_LEG_ODDS:
                        continue

                    norm_p = normalize_name(p_name)
                    if norm_p in prop_excluded or norm_p in used_builder_players or norm_p not in player_db:
                        continue

                    p_info = player_db[norm_p]
                    if not p_info.get("IS_STARTER", False) or p_info.get("SZN_MIN", 0.0) < MIN_STARTER_AVG_MINUTES:
                        continue

                    p_team = normalize_team_name(p_info.get("TEAM", ""))
                    if p_team not in [home, away]:
                        continue

                    fg_szn_logs = p_info.get(f"FG_{stat_code}_SZN") or p_info.get(f"FG_{stat_code}_L10", [])
                    fg_logs = fg_szn_logs[-10:]
                    if len(fg_logs) < 10:
                        continue

                    line = float(o["point"])
                    if side == "Over":
                        hits = sum(1 for v in fg_logs if v > line)
                        szn_hits = sum(1 for v in fg_szn_logs if v > line)
                    else:
                        hits = sum(1 for v in fg_logs if v < line)
                        szn_hits = sum(1 for v in fg_szn_logs if v < line)

                    if hits < BUILDER_MIN_L10_HITS:
                        continue

                    szn_n = len(fg_szn_logs)
                    if szn_n == 0 or (szn_hits / float(szn_n)) < MIN_SEASON_HIT_RATE:
                        continue

                    fg_avg = float(np.mean(fg_logs))
                    if (side == "Over" and fg_avg <= line) or (side == "Under" and fg_avg >= line):
                        continue

                    p_pos = p_info.get("POS", "G")
                    usage_boost_mult, missing_team_impact, missing_team_mins = calc_teammate_usage_boost(
                        norm_p, p_team, p_pos, stat_code, player_db, confirmed_out, questionable_gtd
                    )
                    if side == "Under" and (usage_boost_mult >= 1.03 or missing_team_mins >= 22.0 or missing_team_impact >= 25.0):
                        continue

                    if p_team == home:
                        opp_team_name, opp_r, opp_ab_str = away, a_ranks, a_ab
                    else:
                        opp_team_name, opp_r, opp_ab_str = home, h_ranks, h_ab

                    opp_def_rk = opp_r[stat_code]
                    emp_pos_rk = pos_ranks.get(opp_team_name, {}).get(p_pos, {}).get(dvp_stat_key, opp_def_rk)
                    blended_def_rk = int(round(0.50 * opp_def_rk + 0.50 * emp_pos_rk))
                    dot = get_matchup_dot(blended_def_rk, side)

                    if dot != "🟢":
                        continue
                    if (side == "Over" and emp_pos_rk < 16) or (side == "Under" and emp_pos_rk > 15):
                        continue

                    last_val = fg_logs[-1]
                    missed_last = (last_val <= line) if side == "Over" else (last_val >= line)
                    starter_warn_inline = format_non_starter_warning(p_info, p_team, inline=True)

                    matchup_strength = blended_def_rk if side == "Over" else (31 - blended_def_rk)
                    cushion = (fg_avg - line) if side == "Over" else (line - fg_avg)
                    cushion_ratio = cushion / max(1.0, abs(line))

                    leg_obj = {
                        "player": p_name,
                        "norm_p": norm_p,
                        "player_team": p_team,
                        "pos": p_pos,
                        "home": home,
                        "away": away,
                        "match_key": match_key,
                        "matchup": f"{a_ab}@{h_ab}",
                        "time_short": time_short,
                        "date_str": today_ct_str,
                        "stat": stat_code,
                        "pick_dir": side,
                        "line": line,
                        "juice": juice,
                        "hits": hits,
                        "szn_hits": szn_hits,
                        "szn_n": szn_n,
                        "fg_avg": round(fg_avg, 1),
                        "missed_last": bool(missed_last),
                        "last_val": last_val,
                        "not_normal_starter": bool(p_info.get("NOT_NORMAL_STARTER", False)),
                        "team_l10_starts": int(p_info.get("TEAM_L10_STARTS", 0)),
                        "team_l10_games": int(p_info.get("TEAM_L10_GAMES", 0)),
                        "starter_warn_inline": starter_warn_inline,
                        "rest_inline": rest_inline,
                        "opp_ab": opp_ab_str,
                        "opp_def_rk": opp_def_rk,
                        "emp_pos_rk": emp_pos_rk,
                        "matchup_strength": matchup_strength,
                        "cushion_ratio": round(cushion_ratio, 3),
                        "status": "PENDING",
                        "actual": None
                    }

                    prev = best_legs_by_book[b_key].get(norm_p)
                    cand_rank = (hits, juice, 1 if missed_last else 0, cushion_ratio)
                    prev_rank = (
                        prev["hits"], prev["juice"], 1 if prev.get("missed_last") else 0, prev["cushion_ratio"]
                    ) if prev else None
                    if prev is None or cand_rank > prev_rank:
                        best_legs_by_book[b_key][norm_p] = leg_obj

    builders_posted_now = 0
    next_builder_num = len(existing_builders_today) + 1

    while (len(existing_builders_today) + builders_posted_now) < MAX_BUILDERS_PER_DAY:
        chosen_book = None
        chosen_combo = None
        chosen_dec = None
        chosen_type = None

        for b_key in BUILDER_BOOK_PRIORITY:
            legs_pool = list(best_legs_by_book[b_key].values())
            res_combo = select_best_builder_combo(legs_pool, used_builder_players)
            if res_combo is not None:
                chosen_book = b_key
                chosen_combo, chosen_dec, chosen_type = res_combo
                break

        if chosen_combo is None:
            break

        comb_american = decimal_to_american(chosen_dec)
        bet_key = f"{today_ct_str}_BUILDER_{next_builder_num}"
        payload = {
            "bet_key": bet_key,
            "date_str": today_ct_str,
            "market": "BUILDER_PARLAY",
            "builder_num": next_builder_num,
            "parlay_type": chosen_type,
            "book": chosen_book,
            "juice": comb_american,
            "units": FLAT_BET_UNITS,
            "legs": list(chosen_combo),
            "status": "PENDING"
        }
        base_text = render_builder_text(payload)
        payload["base_text"] = base_text

        msg_ids = post_alert_to_discord(base_text)
        if msg_ids:
            payload["message_id"] = msg_ids.get("primary")
            payload["message_ids"] = msg_ids
            tracked_bets.append(payload)
            for lg in chosen_combo:
                used_builder_players.add(lg["norm_p"])
            builders_posted_now += 1
            next_builder_num += 1
        else:
            break

    if builders_posted_now > 0:
        save_json(TRACKER_FILE, tracked_bets)

    book_counts = ", ".join(f"{BOOK_LABELS.get(bk, bk)}:{len(best_legs_by_book[bk])}" for bk in BUILDER_BOOK_PRIORITY)
    print(
        f"🧩 V17.6 Builder Sweep ({today_ct_str}): Swept {games_swept} game(s) | "
        f"9/10+60%Szn Green Legs ({BUILDER_MIN_LEG_ODDS} floor) [{book_counts}] | Posted {builders_posted_now} new "
        f"({len(existing_builders_today) + builders_posted_now}/{MAX_BUILDERS_PER_DAY} today) | "
        f"Credits Remaining: {last_credits_rem}"
    )

def scan_all_fanduel_markets():
    # 1. Full-Slate Builder Sweep (runs independently of 90-min gate; stops once 2 posted)
    scan_daily_builder_parlays()

    # 2. Free ESPN check for 1Q Props & 1Q/1H Totals (strictly inside 90-min pre-tip window)
    if not has_game_in_pre_tip_window():
        central_tz = pytz.timezone("America/Chicago")
        now_str = datetime.now(timezone.utc).astimezone(central_tz).strftime("%-I:%M %p CST")
        print(f"⏸️ [{now_str}] No games within {PRE_TIP_SCAN_WINDOW_MINUTES}-min pre-tip window — skipping 1Q/1H Odds API call (0 credits used).")
        return

    tracked_bets = load_json(TRACKER_FILE, [])
    already_posted = {b["bet_key"] for b in tracked_bets}
    prop_excluded, confirmed_out, questionable_gtd, rested_players_info = fetch_injured_players()

    stats_db, player_db, opp_ranks, pos_ranks, pos_def_mults, fatigue_map, traded_starter_cooldown = sync_live_nba_data()
    rested_stars_by_team = build_rested_stars_by_team(rested_players_info, player_db)

    avg_off = float(np.mean([v["off"] for v in stats_db.values()]))
    avg_pace = float(np.mean([v["pace"] for v in stats_db.values()]))
    avg_q1_off = float(np.mean([v["q1_off"] for v in stats_db.values()]))
    avg_h1_off = float(np.mean([v["h1_off"] for v in stats_db.values()]))
    avg_opp_reb = float(np.mean([v["opp_reb"] for v in stats_db.values()]))
    avg_opp_ast = float(np.mean([v["opp_ast"] for v in stats_db.values()]))

    central_tz = pytz.timezone("America/Chicago")
    now_utc = datetime.now(timezone.utc)
    today_ct_str = now_utc.astimezone(central_tz).strftime("%Y-%m-%d")

    posted_players_today = set()
    posted_fg_teams_today = set()
    posted_fg_props_today_count = 0

    for b in tracked_bets:
        if not b.get("bet_key", "").startswith(today_ct_str):
            continue
        mkt = b.get("market", "")
        if mkt in ["PLAYER_PROP", "PLAYER_PROP_Q1"] and b.get("player"):
            norm_b_p = normalize_name(b["player"])
            posted_players_today.add((today_ct_str, norm_b_p))
            if mkt == "PLAYER_PROP":
                posted_fg_props_today_count += 1
                p_team = normalize_team_name(b.get("player_team") or player_db.get(norm_b_p, {}).get("TEAM", ""))
                if p_team:
                    posted_fg_teams_today.add((today_ct_str, p_team))

    need_fg_board = (SCAN_FULL_GAME or SCAN_PLAYER_PROPS)
    if need_fg_board:
        url = "https://api.the-odds-api.com/v4/sports/basketball_nba/odds"
        params = {
            "apiKey": THE_ODDS_API_KEY,
            "markets": "totals,spreads",
            "bookmakers": BOOKMAKERS_LIST,
            "oddsFormat": "american"
        }
    else:
        url = "https://api.the-odds-api.com/v4/sports/basketball_nba/events"
        params = {"apiKey": THE_ODDS_API_KEY}

    res = requests.get(url, params=params, timeout=10)
    last_credits_rem = res.headers.get("x-requests-remaining")
    if res.status_code != 200:
        print(f"⚠️ Odds API Error ({res.status_code}): {res.text[:200]}")
        return

    events = res.json()
    deep_scans_done = 0
    games_in_window = 0

    slate_fg_prop_candidates = []

    q1_offers_by_book = {"PTS": {}, "REB": {}, "AST": {}}
    q1_filter_stats = {
        k: {
            "raw_players": 0, "not_starter": 0, "trade_cooldown": 0, "low_logs": 0,
            "lt_7_hits": 0, "lt_4_of_5": 0, "lt_60_szn": 0,
            "heavy_juice": 0, "non_green": 0, "cons_or_inj": 0, "posted": 0
        }
        for k in ["PTS", "REB", "AST"]
    }

    for g in events:
        fd_markets, other_books = extract_fanduel_and_consensus(g.get("bookmakers", []))
        if need_fg_board and not fd_markets:
            continue

        dt_utc = datetime.fromisoformat(g["commence_time"].replace("Z", "+00:00"))
        mins_until_tip = (dt_utc - now_utc).total_seconds() / 60.0
        if mins_until_tip <= 0 or mins_until_tip > PRE_TIP_SCAN_WINDOW_MINUTES:
            continue

        date_str = dt_utc.astimezone(central_tz).strftime("%Y-%m-%d")
        if date_str != today_ct_str:
            continue

        games_in_window += 1
        event_id = g["id"]
        home = normalize_team_name(g["home_team"])
        away = normalize_team_name(g["away_team"])
        h_ab = get_abbr(home)
        a_ab = get_abbr(away)
        time_short = dt_utc.astimezone(central_tz).strftime("%-I:%M%p").lower()
        match_key = f"{date_str}_{away}_vs_{home}"
        rest_line = format_game_rest_note(home, away, rested_stars_by_team, inline=False)

        has_posted_game_total = any(
            f"{match_key}_{sfx}" in already_posted
            for sfx in ["FG_TOTAL", "totals_h1", "totals_q1"]
        )
        game_total_candidates = []

        default_team_row = {
            "off": avg_off, "def": avg_off, "l10_off": avg_off, "l10_def": avg_off,
            "home_off": avg_off, "home_def": avg_off, "away_off": avg_off, "away_def": avg_off,
            "pace": avg_pace, "opp_reb": avg_opp_reb, "opp_ast": avg_opp_ast,
            "q1_off": avg_q1_off, "q1_def": avg_q1_off, "h1_off": avg_h1_off, "h1_def": avg_h1_off
        }
        h_stats = stats_db.get(home, default_team_row)
        a_stats = stats_db.get(away, default_team_row)
        h_ranks = opp_ranks.get(home, {"PTS": 15, "REB": 15, "AST": 15, "3PM": 15, "PRA": 15})
        a_ranks = opp_ranks.get(away, {"PTS": 15, "REB": 15, "AST": 15, "3PM": 15, "PRA": 15})

        exp_pace = (h_stats["pace"] * a_stats["pace"]) / avg_pace
        team_avg_pace = (h_stats["pace"] + a_stats["pace"]) / 2.0
        pace_scaler = exp_pace / team_avg_pace

        h_eff_off = 0.40 * h_stats["off"] + 0.35 * h_stats.get("l10_off", h_stats["off"]) + 0.25 * h_stats.get("home_off", h_stats["off"])
        h_eff_def = 0.40 * h_stats["def"] + 0.35 * h_stats.get("l10_def", h_stats["def"]) + 0.25 * h_stats.get("home_def", h_stats["def"])
        a_eff_off = 0.40 * a_stats["off"] + 0.35 * a_stats.get("l10_off", a_stats["off"]) + 0.25 * a_stats.get("away_off", a_stats["off"])
        a_eff_def = 0.40 * a_stats["def"] + 0.35 * a_stats.get("l10_def", a_stats["def"]) + 0.25 * a_stats.get("away_def", a_stats["def"])

        raw_h_pts = ((h_eff_off + a_eff_def) / 2.0) * pace_scaler
        raw_a_pts = ((a_eff_off + h_eff_def) / 2.0) * pace_scaler

        h_inj_pen, h_gtd_stars = calc_team_injury_deduction(home, player_db, confirmed_out, questionable_gtd)
        a_inj_pen, a_gtd_stars = calc_team_injury_deduction(away, player_db, confirmed_out, questionable_gtd)

        h_fat_pen = calc_team_fatigue_penalty(home, True, fatigue_map)
        a_fat_pen = calc_team_fatigue_penalty(away, False, fatigue_map)
        hca_val = get_team_hca(home)

        true_net_rtg_diff = ((h_eff_off - h_eff_def) - (a_eff_off - a_eff_def)) * pace_scaler
        shrunk_eff_diff = true_net_rtg_diff * SPREAD_SHRINKAGE
        stat_model_margin = shrunk_eff_diff + hca_val - (h_inj_pen - a_inj_pen) - (h_fat_pen - a_fat_pen)

        raw_total = raw_h_pts + raw_a_pts
        league_avg_total = avg_off * 2.0
        model_total = (0.90 * raw_total + 0.10 * league_avg_total) - (h_inj_pen + a_inj_pen) * 0.65 - (h_fat_pen + a_fat_pen) * 0.50

        fg_spread_abs = abs(stat_model_margin)

        # --- A. FULL-GAME TOTALS & SPREADS (PAUSED IN V17.6) ---
        if SCAN_FULL_GAME:
            for m in fd_markets:
                if m["key"] == "totals":
                    bet_key = f"{match_key}_FG_TOTAL"
                    if not has_posted_game_total and bet_key not in already_posted and (h_gtd_stars + a_gtd_stars) < 3:
                        over_o = next((o for o in m["outcomes"] if o["name"] == "Over"), None)
                        under_o = next((o for o in m["outcomes"] if o["name"] == "Under"), None)
                        if over_o and under_o:
                            line = float(over_o["point"])
                            diff = model_total - line
                            pick_dir = "Over" if diff >= 0 else "Under"
                            juice = int(over_o["price"]) if diff >= 0 else int(under_o["price"])

                            mkt_cons, mkt_prob = get_devigged_total_or_prop_consensus(other_books, "totals", pick_dir, line)

                            anchor_total = mkt_cons if mkt_cons is not None else line
                            if abs(model_total - anchor_total) > MAX_FG_TOTAL_DISLOCATION:
                                continue

                            if mkt_cons is not None:
                                if (pick_dir == "Over" and (mkt_cons - line) <= -1.5) or (pick_dir == "Under" and (mkt_cons - line) >= 1.5):
                                    continue
                            if mkt_prob is not None and mkt_prob < 0.49:
                                continue

                            stat_win_prob = norm.cdf(abs(diff) / NBA_STD_DEV_TOTAL)
                            win_prob = (0.60 * stat_win_prob + 0.40 * mkt_prob) if mkt_prob is not None else stat_win_prob
                            edge = win_prob - american_to_implied_prob(juice)
                            if edge >= MIN_EDGE_FG_TOTAL:
                                ev_pct = edge * 100.0
                                units = FLAT_BET_UNITS
                                mkt_str = f" *(Mkt: {mkt_cons:.1f})*" if mkt_cons is not None else ""
                                base_text = (
                                    f"**{a_ab} @ {h_ab} — {pick_dir} {line}** `({juice:+d})`\n"
                                    f"🔥 **+{ev_pct:.1f}% EV**  •  📊 Proj: **{model_total:.1f}**{mkt_str}\n"
                                    f"🛡️ Def: {a_ab} #{a_ranks['PTS']} vs {h_ab} #{h_ranks['PTS']}  •  🕒 {time_short}{rest_line}\n"
                                    f"{DIVIDER}"
                                )
                                payload = {
                                    "bet_key": bet_key,
                                    "away": away,
                                    "home": home,
                                    "market": "FG_TOTAL",
                                    "line": line,
                                    "pick_dir": pick_dir,
                                    "juice": juice,
                                    "units": units,
                                    "base_text": base_text,
                                    "status": "PENDING"
                                }
                                game_total_candidates.append((edge, base_text, payload))

                elif m["key"] == "spreads":
                    bet_key = f"{match_key}_FG_SPREAD"
                    home_o = next((o for o in m["outcomes"] if normalize_team_name(o["name"]) == home), None)
                    away_o = next((o for o in m["outcomes"] if normalize_team_name(o["name"]) == away), None)
                    if home_o and away_o:
                        h_line = float(home_o["point"])
                        fg_spread_abs = abs(h_line)
                        if bet_key not in already_posted:
                            mkt_home_cons, _ = get_devigged_spread_consensus(other_books, "spreads", home, h_line)
                            mkt_margin_anchor = -(mkt_home_cons if mkt_home_cons is not None else h_line)
                            model_margin = 0.75 * stat_model_margin + 0.25 * mkt_margin_anchor

                            sp_diff = model_margin - (-h_line)
                            if abs(sp_diff) > 6.0:
                                continue

                            pick_team = home if sp_diff >= 0 else away
                            opp_team = away if sp_diff >= 0 else home
                            pick_gtd_stars = h_gtd_stars if pick_team == home else a_gtd_stars

                            if pick_gtd_stars >= 2:
                                continue

                            pick_ab = get_abbr(pick_team)
                            opp_ab = get_abbr(opp_team)
                            pick_line = h_line if sp_diff >= 0 else float(away_o["point"])
                            juice = int(home_o["price"]) if sp_diff >= 0 else int(away_o["price"])

                            mkt_cons, mkt_prob = get_devigged_spread_consensus(other_books, "spreads", pick_team, pick_line)
                            if mkt_cons is not None and (pick_line - mkt_cons) <= -1.5:
                                continue
                            if mkt_prob is not None and mkt_prob < 0.46:
                                continue

                            stat_win_prob = norm.cdf(abs(sp_diff) / NBA_STD_DEV_SPREAD)
                            win_prob = (0.75 * stat_win_prob + 0.25 * mkt_prob) if mkt_prob is not None else stat_win_prob
                            edge = win_prob - american_to_implied_prob(juice)
                            if edge >= MIN_EDGE_TEAM_MARKETS:
                                ev_pct = edge * 100.0
                                units = FLAT_BET_UNITS
                                opp_def_rk = opp_ranks.get(opp_team, {}).get("PTS", 15)
                                fair_line = -model_margin if pick_team == home else model_margin
                                opp_fat_tag = fatigue_map.get(opp_team, {}).get("tag", "")
                                fat_note = f" ⚠️{opp_fat_tag}" if opp_fat_tag else ""
                                mkt_str = f" *(Mkt: {mkt_cons:+.1f})*" if mkt_cons is not None else ""
                                base_text = (
                                    f"**{pick_ab} {pick_line:+.1f}** `({juice:+d})`  •  *{a_ab} @ {h_ab}*\n"
                                    f"🔥 **+{ev_pct:.1f}% EV**  •  📊 Fair: **{pick_ab} {fair_line:+.1f}**{mkt_str}\n"
                                    f"🛡️ Opp Def: {opp_ab} **#{opp_def_rk}**{fat_note}  •  🕒 {time_short}{rest_line}\n"
                                    f"{DIVIDER}"
                                )
                                msg_ids = post_alert_to_discord(base_text)
                                if msg_ids:
                                    tracked_bets.append({"bet_key": bet_key, "message_id": msg_ids.get("primary"), "message_ids": msg_ids, "away": away, "home": home, "market": "FG_SPREAD", "pick_team": pick_team, "line": pick_line, "juice": juice, "units": units, "base_text": base_text, "status": "PENDING"})
                                    already_posted.add(bet_key)

        # --- B. DEEP SCAN: GREEN-ONLY 1Q STARTER PROPS & CALIBRATED 1H/1Q TOTALS/SPREADS ---
        if (SCAN_HALVES_QUARTERS or SCAN_PLAYER_PROPS or SCAN_Q1_PLAYER_PROPS) and (deep_scans_done < MAX_DEEP_SCAN_GAMES_PER_RUN):
            extra_markets = []
            if SCAN_HALVES_QUARTERS:
                extra_markets.extend(["totals_h1", "spreads_h1", "totals_q1", "spreads_q1"])
            if SCAN_PLAYER_PROPS:
                extra_markets.extend(["player_points", "player_rebounds", "player_assists"])
                if SCAN_PRA_AND_3PM:
                    extra_markets.extend(["player_points_rebounds_assists", "player_threes"])
            if SCAN_Q1_PLAYER_PROPS:
                extra_markets.extend(["player_points_q1", "player_rebounds_q1", "player_assists_q1"])

            ev_url = f"https://api.the-odds-api.com/v4/sports/basketball_nba/events/{event_id}/odds"
            ev_params = {
                "apiKey": THE_ODDS_API_KEY,
                "markets": ",".join(extra_markets),
                "bookmakers": BOOKMAKERS_LIST,
                "oddsFormat": "american"
            }
            ev_res = requests.get(ev_url, params=ev_params, timeout=10)
            if ev_res.headers.get("x-requests-remaining") is not None:
                last_credits_rem = ev_res.headers.get("x-requests-remaining")
            if ev_res.status_code == 200:
                deep_scans_done += 1
                ev_data = ev_res.json()
                all_ev_books = ev_data.get("bookmakers", [])
                fd_ev_markets, other_ev_books = extract_fanduel_and_consensus(all_ev_books)

                q1_h_pts = (((h_stats["q1_off"] + a_stats["q1_def"]) / 2.0) * pace_scaler) - (h_inj_pen * 0.22)
                q1_a_pts = (((a_stats["q1_off"] + h_stats["q1_def"]) / 2.0) * pace_scaler) - (a_inj_pen * 0.22)
                h1_h_pts = (((h_stats["h1_off"] + a_stats["h1_def"]) / 2.0) * pace_scaler) - (h_inj_pen * 0.46) - (h_fat_pen * 0.35)
                h1_a_pts = (((a_stats["h1_off"] + h_stats["h1_def"]) / 2.0) * pace_scaler) - (a_inj_pen * 0.46) - (a_fat_pen * 0.35)

                true_q1_net_diff = (((h_stats["q1_off"] - h_stats["q1_def"]) - (a_stats["q1_off"] - a_stats["q1_def"])) * pace_scaler) - ((h_inj_pen - a_inj_pen) * 0.22)
                true_h1_net_diff = (((h_stats["h1_off"] - h_stats["h1_def"]) - (a_stats["h1_off"] - a_stats["h1_def"])) * pace_scaler) - ((h_inj_pen - a_inj_pen) * 0.46) - ((h_fat_pen - a_fat_pen) * 0.35)

                raw_q1_tot = q1_h_pts + q1_a_pts
                raw_h1_tot = h1_h_pts + h1_a_pts
                reg_q1_tot = PERIOD_TOTAL_SHRINKAGE * raw_q1_tot + (1.0 - PERIOD_TOTAL_SHRINKAGE) * (avg_q1_off * 2.0)
                reg_h1_tot = PERIOD_TOTAL_SHRINKAGE * raw_h1_tot + (1.0 - PERIOD_TOTAL_SHRINKAGE) * (avg_h1_off * 2.0)

                # --- B1. 1ST QUARTER STARTER PROPS (GREEN-ONLY + 7/10 + 4/5 + 60% SZN + 5g TRADE COOL) ---
                if SCAN_Q1_PLAYER_PROPS:
                    q1_stat_map = {
                        "player_points_q1": "PTS",
                        "player_rebounds_q1": "REB",
                        "player_assists_q1": "AST"
                    }
                    q1_board = {}
                    for b in all_ev_books:
                        b_key = b.get("key", "")
                        if b_key not in PLAYABLE_US_BOOKS:
                            continue
                        for m in b.get("markets", []):
                            m_key = m.get("key", "")
                            if m_key not in q1_stat_map:
                                continue
                            stat_code = q1_stat_map[m_key]
                            for o in m.get("outcomes", []):
                                p_name = o.get("description", "")
                                side_name = o.get("name", "")
                                if not p_name or side_name not in ["Over", "Under"] or "point" not in o:
                                    continue
                                norm_p = normalize_name(p_name)
                                line_val = float(o["point"])
                                price_val = int(o["price"])
                                entry = q1_board.setdefault((m_key, norm_p), {"name": p_name, "offers": {}})
                                entry["offers"].setdefault((b_key, line_val), {})[side_name] = price_val
                                q1_offers_by_book[stat_code][b_key] = q1_offers_by_book[stat_code].get(b_key, 0) + 1

                    player_q1_candidates = {}
                    for (m_key, norm_p), entry in q1_board.items():
                        stat_code = q1_stat_map[m_key]
                        p_name = entry["name"]
                        q1_filter_stats[stat_code]["raw_players"] += 1

                        if norm_p in prop_excluded or norm_p not in player_db:
                            continue
                        if (today_ct_str, norm_p) in posted_players_today:
                            continue

                        p_info = player_db[norm_p]
                        if not p_info.get("IS_STARTER", False):
                            q1_filter_stats[stat_code]["not_starter"] += 1
                            continue

                        p_team = normalize_team_name(p_info.get("TEAM", ""))
                        if p_team not in [home, away]:
                            continue

                        if p_team in traded_starter_cooldown:
                            q1_filter_stats[stat_code]["trade_cooldown"] += 1
                            continue

                        bet_key = f"{match_key}_{norm_p}_Q1_{stat_code}"
                        if bet_key in already_posted:
                            continue

                        q1_szn_logs = p_info.get(f"Q1_{stat_code}_SZN") or p_info.get(f"Q1_{stat_code}_L10", [])
                        q1_logs = q1_szn_logs[-10:]
                        if len(q1_logs) < MIN_Q1_L10_HITS:
                            q1_filter_stats[stat_code]["low_logs"] += 1
                            continue
                        q1_l5 = q1_logs[-5:]
                        szn_n = len(q1_szn_logs)

                        p_pos = p_info.get("POS", "G")
                        usage_boost_mult, missing_team_impact, missing_team_mins = calc_teammate_usage_boost(
                            norm_p, p_team, p_pos, stat_code, player_db, confirmed_out, questionable_gtd
                        )

                        if p_team == home:
                            opp_team_name, opp_r, opp_ab_str = away, a_ranks, a_ab
                        else:
                            opp_team_name, opp_r, opp_ab_str = home, h_ranks, h_ab

                        opp_def_rk = opp_r[stat_code]
                        emp_pos_rk = pos_ranks.get(opp_team_name, {}).get(p_pos, {}).get(stat_code, opp_def_rk)
                        blended_def_rk = int(round(0.50 * opp_def_rk + 0.50 * emp_pos_rk))

                        qualifying_q1 = []
                        saw_7_hits = False
                        saw_4_of_5 = False
                        saw_60_szn = False
                        saw_playable_juice = False
                        saw_green_dot = False

                        for (b_key, line), sides in entry["offers"].items():
                            if "Over" in sides:
                                over_hits = sum(1 for v in q1_logs if v > line)
                                over_l5_hits = sum(1 for v in q1_l5 if v > line)
                                over_szn_hits = sum(1 for v in q1_szn_logs if v > line)
                                juice = sides["Over"]
                                if over_hits >= MIN_Q1_L10_HITS:
                                    saw_7_hits = True
                                    if over_l5_hits >= MIN_Q1_L5_HITS:
                                        saw_4_of_5 = True
                                        if szn_n > 0 and (over_szn_hits / float(szn_n)) >= MIN_SEASON_HIT_RATE:
                                            saw_60_szn = True
                                            if juice >= MAX_Q1_PROP_JUICE:
                                                saw_playable_juice = True
                                                dot = get_matchup_dot(blended_def_rk, "Over")
                                                if dot == "🟢":
                                                    saw_green_dot = True
                                                    comp_books = [bk for bk in all_ev_books if bk.get("key") != b_key]
                                                    mkt_cons, mkt_prob = get_devigged_total_or_prop_consensus(comp_books, m_key, "Over", line, p_name)
                                                    if mkt_cons is None or (mkt_cons - line) > -1.0:
                                                        is_fd = 1 if b_key == "fanduel" else 0
                                                        qualifying_q1.append((is_fd, over_hits, over_l5_hits, over_szn_hits, juice, b_key, line, "Over", dot, mkt_prob))

                            if "Under" in sides:
                                under_hits = sum(1 for v in q1_logs if v < line)
                                under_l5_hits = sum(1 for v in q1_l5 if v < line)
                                under_szn_hits = sum(1 for v in q1_szn_logs if v < line)
                                juice = sides["Under"]
                                if under_hits >= MIN_Q1_L10_HITS:
                                    saw_7_hits = True
                                    if under_l5_hits >= MIN_Q1_L5_HITS:
                                        saw_4_of_5 = True
                                        if szn_n > 0 and (under_szn_hits / float(szn_n)) >= MIN_SEASON_HIT_RATE:
                                            saw_60_szn = True
                                            if juice >= MAX_Q1_PROP_JUICE:
                                                saw_playable_juice = True
                                                if not (usage_boost_mult >= 1.03 or missing_team_mins >= 22.0 or missing_team_impact >= 25.0):
                                                    dot = get_matchup_dot(blended_def_rk, "Under")
                                                    if dot == "🟢":
                                                        saw_green_dot = True
                                                        comp_books = [bk for bk in all_ev_books if bk.get("key") != b_key]
                                                        mkt_cons, mkt_prob = get_devigged_total_or_prop_consensus(comp_books, m_key, "Under", line, p_name)
                                                        if mkt_cons is None or (mkt_cons - line) < 1.0:
                                                            is_fd = 1 if b_key == "fanduel" else 0
                                                            qualifying_q1.append((is_fd, under_hits, under_l5_hits, under_szn_hits, juice, b_key, line, "Under", dot, mkt_prob))

                        if not qualifying_q1:
                            if not saw_7_hits:
                                q1_filter_stats[stat_code]["lt_7_hits"] += 1
                            elif not saw_4_of_5:
                                q1_filter_stats[stat_code]["lt_4_of_5"] += 1
                            elif not saw_60_szn:
                                q1_filter_stats[stat_code]["lt_60_szn"] += 1
                            elif not saw_playable_juice:
                                q1_filter_stats[stat_code]["heavy_juice"] += 1
                            elif not saw_green_dot:
                                q1_filter_stats[stat_code]["non_green"] += 1
                            else:
                                q1_filter_stats[stat_code]["cons_or_inj"] += 1
                            continue

                        _, hits, l5_hits, szn_hits, juice, best_book, line, pick_dir, dot, mkt_prob = max(
                            qualifying_q1, key=lambda x: (x[0], x[1], x[2], x[3], x[4])
                        )

                        n_games = len(q1_logs)
                        hit_rate = hits / float(n_games)
                        szn_rate = szn_hits / float(szn_n)
                        q1_avg = float(np.mean(q1_logs))
                        last_q1_val = q1_logs[-1]
                        missed_last = (last_q1_val <= line) if pick_dir == "Over" else (last_q1_val >= line)
                        bb_tag = f"  •  🔄 **Bounce-Back** *(Last: {format_stat_val(last_q1_val)})*" if missed_last else ""
                        starter_warn_line = format_non_starter_warning(p_info, p_team, inline=False)

                        units = FLAT_BET_UNITS
                        usage_tag = " ⚡+Usage" if (usage_boost_mult >= 1.03 and pick_dir == "Over") else ""
                        book_tag = "" if best_book == "fanduel" else f" • {BOOK_LABELS.get(best_book, best_book.upper())}"

                        base_text = (
                            f"**{p_name} — 1Q {pick_dir} {line} {stat_code}** `({juice:+d}{book_tag})`\n"
                            f"🎯 **L{n_games}: {hits}/{n_games} ({hit_rate*100:.0f}%) • L5: {l5_hits}/5 • Szn: {szn_hits}/{szn_n} ({szn_rate*100:.0f}%)**  •  📊 1Q Avg: **{q1_avg:.1f}**{bb_tag}\n"
                            f"{dot} vs {opp_ab_str} Def: **#{opp_def_rk}** *({p_pos}: #{emp_pos_rk})*{usage_tag}  •  🏀 {a_ab}@{h_ab} *({time_short})*{starter_warn_line}{rest_line}\n"
                            f"{DIVIDER}"
                        )
                        payload = {
                            "bet_key": bet_key,
                            "away": away,
                            "home": home,
                            "market": "PLAYER_PROP_Q1",
                            "player": p_name,
                            "player_team": p_team,
                            "stat": stat_code,
                            "line": line,
                            "pick_dir": pick_dir,
                            "l5_hits": l5_hits,
                            "szn_hits": szn_hits,
                            "szn_n": szn_n,
                            "missed_last": bool(missed_last),
                            "last_val": last_q1_val,
                            "not_normal_starter": bool(p_info.get("NOT_NORMAL_STARTER", False)),
                            "team_l10_starts": int(p_info.get("TEAM_L10_STARTS", 0)),
                            "team_l10_games": int(p_info.get("TEAM_L10_GAMES", 0)),
                            "juice": juice,
                            "units": units,
                            "dot": dot,
                            "book": best_book,
                            "base_text": base_text,
                            "status": "PENDING"
                        }
                        player_q1_candidates.setdefault(norm_p, []).append((hit_rate, l5_hits, szn_rate, hits, juice, stat_code, base_text, payload))

                    for norm_p, cand_list in player_q1_candidates.items():
                        _, _, _, _, _, best_stat, best_text, best_payload = max(cand_list, key=lambda x: (x[0], x[1], x[2], x[3], x[4]))
                        msg_ids = post_alert_to_discord(best_text)
                        if msg_ids:
                            best_payload["message_id"] = msg_ids.get("primary")
                            best_payload["message_ids"] = msg_ids
                            tracked_bets.append(best_payload)
                            already_posted.add(best_payload["bet_key"])
                            posted_players_today.add((today_ct_str, norm_p))
                            q1_filter_stats[best_stat]["posted"] += 1

                # --- B2. PERIOD TOTALS / SPREADS & FULL-GAME PROPS (FG PROPS PAUSED IN V17.6) ---
                for m in fd_ev_markets:
                    m_key = m["key"]

                    if m_key in ["totals_h1", "totals_q1"]:
                        if has_posted_game_total or (h_gtd_stars + a_gtd_stars) >= 3:
                            continue
                        is_q1 = (m_key == "totals_q1")
                        period_label = "1Q" if is_q1 else "1H"
                        std_dev = NBA_STD_DEV_Q1_TOTAL if is_q1 else NBA_STD_DEV_H1_TOTAL
                        bet_key = f"{match_key}_{m_key}"

                        over_o = next((o for o in m["outcomes"] if o["name"] == "Over"), None)
                        under_o = next((o for o in m["outcomes"] if o["name"] == "Under"), None)
                        if over_o and under_o and bet_key not in already_posted:
                            line = float(over_o["point"])
                            proj_period_tot = reg_q1_tot if is_q1 else reg_h1_tot
                            diff = proj_period_tot - line
                            pick_dir = "Over" if diff >= 0 else "Under"
                            juice = int(over_o["price"]) if diff >= 0 else int(under_o["price"])

                            mkt_cons, mkt_prob = get_devigged_total_or_prop_consensus(other_ev_books, m_key, pick_dir, line)

                            anchor_p_tot = mkt_cons if mkt_cons is not None else line
                            if abs(proj_period_tot - anchor_p_tot) > MAX_PERIOD_TOTAL_DISLOCATION:
                                continue

                            if mkt_cons is not None:
                                if (pick_dir == "Over" and (mkt_cons - line) <= -1.5) or (pick_dir == "Under" and (mkt_cons - line) >= 1.5):
                                    continue
                            if mkt_prob is not None and mkt_prob < 0.46:
                                continue

                            stat_win_prob = norm.cdf(abs(diff) / std_dev)
                            win_prob = (0.75 * stat_win_prob + 0.25 * mkt_prob) if mkt_prob is not None else stat_win_prob
                            edge = win_prob - american_to_implied_prob(juice)

                            if edge >= MIN_EDGE_PERIOD_TOTAL:
                                ev_pct = edge * 100.0
                                units = FLAT_BET_UNITS
                                mkt_str = f" *(Mkt: {mkt_cons:.1f})*" if mkt_cons is not None else ""
                                base_text = (
                                    f"**{a_ab} @ {h_ab} — {period_label} {pick_dir} {line}** `({juice:+d})`\n"
                                    f"🔥 **+{ev_pct:.1f}% EV**  •  📊 Proj: **{proj_period_tot:.1f}**{mkt_str}\n"
                                    f"⚡ Period Matchup Sync  •  🕒 {time_short}{rest_line}\n"
                                    f"{DIVIDER}"
                                )
                                payload = {
                                    "bet_key": bet_key,
                                    "away": away,
                                    "home": home,
                                    "market": m_key.upper(),
                                    "line": line,
                                    "pick_dir": pick_dir,
                                    "juice": juice,
                                    "units": units,
                                    "base_text": base_text,
                                    "status": "PENDING"
                                }
                                game_total_candidates.append((edge, base_text, payload))

                    elif m_key in ["spreads_h1", "spreads_q1"]:
                        is_q1 = (m_key == "spreads_q1")
                        period_label = "1Q" if is_q1 else "1H"
                        std_dev = NBA_STD_DEV_Q1_SPREAD if is_q1 else NBA_STD_DEV_H1_SPREAD
                        bet_key = f"{match_key}_{m_key}"

                        home_o = next((o for o in m["outcomes"] if normalize_team_name(o["name"]) == home), None)
                        away_o = next((o for o in m["outcomes"] if normalize_team_name(o["name"]) == away), None)
                        if home_o and away_o and bet_key not in already_posted:
                            h_line = float(home_o["point"])
                            raw_p_diff = true_q1_net_diff if is_q1 else true_h1_net_diff
                            hca_p = (hca_val * 0.25) if is_q1 else (hca_val * 0.50)
                            stat_p_margin = (raw_p_diff * SPREAD_SHRINKAGE) + hca_p

                            mkt_p_home, _ = get_devigged_spread_consensus(other_ev_books, m_key, home, h_line)
                            mkt_p_anchor = -(mkt_p_home if mkt_p_home is not None else h_line)
                            p_margin = 0.75 * stat_p_margin + 0.25 * mkt_p_anchor

                            sp_diff = p_margin - (-h_line)
                            max_p_dislocation = 2.5 if is_q1 else 3.8
                            if abs(sp_diff) > max_p_dislocation:
                                continue

                            pick_team = home if sp_diff >= 0 else away
                            pick_gtd_stars = h_gtd_stars if pick_team == home else a_gtd_stars
                            if pick_gtd_stars >= 2:
                                continue

                            pick_ab = get_abbr(pick_team)
                            pick_line = h_line if sp_diff >= 0 else float(away_o["point"])
                            juice = int(home_o["price"]) if sp_diff >= 0 else int(away_o["price"])

                            mkt_cons, mkt_prob = get_devigged_spread_consensus(other_ev_books, m_key, pick_team, pick_line)
                            if mkt_cons is not None and (pick_line - mkt_cons) <= -1.5:
                                continue
                            if mkt_prob is not None and mkt_prob < 0.46:
                                continue

                            stat_win_prob = norm.cdf(abs(sp_diff) / std_dev)
                            win_prob = (0.75 * stat_win_prob + 0.25 * mkt_prob) if mkt_prob is not None else stat_win_prob
                            edge = win_prob - american_to_implied_prob(juice)

                            if edge >= MIN_EDGE_TEAM_MARKETS:
                                ev_pct = edge * 100.0
                                units = FLAT_BET_UNITS
                                fair_p = -p_margin if pick_team == home else p_margin
                                mkt_str = f" *(Mkt: {mkt_cons:+.1f})*" if mkt_cons is not None else ""
                                base_text = (
                                    f"**{pick_ab} {period_label} {pick_line:+.1f}** `({juice:+d})`  •  *{a_ab} @ {h_ab}*\n"
                                    f"🔥 **+{ev_pct:.1f}% EV**  •  📊 Fair: **{pick_ab} {fair_p:+.1f}**{mkt_str}\n"
                                    f"⚡ {period_label} Matchup Sync  •  🕒 {time_short}{rest_line}\n"
                                    f"{DIVIDER}"
                                )
                                msg_ids = post_alert_to_discord(base_text)
                                if msg_ids:
                                    tracked_bets.append({"bet_key": bet_key, "message_id": msg_ids.get("primary"), "message_ids": msg_ids, "away": away, "home": home, "market": m_key.upper(), "pick_team": pick_team, "line": pick_line, "juice": juice, "units": units, "base_text": base_text, "status": "PENDING"})
                                    already_posted.add(bet_key)

                    elif SCAN_PLAYER_PROPS and m_key in ["player_points", "player_rebounds", "player_assists", "player_points_rebounds_assists", "player_threes"]:
                        stat_code_map = {
                            "player_points": "PTS",
                            "player_rebounds": "REB",
                            "player_assists": "AST",
                            "player_points_rebounds_assists": "PRA",
                            "player_threes": "3PM"
                        }
                        stat_code = stat_code_map[m_key]
                        players_in_market = {}
                        for o in m["outcomes"]:
                            p_name = o.get("description", "")
                            if p_name not in players_in_market:
                                players_in_market[p_name] = {}
                            players_in_market[p_name][o["name"]] = o

                        for p_name, sides in players_in_market.items():
                            norm_p = normalize_name(p_name)
                            if norm_p in prop_excluded or norm_p not in player_db or "Over" not in sides or "Under" not in sides:
                                continue

                            if (today_ct_str, norm_p) in posted_players_today:
                                continue

                            p_info = player_db[norm_p]
                            szn_min = p_info.get("SZN_MIN", 0.0)
                            if not p_info.get("IS_STARTER", False) or szn_min < MIN_FG_PROP_AVG_MINUTES:
                                continue

                            p_team = normalize_team_name(p_info.get("TEAM", ""))
                            if p_team not in [home, away]:
                                continue
                            if (today_ct_str, p_team) in posted_fg_teams_today:
                                continue

                            bet_key = f"{match_key}_{norm_p}_{stat_code}"
                            if bet_key in already_posted:
                                continue

                            line = float(sides["Over"]["point"])
                            if stat_code == "PTS" and line < MIN_PROP_LINE_PTS:
                                continue
                            elif stat_code == "3PM" and line < MIN_PROP_LINE_3PM:
                                continue
                            elif stat_code in ["REB", "AST"] and line < MIN_PROP_LINE_OTHER:
                                continue
                            elif stat_code == "PRA" and line < 14.5:
                                continue

                            base_avg = p_info.get(stat_code, 0.0)
                            if base_avg <= 0.0:
                                continue
                            szn_avg = p_info.get(f"SZN_{stat_code}", base_avg)
                            l10_avg = p_info.get(f"L10_{stat_code}", base_avg)
                            l5_avg = p_info.get(f"L5_{stat_code}", l10_avg)
                            median_l5_min = p_info.get("MEDIAN_L5_MIN", szn_min)
                            p_pos = p_info.get("POS", "G")

                            dvp_stat_key = "PTS" if stat_code in ["PTS", "3PM", "PRA"] else stat_code
                            if p_team == home:
                                opp_team_name, opp_s, opp_r, opp_ab_str = away, a_stats, a_ranks, a_ab
                            else:
                                opp_team_name, opp_s, opp_r, opp_ab_str = home, h_stats, h_ranks, h_ab

                            if stat_code in ["PTS", "3PM", "PRA"]:
                                team_def_mult = opp_s["def"] / avg_off
                                opp_def_rk = opp_r["PTS"]
                            elif stat_code == "REB":
                                team_def_mult = opp_s["opp_reb"] / avg_opp_reb
                                opp_def_rk = opp_r["REB"]
                            else:
                                team_def_mult = opp_s["opp_ast"] / avg_opp_ast
                                opp_def_rk = opp_r["AST"]

                            emp_pos_mult = pos_def_mults.get(opp_team_name, {}).get(p_pos, {}).get(dvp_stat_key, team_def_mult)
                            emp_pos_rk = pos_ranks.get(opp_team_name, {}).get(p_pos, {}).get(dvp_stat_key, opp_def_rk)

                            matchup_mult = (0.50 * team_def_mult) + (0.50 * emp_pos_mult)
                            blended_def_rk = int(round(0.50 * opp_def_rk + 0.50 * emp_pos_rk))

                            min_ratio = median_l5_min / max(12.0, szn_min)
                            if min_ratio < 0.90:
                                min_weight_mult = float(np.clip(min_ratio, 0.80, 0.92))
                            else:
                                min_weight_mult = 0.50 + 0.50 * float(np.clip(min_ratio, 0.90, 1.10))

                            usage_boost_mult, missing_team_impact, missing_team_mins = calc_teammate_usage_boost(
                                norm_p, p_team, p_pos, stat_code, player_db, confirmed_out, questionable_gtd
                            )

                            pace_mult = exp_pace / avg_pace
                            lambda_proj = base_avg * (0.75 * matchup_mult + 0.25 * pace_mult) * min_weight_mult * usage_boost_mult

                            if lambda_proj > line:
                                if fg_spread_abs >= 12.0:
                                    lambda_proj *= 0.92
                                elif fg_spread_abs >= 8.5:
                                    lambda_proj *= 0.96

                            if (abs(lambda_proj - line) / max(1.0, line)) > MAX_FG_PROP_GAP_PCT:
                                continue

                            if stat_code == "PRA":
                                std_val = 1.85 * np.sqrt(max(6.0, lambda_proj))
                                prob_under = norm.cdf(line, loc=lambda_proj, scale=std_val)
                                prob_over = 1.0 - prob_under
                            elif stat_code == "PTS":
                                std_val = 1.60 * np.sqrt(max(4.0, lambda_proj))
                                prob_under = norm.cdf(line, loc=lambda_proj, scale=std_val)
                                prob_over = 1.0 - prob_under
                            elif stat_code in ["REB", "AST"]:
                                std_val = 1.22 * np.sqrt(max(2.0, lambda_proj))
                                prob_under = norm.cdf(line, loc=lambda_proj, scale=std_val)
                                prob_over = 1.0 - prob_under
                            else:
                                p_under_pois = poisson.cdf(int(np.floor(line)), lambda_proj)
                                p_under_norm = norm.cdf(line, loc=lambda_proj, scale=1.20 * np.sqrt(max(1.0, lambda_proj)))
                                prob_under = 0.50 * p_under_pois + 0.50 * p_under_norm
                                prob_over = 1.0 - prob_under

                            if prob_over >= prob_under:
                                pick_dir, stat_win_prob, juice = "Over", prob_over, int(sides["Over"]["price"])
                            else:
                                pick_dir, stat_win_prob, juice = "Under", prob_under, int(sides["Under"]["price"])

                            if juice < MAX_FG_PROP_JUICE:
                                continue

                            if (pick_dir == "Over" and emp_pos_rk < 18) or (pick_dir == "Under" and emp_pos_rk > 13):
                                continue
                            if pick_dir == "Over" and l5_avg < line and l5_avg < (szn_avg * 0.90):
                                continue
                            if pick_dir == "Under" and l5_avg > line and l5_avg > (szn_avg * 1.10):
                                continue
                            if pick_dir == "Over" and min_ratio <= 0.85 and usage_boost_mult < 1.03:
                                continue

                            if is_spot_starter_under_trap(pick_dir, stat_code, line, szn_avg, l10_avg, szn_min, usage_boost_mult, missing_team_impact, missing_team_mins):
                                continue

                            mkt_cons, mkt_prob = get_devigged_total_or_prop_consensus(other_ev_books, m_key, pick_dir, line, p_name)
                            if mkt_cons is not None:
                                if (pick_dir == "Over" and (mkt_cons - line) <= -1.0) or (pick_dir == "Under" and (mkt_cons - line) >= 1.0):
                                    continue
                            if mkt_prob is not None and mkt_prob < 0.50:
                                continue

                            win_prob = (0.60 * stat_win_prob + 0.40 * mkt_prob) if mkt_prob is not None else (0.85 * stat_win_prob)
                            edge = win_prob - american_to_implied_prob(juice)
                            if edge >= MIN_EDGE_PLAYER_PROPS:
                                dot = get_matchup_dot(blended_def_rk, pick_dir)
                                if dot == "🔴":
                                    continue
                                ev_pct = edge * 100.0
                                units = FLAT_BET_UNITS
                                usage_tag = " ⚡+Usage" if (usage_boost_mult >= 1.03 and pick_dir == "Over") else ""
                                starter_warn_line = format_non_starter_warning(p_info, p_team, inline=False)
                                base_text = (
                                    f"**{p_name} — {pick_dir} {line} {stat_code}** `({juice:+d})`\n"
                                    f"🔥 **+{ev_pct:.1f}% EV**  •  📊 Szn: **{szn_avg:.1f}** *(L10: {l10_avg:.1f} | Proj: {lambda_proj:.1f})*\n"
                                    f"{dot} vs {opp_ab_str} Def: **#{opp_def_rk}** *({p_pos}: #{emp_pos_rk})*{usage_tag}  •  🏀 {a_ab}@{h_ab} *({time_short})*{starter_warn_line}{rest_line}\n"
                                    f"{DIVIDER}"
                                )
                                payload = {
                                    "bet_key": bet_key,
                                    "away": away,
                                    "home": home,
                                    "market": "PLAYER_PROP",
                                    "player": p_name,
                                    "player_team": p_team,
                                    "stat": stat_code,
                                    "line": line,
                                    "pick_dir": pick_dir,
                                    "not_normal_starter": bool(p_info.get("NOT_NORMAL_STARTER", False)),
                                    "team_l10_starts": int(p_info.get("TEAM_L10_STARTS", 0)),
                                    "team_l10_games": int(p_info.get("TEAM_L10_GAMES", 0)),
                                    "juice": juice,
                                    "units": units,
                                    "dot": dot,
                                    "base_text": base_text,
                                    "status": "PENDING"
                                }
                                slate_fg_prop_candidates.append((edge, norm_p, p_team, base_text, payload))

        # --- C. POST SINGLE HIGHEST-EV TOTAL FOR THIS GAME (1H vs 1Q, OR FG IF RE-ENABLED) ---
        if game_total_candidates and not has_posted_game_total:
            best_edge, best_text, best_payload = max(game_total_candidates, key=lambda x: x[0])
            msg_ids = post_alert_to_discord(best_text)
            if msg_ids:
                best_payload["message_id"] = msg_ids.get("primary")
                best_payload["message_ids"] = msg_ids
                tracked_bets.append(best_payload)
                already_posted.add(best_payload["bet_key"])

    # --- D. POST TOP FULL-GAME PROPS (ONLY WHEN SCAN_PLAYER_PROPS = True) ---
    remaining_fg_slots = max(0, MAX_FG_PROPS_PER_DAY - posted_fg_props_today_count)
    if SCAN_PLAYER_PROPS and slate_fg_prop_candidates and remaining_fg_slots > 0:
        best_by_player = {}
        for item in slate_fg_prop_candidates:
            edge, norm_p, p_team, base_text, payload = item
            if (today_ct_str, norm_p) in posted_players_today or (today_ct_str, p_team) in posted_fg_teams_today:
                continue
            if norm_p not in best_by_player or edge > best_by_player[norm_p][0]:
                best_by_player[norm_p] = item

        best_by_team = {}
        for item in best_by_player.values():
            edge, norm_p, p_team, base_text, payload = item
            if p_team not in best_by_team or edge > best_by_team[p_team][0]:
                best_by_team[p_team] = item

        top_fg_plays = sorted(best_by_team.values(), key=lambda x: x[0], reverse=True)[:remaining_fg_slots]
        for edge, norm_p, p_team, base_text, payload in top_fg_plays:
            msg_ids = post_alert_to_discord(base_text)
            if msg_ids:
                payload["message_id"] = msg_ids.get("primary")
                payload["message_ids"] = msg_ids
                tracked_bets.append(payload)
                already_posted.add(payload["bet_key"])
                posted_players_today.add((today_ct_str, norm_p))
                posted_fg_teams_today.add((today_ct_str, p_team))

    print(
        f"📊 V17.6 Pre-Tip ({PRE_TIP_SCAN_WINDOW_MINUTES}m) Sync for {today_ct_str}: "
        f"Scanned {games_in_window} game(s) | Webhooks: {len(DISCORD_WEBHOOKS)} | Credits Remaining: {last_credits_rem}"
    )
    if games_in_window > 0:
        for stat_k in ["PTS", "REB", "AST"]:
            books_str = ", ".join(f"{BOOK_LABELS.get(bk, bk)}:{cnt}" for bk, cnt in sorted(q1_offers_by_book[stat_k].items())) or "None"
            st = q1_filter_stats[stat_k]
            print(
                f"🎯 1Q {stat_k} Audit — Books: [{books_str}] | "
                f"Players:{st['raw_players']} -> Posted:{st['posted']} "
                f"(NoStart:{st['not_starter']}, TradeCool:{st['trade_cooldown']}, LowLogs:{st['low_logs']}, "
                f"<7/10:{st['lt_7_hits']}, <4/5:{st['lt_4_of_5']}, <60%Szn:{st['lt_60_szn']}, "
                f"Juice<{MAX_Q1_PROP_JUICE}:{st['heavy_juice']}, NonGreen:{st['non_green']}, Cons/Inj:{st['cons_or_inj']})"
            )

    save_json(TRACKER_FILE, tracked_bets)

def _calc_subset_stats(bets):
    """Returns (wins, losses, pushes, flat_1u_net) for a list of graded bets."""
    w, l, p, net = 0, 0, 0, 0.0
    for b in bets:
        res = b.get("result")
        j = int(b.get("juice", -110))
        if res == "WIN":
            w += 1
            net += FLAT_BET_UNITS * profit_per_unit(j)
        elif res == "LOSS":
            l += 1
            net -= FLAT_BET_UNITS
        elif res == "PUSH":
            p += 1
    return w, l, p, net

def _fmt_wl_net(w, l, net=None, show_pct=True):
    pct = (w / float(w + l) * 100.0) if (w + l) > 0 else 0.0
    out = f"**{w}–{l}**"
    if show_pct and (w + l) > 0:
        out += f" ({pct:.1f}%)"
    if net is not None:
        out += f" *({net:+.2f}u)*"
    return out

def post_daily_recaps_if_complete(tracked_bets):
    """Automatically posts a Daily W-L & Flat 1u Recap Card once the entire slate finishes."""
    recaps_posted = set(load_json(RECAP_POSTED_FILE, []))
    bets_by_date = {}
    for b in tracked_bets:
        d_str = b.get("bet_key", "")[:10]
        if len(d_str) == 10 and d_str[4] == "-" and d_str[7] == "-":
            bets_by_date.setdefault(d_str, []).append(b)

    for d_str, b_list in sorted(bets_by_date.items()):
        if d_str in recaps_posted or len(b_list) < 1:
            continue
        if any(b.get("status") == "PENDING" for b in b_list):
            continue
        if not is_espn_slate_complete_for_date(d_str):
            continue

        tot_w, tot_l, _, net_flat_u = _calc_subset_stats(b_list)
        if (tot_w + tot_l) == 0:
            continue

        win_pct = (tot_w / float(tot_w + tot_l)) * 100.0
        fg_props = [b for b in b_list if b.get("market") == "PLAYER_PROP"]
        q1_props = [b for b in b_list if b.get("market") == "PLAYER_PROP_Q1"]
        fg_team = [b for b in b_list if b.get("market") in ["FG_TOTAL", "FG_SPREAD"]]
        per_team = [b for b in b_list if b.get("market") in ["TOTALS_Q1", "SPREADS_Q1", "TOTALS_H1", "SPREADS_H1"]]
        builders = [b for b in b_list if b.get("market") == "BUILDER_PARLAY"]

        prop_w, prop_l, _, _ = _calc_subset_stats(fg_props)
        q1p_w, q1p_l, _, _ = _calc_subset_stats(q1_props)
        fg_w, fg_l, _, _ = _calc_subset_stats(fg_team)
        per_w, per_l, _, _ = _calc_subset_stats(per_team)
        bld_w, bld_l, _, bld_net_u = _calc_subset_stats(builders)

        breakdown_parts = [
            f"🎯 1Q Props: **{q1p_w}–{q1p_l}**",
            f"⚡ 1Q/1H: **{per_w}–{per_l}**"
        ]
        if (prop_w + prop_l) > 0:
            breakdown_parts.insert(0, f"🏀 FG Props: **{prop_w}–{prop_l}**")
        if (fg_w + fg_l) > 0:
            breakdown_parts.append(f"🛡️ FG: **{fg_w}–{fg_l}**")
        if builders:
            breakdown_parts.append(f"🧩 Builders: **{bld_w}–{bld_l}** *({bld_net_u:+.2f}u)*")

        builder_lines = []
        for b in sorted(builders, key=lambda x: x.get("builder_num", 0)):
            b_res = b.get("result", "")
            b_ico = "✅" if b_res == "WIN" else ("➖" if b_res == "PUSH" else "❌")
            bk_lbl = BOOK_LABELS.get(b.get("book", "fanduel"), "FD")
            builder_lines.append(
                f"  ↳ {b_ico} **Builder #{b.get('builder_num', 1)}** — {b.get('parlay_type', 'Parlay')} "
                f"({len(b.get('legs', []))}L, `{int(b.get('juice', -110)):+d} • {bk_lbl}`)"
            )

        recap_lines = [
            f"**📊 NBA BOT DAILY RECAP ({d_str})**",
            f"🏆 **Record: {tot_w}–{tot_l} ({win_pct:.1f}%)**  •  💰 **Net: {net_flat_u:+.2f}u** *(1u Flat)*",
            "  •  ".join(breakdown_parts)
        ]
        if builder_lines:
            recap_lines.extend(builder_lines)
        recap_lines.append(DIVIDER)

        if post_alert_to_discord("\n".join(recap_lines), prefix=""):
            recaps_posted.add(d_str)
            save_json(RECAP_POSTED_FILE, list(recaps_posted))

def post_weekly_recaps_if_complete(tracked_bets):
    """
    V17.6 Weekly Auto-Recap:
    Posts a Monday–Sunday performance report once Sunday's slate finishes grading,
    breaking down Builders (tickets + legs by stat), 1Q Props (by stat & Over/Under),
    1Q/1H Totals/Spreads, and Bounce-Back / Non-Regular Starter diagnostic tags.
    Stores posted week keys in daily_recaps_posted.json so no workflow YAML edit is needed.
    """
    recaps_posted = set(load_json(RECAP_POSTED_FILE, []))
    central_tz = pytz.timezone("America/Chicago")
    today_ct = datetime.now(timezone.utc).astimezone(central_tz).date()

    # Most recently completed Mon–Sun week
    this_monday = today_ct - timedelta(days=today_ct.weekday())
    week_start = this_monday - timedelta(days=7)
    week_end = this_monday - timedelta(days=1)
    week_start_str = week_start.strftime("%Y-%m-%d")
    week_end_str = week_end.strftime("%Y-%m-%d")
    week_key = f"WEEKLY_{week_start_str}_to_{week_end_str}"

    if week_key in recaps_posted:
        return

    week_bets = []
    for b in tracked_bets:
        d_str = b.get("bet_key", "")[:10]
        if len(d_str) == 10 and d_str[4] == "-" and d_str[7] == "-":
            if week_start_str <= d_str <= week_end_str:
                week_bets.append(b)

    if not week_bets:
        return
    if any(b.get("status") == "PENDING" for b in week_bets):
        return
    if not is_espn_slate_complete_for_date(week_end_str):
        return

    tot_w, tot_l, _, tot_net = _calc_subset_stats(week_bets)
    if (tot_w + tot_l) == 0:
        return
    tot_pct = (tot_w / float(tot_w + tot_l)) * 100.0

    builders = [b for b in week_bets if b.get("market") == "BUILDER_PARLAY"]
    q1_props = [b for b in week_bets if b.get("market") == "PLAYER_PROP_Q1"]
    fg_props = [b for b in week_bets if b.get("market") == "PLAYER_PROP"]
    per_team = [b for b in week_bets if b.get("market") in ["TOTALS_Q1", "SPREADS_Q1", "TOTALS_H1", "SPREADS_H1"]]
    fg_team = [b for b in week_bets if b.get("market") in ["FG_TOTAL", "FG_SPREAD"]]

    lines = [
        f"**📅 NBA BOT WEEKLY RECAP ({week_start_str} to {week_end_str})**",
        f"🏆 **Overall: {tot_w}–{tot_l} ({tot_pct:.1f}%)**  •  💰 **Net: {tot_net:+.2f}u** *(1u Flat)*",
        ""
    ]

    # 1. Builders Breakdown (Tickets + Legs by Stat)
    if builders:
        bw, bl, _, b_net = _calc_subset_stats(builders)
        all_legs = [lg for b in builders for lg in b.get("legs", [])]
        leg_w = sum(1 for lg in all_legs if lg.get("status") == "WIN")
        leg_l = sum(1 for lg in all_legs if lg.get("status") == "LOSS")
        leg_str = f"  •  Legs: {_fmt_wl_net(leg_w, leg_l)}" if (leg_w + leg_l) > 0 else ""
        lines.append(f"**🧩 Builders:** {_fmt_wl_net(bw, bl, b_net)}{leg_str}")

        leg_stat_parts = []
        for sk in ["PTS", "REB", "AST", "3PM"]:
            sw = sum(1 for lg in all_legs if lg.get("stat") == sk and lg.get("status") == "WIN")
            sl = sum(1 for lg in all_legs if lg.get("stat") == sk and lg.get("status") == "LOSS")
            if (sw + sl) > 0:
                leg_stat_parts.append(f"{sk} **{sw}–{sl}**")
        if leg_stat_parts:
            lines.append(f"  ↳ Legs by Stat: {' • '.join(leg_stat_parts)}")
    else:
        lines.append("**🧩 Builders:** No plays settled this week")

    # 2. 1Q Props Breakdown (Overall + By Stat + Over vs. Under)
    if q1_props:
        qw, ql, _, q_net = _calc_subset_stats(q1_props)
        lines.append(f"**🎯 1Q Props:** {_fmt_wl_net(qw, ql, q_net)}")

        stat_parts = []
        for sk in ["PTS", "REB", "AST"]:
            sub = [b for b in q1_props if b.get("stat") == sk]
            sw, sl, _, s_net = _calc_subset_stats(sub)
            if (sw + sl) > 0:
                stat_parts.append(f"{sk} {_fmt_wl_net(sw, sl, s_net, show_pct=False)}")
        if stat_parts:
            lines.append(f"  ↳ By Stat: {' • '.join(stat_parts)}")

        side_parts = []
        for side_lbl, side_key in [("Overs", "Over"), ("Unders", "Under")]:
            sub = [b for b in q1_props if b.get("pick_dir") == side_key]
            sw, sl, _, s_net = _calc_subset_stats(sub)
            if (sw + sl) > 0:
                side_parts.append(f"{side_lbl} {_fmt_wl_net(sw, sl, s_net, show_pct=False)}")
        if side_parts:
            lines.append(f"  ↳ By Side: {' • '.join(side_parts)}")
    else:
        lines.append("**🎯 1Q Props:** No plays settled this week")

    # 3. 1Q/1H Period Team Totals & Spreads
    if per_team:
        pw, pl, _, p_net = _calc_subset_stats(per_team)
        per_overs = [b for b in per_team if b.get("pick_dir") == "Over"]
        per_unders = [b for b in per_team if b.get("pick_dir") == "Under"]
        ow, ol, _, _ = _calc_subset_stats(per_overs)
        uw, ul, _, _ = _calc_subset_stats(per_unders)
        split_note = ""
        if (ow + ol + uw + ul) > 0:
            split_note = f"  *(Overs: {ow}–{ol} | Unders: {uw}–{ul})*"
        lines.append(f"**⚡ 1Q/1H Team:** {_fmt_wl_net(pw, pl, p_net)}{split_note}")

    # 4. Full-Game Props & Team (only shown if any settled that week)
    if fg_props:
        fpw, fpl, _, fp_net = _calc_subset_stats(fg_props)
        lines.append(f"**🏀 FG Props:** {_fmt_wl_net(fpw, fpl, fp_net)}")
    if fg_team:
        ftw, ftl, _, ft_net = _calc_subset_stats(fg_team)
        lines.append(f"**🛡️ FG Team:** {_fmt_wl_net(ftw, ftl, ft_net)}")

    # 5. Diagnostic Tag Splits (Bounce-Back & Non-Regular Starter)
    tag_parts = []
    bb_q1 = [b for b in q1_props if b.get("missed_last")]
    bb_qw, bb_ql, _, bb_qnet = _calc_subset_stats(bb_q1)
    if (bb_qw + bb_ql) > 0:
        tag_parts.append(f"🔄 Bounce-Back 1Q: {_fmt_wl_net(bb_qw, bb_ql, bb_qnet, show_pct=False)}")

    bb_legs = [lg for b in builders for lg in b.get("legs", []) if lg.get("missed_last")]
    bb_lw = sum(1 for lg in bb_legs if lg.get("status") == "WIN")
    bb_ll = sum(1 for lg in bb_legs if lg.get("status") == "LOSS")
    if (bb_lw + bb_ll) > 0:
        tag_parts.append(f"🔄 Builder Legs: **{bb_lw}–{bb_ll}**")

    non_start_q1 = [b for b in q1_props if b.get("not_normal_starter")]
    ns_w, ns_l, _, ns_net = _calc_subset_stats(non_start_q1)
    if (ns_w + ns_l) > 0:
        tag_parts.append(f"⚠️ Not Reg. Starter 1Q: {_fmt_wl_net(ns_w, ns_l, ns_net, show_pct=False)}")

    if tag_parts:
        lines.append(f"**🔍 Tag Splits:** {' • '.join(tag_parts)}")

    lines.append(DIVIDER)

    if post_alert_to_discord("\n".join(lines), prefix=""):
        recaps_posted.add(week_key)
        save_json(RECAP_POSTED_FILE, list(recaps_posted))
        print(f"📅 Posted Weekly Recap for {week_start_str} to {week_end_str}!")

def check_scores_and_grade_all_markets():
    tracked_bets = load_json(TRACKER_FILE, [])
    pending = [b for b in tracked_bets if b["status"] == "PENDING"]
    if not pending:
        post_daily_recaps_if_complete(tracked_bets)
        post_weekly_recaps_if_complete(tracked_bets)
        return

    central_tz = pytz.timezone("America/Chicago")
    now_ct = datetime.now(timezone.utc).astimezone(central_tz)
    date_pairs = [
        ((now_ct - timedelta(days=d)).strftime("%Y%m%d"), (now_ct - timedelta(days=d)).strftime("%Y-%m-%d"))
        for d in [2, 1, 0]
    ]

    events_with_dates = []
    for d_espn, d_iso in date_pairs:
        try:
            espn_url = f"https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard?dates={d_espn}"
            res = requests.get(espn_url, timeout=10).json()
            for ev in res.get("events", []):
                events_with_dates.append((d_iso, ev))
        except:
            continue

    updated = False
    final_boxscores = {}

    for d_iso, event in events_with_dates:
        is_final = event["status"]["type"]["completed"]
        period = event["status"].get("period", 0)
        comp = event["competitions"][0]
        competitors = comp["competitors"]

        home_c = next(c for c in competitors if c["homeAway"] == "home")
        away_c = next(c for c in competitors if c["homeAway"] == "away")

        h_name = normalize_team_name(home_c["team"]["displayName"])
        a_name = normalize_team_name(away_c["team"]["displayName"])

        h_pts = float(home_c.get("score", 0))
        a_pts = float(away_c.get("score", 0))

        h_lines = [float(x.get("displayValue") or x.get("value") or 0) for x in home_c.get("linescores", [])]
        a_lines = [float(x.get("displayValue") or x.get("value") or 0) for x in away_c.get("linescores", [])]

        player_stats_map = {}
        q1_player_stats_map = {}

        has_fg_props = any(
            b["status"] == "PENDING"
            and b["market"] == "PLAYER_PROP"
            and b["home"] == h_name
            and b["bet_key"].startswith(d_iso)
            for b in tracked_bets
        )
        has_builder_legs = any(
            b["status"] == "PENDING"
            and b["market"] == "BUILDER_PARLAY"
            and any(
                lg.get("status") == "PENDING"
                and lg.get("home") == h_name
                and lg.get("away") == a_name
                and lg.get("date_str") == d_iso
                for lg in b.get("legs", [])
            )
            for b in tracked_bets
        )
        has_q1_props = any(
            b["status"] == "PENDING"
            and b["market"] == "PLAYER_PROP_Q1"
            and b["home"] == h_name
            and b["bet_key"].startswith(d_iso)
            for b in tracked_bets
        )

        if (is_final and (has_fg_props or has_builder_legs)) or ((period > 1 or is_final) and has_q1_props):
            sum_url = f"https://site.api.espn.com/apis/site/v2/sports/basketball/nba/summary?event={event['id']}"
            try:
                sum_data = requests.get(sum_url, timeout=10).json()
                if (period > 1 or is_final) and has_q1_props:
                    q1_player_stats_map = extract_q1_player_stats_from_summary(sum_data)

                if is_final and (has_fg_props or has_builder_legs):
                    for team_box in sum_data.get("boxscore", {}).get("players", []):
                        stat_Block = team_box["statistics"][0]
                        labels = stat_Block["labels"]
                        min_idx = labels.index("MIN") if "MIN" in labels else -1
                        pts_idx = labels.index("PTS") if "PTS" in labels else -1
                        reb_idx = labels.index("REB") if "REB" in labels else -1
                        ast_idx = labels.index("AST") if "AST" in labels else -1
                        tpm_idx = labels.index("3PT") if "3PT" in labels else -1
                        for ath in stat_Block.get("athletes", []):
                            if ath.get("didNotPlay"):
                                continue
                            s_vals = ath.get("stats", [])
                            if not s_vals:
                                continue
                            if min_idx != -1 and parse_minutes(s_vals[min_idx]) <= 0.0:
                                continue
                            p_disp = normalize_name(ath["athlete"]["displayName"])
                            pts_v = float(s_vals[pts_idx]) if pts_idx != -1 else 0.0
                            reb_v = float(s_vals[reb_idx]) if reb_idx != -1 else 0.0
                            ast_v = float(s_vals[ast_idx]) if ast_idx != -1 else 0.0
                            tpm_raw = str(s_vals[tpm_idx]).split("-")[0] if tpm_idx != -1 else "0"
                            tpm_v = float(tpm_raw) if tpm_raw.isdigit() else 0.0
                            player_stats_map[p_disp] = {
                                "PTS": pts_v,
                                "REB": reb_v,
                                "AST": ast_v,
                                "3PM": tpm_v,
                                "PRA": pts_v + reb_v + ast_v
                            }
                    final_boxscores[(d_iso, h_name, a_name)] = player_stats_map
            except:
                pass

        for bet in tracked_bets:
            if (
                bet["status"] != "PENDING"
                or bet["market"] == "BUILDER_PARLAY"
                or bet["home"] != h_name
                or bet["away"] != a_name
                or not bet["bet_key"].startswith(d_iso)
            ):
                continue

            outcome = None
            mkt = bet["market"]

            if mkt == "TOTALS_Q1" and (period > 1 or is_final) and len(h_lines) >= 1 and len(a_lines) >= 1:
                q1_tot = h_lines[0] + a_lines[0]
                if q1_tot == bet["line"]:
                    outcome = "PUSH"
                else:
                    outcome = "WIN" if ((q1_tot > bet["line"]) if bet["pick_dir"] == "Over" else (q1_tot < bet["line"])) else "LOSS"
            elif mkt == "SPREADS_Q1" and (period > 1 or is_final) and len(h_lines) >= 1 and len(a_lines) >= 1:
                margin = (h_lines[0] + bet["line"] - a_lines[0]) if bet["pick_team"] == h_name else (a_lines[0] + bet["line"] - h_lines[0])
                outcome = "PUSH" if margin == 0 else ("WIN" if margin > 0 else "LOSS")
            elif mkt == "TOTALS_H1" and (period > 2 or is_final) and len(h_lines) >= 2 and len(a_lines) >= 2:
                h1_tot = sum(h_lines[:2]) + sum(a_lines[:2])
                if h1_tot == bet["line"]:
                    outcome = "PUSH"
                else:
                    outcome = "WIN" if ((h1_tot > bet["line"]) if bet["pick_dir"] == "Over" else (h1_tot < bet["line"])) else "LOSS"
            elif mkt == "SPREADS_H1" and (period > 2 or is_final) and len(h_lines) >= 2 and len(a_lines) >= 2:
                h1_h = sum(h_lines[:2])
                h1_a = sum(a_lines[:2])
                margin = (h1_h + bet["line"] - h1_a) if bet["pick_team"] == h_name else (h1_a + bet["line"] - h1_h)
                outcome = "PUSH" if margin == 0 else ("WIN" if margin > 0 else "LOSS")
            elif mkt == "FG_TOTAL" and is_final:
                fg_tot = h_pts + a_pts
                if fg_tot == bet["line"]:
                    outcome = "PUSH"
                else:
                    outcome = "WIN" if ((fg_tot > bet["line"]) if bet["pick_dir"] == "Over" else (fg_tot < bet["line"])) else "LOSS"
            elif mkt == "FG_SPREAD" and is_final:
                margin = (h_pts + bet["line"] - a_pts) if bet["pick_team"] == h_name else (a_pts + bet["line"] - h_pts)
                outcome = "PUSH" if margin == 0 else ("WIN" if margin > 0 else "LOSS")
            elif mkt == "PLAYER_PROP" and is_final:
                norm_bet_p = normalize_name(bet["player"])
                if norm_bet_p in player_stats_map:
                    actual_stat = player_stats_map[norm_bet_p].get(bet["stat"], 0.0)
                    if actual_stat == bet["line"]:
                        outcome = "PUSH"
                    else:
                        outcome = "WIN" if ((actual_stat > bet["line"]) if bet["pick_dir"] == "Over" else (actual_stat < bet["line"])) else "LOSS"
            elif mkt == "PLAYER_PROP_Q1" and (period > 1 or is_final):
                norm_bet_p = normalize_name(bet["player"])
                if norm_bet_p in q1_player_stats_map:
                    actual_q1_stat = q1_player_stats_map[norm_bet_p].get(bet["stat"], 0.0)
                    if actual_q1_stat == bet["line"]:
                        outcome = "PUSH"
                    else:
                        outcome = "WIN" if ((actual_q1_stat > bet["line"]) if bet["pick_dir"] == "Over" else (actual_q1_stat < bet["line"])) else "LOSS"

            if outcome is not None and DISCORD_WEBHOOKS:
                icon = "✅" if outcome == "WIN" else ("➖" if outcome == "PUSH" else "❌")
                if patch_discord_messages(bet, f"{icon} {bet['base_text']}"):
                    bet["status"] = "GRADED"
                    bet["result"] = outcome
                    updated = True

    # Grade Builder Parlays (updates live as legs finish, settles once all legs are final)
    for bet in tracked_bets:
        if bet["status"] != "PENDING" or bet["market"] != "BUILDER_PARLAY":
            continue
        legs = bet.get("legs", [])
        leg_changed = False

        for lg in legs:
            if lg.get("status") != "PENDING":
                continue
            g_key = (lg.get("date_str"), lg.get("home"), lg.get("away"))
            if g_key not in final_boxscores:
                continue
            p_map = final_boxscores[g_key]
            norm_p = normalize_name(lg.get("player", ""))
            if norm_p in p_map:
                actual_val = p_map[norm_p].get(lg["stat"], 0.0)
                lg["actual"] = actual_val
                if actual_val == lg["line"]:
                    lg["status"] = "PUSH"
                else:
                    lg["status"] = "WIN" if ((actual_val > lg["line"]) if lg["pick_dir"] == "Over" else (actual_val < lg["line"])) else "LOSS"
            else:
                lg["actual"] = "DNP"
                lg["status"] = "PUSH"
            leg_changed = True

        all_settled = all(lg.get("status") != "PENDING" for lg in legs)
        if not leg_changed and not all_settled:
            continue

        if all_settled:
            if any(lg["status"] == "LOSS" for lg in legs):
                outcome = "LOSS"
            elif all(lg["status"] == "PUSH" for lg in legs):
                outcome = "PUSH"
            else:
                outcome = "WIN"
                active_dec = 1.0
                for lg in legs:
                    if lg["status"] == "WIN":
                        active_dec *= american_to_decimal(lg["juice"])
                bet["juice"] = decimal_to_american(active_dec)

            bet["base_text"] = render_builder_text(bet)
            icon = "✅" if outcome == "WIN" else ("➖" if outcome == "PUSH" else "❌")
            if patch_discord_messages(bet, f"{icon} {bet['base_text']}"):
                bet["status"] = "GRADED"
                bet["result"] = outcome
                updated = True
        else:
            bet["base_text"] = render_builder_text(bet)
            if patch_discord_messages(bet, f"⏳ {bet['base_text']}"):
                updated = True

    if updated:
        save_json(TRACKER_FILE, tracked_bets)
    post_daily_recaps_if_complete(tracked_bets)
    post_weekly_recaps_if_complete(tracked_bets)

if __name__ == "__main__":
    if "--weekly-recap" in sys.argv:
        print(f"📅 Running V17.6 Weekly Recap Check (Webhooks: {len(DISCORD_WEBHOOKS)})...")
        post_weekly_recaps_if_complete(load_json(TRACKER_FILE, []))
        print("✅ Weekly recap check complete.")
        sys.exit(0)

    if "--grade-only" in sys.argv:
        print(f"🏁 Running V17.6 Overnight Grading, Daily & Weekly Recap Check (Webhooks: {len(DISCORD_WEBHOOKS)})...")
        check_scores_and_grade_all_markets()
        print("✅ Grading pass complete.")
        sys.exit(0)

    is_matinee_mode = ("--matinee" in sys.argv)
    if is_matinee_mode:
        has_early, early_list = has_early_games_today()
        if not has_early:
            print("☀️ No matinee games tipping at/before 5:30 PM CST today — exiting cleanly (0 credits used).")
            sys.exit(0)
        print(f"🌅 MATINEE SHIFT ACTIVE (V17.6: Weekly Recap + Green-Only 1Q + Calibrated 1H/1Q + -320 Builders, Webhooks: {len(DISCORD_WEBHOOKS)})! Early games: {', '.join(early_list)}")
    else:
        print(f"🤖 LIVE NBA EV BOT (V17.6: WEEKLY RECAP + -320 BUILDERS + GREEN-ONLY 1Q [7/10, 4/5, 60% SZN, 5g TRADE COOL] + CALIBRATED 1H/1Q, Webhooks: {len(DISCORD_WEBHOOKS)}) IS LIVE!")

    central_tz = pytz.timezone("America/Chicago")
    start_ts = time.time()
    last_scan = 0

    while (time.time() - start_ts) < MAX_RUNTIME_SECONDS:
        if is_matinee_mode:
            now_ct = datetime.now(timezone.utc).astimezone(central_tz)
            if (now_ct.hour + now_ct.minute / 60.0) >= MATINEE_STOP_HOUR_CT:
                print("⏰ Matinee shift reached 4:05 PM CST handoff window — saving state for Evening Shift...")
                break

        now_ts = time.time()
        if (now_ts - last_scan) >= FANDUEL_SCAN_SECONDS:
            scan_all_fanduel_markets()
            last_scan = now_ts
        check_scores_and_grade_all_markets()
        time.sleep(SCORE_CHECK_SECONDS)

    print("⏰ Reached clean-exit window. Running final grading check before saving state...")
    check_scores_and_grade_all_markets()
