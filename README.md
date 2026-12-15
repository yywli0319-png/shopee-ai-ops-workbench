# Shopee AI Ops Workbench

Local-first visual operations & risk-guardrail console for multi-SKU Southeast Asia Shopee stores (`127.0.0.1:18764`).

> **Desensitization Notice**: All real brand identifiers, shop IDs, product IDs, BPOM codes, pricing workbooks, and live store credentials have been stripped and replaced with synthetic demo fixtures (`AcmeBeauty` / `1000000001` / `900000000xx`).

## Core Capabilities

- **Catalog & Cloud Media Sync (`catalog.py`, `cloud.py`, `workflow.py`)**: Cross-day active/sold-out roster sync, automatic lossless compression for images `> 2MB`, and SHA-256 content-hash deduplication.
- **Three-Stage Image Update Guardrail (`workflow.py`, `seller.py`)**: Enforces `Dry-run diff preview → incremental submit → live pixel-level readback verification` (accounting for platform re-encoding), plus `@primary_pid` carousel inheritance for multi-pack bundles and interrupted-batch checkpoint recovery.
- **NLP Voucher Parser & Margin-Safe Pricing (`vouchers.py`, `promo_ops.py`)**: Converts natural-language promo rules into structured voucher forms and validates stacked-voucher floor margins across multi-variant SKUs.
- **Compliance Copywriter & Duplicate Guard (`copywriter.py`, `copy_format.py`, `copy_duplicates.py`)**: Generates localized Bahasa Indonesia titles (`120–150` chars) and structured descriptions with cross-listing token-overlap deduplication.
- **24h Intraday Ads & AMS Attribution Diagnostics (`gmv_analytics/`, `ads.js`, `ams.js`)**: Hourly impression/conversion baseline anomaly detection and affiliate commission attribution tracking.

## Quick Start

```bash
# Install minimal Python dependencies
pip3 install openpyxl pillow lxml

# Configure your store environment (optional, defaults to synthetic demo values)
export SHOPEE_STORE_ID="1000000001"
export SHOPEE_STORE_HANDLE="sample_store_id"

# Run unit tests
python3 -m unittest test_copywriter.py test_copy_duplicates.py test_listing.py test_cloud.py gmv_analytics/test_ad_diagnosis.py

# Launch local console on http://127.0.0.1:18764
python3 server.py
```
