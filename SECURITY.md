# Security Policy

OpsBridge AI is a portfolio/local-demonstration project and has **not** undergone independent third-party penetration testing or formal compliance certification (SOC 2 / ISO 27001).

## Reporting a Vulnerability
Please do not open public GitHub issues for security vulnerabilities. Contact **kunal.prabhakar3082@gmail.com** with reproduction steps.

## Default Safe Posture
- External email (`TOOLS_EXTERNAL_EMAIL_ENABLED`), WhatsApp (`TOOLS_EXTERNAL_WHATSAPP_ENABLED`), and experimental WhatsApp OTP (`EXPERIMENTAL_WHATSAPP_OTP_ENABLED`) are **disabled by default**.
- Never commit `.env`, database dumps, or `Authentication/` reference directories.
- Rotate any credentials immediately if accidentally exposed in logs or terminals.
