# Local sign-in for the generated stack. Rendered by the Dex image's
# entrypoint when the container starts: the password and client secret
# arrive as Compose secrets and only their bcrypt hash and value reach the
# rendered file, which lives in the container's temporary filesystem.
issuer: {{ getenv "PHLO_SIGN_IN_ISSUER" }}
storage:
  type: sqlite3
  config:
    file: /var/dex/dex.db
web:
  http: 0.0.0.0:5556
expiry:
  idTokens: {{ getenv "PHLO_SIGN_IN_EXPIRY" "1h" }}
  refreshTokens:
    validIfNotUsedFor: {{ getenv "PHLO_SIGN_IN_SESSION_IDLE" "168h" }}
oauth2:
  skipApprovalScreen: true
  # Lets `phlo services start` check the API as the local user.
  passwordConnector: local
enablePasswordDB: true
frontend:
  issuer: Phlo
staticClients:
  - id: {{ getenv "PHLO_SIGN_IN_CLIENT_ID" "phlo" }}
    name: Phlo
    secret: {{ file.Read "/run/secrets/oauth2_proxy_client_secret" | strings.TrimSpace | data.ToJSON }}
    redirectURIs:
{{- range (getenv "PHLO_SIGN_IN_REDIRECT_URIS" | strings.Split ",") }}
{{- if . }}
      - {{ . | strings.TrimSpace | data.ToJSON }}
{{- end }}
{{- end }}
staticPasswords:
  - email: {{ getenv "PHLO_SIGN_IN_EMAIL" "admin@phlo.localhost" | data.ToJSON }}
    username: {{ getenv "PHLO_SIGN_IN_EMAIL" "admin@phlo.localhost" | data.ToJSON }}
    userID: local-admin
    hash: {{ file.Read "/run/secrets/phlo_sign_in_password" | strings.TrimSpace | crypto.Bcrypt | data.ToJSON }}
