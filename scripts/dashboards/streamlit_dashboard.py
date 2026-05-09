import json
import os
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import streamlit as st

API_BASE_URL = os.getenv("API_BASE_URL", "http://localhost:8000").rstrip("/")
DEFAULT_TEXT = "Срочно верните деньги, поддержка не отвечает"


def fetch_json(path: str, token: str | None = None) -> dict:
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = Request(f"{API_BASE_URL}{path}", headers=headers)
    with urlopen(request, timeout=5) as response:
        return json.loads(response.read().decode("utf-8"))


def post_json(path: str, payload: dict, token: str | None = None) -> dict:
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = Request(
        f"{API_BASE_URL}{path}",
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    with urlopen(request, timeout=10) as response:
        return json.loads(response.read().decode("utf-8"))


def show_api_error(exc: HTTPError | URLError) -> None:
    if isinstance(exc, HTTPError):
        try:
            payload = json.loads(exc.read().decode("utf-8"))
        except Exception:
            payload = {"detail": str(exc)}
        st.error(payload)
    else:
        st.error(f"API unavailable: {exc}")


st.set_page_config(page_title="TextMood Analytics", layout="wide")
st.title("TextMood Analytics")

if "token" not in st.session_state:
    st.session_state["token"] = ""

try:
    health = fetch_json("/health")
    models = fetch_json("/api/v1/model-catalog")
except (HTTPError, URLError) as exc:
    show_api_error(exc)
    st.stop()

service_col, models_col = st.columns(2)
with service_col:
    st.subheader("Service")
    st.json(health)
with models_col:
    st.subheader("Models")
    st.json(models)

auth_tab, classify_tab, analytics_tab = st.tabs(["Auth", "Classify", "Analytics"])

with auth_tab:
    st.subheader("Account")
    email = st.text_input("Email", value="demo@example.com")
    password = st.text_input("Password", value="StrongPass123!", type="password")
    auth_cols = st.columns(3)
    with auth_cols[0]:
        if st.button("Register"):
            try:
                auth = post_json(
                    "/api/v1/identity/users",
                    {"email": email, "password": password},
                )
                st.session_state["token"] = auth["access_token"]
                st.success("Registered")
            except (HTTPError, URLError) as exc:
                show_api_error(exc)
    with auth_cols[1]:
        if st.button("Login"):
            try:
                auth = post_json(
                    "/api/v1/identity/sessions",
                    {"email": email, "password": password},
                )
                st.session_state["token"] = auth["access_token"]
                st.success("Logged in")
            except (HTTPError, URLError) as exc:
                show_api_error(exc)
    with auth_cols[2]:
        token_input = st.text_input(
            "API token",
            value=st.session_state["token"],
            type="password",
        )
        st.session_state["token"] = token_input

with classify_tab:
    st.subheader("Preview")
    mode = st.selectbox("Mode", ["standard", "basic"])
    text = st.text_area("Message", value=DEFAULT_TEXT, height=140)
    preview_cols = st.columns(2)
    with preview_cols[0]:
        if st.button("Run sync preview"):
            try:
                preview = post_json(
                    "/api/v1/mood-analyses/preview",
                    {"model_code": "text_mood", "mode": mode, "text": text},
                )
                st.json(preview)
            except (HTTPError, URLError) as exc:
                show_api_error(exc)
    with preview_cols[1]:
        if st.button("Create async classification"):
            if not st.session_state["token"]:
                st.warning("Login or paste a token first.")
            else:
                try:
                    created = post_json(
                        "/api/v1/mood-analyses",
                        {"model_code": "text_mood", "mode": mode, "text": text},
                        st.session_state["token"],
                    )
                    st.json(created)
                except (HTTPError, URLError) as exc:
                    show_api_error(exc)

with analytics_tab:
    token = st.session_state["token"]
    if not token:
        st.info("Login or paste a token to view account analytics.")
    else:
        cols = st.columns(3)
        with cols[0]:
            st.subheader("Balance")
            st.json(fetch_json("/api/v1/wallet/balance", token))
        with cols[1]:
            st.subheader("Summary")
            st.json(fetch_json("/api/v1/insights/overview", token))
        with cols[2]:
            st.subheader("Usage")
            st.json(fetch_json("/api/v1/insights/usage", token))

        st.subheader("Label distribution")
        st.json(fetch_json("/api/v1/insights/label-breakdown", token))

        st.subheader("Mood trends")
        st.json(fetch_json("/api/v1/insights/mood-trends", token))

        st.subheader("Recent classifications")
        st.json(fetch_json("/api/v1/mood-analyses?limit=10", token))

        st.subheader("Billing transactions")
        st.json(fetch_json("/api/v1/wallet/transactions", token))
