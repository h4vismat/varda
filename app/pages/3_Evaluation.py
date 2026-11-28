import json
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from chat import render_sidebar_chat

st.set_page_config(page_title="Avaliação — Varda", layout="wide")
st.title("Avaliação dos detectores")
st.caption("Alertas vs. gabarito plantado · Jaccard ≥ 0,5 conta como correspondência")

report_path = Path(__file__).resolve().parent.parent.parent / "data" / "eval_report.json"
if not report_path.exists():
    st.info("Sem relatório de avaliação — rode `python -m app.evaluate` após ingest+detect.")
    st.stop()

report = json.loads(report_path.read_text())
s = report["summary"]

c1, c2, c3, c4 = st.columns(4)
c1.metric("Casos detectados", f"{s['planted_cases_detected']}/{s['planted_cases_total']}")
c2.metric("Alertas correspondidos", f"{s['alerts_matched']}/{s['alerts_total']}")
c3.metric("Alertas sem rótulo", s["alerts_unlabeled"])
c4.metric("Controles sinalizados", f"{s['control_cases_flagged']}/{s['control_cases_total']}")

st.subheader("Desempenho por padrão")
df = pd.DataFrame(report["per_pattern"]).T.reset_index().rename(columns={"index": "padrão", "precision": "precisão", "recall": "revocação"})
df["precisão"] = df["precisão"].map("{:.1%}".format)
df["revocação"] = df["revocação"].map("{:.1%}".format)
st.dataframe(df, width="stretch", hide_index=True)

st.subheader("Casos plantados")
cases = pd.DataFrame(report["per_case"])
planted = cases[cases["scenario_class"] == "planted_alert"]
st.dataframe(
    planted[["case_id", "pattern", "movements", "covered", "detected"]],
    width="stretch",
    hide_index=True,
)

st.subheader("Controles benignos (FPs intencionais — material de triagem)")
controls = cases[cases["scenario_class"] == "benign_control"]
st.dataframe(
    controls[["case_id", "pattern", "movements", "covered"]],
    width="stretch",
    hide_index=True,
)

render_sidebar_chat()
