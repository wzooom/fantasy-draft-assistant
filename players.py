"""Player database: load rankings CSVs, merge with the ESPN pool, robust name matching.

No network calls. File reads only for the CSVs passed in.
"""
from __future__ import annotations

import csv
import logging
import re
import unicodedata
from collections import defaultdict

from rapidfuzz import fuzz, process

log = logging.getLogger("players")

POS_ALIASES = {"DEF": "DST", "D/ST": "DST", "DS": "DST", "PK": "K", "FB": "RB", "HB": "RB"}
# Everything -> ESPN abbreviations (espn_api PRO_TEAM_MAP values).
TEAM_ALIASES = {
    "JAC": "JAX", "WAS": "WSH", "LA": "LAR", "GNB": "GB", "KAN": "KC", "NWE": "NE", "NOR": "NO",
    "SFO": "SF", "TAM": "TB", "LVR": "LV", "OAK": "LV", "SDG": "LAC", "SD": "LAC", "STL": "LAR",
    "ARZ": "ARI", "BLT": "BAL", "CLV": "CLE", "HST": "HOU",
}
SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "v"}
FUZZY_REVIEW_BELOW = 97  # fuzzy matches under this score are listed for human review


def norm_pos(p: str | None) -> str:
    p = (p or "").strip().upper()
    p = re.sub(r"\d+$", "", p)  # "WR12" -> "WR"
    return POS_ALIASES.get(p, p)


def norm_team(t: str | None) -> str:
    t = (t or "").strip().upper()
    return TEAM_ALIASES.get(t, t)


def norm_name(name: str | None) -> str:
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode()
    s = s.lower()
    s = re.sub(r"[^a-z0-9 ]+", " ", s.replace("'", "").replace(".", ""))
    toks = [t for t in s.split() if t not in SUFFIXES]
    return " ".join(toks)


def _float(v) -> float | None:
    try:
        v = str(v).strip()
        return float(v) if v not in ("", "NA", "None", "nan") else None
    except ValueError:
        return None


# ------------------------------------------------------------------ CSV loaders


def load_ecr(path: str) -> list[dict]:
    """FantasyPros ECR export. Overall rows give ecr_rank; positional rows give ecr_pos_rank."""
    overall: dict[tuple[str, str], dict] = {}
    positional: dict[tuple[str, str], dict] = {}
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            row = {
                "player": r.get("player", "").strip(),
                "norm": norm_name(r.get("player")),
                "pos": norm_pos(r.get("pos")),
                "team": norm_team(r.get("team")),
                "bye": _float(r.get("bye")),
                "rank": _float(r.get("ecr_rank")),
                "sd": _float(r.get("sd")),
            }
            key = (row["norm"], row["pos"])
            rt = (r.get("ranking_type") or "").upper()
            if rt.startswith("OVERALL") or rt == "":
                overall.setdefault(key, row)
            else:
                positional.setdefault(key, row)
    out = []
    for key, row in overall.items():
        out.append({**row, "ecr_rank": row["rank"], "ecr_sd": row["sd"],
                    "ecr_pos_rank": positional.get(key, {}).get("rank")})
    for key, row in positional.items():
        if key not in overall:
            out.append({**row, "ecr_rank": None, "ecr_sd": row["sd"], "ecr_pos_rank": row["rank"]})
    return out


def load_adp(path: str) -> list[dict]:
    out = []
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            out.append({
                "player": r.get("player", "").strip(),
                "norm": norm_name(r.get("player")),
                "pos": norm_pos(r.get("pos")),
                "team": norm_team(r.get("team")),
                "bye": _float(r.get("bye")),
                "adp": _float(r.get("adp")),
                "adp_sd": _float(r.get("adp_sd")),
            })
    return out


def load_overrides(path: str | None) -> dict[tuple[str, str], int]:
    """csv_name,pos,espn_id -> {(norm_name, pos): espn_id}. Missing file is fine."""
    out = {}
    if not path:
        return out
    try:
        with open(path, newline="", encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                if r.get("espn_id", "").strip():
                    out[(norm_name(r["csv_name"]), norm_pos(r.get("pos")))] = int(r["espn_id"])
    except FileNotFoundError:
        pass
    return out


# ------------------------------------------------------------------ matching


class Matcher:
    def __init__(self, espn_pool: list[dict], overrides: dict, threshold: int = 90):
        self.by_id = {p["espn_id"]: p for p in espn_pool}
        self.overrides = overrides
        self.threshold = threshold
        self.exact: dict[tuple[str, str], list[dict]] = defaultdict(list)
        self.by_norm: dict[str, list[dict]] = defaultdict(list)
        self.dst_by_team: dict[str, dict] = {}
        self.choices_by_pos: dict[str, list[str]] = defaultdict(list)
        self.choice_players: dict[str, list[dict]] = defaultdict(list)
        for p in espn_pool:
            n = norm_name(p["name"])
            p["norm"] = n
            self.exact[(n, p["pos"])].append(p)
            self.by_norm[n].append(p)
            if p["pos"] == "DST":
                self.dst_by_team[norm_team(p["team"])] = p
            else:
                self.choices_by_pos[p["pos"]].append(n)
                self.choice_players[p["pos"]].append(p)
        self.review: list[dict] = []  # fuzzy matches worth a human look

    def match(self, row: dict, source: str) -> dict | None:
        key = (row["norm"], row["pos"])
        if key in self.overrides:
            p = self.by_id.get(self.overrides[key])
            if p:
                return p
        if row["pos"] == "DST":
            return self.dst_by_team.get(norm_team(row["team"]))
        hits = self.exact.get(key, [])
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:  # same name + pos twice (rare); prefer same team
            same = [h for h in hits if norm_team(h["team"]) == row["team"]]
            return (same or hits)[0]
        hits = self.by_norm.get(row["norm"], [])
        if len(hits) == 1:  # exact name, different listed position (e.g. Taysom Hill)
            return hits[0]
        choices = self.choices_by_pos.get(row["pos"], [])
        if not choices:
            return None
        best = process.extractOne(row["norm"], choices, scorer=fuzz.token_sort_ratio, score_cutoff=self.threshold)
        if not best:
            return None
        _, score, idx = best
        p = self.choice_players[row["pos"]][idx]
        team_ok = (not row["team"]) or norm_team(p["team"]) == row["team"]
        if score < FUZZY_REVIEW_BELOW or not team_ok:
            self.review.append({"source": source, "csv": row["player"], "csv_team": row["team"],
                                "espn": p["name"], "espn_team": p["team"], "espn_id": p["espn_id"],
                                "score": round(score, 1), "pos": row["pos"]})
        return p


# ------------------------------------------------------------------ merge


def merge(espn_pool: list[dict], ecr_rows: list[dict], adp_rows: list[dict], byes: dict,
          overrides: dict | None = None, threshold: int = 90) -> tuple[list[dict], dict]:
    """Attach CSV rank/ADP/bye to ESPN players. Returns (players, report)."""
    m = Matcher(espn_pool, overrides or {}, threshold)
    for p in espn_pool:
        p.setdefault("ecr_rank", None)
        p.setdefault("ecr_sd", None)
        p.setdefault("ecr_pos_rank", None)
        p.setdefault("adp", None)
        p.setdefault("adp_sd", None)
        p.setdefault("csv_bye", None)
        p["bye"] = byes.get("by_id", {}).get(p.get("pro_team_id")) or byes.get("by_abbrev", {}).get(norm_team(p.get("team")))

    unmatched_ecr, unmatched_adp = [], []
    for row in ecr_rows:
        p = m.match(row, "ecr")
        if p is None:
            unmatched_ecr.append(row)
            continue
        if p["ecr_rank"] is None:
            p["ecr_rank"] = row["ecr_rank"]
            p["ecr_sd"] = row["ecr_sd"]
        if p["ecr_pos_rank"] is None:
            p["ecr_pos_rank"] = row["ecr_pos_rank"]
        if p["csv_bye"] is None:
            p["csv_bye"] = row["bye"]
    for row in adp_rows:
        p = m.match(row, "adp")
        if p is None:
            unmatched_adp.append(row)
            continue
        if p["adp"] is None:
            p["adp"] = row["adp"]
            p["adp_sd"] = row["adp_sd"]
        if p["csv_bye"] is None:
            p["csv_bye"] = row["bye"]
    for p in espn_pool:
        if not p.get("bye") and p.get("csv_bye"):
            p["bye"] = int(p["csv_bye"])

    report = {
        "unmatched_ecr": sorted(unmatched_ecr, key=lambda r: (r["ecr_rank"] is None, r["ecr_rank"] or 9e9, r["ecr_pos_rank"] or 9e9)),
        "unmatched_adp": sorted(unmatched_adp, key=lambda r: r["adp"] or 9e9),
        "review": sorted(m.review, key=lambda r: r["score"]),
        "n_espn": len(espn_pool),
        "n_ecr_matched": sum(1 for p in espn_pool if p["ecr_rank"] is not None or p["ecr_pos_rank"] is not None),
        "n_adp_matched": sum(1 for p in espn_pool if p["adp"] is not None),
        "n_no_bye": sum(1 for p in espn_pool if not p.get("bye") and p["pos"] != "DST" and p.get("team") not in ("FA", "None", None)),
    }
    return espn_pool, report


def format_report(report: dict, max_rows: int = 60) -> str:
    lines = [f"ESPN pool {report['n_espn']}: ECR matched {report['n_ecr_matched']}, ADP matched {report['n_adp_matched']}, "
             f"players without bye {report['n_no_bye']}"]
    top = [r for r in report["unmatched_ecr"] if r["ecr_rank"] is not None]
    deep = [r for r in report["unmatched_ecr"] if r["ecr_rank"] is None]
    lines.append(f"\nUNMATCHED ECR (overall list) — {len(top)}; positional-only unmatched: {len(deep)}")
    for r in top[:max_rows]:
        lines.append(f"  rank {r['ecr_rank']:>6}  {r['pos']:<4}{r['team']:<5}{r['player']}")
    lines.append(f"\nUNMATCHED ADP — {len(report['unmatched_adp'])}")
    for r in report["unmatched_adp"][:max_rows]:
        lines.append(f"  adp {str(r['adp']):>6}  {r['pos']:<4}{r['team']:<5}{r['player']}")
    lines.append(f"\nFUZZY MATCHES TO REVIEW — {len(report['review'])} (add a line to data/name_overrides.csv to force or fix)")
    for r in report["review"][:max_rows]:
        lines.append(f"  {r['score']:>5}  {r['pos']:<4}{r['source']:<4} {r['csv']} ({r['csv_team']}) -> {r['espn']} ({r['espn_team']}) id={r['espn_id']}")
    return "\n".join(lines)


def build_player_db(espn_pool: list[dict], byes: dict, cfg: dict) -> tuple[list[dict], dict]:
    """Convenience wrapper used by the server and scripts."""
    ecr = load_ecr(cfg["rankings"]["ecr"])
    adp = load_adp(cfg["rankings"]["adp"])
    ov = load_overrides(cfg.get("overrides"))
    return merge(espn_pool, ecr, adp, byes, ov, int(cfg.get("fuzzy_threshold", 90)))
