import streamlit as st
import pandas as pd
import io
from datetime import datetime

# ─── Page Config ──────────────────────────────────────────────────────────────

st.set_page_config(
    page_title="BatchClean",
    page_icon="🧹",
    layout="centered",
)

# ─── Client Config ────────────────────────────────────────────────────────────

SH_COLUMNS = [
    "mandateId", "paymentId", "gateway", "iban", "bic", "amount",
    "currencyCode", "softDescriptor", "firstName", "lastName",
    "streetName", "houseNumber", "postalCode", "city", "countryCode",
    "remoteIp", "emailAddress", "scottyTenantId",
]

CLIENTS = {
    "All-in-One (Tenant 1)": {
        "tenant_id": "df735cc463407c7e4b32dc368387880b",
        "gateway": "shfinancial",
        "id_col": "paymentId",
        "recon_tenant_col": "scottyTenantId",
        "recon_state_col": "state",
        "states_to_remove": ["chargedBack", "failed"],
    },
    "All-in-One (Tenant 2)": {
        "tenant_id": "3c0df1897ae7cfe4ecff9375c9feb053",
        "gateway": "shfinancial",
        "id_col": "paymentId",
        "recon_tenant_col": "scottyTenantId",
        "recon_state_col": "state",
        "states_to_remove": ["chargedBack", "failed"],
    },
    "Holborn": {
        "tenant_id": "f33d2a86fc447b42dde3dfe49b2cd739",
        "gateway": "shfinancial",
        "id_col": "paymentId",
        "recon_tenant_col": "scottyTenantId",
        "recon_state_col": "state",
        "states_to_remove": ["chargedBack", "failed"],
    },
    "Dekax": {
        "tenant_id": "af2047ce246a6044236005780117294c",
        "gateway": "shfinancial",
        "id_col": "paymentId",
        "recon_tenant_col": "scottyTenantId",
        "recon_state_col": "state",
        "states_to_remove": ["chargedBack", "failed"],
    },
}

# ─── Helpers ──────────────────────────────────────────────────────────────────

def read_uploaded_csv(uploaded_file):
    content = uploaded_file.read()
    for sep in [",", ";"]:
        try:
            df = pd.read_csv(io.BytesIO(content), dtype=str, sep=sep, on_bad_lines="skip")
            if len(df.columns) > 1:
                return df
        except Exception:
            pass
    return pd.read_csv(io.BytesIO(content), dtype=str, on_bad_lines="skip")

def eur(cents_series):
    return pd.to_numeric(cents_series, errors="coerce").sum() / 100

def fmt_eur(value):
    return f"€{value:,.2f}"

def fmt_num(value):
    return f"{value:,}"

def make_report_csv(
    client_name, tenant_id, master_file_name, recon_file_names,
    original_count, removed_count, clean_count,
    original_vol, clean_vol, state_counts,
    wrong_tenant_records, removed_ids,
    client_removed_count=0, client_remove_col=None
):
    lines = []
    lines.append("BatchClean Report")
    lines.append(f"Generated,{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append("")
    lines.append("CLIENT DETAILS")
    lines.append(f"Client,{client_name}")
    lines.append(f"Tenant ID,{tenant_id}")
    lines.append("")
    lines.append("FILES PROCESSED")
    lines.append(f"Master file,{master_file_name}")
    lines.append(f"Reconciliation files ({len(recon_file_names)}),{' | '.join(recon_file_names)}")
    lines.append("")
    lines.append("SUMMARY")
    lines.append(f"Original records,{original_count:,}")
    lines.append(f"Records removed,{removed_count:,}")
    lines.append(f"Clean records,{clean_count:,}")
    if original_vol is not None:
        lines.append(f"Original volume,{fmt_eur(original_vol)}")
    if clean_vol is not None:
        lines.append(f"Clean volume,{fmt_eur(clean_vol)}")
    if wrong_tenant_records > 0:
        lines.append(f"Recon records excluded (wrong tenant),{wrong_tenant_records:,}")
    if client_removed_count > 0:
        lines.append(f"Removed by client list,{client_removed_count:,}")
        lines.append(f"Client list matched on,{client_remove_col}")
    lines.append("")
    lines.append("REMOVED BY STATE")
    for state, count in state_counts.items():
        lines.append(f"{state},{count:,}")
    lines.append("")
    lines.append("REMOVED PAYMENT IDs")
    lines.append("paymentId")
    for rid in sorted(removed_ids):
        lines.append(rid)
    return "\n".join(lines).encode("utf-8")


def find_best_match_col(remove_df_cols, master_cols):
    """
    Given columns in the client remove-list file and the master file,
    suggest the best column pair to match on.
    Returns list of (remove_col, master_col, label) tuples.
    """
    master_lower = {c.lower().strip(): c for c in master_cols}
    suggestions = []
    seen = set()

    # Direct name matches first
    for rc in remove_df_cols:
        rl = rc.lower().strip()
        if rl in master_lower:
            mc = master_lower[rl]
            key = (rc, mc)
            if key not in seen:
                suggestions.append((rc, mc, f"{rc} → {mc} (exact match)"))
                seen.add(key)

    # Common synonym pairs
    synonyms = [
        (["paymentid", "payment_id", "payment id", "transaction id", "transactionid", "id", "ref", "reference"],
         ["paymentid"]),
        (["mandateid", "mandate_id", "mandate id", "mandate", "sepa mandate"],
         ["mandateid"]),
        (["iban"],
         ["iban"]),
        (["order_no", "order no", "orderno", "order number", "bestellnummer"],
         ["paymentid", "mandateid"]),
        (["email", "emailaddress", "e-mail", "mail"],
         ["emailaddress"]),
        (["name", "fullname", "full name", "kunde", "customer"],
         ["lastname", "firstname"]),
    ]
    for src_syns, tgt_syns in synonyms:
        for rc in remove_df_cols:
            if rc.lower().strip() in src_syns:
                for ts in tgt_syns:
                    if ts in master_lower:
                        mc = master_lower[ts]
                        key = (rc, mc)
                        if key not in seen:
                            suggestions.append((rc, mc, f"{rc} → {mc} (synonym match)"))
                            seen.add(key)

    return suggestions


def normalize_append_file(raw_df, cfg):
    """
    Try to map columns from an incoming client file to the standard SH Financial
    18-column format. Returns (mapped_df, warnings_list).
    """
    warnings = []
    out = pd.DataFrame()

    cols_lower = {c.lower().strip(): c for c in raw_df.columns}

    def find_col(*candidates):
        for c in candidates:
            if c.lower() in cols_lower:
                return cols_lower[c.lower()]
        return None

    # Mapping: target → list of possible source names (case-insensitive)
    mapping = {
        "mandateId":      ["mandateid", "mandate_id", "mandate id", "sepa mandate", "mandatereference"],
        "paymentId":      ["paymentid", "payment_id", "payment id", "transaction id", "transactionid", "id"],
        "iban":           ["iban"],
        "bic":            ["bic", "swift", "bic/swift"],
        "amount":         ["amount", "betrag", "cents", "amount (cents)"],
        "currencyCode":   ["currencycode", "currency", "currency code", "währung"],
        "softDescriptor": ["softdescriptor", "soft descriptor", "descriptor", "description", "verwendungszweck", "reference"],
        "firstName":      ["firstname", "first name", "vorname", "givenname", "given name"],
        "lastName":       ["lastname", "last name", "nachname", "familyname", "family name", "name"],
        "streetName":     ["streetname", "street name", "street", "strasse", "straße", "address"],
        "houseNumber":    ["housenumber", "house number", "hausnummer", "house no", "no"],
        "postalCode":     ["postalcode", "postal code", "zip", "plz", "postcode", "zipcode"],
        "city":           ["city", "stadt", "town", "ort"],
        "countryCode":    ["countrycode", "country code", "country", "land"],
        "remoteIp":       ["remoteip", "remote ip", "ip", "ip address"],
        "emailAddress":   ["emailaddress", "email address", "email", "e-mail", "mail"],
    }

    for target, candidates in mapping.items():
        src = find_col(*candidates)
        if src:
            out[target] = raw_df[src].astype(str).str.strip()
        else:
            out[target] = ""
            warnings.append(f"Column `{target}` not found — left blank")

    # Always overwrite gateway and tenantId with correct values
    out["gateway"] = cfg["gateway"]
    out["scottyTenantId"] = cfg["tenant_id"]

    # Reorder to standard
    out = out[SH_COLUMNS]
    return out, warnings


# ─── UI ───────────────────────────────────────────────────────────────────────

st.title("🧹 BatchClean")
st.markdown("Clean payment batch files by removing `chargedBack` and `failed` records.")
st.divider()

# Step 1: Client selection
st.subheader("Step 1 — Select Client")
client_name = st.selectbox("Client", list(CLIENTS.keys()), label_visibility="collapsed")
cfg = CLIENTS[client_name]

st.info(
    f"**{client_name}**  \n"
    f"Tenant ID: `{cfg['tenant_id']}`  \n"
    f"Gateway: `{cfg['gateway']}`  \n"
    f"Removes states: `{'`, `'.join(cfg['states_to_remove'])}`"
)

st.divider()

# Step 2: Upload master batch
st.subheader("Step 2 — Upload Master Batch File")
st.caption("The main payment batch CSV from last month's beginning.")
master_file = st.file_uploader(
    "Master batch file", type=["csv"], key="master",
    label_visibility="collapsed"
)

master_ok = False
master_df = None

if master_file:
    try:
        master_df = read_uploaded_csv(master_file)
        id_col = cfg["id_col"]
        tenant_col = cfg["recon_tenant_col"]

        if id_col not in master_df.columns:
            st.error(f"Column `{id_col}` not found in master file. Columns: {list(master_df.columns)}")
        else:
            master_df[id_col] = master_df[id_col].astype(str).str.strip()

            tenant_warnings = []
            if tenant_col in master_df.columns:
                master_tenants = master_df[tenant_col].dropna().str.strip().unique().tolist()
                wrong = [t for t in master_tenants if t != cfg["tenant_id"]]
                if wrong:
                    tenant_warnings.append(
                        f"⚠️ Master file contains unexpected tenant IDs: `{'`, `'.join(wrong)}`"
                    )

            vol = eur(master_df["amount"]) if "amount" in master_df.columns else None

            col1, col2 = st.columns(2)
            col1.metric("Records", fmt_num(len(master_df)))
            if vol is not None:
                col2.metric("Volume", fmt_eur(vol))

            if tenant_warnings:
                for w in tenant_warnings:
                    st.warning(w)
            else:
                st.success("✔ Tenant ID confirmed in master file")

            master_ok = True

    except Exception as e:
        st.error(f"Could not read master file: {e}")

st.divider()

# Step 3: Upload reconciliation files
st.subheader("Step 3 — Upload Reconciliation Files")
st.caption("Upload all reconciliation files. You can select multiple at once.")
recon_files = st.file_uploader(
    "Reconciliation files", type=["csv"], accept_multiple_files=True,
    key="recon", label_visibility="collapsed"
)

recon_ok = False
recon_df = None
wrong_tenant_records = 0
correct_tenant_records = 0

if recon_files:
    frames = []
    errors = []
    for f in recon_files:
        try:
            df = read_uploaded_csv(f)
            frames.append(df)
        except Exception as e:
            errors.append(f"{f.name}: {e}")

    if errors:
        for err in errors:
            st.warning(f"Could not read: {err}")

    if frames:
        recon_all = pd.concat(frames, ignore_index=True)
        tenant_col = cfg["recon_tenant_col"]
        expected = cfg["tenant_id"]

        st.write(f"**{len(recon_files)} file(s) loaded — {fmt_num(len(recon_all))} total recon records**")

        if tenant_col in recon_all.columns:
            recon_all[tenant_col] = recon_all[tenant_col].astype(str).str.strip()
            all_tenants = recon_all[tenant_col].dropna().unique().tolist()
            wrong_tenants = [t for t in all_tenants if t != expected and t != "nan"]

            if wrong_tenants:
                st.error(
                    f"🚫 **Wrong reconciliation files detected!**\n\n"
                    f"These tenant IDs are present but do NOT match **{client_name}**:\n\n"
                    + "\n".join([f"- `{t}`" for t in wrong_tenants])
                    + f"\n\nExpected: `{expected}`\n\n"
                    f"Records from wrong tenants will be **excluded** automatically."
                )
            else:
                st.success(f"✔ All recon files match tenant ID for {client_name}")

            recon_df = recon_all[recon_all[tenant_col] == expected].copy()
            wrong_tenant_records = len(recon_all) - len(recon_df)
            correct_tenant_records = len(recon_df)

            col1, col2 = st.columns(2)
            col1.metric("Matching tenant records", fmt_num(correct_tenant_records))
            if wrong_tenant_records > 0:
                col2.metric("Excluded (wrong tenant)", fmt_num(wrong_tenant_records), delta_color="inverse")
        else:
            st.warning(f"Column `{tenant_col}` not found — skipping tenant validation.")
            recon_df = recon_all

        recon_ok = True

st.divider()

# Step 4 (optional): Append new records
st.subheader("Step 4 — Append New Records (Optional)")
st.caption(
    "Upload a fresh file from the client with new records to add. "
    "Columns will be auto-mapped to the standard format. "
    "Tenant ID and gateway are filled in automatically."
)

append_file = st.file_uploader(
    "New records file (optional)", type=["csv"], key="append",
    label_visibility="collapsed"
)

append_df_mapped = None
append_warnings = []

if append_file:
    try:
        raw_append = read_uploaded_csv(append_file)
        st.write(f"**{fmt_num(len(raw_append))} new records found** — mapping columns…")

        append_df_mapped, append_warnings = normalize_append_file(raw_append, cfg)

        if append_warnings:
            with st.expander(f"⚠️ {len(append_warnings)} columns not found (left blank)"):
                for w in append_warnings:
                    st.write(f"- {w}")

        # Preview
        append_vol = eur(append_df_mapped["amount"]) if "amount" in append_df_mapped.columns else None
        col1, col2 = st.columns(2)
        col1.metric("New records to append", fmt_num(len(append_df_mapped)))
        if append_vol is not None and append_vol > 0:
            col2.metric("Append volume", fmt_eur(append_vol))

        st.success(f"✔ Columns mapped — `gateway` set to `{cfg['gateway']}`, `scottyTenantId` set to `{cfg['tenant_id']}`")

        with st.expander("Preview mapped columns"):
            st.dataframe(append_df_mapped.head(5), use_container_width=True)

    except Exception as e:
        st.error(f"Could not process append file: {e}")

st.divider()

# Step 5 (optional): Client remove list
st.subheader("Step 5 — Client Remove List (Optional)")
st.caption(
    "Upload a list sent by the client of people who cancelled directly. "
    "Any format is fine — you choose which column to match against the master batch."
)

client_remove_file = st.file_uploader(
    "Client remove list (optional)", type=["csv", "xlsx", "xls"], key="client_remove",
    label_visibility="collapsed"
)

client_remove_ids = set()
client_remove_col_master = None
client_remove_count_matched = 0
client_remove_df = None

if client_remove_file and master_df is not None:
    try:
        fname = client_remove_file.name.lower()
        if fname.endswith(".xlsx") or fname.endswith(".xls"):
            client_remove_df = pd.read_excel(client_remove_file, dtype=str)
        else:
            client_remove_df = read_uploaded_csv(client_remove_file)

        client_remove_df = client_remove_df.dropna(how="all")
        st.write(f"**{fmt_num(len(client_remove_df))} rows in client remove list**")
        st.write(f"Columns found: {', '.join([f'`{c}`' for c in client_remove_df.columns])}")

        # Auto-suggest match columns
        suggestions = find_best_match_col(list(client_remove_df.columns), list(master_df.columns))

        # Build selectbox options: suggested first, then all combos
        all_remove_cols = list(client_remove_df.columns)
        all_master_cols = list(master_df.columns)

        st.markdown("**Match column in remove list →**")
        col_a, col_b = st.columns(2)

        # Pre-select best suggestion if available
        default_rc = suggestions[0][0] if suggestions else all_remove_cols[0]
        default_mc = suggestions[0][1] if suggestions else all_master_cols[0]

        remove_list_col = col_a.selectbox(
            "Column in client remove list",
            all_remove_cols,
            index=all_remove_cols.index(default_rc) if default_rc in all_remove_cols else 0,
            key="remove_list_col"
        )
        master_match_col = col_b.selectbox(
            "Match against column in master",
            all_master_cols,
            index=all_master_cols.index(default_mc) if default_mc in all_master_cols else 0,
            key="master_match_col"
        )

        if suggestions:
            st.caption(f"💡 Auto-suggested: **{suggestions[0][2]}**")

        # Preview match
        remove_vals = set(
            client_remove_df[remove_list_col].dropna().astype(str).str.strip()
        )
        master_vals = set(
            master_df[master_match_col].dropna().astype(str).str.strip()
        )
        matched_preview = remove_vals & master_vals

        col1, col2 = st.columns(2)
        col1.metric("Values in remove list", fmt_num(len(remove_vals)))
        col2.metric("Matched in master", fmt_num(len(matched_preview)),
                    delta=f"-{len(matched_preview)}" if matched_preview else None,
                    delta_color="inverse")

        if not matched_preview:
            st.warning("⚠️ No matches found — check that you selected the right columns.")
        else:
            st.success(f"✔ {fmt_num(len(matched_preview))} records will be removed using this list")
            client_remove_ids = remove_vals
            client_remove_col_master = master_match_col
            client_remove_count_matched = len(matched_preview)

    except Exception as e:
        st.error(f"Could not read client remove list: {e}")

elif client_remove_file and master_df is None:
    st.warning("Upload the master batch file first (Step 2) before the client remove list.")

st.divider()

# Step 6: Process
st.subheader("Step 6 — Clean & Download")

process_ready = master_ok and recon_ok and master_df is not None and recon_df is not None

if not process_ready:
    st.caption("Complete steps 1–3 above to enable cleaning.")
    st.button("🧹 Clean Batch", disabled=True)
else:
    if st.button("🧹 Clean Batch", type="primary"):
        with st.spinner("Processing…"):
            id_col = cfg["id_col"]
            state_col = cfg["recon_state_col"]
            states_to_remove = cfg["states_to_remove"]

            if state_col not in recon_df.columns:
                st.error(f"State column `{state_col}` not found in recon files.")
                st.stop()

            recon_df[state_col] = recon_df[state_col].astype(str).str.strip()
            recon_df[id_col] = recon_df[id_col].astype(str).str.strip()

            remove_ids = set()
            state_counts = {}
            for state in states_to_remove:
                ids = set(
                    recon_df[recon_df[state_col] == state][id_col]
                    .dropna().str.strip()
                )
                state_counts[state] = len(ids)
                remove_ids |= ids

            master_df[id_col] = master_df[id_col].astype(str).str.strip()
            cleaned = master_df[~master_df[id_col].isin(remove_ids)].copy()

            # Apply client remove list if provided
            client_removed_count = 0
            if client_remove_ids and client_remove_col_master:
                before = len(cleaned)
                cleaned[client_remove_col_master] = cleaned[client_remove_col_master].astype(str).str.strip()
                cleaned = cleaned[~cleaned[client_remove_col_master].isin(client_remove_ids)].copy()
                client_removed_count = before - len(cleaned)

            # Append new records if provided
            if append_df_mapped is not None:
                cleaned = pd.concat([cleaned, append_df_mapped], ignore_index=True)

            removed_count = len(master_df) - (len(cleaned) - (len(append_df_mapped) if append_df_mapped is not None else 0)) - client_removed_count
            original_vol = eur(master_df["amount"]) if "amount" in master_df.columns else None
            # Volume of cleaned master only (before append)
            cleaned_master_only = master_df[~master_df[id_col].isin(remove_ids)]
            clean_vol = eur(cleaned_master_only["amount"]) if "amount" in cleaned_master_only.columns else None
            final_vol = eur(cleaned["amount"]) if "amount" in cleaned.columns else None

            matched_removed = set(master_df[id_col]) & remove_ids

        # Results
        st.success("✅ Batch cleaned successfully!")
        st.divider()

        base_clean_count = len(master_df) - removed_count
        col1, col2, col3 = st.columns(3)
        col1.metric("Original", fmt_num(len(master_df)))
        col2.metric("Removed", fmt_num(removed_count),
                    delta=f"-{removed_count}", delta_color="inverse")
        col3.metric("Clean", fmt_num(base_clean_count))

        if append_df_mapped is not None:
            st.info(f"➕ **{fmt_num(len(append_df_mapped))} new records appended** → Final total: **{fmt_num(len(cleaned))} records**")

        if original_vol is not None and clean_vol is not None:
            col1b, col2b = st.columns(2)
            col1b.metric("Original Volume", fmt_eur(original_vol))
            if append_df_mapped is not None and final_vol is not None:
                col2b.metric("Final Volume (incl. appended)", fmt_eur(final_vol))
            else:
                col2b.metric("Clean Volume", fmt_eur(clean_vol))

        st.markdown("**Removed by state (reconciliation):**")
        for state, count in state_counts.items():
            st.write(f"- `{state}`: {fmt_num(count)} records")

        if client_removed_count > 0:
            st.markdown(f"**Removed by client list:** {fmt_num(client_removed_count)} records "
                        f"(matched on `{client_remove_col_master}`)")

        if wrong_tenant_records > 0:
            st.warning(
                f"ℹ️ {fmt_num(wrong_tenant_records)} recon records from wrong tenants were excluded before processing."
            )

        # Downloads
        st.divider()
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        safe_name = client_name.lower().replace(" ", "_").replace("(", "").replace(")", "")

        # Build removed records dataframe
        recon_removed_df = master_df[master_df[id_col].isin(matched_removed)].copy()
        recon_removed_df["_removed_reason"] = recon_removed_df[id_col].map(
            lambda pid: next(
                (state for state in states_to_remove
                 if pid in set(recon_df[recon_df[state_col] == state][id_col].astype(str).str.strip())),
                "recon"
            )
        )

        client_removed_df = pd.DataFrame()
        if client_remove_ids and client_remove_col_master:
            client_removed_df = master_df[
                master_df[client_remove_col_master].astype(str).str.strip().isin(client_remove_ids)
                & ~master_df[id_col].isin(matched_removed)  # avoid double-counting
            ].copy()
            client_removed_df["_removed_reason"] = "client_request"

        all_removed_df = pd.concat([recon_removed_df, client_removed_df], ignore_index=True)

        col_a, col_b = st.columns(2)

        # Cleaned CSV
        out_filename = f"{safe_name}_cleaned_{timestamp}.csv"
        csv_bytes = cleaned.to_csv(index=False).encode("utf-8")
        col_a.download_button(
            label="⬇️ Download Cleaned CSV",
            data=csv_bytes,
            file_name=out_filename,
            mime="text/csv",
            type="primary",
            use_container_width=True,
        )

        # Report CSV
        report_filename = f"{safe_name}_report_{timestamp}.csv"
        recon_names = [f.name for f in recon_files] if recon_files else []
        report_bytes = make_report_csv(
            client_name=client_name,
            tenant_id=cfg["tenant_id"],
            master_file_name=master_file.name,
            recon_file_names=recon_names,
            original_count=len(master_df),
            removed_count=removed_count,
            clean_count=base_clean_count,
            original_vol=original_vol,
            clean_vol=clean_vol,
            state_counts=state_counts,
            wrong_tenant_records=wrong_tenant_records,
            removed_ids=matched_removed,
            client_removed_count=client_removed_count,
            client_remove_col=client_remove_col_master,
        )
        col_b.download_button(
            label="📄 Download Report",
            data=report_bytes,
            file_name=report_filename,
            mime="text/csv",
            use_container_width=True,
        )

        # Removed records CSV (full rows from master)
        if len(all_removed_df) > 0:
            removed_filename = f"{safe_name}_removed_{timestamp}.csv"
            removed_bytes = all_removed_df.to_csv(index=False).encode("utf-8")
            st.download_button(
                label=f"🗑️ Download Removed Records ({fmt_num(len(all_removed_df))} rows)",
                data=removed_bytes,
                file_name=removed_filename,
                mime="text/csv",
                use_container_width=True,
            )
            st.caption(
                "Removed records file contains the full original rows with an extra "
                "`_removed_reason` column (`chargedBack`, `failed`, or `client_request`)."
            )

        st.caption(
            f"Cleaned: `{out_filename}` — {fmt_num(len(cleaned))} records"
            + (f", {fmt_eur(final_vol)}" if final_vol else "")
        )

st.divider()
st.caption("BatchClean · Paygix · All data processed in-browser, nothing stored.")
