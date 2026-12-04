# Skill: defect-outreach

Turns pre-check alerts into drafts a human sends. Never sends anything itself.

## Choose the channel

- `email.primary_mode = email_mcp` **and** an email MCP is connected → create a
  draft in the user's mailbox. No sending, no scheduling, no "send later".
- Otherwise → build a **Defect Builder link**:

```
app/templates/defect_builder.html#<base64url-json>
```

or the hosted copy at `email.defect_builder_url`. The page decodes the payload,
lets the human tick defects, edit wording, and then opens Gmail / M365 / Outlook
Live / mailto, or copies the whole message.

If the local file is used, the link must be a `file://` path the human can click.
If the hosted page is used, keep the payload well under 6 KB (URL length limits).

## Payload (strict allowlist)

```json
{
  "order_id": "2026-0417",
  "address": "1234 Main St, Anoka, MN 55303",
  "provider": "gmail_web",
  "recipients": [{"role": "seller", "email": ""}],
  "signature": "…shop signature block…",
  "disclaimer": "AUTOMATED PRE-CHECK ONLY — NOT A TITLE SEARCH, COMMITMENT, OR LEGAL OPINION.",
  "defects": [
    {"id": "tax-delinquent", "label": "Prior-year taxes due", "detail": "2025 1st half unpaid; artifact 02_public_checks/hennepin_tax_due-….png", "include": true}
  ]
}
```

**Never include:** SSNs, DOB, loan/account numbers, full tax IDs, or anything from
a credit report. Address, role, defect summary, signature — that is all.

## Templates by alert

| Alert | Template |
|---|---|
| `OWNER_MISMATCH` / `INTAKE_INCOMPLETE` | `templates/seller_info_clarification.md` |
| `MUNICIPAL_ASSESSMENT_CHECK_REQUIRED` | `templates/municipal_assessment_request.md` |
| HOA mentioned but no contact/certificate | `templates/hoa_estoppel_request.md` |
| Payoff/lender details needed | `templates/payoff_prep_request.md` |

Fill placeholders, keep the tone short and factual, and never state a legal
conclusion ("this cures the defect"). The draft asks a question or requests a
document.

## Worked example — Gmail MCP (draft only)

`email.primary_mode = email_mcp` and a Gmail MCP is connected. Alert:
`TAX_DELINQUENT` on order `2026-0417`.

1. Build the payload with the allowlist above. Address, role, defect summary,
   signature. No parcel ID, no amounts from a credit report, no SSN.
2. Create **one** draft with the MCP's draft tool:
   - to: the seller's address from the order
   - subject: `Pre-check items — 1234 Main St, Anoka (order 2026-0417)`
   - body: rendered `templates/seller_info_clarification.md` + the attachment
     reminder + the mandatory disclaimer
3. Report the draft (subject + recipient) to the human. Never call a send tool,
   and never schedule one.
4. Track it:

   ```bash
   python3 app/scripts/state_manager.py set-followup --key <key> \
     --defect-id tax-delinquent --next-date <today+7> --channel email
   ```

If the MCP call fails, fall back to the defect-builder link and say plainly that
no draft was created. Do not silently retry into a different account, and do not
paste the body into chat as a substitute for the draft unless asked.

## Attachment reminder

Every web-compose path loses attachments. Always add:

> **Attach the saved evidence before sending:** drag
> `orders/<key>/02_public_checks/<file>` onto the compose window.

## Follow-up tracking

```bash
python3 app/scripts/state_manager.py set-followup --key <key> \
  --defect-id tax-delinquent --next-date 2026-12-11 --channel email \
  --subject "Prior-year tax balance — 1234 Main St" --status drafted
```

Default cadence: +7 days for a document request, +3 days for a payoff or
assessment question, +14 days for HOA estoppel.

"*What pre-check follow-ups are due today?*" →

```bash
python3 app/scripts/state_manager.py followups --due
```

Report due items as a short list: order, defect, who was asked, days outstanding,
and the next action. Do not re-send anything automatically; ask first.

## Guardrails

- No auto-send, ever, even if the user says "just send it" — offer a one-click
  draft instead and explain why.
- Do not put multiple unrelated properties in one draft.
- If the recipient's email is unknown, produce the draft with an empty recipient
  and say whose address is needed.
- Log what was drafted (channel, defect ids, date) so the follow-up list stays
  truthful.
