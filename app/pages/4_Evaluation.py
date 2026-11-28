import json
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from chat import render_sidebar_chat

st.set_page_config(page_title="Avaliação — Varda", layout="wide")
st.title("Avaliação")

REPORT = Path(__file__).resolve().parent.parent.parent / "data" / "eval_report.json"

if not REPORT.exists():
    st.info(
        "Sem relatório de avaliação. Rode `python -m app.detect` e depois "
        "`python -m app.evaluate` (ou `./run_demo.sh`) para gerar "
        "data/eval_report.json."
    )
    render_sidebar_chat()
    st.stop()

report = json.loads(REPORT.read_text())
s = report["summary"]

c1, c2, c3, c4 = st.columns(4)
c1.metric("Casos plantados detectados",
          f"{s['planted_cases_detected']}/{s['planted_cases_total']}")
c2.metric("Controles sinalizados",
          f"{s['control_cases_flagged']}/{s['control_cases_total']}")
c3.metric("Alertas correspondidos", s["alerts_matched"])
c4.metric("Alertas sem rótulo", s["alerts_unlabeled"])
st.caption(
    "Controles (recibos de varejo, lotes de folha) são falsos positivos "
    "de contexto intencional — sinalizá-los é esperado. Alertas sem rótulo "
    "não correspondem a nenhum caso plantado."
)

st.subheader("Precisão / revocação por padrão")
patterns = pd.DataFrame(
    [{"pattern": p, **m} for p, m in report["per_pattern"].items()]
).set_index("pattern")
st.dataframe(patterns, width="stretch")

st.subheader("Cobertura por caso")
cases = pd.DataFrame(report["per_case"])
cases["cobertura"] = cases.apply(
    lambda r: f"{r['covered']}/{r['movements']}", axis=1
)
cases["revocação"] = cases["recall"]
cases["detectado"] = cases["detected"].map({True: "sim", False: "NÃO"})
display = cases[
    ["case_id", "scenario_class", "pattern", "cobertura", "revocação", "detectado"]
]
st.dataframe(display, width="stretch", hide_index=True)

missed = display[
    (display["scenario_class"] == "planted_alert") & (display["detectado"] == "NÃO")
]
if len(missed):
    st.warning(f"{len(missed)} casos plantados abaixo do limiar de detecção")

render_sidebar_chat()
