# 🗺️ Roadmap — PitStop Log

<a href="ROADMAP.fr.md"><img src="https://flagcdn.com/w40/fr.png" width="32" alt="Français"></a>

Last updated: **v0.4.7-beta.1** (branch `main`)

Priorities: **P1** = do now · **P2** = next · **P3** = later / idea

## 🐛 Fixes (bugs)

Nothing at the moment — [open an issue](https://github.com/Djivouille/PitStop_Log/issues) if you find one.

## ✨ Features

### P1 — now
- [ ] Listed directly in the HACS Marketplace (blue buttons « Open marketplace repository on my HA » / « Add integration to my HA »): submit the repository to `hacs/default`, no custom repository needed anymore

### P2 — next
- [ ] Preferred units (`preferences_units`): km/miles, L/gallons
- [x] **Cost displayed with 2 decimals by default everywhere**: PDF export (`89,50 €` FR / `89.50 €` EN — history table + total/annual average, PR #89) and Lovelace card — both history tables + print fallback via `psFmtCost()` (2 decimals, comma FR / dot EN), editor prefill with 2 decimals (PR #92)
- [x] **Cost field: accept point OR comma for cents** (e.g. `89.50` / `89,50`) — Lovelace card cost input switched to `type="text" inputmode="decimal"` (comma normalized to dot on save, invalid/negative rejected with an error message, locale placeholder `0,00`/`0.00`, prefill with 2 decimals), config flow history cost field via `text_selector` + handler coercion (`coerce_optional_float`) with `invalid_cost` error, service schemas too; selectors in `services.yaml` switched to `text` (PR #93)
- [x] **Calendar date picker** in the Lovelace card for every date field (`#ps-date` / `#ps-pdate` / `#ps-m-date`): native `input type="date"` — the browser shows the calendar and `.value` is always ISO `YYYY-MM-DD` (backend unchanged); prefill in ISO, `placeholder` kept as locale hint for browsers without date support, and `psDateInputValue()` falls back to locale text parsing in that case (PR #94)
- [x] **PDF history page: ALL maintenance natures shown** in the Natures column — word wrap on several lines, variable row height, no more "…" truncation (PR #84)
- [x] **PDF: history sorted from most recent to oldest** — history table and attachment pages in the same order, entries without date last (PR #85)
- [x] **Brand logo on the PDF cover page** (1st page, top-right, 36 pt): the brand SVG from `brands/` is converted to PDF vector paths by a dependency-free pure-Python SVG subset converter in `pdf_export.py` (paths M/L/H/V/C/S/Q/T/A/Z, transforms, fill/stroke/fill-rule) — all 62 brand logos verified (PR #87)
- [ ] Inflation check tracking: last / next tyre inflation check
- [ ] Chain lubrication tracking: last lube + next due (km / date interval)
- [ ] **VIN number** in « edit vehicle »: stored per vehicle, shown in the vehicle editor and on the PDF cover page
- [x] Rename « purchase date (put into service) » → « **first registration date** » — stored key migrated to `first_registration_date` (old `purchase_date` still read as fallback, store + `entry.data` migrated at load, sensor exposes both attrs), FR/EN labels updated everywhere (config flow, card, services, PDF cover), `update_brand_model` accepts both keys, service `update_purchase_date` kept for compatibility (PR #97)

### P3 — later
- [ ] Invoice scanning (OCR / AI): auto-extract date, mileage, garage and replaced parts from a photo
- [ ] Icons per maintenance nature in the logbook (battery 🔋, brakes 🛑, oil change 🛢️…) — `nature_icons` mapping (slug → `mdi:` icon), shown in the Lovelace card, sensors and config flow

## ✅ Shipped
- [x] **Lovelace card** (`0.4.7-beta.1`): costs always shown with 2 decimals (PR #92), cost field accepts point OR comma for cents — card, config flow and services (PR #93), native calendar date picker on all date fields `#ps-date` / `#ps-pdate` / `#ps-m-date` (PR #94)
- [x] **Full maintenance logbook PDF export** (handy when selling the vehicle): cover page (photo + configured info), table of all entries, then attachments page by page (full-page images, invoice PDFs merged page by page; link-page fallback) — 100% server-side pure Python, no dependency, offline — `pdf_export.py` + service `pitstop_log.export_pdf`, output in `/local/pitstop_log/exports/` (stable `0.4.3`, hardened merger `0.4.4-beta.1`)
- [x] **PDF refinements** (`0.4.6-beta.6`): photos keep their EXIF portrait orientation (orientations 1–8 handled), and the history table ends with a **total cost + annual average** summary aligned on the Cost column
- [x] **PDF pack** (`0.4.6`): history page shows ALL natures (word wrap, no « … »), history + attachments sorted newest-first, brand logo (SVG→vector) on the cover page, costs always 2 decimals with locale separator (FR `89,50 €` / EN `89.50 €`)
- [x] **Reminder with 4 statuses** (`Not urgent` / `Urgent` / `Very urgent` / `Past due`) with **per-vehicle custom thresholds** (options step « Reminders »), next due computed and shown on each nature, section sorted by real due date, km remaining / days left columns (`0.4.2-beta.1` → `0.4.2-beta.6`)
- [x] **Maintenance natures editable from the Lovelace card** (add / edit / delete) — services `update_maintenance_plan` / `delete_maintenance_plan` (`0.4.1-beta.6`)
- [x] **Nature templates per vehicle type** (motorcycle / car / campervan / other) + generated gallery [docs/plan_templates.md](plan_templates.md) (`0.4.0-beta.5`)
- [x] Renamed « maintenance / history » → « Maintenance logbook » (EN) / « carnet d'entretien » (FR), and « plan » → « maintenance nature » in the UI — FR/EN translations + Lovelace card
- [x] **Dates in the card follow the Home Assistant locale** (FR `DD/MM/YYYY`, EN `MM/DD/YYYY`, otherwise ISO); backend and services stay ISO
- [x] Brand logo gallery [docs/logos.md](logos.md) + 22 new brand logos
- [x] **Next MOT block** on the card odometer line with the full French rules (car +2 yrs / motorcycle +3 yrs / collector 5 yrs / exempt before 1960, first MOT = registration + 4/5 yrs), red when overdue; motorcycle template CT interval = 36 months
- [x] **Recommended tyre pressures (front/rear, bar)** as vehicle fields (config flow create/edit, service `pitstop_log.update_tire_pressure`, Lovelace card header editor + dedicated tyre pressure block on the odometer line (edited via the header gear), PDF cover page) + **22 new brand logos** (Aprilia, Benelli, CFMoto, GasGas, Harley-Davidson, Kawasaki, Moto Guzzi, Piaggio, Royal Enfield, Triumph, Abarth, Alfa Romeo, BYD, Cupra, Land Rover, Lexus, Mercedes-Benz, Burstner, Carthago, Elnagh, Hymer, Weinsberg)

## ❌ Dropped
- « Garage » concept (« my garage », « here are the vehicles in your garage ») — dropped after prototyping
