"""The Excel download (docs/NCAAM_Dashboard.xlsx)."""
from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

import tracker

HEADER_FILL = PatternFill("solid", fgColor="1F3864")
FILLS = {"High": PatternFill("solid", fgColor="C6EFCE"), "Medium": PatternFill("solid", fgColor="FFF2CC"),
         "W": PatternFill("solid", fgColor="C6EFCE"), "L": PatternFill("solid", fgColor="F8CBAD")}
PCT, SIGNED = "0.0%", "+0.0;-0.0;0.0"
NUM_FORMATS = {
    "Poss Edge": "+0.00;-0.00;0.00", "Avg Tempo": "0.0", "Units": "+0.00;-0.00;0.00", "Success Rate": PCT,
    **{c: SIGNED for c in ("Proj T1 Margin", "Local Proj T1 Margin", "ESPN BPI Proj T1 Margin", "Edge Size", "edge",
                           "T1 Line", "Best T1", "Best T2", "pick_line")},
    **{c: PCT for c in ("Model T1 Win%", "Market T1 Win%", "Kalshi T1 Win%", "Poly T1 Win%", "model_prob")},
    **{f"{s} {c}": "0.0" for s in ("T1", "T2") for c in ("Off", "Def", "Net", "AdjT", "BPI", "BPI Off", "BPI Def")},
    **{c: "0.0" for c in ("adj_o", "adj_d", "adj_t", "net_rtg", "bpi", "bpi_off", "bpi_def")},
}


def _format_table(ws, df: pd.DataFrame, header_row: int) -> None:
    for cell in ws[header_row]:
        if cell.value is not None:
            cell.font, cell.fill = Font(bold=True, color="FFFFFF"), HEADER_FILL
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for i, col in enumerate(df.columns, start=1):
        width = max([len(str(col))] + [len(str(v)) for v in df[col].head(300) if v is not None])
        ws.column_dimensions[get_column_letter(i)].width = min(width + 2, 42)
        fmt, colored = NUM_FORMATS.get(col), col in ("Confidence", "confidence", "result")
        if not (fmt or colored):
            continue
        for (cell,) in ws.iter_rows(min_row=header_row + 1, max_row=header_row + len(df), min_col=i, max_col=i):
            if fmt:
                cell.number_format = fmt
            elif cell.value in FILLS:
                cell.fill = FILLS[cell.value]


def _title(ws, text: str, sub: str = "") -> None:
    ws["A1"] = text
    ws["A1"].font = Font(bold=True, size=14)
    if sub:
        ws["A2"] = sub
        ws["A2"].font = Font(italic=True, color="595959")


def _write(xw, name: str, df: pd.DataFrame, title: str, sub: str = "") -> None:
    start = 3
    df.to_excel(xw, sheet_name=name, index=False, startrow=start)
    ws = xw.sheets[name]
    _title(ws, title, sub)
    _format_table(ws, df, header_row=start + 1)
    ws.freeze_panes = ws.cell(start + 2, 1)
    if len(df):
        ws.auto_filter.ref = f"A{start + 1}:{get_column_letter(len(df.columns))}{start + 1 + len(df)}"


def books_table(results: pd.DataFrame, rows: list[dict]) -> pd.DataFrame:
    by_id = {r["game_id"]: r for r in rows}
    out = []
    for _, res in results.iterrows():
        row = by_id.get(res.get("game_id"), {})
        for book, b in (row.get("books") or {}).items():
            out.append({
                "Time": res.get("Time"), "T1 Team": res.get("T1 Team"), "T2 Team": res.get("T2 Team"),
                "Book": book,
                "T1 Line": b.get("away_point"), "T2 Line": b.get("home_point"),
                "T1 Price": b.get("away_price"), "T2 Price": b.get("home_price"),
                "T1 ML": b.get("ml_away"), "T2 ML": b.get("ml_home"),
            })
    return pd.DataFrame(out, columns=["Time", "T1 Team", "T2 Team", "Book", "T1 Line", "T2 Line",
                                      "T1 Price", "T2 Price", "T1 ML", "T2 ML"])


def write_excel(path: Path, day: date, results: pd.DataFrame, rows: list[dict], ratings: pd.DataFrame,
                history: pd.DataFrame, notes: list[str]) -> None:
    stamp = f"Updated {datetime.now():%A %b %d, %Y at %I:%M %p}"
    slate = results[[c for c in results.columns if not c.startswith("_") and c != "game_id"]]
    if "Confidence" in slate:
        slate = slate.sort_values(["Confidence", "Poss Edge"], ascending=[True, False], na_position="last",
                                  key=lambda c: c.map({"High": 0, "Medium": 1, "Low": 2}) if c.name == "Confidence" else c)
    hist = history.sort_values(["date", "start"], ascending=[False, True], na_position="last")
    with pd.ExcelWriter(path, engine="openpyxl") as xw:
        _write(xw, "Games", slate, f"NCAAM Model: {day:%A, %B %d, %Y}", f"{stamp}. T1 = away, T2 = home.")
        _write(xw, "Results", tracker.tier_record(history), "Results by confidence",
               "Against the spread at -110; 52.4% breaks even.")
        _write(xw, "History", hist, "Pick history", "Newest first. NR = postponed, no result.")
        _write(xw, "Odds by Book", books_table(results, rows), "Odds by book", "From The Odds API.")
        _write(xw, "Ratings", ratings, "Team ratings", "adj_ columns are this model's; bpi columns are ESPN's current BPI.")
        _write(xw, "Run Log", pd.DataFrame({"Source status": list(notes)}), "Last run", stamp)
