"""Weevr Lead Desk. Streamlit Community Cloud runs this file."""

import streamlit as st

from lead_desk.ui import main

st.set_page_config(page_title="Weevr Lead Desk", layout="wide", initial_sidebar_state="collapsed")
main()
