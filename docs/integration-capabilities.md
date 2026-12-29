# Email and calendar capabilities

The catalog includes five integrations under `org.amcap`.

## Environment keys

The manifests declare these keys. Required credentials have no package default.
Optional settings use the package default unless the user supplies an override.
Studio shows key names, status and default presence.

| Key | Used by | Status | Package default |
| --- | --- | --- | --- |
| `AMCAP_MAIL_USER` | All email capabilities | Required credential | None |
| `AMCAP_MAIL_PASSWORD` | All email capabilities | Required credential | None |
| `AMCAP_IMAP_HOST` | Email search and read | Optional | Gmail IMAP host |
| `AMCAP_IMAP_PORT` | Email search and read | Optional | 993 |
| `AMCAP_SMTP_HOST` | Email send | Optional | Gmail SMTP host |
| `AMCAP_SMTP_PORT` | Email send | Optional | 465 |
| `AMCAP_CALENDAR_TOKEN` | Calendar list and create | Required credential | None |
| `AMCAP_CALENDAR_URL` | Calendar list and create | Optional | Google Calendar API |

The host and URL settings accept the supported provider endpoint or a local
test endpoint. The other 25 catalog capabilities declare no environment keys.

| Capability | Purpose |
| --- | --- |
| `email-search` | Search Gmail inbox text and return message UIDs and headers. |
| `email-read` | Read the text of a message by UID. |
| `email-send` | Send a message to one recipient after confirming its contents. |
| `calendar-list` | List events from the primary Google Calendar within a time range. |
| `calendar-create` | Create a primary calendar event after confirming its details. |

## Configure a user

Install the capability with `amcap install org.amcap.email-search --user <id>`.
Set `AMCAP_MAIL_USER` and `AMCAP_MAIL_PASSWORD` in the user's AMCAP secret
store for mail capabilities. The mail integration uses Gmail IMAP and SMTP.
Calendar capabilities require `AMCAP_CALENDAR_TOKEN`, a Google Calendar access
token with the permissions needed for the requested operation. Supply a current
token through the same secret store. The capability does not refresh tokens.

For example, use `amcap env set KEY=VALUE --user <id>` to configure a value,
or use Web Studio's User secrets view. Repeat for each required key. Never put
real credentials in package defaults or source files.

In Auto Mode, the agent can install a matching package after permission approval.
In Manual Mode, install and configure the package before going offline. These
integrations still need their external services to perform their work.

## Test locally

The integration lifecycle test runs a temporary external agent against local
mail and calendar fixtures. It checks both modes and verifies outgoing messages
and created events in the fixture.

```bash
python -m pytest tests/test_integration_catalog.py -q
```

The fixture uses synthetic credentials and does not send real email or create
real calendar events. Live provider access depends on the user's account and
current credentials.
