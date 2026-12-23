"""One-time Gmail authorisation, run on your own computer (not in Docker):

    poetry run python backend/services/channel-service/channel/gmail_auth.py

1. In Google Cloud Console: create a project, enable "Gmail API", create an
   OAuth client of type "Desktop app", download it as secrets/gmail_credentials.json
2. Run this script: a browser opens, you accept, and secrets/gmail_token.json
   is written. The channel-service reads that token. Both files are gitignored.
"""

from pathlib import Path

SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]  # read, label imports, send approved replies


def main() -> None:
    from google_auth_oauthlib.flow import InstalledAppFlow

    credentials = Path("secrets/gmail_credentials.json")
    if not credentials.is_file():
        raise SystemExit("Download a Google OAuth Desktop app client to secrets/gmail_credentials.json first.")
    flow = InstalledAppFlow.from_client_secrets_file(str(credentials), SCOPES)
    if flow.client_type != "installed":
        raise SystemExit("Use a Google OAuth client of type Desktop app.")
    creds = flow.run_local_server(port=0, prompt="consent")
    if not creds.refresh_token:
        raise SystemExit("Google did not return a refresh token. Authorize the Desktop app again.")
    Path("secrets/gmail_token.json").write_text(creds.to_json(), encoding="utf-8")
    print("Token saved to secrets/gmail_token.json")


if __name__ == "__main__":
    main()
