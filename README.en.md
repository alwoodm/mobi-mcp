# mobi-mcp

[Polski](readme.md)

Ask your AI assistant about school and let it look the answer up in
mobiDziennik, a school register used in Poland:

- "What grade did I just get in Polish?"
- "What homework is due this week?"
- "Are there any substitutions tomorrow?"
- "Read the attachment from my form teacher's last message."

mobi-mcp is a small server that signs in to **your own student account** and
gives its data to an assistant (Claude, Cursor and other programs that speak
the [Model Context Protocol](https://modelcontextprotocol.io)). You run it
yourself, so your password and data stay with you.

> Unofficial and educational. Not affiliated with WizjaNet. Use it only with
> your own account, and check your school's and the vendor's terms yourself.

mobiDziennik has no public API. The server signs in like a browser, reads the
HTML pages, keeps a local copy in SQLite and offers the result as small,
filterable tools.

## Quick start

```yaml
services:
  mobi-mcp:
    image: ghcr.io/alwoodm/mobi-mcp:latest
    environment:
      MOBI_BASE_URL: https://your-school.mobidziennik.pl
      MOBI_LOGIN: your-login
      MOBI_PASSWORD: "your-password"
      MOBI_API_KEY: "paste-the-output-of-openssl-rand-hex-32"
      MOBI_PUBLIC_URL: https://mobi.example
    volumes:
      - mobi-data:/data
    restart: unless-stopped

volumes:
  mobi-data:
```

Save it as `compose.yaml`, fill in the values and run `docker compose up -d`.
The container publishes no port. Reach it at `http://mobi-mcp:8000` from a
tunnel or reverse proxy on the same Docker network, then point any MCP client
at `https://<your-address>/mcp`. Clients sign in through OAuth (the login page
asks for `MOBI_API_KEY`) or send `Authorization: Bearer <MOBI_API_KEY>`.

To build from source instead, clone the repository, copy `.env.example` to
`.env` and run `docker compose up -d --build`.

Full setup steps are in the Polish [readme.md](readme.md).

## Good to know

- It changes nothing. The server only reads. One exception: opening a message
  can mark it as read.
- One student account per installation. No parent or teacher accounts.
- No two-factor sign-in.

## Documentation

| Document | Content |
|---|---|
| [docs/tools.md](docs/tools.md) | The tools and their filters |
| [docs/api.md](docs/api.md) | The REST API endpoints |
| [docs/architecture.md](docs/architecture.md) | Modules, storage, authentication |
| [docs/http-reference.md](docs/http-reference.md) | School pages the server reads, and what it never calls |
| [docs/adr/](docs/adr/README.md) | Decisions with their reasons |
| [docs/roadmap.md](docs/roadmap.md) | What comes later |

## Licence

[MIT](LICENSE)
