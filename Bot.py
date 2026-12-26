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
# 1. CREDENTIALS & V17.8 CONFIGURATION
# ==========================================
DISCORD_WEBHOOK_URL = os.getenv("DISCORD_WEBHOOK_URL", "").strip()
DISCORD_WEBHOOK_URL_2 = os.getenv("DISCORD_WEBHOOK_URL_2", "").strip()
DISCORD_WEBHOOK_URL_LAB = os.getenv("DISCORD_WEBHOOK_URL_LAB", "").strip()

LIVE_WEBHOOKS = {}
if DISCORD_WEBHOOK_URL:
    LIVE_WEBHOOKS["primary"] = DISCORD_WEBHOOK_URL
if DISCORD_WEBHOOK_URL_2:
    LIVE_WEBHOOKS["secondary"] = DISCORD_WEBHOOK_URL_2

LAB_WEBHOOKS = {}
if DISCORD_WEBHOOK_URL_LAB:
    LAB_WEBHOOKS["lab"] = DISCORD_WEBHOOK_URL_LAB

ALL_WEBHOOKS = {**LIVE_WEBHOOKS, **LAB_WEBHOOKS}

NEW_PAID_ODDS_KEY = "b7d67c68e4dd79b7bc22fb02f8d82e73"
_env_odds_key = os.getenv("THE_ODDS_API_KEY", "").strip()
THE_ODDS_API_KEY = (
    NEW_PAID_ODDS_KEY
    if (not _env_odds_key or _env_odds_key == "9ecb23956a7654b951782fd28ec3a8b5")
    else _env_odds_key
)

# Market Toggles (V17.8: Live V17.6 + 65%-Szn Testing Lab + 105m Window + 404 Recap Fix + Audits)
SCAN_BUILDER_PARLAYS = True   # Live: 2 Daily Full-Slate Builder Parlays (unchanged)
SCAN_FULL_GAME = False        # Paused: Full-Game Spreads & Totals
SCAN_HALVES_QUARTERS = True   # Live: 1st Half & 1st Quarter Spreads & Totals
SCAN_PLAYER_PROPS = False     # Paused: Full-Game Single Player Props
SCAN_PRA_AND_3PM = False      # Only applies when SCAN_PLAYER_PROPS = True
SCAN_Q1_PLAYER_PROPS = True   # Live: Green-Only 1Q Starter Props (7/10, 4/5, 60% Szn, -135)
SCAN_LAB_Q1_PROPS = True      # Testing Lab: 1Q PTS/REB/AST (7/10, no 4/5, 65% Szn, all dots, -140)

# Live Season Gate, Trade Cooldown, Starter Warning & Star-Rest Controls
SEASON_START_DATE = "2026-10-20"
MIN_SEASON_HIT_RATE = 0.60             # Live: >= 60% season hit rate
TRADE_COOLDOWN_GAMES = 5               # Blocks ALL 1Q props for a team for 5 games after trading for a starter
NORMAL_STARTER_TEAM_L10_MIN_PCT = 0.50 # Warn if player hasn't started > 50% (6+/10) of team's L10 games
MANUAL_TRADED_STARTERS = {}            # Optional breaking-trade override: {"Chicago Bulls": "2026-12-26"}

STAR_REST_MIN_PTS = 18.0
STAR_REST_MIN_PRA = 28.0

# Testing Lab 1Q Prop Rules (V17.8)
LAB_MIN_Q1_L10_HITS = 7        # >= 7/10 L10 hit rate (4/5 gate removed)
LAB_MIN_SEASON_HIT_RATE = 0.65 # V17.8: Lowered from 70% to 65% season hit rate
LAB_MAX_Q1_PROP_JUICE = -140   # -140 or better (all matchup colors allowed)

# Builder Parlay Configuration (Unchanged on Live Channel)
MAX_BUILDERS_PER_DAY = 2
BUILDER_MIN_LEGS = 2
BUILDER_MAX_LEGS = 4
BUILDER_MIN_PARLAY_ODDS = -110
BUILDER_MAX_PARLAY_ODDS = 260
BUILDER_MIN_L10_HITS = 9
BUILDER_MIN_LEG_ODDS = -320
BUILDER_MAX_LEG_ODDS = -115
BUILDER_BOOK_PRIORITY = ["fanduel", "draftkings", "hardrockbet"]
BUILDER_MARKETS_LIST = (
    "player_points_alternate,player_rebounds_alternate,"
    "player_assists_alternate,player_threes_alternate"
)
BUILDER_SWEEP_RETRY_SECONDS = 3600
BUILDER_PRE_FIRST_TIP_MINUTES = 240

# Pre-Tip Window & Matinee Scheduling Controls (V17.8: Eliminates ESPN vs Odds API Scanned 0g skips)
ESPN_PRE_TIP_TRIGGER_MINUTES = 95  # Free ESPN wake-up check inside 95m of listed tip
PRE_TIP_SCAN_WINDOW_MINUTES = 105  # Odds API accepts up to 105m to absorb ~10m actual-tip offsets
MATINEE_CUTOFF_HOUR_CT = 17.5
MATINEE_STOP_HOUR_CT = 16.08

# Calibrated EV, Dislocation, Hit-Rate, Juice & Flat Sizing Controls
FLAT_BET_UNITS = 1.0
MIN_EDGE_TEAM_MARKETS = 0.110
MIN_EDGE_PERIOD_TOTAL = 0.065
MAX_PERIOD_TOTAL_DISLOCATION = 4.5
MIN_EDGE_FG_TOTAL = 0.050
MAX_FG_TOTAL_DISLOCATION = 6.5
MIN_EDGE_PLAYER_PROPS = 0.065
MAX_FG_PROP_GAP_PCT = 0.22
MIN_Q1_L10_HITS = 7
MIN_Q1_L5_HITS = 4
MAX_FG_PROP_JUICE = -140
MAX_Q1_PROP_JUICE = -135
MAX_FG_PROPS_PER_DAY = 5

BOOKMAKERS_LIST = (
    "fanduel,draftkings,betmgm,williamhill_us,fanatics,"
    "espnbet,betrivers,hardrockbet,bovada,pinnacle"
)
PLAYABLE_US_BOOKS = {
    "fanduel", "draftkings", "betmgm", "williamhill_us",
    "fanatics", "espnbet", "betrivers", "hardrockbet", "bovada"
}
BOOK_LABELS = {
    "fanduel": "FD", "draftkings": "DK", "betmgm": "MGM",
    "williamhill_us": "CZR", "fanatics": "FAN", "espnbet": "ESPN",
    "betrivers": "BR", "hardrockbet": "HR", "bovada": "BOV", "pinnacle": "PIN"
}

MAX_DEEP_SCAN_GAMES_PER_RUN = 15
LOOKBACK_DAYS_FOR_STATS = 30

MIN_PROP_LINE_PTS = 7.5
MIN_PROP_LINE_OTHER = 3.5
MIN_PROP_LINE_3PM = 1.5
MIN_FG_PROP_AVG_MINUTES = 24.0
MIN_STARTER_AVG_MINUTES = 22.0

TRACKER_FILE = "tracked_all_markets.json"
LIVE_STATS_CACHE_FILE = "live_nba_stats_cache.json"
RECAP_POSTED_FILE = "daily_recaps_posted.json"
CACHE_SCHEMA_VERSION = "v17_4_szn_trade_rest_starter_warn"

SCORE_CHECK_SECONDS = 300
FANDUEL_SCAN_SECONDS = 1800
MAX_RUNTIME_SECONDS = 19800

_LAST_BUILDER_SWEEP_TS = 0.0
_THREAD_LOCAL = threading.local()

NBA_STD_DEV_TOTAL = 16.0
NBA_STD_DEV_SPREAD = 12.5
NBA_STD_DEV_H1_TOTAL = 11.5
NBA_STD_DEV_H1_SPREAD = 8.8
NBA_STD_DEV_Q1_TOTAL = 8.2
NBA_STD_DEV_Q1_SPREAD = 6.2
DEFAULT_HCA = 2.2
SPREAD_SHRINKAGE = 0.78
PERIOD_TOTAL_SHRINKAGE = 0.90

TEAM_HCA = {
    "Denver Nuggets": 3.6, "Utah Jazz": 3.1, "Boston Celtics": 2.6,
    "Oklahoma City Thunder": 2.5, "Minnesota Timberwolves": 2.4,
    "Cleveland Cavaliers": 2.4, "Golden State Warriors": 2.4, "New York Knicks": 2.4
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
        "gs": "Golden State Warriors", "no": "New Orleans Pelicans",
        "ny": "New York Knicks", "sa": "San Antonio Spurs",
        "utah": "Utah Jazz", "wsh": "Washington Wizards"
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
    central_tz = pytz.timezone("America/Chicago")
    now_ct = datetime.now(timezone.utc).astimezone(central_tz)
    today_espn = now_ct.strftime("%Y%m%d")
    today_iso = now_ct.strftime("%Y-%m-%d")
    url = f"https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard?dates={today_espn}"
    try:
        res = requests.get(url, timeout=10)
        if res.status_code != 200:
            return None
        games = []
        for ev in res.json().get("events", []):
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
                "dt_utc": dt_utc, "dt_ct": dt_ct, "state": state
            })
        return games
    except:
        return None

def is_espn_slate_complete_for_date(d_str):
    central_tz = pytz.timezone("America/Chicago")
    today_ct_str = datetime.now(timezone.utc).astimezone(central_tz).strftime("%Y-%m-%d")
    espn_date = d_str.replace("-", "")
    url = f"https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard?dates={espn_date}"
    try:
        res = requests.get(url, timeout=10)
        if res.status_code != 200:
            return d_str < today_ct_str
        for ev in res.json().get("events", []):
            date_raw = ev.get("date", "")
            if date_raw:
                ev_ct_str = (
                    datetime.fromisoformat(date_raw.replace("Z", "+00:00"))
                    .astimezone(central_tz).strftime("%Y-%m-%d")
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

def has_game_in_pre_tip_window():
    """Wakes up inside ESPN_PRE_TIP_TRIGGER_MINUTES (95m) so Odds API (105m window) never returns Scanned 0g."""
    games = fetch_today_espn_schedule_ct()
    if games is None:
        return True
    now_utc = datetime.now(timezone.utc)
    for g in games:
        if g["state"] != "pre":
            continue
        mins_until_tip = (g["dt_utc"] - now_utc).total_seconds() / 60.0
        if 0 < mins_until_tip <= ESPN_PRE_TIP_TRIGGER_MINUTES:
            return True
    return False

def should_run_builder_sweep_now():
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
    fd_markets, other_books = [], []
    for b in bookmakers_list or []:
        if b.get("key") == "fanduel":
            fd_markets = b.get("markets", [])
        else:
            other_books.append(b)
    return fd_markets, other_books

def get_devigged_total_or_prop_consensus(other_books, market_key, pick_dir, fd_line, player_name=None):
    pts, pts_w, devig_probs, probs_w = [], [], [], []
    target_norm = normalize_name(player_name) if player_name else None
    for b in other_books:
        b_weight = 2.0 if b.get("key") == "pinnacle" else 1.0
        for m in b.get("markets", []):
            if m.get("key") != market_key:
                continue
            over_o, under_o = None, None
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
    pts, pts_w, devig_probs, probs_w = [], [], [], []
    for b in other_books:
        b_weight = 2.0 if b.get("key") == "pinnacle" else 1.0
        for m in b.get("markets", []):
            if m.get("key") != market_key:
                continue
            pick_o, opp_o = None, None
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
    plays = sum_data.get("plays", [])
    p_boxes = sum_data.get("boxscore", {}).get("players", [])
    if not plays or not p_boxes:
        return {}
    id_to_norm, q1_stats = {}, {}
    for tb in p_boxes:
        stat_blk = (tb.get("statistics") or [{}])[0]
        labels = stat_blk.get("labels", [])
        min_idx = labels.index("MIN") if "MIN" in labels else -1
        for ath in stat_blk.get("athletes", []):
            if ath.get("didNotPlay"):
                continue
            s_vals = ath.get("stats", [])
            if min_idx != -1 and s_vals and parse_minutes(s_vals[min_idx]) <= 0.0:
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
            scorer_norm = id_to_norm.get(str(parts[0].get("athlete", {}).get("id", "")), "") if parts else ""
            if not scorer_norm and " makes " in text:
                scorer_norm = normalize_name(text.split(" makes ")[0])
            if scorer_norm in q1_stats:
                q1_stats[scorer_norm]["PTS"] += pts_val

            if "assist" in text_lower:
                assister_norm = id_to_norm.get(str(parts[1].get("athlete", {}).get("id", "")), "") if len(parts) >= 2 else ""
                if not assister_norm and "(" in text:
                    inside_paren = text.split("(")[-1].split(")")[0]
                    ast_raw = inside_paren.replace(" assists", "").replace(" Assists", "").replace(" assist", "").replace(" Assist", "").strip()
                    assister_norm = normalize_name(ast_raw)
                if assister_norm in q1_stats:
                    q1_stats[assister_norm]["AST"] += 1.0

        elif "rebound" in type_text or "rebound" in text_lower:
            if "team rebound" in text_lower or "team" in type_text:
                continue
            reb_norm = id_to_norm.get(str(parts[0].get("athlete", {}).get("id", "")), "") if parts else ""
            if not reb_norm:
                reb_raw = (
                    text.split(" defensive rebound")[0].split(" offensive rebound")[0]
                    .split(" Defensive Rebound")[0].split(" Offensive Rebound")[0].strip()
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
    season_map = {}
    base_url = "https://site.web.api.espn.com/apis/common/v3/sports/basketball/nba/statistics/byathlete"
    for page in range(1, 9):
        params = {"region": "us", "lang": "en", "contentorigin": "espn", "isqualified": "false", "page": page, "limit": 100}
        try:
            res = requests.get(base_url, params=params, timeout=10)
            if res.status_code != 200:
                break
            data = res.json()
            athletes = data.get("athletes", [])
            if not athletes:
                break
            top_cat_names = {c["name"]: c["names"] for c in data.get("categories", []) if c.get("name") and c.get("names")}
            for item in athletes:
                ath = item.get("athlete", {})
                p_disp = ath.get("displayName", "")
                if not p_disp:
                    continue
                norm_p = normalize_name(p_disp)
                t_raw = ath.get("team", {}).get("displayName") or ath.get("teamName") or ath.get("teamShortName") or ""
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
                pts, reb, ast = stat_dict.get("avgPoints"), stat_dict.get("avgRebounds"), stat_dict.get("avgAssists")
                threes = stat_dict.get("avgThreePointFieldGoalsMade", 1.2)
                mins = stat_dict.get("avgMinutes", 20.0)
                if pts is not None and reb is not None and ast is not None and mins >= 8.0:
                    season_map[norm_p] = {
                        "NAME": p_disp, "PTS": round(float(pts), 2), "REB": round(float(reb), 2),
                        "AST": round(float(ast), 2), "3PM": round(float(threes), 2),
                        "PRA": round(float(pts) + float(reb) + float(ast), 2),
                        "MIN": round(float(mins), 1), "POS": p_pos, "TEAM": t_name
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
        res = get_thread_session().get(sb_url, timeout=8)
        if res.status_code != 200:
            return found
        for ev in res.json().get("events", []):
            if ev.get("season", {}).get("type", 2) not in (2, 3):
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
        res = get_thread_session().get(sum_url, timeout=10)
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
        and cached.get("player_db") and cached.get("team_db")
        and "pos_def_mults" in cached and "fatigue_map" in cached
        and "traded_starter_cooldown" in cached
    ):
        return (
            cached["team_db"], cached["player_db"], cached["opp_ranks"],
            cached["pos_ranks"], cached["pos_def_mults"], cached["fatigue_map"],
            cached["traded_starter_cooldown"]
        )

    print("🔄 Syncing V17.8 NBA Engine: Full-Season 1Q/FG Logs, Team L10 Starts, Trade Cooldown, Pace & DvP...")

    espn_season_stats = fetch_espn_season_averages()
    for norm_p, s_data in espn_season_stats.items():
        prev_team = player_db.get(norm_p, {}).get("TEAM", "")
        resolved_team = s_data["TEAM"] if s_data["TEAM"] in TEAM_ABBR else prev_team
        player_db[norm_p] = {
            "NAME": s_data.get("NAME", norm_p.title()),
            "PTS": s_data["PTS"], "REB": s_data["REB"], "AST": s_data["AST"], "3PM": s_data["3PM"], "PRA": s_data["PRA"],
            "SZN_PTS": s_data["PTS"], "SZN_REB": s_data["REB"], "SZN_AST": s_data["AST"], "SZN_3PM": s_data["3PM"], "SZN_PRA": s_data["PRA"],
            "L10_PTS": s_data["PTS"], "L10_REB": s_data["REB"], "L10_AST": s_data["AST"], "L10_3PM": s_data["3PM"], "L10_PRA": s_data["PRA"],
            "L5_PTS": s_data["PTS"], "L5_REB": s_data["REB"], "L5_AST": s_data["AST"], "L5_3PM": s_data["3PM"], "L5_PRA": s_data["PRA"],
            "SZN_MIN": s_data["MIN"], "L5_MIN": s_data["MIN"], "MEDIAN_L5_MIN": s_data["MIN"],
            "RECENT_GAMES": 0, "LAST_10D_GAMES": 0, "IS_STARTER": False,
            "TEAM_L10_STARTS": 0, "TEAM_L10_GAMES": 0, "NOT_NORMAL_STARTER": False,
            "FG_PTS_L10": [], "FG_REB_L10": [], "FG_AST_L10": [], "FG_3PM_L10": [],
            "FG_PTS_SZN": [], "FG_REB_SZN": [], "FG_AST_SZN": [], "FG_3PM_SZN": [],
            "Q1_PTS_L10": [], "Q1_REB_L10": [], "Q1_AST_L10": [],
            "Q1_PTS_SZN": [], "Q1_REB_SZN": [], "Q1_AST_SZN": [],
            "POS": s_data["POS"], "TEAM": resolved_team
        }

    for norm_p, p_data in player_db.items():
        p_data.setdefault("NAME", norm_p.title())
        p_data.setdefault("3PM", round(p_data["PTS"] * 0.09, 2))
        p_data.setdefault("PRA", round(p_data["PTS"] + p_data["REB"] + p_data["AST"], 2))
        for k, d_val in [
            ("SZN_MIN", 24.0), ("L5_MIN", 24.0), ("MEDIAN_L5_MIN", 24.0),
            ("RECENT_GAMES", 0), ("LAST_10D_GAMES", 0), ("IS_STARTER", False),
            ("TEAM_L10_STARTS", 0), ("TEAM_L10_GAMES", 0), ("NOT_NORMAL_STARTER", False)
        ]:
            p_data.setdefault(k, d_val)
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
        st_res = requests.get("https://site.api.espn.com/apis/v2/sports/basketball/nba/standings", timeout=10).json()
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

    try:
        szn_start_dt = datetime.strptime(SEASON_START_DATE, "%Y-%m-%d").date()
    except:
        szn_start_dt = (now_ct - timedelta(days=LOOKBACK_DAYS_FOR_STATS)).date()

    yesterday_date = (now_ct - timedelta(days=1)).date()
    total_szn_days = max(LOOKBACK_DAYS_FOR_STATS, (yesterday_date - szn_start_dt).days + 1)
    day_tasks = [
        ((now_ct - timedelta(days=d)).strftime("%Y%m%d"), (now_ct - timedelta(days=d)).strftime("%Y-%m-%d"), d)
        for d in range(total_szn_days, 0, -1)
    ]

    event_tasks, seen_ev_ids = [], set()
    with ThreadPoolExecutor(max_workers=10) as ex:
        for day_events in ex.map(_fetch_espn_scoreboard_day, day_tasks):
            for ev_tuple in day_events:
                if ev_tuple[2] not in seen_ev_ids:
                    seen_ev_ids.add(ev_tuple[2])
                    event_tasks.append(ev_tuple)

    fetched_summaries = []
    with ThreadPoolExecutor(max_workers=10) as ex:
        for fut in as_completed([ex.submit(_fetch_espn_game_summary, t) for t in event_tasks]):
            res_item = fut.result()
            if res_item is not None:
                fetched_summaries.append(res_item)

    fetched_summaries.sort(key=lambda x: (x[0], x[2]))

    player_logs = {}
    team_played_dates = {t: set() for t in team_db}
    team_games_chron = {t: set() for t in team_db}
    team_game_logs = {t: {"off": [], "def": [], "home_off": [], "home_def": [], "away_off": [], "away_def": [], "pace": []} for t in team_db}
    opp_allowed_logs = {t: {"PTS": [], "REB": [], "AST": []} for t in team_db}
    opp_pos_allowed_logs = {t: {pos: {"PTS": [], "REB": [], "AST": []} for pos in ["G", "F", "C"]} for t in team_db}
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

            for t_key in (h_t, a_t):
                if t_key in team_played_dates:
                    team_played_dates[t_key].add(d_iso)
                    team_games_chron[t_key].add((d_iso, ev_id))
                if days_ago <= 3 and t_key in recent_days_played:
                    recent_days_played[t_key].append(days_ago)

            h_lines = [float(x.get("displayValue") or x.get("value") or 0) for x in home_c.get("linescores", [])]
            a_lines = [float(x.get("displayValue") or x.get("value") or 0) for x in away_c.get("linescores", [])]
            num_periods = max(len(h_lines), len(a_lines), 4)
            reg_scale = 48.0 / (48.0 + 5.0 * max(0, num_periods - 4))

            if days_ago == 1 and num_periods > 4:
                played_ot_yesterday.update([h_t, a_t])

            if is_recent_window:
                h_score_raw = float(home_c.get("score") or sum(h_lines) or 0)
                a_score_raw = float(away_c.get("score") or sum(a_lines) or 0)
                if h_score_raw > 50 and a_score_raw > 50 and h_t in team_game_logs and a_t in team_game_logs:
                    h_pts_48, a_pts_48 = h_score_raw * reg_scale, a_score_raw * reg_scale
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
                    h1_h, h1_a = h_lines[0] + h_lines[1], a_lines[0] + a_lines[1]
                    period_logs[h_t]["h1_off"].append(h1_h)
                    period_logs[h_t]["h1_def"].append(h1_a)
                    period_logs[a_t]["h1_off"].append(h1_a)
                    period_logs[a_t]["h1_def"].append(h1_h)

        p_boxes = sum_data.get("boxscore", {}).get("players", [])
        if len(p_boxes) == 2:
            team_totals, team_pos_totals = {}, {}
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
                                "NAME": p_disp, "PTS": [], "REB": [], "AST": [], "3PM": [], "PRA": [], "MIN": [],
                                "STARTS": [], "LAST_10D_GAMES": 0, "Q1_PTS": [], "Q1_REB": [], "Q1_AST": [],
                                "GAME_TEAMS": [], "TEAM": t_name, "POS": mapped_pos
                            }
                        pl = player_logs[norm_p]
                        pl["NAME"] = p_disp
                        pl["PTS"].append(pts)
                        pl["REB"].append(reb)
                        pl["AST"].append(ast)
                        pl["3PM"].append(tpm)
                        pl["PRA"].append(pts + reb + ast)
                        pl["MIN"].append(mins)
                        pl["STARTS"].append(1 if is_game_starter else 0)
                        pl["GAME_TEAMS"].append((d_iso, ev_id, t_name, is_game_starter, mins))
                        if days_ago <= 10:
                            pl["LAST_10D_GAMES"] += 1
                        pl["TEAM"] = t_name

                        if norm_p in q1_game_map and (is_game_starter or mins >= 18.0):
                            pl["Q1_PTS"].append(q1_game_map[norm_p]["PTS"])
                            pl["Q1_REB"].append(q1_game_map[norm_p]["REB"])
                            pl["Q1_AST"].append(q1_game_map[norm_p]["AST"])
                    except:
                        continue
                team_totals[t_name] = {"PTS": t_pts, "REB": t_reb, "AST": t_ast}
                team_pos_totals[t_name] = pos_buckets

            if is_recent_window and len(team_totals) == 2:
                t1, t2 = list(team_totals.keys())
                for dst, src in [(t1, t2), (t2, t1)]:
                    if dst in opp_allowed_logs and src in team_totals:
                        for k in ["PTS", "REB", "AST"]:
                            if team_totals[src][k] > 0:
                                opp_allowed_logs[dst][k].append(team_totals[src][k])
                            for pos in ["G", "F", "C"]:
                                if team_pos_totals[src][pos][k] > 0:
                                    opp_pos_allowed_logs[dst][pos][k].append(team_pos_totals[src][pos][k])

    fatigue_map = {}
    for t_name, days_list in recent_days_played.items():
        unique_days = sorted(list(set(days_list)))
        is_b2b, is_3in4, is_ot = (1 in unique_days), (len(unique_days) >= 2), (t_name in played_ot_yesterday)
        tags = [lbl for flag, lbl in [(is_b2b, "B2B"), (is_3in4, "3in4"), (is_ot, "OT")] if flag]
        fatigue_map[t_name] = {"is_b2b": is_b2b, "is_3in4": is_3in4, "is_ot": is_ot, "tag": "/".join(tags)}

    team_last10_ev_map = {t_name: {ev for _, ev in sorted(ev_set)[-10:]} for t_name, ev_set in team_games_chron.items()}
    traded_starter_cooldown = {}

    for norm_p, logs in player_logs.items():
        games_count = len(logs["PTS"])
        if games_count < 1:
            continue
        full_pts, full_reb, full_ast = float(np.mean(logs["PTS"])), float(np.mean(logs["REB"])), float(np.mean(logs["AST"]))
        full_3pm, full_pra, full_min = float(np.mean(logs["3PM"])), float(np.mean(logs["PRA"])), float(np.mean(logs["MIN"]))
        l10_pts, l10_reb, l10_ast = float(np.mean(logs["PTS"][-10:])), float(np.mean(logs["REB"][-10:])), float(np.mean(logs["AST"][-10:]))
        l10_3pm, l10_pra = float(np.mean(logs["3PM"][-10:])), float(np.mean(logs["PRA"][-10:]))
        l5_pts, l5_reb, l5_ast = float(np.mean(logs["PTS"][-5:])), float(np.mean(logs["REB"][-5:])), float(np.mean(logs["AST"][-5:]))
        l5_3pm, l5_pra = float(np.mean(logs["3PM"][-5:])), float(np.mean(logs["PRA"][-5:]))
        l5_min, median_l5_min = float(np.mean(logs["MIN"][-5:])), float(np.median(logs["MIN"][-5:]))

        if norm_p in espn_season_stats:
            es = espn_season_stats[norm_p]
            szn_pts, szn_reb, szn_ast, szn_3pm, szn_pra, szn_min = es["PTS"], es["REB"], es["AST"], es["3PM"], es["PRA"], es["MIN"]
        elif norm_p in player_db and games_count < 6:
            szn_pts = 0.50 * full_pts + 0.50 * player_db[norm_p]["SZN_PTS"]
            szn_reb = 0.50 * full_reb + 0.50 * player_db[norm_p]["SZN_REB"]
            szn_ast = 0.50 * full_ast + 0.50 * player_db[norm_p]["SZN_AST"]
            szn_3pm, szn_pra, szn_min = full_3pm, szn_pts + szn_reb + szn_ast, full_min
        else:
            szn_pts, szn_reb, szn_ast, szn_3pm, szn_pra, szn_min = full_pts, full_reb, full_ast, full_3pm, full_pra, full_min

        starts_list = logs.get("STARTS", [])
        start_rate = float(np.mean(starts_list)) if starts_list else 0.0
        is_normal_starter = bool(games_count >= 3 and szn_min >= MIN_STARTER_AVG_MINUTES and (start_rate >= 0.60 or sum(starts_list[-5:]) >= 3))

        g_teams = logs.get("GAME_TEAMS", [])
        if g_teams:
            latest_box_team = g_teams[-1][2]
            espn_curr_team = espn_season_stats.get(norm_p, {}).get("TEAM", "")
            disp_name = logs.get("NAME") or norm_p.title()
            stint_start_date, stint_starts, had_prior_team = g_teams[-1][0], 0, False
            for d_g, ev_g, t_g, st_g, _ in reversed(g_teams):
                if t_g == latest_box_team:
                    stint_start_date = d_g
                    if st_g:
                        stint_starts += 1
                else:
                    had_prior_team = True
                    break
            if had_prior_team and latest_box_team in team_played_dates and (is_normal_starter or (stint_starts >= 1 and szn_min >= 20.0)):
                games_since = sum(1 for dt in team_played_dates[latest_box_team] if dt >= stint_start_date)
                if games_since < TRADE_COOLDOWN_GAMES:
                    traded_starter_cooldown.setdefault(latest_box_team, []).append(f"{disp_name} ({games_since}/{TRADE_COOLDOWN_GAMES}g)")
            if espn_curr_team in team_played_dates and espn_curr_team != latest_box_team and is_normal_starter:
                traded_starter_cooldown.setdefault(espn_curr_team, []).append(f"{disp_name} (0/{TRADE_COOLDOWN_GAMES}g - newly acquired)")

        pos_val = player_db.get(norm_p, {}).get("POS", logs.get("POS", "G"))
        live_team = espn_season_stats.get(norm_p, {}).get("TEAM", "")
        resolved_team = live_team if live_team in TEAM_ABBR else logs["TEAM"]

        team_l10_evs = team_last10_ev_map.get(resolved_team, set())
        team_l10_n = len(team_l10_evs)
        team_l10_starts = sum(1 for _, ev_g, t_g, st_g, _ in g_teams if t_g == resolved_team and ev_g in team_l10_evs and st_g)
        not_normal_starter = bool(team_l10_n > 0 and (team_l10_starts / float(team_l10_n)) <= NORMAL_STARTER_TEAM_L10_MIN_PCT)

        player_db[norm_p] = {
            "NAME": logs.get("NAME") or norm_p.title(),
            "PTS": round(0.40 * szn_pts + 0.60 * l10_pts, 2), "REB": round(0.40 * szn_reb + 0.60 * l10_reb, 2),
            "AST": round(0.40 * szn_ast + 0.60 * l10_ast, 2), "3PM": round(0.40 * szn_3pm + 0.60 * l10_3pm, 2),
            "PRA": round(0.40 * szn_pra + 0.60 * l10_pra, 2),
            "SZN_PTS": round(szn_pts, 1), "SZN_REB": round(szn_reb, 1), "SZN_AST": round(szn_ast, 1), "SZN_3PM": round(szn_3pm, 1), "SZN_PRA": round(szn_pra, 1),
            "L10_PTS": round(l10_pts, 1), "L10_REB": round(l10_reb, 1), "L10_AST": round(l10_ast, 1), "L10_3PM": round(l10_3pm, 1), "L10_PRA": round(l10_pra, 1),
            "L5_PTS": round(l5_pts, 1), "L5_REB": round(l5_reb, 1), "L5_AST": round(l5_ast, 1), "L5_3PM": round(l5_3pm, 1), "L5_PRA": round(l5_pra, 1),
            "SZN_MIN": round(szn_min, 1), "L5_MIN": round(l5_min, 1), "MEDIAN_L5_MIN": round(median_l5_min, 1),
            "RECENT_GAMES": games_count, "LAST_10D_GAMES": logs["LAST_10D_GAMES"], "IS_STARTER": is_normal_starter,
            "TEAM_L10_STARTS": team_l10_starts, "TEAM_L10_GAMES": team_l10_n, "NOT_NORMAL_STARTER": not_normal_starter,
            "FG_PTS_L10": logs["PTS"][-10:], "FG_REB_L10": logs["REB"][-10:], "FG_AST_L10": logs["AST"][-10:], "FG_3PM_L10": logs["3PM"][-10:],
            "FG_PTS_SZN": logs["PTS"], "FG_REB_SZN": logs["REB"], "FG_AST_SZN": logs["AST"], "FG_3PM_SZN": logs["3PM"],
            "Q1_PTS_L10": logs["Q1_PTS"][-10:], "Q1_REB_L10": logs["Q1_REB"][-10:], "Q1_AST_L10": logs["Q1_AST"][-10:],
            "Q1_PTS_SZN": logs["Q1_PTS"], "Q1_REB_SZN": logs["Q1_REB"], "Q1_AST_SZN": logs["Q1_AST"],
            "POS": pos_val, "TEAM": resolved_team
        }

    for raw_t, trade_dt in MANUAL_TRADED_STARTERS.items():
        norm_t = normalize_team_name(raw_t)
        if norm_t in team_played_dates:
            games_since = sum(1 for dt in team_played_dates[norm_t] if dt >= str(trade_dt))
            if games_since < TRADE_COOLDOWN_GAMES:
                traded_starter_cooldown.setdefault(norm_t, []).append(f"Manual Trade Override ({games_since}/{TRADE_COOLDOWN_GAMES}g)")

    for t_name, logs in opp_allowed_logs.items():
        if len(logs["REB"]) >= 2:
            team_db[t_name]["opp_reb"] = round(0.65 * float(np.mean(logs["REB"])) + 0.35 * team_db[t_name]["opp_reb"], 1)
        if len(logs["AST"]) >= 2:
            team_db[t_name]["opp_ast"] = round(0.65 * float(np.mean(logs["AST"])) + 0.35 * team_db[t_name]["opp_ast"], 1)
        if len(logs["PTS"]) >= 2:
            team_db[t_name]["def"] = round(0.80 * float(np.mean(logs["PTS"])) + 0.20 * team_db[t_name]["def"], 1)

    for t_name, g_logs in team_game_logs.items():
        base_off, base_def = team_db[t_name]["off"], team_db[t_name]["def"]
        team_db[t_name]["l10_off"] = round(float(np.mean(g_logs["off"][-10:])), 1) if len(g_logs["off"]) >= 3 else base_off
        team_db[t_name]["l10_def"] = round(float(np.mean(g_logs["def"][-10:])), 1) if len(g_logs["def"]) >= 3 else base_def
        for side_lbl in ["home", "away"]:
            n_s = len(g_logs[f"{side_lbl}_off"])
            if n_s >= 2:
                w = min(0.75, n_s / 6.0)
                team_db[t_name][f"{side_lbl}_off"] = round(w * float(np.mean(g_logs[f"{side_lbl}_off"])) + (1.0 - w) * base_off, 1)
                team_db[t_name][f"{side_lbl}_def"] = round(w * float(np.mean(g_logs[f"{side_lbl}_def"])) + (1.0 - w) * base_def, 1)
            else:
                team_db[t_name][f"{side_lbl}_off"], team_db[t_name][f"{side_lbl}_def"] = base_off, base_def
        if len(g_logs["pace"]) >= 3:
            team_db[t_name]["pace"] = round(0.80 * float(np.mean(g_logs["pace"][-10:])) + 0.20 * team_db[t_name]["pace"], 1)

    for t_name, p_logs in period_logs.items():
        for per in ["q1", "h1"]:
            if len(p_logs[f"{per}_off"]) >= 2:
                team_db[t_name][f"{per}_off"] = round(0.65 * float(np.mean(p_logs[f"{per}_off"])) + 0.35 * team_db[t_name][f"{per}_off"], 1)
                team_db[t_name][f"{per}_def"] = round(0.65 * float(np.mean(p_logs[f"{per}_def"])) + 0.35 * team_db[t_name][f"{per}_def"], 1)

    pts_sorted = sorted(team_db.keys(), key=lambda x: team_db[x]["def"])
    reb_sorted = sorted(team_db.keys(), key=lambda x: team_db[x]["opp_reb"])
    ast_sorted = sorted(team_db.keys(), key=lambda x: team_db[x]["opp_ast"])
    opp_ranks = {
        t: {"PTS": pts_sorted.index(t) + 1, "REB": reb_sorted.index(t) + 1, "AST": ast_sorted.index(t) + 1, "3PM": pts_sorted.index(t) + 1, "PRA": pts_sorted.index(t) + 1}
        for t in team_db
    }

    pos_avgs = {pos: {} for pos in ["G", "F", "C"]}
    team_pos_vals = {t: {pos: {} for pos in ["G", "F", "C"]} for t in team_db}
    for pos in ["G", "F", "C"]:
        for stat in ["PTS", "REB", "AST"]:
            all_vals = [v for t in team_db for v in opp_pos_allowed_logs[t][pos][stat]]
            league_pos_avg = float(np.mean(all_vals)) if all_vals else 1.0
            pos_avgs[pos][stat] = max(1.0, league_pos_avg)
            for t in team_db:
                vals = opp_pos_allowed_logs[t][pos][stat]
                raw_mean = float(np.mean(vals)) if len(vals) >= 2 else league_pos_avg
                team_pos_vals[t][pos][stat] = 0.65 * raw_mean + 0.35 * league_pos_avg

    pos_ranks = {t: {pos: {} for pos in ["G", "F", "C"]} for t in team_db}
    pos_def_mults = {t: {pos: {} for pos in ["G", "F", "C"]} for t in team_db}
    for pos in ["G", "F", "C"]:
        for stat in ["PTS", "REB", "AST"]:
            sorted_t = sorted(team_db.keys(), key=lambda x: team_pos_vals[x][pos][stat])
            for t in team_db:
                pos_ranks[t][pos][stat] = sorted_t.index(t) + 1
                pos_def_mults[t][pos][stat] = round(team_pos_vals[t][pos][stat] / pos_avgs[pos][stat], 3)

    save_json(LIVE_STATS_CACHE_FILE, {
        "date": today_str, "schema_version": CACHE_SCHEMA_VERSION,
        "team_db": team_db, "player_db": player_db, "opp_ranks": opp_ranks,
        "pos_ranks": pos_ranks, "pos_def_mults": pos_def_mults,
        "fatigue_map": fatigue_map, "traded_starter_cooldown": traded_starter_cooldown
    })
    print(f"✅ Synced {len(fetched_summaries)} season games & {len(player_db)} players!")
    if traded_starter_cooldown:
        cool_str = ", ".join(f"{get_abbr(t)}: {', '.join(rs)}" for t, rs in traded_starter_cooldown.items())
        print(f"🚫 1Q Trade Cooldown Active (<{TRADE_COOLDOWN_GAMES}g): [{cool_str}]")
    return team_db, player_db, opp_ranks, pos_ranks, pos_def_mults, fatigue_map, traded_starter_cooldown

def fetch_injured_players():
    prop_excluded, confirmed_out, questionable_gtd, rested_players_info = set(), set(), set(), {}
    rest_pattern = re.compile(r"\b(rest|resting|rested|load management|injury management|injury maintenance)\b", re.IGNORECASE)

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
                str(status_str or ""), str(details.get("type", "")), str(details.get("detail", "")),
                str(inj_obj.get("shortComment", "")), str(inj_obj.get("longComment", "")), str(inj_obj.get("description", ""))
            ])
            if rest_pattern.search(blob):
                prev = rested_players_info.get(norm_p, {})
                rested_players_info[norm_p] = {
                    "name": p_name,
                    "status": "Out" if (clean_status == "Out" or prev.get("status") == "Out") else clean_status,
                    "team": normalize_team_name(team_name) if team_name else prev.get("team", "")
                }

    try:
        res = requests.get("https://site.api.espn.com/apis/site/v2/sports/basketball/nba/injuries", timeout=10).json()
        for team_entry in res.get("injuries", []):
            t_disp = team_entry.get("displayName", "")
            for inj in team_entry.get("injuries", []):
                classify_injury(inj.get("athlete", {}).get("displayName"), inj.get("status", ""), t_disp, inj)
    except:
        pass
    try:
        res = requests.get("https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard", timeout=10).json()
        for event in res.get("events", []):
            for team in event["competitions"][0]["competitors"]:
                t_disp = team.get("team", {}).get("displayName", "")
                for inj in team.get("injuries", []):
                    classify_injury(inj.get("athlete", {}).get("displayName"), inj.get("status", ""), t_disp, inj)
    except:
        pass
    return prop_excluded, confirmed_out, questionable_gtd, rested_players_info

def build_rested_stars_by_team(rested_players_info, player_db):
    rested_stars = {}
    for norm_p, r_info in (rested_players_info or {}).items():
        p_data = player_db.get(norm_p, {})
        szn_pts = float(p_data.get("SZN_PTS", p_data.get("PTS", 0.0)))
        szn_pra = float(p_data.get("SZN_PRA", p_data.get("PRA", 0.0)))
        szn_ast = float(p_data.get("SZN_AST", p_data.get("AST", 0.0)))
        szn_reb = float(p_data.get("SZN_REB", p_data.get("REB", 0.0)))
        szn_min = float(p_data.get("SZN_MIN", 0.0))
        if not (szn_pts >= STAR_REST_MIN_PTS or szn_pra >= STAR_REST_MIN_PRA or (szn_min >= 28.0 and (szn_ast >= 7.0 or szn_reb >= 10.0))):
            continue
        t_name = normalize_team_name(r_info.get("team") or p_data.get("TEAM", ""))
        if t_name:
            rested_stars.setdefault(t_name, []).append({
                "name": r_info.get("name") or p_data.get("NAME") or norm_p.title(),
                "status": r_info.get("status", "Out"), "ab": get_abbr(t_name)
            })
    return rested_stars

def format_game_rest_note(home, away, rested_stars_by_team, inline=False):
    items = [f"{s['name']} ({s['ab']} - {s['status']})" for t in [away, home] for s in rested_stars_by_team.get(t, [])]
    if not items:
        return ""
    joined = ", ".join(items)
    return f"  •  💤 **Rest:** {joined}" if inline else f"\n💤 **Star Rested:** {joined}"

def format_non_starter_warning(p_info, p_team, inline=False):
    if not p_info.get("NOT_NORMAL_STARTER", False):
        return ""
    starts, games = int(p_info.get("TEAM_L10_STARTS", 0)), int(p_info.get("TEAM_L10_GAMES", 0))
    if games <= 0:
        return ""
    t_ab = get_abbr(p_team)
    return f"  •  ⚠️ **Not Reg. Starter** *({starts}/{games} {t_ab} L{games})*" if inline else f"\n⚠️ **Not Regular Starter:** Started {starts}/{games} of {t_ab}'s L{games} games"

def calc_team_injury_deduction(team_name, player_db, confirmed_out, questionable_gtd):
    penalty, gtd_star_count = 0.0, 0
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
    if not team_name:
        return 1.0, 0.0, 0.0
    missing_pts, missing_ast, missing_reb, missing_team_mins, missing_pos_mins = 0.0, 0.0, 0.0, 0.0, 0.0
    for other_p, p_data in player_db.items():
        if other_p == norm_p or p_data.get("TEAM") != team_name or p_data.get("LAST_10D_GAMES", 0) < 1:
            continue
        weight = 1.0 if other_p in confirmed_out else (0.55 if other_p in questionable_gtd else 0.0)
        if weight <= 0.0:
            continue
        pts, ast, reb = p_data.get("SZN_PTS", p_data.get("PTS", 0.0)), p_data.get("SZN_AST", p_data.get("AST", 0.0)), p_data.get("SZN_REB", p_data.get("REB", 0.0))
        mins, other_pos = p_data.get("SZN_MIN", 20.0), p_data.get("POS", "G")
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

def get_matchup_dot(opp_rank, pick_dir):
    if pick_dir == "Over":
        return "🟢" if opp_rank >= 21 else ("🔴" if opp_rank <= 10 else "🟡")
    return "🟢" if opp_rank <= 10 else ("🔴" if opp_rank >= 21 else "🟡")

def _discord_request_with_retry(method, url, payload):
    """Handles Discord HTTP 429 rate-limit backoff cleanly during high-volume Lab slates."""
    for _ in range(3):
        try:
            res = requests.request(method, url, json=payload, timeout=10)
            if res.status_code == 429:
                wait_sec = 1.5
                try:
                    wait_sec = float(res.json().get("retry_after", 1.5)) + 0.25
                except:
                    pass
                time.sleep(min(wait_sec, 10.0))
                continue
            return res
        except Exception as e:
            print(f"⚠️ Discord {method} exception: {e}")
            time.sleep(1.0)
    return None

def post_alert_to_discord(base_text, prefix="⏳ ", channel="live"):
    """Routes alerts to LIVE_WEBHOOKS ('live') or LAB_WEBHOOKS ('lab') with rate-limit pacing."""
    targets = LAB_WEBHOOKS if channel == "lab" else LIVE_WEBHOOKS
    if not targets:
        if channel == "live":
            print("⚠️ Error: No Live DISCORD_WEBHOOK_URL secrets set!")
        return {}
    msg_ids = {}
    for slot, webhook_url in targets.items():
        res = _discord_request_with_retry("POST", f"{webhook_url}?wait=true", {"content": f"{prefix}{base_text}"})
        if res is not None and res.status_code in [200, 204]:
            data = res.json() if res.content else {}
            if data.get("id"):
                msg_ids[slot] = data["id"]
        elif res is not None:
            print(f"⚠️ Discord post error ({slot}, HTTP {res.status_code}): {res.text[:150]}")
        time.sleep(0.35)
    return msg_ids

def patch_discord_messages(bet, new_content):
    """
    Patches every Discord copy of a tracked bet (live or lab).
    V17.8: If all target messages return permanent HTTP 404 (or belong to a removed webhook slot),
    returns True so the bet still settles locally in JSON and never blocks Daily/Weekly Recaps.
    """
    if not ALL_WEBHOOKS:
        return False
    target_msgs = bet.get("message_ids")
    if not target_msgs and bet.get("message_id"):
        target_msgs = {"primary": bet["message_id"]}
    if not target_msgs:
        return True

    attempted = 0
    not_found = 0
    any_patched = False

    for slot, m_id in target_msgs.items():
        webhook_url = ALL_WEBHOOKS.get(slot)
        if not webhook_url or not m_id:
            continue
        attempted += 1
        res = _discord_request_with_retry("PATCH", f"{webhook_url}/messages/{m_id}", {"content": new_content})
        if res is not None and res.status_code == 200:
            any_patched = True
        elif res is not None and res.status_code == 404:
            not_found += 1
            print(f"⚠️ Discord message not found ({slot}, HTTP 404) — settling {bet.get('bet_key')} locally so recaps aren't blocked.")
        elif res is not None:
            print(f"⚠️ Discord grade patch error ({slot}, HTTP {res.status_code})")
        time.sleep(0.25)

    if any_patched:
        return True
    if attempted == 0:
        print(f"⚠️ Webhook slot no longer configured — settling {bet.get('bet_key')} locally.")
        return True
    if not_found == attempted:
        return True
    return False

def render_builder_text(bet):
    b_num = bet.get("builder_num", 1)
    p_type = bet.get("parlay_type", "Cross-Game")
    legs = bet.get("legs", [])
    book_lbl = BOOK_LABELS.get(bet.get("book", "fanduel"), "FD")
    juice = int(bet.get("juice", -110))
    lines = [f"**🧩 NBA BUILDER #{b_num} — {p_type} ({len(legs)} Legs)** `({juice:+d} • {book_lbl})`"]
    for leg in legs:
        st = leg.get("status", "PENDING")
        l_icon = "✅" if st == "WIN" else ("❌" if st == "LOSS" else ("➖" if st == "PUSH" else "▫️"))
        act_str = ""
        if st != "PENDING" and leg.get("actual") is not None:
            act_str = " *(DNP - Void)*" if leg["actual"] == "DNP" else f" *(Act: {format_stat_val(leg['actual'])})*"
        szn_str = f" • Szn: {leg['szn_hits']}/{leg['szn_n']} ({(leg['szn_hits']/float(leg['szn_n']))*100.0:.0f}%)" if leg.get("szn_n") else ""
        bb_str = f"  •  🔄 **Bounce-Back** *(Last: {format_stat_val(leg['last_val'])})*" if (leg.get("missed_last") and leg.get("last_val") is not None) else ""
        lines.append(
            f"{l_icon} **{leg['player']} — {leg['pick_dir']} {leg['line']} {leg['stat']}** `({int(leg['juice']):+d})`{act_str}\n"
            f"   🎯 **{leg['hits']}/10{szn_str}** *(Avg: {leg['fg_avg']:.1f})*{bb_str}  •  🟢 vs {leg['opp_ab']} Def: **#{leg['opp_def_rk']}** *({leg['pos']}: #{leg['emp_pos_rk']})*  •  🏀 {leg['matchup']} *({leg['time_short']})*{leg.get('starter_warn_inline', '')}{leg.get('rest_inline', '')}"
        )
    lines.append(DIVIDER)
    return "\n".join(lines)

def select_best_builder_combo(legs_pool, used_players):
    avail = [lg for lg in legs_pool if lg["norm_p"] not in used_players]
    if len(avail) < BUILDER_MIN_LEGS:
        return None
    ranked_pool = sorted(
        avail,
        key=lambda x: (x["hits"], x["matchup_strength"], 1 if x.get("missed_last") else 0, x["cushion_ratio"], x["juice"]),
        reverse=True
    )[:20]
    min_dec = american_to_decimal(BUILDER_MIN_PARLAY_ODDS) - 0.001
    max_dec = american_to_decimal(BUILDER_MAX_PARLAY_ODDS) + 0.01
    best_score, best_result = -1e9, None
    for k in range(BUILDER_MIN_LEGS, min(BUILDER_MAX_LEGS, len(ranked_pool)) + 1):
        for combo in combinations(ranked_pool, k):
            if len({(lg["player_team"], lg["stat"], lg["pick_dir"]) for lg in combo}) < k:
                continue
            comb_dec = 1.0
            for lg in combo:
                comb_dec *= american_to_decimal(lg["juice"])
            if comb_dec < min_dec or comb_dec > max_dec:
                continue
            unique_games = len({lg["match_key"] for lg in combo})
            parlay_type, corr_bonus = ("Cross-Game", 3.0) if unique_games == k else (("SGP", 0.0) if unique_games == 1 else ("SGP+", 1.5))
            score = (
                float(np.mean([lg["hits"] for lg in combo])) * 5.0 + corr_bonus
                + float(np.mean([lg["matchup_strength"] for lg in combo])) * 0.15
                + min(float(np.mean([lg["cushion_ratio"] for lg in combo])), 1.0) * 1.2
                + sum(0.35 for lg in combo if lg.get("missed_last"))
                - (k - 2) * 0.45 - abs(comb_dec - 2.15) * 0.65
            )
            if score > best_score:
                best_score, best_result = score, (combo, comb_dec, parlay_type)
    return best_result

def scan_daily_builder_parlays():
    global _LAST_BUILDER_SWEEP_TS
    if not SCAN_BUILDER_PARLAYS or not LIVE_WEBHOOKS:
        return
    central_tz = pytz.timezone("America/Chicago")
    now_utc = datetime.now(timezone.utc)
    now_ct = now_utc.astimezone(central_tz)
    today_ct_str = now_ct.strftime("%Y-%m-%d")
    now_str = now_ct.strftime("%-I:%M %p CST")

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

    used_builder_players = {normalize_name(lg["player"]) for b in existing_builders_today for lg in b.get("legs", []) if lg.get("player")}

    res = requests.get("https://api.the-odds-api.com/v4/sports/basketball_nba/events", params={"apiKey": THE_ODDS_API_KEY}, timeout=10)
    if res.status_code != 200:
        print(f"⚠️ [{now_str}] Builder Events API Error ({res.status_code}): {res.text[:150]}")
        return

    today_events = []
    for g in res.json():
        dt_utc = datetime.fromisoformat(g["commence_time"].replace("Z", "+00:00"))
        if dt_utc > now_utc and dt_utc.astimezone(central_tz).strftime("%Y-%m-%d") == today_ct_str:
            today_events.append((g, dt_utc))
    if not today_events:
        return

    alt_stat_map = {"player_points_alternate": "PTS", "player_rebounds_alternate": "REB", "player_assists_alternate": "AST", "player_threes_alternate": "3PM"}
    best_legs_by_book = {bk: {} for bk in BUILDER_BOOK_PRIORITY}
    last_credits_rem = res.headers.get("x-requests-remaining")
    games_swept = 0

    for g, dt_utc in today_events[:MAX_DEEP_SCAN_GAMES_PER_RUN]:
        event_id = g["id"]
        home, away = normalize_team_name(g["home_team"]), normalize_team_name(g["away_team"])
        h_ab, a_ab = get_abbr(home), get_abbr(away)
        time_short = dt_utc.astimezone(central_tz).strftime("%-I:%M%p").lower()
        match_key = f"{today_ct_str}_{away}_vs_{home}"
        rest_inline = format_game_rest_note(home, away, rested_stars_by_team, inline=True)
        h_ranks = opp_ranks.get(home, {"PTS": 15, "REB": 15, "AST": 15, "3PM": 15, "PRA": 15})
        a_ranks = opp_ranks.get(away, {"PTS": 15, "REB": 15, "AST": 15, "3PM": 15, "PRA": 15})

        ev_res = requests.get(
            f"https://api.the-odds-api.com/v4/sports/basketball_nba/events/{event_id}/odds",
            params={"apiKey": THE_ODDS_API_KEY, "markets": BUILDER_MARKETS_LIST, "bookmakers": ",".join(BUILDER_BOOK_PRIORITY), "oddsFormat": "american"},
            timeout=10
        )
        if ev_res.headers.get("x-requests-remaining") is not None:
            last_credits_rem = ev_res.headers.get("x-requests-remaining")
        if ev_res.status_code != 200:
            continue
        games_swept += 1

        for b in ev_res.json().get("bookmakers", []):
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
                    p_name, side = o.get("description", ""), o.get("name", "")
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
                    hits = sum(1 for v in fg_logs if (v > line if side == "Over" else v < line))
                    szn_hits = sum(1 for v in fg_szn_logs if (v > line if side == "Over" else v < line))
                    szn_n = len(fg_szn_logs)
                    if hits < BUILDER_MIN_L10_HITS or szn_n == 0 or (szn_hits / float(szn_n)) < MIN_SEASON_HIT_RATE:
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
                    opp_team_name, opp_r, opp_ab_str = (away, a_ranks, a_ab) if p_team == home else (home, h_ranks, h_ab)
                    opp_def_rk = opp_r[stat_code]
                    emp_pos_rk = pos_ranks.get(opp_team_name, {}).get(p_pos, {}).get(dvp_stat_key, opp_def_rk)
                    blended_def_rk = int(round(0.50 * opp_def_rk + 0.50 * emp_pos_rk))
                    if get_matchup_dot(blended_def_rk, side) != "🟢":
                        continue
                    if (side == "Over" and emp_pos_rk < 16) or (side == "Under" and emp_pos_rk > 15):
                        continue

                    last_val = fg_logs[-1]
                    missed_last = (last_val <= line) if side == "Over" else (last_val >= line)
                    cushion = (fg_avg - line) if side == "Over" else (line - fg_avg)
                    leg_obj = {
                        "player": p_name, "norm_p": norm_p, "player_team": p_team, "pos": p_pos,
                        "home": home, "away": away, "match_key": match_key, "matchup": f"{a_ab}@{h_ab}",
                        "time_short": time_short, "date_str": today_ct_str, "stat": stat_code,
                        "pick_dir": side, "line": line, "juice": juice, "hits": hits,
                        "szn_hits": szn_hits, "szn_n": szn_n, "fg_avg": round(fg_avg, 1),
                        "missed_last": bool(missed_last), "last_val": last_val,
                        "not_normal_starter": bool(p_info.get("NOT_NORMAL_STARTER", False)),
                        "team_l10_starts": int(p_info.get("TEAM_L10_STARTS", 0)),
                        "team_l10_games": int(p_info.get("TEAM_L10_GAMES", 0)),
                        "starter_warn_inline": format_non_starter_warning(p_info, p_team, inline=True),
                        "rest_inline": rest_inline, "opp_ab": opp_ab_str,
                        "opp_def_rk": opp_def_rk, "emp_pos_rk": emp_pos_rk,
                        "matchup_strength": blended_def_rk if side == "Over" else (31 - blended_def_rk),
                        "cushion_ratio": round(cushion / max(1.0, abs(line)), 3),
                        "status": "PENDING", "actual": None
                    }
                    prev = best_legs_by_book[b_key].get(norm_p)
                    cand_rank = (hits, juice, 1 if missed_last else 0, leg_obj["cushion_ratio"])
                    prev_rank = (prev["hits"], prev["juice"], 1 if prev.get("missed_last") else 0, prev["cushion_ratio"]) if prev else None
                    if prev is None or cand_rank > prev_rank:
                        best_legs_by_book[b_key][norm_p] = leg_obj

    builders_posted_now = 0
    next_builder_num = len(existing_builders_today) + 1
    while (len(existing_builders_today) + builders_posted_now) < MAX_BUILDERS_PER_DAY:
        chosen = None
        for b_key in BUILDER_BOOK_PRIORITY:
            res_combo = select_best_builder_combo(list(best_legs_by_book[b_key].values()), used_builder_players)
            if res_combo is not None:
                chosen = (b_key, *res_combo)
                break
        if chosen is None:
            break
        chosen_book, chosen_combo, chosen_dec, chosen_type = chosen
        payload = {
            "bet_key": f"{today_ct_str}_BUILDER_{next_builder_num}",
            "channel": "live", "date_str": today_ct_str, "market": "BUILDER_PARLAY",
            "builder_num": next_builder_num, "parlay_type": chosen_type, "book": chosen_book,
            "juice": decimal_to_american(chosen_dec), "units": FLAT_BET_UNITS,
            "legs": list(chosen_combo), "status": "PENDING"
        }
        payload["base_text"] = render_builder_text(payload)
        msg_ids = post_alert_to_discord(payload["base_text"], channel="live")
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
    print(f"🧩 [{now_str}] V17.8 Builder Sweep ({today_ct_str}): Swept {games_swept}g | Legs [{book_counts}] | Posted {builders_posted_now} ({len(existing_builders_today)+builders_posted_now}/{MAX_BUILDERS_PER_DAY}) | Credits: {last_credits_rem}")

def _empty_q1_audit():
    return {
        k: {"raw": 0, "no_start": 0, "trade_cool": 0, "low_logs": 0, "lt_l10": 0, "lt_l5": 0, "lt_szn": 0, "juice": 0, "matchup": 0, "cons_inj": 0, "posted": 0}
        for k in ["PTS", "REB", "AST"]
    }

def _merge_q1_audit(dst, src):
    for stat_k in ["PTS", "REB", "AST"]:
        for field, val in src[stat_k].items():
            dst[stat_k][field] += val

def _eval_q1_board_for_channel(
    channel_name, q1_board, all_ev_books, player_db, prop_excluded, confirmed_out, questionable_gtd,
    traded_starter_cooldown, posted_players_set, already_posted, today_ct_str, match_key,
    home, away, h_ab, a_ab, h_ranks, a_ranks, pos_ranks, time_short, rest_line,
    min_l10_hits, min_l5_hits, min_szn_rate, max_juice, require_green
):
    """Evaluates 1Q starter props for either 'live' or 'lab' using the exact same odds board (0 extra credits)."""
    q1_stat_map = {"player_points_q1": "PTS", "player_rebounds_q1": "REB", "player_assists_q1": "AST"}
    filter_stats = _empty_q1_audit()
    player_candidates = {}
    is_lab = (channel_name == "lab")

    for (m_key, norm_p), entry in q1_board.items():
        stat_code = q1_stat_map[m_key]
        p_name = entry["name"]
        filter_stats[stat_code]["raw"] += 1

        if norm_p in prop_excluded or norm_p not in player_db or (today_ct_str, norm_p) in posted_players_set:
            continue
        p_info = player_db[norm_p]
        if not p_info.get("IS_STARTER", False):
            filter_stats[stat_code]["no_start"] += 1
            continue
        p_team = normalize_team_name(p_info.get("TEAM", ""))
        if p_team not in [home, away]:
            continue
        if p_team in traded_starter_cooldown:
            filter_stats[stat_code]["trade_cool"] += 1
            continue

        bet_key = f"{match_key}_{norm_p}_Q1_{stat_code}" + ("_LAB" if is_lab else "")
        if bet_key in already_posted:
            continue

        q1_szn_logs = p_info.get(f"Q1_{stat_code}_SZN") or p_info.get(f"Q1_{stat_code}_L10", [])
        q1_logs = q1_szn_logs[-10:]
        if len(q1_logs) < min_l10_hits:
            filter_stats[stat_code]["low_logs"] += 1
            continue
        q1_l5 = q1_logs[-5:]
        szn_n = len(q1_szn_logs)

        p_pos = p_info.get("POS", "G")
        usage_boost_mult, missing_team_impact, missing_team_mins = calc_teammate_usage_boost(
            norm_p, p_team, p_pos, stat_code, player_db, confirmed_out, questionable_gtd
        )
        opp_team_name, opp_r, opp_ab_str = (away, a_ranks, a_ab) if p_team == home else (home, h_ranks, h_ab)
        opp_def_rk = opp_r[stat_code]
        emp_pos_rk = pos_ranks.get(opp_team_name, {}).get(p_pos, {}).get(stat_code, opp_def_rk)
        blended_def_rk = int(round(0.50 * opp_def_rk + 0.50 * emp_pos_rk))

        qualifying = []
        saw_l10 = saw_l5 = saw_szn = saw_juice = saw_matchup = False

        for (b_key, line), sides in entry["offers"].items():
            for side_name in ("Over", "Under"):
                if side_name not in sides:
                    continue
                is_over = (side_name == "Over")
                hits = sum(1 for v in q1_logs if (v > line if is_over else v < line))
                l5_hits = sum(1 for v in q1_l5 if (v > line if is_over else v < line))
                szn_hits = sum(1 for v in q1_szn_logs if (v > line if is_over else v < line))
                juice = sides[side_name]

                if hits < min_l10_hits:
                    continue
                saw_l10 = True
                if min_l5_hits is not None and l5_hits < min_l5_hits:
                    continue
                saw_l5 = True
                if szn_n <= 0 or (szn_hits / float(szn_n)) < min_szn_rate:
                    continue
                saw_szn = True
                if juice < max_juice:
                    continue
                saw_juice = True
                if not is_over and (usage_boost_mult >= 1.03 or missing_team_mins >= 22.0 or missing_team_impact >= 25.0):
                    continue
                dot = get_matchup_dot(blended_def_rk, side_name)
                if require_green and dot != "🟢":
                    continue
                saw_matchup = True
                comp_books = [bk for bk in all_ev_books if bk.get("key") != b_key]
                mkt_cons, _ = get_devigged_total_or_prop_consensus(comp_books, m_key, side_name, line, p_name)
                if mkt_cons is not None and ((is_over and (mkt_cons - line) <= -1.0) or ((not is_over) and (mkt_cons - line) >= 1.0)):
                    continue
                is_fd = 1 if b_key == "fanduel" else 0
                szn_rate_val = szn_hits / float(szn_n)
                qualifying.append((is_fd, szn_rate_val, hits, l5_hits, juice, b_key, line, side_name, dot, szn_hits))

        if not qualifying:
            if not saw_l10:
                filter_stats[stat_code]["lt_l10"] += 1
            elif not saw_l5:
                filter_stats[stat_code]["lt_l5"] += 1
            elif not saw_szn:
                filter_stats[stat_code]["lt_szn"] += 1
            elif not saw_juice:
                filter_stats[stat_code]["juice"] += 1
            elif not saw_matchup:
                filter_stats[stat_code]["matchup"] += 1
            else:
                filter_stats[stat_code]["cons_inj"] += 1
            continue

        _, szn_rate, hits, l5_hits, juice, best_book, line, pick_dir, dot, szn_hits = max(
            qualifying, key=lambda x: (x[0], x[1], x[2], x[3], x[4])
        )
        n_games = len(q1_logs)
        hit_rate = hits / float(n_games)
        q1_avg = float(np.mean(q1_logs))
        last_q1_val = q1_logs[-1]
        missed_last = (last_q1_val <= line) if pick_dir == "Over" else (last_q1_val >= line)
        bb_tag = f"  •  🔄 **Bounce-Back** *(Last: {format_stat_val(last_q1_val)})*" if missed_last else ""
        starter_warn_line = format_non_starter_warning(p_info, p_team, inline=False)
        usage_tag = " ⚡+Usage" if (usage_boost_mult >= 1.03 and pick_dir == "Over") else ""
        book_tag = "" if best_book == "fanduel" else f" • {BOOK_LABELS.get(best_book, best_book.upper())}"
        lab_prefix = "🧪 **[LAB]** " if is_lab else ""

        base_text = (
            f"{lab_prefix}**{p_name} — 1Q {pick_dir} {line} {stat_code}** `({juice:+d}{book_tag})`\n"
            f"🎯 **L{n_games}: {hits}/{n_games} ({hit_rate*100:.0f}%) • L5: {l5_hits}/5 • Szn: {szn_hits}/{szn_n} ({szn_rate*100:.0f}%)**  •  📊 1Q Avg: **{q1_avg:.1f}**{bb_tag}\n"
            f"{dot} vs {opp_ab_str} Def: **#{opp_def_rk}** *({p_pos}: #{emp_pos_rk})*{usage_tag}  •  🏀 {a_ab}@{h_ab} *({time_short})*{starter_warn_line}{rest_line}\n"
            f"{DIVIDER}"
        )
        payload = {
            "bet_key": bet_key, "channel": channel_name, "away": away, "home": home,
            "market": "PLAYER_PROP_Q1", "player": p_name, "player_team": p_team,
            "stat": stat_code, "line": line, "pick_dir": pick_dir,
            "l5_hits": l5_hits, "szn_hits": szn_hits, "szn_n": szn_n,
            "missed_last": bool(missed_last), "last_val": last_q1_val,
            "not_normal_starter": bool(p_info.get("NOT_NORMAL_STARTER", False)),
            "team_l10_starts": int(p_info.get("TEAM_L10_STARTS", 0)),
            "team_l10_games": int(p_info.get("TEAM_L10_GAMES", 0)),
            "juice": juice, "units": FLAT_BET_UNITS, "dot": dot,
            "book": best_book, "base_text": base_text, "status": "PENDING"
        }
        player_candidates.setdefault(norm_p, []).append((szn_rate, hit_rate, l5_hits, hits, juice, stat_code, base_text, payload))

    posted_list = []
    for norm_p, cand_list in player_candidates.items():
        _, _, _, _, _, best_stat, best_text, best_payload = max(cand_list, key=lambda x: (x[0], x[1], x[2], x[3], x[4]))
        msg_ids = post_alert_to_discord(best_text, channel=channel_name)
        if msg_ids:
            best_payload["message_id"] = msg_ids.get("primary") or msg_ids.get("lab")
            best_payload["message_ids"] = msg_ids
            posted_list.append(best_payload)
            already_posted.add(best_payload["bet_key"])
            posted_players_set.add((today_ct_str, norm_p))
            filter_stats[best_stat]["posted"] += 1
    return posted_list, filter_stats

def scan_all_fanduel_markets():
    # 1. Full-Slate Builder Sweep (Live channel only, unchanged)
    scan_daily_builder_parlays()

    central_tz = pytz.timezone("America/Chicago")
    now_utc = datetime.now(timezone.utc)
    now_ct = now_utc.astimezone(central_tz)
    now_str = now_ct.strftime("%-I:%M %p CST")
    today_ct_str = now_ct.strftime("%Y-%m-%d")

    # 2. Free ESPN check for 1Q Props & 1Q/1H Totals (wakes inside 95m; Odds API scans up to 105m)
    if not has_game_in_pre_tip_window():
        print(f"⏸️ [{now_str}] No games within {ESPN_PRE_TIP_TRIGGER_MINUTES}-min pre-tip trigger — skipping 1Q/1H Odds API call (0 credits used).")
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

    posted_live_players_today, posted_lab_players_today = set(), set()
    for b in tracked_bets:
        if not b.get("bet_key", "").startswith(today_ct_str):
            continue
        if b.get("market") in ["PLAYER_PROP", "PLAYER_PROP_Q1"] and b.get("player"):
            norm_b_p = normalize_name(b["player"])
            if b.get("channel") == "lab":
                posted_lab_players_today.add((today_ct_str, norm_b_p))
            else:
                posted_live_players_today.add((today_ct_str, norm_b_p))

    res = requests.get("https://api.the-odds-api.com/v4/sports/basketball_nba/events", params={"apiKey": THE_ODDS_API_KEY}, timeout=10)
    last_credits_rem = res.headers.get("x-requests-remaining")
    if res.status_code != 200:
        print(f"⚠️ [{now_str}] Odds API Error ({res.status_code}): {res.text[:200]}")
        return

    events = res.json()
    deep_scans_done = 0
    games_in_window = 0
    live_posted_tot, lab_posted_tot = 0, 0
    q1_offers_by_book = {"PTS": {}, "REB": {}, "AST": {}}
    live_audit_tot = _empty_q1_audit()
    lab_audit_tot = _empty_q1_audit()
    q1_stat_map = {"player_points_q1": "PTS", "player_rebounds_q1": "REB", "player_assists_q1": "AST"}

    for g in events:
        dt_utc = datetime.fromisoformat(g["commence_time"].replace("Z", "+00:00"))
        mins_until_tip = (dt_utc - now_utc).total_seconds() / 60.0
        if mins_until_tip <= 0 or mins_until_tip > PRE_TIP_SCAN_WINDOW_MINUTES:
            continue
        date_str = dt_utc.astimezone(central_tz).strftime("%Y-%m-%d")
        if date_str != today_ct_str:
            continue

        games_in_window += 1
        event_id = g["id"]
        home, away = normalize_team_name(g["home_team"]), normalize_team_name(g["away_team"])
        h_ab, a_ab = get_abbr(home), get_abbr(away)
        time_short = dt_utc.astimezone(central_tz).strftime("%-I:%M%p").lower()
        match_key = f"{date_str}_{away}_vs_{home}"
        rest_line = format_game_rest_note(home, away, rested_stars_by_team, inline=False)

        has_posted_game_total = any(f"{match_key}_{sfx}" in already_posted for sfx in ["FG_TOTAL", "totals_h1", "totals_q1"])
        game_total_candidates = []

        default_team_row = {
            "off": avg_off, "def": avg_off, "l10_off": avg_off, "l10_def": avg_off,
            "home_off": avg_off, "home_def": avg_off, "away_off": avg_off, "away_def": avg_off,
            "pace": avg_pace, "opp_reb": avg_opp_reb, "opp_ast": avg_opp_ast,
            "q1_off": avg_q1_off, "q1_def": avg_q1_off, "h1_off": avg_h1_off, "h1_def": avg_h1_off
        }
        h_stats, a_stats = stats_db.get(home, default_team_row), stats_db.get(away, default_team_row)
        h_ranks = opp_ranks.get(home, {"PTS": 15, "REB": 15, "AST": 15, "3PM": 15, "PRA": 15})
        a_ranks = opp_ranks.get(away, {"PTS": 15, "REB": 15, "AST": 15, "3PM": 15, "PRA": 15})

        exp_pace = (h_stats["pace"] * a_stats["pace"]) / avg_pace
        pace_scaler = exp_pace / ((h_stats["pace"] + a_stats["pace"]) / 2.0)

        h_inj_pen, h_gtd_stars = calc_team_injury_deduction(home, player_db, confirmed_out, questionable_gtd)
        a_inj_pen, a_gtd_stars = calc_team_injury_deduction(away, player_db, confirmed_out, questionable_gtd)
        h_fat_pen = calc_team_fatigue_penalty(home, True, fatigue_map)
        a_fat_pen = calc_team_fatigue_penalty(away, False, fatigue_map)
        hca_val = get_team_hca(home)

        if (SCAN_HALVES_QUARTERS or SCAN_Q1_PLAYER_PROPS or SCAN_LAB_Q1_PROPS) and (deep_scans_done < MAX_DEEP_SCAN_GAMES_PER_RUN):
            extra_markets = []
            if SCAN_HALVES_QUARTERS:
                extra_markets.extend(["totals_h1", "spreads_h1", "totals_q1", "spreads_q1"])
            if SCAN_Q1_PLAYER_PROPS or (SCAN_LAB_Q1_PROPS and LAB_WEBHOOKS):
                extra_markets.extend(["player_points_q1", "player_rebounds_q1", "player_assists_q1"])

            ev_res = requests.get(
                f"https://api.the-odds-api.com/v4/sports/basketball_nba/events/{event_id}/odds",
                params={"apiKey": THE_ODDS_API_KEY, "markets": ",".join(extra_markets), "bookmakers": BOOKMAKERS_LIST, "oddsFormat": "american"},
                timeout=10
            )
            if ev_res.headers.get("x-requests-remaining") is not None:
                last_credits_rem = ev_res.headers.get("x-requests-remaining")
            if ev_res.status_code != 200:
                continue

            deep_scans_done += 1
            all_ev_books = ev_res.json().get("bookmakers", [])
            fd_ev_markets, other_ev_books = extract_fanduel_and_consensus(all_ev_books)

            q1_h_pts = (((h_stats["q1_off"] + a_stats["q1_def"]) / 2.0) * pace_scaler) - (h_inj_pen * 0.22)
            q1_a_pts = (((a_stats["q1_off"] + h_stats["q1_def"]) / 2.0) * pace_scaler) - (a_inj_pen * 0.22)
            h1_h_pts = (((h_stats["h1_off"] + a_stats["h1_def"]) / 2.0) * pace_scaler) - (h_inj_pen * 0.46) - (h_fat_pen * 0.35)
            h1_a_pts = (((a_stats["h1_off"] + h_stats["h1_def"]) / 2.0) * pace_scaler) - (a_inj_pen * 0.46) - (a_fat_pen * 0.35)
            true_q1_net_diff = (((h_stats["q1_off"] - h_stats["q1_def"]) - (a_stats["q1_off"] - a_stats["q1_def"])) * pace_scaler) - ((h_inj_pen - a_inj_pen) * 0.22)
            true_h1_net_diff = (((h_stats["h1_off"] - h_stats["h1_def"]) - (a_stats["h1_off"] - a_stats["h1_def"])) * pace_scaler) - ((h_inj_pen - a_inj_pen) * 0.46) - ((h_fat_pen - a_fat_pen) * 0.35)
            reg_q1_tot = PERIOD_TOTAL_SHRINKAGE * (q1_h_pts + q1_a_pts) + (1.0 - PERIOD_TOTAL_SHRINKAGE) * (avg_q1_off * 2.0)
            reg_h1_tot = PERIOD_TOTAL_SHRINKAGE * (h1_h_pts + h1_a_pts) + (1.0 - PERIOD_TOTAL_SHRINKAGE) * (avg_h1_off * 2.0)

            # --- B1. BUILD SHARED 1Q BOARD ONCE FOR BOTH LIVE & TESTING LAB ---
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
                        p_name, side_name = o.get("description", ""), o.get("name", "")
                        if not p_name or side_name not in ["Over", "Under"] or "point" not in o:
                            continue
                        norm_p = normalize_name(p_name)
                        entry = q1_board.setdefault((m_key, norm_p), {"name": p_name, "offers": {}})
                        entry["offers"].setdefault((b_key, float(o["point"])), {})[side_name] = int(o["price"])
                        q1_offers_by_book[stat_code][b_key] = q1_offers_by_book[stat_code].get(b_key, 0) + 1

            # Evaluate LIVE 1Q Props (Green-only, 7/10 + 4/5, 60% Szn, -135 cap)
            if SCAN_Q1_PLAYER_PROPS and LIVE_WEBHOOKS:
                live_new, live_stats = _eval_q1_board_for_channel(
                    "live", q1_board, all_ev_books, player_db, prop_excluded, confirmed_out, questionable_gtd,
                    traded_starter_cooldown, posted_live_players_today, already_posted, today_ct_str, match_key,
                    home, away, h_ab, a_ab, h_ranks, a_ranks, pos_ranks, time_short, rest_line,
                    MIN_Q1_L10_HITS, MIN_Q1_L5_HITS, MIN_SEASON_HIT_RATE, MAX_Q1_PROP_JUICE, True
                )
                tracked_bets.extend(live_new)
                live_posted_tot += len(live_new)
                _merge_q1_audit(live_audit_tot, live_stats)

            # Evaluate TESTING LAB 1Q Props (7/10, NO 4/5, 65% Szn, ALL matchup dots, -140 cap)
            if SCAN_LAB_Q1_PROPS and LAB_WEBHOOKS:
                lab_new, lab_stats = _eval_q1_board_for_channel(
                    "lab", q1_board, all_ev_books, player_db, prop_excluded, confirmed_out, questionable_gtd,
                    traded_starter_cooldown, posted_lab_players_today, already_posted, today_ct_str, match_key,
                    home, away, h_ab, a_ab, h_ranks, a_ranks, pos_ranks, time_short, rest_line,
                    LAB_MIN_Q1_L10_HITS, None, LAB_MIN_SEASON_HIT_RATE, LAB_MAX_Q1_PROP_JUICE, False
                )
                tracked_bets.extend(lab_new)
                lab_posted_tot += len(lab_new)
                _merge_q1_audit(lab_audit_tot, lab_stats)

            # --- B2. LIVE 1H/1Q TOTALS & SPREADS ---
            if SCAN_HALVES_QUARTERS and LIVE_WEBHOOKS:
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
                            if mkt_cons is not None and ((pick_dir == "Over" and (mkt_cons - line) <= -1.5) or (pick_dir == "Under" and (mkt_cons - line) >= 1.5)):
                                continue
                            if mkt_prob is not None and mkt_prob < 0.46:
                                continue
                            stat_win_prob = norm.cdf(abs(diff) / std_dev)
                            win_prob = (0.75 * stat_win_prob + 0.25 * mkt_prob) if mkt_prob is not None else stat_win_prob
                            edge = win_prob - american_to_implied_prob(juice)
                            if edge >= MIN_EDGE_PERIOD_TOTAL:
                                mkt_str = f" *(Mkt: {mkt_cons:.1f})*" if mkt_cons is not None else ""
                                base_text = (
                                    f"**{a_ab} @ {h_ab} — {period_label} {pick_dir} {line}** `({juice:+d})`\n"
                                    f"🔥 **+{edge*100.0:.1f}% EV**  •  📊 Proj: **{proj_period_tot:.1f}**{mkt_str}\n"
                                    f"⚡ Period Matchup Sync  •  🕒 {time_short}{rest_line}\n"
                                    f"{DIVIDER}"
                                )
                                payload = {
                                    "bet_key": bet_key, "channel": "live", "away": away, "home": home,
                                    "market": m_key.upper(), "line": line, "pick_dir": pick_dir,
                                    "juice": juice, "units": FLAT_BET_UNITS, "base_text": base_text, "status": "PENDING"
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
                            stat_p_margin = ((true_q1_net_diff if is_q1 else true_h1_net_diff) * SPREAD_SHRINKAGE) + (hca_val * (0.25 if is_q1 else 0.50))
                            mkt_p_home, _ = get_devigged_spread_consensus(other_ev_books, m_key, home, h_line)
                            p_margin = 0.75 * stat_p_margin + 0.25 * (-(mkt_p_home if mkt_p_home is not None else h_line))
                            sp_diff = p_margin - (-h_line)
                            if abs(sp_diff) > (2.5 if is_q1 else 3.8):
                                continue
                            pick_team = home if sp_diff >= 0 else away
                            if (h_gtd_stars if pick_team == home else a_gtd_stars) >= 2:
                                continue
                            pick_ab = get_abbr(pick_team)
                            pick_line = h_line if sp_diff >= 0 else float(away_o["point"])
                            juice = int(home_o["price"]) if sp_diff >= 0 else int(away_o["price"])
                            mkt_cons, mkt_prob = get_devigged_spread_consensus(other_ev_books, m_key, pick_team, pick_line)
                            if (mkt_cons is not None and (pick_line - mkt_cons) <= -1.5) or (mkt_prob is not None and mkt_prob < 0.46):
                                continue
                            stat_win_prob = norm.cdf(abs(sp_diff) / std_dev)
                            win_prob = (0.75 * stat_win_prob + 0.25 * mkt_prob) if mkt_prob is not None else stat_win_prob
                            edge = win_prob - american_to_implied_prob(juice)
                            if edge >= MIN_EDGE_TEAM_MARKETS:
                                fair_p = -p_margin if pick_team == home else p_margin
                                mkt_str = f" *(Mkt: {mkt_cons:+.1f})*" if mkt_cons is not None else ""
                                base_text = (
                                    f"**{pick_ab} {period_label} {pick_line:+.1f}** `({juice:+d})`  •  *{a_ab} @ {h_ab}*\n"
                                    f"🔥 **+{edge*100.0:.1f}% EV**  •  📊 Fair: **{pick_ab} {fair_p:+.1f}**{mkt_str}\n"
                                    f"⚡ {period_label} Matchup Sync  •  🕒 {time_short}{rest_line}\n"
                                    f"{DIVIDER}"
                                )
                                msg_ids = post_alert_to_discord(base_text, channel="live")
                                if msg_ids:
                                    tracked_bets.append({
                                        "bet_key": bet_key, "channel": "live", "message_id": msg_ids.get("primary"),
                                        "message_ids": msg_ids, "away": away, "home": home, "market": m_key.upper(),
                                        "pick_team": pick_team, "line": pick_line, "juice": juice,
                                        "units": FLAT_BET_UNITS, "base_text": base_text, "status": "PENDING"
                                    })
                                    already_posted.add(bet_key)

        if game_total_candidates and not has_posted_game_total:
            _, best_text, best_payload = max(game_total_candidates, key=lambda x: x[0])
            msg_ids = post_alert_to_discord(best_text, channel="live")
            if msg_ids:
                best_payload["message_id"] = msg_ids.get("primary")
                best_payload["message_ids"] = msg_ids
                tracked_bets.append(best_payload)
                already_posted.add(best_payload["bet_key"])

    print(
        f"📊 [{now_str}] V17.8 Pre-Tip ({PRE_TIP_SCAN_WINDOW_MINUTES}m) Sync for {today_ct_str}: "
        f"Scanned {games_in_window}g | Live 1Q Posted: {live_posted_tot} | Lab 1Q Posted: {lab_posted_tot} | "
        f"Webhooks: Live={len(LIVE_WEBHOOKS)}, Lab={len(LAB_WEBHOOKS)} | Credits: {last_credits_rem}"
    )
    if games_in_window > 0:
        if SCAN_Q1_PLAYER_PROPS and LIVE_WEBHOOKS:
            live_parts = []
            for sk in ["PTS", "REB", "AST"]:
                st = live_audit_tot[sk]
                live_parts.append(
                    f"{sk}:{st['raw']}->{st['posted']} "
                    f"(<7/10:{st['lt_l10']}, <4/5:{st['lt_l5']}, <60%Szn:{st['lt_szn']}, J:{st['juice']}, NonGrn:{st['matchup']})"
                )
            print(f"🎯 LIVE 1Q Audit — {' | '.join(live_parts)}")
        if SCAN_LAB_Q1_PROPS and LAB_WEBHOOKS:
            lab_szn_pct = int(round(LAB_MIN_SEASON_HIT_RATE * 100))
            for sk in ["PTS", "REB", "AST"]:
                books_str = ", ".join(f"{BOOK_LABELS.get(bk, bk)}:{cnt}" for bk, cnt in sorted(q1_offers_by_book[sk].items())) or "None"
                st = lab_audit_tot[sk]
                print(
                    f"🧪 LAB 1Q {sk} Audit — Books: [{books_str}] | "
                    f"Players:{st['raw']} -> Posted:{st['posted']} "
                    f"(NoStart:{st['no_start']}, TradeCool:{st['trade_cool']}, LowLogs:{st['low_logs']}, "
                    f"<7/10:{st['lt_l10']}, <{lab_szn_pct}%Szn:{st['lt_szn']}, "
                    f"Juice<{LAB_MAX_Q1_PROP_JUICE}:{st['juice']}, Cons/Inj:{st['cons_inj']})"
                )

    save_json(TRACKER_FILE, tracked_bets)

def _calc_subset_stats(bets):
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

def _format_lab_breakdowns(lab_bets):
    lines = []
    stat_parts = []
    for sk in ["PTS", "REB", "AST"]:
        sw, sl, _, s_net = _calc_subset_stats([b for b in lab_bets if b.get("stat") == sk])
        if (sw + sl) > 0:
            stat_parts.append(f"{sk} {_fmt_wl_net(sw, sl, s_net, show_pct=False)}")
    if stat_parts:
        lines.append(f"  ↳ By Stat: {' • '.join(stat_parts)}")

    side_parts = []
    for lbl, sk in [("Overs", "Over"), ("Unders", "Under")]:
        sw, sl, _, s_net = _calc_subset_stats([b for b in lab_bets if b.get("pick_dir") == sk])
        if (sw + sl) > 0:
            side_parts.append(f"{lbl} {_fmt_wl_net(sw, sl, s_net, show_pct=False)}")
    if side_parts:
        lines.append(f"  ↳ By Side: {' • '.join(side_parts)}")

    dot_parts = []
    for d_ico in ["🟢", "🟡", "🔴"]:
        dw, dl, _, d_net = _calc_subset_stats([b for b in lab_bets if b.get("dot") == d_ico])
        if (dw + dl) > 0:
            dot_parts.append(f"{d_ico} {_fmt_wl_net(dw, dl, d_net, show_pct=False)}")
    if dot_parts:
        lines.append(f"  ↳ Matchup Color: {' • '.join(dot_parts)}")

    tag_parts = []
    bw, bl, _, b_net = _calc_subset_stats([b for b in lab_bets if b.get("missed_last")])
    if (bw + bl) > 0:
        tag_parts.append(f"🔄 Bounce-Back: {_fmt_wl_net(bw, bl, b_net, show_pct=False)}")
    sw2, sl2, _, s_net2 = _calc_subset_stats([b for b in lab_bets if not b.get("missed_last")])
    if (sw2 + sl2) > 0:
        tag_parts.append(f"🔥 Streak: {_fmt_wl_net(sw2, sl2, s_net2, show_pct=False)}")
    nsw, nsl, _, ns_net = _calc_subset_stats([b for b in lab_bets if b.get("not_normal_starter")])
    if (nsw + nsl) > 0:
        tag_parts.append(f"⚠️ Non-Reg Starter: {_fmt_wl_net(nsw, nsl, ns_net, show_pct=False)}")
    if tag_parts:
        lines.append(f"  ↳ Splits: {' • '.join(tag_parts)}")
    return lines

def post_daily_recaps_if_complete(tracked_bets):
    """Posts separate Daily Recaps for Live ('live') and Testing Lab ('lab')."""
    recaps_posted = set(load_json(RECAP_POSTED_FILE, []))
    live_by_date, lab_by_date = {}, {}
    for b in tracked_bets:
        d_str = b.get("bet_key", "")[:10]
        if len(d_str) == 10 and d_str[4] == "-" and d_str[7] == "-":
            if b.get("channel") == "lab":
                lab_by_date.setdefault(d_str, []).append(b)
            else:
                live_by_date.setdefault(d_str, []).append(b)

    # 1. Live Daily Recap
    for d_str, b_list in sorted(live_by_date.items()):
        if d_str in recaps_posted or not b_list or any(b.get("status") == "PENDING" for b in b_list):
            continue
        if not is_espn_slate_complete_for_date(d_str):
            continue
        tot_w, tot_l, _, net_flat_u = _calc_subset_stats(b_list)
        if (tot_w + tot_l) == 0:
            continue
        win_pct = (tot_w / float(tot_w + tot_l)) * 100.0
        q1p_w, q1p_l, _, _ = _calc_subset_stats([b for b in b_list if b.get("market") == "PLAYER_PROP_Q1"])
        per_w, per_l, _, _ = _calc_subset_stats([b for b in b_list if b.get("market") in ["TOTALS_Q1", "SPREADS_Q1", "TOTALS_H1", "SPREADS_H1"]])
        builders = [b for b in b_list if b.get("market") == "BUILDER_PARLAY"]
        bld_w, bld_l, _, bld_net_u = _calc_subset_stats(builders)

        breakdown_parts = [f"🎯 1Q Props: **{q1p_w}–{q1p_l}**", f"⚡ 1Q/1H: **{per_w}–{per_l}**"]
        if builders:
            breakdown_parts.append(f"🧩 Builders: **{bld_w}–{bld_l}** *({bld_net_u:+.2f}u)*")
        builder_lines = [
            f"  ↳ {'✅' if b.get('result')=='WIN' else ('➖' if b.get('result')=='PUSH' else '❌')} **Builder #{b.get('builder_num', 1)}** — {b.get('parlay_type', 'Parlay')} ({len(b.get('legs', []))}L, `{int(b.get('juice', -110)):+d} • {BOOK_LABELS.get(b.get('book', 'fanduel'), 'FD')}`)"
            for b in sorted(builders, key=lambda x: x.get("builder_num", 0))
        ]
        recap_lines = [
            f"**📊 NBA BOT DAILY RECAP ({d_str})**",
            f"🏆 **Record: {tot_w}–{tot_l} ({win_pct:.1f}%)**  •  💰 **Net: {net_flat_u:+.2f}u** *(1u Flat)*",
            "  •  ".join(breakdown_parts),
            *builder_lines, DIVIDER
        ]
        if post_alert_to_discord("\n".join(recap_lines), prefix="", channel="live"):
            recaps_posted.add(d_str)
            save_json(RECAP_POSTED_FILE, list(recaps_posted))

    # 2. Testing Lab Daily Recap
    for d_str, b_list in sorted(lab_by_date.items()):
        lab_key = f"LAB_{d_str}"
        if not LAB_WEBHOOKS or lab_key in recaps_posted or not b_list or any(b.get("status") == "PENDING" for b in b_list):
            continue
        if not is_espn_slate_complete_for_date(d_str):
            continue
        tot_w, tot_l, _, net_flat_u = _calc_subset_stats(b_list)
        if (tot_w + tot_l) == 0:
            continue
        win_pct = (tot_w / float(tot_w + tot_l)) * 100.0
        recap_lines = [
            f"**🧪 NBA TESTING LAB DAILY RECAP ({d_str})**",
            f"🏆 **1Q Record: {tot_w}–{tot_l} ({win_pct:.1f}%)**  •  💰 **Net: {net_flat_u:+.2f}u** *(1u Flat)*",
            *_format_lab_breakdowns(b_list), DIVIDER
        ]
        if post_alert_to_discord("\n".join(recap_lines), prefix="", channel="lab"):
            recaps_posted.add(lab_key)
            save_json(RECAP_POSTED_FILE, list(recaps_posted))

def post_weekly_recaps_if_complete(tracked_bets):
    """Posts separate Monday–Sunday Weekly Recaps for Live and Testing Lab."""
    recaps_posted = set(load_json(RECAP_POSTED_FILE, []))
    central_tz = pytz.timezone("America/Chicago")
    today_ct = datetime.now(timezone.utc).astimezone(central_tz).date()
    this_monday = today_ct - timedelta(days=today_ct.weekday())
    week_start_str = (this_monday - timedelta(days=7)).strftime("%Y-%m-%d")
    week_end_str = (this_monday - timedelta(days=1)).strftime("%Y-%m-%d")

    live_week, lab_week = [], []
    for b in tracked_bets:
        d_str = b.get("bet_key", "")[:10]
        if len(d_str) == 10 and week_start_str <= d_str <= week_end_str:
            (lab_week if b.get("channel") == "lab" else live_week).append(b)

    # 1. Live Weekly Recap
    live_wk_key = f"WEEKLY_{week_start_str}_to_{week_end_str}"
    if live_wk_key not in recaps_posted and live_week and not any(b.get("status") == "PENDING" for b in live_week) and is_espn_slate_complete_for_date(week_end_str):
        tot_w, tot_l, _, tot_net = _calc_subset_stats(live_week)
        if (tot_w + tot_l) > 0:
            builders = [b for b in live_week if b.get("market") == "BUILDER_PARLAY"]
            q1_props = [b for b in live_week if b.get("market") == "PLAYER_PROP_Q1"]
            per_team = [b for b in live_week if b.get("market") in ["TOTALS_Q1", "SPREADS_Q1", "TOTALS_H1", "SPREADS_H1"]]
            lines = [
                f"**📅 NBA BOT WEEKLY RECAP ({week_start_str} to {week_end_str})**",
                f"🏆 **Overall: {tot_w}–{tot_l} ({(tot_w/float(tot_w+tot_l))*100.0:.1f}%)**  •  💰 **Net: {tot_net:+.2f}u** *(1u Flat)*", ""
            ]
            if builders:
                bw, bl, _, b_net = _calc_subset_stats(builders)
                all_legs = [lg for b in builders for lg in b.get("legs", [])]
                lw = sum(1 for lg in all_legs if lg.get("status") == "WIN")
                ll = sum(1 for lg in all_legs if lg.get("status") == "LOSS")
                lines.append(f"**🧩 Builders:** {_fmt_wl_net(bw, bl, b_net)}" + (f"  •  Legs: {_fmt_wl_net(lw, ll)}" if (lw + ll) > 0 else ""))
                leg_parts = [f"{sk} **{sum(1 for lg in all_legs if lg.get('stat')==sk and lg.get('status')=='WIN')}–{sum(1 for lg in all_legs if lg.get('stat')==sk and lg.get('status')=='LOSS')}**" for sk in ["PTS", "REB", "AST", "3PM"] if any(lg.get("stat") == sk and lg.get("status") in ("WIN", "LOSS") for lg in all_legs)]
                if leg_parts:
                    lines.append(f"  ↳ Legs by Stat: {' • '.join(leg_parts)}")
            if q1_props:
                qw, ql, _, q_net = _calc_subset_stats(q1_props)
                lines.append(f"**🎯 1Q Props:** {_fmt_wl_net(qw, ql, q_net)}")
                st_p = [f"{sk} {_fmt_wl_net(*_calc_subset_stats([b for b in q1_props if b.get('stat')==sk])[:2], _calc_subset_stats([b for b in q1_props if b.get('stat')==sk])[3], show_pct=False)}" for sk in ["PTS", "REB", "AST"] if sum(_calc_subset_stats([b for b in q1_props if b.get("stat") == sk])[:2]) > 0]
                if st_p:
                    lines.append(f"  ↳ By Stat: {' • '.join(st_p)}")
                sd_p = [f"{lbl} {_fmt_wl_net(*_calc_subset_stats([b for b in q1_props if b.get('pick_dir')==sk])[:2], _calc_subset_stats([b for b in q1_props if b.get('pick_dir')==sk])[3], show_pct=False)}" for lbl, sk in [("Overs", "Over"), ("Unders", "Under")] if sum(_calc_subset_stats([b for b in q1_props if b.get("pick_dir") == sk])[:2]) > 0]
                if sd_p:
                    lines.append(f"  ↳ By Side: {' • '.join(sd_p)}")
            if per_team:
                pw, pl, _, p_net = _calc_subset_stats(per_team)
                ow, ol, _, _ = _calc_subset_stats([b for b in per_team if b.get("pick_dir") == "Over"])
                uw, ul, _, _ = _calc_subset_stats([b for b in per_team if b.get("pick_dir") == "Under"])
                split_note = f"  *(Overs: {ow}–{ol} | Unders: {uw}–{ul})*" if (ow + ol + uw + ul) > 0 else ""
                lines.append(f"**⚡ 1Q/1H Team:** {_fmt_wl_net(pw, pl, p_net)}{split_note}")

            tag_parts = []
            bb_qw, bb_ql, _, bb_qnet = _calc_subset_stats([b for b in q1_props if b.get("missed_last")])
            if (bb_qw + bb_ql) > 0:
                tag_parts.append(f"🔄 Bounce-Back 1Q: {_fmt_wl_net(bb_qw, bb_ql, bb_qnet, show_pct=False)}")
            bb_legs = [lg for b in builders for lg in b.get("legs", []) if lg.get("missed_last")]
            bb_lw = sum(1 for lg in bb_legs if lg.get("status") == "WIN")
            bb_ll = sum(1 for lg in bb_legs if lg.get("status") == "LOSS")
            if (bb_lw + bb_ll) > 0:
                tag_parts.append(f"🔄 Builder Legs: **{bb_lw}–{bb_ll}**")
            ns_w, ns_l, _, ns_net = _calc_subset_stats([b for b in q1_props if b.get("not_normal_starter")])
            if (ns_w + ns_l) > 0:
                tag_parts.append(f"⚠️ Not Reg. Starter 1Q: {_fmt_wl_net(ns_w, ns_l, ns_net, show_pct=False)}")
            if tag_parts:
                lines.append(f"**🔍 Tag Splits:** {' • '.join(tag_parts)}")

            lines.append(DIVIDER)
            if post_alert_to_discord("\n".join(lines), prefix="", channel="live"):
                recaps_posted.add(live_wk_key)
                save_json(RECAP_POSTED_FILE, list(recaps_posted))

    # 2. Testing Lab Weekly Recap
    lab_wk_key = f"LAB_WEEKLY_{week_start_str}_to_{week_end_str}"
    if LAB_WEBHOOKS and lab_wk_key not in recaps_posted and lab_week and not any(b.get("status") == "PENDING" for b in lab_week) and is_espn_slate_complete_for_date(week_end_str):
        tot_w, tot_l, _, tot_net = _calc_subset_stats(lab_week)
        if (tot_w + tot_l) > 0:
            lines = [
                f"**🧪 NBA TESTING LAB WEEKLY RECAP ({week_start_str} to {week_end_str})**",
                f"🏆 **1Q Overall: {tot_w}–{tot_l} ({(tot_w/float(tot_w+tot_l))*100.0:.1f}%)**  •  💰 **Net: {tot_net:+.2f}u** *(1u Flat)*",
                *_format_lab_breakdowns(lab_week), DIVIDER
            ]
            if post_alert_to_discord("\n".join(lines), prefix="", channel="lab"):
                recaps_posted.add(lab_wk_key)
                save_json(RECAP_POSTED_FILE, list(recaps_posted))

def check_scores_and_grade_all_markets():
    tracked_bets = load_json(TRACKER_FILE, [])
    pending = [b for b in tracked_bets if b["status"] == "PENDING"]
    if not pending:
        post_daily_recaps_if_complete(tracked_bets)
        post_weekly_recaps_if_complete(tracked_bets)
        return

    central_tz = pytz.timezone("America/Chicago")
    now_ct = datetime.now(timezone.utc).astimezone(central_tz)
    date_pairs = [((now_ct - timedelta(days=d)).strftime("%Y%m%d"), (now_ct - timedelta(days=d)).strftime("%Y-%m-%d")) for d in [2, 1, 0]]

    events_with_dates = []
    for d_espn, d_iso in date_pairs:
        try:
            res = requests.get(f"https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard?dates={d_espn}", timeout=10).json()
            for ev in res.get("events", []):
                events_with_dates.append((d_iso, ev))
        except:
            continue

    updated = False
    final_boxscores = {}

    for d_iso, event in events_with_dates:
        is_final = event["status"]["type"]["completed"]
        period = event["status"].get("period", 0)
        competitors = event["competitions"][0]["competitors"]
        home_c = next(c for c in competitors if c["homeAway"] == "home")
        away_c = next(c for c in competitors if c["homeAway"] == "away")
        h_name, a_name = normalize_team_name(home_c["team"]["displayName"]), normalize_team_name(away_c["team"]["displayName"])
        h_pts, a_pts = float(home_c.get("score", 0)), float(away_c.get("score", 0))
        h_lines = [float(x.get("displayValue") or x.get("value") or 0) for x in home_c.get("linescores", [])]
        a_lines = [float(x.get("displayValue") or x.get("value") or 0) for x in away_c.get("linescores", [])]

        player_stats_map, q1_player_stats_map = {}, {}
        has_fg_props = any(b["status"] == "PENDING" and b["market"] == "PLAYER_PROP" and b["home"] == h_name and b["bet_key"].startswith(d_iso) for b in tracked_bets)
        has_builder_legs = any(
            b["status"] == "PENDING" and b["market"] == "BUILDER_PARLAY"
            and any(lg.get("status") == "PENDING" and lg.get("home") == h_name and lg.get("away") == a_name and lg.get("date_str") == d_iso for lg in b.get("legs", []))
            for b in tracked_bets
        )
        has_q1_props = any(b["status"] == "PENDING" and b["market"] == "PLAYER_PROP_Q1" and b["home"] == h_name and b["bet_key"].startswith(d_iso) for b in tracked_bets)

        if (is_final and (has_fg_props or has_builder_legs)) or ((period > 1 or is_final) and has_q1_props):
            try:
                sum_data = requests.get(f"https://site.api.espn.com/apis/site/v2/sports/basketball/nba/summary?event={event['id']}", timeout=10).json()
                if (period > 1 or is_final) and has_q1_props:
                    q1_player_stats_map = extract_q1_player_stats_from_summary(sum_data)
                if is_final and (has_fg_props or has_builder_legs):
                    for team_box in sum_data.get("boxscore", {}).get("players", []):
                        stat_blk = team_box["statistics"][0]
                        labels = stat_blk["labels"]
                        min_idx = labels.index("MIN") if "MIN" in labels else -1
                        pts_idx = labels.index("PTS") if "PTS" in labels else -1
                        reb_idx = labels.index("REB") if "REB" in labels else -1
                        ast_idx = labels.index("AST") if "AST" in labels else -1
                        tpm_idx = labels.index("3PT") if "3PT" in labels else -1
                        for ath in stat_blk.get("athletes", []):
                            s_vals = ath.get("stats", [])
                            if ath.get("didNotPlay") or not s_vals or (min_idx != -1 and parse_minutes(s_vals[min_idx]) <= 0.0):
                                continue
                            p_disp = normalize_name(ath["athlete"]["displayName"])
                            pts_v = float(s_vals[pts_idx]) if pts_idx != -1 else 0.0
                            reb_v = float(s_vals[reb_idx]) if reb_idx != -1 else 0.0
                            ast_v = float(s_vals[ast_idx]) if ast_idx != -1 else 0.0
                            tpm_raw = str(s_vals[tpm_idx]).split("-")[0] if tpm_idx != -1 else "0"
                            player_stats_map[p_disp] = {"PTS": pts_v, "REB": reb_v, "AST": ast_v, "3PM": float(tpm_raw) if tpm_raw.isdigit() else 0.0, "PRA": pts_v + reb_v + ast_v}
                    final_boxscores[(d_iso, h_name, a_name)] = player_stats_map
            except:
                pass

        for bet in tracked_bets:
            if bet["status"] != "PENDING" or bet["market"] == "BUILDER_PARLAY" or bet["home"] != h_name or bet["away"] != a_name or not bet["bet_key"].startswith(d_iso):
                continue
            outcome, mkt = None, bet["market"]
            if mkt == "TOTALS_Q1" and (period > 1 or is_final) and len(h_lines) >= 1 and len(a_lines) >= 1:
                tot = h_lines[0] + a_lines[0]
                outcome = "PUSH" if tot == bet["line"] else ("WIN" if ((tot > bet["line"]) if bet["pick_dir"] == "Over" else (tot < bet["line"])) else "LOSS")
            elif mkt == "SPREADS_Q1" and (period > 1 or is_final) and len(h_lines) >= 1 and len(a_lines) >= 1:
                margin = (h_lines[0] + bet["line"] - a_lines[0]) if bet["pick_team"] == h_name else (a_lines[0] + bet["line"] - h_lines[0])
                outcome = "PUSH" if margin == 0 else ("WIN" if margin > 0 else "LOSS")
            elif mkt == "TOTALS_H1" and (period > 2 or is_final) and len(h_lines) >= 2 and len(a_lines) >= 2:
                tot = sum(h_lines[:2]) + sum(a_lines[:2])
                outcome = "PUSH" if tot == bet["line"] else ("WIN" if ((tot > bet["line"]) if bet["pick_dir"] == "Over" else (tot < bet["line"])) else "LOSS")
            elif mkt == "SPREADS_H1" and (period > 2 or is_final) and len(h_lines) >= 2 and len(a_lines) >= 2:
                h1_h, h1_a = sum(h_lines[:2]), sum(a_lines[:2])
                margin = (h1_h + bet["line"] - h1_a) if bet["pick_team"] == h_name else (h1_a + bet["line"] - h1_h)
                outcome = "PUSH" if margin == 0 else ("WIN" if margin > 0 else "LOSS")
            elif mkt == "FG_TOTAL" and is_final:
                tot = h_pts + a_pts
                outcome = "PUSH" if tot == bet["line"] else ("WIN" if ((tot > bet["line"]) if bet["pick_dir"] == "Over" else (tot < bet["line"])) else "LOSS")
            elif mkt == "FG_SPREAD" and is_final:
                margin = (h_pts + bet["line"] - a_pts) if bet["pick_team"] == h_name else (a_pts + bet["line"] - h_pts)
                outcome = "PUSH" if margin == 0 else ("WIN" if margin > 0 else "LOSS")
            elif mkt == "PLAYER_PROP" and is_final:
                norm_bet_p = normalize_name(bet["player"])
                if norm_bet_p in player_stats_map:
                    actual = player_stats_map[norm_bet_p].get(bet["stat"], 0.0)
                    outcome = "PUSH" if actual == bet["line"] else ("WIN" if ((actual > bet["line"]) if bet["pick_dir"] == "Over" else (actual < bet["line"])) else "LOSS")
            elif mkt == "PLAYER_PROP_Q1" and (period > 1 or is_final):
                norm_bet_p = normalize_name(bet["player"])
                if norm_bet_p in q1_player_stats_map:
                    actual = q1_player_stats_map[norm_bet_p].get(bet["stat"], 0.0)
                    outcome = "PUSH" if actual == bet["line"] else ("WIN" if ((actual > bet["line"]) if bet["pick_dir"] == "Over" else (actual < bet["line"])) else "LOSS")

            if outcome is not None and ALL_WEBHOOKS:
                icon = "✅" if outcome == "WIN" else ("➖" if outcome == "PUSH" else "❌")
                if patch_discord_messages(bet, f"{icon} {bet['base_text']}"):
                    bet["status"] = "GRADED"
                    bet["result"] = outcome
                    updated = True

    for bet in tracked_bets:
        if bet["status"] != "PENDING" or bet["market"] != "BUILDER_PARLAY":
            continue
        legs, leg_changed = bet.get("legs", []), False
        for lg in legs:
            if lg.get("status") != "PENDING":
                continue
            g_key = (lg.get("date_str"), lg.get("home"), lg.get("away"))
            if g_key not in final_boxscores:
                continue
            norm_p = normalize_name(lg.get("player", ""))
            if norm_p in final_boxscores[g_key]:
                actual_val = final_boxscores[g_key][norm_p].get(lg["stat"], 0.0)
                lg["actual"] = actual_val
                lg["status"] = "PUSH" if actual_val == lg["line"] else ("WIN" if ((actual_val > lg["line"]) if lg["pick_dir"] == "Over" else (actual_val < lg["line"])) else "LOSS")
            else:
                lg["actual"], lg["status"] = "DNP", "PUSH"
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
                bet["status"], bet["result"], updated = "GRADED", outcome, True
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
        print(f"📅 Running V17.8 Weekly Recap Check (Live={len(LIVE_WEBHOOKS)}, Lab={len(LAB_WEBHOOKS)})...")
        post_weekly_recaps_if_complete(load_json(TRACKER_FILE, []))
        sys.exit(0)

    if "--grade-only" in sys.argv:
        print(f"🏁 Running V17.8 Grading & Recap Check (Live={len(LIVE_WEBHOOKS)}, Lab={len(LAB_WEBHOOKS)})...")
        check_scores_and_grade_all_markets()
        sys.exit(0)

    is_matinee_mode = ("--matinee" in sys.argv)
    if is_matinee_mode:
        has_early, early_list = has_early_games_today()
        if not has_early:
            print("☀️ No matinee games tipping at/before 5:30 PM CST today — exiting cleanly (0 credits used).")
            sys.exit(0)
        print(f"🌅 MATINEE SHIFT ACTIVE (V17.8: Live={len(LIVE_WEBHOOKS)}, Lab={len(LAB_WEBHOOKS)})! Early games: {', '.join(early_list)}")
    else:
        print(f"🤖 LIVE NBA EV BOT (V17.8: LIVE V17.6 + 65%-SZN 1Q TESTING LAB | Live={len(LIVE_WEBHOOKS)}, Lab={len(LAB_WEBHOOKS)}) IS LIVE!")

    central_tz = pytz.timezone("America/Chicago")
    start_ts, last_scan = time.time(), 0
    while (time.time() - start_ts) < MAX_RUNTIME_SECONDS:
        if is_matinee_mode:
            now_ct = datetime.now(timezone.utc).astimezone(central_tz)
            if (now_ct.hour + now_ct.minute / 60.0) >= MATINEE_STOP_HOUR_CT:
                print("⏰ Matinee shift reached 4:05 PM CST handoff window — saving state...")
                break
        now_ts = time.time()
        if (now_ts - last_scan) >= FANDUEL_SCAN_SECONDS:
            scan_all_fanduel_markets()
            last_scan = now_ts
        check_scores_and_grade_all_markets()
        time.sleep(SCORE_CHECK_SECONDS)

    print("⏰ Reached clean-exit window. Running final grading check...")
    check_scores_and_grade_all_markets()
