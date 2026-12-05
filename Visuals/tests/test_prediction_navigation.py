"""Regression for a selected prediction surviving a page change."""
from streamlit.testing.v1 import AppTest


def test_prediction_selector_retains_selection_and_order():
    app=AppTest.from_string('''
import streamlit as st
from vht_workspace import render_prediction_selector
page=st.radio("Page",["Overview","Predictions"],key="page")
if page=="Predictions":
    output=render_prediction_selector("test-prediction",synthetic=True)
    st.write(output)
''')
    app.run()
    app.radio(key="page").set_value("Predictions").run()
    assert not app.exception
    selector=app.radio(key="test-prediction")
    assert selector.options == ["Illustrative survival","Illustrative lesion & treatment progression",
                                "Illustrative spatial field","Illustrative metastatic progression"]
    selector.set_value("Illustrative metastatic progression").run()
    assert not app.exception
    app.radio(key="page").set_value("Overview").run()
    app.radio(key="page").set_value("Predictions").run()
    assert not app.exception
    assert app.radio(key="test-prediction").value=="Illustrative metastatic progression"
