# Premium Template Framework Guide

This framework is built for agent-driven customization. Keep structure stable and swap content/theme per business.

## Core customization layers

1. Theme tokens
- Source: `palette`, `font_heading`, `font_body`, `style_name`, `layout_variant`
- Entry point: CSS `:root` in `premium.html`
- Purpose: brand color system, typography, radii, and visual mood/geometry presets

2. Section modules
- `#hero`: opening value proposition and primary CTAs
- `#results`: proof metrics band
- `#positioning`: narrative + offer highlights
- `#services`: service cards (`class="service"` required by quality gate)
- `#packages`: packaged offers
- `#process`: delivery flow + location/hours
- `#faq`: objections and social proof
- `#contact`: final conversion section

3. Conversion pathways
- Preferred action order: phone -> email -> canonical URL fallback
- Keep at least one direct action in hero and one in contact

## Required data contracts

These keys should always exist in render context:
- `business_name`, `brand_initials`, `category`
- `hero_headline`, `hero_subheadline`, `about_summary`
- `primary_cta`, `secondary_cta`
- `value_props`, `trust_badges`, `services`, `process_steps`, `faqs`
- `palette`, `font_heading`, `font_body`, `style_name`, `layout_variant`
- `phone`, `email`, `address`, `city`, `state`
- `offer_highlights`, `requirements_alignment`, `ideal_customer`, `service_area_copy`
- `brand_keywords`, `service_packages`, `testimonials`, `proof_metrics`
- `cta_phrases`, `trust_elements`, `service_keywords`
- `photos`, `reviews_summary`, `positive_themes`, `avg_rating`, `review_count`
- `operating_hours`, `google_maps_url`, `social_links`, `canonical_url`, `year`

## Safe customization rules for agents

- Keep `class="service"` on service cards and `<details>` for FAQ items.
- Keep section IDs stable so navigation and automation targeting remain intact.
- Preserve JSON-LD block and viewport meta tag.
- Never remove all `tel:`, `mailto:`, and `https://` links in the page.
