# BatchClean

A browser-based tool to clean payment batch CSV files by removing `chargedBack` and `failed` records found in reconciliation files.

## Features

- Select client (All-in-One Tenant 1 & 2, Holborn, Dekax)
- Upload master batch file + multiple reconciliation files
- **Automatic tenant ID validation** — warns if recon files belong to the wrong client
- Shows record counts and EUR volume before and after cleaning
- One-click CSV download of the cleaned batch

## Deployment (Streamlit Cloud)

1. Fork or push this folder to a GitHub repository
2. Go to [share.streamlit.io](https://share.streamlit.io) → **New app**
3. Connect your GitHub account and select the repo
4. Set **Main file path** to `app.py`
5. Click **Deploy** — the app will be live in ~1 minute

## Local use

```bash
pip install -r requirements.txt
streamlit run app.py
```
