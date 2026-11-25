# Roadmap

## Done

- **0.1**: a read-only MCP server for one student account. One tool per
  section ([tools.md](tools.md)), attachments, "what is new" overview, sign-in
  over HTTP, Docker image, and a read-only REST API ([api.md](api.md)).
- **0.2**: `download_attachment` returns a download link, so a remote
  assistant and the user can get the file itself.
- **0.2.1**: attendance includes Fridays and days without lessons; grades say
  what they are for; grades and messages link back to the register.

## Next

Problems seen in real use, most painful first:

| Problem | Plan |
|---|---|
| The first request after a long pause sometimes fails with "unknown layout" and works when repeated | Retry once, and save the unrecognized page for diagnosis |
| Tasks inside a PDF as pictures are invisible; old `.doc` files cannot be read | Return PDF pages as images |
| Only grades and messages link back to the register | Add the record's address to homework, exams and events |
| Long lists are cut off by the client; averages must be worked out by hand | A per-subject grade summary and shorter rows |
| Teachers appear twice, as "first last" and "last first" | One name form |
| A substituted lesson does not show the original subject and teacher | Join the substitution into the timetable row |
| Exam topics are cut and cannot be read in full | A detail tool or the full text |

## Later

| What | Why it waits |
|---|---|
| History: grade changes over time, trends | Needs real use to show which questions matter |
| Parent accounts | No test account yet |
| Teacher accounts | Needs a teacher willing to help |
| Many users with a web interface | Storing other people's school passwords is a separate security and legal project |
| PyPI package | Docker and `uv` cover current use |

## Not planned

Sending messages or homework (see [ADR-0003](adr/0003-read-only.md)),
bypassing two-factor sign-in, guessing record IDs, reading other students'
data, and anything the account cannot see in the browser.
