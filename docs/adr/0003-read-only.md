# ADR-0003: Read-only, with sensitive account pages left out

**Status:** accepted, 2026-11-23

## Decision

No tool changes anything on the school account. The excluded operations in
[http-reference.md](../http-reference.md) are never called. Profile, devices,
login history and payments are not exposed as tools.

One side effect is accepted: `get_message` opens the message body, which can
mark the message as read. The tool description says so.

## Why

- A model acting on a real school account by mistake (sending a message,
  submitting homework, accepting a declaration) cannot be undone.
- The excluded pages answer no school question and hold the most sensitive
  data on the account.

## Cost

- Unread markers in the web interface stop being reliable once the server
  reads messages.
- Replying and submitting still require the browser.
