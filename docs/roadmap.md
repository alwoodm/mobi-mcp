# Roadmap

## Done

- **0.1**: a read-only MCP server for one student account. One tool per
  section ([tools.md](tools.md)), attachments, "what is new" overview, sign-in
  over HTTP, Docker image, and a read-only REST API ([api.md](api.md)).
- **0.2**: `download_attachment` returns a download link, so a remote
  assistant and the user can get the file itself.
- **0.2.1**: attendance includes Fridays and days without lessons; grades say
  what they are for; grades and messages link back to the register.
- **0.3**: PDF pages as images and old `.doc` files; a grade summary; links
  from homework, exams and events; full exam topics; substitutions name the
  lesson they replace; an unknown page is asked for again and saved.

## Next

Nothing is queued. New entries come from problems seen in real use.

## Later

| What | Why it waits |
|---|---|
| History: grade changes over time, trends | Needs real use to show which questions matter |
| Parent accounts | No test account yet |
| Teacher accounts | Needs a teacher willing to help |
| Many users with a web interface | Storing other people's school passwords is a separate security and legal project |

## Not planned

Sending messages or homework (see [ADR-0003](adr/0003-read-only.md)),
bypassing two-factor sign-in, guessing record IDs, reading other students'
data, and anything the account cannot see in the browser.
