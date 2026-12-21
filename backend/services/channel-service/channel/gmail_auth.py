"""One-time Gmail authorisation, run on your own computer (not in Docker):

    poetry run python backend/services/channel-service/channel/gmail_auth.py

1. In Google Cloud Console: create a project, enable "Gmail API", create an
   OAuth client of type "Desktop app", download it as secrets/gmail_credentials.json
2. Run this script: a browser opens, you accept, and secrets/gmail_token.json
   is written. The channel-service reads that token. Both files are gitignored.
"""

from pathlib import Path

SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]  # read, mark read, send


def main() -> None:
    from google_auth_oauthlib.flow import InstalledAppFlow

    flow = InstalledAppFlow.from_client_secrets_file("secrets/gmail_credentials.json", SCOPES)
    creds = flow.run_local_server(port=0)
    Path("secrets").mkdir(exist_ok=True)
    Path("secrets/gmail_token.json").write_text(creds.to_json())
    print("Token saved to secrets/gmail_token.json")


if __name__ == "__main__":
    main()
