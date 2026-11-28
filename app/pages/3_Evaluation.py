import json
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from chat import render_sidebar_chat

st.set_page_config(page_title="Evaluation — Varda", layout="wide")
st.title("Detector evaluation")
st.caption("Alerts vs planted ground truth · Jaccard ≥ 0.5 counts as a match")

report_path = Path(__file__).resolve().parent.parent.parent / "data" / "eval_report.json"
if not report_path.exists():
    st.info("No eval report yet — run `python -m app.evaluate` after ingest+detect.")
    st.stop()

report = json.loads(report_path.read_text())
s = report["summary"]

c1, c2, c3, c4 = st.columns(4)
c1.metric("Planted detected", f"{s['planted_cases_detected']}/{s['planted_cases_total']}")
c2.metric("Alerts matched", f"{s['alerts_matched']}/{s['alerts_total']}")
c3.metric("Unlabeled alerts", s["alerts_unlabeled"])
c4.metric("Controls flagged", f"{s['control_cases_flagged']}/{s['control_cases_total']}")

st.subheader("Per-pattern performance")
df = pd.DataFrame(report["per_pattern"]).T.reset_index().rename(columns={"index": "pattern"})
df["precision"] = df["precision"].map("{:.1%}".format)
df["recall"] = df["recall"].map("{:.1%}".format)
st.dataframe(df, width="stretch", hide_index=True)

st.subheader("Planted cases")
cases = pd.DataFrame(report["per_case"])
planted = cases[cases["scenario_class"] == "planted_alert"]
st.dataframe(
    planted[["case_id", "pattern", "movements", "covered", "detected"]],
    width="stretch",
    hide_index=True,
)

st.subheader("Benign controls (intended FPs — triage demo material)")
controls = cases[cases["scenario_class"] == "benign_control"]
st.dataframe(
    controls[["case_id", "pattern", "movements", "covered"]],
    width="stretch",
    hide_index=True,
)

render_sidebar_chat()
