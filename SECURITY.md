# Security Policy

HEALER handles health information. We take reports seriously and appreciate responsible disclosure.

## Reporting a vulnerability
- Use GitHub's **private vulnerability reporting** on this repository ("Security" → "Report a vulnerability").
- Do not open a public issue, and do not include real personal or health data in a report.
- Please include affected component, steps to reproduce, impact, and any suggested fix.

We aim to acknowledge within 3 working days and to give a remediation plan within 10 working days.

## Scope
In scope: the backend API, worker, web app, mobile app and infrastructure definitions in this repository.
Out of scope: social engineering, denial-of-service volume testing, and third-party services.

## Testing rules
Test only against your own local or staging deployment with synthetic data. Never access, modify or retain other
people's data. There is no production deployment at present.

## Supported versions
Pre-release: only the `main` branch receives fixes.

## For contributors
- Never commit secrets, `.env` files, keys, tokens, real patient data or database dumps.
- Report suspected leaked credentials immediately so they can be rotated.
- See `docs/security/SECURITY_ARCHITECTURE.md` for the control set and known gaps.
