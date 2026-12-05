# Security policy

Report vulnerabilities privately through **Security → Advisories → Report a
vulnerability** on GitHub. If the reporting option is unavailable, ask a
repository maintainer to open a private GitHub Security Advisory before
sharing details. Include the affected version, impact, and reproduction
details. We aim to acknowledge reports within 72 hours.

## Security controls

- FastAPI uses `TrustedHostMiddleware` to allowlist hosts. In local mode,
  mutating requests with an Origin header must use an allowed loopback origin.
- Mutating request bodies are capped at 512 KiB (524,288 bytes). Matrix inputs
  are bounded to 1–20 rows and columns and 256 characters per cell to limit
  memory and CPU use during exact rational calculations.
- Hosted responses use `X-Content-Type-Options: nosniff` and
  `Referrer-Policy: no-referrer`.
- `deploy/prepare_vercel.py` stages allowlisted source trees and static assets,
  excluding `.env*`, `*.sqlite3*`, and `*.db` from the copied source trees.
