import google.auth
from google.auth.transport.requests import Request

creds, project_id = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
if not creds.valid:
    creds.refresh(Request())

print("OK")
print("project_id:", project_id)
print("service_account:", getattr(creds, "service_account_email", "unknown"))