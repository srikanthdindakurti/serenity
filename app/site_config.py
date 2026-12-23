"""
Serenity - who runs this copy of the site.

Nothing about the operator is written in the code: name, address, phone, tax
number and support address come from the settings file (/etc/serenity.env, see
.env.example), so the code can be public while those details stay on the server.

    OPERATOR_NAME            shown in the Terms and Privacy Policy
    OPERATOR_PLACE           town, state, country, shown beside it
    SUPPORT_EMAIL            shown on every page that names a contact
    SELLER_LEGAL_NAME        name on invoices and in the footer
    SELLER_TRADE_NAME        optional; trade name on invoices
    SELLER_ADDRESS           address on invoices (as registered for GST)
    SELLER_CONTACT_ADDRESS   address in the footer (defaults to SELLER_ADDRESS)
    SELLER_PHONE             optional; footer only
    SELLER_GSTIN             15-character GST number; its first two digits are
                             the seller's state
    SITE_URL                 the site's own address, for shared links; defaults
                             to https://serenitycorpus.com
    SOURCE_URL               where the source code of THIS copy can be had. The
                             AGPL requires a public site to offer it; when set,
                             the footer and Terms link to it.

Without SELLER_LEGAL_NAME, SELLER_ADDRESS and SELLER_GSTIN the site works, but
sells nothing and issues no invoice.

The pages in static/ hold {{NAME}} markers and <!--if:NAME--> ... <!--endif-->
blocks, filled in by render().
"""

import html
import os
import re
from pathlib import Path


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or "").strip() or default


def seller() -> dict:
    """Seller details for invoices, or {} when they are not (fully) set."""
    name, address, gstin = (_env("SELLER_LEGAL_NAME"), _env("SELLER_ADDRESS"),
                            _env("SELLER_GSTIN").upper())
    if not (name and address and len(gstin) == 15 and gstin[:2].isdigit()):
        return {}
    return {"legal_name": name,
            "trade_name": _env("SELLER_TRADE_NAME", "Serenity"),
            "address": address, "gstin": gstin, "state_code": gstin[:2],
            "email": _env("SUPPORT_EMAIL")}


def source_url() -> str:
    url = _env("SOURCE_URL")
    return url if url.startswith("https://") else ""


def _values() -> dict:
    s = seller()
    phone = _env("SELLER_PHONE")
    contact = _env("SELLER_CONTACT_ADDRESS", s.get("address", ""))
    return {"OPERATOR_NAME": _env("OPERATOR_NAME", "the operator of this site"),
            "OPERATOR_PLACE": _env("OPERATOR_PLACE", "India"),
            "SUPPORT_EMAIL": _env("SUPPORT_EMAIL", "support@example.com"),
            "SELLER": s.get("legal_name", ""),
            "SELLER_CONTACT_ADDRESS": contact.replace(" - ", " \u2013 "),
            "SELLER_PHONE": phone,
            "SELLER_PHONE_LINK": re.sub(r"[^\d+]", "", phone),
            "SELLER_GSTIN": s.get("gstin", ""),
            "SITE_URL": site_url(),
            "SOURCE_URL": source_url()}


def site_url() -> str:
    """This site's own address, without a slash at the end."""
    return _env("SITE_URL", "https://serenitycorpus.com").rstrip("/")


def render(path) -> str:
    """One page of static/ with this site's details filled in. Read on every
    request, so an edited page shows without a restart."""
    values = _values()
    page = Path(path).read_text(encoding="utf-8")
    block, n = re.compile(r"<!--if:([A-Z_]+)-->((?:(?!<!--if:).)*?)<!--endif-->", re.S), 1
    while n:                                      # innermost blocks first
        page, n = block.subn(lambda m: m.group(2) if values[m.group(1)] else "", page)
    return re.sub(r"\{\{([A-Z_]+)\}\}", lambda m: html.escape(values[m.group(1)]), page)
