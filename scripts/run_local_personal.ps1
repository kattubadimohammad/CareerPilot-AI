# Launch CareerPilot's private personal workspace on this computer only.
# Set CAREERPILOT_STORAGE_BACKEND=postgresql and CAREERPILOT_DATABASE_URL
# in this PowerShell window before running this script if using Neon.
$env:CAREERPILOT_LOCAL_OWNER_MODE = "true"
$env:STREAMLIT_SERVER_ADDRESS = "127.0.0.1"
python -m streamlit run app.py
