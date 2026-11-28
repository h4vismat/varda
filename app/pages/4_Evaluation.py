import json
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from chat import render_sidebar_chat

st.set_page_config(page_title="Evaluation — Varda", layout="wide")
st.title("Evaluation")

REPORT = Path(__file__).resolve().parent.parent.parent / "data" / "eval_report.json"

if not REPORT.exists():
    st.info(
        "No evaluation report yet. Run `python -m app.detect` then "
        "`python -m app.evaluate` (or `./run_demo.sh`) to generate "
        "data/eval_report.json."
    )
    render_sidebar_chat()
    st.stop()

report = json.loads(REPORT.read_text())
s = report["summary"]

c1, c2, c3, c4 = st.columns(4)
c1.metric("Planted cases detected",
          f"{s['planted_cases_detected']}/{s['planted_cases_total']}")
c2.metric("Control cases flagged",
          f"{s['control_cases_flagged']}/{s['control_cases_total']}")
c3.metric("Alerts matched", s["alerts_matched"])
c4.metric("Unlabeled alerts", s["alerts_unlabeled"])
st.caption(
    "Controls (retail receipts, payroll batches) are intended-context false "
    "positives — flagging them is expected. Unlabeled alerts match no planted "
    "case and may be incidental background motifs."
)

st.subheader("Per-pattern precision / recall")
patterns = pd.DataFrame(
    [{"pattern": p, **m} for p, m in report["per_pattern"].items()]
).set_index("pattern")
st.dataframe(patterns, width="stretch")

st.subheader("Per-case coverage")
cases = pd.DataFrame(report["per_case"])
cases["coverage"] = cases.apply(
    lambda r: f"{r['covered']}/{r['movements']}", axis=1
)
cases["detected"] = cases["detected"].map({True: "yes", False: "NO"})
display = cases[
    ["case_id", "scenario_class", "pattern", "coverage", "recall", "detected"]
]
st.dataframe(display, width="stretch", hide_index=True)

missed = display[
    (display["scenario_class"] == "planted_alert") & (display["detected"] == "NO")
]
if len(missed):
    st.warning(f"{len(missed)} planted cases below detection threshold")

render_sidebar_chat()
