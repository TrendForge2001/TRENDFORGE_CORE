"""Kite-window controls for reviewed delivery limit orders."""

import streamlit as st

from webapp.api_client import ApiError
from webapp.ui import render_api_error


def render_manual_order(client, unlock):
    with st.expander("Manual live order"):
        st.caption("NSE delivery limit orders during the regular market session.")
        with st.form("manual_kite_review"):
            symbol = st.text_input("NSE symbol")
            side = st.radio("Side", ("BUY", "SELL"), horizontal=True)
            quantity = st.number_input("Order quantity", min_value=1, step=1)
            price = st.text_input("Limit price (₹)")
            review = st.form_submit_button("Review live order")
        if review:
            st.session_state.pop("manual_kite_draft", None)
            st.session_state.pop("manual_kite_receipt", None)
            try:
                st.session_state["manual_kite_draft"] = client.post_json(
                    "/workspace/kite/manual/review",
                    {
                        "unlock": unlock,
                        "order": {
                            "symbol": symbol.strip().upper(),
                            "side": side,
                            "quantity": int(quantity),
                            "limit_price": price.strip(),
                        },
                    },
                )
            except ApiError as exc:
                render_api_error(exc, title="Live order review unavailable")
        draft = st.session_state.get("manual_kite_draft")
        if draft:
            st.warning(
                f"Live {draft['side']} · {draft['symbol']} · "
                f"{draft['quantity']} shares "
                f"· ₹{draft['limit_price']} limit · "
                f"₹{draft['max_order_value']} order value"
            )
            st.caption("CNC delivery order. Manage fills and cancellation in Kite.")
            with st.form("manual_kite_confirm_" + draft["intent_id"]):
                confirmed = st.checkbox("I confirm this live order")
                send = st.form_submit_button("Submit live order")
            if send and confirmed:
                try:
                    st.session_state["manual_kite_receipt"] = client.post_json(
                        "/workspace/kite/manual/submit",
                        {
                            "unlock": unlock,
                            "intent_id": draft["intent_id"],
                            "confirmed": True,
                        },
                    )
                    st.session_state.pop("manual_kite_draft", None)
                except ApiError as exc:
                    render_api_error(exc, title="Live order submission")
            elif send:
                st.warning("Confirm the reviewed order before submitting.")
        receipt = st.session_state.get("manual_kite_receipt")
        if receipt:
            status = receipt["status"]
            st.write("Order status", status.replace("_", " ").title())
            if receipt.get("broker_order_id"):
                st.write("Kite order ID", receipt["broker_order_id"])
            if receipt.get("reason"):
                st.write("Broker response", receipt["reason"].replace("_", " ").title())
            if status in {"unknown", "submitting"}:
                st.warning("Check the Kite order book before submitting another order.")
